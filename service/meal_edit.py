"""The Player changes, adds and deletes the foods of a planned meal (#1271).

The preview and the save build the day with the same code, so what the Player
checks is what is saved. Only the doctor's protein number and Food restrictions
refuse a change; the budget, animal protein and food limits are notes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from math import isfinite
from typing import Any

from core.meal_combinations import ANIMAL_PROTEIN_GROUPS, MAIN_SLOTS, food_groups
from core.meal_edit import PLANNED_MEAL_KEY, edited_meal, food_amounts, with_meals
from core.meal_generator import NUTRIENT_KEYS, _meal_food, meal_food_macros
from core.meal_setup import restriction_reasons
from database.ledger.nutrition_meals import _swaps, reviewed_staples
from database.ledger.nutrition_swap_foods import library_food, swap_allowed
from service import food_swaps, meal_rules, nutrition as nutrition_service
from service.food_swaps import FoodSwapError, FoodSwapPermissionError
from service.low_budget import lifter_has_pro
from service.meals import _save_player_meals
from service.today_swaps import apply_today_swaps
from utils.env_flags import env_flag

MEAL_EDIT_ENV = "MEAL_EDIT_ENABLED"
MIN_GRAMS = 1
MAX_GRAMS = 1000
MAX_FOODS = 12
SUGGESTED_FOODS = 40
DAY_TYPES = ("training_day", "rest_day")
_ROLES = ("protein", "carb", "vegetable_fat")


@dataclass(frozen=True)
class MealTarget:
    plan_version_id: int
    day_type: str
    slot: str


@dataclass(frozen=True)
class MealEdit:
    target: MealTarget
    scope: str
    #: ``(food_id, grams)`` for every food the meal should have.
    foods: tuple[tuple[str, float], ...]
    entry_date: date | None = None


def available(ledger: Any) -> bool:
    return env_flag(MEAL_EDIT_ENV, True) and lifter_has_pro(ledger)


def _require_available(ledger):
    if not env_flag(MEAL_EDIT_ENV, True):
        raise FoodSwapError("Meals aren't available yet.", "food_swap.meals_unavailable.v1")
    if not lifter_has_pro(ledger):
        raise FoodSwapPermissionError("Editing meals is part of Lifter Pro.", "meal_edit.pro_required.v1")


def _open_plan(ledger, target):
    """The Player's current plan state, or the reason this meal cannot be changed."""
    _require_available(ledger)
    if nutrition_service.targets_blocked(ledger):
        raise ValueError(nutrition_service.blocked_message(ledger, "en"))
    resolved = food_swaps._resolved_plan_state(ledger)
    state = resolved["state"]
    if state in ("coach", "no_plan"):
        raise FoodSwapPermissionError(
            "Food swaps require your own Nutrition plan and Nutrition authority.", "food_swap.not_own_plan.v1",
        )
    if state == "restrictions_changed":
        raise FoodSwapError(
            "Food restrictions or the Food library changed. Refresh meals and try again.",
            "food_swap.restrictions_or_library_changed.v1",
        )
    if state != "ready":
        raise FoodSwapError("Meals aren't available yet.", "food_swap.meals_unavailable.v1")
    if resolved["active"]["id"] != target.plan_version_id:
        raise FoodSwapError(
            "The Nutrition plan changed. Refresh meals and try again.", "food_swap.plan_changed.v1",
        )
    if _meal(resolved["variants"].get(target.day_type), target.slot) is None:
        raise FoodSwapError("Meals aren't available yet.", "food_swap.meals_unavailable.v1")
    return resolved


def _meal(variant, slot):
    return next((meal for meal in (variant or {}).get("meals", []) if meal["slot"] == slot), None)


def _food_view(food):
    return {
        "id": str(food["id"]), "name": food.get("name"), "arabic_name": food.get("arabic_name"),
        "grams": food["grams"], "macros": meal_food_macros(food),
    }


def read(ledger, target: MealTarget, today: date) -> dict[str, Any]:
    """The meal's foods for both choices, and the planned foods to put back."""
    with ledger.ledger_transaction():
        resolved = _open_plan(ledger, target)
        saved_day = resolved["variants"][target.day_type]
        saved = _meal(saved_day, target.slot)
        today_day = apply_today_swaps(ledger, saved_day, today, target.day_type, check_restrictions=True)
    planned = saved.get(PLANNED_MEAL_KEY) or saved
    return {
        "plan_version_id": target.plan_version_id, "day_type": target.day_type, "slot": target.slot,
        **{
            scope: {
                "foods": [_food_view(food) for food in meal["foods"]],
                "planned": [_food_view(food) for food in original["foods"]],
                "day_totals": day["totals"],
            }
            for scope, meal, original, day in (
                ("today", _meal(today_day, target.slot), saved, today_day),
                ("always", saved, planned, saved_day),
            )
        },
    }


def _has_nutrients(food) -> bool:
    values = [(food.get("nutrients") or {}).get(key) for key in NUTRIENT_KEYS]
    return all(value is not None and isfinite(value) and value >= 0 for value in values)


def _foods(ledger, wanted, meal, others, restrictions):
    """The meal's new foods: those it already has keep their place in the plan, the rest are checked."""
    ids = [food_id for food_id, _grams in wanted]
    if not wanted or len(wanted) > MAX_FOODS or len(set(ids)) != len(ids):
        raise ValueError("A meal needs from 1 to 12 different foods.")
    if any(not MIN_GRAMS <= grams <= MAX_GRAMS for _food_id, grams in wanted):
        raise ValueError("This amount is outside the allowed range.")
    current = {str(food["id"]): food for food in meal["foods"]}
    earlier = {str(food["id"]): food for other in others for food in other["foods"]}
    roles = {current[food_id].get("role") for food_id in ids if food_id in current}
    foods = []
    for food_id, grams in wanted:
        known = current.get(food_id) or earlier.get(food_id)
        if known is None:
            food = library_food(ledger, food_id)
            if not swap_allowed(food, restrictions) or not _has_nutrients(food):
                raise FoodSwapError(
                    "This food is restricted, hidden, or is not a reviewed Staple food.",
                    "food_swap.food_not_allowed.v1",
                )
            foods.append(_meal_food({**food, "role": "", "swapped": True}, grams))
            continue
        # A side added by a swap is the Player's own food from now on.
        kept = {key: value for key, value in known.items() if key not in ("added", "today_swap")}
        if known.get("added"):
            kept["swapped"] = True
        if food_id not in current:
            if kept.get("role") in roles:
                kept = {**kept, "role": "", "swapped": True}
            roles.add(kept.get("role"))
        foods.append({**kept, "grams": grams})
    return foods


def _always(ledger, resolved, edit):
    """Every day type whose meal is the same one, with the new foods."""
    slot, before = edit.target.slot, resolved["variants"]
    shown = food_amounts(_meal(before[edit.target.day_type], slot)["foods"])
    after = dict(before)
    day_types = []
    for day_type, variant in before.items():
        meal = _meal(variant, slot)
        if meal is None or food_amounts(meal["foods"]) != shown:
            continue
        planned = meal.get(PLANNED_MEAL_KEY) or meal
        if food_amounts(planned["foods"]) == _wanted_amounts(edit):
            changed = planned
        else:
            foods = _foods(ledger, edit.foods, meal, [planned], resolved["restrictions"])
            changed = {**edited_meal(meal, foods), PLANNED_MEAL_KEY: planned}
        after[day_type] = with_meals(variant, {slot: changed})
        day_types.append(day_type)
    return {day: before[day] for day in day_types}, {day: after[day] for day in day_types}


def _today(ledger, resolved, edit, today):
    """Today's meals before and after; swaps made today for other meals stay."""
    target = edit.target
    if edit.entry_date != today:
        raise FoodSwapError("Today's swap can only be made for today.", "food_swap.only_for_today.v1")
    if target.day_type != nutrition_service.day_type_for_day(ledger, today):
        raise FoodSwapError(
            "The day type changed. Refresh meals and try again.", "food_swap.day_type_changed.v1",
        )
    saved_day = resolved["variants"][target.day_type]
    before = apply_today_swaps(ledger, saved_day, today, target.day_type, check_restrictions=True)
    saved, meal = _meal(saved_day, target.slot), _meal(before, target.slot)
    if food_amounts(saved["foods"]) == _wanted_amounts(edit):
        changed = saved
    else:
        foods = _foods(ledger, edit.foods, meal, [saved], resolved["restrictions"])
        # Without a role: a meal the Player changed for today is changed again here, not swapped.
        changed = edited_meal(meal, [{**food, "role": "", "swapped": True} for food in foods])
    return {target.day_type: before}, {target.day_type: with_meals(before, {target.slot: changed})}


def _wanted_amounts(edit):
    return food_amounts({"id": food_id, "grams": grams} for food_id, grams in edit.foods)


def _changed_days(ledger, resolved, edit, today):
    if edit.scope == "today":
        return _today(ledger, resolved, edit, today)
    return _always(ledger, resolved, edit)


def _over_protein(ledger, before, after):
    """The number the day would pass, or None when the change may be saved."""
    cap = food_swaps._player_protein_cap(ledger)
    exceeds, _grams = food_swaps._variants_exceed_protein_cap(before, after, cap)
    doctor = nutrition_service.failure_doctor_protein_limit(ledger)
    over_doctor = any(nutrition_service.meals_exceed_doctor_protein(ledger, day) for day in after.values())
    if not exceeds and not over_doctor:
        return None
    return {
        "state": "protein_limit",
        "limit_g": doctor if doctor is not None else cap,
        "from_doctor": doctor is not None,
        "protein_g": round(max(float(day["totals"]["protein_g"]) for day in after.values())),
    }


def _food_changes(before, after):
    old, new = ({str(food["id"]): food for food in meal["foods"]} for meal in (before, after))
    changes = []
    for food_id in dict.fromkeys([*old, *new]):
        was, now = old.get(food_id), new.get(food_id)
        if was and now and abs(float(was["grams"]) - float(now["grams"])) < 0.01:
            continue
        food = now or was
        changes.append({
            "id": food_id, "name": food.get("name"), "arabic_name": food.get("arabic_name"),
            "grams_before": was["grams"] if was else None, "grams_after": now["grams"] if now else None,
        })
    return changes


def _cost(ledger, store, resolved, edit, before, after):
    """The week's food cost before and after, and new foods without a price."""
    from service import food_budget

    planned = food_budget.weekly_food_cost(
        ledger, store, active=resolved["active"],
        payload={**resolved["payload"], "variants": resolved["variants"]},
    )
    old, new = (_meal(next(iter(days.values())), edit.target.slot)["foods"] for days in (before, after))
    known = {str(food["id"]) for food in old}
    prices = food_budget.resolved_prices(ledger, store, [food["id"] for food in new])
    unpriced = [
        {"name": food.get("name"), "arabic_name": food.get("arabic_name")}
        for food in new if str(food["id"]) not in known and prices.get(str(food["id"])) is None
    ]
    if planned.get("state") != "ready":
        return None, unpriced
    weights = (
        {edit.target.day_type: 1} if edit.scope == "today"
        else {"training_day": planned["training_days"], "rest_day": planned["rest_days"]}
    )

    def week(days):
        return planned["weekly"] + sum(
            weights[day_type] * (
                food_budget._variant_cost(ledger, store, day)[0]
                - food_budget._variant_cost(ledger, store, resolved["variants"][day_type])[0]
            )
            for day_type, day in days.items()
        )

    return {"before": round(week(before), 2), "after": round(week(after), 2)}, unpriced


def _loses_animal_protein(ledger, slot, before, after):
    rules = meal_rules.rules_for(ledger, reviewed_staples(ledger))
    if rules is None or slot not in MAIN_SLOTS:
        return False

    def has_animal(meal):
        return any(food_groups(rules, food) & ANIMAL_PROTEIN_GROUPS for food in meal["foods"])

    return has_animal(before) and not has_animal(after)


def preview(ledger, store, edit: MealEdit, today: date) -> dict[str, Any]:
    """What the change does to the meal, the day and the week's cost. Nothing is saved."""
    with ledger.ledger_transaction():
        resolved = _open_plan(ledger, edit.target)
        before, after = _changed_days(ledger, resolved, edit, today)
        slot, day_type = edit.target.slot, edit.target.day_type
        old, new = _meal(before[day_type], slot), _meal(after[day_type], slot)
        result = {
            "state": "ready",
            "day_types": list(after),
            "changes": _food_changes(old, new),
            "day": {
                side: {key: round(float(day["totals"][key])) for key in ("calories", "protein_g")}
                for side, day in (("before", before[day_type]), ("after", after[day_type]))
            },
        }
        refused = _over_protein(ledger, before, after)
        if refused is not None:
            return {**result, **refused}
        cost, unpriced = _cost(ledger, store, resolved, edit, before, after)
        budget = ledger.get_nutrition_budget()["weekly_budget_egp"]
        over = (
            round(cost["after"] - budget)
            if cost and budget is not None and cost["after"] > max(budget, cost["before"]) else 0
        )
        weights, sex, conditions = meal_rules.player_limit_context(ledger)
        today_only = edit.scope == "today"
        warnings = meal_rules.limit_warnings_for_change(
            before if today_only else {**resolved["variants"], **before},
            after if today_only else {**resolved["variants"], **after},
            {day_type: 1} if today_only else weights, sex, conditions, per_day_only=today_only,
        )
        return {
            **result, "cost": cost, "unpriced": unpriced,
            "weekly_budget": budget, "over_budget": over or None,
            "no_animal_protein": _loses_animal_protein(ledger, slot, old, new),
            "limit_warnings": warnings,
        }


def save(ledger, edit: MealEdit, today: date) -> dict[str, Any]:
    """Save what the Player checked, on the plan they were shown."""
    target = edit.target
    with ledger.ledger_transaction(immediate=True):
        resolved = _open_plan(ledger, target)
        before, after = _changed_days(ledger, resolved, edit, today)
        if _over_protein(ledger, before, after) is not None:
            raise FoodSwapError(food_swaps.DOCTOR_PROTEIN_LIMIT_MESSAGE, "food_swap.doctor_protein_limit.v1")
        version_id = target.plan_version_id
        if edit.scope == "always":
            variants = {**resolved["variants"], **after}
            payload = {
                **resolved["payload"], "variants": variants,
                "swaps": {
                    **(resolved["payload"].get("swaps") or {}),
                    **{day_type: _swaps(day) for day_type, day in after.items()},
                },
            }
            version_id = _save_player_meals(ledger, resolved["active"], payload)
        for day_type in after:
            ledger.delete_nutrition_today_meal(today, day_type, target.slot)
            for role in _ROLES:
                ledger.delete_nutrition_today_swap(today, day_type, target.slot, role)
        if edit.scope == "today":
            planned = food_amounts(_meal(resolved["variants"][target.day_type], target.slot)["foods"])
            if planned != _wanted_amounts(edit):
                ledger.save_nutrition_today_meal(
                    today, target.day_type, target.slot, planned,
                    _meal(after[target.day_type], target.slot)["foods"],
                )
    return {"plan_version_id": version_id}


def foods_to_add(ledger, store, query: str) -> list[dict[str, Any]]:
    """Foods this Player may eat, with their price; common foods before anything is typed."""
    from service.food_budget import food_cost, resolved_prices

    _require_available(ledger)
    restrictions = ledger.get_meal_setup()["restrictions"]
    if query.strip():
        found = [food for food in store.search_food_library(query) if swap_allowed(food, restrictions)]
    else:
        found = [
            food for food in reviewed_staples(ledger) if not restriction_reasons(food, restrictions)
        ][:SUGGESTED_FOODS]
    found = [food for food in found if _has_nutrients(food)]
    prices = resolved_prices(ledger, store, [food["id"] for food in found])
    return [
        {
            "food": food,
            "cost_per_100g": (
                food_cost(100, prices[str(food["id"])], food.get("portion_grams"))
                if prices.get(str(food["id"])) else None
            ),
        }
        for food in found
    ]
