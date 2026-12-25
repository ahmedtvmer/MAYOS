"""The Player's "No" to rebuilding saved meals under newer meal rules (#1159)."""

from __future__ import annotations

from datetime import UTC, datetime

#: Ledger schema v85 (#1159). One row: the rules version the Player declined.
NUTRITION_MEAL_OFFER_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS nutrition_meal_offer ("
    " id INTEGER PRIMARY KEY CHECK (id = 1),"
    " declined_rules_version INTEGER NOT NULL,"
    " declined_at TEXT NOT NULL"
    ")",
)


class LedgerNutritionMealOfferMixin:
    def get_declined_meal_rules_version(self) -> int | None:
        row = self.conn.execute(
            "SELECT declined_rules_version FROM nutrition_meal_offer WHERE id = 1"
        ).fetchone()
        return int(row[0]) if row is not None else None

    def decline_meal_rules_version(self, rules_version: int) -> None:
        with self.ledger_transaction():
            self.conn.execute(
                "INSERT INTO nutrition_meal_offer (id, declined_rules_version, declined_at) VALUES (1, ?, ?)"
                " ON CONFLICT(id) DO UPDATE SET declined_rules_version = excluded.declined_rules_version,"
                " declined_at = excluded.declined_at",
                (rules_version, datetime.now(UTC).isoformat(timespec="microseconds")),
            )
