"""Catalog storage for crowdsourced Player food prices (ADR 132, #1158).

Stores only bought-basis shop prices from live accounts alongside the cached
Africa/Cairo timezone flag so reading Players' prices never opens other
Players' ledgers. The ledger remains the source of truth.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

_FOOD_ID_CHUNK_SIZE = 400


class RegistryPlayerFoodPricesMixin:
    def sync_account_food_price_rows(
        self,
        account_id: str,
        *,
        upserts: Iterable[tuple[str, float, str, str]] = (),
        deletes: Iterable[str] = (),
        is_cairo: bool = False,
    ) -> None:
        """Upserts and deletes a subset of ``player_food_prices`` rows for one account.

        Only writes upserts when the account is currently live inside the same
        catalog transaction, so a racing deletion cannot be resurrected.
        """
        aid = str(account_id or "").strip()
        if not aid:
            return
        self.ensure_account_schema()
        upsert_rows = [
            (str(food_id).strip(), float(price_egp), str(unit).strip(), str(set_at).strip())
            for food_id, price_egp, unit, set_at in upserts
            if str(food_id or "").strip() and float(price_egp) > 0 and str(set_at or "").strip()
        ]
        delete_ids = sorted({str(food_id).strip() for food_id in deletes if str(food_id or "").strip()})
        if not upsert_rows and not delete_ids:
            return
        cairo_flag = 1 if is_cairo else 0
        with self.catalog_transaction():
            cursor = self.catalog_conn.cursor()
            if delete_ids:
                placeholders = ",".join("?" for _ in delete_ids)
                cursor.execute(
                    f"DELETE FROM player_food_prices WHERE account_id = ? AND food_id IN ({placeholders})",
                    (aid, *delete_ids),
                )
            if upsert_rows:
                live = cursor.execute(
                    "SELECT 1 FROM accounts"
                    " WHERE account_id = ? AND status = 'active' AND deleted_at IS NULL",
                    (aid,),
                ).fetchone()
                if live is None:
                    return
                cursor.executemany(
                    "INSERT INTO player_food_prices"
                    " (account_id, food_id, price_egp, unit, set_at, is_cairo)"
                    " VALUES (?, ?, ?, ?, ?, ?)"
                    " ON CONFLICT(account_id, food_id) DO UPDATE SET"
                    " price_egp = excluded.price_egp,"
                    " unit = excluded.unit,"
                    " set_at = excluded.set_at,"
                    " is_cairo = excluded.is_cairo",
                    [
                        (aid, fid, price_egp, unit, set_at, cairo_flag)
                        for fid, price_egp, unit, set_at in upsert_rows
                    ],
                )

    def replace_account_food_prices(
        self,
        account_id: str,
        rows: Iterable[tuple[str, float, str, str]],
        *,
        is_cairo: bool,
    ) -> None:
        """Atomically replaces all ``player_food_prices`` rows for one account."""
        aid = str(account_id or "").strip()
        if not aid:
            return
        self.ensure_account_schema()
        normalized = [
            (str(food_id).strip(), float(price_egp), str(unit).strip(), str(set_at).strip())
            for food_id, price_egp, unit, set_at in rows
            if str(food_id or "").strip() and float(price_egp) > 0 and str(set_at or "").strip()
        ]
        cairo_flag = 1 if is_cairo else 0
        with self.catalog_transaction():
            cursor = self.catalog_conn.cursor()
            cursor.execute("DELETE FROM player_food_prices WHERE account_id = ?", (aid,))
            if not normalized:
                return
            live = cursor.execute(
                "SELECT 1 FROM accounts"
                " WHERE account_id = ? AND status = 'active' AND deleted_at IS NULL",
                (aid,),
            ).fetchone()
            if live is None:
                return
            cursor.executemany(
                "INSERT INTO player_food_prices"
                " (account_id, food_id, price_egp, unit, set_at, is_cairo)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (aid, fid, price_egp, unit, set_at, cairo_flag)
                    for fid, price_egp, unit, set_at in normalized
                ],
            )

    def prune_inactive_player_food_prices(self) -> int:
        """Removes ``player_food_prices`` rows belonging to deleted or inactive accounts."""
        self.ensure_account_schema()
        with self.catalog_transaction():
            cursor = self.catalog_conn.cursor()
            cursor.execute(
                "DELETE FROM player_food_prices"
                " WHERE account_id NOT IN ("
                "  SELECT account_id FROM accounts"
                "  WHERE status = 'active' AND deleted_at IS NULL AND is_player = 1"
                " )"
            )
            return int(cursor.rowcount)

    def list_eligible_player_food_prices(
        self,
        food_ids: Iterable[str],
        *,
        since_iso: str,
    ) -> list[dict[str, Any]]:
        """Fetches active Africa/Cairo player price rows for ``food_ids`` in one query."""
        wanted = list(dict.fromkeys(str(fid).strip() for fid in food_ids if str(fid or "").strip()))
        if not wanted:
            return []
        self.ensure_account_schema()
        results: list[dict[str, Any]] = []
        with self._catalog_lock:
            cursor = self.catalog_conn.cursor()
            for start in range(0, len(wanted), _FOOD_ID_CHUNK_SIZE):
                chunk = wanted[start : start + _FOOD_ID_CHUNK_SIZE]
                placeholders = ",".join("?" for _ in chunk)
                rows = cursor.execute(
                    "SELECT p.account_id, p.food_id, p.price_egp, p.unit, p.set_at"
                    " FROM player_food_prices p"
                    " JOIN accounts a ON a.account_id = p.account_id"
                    f" WHERE p.food_id IN ({placeholders})"
                    " AND p.is_cairo = 1"
                    " AND p.set_at >= ?"
                    " AND a.status = 'active'"
                    " AND a.deleted_at IS NULL",
                    (*chunk, str(since_iso)),
                ).fetchall()
                for row in rows:
                    results.append(
                        {
                            "account_id": str(row[0]),
                            "food_id": str(row[1]),
                            "price_egp": float(row[2]),
                            "unit": str(row[3]),
                            "set_at": str(row[4]),
                        }
                    )
        return results

    def get_player_food_prices_last_synced_day(self) -> str | None:
        self.ensure_account_schema()
        with self._catalog_lock:
            row = self.catalog_conn.execute(
                "SELECT last_synced_day FROM player_food_prices_sync_state WHERE id = 1"
            ).fetchone()
            return str(row[0]) if row is not None and row[0] else None

    def set_player_food_prices_last_synced_day(self, utc_day: str) -> None:
        self.ensure_account_schema()
        with self.catalog_transaction():
            self.catalog_conn.execute(
                "INSERT INTO player_food_prices_sync_state (id, last_synced_day)"
                " VALUES (1, ?)"
                " ON CONFLICT(id) DO UPDATE SET last_synced_day = excluded.last_synced_day",
                (str(utc_day),),
            )
