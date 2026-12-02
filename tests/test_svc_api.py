"""FastAPI route tests: isolated DB, bypassed JWT subject, mocked LLM-bound calls."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from database.database_manager import DatabaseManager
from svc.app import create_app
from svc.dependencies import VerifiedPlayer, get_current_player, get_db, get_verified_player
from tests.fakes.chat_model import ScriptedChatModel


TEST_JWT_SECRET = "test-secret-key-0123456789abcdef"


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    monkeypatch.delenv("MAYOS_CLIENT_IP_HEADER", raising=False)
    from svc.rate_limit import limiter

    limiter._storage.reset()
    catalog_path = tmp_path / "catalog.db"
    db = DatabaseManager(
        catalog_path=catalog_path,
        ledgers_dir=tmp_path / "users",
        backups_dir=tmp_path / "backups",
        default_ledger_id="bootstrap",
    )
    app = create_app()
    app.state.test_db = db
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_player] = lambda: "alice"

    def _verified_player():
        account = db.get_active_account_by_username("alice")
        if account is None:
            player = VerifiedPlayer("alice", "alice", 1)
        else:
            player = VerifiedPlayer(account["ledger_id"], account["account_id"], account["session_epoch"])
        player.jti = "test-jti"
        return player

    app.dependency_overrides[get_verified_player] = _verified_player
    with TestClient(app) as test_client:
        yield test_client
    if db.ledger_conn is not None:
        db.ledger_conn.close()
    db.catalog_conn.close()


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["status"] in {"ok", "draining"}


def test_register_login_roundtrip(client):
    assert client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "Alice!", "password": "correct-horse-1"}).status_code == 201
    assert client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"}).status_code == 409
    assert client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "shorty", "password": "short"}).status_code == 422
    login = client.post("/auth/login", json={"trainee_id": "alice", "password": "correct-horse-1"})
    assert login.status_code == 200
    assert login.json()["trainee_id"] == "alice"
    assert login.json()["token_type"] == "bearer"
    # Unknown user and wrong password are indistinguishable.
    ghost = client.post("/auth/login", json={"trainee_id": "ghost", "password": "correct-horse-9"})
    wrong = client.post("/auth/login", json={"trainee_id": "alice", "password": "wrong-horse-99"})
    assert ghost.status_code == wrong.status_code == 401
    assert ghost.json() == wrong.json()
    assert ghost.json()["detail"] == "Invalid credentials."
    assert ghost.json()["message_code"] == "auth.invalid_credentials.v1"
    assert wrong.json()["message_fallback"] == "Invalid credentials."


def test_connection_failure_batch_is_authenticated_bounded_and_route_only(client):
    registration = client.post(
        "/auth/register",
        json={"accept_privacy_policy": True, "trainee_id": "failure-report", "password": "correct-horse-1"},
    )
    headers = {"Authorization": f"Bearer {registration.json()['access_token']}"}
    event = {
        "occurred_at": datetime.now(UTC).isoformat(),
        "failure_type": "dns",
        "offline_reported": True,
        "platform": "web",
        "app_build": "1.2.3",
        "route_template": "/profile/injuries/private-injury-912",
    }
    events = [
        event,
        {
            **event,
            "route_template": (
                "/profile/injuries/private-injury-913/clearances/private-clearance-914"
            ),
        },
        {
            **event,
            "route_template": "/profile/injuries/private-query-59?private-query-60",
        },
        {
            **event,
            "route_template": (
                "/profile/injuries/private-injury-915/wrong-segment/private-clearance-916"
            ),
        },
        {**event, "route_template": "/profile"},
    ]
    assert client.post(
        "/client/connection-failures", json={"failures": [event]}
    ).status_code == 401

    accepted = client.post(
        "/client/connection-failures", json={"failures": events}, headers=headers
    )

    assert accepted.status_code == 202
    assert accepted.json() == {"accepted": 5}
    rows = client.app.state.connection_failure_metrics.measurements.snapshot()
    route_counts = {row["dimensions"]["route"]: row["count"] for row in rows}
    assert route_counts == {
        "/profile/injuries/{id}": 1,
        "/profile/injuries/{id}/clearances/{id}": 1,
        "/unknown": 2,
        "/profile": 1,
    }
    stored = str(rows)
    private_values = (
        "private-injury-912",
        "private-injury-913",
        "private-clearance-914",
        "private-query-59",
        "private-query-60",
        "private-injury-915",
        "private-clearance-916",
    )
    for private_value in private_values:
        assert private_value not in stored
    assert "failure-report" not in stored
    account = client.app.state.test_db.get_active_account_by_username("failure-report")
    assert account["account_id"] not in stored
    assert "app_build" not in stored and "offline_reported" not in stored
    from svc.monitoring.store import MetricsStore

    metrics = client.app.state.connection_failure_metrics.measurements
    persisted_store = MetricsStore(client.app.state.test_db.catalog_path)
    persisted_store.write(
        "connection-failure-test",
        "client_connection_failures",
        metrics.pending(),
        datetime.now(UTC),
    )
    persisted = persisted_store.history(
        "another-process", datetime.now(UTC) - timedelta(hours=1)
    )
    assert len(persisted) == 4
    for private_value in private_values:
        assert private_value not in str(persisted)
    assert "failure-report" not in str(persisted)

    body = {"failures": [{**event, "body": "private-body-31"}]}
    assert client.post("/client/connection-failures", json=body, headers=headers).status_code == 422
    assert client.post(
        "/client/connection-failures", json={"failures": [event] * 200}, headers=headers
    ).status_code == 202
    oversized = {"failures": [event] * 201}
    assert client.post(
        "/client/connection-failures", json=oversized, headers=headers
    ).status_code == 422


def test_connection_failure_upload_is_rate_limited_per_authenticated_account(client):
    client.app.state.db = client.app.state.test_db
    registration = client.post(
        "/auth/register",
        json={"accept_privacy_policy": True, "trainee_id": "failure-rate", "password": "correct-horse-1"},
    )
    headers = {"Authorization": f"Bearer {registration.json()['access_token']}"}
    payload = {
        "failures": [
            {
                "occurred_at": datetime.now(UTC).isoformat(),
                "failure_type": "other",
                "offline_reported": False,
                "platform": "android",
                "app_build": "2",
                "route_template": "/profile",
            }
        ]
    }

    responses = [
        client.post("/client/connection-failures", json=payload, headers=headers)
        for _ in range(11)
    ]

    assert [response.status_code for response in responses] == [202] * 10 + [429]
    other_registration = client.post(
        "/auth/register",
        json={"accept_privacy_policy": True, "trainee_id": "failure-other", "password": "correct-horse-1"},
    )
    other_headers = {"Authorization": f"Bearer {other_registration.json()['access_token']}"}
    assert client.post(
        "/client/connection-failures", json=payload, headers=other_headers
    ).status_code == 202


def test_delayed_connection_failures_keep_event_hour_and_survive_flush(client):
    from svc.monitoring.store import MetricsStore

    registration = client.post(
        "/auth/register",
        json={"accept_privacy_policy": True, "trainee_id": "delayed-report", "password": "correct-horse-1"},
    )
    headers = {"Authorization": f"Bearer {registration.json()['access_token']}"}
    now = datetime.now(UTC)
    event = {
        "failure_type": "receive_timeout", "offline_reported": False,
        "platform": "android", "app_build": "42", "route_template": "/profile",
    }
    # Older delayed hours must not be pruned before the next monitoring flush.
    times = [now - timedelta(days=8), now, now - timedelta(days=31), now + timedelta(minutes=10)]
    response = client.post(
        "/client/connection-failures", headers=headers,
        json={"failures": [{**event, "occurred_at": instant.isoformat()} for instant in times]},
    )
    assert response.status_code == 202
    assert response.json() == {"accepted": 2}
    monitoring = client.app.state.monitoring
    monitoring.store = MetricsStore(client.app.state.test_db.catalog_path)
    monitoring.flush()
    monitoring.flush()
    persisted = [
        row for row in monitoring.store.history("another-process", now - timedelta(days=30))
        if row["provider"] == "client_connection_failures"
    ]
    assert {row["hour_utc"]: row["count"] for row in persisted} == {
        instant.replace(minute=0, second=0, microsecond=0).isoformat(): 1
        for instant in times[:2]
    }


def test_http_error_messages_are_additive_and_validation_values_are_allowlisted(client):
    ordinary = client.get("/workouts/exercises/not-a-real-id")
    assert ordinary.status_code == 404
    assert ordinary.json()["detail"] == "Unknown exercise id."
    assert ordinary.json()["message_code"] == "http.not_found.v1"
    assert ordinary.json()["message_fallback"] == "Unknown exercise id."

    rejected = "x" * 401
    invalid = client.post("/chat/messages", json={"content": rejected})
    assert invalid.status_code == 422
    body = invalid.json()
    assert isinstance(body["detail"], list)
    assert body["message_code"] == "http.input_too_long.v1"
    assert body["message_params"] == {"limit": 400}
    assert body["message_fallback"] == "The request contains invalid fields."
    assert rejected not in str(body["message_params"])

    framework_invalid = client.post("/auth/login", json={})
    assert framework_invalid.status_code == 422
    assert framework_invalid.json()["message_code"] == "http.validation_failed.v1"
    assert framework_invalid.json()["message_params"] == {}
    assert framework_invalid.json()["detail"] != "The request contains invalid fields."


def test_bodyless_http_exceptions_keep_204_and_304_responses(client):
    from fastapi import HTTPException

    def empty_response(status_code: int):
        def endpoint():
            raise HTTPException(status_code=status_code)

        return endpoint

    client.app.add_api_route("/test-empty-204", empty_response(204), methods=["GET"])
    client.app.add_api_route("/test-empty-304", empty_response(304), methods=["GET"])

    for status_code in (204, 304):
        response = client.get(f"/test-empty-{status_code}")
        assert response.status_code == status_code
        assert response.content == b""


def test_rate_limit_error_has_structured_metadata(client):
    client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"})
    responses = [
        client.post("/auth/login", json={"trainee_id": "alice", "password": "correct-horse-1"})
        for _ in range(7)
    ]
    limited = next(response for response in responses if response.status_code == 429)
    assert limited.json()["error"] == "Rate limit exceeded: 5 per 1 minute"
    assert limited.json()["message_code"] == "http.rate_limited.v1"
    assert limited.json()["message_params"] == {}
    assert limited.json()["message_fallback"] == "Rate limit exceeded: 5 per 1 minute"


def test_login_rate_limit_ignores_fabricated_bearer_headers(client):
    responses = [
        client.post(
            "/auth/login",
            json={"trainee_id": "alice", "password": "wrong-password"},
            headers={"Authorization": f"Bearer invalid-token-{attempt:04d}"},
        )
        for attempt in range(1, 7)
    ]
    assert [response.status_code for response in responses] == [401] * 5 + [429]


def test_login_failures_during_cooldown_do_not_extend_lock(client, monkeypatch):
    from datetime import UTC, datetime, timedelta
    from service import auth as auth_service

    client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"})
    monkeypatch.setenv("LOGIN_LOCKOUT_THRESHOLD", "1")
    monkeypatch.setenv("LOGIN_LOCKOUT_COOLDOWN_SECONDS", "60")
    initial = datetime(2026, 1, 1, tzinfo=UTC)

    class FrozenDateTime(datetime):
        current = initial

        @classmethod
        def now(cls, tz=None):
            return cls.current

    monkeypatch.setattr(auth_service, "datetime", FrozenDateTime)
    wrong = {"trainee_id": "alice", "password": "wrong-password"}
    assert client.post("/auth/login", json=wrong).status_code == 401
    account = client.app.state.test_db.get_active_account_by_username("alice")
    lockout_state = client.app.state.test_db.catalog_conn.execute(
        "SELECT failed_at, failure_count, locked_until FROM account_login_failures WHERE account_id = ?",
        (account["account_id"],),
    ).fetchone()
    FrozenDateTime.current += timedelta(seconds=30)
    assert client.post("/auth/login", json=wrong).status_code == 401
    assert client.app.state.test_db.catalog_conn.execute(
        "SELECT failed_at, failure_count, locked_until FROM account_login_failures WHERE account_id = ?",
        (account["account_id"],),
    ).fetchone() == lockout_state
    FrozenDateTime.current += timedelta(seconds=31)
    assert client.post(
        "/auth/login", json={"trainee_id": "alice", "password": "correct-horse-1"}
    ).status_code == 200


def test_login_lockout_refuses_correct_password_and_matches_unknown_shape(client, monkeypatch):
    client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"})
    monkeypatch.setenv("LOGIN_LOCKOUT_THRESHOLD", "2")
    monkeypatch.setenv("LOGIN_LOCKOUT_WINDOW_SECONDS", "900")
    monkeypatch.setenv("LOGIN_LOCKOUT_COOLDOWN_SECONDS", "900")
    for _ in range(2):
        assert client.post("/auth/login", json={"trainee_id": "alice", "password": "wrong-password"}).status_code == 401
    locked = client.post("/auth/login", json={"trainee_id": "alice", "password": "correct-horse-1"})
    unknown = client.post("/auth/login", json={"trainee_id": "nobody", "password": "wrong-password"})
    assert locked.status_code == unknown.status_code == 401
    assert locked.json() == unknown.json()


@pytest.mark.parametrize(
    ("header_name", "setting"),
    [
        ("x-caller-ip", " X-Caller-IP "),
        ("cf-connecting-ip", "cf-connecting-ip"),
    ],
)
def test_login_rate_limit_uses_trusted_caller_header(
    client, monkeypatch, header_name, setting
):
    monkeypatch.setenv("MAYOS_CLIENT_IP_HEADER", setting)

    def failed_login(caller_ip):
        return client.post(
            "/auth/login",
            json={"trainee_id": "alice", "password": "wrong-password"},
            headers={header_name: caller_ip},
        )

    for _ in range(5):
        assert failed_login("198.51.100.10").status_code == 401
    assert failed_login("198.51.100.11").status_code == 401
    assert failed_login("198.51.100.10").status_code == 429


def test_login_rate_limit_ignores_forwarded_headers_without_configuration(client, monkeypatch):
    monkeypatch.delenv("MAYOS_CLIENT_IP_HEADER", raising=False)
    # The retired Fly variable no longer makes Fly-Client-IP trusted (#574).
    monkeypatch.setenv("FLY_APP_NAME", "mayos-api")

    def failed_login(headers):
        return client.post(
            "/auth/login",
            json={"trainee_id": "alice", "password": "wrong-password"},
            headers=headers,
        )

    for _ in range(5):
        assert failed_login({"CF-Connecting-IP": "198.51.100.10"}).status_code == 401
    assert failed_login(
        {"X-Forwarded-For": "198.51.100.11", "Fly-Client-IP": "198.51.100.11"}
    ).status_code == 429


def test_configured_header_missing_or_invalid_falls_back_to_socket(client, monkeypatch):
    monkeypatch.setenv("MAYOS_CLIENT_IP_HEADER", "x-caller-ip")

    def failed_login(headers):
        return client.post(
            "/auth/login",
            json={"trainee_id": "alice", "password": "wrong-password"},
            headers=headers,
        )

    for attempt in range(5):
        assert failed_login(
            {
                "x-caller-ip": f"invalid-{attempt}",
                "cf-connecting-ip": f"198.51.100.{attempt + 10}",
            }
        ).status_code == 401
    assert failed_login({"cf-connecting-ip": "198.51.100.99"}).status_code == 429


@pytest.mark.parametrize(
    ("first_ip", "same_bucket_ip", "other_bucket_ip"),
    [
        ("2001:db8:1:2::1", "2001:db8:1:2::abcd", "2001:db8:1:3::1"),
        ("::ffff:192.0.2.1", "192.0.2.1", "192.0.2.2"),
    ],
)
def test_login_rate_limit_groups_callers_by_network(
    client, monkeypatch, first_ip, same_bucket_ip, other_bucket_ip
):
    monkeypatch.setenv("MAYOS_CLIENT_IP_HEADER", "x-caller-ip")

    def failed_login(caller_ip):
        return client.post(
            "/auth/login",
            json={"trainee_id": "alice", "password": "wrong-password"},
            headers={"x-caller-ip": caller_ip},
        )

    for _ in range(5):
        assert failed_login(first_ip).status_code == 401
    assert failed_login(same_bucket_ip).status_code == 429
    assert failed_login(other_bucket_ip).status_code == 401


def test_model_limit_refusal_has_structured_metadata_before_chat_stream(client, monkeypatch):
    from service.model_limits import DAILY_TOKEN_LIMIT_DETAIL, ModelLimitExceeded
    from svc.routers import chat as chat_router

    client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"})

    def refuse(*_args, **_kwargs):
        raise ModelLimitExceeded(DAILY_TOKEN_LIMIT_DETAIL, "daily_tokens")

    monkeypatch.setattr(chat_router, "admit_model_request", refuse)
    response = client.post("/chat/messages", json={"content": "Help me plan."})
    assert response.status_code == 429
    body = response.json()
    assert body["detail"] == DAILY_TOKEN_LIMIT_DETAIL
    assert body["message_code"] == "ai_limit.daily_usage.v1"
    assert body["message_params"] == {}


def test_remember_me_token_lifetime(client, monkeypatch):
    import jwt as pyjwt

    def lifetime_hours(token):
        claims = pyjwt.decode(token, TEST_JWT_SECRET, algorithms=["HS256"])
        return (claims["exp"] - claims["iat"]) / 3600

    registered = client.post(
        "/auth/register",
        json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1", "remember_me": True},
    )
    assert registered.status_code == 201
    assert lifetime_hours(registered.json()["access_token"]) == 720  # 30 days remembered

    default_login = client.post("/auth/login", json={"trainee_id": "alice", "password": "correct-horse-1"})
    assert lifetime_hours(default_login.json()["access_token"]) == 2

    remembered = client.post(
        "/auth/login", json={"trainee_id": "alice", "password": "correct-horse-1", "remember_me": True}
    )
    assert lifetime_hours(remembered.json()["access_token"]) == 720

    monkeypatch.setenv("JWT_REMEMBER_ME_HOURS", "48")
    overridden = client.post(
        "/auth/login", json={"trainee_id": "alice", "password": "correct-horse-1", "remember_me": True}
    )
    assert lifetime_hours(overridden.json()["access_token"]) == 48




def test_cross_user_isolation_with_real_jwt(tmp_path, monkeypatch):
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    from svc.rate_limit import limiter

    limiter._storage.reset()
    catalog_path = tmp_path / "catalog.db"
    db = DatabaseManager(
        catalog_path=catalog_path, ledgers_dir=tmp_path / "users", backups_dir=tmp_path / "backups", default_ledger_id="bootstrap"
    )
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    try:
        with TestClient(app) as api:
            alice = api.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"}).json()
            bob_token = api.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "bob", "password": "correct-horse-2"}).json()["access_token"]
            alice_headers = {"Authorization": f"Bearer {alice['access_token']}"}
            bob_headers = {"Authorization": f"Bearer {bob_token}"}
            assert api.put("/profile", json={"current_goal": "AliceGoal"}, headers=alice_headers).status_code == 200
            # Bob sees none of Alice's data.
            assert api.get("/profile", headers=bob_headers).status_code == 404
            assert api.get("/chat/history", headers=bob_headers).json() == []
            assert api.get("/profile", headers=alice_headers).json()["current_goal"] == "AliceGoal"
            # No token at all is rejected.
            assert api.get("/profile").status_code in {401, 403}
    finally:
        if db.ledger_conn is not None:
            db.ledger_conn.close()
        db.catalog_conn.close()


def _real_jwt_app(tmp_path, monkeypatch):
    """App with real JWT verification (no subject override) on an isolated DB."""
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    from svc.rate_limit import limiter

    limiter._storage.reset()
    catalog_path = tmp_path / "catalog.db"
    db = DatabaseManager(
        catalog_path=catalog_path, ledgers_dir=tmp_path / "users", backups_dir=tmp_path / "backups", default_ledger_id="bootstrap"
    )
    db.catalog_conn.executemany(
        "INSERT INTO exercises (id, name, body_part, target_muscle, equipment) "
        "VALUES (?, ?, 'Test', 'Test', 'Test')",
        [("sq", "Squat"), ("bp", "Bench Press"), ("row", "Row")],
    )
    db.catalog_conn.commit()
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    return app, db


def test_active_program_served_for_returning_user(tmp_path, monkeypatch):
    app, db = _real_jwt_app(tmp_path, monkeypatch)
    try:
        with TestClient(app) as api:
            token = api.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"}).json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}
            db.switch_user("alice")
            db.ledger.upsert_player_profile({"current_goal": "Strength"})
            db.ledger.save_training_program(
                {
                    "program_name": "Saved Split",
                    "weekly_frequency": 3,
                    "split_type": "Full Body",
                    "days": [
                        {
                            "day_name": "Full A",
                            "day_order": 1,
                            "warmup_exercises": [
                                {
                                    "exercise_id": "sq",
                                    "exercise_name": "Squat",
                                    "sets": 1,
                                    "reps": 10,
                                }
                            ],
                            "exercises": [
                                {"exercise_id": "sq", "target_sets": 3, "target_reps_min": 5, "target_reps_max": 8, "target_rpe": 8.5},
                                {"exercise_id": "bp", "target_sets": 3, "target_reps_min": 5, "target_reps_max": 8, "target_rpe": 8.5},
                                {"exercise_id": "row", "target_sets": 3, "target_reps_min": 5, "target_reps_max": 8, "target_rpe": 8.5},
                            ],
                        }
                    ],
                }
            )
            db.catalog_conn.executemany(
                "UPDATE exercises SET equipment = ? WHERE id = ?",
                [("body weight", "sq"), ("barbell", "bp"), ("band", "row")],
            )
            db.catalog_conn.commit()
            resp = api.get("/programs/active", headers=headers)
            assert resp.status_code == 200
            assert resp.json()["program_name"] == "Saved Split"
            equipment_by_id = {
                exercise["exercise_id"]: exercise["equipment"]
                for exercise in resp.json()["days"][0]["exercises"]
            }
            assert equipment_by_id == {
                "sq": "body weight",
                "bp": "barbell",
                "row": "band",
            }
            warmup = resp.json()["days"][0]["warmup_exercises"][0]
            assert warmup["equipment"] == "body weight"
    finally:
        if db.ledger_conn is not None:
            db.ledger_conn.close()
        db.catalog_conn.close()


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


def _saved_split_payload():
    return {
        "program_name": "Saved Split",
        "weekly_frequency": 3,
        "split_type": "Full Body",
        "days": [
            {
                "day_name": "Full A",
                "day_order": 1,
                "exercises": [
                    {"exercise_id": "sq", "target_sets": 3, "target_reps_min": 5, "target_reps_max": 8, "target_rpe": 8.5},
                    {"exercise_id": "bp", "target_sets": 3, "target_reps_min": 5, "target_reps_max": 8, "target_rpe": 8.5},
                    {"exercise_id": "row", "target_sets": 3, "target_reps_min": 5, "target_reps_max": 8, "target_rpe": 8.5},
                ],
            }
        ],
    }


def test_workout_commit_detects_prs_and_dashboard_serves_them(tmp_path, monkeypatch):
    app, db = _real_jwt_app(tmp_path, monkeypatch)
    try:
        with TestClient(app) as api:
            token = api.post(
                "/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"}
            ).json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}
            db.switch_user("alice")
            db.ledger.upsert_player_profile({"current_goal": "Strength"})
            db.ledger.save_training_program(_saved_split_payload())

            payload = {
                "day_order": 1,
                "readiness": 4,
                "session_notes": "",
                "sets": [
                    {
                        "exercise": _exercise_payload("sq", "Squat"),
                        "sets": [{"weight_kg": 100.0, "reps": 5, "rpe": 8.0}],
                    }
                ],
            }
            baseline = api.post("/workouts/sessions", headers=headers, json=payload)
            assert baseline.status_code == 201
            # The first session of an exercise is its baseline, not a record (ADR 042).
            assert baseline.json()["new_prs"] == []
            assert "🏆" not in baseline.json()["debrief"]

            payload["sets"][0]["sets"] = [{"weight_kg": 102.5, "reps": 5, "rpe": 8.0}]
            commit = api.post("/workouts/sessions", headers=headers, json=payload)
            assert commit.status_code == 201
            body = commit.json()
            assert {event["record_type"] for event in body["new_prs"]} == {"max_weight", "max_e1rm"}
            assert "🏆 New PR: Squat" in body["debrief"]

            shelf = api.get("/dashboard/personal-records", headers=headers)
            assert shelf.status_code == 200
            assert any(record["exercise_id"] == "sq" for record in shelf.json())

            db.catalog_conn.execute(
                "UPDATE exercises SET equipment = 'body weight' WHERE id = 'sq'"
            )
            db.catalog_conn.commit()
            history = api.get("/dashboard/exercises/sq/history", headers=headers).json()
            assert history["records"]
            assert history["equipment"] == "body weight"
    finally:
        if db.ledger_conn is not None:
            db.ledger_conn.close()
        db.catalog_conn.close()


def test_session_export_csv_json_and_404(tmp_path, monkeypatch):
    app, db = _real_jwt_app(tmp_path, monkeypatch)
    try:
        with TestClient(app) as api:
            token = api.post(
                "/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"}
            ).json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}

            assert api.get("/workouts/sessions/export.csv", headers=headers).status_code == 404
            assert api.get("/workouts/sessions/export.json", headers=headers).status_code == 404

            db.switch_user("alice")
            db.ledger.upsert_player_profile({"current_goal": "Strength"})
            db.ledger.save_training_program(_saved_split_payload())
            commit = api.post(
                "/workouts/sessions",
                headers=headers,
                json={
                    "day_order": 1,
                    "readiness": 4,
                    "session_notes": "",
                    "sets": [
                        {
                            "exercise": _exercise_payload("sq", "Squat"),
                            "sets": [{"weight_kg": 100.0, "reps": 8, "rpe": 8.5}],
                        }
                    ],
                },
            )
            assert commit.status_code == 201

            csv_response = api.get("/workouts/sessions/export.csv", headers=headers)
            assert csv_response.status_code == 200
            assert csv_response.headers["content-type"].startswith("text/csv")
            assert "attachment" in csv_response.headers["content-disposition"]
            csv_text = csv_response.text
            assert csv_text.splitlines()[0].split(",")[0] == "session_date"
            assert "Squat" in csv_text
            assert "131.67" in csv_text  # 100 kg x 8 @ RPE 8.5 e1RM
            assert "800.0" in csv_text

            json_response = api.get("/workouts/sessions/export.json", headers=headers)
            assert json_response.status_code == 200
            payload = json_response.json()
            assert payload["schema_version"] == 1
            session = payload["sessions"][0]
            assert session["coach_debrief"]
            assert session["exercises"][0]["exercise_name"] == "Squat"
            assert session["exercises"][0]["sets"][0]["e1rm_kg"] == 131.67
    finally:
        if db.ledger_conn is not None:
            db.ledger_conn.close()
        db.catalog_conn.close()


def test_logout_revokes_token(tmp_path, monkeypatch):
    app, db = _real_jwt_app(tmp_path, monkeypatch)
    try:
        with TestClient(app) as api:
            token = api.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"}).json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}
            assert api.get("/dashboard/exercises", headers=headers).status_code == 200
            assert api.post("/auth/logout", headers=headers).status_code == 204
            assert api.get("/dashboard/exercises", headers=headers).status_code == 401
    finally:
        if db.ledger_conn is not None:
            db.ledger_conn.close()
        db.catalog_conn.close()


def test_revoked_token_rejected_on_routes_without_a_ledger(tmp_path, monkeypatch):
    """A logged-out jti is refused by every authenticated route (defect #1).

    Recovery-email and catalog routes depend only on ``get_verified_player`` and
    never mount a request ledger, so they regressed before that dependency ran the
    revocation check itself.
    """
    app, db = _real_jwt_app(tmp_path, monkeypatch)
    try:
        with TestClient(app) as api:
            token = api.post(
                "/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"}
            ).json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}
            assert api.get("/auth/email", headers=headers).status_code == 200
            assert api.post("/auth/email", headers=headers, json={"email": "a@example.com"}).status_code == 200
            assert api.get("/workouts/exercises", params={"query": "squat"}, headers=headers).status_code == 200

            assert api.post("/auth/logout", headers=headers).status_code == 204

            assert api.get("/auth/email", headers=headers).status_code == 401
            assert api.post("/auth/email", headers=headers, json={"email": "b@example.com"}).status_code == 401
            assert api.get("/workouts/exercises", params={"query": "squat"}, headers=headers).status_code == 401
    finally:
        if db.ledger_conn is not None:
            db.ledger_conn.close()
        db.catalog_conn.close()


def test_expired_token_rejected(tmp_path, monkeypatch):
    from svc.auth import create_access_token

    app, db = _real_jwt_app(tmp_path, monkeypatch)
    try:
        with TestClient(app) as api:
            api.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"})
            stale = create_access_token("alice", expires_hours=-1)
            assert api.get("/dashboard/exercises", headers={"Authorization": f"Bearer {stale}"}).status_code == 401
    finally:
        if db.ledger_conn is not None:
            db.ledger_conn.close()
        db.catalog_conn.close()


def test_login_rate_limit(client):
    client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"})
    statuses = [client.post("/auth/login", json={"trainee_id": "alice", "password": "correct-horse-1"}).status_code for _ in range(7)]
    assert statuses.count(200) == 5
    assert statuses.count(429) == 2


def test_profile_crud_without_body_identity(client):
    client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"})
    assert client.get("/profile").status_code == 404
    # A body-supplied identity must be ignored: schemas reject it and the JWT subject wins.
    identity_attempt = client.put(
        "/profile", json={"current_goal": "Strength", "trainee_id": "bob"}
    )
    assert identity_attempt.status_code == 422
    update = client.put("/profile", json={"current_goal": "Strength"})
    assert update.status_code == 200
    profile = client.get("/profile").json()
    assert profile["current_goal"] == "Strength"
    assert profile["coach_tone"] == "direct"
    assert profile["custom_instructions"] == ""
    persona = client.put("/profile/persona", json={"coach_tone": "direct"})
    assert persona.status_code == 200
    assert client.get("/profile").json()["custom_instructions"] == ""


def test_profile_injury_records_create_and_update_through_http(client):
    client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"})
    assert client.put("/profile", json={"current_goal": "Strength"}).status_code == 200

    created = client.post(
        "/profile/injuries",
        json={"body_area": "shoulder", "description": "Left shoulder pain when pressing"},
    )
    assert created.status_code == 201, created.text
    record = created.json()
    assert record["body_area"] == "shoulder"
    assert record["catalog_body_parts"] == ["shoulders", "upper arms"]
    assert record["status"] == "reported"
    assert record["reported_at"]

    profile = client.get("/profile")
    assert profile.status_code == 200
    assert profile.json()["injuries"] == [record]

    updated = client.put(
        f"/profile/injuries/{record['id']}",
        json={
            "body_area": "shoulder",
            "description": "Left shoulder pain when pressing",
            "status": "physician_seen",
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["status"] == "physician_seen"
    assert client.put(
        "/profile/injuries/missing",
        json={"body_area": "knee", "description": "Pain", "status": "reported"},
    ).status_code == 404


def test_profile_injury_rejects_unknown_area_and_status(client):
    client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"})
    assert client.put("/profile", json={"current_goal": "Strength"}).status_code == 200
    assert client.post(
        "/profile/injuries", json={"body_area": "finger", "description": "Pain"}
    ).status_code == 400
    record = client.post(
        "/profile/injuries", json={"body_area": "knee", "description": "Pain"}
    ).json()
    assert client.put(
        f"/profile/injuries/{record['id']}",
        json={"body_area": "knee", "description": "Pain", "status": "unknown"},
    ).status_code == 422


def test_injury_followup_and_player_reported_clearance_use_http_chat_seam(client, monkeypatch):
    import json

    from agent import assistant_graph

    model = ScriptedChatModel(
        ["Your physician cleared leg curls."],
        default_turn="Your physician cleared leg curls.",
    )
    monkeypatch.setattr(assistant_graph, "llm", model)
    assert client.post(
        "/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"}
    ).status_code == 201
    assert client.put("/profile", json={"current_goal": "Strength"}).status_code == 200

    db = client.app.state.test_db
    db.catalog_conn.execute(
        "INSERT INTO exercises (id, name, body_part, target_muscle, equipment, instructions) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        ("leg-curl", "Leg Curls", "Upper Legs", "Hamstrings", "Machine", "Curl with control."),
    )
    db.catalog_conn.execute(
        "INSERT INTO exercises (id, name, body_part, target_muscle, equipment, instructions) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        ("leg-extension", "Leg Extensions", "Upper Legs", "Quadriceps", "Machine", "Extend with control."),
    )
    db.catalog_conn.commit()
    with db.open_ledger("alice") as ledger:
        ledger.save_training_program({
            "program_name": "Leg day",
            "weekly_frequency": 1,
            "split_type": "custom",
            "days": [{
                "day_name": "Legs",
                "day_order": 1,
                "exercises": [
                    {"exercise_id": "leg-curl", "exercise_name": "Leg Curls"},
                    {"exercise_id": "leg-extension", "exercise_name": "Leg Extensions"},
                ],
            }],
        })
    created = client.post(
        "/profile/injuries",
        json={"body_area": "knee", "description": "Knee pain during training"},
    )
    assert created.status_code == 201, created.text
    injury = created.json()

    def send(content):
        with client.stream("POST", "/chat/messages", json={"content": content}) as response:
            assert response.status_code == 200
            events = [
                json.loads(line[6:])
                for line in response.iter_lines()
                if line.startswith("data: ")
            ]
        return next(event for event in events if event.get("done"))

    first = send("How was my training this week?")
    assert first["response_content"] == (
        "Your physician cleared leg curls.\n\n"
        "Have you seen a physician about this injury?"
    )
    with db.open_ledger("alice") as ledger:
        marked = ledger.get_injury_record(injury["id"])
        assert marked["physician_followup_asked_at"]
        assert ledger.list_exercise_clearances(injury["id"]) == []

    claimed_by_model = send("Tell me something unrelated.")
    assert claimed_by_model["response_content"] == "Your physician cleared leg curls."
    with db.open_ledger("alice") as ledger:
        assert ledger.list_exercise_clearances(injury["id"]) == []

    repeated_for_advice = send("Can I train my knee?")
    assert "seen a physician" in repeated_for_advice["response_content"]
    seen = send("Yes.")
    assert seen["response_content"].endswith("What did your physician say about Leg Curls?")
    recorded = send("My physician said no leg curls.")
    assert "not cleared" in recorded["response_content"]
    assert recorded["response_content"].endswith("What did your physician say about Leg Extensions?")
    second_recorded = send("Leg Extensions are cleared.")
    assert second_recorded["response_content"].startswith("Recorded the physician's advice: Leg Extensions")
    assert "What did your physician say about" not in second_recorded["response_content"]

    persisted = client.get("/profile/injuries").json()[0]
    assert persisted["status"] == "physician_seen"
    assert len(persisted["clearances"]) == 2
    clearance = next(row for row in persisted["clearances"] if row["exercise_id"] == "leg-curl")
    assert clearance["exercise_id"] == "leg-curl"
    assert clearance["verdict"] == "not_cleared"
    assert clearance["original_wording"] == "My physician said no leg curls."

    edited = client.put(
        f"/profile/injuries/{injury['id']}/clearances/{clearance['id']}",
        json={
            "exercise_name": "Leg Curls",
            "original_wording": "My physician said no leg curls.",
            "verdict": "cleared_with_limits",
            "note": "Light weight only",
        },
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["verdict"] == "cleared_with_limits"
    assert edited.json()["original_wording"] == "My physician said no leg curls."
    deleted = client.delete(
        f"/profile/injuries/{injury['id']}/clearances/{clearance['id']}"
    )
    assert deleted.status_code == 204
    remaining = client.get("/profile/injuries").json()[0]["clearances"]
    assert len(remaining) == 1
    assert remaining[0]["exercise_id"] == "leg-extension"

    resolution_prompt = send("My physician fully cleared my knee injury.")
    assert "Do you confirm" in resolution_prompt["response_content"]
    assert client.get("/profile/injuries").json()[0]["status"] == "physician_seen"
    confirmed = send("yes")
    assert "marked the injury as resolved" in confirmed["response_content"]
    assert client.get("/profile/injuries").json()[0]["status"] == "resolved"


def test_ambiguous_and_unmatched_exercise_clearances_wait_for_selection_and_stay_raw(
    client, monkeypatch
):
    import json

    from agent import assistant_graph, player_tools

    model = ScriptedChatModel(default_turn="A model reply cannot write a clearance.")
    monkeypatch.setattr(assistant_graph, "llm", model)

    class FakeEmbeddings:
        def embed_query(self, _query):
            return [0.0] * 384

    from core import embeddings

    monkeypatch.setattr(embeddings, "get_embedding_model", lambda: FakeEmbeddings())
    assert client.post(
        "/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"}
    ).status_code == 201
    assert client.put("/profile", json={"current_goal": "Strength"}).status_code == 200
    db = client.app.state.test_db
    db.catalog_conn.executemany(
        "INSERT INTO exercises (id, name, body_part, target_muscle, equipment, instructions) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("leg-curl-a", "Leg Curls", "Upper Legs", "Hamstrings", "Machine", "Curl steadily."),
            ("leg-curl-b", "Leg Curls", "Upper Legs", "Hamstrings", "Machine", "Curl steadily."),
        ],
    )
    db.catalog_conn.commit()
    injury = client.post(
        "/profile/injuries",
        json={"body_area": "knee", "description": "Knee pain during training"},
    ).json()

    def send(content):
        with client.stream("POST", "/chat/messages", json={"content": content}) as response:
            assert response.status_code == 200
            events = [
                json.loads(line[6:])
                for line in response.iter_lines()
                if line.startswith("data: ")
            ]
        return next(event for event in events if event.get("done"))

    ambiguous = send("No leg curls.")
    assert "Which exercise" in ambiguous["response_content"]
    with db.open_ledger("alice") as ledger:
        assert ledger.list_exercise_clearances(injury["id"]) == []
        assert ledger.get_pending_exercise_clearance(injury["id"]) is not None

    selected = send("اختيار ٢")
    assert "سجلت توصية الطبيب" in selected["response_content"]
    unmatched_wording = "My physician said no fictional glute gliders."
    send(unmatched_wording)
    records = client.get("/profile/injuries").json()[0]["clearances"]
    assert len(records) == 2
    assert records[0]["exercise_id"] is None
    assert records[0]["original_wording"] == unmatched_wording
    assert records[1]["exercise_id"] in {"leg-curl-a", "leg-curl-b"}
    with db.open_ledger("alice") as ledger:
        tools, _ = player_tools.build_player_read_tools(ledger)
        profile_tool = next(tool for tool in tools if tool.name == "get_player_profile")
        tool_result = json.loads(profile_tool.invoke({"sections": ["Limitations"]}))
    raw_clearance = next(
        entry for entry in tool_result["injuries"][0]["clearances"]
        if entry["exercise_name"] == "fictional glute gliders"
    )
    assert raw_clearance["exercise_name"] == "fictional glute gliders"
    assert raw_clearance["original_wording"] == unmatched_wording
    assert raw_clearance["verdict"] == "not_cleared"
    assert not {"id", "injury_id", "exercise_id"} & set(raw_clearance)


def test_arabic_clearance_candidate_name_is_accepted_through_http_chat(client, monkeypatch):
    import json

    from agent import assistant_graph

    model = ScriptedChatModel(default_turn="A model reply cannot write a clearance.")
    monkeypatch.setattr(assistant_graph, "llm", model)
    assert client.post(
        "/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"}
    ).status_code == 201
    injury = client.post(
        "/profile/injuries",
        json={"body_area": "knee", "description": "ألم في الركبة"},
    ).json()
    with client.app.state.test_db.open_ledger("alice") as ledger:
        ledger.set_pending_exercise_clearance(
            injury["id"],
            original_wording="قال الطبيب إن تمرين ثني الساق مسموح.",
            verdict="cleared",
            note=None,
            candidates=[
                {"id": "arabic-curl", "name": "ثني الساق"},
                {"id": "arabic-extension", "name": "مد الساق"},
            ],
        )

    with client.stream(
        "POST", "/chat/messages", json={"content": "أقصد تمرين ثني الساق"}
    ) as response:
        assert response.status_code == 200
        events = [
            json.loads(line[6:])
            for line in response.iter_lines()
            if line.startswith("data: ")
        ]
    done = next(event for event in events if event.get("done"))
    assert "ثني الساق" in done["response_content"]
    assert "أنهي تمرين تقصد؟" not in done["response_content"]
    with client.app.state.test_db.open_ledger("alice") as ledger:
        clearance = ledger.list_exercise_clearances(injury["id"])[0]
    assert clearance["exercise_id"] == "arabic-curl"
    assert clearance["exercise_name"] == "ثني الساق"


def test_clearance_exercise_question_stops_after_two_asks_until_player_reopens(
    client, monkeypatch
):
    import json

    from agent import assistant_graph

    model = ScriptedChatModel(default_turn="MODEL RAN")
    monkeypatch.setattr(assistant_graph, "llm", model)
    assert client.post(
        "/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"}
    ).status_code == 201
    assert client.put("/profile", json={"current_goal": "Strength"}).status_code == 200
    db = client.app.state.test_db
    db.catalog_conn.executemany(
        "INSERT INTO exercises (id, name, body_part, target_muscle, equipment, instructions) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("leg-curl", "Leg Curls", "Upper Legs", "Hamstrings", "Machine", "Curl steadily."),
            ("leg-extension", "Leg Extensions", "Upper Legs", "Quadriceps", "Machine", "Extend steadily."),
        ],
    )
    db.catalog_conn.commit()
    with db.open_ledger("alice") as ledger:
        ledger.save_training_program({
            "program_name": "Leg day",
            "weekly_frequency": 1,
            "split_type": "custom",
            "days": [{
                "day_name": "Legs",
                "day_order": 1,
                "exercises": [
                    {"exercise_id": "leg-curl", "exercise_name": "Leg Curls"},
                    {"exercise_id": "leg-extension", "exercise_name": "Leg Extensions"},
                ],
            }],
        })
    injury = client.post(
        "/profile/injuries",
        json={"body_area": "knee", "description": "Knee pain during training"},
    ).json()

    def send(content):
        with client.stream("POST", "/chat/messages", json={"content": content}) as response:
            assert response.status_code == 200
            events = [
                json.loads(line[6:])
                for line in response.iter_lines()
                if line.startswith("data: ")
            ]
        return next(event for event in events if event.get("done"))["response_content"]

    first_question = send("I saw a physician about my knee.")
    assert first_question.endswith("What did your physician say about Leg Curls?")
    repeated_question = send("Thanks.")
    assert repeated_question == "What did your physician say about Leg Curls?"
    assert send("Thanks again.") == "MODEL RAN"
    assert send("I will decide later.") == "MODEL RAN"

    resumed = send("Leg Curls are cleared.")
    assert resumed.endswith("What did your physician say about Leg Extensions?")
    with db.open_ledger("alice") as ledger:
        updated = ledger.get_injury_record(injury["id"])
    assert updated["exercise_followup_asked_count"] == 1


def test_assistant_style_api_roundtrip_and_refusals(client):
    client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"})
    assert client.put("/profile", json={"current_goal": "Strength"}).status_code == 200

    saved = client.put(
        "/profile/persona",
        json={"coach_tone": "scientific", "custom_instructions": "  Explain your reasoning.  "},
    )
    assert saved.status_code == 200
    profile = client.get("/profile").json()
    assert profile["coach_tone"] == "scientific"
    assert profile["custom_instructions"] == "Explain your reasoning."

    for tone in ("direct", "encouraging", "scientific", "tough_love", "concise"):
        accepted = client.put("/profile/persona", json={"coach_tone": tone})
        assert accepted.status_code == 200
        assert client.get("/profile").json()["coach_tone"] == tone

    accepted_limit = client.put(
        "/profile/persona",
        json={"coach_tone": "direct", "custom_instructions": "x" * 500},
    )
    assert accepted_limit.status_code == 200
    assert len(client.get("/profile").json()["custom_instructions"]) == 500

    assert client.put("/profile/persona", json={"coach_tone": "invented"}).status_code == 422
    assert client.put(
        "/profile/persona",
        json={"coach_tone": "direct", "custom_instructions": "x" * 501},
    ).status_code == 422
    whitespace_only = client.put(
        "/profile/persona",
        json={"coach_tone": "direct", "custom_instructions": " " * 501},
    )
    assert whitespace_only.status_code == 200
    assert client.get("/profile").json()["custom_instructions"] == ""


def test_dashboard_empty_ledger(client):
    client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"})
    volume = client.get("/dashboard/volume").json()
    assert volume["Quads"] == 0.0
    assert client.get("/dashboard/exercises").json() == []
    history = client.get("/dashboard/exercises/sq/history").json()
    assert history == {
        "history": [],
        "caption": None,
        "records": [],
        "equipment": None,
    }
    assert client.get("/dashboard/personal-records").json() == []


def test_chat_history_and_turn(client, monkeypatch):
    from svc.routers import chat as chat_router

    client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"})

    def fake_turn(state, **kwargs):
        state["response_content"] = "Keep elbows tucked."
        state["program_updated"] = False
        state["messages"] = list(state["messages"]) + [AIMessage(content="Keep elbows tucked.")]
        yield "Keep elbows tucked."

    monkeypatch.setattr(chat_router, "stream_assistant_turn", fake_turn)
    with client.stream("POST", "/chat/messages", json={"content": "Cue my bench?", "trainee_id": "bob"}) as stream:
        assert stream.status_code in {200, 422}
        frames = [line for line in stream.iter_lines() if line.startswith("data:")]
    import json as _json

    events = [_json.loads(frame[len("data: "):]) for frame in frames]
    assert any(event.get("token") for event in events)
    done = next(event for event in events if event.get("done"))
    assert done["response_content"] == "Keep elbows tucked."
    history = client.get("/chat/history").json()
    roles = [m["role"] for m in history]
    assert "user" in roles
    assert client.delete("/chat/history").status_code == 204
    assert client.get("/chat/history").json() == []


def test_chat_api_uses_message_language_then_display_fallback_and_preserves_history(
    client, monkeypatch
):
    import json

    from agent import assistant_graph

    model = ScriptedChatModel(
        [
            "English response retained.",
            # Arabic-dominant turns are classified first (#191); this one is a coaching question.
            {"intent": "coaching_qa"},
            "Second response retained.",
            "Fallback response retained.",
        ]
    )
    monkeypatch.setattr(assistant_graph, "llm", model)
    registered = client.post(
        "/auth/register",
        json={"accept_privacy_policy": True, 
            "trainee_id": "alice",
            "password": "correct-horse-1",
            "display_language": "ar",
        },
    )
    assert registered.status_code == 201, registered.text

    def send(content):
        with client.stream("POST", "/chat/messages", json={"content": content}) as response:
            assert response.status_code == 200
            events = [
                json.loads(line[6:])
                for line in response.iter_lines()
                if line.startswith("data: ")
            ]
        return next(event for event in events if event.get("done"))

    name_confirmation = send("Call me أحمد")
    assert name_confirmation["response_content"] == "Nice to meet you, أحمد."
    assert model.calls == []

    english_done = send("How is أحمد doing?")
    assert english_done["response_content"] == "English response retained."
    assert "Reply language for this turn: English" in model.calls[0]["messages"][0].content
    assert "Display language fallback: Arabic" in model.calls[0]["messages"][0].content

    db = client.app.state.test_db
    account = db.get_active_account_by_username("alice")
    assert account is not None
    assert db.set_account_display_language(account["account_id"], "en")
    arabic_done = send("ممكن تشرحلي الراحة بين الـ RIR والـ sets؟")
    assert arabic_done["response_content"] == "Second response retained."
    assert "Reply language for this turn: Arabic" in model.calls[2]["messages"][0].content
    assert "Display language fallback: English" in model.calls[2]["messages"][0].content
    assert "everyday Egyptian Arabic replies" in model.calls[2]["messages"][0].content

    assert db.set_account_display_language(account["account_id"], "ar")
    fallback_done = send("👍")
    assert fallback_done["response_content"] == "Fallback response retained."
    assert "Reply language for this turn: Arabic" in model.calls[3]["messages"][0].content

    history = client.get("/chat/history").json()
    assert [(message["role"], message["content"]) for message in history] == [
        ("user", "Call me أحمد"),
        ("assistant", "Nice to meet you, أحمد."),
        ("user", "How is أحمد doing?"),
        ("assistant", "English response retained."),
        ("user", "ممكن تشرحلي الراحة بين الـ RIR والـ sets؟"),
        ("assistant", "Second response retained."),
        ("user", "👍"),
        ("assistant", "Fallback response retained."),
    ]


def test_arabic_chat_keeps_fixed_safety_response_outside_model(client, monkeypatch):
    import json

    from agent import assistant_graph
    from agent.prompts import (
        ARABIC_CLINICAL_SAFEGUARD_RESPONSE,
        ARABIC_DIAGNOSIS_SAFEGUARD_RESPONSE,
    )

    model = ScriptedChatModel()
    monkeypatch.setattr(assistant_graph, "llm", model)
    registered = client.post(
        "/auth/register",
        json={"accept_privacy_policy": True, 
            "trainee_id": "alice",
            "password": "correct-horse-1",
            "display_language": "en",
        },
    )
    assert registered.status_code == 201, registered.text

    with client.stream(
        "POST",
        "/chat/messages",
        json={"content": "إيه سبب ألم الرسغ عندي؟ هل ده التهاب أوتار؟"},
    ) as response:
        assert response.status_code == 200
        events = [
            json.loads(line[6:])
            for line in response.iter_lines()
            if line.startswith("data: ")
        ]
    done = next(event for event in events if event.get("done"))
    assert done["response_content"] in {
        ARABIC_CLINICAL_SAFEGUARD_RESPONSE,
        ARABIC_DIAGNOSIS_SAFEGUARD_RESPONSE,
    }
    assert model.calls == []


@pytest.mark.parametrize("validated_swap", [True, False])
def test_arabic_routine_slot_update_reply_uses_egyptian_copy_over_http(
    client, monkeypatch, validated_swap
):
    import json

    from contextlib import contextmanager
    from types import SimpleNamespace

    from agent.ProgramState import GeneratedProgramSchema, ProgramDaySchema, ProgramExerciseSchema
    from agent import assistant_graph
    from agent.program_weeks import ProgramPosition

    registered = client.post(
        "/auth/register",
        json={"accept_privacy_policy": True, 
            "trainee_id": "alice",
            "password": "correct-horse-1",
            "display_language": "ar",
        },
    )
    assert registered.status_code == 201, registered.text

    source = ProgramExerciseSchema(
        exercise_id="source",
        exercise_name="Barbell Bench Press",
        target_reps_min=6,
        target_reps_max=10,
    )
    supporting_exercises = [
        ProgramExerciseSchema(
            exercise_id=f"support-{index}",
            exercise_name=f"Support Exercise {index}",
            target_reps_min=6,
            target_reps_max=10,
        )
        for index in range(2)
    ]
    day = ProgramDaySchema(
        day_name="Full A", day_order=1, exercises=[source, *supporting_exercises]
    )
    program = GeneratedProgramSchema(
        program_name="Routine slot update test",
        split_type="Full Body",
        weekly_frequency=4,
        days=[day],
    )
    replacement = {
        "id": "target",
        "name": "Dumbbell Bench Press",
        "target_muscle": "chest",
        "body_part": "chest",
        "equipment": "dumbbell",
        "instructions": "Keep a controlled range of motion.",
    }

    class FakeStore:
        @contextmanager
        def catalog_locked(self):
            cursor = SimpleNamespace(
                execute=lambda *_args: None,
                fetchone=lambda: ("chest", "chest", "barbell"),
            )
            yield SimpleNamespace(cursor=lambda: cursor)

        def get_exercise_library_entry(self, exercise_id):
            return {
                "id": exercise_id,
                "name": "Barbell Bench Press",
                "equipment": "barbell",
            }

        def find_exercises_by_name(self, _name, **_kwargs):
            return [replacement]

        def get_account(self, _account_id):
            return {"display_language": "ar"}

        def get_active_assignment_for_player(self, _account_id):
            return None

    class FakeLedger:
        def get_active_program(self):
            return program

        def get_program_position(self, _program):
            return ProgramPosition(current_week=1, week_count=1, next_day_order=1)

        def get_player_profile(self):
            return {}

        def get_compact_telemetry(self):
            return ""

    fake_store = FakeStore()
    fake_ledger = FakeLedger()
    route_metadata = (
        {
            "arabic_data_validated": True,
            "source_exercise": source.exercise_name,
            "source_exercise_id": source.exercise_id,
            "source_day": day.day_name,
            "target_exercise": replacement["name"],
            "target_exercise_id": replacement["id"],
        }
        if validated_swap
        else {
            "mode": "direct_swap",
            "source_exercise": source.exercise_name,
            "target_exercise": replacement["name"],
        }
    )
    monkeypatch.setattr(
        assistant_graph,
        "_graph_context",
        lambda _config: (fake_ledger, fake_store),
    )
    monkeypatch.setattr(
        assistant_graph,
        "router_node",
        lambda _state, _config: {
            "intent": "exercise_substitution",
            "intent_metadata": route_metadata,
        },
    )
    if not validated_swap:
        monkeypatch.setattr(assistant_graph, "_authorized_action", lambda *_args: True)
    monkeypatch.setattr(
        assistant_graph,
        "_persist_validated_swap",
        lambda *_args: {
            "ok": True,
            "replacement": replacement,
            "day_names": [day.day_name],
        },
    )
    monkeypatch.setattr(
        assistant_graph,
        "substitute_program_exercise",
        lambda *_args: {"ok": True, "replacement": replacement, "day_names": [day.day_name]},
    )

    with client.stream(
        "POST",
        "/chat/messages",
        json={"content": "بدّل الـ bench press بـ dumbbell bench press"},
    ) as response:
        assert response.status_code == 200
        events = [
            json.loads(line[6:])
            for line in response.iter_lines()
            if line.startswith("data: ")
        ]

    done = next(event for event in events if event.get("done"))
    reply = done["response_content"]
    assert done["program_updated"] is True
    assert "تمام، بدّلت التمرين في يوم Full A." in reply
    assert "**اللي اتشال:** Barbell Bench Press" in reply
    assert "**اللي اتحط:** Dumbbell Bench Press" in reply
    assert "التوجيه:" in reply
    assert "اشتغل بنفس الفورم اللي كنت بتعمله." in reply
    assert "(`chest` | `dumbbell`)" not in reply
    assert "Keep a controlled range of motion." not in reply
    assert "Routine Slot Updated" not in reply
    assert client.get("/chat/history").json()[-1]["content"] == reply


def test_chat_error_frame_never_leaks(client, monkeypatch):
    from svc.routers import chat as chat_router

    client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"})

    def boom(state):
        raise RuntimeError("internal database secret")
        yield ""

    monkeypatch.setattr(chat_router, "stream_assistant_turn", boom)
    with client.stream("POST", "/chat/messages", json={"content": "Hi?"}) as stream:
        assert stream.status_code == 200
        raw = stream.read().decode()
    assert "event: error" in raw
    assert "secret" not in raw
    assert '"message_code": "chat.failed.v1"' in raw
    history = client.get("/chat/history").json()
    assert [message["role"] for message in history] == ["user"]


@pytest.mark.parametrize(
    "content,language",
    [("Hi?", "en"), ("التمرين النهارده إيه؟", "ar")],
)
def test_chat_error_frame_uses_the_reply_language(client, monkeypatch, content, language):
    # #871: the route's error event carries the fallback in the reply language.
    import json

    from svc.routers import chat as chat_router
    from utils.text_scrubber import pipeline_error_response

    client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"})

    def boom(state, **_kwargs):
        raise RuntimeError("internal database secret")
        yield ""

    monkeypatch.setattr(chat_router, "stream_assistant_turn", boom)
    with client.stream("POST", "/chat/messages", json={"content": content}) as stream:
        raw = stream.read().decode()
    lines = raw.splitlines()
    data = json.loads(lines[lines.index("event: error") + 1].removeprefix("data: "))
    expected = pipeline_error_response(language)
    assert data["detail"] == expected
    assert data["message_code"] == "chat.failed.v1"
    assert data["message_fallback"] == expected


def test_chat_stream_disconnect_still_persists_reply(client, monkeypatch):
    import threading
    import time

    from svc.routers import chat as chat_router

    client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"})

    release = threading.Event()

    def slow_turn(state, **kwargs):
        state["response_content"] = "Persisted despite disconnect"
        yield "first-token"
        release.wait(timeout=5)

    monkeypatch.setattr(chat_router, "stream_assistant_turn", slow_turn)

    with client.stream("POST", "/chat/messages", json={"content": "hello"}) as stream:
        for line in stream.iter_lines():
            if line.startswith("data:") and "first-token" in line:
                break

    # The consumer stopped early, so the response (and any request handle) is
    # closed; the worker must still persist its reply on its own handle.
    release.set()
    history = []
    for _ in range(100):
        history = client.get("/chat/history").json()
        if any(message["role"] == "assistant" for message in history):
            break
        time.sleep(0.05)

    assistant = [message for message in history if message["role"] == "assistant"]
    assert assistant and assistant[-1]["content"] == "Persisted despite disconnect"


def test_workouts_require_program(client):
    client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"})
    assert client.get("/dashboard/volume").status_code == 200


def test_lifespan_skip_mode_and_drain_flag(monkeypatch):
    import svc.app as app_module

    # Hermetic even without shell env: skip-mode is the behavior under test.
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    app_module._ready.update({"model": False, "catalog": False, "draining": False})
    app = create_app()
    with TestClient(app):
        assert app_module._ready["catalog"] is True
        assert app_module._ready["model"] is False
    assert app_module._ready["draining"] is True
    app_module._ready.update({"model": False, "catalog": False, "draining": False})


def test_legacy_onboarding_routes_are_absent_from_inventory_and_return_404(client):
    removed_paths = {
        "/onboarding/start",
        "/onboarding/step",
        "/onboarding/complete",
    }
    registered_paths = {
        getattr(route, "path", "")
        for route in client.app.routes
    }
    assert removed_paths.isdisjoint(registered_paths)

    assert client.post("/onboarding/start").status_code == 404
    assert client.post("/onboarding/step", json={"content": "hello"}).status_code == 404
    assert client.post("/onboarding/complete").status_code == 404


def test_removed_legacy_routes_return_not_found(client):
    client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"})
    assert client.put("/profile", json={"current_goal": "Strength"}).status_code == 200
    profile_before = client.get("/profile").json()

    assert client.post(
        "/auth/claim",
        json={"trainee_id": "alice", "claim_code": "unused", "password": "new-horse-22"},
    ).status_code == 404
    assert client.get("/programs/active.xlsx").status_code == 404
    assert client.delete("/profile").status_code == 405
    assert client.get("/profile").json() == profile_before
