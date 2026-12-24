"""#1161: Nutrition setup with kidney/liver failure opens the doctor's protein
number step, accepts bare numbers and prefilled sentences, and leaves non-failure
or already-satisfied setups without an open question.
"""

from __future__ import annotations

import sqlite3
from datetime import date

import pytest

from database.database_manager import DatabaseManager
from service import health_conditions as hc, nutrition

TODAY = date(2026, 12, 24)
PROFILE = {
    "age": 30,
    "height_cm": 180.0,
    "weight_kg": 80.0,
    "gender": "male",
    "weekly_frequency": 3,
}
CLEAN_SCREENING = {
    "pregnant_or_breastfeeding": False,
    "medical_condition": False,
    "eating_disorder": False,
}
SETUP_BODY = {
    "sex": "male",
    "daily_activity": "mostly_sitting",
    "screening": dict(CLEAN_SCREENING),
}
PREFILLS = {
    "en": "My doctor's daily protein number is ",
    "ar": "رقم البروتين اليومي من دكتوري هو ",
}


@pytest.fixture
def ledger(tmp_path):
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
        default_ledger_id="player-1161",
    )
    try:
        with db.open_ledger("player-1161") as user_ledger:
            yield user_ledger
    finally:
        if db.ledger_conn is not None:
            db.ledger_conn.close()
        db.catalog_conn.close()


def _setup_with_conditions(
    ledger,
    conditions: list[str],
    *,
    language: str = "en",
    medical_condition: bool = False,
):
    ledger.upsert_player_profile(PROFILE)
    body = {
        **SETUP_BODY,
        "language": language,
        "screening": {
            **CLEAN_SCREENING,
            "medical_condition": medical_condition,
            "conditions": list(conditions),
        },
    }
    return nutrition.setup(ledger, body, today=TODAY)


@pytest.mark.parametrize("condition", ["kidney_failure", "liver_failure"])
@pytest.mark.parametrize("language", ["en", "ar"])
def test_setup_failure_opens_step_and_bare_number_unblocks_nutrition(
    ledger, condition, language
):
    result = _setup_with_conditions(ledger, [condition], language=language)
    assert result["state"] == "blocked"
    assert result["blocked_reason"] == "doctor_number_missing"

    row = ledger.get_health_condition(condition)
    assert row is not None
    assert row["status"] == "saved"
    assert row["step"] == "failure_limit"

    reply = hc.handle_turn(
        None, ledger, "60", language=language, player_account_id="acct-1"
    )
    assert reply is not None
    assert reply.get("doctor_protein_saved") is True
    assert reply.get("nutrition_changed") is True

    updated = ledger.get_health_condition(condition)
    assert updated["doctor_protein_g"] == 60
    assert updated["step"] is None

    assert nutrition.reapply_health_rules(ledger, TODAY) is True
    state = nutrition.read(ledger, language=language, today=TODAY)
    assert state["state"] == "ready"
    assert state["targets"]["protein_g"] <= 60

    active = ledger.get_active_nutrition_plan()
    assert active is not None
    protein_values = nutrition._plan_protein_values(active["targets_json"])
    assert protein_values
    assert all(protein <= 60 for protein in protein_values)


@pytest.mark.parametrize("language", ["en", "ar"])
@pytest.mark.parametrize("suffix", ["60", "60 g", "٦٠ جرام"])
@pytest.mark.parametrize("open_question", [True, False])
def test_prefilled_sentence_with_number_saves_with_and_without_open_question(
    ledger, language, suffix, open_question
):
    result = _setup_with_conditions(ledger, ["kidney_failure"], language=language)
    assert result["blocked_reason"] == "doctor_number_missing"
    if not open_question:
        ledger.upsert_health_condition("kidney_failure", step=None, offer_id=None)

    query = f"{PREFILLS[language]}{suffix}"
    reply = hc.handle_turn(
        None, ledger, query, language=language, player_account_id="acct-1"
    )
    assert reply is not None
    assert reply.get("doctor_protein_saved") is True
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] == 60


@pytest.mark.parametrize("language", ["en", "ar"])
@pytest.mark.parametrize("open_question", [True, False])
def test_bare_prefilled_sentence_saves_nothing(ledger, language, open_question):
    result = _setup_with_conditions(ledger, ["kidney_failure"], language=language)
    assert result["blocked_reason"] == "doctor_number_missing"
    if not open_question:
        ledger.upsert_health_condition("kidney_failure", step=None, offer_id=None)

    reply = hc.handle_turn(
        None,
        ledger,
        PREFILLS[language],
        language=language,
        player_account_id="acct-1",
    )
    assert reply is None
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] is None


@pytest.mark.parametrize(
    ("existing_key", "setup_key"),
    [
        ("kidney_failure", "kidney_failure"),
        ("liver_failure", "liver_failure"),
        ("kidney", "kidney_failure"),
        ("liver", "liver_failure"),
    ],
)
def test_setup_with_number_already_saved_opens_no_question(
    ledger, existing_key, setup_key
):
    ledger.upsert_health_condition(
        existing_key, status="saved", step=None, offer_id=None, doctor_protein_g=60
    )
    result = _setup_with_conditions(ledger, [setup_key], language="en")
    assert result["state"] == "ready"
    row = ledger.get_health_condition(setup_key)
    assert row is not None
    assert row["doctor_protein_g"] == 60
    assert row["step"] is None


@pytest.mark.parametrize("condition", ["kidney", "liver"])
def test_setup_with_milder_condition_opens_no_question(ledger, condition):
    result = _setup_with_conditions(ledger, [condition], language="en")
    assert result["state"] == "ready"
    row = ledger.get_health_condition(condition)
    assert row is not None
    assert row["step"] is None


def test_setup_blocked_by_screening_opens_no_question(ledger):
    result = _setup_with_conditions(
        ledger, ["kidney_failure"], language="en", medical_condition=True
    )
    assert result["state"] == "blocked"
    assert result["blocked_reason"] == "screening"
    assert ledger.get_health_condition("kidney_failure")["step"] is None
