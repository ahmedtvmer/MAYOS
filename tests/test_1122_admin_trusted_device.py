"""Owner dashboard persistent sessions and 30-day trusted devices (#1122)."""

import base64
import re
from http.cookies import SimpleCookie

import bcrypt
from fastapi.testclient import TestClient

from service import admin_auth
from svc.app import create_app
from svc.dependencies import get_db
from svc.rate_limit import limiter
from svc.routers.admin import SESSION_COOKIE, TRUST_COOKIE
from tests.test_admin_dashboard import (
    ADMIN_PASSWORD,
    ADMIN_PASSWORD_HASH,
    ADMIN_USERNAME,
    TOTP_SECRET,
    _csrf,
    _register_account,
    _submit_account_delete,
    _totp,
    admin_api,  # noqa: F401
)

CHROME_ANDROID_UA = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36"
)
SAFARI_IPHONE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
)


def _login_with_options(
    client: TestClient,
    timestamp: float,
    *,
    trust_device: bool = False,
    password: str = ADMIN_PASSWORD,
    code: str | None = None,
    client_ip: str = "203.0.113.8",
    user_agent: str = CHROME_ANDROID_UA,
):
    page = client.get("/admin/login")
    data = {
        "csrf_token": _csrf(page.text),
        "username": ADMIN_USERNAME,
        "password": password,
        "totp_code": code if code is not None else _totp(TOTP_SECRET, timestamp),
    }
    if trust_device:
        data["trust_device"] = "1"
    return client.post(
        "/admin/login",
        data=data,
        headers={"CF-Connecting-IP": client_ip, "User-Agent": user_agent},
        follow_redirects=False,
    )


def _set_cookie_header(response, name: str) -> str | None:
    prefix = f"{name}="
    for header in response.headers.get_list("set-cookie"):
        if header.startswith(prefix):
            return header
    return None


def _cookie_value(response, name: str) -> str | None:
    header = _set_cookie_header(response, name)
    if header is None:
        return None
    jar = SimpleCookie()
    jar.load(header)
    return jar[name].value if name in jar else None


def _device_remove_actions(page: str) -> list[str]:
    return re.findall(r'action="(/admin/devices/[^"]+/remove)"', page)


def _new_app_client(db, now: list[float], *, config: admin_auth.AdminConfig | None = None) -> TestClient:
    app = create_app()
    app.state.db = db
    app.dependency_overrides[get_db] = lambda: db
    if config is not None:
        app.state.admin_security.config = config
    app.state.admin_security.clock = lambda: now[0]
    return TestClient(app, base_url="https://testserver")


def test_login_form_has_unchecked_trust_checkbox_and_trust_cookie_flags(admin_api):  # noqa: F811
    client, _db, now, _sent = admin_api
    login_page = client.get("/admin/login")
    assert login_page.status_code == 200
    assert 'name="trust_device"' in login_page.text
    assert "Trust this device for 30 days" in login_page.text
    checkbox = re.search(r'<input[^>]*name="trust_device"[^>]*>', login_page.text)
    assert checkbox is not None
    assert "checked" not in checkbox.group(0).lower()

    response = _login_with_options(client, now[0], trust_device=True)
    assert response.status_code == 303
    trust_header = _set_cookie_header(response, TRUST_COOKIE)
    assert trust_header is not None
    lowered = trust_header.lower()
    assert "httponly" in lowered
    assert "secure" in lowered
    assert "samesite=strict" in lowered
    assert "path=/admin" in lowered
    assert f"max-age={admin_auth.TRUSTED_DEVICE_SECONDS}" in lowered

    session_header = _set_cookie_header(response, SESSION_COOKIE)
    assert session_header is not None
    assert f"max-age={admin_auth.TRUSTED_SESSION_ABSOLUTE_SECONDS}" in session_header.lower()


def test_trusted_device_resumes_session_after_dropping_session_cookie(admin_api):  # noqa: F811
    client, db, now, sent = admin_api
    login = _login_with_options(client, now[0], trust_device=True, user_agent=CHROME_ANDROID_UA)
    assert login.status_code == 303
    trust_token = _cookie_value(login, TRUST_COOKIE)
    assert trust_token
    assert len(sent) == 1

    # Drop the session cookie and request /admin with only the trust cookie.
    client.cookies.clear()
    now[0] += 60
    resumed = client.get(
        "/admin",
        headers={
            "Cookie": f"{TRUST_COOKIE}={trust_token}",
            "CF-Connecting-IP": "203.0.113.8",
            "User-Agent": CHROME_ANDROID_UA,
        },
        follow_redirects=False,
    )
    assert resumed.status_code == 200
    assert "Owner dashboard" in resumed.text
    assert _cookie_value(resumed, SESSION_COOKIE)
    assert len(sent) == 2
    assert "Chrome on Android" in sent[1][2]

    # /admin/login with only a valid trust cookie redirects to /admin.
    client.cookies.clear()
    now[0] += 60
    login_redirect = client.get(
        "/admin/login",
        headers={
            "Cookie": f"{TRUST_COOKIE}={trust_token}",
            "CF-Connecting-IP": "203.0.113.8",
            "User-Agent": CHROME_ANDROID_UA,
        },
        follow_redirects=False,
    )
    assert login_redirect.status_code == 303
    assert login_redirect.headers["location"] == "/admin"
    assert _cookie_value(login_redirect, SESSION_COOKIE)

    # Audit log records device_trusted and login_trusted_device, never the token or email.
    with db.catalog_locked() as conn:
        rows = conn.execute("SELECT action, reason FROM audit_log").fetchall()
    actions = [row[0] for row in rows]
    assert "device_trusted" in actions
    assert actions.count("login_trusted_device") == 2
    audit_dump = str(rows)
    assert trust_token not in audit_dump
    assert "owner@example.com" not in audit_dump


def test_untrusted_login_sets_no_trust_cookie_and_dropping_session_denies_admin(admin_api):  # noqa: F811
    client, _db, now, _sent = admin_api
    login = _login_with_options(client, now[0], trust_device=False)
    assert login.status_code == 303
    assert _set_cookie_header(login, TRUST_COOKIE) is None

    client.cookies.clear()
    assert client.get("/admin").status_code == 404
    login_page = client.get("/admin/login")
    assert login_page.status_code == 200
    assert "<h1>Sign in</h1>" in login_page.text


def test_new_admin_security_on_same_catalog_keeps_session_and_trust(admin_api):  # noqa: F811
    client, db, now, sent = admin_api
    login = _login_with_options(client, now[0], trust_device=True, user_agent=SAFARI_IPHONE_UA)
    assert login.status_code == 303
    session_token = _cookie_value(login, SESSION_COOKIE)
    trust_token = _cookie_value(login, TRUST_COOKIE)
    assert session_token and trust_token

    restarted = _new_app_client(db, now)
    try:
        # Existing session survives restart.
        home = restarted.get("/admin", headers={"Cookie": f"{SESSION_COOKIE}={session_token}"})
        assert home.status_code == 200
        assert "Owner dashboard" in home.text

        # Trust cookie also survives restart and mints a fresh session.
        now[0] += 120
        resumed = restarted.get(
            "/admin/accounts",
            headers={
                "Cookie": f"{TRUST_COOKIE}={trust_token}",
                "CF-Connecting-IP": "203.0.113.8",
                "User-Agent": SAFARI_IPHONE_UA,
            },
        )
        assert resumed.status_code == 200
        assert "<h1>Accounts</h1>" in resumed.text
        assert _cookie_value(resumed, SESSION_COOKIE)
        assert "Safari on iPhone" in sent[-1][2]
    finally:
        restarted.close()


def test_session_idle_and_absolute_limits_for_normal_and_trusted_sessions(admin_api):  # noqa: F811
    client, db, now, _sent = admin_api
    security = client.app.state.admin_security

    # Normal session: 2h idle, 12h absolute.
    normal_tokens = security.create_session()
    assert normal_tokens.max_age == admin_auth.SESSION_ABSOLUTE_SECONDS
    now[0] += admin_auth.SESSION_IDLE_SECONDS - 10
    assert security.get_session(normal_tokens.session_token) is not None
    now[0] += admin_auth.SESSION_IDLE_SECONDS + 1
    assert security.get_session(normal_tokens.session_token) is None

    # Normal session absolute cap even with activity.
    normal_active = security.create_session()
    for _ in range(7):
        now[0] += 5_400  # 1.5h (< 2h idle)
        assert security.get_session(normal_active.session_token) is not None
    now[0] += 5_400  # 12h total
    assert security.get_session(normal_active.session_token) is None

    # Trusted session: 7d idle, 30d absolute, never past trust expiry.
    device, _trust_token = security.create_trusted_device(CHROME_ANDROID_UA)
    trusted_tokens = security.create_session(trusted_device_id=device.id)
    assert trusted_tokens.max_age == admin_auth.TRUSTED_SESSION_ABSOLUTE_SECONDS

    # Still valid after 6 days idle, expired after 7 days idle.
    now[0] += 6 * 24 * 60 * 60
    assert security.get_session(trusted_tokens.session_token) is not None
    now[0] += 7 * 24 * 60 * 60 + 1
    assert security.get_session(trusted_tokens.session_token) is None

    # A new session created 13 days into the 30-day trust has max_age capped to the remaining trust window.
    later_tokens = security.create_session(trusted_device_id=device.id)
    remaining = int(device.expires_at - now[0])
    assert abs(later_tokens.max_age - remaining) <= 1

    # Keep active every 5 days until right before the 30-day trust expiry, then pass expiry.
    for _ in range(3):
        now[0] += 5 * 24 * 60 * 60
        assert security.get_session(later_tokens.session_token) is not None
    now[0] = device.expires_at + 1
    assert security.get_session(later_tokens.session_token) is None

    # Creating a new session prunes expired rows from both tables.
    security.create_session()
    with db.catalog_locked() as conn:
        device_count = conn.execute("SELECT COUNT(*) FROM admin_trusted_devices").fetchone()[0]
        session_count = conn.execute("SELECT COUNT(*) FROM admin_sessions").fetchone()[0]
    assert device_count == 0
    assert session_count == 1


def test_trust_ends_after_30_days_and_after_logout(admin_api):  # noqa: F811
    client, _db, now, _sent = admin_api

    # 30-day expiry.
    login = _login_with_options(client, now[0], trust_device=True)
    trust_token = _cookie_value(login, TRUST_COOKIE)
    assert trust_token
    now[0] += admin_auth.TRUSTED_DEVICE_SECONDS + 1
    client.cookies.clear()
    expired = client.get(
        "/admin",
        headers={"Cookie": f"{TRUST_COOKIE}={trust_token}", "CF-Connecting-IP": "203.0.113.8"},
    )
    assert expired.status_code == 200
    assert "<h1>Sign in</h1>" in expired.text
    assert _set_cookie_header(expired, SESSION_COOKIE) is None

    # Logout on a trusted device clears its trust cookie and revokes its trust.
    now[0] += 30
    limiter.reset()
    login2 = _login_with_options(client, now[0], trust_device=True, client_ip="203.0.113.9")
    trust_token_2 = _cookie_value(login2, TRUST_COOKIE)
    assert trust_token_2
    home = client.get("/admin")
    logout = client.post(
        "/admin/logout",
        data={"csrf_token": _csrf(home.text)},
        headers={"CF-Connecting-IP": "203.0.113.9"},
        follow_redirects=False,
    )
    assert logout.status_code == 303
    cleared_trust = _set_cookie_header(logout, TRUST_COOKIE)
    assert cleared_trust is not None and "max-age=0" in cleared_trust.lower()

    client.cookies.clear()
    after_logout = client.get(
        "/admin",
        headers={"Cookie": f"{TRUST_COOKIE}={trust_token_2}", "CF-Connecting-IP": "203.0.113.9"},
    )
    assert after_logout.status_code == 200
    assert "<h1>Sign in</h1>" in after_logout.text
    assert _set_cookie_header(after_logout, SESSION_COOKIE) is None


def test_trust_ends_after_password_hash_or_totp_secret_change(admin_api):  # noqa: F811
    client, db, now, _sent = admin_api
    login = _login_with_options(client, now[0], trust_device=True)
    trust_token = _cookie_value(login, TRUST_COOKIE)
    session_token = _cookie_value(login, SESSION_COOKIE)
    assert trust_token and session_token

    # Changing ADMIN_PASSWORD_HASH invalidates both the trust and its session.
    new_hash = bcrypt.hashpw(b"different-owner-password-99", bcrypt.gensalt()).decode()
    rotated_pw_client = _new_app_client(
        db,
        now,
        config=admin_auth.AdminConfig(ADMIN_USERNAME, new_hash, TOTP_SECRET),
    )
    try:
        assert rotated_pw_client.get(
            "/admin", headers={"Cookie": f"{SESSION_COOKIE}={session_token}"}
        ).status_code == 404
        res = rotated_pw_client.get(
            "/admin",
            headers={"Cookie": f"{TRUST_COOKIE}={trust_token}", "CF-Connecting-IP": "203.0.113.8"},
        )
        assert res.status_code == 200
        assert "<h1>Sign in</h1>" in res.text
        assert _set_cookie_header(res, SESSION_COOKIE) is None
    finally:
        rotated_pw_client.close()

    # Changing ADMIN_TOTP_SECRET invalidates both the trust and its session.
    new_totp = base64.b32decode(base64.b32encode(b"abcdefghij0123456789"))
    rotated_totp_client = _new_app_client(
        db,
        now,
        config=admin_auth.AdminConfig(ADMIN_USERNAME, ADMIN_PASSWORD_HASH, new_totp),
    )
    try:
        assert rotated_totp_client.get(
            "/admin", headers={"Cookie": f"{SESSION_COOKIE}={session_token}"}
        ).status_code == 404
        res = rotated_totp_client.get(
            "/admin",
            headers={"Cookie": f"{TRUST_COOKIE}={trust_token}", "CF-Connecting-IP": "203.0.113.8"},
        )
        assert res.status_code == 200
        assert "<h1>Sign in</h1>" in res.text
        assert _set_cookie_header(res, SESSION_COOKIE) is None
    finally:
        rotated_totp_client.close()


def test_normal_session_ends_after_password_hash_or_totp_secret_change(admin_api):  # noqa: F811
    client, db, now, _sent = admin_api
    login = _login_with_options(client, now[0], trust_device=False)
    assert login.status_code == 303
    session_token = _cookie_value(login, SESSION_COOKIE)
    assert session_token

    new_hash = bcrypt.hashpw(b"different-owner-password-99", bcrypt.gensalt()).decode()
    rotated_pw_client = _new_app_client(
        db,
        now,
        config=admin_auth.AdminConfig(ADMIN_USERNAME, new_hash, TOTP_SECRET),
    )
    try:
        assert rotated_pw_client.get(
            "/admin", headers={"Cookie": f"{SESSION_COOKIE}={session_token}"}
        ).status_code == 404
    finally:
        rotated_pw_client.close()

    new_totp = base64.b32decode(base64.b32encode(b"abcdefghij0123456789"))
    rotated_totp_client = _new_app_client(
        db,
        now,
        config=admin_auth.AdminConfig(ADMIN_USERNAME, ADMIN_PASSWORD_HASH, new_totp),
    )
    try:
        assert rotated_totp_client.get(
            "/admin", headers={"Cookie": f"{SESSION_COOKIE}={session_token}"}
        ).status_code == 404
    finally:
        rotated_totp_client.close()


def test_expired_trust_cookie_is_cleared_and_repeated_visits_do_not_lock_out_owner(admin_api):  # noqa: F811
    client, _db, now, _sent = admin_api
    login = _login_with_options(client, now[0], trust_device=True, client_ip="203.0.113.70")
    assert login.status_code == 303

    # Advance past the 30-day trust expiry; session and trust are both expired.
    now[0] += admin_auth.TRUSTED_DEVICE_SECONDS + 1

    # First visit carries the expired trust cookie: sign-in form is shown and trust cookie is cleared.
    first = client.get("/admin", headers={"CF-Connecting-IP": "203.0.113.70"})
    assert first.status_code == 200
    assert "<h1>Sign in</h1>" in first.text
    cleared = _set_cookie_header(first, TRUST_COOKIE)
    assert cleared is not None
    lowered = cleared.lower()
    assert "max-age=0" in lowered
    assert "httponly" in lowered
    assert "secure" in lowered
    assert "samesite=strict" in lowered
    assert "path=/admin" in lowered

    # Four more page loads using the browser cookie jar no longer send the cleared trust cookie.
    for _ in range(4):
        visit = client.get("/admin/login", headers={"CF-Connecting-IP": "203.0.113.70"})
        assert visit.status_code == 200
        assert "<h1>Sign in</h1>" in visit.text

    # Owner is not locked out and can sign in immediately.
    limiter.reset()
    fresh_login = _login_with_options(client, now[0], client_ip="203.0.113.70")
    assert fresh_login.status_code == 303


def test_forged_and_revoked_trust_tokens_show_login_form_and_count_toward_lockout(admin_api):  # noqa: F811
    client, db, now, _sent = admin_api

    # 5 forged trust tokens sent again each time are cleared and trigger the existing source-IP lockout.
    for _ in range(5):
        response = client.get(
            "/admin",
            headers={"Cookie": f"{TRUST_COOKIE}=forged-token", "CF-Connecting-IP": "203.0.113.55"},
        )
        assert response.status_code == 200
        assert "<h1>Sign in</h1>" in response.text
        assert "revoked" not in response.text.lower()
        assert "expired" not in response.text.lower()
        assert _set_cookie_header(response, SESSION_COOKIE) is None
        cleared = _set_cookie_header(response, TRUST_COOKIE)
        assert cleared is not None and "max-age=0" in cleared.lower()

    # The locked IP cannot sign in even with valid credentials until 15 minutes pass.
    limiter.reset()
    locked_login = _login_with_options(client, now[0], client_ip="203.0.113.55")
    assert locked_login.status_code == 401

    # Another IP can still sign in normally.
    limiter.reset()
    other_ip_login = _login_with_options(client, now[0], client_ip="203.0.113.56")
    assert other_ip_login.status_code == 303

    with db.catalog_locked() as conn:
        actions = [row[0] for row in conn.execute("SELECT action FROM audit_log").fetchall()]
    assert "login_locked_out" in actions

    # After 15 minutes, lockout clears.
    now[0] += admin_auth.LOCKOUT_SECONDS + 1
    limiter.reset()
    unlocked = _login_with_options(client, now[0], client_ip="203.0.113.55")
    assert unlocked.status_code == 303


def test_trusted_devices_page_remove_sign_out_everywhere_and_csrf(admin_api):  # noqa: F811
    client, db, now, _sent = admin_api

    # Sign in from Device A (Chrome on Android) and Device B (Safari on iPhone).
    login_a = _login_with_options(
        client, now[0], trust_device=True, user_agent=CHROME_ANDROID_UA, client_ip="203.0.113.8"
    )
    trust_a = _cookie_value(login_a, TRUST_COOKIE)
    session_a = _cookie_value(login_a, SESSION_COOKIE)
    assert trust_a and session_a

    now[0] += 30
    client.cookies.clear()
    login_b = _login_with_options(
        client, now[0], trust_device=True, user_agent=SAFARI_IPHONE_UA, client_ip="203.0.113.9"
    )
    trust_b = _cookie_value(login_b, TRUST_COOKIE)
    assert trust_b

    # Open Trusted devices page from Device B.
    devices_page = client.get("/admin/devices")
    assert devices_page.status_code == 200
    assert 'href="/admin/devices" aria-current="page">Trusted devices</a>' in devices_page.text
    assert "Chrome on Android" in devices_page.text
    assert "Safari on iPhone" in devices_page.text
    assert "This device" in devices_page.text
    remove_actions = _device_remove_actions(devices_page.text)
    assert len(remove_actions) == 2

    # CSRF is required for both Remove and Sign out everywhere.
    assert client.post(remove_actions[0], data={"csrf_token": "wrong"}).status_code == 403
    assert client.post("/admin/devices/sign-out-everywhere", data={"csrf_token": "wrong"}).status_code == 403

    # Remove Device A (the non-current device).
    csrf = _csrf(devices_page.text)
    device_a_id = client.app.state.admin_security.trusted_device_id_for_token(trust_a)
    assert device_a_id is not None
    removed = client.post(
        f"/admin/devices/{device_a_id}/remove",
        data={"csrf_token": csrf},
        headers={"CF-Connecting-IP": "203.0.113.9"},
        follow_redirects=False,
    )
    assert removed.status_code == 303
    assert removed.headers["location"] == "/admin/devices"

    # Device A's session and trust are both revoked.
    other = _new_app_client(db, now)
    try:
        assert other.get("/admin", headers={"Cookie": f"{SESSION_COOKIE}={session_a}"}).status_code == 404
        revoked_attempt = other.get(
            "/admin",
            headers={"Cookie": f"{TRUST_COOKIE}={trust_a}", "CF-Connecting-IP": "203.0.113.8"},
        )
        assert revoked_attempt.status_code == 200
        assert "<h1>Sign in</h1>" in revoked_attempt.text
        assert _set_cookie_header(revoked_attempt, SESSION_COOKIE) is None
    finally:
        other.close()

    # Sign out everywhere revokes Device B and returns to sign-in.
    refreshed = client.get("/admin/devices")
    assert "Chrome on Android" not in refreshed.text
    assert "Safari on iPhone" in refreshed.text
    sign_out_all = client.post(
        "/admin/devices/sign-out-everywhere",
        data={"csrf_token": _csrf(refreshed.text)},
        headers={"CF-Connecting-IP": "203.0.113.9"},
        follow_redirects=False,
    )
    assert sign_out_all.status_code == 303
    assert sign_out_all.headers["location"] == "/admin/login"
    assert client.get("/admin").status_code == 404

    client.cookies.clear()
    revoked_b = client.get(
        "/admin",
        headers={"Cookie": f"{TRUST_COOKIE}={trust_b}", "CF-Connecting-IP": "203.0.113.9"},
    )
    assert revoked_b.status_code == 200
    assert "<h1>Sign in</h1>" in revoked_b.text
    assert _set_cookie_header(revoked_b, SESSION_COOKIE) is None

    with db.catalog_locked() as conn:
        actions = [row[0] for row in conn.execute("SELECT action FROM audit_log").fetchall()]
    assert "device_removed" in actions
    assert "signed_out_everywhere" in actions


def test_account_deletion_still_requires_fresh_totp_on_trusted_device(admin_api):  # noqa: F811
    client, db, now, _sent = admin_api
    account, _headers = _register_account(client, db, "trusted-delete-target")

    # Sign in with trust, then resume a fresh session via the trust cookie.
    login = _login_with_options(client, now[0], trust_device=True)
    trust_token = _cookie_value(login, TRUST_COOKIE)
    assert trust_token

    client.cookies.clear()
    now[0] += 30
    resumed = client.get(
        f"/admin/accounts/{account['account_id']}/delete",
        headers={
            "Cookie": f"{TRUST_COOKIE}={trust_token}",
            "CF-Connecting-IP": "203.0.113.8",
            "User-Agent": CHROME_ANDROID_UA,
        },
    )
    assert resumed.status_code == 200
    csrf = _csrf(resumed.text)

    # Wrong TOTP code is rejected even on a trusted device.
    wrong = _submit_account_delete(
        client, account["account_id"], csrf, account["username"], "000000", "Owner support test"
    )
    assert wrong.status_code == 400
    assert db.get_account(account["account_id"])["deleted_at"] is None

    # Fresh TOTP code succeeds.
    fresh = _submit_account_delete(
        client,
        account["account_id"],
        csrf,
        account["username"],
        _totp(TOTP_SECRET, now[0]),
        "Owner support test",
    )
    assert fresh.status_code == 303
    assert db.get_account(account["account_id"])["deleted_at"] is not None
