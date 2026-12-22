"""Catalog storage for daily per-account activity counts (ADR 130, #1136)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

_LIVE_ACCOUNT_CHUNK_SIZE = 400


class RegistryAccountActivityMixin:
    def _live_account_ids_in_tx(self, cursor, account_ids: Iterable[str]) -> set[str]:
        """Returns the subset of ``account_ids`` that are currently live."""
        unique = sorted({str(account_id) for account_id in account_ids if account_id})
        live: set[str] = set()
        for start in range(0, len(unique), _LIVE_ACCOUNT_CHUNK_SIZE):
            chunk = unique[start : start + _LIVE_ACCOUNT_CHUNK_SIZE]
            placeholders = ",".join("?" for _ in chunk)
            rows = cursor.execute(
                f"SELECT account_id FROM accounts"
                f" WHERE status = 'active' AND deleted_at IS NULL"
                f" AND account_id IN ({placeholders})",
                chunk,
            ).fetchall()
            live.update(str(row[0]) for row in rows)
        return live

    def record_account_daily_activity_batch(
        self,
        rows: Iterable[tuple[str, str, str, int]],
    ) -> int:
        """Upserts a batch of (account_id, utc_day, activity, count) rows in one transaction.

        Skips accounts that are no longer live inside the same transaction so
        buffered counts can never reappear after a deletion. ``visit`` always
        stays 1; action counts add to the existing day total.
        """
        self.ensure_account_schema()
        normalized: list[tuple[str, str, str, int]] = []
        for account_id, utc_day, activity, count in rows:
            aid = str(account_id or "").strip()
            day = str(utc_day or "").strip()
            act = str(activity or "").strip()
            delta = int(count)
            if not aid or not day or not act or delta <= 0:
                continue
            normalized.append((aid, day, act, 1 if act == "visit" else delta))
        if not normalized:
            return 0

        written = 0
        with self.catalog_transaction():
            cursor = self.catalog_conn.cursor()
            live_ids = self._live_account_ids_in_tx(cursor, (row[0] for row in normalized))
            if not live_ids:
                return 0
            for aid, day, act, delta in normalized:
                if aid not in live_ids:
                    continue
                if act == "visit":
                    cursor.execute(
                        "INSERT INTO account_daily_activity (account_id, utc_day, activity, count)"
                        " VALUES (?, ?, 'visit', 1)"
                        " ON CONFLICT(account_id, utc_day, activity) DO NOTHING",
                        (aid, day),
                    )
                else:
                    cursor.execute(
                        "INSERT INTO account_daily_activity (account_id, utc_day, activity, count)"
                        " VALUES (?, ?, ?, ?)"
                        " ON CONFLICT(account_id, utc_day, activity)"
                        " DO UPDATE SET count = count + excluded.count",
                        (aid, day, act, delta),
                    )
                written += 1
        return written

    def backfill_account_daily_activity(
        self,
        rows: Iterable[tuple[str, str, str, int]],
    ) -> int:
        """Inserts historical rows with ON CONFLICT DO NOTHING for live accounts.

        Never lowers, overwrites, or doubles existing live counts.
        """
        self.ensure_account_schema()
        normalized: list[tuple[str, str, str, int]] = []
        for account_id, utc_day, activity, count in rows:
            aid = str(account_id or "").strip()
            day = str(utc_day or "").strip()
            act = str(activity or "").strip()
            amount = int(count)
            if not aid or not day or not act or amount <= 0:
                continue
            normalized.append((aid, day, act, 1 if act == "visit" else amount))
        if not normalized:
            return 0

        inserted = 0
        with self.catalog_transaction():
            cursor = self.catalog_conn.cursor()
            live_ids = self._live_account_ids_in_tx(cursor, (row[0] for row in normalized))
            if not live_ids:
                return 0
            for aid, day, act, amount in normalized:
                if aid not in live_ids:
                    continue
                cursor.execute(
                    "INSERT INTO account_daily_activity (account_id, utc_day, activity, count)"
                    " VALUES (?, ?, ?, ?)"
                    " ON CONFLICT(account_id, utc_day, activity) DO NOTHING",
                    (aid, day, act, amount),
                )
                if cursor.rowcount == 1:
                    inserted += 1
        return inserted

    def prune_account_daily_activity(self, before_utc_day: str) -> int:
        """Removes daily activity rows older than the UTC-day cutoff."""
        self.ensure_account_schema()
        with self._catalog_lock:
            cursor = self.catalog_conn.cursor()
            cursor.execute(
                "DELETE FROM account_daily_activity WHERE utc_day < ?",
                (str(before_utc_day),),
            )
            pruned = int(cursor.rowcount)
            self._commit_catalog()
            return pruned

    def is_account_activity_excluded(self, account_id: str) -> bool:
        """Returns True when ``account_id`` is excluded from Activity page totals."""
        if not account_id:
            return False
        self.ensure_account_schema()
        with self._catalog_lock:
            row = self.catalog_conn.execute(
                "SELECT 1 FROM account_activity_exclusions WHERE account_id = ?",
                (str(account_id),),
            ).fetchone()
            return row is not None

    def set_account_activity_excluded(self, account_id: str, excluded: bool) -> bool | None:
        """Updates Activity page exclusion for a live account.

        Returns None when the account is not live, False when already in that
        state, or True when the state changed.
        """
        self.ensure_account_schema()
        aid = str(account_id)
        with self.catalog_transaction(immediate=True):
            live = self.catalog_conn.execute(
                "SELECT 1 FROM accounts"
                " WHERE account_id = ? AND status = 'active' AND deleted_at IS NULL",
                (aid,),
            ).fetchone()
            if live is None:
                return None
            currently_excluded = (
                self.catalog_conn.execute(
                    "SELECT 1 FROM account_activity_exclusions WHERE account_id = ?",
                    (aid,),
                ).fetchone()
                is not None
            )
            if currently_excluded == bool(excluded):
                return False
            if excluded:
                self.catalog_conn.execute(
                    "INSERT OR IGNORE INTO account_activity_exclusions (account_id) VALUES (?)",
                    (aid,),
                )
            else:
                self.catalog_conn.execute(
                    "DELETE FROM account_activity_exclusions WHERE account_id = ?",
                    (aid,),
                )
        return True

    def account_activity_summary(self, account_id: str) -> dict[str, Any]:
        """Returns stored visit-day count, latest visit day, and exclusion state."""
        if not account_id:
            return {"days_used": 0, "last_visit": None, "excluded": False}
        self.ensure_account_schema()
        aid = str(account_id)
        with self._catalog_lock:
            visit_row = self.catalog_conn.execute(
                "SELECT COUNT(*), MAX(utc_day) FROM account_daily_activity"
                " WHERE account_id = ? AND activity = 'visit'",
                (aid,),
            ).fetchone()
            excluded_row = self.catalog_conn.execute(
                "SELECT 1 FROM account_activity_exclusions WHERE account_id = ?",
                (aid,),
            ).fetchone()
        return {
            "days_used": int(visit_row[0] or 0) if visit_row else 0,
            "last_visit": str(visit_row[1]) if visit_row and visit_row[1] is not None else None,
            "excluded": excluded_row is not None,
        }
