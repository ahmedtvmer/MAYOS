"""Permanent Player-authored Food swaps; Food log writes never enter this path."""

import copy
import json
from dataclasses import dataclass
from datetime import date

from core.food_search import food_match_rank, normalize_food_query
from core.food_swap import (
    adjusted_foods,
    meal_gap,
    meal_reference_totals,
    prepare_meal_balancer,
    swap_day,
    swap_details,
    swap_meal,
    swap_role_fits,
)
from core.meal_combinations import never_at_breakfast
from core.meal_generator import role_matches
from core.meal_limits import (
    MAX_ORGAN_MEAT_DAYS_PER_WEEK,
    MAX_ORGAN_MEAT_MEALS_PER_DAY,
    is_fried,
    is_liver,
    is_organ_meat,
)
from core.meal_setup import restriction_reasons
from database.ledger.nutrition_meals import (
    _swaps,
    generate_variants,
    meal_switch_enabled,
    meals_still_allowed,
    resolve_variant,
    reviewed_staples,
)
from database.ledger.nutrition_swap_foods import library_food, swap_allowed
from service import meal_rules, nutrition as nutrition_service
from service.meals import _save_player_meals
from service.today_swaps import apply_today_swaps, today_swaps_exceed_doctor_protein
from service.weight_history import player_local_date


SWAP_PART_MESSAGES = {
    "protein": "Swap a protein for another protein.",
    "carb": "Swap a carb for another carb.",
    "vegetable_fat": "Swap a vegetable or fat for another vegetable or fat.",
}
DOCTOR_PROTEIN_LIMIT_MESSAGE = (
    "This food would take the day over your doctor's protein limit. Choose a different food."
)


class FoodSwapError(ValueError):
    """Refused swap carrying a stable structured message code (#1191)."""

    def __init__(self, message: str, message_code: str) -> None:
        self.message_code = message_code
        super().__init__(message)


class FoodSwapPermissionError(PermissionError):
    """Forbidden swap carrying a stable structured message code (#1191)."""

    def __init__(self, message: str, message_code: str) -> None:
        self.message_code = message_code
        super().__init__(message)


@dataclass(frozen=True)
class SwapTarget:
    plan_version_id: int
    day_type: str
    slot: str
    role: str


@dataclass(frozen=True)
class SwapCommand:
    target: SwapTarget
    food_id: str


@dataclass(frozen=True)
class TodaySwapCommand:
    target: SwapTarget
    food_id: str
    entry_date: date


def _context(ledger, target):
    from service import nutrition as nutrition_service

    if nutrition_service.targets_blocked(ledger) or nutrition_service.plan_exceeds_doctor_protein(ledger):
        raise ValueError(nutrition_service.blocked_message(ledger, "en"))
    active = ledger.get_active_nutrition_plan()
    if active is None or active["author"] != "Player":
        raise FoodSwapPermissionError(
            "Food swaps require your own Nutrition plan and Nutrition authority.",
            "food_swap.not_own_plan.v1",
        )
    if active["id"] != target.plan_version_id:
        raise FoodSwapError(
            "The Nutrition plan changed. Refresh meals and try again.",
            "food_swap.plan_changed.v1",
        )
    payload = json.loads(active["meals_json"]) if active["meals_json"] else None
    if not meal_switch_enabled(ledger, active, payload):
        raise FoodSwapError("Meals aren't available yet.", "food_swap.meals_unavailable.v1")
    if not payload or not payload.get("enabled"):
        payload = generate_variants(
            ledger,
            json.loads(active["targets_json"]),
            payload or {},
        )
    variant = resolve_variant(ledger, active, payload, target.day_type)
    if variant.get("status") != "ready":
        raise FoodSwapError("Meals aren't available yet.", "food_swap.meals_unavailable.v1")
    payload.setdefault("variants", {})[target.day_type] = variant
    meal = _target_meal(variant, target)
    if not meals_still_allowed(ledger, variant["meals"]):
        raise FoodSwapError(
            "Food restrictions or the Food library changed. Refresh meals and try again.",
            "food_swap.restrictions_or_library_changed.v1",
        )
    return active, payload, meal


def _has_part(variant, slot, role):
    return any(
        food.get("role") == role
        for meal in variant.get("meals", []) if meal["slot"] == slot
        for food in meal["foods"]
    )


def _target_meal(variant, target):
    if target.role not in SWAP_PART_MESSAGES:
        raise ValueError("This food cannot be swapped.")
    meal = next((meal for meal in variant.get("meals", []) if meal["slot"] == target.slot), None)
    if meal is None or not any(food["role"] == target.role for food in meal["foods"]):
        raise ValueError("This food or Meal slot is unavailable.")
    return meal


def suggested_staples_for_part(
    staples, slot, role, exclude_id, restrictions, *, allow_disliked=False
):
    """Reviewed Staple foods that may be suggested for ``(slot, role)``."""
    return [
        food for food in staples
        if str(food["id"]) != str(exclude_id)
        and not is_fried(food)
        and role_matches(food, slot, role)
        and swap_allowed(food, restrictions)
        and (allow_disliked or not restriction_reasons(food, restrictions))
    ]


def _next_staples(staples, meal, role, restrictions):
    current = next(food["id"] for food in meal["foods"] if food["role"] == role)
    ordered = [food for food in staples if role_matches(food, meal["slot"], role)]
    index = next((index for index, food in enumerate(ordered) if food["id"] == current), -1)
    rotated = ordered[index + 1:] + ordered[:index + 1]
    return suggested_staples_for_part(rotated, meal["slot"], role, current, restrictions)


def _variants_exceed_doctor_protein(ledger, variants):
    from service import nutrition as nutrition_service

    return any(
        variant.get("status") == "ready"
        and nutrition_service.meals_exceed_doctor_protein(ledger, variant)
        for variant in variants.values()
    )


def _candidate_exceeds_doctor_protein(
    ledger, variants, slot, role, food, preview, target_day_type, *, food_details=None,
):
    from service import nutrition as nutrition_service

    for day_type, variant in variants.items():
        if variant.get("status") != "ready":
            continue
        day_meal = next((m for m in variant.get("meals", []) if m["slot"] == slot), None)
        if day_meal is None:
            continue
        if day_type == target_day_type:
            swapped_meal = preview
        else:
            try:
                swapped_meal = swap_meal(day_meal, role, food, food_details=food_details)
            except ValueError:
                return True
        day_protein = float((variant.get("totals") or {}).get("protein_g") or 0.0)
        old_meal_protein = float((day_meal.get("totals") or {}).get("protein_g") or 0.0)
        new_meal_protein = float((swapped_meal.get("totals") or {}).get("protein_g") or 0.0)
        after_variant = {"status": "ready", "totals": {"protein_g": day_protein - old_meal_protein + new_meal_protein}}
        if nutrition_service.meals_exceed_doctor_protein(ledger, after_variant):
            return True
    return False


def _candidate(
    food, meal, role, restrictions, *, ledger=None, variants=None, target_day_type=None,
    limit_warning=None, food_details=None, balancer=None,
):
    reasons = restriction_reasons(food, restrictions)
    preview = None
    if swap_allowed(food, restrictions):
        try:
            preview = swap_meal(meal, role, food, food_details=food_details, balancer=balancer)
        except ValueError:
            # Incomplete catalog nutrients are visible in search but cannot
            # produce a safe, finite portion preview or a plan snapshot.
            pass
    if (preview is not None and variants
            and _candidate_exceeds_doctor_protein(
                ledger, variants, meal["slot"], role, food, preview, target_day_type,
                food_details=food_details,
            )):
        preview = None
    portion = next((food for food in preview["foods"] if food["role"] == role), None) if preview else None
    return {
        "food": {**food, "restriction_reasons": reasons},
        "allowed": preview is not None,
        "grams": portion["grams"] if portion else None,
        "totals": preview["totals"] if preview else None,
        "adjusted_foods": adjusted_foods(meal, preview, role) if preview is not None else [],
        "meal_gap": meal_gap(preview["totals"], meal_reference_totals(meal)) if preview is not None else None,
        "limit_warning": limit_warning,
        "_preview": preview,
    }


def _fits_all_variants(
    rules, variants, slot, role, food, *, setup=None, animal_mode="off",
    ledger=None, staples=None,
):
    vegetarian = meal_rules.vegetarian_combos_allowed(setup)
    for day_type, variant in variants.items():
        if variant.get("status") != "ready":
            continue
        day_meal = next((m for m in variant.get("meals", []) if m["slot"] == slot), None)
        if day_meal is None or not any(f.get("role") == role for f in day_meal.get("foods", [])):
            continue
        effective_mode = meal_rules.animal_mode_in_variant(
            ledger, variant, slot, animal_mode, setup=setup, staples=staples, rules=rules,
        )
        bt_kind = (
            meal_rules.before_training_kind_for(
                setup, day_type, slot,
                ledger=ledger, staples=staples, rules=rules, animal_mode=effective_mode,
            )
            if setup
            else None
        )
        if not meal_rules.suggestion_fits(
            rules, day_meal, role, food,
            before_training_kind=bt_kind,
            vegetarian=vegetarian,
            animal_mode=effective_mode,
        ):
            return False
    return True


def candidates(db, ledger, target, query, *, scope="always", today=None):
    from service import nutrition as nutrition_service

    with ledger.ledger_transaction():
        active, payload, meal = _context(ledger, target)
        all_staples = reviewed_staples(ledger)
        rules = meal_rules.rules_for(ledger, all_staples)
        check_variants = payload["variants"]
        rule_variants = payload["variants"]
        if scope == "today":
            entry_date = today or player_local_date(ledger, str(ledger.ledger_id))
            overlaid = apply_today_swaps(
                ledger,
                payload["variants"][target.day_type],
                entry_date,
                target.day_type,
                check_restrictions=True,
                exclude_part=(target.slot, target.role),
            )
            meal = _target_meal(overlaid, target)
            check_variants = {target.day_type: overlaid}
            rule_variants = {target.day_type: overlaid}
            rule_day_weights = {target.day_type: 1}
            _w, sex, conditions = meal_rules.player_limit_context(ledger)
            per_day_only = True
        else:
            if rules is not None:
                rule_variants = dict(payload["variants"])
                for day_type in payload.get("generation_requests") or ():
                    if day_type not in rule_variants:
                        resolved = resolve_variant(ledger, active, payload, day_type)
                        if resolved.get("status") == "ready":
                            rule_variants[day_type] = resolved
                rule_variants = {
                    dt: v for dt, v in rule_variants.items() if v.get("status") == "ready"
                }
                rule_day_weights, sex, conditions = meal_rules.player_limit_context(ledger)
            else:
                rule_day_weights, sex, conditions = {}, None, ()
            per_day_only = False

        if nutrition_service.failure_doctor_protein_limit(ledger) is None:
            check_variants = None
        setup = ledger.get_meal_setup()
        restrictions = setup["restrictions"]
        animal_mode = (
            meal_rules.animal_protein_mode_for(
                ledger, target.slot, setup=setup, staples=all_staples, rules=rules,
            )
            if rules is not None
            else "off"
        )

        raw_staples = _next_staples(all_staples, meal, target.role, restrictions)
        if rules is not None:
            raw_staples = [
                food for food in raw_staples
                if _fits_all_variants(
                    rules, rule_variants, target.slot, target.role, food,
                    setup=setup, animal_mode=animal_mode,
                    ledger=ledger, staples=all_staples,
                )
            ]

        food_details = swap_details(all_staples, restrictions)
        balancer = prepare_meal_balancer(meal, target.role, food_details)

        staples = []
        for food in raw_staples:
            option = _candidate(
                food, meal, target.role, restrictions,
                ledger=ledger, variants=check_variants, target_day_type=target.day_type,
                food_details=food_details, balancer=balancer,
            )
            preview = option.pop("_preview")
            if not option["allowed"]:
                continue
            if rules is not None:
                after_variants = meal_rules.swapped_variants_for_check(
                    rule_variants, target.slot, target.role, food,
                    precomputed={target.day_type: preview} if preview is not None else None,
                    food_details=food_details,
                )
                if after_variants is None:
                    continue
                warnings = meal_rules.limit_warnings_for_change(
                    rule_variants, after_variants, rule_day_weights, sex, conditions,
                    per_day_only=per_day_only,
                )
                if warnings:
                    continue
            staples.append(option)
        # Foods that keep the meal close come first, in their usual order; then the smallest gap (#1220).
        staples.sort(key=lambda option: abs(option["meal_gap"]["calories"]) + 4 * max(
            abs(value) for key, value in option["meal_gap"].items() if key != "calories"
        ) if option["meal_gap"] else 0)

        current = next(food["id"] for food in meal["foods"] if food["role"] == target.role)
        searched = db.search_food_library(query) if query.strip() else []
        search = []
        for food in searched:
            if food["id"] == current or not swap_role_fits(food, target.role, target.slot):
                continue
            option = _candidate(
                food, meal, target.role, restrictions,
                ledger=ledger, variants=check_variants, target_day_type=target.day_type,
                food_details=food_details, balancer=balancer,
            )
            preview = option.pop("_preview")
            if rules is not None and option["allowed"] and animal_mode not in ("off", "plant_fallback"):
                for variant in rule_variants.values():
                    if variant.get("status") != "ready" or variant.get("animal_protein_relaxed"):
                        continue
                    day_meal = next((m for m in variant.get("meals", []) if m["slot"] == target.slot), None)
                    if day_meal is None:
                        continue
                    if meal_rules.swap_breaks_animal_rule(
                        rules, day_meal, target.role, food,
                        meal_rules.animal_mode_in_variant(
                            ledger, variant, target.slot, animal_mode,
                            setup=setup, staples=all_staples, rules=rules,
                        ),
                        allow_ungrouped=True,
                    ):
                        option["allowed"] = False
                        option["grams"] = None
                        option["totals"] = None
                        option["adjusted_foods"] = []
                        option["meal_gap"] = None
                        preview = None
                        break
            if rules is not None and option["allowed"] and preview is not None:
                after_variants = meal_rules.swapped_variants_for_check(
                    rule_variants, target.slot, target.role, food,
                    precomputed={target.day_type: preview},
                    food_details=food_details,
                )
                if after_variants is not None:
                    warnings = meal_rules.limit_warnings_for_change(
                        rule_variants, after_variants, rule_day_weights, sex, conditions,
                        per_day_only=per_day_only,
                    )
                    option["limit_warning"] = warnings[0] if warnings else None
            search.append(option)
    # Each option carries its displayed price, labeled the way the weekly cost is (#999, #1157).
    from service.food_budget import resolved_prices, shown_price

    prices = resolved_prices(ledger, db, [option["food"]["id"] for option in [*staples, *search]])
    for option in [*staples, *search]:
        fid = str(option["food"]["id"])
        option["price"] = shown_price(fid, prices.get(fid))
    return {"staples": staples, "search": search}


def _replace_variants(payload, command, replacement, *, food_details=None):
    for day_type in payload.get("generation_requests", {}):
        payload.setdefault("deferred_swaps", {}).setdefault(day_type, []).append(
            {"slot": command.target.slot, "role": command.target.role, "food": replacement})
        payload.setdefault("swaps", {}).setdefault(day_type, {}).setdefault(command.target.slot, {})[
            command.target.role] = replacement["id"]
    for day_type, variant in payload["variants"].items():
        if variant["status"] != "ready":
            raise FoodSwapError(
                "Meals must be available for training and rest days before swapping.",
                "food_swap.meals_unavailable.v1",
            )
        # The Player may have deleted this part from one day's meal (#1271).
        if not _has_part(variant, command.target.slot, command.target.role):
            continue
        updated = swap_day(
            variant,
            [{"slot": command.target.slot, "role": command.target.role, "food": replacement}],
            food_details=food_details,
        )
        payload["variants"][day_type] = updated
        payload.setdefault("swaps", {})[day_type] = _swaps(updated)


def make_swap(ledger, command):
    with ledger.ledger_transaction(immediate=True):
        active, payload, meal = _context(ledger, command.target)
        replacement = library_food(ledger, command.food_id)
        setup = ledger.get_meal_setup()
        if not swap_allowed(replacement, setup["restrictions"]):
            raise FoodSwapError(
                "This food is restricted, hidden, or is not a reviewed Staple food.",
                "food_swap.food_not_allowed.v1",
            )
        if never_at_breakfast(replacement, command.target.slot):
            raise meal_rules.NotForBreakfastError()
        if not swap_role_fits(replacement, command.target.role):
            raise FoodSwapError(
                SWAP_PART_MESSAGES.get(command.target.role, "Choose a food for this part of the meal."),
                "food_swap.wrong_meal_part.v1",
            )
        current = next(food for food in meal["foods"] if food["role"] == command.target.role)
        if current["id"] == command.food_id:
            raise FoodSwapError(
                "Choose a different food for the Food swap.",
                "food_swap.same_food.v1",
            )
        all_staples = reviewed_staples(ledger)
        rules = meal_rules.rules_for(ledger, all_staples)
        if rules is not None:
            animal_mode = meal_rules.animal_protein_mode_for(
                ledger, command.target.slot, setup=setup, staples=all_staples, rules=rules,
            )
            if animal_mode not in ("off", "plant_fallback"):
                for variant in payload["variants"].values():
                    if variant.get("status") != "ready" or variant.get("animal_protein_relaxed"):
                        continue
                    if not _has_part(variant, command.target.slot, command.target.role):
                        continue
                    day_meal = _target_meal(variant, command.target)
                    day_mode = meal_rules.animal_mode_in_variant(
                        ledger, variant, command.target.slot, animal_mode,
                        setup=setup, staples=all_staples, rules=rules,
                    )
                    if meal_rules.swap_breaks_animal_rule(
                        rules, day_meal, command.target.role, replacement, day_mode,
                        allow_ungrouped=True,
                    ):
                        raise meal_rules.AnimalRuleSwapError(
                            command.target.slot, day_mode, one_meal=bool(variant.get("one_animal_meal")),
                        )
        _replace_variants(
            payload, command, replacement, food_details=swap_details(all_staples, setup["restrictions"]),
        )
        if _variants_exceed_doctor_protein(ledger, payload["variants"]):
            raise FoodSwapError(DOCTOR_PROTEIN_LIMIT_MESSAGE, "food_swap.doctor_protein_limit.v1")
        version_id = _save_player_meals(ledger, active, payload)
        today = player_local_date(ledger, str(ledger.ledger_id))
        ledger.delete_nutrition_today_swap_for_date(
            today, command.target.slot, command.target.role
        )
    return {"plan_version_id": version_id}


def make_today_swap(ledger, command, today):
    with ledger.ledger_transaction(immediate=True):
        active, payload, meal = _context(ledger, command.target)
        if command.entry_date != today:
            raise FoodSwapError(
                "Today's swap can only be made for today.",
                "food_swap.only_for_today.v1",
            )
        if command.target.day_type != nutrition_service.day_type_for_day(ledger, today):
            raise FoodSwapError(
                "The day type changed. Refresh meals and try again.",
                "food_swap.day_type_changed.v1",
            )
        if any(
            row["slot"] == command.target.slot
            for row in ledger.list_nutrition_today_meals(today, command.target.day_type)
        ):
            # The Player changed this meal for today, so its planned parts are not on their screen (#1271).
            raise FoodSwapError(
                "The Nutrition plan changed. Refresh meals and try again.", "food_swap.plan_changed.v1",
            )
        replacement = library_food(ledger, command.food_id)
        setup = ledger.get_meal_setup()
        if not swap_allowed(replacement, setup["restrictions"]):
            raise FoodSwapError(
                "This food is restricted, hidden, or is not a reviewed Staple food.",
                "food_swap.food_not_allowed.v1",
            )
        if never_at_breakfast(replacement, command.target.slot):
            raise meal_rules.NotForBreakfastError()
        if not swap_role_fits(replacement, command.target.role):
            raise FoodSwapError(
                SWAP_PART_MESSAGES.get(command.target.role, "Choose a food for this part of the meal."),
                "food_swap.wrong_meal_part.v1",
            )
        current = next(food for food in meal["foods"] if food["role"] == command.target.role)
        if str(current["id"]) == str(command.food_id):
            raise FoodSwapError(
                "Choose a different food for the Food swap.",
                "food_swap.same_food.v1",
            )
        all_staples = reviewed_staples(ledger)
        rules = meal_rules.rules_for(ledger, all_staples)
        variant = payload["variants"][command.target.day_type]
        if rules is not None and not variant.get("animal_protein_relaxed"):
            animal_mode = meal_rules.animal_protein_mode_for(
                ledger, command.target.slot, setup=setup, staples=all_staples, rules=rules,
            )
            one_meal = bool(variant.get("one_animal_meal"))
            if one_meal:
                # Another swap made for today may already have used the day's freedom (#1192).
                today_meals = apply_today_swaps(
                    ledger, variant, today, command.target.day_type,
                    check_restrictions=True, exclude_part=(command.target.slot, command.target.role),
                )
                animal_mode = meal_rules.animal_mode_in_variant(
                    ledger, today_meals, command.target.slot, animal_mode,
                    setup=setup, staples=all_staples, rules=rules,
                )
            if meal_rules.swap_breaks_animal_rule(
                rules, meal, command.target.role, replacement, animal_mode,
                allow_ungrouped=True,
            ):
                raise meal_rules.AnimalRuleSwapError(command.target.slot, animal_mode, one_meal=one_meal)
        swap_meal(
            meal, command.target.role, replacement,
            food_details=swap_details(all_staples, setup["restrictions"]),
        )
        part = (command.target.slot, command.target.role)
        if today_swaps_exceed_doctor_protein(
            ledger,
            variant,
            command.entry_date,
            command.target.day_type,
            check_restrictions=True,
            exclude_part=part,
        ):
            for row in ledger.list_nutrition_today_swaps(
                command.entry_date, command.target.day_type
            ):
                if (row["slot"], row["role"]) != part:
                    ledger.delete_nutrition_today_swap(
                        command.entry_date,
                        command.target.day_type,
                        row["slot"],
                        row["role"],
                    )
        ledger.save_nutrition_today_swap(
            command.entry_date,
            command.target.day_type,
            command.target.slot,
            command.target.role,
            str(current["id"]),
            replacement,
        )
        if today_swaps_exceed_doctor_protein(
            ledger,
            variant,
            command.entry_date,
            command.target.day_type,
            check_restrictions=True,
        ):
            raise FoodSwapError(DOCTOR_PROTEIN_LIMIT_MESSAGE, "food_swap.doctor_protein_limit.v1")
    return {"plan_version_id": active["id"]}


def undo_today_swap(ledger, today, entry_date, day_type, slot, role):
    with ledger.ledger_transaction(immediate=True):
        active = ledger.get_active_nutrition_plan()
        if active is None or active["author"] != "Player":
            raise FoodSwapPermissionError(
                "Food swaps require your own Nutrition plan and Nutrition authority.",
                "food_swap.not_own_plan.v1",
            )
        if entry_date != today:
            raise FoodSwapError(
                "Today's swap can only be undone for today.",
                "food_swap.only_for_today.v1",
            )
        ledger.delete_nutrition_today_swap(entry_date, day_type, slot, role)
    return {"plan_version_id": active["id"]}


# --- chat food swaps and relaxed budget options (#1151) -----------------------


def _resolved_plan_state(ledger):
    from service import nutrition as nutrition_service

    if nutrition_service.targets_blocked(ledger) or nutrition_service.plan_exceeds_doctor_protein(ledger):
        return {"state": "blocked"}
    active = ledger.get_active_nutrition_plan()
    if active is None:
        return {"state": "no_plan"}
    active = active if isinstance(active, dict) else dict(active)
    if active.get("author") != "Player":
        return {"state": "coach"}
    payload = json.loads(active["meals_json"]) if active.get("meals_json") else None
    if not meal_switch_enabled(ledger, active, payload):
        return {"state": "meals"}
    if not payload or not payload.get("enabled"):
        payload = generate_variants(
            ledger, json.loads(active["targets_json"]), payload or {}
        )
    day_types = list(payload.get("generation_requests") or {})
    if not day_types:
        return {"state": "meals"}
    variants = {
        day_type: resolve_variant(ledger, active, payload, day_type)
        for day_type in day_types
    }
    if any(variant.get("status") != "ready" for variant in variants.values()):
        return {"state": "meals"}
    if any(not meals_still_allowed(ledger, variant.get("meals", [])) for variant in variants.values()):
        return {"state": "restrictions_changed"}
    restrictions = ledger.get_meal_setup()["restrictions"]
    return {
        "state": "ready",
        "active": active,
        "payload": payload,
        "variants": variants,
        "restrictions": restrictions,
    }


def _day_weights(ledger):
    schedule = ledger.get_schedule_effective_on(ledger.ledger_id, date.today().isoformat())
    training_days = len(schedule["weekdays"]) if schedule else 0
    return {"training_day": training_days, "rest_day": 7 - training_days}


def _player_protein_cap(ledger):
    """Daily protein cap (g) for kidney/liver conditions using nutrition profile weight, or None."""
    from service import nutrition as nutrition_service

    profile = ledger.get_nutrition_profile() if hasattr(ledger, "get_nutrition_profile") else None
    if not profile:
        return None
    try:
        weight_kg = float(profile.get("weight_kg") or 0.0)
    except (TypeError, ValueError):
        return None
    if weight_kg <= 0:
        return None
    return nutrition_service.health_protein_cap(ledger, weight_kg)


def _exceeds_protein_cap(before_prot, after_prot, cap):
    if cap is None:
        return False
    if before_prot <= cap:
        return after_prot > cap + 1e-6
    return after_prot > before_prot + 1e-6


def _variants_exceed_protein_cap(before_variants, after_variants, cap):
    if cap is None:
        return False, None
    for day_type, before_v in before_variants.items():
        after_v = after_variants.get(day_type)
        if not after_v:
            continue
        before_p = float((before_v.get("totals") or {}).get("protein_g") or 0.0)
        after_p = float((after_v.get("totals") or {}).get("protein_g") or 0.0)
        if _exceeds_protein_cap(before_p, after_p, cap):
            return True, round(after_p)
    return False, None


def _organ_meat_breaks_auto_limits(variants, day_weights, target_slots, candidate):
    """True if suggesting ``candidate`` for ``target_slots`` would exceed automatic organ-meat limits."""
    if not is_organ_meat(candidate):
        return False
    slot_set = set(target_slots)
    organ_days = 0
    for day_type, variant in variants.items():
        organ_meals = {
            meal["slot"]
            for meal in variant.get("meals", [])
            if meal["slot"] in slot_set
            or any(is_organ_meat(food) for food in meal.get("foods", []))
        }
        if len(organ_meals) > MAX_ORGAN_MEAT_MEALS_PER_DAY:
            return True
        if organ_meals:
            organ_days += int(day_weights.get(day_type, 0))
    return organ_days > MAX_ORGAN_MEAT_DAYS_PER_WEEK


def plan_foods(ledger):
    """Distinct foods in the Player's active planned meals with catalog metadata."""
    resolved = _resolved_plan_state(ledger)
    if resolved["state"] != "ready":
        return {"state": resolved["state"]}
    variants = resolved["variants"]
    by_id = {}
    order = []
    for day_type, variant in variants.items():
        for meal in variant.get("meals", []):
            slot = meal["slot"]
            for food in meal.get("foods", []):
                if food.get("role") not in SWAP_PART_MESSAGES:
                    continue
                food_id = str(food["id"])
                entry = by_id.get(food_id)
                if entry is None:
                    catalog = library_food(ledger, food_id) or {}
                    entry = {
                        "id": food_id,
                        "name": str(catalog.get("name") or food.get("name") or food_id),
                        "arabic_name": catalog.get("arabic_name") or food.get("arabic_name"),
                        "aliases_en": list(catalog.get("aliases_en") or []),
                        "aliases_ar": list(catalog.get("aliases_ar") or []),
                        "occurrences": [],
                        "_occ_index": {},
                    }
                    by_id[food_id] = entry
                    order.append(food_id)
                key = (slot, food["role"])
                occ = entry["_occ_index"].get(key)
                if occ is None:
                    occ = {"slot": slot, "role": food["role"], "day_types": []}
                    entry["_occ_index"][key] = occ
                    entry["occurrences"].append(occ)
                if day_type not in occ["day_types"]:
                    occ["day_types"].append(day_type)
    foods = []
    for food_id in order:
        entry = by_id[food_id]
        entry.pop("_occ_index", None)
        foods.append(entry)
    return {
        "state": "ready",
        "plan_id": resolved["active"]["id"],
        "restrictions": resolved["restrictions"],
        "variants": variants,
        "foods": foods,
    }


def singular_english(text):
    words = []
    for word in text.split():
        if word.endswith("ies") and len(word) > 4:
            words.append(word[:-3] + "y")
        elif word.endswith("es") and len(word) > 4 and word[:-2].endswith(("sh", "ch", "s", "x", "z", "o")):
            words.append(word[:-2])
        elif word.endswith("s") and not word.endswith("ss") and len(word) > 3:
            words.append(word[:-1])
        else:
            words.append(word)
    return " ".join(words)


def _candidate_match_rank(food, query):
    normalized = normalize_food_query(query)
    if not normalized:
        return 4
    names = [normalize_food_query(food.get("name") or "")]
    if food.get("arabic_name"):
        names.append(normalize_food_query(food["arabic_name"]))
    aliases = [
        normalize_food_query(alias)
        for alias in (*(food.get("aliases_en") or ()), *(food.get("aliases_ar") or ()))
        if alias
    ]
    rank = food_match_rank(names, aliases, normalized)
    if rank is not None:
        return rank
    singular = singular_english(normalized)
    if singular != normalized:
        rank = food_match_rank(names, aliases, singular)
        if rank is not None:
            return rank
    return 4


def cheapest_allowed_for_part(
    ledger, store, meal, role, exclude_id, restrictions, limit=3, *, variants=None, day_weights=None
):
    """Up to ``limit`` allowed reviewed staples for ``(meal, role)``, cheapest first.

    MAYOS suggestions must fit the meal's Staple role (``role_matches``) and
    must not break automatic organ-meat limits (meals/day or days/week).
    """
    from service import food_budget

    all_staples = reviewed_staples(ledger)
    rules = meal_rules.rules_for(ledger, all_staples)
    if variants is None:
        resolved = _resolved_plan_state(ledger)
        variants = resolved.get("variants") if resolved["state"] == "ready" else {}
    ctx_weights, sex, conditions = meal_rules.player_limit_context(ledger)
    if day_weights is None:
        day_weights = ctx_weights
    protein_cap = _player_protein_cap(ledger)
    before_excess = (
        meal_rules.limit_excess(variants, day_weights, sex, conditions)
        if rules is not None and variants
        else None
    )

    staples = suggested_staples_for_part(
        all_staples, meal["slot"], role, exclude_id, restrictions,
        allow_disliked=True,
    )
    setup = ledger.get_meal_setup() if hasattr(ledger, "get_meal_setup") else None
    if rules is not None:
        animal_mode = meal_rules.animal_protein_mode_for(
            ledger, meal["slot"], setup=setup, restrictions=restrictions, staples=all_staples, rules=rules,
        )
        if variants:
            staples = [
                food for food in staples
                if _fits_all_variants(
                    rules, variants, meal["slot"], role, food,
                    setup=setup, animal_mode=animal_mode,
                    ledger=ledger, staples=all_staples,
                )
            ]
        else:
            bt_kind = meal_rules.before_training_kind_for(
                setup, "training_day", meal["slot"],
                ledger=ledger, staples=all_staples, rules=rules, animal_mode=animal_mode,
            )
            vegetarian = meal_rules.vegetarian_combos_allowed(
                setup if setup is not None else {"restrictions": restrictions or {}}
            )
            staples = [
                food for food in staples
                if meal_rules.suggestion_fits(
                    rules, meal, role, food,
                    before_training_kind=bt_kind,
                    vegetarian=vegetarian,
                    animal_mode=animal_mode,
                )
            ]
    else:
        staples = [
            food for food in staples
            if not _organ_meat_breaks_auto_limits(variants, day_weights, [meal["slot"]], food)
        ]
    prices = food_budget.resolved_prices(ledger, store, [str(food["id"]) for food in staples])
    food_details = swap_details(all_staples, restrictions)
    balancer = prepare_meal_balancer(meal, role, food_details)
    scored = []
    for food in staples:
        try:
            preview = swap_meal(meal, role, food, food_details=food_details, balancer=balancer)
        except ValueError:
            continue
        if variants and (protein_cap is not None or before_excess is not None):
            after_variants = meal_rules.swapped_variants_for_check(
                variants, meal["slot"], role, food, food_details=food_details,
            )
            if after_variants is None:
                continue
            if protein_cap is not None:
                cap_broken, _ = _variants_exceed_protein_cap(variants, after_variants, protein_cap)
                if cap_broken:
                    continue
            if before_excess is not None:
                after_excess = meal_rules.limit_excess(after_variants, day_weights, sex, conditions)
                if meal_rules.excess_increased(before_excess, after_excess):
                    continue
        portion = next((item for item in preview["foods"] if item["role"] == role), None)
        if portion is None:
            continue
        price = prices.get(str(food["id"]))
        cost = (
            food_budget.food_cost(portion["grams"], price, food.get("portion_grams"))
            if price else None
        )
        scored.append((
            cost is None,
            cost if cost is not None else float("inf"),
            str(food.get("name") or "").casefold(),
            str(food["id"]),
            {
                "id": str(food["id"]),
                "name": food["name"],
                "arabic_name": food.get("arabic_name"),
                "grams": portion["grams"],
                "cost": cost,
                "price": food_budget.shown_price(str(food["id"]), price),
            },
        ))
    scored.sort(key=lambda item: item[:4])
    return [item[4] for item in scored[:limit]]


_CLOSEST_FILLER_WORDS = frozenset({
    # Arabic fillers
    "علي", "من", "في", "عن", "مع", "مش", "بس", "او", "ولا", "اللي", "ده", "دي", "دا",
    "جدا", "اوي", "شويه", "حاجه", "تاني", "تانيه", "غير", "بدل", "عايز", "عاوز",
    "خلي", "خليها", "خليه", "طب", "طيب", "يعني", "كده", "مثل", "زي", "بتاع", "بتاعه",
    "بالظبط", "ممكن", "ينفع", "اكل", "اكله", "وجبه",
    # English fillers
    "the", "and", "for", "with", "from", "some", "any", "more", "less", "very",
    "just", "only", "not", "but", "this", "that", "into", "instead", "want", "make",
    "use", "have", "has", "had", "can", "could", "would", "should", "like", "please",
    "pls", "plz", "food", "meal", "eat", "dish", "something", "anything", "other",
    "another",
    # Franco fillers
    "bas", "mesh", "mish", "msh", "3ayez", "3awz", "khaliha", "tab", "tayeb",
    "ya3ni", "keda", "zay", "bta3", "haga", "7aga", "tani", "tany", "gheir", "gher",
    "badal", "badel", "akl", "akil",
})


def _shown_food_name_key(food, language="en"):
    if str(language or "").startswith("ar"):
        raw = str(food.get("arabic_name") or food.get("name") or food.get("id") or "")
    else:
        raw = str(food.get("name") or food.get("id") or "")
    return normalize_food_query(raw) or raw.strip().casefold()


def _dedupe_by_shown_name(foods, language="en"):
    seen = set()
    unique = []
    for food in foods:
        key = _shown_food_name_key(food, language)
        if key in seen:
            continue
        seen.add(key)
        unique.append(food)
    return unique


def _closest_search_words(phrase):
    norm = normalize_food_query(phrase)
    if not norm:
        return []
    words = []
    seen = set()
    for token in norm.split():
        if len(token) < 3 or token in _CLOSEST_FILLER_WORDS:
            continue
        bare = token[2:] if token.startswith("ال") and len(token) >= 5 else token
        if bare in _CLOSEST_FILLER_WORDS:
            continue
        if token not in seen:
            seen.add(token)
            words.append(token)
    return words


def _candidate_usable_for_part(food, source_id, role, meal, restrictions):
    if str(food["id"]) == str(source_id):
        return False
    if not (swap_allowed(food, restrictions) and swap_role_fits(food, role, meal["slot"])):
        return False
    try:
        swap_meal(meal, role, food)
    except ValueError:
        return False
    return True


def closest_target_candidates(
    ledger, store, source_id, role, meal, phrase, restrictions, *,
    language="en", word_alias_lookup=None, priority_food_ids=(), limit=3,
):
    """Word-by-word closest allowed targets when the full phrase isn't found (#1171).

    Ranks by matched phrase word count, reviewed staples first, priced first,
    then name; deduplicates identical shown names in ``language``; and ensures
    the up to ``limit`` choices cover distinct matched words when possible.
    """
    from service import food_budget

    words = _closest_search_words(phrase)
    foods_by_id = {}
    matched_words_by_id = {}

    for fid in priority_food_ids:
        food = library_food(ledger, str(fid))
        if food and _candidate_usable_for_part(food, source_id, role, meal, restrictions):
            key = str(food["id"])
            foods_by_id[key] = food
            matched_words_by_id.setdefault(key, set()).add(f"__priority__:{key}")

    for word in words:
        search_terms = []
        if callable(word_alias_lookup):
            mapped = word_alias_lookup(word)
            if mapped:
                search_terms.extend(mapped)
        search_terms.append(word)
        singular = singular_english(word)
        if singular and singular != word:
            search_terms.append(singular)
        for term in dict.fromkeys(t for t in search_terms if str(t or "").strip()):
            for food in store.search_food_library(term, limit=50):
                if not _candidate_usable_for_part(food, source_id, role, meal, restrictions):
                    continue
                fid = str(food["id"])
                foods_by_id.setdefault(fid, food)
                matched_words_by_id.setdefault(fid, set()).add(word)

    if not foods_by_id:
        return []

    prices = food_budget.resolved_prices(ledger, store, list(foods_by_id.keys()))
    ranked = sorted(
        foods_by_id.values(),
        key=lambda food: (
            -len(matched_words_by_id[str(food["id"])]),
            not (bool(food.get("staple_roles")) and bool(food.get("reviewed"))),
            prices.get(str(food["id"])) is None,
            str(food.get("name") or "").casefold(),
            str(food["id"]),
        ),
    )
    deduped = _dedupe_by_shown_name(ranked, language)
    if len(deduped) <= limit:
        return deduped

    selected = [deduped[0]]
    selected_ids = {str(deduped[0]["id"])}
    covered = set(matched_words_by_id[str(deduped[0]["id"])])

    while len(selected) < limit:
        next_covering = next(
            (
                food for food in deduped
                if str(food["id"]) not in selected_ids
                and (matched_words_by_id[str(food["id"])] - covered)
            ),
            None,
        )
        if next_covering is None:
            break
        selected.append(next_covering)
        selected_ids.add(str(next_covering["id"]))
        covered |= matched_words_by_id[str(next_covering["id"])]

    for food in deduped:
        if len(selected) >= limit:
            break
        if str(food["id"]) not in selected_ids:
            selected.append(food)
            selected_ids.add(str(food["id"]))

    return selected


def resolve_target_candidates(
    ledger, store, source_id, role, meal, target_query, restrictions,
    fallback_queries=(), priority_queries=(), variants=None, *,
    language="en", priority_food_ids=(), word_alias_lookup=None,
):
    """Search the Food library for a swap target for ``(meal, role)``.

    Prefers a priced, reviewed staple; returns ``clear``, ``ambiguous`` (up to 3),
    ``closest`` (up to 3), or ``disallowed`` with a reason and up to 3 cheapest
    allowed alternatives. ``priority_queries`` (e.g. Franco aliases) are tried
    before prefix/substring matches on ``target_query`` so ``moz`` resolves to
    banana, not mozzarella. ``priority_food_ids`` resolve directly when present
    and usable (e.g. «بانيه» -> skinless chicken breast ``2705956``).
    """
    from service import food_budget

    priority_foods_found = []
    for fid in priority_food_ids:
        food = library_food(ledger, str(fid))
        if food is None:
            continue
        priority_foods_found.append(food)
        if _candidate_usable_for_part(food, source_id, role, meal, restrictions):
            return {"status": "clear", "food": food}

    queries = [
        q for q in (*priority_queries, target_query, *fallback_queries)
        if str(q or "").strip()
    ]
    searched = []
    used_query = target_query
    for candidate_query in queries:
        hits = store.search_food_library(candidate_query, limit=50)
        if hits:
            searched = hits
            used_query = candidate_query
            break

    if not searched and not priority_foods_found:
        closest = closest_target_candidates(
            ledger, store, source_id, role, meal, target_query, restrictions,
            language=language, word_alias_lookup=word_alias_lookup, limit=3,
        )
        if closest:
            return {"status": "closest", "candidates": closest}

    if not searched and priority_foods_found:
        searched = priority_foods_found

    allowed_and_fits = [
        food for food in searched
        if _candidate_usable_for_part(food, source_id, role, meal, restrictions)
    ]

    if not allowed_and_fits:
        others = [food for food in searched if str(food["id"]) != str(source_id)]
        if not searched:
            reason = "not_found"
        elif not others:
            reason = "same_food"
        elif any(
            swap_role_fits(food, role, meal["slot"])
            and bool(set(restriction_reasons(food, restrictions)) - {"disliked"})
            for food in others
        ):
            reason = "restricted"
        elif any(swap_role_fits(food, role, meal["slot"]) for food in others):
            reason = "unavailable"
        else:
            reason = "wrong_part"
        alternatives = cheapest_allowed_for_part(
            ledger, store, meal, role, source_id, restrictions, limit=3, variants=variants
        )
        return {"status": "disallowed", "reason": reason, "alternatives": alternatives}

    prices = food_budget.resolved_prices(
        ledger, store, [str(food["id"]) for food in allowed_and_fits]
    )
    ranked = []
    for food in allowed_and_fits:
        rank = _candidate_match_rank(food, used_query)
        is_reviewed_staple = bool(food.get("staple_roles")) and bool(food.get("reviewed"))
        price = prices.get(str(food["id"]))
        is_priced = price is not None
        score = (rank, not is_reviewed_staple, not is_priced)
        ranked.append((score, price["price_egp"] if price else float("inf"), str(food["name"]).casefold(), str(food["id"]), food))

    best_score = min(item[0] for item in ranked)
    tied = [item for item in ranked if item[0] == best_score]
    tied.sort(key=lambda item: (item[1], item[2], item[3]))
    deduped = _dedupe_by_shown_name([item[4] for item in tied], language)
    if len(deduped) == 1:
        return {"status": "clear", "food": deduped[0]}
    return {"status": "ambiguous", "candidates": deduped[:3]}


def _apply_swaps_to_payload(ledger, active, payload, variants, restrictions, swaps):
    """Apply one or more ``(slot, role, food_id)`` swaps onto a deep-copied payload.

    Shared by both ``preview_chat_swaps`` and ``apply_chat_swaps`` so the saved
    plan cannot differ from the previewed plan. Refuses only when every day type
    already has the target food in that part; leaves already-matching day types
    unchanged (#1151 round 3 #3). A swap with ``day_types`` changes only those
    days: the ones whose meal holds the food the Player named (#1221).
    """
    updated_payload = copy.deepcopy(payload)
    updated_payload["variants"] = copy.deepcopy(variants)
    all_staples = reviewed_staples(ledger)
    rules = meal_rules.rules_for(ledger, all_staples)
    setup = ledger.get_meal_setup() if hasattr(ledger, "get_meal_setup") else None

    for item in swaps:
        slot = item["slot"]
        role = item["role"]
        food_id = str(item["food_id"])
        replacement = library_food(ledger, food_id)
        if not swap_allowed(replacement, restrictions):
            raise ValueError("This food is restricted, hidden, or is not a reviewed Staple food.")
        if never_at_breakfast(replacement, slot):
            raise meal_rules.NotForBreakfastError()
        if not swap_role_fits(replacement, role):
            raise ValueError(SWAP_PART_MESSAGES.get(role, "Choose a food for this part of the meal."))

        animal_mode = (
            meal_rules.animal_protein_mode_for(
                ledger, slot, setup=setup, restrictions=restrictions, staples=all_staples, rules=rules,
            )
            if rules is not None
            else "off"
        )
        changing_day_types = []
        for day_type, variant in updated_payload["variants"].items():
            if variant["status"] != "ready":
                raise ValueError("Meals must be available for training and rest days before swapping.")
            if item.get("day_types") and day_type not in item["day_types"]:
                continue
            if not _has_part(variant, slot, role):
                continue
            meal = _target_meal(variant, SwapTarget(active["id"], day_type, slot, role))
            current = next(food for food in meal["foods"] if food["role"] == role)
            if str(current["id"]) != food_id:
                day_mode = meal_rules.animal_mode_in_variant(
                    ledger, variant, slot, animal_mode, setup=setup, staples=all_staples, rules=rules,
                )
                if (
                    rules is not None
                    and not variant.get("animal_protein_relaxed")
                    and meal_rules.swap_breaks_animal_rule(
                        rules, meal, role, replacement, day_mode, allow_ungrouped=True,
                    )
                ):
                    raise meal_rules.AnimalRuleSwapError(
                        slot, day_mode, one_meal=bool(variant.get("one_animal_meal")),
                    )
                changing_day_types.append(day_type)

        if not changing_day_types:
            raise ValueError("Choose a different food for the Food swap.")

        for day_type in changing_day_types:
            if day_type in updated_payload.get("generation_requests", {}):
                updated_payload.setdefault("deferred_swaps", {}).setdefault(day_type, []).append(
                    {"slot": slot, "role": role, "food": replacement}
                )
            updated = swap_day(
                updated_payload["variants"][day_type],
                [{"slot": slot, "role": role, "food": replacement}],
                food_details=swap_details(all_staples, restrictions),
            )
            updated_payload["variants"][day_type] = updated
            updated_payload.setdefault("swaps", {})[day_type] = _swaps(updated)
    return updated_payload


def _organ_meat_over_limit(variants, replacement_foods):
    if not any(is_organ_meat(food) for food in replacement_foods):
        return False
    for variant in variants.values():
        organ_meals = sum(
            1 for meal in variant.get("meals", [])
            if any(is_organ_meat(food) for food in meal.get("foods", []))
        )
        if organ_meals > MAX_ORGAN_MEAT_MEALS_PER_DAY:
            return True
    return False


def _day_totals_change(before_variants, after_variants, day_types):
    """Calories and protein of each day before and after a change."""
    return {
        day_type: {
            side: {
                key: round(float((variants[day_type].get("totals") or {}).get(key) or 0.0))
                for key in ("calories", "protein_g")
            }
            for side, variants in (("before", before_variants), ("after", after_variants))
        }
        for day_type in day_types
    }


def preview_chat_swaps(ledger, store, swaps):
    """Preview one or more food swaps using the exact save code path (#1151)."""
    from service import food_budget

    resolved = _resolved_plan_state(ledger)
    if resolved["state"] != "ready":
        return {"state": resolved["state"]}
    active = resolved["active"]
    payload = resolved["payload"]
    variants = resolved["variants"]
    restrictions = resolved["restrictions"]

    before_payload = copy.deepcopy(payload)
    before_payload["variants"] = copy.deepcopy(variants)
    before_cost = food_budget.weekly_food_cost(
        ledger, store, active=active, payload=before_payload
    )

    try:
        after_payload = _apply_swaps_to_payload(
            ledger, active, payload, variants, restrictions, swaps
        )
    except meal_rules.MealRuleSwapError as exc:
        return {
            "state": "invalid",
            "reason": "animal_rule",
            "error": exc.message("en"),
            "error_ar": exc.message("ar"),
        }
    except ValueError as exc:
        return {"state": "invalid", "error": str(exc)}

    protein_cap = _player_protein_cap(ledger)
    exceeds_cap, after_prot_g = _variants_exceed_protein_cap(
        variants, after_payload["variants"], protein_cap
    )
    if exceeds_cap:
        return {"state": "protein_cap", "cap_g": protein_cap, "after_protein_g": after_prot_g}

    after_cost = food_budget.weekly_food_cost(
        ledger, store, active=active, payload=after_payload
    )

    meal_changes = []
    involved_foods = {}
    replacement_foods = []
    for item in swaps:
        slot = item["slot"]
        role = item["role"]
        replacement = library_food(ledger, item["food_id"])
        if replacement:
            replacement_foods.append(replacement)
        for day_type in variants:
            if not _has_part(variants[day_type], slot, role):
                continue
            before_meal = next(m for m in variants[day_type]["meals"] if m["slot"] == slot)
            after_meal = next(m for m in after_payload["variants"][day_type]["meals"] if m["slot"] == slot)
            old_food = next(f for f in before_meal["foods"] if f["role"] == role)
            new_food = next(f for f in after_meal["foods"] if f["role"] == role)
            if str(old_food["id"]) == str(new_food["id"]):
                continue
            involved_foods[str(old_food["id"])] = old_food
            involved_foods[str(new_food["id"])] = new_food
            adj = adjusted_foods(before_meal, after_meal, role)
            for adj_item in adj:
                adj_before = next(
                    (
                        f for f in (*before_meal["foods"], *after_meal["foods"])
                        if str(f["id"]) == adj_item["food_id"] and (f.get("role") or "") == adj_item["role"]
                    ),
                    None,
                )
                if adj_before is not None:
                    involved_foods.setdefault(adj_item["food_id"], adj_before)
            meal_changes.append({
                "day_type": day_type,
                "slot": slot,
                "role": role,
                "old_id": str(old_food["id"]),
                "old_name": old_food.get("name"),
                "old_arabic_name": old_food.get("arabic_name"),
                "old_grams": old_food.get("grams"),
                "new_id": str(new_food["id"]),
                "new_name": new_food.get("name"),
                "new_arabic_name": new_food.get("arabic_name"),
                "new_grams": new_food.get("grams"),
                "adjusted_foods": adj,
                "meal_gap": meal_gap(after_meal["totals"], meal_reference_totals(after_meal)),
            })

    changed_day_types = list(dict.fromkeys(change["day_type"] for change in meal_changes))

    prices = food_budget.resolved_prices(ledger, store, list(involved_foods.keys()))
    missing_prices = []
    for food_id, food in involved_foods.items():
        price = prices.get(food_id)
        cost = (
            food_budget.food_cost(food.get("grams"), price, food.get("portion_grams"))
            if price else None
        )
        if cost is None:
            missing_prices.append({
                "id": food_id,
                "name": str(food.get("name") or food_id),
                "arabic_name": food.get("arabic_name"),
            })

    day_totals = _day_totals_change(variants, after_payload["variants"], changed_day_types)

    brings_organ = any(is_organ_meat(food) for food in replacement_foods)
    brings_liver = any(is_liver(food) for food in replacement_foods)
    organ_days = 0
    if brings_organ:
        day_weights = _day_weights(ledger)
        organ_days = sum(
            day_weights.get(dt, 0)
            for dt, variant in after_payload["variants"].items()
            if any(
                is_organ_meat(food)
                for meal in variant.get("meals", [])
                for food in meal.get("foods", [])
            )
        )

    rules = meal_rules.rules_for(ledger)
    if rules is not None:
        ctx_weights, sex, conditions = meal_rules.player_limit_context(ledger)
        limit_warnings = meal_rules.limit_warnings_for_change(
            variants, after_payload["variants"], ctx_weights, sex, conditions,
        )
    else:
        limit_warnings = []

    return {
        "state": "ready",
        "plan_id": active["id"],
        "day_types": changed_day_types,
        "meal_changes": meal_changes,
        "day_totals": day_totals,
        "before_weekly": before_cost.get("weekly"),
        "after_weekly": after_cost.get("weekly"),
        "cost_delta_available": len(missing_prices) == 0 and before_cost.get("state") == "ready" and after_cost.get("state") == "ready",
        "missing_prices": missing_prices,
        "organ_meat_over_limit": _organ_meat_over_limit(after_payload["variants"], replacement_foods),
        "organ_meat_days_per_week": organ_days,
        "organ_meat_over_days": brings_organ and organ_days > MAX_ORGAN_MEAT_DAYS_PER_WEEK,
        "organ_meat_is_liver": brings_liver,
        "limit_warnings": limit_warnings,
        "payload": after_payload,
    }


def apply_chat_swaps(ledger, store, plan_version_id, swaps):
    """Save all chosen chat food swaps in one ledger transaction (#1151)."""
    with ledger.ledger_transaction(immediate=True):
        resolved = _resolved_plan_state(ledger)
        if resolved["state"] != "ready":
            return {"state": resolved["state"]}
        active = resolved["active"]
        if str(active["id"]) != str(plan_version_id):
            return {"state": "stale"}
        try:
            after_payload = _apply_swaps_to_payload(
                ledger, active, resolved["payload"], resolved["variants"],
                resolved["restrictions"], swaps,
            )
        except meal_rules.MealRuleSwapError as exc:
            return {
                "state": "invalid",
                "reason": "animal_rule",
                "error": exc.message("en"),
                "error_ar": exc.message("ar"),
            }
        except ValueError as exc:
            return {"state": "invalid", "error": str(exc)}
        protein_cap = _player_protein_cap(ledger)
        exceeds_cap, after_prot_g = _variants_exceed_protein_cap(
            resolved["variants"], after_payload["variants"], protein_cap
        )
        if exceeds_cap:
            return {"state": "protein_cap", "cap_g": protein_cap, "after_protein_g": after_prot_g}
        version_id = _save_player_meals(ledger, active, after_payload)
        today = player_local_date(ledger, str(ledger.ledger_id))
        for item in swaps:
            if not item.get("day_types"):
                ledger.delete_nutrition_today_swap_for_date(today, item["slot"], item["role"])
            for day_type in item.get("day_types") or ():
                ledger.delete_nutrition_today_swap(today, day_type, item["slot"], item["role"])
    return {"state": "applied", "plan_version_id": version_id, "payload": after_payload}


def budget_relax_options(ledger, store, limit=3):
    """Top expensive priced plan foods and the cheapest allowed swap for each (#1151 Part B).

    Unlike ``food_budget.budget_preview``, this does not reject candidates whose
    macros drift slightly, so the Player can see concrete trade-offs and choose.
    """
    from service import food_budget

    resolved = _resolved_plan_state(ledger)
    if resolved["state"] != "ready":
        return {"state": resolved["state"]}
    active = resolved["active"]
    payload = resolved["payload"]
    variants = resolved["variants"]
    restrictions = resolved["restrictions"]

    cost = food_budget.weekly_food_cost(ledger, store, active=active, payload=payload)
    if cost["state"] != "ready":
        return {
            "state": "none",
            "plan_id": active["id"],
            "options": [],
            "unpriced": cost.get("unpriced", []),
            "unpriced_ar": cost.get("unpriced_ar", []),
        }

    training_days = int(cost.get("training_days") or 0)
    rest_days = int(cost.get("rest_days") or 0)
    day_weights = {"training_day": training_days, "rest_day": rest_days}

    weekly_by_food = {}
    for day_type, day_info in (cost.get("day_costs") or {}).items():
        weight = day_weights.get(day_type, 0)
        if weight <= 0:
            continue
        for line in day_info.get("lines") or []:
            fid = str(line["food_id"])
            weekly_by_food[fid] = round(weekly_by_food.get(fid, 0.0) + float(line["cost"]) * weight, 2)

    pf = plan_foods(ledger)
    foods_by_id = {food["id"]: food for food in pf.get("foods", [])}
    expensive_ids = sorted(
        (fid for fid in weekly_by_food if fid in foods_by_id),
        key=lambda fid: (-weekly_by_food[fid], foods_by_id[fid]["name"].casefold(), fid),
    )[:limit]

    staples = reviewed_staples(ledger)
    setup = ledger.get_meal_setup()
    rules = meal_rules.rules_for(ledger, staples)
    _ctx_w, sex, conditions = meal_rules.player_limit_context(ledger)
    before_excess = (
        meal_rules.limit_excess(variants, day_weights, sex, conditions)
        if rules is not None
        else None
    )
    food_details = swap_details(staples, restrictions)
    all_price_ids = list(dict.fromkeys(
        [str(s["id"]) for s in staples]
        + [str(f["id"]) for v in variants.values() for m in v.get("meals", []) for f in m.get("foods", [])]
    ))
    staple_prices = food_budget.resolved_prices(ledger, store, all_price_ids)
    protein_cap = _player_protein_cap(ledger)

    options = []
    for fid in expensive_ids:
        source_food = foods_by_id[fid]
        occurrences = source_food["occurrences"]
        if not occurrences:
            continue
        roles = {occ["role"] for occ in occurrences}
        if len(roles) != 1:
            role = occurrences[0]["role"]
            target_occs = [occ for occ in occurrences if occ["role"] == role]
        else:
            role = next(iter(roles))
            target_occs = occurrences
        target_slots = [occ["slot"] for occ in target_occs]
        slot_set = set(target_slots)

        # Rank candidates in memory using one swap_meal per candidate and meal
        # on the already-resolved variants (no preview_chat_swaps in this loop).
        ranked_candidates = []
        for candidate in staples:
            cid = str(candidate["id"])
            if cid == fid or is_fried(candidate):
                continue
            if not swap_allowed(candidate, restrictions):
                continue
            if not all(role_matches(candidate, occ["slot"], occ["role"]) for occ in target_occs):
                continue
            cand_price = staple_prices.get(cid)
            if cand_price is None:
                continue
            if rules is not None:
                if not all(
                    _fits_all_variants(
                        rules, variants, occ["slot"], occ["role"], candidate,
                        setup=setup,
                        animal_mode=meal_rules.animal_protein_mode_for(
                            ledger, occ["slot"], setup=setup, restrictions=restrictions,
                            staples=staples, rules=rules,
                        ),
                        ledger=ledger,
                        staples=staples,
                    )
                    for occ in target_occs
                ):
                    continue
            elif _organ_meat_breaks_auto_limits(variants, day_weights, target_slots, candidate):
                continue

            est_saving = 0.0
            valid = True
            after_variants = {} if before_excess is not None else None
            for day_type, variant in variants.items():
                weight = day_weights.get(day_type, 0)
                before_kcal = float((variant.get("totals") or {}).get("calories") or 0.0)
                before_prot = float((variant.get("totals") or {}).get("protein_g") or 0.0)
                after_kcal = before_kcal
                after_prot = before_prot
                new_meals = [] if after_variants is not None else None

                for meal in variant.get("meals", []):
                    if meal["slot"] not in slot_set:
                        if new_meals is not None:
                            new_meals.append(meal)
                        continue
                    try:
                        swapped_meal = swap_meal(meal, role, candidate, food_details=food_details)
                    except ValueError:
                        valid = False
                        break
                    if new_meals is not None:
                        new_meals.append(swapped_meal)
                    after_kcal += float(swapped_meal["totals"]["calories"]) - float(meal["totals"]["calories"])
                    after_prot += float(swapped_meal["totals"]["protein_g"]) - float(meal["totals"]["protein_g"])
                    if weight > 0:
                        meal_saving = food_budget.meal_swap_saving(meal, swapped_meal, role, staple_prices)
                        if meal_saving is None:
                            valid = False
                            break
                        est_saving += meal_saving * weight
                if not valid:
                    break
                if after_variants is not None:
                    after_variants[day_type] = {**variant, "meals": new_meals}
                # Skip when a day's calories or protein moves more than 15%,
                # or when it would exceed a saved kidney/liver protein cap.
                if (
                    abs(after_kcal - before_kcal) / max(before_kcal, 1.0) > 0.15
                    or abs(after_prot - before_prot) / max(before_prot, 1.0) > 0.15
                    or _exceeds_protein_cap(before_prot, after_prot, protein_cap)
                ):
                    valid = False
                    break

            if not valid:
                continue
            if before_excess is not None and after_variants is not None:
                after_excess = meal_rules.limit_excess(after_variants, day_weights, sex, conditions)
                if meal_rules.excess_increased(before_excess, after_excess):
                    continue
            est_saving = round(est_saving, 2)
            if est_saving > 0.01:
                ranked_candidates.append((-est_saving, str(candidate["name"]).casefold(), cid, candidate))

        ranked_candidates.sort(key=lambda item: item[:3])
        best_preview = None
        best_target = None
        best_saving = 0.0
        for _neg, _name, cid, candidate in ranked_candidates:
            swaps = [{"slot": occ["slot"], "role": occ["role"], "food_id": cid} for occ in target_occs]
            preview = preview_chat_swaps(ledger, store, swaps)
            if preview["state"] != "ready" or not preview.get("cost_delta_available"):
                continue
            saving = round(float(preview["before_weekly"]) - float(preview["after_weekly"]), 2)
            if saving <= 0.01:
                continue
            drift_ok = True
            for totals in (preview.get("day_totals") or {}).values():
                bk = float(totals["before"]["calories"] or 0.0)
                ak = float(totals["after"]["calories"] or 0.0)
                bp = float(totals["before"]["protein_g"] or 0.0)
                ap = float(totals["after"]["protein_g"] or 0.0)
                if (
                    abs(ak - bk) / max(bk, 1.0) > 0.15
                    or abs(ap - bp) / max(bp, 1.0) > 0.15
                ):
                    drift_ok = False
                    break
            if not drift_ok:
                continue
            best_preview = preview
            best_target = candidate
            best_saving = saving
            break

        if best_preview is None or best_target is None:
            continue

        # Pick a representative day for resulting calories/protein display.
        rep_day = (
            "training_day"
            if training_days > 0 and "training_day" in best_preview["day_totals"]
            else "rest_day"
            if "rest_day" in best_preview["day_totals"]
            else next(iter(best_preview["day_totals"]))
        )
        options.append({
            "source_id": fid,
            "source_name": source_food["name"],
            "source_arabic_name": source_food.get("arabic_name"),
            "source_weekly_cost": weekly_by_food[fid],
            "target_id": str(best_target["id"]),
            "target_name": best_target["name"],
            "target_arabic_name": best_target.get("arabic_name"),
            "role": role,
            "slots": [{"slot": occ["slot"], "role": occ["role"]} for occ in target_occs],
            "before_weekly": best_preview["before_weekly"],
            "after_weekly": best_preview["after_weekly"],
            "saving": best_saving,
            "day_totals": best_preview["day_totals"],
            "rep_day": rep_day,
        })

    return {
        "state": "options" if options else "none",
        "plan_id": active["id"],
        "options": options,
        "unpriced": cost.get("unpriced", []),
        "unpriced_ar": cost.get("unpriced_ar", []),
    }
