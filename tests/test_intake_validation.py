"""Deterministic form-intake outcomes for the retired onboarding cases.

The retired cases answer legacy profile fields; a free-text goal is read as the
goal choice it names, or kept as text when it names none (#1037).
"""

import json
from pathlib import Path

import pytest

from service.intake import IntakeValidationError, normalize_goal_answer, validate_answer

FORM_CASES_PATH = Path(__file__).parent / "fixtures" / "form_intake_cases.json"
FORM_CASES = json.loads(FORM_CASES_PATH.read_text(encoding="utf-8"))
FORM_ANSWERS = {
    "gender": "female",
    "birthday": "1996-05-14",
    "height_cm": 168.0,
    "weight_kg": 64.5,
    "current_goal": "build_muscle",
    "training_experience": "2_to_5",
    "weekly_frequency": 4,
    "session_minutes": "60",
    "equipment_access": "commercial gym",
    "injury_areas": ["none"],
    "stress_level": "moderate",
    "sleep_hours": "6_to_7",
}


def _validate(name, value):
    if name == "current_goal":
        return normalize_goal_answer(value)
    return validate_answer(name, value)


@pytest.mark.parametrize("case", FORM_CASES, ids=lambda case: case["id"])
def test_converted_onboarding_cases_use_deterministic_form_validation(case):
    normalized = {name: _validate(name, value) for name, value in case.get("answers", {}).items()}

    assert normalized == case.get("normalized", {}), case["id"]
    for name, value in case.get("invalid_answers", {}).items():
        with pytest.raises(IntakeValidationError, match=case["errors"][name]):
            _validate(name, value)
    assert all(name not in normalized for name in case.get("optional_fields_absent", []))


def test_named_form_intake_accepts_a_complete_valid_answer_set():
    normalized = {name: validate_answer(name, answer) for name, answer in FORM_ANSWERS.items()}
    expected = {**FORM_ANSWERS, "equipment_access": "Commercial gym"}

    assert normalized == expected


@pytest.mark.parametrize(
    ("frequency", "valid"),
    [(0, False), (1, True), (5, True), (6, False)],
)
def test_form_weekly_frequency_accepts_only_one_through_five_days(frequency, valid):
    if valid:
        assert validate_answer("weekly_frequency", frequency) == frequency
    else:
        with pytest.raises(IntakeValidationError, match="weekly_frequency"):
            validate_answer("weekly_frequency", frequency)
