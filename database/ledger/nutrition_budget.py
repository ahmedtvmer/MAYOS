"""The Player's weekly food budget and the Low budget button (#1192)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

#: Ledger schema v84 (#1192). One row each: the Player's choice, and the two
#: lowest weekly costs last computed for the inputs in ``inputs_key``.
NUTRITION_BUDGET_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS nutrition_budget ("
    " id INTEGER PRIMARY KEY CHECK (id = 1),"
    " weekly_budget_egp REAL CHECK (weekly_budget_egp IS NULL OR weekly_budget_egp > 0),"
    " low_budget INTEGER NOT NULL DEFAULT 0 CHECK (low_budget IN (0, 1)),"
    " updated_at TEXT NOT NULL"
    ")",
    "CREATE TABLE IF NOT EXISTS nutrition_budget_minimums ("
    " id INTEGER PRIMARY KEY CHECK (id = 1),"
    " inputs_key TEXT NOT NULL,"
    " costs_json TEXT NOT NULL,"
    " computed_at TEXT NOT NULL"
    ")",
)


class LedgerNutritionBudgetMixin:
    def get_nutrition_budget(self) -> dict[str, Any]:
        """The saved choice; a Player who never opened it has no budget and the button off."""
        row = self.conn.execute(
            "SELECT weekly_budget_egp, low_budget, updated_at FROM nutrition_budget WHERE id = 1"
        ).fetchone()
        if row is None:
            return {"weekly_budget_egp": None, "low_budget": False, "updated_at": None}
        return {
            "weekly_budget_egp": float(row[0]) if row[0] is not None else None,
            "low_budget": bool(row[1]),
            "updated_at": row[2],
        }

    def save_nutrition_budget(self, *, weekly_budget_egp: float | None, low_budget: bool) -> None:
        with self.ledger_transaction():
            self.conn.execute(
                "INSERT INTO nutrition_budget (id, weekly_budget_egp, low_budget, updated_at) VALUES (1, ?, ?, ?)"
                " ON CONFLICT(id) DO UPDATE SET weekly_budget_egp = excluded.weekly_budget_egp,"
                " low_budget = excluded.low_budget, updated_at = excluded.updated_at",
                (weekly_budget_egp, int(low_budget), datetime.now(UTC).isoformat(timespec="microseconds")),
            )

    def get_nutrition_budget_minimums(self, inputs_key: str) -> dict[str, Any]:
        """Lowest weekly costs computed earlier for exactly these inputs, else empty."""
        row = self.conn.execute(
            "SELECT inputs_key, costs_json FROM nutrition_budget_minimums WHERE id = 1"
        ).fetchone()
        return json.loads(row[1]) if row is not None and row[0] == inputs_key else {}

    def save_nutrition_budget_minimums(self, inputs_key: str, costs: dict[str, Any]) -> None:
        with self.ledger_transaction():
            self.conn.execute(
                "INSERT INTO nutrition_budget_minimums (id, inputs_key, costs_json, computed_at)"
                " VALUES (1, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET inputs_key = excluded.inputs_key,"
                " costs_json = excluded.costs_json, computed_at = excluded.computed_at",
                (inputs_key, json.dumps(costs), datetime.now(UTC).isoformat(timespec="microseconds")),
            )
