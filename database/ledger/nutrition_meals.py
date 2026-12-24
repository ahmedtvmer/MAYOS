"""Version-pinned meal snapshots and catalog inputs for the pure generator."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING

from core.food_swap import swap_day
from core.meal_combinations import catalog_supports_combinations, load_meal_combinations
from core.meal_generator import MealGenerationInput
from core.meal_limits import liver_allowed, weekly_allowances
from core.meal_setup import restriction_reasons
from core.meal_execution import generate_meals_bounded
from database.food_library.lookup import _food
from database.ledger.nutrition import NutritionMealGenerationCacheKey, NutritionPlanVersion
from database.ledger.nutrition_swap_foods import library_food, swap_allowed

MEAL_GENERATION_CACHE_VERSION = 6  # 6: meal combinations, weekly limits, protein ceiling (#1159); 5: organ-meat limits (2026-12-07); 4: Staple allergens (#967)


def meal_combinations_enabled() -> bool:
    """Default-on kill switch for the approved meal combinations builder (#1159)."""
    return os.getenv("MEAL_COMBINATIONS_ENABLED", "1").strip().lower() not in {"0", "false", "off", "no"}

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


def _variant_requests(ledger, targets, previous):
    setup = ledger.get_meal_setup()
    staples = reviewed_staples(ledger)
    selected_targets = _variant_targets(targets)
    rules, allowances, protein_ceiling_g = _rules_and_limits_for_ledger(ledger, setup, staples)
    requests = {}
    swaps = {}
    for day_type in ("training_day", "rest_day"):
        swaps[day_type], swap_foods = _allowed_swaps(ledger, previous, day_type, setup["restrictions"])
        requests[day_type] = MealGenerationInput(
            targets=selected_targets[day_type], setup=setup, training_day=day_type == "training_day", staples=staples,
            swaps=swaps[day_type], swap_foods=swap_foods, liver_allowed=_liver_allowed(ledger, day_type),
            rules=rules,
            limits=allowances[day_type] if allowances is not None else None,
            protein_ceiling_g=protein_ceiling_g,
        )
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


def _variant_fingerprint(request, replacements):
    content = json.dumps({"version": MEAL_GENERATION_CACHE_VERSION, "request": asdict(request),
                          "replacements": replacements},
                         sort_keys=True, separators=(",", ":"), ensure_ascii=False)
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
):
    content = json.dumps({"version": MEAL_GENERATION_CACHE_VERSION, "targets": targets, "setup": setup,
                          "training_day": training_day, "food_identity": food_identity, "liver": liver_ok,
                          "rules_enabled": rules_enabled, "limits": limits,
                          "protein_ceiling_g": protein_ceiling_g},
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

    def get_or_generate(self, day_type, targets):
        liver_ok = _liver_allowed(self.ledger, day_type)
        if self.staples is None:
            self.staples = reviewed_staples(self.ledger)
        rules, allowances, protein_ceiling_g = _rules_and_limits_for_ledger(
            self.ledger, self.setup, self.staples,
        )
        day_limits = allowances[day_type] if allowances is not None else None
        fingerprint = _meal_cache_fingerprint(
            targets, self.setup, day_type == "training_day", self.food_identity, liver_ok,
            rules_enabled=rules is not None, limits=day_limits, protein_ceiling_g=protein_ceiling_g,
        )
        cache_key = NutritionMealGenerationCacheKey(
            self.entry_date, self.plan_version_id, fingerprint, day_type,
        )
        variant = self.ledger.get_nutrition_meal_generation_cache(cache_key)
        if variant is not None:
            return variant
        request = MealGenerationInput(
            targets=targets, setup=self.setup, training_day=day_type == "training_day", staples=self.staples,
            liver_allowed=liver_ok, rules=rules, limits=day_limits, protein_ceiling_g=protein_ceiling_g,
        )
        generation_key = _variant_generation_key(self.ledger, self.entry_date, day_type, fingerprint)
        variant = generate_meals_bounded(request, generation_key)
        _save_generation_cache_if_writable(self.ledger, cache_key, variant)
        return variant


def generate_variants(ledger, targets, previous):
    """Pin inputs now; solve each day type only when a reader requests it."""
    requests, swaps = _variant_requests(ledger, targets, previous)
    return {"enabled": True, "variants": {}, "swaps": swaps, "targets_changed": False,
            "generation_requests": {day_type: asdict(request) for day_type, request in requests.items()}}


def _enforce_doctor_protein_meal_limit(ledger, plan, variant):
    if plan["author"] != "Player" or variant.get("status") != "ready":
        return variant
    from service import nutrition as nutrition_service

    if nutrition_service.meals_exceed_doctor_protein(ledger, variant):
        return {"status": "unavailable", "reason": "protein_limit", "meals": []}
    return variant


def resolve_variant(ledger, plan, payload, day_type):
    saved = payload.get("variants", {}).get(day_type)
    if saved is not None:
        return _enforce_doctor_protein_meal_limit(ledger, plan, saved)
    pinned_request = _pinned_variant_cache_request(plan, payload, day_type)
    if pinned_request is None:
        return {"status": "unavailable", "reason": "staples", "meals": []}
    cache_key, request, replacements = pinned_request
    variant = _resolved_generation(ledger, cache_key, request, replacements)
    checked = _enforce_doctor_protein_meal_limit(ledger, plan, variant)
    if replacements and checked.get("reason") == "protein_limit":
        base_fingerprint = _variant_fingerprint(request, [])
        base_cache_key = NutritionMealGenerationCacheKey(
            cache_key.entry_date, cache_key.plan_version_id, base_fingerprint, cache_key.variant,
        )
        base_variant = _resolved_generation(ledger, base_cache_key, request, [])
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


def materialize_plan_meals(ledger, plan, day_type):
    from service import nutrition as nutrition_service

    # Query-only callers resolve frozen inputs in memory; the next writable read saves them.
    if nutrition_service.targets_blocked(ledger) \
            or nutrition_service.plan_exceeds_doctor_protein(ledger, plan) \
            or ledger.conn.execute("PRAGMA query_only").fetchone()[0] \
            or not _needs_meal_materialization(ledger, plan, day_type):
        return plan
    with ledger.ledger_transaction(immediate=True):
        plan = ledger.get_active_nutrition_plan()
        if _needs_meal_materialization(ledger, plan, day_type):
            payload = json.loads(plan["meals_json"]) if plan["meals_json"] else None
            if not payload or not payload.get("enabled"):
                payload = generate_variants(ledger, json.loads(plan["targets_json"]), payload or {})
            variant = resolve_variant(ledger, plan, payload, day_type)
            if variant["status"] == "ready":
                payload.setdefault("variants", {})[day_type] = variant
                save_meal_version(ledger, plan, payload)
        return ledger.get_active_nutrition_plan()


def _pinned_variant_cache_request(plan, payload, day_type):
    frozen = payload.get("generation_requests", {}).get(day_type)
    if not payload.get("enabled") or frozen is None:
        return None
    request = MealGenerationInput(**frozen)
    replacements = payload.get("deferred_swaps", {}).get(day_type, [])
    fingerprint = _variant_fingerprint(request, replacements)
    # Pinned inputs belong to the immutable version, not the date of a later read.
    cache_key = NutritionMealGenerationCacheKey(
        plan["created_at"][:10], plan["id"], fingerprint, day_type,
    )
    return cache_key, request, replacements


def _resolved_generation(ledger, cache_key, request, replacements):
    variant = ledger.get_nutrition_meal_generation_cache(cache_key)
    if variant is None:
        key = _variant_generation_key(ledger, cache_key.entry_date, cache_key.variant, cache_key.fingerprint)
        variant = generate_meals_bounded(request, key)
        variant = swap_day(variant, replacements)
        _save_generation_cache_if_writable(ledger, cache_key, variant)
    return variant


def cached_variants_for_plan(ledger, plan, entry_date, day_type):
    targets = _variant_targets(json.loads(plan["targets_json"]))
    setup = ledger.get_meal_setup()
    food_identity, staples = _food_cache_identity(ledger)
    cache = _VariantCache(ledger, plan["id"], str(entry_date), setup, food_identity, staples)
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
    return payload


def _solve_new_request(ledger, payload):
    def solve(day_type, frozen, entry_date):
        request = MealGenerationInput(**frozen)
        replacements = payload.get("deferred_swaps", {}).get(day_type, [])
        key = _variant_generation_key(ledger, entry_date, day_type, _variant_fingerprint(request, replacements))
        return swap_day(generate_meals_bounded(request, key), replacements)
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
    payload = generate_variants(ledger, plan.targets, previous or {})
    if plan.author == "Coach":
        # A Coach taking over Player meals keeps them in history from the first day.
        return _solve_pinned_variants(ledger, payload, entry_date, _solve_new_request(ledger, payload))
    return payload
