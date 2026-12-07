"""Self-coach slip alerts for a lifter without a Coach (#741, ADR 127)."""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from database import push as push_storage
from database.database_manager import DatabaseManager
from database.migration_manager import MIGRATION_REGISTRY
from service import self_alerts
from service.self_alerts import Observation
from svc.app import create_app
from svc.dependencies import get_db

TEST_JWT_SECRET = "test-secret-key-0123456789abcdef"
ALL_DAYS = [1, 2, 3, 4, 5, 6, 7]
NOW = datetime(2026, 11, 29, 12, tzinfo=UTC)


@pytest.fixture
def api(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    from svc.rate_limit import limiter

    limiter._storage.reset()
    catalog_path = tmp_path / "catalog.db"
    conn = sqlite3.connect(catalog_path)
    conn.execute(
        "CREATE TABLE exercises (id TEXT PRIMARY KEY, name TEXT, body_part TEXT, target_muscle TEXT,"
        " equipment TEXT, image_path TEXT, gif_path TEXT, instructions TEXT);"
    )
    conn.execute("CREATE TABLE exercise_secondary_muscles (exercise_id TEXT, muscle TEXT);")
    conn.commit()
    conn.close()
    db = DatabaseManager(catalog_path=catalog_path, ledgers_dir=tmp_path / "users",
                         backups_dir=tmp_path / "backups", default_ledger_id="bootstrap")
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    try:
        with TestClient(app) as client:
            yield client, db
    finally:
        # Later test files register accounts under the same rate limit.
        limiter._storage.reset()
        if db.ledger_conn is not None:
            db.ledger_conn.close()
        db.catalog_conn.close()


def _register(client, username):
    response = client.post("/auth/register", json={"trainee_id": username, "password": "correct-horse-1"})
    assert response.status_code == 201, response.text
    account_id = client.app.dependency_overrides[get_db]().get_active_account_by_username(username)["account_id"]
    return account_id, {"Authorization": f"Bearer {response.json()['access_token']}"}


def _lifter(api, username="lifter"):
    client, db = api
    account_id, headers = _register(client, username)
    ledger_id = db.get_account(account_id)["ledger_id"]
    db.switch_user(ledger_id)
    # Every day is a training day from a week ago, and nothing was logged.
    db.ledger.append_training_schedule(ledger_id, ALL_DAYS, "UTC",
                                       (NOW.date() - timedelta(days=7)).isoformat(), "2026-01-01T00:00:00+00:00")
    return db.get_account(account_id), headers


def _intents(db, account):
    with db.open_ledger(account["ledger_id"]) as ledger:
        return [intent["event"] for intent in ledger.pending_push_intents()]


def _apply(db, account, kind, observation, now=NOW):
    with db.open_ledger(account["ledger_id"]) as ledger:
        with ledger.ledger_transaction(immediate=True):
            return self_alerts.apply(ledger, account["account_id"], kind, observation, now)


def test_an_episode_opens_once_updates_quietly_and_resolves_on_recovery(api):
    _, db = api
    account, _ = _lifter(api)
    missed = Observation(severity=2, details={"days": 2}, episode="2026-11-27")
    assert _apply(db, account, self_alerts.MISSED, missed) == "opened"
    assert _apply(db, account, self_alerts.MISSED, missed) == "unchanged"
    assert _apply(db, account, self_alerts.MISSED,
                  Observation(severity=3, details={"days": 3}, episode="2026-11-27")) == "updated"
    # Only the opening pushes.
    assert _intents(db, account) == ["self_coach_slip"]
    assert _apply(db, account, self_alerts.MISSED, None) == "resolved"
    assert _apply(db, account, self_alerts.MISSED, None) == "unchanged"
    later = NOW + timedelta(days=3)
    assert _apply(db, account, self_alerts.MISSED, missed, later) == "opened"
    assert _intents(db, account) == ["self_coach_slip", "self_coach_slip"]


def test_a_dismissed_card_returns_only_when_the_slip_worsens(api):
    _, db = api
    account, _ = _lifter(api)
    _apply(db, account, self_alerts.MISSED, Observation(severity=2, details={"days": 2}, episode="e"))
    assert self_alerts.dismiss(db, account, self_alerts.MISSED, NOW)
    assert self_alerts.open_alerts(db, account) == []
    assert _apply(db, account, self_alerts.MISSED, Observation(severity=3, details={"days": 3}, episode="e")) == "updated"
    assert self_alerts.open_alerts(db, account) == []
    # 2 missed days became 4: the card and one push come back.
    assert _apply(db, account, self_alerts.MISSED, Observation(severity=4, details={"days": 4}, episode="e"),
                  NOW + timedelta(days=2)) == "reopened"
    assert [alert["kind"] for alert in self_alerts.open_alerts(db, account)] == [self_alerts.MISSED]
    assert _intents(db, account) == ["self_coach_slip", "self_coach_slip"]


def test_the_sweep_opens_a_missed_days_alert_idempotently(api):
    _, db = api
    account, _ = _lifter(api)
    assert self_alerts.evaluate_sweep(db, account, NOW) == 1
    assert self_alerts.evaluate_sweep(db, account, NOW) == 0
    alerts = self_alerts.open_alerts(db, account)
    assert [alert["kind"] for alert in alerts] == [self_alerts.MISSED]
    assert alerts[0]["details"]["days"] >= 2


def test_a_regressing_lift_opens_one_alert_and_a_clean_workout_resolves_it(api):
    _, db = api
    account, _ = _lifter(api)
    dropping = [{"exercise_id": "bp", "name": "Bench Press", "e1rm_delta": -10.0, "current_e1rm": 90.0}]
    assert self_alerts.evaluate_commit(db, account["account_id"], "s1", NOW.date().isoformat(), dropping, NOW) >= 1
    regression = next(alert for alert in self_alerts.open_alerts(db, account) if alert["kind"] == self_alerts.REGRESSION)
    assert regression["details"] == {"exercise_id": "bp", "exercise_name": "Bench Press", "drop_percent": 10.0}
    steady = [{"exercise_id": "bp", "name": "Bench Press", "e1rm_delta": 2.0, "current_e1rm": 92.0}]
    self_alerts.evaluate_commit(db, account["account_id"], "s2", NOW.date().isoformat(), steady, NOW)
    assert all(alert["kind"] != self_alerts.REGRESSION for alert in self_alerts.open_alerts(db, account))


def test_a_coached_lifter_never_sees_self_alerts(api, monkeypatch):
    _, db = api
    account, _ = _lifter(api)
    monkeypatch.setattr(db, "get_active_assignment_for_player", lambda _account_id: {"assignment_id": "a"})
    assert self_alerts.evaluate_sweep(db, account, NOW) == 0
    assert self_alerts.open_alerts(db, account) == []


def test_the_setting_turns_slip_alerts_off(api):
    _, db = api
    account, _ = _lifter(api)
    push_storage.save_preferences(db, account["account_id"], {**push_storage.DEFAULTS, "slip_alerts": False})
    assert self_alerts.evaluate_sweep(db, account, NOW) == 0
    assert self_alerts.open_alerts(db, account) == []


def test_home_reads_and_dismisses_cards_through_the_api(api):
    client, db = api
    account, headers = _lifter(api)
    self_alerts.evaluate_sweep(db, account, datetime.now(UTC))
    cards = client.get("/self-alerts", headers=headers).json()["alerts"]
    assert [card["kind"] for card in cards] == [self_alerts.MISSED]
    assert client.post("/self-alerts/missed_days/dismiss", headers=headers).json() == {"dismissed": True}
    assert client.get("/self-alerts", headers=headers).json() == {"alerts": []}
    assert client.post("/self-alerts/unknown/dismiss", headers=headers).status_code == 404
    assert client.get("/self-alerts").status_code == 401


def test_a_client_that_omits_the_setting_keeps_it(api):
    client, db = api
    account, headers = _lifter(api)
    prefs = {key: value for key, value in push_storage.DEFAULTS.items() if key != "slip_alerts"}
    assert client.put("/push/preferences", headers=headers, json={**prefs, "slip_alerts": False}).status_code == 200
    assert client.put("/push/preferences", headers=headers, json=prefs).status_code == 200
    assert push_storage.preferences(db, account["account_id"])["slip_alerts"] is False


def test_v68_adds_the_self_alerts_table():
    conn = sqlite3.connect(":memory:")
    MIGRATION_REGISTRY[67](conn)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(self_alerts)")}
    assert {"kind", "episode_key", "state", "severity", "dismissed_severity", "chat_mentioned_at"} <= columns
    conn.close()


def test_chat_raises_each_open_alert_once(api):
    _, db = api
    account, _ = _lifter(api)
    _apply(db, account, self_alerts.MISSED, Observation(severity=2, details={"days": 2}, episode="e"))
    with db.open_ledger(account["ledger_id"]) as ledger:
        assert [row["kind"] for row in self_alerts.unmentioned_for_chat(ledger)] == [self_alerts.MISSED]
        self_alerts.mark_mentioned(ledger, [self_alerts.MISSED], NOW)
        assert self_alerts.unmentioned_for_chat(ledger) == []



def test_training_again_after_missed_days_is_encouraged_but_a_schedule_change_is_not(api):
    _, db = api
    account, _ = _lifter(api)
    missed = Observation(severity=2, details={"days": 2}, episode="e")
    _apply(db, account, self_alerts.MISSED, missed)
    with db.open_ledger(account["ledger_id"]) as ledger:
        with ledger.ledger_transaction(immediate=True):
            assert self_alerts.apply(ledger, account["account_id"], self_alerts.MISSED, None, NOW) == "resolved"
    assert _intents(db, account) == ["self_coach_slip"]
    _apply(db, account, self_alerts.MISSED, missed, NOW + timedelta(days=1))
    with db.open_ledger(account["ledger_id"]) as ledger:
        with ledger.ledger_transaction(immediate=True):
            self_alerts.apply(ledger, account["account_id"], self_alerts.MISSED, None, NOW + timedelta(days=1),
                              after_workout=True)
    assert _intents(db, account)[-1] == "slip_recovered"
