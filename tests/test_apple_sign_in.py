"""Sign in with Apple (#919): token verification, signup, sign-in and deletion."""

import time
from pathlib import Path

import jwt as pyjwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from database.database_manager import DatabaseManager
from service import apple_sign_in as apple_service
from service.google_sign_in import GoogleIdentity
from svc.app import create_app
from svc.dependencies import get_db
from svc.routers.auth import get_apple_verifier

TEST_JWT_SECRET = "test-secret-key-0123456789abcdef"
BUNDLE = "com.mayos.mayosMobile"
NONCE = "raw-nonce-0123456789"


@pytest.fixture
def key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _token(key, **overrides):
    now = int(time.time())
    claims = {"iss": apple_service.ISSUER, "aud": BUNDLE, "sub": "001234.apple-subject", "iat": now,
              "exp": now + 600, "nonce": apple_service.nonce_digest(NONCE), "email": "relay@privaterelay.appleid.com",
              "email_verified": "true", **overrides}
    return pyjwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm="RS256")


def test_a_valid_apple_token_yields_the_identity(key, monkeypatch):
    monkeypatch.setenv("APPLE_BUNDLE_ID", BUNDLE)
    identity = apple_service.verify(_token(key), NONCE, " Sara ", signing_key=key.public_key())
    assert identity.sub == "001234.apple-subject"
    assert identity.given_name == "Sara"
    assert identity.email == "relay@privaterelay.appleid.com" and identity.email_verified is True


@pytest.mark.parametrize("overrides", [
    {"aud": "com.someone.else"},
    {"iss": "https://accounts.google.com"},
    {"exp": int(time.time()) - 3600},
    {"nonce": apple_service.nonce_digest("another-nonce-value")},
    {"nonce": None},
])
def test_wrong_audience_issuer_expiry_or_nonce_is_refused(key, monkeypatch, overrides):
    monkeypatch.setenv("APPLE_BUNDLE_ID", BUNDLE)
    with pytest.raises(apple_service.AppleIdentityError):
        apple_service.verify(_token(key, **overrides), NONCE, signing_key=key.public_key())


def test_a_token_signed_by_another_key_is_refused(key, monkeypatch):
    monkeypatch.setenv("APPLE_BUNDLE_ID", BUNDLE)
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(apple_service.AppleIdentityError):
        apple_service.verify(_token(other), NONCE, signing_key=key.public_key())


class _FakeApple:
    def __init__(self):
        self.subject = "apple-sub-1"
        self.iat = int(time.time())

    def __call__(self, id_token, nonce, given_name=None):
        if id_token == "bad" or not nonce:
            raise apple_service.AppleIdentityError("rejected")
        return GoogleIdentity(sub=self.subject, iat=self.iat, given_name=given_name, email=None)


@pytest.fixture
def api(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    monkeypatch.setenv("APPLE_BUNDLE_ID", BUNDLE)
    monkeypatch.setenv("GOOGLE_WEB_CLIENT_ID", "web-client.apps.googleusercontent.com")
    from svc.rate_limit import limiter

    limiter._storage.reset()
    db = DatabaseManager(catalog_path=tmp_path / "catalog.db", ledgers_dir=tmp_path / "users",
                         backups_dir=tmp_path / "backups", default_ledger_id="bootstrap")
    fake = _FakeApple()
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_apple_verifier] = lambda: fake
    with TestClient(app) as client:
        yield client, db, fake
    limiter._storage.reset()
    if db.ledger_conn is not None:
        db.ledger_conn.close()
    db.catalog_conn.close()


def _sign_in(client, **body):
    return client.post("/auth/apple", json={"id_token": "token", "nonce": NONCE, **body})


def test_first_apple_sign_in_picks_a_username_then_signs_straight_in(api):
    client, db, _ = api
    first = _sign_in(client, given_name="Sara")
    assert first.status_code == 200, first.text
    ticket = first.json()["signup_ticket"]
    assert first.json()["suggested_username"].startswith("sara")
    done = client.post("/auth/apple/complete",
                       json={"signup_ticket": ticket, "username": "sara_lifts", "id_token": "token", "nonce": NONCE,
                             "accept_privacy_policy": True})
    assert done.status_code == 200, done.text
    account = db.get_active_account_by_username("sara_lifts")
    assert db.get_linked_sign_in_account_id("apple", "apple-sub-1") == account["account_id"]
    again = _sign_in(client)
    assert again.status_code == 200 and "access_token" in again.json()


def test_apple_and_google_tickets_never_cross(api):
    client, db, _ = api
    ticket = _sign_in(client).json()["signup_ticket"]
    assert client.post("/auth/google/complete",
                       json={"signup_ticket": ticket, "username": "crossed",
                             "accept_privacy_policy": True}).status_code == 401
    assert db.get_active_account_by_username("crossed") is None


def test_a_rejected_token_and_an_unconfigured_server_are_refused(api, monkeypatch):
    client, _, _ = api
    assert client.post("/auth/apple", json={"id_token": "bad", "nonce": NONCE}).status_code == 401
    assert client.post("/auth/apple", json={"id_token": "token", "nonce": "short"}).status_code == 422
    monkeypatch.delenv("APPLE_BUNDLE_ID")
    assert _sign_in(client).status_code == 503


def test_an_apple_account_deletes_with_a_fresh_apple_proof_and_revokes(api, monkeypatch):
    client, db, fake = api
    ticket = _sign_in(client).json()["signup_ticket"]
    token = client.post("/auth/apple/complete", json={"signup_ticket": ticket, "username": "leaver", "accept_privacy_policy": True}).json()
    revoked = []
    monkeypatch.setattr(apple_service, "revoke", lambda code, client=None: revoked.append(code) or True)
    headers = {"Authorization": f"Bearer {token['access_token']}"}
    fake.iat = int(time.time()) - 3600  # a stale proof is refused like a wrong password
    stale = client.request("DELETE", "/auth/account", headers=headers,
                           json={"apple_id_token": "token", "apple_nonce": NONCE})
    assert stale.status_code == 400
    fake.iat = int(time.time())
    deleted = client.request("DELETE", "/auth/account", headers=headers,
                             json={"apple_id_token": "token", "apple_nonce": NONCE,
                                   "apple_authorization_code": "code-1"})
    assert deleted.status_code == 200, deleted.text
    assert db.get_active_account_by_username("leaver") is None
    assert revoked == ["code-1"]


def test_deletion_takes_exactly_one_proof(api):
    client, _, _ = api
    ticket = _sign_in(client).json()["signup_ticket"]
    token = client.post("/auth/apple/complete", json={"signup_ticket": ticket, "username": "twoproofs", "accept_privacy_policy": True}).json()
    headers = {"Authorization": f"Bearer {token['access_token']}"}
    both = client.request("DELETE", "/auth/account", headers=headers,
                          json={"password": "x", "apple_id_token": "token", "apple_nonce": NONCE})
    assert both.status_code == 422


def test_apple_signup_needs_the_privacy_policy_accepted(api):
    client, db, _ = api
    ticket = _sign_in(client).json()["signup_ticket"]
    refused = client.post("/auth/apple/complete", json={"signup_ticket": ticket, "username": "no_policy"})
    assert refused.status_code == 400, refused.text
    assert db.get_active_account_by_username("no_policy") is None
