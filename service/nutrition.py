"""Player Nutrition setup, deterministic target selection, and version storage."""

import json
import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from agent.program_blueprints import classify_goal
from core.intake_choices import GOAL_LABELS, goal_direction
from core.nutrition_targets import (ACTIVITY_FACTORS, NutritionCalculationInput, NutritionTargets,
                                    calculate_fiber_water_targets, calculate_targets)
from core.cardio_calories import estimate_cardio_calories
from core.cardio_prescriptions import parse_legacy_cardio_prescription
from core.meal_edit import as_planned
from core.meal_generator import meals_with_food_macros
from database.ledger.nutrition import NutritionPlanVersion, NutritionSetup
from database.ledger.nutrition_meals import (
    generate_different_meals_payload,
    generate_fresh_meals_payload,
    generate_variants,
    lacks_training_snack,
    materialize_plan_meals,
    meal_switch_enabled,
    meals_still_allowed,
    resolve_variant,
    reviewed_staples,
)
from service import nutrition_explanation, nutrition_pace_check
from service.nutrition_assistant_meals import meal_context, plan_food_limits_context
from service.today_swaps import apply_today_swaps


SCREENING_KEYS = (
    "pregnant_or_breastfeeding",
    "medical_condition",
    "eating_disorder",
)


@dataclass(frozen=True)
class PaceProposalDecision:
    proposal_id: int
    decision: str
    actor_role: str
    assignment_id: str | None
    today: date
MESSAGES = {
    "incomplete": ("Complete your Training profile before setting Nutrition targets.",
                   "أكمل الملف التدريبي قبل إعداد الأهداف الغذائية."),
    "under_18": ("MAYOS does not set automatic Nutrition targets for players under 18.",
                 "لا يحدد ميوس أهدافًا غذائية تلقائية لمن هم دون 18 عامًا."),
    "blocked": ("MAYOS will not set calorie targets. Please speak with a registered dietitian.",
                "لن يحدد ميوس أهداف السعرات. يُرجى التحدث إلى اختصاصي تغذية مسجل."),
    "blocked_doctor_protein": (
        "MAYOS needs your doctor's daily protein number before setting targets or meals. "
        "Send it in chat, and speak with your doctor or dietitian.",
        "MAYOS محتاج رقم البروتين اليومي من دكتورك قبل ما يحدد أهداف أو وجبات. "
        "ابعته في الشات، وتابع مع دكتورك أو أخصائي التغذية.",
    ),
    "blocked_coach_protein": (
        "Your Coach needs to update your Nutrition plan to your doctor's daily protein number "
        "before MAYOS can show it. If you no longer have a Coach, ask in chat to rebuild your Nutrition plan.",
        "مدربك محتاج يحدّث خطة الأكل على رقم البروتين اليومي من دكتورك قبل ما MAYOS يعرضها. "
        "ولو مبقاش عندك مدرب، اطلب في الشات إعادة بناء خطة الأكل.",
    ),
    "blocked_player_protein": (
        "Your current Nutrition plan is above your doctor's daily protein number. "
        "Ask in chat to rebuild your Nutrition plan.",
        "خطة أكلك الحالية أعلى من رقم البروتين اليومي من دكتورك. "
        "اطلب في الشات إعادة بناء خطة الأكل.",
    ),
}


def _message(state: str, language: str) -> str:
    return MESSAGES[state][1 if language == "ar" else 0]


def resolve_goal(current_goal: str | None, long_term_goal: str | None,
                 weight_kg: float, target_weight_kg: float | None) -> tuple[str, dict[str, Any]]:
    direction = goal_direction(current_goal)
    classified = direction if direction is not None else classify_goal(current_goal, long_term_goal)
    target_goal = None
    if target_weight_kg is not None:
        difference = target_weight_kg - weight_kg
        target_goal = "lose" if difference < -1 else "gain" if difference > 1 else "maintain"
    if target_goal is not None and (classified is None or target_goal != classified):
        return target_goal, {"code": "target_weight", "target_weight_kg": target_weight_kg}
    if direction is not None:
        # A chosen goal (#1037): the app shows the choice in the Player's language.
        return direction, {"code": "current_goal", "goal_text": GOAL_LABELS[current_goal.strip()],
                           "goal_choice": current_goal.strip()}
    if classified is not None:
        goal_text = current_goal if classify_goal(current_goal) else long_term_goal
        return classified, {"code": "current_goal", "goal_text": goal_text}
    return "maintain", {"code": "default"}


def _target_json(targets: NutritionTargets) -> dict[str, Any]:
    return {
        "calories": targets.calories, "protein_g": targets.protein_g,
        "carbs_g": targets.carbs_g, "fat_g": targets.fat_g,
        "bmr": targets.bmr, "maintenance": targets.maintenance,
        "calorie_floor": targets.calorie_floor, "floor_applied": targets.floor_applied,
        "weekly_rate_pct": targets.weekly_rate_pct,
    }


def _fill_fiber_water_defaults(state: dict[str, Any], weight_kg: float) -> None:
    options = state.get("target_options") or {"daily": state.get("targets") or {}}
    selected = state.get("targets")
    target_options = [(day, target) for day, target in options.items()
                      if isinstance(target, dict)]
    if isinstance(selected, dict) and all(target is not selected for _, target in target_options):
        target_options.append((state.get("target_day_type", "daily"), selected))
    for day_type, target in target_options:
        _fill_target_fiber_water(target, day_type, weight_kg, state)


def _apply_default_training_water(target: dict[str, Any], day_type: str, state: dict[str, Any]) -> None:
    if (day_type == "daily" and state.get("target_day_type") == "training_day"
            and target.get("water_ml_source") == "default"
            and "training_day_water_ml" in target):
        target["water_ml"] = target["training_day_water_ml"]


def _fill_target_fiber_water(target: dict[str, Any], day_type: str, weight_kg: float,
                             state: dict[str, Any]) -> None:
    had_fiber = "fiber_g" in target
    had_water = "water_ml" in target
    defaults = calculate_fiber_water_targets(int(target.get("calories", 0)), weight_kg,
                                              day_type == "training_day")
    target.setdefault("fiber_g", defaults["fiber_g"])
    target.setdefault("water_ml", defaults["water_ml"])
    target.setdefault("fiber_g_source", "coach" if had_fiber and state.get("author") == "Coach" else "default")
    target.setdefault("water_ml_source", "coach" if had_water and state.get("author") == "Coach" else "default")
    if "training_day_water_ml" not in target:
        training_default = calculate_fiber_water_targets(
            int(target.get("calories", 0)), weight_kg, True)["water_ml"]
        target["training_day_water_ml"] = (
            training_default if target["water_ml_source"] == "default" else target["water_ml"])
        target["training_day_water_ml_source"] = target["water_ml_source"]
    _apply_default_training_water(target, day_type, state)


def _goal_source(profile: dict[str, Any]) -> dict[str, Any]:
    return {"current_goal": profile.get("current_goal"),
            "long_term_goal": profile.get("long_term_goal"),
            "target_weight_kg": profile.get("target_weight_kg")}


def _offer_key(profile: dict[str, Any]) -> str:
    return json.dumps(_goal_source(profile), sort_keys=True, separators=(",", ":"))

def coach_read(ledger: Any, today: date, assignment_id: str, days: int = 14) -> dict[str, Any]:
    state = read(ledger, today=today)
    state.update(_coach_water_log(ledger, today, days))
    # Food log data is not available yet; this is the read seam for Spec B1.
    state["fiber_eaten_days"] = None
    state["adherence_days"] = _coach_adherence_days(ledger, today, days)
    state["weight_trend"] = _coach_weight_trend(ledger, today, days)
    state["authority"] = (
        "coach" if state.get("author") == "Coach"
        and state.get("authority_assignment_id") == assignment_id else "player"
    )
    if state.get("state") == "blocked" and coach_plan_exceeds_doctor_protein(ledger):
        limit = failure_doctor_protein_limit(ledger)
        state["message"] = (
            f"The current Nutrition plan is above the Player's doctor daily protein limit of {limit} g. "
            f"Update the plan to {limit} g or under."
        )
    state.pop("authority_assignment_id", None)
    state.pop("screening", None)
    state.pop("explanation", None)  # Written to the Player, not to the Coach (#1338).
    profile = ledger.get_nutrition_profile()
    if profile and _profile_is_complete(profile):
        state["calorie_floor"] = _player_calorie_floor(ledger, profile, state)
        if state.get("state") == "ready":
            state["planned_weekly_rate_pct"] = _coach_planned_rate(ledger, profile, state)
    state["next_pace_check"] = "after_21_days_of_weigh_ins"
    return state


def coach_food_log_day(ledger: Any, entry_date: date, today: date) -> dict[str, Any]:
    from service.food_log import read_day

    day = read_day(ledger, entry_date, today)
    adherence = ledger.list_nutrition_adherence(entry_date.isoformat(), entry_date.isoformat())
    return {
        "date": day["date"], "today": day["today"],
        "entries": day["entries"], "totals": day["totals"], "targets": day["targets"],
        "adherence": ({"value": adherence[0]["value"], "source": adherence[0]["source"]}
                      if adherence else None),
    }


def _coach_water_log(ledger: Any, today: date, days: int) -> dict[str, Any]:
    water_days = ledger.get_water_log_days(today - timedelta(days=days - 1), today)
    return {
        "today_water_glasses": ledger.get_water_glasses(today),
        "water_days": [
            {"date": (today - timedelta(days=offset)).isoformat(),
             "glasses": water_days.get((today - timedelta(days=offset)).isoformat(), 0)}
            for offset in range(days - 1, -1, -1)
        ],
    }


def change_water(ledger: Any, today: date, change: int) -> tuple[int, str]:
    return ledger.change_water_glasses(today, change)


def _coach_planned_rate(ledger: Any, profile: dict[str, Any], state: dict[str, Any]) -> float:
    targets = state.get("targets") or {}
    if state.get("author") != "Coach":
        rate = float(targets.get("weekly_rate_pct", 0))
        direction = -1 if state.get("goal") == "lose" else 1 if state.get("goal") == "gain" else 0
        return direction * rate
    baseline = _coach_target_baseline(
        ledger, profile, state.get("goal", "maintain"),
        state.get("daily_activity") or "mostly_sitting",
    )
    options = state.get("target_options") or {"daily": targets}
    training = options.get("training_day") or options.get("daily") or targets
    rest = options.get("rest_day") or options.get("daily") or targets
    training_days = ledger.get_nutrition_training_days(profile.get("weekly_frequency") or 0)
    average_calories = (
        float(training["calories"]) * training_days
        + float(rest["calories"]) * (7 - training_days)
    ) / 7
    weight = float(profile["weight_kg"])
    return (average_calories - baseline.maintenance) * 7 / (weight * 7700) * 100


def _coach_adherence_days(ledger: Any, today: date, days: int) -> list[dict[str, Any]]:
    start = today - timedelta(days=days - 1)
    entries = {entry["date"]: entry for entry in ledger.list_nutrition_adherence(
        start.isoformat(), today.isoformat())}
    return [
        {"date": (start + timedelta(days=offset)).isoformat(),
         "value": entries.get((start + timedelta(days=offset)).isoformat(), {}).get("value"),
         "source": entries.get((start + timedelta(days=offset)).isoformat(), {}).get("source")}
        for offset in range(days)
    ]


def _coach_weight_trend(ledger: Any, today: date, days: int) -> list[dict[str, Any]]:
    start = today - timedelta(days=days - 1)
    return [{"date": row["entry_date"], "weight_kg": row["weight_kg"]}
            for row in ledger.list_weight_history(start.isoformat(), today.isoformat())]


def _player_calorie_floor(ledger: Any, profile: dict[str, Any], state: dict[str, Any]) -> int:
    baseline = _coach_target_baseline(
        ledger, profile, state.get("goal", "maintain"),
        state.get("daily_activity") or "mostly_sitting",
    )
    return int(baseline.calorie_floor)


def save_coach_targets(
    ledger: Any, body: dict[str, Any], assignment_id: str, today: date | None = None
) -> dict[str, Any]:
    profile = _coach_profile(ledger, body["goal"])
    goal = body["goal"]
    activity = body.get("daily_activity") or profile.get("daily_activity") or "mostly_sitting"
    _require_coach_authority_confirmation(ledger, body, assignment_id)
    targets_by_day = _targets_by_day(body)
    baseline = _coach_target_baseline(ledger, profile, goal, activity)
    targets_by_day = _validate_coach_targets(
        targets_by_day, profile, baseline, max_protein_g=failure_doctor_protein_limit(ledger)
    )
    selected = targets_by_day.get("targets") or targets_by_day.get("training_day_targets")
    with ledger.ledger_transaction():
        ledger.save_nutrition_plan(NutritionPlanVersion(
            goal=goal, reason={"code": "coach"}, intensity=None, daily_activity=activity,
            targets={"daily": selected, "training_day": targets_by_day.get("training_day_targets"),
                     "rest_day": targets_by_day.get("rest_day_targets")}, author="Coach", provenance="coach",
            authority_assignment_id=assignment_id,
            goal_source_snapshot=_goal_source(profile),
        ))
    return coach_read(ledger, today or date.today(), assignment_id)


def _coach_profile(ledger: Any, goal: str) -> dict[str, Any]:
    profile = ledger.get_nutrition_profile()
    if profile is None or not _profile_is_complete(profile):
        raise ValueError("Complete the Player's Training profile before setting Nutrition targets.")
    if targets_blocked(ledger):
        raise ValueError(blocked_message(ledger, "en"))
    if int(profile["age"]) < 18 and goal == "lose":
        raise ValueError("Players under 18 may only have Maintain or Gain targets.")
    return profile


def _require_coach_authority_confirmation(ledger: Any, body: dict[str, Any], assignment_id: str) -> None:
    plan = ledger.get_active_nutrition_plan()
    holds_authority = (
        plan is not None and plan["author"] == "Coach"
        and plan["authority_assignment_id"] == assignment_id
    )
    if not holds_authority and not body.get("confirm_takeover"):
        raise ValueError("Confirm that you are taking over Nutrition authority.")


def _targets_by_day(body: dict[str, Any]) -> dict[str, Any]:
    targets = {key: body[key] for key in ("targets", "training_day_targets", "rest_day_targets")
               if body.get(key)}
    if not targets:
        raise ValueError("Set Nutrition targets.")
    return targets


def _coach_target_baseline(ledger: Any, profile: dict[str, Any], goal: str,
                           activity: str) -> NutritionTargets:
    age = int(profile["age"])
    training_days = ledger.get_nutrition_training_days(profile.get("weekly_frequency") or 0)
    inputs = NutritionCalculationInput(
        sex=profile.get("gender", "male"), age=age,
        height_cm=float(profile["height_cm"]), weight_kg=float(profile["weight_kg"]),
        daily_activity=activity, training_days=training_days, goal=goal, intensity="moderate",
    )
    if age >= 18:
        return calculate_targets(inputs)
    # Coach validation needs a floor for permitted Maintain/Gain plans; minors get no generated plan.
    bmr = 10 * inputs.weight_kg + 6.25 * inputs.height_cm - 5 * age + (5 if inputs.sex == "male" else -161)
    maintenance = bmr * (ACTIVITY_FACTORS[activity] + 0.0625 * training_days)
    floor = max(bmr, 1200 if inputs.sex == "female" else 1500)
    return NutritionTargets(0, 0, 0, 0, round(bmr, 1), round(maintenance, 1), floor, False, 0)


def _validate_coach_targets(targets_by_day: dict[str, Any], profile: dict[str, Any],
                            baseline: NutritionTargets, *,
                            max_protein_g: int | None = None) -> dict[str, dict[str, int]]:
    return {
        day_type: _validate_coach_target(day_type, target, profile, baseline, max_protein_g=max_protein_g)
        for day_type, target in targets_by_day.items()
    }


def _validate_coach_target(day_type: str, target: Any, profile: dict[str, Any],
                           baseline: NutritionTargets, *,
                           max_protein_g: int | None = None) -> dict[str, int]:
    if not isinstance(target, dict):
        raise ValueError(f"Targets for {day_type} must include calories and Macros.")
    calories = _coach_target_amount(target, "calories", day_type, minimum=1)
    macros = [_coach_target_amount(target, field, day_type, minimum=0)
              for field in ("protein_g", "carbs_g", "fat_g")]
    if max_protein_g is not None and macros[0] > max_protein_g:
        raise ValueError(
            f"Protein for {day_type} must not exceed the doctor's daily protein limit of {max_protein_g} g."
        )
    if calories < baseline.calorie_floor:
        raise ValueError(f"Calories must meet the Calorie floor of {int(baseline.calorie_floor)} kcal for {day_type}.")
    macro_calories = 4 * macros[0] + 4 * macros[1] + 9 * macros[2]
    if abs(macro_calories - calories) / calories > .05:
        raise ValueError(f"Macros must be within 5% of the {calories} kcal target for {day_type}.")
    calorie_change = calories - baseline.maintenance
    weekly_rate = abs(calorie_change) * 7 / (float(profile["weight_kg"]) * 7700) * 100
    cap = .5 if calorie_change > 0 else 1.0 if calorie_change < 0 else 0
    if weekly_rate > cap:
        raise ValueError(f"Implied weekly rate must not exceed {cap:g}% per week.")
    normalized = {"calories": calories, "protein_g": macros[0], "carbs_g": macros[1], "fat_g": macros[2]}
    normalized.update(_coach_fiber_water_targets(target, day_type, calories, profile))
    return normalized


def _coach_fiber_water_targets(target: dict[str, Any], day_type: str, calories: int,
                               profile: dict[str, Any]) -> dict[str, Any]:
    day_label = ("training_day" if day_type == "training_day_targets" else
                 "rest_day" if day_type == "rest_day_targets" else "daily")
    defaults = calculate_fiber_water_targets(calories, float(profile["weight_kg"]),
                                              day_label == "training_day")
    normalized = {}
    for field in ("fiber_g", "water_ml"):
        normalized[field], source = _coach_fiber_water_amount(
            field, target, day_type, defaults[field])
        normalized[f"{field}_source"] = source
    training_default = calculate_fiber_water_targets(calories, float(profile["weight_kg"]), True)["water_ml"]
    if normalized["water_ml_source"] == "coach":
        normalized["training_day_water_ml"] = normalized["water_ml"]
        normalized["training_day_water_ml_source"] = "coach"
    else:
        normalized["training_day_water_ml"] = training_default
        normalized["training_day_water_ml_source"] = "default"
    return normalized


def _coach_fiber_water_amount(field: str, target: dict[str, Any], day_type: str,
                              default: int) -> tuple[int, str]:
    minimum, maximum = (10, 80) if field == "fiber_g" else (1000, 6000)
    value = target.get(field)
    if value in (None, ""):
        return default, "default"
    amount = _coach_target_amount(target, field, day_type, minimum=minimum)
    if amount > maximum:
        raise ValueError(f"{field} must be between {minimum} and {maximum}.")
    if field == "water_ml" and amount % 250:
        raise ValueError("water_ml must be in 250 ml steps between 1,000 and 6,000.")
    return amount, "coach"


def _coach_target_amount(target: dict[str, Any], field: str, day_type: str, *, minimum: int) -> int:
    raw_amount = target.get(field)
    if isinstance(raw_amount, bool):
        raise ValueError(f"{day_type} {field} must be a whole number of at least {minimum}.")
    try:
        number = float(raw_amount)
    except (TypeError, ValueError):
        raise ValueError(f"{day_type} targets need a valid {field} value.") from None
    if not math.isfinite(number) or not number.is_integer() or number < minimum:
        raise ValueError(f"{day_type} {field} must be a whole number of at least {minimum}.")
    return int(number)


def setup(ledger: Any, body: dict[str, Any], today: date | None = None) -> dict[str, Any]:
    with ledger.ledger_transaction():
        return _save_setup(ledger, body, today or date.today())


def _save_setup(ledger: Any, body: dict[str, Any], today: date) -> dict[str, Any]:
    training_profile = ledger.get_nutrition_profile()
    if not _profile_is_complete(training_profile):
        return {"state": "incomplete", "targets": None,
                "message": _message("incomplete", body.get("language", "en"))}
    sex = body["sex"]
    activity = body["daily_activity"]
    answers = {key: bool(body["screening"][key]) for key in SCREENING_KEYS}
    # Picked conditions get the cautious plan, saved like a chat condition (#1061, #1161).
    picked = [c for c in (body["screening"].get("conditions") or []) if c in HEALTH_NUTRITION_CONDITIONS]
    language = body.get("language", "en")
    for condition in picked:
        if condition in _FAILURE_PAIR:
            mild_key = _FAILURE_PAIR[condition]
            mild_row = ledger.get_health_condition(mild_key)
            carried = (
                int(mild_row["doctor_protein_g"])
                if mild_row and mild_row.get("status") == "saved" and mild_row.get("doctor_protein_g")
                else None
            )
            if mild_row is not None:
                ledger.delete_health_condition(mild_key)
            existing_failure = ledger.get_health_condition(condition)
            protein_g = (existing_failure.get("doctor_protein_g") if existing_failure else None) or carried
            ledger.upsert_health_condition(condition, status="saved", offer_id=None, step=None,
                                           language=language, doctor_protein_g=protein_g)
        elif condition in _MILD_TO_FAILURE:
            failure_key = _MILD_TO_FAILURE[condition]
            if failure_key in picked:
                continue
            failure_row = ledger.get_health_condition(failure_key)
            if failure_row and failure_row.get("status") == "saved":
                continue
            ledger.upsert_health_condition(condition, status="saved", offer_id=None, step=None,
                                           language=language)
        else:
            ledger.upsert_health_condition(condition, status="saved", offer_id=None, step=None,
                                           language=language)
    if any(answers.values()) or needs_doctor_protein(ledger):
        ledger.save_nutrition_setup(NutritionSetup(
            sex=sex, daily_activity=activity, screening=answers, plan=None,
        ))
        reason = blocked_reason(ledger)
        if reason == "doctor_number_missing":
            from service import health_conditions

            health_conditions.open_failure_limit_step(ledger, language)
        return {"state": "blocked", "targets": None,
                "blocked_reason": reason,
                "message": blocked_message(ledger, language)}
    if int(training_profile["age"]) < 18:
        return {"state": "under_18", "targets": None,
                "message": _message("under_18", body.get("language", "en"))}
    return _save_first_plan(ledger, training_profile,
                            NutritionSetup(sex, activity, answers, plan=None), today)


def _profile_is_complete(training_profile: dict[str, Any] | None) -> bool:
    return training_profile is not None and all(
        training_profile.get(field) is not None for field in ("age", "height_cm", "weight_kg")
    )


def _save_first_plan(ledger: Any, training_profile: dict[str, Any], setup_request: NutritionSetup,
                     today: date) -> dict[str, Any]:
    if targets_blocked(ledger):
        ledger.save_nutrition_setup(NutritionSetup(setup_request.sex, setup_request.daily_activity,
                                                   setup_request.screening, None))
        return read(ledger, today=today)
    weight = training_profile["weight_kg"]
    goal, reason = resolve_goal(training_profile.get("current_goal"), training_profile.get("long_term_goal"),
                                float(weight), training_profile.get("target_weight_kg"))
    targets = _calculate_for(ledger, training_profile, setup_request.sex,
                             setup_request.daily_activity, goal, "moderate")
    intensity = None if goal == "maintain" else "moderate"
    plan = NutritionPlanVersion(goal, reason, intensity, setup_request.daily_activity, targets,
                                goal_source_snapshot=_goal_source(training_profile))
    ledger.save_nutrition_setup(NutritionSetup(setup_request.sex, setup_request.daily_activity,
                                               setup_request.screening, plan))
    return read(ledger, today=today)


def read(
    ledger: Any, language: str = "en", *, today: date
) -> dict[str, Any]:
    screening = ledger.get_nutrition_screening()
    answers = json.loads(screening[0]) if screening else None
    if targets_blocked(ledger):
        blocked_state = {"state": "blocked", "targets": None, "screening": answers,
                         "blocked_reason": blocked_reason(ledger),
                         "message": blocked_message(ledger, language)}
        blocked_state.update(_adherence_state(ledger, today))
        return blocked_state
    active_plan = ledger.get_active_nutrition_plan()
    if active_plan is not None and plan_exceeds_doctor_protein(ledger, active_plan):
        reason = blocked_reason(ledger, active_plan)
        if active_plan["author"] == "Coach":
            blocked_state = {
                "state": "blocked",
                "targets": None,
                "screening": answers,
                "blocked_reason": reason,
                "author": active_plan["author"],
                "authority_assignment_id": active_plan["authority_assignment_id"],
                "goal": active_plan["goal"],
                "daily_activity": active_plan["daily_activity"],
                "message": blocked_message(ledger, language, active_plan),
            }
        else:
            blocked_state = {
                "state": "blocked",
                "targets": None,
                "screening": answers,
                "blocked_reason": reason,
                "message": blocked_message(ledger, language, active_plan),
            }
        blocked_state.update(_adherence_state(ledger, today))
        return blocked_state
    if active_plan is None:
        nutrition_state = _read_without_plan(ledger, answers, language)
    else:
        training_day = _is_training_day(ledger, today)
        active_plan = materialize_plan_meals(
            ledger, active_plan, "training_day" if training_day else "rest_day",
        )
        nutrition_state = _read_active_plan(active_plan, answers, training_day)
        _read_plan_meals(ledger, active_plan, nutrition_state, today)
        if targets_blocked(ledger) or plan_exceeds_doctor_protein(ledger, active_plan):
            # Building meals takes seconds without a lock, so a health answer can
            # arrive meanwhile. Start over: the checks above now see it.
            return read(ledger, language, today=today)
        profile = ledger.get_nutrition_profile()
        if profile and _profile_is_complete(profile):
            _fill_fiber_water_defaults(nutrition_state, float(profile["weight_kg"]))
        if profile and _profile_is_complete(profile):
            resolved, reason = resolve_goal(profile.get("current_goal"), profile.get("long_term_goal"),
                                            float(profile["weight_kg"]), profile.get("target_weight_kg"))
            saved_snapshot = ledger.get_nutrition_goal_offer_snapshot(active_plan["id"])
            saved_source = json.loads(saved_snapshot[0]) if saved_snapshot is not None else None
            changed = saved_source is not None and saved_source != _goal_source(profile)
            dismissal = ledger.get_nutrition_goal_offer_dismissal()
            dismissed = dismissal is not None and dismissal[0] == _offer_key(profile)
            if changed and resolved != active_plan["goal"] and not dismissed:
                nutrition_state["pending_goal"] = resolved
                nutrition_state["pending_goal_reason"] = reason
    nutrition_state.update(_adherence_state(ledger, today))
    note = health_note(ledger, language)
    if note and nutrition_state.get("state") == "ready":
        nutrition_state["health_note"] = note
    if nutrition_state.get("meals") and (
        not meals_still_allowed(ledger, nutrition_state["meals"])
        or (active_plan is not None and active_plan["author"] == "Player"
            and meals_exceed_doctor_protein(ledger, nutrition_state["meals"]))
    ):
        nutrition_state["meals"] = []
    if nutrition_state.get("state") == "ready":
        # Explained before today's extra Cardio is added: the plan's own number.
        explanations = nutrition_explanation.explain_in_both(ledger, active_plan, nutrition_state["targets"])
        _apply_cardio_day_adjustment(ledger, nutrition_state, today)
        if nutrition_state["cardio_adjustment_kcal"]:
            for spoken, explanation in (explanations or {}).items():
                nutrition_explanation.add_cardio(
                    explanation, int(nutrition_state["targets"]["calories"]), spoken)
        nutrition_state["explanation"] = explanations
    proposal = ledger.get_nutrition_pace_proposal()
    if proposal is not None:
        baseline = ledger.get_active_nutrition_target_plan()
        proposal["stale"] = baseline is None or int(proposal["plan_version_id"]) < int(baseline["id"])
        nutrition_state["pace_proposal"] = proposal
    else:
        nutrition_state["pace_proposal"] = None
    return nutrition_state


def _apply_cardio_day_adjustment(ledger: Any, state: dict[str, Any], today: date) -> None:
    """Apply today's extra Cardio as a read-time carbs adjustment."""
    sessions, logged = _cardio_day_records(ledger, today)
    profile = ledger.get_nutrition_profile() or {}
    weight_history = ledger.list_weight_history("0001-01-01", today.isoformat())
    weight = (float(weight_history[-1]["weight_kg"]) if weight_history
              else float(profile["weight_kg"]) if profile.get("weight_kg") else None)
    prescribed = _prescribed_cardio_calories(ledger, sessions, weight)
    extra = max(0, logged - prescribed)
    adjustment = extra // 2
    state["cardio_burned_kcal"] = logged
    state["cardio_adjustment_kcal"] = adjustment
    if adjustment:
        targets = dict(state["targets"])
        floor = math.ceil(float(targets.get("calorie_floor", 0)))
        targets["calories"] = max(int(targets["calories"]), floor) + adjustment
        targets["carbs_g"] = int(targets.get("carbs_g", 0)) + int(round(adjustment / 4))
        state["targets"] = targets


def _cardio_day_records(ledger: Any, today: date) -> tuple[list[Any], int]:
    return ledger.get_cardio_day_records(today.isoformat())


def _prescribed_cardio_calories(ledger: Any, sessions: list[Any], weight: float | None) -> int:
    prescribed = 0
    program_cache: dict[int, Any] = {}
    prescribed_days: set[tuple[int, int, int]] = set()
    for session in sessions:
        version = session["program_version"]
        day_order = session["program_day_order"]
        if version is None or day_order is None:
            continue
        version = int(version)
        day_key = (version, int(session["program_week_order"] or 1), int(day_order))
        if day_key in prescribed_days:
            continue
        prescribed_days.add(day_key)
        if version not in program_cache:
            program_cache[version] = ledger.get_program_by_version(version)
        program = program_cache[version]
        prescribed += _prescription_calories(program, session, weight)
    return prescribed


def _prescription_calories(program: Any, session: Any, weight: float | None) -> int:
    if program is None:
        return 0
    week_order = int(session["program_week_order"] or 1)
    day_order = int(session["program_day_order"])
    day = next((item for item in program.days
                if item.week_order == week_order and item.day_order == day_order), None)
    cardio = day.cardio if day is not None else None
    if isinstance(cardio, str):
        cardio = parse_legacy_cardio_prescription(cardio)
    elif cardio is not None:
        cardio = cardio.model_dump(exclude_none=True)
    if not isinstance(cardio, dict) or not cardio.get("minutes"):
        return 0
    if cardio.get("minutes_max") is not None:
        cardio["minutes"] = (int(cardio["minutes"]) + int(cardio["minutes_max"])) / 2
    return estimate_cardio_calories(cardio, weight)["kcal"]

def evaluate_pace_check(ledger: Any, today: date) -> dict[str, Any] | None:
    return nutrition_pace_check.evaluate(ledger, today)


def decide_pace_proposal(ledger: Any, command: PaceProposalDecision) -> dict[str, Any]:
    if command.decision not in ("accepted", "kept"):
        raise ValueError("Decision must be accepted or kept.")
    if targets_blocked(ledger):
        raise ValueError(blocked_message(ledger, "en"))
    proposal = ledger.get_nutrition_pace_proposal()
    if (proposal is None or int(proposal["id"]) != command.proposal_id
            or proposal["status"] not in ("pending", "stale")
            or (proposal["status"] == "stale" and command.decision != "kept")):
        raise ValueError("Pace proposal is no longer pending.")
    with ledger.ledger_transaction():
        if command.decision == "accepted":
            _accept_pace_proposal(ledger, proposal, command)
        if not ledger.decide_nutrition_pace_proposal(
            command.proposal_id, command.decision, command.actor_role,
            datetime.now(UTC).isoformat()
        ):
            raise ValueError("Pace proposal is no longer pending.")
    return read(ledger, today=command.today)


def _accept_pace_proposal(ledger: Any, proposal: dict[str, Any],
                          command: PaceProposalDecision) -> None:
    from service.nutrition_pace_check import (PaceCheckContext, _capped_calories,
                                              _recompute_macros, _with_rate_metadata)
    active = ledger.get_active_nutrition_plan()
    baseline = ledger.get_active_nutrition_target_plan()
    if baseline is None or int(proposal["plan_version_id"]) < int(baseline["id"]):
        raise ValueError("This pace proposal is stale because the Nutrition plan changed.")
    payload = proposal["payload"]
    profile = ledger.get_nutrition_profile() or {}
    baseline = _calculate_for(ledger, profile, profile.get("gender") or "male",
                              active["daily_activity"], "maintain", "moderate")
    floor = math.ceil(baseline["calorie_floor"])
    targets = payload.get("target_options") or {"daily": payload["targets"]}
    weight = float(profile["weight_kg"])
    context = PaceCheckContext({**dict(active), "goal": payload["goal"]}, profile, {}, weight, 0,
                               calorie_floor=float(baseline["calorie_floor"]),
                               maintenance=float(baseline["maintenance"]))
    if payload.get("target_options"):
        source = json.loads(active["targets_json"])
        source_options = {key: source[key] for key in ("training_day", "rest_day")}
        training_days = ledger.get_nutrition_training_days(profile.get("weekly_frequency") or 0)
        average = (int(source_options["training_day"]["calories"]) * training_days
                   + int(source_options["rest_day"]["calories"]) * (7 - training_days)) / 7
        average_target = int(round(average))
        common_delta = _capped_calories(context, average_target + int(payload["calorie_change"])) - average_target
        common_delta = max(common_delta, max(floor - int(item["calories"])
                                             for item in source_options.values()))
        for key, day_targets in source_options.items():
            calories = int(day_targets["calories"]) + common_delta
            updated = _recompute_macros(day_targets, calories, weight)
            targets[key] = _with_rate_metadata(updated, context, calories)
    else:
        for key, day_targets in list(targets.items()):
            calories = int(day_targets["calories"])
            if calories < floor:
                raise ValueError(f"Pace proposal is below the current Calorie floor of {floor} kcal.")
            calories = _capped_calories(context, calories)
            updated = _recompute_macros(day_targets, calories, weight)
            updated = _with_rate_metadata(updated, context, calories)
            targets[key] = updated
    coach_authored = command.actor_role == "coach"
    coach_protein_limit = failure_doctor_protein_limit(ledger) if coach_authored else None
    for day_targets in targets.values():
        if not coach_authored:
            _apply_health_protein_cap(ledger, day_targets, weight)
        elif coach_protein_limit is not None and int(day_targets["protein_g"]) > coach_protein_limit:
            raise ValueError(
                f"Protein must not exceed the doctor's daily protein limit of {coach_protein_limit} g."
            )
        calories = int(day_targets["calories"])
        if calories < floor:
            raise ValueError(f"Pace proposal is below the current Calorie floor of {floor} kcal.")
        macro_calories = int(day_targets["protein_g"]) * 4 + int(day_targets["carbs_g"]) * 4 + int(day_targets["fat_g"]) * 9
        if abs(macro_calories - calories) > calories * 0.05:
            raise ValueError("Pace proposal Macros do not match the calorie target within 5%.")
    ledger.save_nutrition_plan(NutritionPlanVersion(
        goal=payload["goal"], reason={"code": "pace_check", "proposal_id": command.proposal_id},
        intensity=payload["intensity"], daily_activity=active["daily_activity"],
        targets=targets, goal_source_snapshot=_goal_source(profile),
        author="Coach" if coach_authored else "Player",
        provenance="coach_consented" if coach_authored else "player_consented",
        authority_assignment_id=command.assignment_id if coach_authored else None,
    ))


def assistant_projection(ledger: Any, today: date) -> dict[str, Any]:
    """Returns only assistant-safe Nutrition facts, respecting target blocks."""
    from service import supplements  # food_log imports this module

    nutrition_state = read(ledger, today=today)
    # What the Player records taking (#975): context only, so replies never
    # contradict it. The assistant does not suggest doses or new supplements.
    recorded = {"supplements": supplements.model_context(ledger, today),
                "supplements_note": "Recorded by the Player. Never suggest a dose or a new supplement."}
    if nutrition_state["state"] != "ready":
        status = nutrition_state["state"] if nutrition_state["state"] in ("blocked", "under_18") else "not_set"
        return {"status": status, "targets": None, **recorded}

    start = today - timedelta(days=13)
    adherence = ledger.list_nutrition_adherence(start.isoformat(), today.isoformat())
    return {
        "status": "ok",
        "targets": nutrition_state["targets"],
        "author": nutrition_state["author"],
        "goal": nutrition_state["goal"],
        "pace": nutrition_state["intensity"],
        "target_explanation": _assistant_explanation(nutrition_state.get("explanation")),
        "adherence": _adherence_counts(adherence),
        "cardio_burned_kcal": nutrition_state.get("cardio_burned_kcal", 0),
        "cardio_adjustment_kcal": nutrition_state.get("cardio_adjustment_kcal", 0),
        "food_limits": plan_food_limits_context(ledger),
        **meal_context(nutrition_state),
        **recorded,
    }


def _assistant_explanation(explanations: dict[str, Any] | None) -> str | None:
    """The Targets view's own words (#1338), so chat never works out another number."""
    return nutrition_explanation.why_reply(explanations["en"], "en") if explanations else None


def _adherence_counts(entries: list[dict[str, Any]]) -> dict[str, int]:
    counts = {value: 0 for value in ("on_target", "roughly", "off")}
    for entry in entries:
        if entry["value"] in counts:
            counts[entry["value"]] += 1
    return counts


def _adherence_state(ledger: Any, today: date) -> dict[str, Any]:
    start = today - timedelta(days=6)
    entries = {entry["date"]: entry for entry in ledger.list_nutrition_adherence(
        start.isoformat(), today.isoformat())}
    profile = ledger.get_nutrition_profile()
    weights = ledger.list_weight_history("0001-01-01", "9999-12-31")
    return {
        "today_adherence": entries.get(today.isoformat(), {}).get("value"),
        "today_adherence_source": entries.get(today.isoformat(), {}).get("source"),
        "adherence_days": [
            {"date": (start + timedelta(days=offset)).isoformat(),
             "value": entries.get((start + timedelta(days=offset)).isoformat(), {}).get("value"),
             "source": entries.get((start + timedelta(days=offset)).isoformat(), {}).get("source")}
            for offset in range(7)
        ],
        "latest_weight": weights[-1]["weight_kg"] if weights else profile.get("weight_kg") if profile else None,
        "target_weight": profile.get("target_weight_kg") if profile else None,
    }


def log_adherence(ledger: Any, value: str, today: date,
                  entry_date: date | None = None) -> tuple[dict[str, Any], str]:
    entry_date = entry_date or today
    if entry_date not in (today, today - timedelta(days=1)):
        raise ValueError("Nutrition adherence can only be answered for today and yesterday.")
    if screening_blocks_targets(ledger):
        raise ValueError("Nutrition adherence is unavailable while health screening blocks targets.")
    if needs_doctor_protein(ledger):
        raise ValueError(blocked_message(ledger, "en"))
    if ledger.get_active_nutrition_plan() is None:
        raise ValueError("An active Nutrition plan is required before recording adherence.")
    updated_at = ledger.upsert_nutrition_adherence(entry_date.isoformat(), value)
    return read(ledger, today=today), updated_at


def preview(ledger: Any, goal: str, intensity: str, today: date) -> dict[str, Any]:
    profile = ledger.get_nutrition_profile()
    if not _profile_is_complete(profile):
        return {"state": "incomplete", "targets": None, "reach_target_date": None}
    if int(profile["age"]) < 18:
        return {"state": "under_18", "targets": None, "reach_target_date": None}
    if targets_blocked(ledger):
        return {"state": "blocked", "targets": None, "reach_target_date": None,
                "blocked_reason": blocked_reason(ledger),
                "message": blocked_message(ledger, "en")}
    screening = ledger.get_nutrition_screening()
    if not profile.get("sex_confirmed") or screening is None:
        return {"state": "setup_required", "targets": None, "reach_target_date": None}
    sex = profile.get("gender") or "male"
    activity = profile.get("daily_activity") or "mostly_sitting"
    targets = _calculate_for(ledger, profile, sex, activity, goal, intensity)
    target_weight = profile.get("target_weight_kg")
    reach_date = None
    rate = float(targets["weekly_rate_pct"])
    if goal != "maintain" and target_weight is not None and rate > 0:
        distance = abs(float(target_weight) - float(profile["weight_kg"]))
        direction_matches = (goal == "lose" and target_weight < profile["weight_kg"]) or (goal == "gain" and target_weight > profile["weight_kg"])
        if direction_matches:
            weeks = distance / (float(profile["weight_kg"]) * rate / 100)
            reach_date = (today + timedelta(days=round(weeks * 7))).isoformat()
    weekly_change = float(profile["weight_kg"]) * rate / 100
    if goal == "lose":
        weekly_change *= -1
    return {"state": "ready", "goal": goal, "intensity": intensity, "targets": targets,
            "reach_target_date": reach_date,
            "weekly_change_kg": weekly_change,
            "gain_target_warning": goal == "gain" and target_weight is not None and target_weight < profile["weight_kg"]}


def save_goal(ledger: Any, goal: str, intensity: str, today: date,
              screening: dict[str, bool] | None = None) -> dict[str, Any]:
    active = ledger.get_active_nutrition_plan()
    if active is None:
        raise ValueError("Set up Nutrition targets first.")
    screening_row = ledger.get_nutrition_screening()
    requires_screening = goal == "lose" and active["goal"] != "lose"
    if requires_screening and screening is None:
        raise ValueError("Health screening is required before choosing Lose.")
    if requires_screening and any(screening.values()):
        profile = ledger.get_nutrition_profile()
        with ledger.ledger_transaction():
            ledger.save_nutrition_setup(NutritionSetup(profile.get("gender") or "male",
                profile.get("daily_activity") or active["daily_activity"], screening, None))
        return read(ledger, today=today)
    if not requires_screening and screening_row is None:
        raise ValueError("Complete the health screening before changing Nutrition targets.")
    if targets_blocked(ledger):
        return read(ledger, today=today)
    expected_intensity = None if goal == "maintain" else intensity
    if active["goal"] == goal and active["intensity"] == expected_intensity:
        return read(ledger, today=today)
    result = preview(ledger, goal, intensity, today)
    if result["state"] != "ready":
        return result
    profile = ledger.get_nutrition_profile()
    source = _goal_source(profile)
    plan = NutritionPlanVersion(goal, {"code": "player_choice"},
                                None if goal == "maintain" else intensity,
                                active["daily_activity"], result["targets"],
                                goal_source_snapshot=source)
    with ledger.ledger_transaction():
        if requires_screening and screening is not None:
            profile = ledger.get_nutrition_profile()
            ledger.save_nutrition_setup(NutritionSetup(profile.get("gender") or "male",
                profile.get("daily_activity") or active["daily_activity"], screening, None))
        ledger.save_nutrition_plan(plan)
    return read(ledger, today=today)


def dismiss_goal_offer(ledger: Any, today: date) -> dict[str, Any]:
    profile = ledger.get_nutrition_profile()
    if profile is not None:
        ledger.dismiss_nutrition_goal_offer(_offer_key(profile))
    return read(ledger, today=today)


FAILURE_PROTEIN_CONDITIONS = ("kidney_failure", "liver_failure")
_FAILURE_PAIR = {"kidney_failure": "kidney", "liver_failure": "liver"}
_MILD_TO_FAILURE = {"kidney": "kidney_failure", "liver": "liver_failure"}
PROTEIN_CAP_CONDITIONS = ("kidney", "liver", "kidney_failure", "liver_failure")
HEALTH_NUTRITION_CONDITIONS = (
    "blood_pressure", "diabetes", "kidney", "liver",
    "kidney_failure", "liver_failure", "anemia",
)
#: Kidney or liver: protein no higher than general guidance unless the doctor gave a limit (#1061).
GENERAL_PROTEIN_G_PER_KG = 1.0
HEALTH_NOTE = (
    "Your plan follows your doctor's limits. Check it with your doctor or a dietitian.",
    "خطتك ماشية على حدود دكتورك. راجعها مع دكتورك أو أخصائي تغذية.",
)


def _saved_conditions(ledger: Any) -> list[dict[str, Any]]:
    reader = getattr(ledger, "list_health_conditions", None)
    return list(reader()) if callable(reader) else []


def needs_doctor_protein(ledger: Any) -> bool:
    """True when kidney_failure or liver_failure is saved without a doctor's daily protein number."""
    return any(
        row["condition"] in FAILURE_PROTEIN_CONDITIONS and not row.get("doctor_protein_g")
        for row in _saved_conditions(ledger)
    )


def failure_doctor_protein_limit(ledger: Any) -> int | None:
    """The doctor's daily protein number (g) for saved kidney_failure/liver_failure, or None."""
    nums = [
        int(row["doctor_protein_g"])
        for row in _saved_conditions(ledger)
        if row["condition"] in FAILURE_PROTEIN_CONDITIONS and row.get("doctor_protein_g")
    ]
    return min(nums) if nums else None


def targets_blocked(ledger: Any) -> bool:
    """True when health screening or a missing doctor's protein number withholds targets."""
    return screening_blocks_targets(ledger) or needs_doctor_protein(ledger)


_BLOCKED_REASON_MESSAGES = {
    "screening": "blocked",
    "doctor_number_missing": "blocked_doctor_protein",
    "coach_plan_above_doctor_number": "blocked_coach_protein",
    "plan_above_doctor_number": "blocked_player_protein",
}


def blocked_reason(ledger: Any, plan: Any | None = None) -> str | None:
    """Why targets are currently blocked, in the same precedence order as blocked_message."""
    if screening_blocks_targets(ledger):
        return "screening"
    if needs_doctor_protein(ledger):
        return "doctor_number_missing"
    active = plan if plan is not None else ledger.get_active_nutrition_plan()
    if active is not None and plan_exceeds_doctor_protein(ledger, active):
        return "coach_plan_above_doctor_number" if active["author"] == "Coach" else "plan_above_doctor_number"
    return None


def blocked_message(ledger: Any, language: str = "en", plan: Any | None = None) -> str:
    """The fixed blocked message; health screening wins if both apply."""
    reason = blocked_reason(ledger, plan)
    key = _BLOCKED_REASON_MESSAGES.get(reason, "blocked")
    return _message(key, language)


def _plan_protein_values(targets_json: str | dict[str, Any]) -> list[float]:
    targets = json.loads(targets_json) if isinstance(targets_json, str) else targets_json
    if not isinstance(targets, dict):
        return []
    is_day_map = any(key in targets for key in ("daily", "training_day", "rest_day"))
    entries = (
        [v for k, v in targets.items() if k in ("daily", "training_day", "rest_day") and isinstance(v, dict)]
        if is_day_map else [targets]
    )
    return [float(entry["protein_g"]) for entry in entries if entry.get("protein_g") is not None]


def plan_exceeds_doctor_protein(ledger: Any, plan: Any | None = None) -> bool:
    """True when a failure condition has a doctor's protein number and the plan exceeds it on any day type."""
    limit = failure_doctor_protein_limit(ledger)
    if limit is None:
        return False
    target_plan = plan if plan is not None else ledger.get_active_nutrition_plan()
    if target_plan is None:
        return False
    return any(protein > limit for protein in _plan_protein_values(target_plan["targets_json"]))


def coach_plan_exceeds_doctor_protein(ledger: Any, plan: Any | None = None) -> bool:
    """True when a failure condition has a doctor's protein number and the Coach plan exceeds it on any day type."""
    target_plan = plan if plan is not None else ledger.get_active_nutrition_plan()
    return bool(target_plan is not None and target_plan["author"] == "Coach"
                and plan_exceeds_doctor_protein(ledger, target_plan))


def _meals_total_protein(variant_or_meals: Any) -> float | None:
    if isinstance(variant_or_meals, dict):
        if variant_or_meals.get("status") != "ready":
            return None
        totals = variant_or_meals.get("totals")
        if isinstance(totals, dict) and totals.get("protein_g") is not None:
            return float(totals["protein_g"])
        meals = variant_or_meals.get("meals") or []
    elif isinstance(variant_or_meals, list):
        meals = variant_or_meals
    else:
        return None
    if not meals:
        return None
    total = 0.0
    for meal in meals:
        totals = meal.get("totals") if isinstance(meal, dict) else None
        if isinstance(totals, dict) and totals.get("protein_g") is not None:
            total += float(totals["protein_g"])
        elif isinstance(meal, dict):
            for food in meal.get("foods") or []:
                macros = food.get("macros") or {}
                if macros.get("protein_g") is not None:
                    total += float(macros["protein_g"])
                else:
                    per_100 = (food.get("nutrients_per_100g") or {}).get("protein_g")
                    grams = food.get("grams")
                    if per_100 is not None and grams is not None:
                        total += float(per_100) * float(grams) / 100.0
    return total


#: Floating-point noise only; the doctor's number itself has no allowance (Thomas, 2026-12-25).
DOCTOR_PROTEIN_ROUNDING_G = 1e-6


def meals_exceed_doctor_protein(ledger: Any, variant_or_meals: Any) -> bool:
    """True when a failure condition has a doctor's protein number and the day's meals go over it."""
    limit = failure_doctor_protein_limit(ledger)
    if limit is None:
        return False
    total_protein = _meals_total_protein(variant_or_meals)
    if total_protein is None:
        return False
    return total_protein > limit + DOCTOR_PROTEIN_ROUNDING_G


def health_protein_cap(ledger: Any, weight_kg: float) -> int | None:
    """The daily protein ceiling for kidney or liver conditions, or None."""
    rows = [row for row in _saved_conditions(ledger) if row["condition"] in PROTEIN_CAP_CONDITIONS]
    if not rows:
        return None
    doctor = [int(row["doctor_protein_g"]) for row in rows if row.get("doctor_protein_g")]
    if doctor:
        return min(doctor)
    if any(row["condition"] in FAILURE_PROTEIN_CONDITIONS for row in rows):
        return None
    return round(weight_kg * GENERAL_PROTEIN_G_PER_KG)


def _apply_health_protein_cap(ledger: Any, targets: dict[str, Any], weight_kg: float) -> None:
    """Moves protein above the cap into carbs, keeping calories (4 kcal each)."""
    cap = health_protein_cap(ledger, weight_kg)
    if cap is None or int(targets.get("protein_g") or 0) <= cap:
        return
    moved = int(targets["protein_g"]) - cap
    targets["protein_g"] = cap
    targets["carbs_g"] = int(targets.get("carbs_g") or 0) + moved


def health_note(ledger: Any, language: str) -> str | None:
    """The plan's one fixed note when a saved condition shapes it."""
    if not any(row["condition"] in HEALTH_NUTRITION_CONDITIONS for row in _saved_conditions(ledger)):
        return None
    return HEALTH_NOTE[1] if str(language or "").startswith("ar") else HEALTH_NOTE[0]


def _build_first_plan_after_unblock(ledger: Any, today: date) -> bool:
    """Build the Player's first plan when setup was saved blocked and is now unblocked (#1161)."""
    profile = ledger.get_nutrition_profile()
    screening = ledger.get_nutrition_screening()
    if (not _profile_is_complete(profile) or int(profile["age"]) < 18
            or not profile.get("sex_confirmed") or screening is None):
        return False
    answers = json.loads(screening[0])
    sex = profile.get("gender") or "male"
    activity = profile.get("daily_activity") or "mostly_sitting"
    with ledger.ledger_transaction():
        _save_first_plan(ledger, profile, NutritionSetup(sex, activity, answers, plan=None), today)
    return True


def reapply_health_rules(ledger: Any, today: date) -> bool:
    """A newly saved condition rebuilds the Player's own plan at the same goal and pace."""
    if targets_blocked(ledger):
        return False
    active = ledger.get_active_nutrition_plan()
    if active is None:
        return _build_first_plan_after_unblock(ledger, today)
    if active["authority_assignment_id"]:
        return False
    result = preview(ledger, active["goal"], active["intensity"] or "moderate", today)
    if result["state"] != "ready":
        return False
    profile = ledger.get_nutrition_profile()
    plan = NutritionPlanVersion(active["goal"], {"code": "health_condition"}, active["intensity"],
                                active["daily_activity"], result["targets"],
                                goal_source_snapshot=_goal_source(profile))
    with ledger.ledger_transaction():
        ledger.save_nutrition_plan(plan)
    return True


def _calculate_for(ledger: Any, profile: dict[str, Any], sex: str, activity: str,
                   goal: str, intensity: str) -> dict[str, Any]:
    targets = calculate_targets(NutritionCalculationInput(
        sex=sex, age=int(profile["age"]), height_cm=float(profile["height_cm"]),
        weight_kg=float(profile["weight_kg"]), daily_activity=activity,
        training_days=ledger.get_nutrition_training_days(profile.get("weekly_frequency") or 0),
        goal=goal, intensity=intensity))
    result = _target_json(targets)
    _apply_health_protein_cap(ledger, result, float(profile["weight_kg"]))
    result.update(calculate_fiber_water_targets(result["calories"], float(profile["weight_kg"])))
    result["fiber_g_source"] = "default"
    result["water_ml_source"] = "default"
    result["training_day_water_ml"] = calculate_fiber_water_targets(
        result["calories"], float(profile["weight_kg"]), True)["water_ml"]
    result["training_day_water_ml_source"] = "default"
    return result


def _read_without_plan(ledger: Any, answers: dict[str, bool] | None,
                       language: str) -> dict[str, Any]:
    training_profile = ledger.get_nutrition_profile()
    state = "not_started"
    if training_profile is None:
        state = "incomplete"
    elif int(training_profile.get("age") or 0) < 18:
        state = "under_18"
    message = _message(state, language) if state in MESSAGES else None
    return {"state": state, "targets": None, "screening": answers,
            "sex": training_profile.get("gender") if training_profile else None,
            "daily_activity": training_profile.get("daily_activity") if training_profile else None,
            "message": message}


def targets_for_day(ledger: Any, entry_date: date) -> dict[str, Any] | None:
    selected = _selected_day_state(ledger, entry_date)
    return selected[1]["targets"] if selected else None


def state_for_day(ledger: Any, entry_date: date) -> dict[str, Any] | None:
    selected = _selected_day_state(ledger, entry_date)
    if selected is None:
        return None
    plan, state = selected
    _read_saved_plan_meals(ledger, plan, state, entry_date)
    return state


def screening_blocks_targets(ledger: Any) -> bool:
    """True when the saved nutrition screening has a positive answer."""
    screening = ledger.get_nutrition_screening()
    return bool(screening and any(json.loads(screening[0]).values()))


def _selected_day_state(ledger: Any, entry_date: date) -> tuple[Any, dict[str, Any]] | None:
    if targets_blocked(ledger):
        return None
    plan = ledger.get_nutrition_plan_before(_nutrition_day_end(ledger, entry_date))
    if plan is None:
        return None
    active = ledger.get_active_nutrition_plan()
    if active is not None and plan["id"] == active["id"] and plan_exceeds_doctor_protein(ledger, plan):
        return None
    state = _read_active_plan(plan, None, _is_training_day(ledger, entry_date))
    options = state.get("target_options") or {}
    if not options.get("training_day") and not options.get("rest_day") and isinstance(state.get("targets"), dict):
        _apply_default_training_water(state["targets"], "daily", state)
    _apply_cardio_day_adjustment(ledger, state, entry_date)
    return plan, state


def _read_saved_plan_meals(ledger: Any, plan: Any, state: dict[str, Any], entry_date: date) -> None:
    payload = json.loads(plan["meals_json"]) if plan["meals_json"] else None
    state["meals_enabled"] = bool(payload and payload.get("enabled"))
    state["meals_targets_changed"] = bool(payload and payload.get("targets_changed", False))
    state["meals"] = []
    state["day_totals"] = None
    if not state["meals_enabled"]:
        return
    variant = payload.get("variants", {}).get(state["target_day_type"])
    if variant is None:
        return
    if plan["author"] == "Player":
        if meals_exceed_doctor_protein(ledger, variant):
            return
        variant = apply_today_swaps(
            ledger, variant, entry_date, state["target_day_type"], check_restrictions=False
        )
    state["meals"] = meals_with_food_macros(variant.get("meals", []))
    state["day_totals"] = _variant_day_totals(variant)


def meals_for_shopping_day(
    ledger: Any,
    entry_date: date,
    today: date,
    *,
    active_plan: Any | None = None,
    active_payload: dict[str, Any] | None = None,
    resolved_variants: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Read-only planned meals for one dated day of the Shopping list (#1157).

    Days before ``today`` use the plan, day type and swaps saved for that date,
    reusing ``_read_saved_plan_meals``. ``today`` and later days use the active
    plan (and its generation cache, like ``_read_plan_meals``, without writing
    to the plan itself); Today's swaps apply on ``today`` for a Player plan with
    ``check_restrictions=True``.
    """
    day_type = day_type_for_day(ledger, entry_date)
    if entry_date < today:
        plan = ledger.get_nutrition_plan_before(_nutrition_day_end(ledger, entry_date))
        if plan is None:
            return {"status": "missing", "day_type": day_type, "meals": []}
        state: dict[str, Any] = {"target_day_type": day_type}
        _read_saved_plan_meals(ledger, plan, state, entry_date)
        if not state.get("meals_enabled") or not state.get("meals"):
            return {"status": "missing", "day_type": day_type, "meals": []}
        return {
            "status": "ready", "day_type": day_type, "meals": state["meals"], "plan_id": plan["id"],
        }

    plan = active_plan if active_plan is not None else ledger.get_active_nutrition_plan()
    if plan is None:
        return {"status": "no_plan", "day_type": day_type, "meals": []}
    payload = (
        active_payload
        if active_payload is not None
        else (json.loads(plan["meals_json"]) if plan["meals_json"] else None)
    )
    if not meal_switch_enabled(ledger, plan, payload):
        return {"status": "disabled", "day_type": day_type, "meals": []}
    if plan["author"] == "Player" and (not payload or not payload.get("enabled")):
        payload = generate_variants(ledger, json.loads(plan["targets_json"]), payload or {})
    if resolved_variants is not None and day_type in resolved_variants:
        variant = resolved_variants[day_type]
    else:
        variant = resolve_variant(ledger, plan, payload or {}, day_type)
        if resolved_variants is not None:
            resolved_variants[day_type] = variant
    if variant.get("status") != "ready" or not variant.get("meals"):
        return {"status": "unavailable", "day_type": day_type, "meals": []}
    if entry_date == today and plan["author"] == "Player":
        variant = apply_today_swaps(
            ledger, variant, today, day_type, check_restrictions=True
        )
    return {"status": "ready", "day_type": day_type, "meals": list(variant.get("meals", []))}


def _variant_day_totals(variant: dict[str, Any]) -> dict[str, Any] | None:
    totals = variant.get("totals")
    if totals:
        return totals
    meal_totals = [meal.get("totals") or {} for meal in variant.get("meals", [])]
    if not meal_totals:
        return None
    shared_keys = set.intersection(*(set(totals) for totals in meal_totals))
    return {
        key: sum(float(totals[key]) for totals in meal_totals)
        for key in meal_totals[0] if key in shared_keys
    }


def cardio_for_day(ledger: Any, entry_date: date) -> dict[str, Any]:
    """The day's Cardio calories and the entries behind them (#739).

    Nothing is returned while targets are withheld or the Player is under 18:
    the calorie card celebrates the number, which is wrong for someone whose
    health screening (an eating disorder, for example) blocks calorie targets.
    """
    if blocked_reason(ledger) is not None or _is_under_18(ledger):
        return {"kcal": 0, "entries": []}
    sessions, kcal = _cardio_day_records(ledger, entry_date)
    entries = [{"machine": entry["machine"], "minutes": entry["minutes"]}
               for session in sessions
               for entry in ledger.get_session_cardio(str(session["id"])) or []]
    return {"kcal": kcal, "entries": entries}


def _is_under_18(ledger: Any) -> bool:
    age = (ledger.get_nutrition_profile() or {}).get("age")
    return age is not None and int(age) < 18


def cardio_adjustment_for_day(ledger: Any, entry_date: date) -> int:
    selected = _selected_day_state(ledger, entry_date)
    return int(selected[1].get("cardio_adjustment_kcal", 0)) if selected else 0


def _read_plan_meals(ledger: Any, active_plan: Any, state: dict[str, Any], today: date) -> None:
    payload = json.loads(active_plan["meals_json"]) if active_plan["meals_json"] else None
    state["meals_enabled"] = meal_switch_enabled(ledger, active_plan, payload)
    state["meals_targets_changed"] = bool(payload and payload.get("targets_changed", False))
    state["meals"] = []
    if not state["meals_enabled"]:
        return
    if not payload or not payload.get("enabled"):
        payload = generate_variants(ledger, json.loads(active_plan["targets_json"]), payload or {})
    variant = resolve_variant(ledger, active_plan, payload, state["target_day_type"])
    if active_plan["author"] == "Player":
        variant = apply_today_swaps(
            ledger, variant, today, state["target_day_type"], check_restrictions=True
        )
    state["meals"] = meals_with_food_macros(variant.get("meals", []))


def _nutrition_day_end(ledger: Any, entry_date: date) -> datetime:
    schedule = ledger.get_schedule_effective_on(ledger.ledger_id, entry_date.isoformat())
    timezone = schedule["timezone"] if schedule else "UTC"
    # A version created exactly at the next midnight belongs to the next day.
    return datetime.combine(entry_date + timedelta(days=1), time.min,
                            tzinfo=ZoneInfo(timezone)).astimezone(UTC)


def _read_active_plan(active_plan: Any, answers: dict[str, bool] | None,
                      training_day: bool = False) -> dict[str, Any]:
    reason = json.loads(active_plan["goal_reason_data_json"])
    reason.pop("resolved_from", None)
    targets = json.loads(active_plan["targets_json"])
    day_type = "training_day" if training_day else "rest_day"
    is_day_target_map = any(key in targets for key in ("daily", "training_day", "rest_day"))
    selected_targets = (
        targets.get(day_type) or targets.get("daily") or targets.get("training_day") or targets.get("rest_day")
        if is_day_target_map else targets
    )
    target_options = targets if is_day_target_map else {"daily": targets}
    return {"state": "ready", "goal": active_plan["goal"],
            "goal_reason": reason,
            "intensity": active_plan["intensity"], "daily_activity": active_plan["daily_activity"],
            "targets": selected_targets, "target_options": target_options, "target_day_type": day_type,
            "author": active_plan["author"], "authority_assignment_id": active_plan["authority_assignment_id"],
            "provenance": active_plan["provenance"], "screening": answers}


def plan_targets_for_day_type(ledger: Any, plan: Any, day_type: str) -> dict[str, Any]:
    """Return the plan's targets for ``day_type`` with fiber/water filled, without cardio."""
    state = _read_active_plan(plan, None, day_type == "training_day")
    profile = ledger.get_nutrition_profile()
    if profile and _profile_is_complete(profile):
        _fill_fiber_water_defaults(state, float(profile["weight_kg"]))
    return dict(state["targets"])


def _schedule_is_training_day(ledger: Any, day: date) -> bool:
    from service.attendance import moved_workouts_enabled

    day_iso = day.isoformat()
    schedule = ledger.get_schedule_effective_on(ledger.ledger_id, day_iso)
    if not schedule:
        return False
    if moved_workouts_enabled() and callable(getattr(ledger, "list_training_pauses", None)):
        pauses = ledger.list_training_pauses(ledger.ledger_id)
        for pause in pauses:
            if pause.get("moved_to") and str(pause["starts_on"]) <= day_iso <= str(pause["ends_on"]):
                return False
        for pause in pauses:
            if pause.get("moved_to") == day_iso:
                return True
    return day.isoweekday() in schedule["weekdays"]


def scheduled_day_type(ledger: Any, day: date) -> str:
    return "training_day" if _schedule_is_training_day(ledger, day) else "rest_day"


def _is_training_day(ledger: Any, day: date) -> bool:
    chosen = ledger.get_nutrition_day_type(day)
    if chosen is not None:
        return chosen == "training_day"
    return _schedule_is_training_day(ledger, day)


def day_type_for_day(ledger: Any, day: date) -> str:
    return "training_day" if _is_training_day(ledger, day) else "rest_day"


def set_day_type(ledger: Any, today: date, entry_date: date, day_type: str) -> None:
    if entry_date != today:
        raise ValueError("Nutrition day type can only be changed for today.")
    if day_type not in ("training_day", "rest_day"):
        raise ValueError("Day type must be training_day or rest_day.")
    with ledger.ledger_transaction(immediate=True):
        if screening_blocks_targets(ledger):
            raise ValueError("Nutrition day type cannot be changed while health screening blocks targets.")
        if needs_doctor_protein(ledger):
            raise ValueError(blocked_message(ledger, "en"))
        if ledger.get_active_nutrition_plan() is None:
            raise ValueError("An active Nutrition plan is required before changing the day type.")
        if day_type == scheduled_day_type(ledger, entry_date):
            ledger.clear_nutrition_day_type(entry_date)
        else:
            ledger.set_nutrition_day_type(entry_date, day_type)


def clear_day_type(ledger: Any, today: date, entry_date: date) -> None:
    if entry_date != today:
        raise ValueError("Nutrition day type can only be changed for today.")
    with ledger.ledger_transaction(immediate=True):
        ledger.clear_nutrition_day_type(entry_date)


def update_activity(ledger: Any, activity: str, today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    training_profile = ledger.get_nutrition_profile()
    active_plan = ledger.get_active_nutrition_plan()
    if targets_blocked(ledger):
        return read(ledger, today=today)
    if not _profile_is_complete(training_profile) or active_plan is None:
        return read(ledger, today=today)
    if int(training_profile["age"]) < 18:
        return read(ledger, today=today)
    targets = _recalculate_activity_targets(ledger, training_profile, active_plan, activity)
    source_snapshot = ledger.get_nutrition_goal_offer_snapshot(active_plan["id"])
    with ledger.ledger_transaction():
        ledger.update_nutrition_activity(activity)
        ledger.save_nutrition_plan(NutritionPlanVersion(
            active_plan["goal"], json.loads(active_plan["goal_reason_data_json"]),
            active_plan["intensity"], activity, targets,
            goal_source_snapshot=json.loads(source_snapshot[0]) if source_snapshot else None,
        ))
    return read(ledger, today=today)


def _recalculate_activity_targets(ledger: Any, training_profile: dict[str, Any],
                                  active_plan: Any, activity: str) -> dict[str, Any]:
    goal = active_plan["goal"]
    return _calculate_for(ledger, training_profile, training_profile.get("gender", "male"),
                          activity, goal, active_plan["intensity"] or "moderate")


# Chat Nutrition plan rebuild (#861). Same formulas as setup and the activity
# recalculation: the active plan's goal, intensity and Daily activity, with the
# Player's current Training profile (weight, age, training days).
REBUILD_TARGET_FIELDS = ("calories", "protein_g", "carbs_g", "fat_g")


def coach_holds_nutrition_authority(store: Any, ledger: Any, player_account_id: str | None) -> bool:
    """True while the assigned Coach holds Nutrition authority (#861)."""
    active_plan = ledger.get_active_nutrition_plan()
    if active_plan is None or active_plan["author"] != "Coach" or not player_account_id or store is None:
        return False
    assignment = store.get_active_assignment_for_player(player_account_id)
    return bool(assignment and active_plan["authority_assignment_id"] == assignment.get("assignment_id"))


def variants_break_meal_rules(ledger: Any, variants: dict[str, Any]) -> bool:
    """True when any ready variant breaks active meal combinations, limits, or doctor protein (#1180)."""
    ready_variants = {
        day_type: variant
        for day_type, variant in (variants or {}).items()
        if isinstance(variant, dict) and variant.get("status") == "ready" and variant.get("meals")
    }
    if not ready_variants:
        return False
    from core.meal_combinations import meal_matches_combination, never_alone_ids
    from service import meal_rules

    staples = reviewed_staples(ledger)
    rules = meal_rules.rules_for(ledger, staples)
    setup = ledger.get_meal_setup() if rules is not None and hasattr(ledger, "get_meal_setup") else None
    forbidden_alone = never_alone_ids(rules)
    for variant in ready_variants.values():
        if meals_exceed_doctor_protein(ledger, variant):
            return True
        if rules is not None:
            animal_modes = meal_rules.variant_animal_modes(
                ledger, variant, setup=setup, staples=staples, rules=rules,
            )
            if meal_rules.lost_the_animal_meal(ledger, variant, setup=setup, staples=staples, rules=rules):
                return True
            for meal in variant.get("meals") or ():
                foods = meal.get("foods") or []
                if forbidden_alone and any(str(f["id"]) in forbidden_alone for f in foods):
                    return True
                slot = meal["slot"]
                if not meal_matches_combination(rules, slot, foods, animal_mode=animal_modes[slot]):
                    return True
    day_weights, sex, conditions = meal_rules.player_limit_context(ledger)
    excess = meal_rules.limit_excess(ready_variants, day_weights, sex, conditions)
    return any(value > 0 for value in excess.values())


def saved_meals_break_rules(ledger: Any, active_plan: Any) -> bool:
    """True when a Player plan has planned meals on and any saved or unbuilt meal breaks active rules (#1180, #1185)."""
    if active_plan is None or active_plan["author"] == "Coach":
        return False
    payload = json.loads(active_plan["meals_json"]) if active_plan["meals_json"] else None
    if not meal_switch_enabled(ledger, active_plan, payload):
        return False
    saved_variants = (payload or {}).get("variants") or {}
    if any(
        meals_exceed_doctor_protein(ledger, variant) for variant in saved_variants.values()
        if isinstance(variant, dict) and variant.get("status") == "ready" and variant.get("meals")
    ):
        return True
    # A meal the Player changed need not follow the rules, so the planned one is judged (#1271).
    saved_variants = as_planned(saved_variants)
    judged = {**payload, "variants": saved_variants} if payload else payload
    if variants_break_meal_rules(ledger, saved_variants) or lacks_training_snack(ledger, judged):
        return True

    from service import meal_rules

    active_rules = meal_rules.rules_for(ledger)
    pinned_requests = (payload or {}).get("generation_requests") or {}
    effective_payload = payload
    all_variants = dict(saved_variants)
    for day_type in ("training_day", "rest_day"):
        if saved_variants.get(day_type) is not None:
            continue
        frozen = pinned_requests.get(day_type)
        if frozen is not None:
            if frozen.get("rules") is None and active_rules is not None:
                return True
            variant = resolve_variant(ledger, active_plan, payload, day_type, write_cache=False)
        elif not payload or not payload.get("enabled"):
            if effective_payload is payload:
                effective_payload = generate_variants(
                    ledger, json.loads(active_plan["targets_json"]), payload or {}
                )
            variant = resolve_variant(ledger, active_plan, effective_payload, day_type, write_cache=False)
        else:
            continue
        if variant.get("reason") == "protein_limit":
            return True
        all_variants[day_type] = variant

    return variants_break_meal_rules(ledger, all_variants)


def rebuild_preview(ledger: Any) -> dict[str, Any]:
    """The rebuilt Nutrition targets, without saving.

    ``state`` is ``ready`` (with ``before``, ``after`` and the active ``plan_id``),
    ``meals_refresh`` (targets match, but saved meals break active meal rules),
    ``unchanged``, ``no_plan``, or a setup state from ``MESSAGES``.
    """
    if targets_blocked(ledger):
        return {
            "state": "blocked",
            "blocked_reason": "screening" if screening_blocks_targets(ledger) else "doctor_protein",
            "message": blocked_message(ledger, "en"),
        }
    active_plan = ledger.get_active_nutrition_plan()
    if active_plan is None:
        return {"state": "no_plan"}
    profile = ledger.get_nutrition_profile()
    if not _profile_is_complete(profile):
        return {"state": "incomplete"}
    if int(profile["age"]) < 18:
        return {"state": "under_18"}
    raw_before = json.loads(active_plan["targets_json"])
    if any(key in raw_before for key in ("daily", "training_day", "rest_day")):
        before = raw_before.get("daily") or raw_before.get("training_day") or raw_before.get("rest_day") or {}
    else:
        before = raw_before
    after = _recalculate_activity_targets(ledger, profile, active_plan, active_plan["daily_activity"])
    if active_plan["author"] != "Coach" and all(before.get(field) == after.get(field) for field in REBUILD_TARGET_FIELDS):
        if saved_meals_break_rules(ledger, active_plan):
            return {"state": "meals_refresh", "plan_id": active_plan["id"]}
        return {"state": "unchanged", "plan_id": active_plan["id"]}
    return {"state": "ready", "plan_id": active_plan["id"],
            "before": {field: before.get(field) for field in REBUILD_TARGET_FIELDS},
            "after": {field: after.get(field) for field in REBUILD_TARGET_FIELDS}}


def planned_meals(ledger: Any, active_plan: Any) -> dict[str, dict[str, Any]]:
    """The ready meals of both day types of a Player's plan; empty when any is missing (#1241)."""
    if active_plan is None or active_plan["author"] == "Coach":
        return {}
    payload = json.loads(active_plan["meals_json"]) if active_plan["meals_json"] else None
    if not meal_switch_enabled(ledger, active_plan, payload):
        return {}
    if not payload or not payload.get("enabled"):
        payload = generate_variants(ledger, json.loads(active_plan["targets_json"]), payload or {})
    variants = {
        day_type: resolve_variant(ledger, active_plan, payload, day_type, write_cache=False)
        for day_type in ("training_day", "rest_day")
    }
    ready = all(variant.get("status") == "ready" and variant.get("meals") for variant in variants.values())
    return variants if ready else {}


def new_meals_offer(ledger: Any) -> dict[str, Any]:
    """Whether different meals can be offered for the active plan's own targets (#1241).

    ``state`` is ``ready`` (with ``may_cost_more``), ``meals_off`` or ``meals_unavailable``.
    """
    active_plan = ledger.get_active_nutrition_plan()
    payload = json.loads(active_plan["meals_json"]) if active_plan["meals_json"] else None
    if not meal_switch_enabled(ledger, active_plan, payload):
        return {"state": "meals_off"}
    if not planned_meals(ledger, active_plan):
        return {"state": "meals_unavailable"}
    from service import low_budget

    budget = ledger.get_nutrition_budget()
    has_budget = budget["low_budget"] or budget["weekly_budget_egp"] is not None
    return {
        "state": "ready",
        "may_cost_more": bool(has_budget and low_budget.available(ledger)),
    }


def _save_meals_for_same_targets(ledger: Any, active_plan: Any, targets: dict[str, Any], meals: dict[str, Any]) -> bool:
    """Save ``meals`` as the plan's next version; False when the plan changed meanwhile."""
    source_snapshot = ledger.get_nutrition_goal_offer_snapshot(active_plan["id"])
    with ledger.ledger_transaction(immediate=True):
        current = ledger.get_active_nutrition_plan()
        if current is None or current["id"] != active_plan["id"]:
            return False
        ledger.save_nutrition_plan(NutritionPlanVersion(
            active_plan["goal"], json.loads(active_plan["goal_reason_data_json"]),
            active_plan["intensity"], active_plan["daily_activity"], targets,
            meals=meals,
            goal_source_snapshot=json.loads(source_snapshot[0]) if source_snapshot else None,
        ))
    return True


def _rebuild_with_different_meals(ledger: Any, active_plan: Any) -> dict[str, Any]:
    """Save other meals for the plan's own targets, or say why it stays (#1241)."""
    current = planned_meals(ledger, active_plan)
    if not current:
        return {"state": "meals_unavailable"}
    targets = json.loads(active_plan["targets_json"])
    previous = json.loads(active_plan["meals_json"]) if active_plan["meals_json"] else None
    found = generate_different_meals_payload(ledger, targets, current, previous)
    if found is None:
        return {"state": "no_different_meals"}
    meals, kept = found
    if not _save_meals_for_same_targets(ledger, active_plan, targets, meals):
        return {"state": "stale"}
    return {"state": "different_meals", "kept": kept}


def save_refreshed_meals(ledger: Any, active_plan: Any) -> bool:
    """Build new meals for the plan's own targets and save them as its next version (#1180).

    False when no meals follow the rules, or the plan changed while they were built.
    """
    targets = json.loads(active_plan["targets_json"])
    fresh_meals = generate_fresh_meals_payload(ledger, targets)
    if fresh_meals is None or variants_break_meal_rules(ledger, fresh_meals.get("variants") or {}):
        return False
    return _save_meals_for_same_targets(ledger, active_plan, targets, fresh_meals)


def rebuild(
    ledger: Any, plan_id: Any, *, refresh_meals: bool = False, different_meals: bool = False,
) -> dict[str, Any]:
    """Saves the rebuilt targets (or fresh meals when ``refresh_meals=True``) when the plan is still the one previewed.

    ``state`` is ``rebuilt`` (with ``before``, ``after`` and ``meals``), ``meals_rebuilt``,
    ``meals_unavailable``, ``stale`` when the plan changed since the preview, or a ``rebuild_preview`` state.
    With ``different_meals`` it is ``different_meals`` (with ``kept``) or ``no_different_meals`` instead (#1241).
    """
    current = rebuild_preview(ledger)
    if current.get("plan_id") != plan_id:
        return {"state": "stale"} if current["state"] in {"ready", "unchanged", "meals_refresh"} else current
    if different_meals:
        if current["state"] != "unchanged":
            return {"state": "stale"}
        return _rebuild_with_different_meals(ledger, ledger.get_active_nutrition_plan())
    if refresh_meals:
        if current["state"] != "meals_refresh":
            return current
        saved = save_refreshed_meals(ledger, ledger.get_active_nutrition_plan())
        return {"state": "meals_rebuilt" if saved else "meals_unavailable"}
    if current["state"] == "meals_refresh":
        return {"state": "unchanged"}
    if current["state"] != "ready":
        return current
    active_plan = ledger.get_active_nutrition_plan()
    profile = ledger.get_nutrition_profile()
    targets = _recalculate_activity_targets(ledger, profile, active_plan, active_plan["daily_activity"])
    source_snapshot = ledger.get_nutrition_goal_offer_snapshot(active_plan["id"])
    with ledger.ledger_transaction():
        ledger.save_nutrition_plan(NutritionPlanVersion(
            active_plan["goal"], json.loads(active_plan["goal_reason_data_json"]),
            active_plan["intensity"], active_plan["daily_activity"], targets,
            goal_source_snapshot=json.loads(source_snapshot[0]) if source_snapshot else None,
        ))
    saved = ledger.get_active_nutrition_plan()
    meals = json.loads(saved["meals_json"]) if saved["meals_json"] else None
    return {"state": "rebuilt", "before": current["before"], "after": current["after"],
            "meals": bool(meals and meals.get("enabled"))}


def rebuild_setup_message(state: str, language: str, blocked_reason: str | None = None) -> str | None:
    """The fixed setup reply for a rebuild that cannot run, if one applies."""
    if state == "blocked" and blocked_reason == "doctor_protein":
        return _message("blocked_doctor_protein", language)
    return _message(state, language) if state in MESSAGES else None
