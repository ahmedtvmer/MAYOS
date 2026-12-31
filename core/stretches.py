"""The one or two stretches that finish a Hybrid workout (#1339).

Which stretch fits which restriction or injury is MAYOS's own judgement
(Thomas, 2026-12-31). The app holds the names and steps, because the library's
own text does not always match the picture.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass

MAX_STRETCHES = 2
STRETCH_SECONDS = 30

_PRESSING = "Pressing / fly (shoulder horizontal adduction under load)"


@dataclass(frozen=True)
class Stretch:
    muscle: str
    #: Library row whose picture the app shows.
    exercise_id: str
    per_side: bool
    #: Movement restrictions that hide it.
    restrictions: frozenset[str]
    #: Areas whose open injury hides it.
    injury_areas: frozenset[str]


STRETCHES: dict[str, Stretch] = {
    stretch.muscle: stretch
    for stretch in (
        Stretch("quads", "0613", True, frozenset({"Knee flexion"}), frozenset({"knee", "hip"})),
        Stretch(
            "hamstrings", "1511", True, frozenset({"Deep hip flexion"}),
            frozenset({"hip", "knee", "lower_back"}),
        ),
        Stretch(
            "glutes", "1424", True,
            frozenset({"Deep hip flexion", "Knee flexion", "Spinal loading / flexion"}),
            frozenset({"hip", "knee", "lower_back"}),
        ),
        Stretch("calves", "1377", True, frozenset(), frozenset({"ankle", "knee"})),
        Stretch("chest", "1167", False, frozenset({_PRESSING}), frozenset({"shoulder"})),
        Stretch(
            "back", "1346", False,
            frozenset({"Knee flexion", "Deep hip flexion", "Overhead pressing", "Wrist loading"}),
            frozenset({"lower_back", "shoulder", "neck", "knee", "hip", "wrist"}),
        ),
        Stretch("shoulders", "0669", True, frozenset({_PRESSING}), frozenset({"shoulder"})),
        Stretch(
            "triceps", "0643", True, frozenset({"Overhead pressing"}),
            frozenset({"shoulder", "elbow"}),
        ),
    )
}

#: Main muscle groups that share a stretch; a group without one is skipped.
_STRETCH_FOR_GROUP = {"lats": "back", "traps": "back", "rear delts": "shoulders"}


def stretches_for_day(
    trained: Iterable[tuple[str | None, int]],
    restrictions: Collection[str],
    open_injury_areas: Collection[str | None],
) -> list[Stretch]:
    """The safe stretches for the day's most trained muscles.

    ``trained`` is (main muscle group, working sets) per exercise, in order. An
    open injury without a known area hides every stretch.
    """
    if None in open_injury_areas:
        return []
    sets: dict[str, int] = {}
    for group, working_sets in trained:
        key = _STRETCH_FOR_GROUP.get(group or "", group)
        if key in STRETCHES:
            sets[key] = sets.get(key, 0) + working_sets
    # sorted() is stable, so equal muscles keep the order they are trained in.
    ranked = [STRETCHES[key] for key in sorted(sets, key=lambda key: -sets[key])]
    return [
        stretch for stretch in ranked
        if not stretch.restrictions.intersection(restrictions)
        and not stretch.injury_areas.intersection(open_injury_areas)
    ][:MAX_STRETCHES]
