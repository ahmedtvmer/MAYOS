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
(quads, hamstrings, glutes, chest, back, shoulders, triceps, biceps, core).

A full-body day keeps its shape (Thomas, 2026-12-15): at least one push, one
pull and one lower exercise. Extras go first; then a day keeps one arm or core
exercise, rotating triceps, biceps and core across the week's full-body days;
then the region with the most exercises gives one up. No limit applies when the Player chose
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
    # A Romanian deadlift counts for glutes too (Thomas, 2026-12-15).
    "glutes": frozenset({"glute_thrust", "glute_iso", "ham_hinge"}),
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


def _groups_of(exercise: Any) -> tuple[str, ...]:
    """Every essential muscle the exercise counts for (an RDL: hamstrings and glutes)."""
    slot = getattr(exercise, "slot_key", None)
    return tuple(name for name, slots in ESSENTIAL_GROUPS.items() if slot in slots)


def _group_of(exercise: Any) -> str | None:
    groups = _groups_of(exercise)
    return groups[0] if groups else None


def _week_last(exercise: Any, week: dict[str, int]) -> bool:
    """True when dropping it leaves the week without one of its essential muscles."""
    return any(week.get(group, 0) <= 1 for group in _groups_of(exercise))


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


#: Full-body regions: a full-body day keeps at least one of each.
_REGIONS: dict[str, frozenset[str]] = {
    "push": frozenset({"flat_press", "incline_press", "chest_fly", "shoulder_press"}),
    "pull": frozenset({"vertical_pull", "horizontal_row", "upper_back_pull", "pullover"}),
    "lower": frozenset({
        "quad_compound", "quad_lunge", "quad_iso", "ham_curl", "ham_hinge",
        "glute_thrust", "glute_iso",
    }),
}
#: The slot a full-body day gets when it has none from a region.
REGION_FILL: dict[str, tuple[str, ...]] = {
    "push": ("flat_press", "incline_press", "shoulder_press"),
    "pull": ("horizontal_row", "vertical_pull"),
    "lower": ("quad_compound", "ham_hinge", "glute_thrust"),
}


#: Small extras a full-body day may trade for its missing push, pull or lower
#: slot, so the day keeps its set count (Thomas's 18-set full-body day), most
#: tradeable first. Each counts with the slots that train the same muscle; a
#: trade must leave that muscle two exposures in the week.
_TRADEABLE_EXTRAS: dict[str, frozenset[str]] = {
    "shrug": frozenset({"shrug", "horizontal_row", "upper_back_pull"}),
    "forearm_wrist": frozenset({"forearm_wrist", "forearm_reverse"}),
    "forearm_reverse": frozenset({"forearm_wrist", "forearm_reverse"}),
    "calf": frozenset({"calf"}),
    "adductors": frozenset({"adductors"}),
}


def with_region_slots(slots: list[str], other_days: list[list[str]]) -> list[str]:
    """The day's slots with its missing push, pull or lower added.

    Each added slot takes the place of a small extra whose muscle keeps two
    exposures in the week after the trade; with none, it is added on top.
    """
    result = list(slots)
    others = [slot for day in other_days for slot in day]
    for fill in missing_region_slots(result):
        trade = None
        for extra, muscle in _TRADEABLE_EXTRAS.items():
            if extra not in result:
                continue
            index = result.index(extra)
            after = [*others, *result[:index], fill, *result[index + 1:]]
            if sum(1 for slot in after if slot in muscle) >= 2:
                trade = index
                break
        if trade is None:
            result.append(fill)
        else:
            result[trade] = fill
    return result


#: The region a full-body day opens with, by its place in the week, so the
#: week's days start with push, pull and legs in turn (Thomas, 2026-12-15).
LEAD_ROTATION = ("push", "pull", "lower")
_COMPOUND_ARCHETYPES = {"heavy_compound": 0, "medium_compound": 1}


def with_lead_region(slots: list[str], position: int) -> list[str]:
    """The day's slots with its lead region's compounds ahead of every other compound.

    The first compound becomes the day's main lift, so day 1 opens with push,
    day 2 with pull and day 3 with legs. A small-muscle opener before the
    first compound keeps its place.
    """
    from agent.program_blueprints import SLOT_SPECS

    def rank(slot: str) -> int | None:
        spec = SLOT_SPECS.get(slot)
        return _COMPOUND_ARCHETYPES.get(spec.archetype) if spec else None

    lead = _REGIONS[LEAD_ROTATION[position % len(LEAD_ROTATION)]]
    compounds = [slot for slot in slots if rank(slot) is not None]
    leaders = sorted((slot for slot in compounds if slot in lead), key=lambda slot: rank(slot))
    if not leaders or not compounds:
        return list(slots)
    first = slots.index(compounds[0])
    rest = [slot for slot in slots[first:] if slot not in leaders]
    return [*slots[:first], *leaders, *rest]


def missing_region_slots(slots: list[str]) -> list[str]:
    """Slots that give a full-body day its missing push, pull or lower exercise."""
    added: list[str] = []
    for region, region_slots in _REGIONS.items():
        if any(slot in region_slots for slot in slots):
            continue
        fill = next((slot for slot in REGION_FILL[region] if slot not in slots), None)
        if fill is not None:
            added.append(fill)
    return added


#: The slot added when the week's templates have no exercise for an essential muscle.
ESSENTIAL_FILL: dict[str, str] = {
    "quads": "quad_compound", "hamstrings": "ham_curl", "glutes": "glute_thrust",
    "chest": "flat_press", "back": "horizontal_row", "shoulders": "shoulder_press",
    "triceps": "triceps_pushdown", "biceps": "biceps_preacher", "core": "abs",
}
_LOWER_GROUPS = frozenset({"quads", "hamstrings", "glutes"})


def missing_essential_slots(week_slots: list[list[str]]) -> dict[int, list[str]]:
    """Per day index, the slots that give the week each missing essential muscle.

    A lower-body muscle goes to the day with the fewest lower slots, any other
    to the day with the fewest slots; the earlier day wins a tie.
    """
    added: dict[int, list[str]] = {}
    if not week_slots:
        return added
    present = {slot for slots in week_slots for slot in slots}
    for group, slots in ESSENTIAL_GROUPS.items():
        if present & slots:
            continue
        fill = ESSENTIAL_FILL[group]

        def load(index: int) -> int:
            day = [*week_slots[index], *added.get(index, [])]
            if group in _LOWER_GROUPS:
                return sum(1 for slot in day if slot in _REGIONS["lower"])
            return len(day)

        target = min(range(len(week_slots)), key=lambda index: (load(index), index))
        added.setdefault(target, []).append(fill)
        present.add(fill)
    return added


#: The rotating arm or core slot, in the order full-body days take them.
_ACCESSORY_ROTATION = ("triceps", "biceps", "core")
_ACCESSORY_GROUPS = frozenset(_ACCESSORY_ROTATION)


def _region_of(exercise: Any) -> str | None:
    slot = getattr(exercise, "slot_key", None)
    return next((name for name, slots in _REGIONS.items() if slot in slots), None)


def accessory_plan(days: list[ProgramDaySchema], full_body: list[bool]) -> dict[str, int]:
    """Which full-body day keeps each arm/core group: triceps, biceps, core in turn.

    A group goes to its turn's day when that day has it, else to the next
    full-body day that has it.
    """
    indexes = [index for index, flag in enumerate(full_body) if flag and index < len(days)]
    plan: dict[str, int] = {}
    for turn, group in enumerate(_ACCESSORY_ROTATION):
        if not indexes:
            break
        ordered = indexes[turn % len(indexes):] + indexes[:turn % len(indexes)]
        holder = next(
            (index for index in ordered
             if index not in plan.values()
             and any(_group_of(exercise) == group for exercise in days[index].exercises)),
            None,
        )
        if holder is not None:
            plan[group] = holder
    return plan


def _full_body_drop_index(
    day: ProgramDaySchema, week: dict[str, int], day_index: int, plan: dict[str, int]
) -> int | None:
    """The next exercise a full-body day gives up, keeping push, pull and lower."""
    exercises = day.exercises

    def week_last(index: int) -> bool:
        group = _group_of(exercises[index])
        if group in plan:
            return plan[group] == day_index  # its planned day keeps it; others may drop it
        return _week_last(exercises[index], week)

    def latest_least_important(indexes: list[int]) -> int | None:
        allowed = [index for index in indexes if not week_last(index)]
        if not allowed:
            return None
        return max(allowed, key=lambda index: (_drop_rank(exercises[index]), index))

    # 1. Extras: no region and no arm/core group (calves, adductors, shrugs, forearms, delts).
    extras = [
        index for index, exercise in enumerate(exercises)
        if _region_of(exercise) is None and _group_of(exercise) not in _ACCESSORY_GROUPS
    ]
    if (choice := latest_least_important(extras)) is not None:
        return choice
    # 2. More than one arm/core exercise: keep this day's turn in the rotation.
    accessories = [
        index for index, exercise in enumerate(exercises) if _group_of(exercise) in _ACCESSORY_GROUPS
    ]
    if len(accessories) > 1:
        if (choice := latest_least_important(accessories)) is not None:
            return choice
    # 3. The region with the most exercises gives one up; each region keeps one.
    by_region: dict[str, list[int]] = {}
    for index, exercise in enumerate(exercises):
        if (region := _region_of(exercise)) is not None:
            by_region.setdefault(region, []).append(index)
    for region in sorted(by_region, key=lambda name: len(by_region[name]), reverse=True):
        indexes = by_region[region]
        if len(indexes) < 2:
            break
        if (choice := latest_least_important(indexes)) is not None:
            return choice
    # 4. The last arm/core exercise, when the week has it elsewhere.
    return latest_least_important(accessories)


def _week_counts(days: list[ProgramDaySchema]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for day in days:
        for exercise in day.exercises:
            for group in _groups_of(exercise):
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
        if not _week_last(exercise, week)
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
    full_body: list[bool] | None = None,
) -> None:
    """Drops the least important exercises from each over-long day, in place."""
    limit = session_limit(session_minutes)
    if limit is None:
        return
    full_body = full_body or []
    plan = accessory_plan(days, full_body)
    for index, day in enumerate(days):
        dropped: list[str] = []
        is_full_body = index < len(full_body) and full_body[index]
        roomier = estimate_day_minutes(day) > limit and _make_room(day, limit)
        while len(day.exercises) > MIN_EXERCISES_PER_DAY and estimate_day_minutes(day) > limit:
            position = (
                _full_body_drop_index(day, _week_counts(days), index, plan)
                if is_full_body
                else _least_important_index(day, _week_counts(days))
            )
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
