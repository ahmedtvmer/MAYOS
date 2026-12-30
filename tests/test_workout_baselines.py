"""``GET /workouts/baselines``: shape, aggregates shared with commit, caller isolation (#122, ADR 042)."""

import sqlite3
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent import assistant_graph
from agent.progression_engine import calculate_e1rm
from database.database_manager import DatabaseManager
from service import coach as coach_service
from service import workouts as workouts_service
from svc.app import create_app
from svc.dependencies import get_db

TEST_JWT_SECRET = "test-secret-key-0123456789abcdef"

#: Pinned "now" so the performed-date window never depends on the wall clock.
FIXED_NOW = datetime(2026, 9, 26, 12, 0, tzinfo=UTC)

CLIENT_A = "11111111-1111-4111-8111-111111111111"
CLIENT_B = "22222222-2222-4222-8222-222222222222"


@pytest.fixture
def api(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    monkeypatch.setattr(workouts_service, "_now", lambda: FIXED_NOW)
    from svc.rate_limit import limiter

    limiter._storage.reset()
    catalog_path = tmp_path / "catalog.db"
    cat_conn = sqlite3.connect(catalog_path)
    cat_conn.execute(
        "CREATE TABLE exercises (id TEXT PRIMARY KEY, name TEXT, body_part TEXT, target_muscle TEXT,"
        " equipment TEXT, image_path TEXT, gif_path TEXT, instructions TEXT);"
    )
    cat_conn.execute("CREATE TABLE exercise_secondary_muscles (exercise_id TEXT, muscle TEXT);")
    cat_conn.execute(
        "INSERT INTO exercises (id, name, body_part, target_muscle) VALUES"
        " ('sq', 'Squat', 'Upper Legs', 'Quads'), ('bp', 'Bench Press', 'Chest', 'Chest'),"
        " ('row', 'Row', 'Back', 'Back');"
    )
    cat_conn.execute("UPDATE exercises SET equipment = 'body weight' WHERE id = 'row'")
    cat_conn.commit()
    cat_conn.close()
    db = DatabaseManager(
        catalog_path=catalog_path,
        ledgers_dir=tmp_path / "users",
        backups_dir=tmp_path / "backups",
        default_ledger_id="bootstrap",
    )
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    try:
        with TestClient(app) as client:
            yield client, db
    finally:
        if db.ledger_conn is not None:
            db.ledger_conn.close()
        db.catalog_conn.close()


def _register(client, username):
    resp = client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": username, "password": "correct-horse-1"})
    assert resp.status_code == 201, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _exercise_payload(exercise_id, exercise_name):
    return {
        "exercise_id": exercise_id,
        "exercise_name": exercise_name,
        "target_sets": 3,
        "target_reps_min": 5,
        "target_reps_max": 8,
        "target_rpe": 8.5,
        "rest_seconds": 120,
        "notes": None,
    }


def _prepare_player(client, db, username="alice"):
    headers = _register(client, username)
    db.switch_user(username)
    db.ledger.upsert_player_profile({"current_goal": "Strength"})
    db.ledger.save_training_program(
        {
            "program_name": "Split",
            "weekly_frequency": 3,
            "split_type": "Full Body",
            "days": [
                {
                    "day_name": "Full A",
                    "day_order": 1,
                    "exercises": [
                        {"exercise_id": ex_id, "target_sets": 3, "target_reps_min": 5,
                         "target_reps_max": 8, "target_rpe": 8.5}
                        for ex_id in ("sq", "bp", "row")
                    ],
                }
            ],
        }
    )
    return headers, db.ledger.get_active_program().version


def _commit(client, headers, version, sets, *, client_session_id, performed_date, captured_at):
    resp = client.post(
        "/workouts/sessions",
        headers=headers,
        json={
            "day_order": 1,
            "readiness": 4,
            "session_notes": "",
            "sets": sets,
            "client_session_id": client_session_id,
            "performed_date": performed_date,
            "performed_timezone": "UTC",
            "program_version": version,
            "captured_at": captured_at,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _session_one_sets():
    return [
        {
            "exercise": _exercise_payload("sq", "Squat"),
            "sets": [
                {"weight_kg": 40.0, "reps": 5, "rpe": 6.0, "is_warmup": True},
                {"weight_kg": 100.0, "reps": 5, "rpe": 8.0},
                {"weight_kg": 90.0, "reps": 8, "rpe": 8.5},
            ],
        },
        {"exercise": _exercise_payload("bp", "Bench Press"), "sets": [{"weight_kg": 80.0, "reps": 5, "rpe": 8.0}]},
    ]


def _session_two_sets():
    return [
        {
            "exercise": _exercise_payload("sq", "Squat"),
            "sets": [
                {"weight_kg": 102.5, "reps": 5, "rpe": 8.5},
                {"weight_kg": 60.0, "reps": 10, "rpe": 9.0},
            ],
        }
    ]


def test_baselines_shape_uses_the_commit_aggregates(api):
    client, db = api
    headers, version = _prepare_player(client, db)

    first = _commit(
        client, headers, version, _session_one_sets(),
        client_session_id=CLIENT_A, performed_date="2026-09-25", captured_at="2026-09-25T11:00:00+00:00",
    )
    # The baseline session announces no record, yet its sets are already a baseline.
    assert first["new_prs"] == []

    second = _commit(
        client, headers, version, _session_two_sets(),
        client_session_id=CLIENT_B, performed_date="2026-09-26", captured_at="2026-09-26T11:00:00+00:00",
    )
    weight_event = next(event for event in second["new_prs"] if event["record_type"] == "max_weight")
    assert weight_event["prev_value"] == 100.0
    e1rm_event = next(event for event in second["new_prs"] if event["record_type"] == "max_e1rm")
    assert e1rm_event["prev_value"] == round(calculate_e1rm(100.0, 5, 8.0), 2)

    resp = client.get("/workouts/baselines", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {"baselines"}
    rows = {row["exercise_id"]: row for row in body["baselines"]}
    # One row per exercise with a committed working set; 'row' was never trained.
    assert set(rows) == {"sq", "bp"}

    squat = rows["sq"]
    assert squat["sessions_logged"] == 2
    assert squat["max_weight_kg"] == 102.5
    assert squat["best_e1rm_kg"] == round(calculate_e1rm(102.5, 5, 8.5), 2)
    assert squat["last_session"] == {
        "performed_date": "2026-09-26",
        "sets": [
            {"weight_kg": 102.5, "reps": 5, "rir": 1.5},
            {"weight_kg": 60.0, "reps": 10, "rir": 1.0},
        ],
    }

    # An exercise whose only session was its first session is still a baseline row.
    bench = rows["bp"]
    assert bench["sessions_logged"] == 1
    assert bench["max_weight_kg"] == 80.0
    assert bench["best_e1rm_kg"] == round(calculate_e1rm(80.0, 5, 8.0), 2)
    assert bench["last_session"] == {
        "performed_date": "2026-09-25",
        "sets": [{"weight_kg": 80.0, "reps": 5, "rir": 2.0}],
    }

    # Warm-ups never appear in a baseline row.
    warmups = [set_ for row in body["baselines"] for set_ in row["last_session"]["sets"] if set_["weight_kg"] == 40.0]
    assert warmups == []


def test_baselines_report_unrated_sets_as_null_rir(api):
    client, db = api
    headers, version = _prepare_player(client, db)
    _commit(
        client, headers, version, _session_one_sets(),
        client_session_id=CLIENT_A, performed_date="2026-09-25", captured_at="2026-09-25T11:00:00+00:00",
    )

    # Unrate one working set at the storage boundary (RPE stays internal).
    db.switch_user("alice")
    db.conn.execute(
        "UPDATE workout_sets SET rpe = NULL"
        " WHERE exercise_id = 'bp' AND is_warmup = 0"
    )
    db.conn.commit()

    resp = client.get("/workouts/baselines", headers=headers)
    assert resp.status_code == 200
    bench = next(row for row in resp.json()["baselines"] if row["exercise_id"] == "bp")
    assert bench["last_session"]["sets"] == [{"weight_kg": 80.0, "reps": 5, "rir": None}]
    # An unrated set scores plain Epley: the same as RIR 0 / RPE 10 (#111).
    assert bench["best_e1rm_kg"] == round(calculate_e1rm(80.0, 5, 10.0), 2)


def test_body_weight_history_is_previous_performance_but_not_a_record_baseline(api):
    client, db = api
    headers, version = _prepare_player(client, db)
    zero_kg = [
        {
            "exercise": _exercise_payload("row", "Row"),
            "sets": [
                {"weight_kg": 0.0, "reps": 8, "rpe": 8.0},
                {"weight_kg": 30.0, "reps": 0, "rpe": None},
            ],
        }
    ]
    _commit(
        client, headers, version, zero_kg,
        client_session_id=CLIENT_A, performed_date="2026-09-25", captured_at="2026-09-25T11:00:00+00:00",
    )

    # Previous performance includes all non-warm-up sets while the record
    # fields remain tied to the strict weighted working-set predicate.
    rows = client.get("/workouts/baselines", headers=headers).json()["baselines"]
    assert len(rows) == 1
    baseline = rows[0]
    assert baseline["exercise_id"] == "row"
    assert baseline["sessions_logged"] == 0
    assert baseline["max_weight_kg"] is None
    assert baseline["best_e1rm_kg"] is None
    assert baseline["last_session"] == {
        "performed_date": "2026-09-25",
        "sets": [
            {"weight_kg": 0.0, "reps": 8, "rir": 2.0},
            {"weight_kg": 30.0, "reps": 0, "rir": None},
        ],
    }
    db.switch_user("alice")
    assert db.ledger.get_last_performance("row") == [
        {"set_index": 1, "weight_kg": 0.0, "reps": 8, "rpe": 8.0},
        {"set_index": 2, "weight_kg": 30.0, "reps": 0, "rpe": None},
    ]

    # The first session with a real load is still the exercise's baseline.
    loaded = [
        {"exercise": _exercise_payload("row", "Row"), "sets": [{"weight_kg": 60.0, "reps": 8, "rpe": 8.0}]}
    ]
    second = _commit(
        client, headers, version, loaded,
        client_session_id=CLIENT_B, performed_date="2026-09-26", captured_at="2026-09-26T11:00:00+00:00",
    )
    assert second["new_prs"] == []

    rows = client.get("/workouts/baselines", headers=headers).json()["baselines"]
    assert [row["exercise_id"] for row in rows] == ["row"]
    assert rows[0]["sessions_logged"] == 1
    assert rows[0]["max_weight_kg"] == 60.0
    assert rows[0]["best_e1rm_kg"] == round(calculate_e1rm(60.0, 8, 8.0), 2)
    assert rows[0]["last_session"]["performed_date"] == "2026-09-26"


@pytest.mark.parametrize("equipment", ["body weight", "band", "resistance band"])
def test_commit_records_only_strict_zero_load_reps_for_eligible_equipment(api, equipment):
    client, db = api
    headers, version = _prepare_player(client, db)
    db.catalog_conn.execute("UPDATE exercises SET equipment = ? WHERE id = 'row'", (equipment,))
    db.catalog_conn.commit()

    first = _commit(
        client,
        headers,
        version,
        [
            {
                "exercise": _exercise_payload("row", "Row"),
                "sets": [{"weight_kg": 0.0, "reps": 8, "rpe": 8.0}],
            },
            {
                "exercise": _exercise_payload("sq", "Squat"),
                "sets": [{"weight_kg": 0.0, "reps": 8, "rpe": 8.0}],
            },
        ],
        client_session_id=CLIENT_A,
        performed_date="2026-09-25",
        captured_at="2026-09-25T11:00:00+00:00",
    )
    assert first["new_prs"] == []

    second = _commit(
        client,
        headers,
        version,
        [
            {
                "exercise": _exercise_payload("row", "Row"),
                "sets": [
                    {"weight_kg": 0.0, "reps": 30, "rpe": 7.0, "is_warmup": True},
                    {"weight_kg": 0.0, "reps": 12, "rpe": 8.0},
                    {"weight_kg": 0.0, "reps": 10, "rpe": 8.0},
                ],
            },
            {
                "exercise": _exercise_payload("sq", "Squat"),
                "sets": [{"weight_kg": 0.0, "reps": 25, "rpe": 8.0}],
            },
        ],
        client_session_id=CLIENT_B,
        performed_date="2026-09-26",
        captured_at="2026-09-26T11:00:00+00:00",
    )
    assert len(second["new_prs"]) == 1
    event = second["new_prs"][0]
    assert {
        key: event[key]
        for key in ("exercise_id", "record_type", "reps", "value", "prev_value", "session_id", "name")
    } == {
        "exercise_id": "row",
        "record_type": "most_reps",
        "reps": 12,
        "value": 12,
        "prev_value": 8,
        "session_id": second["session_id"],
        "name": "Row",
    }
    db.switch_user("alice")
    stored = db.conn.execute(
        "SELECT record_type, reps, value, prev_value FROM personal_records WHERE session_id = ?",
        (second["session_id"],),
    ).fetchall()
    assert [tuple(row) for row in stored] == [("most_reps", 12, 12.0, 8.0)]

    tie = _commit(
        client,
        headers,
        version,
        [
            {
                "exercise": _exercise_payload("row", "Row"),
                "sets": [{"weight_kg": 0.0, "reps": 12, "rpe": 8.0}],
            }
        ],
        client_session_id="33333333-3333-4333-8333-333333333333",
        performed_date="2026-09-24",
        captured_at="2026-09-24T11:00:00+00:00",
    )
    assert tie["new_prs"] == []

    baseline = next(
        row for row in client.get("/workouts/baselines", headers=headers).json()["baselines"]
        if row["exercise_id"] == "row"
    )
    assert baseline["best_zero_load_reps"] == 12
    assert baseline["performance_sessions_logged"] == 3
    records = client.get("/dashboard/personal-records", headers=headers)
    assert records.status_code == 200, records.text
    assert any(row["record_type"] == "most_reps" and row["value"] == 12 for row in records.json())

    weighted_baseline = _commit(
        client,
        headers,
        version,
        [
            {
                "exercise": _exercise_payload("row", "Row"),
                "sets": [{"weight_kg": 40.0, "reps": 5, "rpe": 8.0}],
            }
        ],
        client_session_id="44444444-4444-4444-8444-444444444444",
        performed_date="2026-09-23",
        captured_at="2026-09-23T11:00:00+00:00",
    )
    assert weighted_baseline["new_prs"] == []
    weighted_record = _commit(
        client,
        headers,
        version,
        [
            {
                "exercise": _exercise_payload("row", "Row"),
                "sets": [{"weight_kg": 45.0, "reps": 5, "rpe": 8.0}],
            }
        ],
        client_session_id="55555555-5555-4555-8555-555555555555",
        performed_date="2026-09-22",
        captured_at="2026-09-22T11:00:00+00:00",
    )
    assert {event["record_type"] for event in weighted_record["new_prs"]} == {
        "max_weight",
        "max_e1rm",
    }


def test_first_zero_load_session_after_weighted_history_is_its_baseline(api):
    client, db = api
    headers, version = _prepare_player(client, db)

    weighted = _commit(
        client,
        headers,
        version,
        [{"exercise": _exercise_payload("row", "Row"), "sets": [
            {"weight_kg": 40.0, "reps": 8, "rpe": 8.0},
        ]}],
        client_session_id=CLIENT_A,
        performed_date="2026-09-25",
        captured_at="2026-09-25T11:00:00+00:00",
    )
    assert weighted["new_prs"] == []

    first_zero_load = _commit(
        client,
        headers,
        version,
        [{"exercise": _exercise_payload("row", "Row"), "sets": [
            {"weight_kg": 0.0, "reps": 8, "rpe": 8.0},
        ]}],
        client_session_id=CLIENT_B,
        performed_date="2026-09-26",
        captured_at="2026-09-26T11:00:00+00:00",
    )
    assert first_zero_load["new_prs"] == []

    next_zero_load = _commit(
        client,
        headers,
        version,
        [{"exercise": _exercise_payload("row", "Row"), "sets": [
            {"weight_kg": 0.0, "reps": 10, "rpe": 8.0},
        ]}],
        client_session_id="33333333-3333-4333-8333-333333333333",
        performed_date="2026-09-26",
        captured_at="2026-09-26T11:30:00+00:00",
    )
    assert [event["record_type"] for event in next_zero_load["new_prs"]] == ["most_reps"]
    assert next_zero_load["new_prs"][0]["prev_value"] == 8


def test_duplicate_exercise_entries_share_one_session_wide_most_reps_record(api):
    client, db = api
    headers, version = _prepare_player(client, db)
    _commit(
        client,
        headers,
        version,
        [{"exercise": _exercise_payload("row", "Row"), "sets": [
            {"weight_kg": 0.0, "reps": 8, "rpe": 8.0},
        ]}],
        client_session_id=CLIENT_A,
        performed_date="2026-09-25",
        captured_at="2026-09-25T11:00:00+00:00",
    )

    result = _commit(
        client,
        headers,
        version,
        [
            {"exercise": _exercise_payload("row", "Row"), "sets": [
                {"weight_kg": 0.0, "reps": 12, "rpe": 8.0},
            ]},
            {"exercise": _exercise_payload("row", "Row"), "sets": [
                {"weight_kg": 0.0, "reps": 15, "rpe": 8.0},
            ]},
        ],
        client_session_id=CLIENT_B,
        performed_date="2026-09-26",
        captured_at="2026-09-26T11:00:00+00:00",
    )

    assert len(result["new_prs"]) == 1
    assert result["new_prs"][0]["record_type"] == "most_reps"
    assert result["new_prs"][0]["reps"] == 15
    db.switch_user("alice")
    records = db.conn.execute(
        "SELECT record_type, reps FROM personal_records WHERE session_id = ?",
        (result["session_id"],),
    ).fetchall()
    assert [tuple(row) for row in records] == [("most_reps", 15)]


def test_zero_load_sets_on_non_eligible_equipment_do_not_record(api):
    client, db = api
    headers, version = _prepare_player(client, db)
    db.catalog_conn.execute("UPDATE exercises SET equipment = 'barbell' WHERE id = 'sq'")
    db.catalog_conn.commit()

    first = _commit(
        client,
        headers,
        version,
        [{"exercise": _exercise_payload("sq", "Squat"), "sets": [
            {"weight_kg": 0.0, "reps": 8, "rpe": 8.0},
        ]}],
        client_session_id=CLIENT_A,
        performed_date="2026-09-25",
        captured_at="2026-09-25T11:00:00+00:00",
    )
    second = _commit(
        client,
        headers,
        version,
        [{"exercise": _exercise_payload("sq", "Squat"), "sets": [
            {"weight_kg": 0.0, "reps": 12, "rpe": 8.0},
        ]}],
        client_session_id=CLIENT_B,
        performed_date="2026-09-26",
        captured_at="2026-09-26T11:00:00+00:00",
    )

    assert first["new_prs"] == []
    assert second["new_prs"] == []


@pytest.mark.parametrize("undo_command", ["ألغِ التخفيف", "شيل الديلود"])
def test_assistant_deload_choice_is_one_workout_and_replay_safe(
    api, monkeypatch, scripted_chat_model, undo_command
):
    client, db = api
    headers, version = _prepare_player(client, db, "deload-player")
    monkeypatch.setattr(assistant_graph, "llm", scripted_chat_model)
    fatigue = {
        "deload_recommended": True, "reason": "Acute readiness floor (1/5) detected.",
        "volume_multiplier": 0.5, "intensity_cap_rpe": 7.0,
        "reason_code": "acute_readiness_floor",
    }
    monkeypatch.setattr(workouts_service, "evaluate_systemic_fatigue", lambda _ledger: fatigue)

    before = client.get("/workouts/prescription?day_order=1", headers=headers).json()
    assert before["deload"]["state"] == "applied"
    player_account = db.get_active_account_by_username("deload-player")
    assert player_account is not None
    assert db.set_account_display_language(player_account["account_id"], "en")

    unchanged = client.post("/chat/messages", headers=headers, json={"content": "apply the deload"})
    unchanged_events = [json.loads(line[6:]) for line in unchanged.text.splitlines() if line.startswith("data: ")]
    unchanged_done = next(event for event in unchanged_events if event.get("done"))
    assert unchanged_done["program_updated"] is False
    assert "nothing to change" in unchanged_done["response_content"].lower()

    no_change = client.post("/chat/messages", headers=headers, json={"content": "طبّق التخفيف"})
    no_change_events = [json.loads(line[6:]) for line in no_change.text.splitlines() if line.startswith("data: ")]
    no_change_done = next(event for event in no_change_events if event.get("done"))
    assert no_change_done["program_updated"] is False
    assert no_change_done["response_content"] == "مفيش حاجة محتاجة تغيير."

    egyptian_no_change = client.post(
        "/chat/messages", headers=headers, json={"content": "طبّق الديلود"}
    )
    egyptian_no_change_events = [
        json.loads(line[6:])
        for line in egyptian_no_change.text.splitlines()
        if line.startswith("data: ")
    ]
    egyptian_no_change_done = next(
        event for event in egyptian_no_change_events if event.get("done")
    )
    assert egyptian_no_change_done["program_updated"] is False
    assert egyptian_no_change_done["response_content"] == "مفيش حاجة محتاجة تغيير."

    stream = client.post("/chat/messages", headers=headers, json={"content": undo_command})
    assert stream.status_code == 200, stream.text
    events = [json.loads(line[6:]) for line in stream.text.splitlines() if line.startswith("data: ")]
    done = next(event for event in events if event.get("done"))
    assert done["program_updated"] is True
    assert "تمام، ألغيت تخفيف التدريب للحصة الجاية بس." in done["response_content"]
    assert "إشارة الإرهاق: انخفاض حاد في الاستعداد (1/5 مسجل). التعافي العام متأثر." in done["response_content"]
    assert "Acute readiness floor" not in done["response_content"]
    assert "fatigue was detected" not in done["response_content"]
    assert "تخفيف التدريب للحصة الجاية بس" in done["response_content"]
    assert client.get("/workouts/prescription?day_order=1", headers=headers).json()["deload"]["state"] == "none"

    first_commit = _commit(
        client, headers, version, _session_one_sets(), client_session_id=CLIENT_A,
        performed_date="2026-09-25", captured_at="2026-09-25T11:00:00+00:00",
    )
    assert client.get("/workouts/prescription?day_order=1", headers=headers).json()["deload"]["state"] == "applied"

    english_undo = client.post("/chat/messages", headers=headers, json={"content": "undo the deload"})
    assert english_undo.status_code == 200, english_undo.text
    english_events = [json.loads(line[6:]) for line in english_undo.text.splitlines() if line.startswith("data: ")]
    english_done = next(event for event in english_events if event.get("done"))
    assert english_done["program_updated"] is True
    assert "I’ll undo the applied deload for your next workout only." in english_done["response_content"]
    assert "The fatigue signal is: Acute readiness floor (1/5) detected." in english_done["response_content"]

    # A replay from before the new choice must not consume that later choice.
    replay = client.post(
        "/workouts/sessions", headers=headers,
        json={
            "day_order": 1, "readiness": 4, "session_notes": "", "sets": _session_one_sets(),
            "client_session_id": CLIENT_A, "performed_date": "2026-09-25", "performed_timezone": "UTC",
            "program_version": version, "captured_at": "2026-09-25T11:00:00+00:00",
        },
    )
    assert replay.status_code == 200, replay.text
    assert replay.json() == first_commit
    assert client.get("/workouts/prescription?day_order=1", headers=headers).json()["deload"]["state"] == "none"


@pytest.mark.parametrize(
    ("apply_command", "reply_prefix"),
    [
        ("apply the deload", "I’ll apply the suggested deload for your next workout only."),
        ("طبّق الديلود", "تمام، طبّقت تخفيف التدريب للحصة الجاية بس."),
    ],
)
def test_apply_suggested_deload_adds_note_to_open_coach_alert(
    api, monkeypatch, scripted_chat_model, apply_command, reply_prefix
):
    client, db = api
    monkeypatch.setattr(assistant_graph, "llm", scripted_chat_model)
    coach_response = client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "deload-coach", "password": "correct-horse-1"})
    coach_headers = {"Authorization": f"Bearer {coach_response.json()['access_token']}"}
    issued = coach_service.issue_coach_invite(db, "deload-coach", actor="cli")
    assert issued["ok"]
    assert client.post("/coach/invite/redeem", headers=coach_headers, json={"token": issued["token"]}).status_code == 200
    assert client.put(
        "/coach/profile", headers=coach_headers,
        json={"display_name": "Coach", "bio": "b", "specialization": "s", "capacity": 10},
    ).status_code == 200
    invitation = client.post("/coach/assignments/invites", headers=coach_headers)
    player_headers, version = _prepare_player(client, db, "deload-assigned-player")
    redeemed = client.post(
        "/assignments/invites/redeem", headers=player_headers,
        json={"token": invitation.json()["token"], "consent": True},
    )
    assert redeemed.status_code == 200, redeemed.text
    fatigue = {
        "deload_recommended": True, "reason": "Rolling readiness crash across recent sessions.",
        "volume_multiplier": 0.5, "intensity_cap_rpe": 7.0,
        "reason_code": "rolling_readiness_crash",
    }
    monkeypatch.setattr(workouts_service, "evaluate_systemic_fatigue", lambda _ledger: fatigue)

    _commit(
        client, player_headers, version, _session_one_sets(), client_session_id=CLIENT_A,
        performed_date="2026-09-25", captured_at="2026-09-25T11:00:00+00:00",
    )
    prescription = client.get("/workouts/prescription?day_order=1", headers=player_headers).json()
    assert prescription["deload"]["state"] == "suggested"
    unchanged = client.post("/chat/messages", headers=player_headers, json={"content": "undo the deload"})
    unchanged_events = [json.loads(line[6:]) for line in unchanged.text.splitlines() if line.startswith("data: ")]
    unchanged_done = next(event for event in unchanged_events if event.get("done"))
    assert unchanged_done["program_updated"] is False
    assert "nothing to change" in unchanged_done["response_content"].lower()
    stream = client.post(
        "/chat/messages", headers=player_headers, json={"content": apply_command}
    )
    assert stream.status_code == 200, stream.text
    events = [json.loads(line[6:]) for line in stream.text.splitlines() if line.startswith("data: ")]
    done = next(event for event in events if event.get("done"))
    assert done["program_updated"] is True
    assert done["response_content"].startswith(reply_prefix)
    refreshed = client.get("/workouts/prescription?day_order=1", headers=player_headers).json()
    assert refreshed["deload"]["state"] == "applied"
    assert all(target["effective_sets"] == 2 for target in refreshed["targets"])

    alerts = client.get("/coach/alerts", headers=coach_headers)
    assert alerts.status_code == 200, alerts.text
    deload_alert = next(row for row in alerts.json()["alerts"] if row["kind"] == "deload_recommended")
    assert deload_alert["player_deload_choice"] == {"choice": "apply", "scope": "next_workout_only"}


def test_negated_egyptian_deload_requests_leave_deload_unchanged(
    api, monkeypatch, scripted_chat_model
):
    client, db = api
    headers, _ = _prepare_player(client, db, "negated-deload-player")
    _seed_acute_readiness_floor(db)
    monkeypatch.setattr(assistant_graph, "llm", scripted_chat_model)
    before = client.get("/workouts/prescription?day_order=1", headers=headers).json()
    assert before["deload"]["state"] == "applied"

    for content in ("مش عايز ألغي الديلود", "متشيلش الديلود"):
        response = client.post("/chat/messages", headers=headers, json={"content": content})
        assert response.status_code == 200, response.text
        events = [
            json.loads(line[6:])
            for line in response.text.splitlines()
            if line.startswith("data: ")
        ]
        done = next(event for event in events if event.get("done"))
        assert done["program_updated"] is False
        assert done["response_content"] == "مفيش حاجة محتاجة تغيير."
        assert (
            client.get("/workouts/prescription?day_order=1", headers=headers).json()["deload"]["state"]
            == "applied"
        )

    assert db.ledger.get_deload_choice() is None


def test_zero_kg_bodyweight_session_is_still_previous_performance(api):
    client, db = api
    headers, version = _prepare_player(client, db)
    loaded = [{"exercise": _exercise_payload("row", "Row"), "sets": [{"weight_kg": 60.0, "reps": 8, "rpe": 8.0}]}]
    _commit(
        client, headers, version, loaded,
        client_session_id=CLIENT_A, performed_date="2026-09-25", captured_at="2026-09-25T11:00:00+00:00",
    )
    zero_kg = [{"exercise": _exercise_payload("row", "Row"), "sets": [{"weight_kg": 0.0, "reps": 8, "rpe": 8.0}]}]
    _commit(
        client, headers, version, zero_kg,
        client_session_id=CLIENT_B, performed_date="2026-09-26", captured_at="2026-09-26T11:00:00+00:00",
    )

    # Previous performance (and therefore progression) keeps plain ``is_warmup``
    # semantics: the 0 kg bodyweight session is the latest and is reported,
    # even though the records/baselines predicate would exclude it.
    prescription = client.get("/workouts/prescription", params={"day_order": 1}, headers=headers)
    assert prescription.status_code == 200, prescription.text
    targets = {target["exercise_id"]: target for target in prescription.json()["targets"]}
    assert targets["row"]["last_perf"] == [{"set_index": 1, "weight_kg": 0.0, "reps": 8, "rpe": 8.0}]
    # An exercise with no committed session still has no previous performance.
    assert targets["sq"]["last_perf"] == []
    # Neither has a weight to project from, so nothing is built on one (#1290).
    for exercise_id in ("row", "sq"):
        assert targets[exercise_id]["projected_weight"] is None
        assert "plates" not in targets[exercise_id]
        assert "warmups" not in targets[exercise_id]


@pytest.mark.parametrize(
    ("equipment", "projected"),
    [("dumbbell", 12.0), ("kettlebell", 14.0), ("barbell", 12.5), ("cable", 12.5)],
)
def test_next_workout_moves_by_the_library_equipment_step(api, equipment, projected):
    """The saved program has no equipment, so the step comes from the library (#1290)."""
    client, db = api
    db.catalog_conn.execute("UPDATE exercises SET equipment = ? WHERE id = 'bp'", (equipment,))
    db.catalog_conn.commit()
    headers, version = _prepare_player(client, db)
    outcome = _commit(
        client, headers, version,
        [{"exercise": _exercise_payload("bp", "Bench Press"), "sets": [{"weight_kg": 10.0, "reps": 8, "rpe": 8.5}]}],
        client_session_id=CLIENT_A, performed_date="2026-09-25", captured_at="2026-09-25T11:00:00+00:00",
    )
    assert f"Advance load to {projected} kg" in outcome["exercise_summaries"][0]["target_text"]

    prescription = client.get("/workouts/prescription", params={"day_order": 1}, headers=headers)
    assert prescription.status_code == 200, prescription.text
    targets = {target["exercise_id"]: target for target in prescription.json()["targets"]}
    assert targets["bp"]["projected_weight"] == projected
    assert targets["bp"]["warmups"]


def test_baselines_never_leak_another_players_data(api):
    client, db = api
    headers, version = _prepare_player(client, db, username="alice")
    _commit(
        client, headers, version, _session_one_sets(),
        client_session_id=CLIENT_A, performed_date="2026-09-25", captured_at="2026-09-25T11:00:00+00:00",
    )
    assert {row["exercise_id"] for row in client.get("/workouts/baselines", headers=headers).json()["baselines"]} == {
        "sq",
        "bp",
    }

    bob_headers = _register(client, "bob")
    bob = client.get("/workouts/baselines", headers=bob_headers)
    assert bob.status_code == 200
    assert bob.json() == {"baselines": []}

    assert client.get("/workouts/baselines").status_code in {401, 403}


def _seed_acute_readiness_floor(db):
    db.ledger.log_workout_session(
        session_id="readiness-floor",
        session_date="2026-09-26",
        split_name="Full Body",
        started_at="2026-09-26T10:00:00+00:00",
        completed_at="2026-09-26T11:00:00+00:00",
        readiness_score=1,
    )


def test_solo_player_gets_applied_deload_in_prescription(api):
    client, db = api
    headers, _ = _prepare_player(client, db)
    _seed_acute_readiness_floor(db)

    response = client.get("/workouts/prescription", params={"day_order": 1}, headers=headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["deload"] == {
        "state": "applied",
        "reason": "Acute readiness floor (1/5 logged). Systemic recovery compromised.",
        "volume_multiplier": 0.5,
        "intensity_cap_rpe": 7.0,
    }
    assert all(target["effective_sets"] == 2 for target in body["targets"])
    assert all(target["target_rpe_cap"] == 7.0 for target in body["targets"])


def test_deload_uses_deload_rir_for_test_and_working_groups_without_rewriting_program(api):
    client, db = api
    headers, _ = _prepare_player(client, db)
    program = db.ledger.get_active_program().model_dump()
    for exercise in program["days"][0]["exercises"]:
        exercise["set_groups"] = [
            {"sets": 1, "reps_min": 5, "reps_max": 8, "target_rir": 2},
            {"sets": 3, "reps_min": 5, "reps_max": 8, "target_rir": 1},
        ]
    # Persisted weeks are authoritative when both representations are present.
    program.pop("weeks", None)
    db.ledger.save_training_program(program)
    _seed_acute_readiness_floor(db)

    response = client.get("/workouts/prescription", params={"day_order": 1}, headers=headers)

    assert response.status_code == 200, response.text
    targets = response.json()["targets"]
    assert all(target["effective_sets"] == 2 for target in targets)
    assert all(target["target_rpe_cap"] == 7 for target in targets)
    assert all(group["target_rir"] == 3 for target in targets for group in target["set_groups"])
    assert [group.target_rir for group in db.ledger.get_active_program().days[0].exercises[0].set_groups] == [2, 1]


def test_workout_restriction_annotations_classify_exercises_outside_current_program(api, seed_exercise_curation):
    client, db = api
    headers, _ = _prepare_player(client, db)
    db.catalog_conn.execute(
        "INSERT INTO exercises (id, name, body_part, target_muscle, equipment) "
        "VALUES ('historic-curl', 'Lying Leg Curl', 'Hamstrings', 'Hamstrings', 'cable')"
    )
    db.catalog_conn.commit()
    seed_exercise_curation(db, {"historic-curl": {
        "display_name": "Lying Leg Curl", "primary_action": "Knee Flexion",
        "primary_muscle": "Hamstrings",
    }})
    db.ledger.upsert_player_profile({"movement_restrictions": ["Knee flexion"]})
    response = client.get(
        "/workouts/movement-restrictions",
        params=[("exercise_ids", "historic-curl")],
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["annotations"] == [
        {"row_index": 0, "exercise_id": "historic-curl", "movement_restriction": "Knee flexion"}
    ]


def test_workout_restriction_annotations_use_the_saved_program_slot(api, seed_exercise_curation):
    client, db = api
    headers, _ = _prepare_player(client, db)
    db.catalog_conn.execute(
        "INSERT INTO exercises (id, name, body_part, target_muscle, equipment) "
        "VALUES ('back-squat', 'Back Squat', 'Upper Legs', 'Quads', 'barbell')"
    )
    db.catalog_conn.commit()
    seed_exercise_curation(db, {"back-squat": {
        "display_name": "Back Squat", "primary_action": "Knee Extension",
        "primary_muscle": "Quads",
    }})
    db.ledger.upsert_player_profile({"movement_restrictions": ["Deep hip flexion"]})
    response = client.get(
        "/workouts/movement-restrictions",
        params=[("exercise_ids", "back-squat"), ("exercise_slots", "quad_compound")],
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["annotations"] == [
        {"row_index": 0, "exercise_id": "back-squat", "movement_restriction": "Deep hip flexion"}
    ]


def test_workout_restriction_annotations_keep_duplicate_rows_slot_specific(api, seed_exercise_curation):
    client, db = api
    headers, _ = _prepare_player(client, db)
    db.catalog_conn.execute("INSERT INTO exercises (id, name, body_part, target_muscle, equipment) VALUES ('back-squat', 'Back Squat', 'Upper Legs', 'Quads', 'barbell')")
    db.catalog_conn.commit()
    seed_exercise_curation(db, {"back-squat": {"display_name": "Back Squat", "primary_action": "Knee Extension", "primary_muscle": "Quads"}})
    db.ledger.upsert_player_profile({"movement_restrictions": ["Deep hip flexion"]})
    response = client.get("/workouts/movement-restrictions", params=[
        ("exercise_ids", "back-squat"), ("exercise_ids", "back-squat"),
        ("exercise_slots", "quad_compound"), ("exercise_slots", "quad_iso"),
    ], headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["annotations"] == [
        {"row_index": 0, "exercise_id": "back-squat", "movement_restriction": "Deep hip flexion"},
        {"row_index": 1, "exercise_id": "back-squat", "movement_restriction": None},
    ]


def test_prescription_reports_no_deload_when_fatigue_is_not_triggered(api):
    client, db = api
    headers, _ = _prepare_player(client, db)

    response = client.get("/workouts/prescription", params={"day_order": 1}, headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()["deload"] == {
        "state": "none",
        "reason": None,
        "volume_multiplier": 1.0,
        "intensity_cap_rpe": None,
    }


def test_coached_player_gets_suggested_deload_without_target_changes(api):
    client, db = api
    _register(client, "coach")
    headers, _ = _prepare_player(client, db)
    _seed_acute_readiness_floor(db)
    coach_id = db.get_active_account_by_username("coach")["account_id"]
    player_id = db.get_active_account_by_username("alice")["account_id"]
    db.catalog_conn.execute(
        "INSERT INTO assignments"
        " (assignment_id, coach_account_id, player_account_id, status, started_at)"
        " VALUES ('deload-assignment', ?, ?, 'active', '2026-09-26T00:00:00+00:00')",
        (coach_id, player_id),
    )
    db.catalog_conn.commit()

    response = client.get("/workouts/prescription", params={"day_order": 1}, headers=headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["deload"] == {
        "state": "suggested",
        "reason": "Acute readiness floor (1/5 logged). Systemic recovery compromised.",
        "volume_multiplier": 0.5,
        "intensity_cap_rpe": 7.0,
    }
    assert all(target["effective_sets"] == 3 for target in body["targets"])
    assert all(target["target_rpe_cap"] == 8.5 for target in body["targets"])
