"""The food profile: one food's nutrition, portions, roles, allergens and price (#999).

Read-only. A library food comes from the catalog; a personal food comes from
the Player's own Training ledger. The price resolves the same way the weekly
cost does (#978): the Player's own price first, then the MAYOS list.
"""

from __future__ import annotations

from typing import Any

from core.meal_setup import restriction_reasons
from service.food_budget import resolved_prices, shown_price


class FoodProfileNotFound(LookupError):
    """No visible library food or personal food has this id."""


def _roles(food: dict[str, Any]) -> list[str]:
    """Staple roles folded to the three parts a Player sees: protein, carb, fat."""
    parts = []
    for role in food.get("staple_roles") or []:
        text = str(role)
        part = ("protein" if text.endswith("protein")
                else "carb" if text.endswith("carb")
                else "fat" if text.endswith("vegetable_fat")
                else None)
        if part and part not in parts:
            parts.append(part)
    return parts


def profile(db: Any, ledger: Any, food_id: str) -> dict[str, Any]:
    food = db.get_food_library_food(food_id)
    if food is None:
        food = ledger.get_personal_food(food_id)
    if food is None:
        raise FoodProfileNotFound("This food isn't in the Food library.")
    restrictions = ledger.get_meal_setup()["restrictions"]
    price = shown_price(
        str(food_id), resolved_prices(ledger, db, [food_id]).get(str(food_id))
    )
    return {
        "food": {**food, "restriction_reasons": restriction_reasons(food, restrictions)},
        "parts": _roles(food),
        "allergens": list(food.get("allergens") or []),
        "portions": [
            {"label": str(portion.get("label") or ""), "grams": portion.get("grams")}
            for portion in food.get("portions") or []
            if portion.get("label") and portion.get("grams")
        ],
        "price": price,
    }
