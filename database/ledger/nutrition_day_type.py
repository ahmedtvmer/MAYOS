"""Per-date Nutrition day-type overrides and one-time training-days prompt (#1155).

Stores the Player's explicit day-type choice (training_day or rest_day) for a
Player-local date, independently of the Training schedule, plus whether the
one-time "Which days do you train?" sheet has been shown.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

NUTRITION_DAY_TYPE_DDL = (
    """
    CREATE TABLE IF NOT EXISTS nutrition_day_types (
        entry_date TEXT PRIMARY KEY,
        day_type TEXT NOT NULL CHECK (day_type IN ('training_day', 'rest_day')),
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS training_days_prompt (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        seen_at TEXT NOT NULL
    )
    """,
)

VALID_DAY_TYPES = ("training_day", "rest_day")


class LedgerNutritionDayTypeMixin:
    def _nutrition_day_types_table_exists(self) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='nutrition_day_types'"
        ).fetchone() is not None

    def _training_days_prompt_table_exists(self) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='training_days_prompt'"
        ).fetchone() is not None

    def get_nutrition_day_type(self, entry_date: date | str) -> str | None:
        if not self._nutrition_day_types_table_exists():
            return None
        row = self.conn.execute(
            "SELECT day_type FROM nutrition_day_types WHERE entry_date = ?",
            (str(entry_date),),
        ).fetchone()
        return str(row[0]) if row else None

    def set_nutrition_day_type(self, entry_date: date | str, day_type: str) -> str:
        if day_type not in VALID_DAY_TYPES:
            raise ValueError("Day type must be training_day or rest_day.")
        now = datetime.now(UTC).isoformat()
        with self.ledger_transaction():
            self.conn.execute(
                "INSERT INTO nutrition_day_types (entry_date, day_type, updated_at) "
                "VALUES (?, ?, ?) "
                "ON CONFLICT(entry_date) DO UPDATE SET "
                "day_type = excluded.day_type, updated_at = excluded.updated_at",
                (str(entry_date), day_type, now),
            )
        return now

    def clear_nutrition_day_type(self, entry_date: date | str) -> None:
        if not self._nutrition_day_types_table_exists():
            return
        with self.ledger_transaction():
            self.conn.execute(
                "DELETE FROM nutrition_day_types WHERE entry_date = ?",
                (str(entry_date),),
            )

    def training_days_prompt_seen_at(self) -> str | None:
        if not self._training_days_prompt_table_exists():
            return None
        row = self.conn.execute(
            "SELECT seen_at FROM training_days_prompt WHERE id = 1"
        ).fetchone()
        return str(row[0]) if row else None

    def record_training_days_prompt_seen(self) -> str:
        """Keeps the first time; a repeat changes nothing."""
        existing = self.training_days_prompt_seen_at()
        if existing:
            return existing
        now = datetime.now(UTC).isoformat()
        with self.ledger_transaction():
            self.conn.execute(
                "INSERT OR IGNORE INTO training_days_prompt (id, seen_at) VALUES (1, ?)",
                (now,),
            )
        return now


__all__ = ["NUTRITION_DAY_TYPE_DDL", "LedgerNutritionDayTypeMixin"]
