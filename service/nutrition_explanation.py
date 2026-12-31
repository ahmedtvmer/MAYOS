"""Why the Player's calorie target is what it is (#1338).

Built once here, for the Targets view and for the assistant. It only explains the
numbers saved with the Nutrition plan and never recalculates them from today's
weight. The steps are shown only when they really lead to the target.
"""

from __future__ import annotations

import json
import math
from typing import Any

from core.nutrition_targets import ACTIVITY_FACTORS

#: The training-day share of maintenance in ``calculate_targets``.
_TRAINING_DAY_FACTOR = 0.0625
#: Targets are rounded to 10 kcal, so the saved maintenance can be this far off.
_ROUNDING_KCAL = 10

_TEXT = {
    "title": ("How we got your number", "حسبنا رقمك إزاي؟"),
    "kcal": ("{} kcal", "{} سعرة"),
    "about": ("about {} kcal", "حوالي {} سعرة"),
    "rest": ("Your body at rest", "جسمك وهو مرتاح"),
    "rest_why": ("What your body uses in a day just to stay alive.", "اللي جسمك بيحرقه في اليوم عشان يعيش بس."),
    "day": ("With your day and training", "مع يومك وتمرينك"),
    "target": ("Your target", "هدفك"),
    "lose": ("Less than you use, so you lose fat at a steady pace.", "أقل من اللي بتحرقه، عشان تخس بمعدل ثابت."),
    "maintain": ("About what you use, so your weight stays steady.", "قريب من اللي بتحرقه، عشان وزنك يفضل ثابت."),
    "gain": ("A bit more than you use, so your body can build muscle.", "أكتر شوية من اللي بتحرقه، عشان جسمك يبني عضل."),
    "estimate": ("This is a starting estimate. Your weigh-ins show if it needs to change.",
                 "ده تقدير للبداية. لما تسجل وزنك هنعرف لو محتاج يتغير."),
    "floor": ("Your goal pace would put you lower than this. We stopped here because eating less isn't a safe "
              "target. Fat loss will be a bit slower.",
              "المعدل اللي اخترته كان هينزّلك عن كده. وقفنا هنا لأن الأقل من كده مش هدف آمن. هتخس أبطأ شوية."),
    "minimum": ("This is the lowest safe target for you, so we don't go below it.", "ده أقل هدف آمن ليك، فمش بننزل عنه."),
    "coach": ("Your Coach set these targets for you. Ask them if you want to know why.",
              "مدربك هو اللي حدد الأهداف دي ليك. لو عايز تعرف السبب، اسأله."),
    "pace_lowered": ("We lowered this from your weigh-ins. Your real results are a better guide than the first estimate.",
                     "قللنا الرقم ده بناءً على وزنك اللي سجلته. نتيجتك الحقيقية أدق من التقدير الأول."),
    "pace_raised": ("We raised this from your weigh-ins. Your real results are a better guide than the first estimate.",
                    "زوّدنا الرقم ده بناءً على وزنك اللي سجلته. نتيجتك الحقيقية أدق من التقدير الأول."),
    "cardio": ("Today shows {today} because you did extra cardio. Your usual target is {usual}.",
               "النهارده الرقم {today} عشان عملت كارديو زيادة. هدفك العادي {usual}."),
    "chat_target": ("Your target is {} kcal.", "هدفك {} سعرة."),
    "less": ("Stick to your target of {usual} kcal. The lowest safe target for you is {floor} kcal, "
             "so don't eat less than that.",
             "خليك على هدفك: {usual} سعرة. أقل هدف آمن ليك {floor} سعرة، فبلاش تاكل أقل منه."),
    "less_at_floor": ("Your target of {usual} kcal is already the lowest safe target for you, so don't eat less than that.",
                      "هدفك {usual} سعرة هو أقل هدف آمن ليك، فبلاش تاكل أقل منه."),
    "less_coach": ("Your Coach set your calories, so ask them before you eat less.",
                   "مدربك هو اللي حدد سعراتك، فاسأله قبل ما تاكل أقل."),
}


def _index(language: str | None) -> int:
    return 1 if str(language or "").startswith("ar") else 0


def explain(ledger: Any, plan: Any, targets: dict[str, Any], language: str | None = "en") -> dict[str, Any] | None:
    """The explanation of the saved ``targets``, or None when nothing true can be said."""
    calories = int(targets.get("calories") or 0)
    if calories <= 0:
        return None
    if plan["author"] == "Coach":
        return _short("coach", calories, targets, language)
    pace_case = _pace_case(ledger, plan, calories)
    if pace_case is not None:
        return _short(pace_case, calories, targets, language)
    return _steps(plan, targets, calories, language)


def explain_in_both(ledger: Any, plan: Any, targets: dict[str, Any]) -> dict[str, dict[str, Any]] | None:
    """The explanation by language: the app shows the one on screen, whichever request sent it."""
    english = explain(ledger, plan, targets, "en")
    return None if english is None else {"en": english, "ar": explain(ledger, plan, targets, "ar")}


def add_cardio(explanation: dict[str, Any], today_calories: int, language: str | None = "en") -> None:
    """Say why today's number is higher than the usual target."""
    if today_calories > explanation["usual_kcal"]:
        explanation["cardio"] = _TEXT["cardio"][_index(language)].format(
            today=f"{today_calories:,}", usual=f"{explanation['usual_kcal']:,}")


def why_reply(explanation: dict[str, Any], language: str | None) -> str:
    """The chat answer to "why this number?": the card's own words."""
    index = _index(language)
    lines = [_TEXT["chat_target"][index].format(f"{explanation['usual_kcal']:,}")]
    if explanation["steps"]:
        lines = [f"{explanation['title']}{'' if index else ':'}"]
        lines += [f"- {step['label']}: {step['value']}. {step['reason']}" for step in explanation["steps"]]
    lines += [explanation[key] for key in ("text", "note", "cardio", "estimate") if explanation.get(key)]
    return "\n".join(lines)


def eat_less_reply(explanation: dict[str, Any], language: str | None) -> str | None:
    """The chat answer to "can I eat less?": never a number below the Calorie floor."""
    index = _index(language)
    if explanation["case"] == "coach":
        return _TEXT["less_coach"][index]
    floor, usual = explanation["floor_kcal"], explanation["usual_kcal"]
    if floor is None:
        return None
    if usual <= floor:
        return _TEXT["less_at_floor"][index].format(usual=f"{usual:,}")
    return _TEXT["less"][index].format(usual=f"{usual:,}", floor=f"{floor:,}")


def _base(case: str, calories: int, targets: dict[str, Any], language: str | None) -> dict[str, Any]:
    floor = float(targets.get("calorie_floor") or 0)
    return {"case": case, "title": _TEXT["title"][_index(language)], "steps": [], "text": None, "note": None,
            "cardio": None, "estimate": None, "usual_kcal": calories,
            "floor_kcal": math.ceil(floor / 10) * 10 if floor > 0 else None}


def _short(case: str, calories: int, targets: dict[str, Any], language: str | None) -> dict[str, Any]:
    return {**_base(case, calories, targets, language), "text": _TEXT[case][_index(language)]}


def _pace_case(ledger: Any, plan: Any, calories: int) -> str | None:
    """Raised or lowered by the pace check the Player accepted.

    A later rebuild or activity change keeps the plan's reason but works the
    target out again, so the reason only counts while the calories are still the
    ones that were accepted.
    """
    reason = json.loads(plan["goal_reason_data_json"] or "{}")
    if reason.get("code") != "pace_check" or reason.get("proposal_id") is None:
        return None
    before, accepted = ledger.get_nutrition_pace_change(int(reason["proposal_id"]))
    if before is None or accepted != calories or before == accepted:
        return None
    return "pace_raised" if accepted > before else "pace_lowered"


def _steps(plan: Any, targets: dict[str, Any], calories: int, language: str | None) -> dict[str, Any] | None:
    bmr, maintenance = float(targets.get("bmr") or 0), float(targets.get("maintenance") or 0)
    if bmr <= 0 or maintenance <= bmr:
        return None
    goal, floor_applied = plan["goal"], bool(targets.get("floor_applied"))
    if not _leads_to_target(goal, maintenance, calories):
        return _short("minimum", calories, targets, language) if floor_applied else None
    index = _index(language)

    def step(label: str, unit: str, kcal: int, reason: str) -> dict[str, str]:
        return {"label": _TEXT[label][index], "value": _TEXT[unit][index].format(f"{kcal:,}"), "reason": reason}

    training_days = _saved_training_days(plan["daily_activity"], bmr, maintenance)
    return {
        **_base("floor" if floor_applied and goal == "lose" else "steps", calories, targets, language),
        "steps": [
            step("rest", "kcal", round(bmr), _TEXT["rest_why"][index]),
            step("day", "about", round(maintenance / 5) * 5, _day_reason(training_days, index)),
            step("target", "kcal", calories, _TEXT[goal][index]),
        ],
        "note": _TEXT["floor"][index] if floor_applied and goal == "lose" else None,
        "estimate": _TEXT["estimate"][index],
    }


def _leads_to_target(goal: str, maintenance: float, calories: int) -> bool:
    if goal == "lose":
        return calories < maintenance
    if goal == "gain":
        return calories > maintenance
    return goal == "maintain" and abs(calories - maintenance) <= _ROUNDING_KCAL


def _saved_training_days(activity: str | None, bmr: float, maintenance: float) -> int | None:
    """The training days behind the saved numbers; the program may have changed since."""
    factor = ACTIVITY_FACTORS.get(str(activity))
    if factor is None:
        return None
    days = (maintenance / bmr - factor) / _TRAINING_DAY_FACTOR
    whole = round(days)
    return whole if 0 <= whole <= 7 and abs(days - whole) < 0.1 else None


def _day_reason(training_days: int | None, index: int) -> str:
    if not training_days:
        return ("Adds your daily movement.", "زوّدنا حركتك في اليوم.")[index]
    if index:
        days = {1: "ويوم تمرين واحد", 2: "ويومين تمرين"}.get(training_days, f"و{training_days} أيام تمرين")
        return f"زوّدنا حركتك في اليوم {days} في الأسبوع."
    return f"Adds your daily movement and {training_days} training day{'' if training_days == 1 else 's'} a week."
