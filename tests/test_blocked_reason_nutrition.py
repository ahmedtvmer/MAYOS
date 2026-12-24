"""Issue #1182: structured blocked_reason on Nutrition blocked states."""

import sqlite3
from datetime import date
from pathlib import Path

import pytest

from database.database_manager import DatabaseManager
from database.ledger.nutrition import NutritionPlanVersion
from service import food_log, nutrition

TODAY = date(2026, 11, 15)
PROFILE = {
    "age": 30,
    "height_cm": 180.0,
    "weight_kg": 80.0,
    "gender": "male",
    "weekly_frequency": 3,
}
CLEAR_SCREENING = {
    "pregnant_or_breastfeeding": False,
    "medical_condition": False,
    "eating_disorder": False,
}


@pytest.fixture
def ledger(tmp_path: Path):
    catalog_path = tmp_path / "catalog.db"
    conn = sqlite3.connect(catalog_path)
    conn.execute(
        "CREATE TABLE exercises (id TEXT PRIMARY KEY, name TEXT, body_part TEXT, "
        "target_muscle TEXT, equipment TEXT, image_path TEXT, gif_path TEXT, instructions TEXT)"
    )
    conn.execute(
        "CREATE TABLE exercise_secondary_muscles (exercise_id TEXT, muscle TEXT)"
    )
    conn.commit()
    conn.close()
    db = DatabaseManager(
        catalog_path=catalog_path,
        ledgers_dir=tmp_path / "users",
        backups_dir=tmp_path / "backups",
        default_ledger_id="player-1182",
    )
    try:
        with db.open_ledger("player-1182") as user_ledger:
            user_ledger.upsert_player_profile(PROFILE)
            yield user_ledger
    finally:
        if db.ledger_conn is not None:
            db.ledger_conn.close()
        db.catalog_conn.close()


def _setup_ready_player_plan(ledger) -> dict:
    result = nutrition.setup(
        ledger,
        {
            "sex": "male",
            "daily_activity": "mostly_sitting",
            "screening": dict(CLEAR_SCREENING),
        },
        today=TODAY,
    )
    assert result["state"] == "ready"
    return result


def _save_coach_plan(ledger, *, protein_g: int = 150) -> None:
    """Append a real immutable Coach plan version."""
    with ledger.ledger_transaction():
        ledger.save_nutrition_plan(
            NutritionPlanVersion(
                goal="maintain",
                reason={"code": "coach"},
                intensity=None,
                daily_activity="mostly_sitting",
                targets={
                    "daily": {
                        "calories": 2140,
                        "protein_g": protein_g,
                        "carbs_g": 235,
                        "fat_g": 67,
                    }
                },
                author="Coach",
                provenance="coach",
                authority_assignment_id="assignment-1",
            )
        )


def test_ready_plan_has_no_blocked_reason(ledger):
    _setup_ready_player_plan(ledger)

    for language in ("en", "ar"):
        state = nutrition.read(ledger, language=language, today=TODAY)
        assert state["state"] == "ready"
        assert "blocked_reason" not in state
    assert nutrition.blocked_reason(ledger) is None
    day = food_log.read_day(ledger, TODAY, TODAY)
    assert "blocked_reason" not in day
    assert "nutrition_state" not in day


@pytest.mark.parametrize("language,idx", [("en", 0), ("ar", 1)])
def test_screening_blocked_reason_and_message(ledger, language, idx):
    setup_result = nutrition.setup(
        ledger,
        {
            "sex": "male",
            "daily_activity": "mostly_sitting",
            "screening": {**CLEAR_SCREENING, "medical_condition": True},
            "language": language,
        },
        today=TODAY,
    )
    assert setup_result["state"] == "blocked"
    assert setup_result["blocked_reason"] == "screening"
    assert setup_result["message"] == nutrition.MESSAGES["blocked"][idx]

    state = nutrition.read(ledger, language=language, today=TODAY)
    assert state["state"] == "blocked"
    assert state["blocked_reason"] == "screening"
    assert state["message"] == nutrition.MESSAGES["blocked"][idx]

    preview = nutrition.preview(ledger, "maintain", "moderate", TODAY)
    assert preview["state"] == "blocked"
    assert preview["blocked_reason"] == "screening"

    day = food_log.read_day(ledger, TODAY, TODAY)
    assert day["nutrition_state"] == "blocked"
    assert day["blocked_reason"] == "screening"


@pytest.mark.parametrize("language,idx", [("en", 0), ("ar", 1)])
def test_doctor_number_missing_blocked_reason_and_message(ledger, language, idx):
    ledger.upsert_health_condition(
        "kidney_failure",
        status="saved",
        offer_id=None,
        step=None,
        language=language,
        doctor_protein_g=None,
    )
    setup_result = nutrition.setup(
        ledger,
        {
            "sex": "male",
            "daily_activity": "mostly_sitting",
            "screening": dict(CLEAR_SCREENING),
            "language": language,
        },
        today=TODAY,
    )
    assert setup_result["state"] == "blocked"
    assert setup_result["blocked_reason"] == "doctor_number_missing"
    assert setup_result["message"] == nutrition.MESSAGES["blocked_doctor_protein"][idx]

    state = nutrition.read(ledger, language=language, today=TODAY)
    assert state["state"] == "blocked"
    assert state["blocked_reason"] == "doctor_number_missing"
    assert state["message"] == nutrition.MESSAGES["blocked_doctor_protein"][idx]

    preview = nutrition.preview(ledger, "maintain", "moderate", TODAY)
    assert preview["state"] == "blocked"
    assert preview["blocked_reason"] == "doctor_number_missing"

    # rebuild_preview keeps its own chat-specific blocked_reason value.
    assert nutrition.rebuild_preview(ledger)["blocked_reason"] == "doctor_protein"


@pytest.mark.parametrize("language,idx", [("en", 0), ("ar", 1)])
def test_plan_above_doctor_number_blocked_reason_and_message(ledger, language, idx):
    ready = _setup_ready_player_plan(ledger)
    assert ready["targets"]["protein_g"] > 60
    ledger.upsert_health_condition(
        "kidney_failure",
        status="saved",
        offer_id=None,
        step=None,
        language=language,
        doctor_protein_g=60,
    )

    state = nutrition.read(ledger, language=language, today=TODAY)
    assert state["state"] == "blocked"
    assert state["blocked_reason"] == "plan_above_doctor_number"
    assert state["message"] == nutrition.MESSAGES["blocked_player_protein"][idx]

    day = food_log.read_day(ledger, TODAY, TODAY)
    assert day["nutrition_state"] == "blocked"
    assert day["blocked_reason"] == "plan_above_doctor_number"


@pytest.mark.parametrize("language,idx", [("en", 0), ("ar", 1)])
def test_coach_plan_above_doctor_number_blocked_reason_and_message(ledger, language, idx):
    _setup_ready_player_plan(ledger)
    _save_coach_plan(ledger, protein_g=150)
    ledger.upsert_health_condition(
        "liver_failure",
        status="saved",
        offer_id=None,
        step=None,
        language=language,
        doctor_protein_g=60,
    )

    state = nutrition.read(ledger, language=language, today=TODAY)
    assert state["state"] == "blocked"
    assert state["blocked_reason"] == "coach_plan_above_doctor_number"
    assert state["message"] == nutrition.MESSAGES["blocked_coach_protein"][idx]

    day = food_log.read_day(ledger, TODAY, TODAY)
    assert day["nutrition_state"] == "blocked"
    assert day["blocked_reason"] == "coach_plan_above_doctor_number"


def test_precedence_when_multiple_block_reasons_apply(ledger):
    # 1. Start with a real Coach plan above the doctor's protein limit.
    _setup_ready_player_plan(ledger)
    _save_coach_plan(ledger, protein_g=150)
    ledger.upsert_health_condition(
        "kidney_failure",
        status="saved",
        offer_id=None,
        step=None,
        language="en",
        doctor_protein_g=60,
    )
    state = nutrition.read(ledger, language="en", today=TODAY)
    assert state["blocked_reason"] == "coach_plan_above_doctor_number"
    assert state["message"] == nutrition.MESSAGES["blocked_coach_protein"][0]

    # 2. Add a second failure condition with no doctor protein number:
    #    doctor_number_missing takes precedence over plan_above_doctor_number / coach.
    ledger.upsert_health_condition(
        "liver_failure",
        status="saved",
        offer_id=None,
        step=None,
        language="en",
        doctor_protein_g=None,
    )
    state = nutrition.read(ledger, language="en", today=TODAY)
    assert state["blocked_reason"] == "doctor_number_missing"
    assert state["message"] == nutrition.MESSAGES["blocked_doctor_protein"][0]

    # 3. Positive health screening takes precedence over everything else.
    nutrition.setup(
        ledger,
        {
            "sex": "male",
            "daily_activity": "mostly_sitting",
            "screening": {**CLEAR_SCREENING, "eating_disorder": True},
        },
        today=TODAY,
    )
    state = nutrition.read(ledger, language="en", today=TODAY)
    assert state["blocked_reason"] == "screening"
    assert state["message"] == nutrition.MESSAGES["blocked"][0]
