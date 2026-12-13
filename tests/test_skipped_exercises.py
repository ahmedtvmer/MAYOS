"""Exercises to skip (#1039): the Player's list never reaches a generated Program."""

from __future__ import annotations

import pytest

from agent.program_generator import ProgramGenerationRequest, generate_program_draft_pipeline
from service.intake import IntakeValidationError, validate_answer, validate_skipped_exercises

PROFILE = {
    "gender": "male", "age": 28, "weight_kg": 80.0, "height_cm": 178.0,
    "rep_preference": "balanced", "current_goal": "build_muscle", "weekly_frequency": 4,
    "training_age_years": 3.0, "equipment_access": "Commercial gym",
    "injuries_or_limitations": "None", "stress_and_sleep": "normal",
}


def _generate(ledger, profile):
    return generate_program_draft_pipeline(
        ProgramGenerationRequest(frequency_override=4), ledger=ledger, profile=profile,
    )[0]


def _ids(program) -> set[str]:
    return {exercise.exercise_id for day in program.days for exercise in day.exercises}


def test_a_skipped_exercise_never_appears_and_the_rationale_says_why(fresh_store):
    baseline = _generate(fresh_store.ledger, PROFILE)
    first = baseline.days[0].exercises[0]
    skipped = {"exercise_id": first.exercise_id, "exercise_name": first.exercise_name}

    program = _generate(fresh_store.ledger, {**PROFILE, "skipped_exercises": [skipped]})

    assert first.exercise_id not in _ids(program)
    # The slot is still filled by another allowed exercise.
    assert len(program.days[0].exercises) == len(baseline.days[0].exercises)
    notes = [
        entry["rationale"].get("skipped_by_player")
        for day in program.program_rationale["days"]
        for entry in day["exercises"]
        if "rationale" in entry
    ]
    assert {"exercise_id": first.exercise_id, "exercise": first.exercise_name} in notes
    for day in program.days:
        for exercise in day.exercises:
            assert first.exercise_id not in {
                item.exercise_id for item in exercise.suggested_substitutes
            }


def test_an_empty_list_changes_nothing(fresh_store):
    assert _ids(_generate(fresh_store.ledger, PROFILE)) == _ids(
        _generate(fresh_store.ledger, {**PROFILE, "skipped_exercises": []})
    )


def test_skip_list_validation():
    item = {"exercise_id": "1160", "exercise_name": " Burpee  "}
    assert validate_skipped_exercises([item, item]) == [
        {"exercise_id": "1160", "exercise_name": "Burpee"}
    ]
    assert validate_answer("skipped_exercises", []) == []
    for bad in ("burpee", [{"exercise_id": ""}], [{"exercise_name": "x"}],
                [{"exercise_id": str(i), "exercise_name": "x"} for i in range(21)]):
        with pytest.raises(IntakeValidationError):
            validate_skipped_exercises(bad)


def test_editing_the_list_in_profile_rebuilds_the_program():
    from service.profile_fields import PROFILE_REBUILD_FIELDS

    assert "skipped_exercises" in PROFILE_REBUILD_FIELDS
