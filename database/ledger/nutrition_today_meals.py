"""A planned meal the Player changed for one day (#1271).

``planned_json`` holds the plan's foods the change was made against, so the
change stops applying when the plan's own meal changes.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from typing import Any

#: Ledger schema v86 (#1271).
NUTRITION_TODAY_MEALS_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS nutrition_today_meals ("
    " entry_date TEXT NOT NULL,"
    " day_type TEXT NOT NULL CHECK (day_type IN ('training_day', 'rest_day')),"
    " slot TEXT NOT NULL,"
    " planned_json TEXT NOT NULL,"
    " foods_json TEXT NOT NULL,"
    " created_at TEXT NOT NULL,"
    " PRIMARY KEY (entry_date, day_type, slot)"
    ")",
)


class LedgerNutritionTodayMealsMixin:
    def _nutrition_today_meals_table_exists(self) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='nutrition_today_meals'"
        ).fetchone() is not None

    def list_nutrition_today_meals(self, entry_date: date | str, day_type: str) -> list[dict[str, Any]]:
        if not self._nutrition_today_meals_table_exists():
            return []
        rows = self.conn.execute(
            "SELECT slot, planned_json, foods_json FROM nutrition_today_meals WHERE entry_date = ? AND day_type = ?",
            (str(entry_date), day_type),
        ).fetchall()
        return [
            {
                "slot": str(row[0]),
                "planned": [(str(food_id), float(grams)) for food_id, grams in json.loads(row[1])],
                "foods": json.loads(row[2]),
            }
            for row in rows
        ]

    def save_nutrition_today_meal(
        self, entry_date: date | str, day_type: str, slot: str,
        planned: list[tuple[str, float]], foods: list[dict[str, Any]],
    ) -> None:
        with self.ledger_transaction():
            self.conn.execute(
                "INSERT INTO nutrition_today_meals"
                " (entry_date, day_type, slot, planned_json, foods_json, created_at) VALUES (?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(entry_date, day_type, slot) DO UPDATE SET planned_json = excluded.planned_json,"
                " foods_json = excluded.foods_json, created_at = excluded.created_at",
                (
                    str(entry_date), day_type, slot, json.dumps(planned, separators=(",", ":")),
                    json.dumps(foods, separators=(",", ":"), sort_keys=True), datetime.now(UTC).isoformat(),
                ),
            )

    def delete_nutrition_today_meal(self, entry_date: date | str, day_type: str, slot: str) -> None:
        if not self._nutrition_today_meals_table_exists():
            return
        with self.ledger_transaction():
            self.conn.execute(
                "DELETE FROM nutrition_today_meals WHERE entry_date = ? AND day_type = ? AND slot = ?",
                (str(entry_date), day_type, slot),
            )


__all__ = ["NUTRITION_TODAY_MEALS_DDL", "LedgerNutritionTodayMealsMixin"]
