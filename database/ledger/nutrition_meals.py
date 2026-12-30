"""Version-pinned meal snapshots and catalog inputs for the pure generator."""

from __future__ import annotations

import hashlib
import json
import os
from copy import deepcopy
from dataclasses import dataclass, field, fields, replace
from datetime import UTC, date, datetime
from functools import partial
from typing import TYPE_CHECKING

from core.different_meals import MAIN_MEALS, avoid_choices, changed_meals, main_proteins
from core.food_swap import balanced_swaps_enabled, swap_day, swap_details, swap_meal, swap_sides_enabled
from core.meal_combinations import (
    animal_protein_slot_mode,
    catalog_supports_combinations,
    day_has_animal_meal,
    food_groups,
    load_meal_combinations,
    meal_matches_combination,
    never_alone_ids,
    one_meal_slot_modes,
)
from core.meal_edit import has_own_meals
from core.meal_generator import ROLES, TARGET_KEYS, MealGenerationInput, _food_allowed, day_gap_note
from core.meal_limits import (
    is_fried,
    liver_allowed,
    meal_amount_limits_enabled as _meal_amount_limits_enabled,
    weekly_allowances,
    without_fried,
)
from core.meal_search import fit_error
from core.meal_setup import needs_training_snack, restriction_reasons
from core.meal_execution import generate_choices_bounded, generate_days_bounded, generate_meals_bounded
from database.food_library.lookup import _food
from database.ledger.nutrition import NutritionMealGenerationCacheKey, NutritionPlanVersion
from database.ledger.nutrition_swap_foods import RETIRED_STAPLES, library_food, swap_allowed

MEAL_GENERATION_CACHE_VERSION = 14  # 14: a day that misses its targets is searched for wider (#1225); 13: 30 g of carbs before training (#1246), no fried food (#1247); 12: a swap may add one small side and raise cooking fat (#1220); 11: foods with the wrong nutrition record (#1215); 10: per-meal amount maximums for cheese, raw onion, and cooked oats (#1195); 9: animal protein in main meals and eggs at breakfast (#1191); 8: before-training meal rules (#1176); 7: carried-over swaps checked against meal rules (#1185); 6: meal combinations, weekly limits, protein ceiling (#1159); 5: organ-meat limits (2026-12-07); 4: Staple allergens (#967)


#: How much further from the targets different meals may be when the current ones already miss them (#1241).
_OTHER_MEALS_GAP_SLACK = 1e-4
_RELAXED_FLAGS = ("animal_protein_relaxed", "meal_amount_limits_relaxed")


def meal_combinations_enabled() -> bool:
    """Default-on kill switch for the approved meal combinations builder (#1159)."""
    return os.getenv("MEAL_COMBINATIONS_ENABLED", "1").strip().lower() not in {"0", "false", "off", "no"}


def before_training_meals_enabled() -> bool:
    """Default-on kill switch for before-training meal rules (#1176)."""
    return os.getenv("BEFORE_TRAINING_MEALS_ENABLED", "1").strip().lower() not in {"0", "false", "off", "no"}


def animal_protein_meals_enabled() -> bool:
    """Default-on kill switch for animal protein in main meals and eggs at breakfast (#1191)."""
    return os.getenv("ANIMAL_PROTEIN_MEALS_ENABLED", "1").strip().lower() not in {"0", "false", "off", "no"}


def training_snack_enabled() -> bool:
    """Default-on kill switch for the snack before evening training (#1176)."""
    return os.getenv("TRAINING_SNACK_ENABLED", "1").strip().lower() not in {"0", "false", "off", "no"}


def built_under_older_rules(ledger, payload) -> bool:
    """True when saved meals were pinned before a meal rule that is on today (#1159).

    Only the pinned builder input counts: a Player's own swap may bend a rule
    without making the plan an old one.
    """
    rules = active_meal_rules(reviewed_staples(ledger))
    if rules is None:
        return False
    pinned = (payload or {}).get("generation_requests") or {}
    if not pinned:
        return True
    switched_on = {
        "before_training_rules": before_training_meals_enabled(),
        "animal_protein_rule": animal_protein_meals_enabled(),
        "meal_amount_limits": meal_amount_limits_enabled(),
    }
    return lacks_training_snack(ledger, payload) or any(
        frozen.get("rules") != rules
        or any(is_fried(food) for food in frozen.get("staples") or ())
        or any(on and not frozen.get(name) for name, on in switched_on.items())
        for frozen in pinned.values()
    )


def lacks_training_snack(ledger, payload) -> bool:
    """True when pinned meals were built before the snack their Meal setup now gets (#1176)."""
    frozen = ((payload or {}).get("generation_requests") or {}).get("training_day")
    if not frozen or frozen.get("rules") is None or frozen.get("training_snack"):
        return False
    return bool(_training_snack(ledger.get_meal_setup(), "training_day", before_training_meals_enabled()))


def _training_snack(setup, day_type, before_training_rules) -> bool | None:
    """Whether the builder adds the snack; None keeps the Meal setup's own slots."""
    if day_type != "training_day" or not before_training_rules or not training_snack_enabled():
        return None
    return needs_training_snack(setup) or None


def meal_amount_limits_enabled() -> bool:
    """Default-on kill switch for per-meal amount maximums (#1195; ``MEAL_AMOUNT_LIMITS_ENABLED``)."""
    return _meal_amount_limits_enabled()

if TYPE_CHECKING:
    from database.ledger.handle import TrainingLedger


def reviewed_staples(ledger: TrainingLedger):
    # An unseeded catalog is a supported deployment state, not an error fallback.
    if not ledger.conn.execute(
        "SELECT 1 FROM catalog.sqlite_master WHERE type='table' AND name='foods'"
    ).fetchone():
        return []
    rows = ledger.conn.execute(
        "SELECT * FROM catalog.foods WHERE reviewed=1 AND hidden=0 "
        "AND staple_roles_json<>'[]' ORDER BY staple_order, id"
    ).fetchall()
    return [_food(row) for row in rows]


def _swaps(variant):
    return {meal["slot"]: {food["role"]: food["id"] for food in meal["foods"]
                           if food.get("swapped") and food.get("role")}
            for meal in variant.get("meals", [])}


def meals_still_allowed(ledger, meals):
    current = {food["id"]: food for food in reviewed_staples(ledger)}
    for food in (food for meal in meals for food in meal["foods"]):
        if food["id"] in RETIRED_STAPLES and food["id"] not in current:
            retired = library_food(ledger, food["id"])
            if retired is not None:
                current[food["id"]] = retired
    restrictions = ledger.get_meal_setup()["restrictions"]
    return all(swap_allowed(library_food(ledger, food["id"]), restrictions) if food.get("swapped")
               else food["id"] in current and not (
                   set(restriction_reasons(current[food["id"]], restrictions)) - {"disliked"})
               for meal in meals for food in meal["foods"])


def _allowed_swaps(ledger, previous, day_type, restrictions):
    variant = previous.get("variants", {}).get(day_type, {})
    saved = (_swaps(variant) if variant.get("meals")
             else previous.get("swaps", {}).get(day_type, {}))
    foods = {food_id: library_food(ledger, food_id)
             for roles in saved.values() for food_id in roles.values()}
    allowed = {food_id: food for food_id, food in foods.items() if swap_allowed(food, restrictions)}
    return {slot: {role: food_id for role, food_id in roles.items() if food_id in allowed}
            for slot, roles in saved.items()}, allowed


def _variant_targets(targets):
    options = targets if any(key in targets for key in ("daily", "training_day", "rest_day")) else {"daily": targets}
    return {day_type: options.get(day_type) or options.get("daily") or options.get("training_day") or options.get("rest_day")
            for day_type in ("training_day", "rest_day")}


def meal_switch_enabled(ledger, plan, payload):
    if plan["author"] == "Coach":
        return bool(payload and payload.get("enabled"))
    preference = ledger.get_nutrition_meal_preference()
    if preference is not None:
        return preference
    return bool(payload.get("enabled")) if payload and "enabled" in payload else True


def day_type_days_per_week(ledger, day_type):
    """How many days a week this day menu repeats, from today's schedule."""
    schedule = ledger.get_schedule_effective_on(ledger.ledger_id, date.today().isoformat())
    training = len(schedule["weekdays"]) if schedule else 0
    return training if day_type == "training_day" else 7 - training


def _liver_allowed(ledger, day_type):
    return liver_allowed(day_type_days_per_week(ledger, day_type))


def active_meal_rules(staples):
    """Return loaded meal combination rules when enabled and supported by ``staples`` (#1159)."""
    if not meal_combinations_enabled():
        return None
    rules = load_meal_combinations()
    if not catalog_supports_combinations(staples, rules):
        return None
    return rules


def _rules_and_limits_for_ledger(ledger, setup, staples):
    """Return ``(rules, allowances_by_day_type, protein_ceiling_g)`` when enabled (#1159)."""
    rules = active_meal_rules(staples)
    if rules is None:
        return None, None, None
    from service import nutrition as nutrition_service

    schedule = ledger.get_schedule_effective_on(ledger.ledger_id, date.today().isoformat())
    training_days = len(schedule["weekdays"]) if schedule else 0
    profile = ledger.get_nutrition_profile() or {}
    sex = profile.get("gender")
    conditions = setup.get("restrictions", {}).get("health_conditions") or ()
    allowances = weekly_allowances(training_days, sex, conditions)
    weight_kg = profile.get("weight_kg")
    protein_ceiling_g = (
        nutrition_service.health_protein_cap(ledger, float(weight_kg))
        if weight_kg is not None
        else nutrition_service.failure_doctor_protein_limit(ledger)
    )
    return rules, allowances, protein_ceiling_g


def _variant_requests(
    ledger, targets, previous, *, low_budget=True, budget_choice=None, training_snack=True,
):
    """Pinned builder inputs per day type.

    A Coach's plan uses neither the Low budget option (#1192) nor the added
    training snack (#1176): the Coach decides the Meal slots.
    """
    setup = ledger.get_meal_setup()
    staples = reviewed_staples(ledger)
    selected_targets = _variant_targets(targets)
    rules, allowances, protein_ceiling_g = _rules_and_limits_for_ledger(ledger, setup, staples)
    before_training_rules = before_training_meals_enabled() if rules is not None else None
    animal_protein_rule = animal_protein_meals_enabled() if rules is not None else None
    meal_amount_limits = meal_amount_limits_enabled()
    requests = {}
    swaps = {}
    for day_type in ("training_day", "rest_day"):
        swaps[day_type], swap_foods = _allowed_swaps(ledger, previous, day_type, setup["restrictions"])
        requests[day_type] = MealGenerationInput(
            targets=selected_targets[day_type], setup=setup, training_day=day_type == "training_day", staples=without_fried(staples),
            swaps=swaps[day_type], swap_foods=swap_foods, liver_allowed=_liver_allowed(ledger, day_type),
            rules=rules,
            limits=allowances[day_type] if allowances is not None else None,
            protein_ceiling_g=protein_ceiling_g,
            before_training_rules=before_training_rules,
            animal_protein_rule=animal_protein_rule,
            meal_amount_limits=meal_amount_limits,
            training_snack=_training_snack(setup, day_type, before_training_rules) if training_snack else None,
        )
    if low_budget:
        from service.low_budget import builder_fields

        fields = builder_fields(ledger, lambda: requests, choice=budget_choice)
        if fields:
            requests = {day_type: replace(request, **fields[day_type]) for day_type, request in requests.items()}
            # Swaps that would take the week over the budget are not carried over (#1267).
            swaps = {day_type: {} if "swaps" in fields[day_type] else kept for day_type, kept in swaps.items()}
    return requests, swaps


def variant_generation_requests(ledger, plan) -> dict[str, MealGenerationInput]:
    """Return the pinned MealGenerationInput per day type, or build them without saving."""
    payload = json.loads(plan["meals_json"]) if plan["meals_json"] else None
    targets = json.loads(plan["targets_json"])
    use_pinned = bool(payload and payload.get("enabled") and meal_switch_enabled(ledger, plan, payload))
    pinned = payload.get("generation_requests") or {} if use_pinned else {}
    fallback_requests = None
    requests: dict[str, MealGenerationInput] = {}
    for day_type in ("training_day", "rest_day"):
        frozen = pinned.get(day_type)
        if frozen is not None:
            requests[day_type] = MealGenerationInput(**frozen)
        else:
            if fallback_requests is None:
                fallback_requests, _ = _variant_requests(ledger, targets, payload or {})
            requests[day_type] = fallback_requests[day_type]
    return requests


def request_inputs(request) -> dict:
    """The request as saved and hashed. Unset newer fields stay out, so earlier plans keep their keys (#1241, #1245)."""
    return deepcopy(request_inputs_to_hash(request))


def request_inputs_to_hash(request) -> dict:
    """``request_inputs`` without its copy, which costs more than the hash. Only for reading."""
    inputs = {item.name: getattr(request, item.name) for item in fields(request)}
    for name in ("day_budget_egp", "avoid_proteins"):
        if inputs[name] is None:
            del inputs[name]
    return inputs


def _variant_fingerprint(
    request,
    replacements,
    *,
    checked: bool = False,
    strict_swaps: bool = False,
    limit_context: dict | None = None,
    doctor_protein_limit: int | None = None,
):
    payload = {
        "version": MEAL_GENERATION_CACHE_VERSION,
        "request": request_inputs_to_hash(request),
        "replacements": replacements,
        "checked": checked,
    }
    if replacements:
        payload["balanced_swaps"] = balanced_swaps_enabled()
        payload["swap_sides"] = swap_sides_enabled()
    if checked:
        payload["strict_swaps"] = strict_swaps
        payload["limit_context"] = limit_context
        payload["doctor_protein_limit"] = doctor_protein_limit
    content = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _ledger_database_identity(ledger):
    """Separate worker-cache entries for reused ledger ids in different stores."""
    database_path = next(
        (row[2] for row in ledger.conn.execute("PRAGMA database_list") if row[1] == "main"),
        "",
    )
    return database_path or f"connection:{id(ledger.conn)}"


def _variant_generation_key(ledger, entry_date, day_type, fingerprint):
    identity = _ledger_database_identity(ledger)
    return f"{ledger.ledger_id}:{identity}:{entry_date}:{day_type}:{fingerprint}"


def _cheapest_generation_key(ledger, day_type, request):
    """One key for one cheapest-day search, whoever asks and on whatever day (#1240).

    The two lowest costs, a changed budget and a later read all ask for the same
    search; swaps made after it do not change it.
    """
    swaps = {slot: roles for slot, roles in (request.swaps or {}).items() if roles}
    searched = replace(request, swaps=swaps, swap_foods=request.swap_foods if swaps else {})
    return _variant_generation_key(ledger, "low-budget", day_type, _variant_fingerprint(searched, []))


def _save_generation_cache_if_writable(ledger, cache_key, variant):
    if not ledger.conn.execute("PRAGMA query_only").fetchone()[0]:
        ledger.save_nutrition_meal_generation_cache(cache_key, variant)


def _food_cache_identity(ledger):
    if not ledger.conn.execute(
        "SELECT 1 FROM catalog.sqlite_master WHERE type='table' AND name='foods'"
    ).fetchone():
        return "unseeded", []
    if ledger.conn.execute(
        "SELECT 1 FROM catalog.sqlite_master WHERE type='table' AND name='food_search_revision'"
    ).fetchone():
        revision = ledger.conn.execute(
            "SELECT counter FROM catalog.food_search_revision WHERE id=1"
        ).fetchone()[0]
        return f"revision:{revision}", None
    staples = reviewed_staples(ledger)
    content = json.dumps(staples, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(content.encode("utf-8")).hexdigest(), staples


def _meal_cache_fingerprint(
    targets, setup, training_day, food_identity, liver_ok=True,
    *, rules_enabled=False, limits=None, protein_ceiling_g=None,
    before_training_rules=None, animal_protein_rule=None,
    meal_amount_limits=None, budget_fields=None, training_snack=None,
):
    content = json.dumps({"version": MEAL_GENERATION_CACHE_VERSION, "targets": targets, "setup": setup,
                          "training_day": training_day, "food_identity": food_identity, "liver": liver_ok,
                          "rules_enabled": rules_enabled, "limits": limits,
                          "protein_ceiling_g": protein_ceiling_g,
                          "before_training_rules": before_training_rules,
                          "animal_protein_rule": animal_protein_rule,
                          "meal_amount_limits": meal_amount_limits,
                          **({"budget_fields": budget_fields} if budget_fields else {}),
                          **({"training_snack": True} if training_snack else {})},
                         sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


@dataclass
class _VariantCache:
    ledger: TrainingLedger
    plan_version_id: int
    entry_date: str
    setup: dict
    food_identity: str
    staples: list[dict] | None
    # Low budget builder fields per day type (#1192); empty for the normal builder.
    budget_fields: dict = field(default_factory=dict)
    # False for a Coach's plan: the Coach decides the Meal slots (#1176).
    player_plan: bool = True

    def get_or_generate(self, day_type, targets):
        liver_ok = _liver_allowed(self.ledger, day_type)
        if self.staples is None:
            self.staples = reviewed_staples(self.ledger)
        rules, allowances, protein_ceiling_g = _rules_and_limits_for_ledger(
            self.ledger, self.setup, self.staples,
        )
        day_limits = allowances[day_type] if allowances is not None else None
        before_training_rules = before_training_meals_enabled() if rules is not None else None
        animal_protein_rule = animal_protein_meals_enabled() if rules is not None else None
        meal_amount_limits = meal_amount_limits_enabled()
        training_snack = (
            _training_snack(self.setup, day_type, before_training_rules) if self.player_plan else None
        )
        budget_fields = self.budget_fields.get(day_type) or {}
        fingerprint = _meal_cache_fingerprint(
            targets, self.setup, day_type == "training_day", self.food_identity, liver_ok,
            rules_enabled=rules is not None, limits=day_limits, protein_ceiling_g=protein_ceiling_g,
            before_training_rules=before_training_rules,
            animal_protein_rule=animal_protein_rule,
            meal_amount_limits=meal_amount_limits,
            budget_fields=budget_fields,
            training_snack=training_snack,
        )
        cache_key = NutritionMealGenerationCacheKey(
            self.entry_date, self.plan_version_id, fingerprint, day_type,
        )
        variant = self.ledger.get_nutrition_meal_generation_cache(cache_key)
        if variant is not None:
            return variant
        request = MealGenerationInput(
            targets=targets, setup=self.setup, training_day=day_type == "training_day", staples=without_fried(self.staples),
            liver_allowed=liver_ok, rules=rules, limits=day_limits, protein_ceiling_g=protein_ceiling_g,
            before_training_rules=before_training_rules,
            animal_protein_rule=animal_protein_rule,
            meal_amount_limits=meal_amount_limits,
            training_snack=training_snack,
            **budget_fields,
        )
        generation_key = (
            _variant_generation_key(self.ledger, self.entry_date, day_type, fingerprint)
            if request.food_prices is None else _cheapest_generation_key(self.ledger, day_type, request)
        )
        variant = generate_meals_bounded(request, generation_key)
        _save_generation_cache_if_writable(self.ledger, cache_key, variant)
        return variant


def _swaps_from_before_rules(previous, swaps, requests):
    """Mark day types whose carried-over swaps were made under weaker rules.

    That is a payload without rules (#1185), or the one-meal rule of the Low
    budget option when the new meals follow the full rule (#1192).
    """
    prev_requests = (previous or {}).get("generation_requests") or {}
    prev_variants = (previous or {}).get("variants") or {}
    prev_marks = (previous or {}).get("swaps_from_before_rules") or {}
    marked = {}
    for day_type in ("training_day", "rest_day"):
        if not any((swaps.get(day_type) or {}).values()):
            continue
        prev_frozen = prev_requests.get(day_type)
        prev_built = bool((prev_variants.get(day_type) or {}).get("meals"))
        leaves_one_meal_rule = (
            prev_frozen is not None
            and prev_frozen.get("one_animal_meal")
            and not requests[day_type].one_animal_meal
        )
        if (
            prev_frozen is None
            or prev_frozen.get("rules") is None
            or leaves_one_meal_rule
            or (prev_marks.get(day_type) and not prev_built)
        ):
            marked[day_type] = True
    return marked


def generate_variants(
    ledger, targets, previous, *, low_budget=True, budget_choice=None, training_snack=True,
):
    """Pin inputs now; solve each day type only when a reader requests it.

    The Player's Low budget choice is followed here, so every rebuild keeps it
    (#1192). ``budget_choice`` stands in for a choice that is not saved yet.
    """
    requests, swaps = _variant_requests(
        ledger, targets, previous, low_budget=low_budget, budget_choice=budget_choice,
        training_snack=training_snack,
    )
    payload = {"enabled": True, "variants": {}, "swaps": swaps, "targets_changed": False,
               "generation_requests": {day_type: request_inputs(request) for day_type, request in requests.items()}}
    marked = _swaps_from_before_rules(previous, swaps, requests)
    if marked:
        payload["swaps_from_before_rules"] = marked
    return payload


def _enforce_doctor_protein_meal_limit(ledger, plan, variant):
    if plan["author"] != "Player" or variant.get("status") != "ready":
        return variant
    from service import nutrition as nutrition_service

    if nutrition_service.meals_exceed_doctor_protein(ledger, variant):
        return {"status": "unavailable", "reason": "protein_limit", "meals": []}
    return variant


def _rebuild_variant(base_variant, meals):
    totals = {key: sum(meal["totals"][key] for meal in meals) for key in TARGET_KEYS}
    targets = {key: sum(meal["targets"][key] for meal in meals) for key in TARGET_KEYS}
    return {**base_variant, "meals": meals, "totals": totals, "gap_note": day_gap_note(totals, targets)}


def _carried_swaps_for_day(request: MealGenerationInput, replacements):
    """Collect allowed carried-over swaps by slot -> role -> food dict."""
    restrictions = request.setup["restrictions"]
    by_slot: dict[str, dict[str, dict]] = {}
    for slot, roles in (request.swaps or {}).items():
        for role, swap_id in (roles or {}).items():
            if role not in ROLES or not swap_id:
                continue
            food = next(
                (f for f in request.staples if str(f["id"]) == str(swap_id) and _food_allowed(f, restrictions)),
                None,
            )
            if food is None:
                explicit = (request.swap_foods or {}).get(swap_id)
                if explicit and _food_allowed(explicit, restrictions):
                    food = explicit
            if food is not None:
                by_slot.setdefault(slot, {})[role] = food
    for entry in replacements or ():
        slot = entry.get("slot")
        role = entry.get("role")
        food = entry.get("food")
        if slot and role in ROLES and isinstance(food, dict):
            by_slot.setdefault(slot, {})[role] = food
    return by_slot


def _try_apply_meal_swaps(base_meal, role_swaps, *, food_details=None, meal_amount_limits=None):
    current = base_meal
    for role, food in role_swaps:
        try:
            current = swap_meal(
                current, role, food, food_details=food_details, replay=True,
                meal_amount_limits=meal_amount_limits,
            )
        except ValueError:
            return None
    return current


def _is_personal_food(food: dict) -> bool:
    """True for Player personal/non-staple foods (matching nutrition_swap_foods.py)."""
    return food.get("kind") == "personal_food" or not food.get("staple_roles")


def _meal_passes_combination(
    rules, slot, foods, *, strict: bool, personal_ids: frozenset[str], animal_mode: str | None = None,
) -> bool:
    if strict:
        if any(str(f["id"]) not in personal_ids and not food_groups(rules, f) for f in foods):
            return False
    return meal_matches_combination(rules, slot, foods, animal_mode=animal_mode)


def _request_animal_mode(request: MealGenerationInput, slot: str, *, relaxed: bool = False) -> str:
    if relaxed or not request.animal_protein_rule:
        return "off"
    return animal_protein_slot_mode(
        request.rules, slot, request.staples, request.setup["restrictions"], enabled=True,
    )


def _animal_modes(request: MealGenerationInput, meals, *, relaxed: bool = False) -> dict[str, str]:
    """The animal-protein mode of each meal, following the one-meal rule when it is in force (#1192)."""
    modes = {meal["slot"]: _request_animal_mode(request, meal["slot"], relaxed=relaxed) for meal in meals}
    if request.one_animal_meal and not relaxed:
        return one_meal_slot_modes(request.rules, meals, modes)
    return modes


def _lost_the_animal_meal(request: MealGenerationInput, meals, *, relaxed: bool = False) -> bool:
    """True when a day under the one-meal rule has no animal protein meal left (#1192)."""
    if relaxed or not request.one_animal_meal:
        return False
    modes = {meal["slot"]: _request_animal_mode(request, meal["slot"]) for meal in meals}
    return not day_has_animal_meal(request.rules, meals, modes)


def _has_never_alone_swap(request: MealGenerationInput, replacements) -> bool:
    forbidden = never_alone_ids(request.rules)
    if not forbidden:
        return False
    if any(
        str(food_id) in forbidden
        for roles in (request.swaps or {}).values()
        for food_id in (roles or {}).values()
        if food_id
    ):
        return True
    return any(
        str((entry.get("food") or {}).get("id", "")) in forbidden
        for entry in (replacements or ())
    )


def _apply_carried_swaps_with_rules(
    ledger, plan, day_type, base_variant, request, replacements, *, strict: bool = False,
):
    """Apply carried-over swaps to a freshly generated variant under ``request.rules`` (#1185)."""
    if base_variant.get("status") != "ready" or not base_variant.get("meals"):
        return base_variant
    by_slot = _carried_swaps_for_day(request, replacements)
    if not by_slot:
        return base_variant

    rules = request.rules
    forbidden = never_alone_ids(rules)
    personal_ids = frozenset(
        str(food["id"])
        for roles in by_slot.values()
        for food in roles.values()
        if _is_personal_food(food) and str(food["id"]) not in forbidden
    )
    base_meals = list(base_variant["meals"])
    meals: list[dict] = []
    kept_per_meal: list[list[tuple[str, dict]]] = []

    relaxed = bool(base_variant.get("animal_protein_relaxed"))
    animal_modes = _animal_modes(request, base_meals, relaxed=relaxed)
    for base_meal in base_meals:
        slot = base_meal["slot"]
        slot_animal_mode = animal_modes[slot]
        slot_roles = by_slot.get(slot) or {}
        meal_roles = {f.get("role") for f in base_meal.get("foods") or () if f.get("role")}
        ordered = [
            (role, slot_roles[role])
            for role in ROLES
            if role in slot_roles and role in meal_roles and str(slot_roles[role]["id"]) not in forbidden
        ]
        if not ordered:
            meals.append(base_meal)
            kept_per_meal.append([])
            continue

        all_applied = _try_apply_meal_swaps(
            base_meal, ordered, food_details=swap_details(request.staples, request.setup["restrictions"]),
            meal_amount_limits=bool(request.meal_amount_limits),
        )
        if all_applied is not None and _meal_passes_combination(
            rules, slot, all_applied["foods"], strict=strict, personal_ids=personal_ids,
            animal_mode=slot_animal_mode,
        ):
            meals.append(all_applied)
            kept_per_meal.append(list(ordered))
            continue

        current = base_meal
        kept: list[tuple[str, dict]] = []
        for role, food in ordered:
            trial = _try_apply_meal_swaps(
                current, [(role, food)], food_details=swap_details(request.staples, request.setup["restrictions"]),
                meal_amount_limits=bool(request.meal_amount_limits),
            )
            if trial is not None and _meal_passes_combination(
                rules, slot, trial["foods"], strict=strict, personal_ids=personal_ids,
                animal_mode=slot_animal_mode,
            ):
                current = trial
                kept.append((role, food))
        meals.append(current)
        kept_per_meal.append(kept)

    if not any(kept_per_meal):
        return base_variant

    from service import meal_rules, nutrition as nutrition_service

    day_weights, sex, conditions = meal_rules.player_limit_context(ledger)
    base_excess = meal_rules.limit_excess({day_type: base_variant}, day_weights, sex, conditions)
    check_doctor = plan is None or plan["author"] == "Player"
    ceiling = float(request.protein_ceiling_g) if request.protein_ceiling_g is not None else None
    base_protein = float((base_variant.get("totals") or {}).get("protein_g") or 0.0)

    def _breaks_day(variant):
        if _lost_the_animal_meal(request, variant["meals"], relaxed=relaxed):
            return True
        if check_doctor and nutrition_service.meals_exceed_doctor_protein(ledger, variant):
            return True
        if ceiling is not None:
            cand_protein = float((variant.get("totals") or {}).get("protein_g") or 0.0)
            if cand_protein > ceiling + 1e-6 and cand_protein > base_protein + 1e-6:
                return True
        after_excess = meal_rules.limit_excess({day_type: variant}, day_weights, sex, conditions)
        return bool(meal_rules.excess_increased(base_excess, after_excess))

    candidate = _rebuild_variant(base_variant, meals)
    while _breaks_day(candidate):
        meal_idx = next((idx for idx in range(len(meals) - 1, -1, -1) if kept_per_meal[idx]), None)
        if meal_idx is None:
            return base_variant
        meal_kept = kept_per_meal[meal_idx]
        fixed = False
        if len(meal_kept) > 1:
            for drop_idx in range(len(meal_kept) - 1, -1, -1):
                remaining = meal_kept[:drop_idx] + meal_kept[drop_idx + 1:]
                trial_meal = _try_apply_meal_swaps(
                    base_meals[meal_idx], remaining, food_details=swap_details(request.staples, request.setup["restrictions"]),
                    meal_amount_limits=bool(request.meal_amount_limits),
                )
                slot_animal_mode = animal_modes[base_meals[meal_idx]["slot"]]
                if trial_meal is None or not _meal_passes_combination(
                    rules, base_meals[meal_idx]["slot"], trial_meal["foods"],
                    strict=strict, personal_ids=personal_ids,
                    animal_mode=slot_animal_mode,
                ):
                    continue
                trial_meals = meals[:meal_idx] + [trial_meal] + meals[meal_idx + 1:]
                trial_variant = _rebuild_variant(base_variant, trial_meals)
                if not _breaks_day(trial_variant):
                    meals = trial_meals
                    kept_per_meal[meal_idx] = remaining
                    candidate = trial_variant
                    fixed = True
                    break
        if not fixed:
            meals[meal_idx] = base_meals[meal_idx]
            kept_per_meal[meal_idx] = []
            candidate = _rebuild_variant(base_variant, meals)

    return candidate if any(kept_per_meal) else base_variant


def _variant_follows_day_rules(
    ledger, plan, day_type, variant, request, base_variant, *, strict: bool, personal_ids: frozenset[str],
) -> bool:
    if variant.get("status") != "ready" or not variant.get("meals"):
        return False
    rules = request.rules
    forbidden = never_alone_ids(rules)
    relaxed = bool(variant.get("animal_protein_relaxed") or base_variant.get("animal_protein_relaxed"))
    if _lost_the_animal_meal(request, variant["meals"], relaxed=relaxed):
        return False
    animal_modes = _animal_modes(request, variant["meals"], relaxed=relaxed)
    for meal in variant["meals"]:
        foods = meal.get("foods") or []
        if forbidden and any(str(f["id"]) in forbidden for f in foods):
            return False
        slot_animal_mode = animal_modes[meal["slot"]]
        if not _meal_passes_combination(
            rules, meal["slot"], foods, strict=strict, personal_ids=personal_ids,
            animal_mode=slot_animal_mode,
        ):
            return False

    from service import meal_rules, nutrition as nutrition_service

    if (plan is None or plan["author"] == "Player") and nutrition_service.meals_exceed_doctor_protein(ledger, variant):
        return False
    if request.protein_ceiling_g is not None:
        ceiling = float(request.protein_ceiling_g)
        cand_protein = float((variant.get("totals") or {}).get("protein_g") or 0.0)
        base_protein = float((base_variant.get("totals") or {}).get("protein_g") or 0.0)
        if cand_protein > ceiling + 1e-6 and cand_protein > base_protein + 1e-6:
            return False
    day_weights, sex, conditions = meal_rules.player_limit_context(ledger)
    base_excess = meal_rules.limit_excess({day_type: base_variant}, day_weights, sex, conditions)
    after_excess = meal_rules.limit_excess({day_type: variant}, day_weights, sex, conditions)
    return not meal_rules.excess_increased(base_excess, after_excess)


def _generate_normal(ledger, entry_date, day_type, request, replacements):
    key = (
        _variant_generation_key(ledger, entry_date, day_type, _variant_fingerprint(request, replacements))
        if request.food_prices is None else _cheapest_generation_key(ledger, day_type, request)
    )
    return swap_day(
        generate_meals_bounded(request, key),
        replacements,
        food_details=swap_details(request.staples, request.setup["restrictions"]),
        replay=True,
        meal_amount_limits=bool(request.meal_amount_limits),
    )


def _generate_and_apply_swaps(
    ledger, plan, entry_date, day_type, request, replacements, *, strict_swaps: bool = False,
):
    if request.rules is None or (not request.swaps and not replacements):
        return _generate_normal(ledger, entry_date, day_type, request, replacements)

    has_never_alone = _has_never_alone_swap(request, replacements)
    if not strict_swaps and not has_never_alone:
        normal_variant = _generate_normal(ledger, entry_date, day_type, request, replacements)
        if normal_variant.get("status") != "ready" or not normal_variant.get("meals"):
            return normal_variant
        from service import meal_rules, nutrition as nutrition_service

        check_doctor = plan is None or plan["author"] == "Player"
        breaks_doctor = check_doctor and nutrition_service.meals_exceed_doctor_protein(ledger, normal_variant)
        ceiling = float(request.protein_ceiling_g) if request.protein_ceiling_g is not None else None
        breaks_ceiling = (
            ceiling is not None
            and float((normal_variant.get("totals") or {}).get("protein_g") or 0.0) > ceiling + 1e-6
        )
        day_weights, sex, conditions = meal_rules.player_limit_context(ledger)
        normal_excess = meal_rules.limit_excess({day_type: normal_variant}, day_weights, sex, conditions)
        if not breaks_doctor and not breaks_ceiling and not any(v > 0 for v in normal_excess.values()):
            return normal_variant

    base_request = replace(request, swaps={}, swap_foods={})
    base_variant = _generate_normal(ledger, entry_date, day_type, base_request, [])
    if not strict_swaps and not has_never_alone:
        # Only fall back if normal_variant actually worsened limits or broke doctor protein/ceiling.
        if _variant_follows_day_rules(
            ledger, plan, day_type, normal_variant, request, base_variant,
            strict=False, personal_ids=frozenset(),
        ):
            return normal_variant

    helper_variant = _apply_carried_swaps_with_rules(
        ledger, plan, day_type, base_variant, request, replacements, strict=strict_swaps,
    )
    kept_swaps = {slot: roles for slot, roles in _swaps(helper_variant).items() if roles}
    if not kept_swaps:
        return base_variant

    kept_req_swaps = {
        slot: kept_roles
        for slot, roles in (request.swaps or {}).items()
        if (kept_roles := {
            role: fid
            for role, fid in (roles or {}).items()
            if str(kept_swaps.get(slot, {}).get(role, "")) == str(fid)
        })
    }
    kept_ids = {str(fid) for roles in kept_req_swaps.values() for fid in roles.values()}
    kept_req_swap_foods = {
        fid: food for fid, food in (request.swap_foods or {}).items() if str(fid) in kept_ids
    }
    kept_replacements = [
        entry for entry in (replacements or ())
        if str(kept_swaps.get(entry.get("slot"), {}).get(entry.get("role"), ""))
        == str((entry.get("food") or {}).get("id", ""))
    ]
    kept_request = replace(request, swaps=kept_req_swaps, swap_foods=kept_req_swap_foods)
    regen_variant = _generate_normal(ledger, entry_date, day_type, kept_request, kept_replacements)

    by_slot = _carried_swaps_for_day(kept_request, kept_replacements)
    forbidden = never_alone_ids(request.rules)
    personal_ids = frozenset(
        str(food["id"])
        for roles in by_slot.values()
        for food in roles.values()
        if _is_personal_food(food) and str(food["id"]) not in forbidden
    )
    if _variant_follows_day_rules(
        ledger, plan, day_type, regen_variant, request, base_variant,
        strict=strict_swaps, personal_ids=personal_ids,
    ):
        return regen_variant
    return helper_variant


def sync_payload_swaps(payload, day_type, variant):
    """Keep only swaps that survived in ``variant`` on ``payload`` and clear pre-rules mark (#1185)."""
    frozen = (payload.get("generation_requests") or {}).get(day_type)
    if not frozen or frozen.get("rules") is None or variant.get("status") != "ready":
        return
    kept = {slot: roles for slot, roles in _swaps(variant).items() if roles}
    payload.setdefault("swaps", {})[day_type] = kept
    if "deferred_swaps" in payload and day_type in payload["deferred_swaps"]:
        kept_deferred = [
            entry for entry in payload["deferred_swaps"][day_type]
            if str(kept.get(entry.get("slot"), {}).get(entry.get("role"), ""))
            == str((entry.get("food") or {}).get("id", ""))
        ]
        if kept_deferred:
            payload["deferred_swaps"][day_type] = kept_deferred
        else:
            payload["deferred_swaps"].pop(day_type, None)
    marks = payload.get("swaps_from_before_rules")
    if isinstance(marks, dict):
        marks.pop(day_type, None)
        if not marks:
            payload.pop("swaps_from_before_rules", None)


def search_cheapest_days(ledger, plan, payload):
    """Search both Low budget days side by side, so ``resolve_variant`` finds them ready (#1240)."""
    solves = {}
    for day_type in payload.get("generation_requests") or {}:
        pinned = _pinned_variant_cache_request(ledger, plan, payload, day_type)
        if pinned is None:
            continue
        _cache_key, request, replacements, strict_swaps = pinned
        if request.food_prices is None:
            continue
        if strict_swaps or _has_never_alone_swap(request, replacements):
            request = replace(request, swaps={}, swap_foods={})
        solves[day_type] = request, _cheapest_generation_key(ledger, day_type, request)
    if solves:
        generate_days_bounded(solves)


def resolve_variant(ledger, plan, payload, day_type, *, write_cache: bool = True):
    saved = payload.get("variants", {}).get(day_type)
    if saved is not None:
        return _enforce_doctor_protein_meal_limit(ledger, plan, saved)
    pinned_request = _pinned_variant_cache_request(ledger, plan, payload, day_type)
    if pinned_request is None:
        return {"status": "unavailable", "reason": "staples", "meals": []}
    cache_key, request, replacements, strict_swaps = pinned_request
    variant = _resolved_generation(
        ledger, plan, cache_key, request, replacements, strict_swaps=strict_swaps, write_cache=write_cache,
    )
    checked = _enforce_doctor_protein_meal_limit(ledger, plan, variant)
    if replacements and checked.get("reason") == "protein_limit":
        base_fingerprint = _variant_fingerprint(request, [])
        base_cache_key = NutritionMealGenerationCacheKey(
            cache_key.entry_date, cache_key.plan_version_id, base_fingerprint, cache_key.variant,
        )
        base_variant = _resolved_generation(
            ledger, plan, base_cache_key, request, [], strict_swaps=strict_swaps, write_cache=write_cache,
        )
        return _enforce_doctor_protein_meal_limit(ledger, plan, base_variant)
    return checked


def save_meal_version(ledger, active, payload):
    snapshot = ledger.get_nutrition_goal_offer_snapshot(active["id"])
    return ledger.save_nutrition_plan(NutritionPlanVersion(
        goal=active["goal"], reason=json.loads(active["goal_reason_data_json"]),
        intensity=active["intensity"], daily_activity=active["daily_activity"],
        targets=json.loads(active["targets_json"]), author=active["author"],
        provenance=active["provenance"], authority_assignment_id=active["authority_assignment_id"],
        meals=payload, goal_source_snapshot=json.loads(snapshot[0]) if snapshot else None,
    ))


def _needs_meal_materialization(ledger, plan, day_type):
    payload = json.loads(plan["meals_json"]) if plan["meals_json"] else None
    return (plan["author"] == "Player" and meal_switch_enabled(ledger, plan, payload)
            and (not payload or not payload.get("enabled") or day_type not in payload.get("variants", {})))


def _can_materialize(ledger, plan, day_type):
    from service import nutrition as nutrition_service

    # Query-only callers resolve frozen inputs in memory; the next writable read saves them.
    return not (
        nutrition_service.targets_blocked(ledger)
        or nutrition_service.plan_exceeds_doctor_protein(ledger, plan)
        or ledger.conn.execute("PRAGMA query_only").fetchone()[0]
    ) and _needs_meal_materialization(ledger, plan, day_type)


def _solve_inputs(ledger, plan, day_type):
    """Identify what a solve of ``day_type`` depends on, without solving anything.

    Pinned inputs belong to the plan version. A version without them reads the
    Player's current setup, so those reads are part of the identity.
    """
    payload = json.loads(plan["meals_json"]) if plan["meals_json"] else None
    if payload and payload.get("enabled"):
        pinned = _pinned_variant_cache_request(ledger, plan, payload, day_type)
        return pinned[0] if pinned else None
    requests, _swaps_by_day = _variant_requests(
        ledger, json.loads(plan["targets_json"]), payload or {}, low_budget=False,
    )
    return (
        plan["id"],
        {day: _variant_fingerprint(request, []) for day, request in requests.items()},
        ledger.get_nutrition_budget(),
    )


def materialize_plan_meals(ledger, plan, day_type):
    """Save the shown day type's meals on a Player plan that does not hold them yet.

    Solving takes seconds, so it happens before the ledger is locked: every other
    write of this Player waits on that lock and fails after the busy timeout. The
    transaction only checks that nothing the solve used has changed, then saves.
    After a change the solved meals are dropped; the reader resolves the current
    plan in memory and a later read saves it.
    """
    if not _can_materialize(ledger, plan, day_type):
        return plan
    inputs = _solve_inputs(ledger, plan, day_type)
    payload = json.loads(plan["meals_json"]) if plan["meals_json"] else None
    if not payload or not payload.get("enabled"):
        payload = generate_variants(ledger, json.loads(plan["targets_json"]), payload or {})
    variant = resolve_variant(ledger, plan, payload, day_type)
    if variant["status"] == "ready":
        payload.setdefault("variants", {})[day_type] = variant
        sync_payload_swaps(payload, day_type, variant)
        with ledger.ledger_transaction(immediate=True):
            active = ledger.get_active_nutrition_plan()
            if (
                _can_materialize(ledger, active, day_type)
                and _solve_inputs(ledger, active, day_type) == inputs
                and _enforce_doctor_protein_meal_limit(ledger, active, variant)["status"] == "ready"
            ):
                save_meal_version(ledger, active, payload)
    return ledger.get_active_nutrition_plan()


def _pinned_variant_cache_request(ledger, plan, payload, day_type):
    frozen = payload.get("generation_requests", {}).get(day_type)
    if not payload.get("enabled") or frozen is None:
        return None
    request = MealGenerationInput(**frozen)
    replacements = payload.get("deferred_swaps", {}).get(day_type, [])
    strict_swaps = bool((payload.get("swaps_from_before_rules") or {}).get(day_type))
    checked = request.rules is not None and bool(request.swaps or replacements)
    limit_context = None
    doctor_protein_limit = None
    if checked:
        from service import meal_rules, nutrition as nutrition_service

        day_weights, sex, conditions = meal_rules.player_limit_context(ledger)
        limit_context = {
            "day_weights": day_weights,
            "sex": sex,
            "conditions": list(conditions),
        }
        if plan is None or plan["author"] == "Player":
            doctor_protein_limit = nutrition_service.failure_doctor_protein_limit(ledger)
    fingerprint = _variant_fingerprint(
        request,
        replacements,
        checked=checked,
        strict_swaps=strict_swaps,
        limit_context=limit_context,
        doctor_protein_limit=doctor_protein_limit,
    )
    # Pinned inputs belong to the immutable version, not the date of a later read.
    cache_key = NutritionMealGenerationCacheKey(
        plan["created_at"][:10], plan["id"], fingerprint, day_type,
    )
    return cache_key, request, replacements, strict_swaps


def _resolved_generation(
    ledger, plan, cache_key, request, replacements, *, strict_swaps: bool = False, write_cache: bool = True,
):
    variant = ledger.get_nutrition_meal_generation_cache(cache_key)
    if variant is None:
        variant = _generate_and_apply_swaps(
            ledger, plan, cache_key.entry_date, cache_key.variant, request, replacements,
            strict_swaps=strict_swaps,
        )
        if write_cache:
            _save_generation_cache_if_writable(ledger, cache_key, variant)
    return variant


def cached_variants_for_plan(ledger, plan, entry_date, day_type):
    targets = _variant_targets(json.loads(plan["targets_json"]))
    setup = ledger.get_meal_setup()
    food_identity, staples = _food_cache_identity(ledger)
    budget_fields = {}
    if plan["author"] == "Player":
        from service.low_budget import builder_fields

        budget_fields = builder_fields(
            ledger, lambda: _variant_requests(ledger, targets, {}, low_budget=False)[0],
        )
    cache = _VariantCache(
        ledger, plan["id"], str(entry_date), setup, food_identity, staples, budget_fields=budget_fields,
        player_plan=plan["author"] == "Player",
    )
    variant = _enforce_doctor_protein_meal_limit(ledger, plan, cache.get_or_generate(day_type, targets[day_type]))
    variants = {day_type: variant}
    return {"enabled": True, "variants": variants, "swaps": {}, "targets_changed": False}


def _solve_pinned_variants(ledger, payload, entry_date, solve):
    """Save every pinned day type's meals in the payload itself (#839).

    A Coach-authored version is never materialized by a later read, so meals
    left pinned would show on the day but leave that day's history empty.
    """
    variants = payload.setdefault("variants", {})
    for day_type, frozen in payload.get("generation_requests", {}).items():
        if day_type in variants:
            continue
        variant = solve(day_type, frozen, entry_date)
        if variant["status"] == "ready":
            variants[day_type] = variant
            sync_payload_swaps(payload, day_type, variant)
    return payload


def _solve_new_request(ledger, payload, plan=None):
    def solve(day_type, frozen, entry_date):
        request = MealGenerationInput(**frozen)
        replacements = payload.get("deferred_swaps", {}).get(day_type, [])
        strict_swaps = bool((payload.get("swaps_from_before_rules") or {}).get(day_type))
        return _generate_and_apply_swaps(
            ledger, plan, entry_date, day_type, request, replacements, strict_swaps=strict_swaps,
        )
    return solve


def generate_fresh_meals_payload(ledger, targets, entry_date: str | None = None) -> dict | None:
    """Generate fresh meals for ``targets`` without carrying over old swaps (#1180).

    Returns a ready ``meals_json`` payload when every day type generates valid meals,
    or ``None`` when meals cannot be generated under the Player's current setup/rules.
    """
    from service import nutrition as nutrition_service

    payload = generate_variants(ledger, targets, {})
    entry = entry_date or date.today().isoformat()
    solver = _solve_new_request(ledger, payload)
    variants = {}
    for day_type, frozen in payload.get("generation_requests", {}).items():
        variant = solver(day_type, frozen, entry)
        if (
            variant.get("status") != "ready"
            or not variant.get("meals")
            or nutrition_service.meals_exceed_doctor_protein(ledger, variant)
        ):
            return None
        variants[day_type] = variant
    if not variants:
        return None
    payload["variants"] = variants
    return payload


def _low_budget_check(ledger, requests, current):
    """Whether a new day keeps the week inside the Player's food budget (#1192, #1241).

    A plan that already costs more than the budget may not get dearer. A budget
    that covers the normal plan builds without prices (#1245), so they are read here.
    """
    from service import low_budget

    choice = ledger.get_nutrition_budget()
    budget = choice["weekly_budget_egp"] if low_budget.available(ledger) else None
    prices = low_budget.plan_gram_prices(ledger, next(iter(requests.values())).staples) if budget is not None else None
    if not prices:
        return lambda _chosen: True
    days = {day_type: day_type_days_per_week(ledger, day_type) for day_type in requests}

    def _weekly(variants):
        return sum(
            days[day_type] * prices.get(str(food["id"]), 0.0) * float(food["grams"])
            for day_type, variant in variants.items() for meal in variant["meals"] for food in meal["foods"]
        )

    allowed = max(float(budget), _weekly(current)) + 0.01

    def _within(chosen):
        priced = all(
            str(food["id"]) in prices
            for variant in chosen.values() for meal in variant["meals"] for food in meal["foods"]
        )
        return priced and _weekly({**current, **chosen}) <= allowed

    return _within


def _different_day(ledger, entry_date, day_type, request, current, acceptable):
    """The day with the most changed main proteins that fits as well as ``current``, or None (#1241)."""
    before = main_proteins(current)
    targets = tuple(float((request.targets or {}).get(key) or 0) for key in TARGET_KEYS)

    def _gap(variant):
        return fit_error(tuple(float(variant["totals"][key]) for key in TARGET_KEYS), targets)[0]

    current_gap = _gap(current)
    allowed_gap = current_gap + _OTHER_MEALS_GAP_SLACK if current_gap > 0 else 0.0
    mains = {slot for slot in MAIN_MEALS if slot in before}
    best, best_score = None, (0, 0)
    choices = [replace(request, avoid_proteins=avoid) for avoid in avoid_choices(request.rules, before)]
    for index, pinned in enumerate(choices):
        if request.food_prices is not None and index % 2:
            # The first choice was searched with the other day's; the next ones run in pairs (#1264).
            generate_choices_bounded([
                (choice, _cheapest_generation_key(ledger, day_type, choice)) for choice in choices[index:index + 2]
            ])
        variant = _generate_normal(ledger, entry_date, day_type, pinned, [])
        if (
            variant.get("status") != "ready"
            or not variant.get("meals")
            or _gap(variant) > allowed_gap
            or any(variant.get(flag) and not current.get(flag) for flag in _RELAXED_FLAGS)
            or not acceptable(variant)
        ):
            continue
        changed = changed_meals(before, main_proteins(variant), request.rules)
        score = (len(changed & mains), len(changed))
        if score > best_score:
            best, best_score = (pinned, variant), score
        if mains <= changed:
            break
    return best


def _search_first_choices(ledger, requests, current):
    """Search the first choice of both Low budget days side by side, so each is found ready (#1264)."""
    solves = {}
    for day_type, request in requests.items():
        choices = avoid_choices(request.rules, main_proteins(current[day_type]))
        if request.food_prices is not None and choices:
            pinned = replace(request, avoid_proteins=choices[0])
            solves[day_type] = pinned, _cheapest_generation_key(ledger, day_type, pinned)
    if solves:
        generate_days_bounded(solves)


def generate_different_meals_payload(ledger, targets, current, previous=None, entry_date: str | None = None):
    """Other meals for the same ``targets``: ``(payload, kept)``, or None when nothing differs (#1241).

    ``current`` holds the ready meals of both day types and ``previous`` their saved
    payload. ``kept`` names the ``(day_type, slot)`` whose main protein stayed. A day
    type with no other valid meals keeps its current ones, swaps included.
    """
    from service import nutrition as nutrition_service

    payload = generate_variants(ledger, targets, {})
    entry = entry_date or date.today().isoformat()
    requests = {
        day_type: MealGenerationInput(**frozen) for day_type, frozen in payload["generation_requests"].items()
    }
    within_budget = _low_budget_check(ledger, requests, current)
    chosen, kept = {}, []

    def _acceptable(day_type, variant):
        week = {**chosen, day_type: variant}
        # The Player's own meals need not follow the rules, so they never stop new ones (#1271).
        kept_days = {day: variant for day, variant in current.items() if not has_own_meals({"variants": {day: variant}})}
        return within_budget(week) and not nutrition_service.variants_break_meal_rules(ledger, {**kept_days, **week})

    _search_first_choices(ledger, requests, current)
    for day_type, request in requests.items():
        found = _different_day(
            ledger, entry, day_type, request, current[day_type],
            partial(_acceptable, day_type),
        )
        if found is not None:
            pinned, chosen[day_type] = found
            payload["generation_requests"][day_type] = request_inputs(pinned)
        elif not meals_still_allowed(ledger, current[day_type]["meals"]):
            return None
        else:
            frozen = ((previous or {}).get("generation_requests") or {}).get(day_type)
            if frozen is not None:
                payload["generation_requests"][day_type] = frozen
            payload["swaps"][day_type] = _swaps(current[day_type])
        before = main_proteins(current[day_type])
        after = main_proteins(chosen.get(day_type, current[day_type]))
        changed = changed_meals(before, after, request.rules)
        kept.extend((day_type, slot) for slot in before if slot not in changed)
    if not chosen:
        return None
    payload["variants"] = {**current, **chosen}
    return payload, kept


def meals_for_version(ledger, plan):
    if plan.meals is not None:
        return plan.meals
    active = ledger.get_active_nutrition_plan()
    if active is None:
        return generate_variants(ledger, plan.targets, {}) if plan.author == "Player" \
            and ledger.get_nutrition_meal_preference() is not False else None
    previous = json.loads(active["meals_json"]) if active["meals_json"] else None
    entry_date = (plan.created_at or datetime.now(UTC).isoformat())[:10]
    if active["author"] == "Coach":
        if not previous or not previous.get("enabled"):
            return None
        carried = {**previous, "targets_changed": previous.get("targets_changed", False)
                   or json.loads(active["targets_json"]) != plan.targets}
        if plan.author != "Coach":
            return carried
        # The meals the Player saw on the earlier version are copied as they were.
        return _solve_pinned_variants(ledger, carried, entry_date,
                                      lambda day_type, _frozen, _date: resolve_variant(ledger, active, previous, day_type))
    if not meal_switch_enabled(ledger, active, previous):
        return None
    payload = generate_variants(
        ledger, plan.targets, previous or {},
        low_budget=plan.author != "Coach", training_snack=plan.author != "Coach",
    )
    if plan.author == "Coach":
        # A Coach taking over Player meals keeps them in history from the first day.
        return _solve_pinned_variants(ledger, payload, entry_date, _solve_new_request(ledger, payload))
    return payload
