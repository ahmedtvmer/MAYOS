"""The short level exam (#1289): which questions to ask and what the answers mean.

Pure rules, no storage. This is the only place that knows the strength cut-offs;
callers get a level and reason codes, never a cut-off, a ratio or a band.

Cut-offs: estimated one-rep maximum divided by bodyweight, from Santos Junior et
al. 2021 (doi 10.1519/ssc.0000000000000627). Scaling them by bodyweight is our own
addition: a plain multiple is unfair to heavier Players.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from core.progression import calculate_epley_e1rm
from utils.equipment_access import BODYWEIGHT_ONLY

Level = Literal["beginner", "intermediate", "advanced"]
Band = Literal["low", "middle", "strong"]

LEVELS: tuple[Level, ...] = ("beginner", "intermediate", "advanced")

TRAINING_TIME = "level_training_time"
TRAINING_NOW = "level_training_now"
PROGRESS = "level_progress"
LIFTS = "level_lifts"
LEVEL_QUESTIONS = (TRAINING_TIME, TRAINING_NOW, PROGRESS, LIFTS)

UNDER_2_YEARS = "under_2_years"
TWO_TO_3_YEARS = "2_to_3_years"
THREE_PLUS_YEARS = "3_plus_years"
STOPPED_OVER_3_MONTHS = "stopped_over_3_months"
MOST_WEEKS = "most_weeks"
QUESTION_CHOICES: dict[str, tuple[str, ...]] = {
    TRAINING_TIME: (UNDER_2_YEARS, TWO_TO_3_YEARS, THREE_PLUS_YEARS),
    TRAINING_NOW: ("yes", "stopped_under_3_months", STOPPED_OVER_3_MONTHS),
    PROGRESS: (MOST_WEEKS, "most_months", "rarely"),
}

#: The old years question's choice and training age for each answer, kept in step
#: for app versions and readers that still use them.
YEARS_CHOICE = {UNDER_2_YEARS: "under_2", TWO_TO_3_YEARS: "2_to_5", THREE_PLUS_YEARS: "2_to_5"}
TRAINING_AGE_YEARS = {UNDER_2_YEARS: 1.0, TWO_TO_3_YEARS: 2.0, THREE_PLUS_YEARS: 3.0}

LIFT_NAMES = ("bench_press", "squat", "deadlift")
KG_PER_LB = 0.45359237
MIN_REPS, MAX_REPS = 1, 10
MAX_LIFT_KG = 500.0
LIFTS_MIN_AGE = 18

#: (low below, strong from) at the reference bodyweight.
STRENGTH_CUTOFFS: dict[tuple[str, str], tuple[float, float]] = {
    ("male", "bench_press"): (0.6, 1.0),
    ("male", "squat"): (0.8, 1.2),
    ("male", "deadlift"): (1.0, 1.5),
    ("female", "bench_press"): (0.4, 0.6),
    ("female", "squat"): (0.6, 1.0),
    ("female", "deadlift"): (0.8, 1.2),
}
#: Women's reference: Thomas, 2026-12-30.
REFERENCE_WEIGHT_KG = {"male": 80.0, "female": 65.0}
BODYWEIGHT_EXPONENT = 0.67
#: "Is this right?" above this many times the strong cut-off.
UNLIKELY_FACTOR = 2.0
_ROUNDING = 1e-9

REASON_UNDER_2_YEARS = "under_2_years"
REASON_LOW_LIFTS = "low_lifts"
REASON_MOST_WEEKS = "most_weeks"
REASON_STRONG_LIFTS = "strong_lifts"
REASON_YEARS_AND_PROGRESS = "years_and_progress"
REASON_BACK_AFTER_BREAK = "back_after_break"
REASON_KEPT_AFTER_BREAK = "kept_after_break"
REASON_KEPT_LIFTS_SKIPPED = "kept_lifts_skipped"
REASON_KEPT_LEVEL = "kept_level"


class LevelAnswerError(ValueError):
    """An answer to a level question is not valid. The text never repeats a lift number."""


@dataclass(frozen=True)
class ExamPlayer:
    """What the exam needs to know about the Player besides the answers."""

    sex: str | None = None
    weight_kg: float | None = None
    age: int | None = None
    equipment_access: str | None = None

    @classmethod
    def from_profile(cls, profile: Mapping[str, Any]) -> ExamPlayer:
        weight, age = profile.get("weight_kg"), profile.get("age")
        return cls(
            sex=profile.get("gender"),
            weight_kg=float(weight) if weight is not None else None,
            age=int(age) if age is not None else None,
            equipment_access=profile.get("equipment_access"),
        )

    @property
    def lifts_apply(self) -> bool:
        return self.equipment_access != BODYWEIGHT_ONLY and (
            self.age is None or self.age >= LIFTS_MIN_AGE
        )


@dataclass(frozen=True)
class LevelResult:
    level: Level
    reason: str
    #: The lifts the reason is about, in the order they are asked.
    reason_lifts: tuple[str, ...] = ()
    #: The first weeks use beginner effort and exercise order.
    easier_start: bool = False
    #: The lifts were skipped, and adding them could give advanced.
    lifts_could_raise: bool = False


def questions_for(answers: Mapping[str, Any], player: ExamPlayer) -> tuple[str, ...]:
    """The questions that can change this Player's level, given the answers so far."""
    if answers.get(TRAINING_TIME) == UNDER_2_YEARS:
        return (TRAINING_TIME,)
    if answers.get(TRAINING_NOW) == STOPPED_OVER_3_MONTHS:
        return (TRAINING_TIME, TRAINING_NOW)
    if answers.get(PROGRESS) == MOST_WEEKS or not player.lifts_apply:
        return (TRAINING_TIME, TRAINING_NOW, PROGRESS)
    return LEVEL_QUESTIONS


def applicable_answers(answers: Mapping[str, Any], player: ExamPlayer) -> dict[str, Any]:
    """The answers to questions this Player is asked; the others no longer count."""
    return {name: answers[name] for name in questions_for(answers, player) if name in answers}


def validate_level_answer(question: str, raw: Any) -> Any:
    """One checked answer in its stored form; checking a stored answer changes nothing."""
    if question == LIFTS:
        return _validate_lifts(raw)
    allowed = QUESTION_CHOICES[question]
    value = raw.strip().lower() if isinstance(raw, str) else None
    if value not in allowed:
        raise LevelAnswerError(f"must be one of {', '.join(allowed)}.")
    return value


def _validate_lifts(raw: Any) -> dict[str, Any]:
    """``{"unit": "kg" | "lb", "lifts": {name: {"weight", "reps"}}}``; skipped lifts are left out."""
    if raw is None:
        raw = {}
    if not isinstance(raw, Mapping) or not isinstance(raw.get("lifts") or {}, Mapping):
        raise LevelAnswerError("must hold a unit and the lifts.")
    unit = raw.get("unit", "kg")
    if unit not in ("kg", "lb"):
        raise LevelAnswerError("the unit must be kg or lb.")
    entered = raw.get("lifts") or {}
    if set(entered) - set(LIFT_NAMES):
        raise LevelAnswerError(f"the lifts must be among {', '.join(LIFT_NAMES)}.")
    lifts = {}
    for name in LIFT_NAMES:
        entry = entered.get(name)
        if entry is None:
            continue
        if not isinstance(entry, Mapping):
            raise LevelAnswerError(f"{name} needs a weight and reps.")
        weight, reps = entry.get("weight"), entry.get("reps")
        if weight is None and reps is None:
            continue
        if weight is None or reps is None:
            # Never guess the missing half.
            raise LevelAnswerError(f"{name} needs both a weight and reps.")
        lifts[name] = _validate_lift(name, weight, reps, unit)
    return {"unit": unit, "lifts": lifts}


def _validate_lift(name: str, weight: Any, reps: Any, unit: str) -> dict[str, Any]:
    numbers = [value for value in (weight, reps) if isinstance(value, (int, float)) and not isinstance(value, bool)]
    if len(numbers) != 2 or not all(math.isfinite(value) for value in numbers):
        raise LevelAnswerError(f"{name} needs numbers for its weight and reps.")
    if reps != int(reps) or not MIN_REPS <= reps <= MAX_REPS:
        raise LevelAnswerError(f"{name} needs {MIN_REPS} to {MAX_REPS} reps.")
    if weight <= 0 or to_kg(weight, unit) > MAX_LIFT_KG:
        raise LevelAnswerError(f"{name} needs a weight above 0 and up to {MAX_LIFT_KG:g} kg.")
    return {"weight": float(weight), "reps": int(reps)}


def to_kg(weight: float, unit: str) -> float:
    return float(weight) * KG_PER_LB if unit == "lb" else float(weight)


def _cutoffs_kg(lift: str, player: ExamPlayer) -> tuple[float, float] | None:
    if not player.weight_kg or player.weight_kg <= 0:
        return None
    sex = "female" if player.sex == "female" else "male"
    reference = REFERENCE_WEIGHT_KG[sex]
    scaled_weight = reference * (player.weight_kg / reference) ** BODYWEIGHT_EXPONENT
    low, strong = STRENGTH_CUTOFFS[(sex, lift)]
    return low * scaled_weight, strong * scaled_weight


def _estimated_max(entry: Mapping[str, Any], unit: str) -> float:
    return calculate_epley_e1rm(to_kg(entry["weight"], unit), entry["reps"])


def lift_bands(lifts_answer: Mapping[str, Any] | None, player: ExamPlayer) -> dict[str, Band]:
    """Low, middle or strong for each lift the Player gave. Never leaves the server."""
    bands: dict[str, Band] = {}
    answer = lifts_answer or {}
    for name, entry in (answer.get("lifts") or {}).items():
        cutoffs = _cutoffs_kg(name, player)
        if cutoffs is None:
            continue
        estimate = _estimated_max(entry, answer.get("unit", "kg"))
        if estimate < cutoffs[0] - _ROUNDING:
            bands[name] = "low"
        elif estimate >= cutoffs[1] - _ROUNDING:
            bands[name] = "strong"
        else:
            bands[name] = "middle"
    return bands


def unlikely_lifts(lifts_answer: Mapping[str, Any] | None, player: ExamPlayer) -> tuple[str, ...]:
    """Lifts to ask "Is this right?" about, often pounds typed as kilograms."""
    answer = lifts_answer or {}
    found = []
    for name, entry in (answer.get("lifts") or {}).items():
        cutoffs = _cutoffs_kg(name, player)
        if cutoffs and _estimated_max(entry, answer.get("unit", "kg")) > UNLIKELY_FACTOR * cutoffs[1]:
            found.append(name)
    return tuple(found)


def decide_level(
    answers: Mapping[str, Any], player: ExamPlayer, current_level: Level | None = None
) -> LevelResult:
    """The level for these answers; the first rule that fits wins.

    ``current_level`` is the level in force on a new check. Only under 2 years,
    two low lifts, weight going up most weeks or the Player's own choice lowers
    an advanced level (Thomas, 2026-12-30).
    """
    asked = applicable_answers(answers, player)
    if asked.get(TRAINING_TIME) == UNDER_2_YEARS:
        return LevelResult("beginner", REASON_UNDER_2_YEARS)
    bands = lift_bands(asked.get(LIFTS), player)
    low = tuple(name for name in LIFT_NAMES if bands.get(name) == "low")
    strong = tuple(name for name in LIFT_NAMES if bands.get(name) == "strong")
    if len(low) >= 2:
        return LevelResult("beginner", REASON_LOW_LIFTS, low)
    if asked.get(PROGRESS) == MOST_WEEKS:
        return LevelResult("beginner", REASON_MOST_WEEKS)
    three_plus = asked.get(TRAINING_TIME) == THREE_PLUS_YEARS
    if three_plus and len(strong) >= 2 and not low:
        return LevelResult("advanced", REASON_STRONG_LIFTS, strong)
    back = asked.get(TRAINING_NOW) == STOPPED_OVER_3_MONTHS
    lifts_skipped = LIFTS in questions_for(asked, player) and not bands
    if current_level == "advanced":
        reason = (
            REASON_KEPT_AFTER_BREAK if back
            else REASON_KEPT_LIFTS_SKIPPED if lifts_skipped
            else REASON_KEPT_LEVEL
        )
        return LevelResult("advanced", reason, easier_start=back)
    return LevelResult(
        "intermediate",
        REASON_BACK_AFTER_BREAK if back else REASON_YEARS_AND_PROGRESS,
        easier_start=back,
        lifts_could_raise=three_plus and lifts_skipped,
    )


def is_lower(level: Level, than: Level) -> bool:
    return LEVELS.index(level) < LEVELS.index(than)
