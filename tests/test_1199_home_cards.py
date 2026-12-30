"""Owner dashboard totals for the Home cards, and push after turning on (#1199)."""

import base64
import json
import logging
from datetime import UTC, datetime
from threading import Thread
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from service import analytics, web_push
from svc.app import create_app
from svc.dependencies import get_db
from svc.monitoring.runtime import Monitoring, MonitoringView
from svc.monitoring.tiles import home_cards, outside

NOW = datetime(2026, 12, 30, 12, tzinfo=UTC)
VIEW = MonitoringView(24, NOW, [])
READ_KEY = "posthog-read-secret"


@pytest.fixture
def refresh(monkeypatch):
    """Refreshes a provider against a fake PostHog and waits for its worker."""
    monkeypatch.setenv("POSTHOG_READ_KEY", READ_KEY)
    monkeypatch.setenv("POSTHOG_PROJECT_ID", "42")
    monkeypatch.delenv("POSTHOG_API_HOST", raising=False)
    clock = [1000.0]
    monkeypatch.setattr(outside.time, "monotonic", lambda: clock[0])
    client_type = httpx.Client
    workers = []

    def create_worker(**kwargs):
        workers.append(Thread(**kwargs))
        return workers[-1]

    monkeypatch.setattr(outside, "Thread", create_worker)

    def run(provider, respond):
        transport = httpx.MockTransport(respond)
        monkeypatch.setattr(home_cards.httpx, "Client", lambda **kwargs: client_type(transport=transport, **kwargs))
        clock[0] += outside.REFRESH_SECONDS
        provider.sample()
        for worker in workers:
            worker.join(2)
            assert not worker.is_alive()

    return run


def _app(db=None):
    return SimpleNamespace(state=SimpleNamespace(db=db))


def _total(page, label):
    return page.split(f"<dt>{label}</dt><dd>")[1].split("</dd>")[0]


def test_page_shows_four_totals_from_one_count_only_query(refresh, caplog):
    caplog.set_level(logging.DEBUG)
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(200, json={"results": [[1240, 31, 22, 7]]})

    provider = home_cards.create_provider(_app())
    refresh(provider, respond)
    page = provider.render(VIEW)

    assert _total(page, "Saw the notifications card") == "1,240"
    assert _total(page, "Turned notifications on from it") == "31"
    assert _total(page, "Saw the product-email card") == "22"
    assert _total(page, "Said yes to product emails on it") == "7"
    assert "Players who turned analytics off are missing" in page
    [request] = requests
    assert str(request.url) == "https://eu.posthog.com/api/projects/42/query/"
    assert request.headers["authorization"] == f"Bearer {READ_KEY}"
    selected = json.loads(request.content)["query"]["query"].split(" FROM ")[0]
    assert selected.count("uniqExactIf(distinct_id, ") == selected.count("distinct_id") == 4
    assert READ_KEY not in page + caplog.text


def test_query_uses_only_events_and_properties_the_app_sends():
    for event in ("notifications_card_shown", "notifications_card_turned_on",
                  "product_email_card_shown", "product_email_card_answered"):
        assert event in analytics.EVENT_CATALOGUE
        assert home_cards.QUERY.count(f"'{event}'") == 2
    assert analytics.EVENT_CATALOGUE["product_email_card_answered"].properties["answer"].validate("yes")


@pytest.mark.parametrize("failure", [
    httpx.Response(403, text=f"{READ_KEY} PRIVATE-ERROR"),
    httpx.Response(200, json={"results": [[1, 2]]}),
    httpx.Response(200, json={"results": [[1, 2, 3, "<b>PRIVATE-ERROR</b>"]]}),
    httpx.Response(200, json={"query_status": {"complete": False}}),
])
def test_failed_refresh_keeps_the_last_totals_and_hides_the_error(refresh, caplog, failure):
    caplog.set_level(logging.DEBUG)
    provider = home_cards.create_provider(_app())
    refresh(provider, lambda _request: httpx.Response(200, json={"results": [[9, 8, 7, 6]]}))
    refresh(provider, lambda _request: failure)
    page = provider.render(VIEW)

    assert "Refresh unavailable" in page and "Cached values may be stale" in page
    assert _total(page, "Saw the notifications card") == "9"
    assert READ_KEY not in page + caplog.text and "PRIVATE-ERROR" not in page + caplog.text


@pytest.mark.parametrize("missing", ["POSTHOG_READ_KEY", "POSTHOG_PROJECT_ID"])
def test_without_a_key_the_page_says_so_and_still_counts_opt_ins(refresh, monkeypatch, fresh_store, missing):
    monkeypatch.delenv(missing)
    accounts = [fresh_store.create_account(name) for name in ("joined-one", "joined-two", "left", "never")]
    for account_id in accounts[:3]:
        assert fresh_store.set_product_email_consent(account_id, True)
    assert fresh_store.set_product_email_consent(accounts[2], False)
    # An account with analytics off still counts: this number is not from PostHog.
    assert fresh_store.set_account_analytics_allowed(accounts[0], False) is not None

    provider = home_cards.create_provider(_app(fresh_store))
    refresh(provider, lambda _request: pytest.fail("No key, so no request"))
    page = provider.render(VIEW)

    assert "Not configured: set POSTHOG_READ_KEY and POSTHOG_PROJECT_ID" in page
    assert _total(page, "Accounts opted in now") == "2"
    assert "joined-one" not in page and accounts[0] not in page


def test_opt_in_count_leaves_out_accounts_that_are_not_live(fresh_store):
    account_id = fresh_store.create_account("deleted-opt-in")
    assert fresh_store.set_product_email_consent(account_id, True)
    assert fresh_store.count_product_email_opt_ins() == 1
    with fresh_store.catalog_locked() as conn:
        conn.execute("UPDATE accounts SET deleted_at = ? WHERE account_id = ?", (NOW.isoformat(), account_id))
        conn.commit()
    assert fresh_store.count_product_email_opt_ins() == 0


def test_monitoring_page_has_a_home_cards_section(refresh, monkeypatch):
    provider = home_cards.create_provider(_app())
    monitoring = Monitoring(_app())
    assert "home_cards" in [found.key for found in monitoring.providers]
    monitoring.providers = [provider]
    page = monitoring.render(24)
    assert '<a href="#monitoring-home_cards">Home cards</a>' in page
    assert "Waiting for first refresh" in page


def test_a_push_reaches_the_device_right_after_it_is_turned_on(fresh_store, monkeypatch):
    for name in ("VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT"):
        monkeypatch.setenv(name, "test-only")
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("JWT_SECRET", "test-secret-key-0123456789abcdef")
    keys = {"p256dh": base64.urlsafe_b64encode(b"\x04" + b"a" * 64).decode().rstrip("="),
            "auth": base64.urlsafe_b64encode(b"b" * 16).decode().rstrip("=")}
    endpoint = "https://fcm.googleapis.com/just-turned-on"
    app = create_app()
    app.dependency_overrides[get_db] = lambda: fresh_store
    with TestClient(app) as client:
        response = client.post("/auth/register", json={
            "accept_privacy_policy": True, "trainee_id": "turned-on", "password": "correct-horse-1"})
        assert response.status_code == 201, response.text
        headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
        account_id = client.get("/auth/me", headers=headers).json()["account_id"]
        # The two calls the Home card makes when the Player taps Turn on.
        assert client.put("/push/subscriptions", headers=headers, json={
            "device_id": "phone", "endpoint": endpoint, "keys": keys}).status_code == 200
        assert client.put("/push/preferences", headers=headers, json={
            "workout_reminders": True, "timezone": "UTC", "quiet_start": "00:00",
            "quiet_end": "00:00"}).status_code == 200

    now = datetime.now(UTC)
    with fresh_store.catalog_transaction(immediate=True):
        assert web_push.queue_event(
            fresh_store.catalog_conn, account_id, "coach_alert", "alert:1", now.isoformat())
    sent = []
    assert web_push.deliver_pending(fresh_store, now, lambda sub, _payload: sent.append(sub)) == 1
    assert sent[0]["endpoint"] == endpoint
