"""Read-time overlay for today-only Nutrition Food swaps (#1156).

Applies dated single-part replacements through ``core.food_swap.swap_day``
without writing to the ledger or mutating the plan's variant or payload.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from core.food_swap import swap_day, swap_details
from database.ledger.nutrition_meals import reviewed_staples
from database.ledger.nutrition_swap_foods import library_food, swap_allowed


def _overlay_today_swaps(
    ledger: Any,
    variant: dict[str, Any] | None,
    entry_date: date | str,
    day_type: str,
    *,
    check_restrictions: bool,
    exclude_part: tuple[str, str] | None = None,
) -> tuple[dict[str, Any] | None, bool]:
    """Build the overlaid variant without checking the doctor's protein limit."""
    if not variant or variant.get("status") != "ready":
        return variant, False
    rows = ledger.list_nutrition_today_swaps(entry_date, day_type)
    if not rows:
        return variant, False

    original_foods: dict[tuple[str, str], dict[str, Any]] = {
        (meal["slot"], food["role"]): food
        for meal in variant.get("meals", [])
        for food in meal.get("foods", [])
        if food.get("role")
    }
    restrictions = ledger.get_meal_setup()["restrictions"] if check_restrictions else None
    food_details = swap_details(
        reviewed_staples(ledger), restrictions or ledger.get_meal_setup()["restrictions"],
    )

    current = variant
    applied_originals: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        key = (row["slot"], row["role"])
        if exclude_part is not None and key == exclude_part:
            continue
        original = original_foods.get(key)
        if original is None or str(original["id"]) != str(row["original_food_id"]):
            continue
        replacement = row["food"]
        if check_restrictions:
            current_food = library_food(ledger, replacement["id"])
            if not swap_allowed(current_food, restrictions):
                continue
        try:
            current = swap_day(
                current,
                [{"slot": row["slot"], "role": row["role"], "food": replacement}],
                food_details=food_details,
            )
        except ValueError:
            continue
        applied_originals[key] = {
            "original_id": str(original["id"]),
            "original_name": original.get("name"),
            "original_arabic_name": original.get("arabic_name"),
        }

    if not applied_originals:
        return variant, False

    meals = [
        {
            **meal,
            "foods": [
                {**food, "today_swap": dict(applied_originals[(meal["slot"], food["role"])])}
                if (meal["slot"], food["role"]) in applied_originals
                else food
                for food in meal["foods"]
            ],
        }
        for meal in current["meals"]
    ]
    return {**current, "meals": meals}, True


def apply_today_swaps(
    ledger: Any,
    variant: dict[str, Any] | None,
    entry_date: date | str,
    day_type: str,
    *,
    check_restrictions: bool,
    exclude_part: tuple[str, str] | None = None,
) -> dict[str, Any] | None:
    """Apply dated one-day swaps, falling back to ``variant`` if today exceeds doctor protein."""
    overlaid, applied = _overlay_today_swaps(
        ledger,
        variant,
        entry_date,
        day_type,
        check_restrictions=check_restrictions,
        exclude_part=exclude_part,
    )
    if check_restrictions and applied:
        from service import nutrition as nutrition_service

        if nutrition_service.meals_exceed_doctor_protein(ledger, overlaid):
            return variant
    return overlaid


def today_swaps_exceed_doctor_protein(
    ledger: Any,
    variant: dict[str, Any] | None,
    entry_date: date | str,
    day_type: str,
    *,
    check_restrictions: bool = True,
    exclude_part: tuple[str, str] | None = None,
) -> bool:
    """True when applied today swaps (optionally excluding a part) exceed the doctor's protein limit."""
    overlaid, applied = _overlay_today_swaps(
        ledger,
        variant,
        entry_date,
        day_type,
        check_restrictions=check_restrictions,
        exclude_part=exclude_part,
    )
    if not applied:
        return False
    from service import nutrition as nutrition_service

    return nutrition_service.meals_exceed_doctor_protein(ledger, overlaid)
