"""Test notifications, Android receipts and the owner's push totals (#1205)."""

import base64
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from database import push as storage
from service import fcm_push, push_totals, web_push
from svc.admin_push import push_section
from svc.app import create_app
from svc.dependencies import get_db
from svc.rate_limit import limiter

NOW = datetime(2026, 12, 10, 10, 0, tzinfo=UTC)
KEYS = {
    "p256dh": base64.urlsafe_b64encode(b"\x04" + b"a" * 64).decode().rstrip("="),
    "auth": base64.urlsafe_b64encode(b"b" * 16).decode().rstrip("="),
}
FCM_TOKEN = "fcm-token_abc:DEF-1234567890"
BOTH = (storage.WEBPUSH, storage.FCM)


@pytest.fixture
def push_store(fresh_store, monkeypatch):
    monkeypatch.setattr(web_push, "configured_channels", lambda: BOTH)
    monkeypatch.setenv("RESET_LINK_BASE_URL", "https://api.mayos.example")
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("JWT_SECRET", "test-secret-key-0123456789abcdef")
    return fresh_store


def _player(db, name="test-push-player", **prefs):
    account_id = db.create_account(name)
    account = db.get_account(account_id)
    with db.open_ledger(account["ledger_id"]):
        pass
    storage.save_preferences(
        db, account_id,
        {**storage.DEFAULTS, "timezone": "UTC", "quiet_start": "00:00", "quiet_end": "00:00", **prefs},
    )
    return account_id


def _browser(db, account_id, device_id="phone"):
    storage.subscribe(db, account_id, device_id, f"https://fcm.googleapis.com/{account_id}/{device_id}", KEYS,
                      NOW.isoformat())


def _android(db, account_id, device_id="android-1", reports=True):
    storage.subscribe(db, account_id, device_id, f"{FCM_TOKEN}-{device_id}", {}, NOW.isoformat(), storage.FCM,
                      reports)


def _send(db, account_id, device_id, now=NOW):
    sent = []

    def record(subscription, payload):
        sent.append((subscription, payload))

    event_id = web_push.send_test(db, account_id, device_id, now, record, record)
    return event_id, sent


# --- Test notification ------------------------------------------------------------


def test_a_test_goes_only_to_the_asking_device_and_reports_shown(push_store):
    account_id = _player(push_store)
    _browser(push_store, account_id, "phone")
    _browser(push_store, account_id, "laptop")

    event_id, sent = _send(push_store, account_id, "phone")

    [(subscription, payload)] = sent
    assert subscription["endpoint"].endswith("/phone")
    assert payload["ttl"] == 60
    assert web_push.test_result(push_store, account_id, event_id) == {
        "event_id": event_id, "state": "sent", "tapped": False, "can_report": True,
        "wait_seconds": web_push.TEST_WAIT_SECONDS,
    }

    assert storage.record_receipt(push_store, payload["receipt_token"], "shown", now=NOW + timedelta(seconds=2))
    assert web_push.test_result(push_store, account_id, event_id)["state"] == "shown"


def test_a_test_does_not_wait_for_sleep_hours_or_switches(push_store):
    account_id = _player(push_store, quiet_start="09:00", quiet_end="11:00", alerts=False, coach_updates=False,
                         progress_updates=False, slip_alerts=False)
    _browser(push_store, account_id)

    _, sent = _send(push_store, account_id, "phone")

    assert [payload["ttl"] for _, payload in sent] == [60]


def test_a_test_is_not_a_nudge(push_store):
    account_id = _player(push_store)
    _browser(push_store, account_id)
    _send(push_store, account_id, "phone")
    with push_store.catalog_locked() as conn:
        assert storage.counted_events(conn, account_id, (NOW - timedelta(days=7)).isoformat()) == []


@pytest.mark.parametrize("language", ["en", "ar"])
def test_a_test_speaks_the_notification_language(push_store, language):
    account_id = _player(push_store, notification_language=language)
    _browser(push_store, account_id)
    _, [(_, payload)] = _send(push_store, account_id, "phone")
    assert (payload["title"], payload["body"]) == web_push.TEST_COPY[language]


def test_a_failed_test_is_reported_and_never_arrives_later(push_store):
    account_id = _player(push_store)
    _browser(push_store, account_id)

    def times_out(_subscription, _payload):
        raise TimeoutError

    event_id = web_push.send_test(push_store, account_id, "phone", NOW, times_out)
    assert web_push.test_result(push_store, account_id, event_id)["state"] == "failed"

    late = []
    web_push.deliver_pending(push_store, NOW + timedelta(minutes=5), lambda *call: late.append(call))
    assert late == []
    assert web_push.test_result(push_store, account_id, event_id)["state"] == "failed"


def test_a_device_the_push_service_forgot_is_reported_as_gone(push_store):
    account_id = _player(push_store)
    _android(push_store, account_id)

    def gone(_subscription, _payload):
        raise fcm_push.FcmSendError(404)

    event_id = web_push.send_test(push_store, account_id, "android-1", NOW, None, gone)
    assert web_push.test_result(push_store, account_id, event_id)["state"] == "device_gone"


def test_an_old_app_version_says_it_cannot_report(push_store):
    account_id = _player(push_store)
    _android(push_store, account_id, reports=False)
    event_id, _ = _send(push_store, account_id, "android-1")
    result = web_push.test_result(push_store, account_id, event_id)
    assert (result["state"], result["can_report"]) == ("sent", False)


def test_only_the_owner_of_a_test_reads_it_and_only_tests_are_readable(push_store):
    account_id = _player(push_store)
    other_id = _player(push_store, "somebody-else")
    _browser(push_store, account_id)
    event_id, _ = _send(push_store, account_id, "phone")
    assert web_push.test_result(push_store, other_id, event_id) is None
    assert web_push.send_test(push_store, other_id, "phone", NOW) is None

    with push_store.catalog_transaction(immediate=True):
        assert web_push.queue_event(push_store.catalog_conn, account_id, "coach_alert", "alert:1", NOW.isoformat())
        alert_id = push_store.catalog_conn.execute(
            "SELECT event_id FROM push_events WHERE dedupe_key='alert:1'").fetchone()[0]
    assert web_push.test_result(push_store, account_id, alert_id) is None


@pytest.fixture
def api(push_store):
    limiter._storage.reset()
    app = create_app()
    app.dependency_overrides[get_db] = lambda: push_store
    with TestClient(app) as client:
        response = client.post("/auth/register", json={
            "accept_privacy_policy": True, "trainee_id": "test-push-api", "password": "correct-horse-1"})
        assert response.status_code == 201, response.text
        headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
        account = push_store.get_active_account_by_username("test-push-api")
        yield client, push_store, account["account_id"], headers
    limiter._storage.reset()


def test_the_route_sends_now_and_answers_the_result(api, monkeypatch):
    client, db, account_id, headers = api
    sent = []
    monkeypatch.setattr(web_push, "_webpush", lambda _subscription, payload: sent.append(payload))
    _browser(db, account_id)

    response = client.post("/push/test", headers=headers, json={"device_id": "phone"})
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "sent"
    [payload] = sent

    client.post("/push/receipts", json={"token": payload["receipt_token"], "kind": "tapped"})
    result = client.get(f"/push/test/{response.json()['event_id']}", headers=headers).json()
    assert (result["state"], result["tapped"]) == ("shown", True)


def test_the_route_refuses_strangers_unknown_devices_and_unknown_tests(api):
    client, db, _account_id, headers = api
    other_id = _player(db, "somebody-else")
    _browser(db, other_id, "their-phone")
    assert client.post("/push/test", json={"device_id": "their-phone"}).status_code == 401
    assert client.post("/push/test", headers=headers, json={"device_id": "their-phone"}).status_code == 409
    assert client.get("/push/test/nothing", headers=headers).status_code == 404


def test_the_route_says_when_the_channel_is_not_set_up(api, monkeypatch):
    client, db, account_id, headers = api
    _android(db, account_id)
    monkeypatch.setattr(web_push, "configured_channels", lambda: (storage.WEBPUSH,))
    assert client.post("/push/test", headers=headers, json={"device_id": "android-1"}).status_code == 503


def test_the_route_is_rate_limited(api, monkeypatch):
    client, db, account_id, headers = api
    monkeypatch.setattr(web_push, "_webpush", lambda *_: None)
    _browser(db, account_id)
    codes = [client.post("/push/test", headers=headers, json={"device_id": "phone"}).status_code for _ in range(7)]
    assert codes == [200] * 6 + [429]


# --- Android receipts --------------------------------------------------------------


def _deliver_alert(db, account_id, key="alert:1"):
    with db.catalog_transaction(immediate=True):
        assert web_push.queue_event(db.catalog_conn, account_id, "coach_alert", key, NOW.isoformat())
    sent = []
    assert web_push.deliver_pending(db, NOW, lambda *_: None, lambda _sub, payload: sent.append(payload)) >= 1
    return sent


def test_an_android_app_that_reports_gets_a_token_and_no_address(push_store):
    account_id = _player(push_store)
    _android(push_store, account_id)
    [payload] = _deliver_alert(push_store, account_id)

    assert payload["receipt_token"] and "receipt_url" not in payload
    [total] = web_push.delivery_totals(push_store)
    assert (total["sent"], total["shown"], total["unknown"]) == (1, 0, 0)

    assert storage.record_receipt(push_store, payload["receipt_token"], "tapped", now=NOW + timedelta(minutes=1))
    [total] = web_push.delivery_totals(push_store)
    assert (total["shown"], total["tapped"]) == (1, 1)


@pytest.mark.parametrize("actions", [None, [{"title": "20 min", "url": "/home?nudge=short"}]])
def test_the_fcm_message_carries_the_token_in_its_data_only(actions):
    payload = dict(title="T", body="B", url="/home", tag="event-1", ttl=60, receipt_token="tok-1")
    if actions:
        payload["actions"] = actions
    message = fcm_push.message_for(FCM_TOKEN, payload)["message"]
    assert message["data"]["receipt_token"] == "tok-1"
    assert "tok-1" not in str(message.get("notification", "")) + str(message["android"])

    del payload["receipt_token"]
    assert "receipt_token" not in fcm_push.message_for(FCM_TOKEN, payload)["message"]["data"]


def test_registration_remembers_whether_this_app_version_reports(api, monkeypatch):
    client, db, _account_id, headers = api
    monkeypatch.setattr(fcm_push, "configured", lambda: True)

    def register(extra):
        response = client.put("/push/fcm-tokens", headers={**headers, **extra},
                              json={"device_id": "android-1", "token": FCM_TOKEN})
        assert response.status_code == 200, response.text
        with db.catalog_locked() as conn:
            return conn.execute("SELECT reports_receipts FROM push_subscriptions").fetchone()[0]

    assert register({}) == 0
    assert register({"X-MAYOS-Push-Receipts": "1"}) == 1
    # Going back to an older version is noticed too.
    assert register({}) == 0


# --- One-off messages and Sleep hours ------------------------------------------------


def test_a_one_off_written_in_sleep_hours_waits_and_lasts_until_the_next_sleep(push_store):
    account_id = _player(push_store, quiet_start="22:00", quiet_end="08:00")
    _browser(push_store, account_id)
    night = datetime(2026, 12, 10, 23, 0, tzinfo=UTC)
    morning = datetime(2026, 12, 11, 8, 0, tzinfo=UTC)
    message = {"title": "MAYOS", "body": "Happy holiday", "url": "/home"}
    with push_store.catalog_transaction(immediate=True):
        assert web_push.queue_message(push_store.catalog_conn, account_id, "holiday:1", "progress_updates", message,
                                      night.isoformat())
    sent = []

    def record(_subscription, payload):
        sent.append(payload)

    assert web_push.deliver_pending(push_store, night, record) == 0
    assert web_push.deliver_pending(push_store, morning, record) == 1
    assert sent[0]["ttl"] == 14 * 3600


# --- Owner totals --------------------------------------------------------------------


def test_owner_totals_add_the_days_of_the_period_per_type(push_store, monkeypatch):
    days = [
        {"day": "2026-12-09", "notification_type": "nudges", "sent": 3, "shown": 2, "tapped": 1, "unknown": 1},
        {"day": "2026-12-10", "notification_type": "nudges", "sent": 2, "shown": 1, "tapped": 0, "unknown": 0},
        {"day": "2026-12-10", "notification_type": "water_reminders", "sent": 4, "shown": 4, "tapped": 0,
         "unknown": 0},
        {"day": "2026-12-10", "notification_type": "brand_new", "sent": 1, "shown": 0, "tapped": 0, "unknown": 0},
    ]
    asked = []
    monkeypatch.setattr(push_totals, "delivery_totals", lambda _db, since: asked.append(since) or days)

    assert push_totals.totals_by_type(push_store, "7", NOW) == [
        {"label": "Water reminders", "sent": 4, "shown": 4, "tapped": 0, "unknown": 0},
        {"label": "Nudges", "sent": 5, "shown": 3, "tapped": 1, "unknown": 1},
        {"label": "brand_new", "sent": 1, "shown": 0, "tapped": 0, "unknown": 0},
    ]
    push_totals.totals_by_type(push_store, "all", NOW)
    assert [str(since) for since in asked] == ["2026-12-04", "None"]


def test_owner_section_shows_totals_and_escapes():
    page = push_section([{"label": "<b>", "sent": 5, "shown": 3, "tapped": 1, "unknown": 2}])
    assert "&lt;b&gt;" in page and "<b>" not in page
    assert [f'<td class="num">{count}</td>' in page for count in (5, 3, 1, 2)] == [True] * 4
    assert "No notifications sent in this period." in push_section([])
