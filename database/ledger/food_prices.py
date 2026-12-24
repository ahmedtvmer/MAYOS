"""The Player's own food prices: per-food overrides of the MAYOS list (#978).

A price here is the Player's local knowledge — what they actually pay — and
overrides the MAYOS list for them only. One row per food id (USDA FDC ids and
``mayos:*`` recipe ids alike), with the unit the price is quoted in
(``kg`` or ``unit``). Nothing here leaves the Player's ledger.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from core.food_buying import food_ids_for_buy_name, get_food_buying

#: Ledger schema v71 (#978), extended with basis in v82 (#1157).
FOOD_PRICE_OVERRIDES_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS food_price_overrides ("
    " food_id TEXT PRIMARY KEY,"
    " price_egp REAL NOT NULL CHECK (price_egp > 0),"
    " unit TEXT NOT NULL DEFAULT 'kg' CHECK (unit IN ('kg', 'unit')),"
    " updated_at TEXT NOT NULL,"
    " basis TEXT NOT NULL DEFAULT 'plan' CHECK (basis IN ('plan', 'bought'))"
    ")",
)

#: A sanity ceiling: a kg price above this is a typo, not a market (#978).
MAX_PRICE_EGP = 100_000.0
PRICE_UNITS = frozenset({"kg", "unit"})
PRICE_BASES = frozenset({"plan", "bought"})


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
    """Per-food price overrides, used before the MAYOS list (#978, #1157)."""

    def list_food_price_overrides(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT food_id, price_egp, unit, basis, updated_at FROM food_price_overrides"
            " ORDER BY updated_at, food_id"
        ).fetchall()
        return [dict(row) for row in rows]

    def get_food_price_override(self, food_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT food_id, price_egp, unit, basis, updated_at FROM food_price_overrides"
            " WHERE food_id = ?",
            (str(food_id),),
        ).fetchone()
        return dict(row) if row else None

    def upsert_food_price_override(
        self,
        food_id: str,
        price_egp: Any,
        *,
        unit: str | None = None,
        basis: str = "plan",
    ) -> dict[str, Any]:
        """Saves the Player's price; bought-basis prices apply to every food sharing the buy name."""
        cleaned_id = str(food_id).strip()
        if not cleaned_id:
            raise ValueError("A food is required.")
        if basis not in PRICE_BASES:
            raise ValueError("Basis must be 'plan' or 'bought'.")
        price = clean_price_egp(price_egp)
        now = datetime.now(UTC).isoformat()

        if basis == "bought":
            entry = get_food_buying(cleaned_id)
            if entry is None or entry.bought_per_plan_gram is None:
                raise ValueError(
                    "Bought-basis price requires a food with a buying conversion factor."
                )
            expected_unit = "unit" if entry.buy_unit == "egg" else "kg"
            effective_unit = expected_unit if unit is None else unit
            if effective_unit != expected_unit:
                raise ValueError(
                    f"Bought-basis price for {entry.buy_name_en} must use unit '{expected_unit}'."
                )
            target_ids = [
                fid
                for fid in food_ids_for_buy_name(entry.buy_name_en)
                if (item := get_food_buying(fid)) is not None
                and item.bought_per_plan_gram is not None
            ]
            if cleaned_id not in target_ids:
                target_ids.append(cleaned_id)
            with self.ledger_transaction(immediate=True):
                self.conn.executemany(
                    "INSERT INTO food_price_overrides (food_id, price_egp, unit, basis, updated_at)"
                    " VALUES (?, ?, ?, ?, ?)"
                    " ON CONFLICT(food_id) DO UPDATE SET"
                    " price_egp = excluded.price_egp, unit = excluded.unit,"
                    " basis = excluded.basis, updated_at = excluded.updated_at",
                    [(fid, price, effective_unit, "bought", now) for fid in target_ids],
                )
            return {
                "food_id": cleaned_id,
                "price_egp": price,
                "unit": effective_unit,
                "basis": "bought",
                "updated_at": now,
            }

        effective_unit = "kg" if unit is None else unit
        if effective_unit not in PRICE_UNITS:
            raise ValueError("Unit must be 'kg' or 'unit'.")
        with self.ledger_transaction():
            self.conn.execute(
                "INSERT INTO food_price_overrides (food_id, price_egp, unit, basis, updated_at)"
                " VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT(food_id) DO UPDATE SET"
                " price_egp = excluded.price_egp, unit = excluded.unit,"
                " basis = excluded.basis, updated_at = excluded.updated_at",
                (cleaned_id, price, effective_unit, "plan", now),
            )
        return {
            "food_id": cleaned_id,
            "price_egp": price,
            "unit": effective_unit,
            "basis": "plan",
            "updated_at": now,
        }

    def delete_food_price_override(self, food_id: str) -> bool:
        cleaned_id = str(food_id)
        existing = self.get_food_price_override(cleaned_id)
        if existing is None:
            return False
        if existing.get("basis") == "bought":
            entry = get_food_buying(cleaned_id)
            target_ids = (
                list(food_ids_for_buy_name(entry.buy_name_en))
                if entry is not None
                else [cleaned_id]
            )
            if cleaned_id not in target_ids:
                target_ids.append(cleaned_id)
            placeholders = ",".join("?" for _ in target_ids)
            with self.ledger_transaction(immediate=True):
                self.conn.execute(
                    f"DELETE FROM food_price_overrides"
                    f" WHERE food_id IN ({placeholders}) AND basis = 'bought'",
                    tuple(target_ids),
                )
            return True
        with self.ledger_transaction():
            cursor = self.conn.execute(
                "DELETE FROM food_price_overrides WHERE food_id = ?", (cleaned_id,)
            )
            return cursor.rowcount == 1
