"""The Player's own food prices: per-food overrides of the MAYOS list (#978).

A price here is the Player's local knowledge — what they actually pay — and
overrides the MAYOS list for them only. One row per food id (USDA FDC ids and
``mayos:*`` recipe ids alike), with the unit the price is quoted in
(``kg`` or ``unit``). Nothing here leaves the Player's ledger.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

#: Ledger schema v69 (#978). Starts empty: no Player has set a price yet.
FOOD_PRICE_OVERRIDES_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS food_price_overrides ("
    " food_id TEXT PRIMARY KEY,"
    " price_egp REAL NOT NULL CHECK (price_egp > 0),"
    " unit TEXT NOT NULL DEFAULT 'kg' CHECK (unit IN ('kg', 'unit')),"
    " updated_at TEXT NOT NULL"
    ")",
)

#: A sanity ceiling: a kg price above this is a typo, not a market (#978).
MAX_PRICE_EGP = 100_000.0
PRICE_UNITS = frozenset({"kg", "unit"})


def clean_price_egp(value: Any) -> float:
    """Rejects non-positive, non-finite and absurd prices."""
    try:
        price = float(value)
    except (TypeError, ValueError):
        raise ValueError("Price must be a number.") from None
    if price <= 0:
        raise ValueError("Price must be positive.")
    if price > MAX_PRICE_EGP:
        raise ValueError("Price is too high to be real.")
    return round(price, 2)


class LedgerFoodPriceMixin:
    """Per-food price overrides, used before the MAYOS list (#978)."""

    def list_food_price_overrides(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT food_id, price_egp, unit, updated_at FROM food_price_overrides"
            " ORDER BY updated_at, food_id"
        ).fetchall()
        return [dict(row) for row in rows]

    def get_food_price_override(self, food_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT food_id, price_egp, unit, updated_at FROM food_price_overrides"
            " WHERE food_id = ?",
            (str(food_id),),
        ).fetchone()
        return dict(row) if row else None

    def upsert_food_price_override(
        self, food_id: str, price_egp: Any, *, unit: str = "kg"
    ) -> dict[str, Any]:
        """Saves the Player's price for one food; it overrides the MAYOS list."""
        cleaned_id = str(food_id).strip()
        if not cleaned_id:
            raise ValueError("A food is required.")
        if unit not in PRICE_UNITS:
            raise ValueError("Unit must be 'kg' or 'unit'.")
        price = clean_price_egp(price_egp)
        now = datetime.now(UTC).isoformat()
        with self.ledger_transaction():
            self.conn.execute(
                "INSERT INTO food_price_overrides (food_id, price_egp, unit, updated_at)"
                " VALUES (?, ?, ?, ?)"
                " ON CONFLICT(food_id) DO UPDATE SET"
                " price_egp = excluded.price_egp, unit = excluded.unit, updated_at = excluded.updated_at",
                (cleaned_id, price, unit, now),
            )
        return {"food_id": cleaned_id, "price_egp": price, "unit": unit, "updated_at": now}

    def delete_food_price_override(self, food_id: str) -> bool:
        cursor = self.conn.execute(
            "DELETE FROM food_price_overrides WHERE food_id = ?", (str(food_id),)
        )
        if cursor.rowcount == 1:
            self._commit_ledger()
            return True
        return False
