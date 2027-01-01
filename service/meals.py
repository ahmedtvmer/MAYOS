"""Enable Nutrition plan meals and copy their snapshots into the Food log."""

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import uuid4

from core.meal_edit import has_own_meals
from core.meal_generator import (
    TARGET_KEYS,
    meals_with_food_macros,
    slot_targets,
    vegan_gap_note,
)
from core.meal_setup import ADDED_SNACK_MINUTES, SLOT_MINUTES
from database.ledger.nutrition_meals import (
    cached_variants_for_plan,
    generate_variants,
    meal_switch_enabled,
    meals_still_allowed,
    resolve_variant,
    save_meal_version,
    sync_payload_swaps,
    variant_generation_requests,
)
from service import nutrition
from service.daily_reminders import GLASS_ML
from service.food_log_adherence import recompute_day
from service.today_swaps import apply_today_swaps
from service.weight_history import player_local_date


def read(ledger, today):
    state = nutrition.read(ledger, today=today)
    if state["state"] != "ready":
        active = ledger.get_active_nutrition_plan()
        return {
            "status": "unavailable", "reason": "targets", "meals": [],
            # A switch with no meals under it is never reported on (#845); a
            # saved Player or Coach choice stays in the preference and payload.
            "enabled": False,
            "plan_version_id": active["id"] if active else None,
            "author": active["author"] if active else None,
        }
    active = ledger.get_active_nutrition_plan()
    payload = json.loads(active["meals_json"]) if active["meals_json"] else None
    enabled = meal_switch_enabled(ledger, active, payload)
    schedule = ledger.get_schedule_effective_on(ledger.ledger_id, today.isoformat())
    scheduled_day_type = nutrition.scheduled_day_type(ledger, today)
    stored_day_type = ledger.get_nutrition_day_type(today)
    context = {
        "date": today.isoformat(), "plan_version_id": active["id"], "author": active["author"],
        "day_type": state["target_day_type"],
        "scheduled_day_type": scheduled_day_type,
        "day_type_changed": stored_day_type is not None and stored_day_type != scheduled_day_type,
        "has_training_schedule": bool(schedule and schedule["weekdays"]),
        "training_days_prompt_seen": ledger.training_days_prompt_seen_at() is not None,
        "enabled": enabled,
        "targets": state["targets"],
        "can_swap": active["author"] == "Player",
        "can_edit_meals": active["author"] == "Player" and meal_edit_available(ledger),
        "has_own_meals": has_own_meals(payload),
    }
    if not enabled:
        if active["author"] == "Coach":
            return {**context, "status": "unavailable", "reason": "coach", "meals": []}
        available = cached_variants_for_plan(ledger, active, today, state["target_day_type"])
        variant = available["variants"][state["target_day_type"]]
        return {**variant, **context, "status": "disabled" if variant["status"] == "ready" else "unavailable", "meals": []}
    if payload and payload.get("enabled"):
        variant = resolve_variant(ledger, active, payload, state["target_day_type"])
    else:
        available = cached_variants_for_plan(ledger, active, today, state["target_day_type"])
        variant = available["variants"][state["target_day_type"]]
    if active["author"] == "Player":
        variant = apply_today_swaps(
            ledger, variant, today, state["target_day_type"], check_restrictions=True
        )
    if variant["status"] == "ready" and not state.get("meals"):
        variant = {"status": "unavailable", "reason": "staples", "meals": []}
    result = {**variant, **context, "targets_changed": bool(payload and payload.get("targets_changed", False))}
    result["meals"] = meals_with_food_macros(result["meals"])
    result["day_totals"] = variant.get("totals")
    if (variant["status"] == "ready" and active["author"] == "Player"
            and ledger.get_meal_setup()["restrictions"].get("vegan")):
        result["gap_note"] = vegan_gap_note(variant["meals"]) or variant.get("gap_note")
    # An unavailable read reports the switch off even for default-on (#845), while
    # the saved preference and meals_json keep an explicit Player or Coach choice.
    if result["status"] == "unavailable":
        result["enabled"] = False
    return result


def day_comparison(ledger, today):
    """Compare training-day and rest-day targets and per-slot carbs for Player plans."""
    if nutrition.screening_blocks_targets(ledger):
        raise ValueError("Nutrition targets are unavailable while health screening blocks targets.")
    if nutrition.needs_doctor_protein(ledger) or nutrition.plan_exceeds_doctor_protein(ledger):
        raise ValueError(nutrition.blocked_message(ledger, "en"))
    active = ledger.get_active_nutrition_plan()
    if active is None:
        raise ValueError("An active Nutrition plan is required.")
    if active["author"] != "Player":
        raise ValueError("Day comparison is only available for Player-authored Nutrition plans.")
    schedule = ledger.get_schedule_effective_on(ledger.ledger_id, today.isoformat())
    payload = json.loads(active["meals_json"]) if active["meals_json"] else None
    saved_variants = (payload or {}).get("variants") or {}
    requests = variant_generation_requests(ledger, active)
    days = {}
    for day_type in ("training_day", "rest_day"):
        targets = nutrition.plan_targets_for_day_type(ledger, active, day_type)
        request = requests[day_type]
        saved_variant = saved_variants.get(day_type)
        if (saved_variant is not None and saved_variant.get("status") != "ready") or not request.staples:
            slots = []
        else:
            slot_input_targets = {key: targets.get(key) or 0 for key in TARGET_KEYS}
            shares = slot_targets(request, slot_input_targets)
            slots = [{"slot": slot, "carbs_g": round(share["carbs_g"])} for slot, share in shares.items()]
        water_ml = int(targets["water_ml"]) if targets.get("water_ml") is not None else None
        days[day_type] = {
            "calories": targets["calories"],
            "protein_g": targets["protein_g"],
            "carbs_g": targets["carbs_g"],
            "fat_g": targets["fat_g"],
            "water_ml": water_ml,
            "water_glasses": water_ml // GLASS_ML if water_ml is not None else None,
            "slots": slots,
        }
    return {
        "training_days": list(schedule["weekdays"]) if schedule else [],
        "training_time": requests["training_day"].setup.get("training_time"),
        "days": days,
    }


def meal_edit_available(ledger):
    from service import meal_edit

    return meal_edit.available(ledger)


def _save_player_meals(ledger, active, payload):
    return save_meal_version(ledger, {**dict(active), "provenance": "player_consented"}, payload)


PART_NAMES = {"protein": "protein", "carb": "carb", "vegetable_fat": "vegetable or fat"}
SLOT_NAMES = {"breakfast": "breakfast", "morning_snack": "the morning snack", "lunch": "lunch",
              "afternoon_snack": "the afternoon snack", "dinner": "dinner"}


def _unavailable_message(variant):
    slot, role = variant.get("missing_slot"), variant.get("missing_role")
    if variant.get("reason") == "staples" and slot in SLOT_NAMES and role in PART_NAMES:
        return (f"No {PART_NAMES[role]} fits your Food restrictions for {SLOT_NAMES[slot]}. "
                "Remove a dislike or allergy, or choose fewer meals.")
    return "Meals aren't available yet. Reviewed Staple foods and practical portions are needed."


def enable(ledger, today):
    with ledger.ledger_transaction(immediate=True):
        if nutrition.needs_doctor_protein(ledger) or nutrition.plan_exceeds_doctor_protein(ledger):
            raise ValueError(nutrition.blocked_message(ledger, "en"))
        state = read(ledger, today)
        if state.get("enabled"):
            if ledger.get_nutrition_meal_preference() is None:
                ledger.set_nutrition_meal_preference(True)
            return state
        if state["status"] not in ("disabled", "unavailable") or state.get("reason") in ("targets", "coach"):
            raise ValueError(_unavailable_message(state))
        # Rebuild from the current Staple list and Meal setup, never the pinned
        # inputs: a version pinned before a Staple fix stays unavailable (#966).
        active = ledger.get_active_nutrition_plan()
        day_type = state["day_type"]
        available = cached_variants_for_plan(ledger, active, today, day_type)
        if available["variants"][day_type]["status"] != "ready":
            raise ValueError(_unavailable_message(available["variants"][day_type]))
        payload = generate_variants(ledger, json.loads(active["targets_json"]), {})
        payload["variants"] = available["variants"]
        _save_player_meals(ledger, active, payload)
        ledger.set_nutrition_meal_preference(True)
    return read(ledger, today)


def disable(ledger, today):
    with ledger.ledger_transaction(immediate=True):
        active = ledger.get_active_nutrition_plan()
        if active is not None and active["author"] != "Player":
            raise ValueError("Your Coach sets your meals.")
        state = read(ledger, today)
        if not state.get("enabled"):
            if ledger.get_nutrition_meal_preference() is None:
                ledger.set_nutrition_meal_preference(False)
            return state
        _save_player_meals(ledger, active, {"enabled": False})
        ledger.set_nutrition_meal_preference(False)
    return read(ledger, today)


def refresh_setup(ledger):
    if nutrition.targets_blocked(ledger):
        return
    active = ledger.get_active_nutrition_plan()
    if active is None or active["author"] != "Player":
        return
    previous = json.loads(active["meals_json"]) if active["meals_json"] else None
    if not meal_switch_enabled(ledger, active, previous):
        return
    payload = generate_variants(ledger, json.loads(active["targets_json"]), previous or {})
    today = player_local_date(ledger, str(ledger.ledger_id))
    day_type = "training_day" if nutrition._is_training_day(ledger, today) else "rest_day"
    payload["variants"][day_type] = resolve_variant(ledger, active, payload, day_type)
    sync_payload_swaps(payload, day_type, payload["variants"][day_type])
    _save_player_meals(ledger, active, payload)


@dataclass(frozen=True)
class LogMealCommand:
    slot: str
    plan_version_id: int
    entry_date: date
    today: date


def _entry(food, meal, today):
    label = meal.get("log_label") or ("snack" if meal["slot"].endswith("_snack") else meal["slot"])
    minutes = SLOT_MINUTES.get(meal["slot"], SLOT_MINUTES.get(label, 16 * 60 if label == "snack" else 13 * 60))
    if meal.get("before_training_snack"):
        minutes = ADDED_SNACK_MINUTES
    return {"id": str(uuid4()), "entry_date": today.isoformat(), "kind": "library_food",
            "food_id": food["id"], "name": food["name"], "arabic_name": food["arabic_name"],
            "grams": food["grams"], "quantity": food["grams"], "unit": "grams",
            "portion_label": food["portion_label"], "portion_grams": food["portion_grams"],
            "nutrients_per_100g": food["nutrients_per_100g"],
            "nutrients": {key: round(amount * food["grams"] / 100, 2)
                          for key, amount in food["nutrients_per_100g"].items()},
            "meal_label": label,
            # Snack times retain the chosen slot when the Food log groups it.
            "logged_time": f"{minutes // 60:02d}:{minutes % 60:02d}",
            "created_at": datetime.now(UTC).isoformat(timespec="microseconds")}


def log_meal(ledger, command):
    with ledger.ledger_transaction(immediate=True):
        if nutrition.needs_doctor_protein(ledger) or nutrition.plan_exceeds_doctor_protein(ledger):
            raise ValueError(nutrition.blocked_message(ledger, "en"))
        state = read(ledger, command.today)
        if (command.entry_date != command.today or state.get("plan_version_id") != command.plan_version_id):
            raise ValueError("The day or Nutrition plan changed. Refresh meals and try again.")
        if state["status"] != "ready":
            raise ValueError("Meals aren't available yet.")
        meal = next((meal for meal in state["meals"] if meal["slot"] == command.slot), None)
        if meal is None:
            raise ValueError("This Meal slot is unavailable.")
        entries = [_entry(food, meal, command.today) for food in meal["foods"]]
        for entry in entries:
            ledger.insert_food_log_entry(entry)
        recompute_day(ledger, command.today, command.today)
    return entries


def leave_out_blocked_foods(ledger):
    """Rebuilds the Player's days that hold a food they can no longer eat (#1377).

    A day without such a food keeps its meals. Solving takes seconds, so it runs
    before the ledger is locked. None, with nothing saved, when today's meals
    can't be built or something they depend on changed meanwhile; else the new
    plan version's id.
    """
    active = ledger.get_active_nutrition_plan()
    setup = ledger.get_meal_setup()
    previous = json.loads(active["meals_json"]) if active["meals_json"] else {}
    payload = generate_variants(ledger, json.loads(active["targets_json"]), previous)
    for day_type, variant in (previous.get("variants") or {}).items():
        if variant.get("status") == "ready" and meals_still_allowed(ledger, variant["meals"]):
            payload["variants"][day_type] = variant
    today = player_local_date(ledger, str(ledger.ledger_id))
    day_type = "training_day" if nutrition._is_training_day(ledger, today) else "rest_day"
    if day_type not in payload["variants"]:
        variant = resolve_variant(ledger, active, payload, day_type)
        if variant["status"] != "ready":
            return None
        payload["variants"][day_type] = variant
        sync_payload_swaps(payload, day_type, variant)
    with ledger.ledger_transaction(immediate=True):
        now = ledger.get_active_nutrition_plan()
        if now["id"] != active["id"] or ledger.get_meal_setup() != setup or nutrition.targets_blocked(ledger):
            return None
        return _save_player_meals(ledger, active, payload)
