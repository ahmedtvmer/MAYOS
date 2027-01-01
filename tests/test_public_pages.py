"""Public pages: privacy policy and the external deletion request (#43, ADR 046).

Exercises the unauthenticated HTML surface against a real temporary catalog:
the policy is served without auth, is cacheable, discloses what the code does,
and degrades to a placeholder contact when ``PRIVACY_CONTACT_EMAIL`` is unset;
the web deletion form runs the same password-confirmed deletion as the in-app
path, answers identically for unknown usernames and wrong passwords, and is
rate-limited with the password budget.
"""

import html
import re
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from database.database_manager import DatabaseManager
from service import account_deletion as deletion_service
from service.privacy_policy import (
    POLICY_EFFECTIVE_DATE,
    POLICY_PATH,
    POLICY_VERSION,
    clear_policy_cache,
    contact_html,
    render_markdown,
)
from svc.app import create_app
from svc.dependencies import get_db
from svc.rate_limit import PASSWORD_LIMIT, _key, limiter
from svc.routers.public_pages import GENERIC_FAILURE_MESSAGE, SUCCESS_MESSAGE, UNCONFIRMED_MESSAGE

TEST_JWT_SECRET = "test-secret-key-0123456789abcdef"


@pytest.fixture
def api(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    monkeypatch.delenv("MAYOS_CLIENT_IP_HEADER", raising=False)
    monkeypatch.delenv("PRIVACY_CONTACT_EMAIL", raising=False)
    monkeypatch.delenv("LEGACY_PUBLIC_HOST", raising=False)
    monkeypatch.delenv("CANONICAL_PUBLIC_HOST", raising=False)
    limiter._storage.reset()
    clear_policy_cache()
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


def _register(client: TestClient, username: str = "alice", password: str = "correct-horse-1") -> dict:
    response = client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": username, "password": password})
    assert response.status_code == 201, response.text
    return response.json()


def _delete_form(
    client: TestClient,
    username: str,
    password: str,
    confirm: bool = True,
    display_language: str = "en",
):
    data = {
        "username": username,
        "password": password,
        "display_language": display_language,
    }
    if confirm:
        data["confirm"] = "yes"
    return client.post("/account/delete-request", data=data)


@pytest.mark.parametrize(
    "path",
    [
        "/privacy",
        "/account/delete-request",
        "/reset-password?token=abc&display_language=ar",
        "/register",
    ],
)
@pytest.mark.parametrize("method", ["GET", "HEAD"])
def test_legacy_public_html_get_and_head_redirect_to_canonical_host(api, monkeypatch, path, method):
    client, _db = api
    monkeypatch.setenv("LEGACY_PUBLIC_HOST", "mayos-api.fly.dev")
    monkeypatch.setenv("CANONICAL_PUBLIC_HOST", "api.mayos.online")
    response = client.request(
        method, path, headers={"host": "mayos-api.fly.dev"}, follow_redirects=False
    )
    path_only, _, query = path.partition("?")
    expected = f"https://api.mayos.online{path_only}" + (f"?{query}" if query else "")
    assert response.status_code == 308
    assert response.headers["location"] == expected
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"


@pytest.mark.parametrize(
    ("path", "expected_status"),
    [
        ("/auth/me", 401),
        ("/.well-known/assetlinks.json", 200),
        ("/healthz", 200),
        ("/readyz", 503),
    ],
)
def test_legacy_non_html_routes_are_not_redirected(api, monkeypatch, path, expected_status):
    client, _db = api
    monkeypatch.setenv("LEGACY_PUBLIC_HOST", "mayos-api.fly.dev")
    monkeypatch.setenv("CANONICAL_PUBLIC_HOST", "api.mayos.online")
    monkeypatch.setenv(
        "ANDROID_APP_SHA256_CERT_FINGERPRINTS",
        "AA:BB:CC:DD:EE:FF:00:11:22:33:44:55:66:77:88:99:"
        "AA:BB:CC:DD:EE:FF:00:11:22:33:44:55:66:77:88:99",
    )
    response = client.get(path, headers={"host": "mayos-api.fly.dev"}, follow_redirects=False)
    assert response.status_code == expected_status
    if path == "/.well-known/assetlinks.json":
        assert response.json()[0]["target"]["package_name"] == "com.mayos.mayos_mobile"


def test_legacy_page_post_is_not_redirected(api, monkeypatch):
    client, _db = api
    monkeypatch.setenv("LEGACY_PUBLIC_HOST", "mayos-api.fly.dev")
    monkeypatch.setenv("CANONICAL_PUBLIC_HOST", "api.mayos.online")
    response = client.post(
        "/account/delete-request",
        headers={"host": "mayos-api.fly.dev"},
        data={},
        follow_redirects=False,
    )
    assert response.status_code == 200


def test_canonical_public_page_is_not_redirected(api, monkeypatch):
    client, _db = api
    monkeypatch.setenv("LEGACY_PUBLIC_HOST", "mayos-api.fly.dev")
    monkeypatch.setenv("CANONICAL_PUBLIC_HOST", "api.mayos.online")
    response = client.get("/privacy", headers={"host": "api.mayos.online"}, follow_redirects=False)
    assert response.status_code == 200


def test_legacy_public_html_redirect_is_disabled_without_mapping(api, monkeypatch):
    client, _db = api
    monkeypatch.delenv("LEGACY_PUBLIC_HOST", raising=False)
    monkeypatch.delenv("CANONICAL_PUBLIC_HOST", raising=False)
    response = client.get("/privacy", headers={"host": "mayos-api.fly.dev"}, follow_redirects=False)
    assert response.status_code == 200


def test_app_version_policy_is_public_and_uses_configured_values(api, monkeypatch):
    client, _db = api
    monkeypatch.delenv("MIN_ANDROID_BUILD", raising=False)
    monkeypatch.delenv("ANDROID_RELEASED_BUILDS", raising=False)
    monkeypatch.delenv("ANDROID_STORE_URL", raising=False)
    defaults = client.get("/app/version-policy")
    assert defaults.status_code == 200
    assert defaults.json() == {
        "min_build": 0,
        "latest_build": 0,
        "store_url": "https://play.google.com/store/apps/details?id=com.mayos.mayos_mobile",
        "festive_look": True,
    }
    monkeypatch.setenv("MIN_ANDROID_BUILD", "321")
    monkeypatch.setenv("ANDROID_STORE_URL", "https://play.example.test/mayos")

    response = client.get("/app/version-policy")

    assert response.status_code == 200
    assert response.json() == {
        "min_build": 321,
        "latest_build": 0,
        "store_url": "https://play.example.test/mayos",
        "festive_look": True,
    }


@pytest.mark.parametrize("value", ["0", "false", "off", "no"])
def test_festive_look_can_be_switched_off(api, monkeypatch, value):
    """One setting turns the New Year look off for everyone (#1273)."""
    client, _db = api
    monkeypatch.setenv("FESTIVE_LOOK_ENABLED", value)
    assert client.get("/app/version-policy").json()["festive_look"] is False


@pytest.mark.parametrize(
    ("released", "expected_min", "expected_latest"),
    [
        ("3,4,5,7,8,9,11", 9, 11),
        ("11, 9 ,12", 10, 12),
        ("13,15,16", 14, 16),
        ("12", 10, 12),
        ("2", 0, 2),
        ("", 0, 0),
        ("9,x,11", 0, 0),
        ("9,-11", 0, 0),
    ],
    ids=("seven", "unsorted-spaces", "skipped-14", "one", "first-builds", "empty", "malformed", "negative"),
)
def test_released_builds_set_latest_and_force_three_builds_behind(
    api, monkeypatch, released, expected_min, expected_latest
):
    """The latest release drives the banner; 3+ version numbers behind is forced (#1020, #1281)."""
    client, _db = api
    monkeypatch.delenv("MIN_ANDROID_BUILD", raising=False)
    monkeypatch.setenv("ANDROID_RELEASED_BUILDS", released)
    body = client.get("/app/version-policy").json()
    assert (body["min_build"], body["latest_build"]) == (expected_min, expected_latest)


def test_manual_minimum_overrides_the_released_list(api, monkeypatch):
    client, _db = api
    monkeypatch.setenv("ANDROID_RELEASED_BUILDS", "3,4,5,7,8,9,11")
    monkeypatch.setenv("MIN_ANDROID_BUILD", "5")
    assert client.get("/app/version-policy").json()["min_build"] == 5
    monkeypatch.setenv("MIN_ANDROID_BUILD", "0")
    assert client.get("/app/version-policy").json()["min_build"] == 9


def test_build_three_versions_behind_gets_upgrade_required(api, monkeypatch):
    client, _db = api
    monkeypatch.delenv("MIN_ANDROID_BUILD", raising=False)
    monkeypatch.setenv("ANDROID_RELEASED_BUILDS", "7,8,9,11")
    assert client.get("/auth/me", headers={"X-MAYOS-Build": "8"}).status_code == 426
    assert client.get("/auth/me", headers={"X-MAYOS-Build": "9"}).status_code == 401


def test_register_is_exempt_from_android_build_policy(api, monkeypatch):
    client, _db = api
    monkeypatch.setenv("MIN_ANDROID_BUILD", "50")
    monkeypatch.setenv("UI_BASE_URL", "https://mayos.online")
    response = client.get(
        "/register", headers={"X-MAYOS-Build": "1"}, follow_redirects=False
    )
    assert response.status_code == 302
    assert response.headers["location"] == "https://mayos.online/register"


def test_android_build_below_policy_gets_structured_upgrade_required(api, monkeypatch):
    client, _db = api
    monkeypatch.setenv("MIN_ANDROID_BUILD", "50")
    monkeypatch.setenv("ANDROID_STORE_URL", "https://play.example.test/mayos")

    response = client.get(
        "/auth/me",
        headers={"X-MAYOS-Build": "49", "Origin": "http://localhost:7357"},
    )

    assert response.status_code == 426
    assert response.headers["access-control-allow-origin"] == "http://localhost:7357"
    body = response.json()
    assert body["error"] == "app_update_required"
    assert body["message_code"] == "app.update_required.v1"
    assert body["message_params"] == {"min_build": 50}
    assert body["message_fallback"]
    assert body["min_build"] == 50
    assert body["store_url"] == "https://play.example.test/mayos"


@pytest.mark.parametrize(
    ("build_header", "client_header"),
    [
        ("50", "android/1.0.0"),
        (None, "android/1.0.0"),
        ("not-a-build", "android/1.0.0"),
        ("1", "web/1.0.0"),
    ],
    ids=("at-minimum", "missing-build", "malformed-build", "web-client"),
)
def test_build_policy_allows_requests_without_an_old_android_build(
    api, monkeypatch, build_header, client_header
):
    client, _db = api
    monkeypatch.setenv("MIN_ANDROID_BUILD", "50")
    registered = _register(client, "buildpolicy")
    base_headers = {"Authorization": f"Bearer {registered['access_token']}"}
    request_headers = {**base_headers, "X-MAYOS-Client": client_header}
    if build_header is not None:
        request_headers["X-MAYOS-Build"] = build_header

    response = client.get("/auth/me", headers=request_headers)

    assert response.status_code == 200


@pytest.mark.parametrize("configured", ("0", "invalid", "-4"))
def test_zero_or_invalid_minimum_disables_build_policy(api, monkeypatch, configured):
    client, _db = api
    monkeypatch.setenv("MIN_ANDROID_BUILD", configured)
    response = client.get("/auth/me", headers={"X-MAYOS-Build": "-1"})
    assert response.status_code == 401


@pytest.mark.parametrize("build_header", ("+49", "-49"))
def test_signed_build_headers_are_treated_as_absent(api, monkeypatch, build_header):
    client, _db = api
    monkeypatch.setenv("MIN_ANDROID_BUILD", "50")
    response = client.get("/auth/me", headers={"X-MAYOS-Build": build_header})
    assert response.status_code == 401


def test_upgrade_policy_exempt_routes_and_cors_preflight(api, monkeypatch):
    client, _db = api
    monkeypatch.setenv("MIN_ANDROID_BUILD", "50")
    headers = {"X-MAYOS-Build": "1"}
    requests = (
        ("GET", "/healthz"),
        ("GET", "/readyz"),
        ("GET", "/privacy"),
        ("GET", "/account/delete-request"),
        ("GET", "/reset-password"),
        ("GET", "/.well-known/assetlinks.json"),
        ("GET", "/app/version-policy"),
        ("GET", "/admin"),
        ("GET", "/admin/accounts"),
    )

    for method, path in requests:
        assert client.request(method, path, headers=headers).status_code != 426, path

    delete_request = client.post(
        "/account/delete-request",
        data={"username": "nobody", "password": "not-a-password", "confirm": "yes"},
        headers=headers,
    )
    assert delete_request.status_code != 426

    invalid_web_value = client.get(
        "/auth/me",
        headers={**headers, "X-MAYOS-Client": "web"},
    )
    assert invalid_web_value.status_code == 426

    preflight = client.options(
        "/auth/me",
        headers={
            **headers,
            "Origin": "http://localhost:7357",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers.get("access-control-allow-origin") == "http://localhost:7357"


# --------------------------------------------------------------------------
# GET /privacy
# --------------------------------------------------------------------------


def test_privacy_page_is_public_and_cacheable(api):
    client, _db = api
    response = client.get("/privacy")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "public, max-age=3600"
    assert "MAYOS Privacy Policy" in response.text
    assert f"Effective date: {POLICY_EFFECTIVE_DATE}" in response.text
    assert f"Policy version {POLICY_VERSION}" in response.text
    assert "the app build you last used" in response.text


def test_privacy_page_explains_analytics_legal_basis_and_objection_contact(api, monkeypatch):
    client, _db = api
    monkeypatch.setenv("PRIVACY_CONTACT_EMAIL", "privacy-test@example.com")
    body = client.get("/privacy").text
    analytics_section = body.split("<h3>Product analytics</h3>", 1)[1].split("<h3>", 1)[0]
    assert "legitimate interest" in analytics_section
    assert "GDPR Art. 6(1)(f)" in analytics_section
    assert "understanding how the app is used so we can improve it" in analytics_section
    assert "object at any time" in analytics_section
    assert 'href="mailto:privacy-test@example.com"' in analytics_section
    assert "turn analytics off for your account permanently" in analytics_section
    assert "{{PRIVACY_CONTACT}}" not in body


def test_privacy_page_discloses_coach_access_hosted_ai_and_retention(api):
    client, _db = api
    body = client.get("/privacy").text
    # Coach access: mutual consent, what a coach sees, and revocation.
    assert "you explicitly accept" in body
    assert "assistant chat is private" in body
    assert "Ending the assignment" in body
    # Hosted AI: features, and the free-text identifier warning.
    assert "hosted, OpenAI-compatible model provider" in body
    assert "Free text you type can contain identifying information" in body
    assert "never receives your assistant chat" in body
    assert "your preferred name when you have set one" in body
    assert "display name and bio" in body
    assert "any account id, your recovery email" in body
    assert "does not receive your username" not in body
    # Earlier opted-in history imports left an audit record. New imports are no
    # longer accepted, but existing records remain until account deletion.
    assert "Imported history (existing records only)" in body
    assert "MAYOS does not accept new history imports" in body
    assert "deleted with your account" in body
    # Retention: live data, the 30-day restricted snapshot, the deletion record.
    assert "at most **30 days**" not in body  # emphasis is rendered, not literal
    assert "30 days" in body
    assert "deletion record" in body
    # Deletion is offered in-app and at the external URL.
    assert 'href="/account/delete-request"' in body
    assert (
        "Settings &rarr; Linked sign-in &rarr; Danger zone &rarr; Delete account" in body
        or "Settings → Linked sign-in → Danger zone → Delete account" in body
    )
    # Analytics: the processor, minimisation, and permanent historical opt-outs.
    assert "PostHog (EU Cloud)" in body
    assert "never contain free text" in body
    assert "turn product analytics off" not in body
    assert "off permanently" in body
    assert "The product-analytics setting is no longer in the app" in body
    assert "does not send product analytics" not in body
    # Coach-visible fields from the coach history/roster schemas.
    assert "time zone" in body
    assert "performed-date corrections" in body
    assert "expected training weekdays" in body
    # Emails: the coach is emailed about a player's request; the player is
    # never emailed a coaching reply.
    assert "notice to your coach" in body
    assert "requested a program change" in body
    assert "do not email you about check-ins" in body
    # Program generation sends only split planning, and says exactly that.
    assert "weekly training frequency" in body
    assert "gender context" in body
    # Children: the repo states no age floor, so the page must say so plainly.
    assert "not directed at children under 16" in body


def test_privacy_contact_placeholder_and_warning_once_when_env_unset(api, caplog):
    client, _db = api
    with caplog.at_level("WARNING", logger="service.privacy_policy"):
        body = client.get("/privacy").text
        first = [r for r in caplog.records if "PRIVACY_CONTACT_EMAIL is not set" in r.message]
        caplog.clear()
        client.get("/privacy")
        second = [r for r in caplog.records if "PRIVACY_CONTACT_EMAIL is not set" in r.message]
    assert "PRIVACY_CONTACT_EMAIL is unset" in body
    assert "mailto:" not in body
    assert len(first) == 1
    # The body is cached, so a crawl logs the warning once, not per request.
    assert second == []


def test_privacy_contact_uses_env_when_configured(api, monkeypatch):
    client, _db = api
    monkeypatch.setenv("PRIVACY_CONTACT_EMAIL", "owner@example.com")
    assert 'href="mailto:owner@example.com"' in client.get("/privacy").text
    assert "owner@example.com" in contact_html()


def test_privacy_page_style_is_hash_scoped(api):
    """The publicly cacheable page uses a style hash, not a per-response nonce.

    A nonce would be minted per response while the cached copy outlives it, so
    the CSP source must be a stable hash of the static CSS instead.
    """
    client, _db = api
    response = client.get("/privacy")
    csp = response.headers["content-security-policy"]
    assert "style-src 'sha256-" in csp
    assert "nonce" not in csp
    assert "default-src 'none'" in csp
    # The chrome has no dead links: there is no / route.
    assert 'href="/"' not in response.text


def test_policy_source_file_exists_and_every_section_is_served(api):
    """``docs/PRIVACY_POLICY.md`` ships in the image and drives the page.

    The production image is built with ``COPY . .`` and does not dockerignore
    ``docs/``, so the Markdown master copy is present next to the code; this
    pins both halves of that contract — the file exists, and every section it
    declares is what ``GET /privacy`` renders.
    """
    client, _db = api
    assert POLICY_PATH.is_file(), f"privacy policy source is missing: {POLICY_PATH}"

    source = POLICY_PATH.read_text(encoding="utf-8")
    headings = [
        line.lstrip("#").strip()
        for line in source.splitlines()
        if line.startswith("## ") or line.startswith("### ")
    ]
    assert headings, "the policy declares no sections"

    body = client.get("/privacy").text
    for heading in headings:
        assert html.escape(heading) in body, f"section not served: {heading!r}"

    # The required disclosures live in the source file itself, so editing the
    # file (not the renderer) is what changes the published policy. Compared
    # with whitespace and emphasis markers normalised away, because the prose
    # wraps across lines and bolds its lead-ins.
    flat = " ".join(source.split()).replace("**", "")
    from service import privacy_policy
    assert privacy_policy.POLICY_VERSION == "1.29"
    assert privacy_policy.POLICY_EFFECTIVE_DATE == "2026-12-31"
    assert "Effective date: 2026-12-31 — Policy version 1.29" in body
    assert "The assistant sees your level, never these lift numbers" in flat
    assert "are saved as facts only after you say yes" in flat
    assert 'turn off "Save facts from chat" there' in flat
    assert "your level check answers, including the bench press, squat and deadlift numbers" in flat
    assert (
        "For each notification we also record whether it was sent, and when your device showed it"
        " and when you tapped it, if your device can tell us. We use this to check that"
        " notifications arrive, and delete it after the same 90 days."
    ) in flat
    assert "may set the typical price MAYOS shows; nobody sees your price or your name" in flat
    assert "محدش بيشوف سعرك ولا اسمك" in flat
    assert "Germany (Contabo)" in flat and "fly.io" not in flat.lower()
    assert "This is the only email sent to you." not in flat
    for phrase in (
        "assignment you explicitly accept",
        "Free text you type can contain identifying information",
        "at most 30 days",
        "/account/delete-request",
        "Imported history (existing records only): these records may include the source file name, a snapshot fingerprint, per-table row counts, the opt-in reference, and the import time",
        "MAYOS does not accept new history imports",
        "The upload is read once to build an import review and is not stored",
        "deleted with your account",
        "last day you used the app",
        "admin-only page",
        "Recovery-email lookups and admin actions are audited",
        "MAYOS can read all of your data",
        "each time your data is opened, this is recorded in the audit log",
        "Only authorized MAYOS staff can open this page",
        "A notice when this policy changes how your data is used",
        "verified Google email",
        "keep a verified Google email as your recovery email",
        "already used as another account's recovery email",
        "For each linked Google sign-in, its normalized Google email and Google's",
        "use it for owner support and show it to you in Settings",
        "may be sent only to a verified address on an account that explicitly opts in",
        "product announcements may go to your verified contact address only while you have opted in",
        "Addresses are never used to link or merge accounts",
        "Nutrition health-screening answers",
        "Nutrition data can reveal health information",
        "Personal foods: the names, nutrient values and optional portions",
        "Each Coach read requires an active Assignment belonging to that Coach",
        "Your health-screening answers are not shared with your Coach",
        "one day at a time: each entry with its food name",
        "one day within the last 14 Player-local days",
        "including today, and can include Personal food names",
        "each of the last 14 Player-local days' logged calorie and protein totals",
        "last 7 Player-local days",
        "never food names, food ids, entry details or Personal food records",
        "Nutrition setup, health-screening answers, target versions, pace proposals, adherence, Water log, Food log entries, Personal foods",
        "copies of your ledger are removed separately; failed cleanup is retried",
        # Error reporting processor (#750): what Sentry receives and what it
        # never carries.
        "Error reporting (Sentry)",
        "pseudonymous, one-way-hashed account id",
        "screenshots, view hierarchies and session replays are disabled",
        # Assistant feedback/reports ship with #748 (in the same release as
        # this ticket), so the policy describes them in public-document
        # wording: plain title, present tense, no issue numbers or
        # "planned / not yet shipped" phrasing. Push tokens (#749) are
        # deliberately absent: #749 must add that section when push ships.
        "Assistant reply feedback and reports",
        "When you vote (👍/👎) on or report an assistant reply",
        "the reply's message id and text",
        "the owner's Discord",
        "the exchange you rated (your message and the assistant's reply)",
        "never includes your username, recovery email or account id",
        "Deleting your account removes the feedback and reports",
        # The landing site's public deletion page is another route to the form.
        "Delete account",
    ):
        assert phrase in flat, f"missing from {POLICY_PATH.name}: {phrase!r}"
    # The policy describes only what ships. Push notifications (#749) have no
    # section yet; the guard keeps ticket numbers and pre-release framing out.
    for banned in (
        "#748",
        "#749",
        "upcoming release",
        "not yet shipped",
        "FCM",
        "Firebase Cloud Messaging",
        "push notification",
    ):
        assert banned not in flat.lower(), f"leaked into {POLICY_PATH.name}: {banned!r}"
    assert not re.search(r"\bplanned\b", flat, re.IGNORECASE)
    assert "This is the only email sent to you." not in flat


# --------------------------------------------------------------------------
# GET /account/delete-request (form)
# --------------------------------------------------------------------------


def test_delete_request_form_renders_without_a_session(api):
    client, _db = api
    response = client.get("/account/delete-request")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert 'method="post"' in response.text
    assert 'name="username"' in response.text
    assert 'name="password"' in response.text
    assert 'name="confirm"' in response.text
    assert 'type="checkbox"' in response.text
    # Lost-password guidance and the privacy policy link are on the page.
    assert "Forgot password" in response.text
    assert '/reset-password?display_language=en' in response.text
    assert 'href="/privacy"' in response.text
    assert "form-action 'self'" in response.headers["content-security-policy"]


def test_delete_request_form_uses_supported_system_language_and_manual_override(api):
    client, _db = api

    arabic = client.get(
        "/account/delete-request",
        headers={"Accept-Language": "fr-CA, ar-EG;q=0.8, en;q=0.7"},
    )
    assert '<html lang="ar" dir="rtl">' in arabic.text
    assert 'name="display_language"' in arabic.text
    assert 'value="ar" selected' in arabic.text
    assert "احذف حسابي" in arabic.text
    assert '/reset-password?display_language=ar' in arabic.text
    assert "جلسات تسجيل الدخول" in arabic.text
    assert "الجلسات التي سجلت الدخول" not in arabic.text
    assert "<strong>30 يومًا</strong>" in arabic.text

    english_override = client.get(
        "/account/delete-request?display_language=en",
        headers={"Accept-Language": "ar"},
    )
    assert '<html lang="en" dir="ltr">' in english_override.text
    assert 'value="en" selected' in english_override.text

    unsupported = client.get("/account/delete-request", headers={"Accept-Language": "fr"})
    assert '<html lang="en" dir="ltr">' in unsupported.text


def test_delete_request_form_is_nonce_scoped_and_states_what_is_kept(api):
    client, _db = api
    body = client.get("/account/delete-request").text
    # One privacy link, no inline style the nonce CSP would block, no dead /.
    assert body.count('href="/privacy"') == 1
    assert 'style="' not in body
    assert 'href="/"' not in body
    # The page that deletes says what survives the deletion, matching the policy.
    assert "What is kept" in body
    assert "deletion record" in body
    assert "model-usage rows keyed only by an opaque id" in body
    assert "<strong>30 days</strong>" in body


# --------------------------------------------------------------------------
# POST /account/delete-request
# --------------------------------------------------------------------------


def test_public_password_routes_ignore_fabricated_bearer_headers(api):
    client, _db = api
    delete_responses = [
        client.post(
            "/account/delete-request",
            data={"username": "nobody", "password": "wrong", "confirm": "yes"},
            headers={"Authorization": f"Bearer invalid-token-{attempt:04d}"},
        )
        for attempt in range(1, 12)
    ]
    assert [response.status_code for response in delete_responses] == [200] * 10 + [429]

    limiter._storage.reset()
    reset_responses = [
        client.post(
            "/auth/forgot-password",
            json={"email": "nobody@example.com"},
            headers={"Authorization": f"Bearer invalid-token-{attempt:04d}"},
        )
        for attempt in range(1, 5)
    ]
    assert [response.status_code for response in reset_responses] == [202] * 3 + [429]


def test_delete_request_password_proof_obeys_login_lockout(api, monkeypatch):
    client, db = api
    _register(client, "alice")
    monkeypatch.setenv("LOGIN_LOCKOUT_THRESHOLD", "2")
    for _ in range(2):
        response = _delete_form(client, "alice", "wrong-password")
        assert html.escape(GENERIC_FAILURE_MESSAGE) in response.text
    locked = _delete_form(client, "alice", "correct-horse-1")
    assert html.escape(GENERIC_FAILURE_MESSAGE) in locked.text
    assert db.get_active_account_by_username("alice") is not None


def test_delete_request_success_deletes_the_account(api):
    client, db = api
    _register(client, "alice")
    assert db.get_active_account_by_username("alice") is not None

    response = _delete_form(client, "alice", "correct-horse-1")
    assert response.status_code == 200
    assert html.escape(SUCCESS_MESSAGE) in response.text
    assert db.get_active_account_by_username("alice") is None
    # The in-app session path sees the same deletion.
    assert client.post("/auth/login", json={"trainee_id": "alice", "password": "correct-horse-1"}).status_code == 401


def test_delete_request_wrong_password_and_unknown_username_are_identical(api):
    client, db = api
    _register(client, "alice")

    wrong = _delete_form(client, "alice", "not-the-password")
    unknown = _delete_form(client, "nobody-here", "correct-horse-1")
    assert wrong.status_code == unknown.status_code == 200
    expected_failure = html.escape(GENERIC_FAILURE_MESSAGE)
    assert expected_failure in wrong.text
    assert expected_failure in unknown.text
    # Neither answer mentions the account, the username, or why it failed.
    for body in (wrong.text, unknown.text):
        assert "alice" not in body
        assert "no account" not in body.lower()
        assert "not found" not in body.lower()
        assert "browser recovery page" in body
    # Nothing changed for the live account.
    assert db.get_active_account_by_username("alice") is not None
    assert client.post("/auth/login", json={"trainee_id": "alice", "password": "correct-horse-1"}).status_code == 200


def test_delete_request_arabic_denial_is_generic_and_persists_language(api):
    client, _db = api
    _register(client, "alice")

    wrong = _delete_form(client, "alice", "not-the-password", display_language="ar")
    unknown = _delete_form(client, "nobody-here", "correct-horse-1", display_language="ar")

    assert wrong.status_code == unknown.status_code == 200
    def strip_nonce(body):
        return re.sub(r'nonce="[^"]+"', 'nonce="nonce"', body)

    assert strip_nonce(wrong.text) == strip_nonce(unknown.text)
    assert '<html lang="ar" dir="rtl">' in wrong.text
    assert "تعذر إكمال الطلب" in wrong.text
    assert "/account/delete-request?display_language=ar" in wrong.text
    assert "alice" not in wrong.text


def test_delete_request_arabic_success_and_missing_confirmation_render_selected_language(api):
    client, _db = api
    _register(client, "alice")

    missing_confirmation = _delete_form(
        client, "alice", "correct-horse-1", confirm=False, display_language="ar"
    )
    success = _delete_form(client, "alice", "correct-horse-1", display_language="ar")

    assert '<html lang="ar" dir="rtl">' in missing_confirmation.text
    assert "يرجى تحديد مربع التأكيد" in missing_confirmation.text
    assert '<html lang="ar" dir="rtl">' in success.text
    assert "تم حذف حسابك" in success.text


def test_delete_request_requires_the_confirmation_checkbox(api):
    client, db = api
    _register(client, "alice")
    response = _delete_form(client, "alice", "correct-horse-1", confirm=False)
    assert response.status_code == 200
    assert html.escape(UNCONFIRMED_MESSAGE) in response.text
    assert db.get_active_account_by_username("alice") is not None


def test_delete_request_is_rate_limited_with_the_password_budget(api):
    client, _db = api
    limit_per_minute = int(PASSWORD_LIMIT.split("/")[0])
    statuses = [
        _delete_form(client, "nobody-here", "correct-horse-1").status_code
        for _ in range(limit_per_minute + 3)
    ]
    assert statuses.count(200) == limit_per_minute
    assert statuses.count(429) == 3


def test_delete_account_by_username_never_reveals_existence(api):
    """Service-level pin: every refusal shares one error string."""
    client, db = api
    _register(client, "alice")
    unknown = deletion_service.delete_account_by_username(db, "nobody-here", "correct-horse-1")
    wrong = deletion_service.delete_account_by_username(db, "alice", "not-the-password")
    assert unknown == wrong
    assert unknown["ok"] is False
    assert deletion_service.delete_account_by_username(db, "alice", "correct-horse-1")["ok"] is True


# --------------------------------------------------------------------------
# Timing: every refusal spends exactly one bcrypt verification (#43)
# --------------------------------------------------------------------------


def _spy_verify(monkeypatch) -> list:
    """Counts bcrypt verifications; a refusal that skips one is an oracle."""
    calls: list = []
    from service import auth as auth_service

    real = auth_service.verify_password

    def spy(password, password_hash):
        calls.append(password)
        return real(password, password_hash)

    monkeypatch.setattr(auth_service, "verify_password", spy)
    monkeypatch.setattr(deletion_service, "verify_password", spy)
    return calls


def _passwordless_account(db, username: str) -> str:
    """An existing account whose ledger has no password hash."""
    account_id = db.create_account(username)
    assert account_id is not None
    ledger_id = db.get_account(account_id)["ledger_id"]
    with db.open_ledger(ledger_id):
        pass
    assert db.ledger_exists(ledger_id)
    return account_id


def test_missing_password_hash_spends_one_bcrypt(api, monkeypatch):
    """The no-hash path must cost the same as a wrong password."""
    client, db = api
    account_id = _passwordless_account(db, "ghost")

    calls = _spy_verify(monkeypatch)
    refused = deletion_service.delete_account(db, account_id, "whatever")
    assert refused["ok"] is False
    assert calls == ["whatever"], "the missing-hash path skipped the bcrypt verification"

    calls.clear()
    refused = deletion_service.delete_account_by_username(db, "ghost", "whatever")
    assert refused["ok"] is False
    assert calls == ["whatever"]
    assert db.get_active_account_by_username("ghost") is not None


def test_every_other_refusal_spends_one_bcrypt(api, monkeypatch):
    client, db = api
    _register(client, "alice")
    calls = _spy_verify(monkeypatch)

    assert deletion_service.delete_account_by_username(db, "nobody-here", "pw")["ok"] is False
    assert calls == ["pw"], "unknown username must still cost one bcrypt verification"

    calls.clear()
    # A non-string password is coerced to "" and verified, never skipped.
    assert deletion_service.delete_account_by_username(db, "nobody-here", None)["ok"] is False
    assert calls == [""]

    calls.clear()
    assert deletion_service.delete_account_by_username(db, "alice", "wrong-password")["ok"] is False
    assert len(calls) == 1, "wrong password must cost exactly one bcrypt verification"

    calls.clear()
    # The in-app path refuses an unknown account id the same way.
    assert deletion_service.delete_account(db, "missing-account-id", "pw")["ok"] is False
    assert calls == ["pw"]


# --------------------------------------------------------------------------
# Rate-limit key: one bucket per client, with and without a trusted proxy header (#43)
# --------------------------------------------------------------------------


def _rate_request(headers: dict | None = None, client=("203.0.113.9", 51000)) -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "query_string": b"",
            "scheme": "http",
            "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()],
            "client": client,
        }
    )


def test_rate_limit_key_uses_the_socket_address_without_a_trusted_header(monkeypatch):
    monkeypatch.delenv("MAYOS_CLIENT_IP_HEADER", raising=False)
    # The retired Fly variable no longer makes Fly-Client-IP trusted (#574).
    monkeypatch.setenv("FLY_APP_NAME", "mayos-api")
    # A forgeable header must not move the bucket when no proxy header is trusted.
    assert _key(_rate_request(headers={"fly-client-ip": "198.51.100.7"})) == "203.0.113.9"
    assert _key(_rate_request(headers={"cf-connecting-ip": "198.51.100.7"})) == "203.0.113.9"
    assert _key(_rate_request()) == "203.0.113.9"


def test_rate_limit_key_uses_the_configured_proxy_header(monkeypatch):
    monkeypatch.setenv("MAYOS_CLIENT_IP_HEADER", "cf-connecting-ip")
    assert _key(_rate_request(headers={"cf-connecting-ip": "198.51.100.7"})) == "198.51.100.7"
    # Two callers behind one proxy address must not share a bucket.
    assert _key(_rate_request(headers={"cf-connecting-ip": "198.51.100.8"})) == "198.51.100.8"
    # No header (direct connection): fall back to the socket address.
    assert _key(_rate_request()) == "203.0.113.9"


def test_rate_limit_key_uses_ip_when_bearer_cannot_be_verified(monkeypatch):
    monkeypatch.setenv("MAYOS_CLIENT_IP_HEADER", "cf-connecting-ip")
    token = "Bearer " + "a" * 40
    key = _key(_rate_request(headers={"cf-connecting-ip": "198.51.100.7", "authorization": token}))
    assert key == "198.51.100.7"


# --------------------------------------------------------------------------
# Renderer unit checks
# --------------------------------------------------------------------------


def test_render_markdown_escapes_html_and_keeps_safe_links():
    rendered = render_markdown("# Title\n\n- A **bold** <script>alert(1)</script>\n- [x](/privacy) [y](javascript:alert(1))\n")
    assert "<h1>Title</h1>" in rendered
    assert "<script>" not in rendered
    assert "&lt;script&gt;" in rendered
    assert "<strong>bold</strong>" in rendered
    assert '<a href="/privacy">x</a>' in rendered
    assert "<a href=\"javascript" not in rendered


def test_apple_app_site_association_is_served_once_the_team_is_known(api, monkeypatch):
    """iOS universal links (#922): no file until APPLE_TEAM_ID is set."""
    client, _db = api
    monkeypatch.delenv("APPLE_TEAM_ID", raising=False)
    assert client.get("/.well-known/apple-app-site-association").status_code == 404
    monkeypatch.setenv("APPLE_TEAM_ID", "TEAM123456")
    response = client.get("/.well-known/apple-app-site-association", follow_redirects=False)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    details = response.json()["applinks"]["details"][0]
    assert details["appIDs"] == ["TEAM123456.com.mayos.mayosMobile"]
    assert [component["/"] for component in details["components"]] == ["/reset-password", "/register"]
