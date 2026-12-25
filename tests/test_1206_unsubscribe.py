"""Product email unsubscribe tokens, public endpoints, RFC 8058, and sender guards (#1206)."""

import base64
import email.generator
import email.parser
import email.policy
import html
import io
import logging
import re
import sqlite3
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from database.database_manager import DatabaseManager
from service import email_sender
from service.product_email_unsubscribe import (
    ONE_CLICK_HEADER_VALUE,
    create_unsubscribe_token,
    verify_unsubscribe_token,
)
from svc.app import RedactResetTokenFilter, create_app
from svc.dependencies import get_db
from svc.rate_limit import limiter

TEST_JWT_SECRET = "test-secret-key-0123456789abcdef"


@pytest.fixture
def api(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    monkeypatch.setenv("MAYOS_ENV", "production")
    monkeypatch.setenv("RESET_LINK_BASE_URL", "https://api.mayos.online")
    monkeypatch.delenv("SENTRY_ENVIRONMENT", raising=False)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.delenv("MAYOS_CLIENT_IP_HEADER", raising=False)
    monkeypatch.delenv("LEGACY_PUBLIC_HOST", raising=False)
    monkeypatch.delenv("CANONICAL_PUBLIC_HOST", raising=False)
    monkeypatch.delenv("MIN_ANDROID_BUILD", raising=False)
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


class _FakeSMTP:
    def __init__(self, sent_messages: list, *_args, **_kwargs):
        self._sent_messages = sent_messages

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def starttls(self, **_kwargs):
        return None

    def login(self, *_args):
        return None

    def send_message(self, message):
        self._sent_messages.append(message)


def _capture_smtp(monkeypatch) -> list:
    sent: list = []
    monkeypatch.setenv("SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USE_TLS", "true")
    monkeypatch.setenv("SMTP_USER", "")
    monkeypatch.setenv("SMTP_FROM", "no-reply@mayos.online")
    monkeypatch.setattr(
        email_sender.smtplib,
        "SMTP",
        lambda *args, **kwargs: _FakeSMTP(sent, *args, **kwargs),
    )
    monkeypatch.setattr(
        email_sender.smtplib,
        "SMTP_SSL",
        lambda *args, **kwargs: pytest.fail("Unexpected smtplib.SMTP_SSL call"),
    )
    return sent


def _register_and_opt_in(
    client: TestClient,
    db: DatabaseManager,
    username: str,
    email: str,
    *,
    display_language: str = "en",
) -> tuple[str, dict[str, str]]:
    response = client.post(
        "/auth/register",
        json={
            "accept_privacy_policy": True,
            "trainee_id": username,
            "password": "correct-horse-1",
            "display_language": display_language,
        },
    )
    assert response.status_code == 201, response.text
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    account = db.get_active_account_by_username(username)
    assert account is not None
    account_id = account["account_id"]
    db.set_account_email(account_id, email)
    assert db.set_product_email_consent(account_id, True) is True
    return account_id, headers


def test_token_is_bound_to_account_id_without_email_or_username(api):
    client, db = api
    account_id, _ = _register_and_opt_in(client, db, "hidden_player", "hidden@example.test")
    token = create_unsubscribe_token(account_id)

    assert verify_unsubscribe_token(token) == account_id
    assert "hidden_player" not in token
    assert "hidden@example.test" not in token

    payload = token.split(".")[1]
    decoded = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)).decode("utf-8")
    assert decoded == account_id
    assert "hidden_player" not in decoded
    assert "hidden@example.test" not in decoded


def test_get_unsubscribe_works_logged_out_changes_nothing_and_supports_both_languages(api):
    client, db = api
    account_id, _ = _register_and_opt_in(client, db, "scanner_user", "scanner@example.test")
    token = create_unsubscribe_token(account_id)

    en_response = client.get(f"/email/unsubscribe?token={token}")
    assert en_response.status_code == 200
    assert en_response.headers["referrer-policy"] == "no-referrer"
    assert en_response.headers["cache-control"] == "no-store"
    assert en_response.headers["x-content-type-options"] == "nosniff"
    assert '<meta name="robots" content="noindex">' in en_response.text
    assert '<html lang="en" dir="ltr">' in en_response.text
    assert len(re.findall(r"<button\b", en_response.text)) == 1
    assert "Unsubscribe" in en_response.text
    assert "scanner_user" not in en_response.text
    assert "scanner@example.test" not in en_response.text
    # GET must never change consent (mail scanners prefetch links).
    assert db.get_product_email_consent(account_id)[0] is True

    ar_response = client.get(f"/email/unsubscribe?token={token}&display_language=ar")
    assert ar_response.status_code == 200
    assert '<html lang="ar" dir="rtl">' in ar_response.text
    assert len(re.findall(r"<button\b", ar_response.text)) == 1
    assert "وقّف رسائل المنتجات" in ar_response.text
    assert "رسائل المنتجات" in ar_response.text
    assert "scanner_user" not in ar_response.text
    assert "scanner@example.test" not in ar_response.text
    assert db.get_product_email_consent(account_id)[0] is True

    accept_ar = client.get(
        f"/email/unsubscribe?token={token}",
        headers={"Accept-Language": "ar-EG,ar;q=0.9,en;q=0.5"},
    )
    assert accept_ar.status_code == 200
    assert '<html lang="ar" dir="rtl">' in accept_ar.text
    assert db.get_product_email_consent(account_id)[0] is True


def test_post_button_unsubscribes_idempotently_and_updates_settings_endpoint(api, monkeypatch):
    client, db = api
    sent = _capture_smtp(monkeypatch)
    account_id, auth_headers = _register_and_opt_in(client, db, "post_player", "post@example.test")
    token = create_unsubscribe_token(account_id)

    assert client.get("/auth/me", headers=auth_headers).json()["product_emails_opted_in"] is True

    first = client.post("/email/unsubscribe", data={"token": token, "display_language": "en"})
    assert first.status_code == 200
    assert first.headers["referrer-policy"] == "no-referrer"
    assert first.headers["cache-control"] == "no-store"
    assert '<meta name="robots" content="noindex">' in first.text
    first_text = html.unescape(first.text)
    assert "You're unsubscribed" in first_text
    assert "post_player" not in first_text
    assert "post@example.test" not in first_text
    assert token not in first.text

    assert db.get_product_email_consent(account_id) == (False, None)
    assert client.get("/auth/me", headers=auth_headers).json()["product_emails_opted_in"] is False

    # After unsubscribing, send_product_email refuses to send.
    assert (
        email_sender.send_product_email(
            db, account_id, "post@example.test", "News", "Hello"
        )
        is False
    )
    assert sent == []

    # Posting a second time is safe and shows the same result.
    second = client.post("/email/unsubscribe", data={"token": token, "display_language": "en"})
    assert second.status_code == 200
    assert "You're unsubscribed" in html.unescape(second.text)
    assert db.get_product_email_consent(account_id) == (False, None)


def test_rfc8058_one_click_post_works_without_cookies_or_csrf(api):
    client, db = api
    account_id, auth_headers = _register_and_opt_in(
        client, db, "oneclick_player", "oneclick@example.test", display_language="ar"
    )
    token = create_unsubscribe_token(account_id)

    response = client.post(
        f"/email/unsubscribe?token={token}&display_language=ar",
        content=ONE_CLICK_HEADER_VALUE.encode("ascii"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 200
    assert '<html lang="ar" dir="rtl">' in response.text
    assert "خلاص، وقّفنا رسائل المنتجات" in response.text
    assert db.get_product_email_consent(account_id) == (False, None)
    assert client.get("/auth/me", headers=auth_headers).json()["product_emails_opted_in"] is False

    # Repeating one-click POST is safe and idempotent.
    repeat = client.post(
        f"/email/unsubscribe?token={token}&display_language=ar",
        content=ONE_CLICK_HEADER_VALUE.encode("ascii"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert repeat.status_code == 200
    assert "خلاص، وقّفنا رسائل المنتجات" in repeat.text
    assert db.get_product_email_consent(account_id) == (False, None)


def test_tampered_foreign_cutoff_missing_and_swapped_tokens_return_400_and_change_nothing(api, monkeypatch):
    client, db = api
    alice_id, _ = _register_and_opt_in(client, db, "alice_u", "alice@example.test")
    bob_id, _ = _register_and_opt_in(client, db, "bob_u", "bob@example.test")
    alice_token = create_unsubscribe_token(alice_id)
    version, _payload, alice_sig = alice_token.split(".")

    # 1. Tampered signature (GET and POST both return 400 with no button and honest copy).
    tampered_sig = alice_token[:-1] + ("A" if alice_token[-1] != "A" else "B")
    get_tampered = client.get(f"/email/unsubscribe?token={tampered_sig}")
    assert get_tampered.status_code == 400
    assert "<button" not in get_tampered.text
    get_tampered_text = html.unescape(get_tampered.text)
    assert "This unsubscribe link does not work" in get_tampered_text
    assert "Settings" in get_tampered_text
    assert "You're unsubscribed" not in get_tampered_text
    assert get_tampered.headers["referrer-policy"] == "no-referrer"
    assert '<meta name="robots" content="noindex">' in get_tampered.text

    post_tampered = client.post("/email/unsubscribe", data={"token": tampered_sig})
    assert post_tampered.status_code == 400
    assert "<button" not in post_tampered.text
    post_tampered_text = html.unescape(post_tampered.text)
    assert "This unsubscribe link does not work" in post_tampered_text
    assert "Settings" in post_tampered_text
    assert "You're unsubscribed" not in post_tampered_text
    assert db.get_product_email_consent(alice_id)[0] is True
    assert db.get_product_email_consent(bob_id)[0] is True

    # 2. Cut-off link and missing token (also check Egyptian Arabic 400 page).
    cutoff = alice_token[: len(alice_token) // 2]
    get_cutoff_ar = client.get(f"/email/unsubscribe?token={cutoff}&display_language=ar")
    assert get_cutoff_ar.status_code == 400
    assert '<html lang="ar" dir="rtl">' in get_cutoff_ar.text
    assert "<button" not in get_cutoff_ar.text
    assert "الرابط ده مش شغّال" in get_cutoff_ar.text
    assert "رسائل المنتجات" in get_cutoff_ar.text
    assert "الإعدادات" in get_cutoff_ar.text
    assert "خلاص، وقّفنا رسائل المنتجات" not in get_cutoff_ar.text

    post_missing_ar = client.post("/email/unsubscribe", data={"display_language": "ar"})
    assert post_missing_ar.status_code == 400
    assert "الرابط ده مش شغّال" in post_missing_ar.text
    assert "<button" not in post_missing_ar.text
    assert client.get("/email/unsubscribe").status_code == 400

    # 3. Another account's id substituted with Alice's signature.
    bob_payload = base64.urlsafe_b64encode(bob_id.encode("utf-8")).rstrip(b"=").decode("ascii")
    swapped_token = f"{version}.{bob_payload}.{alice_sig}"
    resp_swapped = client.post(
        f"/email/unsubscribe?token={swapped_token}",
        content=ONE_CLICK_HEADER_VALUE.encode("ascii"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert resp_swapped.status_code == 400
    assert db.get_product_email_consent(alice_id)[0] is True
    assert db.get_product_email_consent(bob_id)[0] is True

    # 4. Foreign token signed with a different secret.
    monkeypatch.setenv("JWT_SECRET", "some-other-foreign-secret-value")
    foreign_token = create_unsubscribe_token(alice_id)
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    resp_foreign = client.post("/email/unsubscribe", data={"token": foreign_token})
    assert resp_foreign.status_code == 400
    assert db.get_product_email_consent(alice_id)[0] is True

    # 5. Valid Alice token only switches Alice off, never Bob.
    resp_alice = client.post("/email/unsubscribe", data={"token": alice_token})
    assert resp_alice.status_code == 200
    assert db.get_product_email_consent(alice_id)[0] is False
    assert db.get_product_email_consent(bob_id)[0] is True


def test_valid_token_for_deleted_account_still_shows_normal_pages(api):
    client, db = api
    account_id, auth_headers = _register_and_opt_in(client, db, "deleted_u", "deleted@example.test")
    token = create_unsubscribe_token(account_id)

    delete_resp = client.request(
        "DELETE",
        "/auth/account",
        headers=auth_headers,
        json={"password": "correct-horse-1"},
    )
    assert delete_resp.status_code == 200, delete_resp.text

    # Page status depends only on the token's signature, never on whether the account exists.
    get_resp = client.get(f"/email/unsubscribe?token={token}")
    assert get_resp.status_code == 200
    assert len(re.findall(r"<button\b", get_resp.text)) == 1

    post_resp = client.post("/email/unsubscribe", data={"token": token, "display_language": "en"})
    assert post_resp.status_code == 200
    assert "You're unsubscribed" in html.unescape(post_resp.text)


def _serialize_like_smtplib(message) -> bytes:
    buf = io.BytesIO()
    generator = email.generator.BytesGenerator(
        buf,
        mangle_from_=False,
        policy=message.policy.clone(linesep="\r\n"),
    )
    generator.flatten(message)
    return buf.getvalue()


def test_send_product_email_includes_headers_and_localized_unsubscribe_footer(api, monkeypatch):
    client, db = api
    sent = _capture_smtp(monkeypatch)
    en_id, _ = _register_and_opt_in(client, db, "en_reader", "en@example.test", display_language="en")
    ar_id, _ = _register_and_opt_in(client, db, "ar_reader", "ar@example.test", display_language="ar")

    assert email_sender.send_product_email(db, en_id, "en@example.test", "Update", "New feature!") is True
    assert email_sender.send_product_email(db, ar_id, "ar@example.test", "تحديث", "ميزة جديدة!") is True
    assert len(sent) == 2

    en_msg, ar_msg = sent
    for msg, expected_lang, expected_footer_phrase in (
        (en_msg, "en", "Unsubscribe:"),
        (ar_msg, "ar", "عشان توقّف رسائل المنتجات:"),
    ):
        assert msg["List-Unsubscribe-Post"] == ONE_CLICK_HEADER_VALUE
        header_val = msg["List-Unsubscribe"]
        assert header_val.startswith("<https://api.mayos.online/email/unsubscribe?token=") and header_val.endswith(">")
        if expected_lang == "ar":
            assert "display_language=ar" in header_val
        url = header_val[1:-1]

        # Wire serialization (both BytesGenerator like smtplib.send_message and as_bytes())
        # must keep both List-Unsubscribe headers on one plain unfolded line with no RFC 2047 encoding.
        expected_unsub_line = f"List-Unsubscribe: <{url}>".encode("ascii")
        expected_post_line = f"List-Unsubscribe-Post: {ONE_CLICK_HEADER_VALUE}".encode("ascii")
        for raw_bytes in (_serialize_like_smtplib(msg), msg.as_bytes()):
            header_block = raw_bytes.split(b"\r\n\r\n", 1)[0] if b"\r\n\r\n" in raw_bytes else raw_bytes.split(b"\n\n", 1)[0]
            header_lines = header_block.splitlines()
            assert expected_unsub_line in header_lines
            assert expected_post_line in header_lines
            for line in header_lines:
                if line.lower().startswith((b"list-unsubscribe:", b"list-unsubscribe-post:")):
                    assert b"=?utf-8?" not in line.lower()

            parsed_back = email.parser.BytesParser(policy=email.policy.default).parsebytes(raw_bytes)
            decoded_body = parsed_back.get_content()
            assert url in decoded_body
            assert expected_footer_phrase in decoded_body
            if expected_lang == "ar":
                assert "رسائل المنتجات" in decoded_body

    # Clicking (POSTing) the exact List-Unsubscribe URL unsubscribes that account.
    en_url = en_msg["List-Unsubscribe"][1:-1]
    parsed = urlsplit(en_url)
    query = parse_qs(parsed.query)
    assert verify_unsubscribe_token(query["token"][0]) == en_id
    resp = client.post(
        f"{parsed.path}?{parsed.query}",
        content=ONE_CLICK_HEADER_VALUE.encode("ascii"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert resp.status_code == 200
    assert db.get_product_email_consent(en_id)[0] is False


def test_send_product_email_base_url_and_consent_guards(api, monkeypatch):
    client, db = api
    sent = _capture_smtp(monkeypatch)
    opted_id, _ = _register_and_opt_in(client, db, "guarded_u", "guarded@example.test")
    unopted_resp = client.post(
        "/auth/register",
        json={"accept_privacy_policy": True, "trainee_id": "no_consent_u", "password": "correct-horse-1"},
    )
    assert unopted_resp.status_code == 201
    unopted_id = db.get_active_account_by_username("no_consent_u")["account_id"]

    # Missing consent refused.
    assert email_sender.send_product_email(db, unopted_id, "no@example.test", "Hi", "Body") is False
    assert sent == []

    # Production requires public https base URL (no unset, no localhost, no http).
    monkeypatch.setenv("MAYOS_ENV", "production")
    monkeypatch.delenv("RESET_LINK_BASE_URL", raising=False)
    assert email_sender.send_product_email(db, opted_id, "guarded@example.test", "Hi", "Body") is False

    for bad_url in ("http://localhost:8000", "https://localhost:8000", "http://127.0.0.1:8000", "http://api.mayos.online"):
        monkeypatch.setenv("RESET_LINK_BASE_URL", bad_url)
        assert email_sender.send_product_email(db, opted_id, "guarded@example.test", "Hi", "Body") is False
    assert sent == []

    # Development allows localhost, still rejects non-localhost http.
    monkeypatch.setenv("MAYOS_ENV", "development")
    monkeypatch.setenv("RESET_LINK_BASE_URL", "http://api.mayos.online")
    assert email_sender.send_product_email(db, opted_id, "guarded@example.test", "Hi", "Body") is False

    monkeypatch.setenv("RESET_LINK_BASE_URL", "http://localhost:8000")
    assert email_sender.send_product_email(db, opted_id, "guarded@example.test", "Hi", "Body") is True
    assert len(sent) == 1

    # Direct _deliver with PURPOSE_PRODUCT_EMAIL without valid unsubscribe link/headers is refused.
    assert (
        email_sender._deliver(
            "guarded@example.test",
            "Hi",
            "Body without link",
            delivery=email_sender.DeliveryContext(email_sender.PURPOSE_PRODUCT_EMAIL, opted_id, "guarded@example.test"),
        )
        is False
    )
    assert len(sent) == 1


def test_account_emails_have_no_unsubscribe_header_or_line(api, monkeypatch):
    client, db = api
    sent = _capture_smtp(monkeypatch)
    account_id, _ = _register_and_opt_in(client, db, "acct_u", "acct@example.test")

    assert email_sender.send_password_reset_email(
        "acct@example.test",
        "https://api.mayos.online/reset-password?token=reset123",
        "en",
        account_id=account_id,
    ) is True
    assert email_sender.send_recovery_email_verification_code(
        "acct@example.test", "123456", "en", account_id=account_id
    ) is True
    assert email_sender.send_announcement_email(
        "acct@example.test", "Service notice", "Scheduled maintenance.", account_id=account_id
    ) is True

    assert len(sent) == 3
    for msg in sent:
        assert msg["List-Unsubscribe"] is None
        assert msg["List-Unsubscribe-Post"] is None
        assert "/email/unsubscribe" not in msg.get_content()


def test_unsubscribe_token_redacted_from_access_and_console_logs(api, monkeypatch, caplog):
    client, db = api
    account_id, _ = _register_and_opt_in(client, db, "log_u", "log@example.test")
    token = create_unsubscribe_token(account_id)

    # 1. Access log filter redacts token on GET and POST /email/unsubscribe.
    redactor = RedactResetTokenFilter()
    for method, path in (
        ("GET", f"/email/unsubscribe?token={token}"),
        ("POST", f"/email/unsubscribe?token={token}&display_language=ar"),
    ):
        record = logging.LogRecord(
            "uvicorn.access",
            logging.INFO,
            __file__,
            1,
            '%s - "%s %s HTTP/%s" %d',
            ("127.0.0.1:1", method, path, "1.1", 200),
            None,
        )
        assert redactor.filter(record) is True
        rendered = record.getMessage()
        assert token not in rendered
        assert "token=[REDACTED]" in rendered

    # 2. Console email backend redacts token in product email logs.
    monkeypatch.delenv("SMTP_HOST", raising=False)
    with caplog.at_level(logging.INFO, logger="service.email_sender"):
        assert email_sender.send_product_email(db, account_id, "log@example.test", "Hi", "Body") is True
    assert token not in caplog.text
    assert "token=[redacted]" in caplog.text


def test_unsubscribe_route_exempt_from_android_build_policy(api, monkeypatch):
    client, db = api
    monkeypatch.setenv("MIN_ANDROID_BUILD", "99")
    account_id, _ = _register_and_opt_in(client, db, "exempt_u", "exempt@example.test")
    token = create_unsubscribe_token(account_id)

    response = client.get(
        f"/email/unsubscribe?token={token}",
        headers={"X-MAYOS-Build": "1"},
    )
    assert response.status_code == 200
