"""#880: sign-up requires the Privacy Policy, and the accepted version is stored."""

import pytest
from fastapi.testclient import TestClient

from database.database_manager import DatabaseManager
from service import google_sign_in as google_service
from service.privacy_policy import POLICY_VERSION
from svc.dependencies import get_db
from svc.app import create_app
from svc.rate_limit import limiter


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("JWT_SECRET", "test-secret-key-0123456789abcdef")
    limiter._storage.reset()
    db = DatabaseManager(
        catalog_path=tmp_path / "catalog.db",
        ledgers_dir=tmp_path / "users",
        backups_dir=tmp_path / "backups",
    )
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as client:
        yield client, db
    db.catalog_conn.close()


def _policy_columns(db, username):
    account = db.get_active_account_by_username(username)
    assert account is not None
    return db.catalog_conn.execute(
        "SELECT privacy_policy_version, privacy_policy_accepted_at FROM accounts WHERE account_id = ?",
        (account["account_id"],),
    ).fetchone()


@pytest.mark.parametrize("body_extra", [{}, {"accept_privacy_policy": False}])
def test_register_without_acceptance_is_refused_and_creates_nothing(api, body_extra):
    client, db = api
    response = client.post(
        "/auth/register", json={"trainee_id": "no-consent", "password": "correct-horse-1", **body_extra}
    )
    assert response.status_code == 400
    assert response.json()["message_code"] == "auth.privacy_policy_required.v1"
    assert "update the app" in response.json()["detail"]
    assert db.get_active_account_by_username("no-consent") is None


def test_register_with_acceptance_stores_the_policy_version(api):
    client, db = api
    response = client.post(
        "/auth/register",
        json={"trainee_id": "with-consent", "password": "correct-horse-1", "accept_privacy_policy": True},
    )
    assert response.status_code == 201, response.text
    version, accepted_at = _policy_columns(db, "with-consent")
    assert version == POLICY_VERSION == "1.17"
    assert accepted_at


def test_login_does_not_need_the_acceptance_field(api):
    client, _db = api
    client.post(
        "/auth/register",
        json={"trainee_id": "returning", "password": "correct-horse-1", "accept_privacy_policy": True},
    )
    response = client.post("/auth/login", json={"trainee_id": "returning", "password": "correct-horse-1"})
    assert response.status_code == 200


def test_google_complete_without_acceptance_is_refused_before_the_ticket(api):
    client, _db = api
    response = client.post(
        "/auth/google/complete", json={"signup_ticket": "not-a-ticket", "username": "google-player"}
    )
    # 503 when Google sign-in is off in this deployment; otherwise the policy check comes first.
    if response.status_code != 503:
        assert response.status_code == 400
        assert response.json()["message_code"] == "auth.privacy_policy_required.v1"


def test_google_signup_records_the_policy_version(api):
    _client, db = api
    result = google_service.complete_signup(
        db,
        google_service.GoogleSignupCompletion(
            subject="google-sub-880",
            username="google-consent",
            privacy_policy_version=POLICY_VERSION,
        ),
    )
    assert result["account_id"]
    version, accepted_at = _policy_columns(db, "google-consent")
    assert version == POLICY_VERSION
    assert accepted_at


def test_existing_accounts_keep_no_recorded_acceptance(api):
    _client, db = api
    account_id = db.create_account("legacy-player")
    row = db.catalog_conn.execute(
        "SELECT privacy_policy_version, privacy_policy_accepted_at FROM accounts WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    assert tuple(row) == (None, None)
