"""Adds the finishing stretches to each day of a Hybrid Program when it is read (#1339).

They are worked out on every read, so a new injury or Movement restriction
hides a stretch without a new Program version.
"""

from __future__ import annotations

from typing import Any

from core.injuries import normalize_body_area
from core.muscle_volume import normalize_main_muscle
from core.stretches import STRETCH_SECONDS, Stretch, stretches_for_day
from core.training_style import HYBRID, hybrid_enabled, program_style


def add_stretches(payload: dict[str, Any], weeks: list[dict[str, Any]], db: Any, ledger: Any) -> None:
    """Marks a Hybrid Program and sets ``stretches`` on every day, in place; Gym is left alone."""
    if not hybrid_enabled() or program_style(payload) != HYBRID:
        return
    payload["training_style"] = HYBRID
    restrictions = (ledger.get_player_profile() or {}).get("movement_restrictions") or []
    injuries = {
        normalize_body_area(record["body_area"])
        for record in ledger.list_injury_records() if record["status"] != "resolved"
    }
    for week in weeks:
        for day in week["days"]:
            trained = [
                (_main_muscle(exercise, db), int(exercise.get("target_sets") or 1))
                for exercise in day.get("exercises", [])
            ]
            day["stretches"] = [
                _payload(stretch, db)
                for stretch in stretches_for_day(trained, restrictions, injuries)
            ]


def _payload(stretch: Stretch, db: Any) -> dict[str, Any]:
    entry = db.get_exercise_library_entry(stretch.exercise_id) or {}
    return {
        "muscle": stretch.muscle,
        "image_path": entry.get("image_path"),
        "seconds": STRETCH_SECONDS,
        "per_side": stretch.per_side,
    }


def _main_muscle(exercise: dict[str, Any], db: Any) -> str | None:
    entry = db.get_exercise_library_entry(str(exercise.get("exercise_id", ""))) or {}
    return normalize_main_muscle(entry.get("primary_muscle")) or normalize_main_muscle(
        entry.get("target_muscle")
    )
