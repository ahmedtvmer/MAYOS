"""Tests for daily per-account activity counts and backfill (#1136, ADR 130)."""

from __future__ import annotations

import sqlite3
import warnings
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from database.backup import CATALOG_SNAPSHOT_NAME, create_daily_backup, daily_backups_root, restore_daily_backup
from database.database_manager import DatabaseManager
from scripts import backfill_account_activity as backfill
from service.account_activity import ACTIVITIES, AccountActivityBuffer
from service.alert_sweep import run_sweep
from service.workouts import CommitOutcome
from svc.account_activity import ACTIVITY_ROUTES
from svc.app import create_app
from svc.auth import token_claims
from svc.dependencies import get_db
from svc.rate_limit import limiter


def _make_db(tmp_path: Path) -> DatabaseManager:
    return DatabaseManager(
        catalog_path=tmp_path / "catalog.db",
        ledgers_dir=tmp_path / "users",
        backups_dir=tmp_path / "backups",
        deletions_path=tmp_path / "deletions.db",
    )


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("JWT_SECRET", "test-secret-key-0123456789abcdef")
    limiter._storage.reset()
    db = _make_db(tmp_path)
    app = create_app()
    app.state.db = db
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client, db, app
    db.catalog_conn.close()
    db.deletions_conn.close()


def _register(client: TestClient, username: str, password: str = "correct-horse-1") -> tuple[str, str]:
    resp = client.post(
        "/auth/register",
        json={"accept_privacy_policy": True, "trainee_id": username, "password": password},
    )
    assert resp.status_code == 201, resp.text
    token = resp.json()["access_token"]
    account_id = str(token_claims(token)["sub"])
    return token, account_id


def _authed(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _activity_rows(db: DatabaseManager, account_id: str | None = None) -> list[tuple[str, str, str, int]]:
    with db.catalog_locked() as conn:
        if account_id is None:
            rows = conn.execute(
                "SELECT account_id, utc_day, activity, count FROM account_daily_activity"
                " ORDER BY account_id, utc_day, activity"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT account_id, utc_day, activity, count FROM account_daily_activity"
                " WHERE account_id = ? ORDER BY utc_day, activity",
                (account_id,),
            ).fetchall()
    return [(str(r[0]), str(r[1]), str(r[2]), int(r[3])) for r in rows]


# --------------------------------------------------------------------------
# 1. Visits, day change, and actions (2xx vs 4xx/5xx/unauthenticated)
# --------------------------------------------------------------------------


def test_one_visit_per_account_and_day_over_many_requests(api):
    client, db, app = api
    token, account_id = _register(client, "many-visits")
    day = "2026-12-20"
    current = [datetime(2026, 12, 20, 10, 0, tzinfo=UTC)]
    app.state.account_activity._clock = lambda: current[0]

    for _ in range(5):
        resp = client.get("/auth/me", headers=_authed(token))
        assert resp.status_code == 200

    app.state.account_activity.flush(db)
    assert _activity_rows(db, account_id) == [(account_id, day, "visit", 1)]

    # After a successful flush, more requests the same day leave nothing pending.
    assert client.get("/auth/me", headers=_authed(token)).status_code == 200
    assert app.state.account_activity.pending_snapshot() == {}
    assert app.state.account_activity.flush(db) == 0
    assert _activity_rows(db, account_id) == [(account_id, day, "visit", 1)]

    # The next UTC day forgets the previous day's flushed visits and records a new one.
    current[0] = datetime(2026, 12, 21, 0, 5, tzinfo=UTC)
    assert client.get("/auth/me", headers=_authed(token)).status_code == 200
    assert app.state.account_activity.pending_snapshot() == {(account_id, "2026-12-21", "visit"): 1}
    app.state.account_activity.flush(db)
    assert _activity_rows(db, account_id) == [
        (account_id, "2026-12-20", "visit", 1),
        (account_id, "2026-12-21", "visit", 1),
    ]


def test_day_change_records_separate_utc_days(api):
    client, db, app = api
    token, account_id = _register(client, "day-rollover")

    current = [datetime(2026, 12, 20, 23, 59, tzinfo=UTC)]
    app.state.account_activity._clock = lambda: current[0]

    assert client.post("/nutrition/water", headers=_authed(token)).status_code == 200
    current[0] = datetime(2026, 12, 21, 0, 1, tzinfo=UTC)
    assert client.post("/nutrition/water", headers=_authed(token)).status_code == 200
    assert client.post("/nutrition/water", headers=_authed(token)).status_code == 200

    app.state.account_activity.flush(db)
    assert _activity_rows(db, account_id) == [
        (account_id, "2026-12-20", "visit", 1),
        (account_id, "2026-12-20", "water_logged", 1),
        (account_id, "2026-12-21", "visit", 1),
        (account_id, "2026-12-21", "water_logged", 2),
    ]


def test_action_counted_on_2xx_and_not_on_4xx_5xx_or_without_signin(api, monkeypatch):
    client, db, app = api
    token, account_id = _register(client, "status-checks")
    day = "2026-12-20"
    app.state.account_activity._clock = lambda: datetime(2026, 12, 20, 12, 0, tzinfo=UTC)

    # Without sign-in: 401 -> neither visit nor action.
    assert client.post("/nutrition/water").status_code == 401
    app.state.account_activity.flush(db)
    assert _activity_rows(db) == []

    # 2xx action -> counted.
    assert client.post("/nutrition/water", headers=_authed(token)).status_code == 200

    # 4xx action (invalid weight payload -> 422) -> not counted.
    resp_4xx = client.post("/profile/weight", headers=_authed(token), json={"weight_kg": -10})
    assert 400 <= resp_4xx.status_code < 500

    # 5xx action -> not counted.
    from service import nutrition as nutrition_service

    def explode(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(nutrition_service, "change_water", explode)
    resp_5xx = client.post("/nutrition/water", headers=_authed(token))
    assert resp_5xx.status_code >= 500

    app.state.account_activity.flush(db)
    assert _activity_rows(db, account_id) == [
        (account_id, day, "visit", 1),
        (account_id, day, "water_logged", 1),
    ]


def test_replayed_workout_sync_does_not_raise_workout_count(api, monkeypatch):
    client, db, app = api
    token, account_id = _register(client, "replay-workout")
    day = "2026-12-20"
    app.state.account_activity._clock = lambda: datetime(2026, 12, 20, 14, 0, tzinfo=UTC)

    from svc.routers import workouts as workouts_router

    outcomes = iter(
        [
            CommitOutcome(created=True, body={"session_id": "s1", "status": "ok"}),
            CommitOutcome(created=False, body={"session_id": "s1", "status": "ok"}),
        ]
    )

    monkeypatch.setattr(
        workouts_router.workouts_service,
        "committed_session",
        lambda _ledger, _cid: next(outcomes),
    )

    payload = {
        "client_session_id": "11111111-1111-4111-8111-111111111111",
        "day_order": 1,
        "readiness": 4,
        "sets": [
            {
                "exercise": {
                    "exercise_id": "sq",
                    "exercise_name": "Squat",
                    "target_reps_min": 5,
                    "target_reps_max": 8,
                },
                "sets": [{"weight_kg": 80.0, "reps": 8}],
            }
        ],
    }
    first = client.post("/workouts/sessions", headers=_authed(token), json=payload)
    assert first.status_code == 201, first.text
    second = client.post("/workouts/sessions", headers=_authed(token), json=payload)
    assert second.status_code == 200, second.text

    app.state.account_activity.flush(db)
    assert _activity_rows(db, account_id) == [
        (account_id, day, "visit", 1),
        (account_id, day, "workout", 1),
    ]


def test_meal_plan_opened_counts_only_when_meals_status_is_ready(api, monkeypatch):
    client, db, app = api
    token, account_id = _register(client, "meal-plan-status")
    day = "2026-12-20"
    app.state.account_activity._clock = lambda: datetime(2026, 12, 20, 15, 0, tzinfo=UTC)

    from svc.routers import nutrition as nutrition_router

    # When meals are not ready (e.g. disabled / no plan), GET /nutrition/meals returns 200
    # but must not count meal_plan_opened.
    monkeypatch.setattr(nutrition_router.meals, "read", lambda _ledger, _today: {"status": "disabled"})
    not_ready = client.get("/nutrition/meals", headers=_authed(token))
    assert not_ready.status_code == 200, not_ready.text
    app.state.account_activity.flush(db)
    assert _activity_rows(db, account_id) == [(account_id, day, "visit", 1)]

    # When status is "ready", meal_plan_opened is counted.
    monkeypatch.setattr(nutrition_router.meals, "read", lambda _ledger, _today: {"status": "ready"})
    ready = client.get("/nutrition/meals", headers=_authed(token))
    assert ready.status_code == 200, ready.text
    app.state.account_activity.flush(db)
    assert _activity_rows(db, account_id) == [
        (account_id, day, "meal_plan_opened", 1),
        (account_id, day, "visit", 1),
    ]


# --------------------------------------------------------------------------
# 2. Failed flush retry, shutdown flush, and error isolation
# --------------------------------------------------------------------------


def test_failed_flush_is_retried_without_loss_or_doubling(tmp_path):
    db = _make_db(tmp_path)
    try:
        account_id = db.create_account("retry-player")
        day = "2026-12-20"
        buf = AccountActivityBuffer(clock=lambda: datetime(2026, 12, 20, 9, 0, tzinfo=UTC))
        buf.record_visit(account_id)
        buf.record_action(account_id, "chat", count=2)

        class FailingDB:
            def record_account_daily_activity_batch(self, _rows):
                raise sqlite3.OperationalError("database is locked")

        assert buf.flush(FailingDB()) == 0
        # Failed visit stays pending so it will be retried.
        assert buf.pending_snapshot()[(account_id, day, "visit")] == 1
        # Newer activity arrives before the retry.
        buf.record_visit(account_id)
        buf.record_action(account_id, "chat", count=3)

        assert buf.flush(db) == 2
        assert _activity_rows(db, account_id) == [
            (account_id, day, "chat", 5),
            (account_id, day, "visit", 1),
        ]
        # Second flush with nothing pending does not double counts; same-day visit stays skipped.
        buf.record_visit(account_id)
        assert buf.pending_snapshot() == {}
        assert buf.flush(db) == 0
        assert _activity_rows(db, account_id) == [
            (account_id, day, "chat", 5),
            (account_id, day, "visit", 1),
        ]
    finally:
        db.catalog_conn.close()
        db.deletions_conn.close()


def test_shutdown_flushes_pending_counts_even_without_monitoring(tmp_path, monkeypatch):
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("JWT_SECRET", "test-secret-key-0123456789abcdef")
    limiter._storage.reset()
    db = _make_db(tmp_path)
    try:
        app = create_app()
        app.state.db = db
        app.dependency_overrides[get_db] = lambda: db
        day = "2026-12-20"
        app.state.account_activity._clock = lambda: datetime(2026, 12, 20, 11, 0, tzinfo=UTC)

        with TestClient(app) as client:
            app.state.monitoring.store = None
            token, account_id = _register(client, "shutdown-flush")
            assert client.post("/nutrition/water", headers=_authed(token)).status_code == 200
            # Nothing written yet before shutdown.
            assert _activity_rows(db, account_id) == []

        # Exiting TestClient runs lifespan shutdown and flushes.
        assert _activity_rows(db, account_id) == [
            (account_id, day, "visit", 1),
            (account_id, day, "water_logged", 1),
        ]
    finally:
        db.catalog_conn.close()
        db.deletions_conn.close()


def test_shutdown_flushes_pending_counts_when_monitoring_flush_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("JWT_SECRET", "test-secret-key-0123456789abcdef")
    limiter._storage.reset()
    db = _make_db(tmp_path)
    try:
        app = create_app()
        app.state.db = db
        app.dependency_overrides[get_db] = lambda: db
        day = "2026-12-20"
        app.state.account_activity._clock = lambda: datetime(2026, 12, 20, 11, 0, tzinfo=UTC)

        def fail_monitoring_flush() -> None:
            raise RuntimeError("monitoring flush failed")

        monkeypatch.setattr(app.state.monitoring, "flush", fail_monitoring_flush)

        account_id = ""
        with pytest.raises(RuntimeError, match="monitoring flush failed"):
            with TestClient(app) as client:
                assert app.state.monitoring.store is not None
                token, account_id = _register(client, "shutdown-flush-mon-fail")
                assert client.post("/nutrition/water", headers=_authed(token)).status_code == 200
                assert _activity_rows(db, account_id) == []

        assert _activity_rows(db, account_id) == [
            (account_id, day, "visit", 1),
            (account_id, day, "water_logged", 1),
        ]
    finally:
        db.catalog_conn.close()
        db.deletions_conn.close()


def test_broken_buffer_never_changes_response(api, monkeypatch):
    client, _db, app = api
    token, _account_id = _register(client, "broken-buffer")

    def boom(*_args, **_kwargs):
        raise RuntimeError("buffer broken")

    monkeypatch.setattr(app.state.account_activity, "record_visit", boom)
    monkeypatch.setattr(app.state.account_activity, "record_action", boom)

    resp_me = client.get("/auth/me", headers=_authed(token))
    assert resp_me.status_code == 200
    resp_water = client.post("/nutrition/water", headers=_authed(token))
    assert resp_water.status_code == 200


# --------------------------------------------------------------------------
# 3. Account deletion, in-memory buffer protection, replay, and pruning
# --------------------------------------------------------------------------


def test_deleted_account_with_counts_in_memory_gets_no_rows(api):
    client, db, app = api
    token, account_id = _register(client, "delete-in-memory")
    app.state.account_activity._clock = lambda: datetime(2026, 12, 20, 10, 0, tzinfo=UTC)

    assert client.post("/nutrition/water", headers=_authed(token)).status_code == 200
    assert app.state.account_activity.pending_snapshot()

    resp = client.request(
        "DELETE", "/auth/account", headers=_authed(token), json={"password": "correct-horse-1"}
    )
    assert resp.status_code == 200, resp.text

    # Flushing after deletion must not write rows for the deleted account.
    app.state.account_activity.flush(db)
    assert _activity_rows(db, account_id) == []


def test_deletion_and_restore_replay_clear_rows(tmp_path):
    db = _make_db(tmp_path)
    try:
        account_id = db.create_account("restore-delete")
        db.record_account_daily_activity_batch(
            [
                (account_id, "2026-12-18", "visit", 1),
                (account_id, "2026-12-18", "chat", 3),
            ]
        )
        assert len(_activity_rows(db, account_id)) == 2

        # Snapshot while account and rows are still live.
        snapshot = create_daily_backup(db, now=datetime(2026, 12, 19, 3, 0, tzinfo=UTC))
        snapshot_path = Path(snapshot["path"])

        # Delete the account: rows are cleared immediately.
        deleted = db.delete_account(account_id)
        assert deleted["ok"] is True
        assert _activity_rows(db, account_id) == []

        # Restore pre-deletion snapshot: deletion replay clears the rows again.
        restore_daily_backup(snapshot_path, db=db)
        assert _activity_rows(db, account_id) == []
    finally:
        db.catalog_conn.close()
        db.deletions_conn.close()


def test_pruning_at_365_days_via_alert_sweep(tmp_path):
    db = _make_db(tmp_path)
    try:
        account_id = db.create_account("prune-player")
        db.record_account_daily_activity_batch(
            [
                (account_id, "2025-12-21", "visit", 1),  # 366 days old -> removed
                (account_id, "2025-12-22", "visit", 1),  # 365 days old -> kept
                (account_id, "2026-12-22", "chat", 2),   # today -> kept
            ]
        )

        run_sweep(db, now=datetime(2026, 12, 22, 12, 0, tzinfo=UTC))
        assert _activity_rows(db, account_id) == [
            (account_id, "2025-12-22", "visit", 1),
            (account_id, "2026-12-22", "chat", 2),
        ]
    finally:
        db.catalog_conn.close()
        db.deletions_conn.close()


# --------------------------------------------------------------------------
# 4. Route table verification against the real FastAPI app
# --------------------------------------------------------------------------


def test_activity_route_table_matches_real_app_routes(api, monkeypatch):
    client, _db, app = api
    with warnings.catch_warnings():
        # GET+HEAD health routes share an operation id; harmless for a path list.
        warnings.filterwarnings("ignore", message="Duplicate Operation ID", category=UserWarning)
        openapi_paths = app.openapi().get("paths", {})

    for (method, path), activity in ACTIVITY_ROUTES.items():
        assert activity in ACTIVITIES
        assert path in openapi_paths, f"Path {path} ({activity}) missing from OpenAPI schema"
        assert method.lower() in openapi_paths[path], (
            f"Method {method} {path} ({activity}) missing from OpenAPI schema"
        )

    token, _account_id = _register(client, "route-template-check")
    captured_routes: list[str] = []

    def capture_record(route: str, _method: str, _status: int, _elapsed_ms: float, at=None) -> None:
        captured_routes.append(route)

    monkeypatch.setattr(app.state.request_metrics, "record", capture_record)

    for method, path in ACTIVITY_ROUTES:
        captured_routes.clear()
        kwargs = {"json": {}} if method != "GET" else {}
        client.request(method, path, headers=_authed(token), **kwargs)
        assert captured_routes == [path], f"Runtime template mismatch for {method} {path}: {captured_routes}"


# --------------------------------------------------------------------------
# 5. Backfill script tests
# --------------------------------------------------------------------------


def _seed_ledger_activity(ledger_path: Path) -> None:
    conn = sqlite3.connect(str(ledger_path))
    try:
        conn.execute(
            "INSERT INTO chat_history (id, role, content, created_at) VALUES"
            " ('c1', 'user', 'hi', '2026-12-18T10:00:00Z'),"
            " ('c2', 'user', 'hi2', '2026-12-18T23:30:00-02:00'),"  # 2026-12-19 UTC!
            " ('c3', 'assistant', 'reply', '2026-12-18T10:01:00Z'),"  # assistant ignored
            " ('c4', 'user', 'today', '2026-12-22T08:00:00Z'),"  # today ignored
            " ('c5', 'user', 'future', '2026-12-25T08:00:00Z')"  # future ignored
        )
        conn.execute(
            "INSERT INTO session_commits (client_session_id, session_id, response_json, committed_at)"
            " VALUES ('cs1', 's1', '{}', '2026-12-19 15:00:00')"
        )
        conn.execute(
            "INSERT INTO nutrition_adherence (entry_date, value, source, created_at)"
            " VALUES ('2026-12-18', 'on_target', 'answered', '2026-12-18T20:00:00+00:00')"
        )
        conn.execute(
            "INSERT INTO food_log_entries (id, entry_date, logged_time, meal_label, kind, name, nutrients_json, created_at)"
            " VALUES ('f1', '2026-12-18', '12:00', 'lunch', 'quick_add', 'Quick', '{}', '2026-12-18T12:00:00Z')"
        )
        conn.execute(
            "INSERT INTO water_log (entry_date, glass_count, updated_at)"
            " VALUES ('2026-12-18', 5, '2026-12-18T18:00:00Z')"
        )
        conn.execute(
            "INSERT INTO injury_records (id, description, reported_at, status)"
            " VALUES ('i1', 'knee', '2026-12-17T09:00:00Z', 'reported')"
        )
        conn.execute(
            "INSERT INTO onboarding_analytics (id, started_at, completed_at)"
            " VALUES (1, '2026-12-15T09:00:00Z', '2026-12-15T09:10:00Z')"
        )
        conn.execute(
            "INSERT INTO nutrition_plan_versions"
            " (id, author, provenance, goal, goal_reason_data_json, daily_activity, targets_json, created_at)"
            " VALUES (1, 'player', 'auto', 'maintain', '{}', 'sitting', '{}', '2026-12-16T10:00:00Z')"
        )
        conn.execute(
            "INSERT INTO nutrition_meal_generation_cache"
            " (entry_date, plan_version_id, fingerprint, variant, payload_json, created_at)"
            " VALUES ('2026-12-16', 1, 'fp', 'training_day', '{}', '2026-12-16T11:00:00Z')"
        )
        conn.commit()
    finally:
        conn.close()


def test_backfill_dry_run_idempotency_live_preservation_and_privacy(tmp_path, capsys):
    db = _make_db(tmp_path)
    try:
        alice_id = db.create_account("alice-secret-name")
        bob_id = db.create_account("bob-missing-tables")
        deleted_id = db.create_account("charlie-deleted")

        with db.catalog_transaction():
            db.catalog_conn.execute(
                "UPDATE accounts SET created_at = ?, last_seen_at = ? WHERE account_id = ?",
                ("2026-12-14T10:00:00Z", "2026-12-22", alice_id),  # today's last_seen_at skipped
            )
            db.catalog_conn.execute(
                "UPDATE accounts SET created_at = ?, last_seen_at = ? WHERE account_id = ?",
                ("2026-12-15T10:00:00Z", "2026-12-16", bob_id),
            )

        # Create Alice's full ledger and seed activity rows.
        with db.open_ledger("alice-secret-name"):
            pass
        _seed_ledger_activity(db.ledgers_dir / "alice-secret-name.db")

        # Create Bob's ledger with missing tables (an older/partial schema).
        bob_ledger = db.ledgers_dir / "bob-missing-tables.db"
        conn = sqlite3.connect(str(bob_ledger))
        conn.execute("CREATE TABLE chat_history (id TEXT, role TEXT, created_at TEXT)")
        conn.execute("INSERT INTO chat_history VALUES ('1', 'user', '2026-12-16T05:00:00Z')")
        conn.commit()
        conn.close()

        # Create a daily backup containing an older last_seen_at for Alice and deleted Charlie.
        backup_dir = daily_backups_root(db.backups_dir) / "20261217"
        backup_dir.mkdir(parents=True)
        backup_catalog = backup_dir / CATALOG_SNAPSHOT_NAME
        bconn = sqlite3.connect(str(backup_catalog))
        bconn.execute("CREATE TABLE accounts (account_id TEXT PRIMARY KEY, last_seen_at TEXT)")
        bconn.execute("INSERT INTO accounts VALUES (?, '2026-12-13')", (alice_id,))
        bconn.execute("INSERT INTO accounts VALUES (?, '2026-12-13')", (deleted_id,))
        bconn.commit()
        bconn.close()

        # Also create an unreadable/corrupt daily backup snapshot.
        corrupt_dir = daily_backups_root(db.backups_dir) / "20261216"
        corrupt_dir.mkdir(parents=True)
        (corrupt_dir / CATALOG_SNAPSHOT_NAME).write_bytes(b"not-a-sqlite-database")

        # Delete Charlie so backfill must skip him.
        db.delete_account(deleted_id)

        # Pre-existing live row on 2026-12-18 with higher count must remain untouched.
        db.record_account_daily_activity_batch([(alice_id, "2026-12-18", "chat", 9)])

        now = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)

        # 1. Dry run writes nothing.
        dry = backfill.run_backfill(db, dry_run=True, now=now)
        assert dry["dry_run"] is True
        assert dry["inserted_rows"] == 0
        assert dry["skipped_files"] == 1
        assert dry["missing_tables"] == 7  # Bob's ledger misses 7 of the 8 tables
        assert _activity_rows(db) == [(alice_id, "2026-12-18", "chat", 9)]

        # 2. First real run populates past days, preserves live row, skips today/future & deleted.
        first = backfill.run_backfill(db, dry_run=False, now=now)
        assert first["inserted_rows"] > 0
        assert first["skipped_files"] == 1
        assert first["missing_tables"] == 7

        alice_rows = dict(((day, act), cnt) for _, day, act, cnt in _activity_rows(db, alice_id))
        # Live row untouched (stays 9, not lowered to 1 and not doubled to 10).
        assert alice_rows[("2026-12-18", "chat")] == 9
        # Offset timestamp '2026-12-18T23:30:00-02:00' shifted to 2026-12-19 UTC.
        assert alice_rows[("2026-12-19", "chat")] == 1
        assert alice_rows[("2026-12-19", "workout")] == 1
        assert alice_rows[("2026-12-18", "meal_ticked")] == 1
        assert alice_rows[("2026-12-18", "food_logged")] == 1
        assert alice_rows[("2026-12-18", "water_logged")] == 1
        assert alice_rows[("2026-12-17", "injury_reported")] == 1
        assert alice_rows[("2026-12-15", "setup_finished")] == 1
        assert alice_rows[("2026-12-16", "meal_plan_opened")] == 1
        # Visits include backup day (13), signup day (14), and all action days (15..19).
        for expected_day in (
            "2026-12-13",
            "2026-12-14",
            "2026-12-15",
            "2026-12-16",
            "2026-12-17",
            "2026-12-18",
            "2026-12-19",
        ):
            assert alice_rows[(expected_day, "visit")] == 1
        # Today (2026-12-22) and future (2026-12-25) are absent.
        assert all(day < "2026-12-22" for day, _ in alice_rows)
        # Deleted account has no rows.
        assert _activity_rows(db, deleted_id) == []

        # 3. Second run changes nothing.
        snapshot_after_first = _activity_rows(db)
        second = backfill.run_backfill(db, dry_run=False, now=now)
        assert second["inserted_rows"] == 0
        assert _activity_rows(db) == snapshot_after_first

        # 4. Printed output contains totals only — zero identifiers.
        rendered = backfill.format_summary(first)
        for forbidden in (
            "alice-secret-name",
            "bob-missing-tables",
            "charlie-deleted",
            alice_id,
            bob_id,
            deleted_id,
        ):
            assert forbidden not in rendered
        assert "accounts: 2" in rendered
        assert "skipped_files: 1" in rendered

        # Also verify CLI main() output has no identifiers.
        exit_code = backfill.main(
            [
                "--dry-run",
                "--catalog",
                str(db.catalog_path),
                "--users-dir",
                str(db.ledgers_dir),
                "--backups-dir",
                str(db.backups_dir),
            ]
        )
        assert exit_code == 0
        stdout = capsys.readouterr().out
        for forbidden in (
            "alice-secret-name",
            "bob-missing-tables",
            "charlie-deleted",
            alice_id,
            bob_id,
            deleted_id,
        ):
            assert forbidden not in stdout
    finally:
        db.catalog_conn.close()
        db.deletions_conn.close()
