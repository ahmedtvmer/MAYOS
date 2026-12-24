"""Per-date Nutrition today-only Food swap overlays (#1156).

Stores a Player's one-day replacement for a single planned meal part
``(entry_date, day_type, slot, role)`` without creating a new Nutrition plan
version. Overlays are applied in ``id`` order; replacing a swap on the same
part deletes the old row and inserts a new one so it goes last.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from typing import Any

NUTRITION_TODAY_SWAPS_DDL = (
    """
    CREATE TABLE IF NOT EXISTS nutrition_today_swaps (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        entry_date TEXT NOT NULL,
        day_type TEXT NOT NULL CHECK (day_type IN ('training_day', 'rest_day')),
        slot TEXT NOT NULL,
        role TEXT NOT NULL,
        original_food_id TEXT NOT NULL,
        food_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE(entry_date, day_type, slot, role)
    )
    """,
)

VALID_DAY_TYPES = ("training_day", "rest_day")


class LedgerNutritionTodaySwapsMixin:
    def _nutrition_today_swaps_table_exists(self) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='nutrition_today_swaps'"
        ).fetchone() is not None

    def list_nutrition_today_swaps(
        self, entry_date: date | str, day_type: str
    ) -> list[dict[str, Any]]:
        if not self._nutrition_today_swaps_table_exists():
            return []
        rows = self.conn.execute(
            "SELECT id, entry_date, day_type, slot, role, original_food_id, food_json, created_at "
            "FROM nutrition_today_swaps "
            "WHERE entry_date = ? AND day_type = ? "
            "ORDER BY id ASC",
            (str(entry_date), day_type),
        ).fetchall()
        return [
            {
                "id": int(row[0]),
                "entry_date": str(row[1]),
                "day_type": str(row[2]),
                "slot": str(row[3]),
                "role": str(row[4]),
                "original_food_id": str(row[5]),
                "food": json.loads(row[6]),
                "created_at": str(row[7]),
            }
            for row in rows
        ]

    def save_nutrition_today_swap(
        self,
        entry_date: date | str,
        day_type: str,
        slot: str,
        role: str,
        original_food_id: str,
        food: dict[str, Any],
    ) -> int:
        if day_type not in VALID_DAY_TYPES:
            raise ValueError("Day type must be training_day or rest_day.")
        now = datetime.now(UTC).isoformat()
        food_json = json.dumps(food, separators=(",", ":"), sort_keys=True)
        with self.ledger_transaction():
            self.conn.execute(
                "DELETE FROM nutrition_today_swaps "
                "WHERE entry_date = ? AND day_type = ? AND slot = ? AND role = ?",
                (str(entry_date), day_type, slot, role),
            )
            cursor = self.conn.execute(
                "INSERT INTO nutrition_today_swaps "
                "(entry_date, day_type, slot, role, original_food_id, food_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (str(entry_date), day_type, slot, role, str(original_food_id), food_json, now),
            )
            return int(cursor.lastrowid)

    def delete_nutrition_today_swap(
        self, entry_date: date | str, day_type: str, slot: str, role: str
    ) -> None:
        if not self._nutrition_today_swaps_table_exists():
            return
        with self.ledger_transaction():
            self.conn.execute(
                "DELETE FROM nutrition_today_swaps "
                "WHERE entry_date = ? AND day_type = ? AND slot = ? AND role = ?",
                (str(entry_date), day_type, slot, role),
            )

    def delete_nutrition_today_swap_for_date(
        self, entry_date: date | str, slot: str, role: str
    ) -> None:
        if not self._nutrition_today_swaps_table_exists():
            return
        with self.ledger_transaction():
            self.conn.execute(
                "DELETE FROM nutrition_today_swaps "
                "WHERE entry_date = ? AND slot = ? AND role = ?",
                (str(entry_date), slot, role),
            )


__all__ = ["NUTRITION_TODAY_SWAPS_DDL", "LedgerNutritionTodaySwapsMixin"]
