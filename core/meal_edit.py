"""A planned meal with the Player's own foods and grams (#1271)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from core.food_swap import _build_swap_base
from core.meal_generator import TARGET_KEYS, day_gap_note, meal_target_deviation, meal_totals

#: Under this key an edited meal keeps the planned meal it replaced, so it can be put back.
PLANNED_MEAL_KEY = "planned_meal"


def food_amounts(foods: Iterable[Mapping[str, Any]]) -> list[tuple[str, float]]:
    """The foods and grams of a meal, in an order two equal meals share."""
    return sorted((str(food["id"]), round(float(food["grams"]), 2)) for food in foods)


def edited_meal(meal: Mapping[str, Any], foods: list[dict[str, Any]]) -> dict[str, Any]:
    """``meal`` with ``foods``; a later swap is balanced against these amounts."""
    totals = meal_totals(foods)
    return {
        **meal, "foods": foods, "totals": totals,
        "target_deviation": meal_target_deviation(totals, meal.get("targets", {})),
        "swap_base": {**_build_swap_base({"foods": foods}), "totals": totals},
    }


def with_meals(variant: Mapping[str, Any], changed: Mapping[str, dict[str, Any]]) -> dict[str, Any]:
    """The day with the meals of ``changed`` (by slot) and its totals worked out again."""
    meals = [changed.get(meal["slot"], meal) for meal in variant["meals"]]
    totals = {key: sum(meal["totals"][key] for meal in meals) for key in TARGET_KEYS}
    targets = {key: sum(meal["targets"][key] for meal in meals) for key in TARGET_KEYS}
    return {**variant, "meals": meals, "totals": totals, "gap_note": day_gap_note(totals, targets)}


def as_planned(variants: Mapping[str, Any] | None) -> dict[str, Any]:
    """The days as MAYOS planned them: each meal the Player changed for good is put back."""
    days = {}
    for day_type, variant in (variants or {}).items():
        planned = {
            meal["slot"]: meal[PLANNED_MEAL_KEY]
            for meal in (variant or {}).get("meals") or () if meal.get(PLANNED_MEAL_KEY)
        }
        days[day_type] = with_meals(variant, planned) if planned else variant
    return days


def has_own_meals(payload: Mapping[str, Any] | None) -> bool:
    """True when the plan holds a meal the Player changed for good."""
    return any(
        PLANNED_MEAL_KEY in meal
        for variant in ((payload or {}).get("variants") or {}).values()
        for meal in (variant or {}).get("meals") or ()
    )
