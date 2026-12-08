"""Android FCM delivery on the push outbox (#749)."""

import base64
import json
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from database import push as storage
from service import fcm_push, web_push
from svc.app import create_app
from svc.dependencies import get_db

NOW = datetime(2026, 11, 29, 12, tzinfo=UTC)
TOKEN = "fcm-token_abc:DEF-1234567890"
KEYS = {"p256dh": base64.urlsafe_b64encode(b"\x04" + b"a" * 64).decode().rstrip("="),
        "auth": base64.urlsafe_b64encode(b"b" * 16).decode().rstrip("=")}


@pytest.fixture
def fcm_credentials(tmp_path, monkeypatch):
    path = tmp_path / "fcm.json"
    path.write_text(json.dumps({"project_id": "mayos-test", "type": "service_account"}), encoding="utf-8")
    monkeypatch.setenv("FCM_SERVICE_ACCOUNT_FILE", str(path))
    for name in ("VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT"):
        monkeypatch.delenv(name, raising=False)
    return path


@pytest.fixture
def android_player(fresh_store, fcm_credentials):
    account_id = fresh_store.create_account("fcm-player")
    account = fresh_store.get_account(account_id)
    with fresh_store.open_ledger(account["ledger_id"]):
        pass
    storage.save_preferences(fresh_store, account_id,
                             {**storage.DEFAULTS, "quiet_start": "00:00", "quiet_end": "00:00"})
    storage.subscribe(fresh_store, account_id, "android-1", TOKEN, {}, NOW.isoformat(), storage.FCM)
    return fresh_store, account


def _queue(db, account, event="rank_reached", key="rank:regular"):
    with db.catalog_transaction(immediate=True):
        return web_push.queue_event(db.catalog_conn, account["account_id"], event, key, NOW.isoformat())


def _states(db):
    with db.catalog_locked() as conn:
        return [row[0] for row in conn.execute("SELECT state FROM push_deliveries")]


class _Response:
    def __init__(self, status_code, body=None):
        self.status_code = status_code
        self._body = body or {}

    def json(self):
        return self._body


class _Client:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def post(self, url, json, headers, timeout):
        self.calls.append((url, json, headers))
        return self.response


def test_message_is_lock_screen_safe_and_targets_the_android_channel():
    payload = dict(title="MAYOS", body="Support is ready.", url="/home?push=player", tag="event-1", ttl=600)
    message = fcm_push.message_for(TOKEN, payload)["message"]
    assert message["token"] == TOKEN
    assert message["notification"] == {"title": "MAYOS", "body": "Support is ready."}
    assert message["data"] == {"url": "/home?push=player", "tag": "event-1"}
    assert message["android"]["ttl"] == "600s"
    assert message["android"]["notification"] == {"tag": "event-1", "channel_id": "mayos_updates"}


def test_configured_needs_a_readable_service_account_with_a_project(tmp_path, monkeypatch):
    monkeypatch.delenv("FCM_SERVICE_ACCOUNT_FILE", raising=False)
    assert not fcm_push.configured()
    monkeypatch.setenv("FCM_SERVICE_ACCOUNT_FILE", str(tmp_path / "missing.json"))
    assert not fcm_push.configured()
    broken = tmp_path / "broken.json"
    broken.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("FCM_SERVICE_ACCOUNT_FILE", str(broken))
    assert not fcm_push.configured()
    good = tmp_path / "good.json"
    good.write_text(json.dumps({"project_id": "p"}), encoding="utf-8")
    monkeypatch.setenv("FCM_SERVICE_ACCOUNT_FILE", str(good))
    assert fcm_push.configured()


@pytest.mark.parametrize(("status", "body", "surfaced"), [
    (404, {"error": {"details": [{"errorCode": "UNREGISTERED"}]}}, 404),
    (403, {"error": {"details": [{"errorCode": "SENDER_ID_MISMATCH"}]}}, 404),
    (400, {"error": {"details": [{"errorCode": "INVALID_ARGUMENT"}]}}, 400),
    (503, {}, 503),
])
def test_send_maps_fcm_errors_onto_outbox_statuses(fcm_credentials, monkeypatch, status, body, surfaced):
    monkeypatch.setattr(fcm_push, "_access_token", lambda _path: "access")
    client = _Client(_Response(status, body))
    with pytest.raises(fcm_push.FcmSendError) as raised:
        fcm_push.send({"endpoint": TOKEN}, dict(title="MAYOS", body="b", url="/home", tag="t"), client)
    assert raised.value.response.status_code == surfaced


def test_send_posts_to_the_project_with_a_bearer_token(fcm_credentials, monkeypatch):
    monkeypatch.setattr(fcm_push, "_access_token", lambda _path: "access")
    client = _Client(_Response(200, {"name": "projects/mayos-test/messages/1"}))
    fcm_push.send({"endpoint": TOKEN}, dict(title="MAYOS", body="b", url="/home", tag="t"), client)
    url, body, headers = client.calls[0]
    assert url == "https://fcm.googleapis.com/v1/projects/mayos-test/messages:send"
    assert headers == {"Authorization": "Bearer access"}
    assert body["message"]["token"] == TOKEN


def test_good_news_reaches_the_android_device_once(android_player):
    db, account = android_player
    assert _queue(db, account)
    sent = []
    assert web_push.deliver_pending(db, NOW, fcm_sender=lambda sub, payload: sent.append((sub, payload))) == 1
    assert web_push.deliver_pending(db, NOW + timedelta(minutes=10), fcm_sender=lambda *_: sent.append(1)) == 0
    subscription, payload = sent[0]
    assert subscription["endpoint"] == TOKEN
    assert payload["url"] == "/home?push=player"
    assert _states(db) == ["sent"]


def test_each_channel_uses_its_own_sender_and_unconfigured_channels_wait(android_player, monkeypatch):
    db, account = android_player
    storage.subscribe(db, account["account_id"], "browser", "https://fcm.googleapis.com/browser", KEYS,
                      NOW.isoformat())
    _queue(db, account, "coach_alert", "alert:1")
    web, android = [], []
    # Only FCM is configured: the browser delivery stays pending, not consumed.
    assert web_push.deliver_pending(db, NOW, lambda *a: web.append(a), lambda *a: android.append(a)) == 1
    assert (len(web), len(android)) == (0, 1)
    assert sorted(_states(db)) == ["pending", "sent"]
    for name in ("VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT"):
        monkeypatch.setenv(name, "test-only")
    assert web_push.deliver_pending(db, NOW, lambda *a: web.append(a), lambda *a: android.append(a)) == 1
    assert (len(web), len(android)) == (1, 1)


def test_workout_reminders_are_never_queued_for_android_devices(android_player):
    db, account = android_player
    storage.subscribe(db, account["account_id"], "browser", "https://fcm.googleapis.com/browser", KEYS,
                      NOW.isoformat())
    with db.catalog_transaction(immediate=True):
        storage.enqueue(db.catalog_conn, account["account_id"], "workout-reminder:2026-11-29",
                        "workout_reminders", dict(title="MAYOS", body="b", url="/home", tag="k"), NOW.isoformat())
    with db.catalog_locked() as conn:
        channels = [row[0] for row in conn.execute(
            "SELECT s.channel FROM push_deliveries d JOIN push_subscriptions s USING(subscription_id)")]
    assert channels == [storage.WEBPUSH]


def test_gone_android_token_is_pruned(android_player):
    db, account = android_player
    _queue(db, account)

    def gone(_sub, _payload):
        raise fcm_push.FcmSendError(404)

    assert web_push.deliver_pending(db, NOW, fcm_sender=gone) == 0
    with db.catalog_locked() as conn:
        assert conn.execute("SELECT COUNT(*) FROM push_subscriptions").fetchone()[0] == 0


def test_existing_subscriptions_gain_a_webpush_channel():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE accounts(account_id TEXT PRIMARY KEY, status TEXT)")
    conn.execute("CREATE TABLE push_subscriptions(subscription_id TEXT PRIMARY KEY, account_id TEXT, "
                 "device_id TEXT, endpoint TEXT UNIQUE, keys_json TEXT, created_at TEXT, updated_at TEXT)")
    conn.execute("INSERT INTO push_subscriptions VALUES ('s', 'a', 'd', 'https://e', '{}', 'n', 'n')")
    storage.ensure_schema(conn)
    assert conn.execute("SELECT channel FROM push_subscriptions").fetchone()[0] == "webpush"
    conn.close()


def test_android_token_route_registers_refreshes_and_removes(fresh_store, fcm_credentials, monkeypatch):
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("JWT_SECRET", "test-secret-key-0123456789abcdef")
    app = create_app()
    app.dependency_overrides[get_db] = lambda: fresh_store
    with TestClient(app) as client:
        response = client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "fcm-route", "password": "correct-horse-1"})
        assert response.status_code == 201, response.text
        headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
        body = {"device_id": "android-1", "token": TOKEN}
        assert client.put("/push/fcm-tokens", json=body).status_code == 401
        assert client.put("/push/fcm-tokens", json={**body, "token": "bad token!"},
                          headers=headers).status_code == 422
        assert client.put("/push/fcm-tokens", json=body, headers=headers).status_code == 200
        assert client.put("/push/fcm-tokens", json={**body, "token": TOKEN + "-new"},
                          headers=headers).status_code == 200
        status = client.get("/push?device_id=android-1", headers=headers).json()
        assert status["fcm_enabled"] is True and status["subscribed"] is True
        with fresh_store.catalog_locked() as conn:
            rows = list(conn.execute("SELECT endpoint, channel FROM push_subscriptions"))
        assert rows == [(TOKEN + "-new", "fcm")]
        assert client.delete("/push/subscriptions/android-1", headers=headers).status_code == 200
        assert not client.get("/push?device_id=android-1", headers=headers).json()["subscribed"]
        monkeypatch.delenv("FCM_SERVICE_ACCOUNT_FILE")
        assert client.get("/push", headers=headers).json()["fcm_enabled"] is False
        assert client.put("/push/fcm-tokens", json=body, headers=headers).status_code == 503
