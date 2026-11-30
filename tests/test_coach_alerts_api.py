"""Coach missed-day alert centre and roster badge contract tests (ticket #31, ADR 030).

Exercises the public FastAPI surface: catalog-only alert listing across the new /
acknowledged / resolved states, acknowledge and resolve transitions with
idempotency, roster badge fields, the generic denial for unknown/foreign/ended
assignments, and that no alert or roster read mounts a player ledger.
"""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from database.database_manager import DatabaseManager
from service import alert_sweep
from service import coach as coach_service
from service.assignments import DENIED_ERROR
from svc.app import create_app
from svc.dependencies import get_db

TEST_JWT_SECRET = "test-secret-key-0123456789abcdef"
ALL_DAYS = [1, 2, 3, 4, 5, 6, 7]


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


def _register(client, username, password="correct-horse-1"):
    resp = client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": username, "password": password})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _authed(token):
    return {"Authorization": f"Bearer {token}"}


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


def _assign(api, coach_name="coach", player_name="p1"):
    client, db = api
    coach_headers = _make_coach(client, db, coach_name)
    token = client.post("/coach/assignments/invites", headers=coach_headers).json()["token"]
    player = _register(client, player_name)
    player_headers = _authed(player["access_token"])
    redeemed = client.post(
        "/assignments/invites/redeem", headers=player_headers, json={"token": token, "consent": True}
    )
    assert redeemed.status_code == 200, redeemed.text
    assignment_id = redeemed.json()["assignment"]["assignment_id"]
    coach_account_id = db.get_active_account_by_username(coach_name)["account_id"]
    return coach_headers, player_headers, assignment_id, coach_account_id


def _seed_alert(api, days_ago=5, coach_name="coach", player_name="p1"):
    client, db = api
    coach_headers, player_headers, assignment_id, coach_account_id = _assign(
        api, coach_name=coach_name, player_name=player_name
    )
    now = datetime.now(UTC)
    started = now - timedelta(days=days_ago)
    db.catalog_conn.execute(
        "UPDATE assignments SET started_at = ? WHERE assignment_id = ?",
        (started.isoformat(), assignment_id),
    )
    db.catalog_conn.commit()
    db.switch_user(player_name)
    db.ledger.append_training_schedule(
        player_name,
        ALL_DAYS,
        "UTC",
        (started.date() - timedelta(days=1)).isoformat(),
        "2026-01-01T00:00:00+00:00",
    )
    counts = alert_sweep.run_sweep(db, now=now)
    assert counts["alerts_created"] == 1, counts
    alert = [
        row
        for row in db.list_coach_alerts(coach_account_id, ("new",))
        if row["kind"] == "missed_expected_days"
    ][0]
    return coach_headers, player_headers, assignment_id, coach_account_id, alert


def test_list_alerts_defaults_to_new_and_acknowledged(api):
    coach_headers, _, _, _, alert = _seed_alert(api)
    client, db = api

    default = client.get("/coach/alerts", headers=coach_headers)
    assert default.status_code == 200, default.text
    alerts = default.json()["alerts"]
    assert [row["alert_id"] for row in alerts] == [alert["alert_id"]]
    assert alerts[0]["state"] == "new"
    assert alerts[0]["player_username"] == "p1"
    assert alerts[0]["missed_count"] == 4
    assert alerts[0]["streak_start_date"] == alert["details"]["streak_start_date"]

    resolved = client.get("/coach/alerts?state=resolved", headers=coach_headers)
    assert resolved.status_code == 200
    assert resolved.json()["alerts"] == []

    assert client.get("/coach/alerts?state=bogus", headers=coach_headers).status_code == 400


def test_acknowledge_and_resolve_transitions_are_idempotent(api):
    coach_headers, _, _, _, alert = _seed_alert(api)
    client, db = api
    base = f"/coach/alerts/{alert['alert_id']}"

    acknowledged = client.post(f"{base}/acknowledge", headers=coach_headers)
    assert acknowledged.status_code == 200, acknowledged.text
    assert acknowledged.json()["state"] == "acknowledged"
    assert acknowledged.json()["acknowledged_at"] is not None
    assert acknowledged.json()["message_code"] == "coach_alert.missed_expected_days.v1"
    again = client.post(f"{base}/acknowledge", headers=coach_headers)
    assert again.status_code == 200
    assert again.json()["state"] == "acknowledged"
    assert again.json()["acknowledged_at"] == acknowledged.json()["acknowledged_at"]
    assert again.json()["message_params"] == acknowledged.json()["message_params"]

    resolved = client.post(f"{base}/resolve", headers=coach_headers)
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["state"] == "resolved"
    assert resolved.json()["resolved_by"] == "coach"
    assert resolved.json()["message_code"] == "coach_alert.missed_expected_days.v1"
    assert resolved.json()["message_params"] == acknowledged.json()["message_params"]
    resolved_again = client.post(f"{base}/resolve", headers=coach_headers)
    assert resolved_again.status_code == 200
    assert resolved_again.json()["state"] == "resolved"
    # A resolved alert stays resolved even when acknowledged again.
    still_resolved = client.post(f"{base}/acknowledge", headers=coach_headers)
    assert still_resolved.status_code == 200
    assert still_resolved.json()["state"] == "resolved"


def test_roster_entries_expose_badge_fields(api):
    coach_headers, _, _, _, _ = _seed_alert(api)
    client, db = api

    roster = client.get("/coach/assignments", headers=coach_headers)
    assert roster.status_code == 200, roster.text
    rows = roster.json()["assignments"]
    assert len(rows) == 1
    assert rows[0]["alerts_new"] == 1
    assert rows[0]["alerts_acknowledged"] == 0
    assert rows[0]["current_missed_streak"] == 4


def test_alert_and_roster_reads_never_open_a_player_ledger(api, monkeypatch):
    coach_headers, _, _, _, alert = _seed_alert(api)
    client, db = api

    mounted: list[str] = []
    real_open_ledger = db.open_ledger

    def spy(ledger_id):
        mounted.append(str(ledger_id))
        return real_open_ledger(ledger_id)

    monkeypatch.setattr(db, "open_ledger", spy)

    assert client.get("/coach/alerts", headers=coach_headers).status_code == 200
    assert client.get("/coach/assignments", headers=coach_headers).status_code == 200
    assert client.post(f"/coach/alerts/{alert['alert_id']}/acknowledge", headers=coach_headers).status_code == 200
    assert client.post(f"/coach/alerts/{alert['alert_id']}/resolve", headers=coach_headers).status_code == 200

    assert "p1" not in mounted
    assert mounted == ["coach"] * len(mounted)


def test_unknown_foreign_and_ended_alerts_deny_generically(api):
    coach_headers, _, assignment_id, _, alert = _seed_alert(api)
    client, db = api
    base = f"/coach/alerts/{alert['alert_id']}"

    unknown = client.post("/coach/alerts/does-not-exist/acknowledge", headers=coach_headers)
    assert unknown.status_code == 403
    assert unknown.json()["detail"] == DENIED_ERROR

    intruder_headers = _make_coach(client, db, "intruder")
    foreign_acknowledged = client.post(f"{base}/acknowledge", headers=intruder_headers)
    assert foreign_acknowledged.status_code == 403
    assert foreign_acknowledged.json()["detail"] == DENIED_ERROR
    foreign = client.post(f"{base}/resolve", headers=intruder_headers)
    assert foreign.status_code == 403
    assert foreign.json()["detail"] == DENIED_ERROR
    assert client.get("/coach/alerts", headers=intruder_headers).json()["alerts"] == []

    assert client.post(f"/coach/assignments/{assignment_id}/revoke", headers=coach_headers).status_code == 200
    ended_acknowledged = client.post(f"{base}/acknowledge", headers=coach_headers)
    assert ended_acknowledged.status_code == 403
    assert ended_acknowledged.json()["detail"] == DENIED_ERROR
    ended = client.post(f"{base}/resolve", headers=coach_headers)
    assert ended.status_code == 403
    assert ended.json()["detail"] == DENIED_ERROR
    # The ended assignment's alert disappears from the listing entirely.
    assert client.get("/coach/alerts?state=new&state=acknowledged&state=resolved", headers=coach_headers).json()["alerts"] == []


def test_unknown_kind_and_invalid_alert_evidence_use_safe_api_fallbacks(api):
    coach_headers, _, assignment_id, coach_account_id, _ = _seed_alert(api)
    client, db = api
    player_account_id = db.get_active_account_by_username("p1")["account_id"]
    now_iso = datetime.now(UTC).isoformat()
    db.insert_coach_alert(
        "unknown-kind-alert",
        assignment_id,
        coach_account_id,
        player_account_id,
        "future_alert_kind",
        "unknown-kind",
        {},
        now_iso,
    )
    db.insert_coach_alert(
        "invalid-deload-alert",
        assignment_id,
        coach_account_id,
        player_account_id,
        "deload_recommended",
        "invalid-deload",
        {
            "reason_code": ["private_future_reason"],
            "reason": "System fatigue",
            "recent_readiness_avg": 2.2,
            "player_deload_choice": {"choice": ["invalid"]},
        },
        now_iso,
    )
    db.insert_coach_alert(
        "missing-regression-name-alert",
        assignment_id,
        coach_account_id,
        player_account_id,
        "performance_regression",
        "missing-regression-name",
        {"e1rm_delta": -2.1, "status_badge": "OVERSHOOT"},
        now_iso,
    )

    response = client.get("/coach/alerts", headers=coach_headers)
    assert response.status_code == 200, response.text
    alerts = {row["alert_id"]: row for row in response.json()["alerts"]}

    unknown_kind = alerts["unknown-kind-alert"]
    assert unknown_kind["message_code"] is None
    assert unknown_kind["message_params"] == {}
    assert unknown_kind["message_fallback"] == "Alert details are unavailable."

    invalid_evidence = alerts["invalid-deload-alert"]
    assert invalid_evidence["message_code"] is None
    assert invalid_evidence["message_params"] == {}
    assert invalid_evidence["message_fallback"] == "Deload recommended — System fatigue"
    assert "private_future_reason" not in str(invalid_evidence)

    missing_regression_name = alerts["missing-regression-name-alert"]
    assert missing_regression_name["message_code"] is None
    assert missing_regression_name["message_params"] == {}
    assert missing_regression_name["message_fallback"] == (
        "Performance regression — Exercise: e1RM −2.1 kg (OVERSHOOT)"
    )


def test_non_coach_cannot_read_alerts(api):
    client, db = api
    player = _register(client, "p1")
    response = client.get("/coach/alerts", headers=_authed(player["access_token"]))
    assert response.status_code == 403
    assert response.json()["detail"] == "Coach capability required."


def _seed_training_profile(db, player_name="p1", **fields):
    db.switch_user(player_name)
    db.ledger.upsert_player_profile(fields)


def _stub_profile_rebuild(monkeypatch):
    monkeypatch.setattr("service.profile.generate_program_draft_pipeline", lambda _request, **kwargs: (None, None))


def _profile_alerts(client, coach_headers, states=None):
    path = "/coach/alerts"
    if states:
        path += "?" + "&".join(f"state={state}" for state in states)
    response = client.get(path, headers=coach_headers)
    assert response.status_code == 200, response.text
    return [alert for alert in response.json()["alerts"] if alert["kind"] == "profile_change"]


def test_profile_change_alert_projects_only_changed_training_profile_fields(api, monkeypatch):
    client, db = api
    coach_headers, player_headers, _, coach_account_id = _assign(api)
    _seed_training_profile(
        db,
        equipment_access="Commercial gym",
        injuries_or_limitations="None",
        current_goal="Get stronger",
        weight_kg=70,
    )
    _stub_profile_rebuild(monkeypatch)

    response = client.put("/profile", headers=player_headers, json={
        "equipment_access": "Home gym",
        "injuries_or_limitations": "Left knee pain",
        "current_goal": "Build muscle",
        "weight_kg": 74,
    })

    assert response.status_code == 200, response.text
    alerts = _profile_alerts(client, coach_headers)
    assert len(alerts) == 1
    assert alerts[0]["profile_changes"] == {
        "equipment_access": {"before": "Commercial gym", "after": "Home gym"},
        "injuries_or_limitations": {"before": "None", "after": "Left knee pain"},
    }
    assert alerts[0]["message_code"] == "coach_alert.profile_change.v1"
    assert alerts[0]["message_params"] == {
        "changed_fields": ["injuries_or_limitations", "equipment_access"]
    }
    assert alerts[0]["message_fallback"] == "Training profile changed."
    assert "Left knee pain" not in str(alerts[0]["message_params"])
    assert "Left knee pain" not in alerts[0]["message_fallback"]
    assert not ({"current_goal", "weight_kg"} & alerts[0].keys())
    notices = [
        notice
        for notice in db.list_assignment_notices(coach_account_id)
        if notice["kind"] == "profile_change"
    ]
    assert len(notices) == 1
    assert notices[0]["message_code"] == "assignment_notice.profile_change.v1"
    assert notices[0]["message_params"] == {"player_name": "p1"}


def test_profile_change_episode_deduplicates_and_starts_new_episode_after_resolution(api, monkeypatch):
    client, db = api
    coach_headers, player_headers, assignment_id, _ = _assign(api)
    _seed_training_profile(db, equipment_access="Commercial gym", injuries_or_limitations="None")
    _stub_profile_rebuild(monkeypatch)

    for access in ("Home gym", "Bodyweight only"):
        response = client.put("/profile", headers=player_headers, json={"equipment_access": access})
        assert response.status_code == 200, response.text
    alerts = _profile_alerts(client, coach_headers)
    assert len(alerts) == 1
    assert alerts[0]["profile_changes"] == {
        "equipment_access": {"before": "Commercial gym", "after": "Bodyweight only"},
    }

    resolved = client.post(f"/coach/alerts/{alerts[0]['alert_id']}/resolve", headers=coach_headers)
    assert resolved.status_code == 200
    reopened = client.put("/profile", headers=player_headers, json={"equipment_access": "Home gym"})
    assert reopened.status_code == 200, reopened.text
    all_alerts = _profile_alerts(client, coach_headers, ("new", "resolved"))
    assert len(all_alerts) == 2
    assert {alert["state"] for alert in all_alerts} == {"new", "resolved"}
    assert len({alert["alert_id"] for alert in all_alerts}) == 2


def test_profile_change_revert_system_resolves_empty_episode(api, monkeypatch):
    client, db = api
    coach_headers, player_headers, _, _ = _assign(api)
    _seed_training_profile(db, equipment_access="Commercial gym", injuries_or_limitations="None")
    _stub_profile_rebuild(monkeypatch)

    for access in ("Home gym", "Commercial gym"):
        response = client.put("/profile", headers=player_headers, json={"equipment_access": access})
        assert response.status_code == 200, response.text

    assert _profile_alerts(client, coach_headers) == []
    resolved = _profile_alerts(client, coach_headers, ("resolved",))
    assert len(resolved) == 1
    assert resolved[0]["resolved_by"] == "system"
    assert resolved[0]["profile_changes"] == {}


def test_profile_change_from_unset_injury_value_fires_and_ai_excludes_evidence(api, monkeypatch):
    client, db = api
    coach_headers, player_headers, _, coach_account_id = _assign(api)
    _seed_training_profile(db, equipment_access="Commercial gym")
    _stub_profile_rebuild(monkeypatch)

    response = client.put(
        "/profile", headers=player_headers, json={"injuries_or_limitations": "Left knee pain"}
    )
    assert response.status_code == 200, response.text
    alerts = _profile_alerts(client, coach_headers)
    assert len(alerts) == 1
    assert alerts[0]["profile_changes"]["injuries_or_limitations"] == {
        "before": "None", "after": "Left knee pain"
    }

    from service import coach_ai

    assert "profile_changes" not in coach_ai._ALERT_EVIDENCE_FIELDS
    rendered = coach_ai._render_alerts({"alerts": alerts})
    assert "Left knee pain" not in "\n".join(rendered)
    assert coach_account_id == db.get_active_account_by_username("coach")["account_id"]


def test_chat_injury_and_profile_status_change_share_one_coach_alert(api):
    client, _db = api
    coach_headers, player_headers, _, _ = _assign(api, "injury-coach", "injury-player")

    chat = client.post(
        "/chat/messages",
        headers=player_headers,
        json={"content": "My right knee has sharp pain when I squat."},
    )
    assert chat.status_code == 200, chat.text
    records = client.get("/profile/injuries", headers=player_headers).json()
    assert len(records) == 1
    injury = records[0]
    assert injury["body_area"] == "knee"

    updated = client.put(
        f"/profile/injuries/{injury['id']}",
        headers=player_headers,
        json={
            "body_area": "knee",
            "description": injury["description"],
            "status": "physician_seen",
        },
    )
    assert updated.status_code == 200, updated.text
    alerts = _profile_alerts(client, coach_headers)
    assert len(alerts) == 1
    assert alerts[0]["injury_changes"][injury["id"]]["status"] == "physician_seen"

    unrelated_update = client.post(
        "/chat/messages",
        headers=player_headers,
        json={"content": "I cleared my schedule."},
    )
    assert unrelated_update.status_code == 200, unrelated_update.text
    assert client.get("/profile/injuries", headers=player_headers).json()[0]["status"] == "physician_seen"

    cleared_by_doctor = client.post(
        "/chat/messages",
        headers=player_headers,
        json={"content": "My knee was cleared by a physician."},
    )
    assert cleared_by_doctor.status_code == 200, cleared_by_doctor.text
    assert client.get("/profile/injuries", headers=player_headers).json()[0]["status"] == "physician_seen"

    physician_update = client.post(
        "/chat/messages",
        headers=player_headers,
        json={"content": "ركبتي خفيت."},
    )
    assert physician_update.status_code == 200, physician_update.text
    assert client.get("/profile/injuries", headers=player_headers).json()[0]["status"] == "physician_seen"
    resolution_prompt = client.post(
        "/chat/messages",
        headers=player_headers,
        json={"content": "My physician fully cleared my knee injury."},
    )
    assert "Do you confirm" in resolution_prompt.text
    assert client.get("/profile/injuries", headers=player_headers).json()[0]["status"] == "physician_seen"
    confirmed = client.post("/chat/messages", headers=player_headers, json={"content": "yes"})
    assert confirmed.status_code == 200, confirmed.text
    alerts = _profile_alerts(client, coach_headers)
    assert len(alerts) == 1
    assert alerts[0]["injury_changes"][injury["id"]]["status"] == "resolved"
    assert alerts[0]["injury_changes"][injury["id"]]["previous_status"] == "reported"

    profile_created = client.post(
        "/profile/injuries",
        headers=player_headers,
        json={"body_area": "shoulder", "description": "Shoulder pain during pressing"},
    )
    assert profile_created.status_code == 201, profile_created.text
    alerts = _profile_alerts(client, coach_headers)
    assert len(alerts) == 1
    assert alerts[0]["injury_changes"][profile_created.json()["id"]]["status"] == "reported"


def test_each_exercise_clearance_change_alerts_only_the_active_assignment(api):
    client, db = api
    coach_headers, player_headers, assignment_id, _ = _assign(
        api, "clearance-coach", "clearance-player"
    )
    other_coach_headers = _make_coach(client, db, "clearance-other-coach")
    injury_response = client.post(
        "/profile/injuries",
        headers=player_headers,
        json={"body_area": "knee", "description": "Knee pain during training"},
    )
    assert injury_response.status_code == 201, injury_response.text
    injury_id = injury_response.json()["id"]
    player = db.get_active_account_by_username("clearance-player")
    with db.open_ledger(player["ledger_id"]) as ledger:
        from service import injuries as injuries_service

        clearance = injuries_service.create_exercise_clearance(
            db,
            ledger,
            injury_id,
            player_account_id=player["account_id"],
            exercise_name="Leg Curl",
            original_wording="My physician said no leg curls.",
            verdict="not_cleared",
            exercise_id="leg-curl",
        )
    assert clearance is not None
    edited = client.put(
        f"/profile/injuries/{injury_id}/clearances/{clearance['id']}",
        headers=player_headers,
        json={
            "exercise_name": "Leg Curl",
            "original_wording": "My physician said no leg curls.",
            "verdict": "cleared_with_limits",
            "note": "Light load only",
        },
    )
    assert edited.status_code == 200, edited.text

    alerts = _profile_alerts(client, coach_headers)
    clearance_alerts = [alert for alert in alerts if alert.get("clearance_changes")]
    assert len(clearance_alerts) == 2
    assert {alert["clearance_changes"][0]["verdict"] for alert in clearance_alerts} == {
        "not_cleared", "cleared_with_limits"
    }
    summary = client.get(
        f"/coach/assignments/{assignment_id}/player/summary", headers=coach_headers
    )
    assert summary.status_code == 200, summary.text
    assert any(
        row["verdict"] == "cleared_with_limits"
        for injury in summary.json()["injuries"]
        for row in injury["clearances"]
    )
    assert _profile_alerts(client, other_coach_headers) == []
    denied = client.get(
        f"/coach/assignments/{assignment_id}/player/summary",
        headers=other_coach_headers,
    )
    assert denied.status_code == 403
    deleted = client.delete(
        f"/profile/injuries/{injury_id}/clearances/{clearance['id']}",
        headers=player_headers,
    )
    assert deleted.status_code == 204
    final_alerts = _profile_alerts(client, coach_headers)
    clearance_alerts = [alert for alert in final_alerts if alert.get("clearance_changes")]
    assert len(clearance_alerts) == 3
    assert {alert["clearance_changes"][0]["change"] for alert in clearance_alerts} == {
        "created", "updated", "deleted"
    }

def test_profile_change_does_not_fire_for_goal_weight_or_unassigned_player(api, monkeypatch):
    client, db = api
    coach_headers, player_headers, _, _ = _assign(api)
    _seed_training_profile(
        db,
        equipment_access="Commercial gym",
        injuries_or_limitations="None",
        current_goal="Get stronger",
        weight_kg=70,
    )
    _stub_profile_rebuild(monkeypatch)
    for body in ({"current_goal": "Build muscle"}, {"weight_kg": 72}):
        assert client.put("/profile", headers=player_headers, json=body).status_code == 200
    assert _profile_alerts(client, coach_headers) == []

    unassigned = _register(client, "unassigned")
    unassigned_headers = _authed(unassigned["access_token"])
    _seed_training_profile(db, "unassigned", equipment_access="Commercial gym")
    response = client.put(
        "/profile", headers=unassigned_headers, json={"injuries_or_limitations": "Shoulder limitation"}
    )
    assert response.status_code == 200, response.text
    assert _profile_alerts(client, coach_headers) == []


def test_area_and_description_edits_do_not_change_the_coach_alert(api):
    client, _db = api
    coach_headers, player_headers, _, _ = _assign(api, "edit-coach", "edit-player")
    created = client.post(
        "/profile/injuries",
        headers=player_headers,
        json={"body_area": "knee", "description": "Pain during squats"},
    )
    assert created.status_code == 201, created.text
    injury_id = created.json()["id"]
    initial_alerts = _profile_alerts(client, coach_headers)
    assert len(initial_alerts) == 1
    initial_change = initial_alerts[0]["injury_changes"][injury_id]

    edited = client.put(
        f"/profile/injuries/{injury_id}",
        headers=player_headers,
        json={
            "body_area": "shoulder",
            "description": "Shoulder feels sore during presses",
            "status": "reported",
        },
    )
    assert edited.status_code == 200, edited.text
    alerts_after_edit = _profile_alerts(client, coach_headers)
    assert len(alerts_after_edit) == 1
    assert alerts_after_edit[0]["injury_changes"][injury_id] == initial_change


def test_profile_alert_write_failure_does_not_block_training_profile_edit(api, monkeypatch):
    client, db = api
    _, player_headers, _, _ = _assign(api)
    _seed_training_profile(db, equipment_access="Commercial gym", injuries_or_limitations="None")
    _stub_profile_rebuild(monkeypatch)
    monkeypatch.setattr(db, "insert_coach_alert", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError()))

    response = client.put("/profile", headers=player_headers, json={"equipment_access": "Home gym"})

    assert response.status_code == 200, response.text
    assert response.json()["profile"]["equipment_access"] == "Home gym"


def test_weight_trend_alert_fires_with_evidence_and_respects_fourteen_day_cooldown(
    api, monkeypatch
):
    from service import weight_history, weight_trend_alerts

    class FrozenDateTime(datetime):
        current = datetime(2026, 5, 15, 12, tzinfo=UTC)

        @classmethod
        def now(cls, tz=None):
            return cls.current if tz else cls.current.replace(tzinfo=None)

    monkeypatch.setattr(weight_history, "datetime", FrozenDateTime)
    monkeypatch.setattr(weight_trend_alerts, "datetime", FrozenDateTime)
    client, db = api
    coach_headers, player_headers, _, coach_account_id = _assign(api)
    _seed_training_profile(
        db, target_weight_kg=70.0, weight_kg=74.0, current_goal="Build strength"
    )
    with db.open_ledger("p1") as ledger:
        ledger.upsert_weight_history_entry("2026-05-01", 70.0)
        ledger.upsert_weight_history_entry("2026-05-02", 72.0)
        ledger.upsert_weight_history_entry("2026-05-15", 74.0)

    first = client.post("/profile/weight", headers=player_headers, json={"weight_kg": 75.0})

    assert first.status_code == 200, first.text
    alerts = client.get("/coach/alerts", headers=coach_headers).json()["alerts"]
    assert len(alerts) == 1
    alert = alerts[0]
    assert alert["kind"] == "weight_off_target_trend"
    assert alert["target_weight_kg"] == 70.0
    assert alert["weight_points"] == [
        {"date": "2026-05-02", "weight_kg": 72.0},
        {"date": "2026-05-15", "weight_kg": 75.0},
    ]
    assert alert["message_code"] == "coach_alert.weight_off_target_trend.v1"
    assert alert["message_params"] == {
        "distance_change_kg": 3.0,
        "target_weight_kg": 70.0,
        "window_days": 14,
        "threshold_kg": 1.0,
    }
    assert len(db.list_coach_alerts(coach_account_id, ("new",))) == 1

    FrozenDateTime.current = datetime(2026, 5, 22, 12, tzinfo=UTC)
    second = client.post(
        "/profile/weight", headers=player_headers, json={"weight_kg": 76.0}
    )
    assert second.status_code == 200, second.text
    assert len(client.get("/coach/alerts", headers=coach_headers).json()["alerts"]) == 1
    assert len(db.list_coach_alerts(coach_account_id, ("new",))) == 1


def test_delete_injury_is_player_scoped_cascades_clearances_and_alerts(api):
    from service import injuries as injuries_service

    client, db = api
    coach_headers, player_headers, assignment_id, _ = _assign(
        api, "injury-delete-coach", "injury-delete-player"
    )
    injury_response = client.post(
        "/profile/injuries",
        headers=player_headers,
        json={"body_area": "knee", "description": "mistaken knee record"},
    )
    assert injury_response.status_code == 201
    injury_id = injury_response.json()["id"]
    player = db.get_active_account_by_username("injury-delete-player")
    with db.open_ledger(player["ledger_id"]) as ledger:
        ledger.upsert_player_profile({"movement_restrictions": ["Knee flexion"]})
        ledger.conn.execute(
            "UPDATE injury_records SET source_event_key = ? WHERE id = ?",
            ("chat:replayed-injury-event", injury_id),
        )
        ledger.conn.commit()
        clearance = injuries_service.create_exercise_clearance(
            db,
            ledger,
            injury_id,
            player_account_id=player["account_id"],
            exercise_name="Squat",
            original_wording="Doctor said squat is okay",
            verdict="cleared",
        )
    assert clearance is not None

    other_player = _register(client, "injury-delete-other")
    other_headers = _authed(other_player["access_token"])
    denied = client.delete(f"/profile/injuries/{injury_id}", headers=other_headers)
    assert denied.status_code == 404

    deleted = client.delete(f"/profile/injuries/{injury_id}", headers=player_headers)
    assert deleted.status_code == 204
    assert client.get("/profile/injuries", headers=player_headers).json() == []
    assert client.get("/profile", headers=player_headers).json()["movement_restrictions"] == [
        "Knee flexion"
    ]
    coach_summary = client.get(
        f"/coach/assignments/{assignment_id}/player/summary", headers=coach_headers
    )
    assert coach_summary.status_code == 200, coach_summary.text
    assert coach_summary.json()["injuries"] == []
    with db.open_ledger(player["ledger_id"]) as ledger:
        assert ledger.get_injury_record(injury_id) is None
        assert ledger.get_exercise_clearance(clearance["id"]) is None
        replay = injuries_service.create_injury(
            db,
            ledger,
            player_account_id=player["account_id"],
            body_area="knee",
            description="mistaken knee record",
            source_event_key="chat:replayed-injury-event",
        )
        assert replay is None
        import json
        from agent.player_tools import build_player_read_tools

        tools, _ = build_player_read_tools(ledger)
        profile_tool = next(tool for tool in tools if tool.name == "get_player_profile")
        assert json.loads(profile_tool.invoke({"sections": ["Limitations"]}))["injuries"] == []
    alerts = _profile_alerts(client, coach_headers)
    assert any(
        (alert.get("injury_changes") or {}).get(injury_id, {}).get("change") == "deleted"
        for alert in alerts
    ), alerts


def test_create_injury_route_handles_a_suppressed_deleted_source(api, monkeypatch):
    client, _ = api
    player_headers = _authed(_register(client, "suppressed-injury-source")["access_token"])
    monkeypatch.setattr("service.injuries.create_injury", lambda *args, **kwargs: None)

    response = client.post(
        "/profile/injuries",
        headers=player_headers,
        json={"body_area": "knee", "description": "Knee pain"},
    )

    assert response.status_code == 409


def test_weight_trend_alert_skips_toward_target_and_without_active_assignment(
    api, monkeypatch
):
    from service import weight_history, weight_trend_alerts

    class FrozenDateTime(datetime):
        current = datetime(2026, 5, 15, 12, tzinfo=UTC)

        @classmethod
        def now(cls, tz=None):
            return cls.current if tz else cls.current.replace(tzinfo=None)

    monkeypatch.setattr(weight_history, "datetime", FrozenDateTime)
    monkeypatch.setattr(weight_trend_alerts, "datetime", FrozenDateTime)
    client, db = api
    coach_headers, player_headers, _, _ = _assign(api)
    _seed_training_profile(db, target_weight_kg=70.0, weight_kg=73.0)
    with db.open_ledger("p1") as ledger:
        ledger.upsert_weight_history_entry("2026-05-02", 75.0)
        ledger.upsert_weight_history_entry("2026-05-15", 73.0)

    toward = client.post(
        "/profile/weight", headers=player_headers, json={"weight_kg": 72.0}
    )
    assert toward.status_code == 200, toward.text
    assert client.get("/coach/alerts", headers=coach_headers).json()["alerts"] == []


def test_weight_trend_alert_requires_points_at_least_seven_days_apart(api, monkeypatch):
    from service import weight_history, weight_trend_alerts

    class FrozenDateTime(datetime):
        current = datetime(2026, 5, 15, 12, tzinfo=UTC)

        @classmethod
        def now(cls, tz=None):
            return cls.current if tz else cls.current.replace(tzinfo=None)

    monkeypatch.setattr(weight_history, "datetime", FrozenDateTime)
    monkeypatch.setattr(weight_trend_alerts, "datetime", FrozenDateTime)
    client, db = api
    coach_headers, player_headers, _, _ = _assign(api)
    _seed_training_profile(db, target_weight_kg=70.0, weight_kg=74.0)
    with db.open_ledger("p1") as ledger:
        ledger.upsert_weight_history_entry("2026-05-09", 72.0)
        ledger.upsert_weight_history_entry("2026-05-15", 74.0)

    response = client.post(
        "/profile/weight", headers=player_headers, json={"weight_kg": 75.0}
    )

    assert response.status_code == 200, response.text
    assert client.get("/coach/alerts", headers=coach_headers).json()["alerts"] == []

    solo = _register(client, "solo_player")
    solo_headers = _authed(solo["access_token"])
    _seed_training_profile(db, "solo_player", target_weight_kg=70.0, weight_kg=74.0)
    with db.open_ledger("solo_player") as ledger:
        ledger.upsert_weight_history_entry("2026-05-02", 72.0)
        ledger.upsert_weight_history_entry("2026-05-15", 74.0)
    unassigned = client.post(
        "/profile/weight", headers=solo_headers, json={"weight_kg": 75.0}
    )
    assert unassigned.status_code == 200, unassigned.text
    assert client.get("/coach/alerts", headers=coach_headers).json()["alerts"] == []


def test_revoked_assignment_gets_no_weight_trend_alert(api, monkeypatch):
    from service import weight_history, weight_trend_alerts

    class FrozenDateTime(datetime):
        current = datetime(2026, 5, 15, 12, tzinfo=UTC)

        @classmethod
        def now(cls, tz=None):
            return cls.current if tz else cls.current.replace(tzinfo=None)

    monkeypatch.setattr(weight_history, "datetime", FrozenDateTime)
    monkeypatch.setattr(weight_trend_alerts, "datetime", FrozenDateTime)
    client, db = api
    coach_headers, player_headers, _, _ = _assign(api)
    _seed_training_profile(db, target_weight_kg=70.0, weight_kg=74.0)
    with db.open_ledger("p1") as ledger:
        ledger.upsert_weight_history_entry("2026-05-02", 72.0)
        ledger.upsert_weight_history_entry("2026-05-15", 74.0)

    ended = client.post("/assignments/me/end", headers=player_headers)
    assert ended.status_code == 200, ended.text
    response = client.post(
        "/profile/weight", headers=player_headers, json={"weight_kg": 75.0}
    )

    assert response.status_code == 200, response.text
    assert client.get("/coach/alerts", headers=coach_headers).json()["alerts"] == []


def test_profile_change_compares_structured_equipment_values_by_value():
    from service.profile_change_alerts import changed_fields

    before = {"equipment_access": {"gym": "home", "options": ["rack", "bench"]}}
    after = {"equipment_access": {"options": ["rack", "bench"], "gym": "home"}}

    assert changed_fields(before, after) == {}
    assert changed_fields(
        {"equipment_access": None}, {"equipment_access": "Home gym"}
    ) == {"equipment_access": {"before": None, "after": "Home gym"}}
