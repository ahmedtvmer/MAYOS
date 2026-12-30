"""Structured, resumable player onboarding intake (ADR 021).

The module is the single source of truth for the named onboarding decisions the
domain supports: each field's name, type, allowed values/range, required/optional
status, the profile column it maps to, and any explanation shown to the player.
Validation, per-answer persistence, resume/progress, legacy prefill, the
onboarding privacy notice, and confirmation into the existing profile +
first-program path all live here.

Two disclosures are deliberately made explicit because the program code, not
guesswork, defines them:

* The male/female specialization is required profile context, but does not
  change the automatic split. This flow collects no custom split, so generation
  uses the deterministic frequency default from
  ``agent.program_blueprints.DEFAULT_SPLIT_BY_FREQUENCY`` (via
  ``agent.program_rules.get_default_split``); glute priority is an opt-in for
  any player.
* Every question is a closed choice (#1037). ``core.intake_choices`` says what
  each choice does; the profile keeps the legacy free-text columns in step so
  older readers see the same values.
"""

from __future__ import annotations

import logging
import math
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from service import onboarding as onboarding_service
from service import analytics
from service import injuries as injuries_service
from service import injury_followup
from service import level as level_service
from service.program_analytics import ProgramAnalyticsActor, capture_program_generated
from service._base import ledger_scope
from service.messages import (
    register_intake_copy_message_allowlists,
    structured_message,
)
from service.profile_fields import PROFILE_REBUILD_FIELDS
from service.weight_history import player_local_date
from service.weight_limits import MAX_WEIGHT_KG, MIN_WEIGHT_KG
from service.weight_trend_alerts import evaluate_for_player
from utils.equipment_access import (
    BODYWEIGHT_ONLY,
    COMMERCIAL_GYM,
    EQUIPMENT_ACCESS_VALUES,
    HOME_GYM,
    map_equipment_access,
)
from core.weak_points import WEAK_POINT_MUSCLES, validate_weak_points
from core.weak_point_suggestions import suggest_weak_points_for_goals
from core.movement_restriction_suggestions import suggest_movement_restrictions
from core.movement_restrictions import validate_movement_restrictions
from core import intake_choices as choices
from core import level_exam

logger = logging.getLogger(__name__)

STATUS_IN_PROGRESS = "in_progress"
STATUS_CONFIRMING = "confirming"
STATUS_CONFIRMED = "confirmed"

MIN_TEXT_LENGTH = 2
MAX_TEXT_LENGTH = 500

SPECIALIZATION_FREQUENCY_DESCRIPTION = (
    "Full Body for 1-3 days, Upper/Lower for 4 days, and Upper/Lower plus PPL "
    "for 5 days. Glute priority is an optional choice for anyone."
)

#: The required specialization is profile context and does not select the
#: player's default split. Glute priority is an opt-in for any player.
SPECIALIZATION_EXPLANATION = (
    "Your specialization is required profile context and does not change your "
    "default training split. We use your weekly frequency: "
    f"{SPECIALIZATION_FREQUENCY_DESCRIPTION}"
)

SPECIALIZATION_OPTION_DESCRIPTIONS: dict[str, str] = {
    "male": f"Default split by frequency: {SPECIALIZATION_FREQUENCY_DESCRIPTION}",
    "female": f"Default split by frequency: {SPECIALIZATION_FREQUENCY_DESCRIPTION}",
}

#: What each goal choice does to the Program and Nutrition.
GOAL_OPTION_DESCRIPTIONS: dict[str, str] = {
    choices.GOAL_LOSE_FAT: "Cardio on training days and a calorie deficit.",
    choices.GOAL_BUILD_MUSCLE: "A small calorie surplus to build muscle.",
    choices.GOAL_STAY_FIT: "Maintenance calories to keep what you have.",
}

EXPERIENCE_OPTION_DESCRIPTIONS: dict[str, str] = {
    choices.EXPERIENCE_UNDER_2: "Beginner program: simpler progressions.",
    choices.EXPERIENCE_2_TO_5: "Intermediate program.",
    choices.EXPERIENCE_5_PLUS: "Advanced program: room for more weekly sets when your progress stalls.",
}

SESSION_MINUTES_EXPLANATION = (
    "Your whole time in the gym, including warm-up and cardio. "
    "Each day's exercises and sets fit inside it."
)
SESSION_MINUTES_OPTION_DESCRIPTIONS: dict[str, str] = {
    "30": "Fat-loss cardio: 10 minutes.",
    "45": "Fat-loss cardio: 15 minutes.",
    "60": "Fat-loss cardio: 25 minutes.",
    "75_plus": "Your full program, with 25 minutes of fat-loss cardio.",
}

INJURY_AREAS_EXPLANATION = (
    "Pick every area that hurts or has an injury. The assistant asks you about it next."
)
INJURY_AREAS_HINT = "Body areas, for example: knee, back. 'None' is a valid answer."

STRESS_OPTION_DESCRIPTIONS: dict[str, str] = {
    "high": "Fewer extra sets until things calm down.",
}
SLEEP_OPTION_DESCRIPTIONS: dict[str, str] = {
    choices.SLEEP_UNDER_6: "Fewer extra sets so you can recover.",
}

SKIPPED_EXERCISES_EXPLANATION = (
    "Your program never includes these; another exercise for the same muscles takes their place."
)
MAX_SKIPPED_EXERCISES = 20
#: Common dislikes offered as one-tap choices (#1039), found in the Exercise
#: library by name when the intake is read; a name with no match is left out.
COMMON_SKIPPED_EXERCISE_NAMES = (
    "burpee", "walking lunge", "barbell back squat", "barbell deadlift", "chest dip",
    "pull up", "barbell hip thrust", "treadmill run", "jump squat", "push up",
)

BIRTHDAY_HINT = "Your birthday, for example 1998-04-23 (year-month-day)."


class IntakeError(Exception):
    """Base class for structured-intake failures. The route maps each subclass."""


class IntakeValidationError(IntakeError):
    """A submitted answer (or the confirmation set) is invalid -> HTTP 400."""


class IntakeDisclosureRequired(IntakeError):
    """Answers were submitted before the onboarding privacy notice -> HTTP 403."""


class IntakeAlreadyConfirmed(IntakeError):
    """The intake can no longer be edited because it is confirmed -> HTTP 409."""


class IntakeLiftsUnlikely(IntakeError):
    """Lift numbers the Player should confirm first ("Is this right?") -> HTTP 409."""

    def __init__(self, lifts: tuple[str, ...]):
        super().__init__("Check these lift numbers, then confirm them.")
        self.lifts = lifts


class IntakeConfirmInProgress(IntakeError):
    """Another confirmation owns the claim; a concurrent caller gets HTTP 409."""


@dataclass(frozen=True)
class IntakeField:
    """One named onboarding decision and its domain contract."""

    name: str
    kind: str  # "enum" | "int" | "float" | "text" | "date" | "multi" | "weak_points"
    required: bool
    profile_key: str
    allowed: tuple[str, ...] = ()
    minimum: float | None = None
    maximum: float | None = None
    explanation: str | None = None
    hint: str | None = None
    examples: tuple[str, ...] = ()
    #: Player-facing description per allowed value, written from the actual
    #: generation rule for that value. Shown on the option card.
    option_descriptions: dict[str, str] = field(default_factory=dict)


#: Ordered list of fields the visual flow collects (#1037: every one a choice).
INTAKE_FIELDS: tuple[IntakeField, ...] = (
    IntakeField(
        "gender", "enum", True, "gender",
        allowed=("male", "female"), explanation=SPECIALIZATION_EXPLANATION,
        option_descriptions=SPECIALIZATION_OPTION_DESCRIPTIONS,
    ),
    IntakeField("birthday", "date", True, "birthday", hint=BIRTHDAY_HINT),
    IntakeField("height_cm", "float", True, "height_cm", minimum=100, maximum=250),
    IntakeField(
        "weight_kg", "float", True, "weight_kg",
        minimum=MIN_WEIGHT_KG, maximum=MAX_WEIGHT_KG,
    ),
    IntakeField(
        "target_weight_kg", "float", False, "target_weight_kg",
        minimum=MIN_WEIGHT_KG, maximum=MAX_WEIGHT_KG,
    ),
    IntakeField(
        "current_goal", "enum", True, "current_goal",
        allowed=choices.GOAL_CHOICES, option_descriptions=GOAL_OPTION_DESCRIPTIONS,
    ),
    IntakeField(
        "training_experience", "enum", True, "training_experience",
        allowed=choices.EXPERIENCE_CHOICES, option_descriptions=EXPERIENCE_OPTION_DESCRIPTIONS,
    ),
    IntakeField("weekly_frequency", "int", True, "weekly_frequency", minimum=1, maximum=5),
    IntakeField(
        "session_minutes", "enum", True, "session_minutes",
        allowed=choices.SESSION_MINUTES_CHOICES, explanation=SESSION_MINUTES_EXPLANATION,
        option_descriptions=SESSION_MINUTES_OPTION_DESCRIPTIONS,
    ),
    IntakeField(
        "equipment_access", "enum", True, "equipment_access",
        allowed=EQUIPMENT_ACCESS_VALUES,
        option_descriptions={
            COMMERCIAL_GYM: "A fully equipped commercial gym.",
            HOME_GYM: "Equipment you keep at home, such as weights or machines.",
            BODYWEIGHT_ONLY: "No gym equipment; train with your bodyweight.",
        },
    ),
    IntakeField(
        "injury_areas", "multi", True, "injury_areas",
        allowed=(choices.INJURY_NONE, *choices.INJURY_AREA_CHOICES),
        explanation=INJURY_AREAS_EXPLANATION, hint=INJURY_AREAS_HINT,
    ),
    IntakeField(
        "stress_level", "enum", True, "stress_level",
        allowed=choices.STRESS_CHOICES, option_descriptions=STRESS_OPTION_DESCRIPTIONS,
    ),
    IntakeField(
        "sleep_hours", "enum", True, "sleep_hours",
        allowed=choices.SLEEP_CHOICES, option_descriptions=SLEEP_OPTION_DESCRIPTIONS,
    ),
    IntakeField(
        "skipped_exercises", "exercises", False, "skipped_exercises",
        explanation=SKIPPED_EXERCISES_EXPLANATION,
    ),
    IntakeField("weak_points", "weak_points", False, "weak_points", allowed=WEAK_POINT_MUSCLES),
)

#: Profile fields the intake no longer asks, still validated when the Profile,
#: the chat or an older app build edits them (#1037).
LEGACY_FIELDS: tuple[IntakeField, ...] = (
    IntakeField("age", "int", False, "age", minimum=12, maximum=100),
    IntakeField("training_age_years", "float", False, "training_age_years", minimum=0, maximum=70),
    IntakeField("long_term_goal", "text", False, "long_term_goal"),
    IntakeField("injuries_or_limitations", "text", False, "injuries_or_limitations"),
    IntakeField("stress_and_sleep", "text", False, "stress_and_sleep"),
    IntakeField("rep_preference", "enum", False, "rep_preference", allowed=("low", "balanced", "high")),
    IntakeField("proportions", "enum", False, "proportions",
                allowed=("long_legs", "balanced", "long_torso")),
)
LEGACY_FIELD_BY_NAME: dict[str, IntakeField] = {field.name: field for field in LEGACY_FIELDS}
FIELD_BY_NAME: dict[str, IntakeField] = {field.name: field for field in INTAKE_FIELDS}
REQUIRED_FIELDS: tuple[str, ...] = tuple(field.name for field in INTAKE_FIELDS if field.required)

#: The level exam's questions (#1289). They replace ``training_experience`` for an
#: app that can show them. The app owns their words, so there is no copy here.
LEVEL_FIELDS: tuple[IntakeField, ...] = (
    *(
        IntakeField(name, "enum", True, name, allowed=allowed)
        for name, allowed in level_exam.QUESTION_CHOICES.items()
    ),
    # Skippable: no answer means the lifts were skipped.
    IntakeField(level_exam.LIFTS, "level_lifts", False, level_exam.LIFTS),
)
LEVEL_FIELD_BY_NAME: dict[str, IntakeField] = {field.name: field for field in LEVEL_FIELDS}


def _exam_player(answers: dict[str, Any]) -> level_exam.ExamPlayer:
    """The Player as their sign-up answers describe them so far (plain values)."""
    profile = profile_values_from_answers(
        {name: answers[name] for name in ("gender", "weight_kg", "birthday", "equipment_access") if name in answers}
    )
    return level_exam.ExamPlayer.from_profile(profile)


def flow_fields(answers: dict[str, Any], level_exam_flow: bool) -> tuple[IntakeField, ...]:
    """The questions this sign-up asks, in order.

    With the exam, equipment comes first because bodyweight-only Players skip the
    lifts, and questions that can't change the level are left out.
    """
    if not level_exam_flow:
        return INTAKE_FIELDS
    asked = level_exam.questions_for(answers, _exam_player(answers))
    fields: list[IntakeField] = []
    for spec in INTAKE_FIELDS:
        if spec.name == "training_experience":
            fields.append(FIELD_BY_NAME["equipment_access"])
            fields.extend(LEVEL_FIELD_BY_NAME[name] for name in asked)
        elif spec.name != "equipment_access":
            fields.append(spec)
    return tuple(fields)


def _level_result(answers: dict[str, Any]) -> level_exam.LevelResult | None:
    """The level these answers give, once every required level question is answered."""
    player = _exam_player(answers)
    asked = level_exam.questions_for(answers, player)
    if any(name not in answers for name in asked if name != level_exam.LIFTS):
        return None
    return level_exam.decide_level(answers, player)

def _range_message(spec: IntakeField) -> str:
    if spec.minimum is not None and spec.maximum is not None:
        return f"between {spec.minimum:g} and {spec.maximum:g}"
    if spec.minimum is not None:
        return f">= {spec.minimum:g}"
    return f"<= {spec.maximum:g}"


def _intake_copy_message(code: str, fallback: str | None) -> dict[str, Any] | None:
    """Adds shared structured metadata without changing the English copy."""
    if fallback is None:
        return None
    return structured_message(code, {}, fallback)


def _program_message_metadata(message: str | None) -> dict[str, Any] | None:
    if message is None:
        return None
    return structured_message(
        "intake.program_generation_unavailable.v1", {}, message
    )


def _intake_option_slug(wire_value: str) -> str:
    """Maps a stable enum wire value to its readable metadata-code segment."""
    return re.sub(r"[^a-z0-9]+", "_", wire_value.lower()).strip("_")


def _intake_field_copy_codes(spec: IntakeField) -> tuple[str, ...]:
    codes = []
    for kind, copy_text in (("explanation", spec.explanation), ("hint", spec.hint)):
        if copy_text is not None:
            codes.append(f"intake.{spec.name}.{kind}.v1")
    codes.extend(
        f"intake.{spec.name}.example.{index}.v1"
        for index, _ in enumerate(spec.examples, start=1)
    )
    codes.extend(
        f"intake.{spec.name}.option.{_intake_option_slug(value)}.v1"
        for value in spec.option_descriptions
    )
    return tuple(codes)


INTAKE_COPY_MESSAGE_PARAM_ALLOWLISTS = {
    code: frozenset()
    for spec in INTAKE_FIELDS
    for code in _intake_field_copy_codes(spec)
}
register_intake_copy_message_allowlists(INTAKE_COPY_MESSAGE_PARAM_ALLOWLISTS)


def _validate_enum(spec: IntakeField, raw: Any, *, case_insensitive: bool = False) -> str:
    if not isinstance(raw, str):
        raise IntakeValidationError(
            f"Invalid value for '{spec.name}': must be one of {', '.join(spec.allowed)}."
        )
    value = raw.strip()
    if case_insensitive:
        value = next(
            (option for option in spec.allowed if option.casefold() == value.casefold()),
            value,
        )
    else:
        value = value.lower()
    if value not in spec.allowed:
        raise IntakeValidationError(
            f"Invalid value for '{spec.name}': must be one of {', '.join(spec.allowed)}."
        )
    return value


def _validate_number(spec: IntakeField, raw: Any, *, integer: bool) -> int | float:
    if isinstance(raw, bool):
        raise IntakeValidationError(f"Invalid value for '{spec.name}': must be a number.")
    if isinstance(raw, (int, float)):
        value = float(raw)
    elif isinstance(raw, str):
        match = re.fullmatch(r"\s*([+-]?\d+(?:\.\d+)?)\s*", raw)
        if not match:
            raise IntakeValidationError(f"Invalid value for '{spec.name}': must be a number.")
        value = float(match.group(1))
    else:
        raise IntakeValidationError(f"Invalid value for '{spec.name}': must be a number.")
    if not math.isfinite(value):
        raise IntakeValidationError(f"Invalid value for '{spec.name}': must be a finite number.")
    if integer and value != int(value):
        raise IntakeValidationError(f"Invalid value for '{spec.name}': must be a whole number.")
    result: int | float = int(value) if integer else value
    if spec.minimum is not None and result < spec.minimum:
        raise IntakeValidationError(
            f"Invalid value for '{spec.name}': must be {_range_message(spec)}."
        )
    if spec.maximum is not None and result > spec.maximum:
        raise IntakeValidationError(
            f"Invalid value for '{spec.name}': must be {_range_message(spec)}."
        )
    return result


def _validate_text(spec: IntakeField, raw: Any) -> str:
    if not isinstance(raw, str):
        raise IntakeValidationError(f"Invalid value for '{spec.name}': must be text.")
    value = raw.strip()
    if len(value) < MIN_TEXT_LENGTH:
        raise IntakeValidationError(
            f"Invalid value for '{spec.name}': must be at least {MIN_TEXT_LENGTH} characters."
        )
    if len(value) > MAX_TEXT_LENGTH:
        raise IntakeValidationError(
            f"Invalid value for '{spec.name}': must be at most {MAX_TEXT_LENGTH} characters."
        )
    return value


def _validate_birthday(raw: Any) -> str:
    try:
        birthday = choices.parse_birthday(raw)
    except ValueError as exc:
        raise IntakeValidationError(f"Invalid value for 'birthday': {exc}") from None
    age = choices.age_on(birthday, datetime.now(UTC).date())
    if not choices.MIN_AGE <= age <= choices.MAX_AGE:
        raise IntakeValidationError(
            f"Invalid value for 'birthday': age must be between {choices.MIN_AGE} and {choices.MAX_AGE}."
        )
    return birthday.isoformat()


_INJURY_AREA_WORDS = {
    **{area: area for area in choices.INJURY_AREA_CHOICES},
    "lower back": "back", "lower_back": "back", "wrist": "wrist_or_elbow",
    "elbow": "wrist_or_elbow", "wrist or elbow": "wrist_or_elbow",
    "no": choices.INJURY_NONE, "none": choices.INJURY_NONE, "nothing": choices.INJURY_NONE,
}


def _validate_injury_areas(raw: Any) -> list[str]:
    """A list of areas, or ['none']. Older app builds type them as text."""
    if isinstance(raw, str):
        raw = [part for part in re.split(r"[,;\n]", raw) if part.strip()]
    if not isinstance(raw, list) or not raw:
        raise IntakeValidationError(
            "Invalid value for 'injury_areas': choose 'none' or at least one body area."
        )
    areas: list[str] = []
    for item in raw:
        word = _INJURY_AREA_WORDS.get(str(item).strip().casefold()) if isinstance(item, str) else None
        if word is None:
            raise IntakeValidationError(
                "Invalid value for 'injury_areas': must be 'none' or among "
                + ", ".join(choices.INJURY_AREA_CHOICES) + "."
            )
        if word not in areas:
            areas.append(word)
    if choices.INJURY_NONE in areas:
        if len(areas) > 1:
            raise IntakeValidationError(
                "Invalid value for 'injury_areas': 'none' cannot be combined with body areas."
            )
        return [choices.INJURY_NONE]
    return [area for area in choices.INJURY_AREA_CHOICES if area in areas]


def validate_skipped_exercises(raw: Any) -> list[dict[str, str]]:
    """Up to 20 {exercise_id, exercise_name} pairs, first mention kept."""
    if not isinstance(raw, list) or len(raw) > MAX_SKIPPED_EXERCISES:
        raise IntakeValidationError(
            f"Invalid value for 'skipped_exercises': at most {MAX_SKIPPED_EXERCISES} exercises."
        )
    result: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            raise IntakeValidationError("Invalid value for 'skipped_exercises': each item is an exercise.")
        exercise_id = str(item.get("exercise_id") or "").strip()
        name = " ".join(str(item.get("exercise_name") or "").split())
        if not exercise_id or len(exercise_id) > 64 or not name or len(name) > 120:
            raise IntakeValidationError(
                "Invalid value for 'skipped_exercises': each item needs an exercise_id and exercise_name."
            )
        if all(existing["exercise_id"] != exercise_id for existing in result):
            result.append({"exercise_id": exercise_id, "exercise_name": name})
    return result


def validate_answer(field_name: str, raw: Any) -> Any:
    """Validates and normalizes one named answer, raising a field-specific error."""
    if field_name in LEVEL_FIELD_BY_NAME:
        try:
            return level_exam.validate_level_answer(field_name, raw)
        except level_exam.LevelAnswerError as exc:
            raise IntakeValidationError(f"Invalid value for '{field_name}': {exc}") from None
    spec = FIELD_BY_NAME.get(field_name) or LEGACY_FIELD_BY_NAME.get(field_name)
    if spec is None:
        raise IntakeValidationError(f"Unknown onboarding field '{field_name}'.")
    if field_name == "weak_points":
        try:
            return validate_weak_points(raw)
        except ValueError as exc:
            raise IntakeValidationError(str(exc)) from None
    if spec.kind == "date":
        return _validate_birthday(raw)
    if spec.kind == "multi":
        return _validate_injury_areas(raw)
    if spec.kind == "exercises":
        return validate_skipped_exercises(raw)
    if field_name == "session_minutes" and isinstance(raw, (int, float)) and not isinstance(raw, bool):
        raw = choices.session_minutes_choice(raw) or str(raw)
    case_insensitive_enum = False
    if field_name == "equipment_access":
        if not isinstance(raw, str):
            raise IntakeValidationError("Invalid value for 'equipment_access': must be text.")
        raw = map_equipment_access(raw)
        case_insensitive_enum = True
    if spec.kind == "enum":
        return _validate_enum(spec, raw, case_insensitive=case_insensitive_enum)
    if spec.kind == "int":
        return _validate_number(spec, raw, integer=True)
    if spec.kind == "float":
        return _validate_number(spec, raw, integer=False)
    return _validate_text(spec, raw)


#: Words that name a goal choice in a short chat or Profile phrase (#1037, #1106).
_FRANCO_LOSE_FAT_WORDS = re.compile(
    r"\b(?:a5es+|akh?es+|5es+|a5sar\s+d[eo]h[ou]n|akhsar\s+d[eo]h[ou]n|"
    r"khesara(?:t)?\s+d[eo]h[ou]n|tansh(?:ee|i)f|anash?ef|ta(?:5|kh)s(?:ee|i)s|"
    r"a7ra2\s+d[eo]h[ou]n|7ar2\s+d[eo]h[ou]n|anazel\s+wazn[iy]?)\b"
)
_BUILD_MUSCLE_WORDS = re.compile(
    r"build(?:ing)?\s+musc(?:le|el)|musc(?:le|el)|bigger|hypertroph|bulk|gain|mass|size|"
    r"عضل|ضخام|تضخيم|تضخم|اتضخم|اضخم|اكبر|حجم|تخين|زياده\s+(?:ال)?وزن|ازود\s+وزني|"
    r"ابني\s+(?:ال)?عضل|بناء\s+(?:ال)?عضل|"
    r"\b(?:3ad[ae]l|3adalat|adakh?am|ada5am|atdakh?am|atda5am|tadkh?eem|tad5eem|tad5im|"
    r"abn[iy]\s+3ad[ae]l|azawed\s+(?:wazn[iy]|3ad[ae]l|7agm[iy]))\b"
)
_STAY_FIT_WORDS = re.compile(
    r"stay\s+fit|get\s+fit|fit(?:ness)?|healthy|health|maintain|maintenance|"
    r"keep\s+(?:my\s+)?(?:shape|weight|fitness)|stay\s+in\s+shape|"
    r"لياق|صح[هة]|صحي|حافظ|محافظ|احافظ|فورم|تثبيت\s+(?:ال)?وزن|اثبت\s+وزني|"
    r"\b(?:l[ei]ya2a|se7+a|a7afez\s+3al[ae]\s+(?:gesm[iy]|gism[iy]|wazn[iy])|"
    r"asabet\s+wazn[iy]|tasbeet\s+wazn|forma)\b"
)
_GOAL_CHOICE_WORDS = {
    **{choice: choice for choice in choices.GOAL_CHOICES},
    **{label.casefold(): choice for choice, label in choices.GOAL_LABELS.items()},
    "lose fat": choices.GOAL_LOSE_FAT, "build muscle": choices.GOAL_BUILD_MUSCLE,
    "stay fit": choices.GOAL_STAY_FIT, "خسارة دهون": choices.GOAL_LOSE_FAT,
    "خسارة الدهون": choices.GOAL_LOSE_FAT, "بناء عضل": choices.GOAL_BUILD_MUSCLE,
    "بناء العضلات": choices.GOAL_BUILD_MUSCLE, "لياقة وصحة": choices.GOAL_STAY_FIT,
}


def goal_choice_from_text(text: Any) -> str | None:
    """The goal choice a short phrase names, or None when it names none.

    Fat loss uses the same keyword reader as the Program (``classify_goal``);
    a phrase that could mean two goals is None, so the caller asks.
    """
    if not isinstance(text, str):
        return None
    phrase = " ".join(text.strip().casefold().split())
    if phrase in _GOAL_CHOICE_WORDS:
        return _GOAL_CHOICE_WORDS[phrase]
    from agent.program_blueprints import _normalize_arabic_goal, classify_goal

    normalized = _normalize_arabic_goal(phrase)
    direction = classify_goal(phrase)
    found = set()
    if direction == "lose" or _FRANCO_LOSE_FAT_WORDS.search(normalized):
        found.add(choices.GOAL_LOSE_FAT)
    if direction == "gain" or _BUILD_MUSCLE_WORDS.search(normalized):
        found.add(choices.GOAL_BUILD_MUSCLE)
    if _STAY_FIT_WORDS.search(normalized):
        found.add(choices.GOAL_STAY_FIT)
    if not found:
        from core.weak_point_suggestions import suggest_weak_points

        # "grow my glutes", «عايز صدر أكبر»: naming muscles to grow is Build muscle.
        if suggest_weak_points(phrase):
            found.add(choices.GOAL_BUILD_MUSCLE)
    return found.pop() if len(found) == 1 else None


def normalize_goal_answer(raw: Any) -> str:
    """A goal edit: the choice it names, else the legacy free text (older app builds)."""
    choice = goal_choice_from_text(raw)
    if choice is not None:
        return choice
    return _validate_text(
        IntakeField("current_goal", "text", True, "current_goal"), raw
    )


def legacy_prefill(legacy_state: dict[str, Any] | None) -> dict[str, Any]:
    """Maps unambiguous values from an incomplete legacy three-step intake.

    Deterministic and LLM-free. Only values the legacy graph validated into
    ``profile_data`` are eligible, and only for questions the intake still asks
    in the same form (#1037); everything else is asked again.
    """
    if not legacy_state:
        return {}
    data = legacy_state.get("profile_data")
    if not isinstance(data, dict):
        return {}
    prefilled: dict[str, Any] = {}
    for name in ("gender", "height_cm", "weight_kg", "weekly_frequency", "equipment_access"):
        if data.get(name) is None:
            continue
        try:
            prefilled[name] = validate_answer(name, data[name])
        except IntakeValidationError:
            continue
    experience = choices.experience_for_training_age(data.get("training_age_years"))
    if data.get("training_age_years") is not None and experience is not None:
        prefilled["training_experience"] = experience
    return prefilled


def _answers_from_profile(profile: dict[str, Any]) -> dict[str, Any]:
    """The intake answers a saved profile already gives, in intake form."""
    answers: dict[str, Any] = {}
    for spec in INTAKE_FIELDS:
        value = profile.get(spec.profile_key)
        if spec.name == "training_experience" and value is None:
            value = choices.experience_for_training_age(profile.get("training_age_years"))
        if value is None:
            continue
        if spec.name == "session_minutes":
            value = choices.session_minutes_choice(value)
            if value is None:
                continue
        if spec.name == "injury_areas" and value == []:
            value = [choices.INJURY_NONE]
        if spec.name == "skipped_exercises" and not value:
            # Never asked of older accounts (#1039); an empty list is no answer.
            continue
        try:
            answers[spec.name] = validate_answer(spec.name, value)
        except IntakeValidationError:
            # A legacy free-text value (or an out-of-range one) is not an
            # answer to the choice question; the profile keeps it as it is.
            continue
    return answers


def profile_values_from_answers(answers: dict[str, Any]) -> dict[str, Any]:
    """Profile columns written from the intake answers, legacy columns in step (#1037)."""
    profile: dict[str, Any] = {}
    for name, value in answers.items():
        spec = FIELD_BY_NAME.get(name)
        if spec is not None:
            profile[spec.profile_key] = value
    if "session_minutes" in profile:
        profile["session_minutes"] = choices.session_minutes_value(profile["session_minutes"])
    if "training_experience" in profile:
        profile["training_age_years"] = choices.training_age_for_experience(
            profile["training_experience"]
        )
    if "birthday" in profile:
        profile["age"] = choices.age_on(
            choices.parse_birthday(profile["birthday"]), datetime.now(UTC).date()
        )
    if "stress_level" in profile or "sleep_hours" in profile:
        profile["stress_and_sleep"] = choices.stress_and_sleep_text(
            profile.get("stress_level"), profile.get("sleep_hours")
        )
    if "injury_areas" in profile:
        areas = [area for area in profile["injury_areas"] if area != choices.INJURY_NONE]
        profile["injury_areas"] = areas
        profile["injuries_or_limitations"] = choices.injury_areas_text(areas)
    return profile


def _initialize_confirmed_from_profile(ledger: Any, profile: dict[str, Any], active: Any) -> None:
    """Synthesizes confirmed intake state for an account with a profile and program."""
    ledger.save_intake_state(
        status=STATUS_CONFIRMED,
        disclosure_acknowledged=1,
        confirmed_at=profile.get("created_at"),
        program_name=active.program_name,
        weekly_frequency=active.weekly_frequency,
    )
    for name, value in _answers_from_profile(profile).items():
        ledger.save_intake_answer(name, value, prefilled=False)


def _initialize_in_progress_from_profile(ledger: Any, profile: dict[str, Any]) -> None:
    """Prefills an editable intake from a profile written before completion.

    A prior intake flow could persist the profile before first-program creation.
    Such an account resumes as in_progress with its answered values prefilled,
    never as confirmed-with-no-program. The disclosure is treated as accepted
    because the profile was saved only after that flow's disclosure step.
    """
    ledger.save_intake_state(status=STATUS_IN_PROGRESS, disclosure_acknowledged=1)
    for name, value in _answers_from_profile(profile).items():
        ledger.save_intake_answer(name, value, prefilled=True)


def ensure_intake(db: Any, ledger_id: str, ledger: Any | None = None) -> None:
    """Creates the structured state on first read/answer, idempotently.

    Order of resolution: an existing structured state wins; otherwise a profile
    plus an active program means the account already onboarded (confirmed, values
    from the profile); a profile with no active program resumes in_progress with
    values prefilled; otherwise an incomplete legacy intake prefills compatible
    fields; otherwise the intake starts empty.

    This is the only write on ``GET /onboarding/intake`` and it is required:
    legacy accounts have no structured row, so the contract must synthesize their
    prefill/confirmed state on first read.
    """
    with ledger_scope(db, ledger, ledger_id) as ledger:
        if ledger.get_intake_state() is not None:
            return
        profile = ledger.get_player_profile()
        if profile:
            active = ledger.get_active_program()
            if active is not None:
                _initialize_confirmed_from_profile(ledger, profile, active)
            else:
                _initialize_in_progress_from_profile(ledger, profile)
            return
        prefilled = legacy_prefill(ledger.load_onboarding_state())
        ledger.save_intake_state(status=STATUS_IN_PROGRESS)
        for name, value in prefilled.items():
            ledger.save_intake_answer(name, value, prefilled=True)


_COMMON_SKIPPED_CACHE_BUILD_ATTEMPTS = 2


def _catalog_exercise_revision(db: Any) -> tuple[str, int] | None:
    """Current catalog exercise revision (generation, counter), or None if unavailable."""
    catalog_lock = getattr(db, "_catalog_lock", None)
    catalog_conn = getattr(db, "catalog_conn", None)
    if (
        catalog_lock is None
        or catalog_conn is None
        or not callable(getattr(catalog_conn, "execute", None))
    ):
        return None
    try:
        with catalog_lock:
            row = catalog_conn.execute(
                "SELECT generation, counter FROM program_revision WHERE id = 1"
            ).fetchone()
    except sqlite3.Error:
        return None
    if row is None:
        return None
    return (str(row[0]), int(row[1]))


def _copy_common_skipped_exercises(
    items: list[dict[str, str]],
) -> list[dict[str, str]]:
    return [dict(item) for item in items]


def _search_common_skipped_exercises(
    finder: Any,
) -> tuple[list[dict[str, str]], bool]:
    found: list[dict[str, str]] = []
    had_error = False
    for name in COMMON_SKIPPED_EXERCISE_NAMES:
        try:
            rows = finder(name, limit=1)
        except Exception:  # noqa: BLE001 - a missing library row hides one chip only
            had_error = True
            rows = []
        if not rows:
            continue
        row = rows[0]
        exercise_id = str(row.get("id") or row.get("exercise_id") or "")
        label = str(row.get("display_name") or row.get("name") or "")
        if exercise_id and label and all(item["exercise_id"] != exercise_id for item in found):
            found.append({"exercise_id": exercise_id, "exercise_name": label})
    return found, had_error


def _common_skipped_exercises(db: Any) -> list[dict[str, str]]:
    """The one-tap skip choices that exist in this Exercise library."""
    finder = getattr(db, "find_exercises_by_name", None)
    if not callable(finder):
        return []
    cache_lock = getattr(db, "_common_skipped_exercises_lock", None)
    if cache_lock is None:
        items, _ = _search_common_skipped_exercises(finder)
        return items
    with cache_lock:
        items: list[dict[str, str]] = []
        for _ in range(_COMMON_SKIPPED_CACHE_BUILD_ATTEMPTS):
            revision = _catalog_exercise_revision(db)
            if revision is None:
                break
            cached = getattr(db, "_common_skipped_exercises_cache", None)
            if cached is not None and cached[0] == revision:
                return _copy_common_skipped_exercises(cached[1])
            items, had_error = _search_common_skipped_exercises(finder)
            if had_error:
                return items
            after_revision = _catalog_exercise_revision(db)
            if after_revision is None:
                return items
            if after_revision == revision:
                db._common_skipped_exercises_cache = (revision, items)
                return _copy_common_skipped_exercises(items)
        else:
            return items
    items, _ = _search_common_skipped_exercises(finder)
    return items


def warm_common_skipped_exercises(db: Any) -> None:
    """Shares the request builder so startup and revision refresh cannot build twice."""
    _common_skipped_exercises(db)


def _current_answers(answers: dict[str, Any], level_exam_flow: bool = False) -> dict[str, Any]:
    """Saved answers to questions the intake still asks.

    An intake started before #1037 may hold answers to removed questions
    (proportions, age, free-text goal...); they are dropped, and a saved answer
    that no longer fits its question is asked again.
    """
    current: dict[str, Any] = {}
    for name, entry in answers.items():
        if name not in FIELD_BY_NAME and not (level_exam_flow and name in LEVEL_FIELD_BY_NAME):
            continue
        try:
            validate_answer(name, entry["value"])
        except IntakeValidationError:
            continue
        current[name] = entry
    if level_exam_flow:
        asked = {spec.name for spec in flow_fields(_plain(current), True)}
        current = {name: entry for name, entry in current.items() if name in asked}
    return current


def _plain(answers: dict[str, Any]) -> dict[str, Any]:
    return {name: entry["value"] for name, entry in answers.items()}


def build_view(
    db: Any, ledger_id: str, ledger: Any | None = None, *, level_exam_flow: bool = False
) -> dict[str, Any]:
    """The full intake contract: schema, saved answers, prefill markers, progress."""
    with ledger_scope(db, ledger, ledger_id) as ledger:
        ensure_intake(db, ledger_id, ledger=ledger)
        state = ledger.get_intake_state() or {}
        answers = _current_answers(ledger.load_intake_answers(), level_exam_flow)
        saved_restrictions = validate_movement_restrictions(
            (ledger.get_player_profile() or {}).get("movement_restrictions") or []
        )

    plain_answers = _plain(answers)
    asked_fields = flow_fields(plain_answers, level_exam_flow)
    required = [spec.name for spec in asked_fields if spec.required]
    level_result = _level_result(plain_answers) if level_exam_flow else None
    fields: list[dict[str, Any]] = []
    for spec in asked_fields:
        entry = answers.get(spec.name)
        fields.append(
            {
                "name": spec.name,
                "type": spec.kind,
                "required": spec.required,
                "allowed_values": list(spec.allowed),
                "minimum": spec.minimum,
                "maximum": spec.maximum,
                "minimum_length": MIN_TEXT_LENGTH if spec.kind == "text" else None,
                "maximum_length": MAX_TEXT_LENGTH if spec.kind == "text" else None,
                "profile_field": spec.profile_key,
                "explanation": spec.explanation,
                "explanation_message": _intake_copy_message(
                    f"intake.{spec.name}.explanation.v1", spec.explanation
                ),
                "hint": spec.hint,
                "hint_message": _intake_copy_message(
                    f"intake.{spec.name}.hint.v1", spec.hint
                ),
                "examples": list(spec.examples),
                "example_messages": [
                    _intake_copy_message(
                        f"intake.{spec.name}.example.{index}.v1", example
                    )
                    for index, example in enumerate(spec.examples, start=1)
                ],
                "option_descriptions": dict(spec.option_descriptions),
                "option_description_messages": {
                    option_value: _intake_copy_message(
                        f"intake.{spec.name}.option.{_intake_option_slug(option_value)}.v1",
                        option_description,
                    )
                    for option_value, option_description in spec.option_descriptions.items()
                },
                "answer": entry["value"] if entry else None,
                "prefilled": bool(entry["prefilled"]) if entry else False,
                "answered": entry is not None,
                "updated_at": entry["updated_at"] if entry else None,
            }
        )

    status = state.get("status", STATUS_IN_PROGRESS)
    program = None
    if status == STATUS_CONFIRMED:
        program_message = state.get("program_message")
        program = {
            "program_name": state.get("program_name"),
            "weekly_frequency": state.get("weekly_frequency"),
            "program_message": program_message,
            "program_message_metadata": _program_message_metadata(program_message),
        }
    return {
        "status": status,
        "profile_rebuild_fields": list(PROFILE_REBUILD_FIELDS),
        "disclosure_acknowledged": bool(state.get("disclosure_acknowledged")),
        "fields": fields,
        "suggested_weak_points": suggest_weak_points_for_goals(
            answers.get("current_goal", {}).get("value", ""), "",
        ),
        "suggested_movement_restrictions": suggest_movement_restrictions(
            choices.injury_areas_text(answers.get("injury_areas", {}).get("value") or [])
        ),
        "movement_restrictions": saved_restrictions,
        "common_skipped_exercises": _common_skipped_exercises(db),
        "progress": {
            "answered_required": sum(1 for name in required if name in answers),
            "required_total": len(required),
            "answered": len(answers),
            "total_fields": len(asked_fields),
            "next_unanswered": next((name for name in required if name not in answers), None),
        },
        "level_result": level_service.result_view(level_result) if level_result else None,
        "program": program,
    }


def acknowledge_disclosure(
    db: Any, ledger_id: str, ledger: Any | None = None, *, level_exam_flow: bool = False
) -> dict[str, Any]:
    """Records acknowledgment of the onboarding privacy notice before answers."""
    with ledger_scope(db, ledger, ledger_id) as ledger:
        ensure_intake(db, ledger_id, ledger=ledger)
        ledger.save_intake_state(disclosure_acknowledged=1)
        # The same step shows the hosted chat notice: agreed once, never asked again.
        ledger.record_chat_consent()
    return build_view(db, ledger_id, ledger=ledger, level_exam_flow=level_exam_flow)


def save_answer(
    db: Any,
    ledger_id: str,
    field_name: str,
    raw: Any,
    ledger: Any | None = None,
    *,
    player_account_id: str | None = None,
    client: analytics.ClientContext = analytics.UNKNOWN_CLIENT,
    level_exam_flow: bool = False,
    confirmed_lifts: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Validates and persists one answer; refuses after confirmation.

    Editing an already-answered field overwrites only that field, so earlier
    answers are never lost. The write is idempotent. In the level exam, answers
    to questions that no longer apply are removed, lifts included (#1289).
    """
    with ledger_scope(db, ledger, ledger_id) as ledger:
        ensure_intake(db, ledger_id, ledger=ledger)
        state = ledger.get_intake_state() or {}
        if state.get("status") == STATUS_CONFIRMED:
            raise IntakeAlreadyConfirmed(
                "This intake is already confirmed and can no longer be edited."
            )
        if not state.get("disclosure_acknowledged"):
            raise IntakeDisclosureRequired(
                "Acknowledge the onboarding privacy notice before saving answers."
            )
        level_question = level_exam_flow and field_name in LEVEL_FIELD_BY_NAME
        if field_name not in FIELD_BY_NAME and not level_question:
            raise IntakeValidationError(f"Unknown onboarding field '{field_name}'.")
        value = validate_answer(field_name, raw)
        if level_question:
            _check_level_answer(ledger, field_name, value, confirmed_lifts)
        if field_name == "weak_points" and any(
            point.get("source") == "default" for point in value
        ) and (ledger.get_player_profile() or {}).get("gender") != "female":
            raise IntakeValidationError(
                "The default glutes Weak point is only available for female profiles."
            )
        with ledger.ledger_transaction():
            ledger.save_intake_answer(field_name, value, prefilled=False)
            if level_exam_flow:
                saved = ledger.load_intake_answers()
                asked = _current_answers(saved, level_exam_flow=True)
                ledger.delete_intake_answers(
                    name for name in LEVEL_FIELD_BY_NAME if name in saved and name not in asked
                )
    return build_view(db, ledger_id, ledger=ledger, level_exam_flow=level_exam_flow)


def _check_level_answer(
    ledger: Any, field_name: str, value: Any, confirmed_lifts: tuple[str, ...]
) -> None:
    """Refuses a level answer that isn't asked, or lift numbers to confirm first."""
    answers = _plain(_current_answers(ledger.load_intake_answers(), level_exam_flow=True))
    player = _exam_player(answers)
    if field_name not in level_exam.questions_for(answers, player):
        raise IntakeValidationError(f"'{field_name}' does not apply to these answers.")
    if field_name == level_exam.LIFTS:
        unlikely = tuple(
            name for name in level_exam.unlikely_lifts(value, player) if name not in confirmed_lifts
        )
        if unlikely:
            raise IntakeLiftsUnlikely(unlikely)


INTAKE_INJURY_SOURCE_PREFIX = "intake-area:"


def _record_intake_injuries(
    db: Any,
    ledger: Any,
    areas: list[str],
    player_account_id: str | None,
    client: analytics.ClientContext,
    language: str = "ar",
) -> None:
    """One injury record per chosen area; the assistant follows each up (#1038)."""
    followups: list[tuple[str, str | None]] = []
    for area in areas:
        record = injuries_service.create_injury(
            db,
            ledger,
            player_account_id=player_account_id,
            body_area=choices.INJURY_AREA_BODY_AREAS[area],
            description=f"{choices.INJURY_AREA_LABELS[area]} (chosen at sign-up)",
            source_event_key=INTAKE_INJURY_SOURCE_PREFIX + area,
            client=client,
        )
        followups.append((area, str(record["id"]) if record and record.get("id") else None))
    ledger.sync_legacy_injuries_projection()
    injury_followup.start(ledger, followups, language)


def _open_injury_followup(ledger: Any) -> bool:
    """Posts the first injury follow-up question after the welcome; never fails the sign-up."""
    try:
        return injury_followup.open_first_question(ledger)
    except Exception:  # noqa: BLE001
        logger.exception("Could not open the injury follow-up")
        return False


def _confirmation_result(state: dict[str, Any]) -> dict[str, Any]:
    program_message = state.get("program_message")
    return {
        "status": STATUS_CONFIRMED,
        "program_name": state.get("program_name"),
        "weekly_frequency": state.get("weekly_frequency"),
        "program_message": program_message,
        "program_message_metadata": _program_message_metadata(program_message),
    }


def confirm_intake(
    db: Any,
    ledger_id: str,
    player_account_id: str | None = None,
    ledger: Any | None = None,
    *,
    client: analytics.ClientContext = analytics.UNKNOWN_CLIENT,
    movement_restrictions: list[str] | None = None,
    language: str | None = None,
    level_exam_flow: bool = False,
) -> dict[str, Any]:
    """Writes the confirmed profile and creates the first program, exactly once.

    Concurrency (ADR 021): the single status row is claimed atomically
    (``in_progress`` -> ``confirming``) before any generation, so a second request
    that arrives while generation is in flight is refused 409 instead of
    generating a second program; once confirmed, both replay the stored result.
    Generation reuses ``service.onboarding.complete_onboarding`` and obeys
    program authority (ADR 026). If generation fails, the claim is released back
    to ``in_progress`` and the error re-raised so the player can retry.
    """
    with ledger_scope(db, ledger, ledger_id) as ledger:
        ensure_intake(db, ledger_id, ledger=ledger)
        state = ledger.get_intake_state() or {}
        if state.get("status") == STATUS_CONFIRMED:
            return _confirmation_result(state)
        if state.get("status") == STATUS_CONFIRMING:
            raise IntakeConfirmInProgress("A program is already being generated for this intake.")
        if not state.get("disclosure_acknowledged"):
            raise IntakeDisclosureRequired(
                "Acknowledge the onboarding privacy notice before creating your program."
            )

        answers = _current_answers(ledger.load_intake_answers(), level_exam_flow)
        plain_answers = _plain(answers)
        missing = [
            spec.name for spec in flow_fields(plain_answers, level_exam_flow)
            if spec.required and spec.name not in answers
        ]
        if missing:
            raise IntakeValidationError(
                "Missing required onboarding answers: " + ", ".join(missing) + "."
            )

        normalized_restrictions = (
            validate_movement_restrictions(movement_restrictions)
            if movement_restrictions is not None else None
        )
        confirmed_instant = datetime.now(UTC)
        confirmed_at = confirmed_instant.isoformat()
        if not ledger.claim_intake_confirmation(confirmed_at):
            # Lost the race: replay if the winner already confirmed, else report busy.
            state = ledger.get_intake_state() or {}
            if state.get("status") == STATUS_CONFIRMED:
                return _confirmation_result(state)
            raise IntakeConfirmInProgress("A program is already being generated for this intake.")

        profile = profile_values_from_answers(plain_answers)
        level_result = _level_result(plain_answers) if level_exam_flow else None
        if level_result is not None:
            # Decided again here: sex, birthday, weight and equipment may have changed on review.
            profile.update(
                level_service.level_columns(plain_answers, level_result, now=confirmed_instant)
            )
        if normalized_restrictions is not None:
            profile["movement_restrictions"] = normalized_restrictions
        try:
            with ledger.ledger_transaction():
                if level_result is not None:
                    ledger.save_intake_answer(
                        "training_experience", profile["training_experience"], prefilled=False
                    )
                ledger.upsert_player_profile_with_weight_history(
                    profile, player_local_date(ledger, ledger_id, confirmed_instant).isoformat()
                )
                _record_intake_injuries(
                    db, ledger, profile.get("injury_areas") or [], player_account_id, client,
                    language="en" if language == "en" else "ar",
                )
            if player_account_id:
                evaluate_for_player(db, player_account_id, ledger=ledger)
            result = onboarding_service.complete_onboarding(
                db,
                ledger_id,
                player_account_id=player_account_id,
                ledger=ledger,
                language=language,
            )
        except BaseException:
            ledger.release_intake_confirmation(datetime.now(UTC).isoformat())
            raise

        program = result.get("program")
        ledger.clear_onboarding_state()
        injury_followup_open = _open_injury_followup(ledger)

        if program is None:
            ledger.save_intake_state(
                status=STATUS_CONFIRMED,
                confirmed_at=confirmed_at,
                program_message=result.get("program_message"),
            )
            return {
                "status": STATUS_CONFIRMED,
                "program_name": None,
                "weekly_frequency": None,
                "program_message": result.get("program_message"),
                "program_message_metadata": _program_message_metadata(
                    result.get("program_message")
                ),
                "injury_followup": injury_followup_open,
            }

        ledger.save_intake_state(
            status=STATUS_CONFIRMED,
            confirmed_at=confirmed_at,
            program_name=program.program_name,
            weekly_frequency=program.weekly_frequency,
            program_message=None,
        )
        persisted = ledger.get_active_program()
        if result.get("program_generated") and player_account_id and persisted is not None:
            capture_program_generated(
                ProgramAnalyticsActor(player_account_id, "player"),
                "onboarding",
                persisted,
                client=client,
            )
        return {
            "status": STATUS_CONFIRMED,
            "program_name": program.program_name,
            "weekly_frequency": program.weekly_frequency,
            "program_message": None,
            "injury_followup": injury_followup_open,
        }
