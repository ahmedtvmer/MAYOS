"""Fit each Training day inside the Player's minutes per session (#1037).

Minutes per session is the whole gym visit: warm-up, lifting and cardio. Code
estimates a day's time from its sets and rest periods and, when the day runs
over, drops the least important exercise first: small extras (abs, forearms,
calves, adductors, shrugs) before arm and shoulder isolation, before the
big-muscle isolation, and the main compound lifts last. Among equals the later
one goes. Some blueprints open with a small exercise on purpose, so position
alone is not importance. A day always keeps ``MIN_EXERCISES_PER_DAY`` exercises.

Short sessions (60 minutes or less) first make room (Thomas, 2026-12-15:
"each take 2 sets would not affect the time much but they are essential"):
rests are capped and only the day's first lifts keep a ramp warm-up set.
The trim then never drops the week's last exercise for an essential muscle
(quads, hamstrings, glutes, chest, back, shoulders, triceps, biceps, core). No limit applies when the Player chose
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

#: How much a slot matters when the session is short: higher goes first.
_DROP_RANK: dict[str, int] = {
    **dict.fromkeys(
        ("abs", "forearm_reverse", "forearm_wrist", "calf", "shrug", "adductors"), 3
    ),
    **dict.fromkeys(
        (
            "side_delts", "rear_delts", "biceps_preacher", "biceps_alt",
            "triceps_pushdown", "triceps_overhead", "glute_iso",
        ),
        2,
    ),
    **dict.fromkeys(("quad_iso", "ham_curl", "chest_fly"), 1),
}
#: A slot not named above counts as a main lift.
_MAIN_LIFT_RANK = 0

#: Essential muscles: the week keeps at least one exercise for each.
ESSENTIAL_GROUPS: dict[str, frozenset[str]] = {
    "quads": frozenset({"quad_compound", "quad_lunge", "quad_iso"}),
    "hamstrings": frozenset({"ham_curl", "ham_hinge"}),
    "glutes": frozenset({"glute_thrust", "glute_iso"}),
    "chest": frozenset({"flat_press", "incline_press", "chest_fly"}),
    "back": frozenset({"vertical_pull", "horizontal_row", "upper_back_pull", "pullover"}),
    "shoulders": frozenset({"shoulder_press", "side_delts"}),
    "triceps": frozenset({"triceps_pushdown", "triceps_overhead"}),
    "biceps": frozenset({"biceps_preacher", "biceps_alt"}),
    "core": frozenset({"abs"}),
}

#: Short sessions: (rest cap for main lifts, rest cap for the rest, lifts that keep a ramp set).
_SHORT_SESSION_RULES: dict[int, tuple[int, int, int]] = {
    30: (90, 60, 1), 45: (120, 75, 2), 60: (150, 90, 2),
}


def _group_of(exercise: Any) -> str | None:
    slot = getattr(exercise, "slot_key", None)
    return next((name for name, slots in ESSENTIAL_GROUPS.items() if slot in slots), None)


def _make_room(day: ProgramDaySchema, limit: int) -> bool:
    """Caps rests and ramp sets for a short session; True when anything changed."""
    rule = next((rule for minutes, rule in sorted(_SHORT_SESSION_RULES.items()) if limit <= minutes), None)
    if rule is None:
        return False
    main_cap, other_cap, ramped = rule
    changed = False
    # The day is reordered later (compounds first), so the ramp stays on the
    # first main lifts, not on whatever sits first now.
    main_lifts = 0
    for exercise in day.exercises:
        main = _drop_rank(exercise) == _MAIN_LIFT_RANK
        cap = main_cap if main else other_cap
        if int(exercise.rest_seconds) > cap:
            exercise.rest_seconds = cap
            changed = True
        ramp = min(int(exercise.warmup_sets), 1) if main and main_lifts < ramped else 0
        main_lifts += 1 if main else 0
        if int(exercise.warmup_sets) != ramp:
            exercise.warmup_sets = ramp
            changed = True
    return changed


def _week_counts(days: list[ProgramDaySchema]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for day in days:
        for exercise in day.exercises:
            group = _group_of(exercise)
            if group is not None:
                counts[group] = counts.get(group, 0) + 1
    return counts


def _drop_rank(exercise: Any) -> int:
    slot = getattr(exercise, "slot_key", None)
    if slot is None:
        return 0
    return _DROP_RANK.get(str(slot), _MAIN_LIFT_RANK)


def _least_important_index(day: ProgramDaySchema, week: dict[str, int] | None = None) -> int | None:
    """The exercise to drop next: highest drop rank, the later one among equals.

    An exercise that is the week's last one for an essential muscle is kept;
    ``None`` when nothing else can go.
    """
    week = week or {}
    droppable = [
        index for index, exercise in enumerate(day.exercises)
        if (group := _group_of(exercise)) is None or week.get(group, 0) > 1
    ]
    if not droppable:
        return None
    return max(droppable, key=lambda index: (_drop_rank(day.exercises[index]), index))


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
    """Drops the least important exercises from each over-long day, in place."""
    limit = session_limit(session_minutes)
    if limit is None:
        return
    for index, day in enumerate(days):
        dropped: list[str] = []
        roomier = estimate_day_minutes(day) > limit and _make_room(day, limit)
        while len(day.exercises) > MIN_EXERCISES_PER_DAY and estimate_day_minutes(day) > limit:
            position = _least_important_index(day, _week_counts(days))
            if position is None:
                break  # only the week's last essential exercises are left
            dropped.append(day.exercises.pop(position).exercise_id)
        if not (dropped or roomier) or index >= len(rationale_days):
            continue
        rationale = rationale_days[index]
        rationale["exercises"] = [
            entry for entry in rationale.get("exercises", [])
            if entry.get("exercise_id") not in dropped
        ]
        rationale["session_minutes"] = {
            "limit": limit, "dropped": len(dropped), "shorter_rests": roomier,
        }
