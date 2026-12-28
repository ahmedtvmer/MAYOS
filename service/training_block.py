"""The training block a Volume review looks at, across Program versions (#1287).

Every saved edit makes a Program version. A block runs through the versions that
continue the same Program, so an edit delays only the muscles it touches.
"""

import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from agent.program_weeks import flatten_program_days, normalize_program_weeks


@dataclass(frozen=True)
class MuscleWindow:
    """The part of a block with one unchanged prescription for a muscle."""

    started: date
    versions: frozenset[int]


@dataclass(frozen=True)
class TrainingBlock:
    started: date
    versions: tuple[int, ...]
    #: Only the muscles an edit touched during the block.
    changed: dict[str, MuscleWindow] = field(default_factory=dict)

    def window(self, muscle: str) -> MuscleWindow:
        return self.changed.get(muscle) or MuscleWindow(self.started, frozenset(self.versions))


def current_block(ledger: Any, program: Any, as_of: date) -> TrainingBlock:
    """The block the active Program version belongs to."""
    chain = _block_chain(ledger.training_block_versions(int(program.version)))
    active_started = _day(program.created_at) or as_of
    if len(chain) < 2:
        return TrainingBlock(active_started, (int(program.version),))
    versions = tuple(int(row["version"]) for row in chain)
    # A version nobody trained on changed nothing: a swap undone before the next
    # workout doesn't count as an edit.
    compared = [row for row in chain[:-1] if row["trained"]] + [chain[-1]]
    return TrainingBlock(
        _day(chain[0]["created_at"]) or active_started,
        versions,
        _changed_muscles(ledger, compared, versions),
    )


def continues_program(previous: Any, draft: dict[str, Any], source_template_id: Any) -> bool:
    """Whether a published Coach draft edits the active Program or replaces it.

    It is an edit when the template and the training days stay the same and at
    least half of the exercises are kept.
    """
    if previous is None or previous.source_template_id != source_template_id:
        return False
    if int(previous.weekly_frequency) != int(draft.get("weekly_frequency") or 0):
        return False
    before = _exercise_ids(previous)
    return bool(before) and 2 * len(before & _exercise_ids(draft)) >= len(before)


def _exercise_ids(program: Any) -> set[str]:
    return {
        str(exercise["exercise_id"])
        for day in flatten_program_days(normalize_program_weeks(program))
        for exercise in day["exercises"]
    }


def _day(value: Any) -> date | None:
    return date.fromisoformat(str(value)[:10]) if value else None


def _block_chain(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The block's versions, oldest first, from version rows given newest first."""
    chain = rows[:1]
    for previous in rows[1:]:
        current = chain[-1]
        if (
            not current["continues_block"]
            or previous["weekly_frequency"] != current["weekly_frequency"]
            or previous["day_count"] != current["day_count"]
        ):
            break
        chain.append(previous)
    return chain[::-1]


def _changed_muscles(
    ledger: Any, compared: list[dict[str, Any]], versions: tuple[int, ...]
) -> dict[str, MuscleWindow]:
    prescriptions = _prescriptions_by_muscle(ledger, [int(row["version"]) for row in compared])
    changed = {}
    for before, after in zip(compared, compared[1:]):
        old, new = prescriptions[int(before["version"])], prescriptions[int(after["version"])]
        for muscle in old.keys() | new.keys():
            if old.get(muscle) != new.get(muscle):
                changed[muscle] = MuscleWindow(
                    _day(after["created_at"]),
                    frozenset(value for value in versions if value >= int(after["version"])),
                )
    return changed


def _prescriptions_by_muscle(ledger: Any, versions: list[int]) -> dict[int, dict[str, list]]:
    """What each version prescribes for each muscle an exercise mainly trains.

    Exercise order, the day, rest and notes are left out: changing them keeps
    the same work for the muscle.
    """
    rows = ledger.program_version_prescriptions(versions)
    credits = ledger.volume_review_exercise_credits([str(row["exercise_id"]) for row in rows])
    by_version: dict[int, dict[str, list]] = {version: defaultdict(list) for version in versions}
    for row in rows:
        exercise_id = str(row["exercise_id"])
        prescription = (int(row["week_order"]), exercise_id, _set_plan(row))
        for muscle, attribution in credits.get(exercise_id, {}).items():
            if attribution["is_primary"]:
                by_version[int(row["version"])][muscle].append(prescription)
    return {
        version: {muscle: sorted(items) for muscle, items in muscles.items()}
        for version, muscles in by_version.items()
    }


def _set_plan(row: dict[str, Any]) -> tuple[tuple[int, int, int], ...]:
    groups = json.loads(row["set_groups_json"] or "[]")
    if groups:
        return tuple((int(g["sets"]), int(g["reps_min"]), int(g["reps_max"])) for g in groups)
    return ((int(row["target_sets"]), int(row["target_reps_min"]), int(row["target_reps_max"])),)
