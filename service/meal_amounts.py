"""The Player's own grams for a planned meal, set in chat (#1265).

The preview and the save build the meals with the same code, so what the Player
says yes to is what is saved. The model never picks a food or an amount.
"""

from __future__ import annotations

import copy
import os
from typing import Any

from core.food_swap import set_day_amounts
from core.meal_combinations import never_at_breakfast
from database.ledger.nutrition_meals import _swaps, reviewed_staples
from database.ledger.nutrition_swap_foods import library_food, swap_allowed
from service import food_swaps, meal_rules, nutrition as nutrition_service
from service.meals import _save_player_meals
from service.weight_history import player_local_date

MIN_GRAMS = 5
MAX_GRAMS = 1000


def feature_enabled() -> bool:
    """Default-on switch, so own amounts can be turned off without a release."""
    return os.getenv("PLAYER_MEAL_AMOUNTS_ENABLED", "1").strip().lower() not in {"0", "false", "off", "no"}


def _replacement(ledger, variant, change, restrictions, rules, staples, setup):
    """The new food for a part, checked like a food swap."""
    food = library_food(ledger, str(change["food_id"]))
    if not swap_allowed(food, restrictions):
        raise ValueError("This food is restricted, hidden, or is not a reviewed Staple food.")
    if never_at_breakfast(food, change["slot"]):
        raise meal_rules.NotForBreakfastError()
    if rules is not None and not variant.get("animal_protein_relaxed"):
        slot = change["slot"]
        meal = next(meal for meal in variant["meals"] if meal["slot"] == slot)
        mode = meal_rules.animal_protein_mode_for(
            ledger, slot, setup=setup, restrictions=restrictions, staples=staples, rules=rules,
        )
        mode = meal_rules.animal_mode_in_variant(
            ledger, variant, slot, mode, setup=setup, staples=staples, rules=rules,
        )
        if meal_rules.swap_breaks_animal_rule(rules, meal, change["role"], food, mode, allow_ungrouped=True):
            raise meal_rules.AnimalRuleSwapError(slot, mode, one_meal=bool(variant.get("one_animal_meal")))
    return food


def _with_amounts(ledger, resolved, changes):
    """The payload with ``changes``; each is day_type, slot, role, old_id, food_id and grams."""
    payload = copy.deepcopy(resolved["payload"])
    variants = copy.deepcopy(resolved["variants"])
    staples = reviewed_staples(ledger)
    rules = meal_rules.rules_for(ledger, staples)
    setup = ledger.get_meal_setup()
    for day_type in dict.fromkeys(change["day_type"] for change in changes):
        variant = variants[day_type]
        day_changes = []
        for change in changes:
            if change["day_type"] != day_type:
                continue
            if not MIN_GRAMS <= float(change["grams"]) <= MAX_GRAMS:
                raise ValueError("This amount is outside the allowed range.")
            food = None
            if str(change["food_id"]) != str(change["old_id"]):
                food = _replacement(ledger, variant, change, resolved["restrictions"], rules, staples, setup)
            day_changes.append({**change, "food": food})
        variants[day_type] = set_day_amounts(variant, day_changes)
        payload.setdefault("swaps", {})[day_type] = _swaps(variants[day_type])
    payload["variants"] = variants
    return payload


def _checked(ledger, resolved, changes):
    """``(payload, None)``, or ``(None, refusal)`` with the reason nothing can be saved."""
    try:
        payload = _with_amounts(ledger, resolved, changes)
    except meal_rules.MealRuleSwapError as exc:
        return None, {
            "state": "invalid", "reason": "animal_rule",
            "error": exc.message("en"), "error_ar": exc.message("ar"),
        }
    except (ValueError, StopIteration) as exc:
        return None, {"state": "invalid", "error": str(exc)}
    before, after = resolved["variants"], payload["variants"]
    cap = food_swaps._player_protein_cap(ledger)
    exceeds, _grams = food_swaps._variants_exceed_protein_cap(before, after, cap)
    if exceeds or any(nutrition_service.meals_exceed_doctor_protein(ledger, day) for day in after.values()):
        return None, {"state": "protein_cap", "cap_g": cap}
    return payload, None


def _meal_changes(before, after, changes):
    found = []
    for change in changes:
        old, new = (
            next(
                food
                for meal in variants[change["day_type"]]["meals"] if meal["slot"] == change["slot"]
                for food in meal["foods"]
                if food.get("role") == change["role"] and str(food["id"]) == str(change[key])
            )
            for variants, key in ((before, "old_id"), (after, "food_id"))
        )
        found.append({
            "day_type": change["day_type"], "slot": change["slot"], "role": change["role"],
            **{
                f"{side}_{field}": food.get(field)
                for side, food in (("old", old), ("new", new))
                for field in ("id", "name", "arabic_name", "grams")
            },
        })
    return found


def preview(ledger, store, changes) -> dict[str, Any]:
    """What the amounts change, in the shape of a food swap preview."""
    from service import food_budget

    resolved = food_swaps._resolved_plan_state(ledger)
    if resolved["state"] != "ready":
        return {"state": resolved["state"]}
    payload, refusal = _checked(ledger, resolved, changes)
    if refusal is not None:
        return refusal
    before, after = resolved["variants"], payload["variants"]
    meal_changes = _meal_changes(before, after, changes)
    day_types = list(dict.fromkeys(change["day_type"] for change in changes))
    before_cost, after_cost = (
        food_budget.weekly_food_cost(ledger, store, active=resolved["active"], payload=week)
        for week in ({**resolved["payload"], "variants": before}, payload)
    )
    names = {
        str(change[f"{side}_id"]): {
            "id": change[f"{side}_id"], "name": change[f"{side}_name"], "arabic_name": change[f"{side}_arabic_name"],
        }
        for change in meal_changes for side in ("old", "new")
    }
    prices = food_budget.resolved_prices(ledger, store, list(names))
    unpriced = [food for food_id, food in names.items() if prices.get(food_id) is None]
    warnings = []
    if meal_rules.rules_for(ledger) is not None:
        warnings = meal_rules.limit_warnings_for_change(before, after, *meal_rules.player_limit_context(ledger))
    return {
        "state": "ready",
        "kind": "amounts",
        "plan_id": resolved["active"]["id"],
        "day_types": day_types,
        "meal_changes": meal_changes,
        "day_totals": food_swaps._day_totals_change(before, after, day_types),
        "gap_notes": {day: after[day]["gap_note"] for day in day_types if after[day].get("gap_note")},
        "before_weekly": before_cost.get("weekly"),
        "after_weekly": after_cost.get("weekly"),
        "missing_prices": unpriced,
        "cost_delta_available": not unpriced and before_cost.get("state") == after_cost.get("state") == "ready",
        "limit_warnings": warnings,
    }


def apply(ledger, plan_version_id, changes) -> dict[str, Any]:
    """Save the amounts the Player said yes to, on the plan they were shown."""
    with ledger.ledger_transaction(immediate=True):
        resolved = food_swaps._resolved_plan_state(ledger)
        if resolved["state"] != "ready":
            return {"state": resolved["state"]}
        if str(resolved["active"]["id"]) != str(plan_version_id):
            return {"state": "stale"}
        payload, refusal = _checked(ledger, resolved, changes)
        if refusal is not None:
            return refusal
        version_id = _save_player_meals(ledger, resolved["active"], payload)
        today = player_local_date(ledger, str(ledger.ledger_id))
        for change in changes:
            ledger.delete_nutrition_today_swap(today, change["day_type"], change["slot"], change["role"])
    return {"state": "applied", "plan_version_id": version_id}
