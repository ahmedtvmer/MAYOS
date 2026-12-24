"""7-day Shopping list state and item ticks in the Player's Training ledger (#1157).

``shopping_list`` holds at most one row (``id = 1``) pinning the current
7-day window's ``start_date`` (Player-local YYYY-MM-DD). ``shopping_list_ticks``
records the needed amount at the moment the Player ticked an item; starting a
new list clears all ticks.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

SHOPPING_LIST_DDL: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS shopping_list (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        start_date TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS shopping_list_ticks (
        item_key TEXT PRIMARY KEY,
        amount REAL NOT NULL CHECK (amount >= 0),
        ticked_at TEXT NOT NULL
    )
    """,
)


class LedgerShoppingListMixin:
    def _shopping_list_table_exists(self, table_name: str) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (table_name,),
        ).fetchone() is not None

    def get_shopping_list(self) -> dict[str, Any] | None:
        if not self._shopping_list_table_exists("shopping_list"):
            return None
        row = self.conn.execute(
            "SELECT start_date, created_at FROM shopping_list WHERE id = 1"
        ).fetchone()
        if row is None:
            return None
        return {"start_date": str(row[0]), "created_at": str(row[1])}

    def start_shopping_list(self, start_date: date | str) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat()
        start_str = str(start_date)
        with self.ledger_transaction(immediate=True):
            self.conn.execute(
                "INSERT INTO shopping_list (id, start_date, created_at) "
                "VALUES (1, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET "
                "start_date = excluded.start_date, created_at = excluded.created_at",
                (start_str, now),
            )
            self.conn.execute("DELETE FROM shopping_list_ticks")
        return {"start_date": start_str, "created_at": now}

    def ensure_shopping_list_started(
        self, today: date | str, *, window_days: int = 7
    ) -> dict[str, Any]:
        """Start a list at ``today`` only if none exists or the current window is over."""
        today_date = date.fromisoformat(str(today)) if isinstance(today, str) else today
        today_str = today_date.isoformat()
        now = datetime.now(UTC).isoformat()
        with self.ledger_transaction(immediate=True):
            row = self.conn.execute(
                "SELECT start_date, created_at FROM shopping_list WHERE id = 1"
            ).fetchone()
            if row is not None:
                saved_start = date.fromisoformat(str(row[0]))
                if today_date <= saved_start + timedelta(days=window_days - 1):
                    return {"start_date": str(row[0]), "created_at": str(row[1])}
            self.conn.execute(
                "INSERT INTO shopping_list (id, start_date, created_at) "
                "VALUES (1, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET "
                "start_date = excluded.start_date, created_at = excluded.created_at",
                (today_str, now),
            )
            self.conn.execute("DELETE FROM shopping_list_ticks")
            return {"start_date": today_str, "created_at": now}

    def list_shopping_list_ticks(self) -> dict[str, dict[str, Any]]:
        if not self._shopping_list_table_exists("shopping_list_ticks"):
            return {}
        rows = self.conn.execute(
            "SELECT item_key, amount, ticked_at FROM shopping_list_ticks"
        ).fetchall()
        return {
            str(row[0]): {
                "item_key": str(row[0]),
                "amount": float(row[1]),
                "ticked_at": str(row[2]),
            }
            for row in rows
        }

    def set_shopping_list_tick(self, item_key: str, amount: float) -> dict[str, Any]:
        key = str(item_key).strip()
        if not key:
            raise ValueError("Item key is required.")
        amount_value = float(amount)
        if amount_value < 0:
            raise ValueError("Amount must be non-negative.")
        now = datetime.now(UTC).isoformat()
        with self.ledger_transaction(immediate=True):
            self.conn.execute(
                "INSERT INTO shopping_list_ticks (item_key, amount, ticked_at) "
                "VALUES (?, ?, ?) "
                "ON CONFLICT(item_key) DO UPDATE SET "
                "amount = excluded.amount, ticked_at = excluded.ticked_at",
                (key, amount_value, now),
            )
        return {"item_key": key, "amount": amount_value, "ticked_at": now}

    def delete_shopping_list_tick(self, item_key: str) -> bool:
        if not self._shopping_list_table_exists("shopping_list_ticks"):
            return False
        with self.ledger_transaction(immediate=True):
            cursor = self.conn.execute(
                "DELETE FROM shopping_list_ticks WHERE item_key = ?",
                (str(item_key),),
            )
            return cursor.rowcount > 0


__all__ = ["SHOPPING_LIST_DDL", "LedgerShoppingListMixin"]
