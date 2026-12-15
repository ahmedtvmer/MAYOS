"""Fit each Training day inside the Player's minutes per session (#1037).

Minutes per session is the whole gym visit: warm-up, lifting and cardio. Code
estimates a day's time from its sets and rest periods and, when the day runs
over, drops exercises from the end of the day (the order puts compounds first,
so the last exercises are the extras). A day always keeps its first
``MIN_EXERCISES_PER_DAY`` exercises. No limit applies when the Player chose
"75 or more" or never answered (older accounts).
"""

from __future__ import annotations

from typing import Any

from agent.ProgramState import CardioPrescriptionSchema, ProgramDaySchema
from core.intake_choices import UNLIMITED_SESSION_MINUTES

#: Seconds one working set takes, before its rest.
WORKING_SET_SECONDS = 45
#: A ramped warm-up set: the set plus the short pause before the next one.
RAMP_SET_SECONDS = 75
#: A warm-up movement set, before its rest.
WARMUP_MOVEMENT_SET_SECONDS = 30
#: Walking to the next station and setting it up.
EXERCISE_CHANGEOVER_SECONDS = 60
MIN_EXERCISES_PER_DAY = 3


def _cardio_minutes(cardio: Any) -> int:
    if isinstance(cardio, CardioPrescriptionSchema):
        return int(cardio.minutes)
    return 0


def exercise_seconds(exercise: Any) -> int:
    working = int(exercise.working_sets)
    return (
        int(exercise.warmup_sets) * RAMP_SET_SECONDS
        + working * WORKING_SET_SECONDS
        + max(working - 1, 0) * int(exercise.rest_seconds)
        + EXERCISE_CHANGEOVER_SECONDS
    )


def estimate_day_minutes(day: ProgramDaySchema) -> float:
    """Estimated minutes for the whole day: warm-up, exercises and cardio."""
    warmup = sum(
        int(item.sets) * (WARMUP_MOVEMENT_SET_SECONDS + int(item.rest_seconds))
        for item in day.warmup_exercises
    )
    lifting = sum(exercise_seconds(exercise) for exercise in day.exercises)
    return (warmup + lifting) / 60 + _cardio_minutes(day.cardio)


def session_limit(session_minutes: Any) -> int | None:
    """The day's limit in minutes, or None when there is none."""
    try:
        minutes = int(session_minutes)
    except (TypeError, ValueError):
        return None
    if minutes >= UNLIMITED_SESSION_MINUTES:
        return None
    return minutes


def fit_days_to_session(
    days: list[ProgramDaySchema],
    rationale_days: list[dict[str, Any]],
    session_minutes: Any,
) -> None:
    """Drops exercises from the end of each over-long day, in place."""
    limit = session_limit(session_minutes)
    if limit is None:
        return
    for index, day in enumerate(days):
        dropped: list[str] = []
        while len(day.exercises) > MIN_EXERCISES_PER_DAY and estimate_day_minutes(day) > limit:
            dropped.append(day.exercises.pop().exercise_id)
        if not dropped or index >= len(rationale_days):
            continue
        rationale = rationale_days[index]
        rationale["exercises"] = [
            entry for entry in rationale.get("exercises", [])
            if entry.get("exercise_id") not in dropped
        ]
        rationale["session_minutes"] = {"limit": limit, "dropped": len(dropped)}
