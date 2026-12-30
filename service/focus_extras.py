"""Focus extras as the Player sees them: a tag with its reason, and one explanation (#550).

Everything here is derived when a Program is read, from the reasons the generator
saved with it. Nothing is stored, so a Coach or a client can never write a tag.
"""

import logging
from collections.abc import Iterator
from typing import Any

from pydantic import BaseModel

from agent.program_rationale import (
    FOCUS_LIGHTEST_TRAINING_DAY,
    FOCUS_NEW_WEEKLY_EXPOSURE,
    SELECTION_FOCUS_MUSCLE_EXTRA,
    focus_muscle_labels,
)
from agent.program_weeks import normalize_program_weeks

logger = logging.getLogger(__name__)

_KIND_BY_CODE = {
    FOCUS_NEW_WEEKLY_EXPOSURE: "weekly_session",
    FOCUS_LIGHTEST_TRAINING_DAY: "sets",
}
_ORDINALS = {2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth", 7: "seventh"}
_SINGULAR_MUSCLES = frozenset({"chest", "upper_chest"})
#: What to call the extra in the explanation, by movement slot: English then Arabic.
_SLOT_NOUNS = {
    "chest_fly": ("a fly", "تمرين تفتيح"),
    "pullover": ("a pullover", "تمرين بول أوفر"),
    "shrug": ("a shrug", "تمرين ترابيس"),
    "rear_delts": ("a rear delt exercise", "تمرين كتف خلفي"),
    "side_delts": ("a lateral raise", "تمرين رفرفة جانبي"),
    "biceps_alt": ("a curl", "تمرين بايسبس"),
    "biceps_preacher": ("a curl", "تمرين بايسبس"),
    "triceps_overhead": ("a triceps extension", "تمرين ترايسبس"),
    "triceps_pushdown": ("a triceps pushdown", "تمرين ترايسبس"),
}
#: Arabic names as the app's tag shows them (`weakPointMuscle` in catalog.dart), where
#: they differ from the shared Focus labels. Only this module's sentences use them.
_APP_MUSCLE_NAMES_AR = {
    "quads": "العضلة رباعية الرؤوس",
    "glutes": "عضلات المؤخرة",
    "adductors": "العضلات المقربة",
    "abs": "عضلات البطن",
}


def _dicts(value: Any) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _params(reason: Any) -> dict[str, Any]:
    params = reason.get("params") if isinstance(reason, dict) else None
    return params if isinstance(params, dict) else {}


def _saved_focus_extras(rationale: Any) -> Iterator[tuple[tuple[int, int, str], dict[str, Any]]]:
    """Yield ((week, day, exercise id), facts) for each Focus extra still in place.

    Older Programs may lack any of these fields; an entry without them is skipped.
    A swapped exercise is skipped too: the saved reason was about the original one.
    """
    if not isinstance(rationale, dict):
        return
    for day in _dicts(rationale.get("days")):
        for record in _dicts(day.get("exercises")):
            reasons = record.get("rationale")
            if not isinstance(reasons, dict):
                continue
            selection, day_choice = reasons.get("selection"), reasons.get("day_choice")
            if (
                not isinstance(selection, dict)
                or selection.get("code") != SELECTION_FOCUS_MUSCLE_EXTRA
                or not isinstance(day_choice, dict)
                or day_choice.get("code") not in _KIND_BY_CODE
            ):
                continue
            chosen, placed = _params(selection), _params(day_choice)
            exercise_id = str(record.get("exercise_id"))
            muscle, exposures = chosen.get("muscle"), placed.get("exposures_after")
            if (
                str(chosen.get("exercise_id")) != exercise_id
                or not isinstance(muscle, str)
                or not isinstance(exposures, int)
            ):
                continue
            weekly = placed.get("weekly_exposures")
            key = (int(day.get("week_order") or 1), int(day.get("day_order") or 0), exercise_id)
            yield key, {
                "muscle": muscle,
                "kind": _KIND_BY_CODE[day_choice["code"]],
                "slot": chosen.get("slot"),
                "exposures_after": exposures,
                "weekly_exposures": weekly if isinstance(weekly, int) else exposures,
                "cross_day": placed.get("cross_day") is True,
            }


def _muscle_names(muscle: str) -> tuple[str, str]:
    """The muscle's name as the tag shows it, English then Arabic."""
    name_en, name_ar = focus_muscle_labels(muscle)
    return name_en, _APP_MUSCLE_NAMES_AR.get(muscle, name_ar)


def _arabic_count(count: int, one: str, two: str, many: str) -> str:
    return {1: one, 2: two}.get(count, f"{count} {many}")


def _reason_text(extra: dict[str, Any], day_name: str) -> dict[str, str]:
    label_en, label_ar = _muscle_names(extra["muscle"])
    muscle = label_en.lower()
    if extra["kind"] == "sets":
        return {
            "en": f"Added to {day_name} for extra {muscle} sets, because it's the lightest day that fits.",
            "ar": f"اتضاف ليوم {day_name} عشان مجموعات زيادة على {label_ar}، لأنه أخف يوم مناسب.",
        }
    exposures = extra["exposures_after"]
    ordinal = _ORDINALS.get(exposures)
    days_ar = _arabic_count(exposures, "يوم واحد", "يومين", "أيام")
    return {
        "en": f"Added to {day_name} to train {muscle} "
        + (f"a {ordinal} day this week." if ordinal else "this week."),
        "ar": f"اتضاف ليوم {day_name} عشان يبقى فيه شغل على {label_ar} {days_ar} في الأسبوع.",
    }


def label_focus_extras(weeks: list[dict[str, Any]], rationale: Any) -> None:
    """Add the read-time ``focus_extra`` tag to every Focus extra in the payload."""
    extras = dict(_saved_focus_extras(rationale))
    for week in weeks:
        for day in week["days"]:
            for exercise in day.get("exercises", []):
                exercise.pop("focus_extra", None)
                extra = extras.get((
                    int(week.get("week_order") or 1),
                    int(day.get("day_order") or 0),
                    str(exercise.get("exercise_id")),
                ))
                if extra is not None:
                    exercise["focus_extra"] = {
                        "muscle": extra["muscle"],
                        "kind": extra["kind"],
                        "reason": _reason_text(extra, str(day.get("day_name") or "")),
                    }


def with_focus_extras(program: BaseModel) -> dict[str, Any]:
    """A just-generated, single-week Program as a payload with its tags."""
    payload = program.model_dump()
    label_focus_extras([{"days": payload["days"]}], payload.get("program_rationale"))
    return payload


def _needs_explanation(extra: dict[str, Any]) -> bool:
    return extra["cross_day"] and extra["kind"] == "weekly_session"


def _explanation_text(extra: dict[str, Any], day_name: str) -> dict[str, str]:
    label_en, label_ar = _muscle_names(extra["muscle"])
    verb = "trains" if extra["muscle"] in _SINGULAR_MUSCLES else "train"
    noun_en, noun_ar = _SLOT_NOUNS.get(extra["slot"], ("an exercise", "تمرين"))
    exposures = extra["weekly_exposures"]
    times_ar = _arabic_count(exposures, "مرة", "مرتين", "مرات")
    return {
        "en": f"{label_en} now {verb} {exposures}× a week, including {noun_en} on {day_name}, "
        "to give your weak point more frequency.",
        "ar": f"دلوقتي فيه شغل على {label_ar} {times_ar} في الأسبوع، منهم {noun_ar} في يوم "
        f"{day_name}، عشان نقطة ضعفك تاخد تمرين أكتر.",
    }


def cross_day_explanation(ledger: Any) -> dict[str, str] | None:
    """Explain a Focus extra on an opposite push/pull day, once per Player.

    Call it right after a rebuild the Player started. "Once" comes from the saved
    versions: an earlier version of the Player's own with such an extra means they
    were told. Programs saved before #550 don't record ``cross_day`` and don't count.
    The rebuild is already saved, so a failure here only loses the sentence.
    """
    try:
        program = ledger.get_active_program()
        if program is None or program.published_by_coach_account_id is not None:
            return None
        extras = [
            (key, extra) for key, extra in _saved_focus_extras(program.program_rationale)
            if _needs_explanation(extra)
        ]
        if not extras or any(
            _needs_explanation(extra)
            for rationale in ledger.player_program_rationales_before(int(program.version))
            for _key, extra in _saved_focus_extras(rationale)
        ):
            return None
        day_names = {
            (int(week.get("week_order") or 1), int(day["day_order"]), str(exercise["exercise_id"])):
                str(day["day_name"])
            for week in normalize_program_weeks(program.model_dump())
            for day in week["days"]
            for exercise in day.get("exercises", [])
        }
        by_muscle: dict[str, dict[str, str]] = {}
        for key, extra in extras:
            if key in day_names:
                by_muscle.setdefault(extra["muscle"], _explanation_text(extra, day_names[key]))
        if not by_muscle:
            return None
        return {
            language: " ".join(text[language] for text in by_muscle.values())
            for language in ("en", "ar")
        }
    except Exception:
        logger.exception("Focus extra explanation could not be built")
        return None


def with_explanation(message: str, explanation: Any, language: str) -> str:
    """Append the explanation, when there is one, in the reply's language."""
    if not isinstance(explanation, dict):
        return message
    return f"{message} {explanation['ar' if language == 'ar' else 'en']}"
