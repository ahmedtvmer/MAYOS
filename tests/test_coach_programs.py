"""Coach program publication contract tests (ticket #26).

Exercises the public FastAPI surface against real temporary SQLite catalogs and
player ledgers. Covers assignment-gated publication with coach provenance and a
stable version, the player's in-app notice, program authority transfer (player
self-service before publication, refused after), retention and authority return
on unassignment, version increments, and the generic denial for every
non-active assignment case.
"""

import copy
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock

import jwt as pyjwt
import pytest
from fastapi.testclient import TestClient

from agent.ProgramState import (
    GeneratedProgramSchema,
    ProgramDaySchema,
    ProgramExerciseSchema,
    PersistedProgramSchema,
)
from database.database_manager import DatabaseManager
from database.ledger import push as ledger_push
from database.registry.assignments import AssignmentNoticeRecord
from database.registry.coach_exercises import CoachExerciseCreate
from service import coach as coach_service
from service import coach_history as coach_history_service
from service import programs as programs_service
from svc.app import create_app
from svc.dependencies import get_db
from svc.schemas import (
    CoachProgramDraftIn,
    ProgramDraftDayIn,
    ProgramDraftWeekIn,
    SessionCommitIn,
)

TEST_JWT_SECRET = "test-secret-key-0123456789abcdef"


def test_multiweek_draft_accepts_flat_compatibility_days_beyond_one_week():
    days = [
        {
            "day_name": f"Day {index}",
            "day_order": (index - 1) % 3 + 1,
            "week_order": 1 if index <= 3 else 2,
            "exercises": [],
        }
        for index in range(1, 7)
    ]
    draft = CoachProgramDraftIn.model_validate(
        {
            "days": days,
            "weeks": [
                {"week_name": "Base", "week_order": 1, "days": days[:3]},
                {"week_name": "Build", "week_order": 2, "days": days[3:]},
            ],
        }
    )
    assert len(draft.days) == 6
    assert len(draft.weeks) == 2

    with pytest.raises(ValueError, match="at most 5 training days per week"):
        CoachProgramDraftIn.model_validate({"days": days})


def test_program_week_order_schemas_enforce_the_twelve_week_limit():
    with pytest.raises(ValueError):
        ProgramDaySchema.model_validate(
            {
                "day_name": "Day 1",
                "day_order": 1,
                "week_order": 13,
                "exercises": [
                    {
                        "exercise_id": "sq",
                        "exercise_name": "Squat",
                        "target_reps_min": 5,
                        "target_reps_max": 8,
                    }
                ],
            }
        )
    with pytest.raises(ValueError):
        ProgramDraftDayIn(week_order=13)
    with pytest.raises(ValueError):
        ProgramDraftWeekIn(week_order=13)
    with pytest.raises(ValueError):
        SessionCommitIn.model_validate(
            {
                "day_order": 1,
                "week_order": 13,
                "readiness": 3,
                "sets": [
                    {
                        "exercise": {
                            "exercise_id": "sq",
                            "exercise_name": "Squat",
                            "target_reps_min": 5,
                            "target_reps_max": 8,
                        },
                        "sets": [{"weight_kg": 20, "reps": 5}],
                    }
                ],
            }
        )


@pytest.fixture
def api(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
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
        " ('row', 'Row', 'Back', 'Back'),"
        " ('band_pull_apart', 'Band Pull Apart', 'Shoulders', 'Shoulders'),"
        " ('incline_bp', 'Incline Bench Press', 'Chest', 'Chest');"
    )
    cat_conn.execute("UPDATE exercises SET equipment = 'Band' WHERE id = 'band_pull_apart'")
    cat_conn.commit()
    cat_conn.close()
    db = DatabaseManager(
        catalog_path=catalog_path,
        ledgers_dir=tmp_path / "users",
        backups_dir=tmp_path / "backups",
        default_ledger_id="bootstrap",
    )
    from service.analytics import override_analytics_preference_reader

    override_analytics_preference_reader(db.analytics_preference_allows)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    try:
        with TestClient(app) as client:
            yield client, db, tmp_path / "users"
    finally:
        override_analytics_preference_reader(None)
        if db.ledger_conn is not None:
            db.ledger_conn.close()
        db.catalog_conn.close()


def _register(client, username, password="correct-horse-1"):
    resp = client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": username, "password": password})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _authed(token):
    return {"Authorization": f"Bearer {token}"}


def _subject(token):
    return pyjwt.decode(token, TEST_JWT_SECRET, algorithms=["HS256"])["sub"]


def _make_coach(client, db, username, capacity=10):
    registered = _register(client, username)
    headers = _authed(registered["access_token"])
    issued = coach_service.issue_coach_invite(db, username, actor="cli")
    assert issued["ok"], issued
    assert client.post("/coach/invite/redeem", headers=headers, json={"token": issued["token"]}).status_code == 200
    assert (
        client.put(
            "/coach/profile",
            headers=headers,
            json={"display_name": f"Coach {username}", "bio": "b", "specialization": "s", "capacity": capacity},
        ).status_code
        == 200
    )
    return headers


def _assigned_player(api, player_name="p1"):
    """Coach "coach" is actively assigned "p1"; returns headers, assignment id, accounts."""
    client, db, _ = api
    coach_headers = _make_coach(client, db, "coach", capacity=5)
    token = client.post("/coach/assignments/invites", headers=coach_headers).json()["token"]
    player = _register(client, player_name)
    player_headers = _authed(player["access_token"])
    redeemed = client.post(
        "/assignments/invites/redeem", headers=player_headers, json={"token": token, "consent": True}
    )
    assert redeemed.status_code == 200, redeemed.text
    coach_account_id = db.get_active_account_by_username("coach")["account_id"]
    player_account_id = db.get_active_account_by_username(player_name)["account_id"]
    return (
        coach_headers,
        player_headers,
        redeemed.json()["assignment"]["assignment_id"],
        coach_account_id,
        player_account_id,
    )


def _program() -> GeneratedProgramSchema:
    return GeneratedProgramSchema(
        program_name="Coach Plan",
        split_type="Full Body",
        weekly_frequency=1,
        days=[
            ProgramDaySchema(
                day_name="Full A",
                day_order=1,
                exercises=[
                    ProgramExerciseSchema(
                        exercise_id="sq", exercise_name="Squat", target_reps_min=5, target_reps_max=8
                    ),
                    ProgramExerciseSchema(
                        exercise_id="bp", exercise_name="Bench Press", target_reps_min=5, target_reps_max=8
                    ),
                    ProgramExerciseSchema(
                        exercise_id="row", exercise_name="Row", target_reps_min=5, target_reps_max=8
                    ),
                ],
            )
        ],
    )


def _coach_generation(monkeypatch):
    """Replaces the generator while leaving draft persistence to the real service."""
    from agent.program_blueprints import SLOT_SPECS, target_rpe_for_experience
    from agent.program_generator import ExercisePrescription
    from agent.program_rationale import ExerciseRationaleOptions, exercise_rationale

    def fake(request, *, inference_call=None, ledger):
        source = _program()
        frequency = request.frequency_override or source.weekly_frequency
        day = source.days[0]
        days = [
            day.model_copy(
                update={
                    "day_name": f"Full {index}",
                    "day_order": index,
                    "exercises": [
                        exercise.model_copy(update={
                            "target_rpe": target_rpe_for_experience(SLOT_SPECS[slot], "intermediate"),
                            "target_reps_min": SLOT_SPECS[slot].reps[0],
                            "target_reps_max": SLOT_SPECS[slot].reps[1],
                            "rest_seconds": SLOT_SPECS[slot].rest_seconds,
                            "notes": "Catalog execution steps.",
                        })
                        for exercise, slot in zip(day.exercises, ("flat_press", "horizontal_row", "triceps_pushdown"))
                    ],
                }
            )
            for index in range(1, frequency + 1)
        ]
        program = source.model_copy(
            update={"weekly_frequency": frequency, "days": days,
                "program_rationale": {"split": {"code": "split.frequency_default", "params": {}},
                    "day_order": {"code": "day_order.template", "params": {}}, "days": [
                        {"day_order": day.day_order, "exercises": [
                            {"position": index + 1, "exercise_id": exercise.exercise_id,
                             "rationale": exercise_rationale(
                                 {"id": exercise.exercise_id, "_candidate_source": "signature"},
                                 ExercisePrescription(
                                     movement_slot=slot,
                                     spec=SLOT_SPECS[slot],
                                     working_sets=exercise.target_sets,
                                     rep_preference="balanced",
                                     experience_level="intermediate",
                                 ),
                                 ExerciseRationaleOptions(day_slots=(slot,), experience_level="intermediate"),
                            )}
                            for index, (exercise, slot) in enumerate(zip(
                                day.exercises, ("flat_press", "horizontal_row", "triceps_pushdown")
                            ))
                        ]} for day in days
                    ]}}
        )
        return program, "md"

    monkeypatch.setattr("service.coach_programs.generate_program_draft_pipeline", fake)


def _player_generation(db, monkeypatch):
    """Replaces the pipeline at the player service seam (self-service, no provenance)."""

    def fake(**kwargs):
        program = _program()
        kwargs["ledger"].save_training_program(program.model_dump())
        return program, "md"

    monkeypatch.setattr("service.programs.generate_program_pipeline", fake)


def _generate_draft(client, coach_headers, assignment_id, **body):
    return client.post(
        f"/coach/assignments/{assignment_id}/program-draft/generate",
        headers=coach_headers,
        json=body,
    )


def _publish(client, coach_headers, assignment_id, **body):
    generated = _generate_draft(client, coach_headers, assignment_id, **body)
    if generated.status_code != 200:
        return generated
    return client.post(
        f"/coach/assignments/{assignment_id}/program-draft/publish",
        headers=coach_headers,
    )


# --------------------------------------------------------------------------
# Publication, provenance, version, notice
# --------------------------------------------------------------------------


def test_publish_activates_immediately_with_provenance_and_notice(api, monkeypatch):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, coach_account_id, player_account_id = _assigned_player(api)
    _coach_generation(monkeypatch)

    published = _publish(
        client,
        coach_headers,
        assignment_id,
        split_id="upper_lower",
        frequency_override=3,
    )
    assert published.status_code == 200, published.text
    body = published.json()
    assert body["version"] == 1
    assert body["published_by_coach_account_id"] == coach_account_id

    active = client.get("/programs/active", headers=player_headers).json()
    assert active["version"] == 1
    assert active["published_by_coach_account_id"] == coach_account_id

    notices = client.get("/assignments/notices", headers=player_headers).json()["notices"]
    assert len(notices) == 1
    assert notices[0]["kind"] == "program_published"
    assert "version 1" in notices[0]["message"]
    assert notices[0]["message_code"] == "assignment_notice.program_published.v1"
    assert notices[0]["message_params"] == {"version": 1}
    assert notices[0]["message_fallback"] == notices[0]["message"]
    assert notices[0]["read_at"] is None
    assert notices[0]["program_change_summary"] == {
        "version": 1,
        "unchanged": False,
        "changes": [
            {"type": "day_added", "day": "Full 1"},
            {"type": "exercise_added", "day": "Full 1", "exercise": "Squat"},
            {"type": "exercise_added", "day": "Full 1", "exercise": "Bench Press"},
            {"type": "exercise_added", "day": "Full 1", "exercise": "Row"},
            {"type": "day_added", "day": "Full 2"},
            {"type": "exercise_added", "day": "Full 2", "exercise": "Squat"},
            {"type": "exercise_added", "day": "Full 2", "exercise": "Bench Press"},
            {"type": "exercise_added", "day": "Full 2", "exercise": "Row"},
            {"type": "day_added", "day": "Full 3"},
            {"type": "exercise_added", "day": "Full 3", "exercise": "Squat"},
            {"type": "exercise_added", "day": "Full 3", "exercise": "Bench Press"},
            {"type": "exercise_added", "day": "Full 3", "exercise": "Row"},
        ],
    }
    player = db.get_account(player_account_id)
    with db.open_ledger(player["ledger_id"]) as ledger:
        intent = ledger_push.pending_intents(ledger.conn)[0]
        assert (intent["event"], intent["dedupe_key"]) == (
            "program_published", f"program-published:{assignment_id}:1"
        )

    marked = client.post("/assignments/notices/read", headers=player_headers)
    assert marked.status_code == 200
    assert marked.json()["marked_read"] == 1
    assert client.get("/assignments/notices", headers=player_headers).json()["notices"][0]["read_at"] is not None


def test_program_draft_split_catalog_lists_exact_choices_for_each_frequency(api):
    client, _, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)

    response = client.get(
        f"/coach/assignments/{assignment_id}/program-draft/splits",
        headers=coach_headers,
    )

    assert response.status_code == 200, response.text
    assert {
        days: [
            (option["split_id"], option["display_name"])
            for option in options
        ]
        for days, options in response.json()["options_by_days"].items()
    } == {
        "1": [("auto", "Auto (Full Body)")],
        "2": [
            ("auto", "Auto"),
            ("full_body", "Full Body"),
            ("upper_lower", "Upper/Lower"),
            ("anterior_posterior", "Anterior / Posterior"),
        ],
        "3": [
            ("auto", "Auto"),
            ("full_body", "Full Body"),
            ("upper_lower", "Upper/Lower/Upper"),
            ("anterior_posterior", "Anterior / Posterior"),
            ("ppl", "PPL"),
            ("arnold", "Arnold"),
        ],
        "4": [
            ("auto", "Auto"),
            ("full_body", "Full Body"),
            ("upper_lower", "Upper/Lower"),
            ("anterior_posterior", "Anterior / Posterior"),
        ],
        "5": [
            ("auto", "Auto"),
            ("full_body", "Full Body"),
            ("upper_lower", "Upper/Lower ×2 + Upper"),
            ("anterior_posterior", "Anterior / Posterior"),
            ("arnold_x_ul", "Arnold × Upper/Lower"),
            ("ppl_x_ul", "PPL × UL"),
        ],
    }


def test_coach_program_draft_round_trips_structured_cardio(api):
    client, _db, _ = api
    coach_headers, _player_headers, assignment_id, _, _ = _assigned_player(api)
    draft = _one_day_draft("sq")
    draft["days"][0]["cardio"] = {
        "machine": "bike",
        "minutes": 25,
        "level": 3,
        "watts": 120,
    }

    saved = client.post(
        _program_draft_path(assignment_id), headers=coach_headers, json=draft
    )

    assert saved.status_code == 200, saved.text
    cardio = saved.json()["draft"]["days"][0]["cardio"]
    assert cardio == {
        "machine": "bike",
        "minutes": 25,
        "minutes_max": None,
        "speed_kmh": None,
        "incline_pct": None,
        "level": 3,
        "watts": 120,
        "distance_m": None,
    }
    published = client.post(
        f"/coach/assignments/{assignment_id}/program-draft/publish",
        headers=coach_headers,
    )
    assert published.status_code == 200, published.text
    active = client.get("/programs/active", headers=_player_headers).json()
    assert active["days"][0]["cardio"]["machine"] == "bike"
    assert active["days"][0]["cardio"]["minutes"] == 25


def test_set_groups_survive_coach_publish_and_are_returned_in_logger_prescription(api):
    client, _db, _ = api
    coach_headers, player_headers, assignment_id, _, _ = _assigned_player(api)
    draft = _one_day_draft(
        "sq",
        set_groups=[
            {"sets": 3, "reps_min": 5, "reps_max": 8, "target_rir": 2},
            {"sets": 2, "reps_min": 10, "reps_max": 12, "target_rir": 1,
             "load": {"kind": "pct_of_first_group", "value": 80},
             "amrap_last_set": True},
        ],
    )
    saved = client.post(
        _program_draft_path(assignment_id), headers=coach_headers, json=draft
    )
    assert saved.status_code == 200, saved.text
    draft["days"][0]["exercises"][0]["set_groups"][1]["target_rir"] = 1.5
    edited = client.put(
        _program_draft_path(assignment_id), headers=coach_headers, json=draft
    )
    assert edited.status_code == 200, edited.text
    published = client.post(
        f"/coach/assignments/{assignment_id}/program-draft/publish",
        headers=coach_headers,
    )
    assert published.status_code == 200, published.text

    active = client.get("/programs/active", headers=player_headers).json()
    exercise = active["days"][0]["exercises"][0]
    assert [group["sets"] for group in exercise["set_groups"]] == [3, 2]
    prescription = client.get(
        "/workouts/prescription", params={"day_order": 1}, headers=player_headers
    )
    assert prescription.status_code == 200, prescription.text
    target = next(row for row in prescription.json()["targets"] if row["exercise_id"] == "sq")
    assert target["effective_sets"] == 5
    assert target["set_groups"][1]["amrap_last_set"] is True

    baseline = client.post(
        "/workouts/sessions", headers=player_headers,
        json={"day_order": 1, "readiness": 4, "sets": [{
            "exercise": exercise, "sets": [{"weight_kg": 30, "reps": 4, "rpe": 8}],
        }]},
    )
    assert baseline.status_code == 201, baseline.text

    logged = client.post(
        "/workouts/sessions",
        headers=player_headers,
        json={
            "day_order": 1,
            "readiness": 4,
            "sets": [{
                "exercise": exercise,
                "sets": [
                    {"weight_kg": 40, "reps": 5, "rpe": 8},
                    {"weight_kg": 40, "reps": 5, "rpe": 8},
                    {"weight_kg": 40, "reps": 5, "rpe": 8},
                    {"weight_kg": 80, "reps": 10, "rpe": 9},
                    {"weight_kg": 80, "reps": 14, "rpe": 10},
                ],
            }],
        },
    )
    assert logged.status_code == 201, logged.text
    assert logged.json()["total_working_sets"] == 5
    personal_records = client.get("/dashboard/personal-records", headers=player_headers)
    assert personal_records.status_code == 200, personal_records.text
    assert any(
        row["exercise_id"] == "sq" and row["record_type"] == "max_weight" and row["value"] == 80
        for row in logged.json()["new_prs"]
    ), logged.json()


def test_generate_draft_rejects_split_invalid_for_frequency_without_writes(api, monkeypatch):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, _, player_account_id = _assigned_player(api)
    pipeline = MagicMock()
    monkeypatch.setattr("service.coach_programs.generate_program_draft_pipeline", pipeline)

    rejected = _generate_draft(
        client,
        coach_headers,
        assignment_id,
        split_id="ppl",
        rep_preference_override="high",
        frequency_override=2,
    )

    assert rejected.status_code == 422
    assert "not available" in rejected.json()["detail"]
    pipeline.assert_not_called()
    free_text = _generate_draft(
        client,
        coach_headers,
        assignment_id,
        user_split_override="Upper/Lower",
        frequency_override=3,
    )
    assert free_text.status_code == 422
    pipeline.assert_not_called()
    assert client.get(
        f"/coach/assignments/{assignment_id}/program-draft", headers=coach_headers
    ).status_code == 404
    assert client.get("/programs/active", headers=player_headers).json() is None
    player = db.get_account(player_account_id)
    with db.open_ledger(player["ledger_id"]) as ledger:
        assert ledger.conn.execute("SELECT COUNT(*) FROM training_programs").fetchone()[0] == 0
    assert client.get("/assignments/notices", headers=player_headers).json()["notices"] == []
def test_coach_can_publish_and_read_a_multiweek_program(api):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, _coach_id, _player_id = _assigned_player(api)
    draft_path = _program_draft_path(assignment_id)
    week_one_day = _one_day_draft()["days"][0]
    week_two_day = copy.deepcopy(week_one_day)
    week_two_day["day_name"] = "Full A Build"
    week_two_day["exercises"][0]["target_sets"] = 4
    draft = {
        "program_name": "Two-week block",
        "split_type": "Full Body",
        "weekly_frequency": 1,
        "instructions": "",
        "days": [],
        "weeks": [
            {"week_name": "Base", "week_order": 1, "days": [week_one_day]},
            {"week_name": "Build", "week_order": 2, "days": [week_two_day]},
        ],
    }

    saved = client.post(draft_path, headers=coach_headers, json=draft)
    assert saved.status_code == 200, saved.text
    published = client.post(f"{draft_path}/publish", headers=coach_headers)
    assert published.status_code == 200, published.text
    assert [week["week_name"] for week in published.json()["weeks"]] == ["Base", "Build"]
    assert [day["week_order"] for day in published.json()["days"]] == [1, 2]

    active = client.get("/programs/active", headers=player_headers)
    assert active.status_code == 200, active.text
    assert (active.json()["current_week"], active.json()["week_count"]) == (1, 2)
    assert active.json()["weeks"][1]["days"][0]["exercises"][0]["target_sets"] == 4
    db.switch_user("p1")
    assert [week.week_name for week in db.ledger.get_active_program().weeks] == [
        "Base",
        "Build",
    ]


def test_publish_notice_summarizes_previous_automatic_program(api):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, _, player_account_id = _assigned_player(api)
    _seed_complete_active_program(db, player_account_id)
    db.catalog_conn.execute(
        "INSERT OR REPLACE INTO exercise_display_names (exercise_id, display_name) VALUES (?, ?)",
        ("bp", "Display Bench Press"),
    )
    db.catalog_conn.execute(
        "INSERT OR REPLACE INTO exercise_display_names (exercise_id, display_name) VALUES (?, ?)",
        ("sq", "Safety Bar Squat"),
    )
    db.catalog_conn.commit()
    draft_path = _program_draft_path(assignment_id)
    copied = client.post(f"{draft_path}/copy-active", headers=coach_headers)
    assert copied.status_code == 200, copied.text
    draft = copied.json()["draft"]
    upper_day = draft["days"][0]
    upper_day["day_name"] = "Upper 1"
    upper_exercise = upper_day["exercises"][0]
    upper_exercise.update(
        {
            "exercise_id": "sq",
            "target_sets": 5,
            "target_reps_min": 5,
            "target_reps_max": 7,
            "target_rir": 2,
            "rest_seconds": 180,
            "warmup_sets": 4,
        }
    )
    upper_exercise["set_groups"] = [{
        **upper_exercise["set_groups"][0], "sets": 5,
        "reps_min": 5, "reps_max": 7, "target_rir": 2,
    }]
    draft["days"] = [upper_day]
    draft["weekly_frequency"] = 1
    updated = client.put(draft_path, headers=coach_headers, json=draft)
    assert updated.status_code == 200, updated.text

    published = client.post(f"{draft_path}/publish", headers=coach_headers)
    assert published.status_code == 200, published.text
    notice = client.get("/assignments/notices", headers=player_headers).json()["notices"][0]
    summary = notice["program_change_summary"]

    assert notice["kind"] == "program_published"
    assert summary["unchanged"] is False
    assert {change["type"] for change in summary["changes"]} >= {
        "day_renamed",
        "day_removed",
        "exercise_replaced",
        "prescription_changed",
    }
    replacement = next(
        change
        for change in summary["changes"]
        if change["type"] == "exercise_replaced"
    )
    assert replacement["before"] == "Display Bench Press"
    assert replacement["after"] == "Safety Bar Squat"
    prescription = next(
        change for change in summary["changes"] if change["type"] == "prescription_changed"
    )
    assert prescription["fields"] == {
        "sets": {"before": 4, "after": 5},
        "warmup_sets": {"before": 3, "after": 4},
        "reps": {"before": "6–8", "after": "5–7"},
        "rir": {"before": 1.5, "after": 2},
        "rest_seconds": {"before": 150, "after": 180},
    }


def test_player_dismisses_only_own_program_summary_without_marking_notices_read(api):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, _, player_account_id = _assigned_player(api)
    draft_path = _program_draft_path(assignment_id)
    assert client.post(draft_path, headers=coach_headers, json=_one_day_draft()).status_code == 200
    published = client.post(f"{draft_path}/publish", headers=coach_headers)
    assert published.status_code == 200, published.text
    own_summary = client.get("/assignments/notices", headers=player_headers).json()["notices"][0]
    own_other_notice_id = db.create_assignment_notice(
        player_account_id,
        assignment_id,
        "program_request",
        "Your program change request was received.",
        "2026-10-05T10:01:00Z",
    )

    invite_token = client.post("/coach/assignments/invites", headers=coach_headers).json()["token"]
    foreign_player = _register(client, "p2")
    foreign_player_headers = _authed(foreign_player["access_token"])
    redeemed = client.post(
        "/assignments/invites/redeem",
        headers=foreign_player_headers,
        json={"token": invite_token, "consent": True},
    )
    assert redeemed.status_code == 200, redeemed.text
    foreign_player_account_id = db.get_active_account_by_username("p2")["account_id"]
    foreign_assignment_id = redeemed.json()["assignment"]["assignment_id"]
    foreign_summary_id = db.create_assignment_notice_record(
        AssignmentNoticeRecord(
            account_id=foreign_player_account_id,
            assignment_id=foreign_assignment_id,
            kind="program_published",
            message="Your coach published a program.",
            created_at="2026-10-05T10:02:00Z",
            program_change_summary={"version": 1, "unchanged": False, "changes": []},
        )
    )

    dismissed = client.post(
        f"/assignments/notices/{own_summary['notice_id']}/dismiss-summary",
        headers=player_headers,
    )
    foreign_dismissal = client.post(
        f"/assignments/notices/{foreign_summary_id}/dismiss-summary",
        headers=player_headers,
    )

    assert dismissed.status_code == 200, dismissed.text
    assert dismissed.json() == {"dismissed": True}
    assert foreign_dismissal.status_code == 404
    assert foreign_dismissal.json()["detail"] == "Notice not found."
    own_notices = {
        notice["notice_id"]: notice
        for notice in client.get("/assignments/notices", headers=player_headers).json()["notices"]
    }
    foreign_notice = db.list_assignment_notices(foreign_player_account_id)[0]
    assert own_notices[own_summary["notice_id"]]["summary_dismissed_at"] is not None
    assert own_notices[own_summary["notice_id"]]["read_at"] is None
    assert own_notices[own_other_notice_id]["read_at"] is None
    assert foreign_notice["summary_dismissed_at"] is None
    assert foreign_notice["read_at"] is None


def test_approving_active_program_publishes_next_version_and_keeps_workouts(api, recording_analytics):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, coach_account_id, player_account_id = _assigned_player(api)
    _seed_complete_active_program(db, player_account_id)
    initial = client.get(
        f"/coach/assignments/{assignment_id}/program", headers=coach_headers
    ).json()["program"]
    initial = _without_coach_program_labels(initial)
    draft_path = _program_draft_path(assignment_id)
    existing_draft = client.post(
        draft_path, headers=coach_headers, json=_one_day_draft("row")
    ).json()["draft"]

    committed = client.post(
        "/workouts/sessions",
        headers=player_headers,
        json={
            "day_order": 1,
            "readiness": 4,
            "session_notes": "Completed before the new version.",
            "sets": [
                {
                    "exercise": {
                        "exercise_id": "bp",
                        "exercise_name": "Bench Press",
                        "target_sets": 4,
                        "target_reps_min": 6,
                        "target_reps_max": 8,
                        "target_rpe": 8.5,
                        "rest_seconds": 150,
                        "notes": "Pause on the chest.",
                    },
                    "sets": [{"weight_kg": 60, "reps": 6, "rpe": 8}],
                }
            ],
        },
    )
    assert committed.status_code == 201, committed.text
    player = db.get_account(player_account_id)
    with db.open_ledger(player["ledger_id"]) as ledger:
        workouts_before = [
            tuple(row)
            for row in ledger.conn.execute("SELECT * FROM workout_sessions ORDER BY id")
        ]
        sets_before = [
            tuple(row)
            for row in ledger.conn.execute("SELECT * FROM workout_sets ORDER BY id")
        ]

    published = client.post(
        f"/coach/assignments/{assignment_id}/program/approve",
        headers=coach_headers,
        json={"expected_active_version": initial["version"]},
    )

    assert published.status_code == 200, published.text
    assert published.json()["version"] == 2
    assert published.json()["published_by_coach_account_id"] == coach_account_id
    for field in ("program_name", "split_type", "weekly_frequency", "instructions", "days"):
        assert published.json()[field] == initial[field]
    notices = client.get("/assignments/notices", headers=player_headers).json()["notices"]
    assert notices[0]["program_change_summary"] == {
        "version": 1,
        "unchanged": True,
        "changes": [],
    }
    assert client.get("/programs/active", headers=player_headers).json()["version"] == 2
    assert client.get(draft_path, headers=coach_headers).json()["draft"] == existing_draft
    refused = client.post("/programs/generate", headers=player_headers, json={})
    assert refused.status_code == 403
    assert refused.json()["detail"] == programs_service.COACH_CONTROLLED_ERROR

    republished = client.post(
        f"/coach/assignments/{assignment_id}/program/approve",
        headers=coach_headers,
        json={"expected_active_version": 2},
    )
    assert republished.status_code == 200, republished.text
    assert republished.json()["version"] == 3
    assert republished.json()["published_by_coach_account_id"] == coach_account_id
    assert client.get(draft_path, headers=coach_headers).json()["draft"] == existing_draft

    with db.open_ledger(player["ledger_id"]) as ledger:
        assert [
            tuple(row)
            for row in ledger.conn.execute("SELECT * FROM workout_sessions ORDER BY id")
        ] == workouts_before
        assert [
            tuple(row)
            for row in ledger.conn.execute("SELECT * FROM workout_sets ORDER BY id")
        ] == sets_before
    events = [
        event for event in recording_analytics.events
        if event["event"] == "coach_program_published"
    ]
    assert len(events) == 2
    assert all(event["properties"]["is_coaching_action"] for event in events)


def test_approve_active_program_rejects_stale_version_without_changes(api, recording_analytics):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, _, player_account_id = _assigned_player(api)
    _seed_complete_active_program(db, player_account_id)
    substitution = client.post(
        "/programs/active/substitutions",
        headers=player_headers,
        json={
            "day_name": "Upper A",
            "exercise_id": "bp",
            "replacement_exercise_id": "row",
            "expected_active_version": 1,
        },
    )
    assert substitution.status_code == 200, substitution.text
    draft_path = _program_draft_path(assignment_id)
    draft = client.post(draft_path, headers=coach_headers, json=_one_day_draft()).json()["draft"]
    player = db.get_account(player_account_id)

    refused = client.post(
        f"/coach/assignments/{assignment_id}/program/approve",
        headers=coach_headers,
        json={"expected_active_version": 1},
    )

    assert refused.status_code == 409
    refused_body = refused.json()
    assert refused_body["error"] == "program_version_mismatch"
    assert refused_body["active_version"] == 2
    assert refused_body["message_code"] == "workout.program_version_mismatch.v1"
    assert client.get(draft_path, headers=coach_headers).json()["draft"] == draft
    with db.open_ledger(player["ledger_id"]) as ledger:
        assert [row[0] for row in ledger.conn.execute(
            "SELECT version FROM training_programs ORDER BY version"
        )] == [1, 2]
    assert client.get("/assignments/notices", headers=player_headers).json()["notices"] == []
    assert not [event for event in recording_analytics.events if event["event"] == "coach_program_published"]


def test_new_coach_draft_restarts_position_and_active_approval_carries_it(api, monkeypatch):
    client, db, _ = api
    coach_headers, _, assignment_id, coach_account_id, _ = _assigned_player(api)
    _coach_generation(monkeypatch)
    initial = _publish(
        client,
        coach_headers,
        assignment_id,
        split_id="upper_lower",
        frequency_override=3,
    )
    assert initial.status_code == 200, initial.text

    db.switch_user("p1")
    existing = _three_week_program_data(db.ledger.get_active_program().model_dump())
    db.ledger.save_training_program(
        existing, published_by_coach_account_id=coach_account_id
    )
    active = db.ledger.get_active_program()
    _record_week_two_day_three(db.ledger, active.version, "before-coach-draft")
    position = db.ledger.get_program_position(active)
    assert (position.current_week, position.next_day_order) == (2, 3)

    draft = _one_day_draft()
    template = draft["days"][0]
    weeks = []
    for week_order, week_name in enumerate(("Base", "Build", "Peak"), start=1):
        week_days = []
        for day_order in range(1, 4):
            day = copy.deepcopy(template)
            day.update(
                day_name=f"Full {day_order}",
                day_order=day_order,
                week_order=week_order,
            )
            week_days.append(day)
        weeks.append(
            {"week_name": week_name, "week_order": week_order, "days": week_days}
        )
    draft.update(
        weekly_frequency=3,
        weeks=weeks,
        days=[day for week in weeks for day in week["days"]],
    )
    draft_path = _program_draft_path(assignment_id)
    saved = client.post(draft_path, headers=coach_headers, json=draft)
    assert saved.status_code == 200, saved.text
    published = client.post(f"{draft_path}/publish", headers=coach_headers)
    assert published.status_code == 200, published.text

    db.switch_user("p1")
    active = db.ledger.get_active_program()
    position = db.ledger.get_program_position(active)
    assert (position.current_week, position.next_day_order) == (1, 1)

    _record_week_two_day_three(db.ledger, active.version, "before-active-approval")
    position = db.ledger.get_program_position(active)
    assert (position.current_week, position.next_day_order) == (2, 3)
    approved = client.post(
        f"/coach/assignments/{assignment_id}/program/approve",
        headers=coach_headers,
        json={"expected_active_version": active.version},
    )
    assert approved.status_code == 200, approved.text

    db.switch_user("p1")
    active = db.ledger.get_active_program()
    position = db.ledger.get_program_position(active)
    assert (position.current_week, position.next_day_order) == (2, 3)


def test_approve_invalid_active_program_returns_issues_without_changes(api, recording_analytics):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, _, player_account_id = _assigned_player(api)
    _seed_complete_active_program(db, player_account_id)
    player = db.get_account(player_account_id)
    with db.open_ledger(player["ledger_id"]) as ledger:
        invalid_program = ledger.get_active_program().model_dump()
        invalid_program["days"][0]["exercises"][0]["exercise_id"] = "missing-exercise"
        ledger.save_training_program(invalid_program)
        active_before = ledger.get_active_program()
        versions_before = [
            row[0]
            for row in ledger.conn.execute(
                "SELECT version FROM training_programs ORDER BY version"
            )
        ]

    draft_path = _program_draft_path(assignment_id)
    existing_draft = client.post(
        draft_path, headers=coach_headers, json=_one_day_draft("row")
    ).json()["draft"]
    response = client.post(
        f"/coach/assignments/{assignment_id}/program/approve",
        headers=coach_headers,
        json={"expected_active_version": active_before.version},
    )

    assert response.status_code == 400
    issues = response.json()["detail"]["errors"]
    assert issues[0]["code"] == "unknown_exercise"
    assert issues[0]["location"] == {
        "day_index": 0,
        "exercise_index": 0,
        "field": "exercise_id",
    }
    with db.open_ledger(player["ledger_id"]) as ledger:
        assert ledger.get_active_program().version == active_before.version
        assert [
            row[0]
            for row in ledger.conn.execute(
                "SELECT version FROM training_programs ORDER BY version"
            )
        ] == versions_before
    notices = client.get("/assignments/notices", headers=player_headers).json()["notices"]
    assert not [notice for notice in notices if notice["kind"] == "program_published"]
    assert client.get(draft_path, headers=coach_headers).json()["draft"] == existing_draft
    assert not [event for event in recording_analytics.events if event["event"] == "coach_program_published"]


def test_approve_active_program_without_program_returns_not_found(api):
    client, _, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)

    response = client.post(
        f"/coach/assignments/{assignment_id}/program/approve",
        headers=coach_headers,
        json={"expected_active_version": 1},
    )

    assert response.status_code == 404


def test_approve_active_program_denies_foreign_unknown_and_ended_assignments_identically(api):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, _, _ = _assigned_player(api)
    other_headers = _make_coach(client, db, "other")
    path = f"/coach/assignments/{assignment_id}/program/approve"
    body = {"expected_active_version": 1}

    foreign = client.post(path, headers=other_headers, json=body)
    unknown = client.post(
        "/coach/assignments/missing/program/approve", headers=other_headers, json=body
    )
    assert client.post("/assignments/me/end", headers=player_headers).status_code == 200
    ended = client.post(path, headers=coach_headers, json=body)

    assert [response.status_code for response in (foreign, unknown, ended)] == [403, 403, 403]
    assert foreign.json() == unknown.json() == ended.json()


def test_second_publish_increments_version_and_keeps_first_stable(api, monkeypatch):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, coach_account_id, _ = _assigned_player(api)
    _coach_generation(monkeypatch)

    assert _publish(client, coach_headers, assignment_id).json()["version"] == 1
    assert _publish(client, coach_headers, assignment_id).json()["version"] == 2

    assert client.get("/programs/active", headers=player_headers).json()["version"] == 2

    db.switch_user("p1")
    rows = db.conn.execute(
        "SELECT version, published_by_coach_account_id, continues_block FROM training_programs ORDER BY version ASC"
    ).fetchall()
    assert [int(row[0]) for row in rows] == [1, 2]
    assert all(row[1] == coach_account_id for row in rows)
    # The same exercises again are an edit, so the Training block goes on (#1287).
    assert [row[2] for row in rows] == [0, 1]


def test_generate_draft_preserves_active_program_profile_and_authority(api, monkeypatch):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, coach_account_id, player_account_id = _assigned_player(api)
    _coach_generation(monkeypatch)
    player = db.get_account(player_account_id)
    with db.open_ledger(player["ledger_id"]) as ledger:
        ledger.save_training_program(_program().model_dump())
        original = ledger.get_active_program()
        original_profile = ledger.get_player_profile()

    response = _generate_draft(
        client,
        coach_headers,
        assignment_id,
        split_id="auto",
        frequency_override=2,
        rep_preference_override="high",
        cardio_days=1,
        cardio_minutes=25,
        cardio_type="custom",
        cardio_custom_note="Cycle only if comfortable. ",
    )

    assert response.status_code == 200, response.text
    draft = response.json()["draft"]
    assert draft["weekly_frequency"] == 2
    assert draft["generation_options"] == {
        "days": 2,
        "split_id": "auto",
        "rep_preference": "high",
        "cardio_days": 1,
        "cardio_minutes": 25,
        "cardio_type": "custom",
        "cardio_custom_note": "Cycle only if comfortable. ",
    }
    assert draft["days"][0]["exercises"][0]["notes"] is None
    assert client.get("/programs/active", headers=player_headers).json()["version"] == original.version
    with db.open_ledger(player["ledger_id"]) as ledger:
        assert ledger.get_active_program().model_dump() == original.model_dump()
        assert ledger.get_player_profile() == original_profile
        assert ledger.get_program_draft(assignment_id)["draft"]["weekly_frequency"] == 2
        assert db.get_active_assignment_for_player(player_account_id)["coach_account_id"] == coach_account_id
        assert ledger.get_program_draft(assignment_id)["draft"]["days"][0]["exercises"][0]["target_rir"] == 1.0


def test_generate_draft_rejects_cardio_days_above_training_frequency(api):
    client, _, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)

    response = _generate_draft(
        client,
        coach_headers,
        assignment_id,
        split_id="auto",
        frequency_override=2,
        cardio_days=3,
        cardio_type="steady",
    )

    assert response.status_code == 422
    assert "Cardio days cannot exceed training days" in response.json()["detail"]


def test_generated_draft_can_be_edited_and_published(api, monkeypatch):
    client, _, _ = api
    coach_headers, player_headers, assignment_id, _, _ = _assigned_player(api)
    _coach_generation(monkeypatch)

    generated = _generate_draft(
        client,
        coach_headers,
        assignment_id,
        split_id="upper_lower",
        frequency_override=3,
        rep_preference_override="low",
    )
    assert generated.status_code == 200, generated.text
    assert client.get("/programs/active", headers=player_headers).json() is None

    draft = generated.json()["draft"]
    assert draft["generation_options"] == {
        "days": 3,
        "split_id": "upper_lower",
        "rep_preference": "low",
        "cardio_days": 0,
        "cardio_minutes": 20,
        "cardio_type": "none",
        "cardio_custom_note": None,
    }
    draft["days"][0]["day_name"] = "Coach edited day"
    saved = client.put(
        _program_draft_path(assignment_id),
        headers=coach_headers,
        json=draft,
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["draft"]["generation_options"] == draft["generation_options"]
    assert client.get("/programs/active", headers=player_headers).json() is None

    published = client.post(
        f"{_program_draft_path(assignment_id)}/publish",
        headers=coach_headers,
    )
    assert published.status_code == 200, published.text
    assert published.json()["version"] == 1
    assert published.json()["days"][0]["day_name"] == "Coach edited day"


def test_coach_edits_generated_draft_marks_changed_and_preserves_other_reasons(api, monkeypatch):
    client, db, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)
    _coach_generation(monkeypatch)
    generated = _generate_draft(client, coach_headers, assignment_id, split_id="upper_lower", frequency_override=3)
    assert generated.status_code == 200, generated.text
    draft = generated.json()["draft"]
    rationale = draft["program_rationale"]
    first_day = draft["days"][0]
    assert len(first_day["exercises"]) >= 2
    changed_id = first_day["exercises"][0]["exercise_id"]
    untouched_id = first_day["exercises"][1]["exercise_id"]
    original_reason = next(row for row in rationale["days"][0]["exercises"] if row["exercise_id"] == untouched_id)["rationale"]
    assert original_reason["prescription"]["rir"]["params"]["target_rir"] is not None
    first_day["exercises"][0]["notes"] = "Coach changed this exercise note."
    saved = client.put(_program_draft_path(assignment_id), headers=coach_headers, json=draft)
    assert saved.status_code == 200, saved.text
    published = client.post(f"{_program_draft_path(assignment_id)}/publish", headers=coach_headers)
    assert published.status_code == 200, published.text
    result = published.json()["program_rationale"]["days"][0]["exercises"]
    by_id = {row["exercise_id"]: row for row in result}
    assert by_id[changed_id]["changes"][0]["code"] == "change.coach_edit"
    assert by_id[untouched_id]["rationale"] == original_reason
    assert by_id[untouched_id].get("changes", []) == []


def test_publishing_draft_without_rationale_does_not_create_one(api):
    client, _, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)
    path = _program_draft_path(assignment_id)
    created = client.post(path, headers=coach_headers, json=_one_day_draft())
    assert created.status_code == 200, created.text
    published = client.post(f"{path}/publish", headers=coach_headers)
    assert published.status_code == 200, published.text
    assert published.json()["program_rationale"] is None


def test_single_week_publish_preserves_frequency_and_day_orders(api, monkeypatch):
    client, _, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)
    _coach_generation(monkeypatch)
    generated = _generate_draft(
        client, coach_headers, assignment_id, frequency_override=2
    )
    assert generated.status_code == 200, generated.text
    draft = generated.json()["draft"]
    draft["weekly_frequency"] = 1
    draft["days"][1]["day_order"] = 3
    saved = client.put(
        _program_draft_path(assignment_id), headers=coach_headers, json=draft
    )
    assert saved.status_code == 200, saved.text

    published = client.post(
        f"{_program_draft_path(assignment_id)}/publish", headers=coach_headers
    )

    assert published.status_code == 200, published.text
    assert published.json()["weekly_frequency"] == 1
    assert [day["day_order"] for day in published.json()["days"]] == [1, 3]


def test_generate_draft_requires_confirmation_to_replace_existing_draft(api, monkeypatch):
    client, db, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)
    _coach_generation(monkeypatch)
    path = _program_draft_path(assignment_id)
    original = _one_day_draft()
    assert client.post(path, headers=coach_headers, json=original).status_code == 200

    refused = _generate_draft(
        client, coach_headers, assignment_id, split_id="auto", frequency_override=2
    )

    assert refused.status_code == 409
    untouched = client.get(path, headers=coach_headers).json()["draft"]
    assert untouched["program_name"] == original["program_name"]
    assert untouched["days"][0]["exercises"][0]["exercise_id"] == "sq"
    assert untouched["days"][0]["exercises"][0]["target_sets"] == 3

    replaced = client.post(
        f"{path}/generate?replace=true",
        headers=coach_headers,
        json={"split_id": "auto", "frequency_override": 2},
    )

    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["draft"]["program_name"] == "Coach Plan"
    assert client.get(path, headers=coach_headers).json()["draft"]["program_name"] == "Coach Plan"


def test_old_direct_publish_route_is_removed(api):
    client, _, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)

    response = client.post(f"/coach/assignments/{assignment_id}/program", headers=coach_headers, json={})

    assert response.status_code == 405


def _program_draft_path(assignment_id):
    return f"/coach/assignments/{assignment_id}/program-draft"


def _seed_complete_active_program(db, player_account_id):
    old_coach_exercise = db.create_coach_exercise(
        "previous-coach",
        CoachExerciseCreate(
            "Pin Squat",
            body_part="Quads",
            equipment="Barbell",
            note="Pause on the pins.",
            video_url="https://example.com/pin-squat",
        ),
    )
    program = PersistedProgramSchema.model_validate(
        {
            "program_name": "Strength and conditioning",
            "split_type": "Upper/Lower",
            "weekly_frequency": 2,
            "instructions": "Leave one rep in reserve.",
            "days": [
                {
                    "day_name": "Upper A",
                    "day_order": 1,
                    "warmup_exercises": [
                        {
                            "exercise_id": "row",
                            "equipment": "Cable",
                            "exercise_name": "Light cable row",
                            "sets": 2,
                            "reps": 12,
                            "rest_seconds": 30,
                            "notes": "Keep this easy.",
                            "image_path": "warmup.png",
                            "gif_path": "warmup.gif",
                        }
                    ],
                    "exercises": [
                        {
                            "exercise_id": "bp",
                            "exercise_name": "Bench Press",
                            "target_sets": 4,
                            "target_reps_min": 6,
                            "target_reps_max": 8,
                            "target_rpe": 8.5,
                            "rest_seconds": 150,
                            "warmup_sets": 3,
                            "tempo": "3-1-1",
                            "notes": "Pause on the chest.",
                            "slot_key": "horizontal_press",
                            "suggested_substitutes": [
                                {"exercise_id": "sq", "exercise_name": "Squat"}
                            ],
                        }
                    ],
                    "cardio": "Cycle for 10 minutes.",
                },
                {
                    "day_name": "Lower A",
                    "day_order": 2,
                    "exercises": [
                        {
                            "exercise_id": old_coach_exercise["id"],
                            "exercise_name": old_coach_exercise["name"],
                            "target_sets": 3,
                            "target_reps_min": 5,
                            "target_reps_max": 8,
                            "target_rpe": 8.0,
                            "rest_seconds": 180,
                            "warmup_sets": 2,
                            "notes": "Control the descent.",
                        }
                    ],
                },
            ],
        }
    )
    player = db.get_account(player_account_id)
    with db.open_ledger(player["ledger_id"]) as ledger:
        ledger.save_training_program(program.model_dump())


def _one_day_draft(exercise_id="sq", **exercise_fields):
    exercise = {
        "exercise_id": exercise_id,
        "target_sets": 3,
        "target_reps_min": 6,
        "target_reps_max": 8,
        "target_rir": 2,
        **exercise_fields,
    }
    return {
        "program_name": "Handwritten plan",
        "split_type": "Full Body",
        "weekly_frequency": 1,
        "instructions": "Keep the reps controlled.",
        "days": [{"day_name": "Full A", "day_order": 1, "exercises": [exercise]}],
    }


def _three_week_program_data(program_data):
    program = copy.deepcopy(program_data)
    for key in ("id", "version", "created_at"):
        program.pop(key, None)
    template_days = program["days"]
    weeks = []
    for week_order, week_name in enumerate(("Base", "Build", "Peak"), start=1):
        days = []
        for day_order, template in enumerate(template_days, start=1):
            day = copy.deepcopy(template)
            day.pop("id", None)
            day.update(day_order=day_order, week_order=week_order)
            for exercise in day.get("exercises", []):
                exercise.pop("id", None)
            days.append(day)
        weeks.append({"week_name": week_name, "week_order": week_order, "days": days})
    program["weekly_frequency"] = len(template_days)
    program["weeks"] = weeks
    program["days"] = [day for week in weeks for day in week["days"]]
    return program


def _record_week_two_day_three(ledger, version, prefix):
    for index, (week_order, day_order) in enumerate(
        ((1, 1), (1, 2), (1, 3), (2, 1), (2, 2)),
        start=1,
    ):
        session_date = f"2026-10-{index:02}"
        ledger.log_workout_session(
            f"{prefix}-{index}",
            session_date,
            f"Full {day_order}",
            f"{session_date}T10:00:00+00:00",
            f"{session_date}T11:00:00+00:00",
            program_version=version,
            program_week_order=week_order,
            program_day_order=day_order,
        )


def _create_substitution_request(client, player_headers, exercise_id="sq"):
    response = client.post(
        "/assignments/me/program-requests",
        headers=player_headers,
        json={
            "kind": "exercise_substitution",
            "day_name": "Full A",
            "exercise_id": exercise_id,
            "replacement_exercise_id": "bp",
            "reason": "Please change this exercise.",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_publish_resolves_selected_requests_with_player_language_notice_and_analytics(
    api, recording_analytics
):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, coach_account_id, player_account_id = _assigned_player(api)
    path = _program_draft_path(assignment_id)
    assert client.post(path, headers=coach_headers, json=_one_day_draft()).status_code == 200
    first_publish = client.post(f"{path}/publish", headers=coach_headers)
    assert first_publish.status_code == 200, first_publish.text
    first = _create_substitution_request(client, player_headers)
    second = _create_substitution_request(client, player_headers)
    assert db.set_account_display_language(player_account_id, "ar")
    assert client.post(path, headers=coach_headers, json=_one_day_draft("row")).status_code == 200
    events_before = len(recording_analytics.events)

    published = client.post(
        f"{path}/publish",
        headers=coach_headers,
        json={"resolve_request_ids": [first["request_id"], second["request_id"]]},
    )

    assert published.status_code == 200, published.text
    assert published.json()["version"] == 2
    assert set(published.json()["resolved_request_ids"]) == {
        first["request_id"],
        second["request_id"],
    }
    requests = client.get(
        f"/coach/assignments/{assignment_id}/program-requests", headers=coach_headers
    ).json()["requests"]
    resolved = {row["request_id"]: row for row in requests}
    addressed = "تمت معالجة طلبك في البرنامج التدريبي الجديد (الإصدار 2)"
    assert resolved[first["request_id"]]["status"] == "applied"
    assert resolved[second["request_id"]]["status"] == "applied"
    assert resolved[first["request_id"]]["response"] == addressed
    assert resolved[first["request_id"]]["resolved_by"] == coach_account_id
    assert resolved[first["request_id"]]["exercise_name"] == "Squat"
    notices = [
        row for row in client.get("/assignments/notices", headers=player_headers).json()["notices"]
        if row["kind"] == "program_request"
    ]
    assert len(notices) == 2
    assert all(row["message"] == addressed for row in notices)
    assert all(
        row["message_code"] == "assignment_notice.program_request_applied.v1"
        and row["message_params"] == {
            "version": 2,
            "in_published_program": True,
        }
        and row["message_fallback"] == "Addressed in your new program (version 2)"
        for row in notices
    )
    with db.catalog_locked() as connection:
        reply_events = list(connection.execute(
            "SELECT account_id, dedupe_key, notification_type FROM push_events "
            "WHERE dedupe_key IN (?, ?)",
            (f"program-request-reply:{first['request_id']}",
             f"program-request-reply:{second['request_id']}"),
        ))
    assert {(row[0], row[1], row[2]) for row in reply_events} == {
        (player_account_id, f"program-request-reply:{first['request_id']}", "coach_updates"),
        (player_account_id, f"program-request-reply:{second['request_id']}", "coach_updates"),
    }
    new_events = recording_analytics.events[events_before:]
    assert len([row for row in new_events if row["event"] == "program_request_resolved"]) == 2
    assert all(
        row["distinct_id"] == coach_account_id
        and row["properties"]["is_coaching_action"] is True
        and row["properties"]["outcome"] == "applied"
        for row in new_events
        if row["event"] == "program_request_resolved"
    )
    assert len([row for row in new_events if row["event"] == "coach_program_published"]) == 1
    assert db.get_account(player_account_id)["display_language"] == "ar"


def test_publish_leaves_unticked_request_open(api):
    client, _, _ = api
    coach_headers, player_headers, assignment_id, _, _ = _assigned_player(api)
    path = _program_draft_path(assignment_id)
    assert client.post(path, headers=coach_headers, json=_one_day_draft()).status_code == 200
    assert client.post(f"{path}/publish", headers=coach_headers).status_code == 200
    selected = _create_substitution_request(client, player_headers)
    unticked = _create_substitution_request(client, player_headers)
    assert client.post(path, headers=coach_headers, json=_one_day_draft("row")).status_code == 200

    published = client.post(
        f"{path}/publish",
        headers=coach_headers,
        json={"resolve_request_ids": [selected["request_id"]]},
    )

    assert published.status_code == 200, published.text
    rows = client.get(
        f"/coach/assignments/{assignment_id}/program-requests", headers=coach_headers
    ).json()["requests"]
    states = {row["request_id"]: row["status"] for row in rows}
    assert states[selected["request_id"]] == "applied"
    assert states[unticked["request_id"]] == "pending"


def test_failed_approval_does_not_resolve_selected_requests(api):
    client, _, _ = api
    coach_headers, player_headers, assignment_id, _, _ = _assigned_player(api)
    path = _program_draft_path(assignment_id)
    assert client.post(path, headers=coach_headers, json=_one_day_draft()).status_code == 200
    assert client.post(f"{path}/publish", headers=coach_headers).status_code == 200
    request = _create_substitution_request(client, player_headers)

    failed = client.post(
        f"/coach/assignments/{assignment_id}/program/approve",
        headers=coach_headers,
        json={"expected_active_version": 999, "resolve_request_ids": [request["request_id"]]},
    )

    assert failed.status_code == 409
    assert client.get(
        f"/coach/assignments/{assignment_id}/program-requests", headers=coach_headers
    ).json()["requests"][0]["status"] == "pending"


@pytest.mark.parametrize("draft_state", ["missing", "invalid"])
def test_failed_draft_publish_does_not_resolve_selected_requests(api, draft_state):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, _, player_account_id = _assigned_player(api)
    path = _program_draft_path(assignment_id)
    assert client.post(path, headers=coach_headers, json=_one_day_draft()).status_code == 200
    assert client.post(f"{path}/publish", headers=coach_headers).status_code == 200
    request = _create_substitution_request(client, player_headers)

    if draft_state == "invalid":
        assert client.post(path, headers=coach_headers, json=_one_day_draft("row")).status_code == 200
        player = db.get_account(player_account_id)
        with db.open_ledger(player["ledger_id"]) as ledger:
            invalid_draft = ledger.get_program_draft(assignment_id)["draft"]
            invalid_draft["days"][0]["exercises"][0]["target_rir"] = 99
            ledger.replace_program_draft(assignment_id, invalid_draft)

    failed = client.post(
        f"{path}/publish",
        headers=coach_headers,
        json={"resolve_request_ids": [request["request_id"]]},
    )

    assert failed.status_code == (404 if draft_state == "missing" else 400)
    assert db.get_program_request(request["request_id"])["status"] == "pending"
    player = db.get_account(player_account_id)
    with db.open_ledger(player["ledger_id"]) as ledger:
        assert ledger.get_active_program().version == 1


@pytest.mark.parametrize("resolution", ["applied", "declined", "cancelled"])
def test_publish_rejects_non_pending_request_without_publishing(api, resolution):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, _, player_account_id = _assigned_player(api)
    path = _program_draft_path(assignment_id)
    assert client.post(path, headers=coach_headers, json=_one_day_draft()).status_code == 200
    assert client.post(f"{path}/publish", headers=coach_headers).status_code == 200
    request = _create_substitution_request(client, player_headers)
    if resolution == "applied":
        resolved = client.post(
            f"/coach/assignments/{assignment_id}/program-requests/{request['request_id']}/apply",
            headers=coach_headers,
        )
    elif resolution == "declined":
        resolved = client.post(
            f"/coach/assignments/{assignment_id}/program-requests/{request['request_id']}/decline",
            headers=coach_headers,
            json={"response": "I will keep the current exercise."},
        )
    else:
        resolved = client.post(
            f"/assignments/me/program-requests/{request['request_id']}/cancel",
            headers=player_headers,
        )
    assert resolved.status_code == 200, resolved.text
    if resolution != "applied":
        assert client.post(path, headers=coach_headers, json=_one_day_draft("row")).status_code == 200
    player = db.get_account(player_account_id)
    with db.open_ledger(player["ledger_id"]) as ledger:
        active_version = ledger.get_active_program().version

    rejected = client.post(
        f"{path}/publish",
        headers=coach_headers,
        json={"resolve_request_ids": [request["request_id"]]},
    )

    assert rejected.status_code == 400
    assert db.get_program_request(request["request_id"])["status"] == resolution
    with db.open_ledger(player["ledger_id"]) as ledger:
        assert ledger.get_active_program().version == active_version


def test_request_resolution_failure_does_not_fail_program_publication(api, monkeypatch):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, _, player_account_id = _assigned_player(api)
    path = _program_draft_path(assignment_id)
    assert client.post(path, headers=coach_headers, json=_one_day_draft()).status_code == 200
    assert client.post(f"{path}/publish", headers=coach_headers).status_code == 200
    request = _create_substitution_request(client, player_headers)
    assert client.post(path, headers=coach_headers, json=_one_day_draft("row")).status_code == 200

    def fail_catalog_claim(*_args, **_kwargs):
        raise RuntimeError("catalog unavailable")

    monkeypatch.setattr(db, "resolve_program_requests_for_publish", fail_catalog_claim)
    published = client.post(
        f"{path}/publish",
        headers=coach_headers,
        json={"resolve_request_ids": [request["request_id"]]},
    )

    assert published.status_code == 200, published.text
    assert published.json()["version"] == 2
    assert published.json()["resolved_request_ids"] == []
    assert db.get_program_request(request["request_id"])["status"] == "pending"
    player = db.get_account(player_account_id)
    with db.open_ledger(player["ledger_id"]) as ledger:
        assert ledger.get_active_program().version == 2


def test_publish_rejects_request_from_another_assignment_without_publication(api):
    client, db, _ = api
    coach_headers, _, assignment_id, _, player_account_id = _assigned_player(api)
    other_invite = client.post("/coach/assignments/invites", headers=coach_headers).json()["token"]
    other_player = _register(client, "p2")
    other_player_headers = _authed(other_player["access_token"])
    redeemed = client.post(
        "/assignments/invites/redeem",
        headers=other_player_headers,
        json={"token": other_invite, "consent": True},
    )
    assert redeemed.status_code == 200, redeemed.text
    other_assignment_id = redeemed.json()["assignment"]["assignment_id"]
    other_path = _program_draft_path(other_assignment_id)
    assert client.post(other_path, headers=coach_headers, json=_one_day_draft()).status_code == 200
    assert client.post(f"{other_path}/publish", headers=coach_headers).status_code == 200
    foreign = _create_substitution_request(client, other_player_headers)
    path = _program_draft_path(assignment_id)
    assert client.post(path, headers=coach_headers, json=_one_day_draft()).status_code == 200

    rejected = client.post(
        f"{path}/publish",
        headers=coach_headers,
        json={"resolve_request_ids": [foreign["request_id"]]},
    )

    assert rejected.status_code == 400
    assert client.get(path, headers=coach_headers).status_code == 200
    assert db.get_program_request(foreign["request_id"])["status"] == "pending"
    player = db.get_account(player_account_id)
    with db.open_ledger(player["ledger_id"]) as ledger:
        assert ledger.get_active_program() is None


def test_publish_rejects_request_from_another_coachs_assignment(api):
    client, db, _ = api
    coach_headers, _, assignment_id, _, player_account_id = _assigned_player(api)
    target_path = _program_draft_path(assignment_id)
    assert client.post(target_path, headers=coach_headers, json=_one_day_draft()).status_code == 200

    other_coach_headers = _make_coach(client, db, "coach2")
    invite = client.post(
        "/coach/assignments/invites", headers=other_coach_headers
    ).json()["token"]
    other_player = _register(client, "p2")
    other_player_headers = _authed(other_player["access_token"])
    redeemed = client.post(
        "/assignments/invites/redeem",
        headers=other_player_headers,
        json={"token": invite, "consent": True},
    )
    assert redeemed.status_code == 200, redeemed.text
    other_assignment_id = redeemed.json()["assignment"]["assignment_id"]
    other_path = _program_draft_path(other_assignment_id)
    assert client.post(
        other_path, headers=other_coach_headers, json=_one_day_draft()
    ).status_code == 200
    assert client.post(
        f"{other_path}/publish", headers=other_coach_headers
    ).status_code == 200
    foreign = _create_substitution_request(client, other_player_headers)

    rejected = client.post(
        f"{target_path}/publish",
        headers=coach_headers,
        json={"resolve_request_ids": [foreign["request_id"]]},
    )

    assert rejected.status_code == 400
    assert db.get_program_request(foreign["request_id"])["status"] == "pending"
    player = db.get_account(player_account_id)
    with db.open_ledger(player["ledger_id"]) as ledger:
        assert ledger.get_active_program() is None


def test_program_draft_is_assignment_gated_and_one_per_assignment(api):
    client, _, _ = api
    coach_headers, player_headers, assignment_id, _, _ = _assigned_player(api)
    path = _program_draft_path(assignment_id)

    created = client.post(path, headers=coach_headers, json=_one_day_draft())
    repeated = client.post(path, headers=coach_headers, json=_one_day_draft("bp"))
    assert created.status_code == 200, created.text
    assert repeated.status_code == 409, repeated.text
    assert "already exists" in repeated.json()["detail"]
    assert client.get(path, headers=coach_headers).status_code == 200
    assert client.get("/programs/active", headers=player_headers).json() is None

    replaced = client.put(path, headers=coach_headers, json=_one_day_draft("row"))
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["draft"]["days"][0]["exercises"][0]["exercise_id"] == "row"
    assert client.get(path, headers=player_headers).status_code == 403

    discarded = client.delete(path, headers=coach_headers)
    assert discarded.status_code == 204
    assert client.get(path, headers=coach_headers).status_code == 404


def test_program_draft_can_be_created_empty(api):
    client, _, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)

    created = client.post(_program_draft_path(assignment_id), headers=coach_headers)

    assert created.status_code == 200, created.text
    assert created.json()["draft"]["days"] == []


def test_copy_active_program_to_draft_preserves_the_complete_program(api):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, _, player_account_id = _assigned_player(api)
    _seed_complete_active_program(db, player_account_id)
    active = client.get(
        f"/coach/assignments/{assignment_id}/program", headers=coach_headers
    ).json()["program"]

    copied = client.post(
        f"{_program_draft_path(assignment_id)}/copy-active",
        headers=coach_headers,
    )

    assert copied.status_code == 200, copied.text
    expected_draft = _without_coach_program_labels(active)
    for metadata in (
        "version",
        "provenance",
        "active_since",
        "current_week",
        "week_count",
        "source_template_id",
        "source_template_name",
    ):
        expected_draft.pop(metadata, None)
    expected_days = expected_draft["days"] + [
        day for week in expected_draft["weeks"] for day in week["days"]
    ]
    for day in expected_days:
        for exercise in day["exercises"]:
            exercise["target_rir"] = 10 - exercise.pop("target_rpe")
            exercise.setdefault("rationale", None)
    expected_draft["generation_options"] = None
    expected_draft.setdefault("program_rationale", None)
    assert copied.json()["draft"] == expected_draft
    active_after = client.get("/programs/active", headers=player_headers).json()
    assert active_after["version"] == 1
    assert active_after["published_by_coach_account_id"] is None


def test_copy_active_program_requires_confirmation_and_an_active_program(api):
    client, db, _ = api
    coach_headers, _, assignment_id, _, player_account_id = _assigned_player(api)
    copy_path = f"{_program_draft_path(assignment_id)}/copy-active"

    no_program = client.post(copy_path, headers=coach_headers)
    assert no_program.status_code == 404

    _seed_complete_active_program(db, player_account_id)
    original = _one_day_draft()
    draft_path = _program_draft_path(assignment_id)
    created = client.post(draft_path, headers=coach_headers, json=original)
    assert created.status_code == 200, created.text

    refused = client.post(copy_path, headers=coach_headers)
    assert refused.status_code == 409
    assert client.get(draft_path, headers=coach_headers).json()["draft"] == created.json()["draft"]

    replaced = client.post(f"{copy_path}?replace=true", headers=coach_headers)
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["draft"]["program_name"] == "Strength and conditioning"


def test_program_draft_strips_draft_level_publication_metadata(api):
    client, _, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)
    supplied = _one_day_draft()
    supplied.update(version=99)
    supplied["published_by_coach_account_id"] = "foreign-coach"

    created = client.post(_program_draft_path(assignment_id), headers=coach_headers, json=supplied)

    assert created.status_code == 200, created.text
    response = created.json()
    assert "version" not in response["draft"]
    assert "published_by_coach_account_id" not in response["draft"]


def test_program_draft_rejects_nested_server_metadata(api):
    client, _, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)
    supplied = _one_day_draft()
    supplied["id"] = "old-program"
    supplied["days"][0]["exercises"][0]["id"] = "old-exercise"
    supplied["days"][0]["exercises"][0]["version"] = 12

    response = client.post(_program_draft_path(assignment_id), headers=coach_headers, json=supplied)

    assert response.status_code == 422
    locations = [issue["loc"][1:] for issue in response.json()["detail"]]
    assert ["id"] in locations
    assert ["days", 0, "exercises", 0, "id"] in locations
    assert ["days", 0, "exercises", 0, "version"] in locations


def test_program_draft_rejects_fields_outside_the_program_shape(api):
    client, _, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)
    supplied = _one_day_draft()
    supplied["unrecognized_program_field"] = "unexpected"

    response = client.post(
        _program_draft_path(assignment_id),
        headers=coach_headers,
        json=supplied,
    )

    assert response.status_code == 422
    assert any(
        issue["loc"][-1] == "unrecognized_program_field"
        for issue in response.json()["detail"]
    )


def test_program_draft_write_that_races_assignment_end_is_discarded(api, monkeypatch):
    client, db, _ = api
    coach_headers, _, assignment_id, _, player_account_id = _assigned_player(api)
    original_lookup = db.get_active_assignment_for_coach
    lookups = 0

    def end_after_authorization(coach_account_id, requested_assignment_id):
        nonlocal lookups
        lookups += 1
        if lookups == 1:
            return original_lookup(coach_account_id, requested_assignment_id)
        return None

    monkeypatch.setattr(db, "get_active_assignment_for_coach", end_after_authorization)

    response = client.post(
        _program_draft_path(assignment_id), headers=coach_headers, json=_one_day_draft()
    )

    assert response.status_code == 403
    player = db.get_account(player_account_id)
    with db.open_ledger(player["ledger_id"]) as ledger:
        assert ledger.get_program_draft(assignment_id) is None


def test_program_draft_denies_unknown_foreign_and_ended_assignments_identically(api):
    client, _, _ = api
    coach_headers, player_headers, assignment_id, _, _ = _assigned_player(api)
    other_headers = _make_coach(client, api[1], "other")
    path = _program_draft_path(assignment_id)
    foreign = client.get(path, headers=other_headers)
    unknown = client.get(_program_draft_path("missing"), headers=other_headers)
    ended = client.post("/assignments/me/end", headers=player_headers)
    assert ended.status_code == 200
    revoked = client.get(path, headers=coach_headers)
    assert [response.status_code for response in (foreign, unknown, revoked)] == [403, 403, 403]
    assert foreign.json() == unknown.json() == revoked.json()


@pytest.mark.parametrize(
    ("draft", "code", "field"),
    [
        ({"days": []}, "no_days", "days"),
        (_one_day_draft("missing"), "unknown_exercise", "exercise_id"),
        (_one_day_draft(target_sets=0), "invalid_sets", "target_sets"),
        (_one_day_draft(target_reps_min=31, target_reps_max=31), "invalid_reps", "target_reps_min"),
        (_one_day_draft(target_reps_min=10, target_reps_max=8), "invalid_reps", "target_reps_min"),
        (_one_day_draft(target_rir=6), "invalid_rir", "target_rir"),
        (
            {
                **_one_day_draft(),
                "days": [
                    {
                        "day_name": "Full A",
                        "day_order": 1,
                        "exercises": [
                            _one_day_draft()["days"][0]["exercises"][0] for _ in range(15)
                        ],
                    }
                ],
            },
            "too_many_exercises",
            "exercises",
        ),
    ],
)
def test_program_draft_publish_rejects_invalid_structure(api, draft, code, field):
    client, _, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)
    path = _program_draft_path(assignment_id)
    assert client.post(path, headers=coach_headers, json=draft).status_code == 200

    published = client.post(f"{path}/publish", headers=coach_headers)

    assert published.status_code == 400
    issues = published.json()["detail"]["errors"]
    assert any(issue["code"] == code for issue in issues), published.json()
    matching = next(issue for issue in issues if issue["code"] == code)
    assert matching["location"]["field"] == field
    assert matching["message"]


@pytest.mark.parametrize(
    "load",
    [{"kind": "kg", "value": 80}, {"kind": "pct_e1rm", "value": 75}],
)
def test_program_load_survives_draft_publish(api, load):
    client, _, _ = api
    coach_headers, player_headers, assignment_id, _, _ = _assigned_player(api)
    draft_path = _program_draft_path(assignment_id)
    assert client.post(
        draft_path,
        headers=coach_headers,
        json=_one_day_draft(load=load),
    ).status_code == 200
    published = client.post(f"{draft_path}/publish", headers=coach_headers)
    assert published.status_code == 200
    assert published.json()["days"][0]["exercises"][0]["load"] == load
    active = client.get("/programs/active", headers=player_headers)
    assert active.status_code == 200
    assert active.json()["days"][0]["exercises"][0]["load"] == load


def test_existing_program_with_null_load_reads_as_none_through_active_api(api):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, _, _ = _assigned_player(api)
    draft_path = _program_draft_path(assignment_id)
    assert client.post(
        draft_path,
        headers=coach_headers,
        json=_one_day_draft(),
    ).status_code == 200
    assert client.post(f"{draft_path}/publish", headers=coach_headers).status_code == 200

    db.switch_user("p1")
    active = client.get("/programs/active", headers=player_headers)

    assert active.status_code == 200
    assert active.json()["days"][0]["exercises"][0]["load"] is None


@pytest.mark.parametrize(
    "load",
    [
        {"kind": "kg", "value": 0},
        {"kind": "kg", "value": 1000.1},
        {"kind": "pct_e1rm", "value": 0},
        {"kind": "pct_e1rm", "value": 100.1},
        {"kind": "unknown", "value": 50},
    ],
)
def test_program_draft_rejects_invalid_load(api, load):
    client, _, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)
    response = client.post(
        _program_draft_path(assignment_id),
        headers=coach_headers,
        json=_one_day_draft(load=load),
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    ("field", "value", "expected_location"),
    [
        ("warmup_sets", 5, ["days", 0, "exercises", 0, "warmup_sets"]),
        ("tempo", "x" * 51, ["days", 0, "exercises", 0, "tempo"]),
        ("notes", "x" * 2001, ["days", 0, "exercises", 0, "notes"]),
    ],
)
def test_program_draft_save_validates_exercise_ranges_and_lengths(
    api, field, value, expected_location
):
    client, _, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)
    path = _program_draft_path(assignment_id)
    created = client.post(path, headers=coach_headers, json=_one_day_draft())
    assert created.status_code == 200, created.text
    draft = created.json()["draft"]
    draft["days"][0]["exercises"][0][field] = value

    response = client.put(path, headers=coach_headers, json=draft)

    assert response.status_code == 422
    issue = next(
        issue for issue in response.json()["detail"] if issue["loc"][1:] == expected_location
    )
    assert issue["type"] in {"less_than_equal", "string_too_long"}


def test_program_draft_save_validation_locates_warmup_movement(api):
    client, _, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)
    path = _program_draft_path(assignment_id)
    created = client.post(path, headers=coach_headers, json=_one_day_draft())
    draft = created.json()["draft"]
    draft["days"][0]["warmup_exercises"] = [
        {"exercise_name": "Band pull apart", "sets": 4}
    ]

    response = client.put(path, headers=coach_headers, json=draft)

    assert response.status_code == 422
    issue = response.json()["detail"][0]
    assert issue["loc"] == ["body", "days", 0, "warmup_exercises", 0, "sets"]


def test_coach_publication_loads_broader_prescription_range(api):
    client, _, _ = api
    coach_headers, player_headers, assignment_id, _, _ = _assigned_player(api)
    path = _program_draft_path(assignment_id)
    draft = _one_day_draft(target_sets=5)

    assert client.post(path, headers=coach_headers, json=draft).status_code == 200
    published = client.post(f"{path}/publish", headers=coach_headers)

    assert published.status_code == 200, published.text
    assert published.json()["days"][0]["exercises"][0]["target_sets"] == 5
    active = client.get("/programs/active", headers=player_headers)
    assert active.status_code == 200, active.text
    assert active.json()["days"][0]["exercises"][0]["target_sets"] == 5


def test_manual_program_publish_records_one_coach_publication_event(api, recording_analytics):
    client, _, _ = api
    coach_headers, _, assignment_id, coach_account_id, _ = _assigned_player(api)
    path = _program_draft_path(assignment_id)
    assert client.post(path, headers=coach_headers, json=_one_day_draft()).status_code == 200

    published = client.post(
        f"{path}/publish", headers={**coach_headers, "X-MAYOS-Client": "web/1.4.0"}
    )

    assert published.status_code == 200, published.text
    events = [event for event in recording_analytics.events if event["event"] == "coach_program_published"]
    assert len(events) == 1
    assert events[0]["distinct_id"] == coach_account_id
    assert events[0]["properties"] | {"env": "test"} == {
        "role": "coach",
        "platform": "web",
        "app_version": "1.4.0",
        "env": "test",
        "day_count": 1,
        "first_for_assignment": True,
        "is_coaching_action": True,
    }


def test_manual_program_publish_sets_rir_provenance_version_notice_and_authority(api, monkeypatch):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, coach_account_id, _ = _assigned_player(api)
    path = _program_draft_path(assignment_id)
    assert client.post(path, headers=coach_headers, json=_one_day_draft(target_rir=5)).status_code == 200
    before_usage = db.catalog_conn.execute(
        "SELECT COUNT(*) FROM model_usage WHERE account_id = ?", (coach_account_id,)
    ).fetchone()[0]
    monkeypatch.setattr("svc.llm.run_inference_sync", lambda *args, **kwargs: pytest.fail("AI called"))

    published = client.post(f"{path}/publish", headers=coach_headers)

    assert published.status_code == 200, published.text
    assert published.json()["version"] == 1
    assert published.json()["published_by_coach_account_id"] == coach_account_id
    exercise = published.json()["days"][0]["exercises"][0]
    assert exercise["target_rpe"] == 5
    assert client.get(path, headers=coach_headers).status_code == 404
    active = client.get("/programs/active", headers=player_headers).json()
    assert active["version"] == 1
    assert active["player_controls_program"] is False
    active_exercise = active["days"][0]["exercises"][0]
    assert active_exercise["exercise_id"] == "sq"
    assert active_exercise["target_sets"] == 3
    assert active_exercise["target_reps_min"] == 6
    assert active_exercise["target_reps_max"] == 8
    assert active_exercise["target_rpe"] == 5
    notices = client.get("/assignments/notices", headers=player_headers).json()["notices"]
    assert notices[0]["kind"] == "program_published"
    assert db.catalog_conn.execute(
        "SELECT COUNT(*) FROM model_usage WHERE account_id = ?", (coach_account_id,)
    ).fetchone()[0] == before_usage


def test_program_draft_preserves_fractional_rir_as_target_rpe(api):
    client, _, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)
    path = _program_draft_path(assignment_id)
    assert client.post(path, headers=coach_headers, json=_one_day_draft(target_rir=1.5)).status_code == 200

    published = client.post(f"{path}/publish", headers=coach_headers)

    assert published.status_code == 200, published.text
    assert published.json()["days"][0]["exercises"][0]["target_rpe"] == 8.5


def test_program_publish_rejects_foreign_private_warmup_without_disclosing_name(api):
    client, db, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)
    other_headers = _make_coach(client, db, "private-owner")
    other_account_id = _subject(other_headers["Authorization"].removeprefix("Bearer "))
    private = db.create_coach_exercise(
        other_account_id,
        CoachExerciseCreate(name="Never disclose this private warmup"),
    )
    draft = _one_day_draft()
    draft["days"][0]["warmup_exercises"] = [
        {
            "exercise_id": private["id"],
            "exercise_name": "Client supplied label",
            "sets": 2,
            "reps": 10,
            "rest_seconds": 30,
        }
    ]
    path = _program_draft_path(assignment_id)
    created = client.post(path, headers=coach_headers, json=draft)
    assert created.status_code == 200, created.text

    published = client.post(f"{path}/publish", headers=coach_headers)

    assert published.status_code == 400, published.text
    assert "unknown_exercise" in {issue["code"] for issue in published.json()["detail"]["errors"]}
    assert "Never disclose this private warmup" not in published.text


def test_program_publish_rejects_foreign_private_substitute_without_disclosing_name(api):
    client, db, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)
    other_headers = _make_coach(client, db, "substitute-owner")
    other_account_id = _subject(other_headers["Authorization"].removeprefix("Bearer "))
    private = db.create_coach_exercise(
        other_account_id,
        CoachExerciseCreate(name="Never disclose this private substitute"),
    )
    draft = _one_day_draft()
    draft["days"][0]["exercises"][0]["suggested_substitutes"] = [
        {"exercise_id": private["id"], "exercise_name": "Client supplied label"}
    ]
    path = _program_draft_path(assignment_id)
    created = client.post(path, headers=coach_headers, json=draft)
    assert created.status_code == 200, created.text

    published = client.post(f"{path}/publish", headers=coach_headers)

    assert published.status_code == 400, published.text
    assert "unknown_exercise" in {issue["code"] for issue in published.json()["detail"]["errors"]}
    assert "Never disclose this private substitute" not in published.text


@pytest.mark.parametrize("reference_type", ["warmup", "substitute"])
def test_program_publish_keeps_own_private_auxiliary_exercise_name(api, reference_type):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, coach_account_id, _ = _assigned_player(api)
    private = db.create_coach_exercise(
        coach_account_id, CoachExerciseCreate(name="Coach's own auxiliary movement")
    )
    draft = _one_day_draft()
    if reference_type == "warmup":
        draft["days"][0]["warmup_exercises"] = [
            {
                "exercise_id": private["id"],
                "exercise_name": "Stale label",
                "sets": 2,
                "reps": 10,
                "rest_seconds": 30,
            }
        ]
    else:
        draft["days"][0]["exercises"][0]["suggested_substitutes"] = [
            {"exercise_id": private["id"], "exercise_name": "Stale label"}
        ]
    path = _program_draft_path(assignment_id)
    created = client.post(path, headers=coach_headers, json=draft)
    assert created.status_code == 200, created.text

    published = client.post(f"{path}/publish", headers=coach_headers)

    assert published.status_code == 200, published.text
    day = published.json()["days"][0]
    if reference_type == "warmup":
        assert day["warmup_exercises"][0]["exercise_name"] == private["name"]
    else:
        assert day["exercises"][0]["suggested_substitutes"][0]["exercise_name"] == private["name"]
    active_day = client.get("/programs/active", headers=player_headers).json()["days"][0]
    if reference_type == "warmup":
        assert active_day["warmup_exercises"][0]["exercise_name"] == private["name"]
    else:
        assert (
            active_day["exercises"][0]["suggested_substitutes"][0]["exercise_name"]
            == private["name"]
        )


def test_program_draft_keeps_exercise_order_through_save_and_publish(api):
    client, _, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)
    path = _program_draft_path(assignment_id)
    draft = _one_day_draft()
    draft_day = draft["days"][0]
    draft_day["warmup_exercises"] = [
        {
            "exercise_id": "row",
            "exercise_name": "Light cable row",
            "equipment": "Cable",
            "sets": 2,
            "reps": 12,
            "rest_seconds": 30,
            "notes": "Keep this easy.",
        }
    ]
    draft_day["cardio"] = "Cycle for 10 minutes."
    draft_day["exercises"].extend(
        [
            {
                "exercise_id": "bp",
                "target_sets": 4,
                "target_reps_min": 6,
                "target_reps_max": 8,
                "target_rir": 1.5,
            },
            {
                "exercise_id": "row",
                "target_sets": 2,
                "target_reps_min": 10,
                "target_reps_max": 12,
                "target_rir": 2,
            },
        ]
    )
    by_id = {
        exercise["exercise_id"]: exercise
        for exercise in draft_day["exercises"]
    }
    desired_order = ["row", "bp", "sq"]
    draft_day["exercises"] = [by_id[exercise_id] for exercise_id in desired_order]

    created = client.post(path, headers=coach_headers, json=draft)
    assert created.status_code == 200, created.text
    saved = client.put(path, headers=coach_headers, json=created.json()["draft"])
    assert saved.status_code == 200, saved.text
    reopened = client.get(path, headers=coach_headers)
    assert reopened.status_code == 200, reopened.text
    saved_day = reopened.json()["draft"]["days"][0]
    assert [exercise["exercise_id"] for exercise in saved_day["exercises"]] == desired_order
    assert [exercise["target_sets"] for exercise in saved_day["exercises"]] == [2, 4, 3]

    published = client.post(f"{path}/publish", headers=coach_headers)
    assert published.status_code == 200, published.text
    published_day = published.json()["days"][0]
    assert [exercise["exercise_id"] for exercise in published_day["exercises"]] == desired_order
    assert [exercise["target_sets"] for exercise in published_day["exercises"]] == [2, 4, 3]
    assert published_day["warmup_exercises"][0]["notes"] == "Keep this easy."
    assert published_day["cardio"] == "Cycle for 10 minutes."


def test_multi_day_program_draft_round_trips_every_field_through_publish(api):
    client, _, _ = api
    coach_headers, player_headers, assignment_id, _, _ = _assigned_player(api)
    path = _program_draft_path(assignment_id)
    draft = {
        "program_name": "Four day strength plan",
        "split_type": "Upper/Lower",
        "weekly_frequency": 2,
        "instructions": "Keep all reps controlled.",
        "days": [
            {
                "day_name": "Upper A",
                "day_order": 1,
                "warmup_exercises": [
                    {
                        "exercise_id": "band_pull_apart",
                        "equipment": "Band",
                        "exercise_name": "Band Pull Apart",
                        "sets": 2,
                        "reps": 12,
                        "rest_seconds": 30,
                        "notes": "Easy pace",
                        "image_path": "warmup.png",
                        "gif_path": "warmup.gif",
                    }
                ],
                "exercises": [
                    {
                        "exercise_id": "bp",
                        "target_sets": 4,
                        "target_reps_min": 6,
                        "target_reps_max": 8,
                        "target_rir": 1.5,
                        "slot_key": "horizontal_press",
                        "warmup_sets": 3,
                        "rest_seconds": 150,
                        "tempo": "3-1-1",
                        "notes": "Pause on the chest",
                        "suggested_substitutes": [
                            {"exercise_id": "incline_bp", "exercise_name": "Incline Bench Press"}
                        ],
                    }
                ],
                "cardio": "Cycle for 10 minutes",
            },
            {
                "day_name": "Lower A",
                "day_order": 2,
                "warmup_exercises": [
                    {
                        "exercise_name": "Bodyweight squat",
                        "sets": 1,
                        "reps": 10,
                        "rest_seconds": 20,
                        "notes": "Smooth range",
                    }
                ],
                "exercises": [
                    {
                        "exercise_id": "sq",
                        "target_sets": 3,
                        "target_reps_min": 8,
                        "target_reps_max": 10,
                        "target_rir": 2,
                        "warmup_sets": 1,
                        "rest_seconds": 210,
                        "tempo": None,
                        "notes": None,
                    }
                ],
                "cardio": None,
            },
        ],
    }

    created = client.post(path, headers=coach_headers, json=draft)
    assert created.status_code == 200, created.text
    saved = client.put(path, headers=coach_headers, json=created.json()["draft"])
    assert saved.status_code == 200, saved.text
    reopened = client.get(path, headers=coach_headers)
    assert reopened.status_code == 200
    saved_days = reopened.json()["draft"]["days"]
    assert [day["day_name"] for day in saved_days] == ["Upper A", "Lower A"]
    assert [day["day_order"] for day in saved_days] == [1, 2]
    assert saved_days[0]["warmup_exercises"][0]["notes"] == "Easy pace"
    assert saved_days[0]["warmup_exercises"][0]["image_path"] == "warmup.png"
    assert saved_days[0]["warmup_exercises"][0]["gif_path"] == "warmup.gif"
    assert saved_days[0]["exercises"][0]["target_rir"] == 1.5
    assert saved_days[0]["exercises"][0]["slot_key"] == "horizontal_press"
    assert saved_days[0]["exercises"][0]["warmup_sets"] == 3
    assert saved_days[0]["exercises"][0]["rest_seconds"] == 150
    assert saved_days[0]["exercises"][0]["tempo"] == "3-1-1"
    assert saved_days[0]["exercises"][0]["notes"] == "Pause on the chest"
    assert saved_days[0]["exercises"][0]["suggested_substitutes"] == [
        {"exercise_id": "incline_bp", "exercise_name": "Incline Bench Press"}
    ]
    assert saved_days[0]["cardio"] == "Cycle for 10 minutes"
    assert saved_days[1]["warmup_exercises"][0]["notes"] == "Smooth range"
    assert saved_days[1]["cardio"] is None

    published = client.post(f"{path}/publish", headers=coach_headers)

    assert published.status_code == 200, published.text
    days = published.json()["days"]
    assert len(days) == 2
    assert [day["day_name"] for day in days] == ["Upper A", "Lower A"]
    assert days[0]["warmup_exercises"][0]["notes"] == "Easy pace"
    assert days[0]["warmup_exercises"][0]["image_path"] == "warmup.png"
    assert days[0]["warmup_exercises"][0]["gif_path"] == "warmup.gif"
    assert days[0]["cardio"] == "Cycle for 10 minutes"
    upper_exercise = days[0]["exercises"][0]
    assert upper_exercise["target_rpe"] == 8.5
    assert upper_exercise["warmup_sets"] == 3
    assert upper_exercise["rest_seconds"] == 150
    assert upper_exercise["tempo"] == "3-1-1"
    assert upper_exercise["notes"] == "Pause on the chest"
    assert upper_exercise["slot_key"] == "horizontal_press"
    assert upper_exercise["suggested_substitutes"] == [
        {"exercise_id": "incline_bp", "exercise_name": "Incline Bench Press"}
    ]
    assert days[1]["warmup_exercises"][0]["notes"] == "Smooth range"
    assert days[1]["cardio"] is None

    active = client.get("/programs/active", headers=player_headers)
    assert active.status_code == 200, active.text
    active_days = active.json()["days"]
    for day in active_days:
        for exercise in day["exercises"]:
            # This Player-read projection is derived from the catalog and is
            # not part of the Coach's persisted publication response.
            exercise.pop("notes_are_technique", None)
            # So are the Alternatives tab's substitute labels (#803).
            for substitute in exercise.get("suggested_substitutes", []):
                for label in ("primary_muscle", "equipment", "image_path"):
                    substitute.pop(label, None)
    assert active_days == days


def test_ending_assignment_discards_program_draft(api):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, _, player_account_id = _assigned_player(api)
    path = _program_draft_path(assignment_id)
    assert client.post(path, headers=coach_headers, json=_one_day_draft()).status_code == 200

    assert client.post("/assignments/me/end", headers=player_headers).status_code == 200
    player = db.get_account(player_account_id)
    with db.open_ledger(player["ledger_id"]) as ledger:
        assert ledger.get_program_draft(assignment_id) is None


def test_assignment_end_succeeds_when_post_commit_draft_cleanup_fails(api, monkeypatch):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, _, _ = _assigned_player(api)
    assert client.post(
        _program_draft_path(assignment_id), headers=coach_headers, json=_one_day_draft()
    ).status_code == 200

    original_open_ledger = db.open_ledger
    open_calls = 0

    def fail_cleanup_open_ledger(ledger_id):
        nonlocal open_calls
        open_calls += 1
        if open_calls == 1:
            return original_open_ledger(ledger_id)
        raise OSError("temporary player ledger failure")

    monkeypatch.setattr(db, "open_ledger", fail_cleanup_open_ledger)
    ended = client.post("/assignments/me/end", headers=player_headers)

    assert ended.status_code == 200, ended.text
    assignment = db.catalog_conn.execute(
        "SELECT status FROM assignments WHERE assignment_id = ?", (assignment_id,)
    ).fetchone()
    assert assignment[0] == "ended"


def test_disabling_coach_capability_discards_assignment_program_drafts(api):
    client, db, _ = api
    coach_headers, _, assignment_id, _, player_account_id = _assigned_player(api)
    path = _program_draft_path(assignment_id)
    assert client.post(path, headers=coach_headers, json=_one_day_draft()).status_code == 200

    disabled = client.post("/coach/capability/disable", headers=coach_headers)

    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["ended_assignments"] == 1
    player = db.get_account(player_account_id)
    with db.open_ledger(player["ledger_id"]) as ledger:
        assert ledger.get_program_draft(assignment_id) is None


# --------------------------------------------------------------------------
# Program authority
# --------------------------------------------------------------------------


def test_player_self_service_works_while_assigned_before_first_publication(api, monkeypatch):
    client, db, _ = api
    _, player_headers, assignment_id, _, _ = _assigned_player(api)
    _player_generation(db, monkeypatch)

    generated = client.post("/programs/generate", headers=player_headers, json={})
    assert generated.status_code == 200, generated.text

    active = client.get("/programs/active", headers=player_headers).json()
    assert active["published_by_coach_account_id"] is None


def test_player_generate_refused_after_publication(api, monkeypatch):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, _, _ = _assigned_player(api)
    _coach_generation(monkeypatch)
    assert _publish(client, coach_headers, assignment_id).status_code == 200

    refused = client.post("/programs/generate", headers=player_headers, json={})
    assert refused.status_code == 403
    assert refused.json()["detail"] == programs_service.COACH_CONTROLLED_ERROR


def test_assistant_swap_refused_when_coach_controls_program(api, monkeypatch):
    from agent import assistant_graph

    client, db, _ = api
    coach_headers, player_headers, assignment_id, coach_account_id, player_account_id = _assigned_player(api)
    _coach_generation(monkeypatch)
    assert _publish(client, coach_headers, assignment_id).status_code == 200

    db.switch_user("p1")
    swap = MagicMock(return_value=True)
    monkeypatch.setattr(assistant_graph, "substitute_program_exercise", swap)

    from langchain_core.messages import HumanMessage

    state = {
        "messages": [HumanMessage(content="swap squat for bench press")],
        "trainee_id": "p1",
        "player_account_id": player_account_id,
        "intent": "exercise_substitution",
        "intent_metadata": {"mode": "direct_swap", "source_exercise": "Squat", "target_exercise": "Bench Press"},
    }
    result = assistant_graph.exercise_substitution_node(
        state, {"configurable": {"ledger": db.ledger, "store": db}}
    )
    assert result["response_content"] == programs_service.COACH_CONTROLLED_REQUEST_ERROR
    swap.assert_not_called()


def test_assistant_mutation_refused_when_coach_controls_program(api, monkeypatch):
    from agent import assistant_graph
    from langchain_core.messages import HumanMessage

    client, db, _ = api
    coach_headers, _, assignment_id, _, player_account_id = _assigned_player(api)
    _coach_generation(monkeypatch)
    assert _publish(client, coach_headers, assignment_id).status_code == 200

    pipeline = MagicMock(return_value=(_program(), "md"))
    monkeypatch.setattr(assistant_graph, "generate_program_pipeline", pipeline)
    db.switch_user("p1")

    state = {
        "messages": [HumanMessage(content="rebuild my program")],
        "trainee_id": "p1",
        "player_account_id": player_account_id,
        "intent": "program_mutation",
        "intent_metadata": {"target_frequency": None},
    }
    result = assistant_graph.program_mutation_node(
        state, {"configurable": {"ledger": db.ledger, "store": db}}
    )
    assert result["response_content"] == programs_service.COACH_CONTROLLED_REQUEST_ERROR
    pipeline.assert_not_called()


# --------------------------------------------------------------------------
# Unassignment retains content and returns authority
# --------------------------------------------------------------------------


@pytest.mark.parametrize("ended_by", ["coach", "player"])
def test_unassignment_retains_program_and_returns_authority(api, monkeypatch, ended_by):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, coach_account_id, _ = _assigned_player(api)
    _coach_generation(monkeypatch)
    assert _publish(client, coach_headers, assignment_id).status_code == 200

    if ended_by == "coach":
        ended = client.post(f"/coach/assignments/{assignment_id}/revoke", headers=coach_headers)
    else:
        ended = client.post("/assignments/me/end", headers=player_headers)
    assert ended.status_code == 200, ended.text

    retained = client.get("/programs/active", headers=player_headers).json()
    assert retained["version"] == 1
    assert retained["published_by_coach_account_id"] == coach_account_id

    _player_generation(db, monkeypatch)
    assert client.post("/programs/generate", headers=player_headers, json={}).status_code == 200

    denied = _publish(client, coach_headers, assignment_id)
    assert denied.status_code == 403
    assert denied.json()["detail"] == coach_history_service.DENIED_ERROR


def test_fresh_assignment_before_publication_keeps_self_service(api, monkeypatch):
    client, db, _ = api
    coach_headers, player_headers, assignment_id, coach_account_id, _ = _assigned_player(api)
    _coach_generation(monkeypatch)
    assert _publish(client, coach_headers, assignment_id).status_code == 200

    assert client.post(f"/coach/assignments/{assignment_id}/revoke", headers=coach_headers).status_code == 200

    new_token = client.post("/coach/assignments/invites", headers=coach_headers).json()["token"]
    redeemed = client.post(
        "/assignments/invites/redeem", headers=player_headers, json={"token": new_token, "consent": True}
    )
    assert redeemed.status_code == 200, redeemed.text

    retained = client.get("/programs/active", headers=player_headers).json()
    assert retained["version"] == 1
    assert retained["published_by_coach_account_id"] == coach_account_id

    _player_generation(db, monkeypatch)
    generated = client.post("/programs/generate", headers=player_headers, json={})
    assert generated.status_code == 200, generated.text


# --------------------------------------------------------------------------
# Denial is generic
# --------------------------------------------------------------------------


def test_non_coach_cannot_publish(api, monkeypatch):
    client, db, _ = api
    _, player_headers, assignment_id, _, _ = _assigned_player(api)
    _coach_generation(monkeypatch)

    denied = _publish(client, player_headers, assignment_id)
    assert denied.status_code == 403
    assert denied.json()["detail"] == "Coach capability required."


def test_unknown_and_other_coach_assignments_are_indistinguishable(api, monkeypatch):
    client, db, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)
    _coach_generation(monkeypatch)
    other_headers = _make_coach(client, db, "intruder", capacity=5)

    other = _publish(client, other_headers, assignment_id)
    unknown = _publish(client, other_headers, "does-not-exist")
    assert other.status_code == unknown.status_code == 403
    assert other.json()["detail"] == unknown.json()["detail"] == coach_history_service.DENIED_ERROR


def test_publish_requires_authentication(api):
    client, _, _ = api
    assert client.post("/coach/assignments/x/program-draft/generate", json={}).status_code == 401


def test_coach_reads_active_program_without_account_ids(api):
    client, db, _ = api
    coach_headers, _, assignment_id, coach_account_id, player_account_id = _assigned_player(api)
    player = db.get_account(player_account_id)
    with db.open_ledger(player["ledger_id"]) as ledger:
        program_data = _program().model_dump()
        exercise = program_data["days"][0]["exercises"][0]
        exercise.update(
            target_sets=4,
            target_reps_min=6,
            target_reps_max=8,
            target_rpe=8.0,
            rest_seconds=150,
            tempo="3-1-1",
            notes="Brace before each rep.",
        )
        exercise["set_groups"] = [{
            **exercise["set_groups"][0], "sets": 4,
            "reps_min": 6, "reps_max": 8, "target_rir": 2,
        }]
        ledger.save_training_program(program_data)
        active = ledger.get_active_program()

    response = client.get(f"/coach/assignments/{assignment_id}/program", headers=coach_headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["has_draft"] is False
    assert "edited_by_player" not in body
    assert body["program"]["version"] == active.version
    assert body["program"]["provenance"] == "automatic"
    assert body["program"]["active_since"] == active.created_at
    prescribed = body["program"]["days"][0]["exercises"][0]
    assert prescribed["target_sets"] == 4
    assert (prescribed["target_reps_min"], prescribed["target_reps_max"]) == (6, 8)
    assert prescribed["target_rpe"] == 8.0
    assert prescribed["rest_seconds"] == 150
    assert prescribed["tempo"] == "3-1-1"
    assert prescribed["notes"] == "Brace before each rep."
    serialized = response.text
    assert coach_account_id not in serialized
    assert player_account_id not in serialized
    assert "published_by_coach_account_id" not in serialized


def test_coach_active_program_batches_labels_without_writing_program_rows(api):
    client, db, _ = api
    coach_headers, _, assignment_id, _, player_account_id = _assigned_player(api)
    coach_account_id = db.get_active_account_by_username("coach")["account_id"]
    coach_exercises = [
        db.create_coach_exercise(
            coach_account_id,
            CoachExerciseCreate(
                f"Coach Exercise {index}",
                body_part="Quads",
                equipment="Safety bar",
            ),
        )
        for index in range(4)
    ]
    with db.catalog_locked() as conn:
        conn.executemany(
            "UPDATE exercises SET equipment = ? WHERE id = ?",
            [("Smith machine", "sq"), ("Dumbbell", "bp"), ("Cable", "row")],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO exercise_curated_fields "
            "(exercise_id, primary_muscle, primary_action, load_type) VALUES (?, ?, ?, ?)",
            [
                ("sq", "Quads", "Knee Extension", "selectorized"),
                ("bp", "Chest", "Shoulder Horizontal Adduction", None),
                ("row", "Back", "Shoulder Extension", None),
            ],
        )

    program_data = _program().model_dump()
    catalog_exercises = list(program_data["days"][0]["exercises"])
    extra_catalog_ids = [f"extra-catalog-{index}" for index in range(4)]
    with db.catalog_locked() as conn:
        conn.executemany(
            "INSERT INTO exercises (id, name, body_part, target_muscle, "
            "equipment) VALUES (?, ?, ?, ?, ?)",
            [
                (
                    exercise_id,
                    f"Extra Exercise {index}",
                    "Back",
                    "Lats",
                    "Cable",
                )
                for index, exercise_id in enumerate(extra_catalog_ids)
            ],
        )
    for index, exercise_id in enumerate(extra_catalog_ids):
        extra_exercise = dict(catalog_exercises[index % len(catalog_exercises)])
        extra_exercise.update(
            exercise_id=exercise_id,
            exercise_name=f"Extra Exercise {index}",
        )
        program_data["days"][0]["exercises"].append(extra_exercise)
    for coach_exercise in coach_exercises:
        program_data["days"][0]["exercises"].append(
            {
                "exercise_id": coach_exercise["id"],
                "exercise_name": coach_exercise["name"],
                "target_reps_min": 5,
                "target_reps_max": 8,
            }
        )
    program_data["days"][0]["exercises"].extend(
        [
            {
                "exercise_id": f"missing:exercise-{index}",
                "exercise_name": f"Removed exercise {index}",
                "target_reps_min": 5,
                "target_reps_max": 8,
            }
            for index in range(3)
        ]
    )
    with db.open_ledger(db.get_account(player_account_id)["ledger_id"]) as ledger:
        ledger.save_training_program(program_data)
        ledger.save_training_program(program_data)

        before = _stored_program_rows(ledger)

    catalog_statements = []
    db.catalog_conn.set_trace_callback(catalog_statements.append)
    try:
        response = client.get(
            f"/coach/assignments/{assignment_id}/program",
            headers=coach_headers,
        )
    finally:
        db.catalog_conn.set_trace_callback(None)

    assert response.status_code == 200, response.text
    exercise_queries = [
        statement
        for statement in catalog_statements
        if "FROM exercises e" in statement and "WHERE e.id IN (" in statement
    ]
    coach_exercise_queries = [
        statement
        for statement in catalog_statements
        if "FROM coach_exercises" in statement and "WHERE id IN (" in statement
    ]
    assert len(exercise_queries) == 1
    assert len(coach_exercise_queries) == 1
    exercises = response.json()["program"]["days"][0]["exercises"]
    assert len(exercises) == 14
    expected_muscles = {"sq": "Quads", "bp": "Chest", "row": "Back"}
    assert all(
        exercise["primary_muscle"] == expected_muscles[exercise["exercise_id"]]
        for exercise in exercises
        if exercise["exercise_id"] in expected_muscles
    )
    by_id = {exercise["exercise_id"]: exercise for exercise in exercises}
    assert {
        field: by_id["sq"][field]
        for field in (
            "primary_muscle",
            "primary_action",
            "equipment_category",
            "load_type",
            "coach_equipment",
        )
    } == {
        "primary_muscle": "Quads",
        "primary_action": "Knee Extension",
        "equipment_category": "Machine",
        "load_type": "selectorized",
        "coach_equipment": None,
    }
    assert by_id["bp"]["primary_muscle"] == "Chest"
    assert by_id["bp"]["primary_action"] == "Shoulder Horizontal Adduction"
    assert by_id["bp"]["equipment_category"] == "Free weight"
    assert by_id["bp"]["load_type"] is None
    assert by_id["bp"]["coach_equipment"] is None
    assert by_id["row"]["primary_muscle"] == "Back"
    assert by_id["row"]["primary_action"] == "Shoulder Extension"
    assert by_id["row"]["equipment_category"] == "Cable"
    assert by_id["row"]["load_type"] is None
    for coach_exercise in coach_exercises:
        assert by_id[coach_exercise["id"]]["primary_muscle"] == "Quads"
        assert by_id[coach_exercise["id"]]["primary_action"] is None
        assert by_id[coach_exercise["id"]]["equipment_category"] is None
        assert by_id[coach_exercise["id"]]["load_type"] is None
        assert by_id[coach_exercise["id"]]["coach_equipment"] == "Safety bar"
    for index in range(3):
        assert all(
            by_id[f"missing:exercise-{index}"][field] is None
            for field in (
                "primary_muscle",
                "primary_action",
                "equipment_category",
                "load_type",
                "coach_equipment",
            )
        )

    with db.open_ledger(db.get_account(player_account_id)["ledger_id"]) as ledger:
        assert _stored_program_rows(ledger) == before


def _stored_program_rows(ledger):
    return tuple(
        tuple(
            tuple(row)
            for row in ledger.conn.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
        )
        for table in ("training_programs", "program_days", "program_exercises")
    )


def _without_coach_program_labels(program):
    stripped = copy.deepcopy(program)
    display_fields = (
        "primary_muscle",
        "primary_action",
        "equipment_category",
        "load_type",
        "coach_equipment",
    )
    days = stripped["days"] + [
        day for week in stripped.get("weeks", []) for day in week["days"]
    ]
    for day in days:
        for exercise in day["exercises"]:
            for field in display_fields:
                exercise.pop(field, None)
    return stripped


def test_coach_reads_program_as_published_by_current_coach(api, monkeypatch):
    client, _, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)
    _coach_generation(monkeypatch)
    published = _publish(client, coach_headers, assignment_id)
    assert published.status_code == 200, published.text

    response = client.get(f"/coach/assignments/{assignment_id}/program", headers=coach_headers)

    assert response.status_code == 200, response.text
    assert response.json()["program"]["provenance"] == "coach"


def test_active_program_read_is_not_recorded_as_a_coaching_action(api, recording_analytics):
    client, db, _ = api
    coach_headers, _, assignment_id, _, player_account_id = _assigned_player(api)
    player = db.get_account(player_account_id)
    with db.open_ledger(player["ledger_id"]) as ledger:
        ledger.save_training_program(_program().model_dump())
    event_count = len(recording_analytics.events)

    response = client.get(f"/coach/assignments/{assignment_id}/program", headers=coach_headers)

    assert response.status_code == 200, response.text
    assert len(recording_analytics.events) == event_count


def test_previous_coach_provenance_is_reported_without_identity(api):
    client, db, _ = api
    coach_headers, _, assignment_id, _, player_account_id = _assigned_player(api)
    player = db.get_account(player_account_id)
    previous_coach_id = "previous-coach-account-id"
    with db.open_ledger(player["ledger_id"]) as ledger:
        ledger.save_training_program(_program().model_dump(), published_by_coach_account_id=previous_coach_id)

    response = client.get(f"/coach/assignments/{assignment_id}/program", headers=coach_headers)

    assert response.status_code == 200, response.text
    assert response.json()["program"]["provenance"] == "automatic"
    assert previous_coach_id not in response.text


def test_empty_active_program_and_pending_draft_are_returned(api):
    client, db, _ = api
    coach_headers, _, assignment_id, _, player_account_id = _assigned_player(api)
    player = db.get_account(player_account_id)
    with db.open_ledger(player["ledger_id"]) as ledger:
        assert ledger.get_active_program() is None

    empty = client.get(f"/coach/assignments/{assignment_id}/program", headers=coach_headers)
    assert empty.status_code == 200, empty.text
    assert empty.json() == {
        "program": None,
        "has_draft": False,
        "cardio_suggestion": None,
        "weak_points": None,
        "focus_muscles": [],
    }

    created = client.post(f"/coach/assignments/{assignment_id}/program-draft", headers=coach_headers, json={})
    assert created.status_code == 200, created.text
    pending = client.get(f"/coach/assignments/{assignment_id}/program", headers=coach_headers)
    assert pending.status_code == 200, pending.text
    assert pending.json() == {
        "program": None,
        "has_draft": True,
        "cardio_suggestion": None,
        "weak_points": None,
        "focus_muscles": [],
    }


def test_active_program_read_uses_generic_assignment_denial(api):
    client, db, _ = api
    coach_headers, _, assignment_id, _, _ = _assigned_player(api)
    intruder_headers = _make_coach(client, db, "intruder", capacity=5)

    foreign = client.get(f"/coach/assignments/{assignment_id}/program", headers=intruder_headers)
    unknown = client.get("/coach/assignments/does-not-exist/program", headers=intruder_headers)
    ended_response = client.post(f"/coach/assignments/{assignment_id}/revoke", headers=coach_headers)
    ended = client.get(f"/coach/assignments/{assignment_id}/program", headers=coach_headers)

    assert ended_response.status_code == 200
    assert foreign.status_code == unknown.status_code == ended.status_code == 403
    assert foreign.json()["detail"] == unknown.json()["detail"] == ended.json()["detail"]
    assert foreign.json()["detail"] == coach_history_service.DENIED_ERROR


def _coached_walk(db, player_account_id, coach_account_id, feels):
    """A Coach's two-day Program on walk step 3, with today's cardio logged on it."""
    walk = {"machine": "treadmill", "minutes": 25, "speed_kmh": 4.0, "incline_pct": 8.0}
    program = _program().model_dump()
    first = program["days"][0]
    program["weekly_frequency"] = 2
    program["days"] = [
        {**copy.deepcopy(first), "day_order": order, "cardio": walk} for order in (1, 2)
    ]
    program["weeks"] = []
    with db.open_ledger(db.get_account(player_account_id)["ledger_id"]) as ledger:
        ledger.save_training_program(program, published_by_coach_account_id=coach_account_id)
    _log_walks(db, player_account_id, feels)


def _log_walks(db, player_account_id, feels):
    now = datetime.now(UTC).isoformat()
    with db.open_ledger(db.get_account(player_account_id)["ledger_id"]) as ledger:
        version = ledger.get_active_program().version
        for feel in feels:
            session_id = uuid.uuid4().hex
            ledger.conn.execute(
                "INSERT INTO workout_sessions (id,session_date,split_name,started_at,completed_at,"
                "program_version,program_week_order,program_day_order) VALUES (?,?,?,?,?,?,1,1)",
                (session_id, now[:10], "Full A", now, now, version),
            )
            ledger.log_session_cardio(session_id, [{"machine": "treadmill", "minutes": 25}], now)
            ledger.log_session_cardio_feel(session_id, feel, now)


def test_coach_uses_the_suggested_walk(api, monkeypatch):
    monkeypatch.setenv("CARDIO_STEPS_ENABLED", "1")
    client, db, _ = api
    coach_headers, player_headers, assignment_id, coach_id, player_id = _assigned_player(api)
    _coached_walk(db, player_id, coach_id, ["too_hard", "too_hard"])
    path = f"/coach/assignments/{assignment_id}/program"

    before = client.get(path, headers=coach_headers).json()
    offered = before["cardio_suggestion"]
    assert offered == {
        "program_version": before["program"]["version"], "from_step": 3, "to_step": 2,
        "reason": "too_hard",
        "before": {"speed_kmh": 4.0, "incline_pct": 8.0},
        "now": {"speed_kmh": 3.0, "incline_pct": 8.0},
    }
    answer = {"use": True, "program_version": offered["program_version"], "to_step": 2}
    used = client.post(f"{path}/cardio-suggestion", headers=coach_headers, json=answer)

    assert used.status_code == 200, used.text
    after = used.json()
    assert after["cardio_suggestion"] is None
    assert after["program"]["version"] == before["program"]["version"] + 1
    assert after["program"]["provenance"] == "coach"
    assert [day["cardio"]["speed_kmh"] for day in after["program"]["days"]] == [3.0, 3.0]
    assert [
        [exercise["exercise_id"] for exercise in day["exercises"]]
        for day in after["program"]["days"]
    ] == [["sq", "bp", "row"]] * 2
    assert [
        notice["kind"] for notice in db.list_assignment_notices(player_id)
    ].count("program_published") == 1
    # The Coach still controls the Program, so the Player gets no change card.
    active = client.get("/programs/active", headers=player_headers).json()
    assert active["player_controls_program"] is False
    assert active["cardio_step"] == {"step": 2, "ask_start": False, "change": None}

    again = client.post(f"{path}/cardio-suggestion", headers=coach_headers, json=answer)
    assert again.status_code == 409
    assert again.json()["error"] == "program_version_mismatch"


def test_not_now_hides_the_walk_suggestion_until_there_is_a_new_reason(api, monkeypatch):
    monkeypatch.setenv("CARDIO_STEPS_ENABLED", "1")
    client, db, _ = api
    coach_headers, _, assignment_id, coach_id, player_id = _assigned_player(api)
    _coached_walk(db, player_id, coach_id, ["too_hard", "too_hard"])
    path = f"/coach/assignments/{assignment_id}/program"
    before = client.get(path, headers=coach_headers).json()

    kept = client.post(
        f"{path}/cardio-suggestion", headers=coach_headers,
        json={"use": False, "program_version": before["program"]["version"], "to_step": 2},
    )

    assert kept.status_code == 200, kept.text
    assert kept.json() == {**before, "cardio_suggestion": None}
    assert db.list_assignment_notices(player_id) == []
    _log_walks(db, player_id, ["too_hard"])
    assert client.get(path, headers=coach_headers).json()["cardio_suggestion"] is None
    _log_walks(db, player_id, ["too_hard"])
    assert client.get(path, headers=coach_headers).json()["cardio_suggestion"]["to_step"] == 2


def test_another_coach_cannot_answer_the_walk_suggestion(api, monkeypatch):
    monkeypatch.setenv("CARDIO_STEPS_ENABLED", "1")
    client, db, _ = api
    _, _, assignment_id, coach_id, player_id = _assigned_player(api)
    _coached_walk(db, player_id, coach_id, ["too_hard", "too_hard"])
    other = _make_coach(client, db, "other")
    denied = client.post(
        f"/coach/assignments/{assignment_id}/program/cardio-suggestion", headers=other,
        json={"use": True, "program_version": 1, "to_step": 2},
    )
    assert denied.status_code == 403
    with db.open_ledger(db.get_account(player_id)["ledger_id"]) as ledger:
        assert ledger.get_active_program().version == 1
