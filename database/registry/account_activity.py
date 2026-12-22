"""Catalog storage for daily per-account activity counts (ADR 130, #1136)."""

from __future__ import annotations

from collections.abc import Iterable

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
