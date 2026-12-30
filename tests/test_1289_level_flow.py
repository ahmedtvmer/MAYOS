"""The level exam over the API: sign-up, Profile, the easier start and the Coach (#1289)."""

from datetime import UTC, datetime, timedelta

import pytest

from agent.player_card import build_player_card
from agent.program_generator import PROGRAM_DESIGN_VERSION
from database.migration_manager import (
    CURRENT_LEDGER_SCHEMA_VERSION,
    MIGRATION_REGISTRY,
    apply_lazy_migrations,
    get_ledger_schema_version,
    set_ledger_schema_version,
)
from service.level import finish_easier_start
from tests.test_migration_manager import temp_db_env  # noqa: F401
from tests.test_program_authority import (  # noqa: F401
    _assigned_player,
    _authed,
    _commit_program_week_day,
    _program,
    _register,
    api,
)

EXAM = {"X-MAYOS-Features": "level-exam"}
SIGN_UP = {
    "gender": "male", "birthday": "1996-05-14", "height_cm": 178.0, "weight_kg": 80.0,
    "current_goal": "build_muscle", "equipment_access": "commercial gym", "weekly_frequency": 4,
    "session_minutes": "60", "injury_areas": ["none"], "stress_level": "moderate", "sleep_hours": "6_to_7",
}
STRONG = {"unit": "kg", "lifts": {"bench_press": {"weight": 90, "reps": 3}, "squat": {"weight": 120, "reps": 3}}}
FULL = {"level_training_time": "3_plus_years", "level_training_now": "yes", "level_progress": "most_months"}
BREAK = {"level_training_time": "3_plus_years", "level_training_now": "stopped_over_3_months"}


@pytest.fixture
def player(api):  # noqa: F811
    client, db, _ = api
    headers = _authed(_register(client, "levels")["access_token"])
    db.switch_user("levels")
    return client, db, headers


def _account_id(db, username="levels"):
    return db.get_active_account_by_username(username)["account_id"]


def _ready_profile(db, **values):
    db.ledger.upsert_player_profile({
        "gender": "male", "weight_kg": 80.0, "age": 30, "equipment_access": "Commercial gym",
        "training_age_years": 3.0, "training_experience": "2_to_5", **values,
    })


def _save_program(db, *, created_at=None, **kwargs):
    program = {**_program("Current design").model_dump(), "design_version": PROGRAM_DESIGN_VERSION}
    if created_at:
        program["created_at"] = created_at.isoformat()
    db.ledger.save_training_program(program, **kwargs)


def _start(client, headers):
    response = client.post("/onboarding/intake/disclosure", headers=headers)
    assert response.status_code == 200, response.text


def _answer(client, headers, field, value, **extra):
    return client.put(f"/onboarding/intake/answers/{field}", headers=headers, json={"value": value, **extra})


def _fill(client, headers, values):
    for field, value in values.items():
        response = _answer(client, headers, field, value)
        assert response.status_code == 200, (field, response.text)
    return response.json()


def _names(view):
    return [field["name"] for field in view["fields"]]


def _check(client, headers, answers):
    response = client.post("/profile/level/check", headers=headers, json=answers)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def fake_program(monkeypatch):
    def fake(**kwargs):
        program = _program("Player Plan")
        kwargs["ledger"].save_training_program(program.model_dump())
        return program, "markdown"

    monkeypatch.setattr("service.programs.generate_program_pipeline", fake)
    monkeypatch.setattr("agent.program_generator.generate_program_pipeline", fake)


# Who gets the exam


@pytest.mark.parametrize("setting, header", [("1", {}), ("0", EXAM), ("off", EXAM)])
def test_the_years_question_stays_without_the_header_or_with_the_setting_off(player, monkeypatch, setting, header):
    client, _, headers = player
    monkeypatch.setenv("LEVEL_EXAM_ENABLED", setting)
    view = client.get("/onboarding/intake", headers={**headers, **header}).json()
    assert "training_experience" in _names(view)
    assert not [name for name in _names(view) if name.startswith("level_")]
    assert view["level_result"] is None


def test_the_exam_replaces_the_years_question_and_asks_equipment_first(player):
    client, _, headers = player
    names = _names(client.get("/onboarding/intake", headers={**headers, **EXAM}).json())
    assert "training_experience" not in names
    start = names.index("equipment_access")
    assert names[start:start + 5] == [
        "equipment_access", "level_training_time", "level_training_now", "level_progress", "level_lifts",
    ]
    assert names.count("equipment_access") == 1


def test_level_questions_are_refused_without_the_header(player):
    client, _, headers = player
    _start(client, headers)
    assert _answer(client, headers, "level_training_time", "under_2_years").status_code == 400


# Sign-up


def test_changing_an_answer_removes_the_answers_that_no_longer_count(player):
    client, db, headers = player
    headers = {**headers, **EXAM}
    _start(client, headers)
    view = _fill(client, headers, {**SIGN_UP, **FULL, "level_lifts": STRONG})
    assert view["level_result"]["level"] == "advanced"

    view = _fill(client, headers, {"level_training_time": "under_2_years"})

    assert [name for name in _names(view) if name.startswith("level_")] == ["level_training_time"]
    assert view["level_result"]["reason"] == "under_2_years"
    assert view["progress"]["next_unanswered"] is None
    saved = db.ledger.load_intake_answers()
    assert not {"level_training_now", "level_progress", "level_lifts"} & saved.keys()
    assert _answer(client, headers, "level_lifts", STRONG).status_code == 400


def test_switching_to_bodyweight_only_removes_the_lifts(player):
    client, db, headers = player
    headers = {**headers, **EXAM}
    _start(client, headers)
    _fill(client, headers, {**SIGN_UP, **FULL, "level_lifts": STRONG})

    view = _fill(client, headers, {"equipment_access": "Bodyweight only"})

    assert "level_lifts" not in _names(view)
    assert "level_lifts" not in db.ledger.load_intake_answers()
    assert view["level_result"]["level"] == "intermediate"


def test_an_unlikely_lift_is_saved_only_after_the_player_confirms_it(player):
    client, db, headers = player
    headers = {**headers, **EXAM}
    _start(client, headers)
    _fill(client, headers, {**SIGN_UP, **FULL})
    lifts = {"unit": "kg", "lifts": {"bench_press": {"weight": 225, "reps": 5}}}

    asked = _answer(client, headers, "level_lifts", lifts)

    assert asked.status_code == 409
    assert (asked.json()["error"], asked.json()["lifts"]) == ("level_lifts_unlikely", ["bench_press"])
    assert "level_lifts" not in db.ledger.load_intake_answers()
    assert _answer(client, headers, "level_lifts", lifts, confirmed_lifts=["bench_press"]).status_code == 200


def test_confirming_saves_the_level_and_keeps_the_years_columns_in_step(player, fake_program):
    client, db, headers = player
    headers = {**headers, **EXAM}
    _start(client, headers)
    _fill(client, headers, {**SIGN_UP, **FULL, "level_lifts": STRONG})

    confirmed = client.post("/onboarding/intake/confirm", headers=headers)

    assert confirmed.status_code == 200, confirmed.text
    profile = db.ledger.get_player_profile()
    assert (profile["experience_level"], profile["level_return_started_at"]) == ("advanced", None)
    assert (profile["training_experience"], profile["training_age_years"]) == ("2_to_5", 3.0)


def test_confirming_needs_the_level_questions_but_not_the_lifts(player, fake_program):
    client, db, headers = player
    headers = {**headers, **EXAM}
    _start(client, headers)
    _fill(client, headers, {**SIGN_UP, "level_training_time": "3_plus_years", "level_training_now": "yes"})
    missing = client.post("/onboarding/intake/confirm", headers=headers)
    assert missing.status_code == 400 and "level_progress" in missing.json()["detail"]

    _fill(client, headers, {"level_progress": "rarely"})
    assert client.post("/onboarding/intake/confirm", headers=headers).status_code == 200
    assert db.ledger.get_player_profile()["experience_level"] == "intermediate"


def test_sign_up_after_a_long_break_starts_the_easier_start(player, fake_program):
    client, db, headers = player
    headers = {**headers, **EXAM}
    _start(client, headers)
    _fill(client, headers, {**SIGN_UP, **BREAK})
    assert client.post("/onboarding/intake/confirm", headers=headers).status_code == 200
    profile = db.ledger.get_player_profile()
    assert profile["experience_level"] == "intermediate"
    assert profile["level_return_started_at"]


# Profile


def test_the_check_asks_one_question_at_a_time_and_saves_only_at_the_end(player):
    client, db, headers = player
    _ready_profile(db)
    _save_program(db)
    version = db.ledger.get_active_program().version

    assert _check(client, headers, {})["next_question"] == "level_training_time"
    step = _check(client, headers, FULL)
    assert (step["status"], step["next_question"]) == ("question", "level_lifts")
    assert db.ledger.get_player_profile()["experience_level"] is None

    saved = _check(client, headers, {**FULL, "level_lifts": STRONG})

    assert saved["status"] == "saved"
    assert saved["result"]["level"] == "advanced"
    assert saved["result"]["reason_lifts"] == ["bench_press", "squat"]
    assert saved["regeneration_offer_created"] is True
    assert db.ledger.program_design_offer_reason() == "training_experience_changed"
    assert db.ledger.get_active_program().version == version


def test_the_check_asks_about_unlikely_lifts(player):
    client, db, headers = player
    _ready_profile(db)
    answers = {**FULL, "level_lifts": {"unit": "kg", "lifts": {"squat": {"weight": 300, "reps": 5}}}}
    asked = _check(client, headers, answers)
    assert (asked["status"], asked["confirm_lifts"]) == ("confirm_lifts", ["squat"])
    assert _check(client, headers, {**answers, "confirmed_lifts": ["squat"]})["status"] == "saved"


def test_a_new_check_replaces_the_old_answers(player):
    client, db, headers = player
    _ready_profile(db)
    _check(client, headers, {**FULL, "level_lifts": STRONG})

    result = _check(client, headers, {"level_training_time": "under_2_years"})["result"]

    assert result["level"] == "beginner"
    level = client.get("/profile/level", headers=headers).json()
    assert level["answers"] == {"level_training_time": "under_2_years"}
    assert (level["source"], level["easier_levels"]) == ("check", [])


@pytest.mark.parametrize("answers, reason", [
    ({**FULL, "level_lifts": None}, "kept_lifts_skipped"), (BREAK, "kept_after_break"),
])
def test_skipping_lifts_or_a_break_keeps_an_advanced_level(player, answers, reason):
    client, db, headers = player
    _ready_profile(db, training_age_years=6.0, training_experience="5_plus")
    result = _check(client, headers, answers)["result"]
    assert (result["level"], result["reason"]) == ("advanced", reason)


def test_a_second_check_does_not_restart_the_four_weeks(player):
    client, db, headers = player
    started = "2026-12-01T08:00:00+00:00"
    _ready_profile(db, experience_level="intermediate", level_return_started_at=started)
    _check(client, headers, BREAK)
    assert db.ledger.get_player_profile()["level_return_started_at"] == started


def test_the_player_can_pick_only_an_easier_level(player):
    client, db, headers = player
    _ready_profile(db)

    refused = client.put("/profile/level", headers=headers, json={"level": "advanced"})
    lowered = client.put("/profile/level", headers=headers, json={"level": "beginner"})

    assert refused.status_code == 409
    assert lowered.status_code == 200, lowered.text
    assert (lowered.json()["level"], lowered.json()["source"]) == ("beginner", "chosen")


def test_changes_are_refused_while_the_setting_is_off(player, monkeypatch):
    client, db, headers = player
    _ready_profile(db)
    monkeypatch.setenv("LEVEL_EXAM_ENABLED", "0")
    assert client.post("/profile/level/check", headers=headers, json=FULL).status_code == 404
    assert client.put("/profile/level", headers=headers, json={"level": "beginner"}).status_code == 404
    assert client.get("/profile/level", headers=headers).json()["check_enabled"] is False


@pytest.mark.parametrize("setting, choice, level", [
    ("1", "2_to_5", "advanced"),    # The same choice again changes nothing.
    ("1", "5_plus", "advanced"),
    ("1", "under_2", "beginner"),
    ("0", "5_plus", None),          # Switched off: the years decide again.
])
def test_a_years_edit_from_an_older_app(player, monkeypatch, setting, choice, level):
    client, db, headers = player
    _ready_profile(db, experience_level="advanced")
    monkeypatch.setenv("LEVEL_EXAM_ENABLED", setting)
    response = client.put("/profile", headers=headers, json={"training_experience": choice})
    assert response.status_code == 200, response.text
    assert db.ledger.get_player_profile()["experience_level"] == level


def test_years_never_raise_a_level_from_the_check(player):
    client, db, headers = player
    _ready_profile(db, experience_level="intermediate")
    client.put("/profile", headers=headers, json={"training_experience": "5_plus"})
    assert db.ledger.get_player_profile()["experience_level"] == "intermediate"


# The easier start


NOW = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)


def _returning(db, *, days, **program):
    started = NOW - timedelta(days=days)
    _ready_profile(db, experience_level="intermediate", level_return_started_at=started.isoformat())
    _save_program(db, created_at=started + timedelta(minutes=1), **program)


def test_the_easier_start_ends_after_four_weeks_with_one_offer(player):
    _, db, _ = player
    _returning(db, days=28)
    version = db.ledger.get_active_program().version

    assert finish_easier_start(db, db.ledger, _account_id(db), NOW - timedelta(hours=1)) is False
    assert db.ledger.get_player_profile()["level_return_started_at"]
    assert finish_easier_start(db, db.ledger, _account_id(db), NOW) is True
    assert finish_easier_start(db, db.ledger, _account_id(db), NOW) is False

    profile = db.ledger.get_player_profile()
    assert (profile["experience_level"], profile["level_return_started_at"]) == ("intermediate", None)
    assert db.ledger.program_design_offer_reason() == "easier_start_finished"
    assert db.ledger.get_active_program().version == version


def test_a_saved_workout_ends_the_easier_start(player):
    client, db, headers = player
    started = datetime.now(UTC) - timedelta(days=29)
    _ready_profile(db, experience_level="intermediate", level_return_started_at=started.isoformat())
    _save_program(db, created_at=started + timedelta(minutes=1))

    saved = _commit_program_week_day(client, headers, db.ledger.get_active_program().version, 1, 1)

    assert saved.status_code == 201, saved.text
    assert db.ledger.get_player_profile()["level_return_started_at"] is None
    active = client.get("/programs/active", headers=headers).json()
    assert active["offer_design_regeneration"] is True
    assert active["regeneration_offer_reason"] == "easier_start_finished"


@pytest.mark.parametrize("program_from", ["coach", "template", "before_the_break_check"])
def test_the_easier_start_ends_without_an_offer(player, program_from):
    _, db, _ = player
    _returning(db, days=30, **({"published_by_coach_account_id": "coach-1"} if program_from == "coach" else {}))
    if program_from == "template":
        db.ledger.conn.execute("UPDATE training_programs SET source_template_id = 'template-1'")
        db.ledger.conn.commit()
    if program_from == "before_the_break_check":
        db.ledger.conn.execute("UPDATE training_programs SET created_at = '2026-10-01T00:00:00+00:00'")
        db.ledger.conn.commit()

    assert finish_easier_start(db, db.ledger, _account_id(db), NOW) is False
    assert db.ledger.get_player_profile()["level_return_started_at"] is None
    assert db.ledger.program_design_offer_reason() is None


# Who can see it


def test_only_the_assigned_coach_sees_the_level_and_its_answers(api):  # noqa: F811
    client, db, _ = api
    coach, player_headers, assignment_id, _, _ = _assigned_player(api)
    db.switch_user("p1")
    _ready_profile(db)
    _check(client, player_headers, {**FULL, "level_lifts": STRONG})
    path = f"/coach/assignments/{assignment_id}/level"

    seen = client.get(path, headers=coach)

    assert seen.status_code == 200, seen.text
    assert seen.json()["level"] == "advanced"
    assert seen.json()["answers"]["level_lifts"]["lifts"]["squat"] == {"weight": 120.0, "reps": 3}
    assert client.get(path, headers=player_headers).status_code == 403
    assert client.post(f"/coach/assignments/{assignment_id}/revoke", headers=coach).status_code == 200
    assert client.get(path, headers=coach).status_code == 403


def test_the_assistant_gets_the_level_but_not_the_lifts(player):
    client, db, headers = player
    _ready_profile(db)
    _check(client, headers, {**FULL, "level_lifts": {
        "unit": "kg", "lifts": {"bench_press": {"weight": 93.25, "reps": 3}, "squat": {"weight": 121.25, "reps": 3}},
    }})
    card = str(build_player_card(db.ledger))
    assert "training level advanced" in card
    assert "93.25" not in card and "121.25" not in card


def test_the_profile_response_is_unchanged(player):
    client, db, headers = player
    _ready_profile(db, experience_level="advanced")
    assert not {"experience_level", "level_return_started_at"} & client.get("/profile", headers=headers).json().keys()


# Migration


def test_v88_adds_empty_level_columns_and_keeps_the_profile(temp_db_env):  # noqa: F811
    db, ledgers_dir, backups_dir = temp_db_env
    conn = db.conn
    db.ledger.upsert_player_profile({"training_age_years": 6.0, "training_experience": "5_plus"})
    for column in ("experience_level", "level_return_started_at"):
        conn.execute(f"ALTER TABLE user_profile DROP COLUMN {column}")
    set_ledger_schema_version(conn, 87)
    conn.commit()

    apply_lazy_migrations(conn, "level-v88", ledgers_dir, backups_dir)
    MIGRATION_REGISTRY[87](conn)

    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION
    row = conn.execute(
        "SELECT training_age_years, experience_level, level_return_started_at FROM user_profile"
    ).fetchone()
    assert tuple(row) == (6.0, None, None)
