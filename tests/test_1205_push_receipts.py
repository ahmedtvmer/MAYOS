"""Push delivery receipts, per-type TTL, totals and worker reporting (#1205)."""

import base64
import logging
import os
import shutil
import sqlite3
import subprocess
import textwrap
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from database import push as storage
from service import fcm_push, kind_push, web_push
from svc.app import create_app
from svc.dependencies import get_db

NOW = datetime(2026, 12, 10, 10, 0, tzinfo=UTC)
WEB = Path(__file__).parents[1] / "mobile/web"
KEYS = {
    "p256dh": base64.urlsafe_b64encode(b"\x04" + b"a" * 64).decode().rstrip("="),
    "auth": base64.urlsafe_b64encode(b"b" * 16).decode().rstrip("="),
}


@pytest.fixture
def push_env(fresh_store, monkeypatch):
    for name in ("VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT"):
        monkeypatch.setenv(name, "test-only")
    monkeypatch.setenv("RESET_LINK_BASE_URL", "https://api.mayos.example")
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("JWT_SECRET", "test-secret-key-0123456789abcdef")
    account_id = fresh_store.create_account("receipt-player")
    account = fresh_store.get_account(account_id)
    with fresh_store.open_ledger(account["ledger_id"]):
        pass
    storage.save_preferences(
        fresh_store,
        account_id,
        {**storage.DEFAULTS, "timezone": "UTC", "quiet_start": "00:00", "quiet_end": "00:00"},
    )
    storage.subscribe(
        fresh_store, account_id, "phone", "https://fcm.googleapis.com/phone", KEYS, NOW.isoformat()
    )
    return fresh_store, account


def _client(db):
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app)


def _queue_and_deliver(db, account, event="coach_alert", key="alert:1", now=NOW):
    with db.catalog_transaction(immediate=True):
        assert web_push.queue_event(db.catalog_conn, account["account_id"], event, key, now.isoformat())
    sent = []
    assert web_push.deliver_pending(db, now, lambda sub, payload: sent.append((sub, payload))) >= 1
    return sent


def _delivery_rows(db):
    with db.catalog_locked() as conn:
        return [
            dict(
                event_id=row[0],
                subscription_id=row[1],
                state=row[2],
                receipt_token_hash=row[3],
                receipt_expires_at=row[4],
                shown_at=row[5],
                tapped_at=row[6],
            )
            for row in conn.execute(
                "SELECT event_id, subscription_id, state, receipt_token_hash, "
                "receipt_expires_at, shown_at, tapped_at FROM push_deliveries ORDER BY rowid"
            )
        ]


def test_shown_then_tapped_recorded_once_each(push_env):
    db, account = push_env
    sent = _queue_and_deliver(db, account)
    payload = sent[0][1]
    token = payload["receipt_token"]
    assert payload["receipt_url"] == "https://api.mayos.example/push/receipts"

    t1 = NOW + timedelta(seconds=5)
    t2 = NOW + timedelta(seconds=20)
    t3 = NOW + timedelta(seconds=40)
    assert storage.record_receipt(db, token, "shown", now=t1) is True
    assert storage.record_receipt(db, token, "shown", now=t2) is False
    assert storage.record_receipt(db, token, "tapped", now=t2) is True
    assert storage.record_receipt(db, token, "tapped", now=t3) is False
    assert storage.record_receipt(db, token, "shown", now=t3) is False

    row = _delivery_rows(db)[0]
    assert row["shown_at"] == t1.isoformat()
    assert row["tapped_at"] == t2.isoformat()


def test_tap_alone_counts_as_shown(push_env):
    db, account = push_env
    live_now = datetime.now(UTC)
    token = _queue_and_deliver(db, account, now=live_now)[0][1]["receipt_token"]

    with _client(db) as client:
        response = client.post("/push/receipts", json={"token": token, "kind": "tapped"})
        assert response.status_code == 200
        assert response.json() == {"ok": True}

    row = _delivery_rows(db)[0]
    assert row["shown_at"] is not None
    assert row["tapped_at"] == row["shown_at"]
    first_shown = row["shown_at"]

    # A later shown report changes nothing.
    assert storage.record_receipt(db, token, "shown", now=live_now + timedelta(hours=1)) is False
    assert _delivery_rows(db)[0]["shown_at"] == first_shown


def test_wrong_repeated_and_expired_tokens_get_same_answer_and_change_nothing(push_env):
    db, account = push_env
    live_now = datetime.now(UTC)
    sent_valid = _queue_and_deliver(db, account, key="alert:valid", now=live_now)
    sent_expired = _queue_and_deliver(db, account, key="alert:expired", now=live_now)
    valid_token = sent_valid[0][1]["receipt_token"]
    expired_token = sent_expired[0][1]["receipt_token"]

    # Expire the second delivery's token.
    with db.catalog_transaction(immediate=True):
        db.catalog_conn.execute(
            "UPDATE push_deliveries SET receipt_expires_at=? WHERE receipt_token_hash=?",
            ((live_now - timedelta(days=1)).isoformat(), storage.hash_receipt_token(expired_token)),
        )

    with _client(db) as client:
        wrong_res = client.post("/push/receipts", json={"token": "not-a-real-token", "kind": "shown"})
        expired_res = client.post("/push/receipts", json={"token": expired_token, "kind": "shown"})
        first_res = client.post("/push/receipts", json={"token": valid_token, "kind": "shown"})
        repeat_res = client.post("/push/receipts", json={"token": valid_token, "kind": "shown"})
        # Extra fields (text, title, account data) are rejected.
        extra_res = client.post(
            "/push/receipts",
            json={"token": valid_token, "kind": "shown", "title": "no", "account_id": "a"},
        )

    assert extra_res.status_code == 422
    for res in (wrong_res, expired_res, first_res, repeat_res):
        assert res.status_code == 200
        assert res.json() == {"ok": True}

    rows = {row["receipt_token_hash"]: row for row in _delivery_rows(db)}
    expired_row = rows[storage.hash_receipt_token(expired_token)]
    valid_row = rows[storage.hash_receipt_token(valid_token)]
    assert expired_row["shown_at"] is None and expired_row["tapped_at"] is None
    assert valid_row["shown_at"] is not None and valid_row["tapped_at"] is None


def test_token_is_stored_hashed_and_not_in_logs(push_env, caplog):
    db, account = push_env
    caplog.set_level(logging.DEBUG)
    live_now = datetime.now(UTC)

    token = _queue_and_deliver(db, account, now=live_now)[0][1]["receipt_token"]
    assert len(token) >= 32

    row = _delivery_rows(db)[0]
    assert row["receipt_token_hash"] == storage.hash_receipt_token(token)
    assert row["receipt_token_hash"] != token

    with db.catalog_locked() as conn:
        payload_json = conn.execute("SELECT payload_json FROM push_events").fetchone()[0]
    assert token not in payload_json

    with _client(db) as client:
        assert client.post("/push/receipts", json={"token": token, "kind": "shown"}).status_code == 200
        assert client.post("/push/receipts", json={"token": "probe-token-secret", "kind": "tapped"}).status_code == 200

    assert token not in caplog.text
    assert "probe-token-secret" not in caplog.text


def _one_delivery_is_unknown(db, payload):
    assert "receipt_token" not in payload and "receipt_url" not in payload
    row = _delivery_rows(db)[-1]
    assert row["state"] == "sent"
    assert row["receipt_token_hash"] is None and row["receipt_expires_at"] is None
    [total] = web_push.delivery_totals(db)
    assert (total["sent"], total["shown"], total["unknown"]) == (1, 0, 1)


def test_android_delivery_counts_as_unknown(push_env, monkeypatch):
    # An app version that never said it can report: "not shown" would be a wrong claim.
    db, account = push_env
    with db.catalog_transaction(immediate=True):
        db.catalog_conn.execute("UPDATE push_subscriptions SET channel=?", (storage.FCM,))
        assert web_push.queue_event(
            db.catalog_conn, account["account_id"], "coach_alert", "alert:1", NOW.isoformat()
        )
    monkeypatch.setattr(web_push, "configured_channels", lambda: (storage.FCM,))
    sent = []
    monkeypatch.setattr(fcm_push, "send", lambda _sub, payload: sent.append(payload))

    assert web_push.deliver_pending(db, NOW) == 1

    _one_delivery_is_unknown(db, sent[0])


def test_delivery_without_a_receipt_address_counts_as_unknown(push_env, monkeypatch):
    db, account = push_env
    monkeypatch.delenv("RESET_LINK_BASE_URL")
    _one_delivery_is_unknown(db, _queue_and_deliver(db, account)[0][1])


def test_a_retry_keeps_the_token_of_the_first_attempt(push_env):
    # A timeout can hide a push that did reach the phone; its report must count.
    db, account = push_env
    seen = []

    def times_out(_sub, payload):
        seen.append(payload["receipt_token"])
        raise TimeoutError

    with db.catalog_transaction(immediate=True):
        assert web_push.queue_event(
            db.catalog_conn, account["account_id"], "coach_alert", "alert:1", NOW.isoformat()
        )
    assert web_push.deliver_pending(db, NOW, times_out) == 0
    later = NOW + timedelta(hours=1)
    assert web_push.deliver_pending(db, later, lambda _sub, payload: seen.append(payload["receipt_token"])) == 1

    assert len(seen) == 2 and seen[0] == seen[1]
    assert storage.record_receipt(db, seen[0], "shown", now=later + timedelta(minutes=1)) is True


def test_one_deliverys_token_cannot_mark_another(push_env):
    db, account = push_env
    live_now = datetime.now(UTC)
    storage.subscribe(
        db, account["account_id"], "laptop", "https://fcm.googleapis.com/laptop", KEYS, live_now.isoformat()
    )
    sent = _queue_and_deliver(db, account, now=live_now)
    assert len(sent) == 2
    token_a = sent[0][1]["receipt_token"]
    token_b = sent[1][1]["receipt_token"]
    assert token_a != token_b

    with _client(db) as client:
        assert client.post("/push/receipts", json={"token": token_a, "kind": "tapped"}).status_code == 200

    rows = {row["receipt_token_hash"]: row for row in _delivery_rows(db)}
    row_a = rows[storage.hash_receipt_token(token_a)]
    row_b = rows[storage.hash_receipt_token(token_b)]
    assert row_a["shown_at"] is not None and row_a["tapped_at"] is not None
    assert row_b["shown_at"] is None and row_b["tapped_at"] is None


def test_delivery_ttl_by_push_type_and_close_to_sleep_hours(push_env):
    db, account = push_env
    prefs = {**storage.DEFAULTS, "timezone": "UTC", "quiet_start": "22:00", "quiet_end": "08:00"}

    # Water and supplement reminders keep a short limit (at most 1 hour).
    morning = datetime(2026, 12, 10, 10, 0, tzinfo=UTC)
    water_ttl = web_push._delivery_ttl(morning, prefs, "water_reminders", created_at=morning.isoformat())
    assert 0 < water_ttl <= 3600
    assert water_ttl == int(web_push.DAILY_REMINDER_WINDOW.total_seconds())
    supp_ttl = web_push._delivery_ttl(morning, prefs, "supplement_reminders", created_at=morning.isoformat())
    assert supp_ttl == int(web_push.DAILY_REMINDER_WINDOW.total_seconds())

    # Close to Sleep hours: water is capped by Sleep hours start.
    near_sleep = datetime(2026, 12, 10, 21, 50, tzinfo=UTC)
    assert web_push._delivery_ttl(near_sleep, prefs, "water_reminders", created_at=near_sleep.isoformat()) == 600

    # Workout reminders last until local day ends or Sleep hours start.
    assert web_push._delivery_ttl(morning, prefs, "workout_reminders", created_at=morning.isoformat()) == 12 * 3600
    # Night-owl Sleep hours starting at 02:00: workout reminder still ends at local midnight.
    night_owl = {**prefs, "quiet_start": "02:00", "quiet_end": "10:00"}
    evening = datetime(2026, 12, 10, 18, 0, tzinfo=UTC)
    assert web_push._delivery_ttl(evening, night_owl, "workout_reminders", created_at=evening.isoformat()) == 6 * 3600
    assert web_push._delivery_ttl(near_sleep, prefs, "workout_reminders", created_at=morning.isoformat()) == 600

    # Nudges follow NUDGE_WINDOW (2 hours) and stop at Sleep hours.
    assert web_push._delivery_ttl(
        morning, prefs, "nudges", created_at=morning.isoformat(), template_id=kind_push.NUDGE_WORKOUT
    ) == 2 * 3600
    assert web_push._delivery_ttl(
        datetime(2026, 12, 10, 21, 30, tzinfo=UTC),
        prefs,
        "nudges",
        created_at=datetime(2026, 12, 10, 21, 30, tzinfo=UTC).isoformat(),
        template_id=kind_push.NUDGE_WORKOUT,
    ) == 1800

    # One-off messages wait until Sleep hours start.
    for notif_type in ("alerts", "coach_updates", "progress_updates", "voice"):
        assert web_push._delivery_ttl(morning, prefs, notif_type, created_at=morning.isoformat()) == 12 * 3600
        assert web_push._delivery_ttl(near_sleep, prefs, notif_type, created_at=morning.isoformat()) == 600

    # No Sleep hours configured: one-off waits up to 24h; workout still ends at local midnight.
    no_sleep = {**prefs, "quiet_start": "00:00", "quiet_end": "00:00"}
    assert web_push._delivery_ttl(morning, no_sleep, "alerts", created_at=morning.isoformat()) == 24 * 3600
    assert web_push._delivery_ttl(evening, no_sleep, "workout_reminders", created_at=evening.isoformat()) == 6 * 3600

    # Inside Sleep hours: never deliver (TTL 0, and deliver_pending defers).
    asleep = datetime(2026, 12, 10, 23, 0, tzinfo=UTC)
    assert web_push._delivery_ttl(asleep, prefs, "alerts", created_at=asleep.isoformat()) == 0

    # Moved-workout reminder: scheduled on a moved-to day and delivered with day/sleep TTL.
    # 2026-12-10 is Thursday (isoweekday 4); schedule Monday (1) and move Wednesday to Thursday.
    storage.save_preferences(
        db,
        account["account_id"],
        {**prefs, "workout_reminders": True, "reminder_time": "09:00"},
    )
    with db.open_ledger(account["ledger_id"]) as ledger:
        ledger.append_training_schedule(
            account["ledger_id"], [1], "UTC", "2026-12-01", "2026-12-01T00:00:00+00:00"
        )
        ledger.schedule_training_pause(
            account["ledger_id"], "2026-12-09", "2026-12-09", morning.isoformat(), moved_to="2026-12-10"
        )
    assert web_push.schedule_reminder(db, account, morning) is True
    sent = []
    assert web_push.deliver_pending(db, morning, lambda _sub, payload: sent.append(payload)) == 1
    assert sent[0]["ttl"] == 12 * 3600


def test_delivery_totals_per_type_and_day_without_account_ids(push_env):
    db, account = push_env
    day1 = datetime(2026, 12, 10, 10, 0, tzinfo=UTC)
    day2 = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)

    # Day 1, alerts: 3 sent -> 1 tapped (also shown), 1 shown only, 1 unconfirmed (not unknown).
    t_tapped = _queue_and_deliver(db, account, "coach_alert", "a:1", now=day1)[0][1]["receipt_token"]
    t_shown = _queue_and_deliver(db, account, "coach_alert", "a:2", now=day1)[0][1]["receipt_token"]
    _queue_and_deliver(db, account, "coach_alert", "a:3", now=day1)
    assert storage.record_receipt(db, t_tapped, "tapped", now=day1 + timedelta(minutes=1))
    assert storage.record_receipt(db, t_shown, "shown", now=day1 + timedelta(minutes=2))

    # Day 1, alerts: 1 legacy sent row with no receipt_token_hash -> unknown.
    with db.catalog_transaction(immediate=True):
        conn = db.catalog_conn
        sub_id = conn.execute("SELECT subscription_id FROM push_subscriptions LIMIT 1").fetchone()[0]
        conn.execute(
            "INSERT INTO push_events (event_id, account_id, dedupe_key, notification_type, payload_json, template_id, created_at) "
            "VALUES ('legacy-evt', ?, 'legacy:1', 'alerts', '{}', NULL, ?)",
            (account["account_id"], day1.isoformat()),
        )
        conn.execute(
            "INSERT INTO push_deliveries (event_id, subscription_id, state, attempts, next_attempt) "
            "VALUES ('legacy-evt', ?, 'sent', 1, ?)",
            (sub_id, day1.isoformat()),
        )
        # Pending and skipped deliveries must not be counted.
        conn.execute(
            "INSERT INTO push_events (event_id, account_id, dedupe_key, notification_type, payload_json, template_id, created_at) "
            "VALUES ('pending-evt', ?, 'pending:1', 'alerts', '{}', NULL, ?)",
            (account["account_id"], day1.isoformat()),
        )
        conn.execute(
            "INSERT INTO push_deliveries (event_id, subscription_id, state, attempts, next_attempt) "
            "VALUES ('pending-evt', ?, 'pending', 0, ?)",
            # Due long after day 2, so the day 2 delivery below doesn't send it.
            (sub_id, (day2 + timedelta(days=30)).isoformat()),
        )

    # Day 2, coach_updates: 1 sent + shown.
    t_day2 = _queue_and_deliver(db, account, "program_published", "p:1", now=day2)[0][1]["receipt_token"]
    assert storage.record_receipt(db, t_day2, "shown", now=day2 + timedelta(minutes=1))

    totals = web_push.delivery_totals(db)
    assert totals == [
        {"day": "2026-12-10", "notification_type": "alerts", "sent": 4, "shown": 2, "tapped": 1, "unknown": 1},
        {"day": "2026-12-11", "notification_type": "coach_updates", "sent": 1, "shown": 1, "tapped": 0, "unknown": 0},
    ]
    for row in totals:
        assert set(row) == {"day", "notification_type", "sent", "shown", "tapped", "unknown"}

    assert web_push.delivery_totals(db, since="2026-12-11") == [
        {"day": "2026-12-11", "notification_type": "coach_updates", "sent": 1, "shown": 1, "tapped": 0, "unknown": 0},
    ]
    assert web_push.delivery_totals(db, until="2026-12-10") == [
        {"day": "2026-12-10", "notification_type": "alerts", "sent": 4, "shown": 2, "tapped": 1, "unknown": 1},
    ]


def test_existing_database_gains_receipt_columns_with_rows_intact():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE accounts(account_id TEXT PRIMARY KEY, status TEXT)")
    conn.execute(
        "CREATE TABLE push_deliveries(event_id TEXT, subscription_id TEXT, state TEXT, "
        "attempts INTEGER, next_attempt TEXT, lease_token TEXT, PRIMARY KEY(event_id, subscription_id))"
    )
    conn.execute(
        "INSERT INTO push_deliveries VALUES ('evt-1', 'sub-1', 'sent', 1, '2026-12-01T10:00:00+00:00', NULL)"
    )

    storage.ensure_schema(conn)
    storage.ensure_schema(conn)  # Safe to re-run.

    columns = {row[1] for row in conn.execute("PRAGMA table_info(push_deliveries)")}
    assert {"receipt_token_hash", "receipt_expires_at", "shown_at", "tapped_at"}.issubset(columns)

    indexes = {row[1] for row in conn.execute("PRAGMA index_list(push_deliveries)")}
    assert "push_receipt_token" in indexes

    row = conn.execute(
        "SELECT event_id, subscription_id, state, attempts, next_attempt, "
        "receipt_token_hash, receipt_expires_at, shown_at, tapped_at "
        "FROM push_deliveries WHERE event_id='evt-1'"
    ).fetchone()
    assert row == ("evt-1", "sub-1", "sent", 1, "2026-12-01T10:00:00+00:00", None, None, None, None)
    conn.close()


def _node(script, **values):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is needed for the Web Push worker harness")
    result = subprocess.run(
        [node, "-e", textwrap.dedent(script)],
        env={**os.environ, **values},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


def test_push_worker_reports_shown_and_tapped_without_blocking():
    _node(
        r"""
        const fs = require('node:fs');
        const vm = require('node:vm');
        const assert = require('node:assert/strict');
        const handlers = new Map();
        const seen = new Map();
        const events = [];
        const fetchCalls = [];
        let failShow = false;
        let fetchMode = 'ok';
        let releaseFetch = null;

        const indexedDB = {open() {
          const request = {};
          queueMicrotask(() => {
            request.result = {close() {}, transaction() {
              const tx = {objectStore() {return {
                get(key) {
                  const read = {};
                  queueMicrotask(() => {
                    read.result = seen.get(key);
                    read.onsuccess();
                    queueMicrotask(() => tx.oncomplete());
                  });
                  return read;
                },
                put(value, key) {seen.set(key, value);},
              };}};
              return tx;
            }};
            request.onsuccess();
          });
          return request;
        }};

        const scope = 'https://mayos.example/app/';
        const shownOptions = [];
        const opened = [];
        const self = {
          registration: {
            scope,
            showNotification: async (title, options) => {
              if (failShow) throw new Error('blocked');
              events.push('show:' + options.tag);
              shownOptions.push(options);
            },
          },
          addEventListener: (name, handler) => handlers.set(name, handler),
          clients: {
            matchAll: async () => [],
            openWindow: async url => {
              events.push('open:' + url);
              opened.push(url);
            },
          },
        };
        const fetch = async (url, init) => {
          fetchCalls.push({url, method: init.method, body: JSON.parse(init.body)});
          events.push('fetch:' + JSON.parse(init.body).kind);
          if (fetchMode === 'fail') throw new TypeError('offline');
          if (fetchMode === 'slow') {
            await new Promise(resolve => { releaseFetch = resolve; });
          }
          return {ok: true, status: 200};
        };

        vm.runInNewContext(
          fs.readFileSync(process.env.WORKER, 'utf8'),
          {self, indexedDB, URL, Date, Set, fetch},
        );
        const run = async (name, properties) => {
          let pending;
          handlers.get(name)({...properties, waitUntil: value => pending = value});
          await pending;
        };

        (async () => {
          // 1. Shown is reported after showNotification succeeds.
          await run('push', {data: {json: () => ({
            title: 'MAYOS', body: 'Push day', tag: 'e-1', url: '/home?push=program',
            receipt_token: 'tok-1', receipt_url: 'https://api.mayos.example/push/receipts',
          })}});
          assert.deepEqual(events.slice(0, 2), ['show:e-1', 'fetch:shown']);
          assert.deepEqual(fetchCalls[0], {
            url: 'https://api.mayos.example/push/receipts',
            method: 'POST',
            body: {token: 'tok-1', kind: 'shown'},
          });

          // 2. On click, opening the app does not wait for a slow receipt fetch.
          fetchMode = 'slow';
          let clickPending;
          handlers.get('notificationclick')({
            notification: {data: shownOptions[0].data, close() {}},
            waitUntil: value => clickPending = value,
          });
          // Yield a few microtasks: openWindow must already have run while fetch is still pending.
          for (let i = 0; i < 5; i++) await Promise.resolve();
          assert.equal(opened.length, 1);
          assert.equal(typeof releaseFetch, 'function');
          releaseFetch();
          await clickPending;
          assert.deepEqual(fetchCalls[1], {
            url: 'https://api.mayos.example/push/receipts',
            method: 'POST',
            body: {token: 'tok-1', kind: 'tapped'},
          });

          // 3. Failed fetch is ignored for both shown and tapped.
          fetchMode = 'fail';
          await run('push', {data: {json: () => ({
            title: 'MAYOS', body: 'Water', tag: 'e-2', url: '/home?push=nutrition',
            receipt_token: 'tok-2', receipt_url: 'https://api.mayos.example/push/receipts',
          })}});
          await run('notificationclick', {notification: {data: shownOptions[1].data, close() {}}});
          assert.equal(opened.length, 2);

          // 4. Old payload without receipt_token still shows and opens without calling fetch.
          const beforeOld = fetchCalls.length;
          fetchMode = 'ok';
          await run('push', {data: {json: () => ({
            title: 'MAYOS', body: 'Legacy', tag: 'e-3', url: '/home',
          })}});
          await run('notificationclick', {notification: {data: shownOptions[2].data, close() {}}});
          assert.equal(fetchCalls.length, beforeOld);
          assert.equal(opened.length, 3);

          // 5. If showNotification fails, shown is not reported.
          failShow = true;
          await assert.rejects(
            run('push', {data: {json: () => ({
              title: 'MAYOS', body: 'Blocked', tag: 'e-4', url: '/home',
              receipt_token: 'tok-4', receipt_url: 'https://api.mayos.example/push/receipts',
            })}}),
            /blocked/,
          );
          assert.equal(fetchCalls.length, beforeOld);
        })().catch(error => {console.error(error); process.exitCode = 1;});
        """,
        WORKER=str(WEB / "push_worker.js"),
    )
