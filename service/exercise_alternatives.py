"""Exercise library alternatives for the Alternatives tab (#1093).

A program stores the suggestions its generator found. A swap, a Coach's program
or a short slot leaves that list empty, so this module finds alternatives when
the exercise is read. Nothing here is stored.
"""

from collections.abc import Iterable
from typing import Any

from core.movement_restrictions import is_movement_restricted
from utils.equipment_access import COMMERCIAL_GYM, map_equipment_access

#: A program exercise with fewer saved suggestions than this is topped up.
MIN_SAVED_ALTERNATIVES = 2
MAX_ALTERNATIVES = 3


class ExerciseAlternatives:
    """Alternatives that fit one Player, from a single Exercise library read."""

    def __init__(self, db: Any, ledger: Any):
        self._db = db
        self._ledger = ledger
        self._rows: list[dict[str, Any]] | None = None
        self._ranked: dict[str, list[dict[str, Any]]] = {}

    def top_up(
        self,
        exercise_id: str,
        saved: Iterable[dict[str, Any]] = (),
        exclude_ids: Iterable[str] = (),
    ) -> list[dict[str, Any]]:
        """Saved suggestions first, then library matches when fewer than two are saved."""
        alternatives = list(saved)
        if len(alternatives) >= MIN_SAVED_ALTERNATIVES:
            return alternatives
        excluded = {
            str(exercise_id),
            *(str(item) for item in exclude_ids),
            *(str(item.get("exercise_id")) for item in alternatives),
        }
        for row in self._ranked_for(str(exercise_id)):
            if len(alternatives) >= MAX_ALTERNATIVES:
                break
            if row["id"] not in excluded:
                alternatives.append({"exercise_id": row["id"], "exercise_name": row["name"]})
        return alternatives

    def _ranked_for(self, exercise_id: str) -> list[dict[str, Any]]:
        if exercise_id not in self._ranked:
            source = self._db.get_exercise_library_entry(exercise_id)
            self._ranked[exercise_id] = _ranked_matches(source, self._allowed_rows()) if source else []
        return self._ranked[exercise_id]

    def _allowed_rows(self) -> list[dict[str, Any]]:
        if self._rows is None:
            profile = self._ledger.get_player_profile() or {}
            restrictions = profile.get("movement_restrictions") or []
            skipped = {
                str(item.get("exercise_id")) for item in profile.get("skipped_exercises") or ()
            }
            rows = self._db.find_exercises_by_name(
                "",
                limit=None,
                equipment_access=map_equipment_access(
                    profile.get("equipment_access", COMMERCIAL_GYM)
                ),
                filter_browse=True,
            )
            self._rows = [
                row for row in rows
                if row["id"] not in skipped
                and not (
                    restrictions
                    and is_movement_restricted(row, row.get("slot_key", ""), restrictions)
                )
            ]
        return self._rows


def _ranked_matches(
    source: dict[str, Any], rows: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Matching rows in the swap picker's order, same equipment first within a group."""
    matches = [(rank, row) for row in rows if (rank := _match_rank(source, row)) is not None]
    matches.sort(key=lambda item: (item[0], item[1]["equipment"] != source["equipment"]))
    return [row for _, row in matches]


def _match_rank(source: dict[str, Any], row: dict[str, Any]) -> int | None:
    action, muscle = source.get("primary_action"), source.get("primary_muscle")
    same_action = bool(action) and row["primary_action"] == action
    same_muscle = bool(muscle) and row["primary_muscle"] == muscle
    if same_action and same_muscle:
        return 0
    if same_action:
        return 1
    if same_muscle:
        return 2
    # An exercise that was never curated only has the source data's muscle.
    target = source.get("target_muscle")
    if not action and not muscle and target and row["target_muscle"] == target:
        return 3
    return None
