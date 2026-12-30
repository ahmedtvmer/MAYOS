"""Server-rendered owner admin pages and their separate browser session."""

import asyncio
import csv
import hashlib
import html
import io
import ipaddress
import json
import math
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from service import activity_report as activity_report_service
from service import admin_accounts as admin_accounts_service
from service import account_deletion as account_deletion_service
from service import analytics as analytics_service
from service import coach as coach_service
from service import model_metering as model_metering_service
from service import push_totals as push_totals_service
from service import admin_auth, audit_log, email_sender, password_reset as password_reset_service, periodic_status
from svc import admin_activity as admin_activity_view
from svc import admin_push as admin_push_view
from svc.dependencies import get_db
from svc.html import self_contained_html
from svc.rate_limit import _ip_key, LOGIN_LIMIT, client_ip, client_ip_bucket, limiter

router = APIRouter(prefix="/admin", tags=["admin"])
AccountListQuery = admin_accounts_service.AccountListQuery


@dataclass(frozen=True)
class _AccountsPageView:
    rows: list[dict[str, Any]]
    total: int
    csrf_token: str
    query: AccountListQuery
    deletion_flash: str = ""


@dataclass(frozen=True)
class _InvitesPageView:
    csrf_token: str
    login_alert_failed: bool
    username: str = ""
    error_message: str = ""
    status_code: int = 200


SESSION_COOKIE = "mayos_admin_session"
TRUST_COOKIE = "mayos_admin_trust"
LOGIN_CSRF_COOKIE = "mayos_admin_login_csrf"
LOGIN_FAILURE_MESSAGE = "Invalid username, password, or verification code."
LOGIN_CSRF_MESSAGE = "Please reload the login page and try again."
_ADMIN_ASSET_DIR = Path(__file__).resolve().parents[1] / "static" / "admin"
_ADMIN_ASSET_TYPES = {
    "admin.css": "text/css",
    "Inter-Variable.ttf": "font/ttf",
    "BaiJamjuree-SemiBold.ttf": "font/ttf",
    "BaiJamjuree-Bold.ttf": "font/ttf",
    "mark-red.svg": "image/svg+xml",
    "mark-bright-red.svg": "image/svg+xml",
    "favicon.png": "image/png",
    "apple-touch-icon.png": "image/png",
    "OFL-Inter.txt": "text/plain",
    "OFL-BaiJamjuree.txt": "text/plain",
}
_ADMIN_ASSETS = {
    asset_name: (content_type, (_ADMIN_ASSET_DIR / asset_name).read_bytes())
    for asset_name, content_type in _ADMIN_ASSET_TYPES.items()
}
_ADMIN_ASSET_VERSIONS = {
    asset_name: hashlib.sha256(content).hexdigest()[:12]
    for asset_name, (_, content) in _ADMIN_ASSETS.items()
}
_ADMIN_HOME_SECTIONS = (
    ("Accounts", "/admin/accounts", "Review accounts, plans, and activity."),
    ("Activity", "/admin/activity", "Review visitors, retention, and feature totals."),
    ("Invites", "/admin/invites", "Issue and manage coach invites."),
    ("Usage", "/admin/usage", "Review model usage, limits, and spend."),
    ("Audit log", "/admin/audit", "Review owner actions and sign-ins."),
    ("Monitoring", "/admin/monitoring", "Review service response times and errors."),
)


def not_found_response() -> HTMLResponse:
    return HTMLResponse("Not Found", status_code=404)


def session_token_for_request(request: Request) -> str | None:
    return getattr(request.state, "admin_session_token", None) or request.cookies.get(SESSION_COOKIE)


async def handle_trusted_device_request(
    request: Request,
    call_next: Callable[[Request], Any],
    trust_token: str,
) -> Response:
    security = request.app.state.admin_security
    db = request.app.state.db
    source_ip = _source_ip(request)
    outcome = await asyncio.to_thread(
        security.verify_trusted_device,
        trust_token,
        client_ip_bucket(source_ip or "unavailable"),
    )
    if outcome.status is not admin_auth.TrustVerifyStatus.VALID or outcome.device is None:
        if outcome.status is admin_auth.TrustVerifyStatus.LOCKOUT_STARTED and db is not None:
            await _write_login_audit(db, _owner_actor(security), "login_locked_out", source_ip)
        response = _login_form(security)
        _clear_cookie(response, TRUST_COOKIE)
        return response
    device = outcome.device
    tokens = await asyncio.to_thread(security.create_session, trusted_device_id=device.id)
    actor = _owner_actor(security)
    if db is not None:
        await _write_login_audit(db, actor, "login_trusted_device", source_ip)
    sequence = security.next_login_alert_sequence()
    delivered = await _send_login_alert(request, source_ip, trusted_device_label=device.label)
    security.record_login_alert(sequence, not delivered)
    if not delivered and db is not None:
        await _write_login_audit(db, actor, "login_alert_failed", source_ip)
    if request.url.path == "/admin/login":
        response: Response = RedirectResponse("/admin", status_code=303)
        _clear_cookie(response, LOGIN_CSRF_COOKIE)
    else:
        request.state.admin_session_token = tokens.session_token
        response = await call_next(request)
    _set_admin_cookie(response, SESSION_COOKIE, tokens.session_token, max_age=tokens.max_age)
    return response


@router.api_route("/assets/{asset_name}", methods=["GET", "HEAD"], include_in_schema=False)
async def admin_asset(request: Request, asset_name: str):
    if not request.app.state.admin_security.config.enabled:
        return not_found_response()
    asset = _ADMIN_ASSETS.get(asset_name)
    if asset is None:
        return not_found_response()
    media_type, content = asset
    return Response(
        content=content,
        media_type=media_type,
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.get("/login", response_class=HTMLResponse, include_in_schema=False)
async def admin_login_page(request: Request):
    security = request.app.state.admin_security
    if not security.config.enabled:
        return not_found_response()
    return _login_form(security)


@router.post("/login", response_class=HTMLResponse, include_in_schema=False)
@limiter.limit(LOGIN_LIMIT, key_func=_ip_key)
async def admin_login_submit(request: Request, db: Annotated[Any, Depends(get_db)]):
    security = request.app.state.admin_security
    if not security.config.enabled:
        return not_found_response()
    form = await request.form()
    csrf_token = _form_text(form, "csrf_token")
    if not security.consume_login_csrf(csrf_token, request.cookies.get(LOGIN_CSRF_COOKIE, "")):
        return _login_form(security, LOGIN_CSRF_MESSAGE, 403)
    source_ip = _source_ip(request)
    attempt = admin_auth.AdminLoginAttempt(
        _form_text(form, "username"),
        _form_text(form, "password"),
        _form_text(form, "totp_code"),
        client_ip_bucket(source_ip or "unavailable"),
    )
    result = await asyncio.to_thread(security.verify_login, attempt)
    if result is not admin_auth.AdminLoginResult.SUCCESS:
        if result is admin_auth.AdminLoginResult.REJECTED:
            await _record_failed_login(security, db, source_ip)
        elif result is admin_auth.AdminLoginResult.LOCKOUT_STARTED:
            await _write_login_audit(db, _owner_actor(security), "login_locked_out", source_ip)
        return _login_form(security, LOGIN_FAILURE_MESSAGE, 401)
    sequence = security.next_login_alert_sequence()
    trust_device = _form_text(form, "trust_device") == "1"
    return await _complete_admin_login(request, db, source_ip, sequence, trust_device=trust_device)


async def _record_failed_login(security: admin_auth.AdminSecurity, db: Any, source_ip: str | None) -> None:
    await _write_login_audit(db, _owner_actor(security), "login_failed", source_ip)


async def _complete_admin_login(
    request: Request,
    db: Any,
    source_ip: str | None,
    sequence: int,
    *,
    trust_device: bool = False,
):
    security = request.app.state.admin_security
    actor = _owner_actor(security)
    await _write_login_audit(db, actor, "login", source_ip)
    delivered = await _send_login_alert(request, source_ip)
    security.record_login_alert(sequence, not delivered)
    if not delivered:
        await _write_login_audit(db, actor, "login_alert_failed", source_ip)
    if trust_device:
        device, trust_token = await asyncio.to_thread(
            security.create_trusted_device,
            request.headers.get("user-agent", ""),
        )
        await _write_login_audit(db, actor, "device_trusted", source_ip)
        return _start_session(security, trusted_device_id=device.id, trust_token=trust_token)
    return _start_session(security)


@router.get("", response_class=HTMLResponse, include_in_schema=False)
async def admin_home(request: Request):
    security = request.app.state.admin_security
    session = security.get_session(session_token_for_request(request))
    if session is None:
        return not_found_response()
    health_panel = await asyncio.to_thread(_system_health_panel, request.app.state.db)
    body = (
        _admin_nav(session.csrf_token, security.login_alert_failed, "home")
        + "<main><h1>Owner dashboard</h1>"
        + health_panel
        + _admin_home_sections()
        + "</main>"
    )
    return _document("Owner dashboard", body)


@router.get("/accounts", response_class=HTMLResponse, include_in_schema=False)
async def admin_accounts_list(
    request: Request,
    db: Annotated[Any, Depends(get_db)],
    query: Annotated[AccountListQuery, Query()],
):
    security = request.app.state.admin_security
    session = security.get_session(session_token_for_request(request))
    if session is None:
        return not_found_response()
    rows, total = await asyncio.to_thread(
        admin_accounts_service.list_account_rows,
        db,
        query,
    )
    deletion_flash = request.query_params.get("deleted", "")
    if deletion_flash not in {"1", "pending"}:
        deletion_flash = ""
    body = _admin_nav(session.csrf_token, security.login_alert_failed, "accounts")
    body += _accounts_page(
        _AccountsPageView(
            rows,
            total,
            session.csrf_token,
            query,
            deletion_flash=deletion_flash,
        )
    )
    return _document("Accounts", body)


@router.get("/product-email-contacts.csv", include_in_schema=False)
async def admin_product_email_contacts(request: Request, db: Annotated[Any, Depends(get_db)]):
    security = request.app.state.admin_security
    session = security.get_session(session_token_for_request(request))
    if session is None:
        return not_found_response()
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["email"])
    writer.writerows((_spreadsheet_safe_cell(email),) for email in await asyncio.to_thread(db.list_product_email_contacts))
    return Response(output.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="product-email-contacts.csv"'})


def _spreadsheet_safe_cell(cell: str) -> str:
    return "'" + cell if cell.startswith(("=", "+", "-", "@", "\t", "\r")) else cell


@router.get("/activity", response_class=HTMLResponse, include_in_schema=False)
async def admin_activity_page(
    request: Request,
    db: Annotated[Any, Depends(get_db)],
    period: str = "30",
):
    security = request.app.state.admin_security
    session = security.get_session(session_token_for_request(request))
    if session is None:
        return not_found_response()
    now = _utc_now()
    report = await asyncio.to_thread(activity_report_service.activity_report, db, period, now)
    push_totals = await asyncio.to_thread(push_totals_service.totals_by_type, db, period, now)
    body = _admin_nav(session.csrf_token, security.login_alert_failed, "activity") + admin_activity_view.activity_page(
        report, admin_push_view.push_section(push_totals)
    )
    return _document("Activity", body)


@router.get("/usage", response_class=HTMLResponse, include_in_schema=False)
async def admin_usage_page(request: Request, db: Annotated[Any, Depends(get_db)]):
    security = request.app.state.admin_security
    session = security.get_session(session_token_for_request(request))
    if session is None:
        return not_found_response()
    report = await asyncio.to_thread(model_metering_service.usage_dashboard_report, db, _utc_now())
    off_topic_rows = await asyncio.to_thread(_off_topic_rows, db)
    body = _admin_nav(session.csrf_token, security.login_alert_failed, "usage") + _usage_page(
        report, off_topic_rows
    )
    return _document("Usage and cost", body)


@router.get("/invites", response_class=HTMLResponse, include_in_schema=False)
async def admin_invites_page(request: Request, db: Annotated[Any, Depends(get_db)]):
    security = request.app.state.admin_security
    session = security.get_session(session_token_for_request(request))
    if session is None:
        return not_found_response()
    return await _invites_page_response(
        db,
        _InvitesPageView(session.csrf_token, security.login_alert_failed),
    )


@router.post("/invites", include_in_schema=False)
async def admin_issue_coach_invite_from_invites(request: Request, db: Annotated[Any, Depends(get_db)]):
    security = request.app.state.admin_security
    session_token = session_token_for_request(request)
    session = security.get_session(session_token)
    if session is None:
        return not_found_response()
    form = await request.form()
    if not security.validate_session_csrf(session_token, _form_text(form, "csrf_token")):
        return HTMLResponse("Forbidden", status_code=403)

    username = _form_text(form, "username")
    ttl_minutes = _coach_invite_ttl_minutes(form)
    if ttl_minutes is None:
        return await _invites_page_response(
            db,
            _InvitesPageView(
                session.csrf_token,
                security.login_alert_failed,
                username,
                "Invalid invite lifetime.",
                400,
            ),
        )

    clean_username = db._sanitize_username(username)
    account = await asyncio.to_thread(db.get_active_account_by_username, clean_username)
    if account is None:
        return await _invites_page_response(
            db,
            _InvitesPageView(
                session.csrf_token,
                security.login_alert_failed,
                username,
                "No live account with that username",
                409,
            ),
        )
    if account["is_coach"]:
        return await _invites_page_response(
            db,
            _InvitesPageView(
                session.csrf_token,
                security.login_alert_failed,
                username,
                "Already a coach",
                409,
            ),
        )

    issued = await asyncio.to_thread(
        coach_service.issue_coach_invite,
        db,
        clean_username,
        ttl_minutes=ttl_minutes,
        actor=_owner_actor(security),
        source_ip=_source_ip(request),
        account_id=account["account_id"],
    )
    if not issued["ok"]:
        if issued["code"] == "already_coach":
            error_message, status_code = "Already a coach", 409
        elif issued["code"] == "not_found":
            error_message, status_code = "No live account with that username", 409
        elif issued["code"] == "invalid_ttl":
            error_message, status_code = "Invalid invite lifetime.", 400
        else:
            error_message, status_code = "Unable to issue coach invite.", 409
        return await _invites_page_response(
            db,
            _InvitesPageView(
                session.csrf_token,
                security.login_alert_failed,
                username,
                error_message,
                status_code,
            ),
        )
    metadata = await asyncio.to_thread(admin_accounts_service.account_metadata, db, account)
    issued["email_action"] = _coach_invite_email_availability(metadata)
    return _coach_invite_result_response(
        account, issued, session.csrf_token, security.login_alert_failed
    )


@router.post("/accounts/email", include_in_schema=False)
async def admin_account_email_lookup(request: Request, db: Annotated[Any, Depends(get_db)]):
    security = request.app.state.admin_security
    session_token = session_token_for_request(request)
    if security.get_session(session_token) is None:
        return not_found_response()
    form = await request.form()
    if not security.validate_session_csrf(session_token, _form_text(form, "csrf_token")):
        return HTMLResponse("Forbidden", status_code=403)
    return await _email_lookup_response(db, request, security, _form_text(form, "email"))


@router.get("/accounts/{account_id}", response_class=HTMLResponse, include_in_schema=False)
async def admin_account_detail(
    request: Request,
    account_id: str,
    db: Annotated[Any, Depends(get_db)],
):
    security = request.app.state.admin_security
    session = security.get_session(session_token_for_request(request))
    if session is None:
        return not_found_response()
    account = await asyncio.to_thread(_load_admin_account, db, account_id)
    if account is None:
        return not_found_response()
    body = _admin_nav(session.csrf_token, security.login_alert_failed, "accounts")
    if account["deleted_at"] is not None:
        body += _deleted_account_page(account)
        return _document("Deleted account", body)
    metadata = await asyncio.to_thread(admin_accounts_service.account_metadata, db, account)
    coach_invites = await asyncio.to_thread(_live_coach_invites, db, account["account_id"])
    outcome = request.query_params.get("reset", "")
    if outcome not in {"sent", "send_failed", "no_recovery_email", "unverified"}:
        outcome = ""
    reset_result = {"outcome": outcome}
    coach_email_outcome = request.query_params.get("coach_invite_email", "")
    if coach_email_outcome not in {
        "sent",
        "send_failed",
        "no_recovery_email",
        "unverified",
        "invite_unavailable",
    }:
        coach_email_outcome = ""
    coach_email_result = (
        {"outcome": coach_email_outcome, "masked_email": metadata["recovery_email_masked"]}
        if coach_email_outcome
        else None
    )
    body += _account_detail_page(
        account,
        metadata,
        session.csrf_token,
        reset_result,
        coach_invites,
        coach_email_result,
    )
    return _document(f"Account · {account['username']}", body)


@router.get("/accounts/{account_id}/data", response_class=HTMLResponse, include_in_schema=False)
async def admin_account_data(
    request: Request,
    account_id: str,
    db: Annotated[Any, Depends(get_db)],
):
    """Read-only Training ledger and chat for one Account; every open is audited (#880)."""
    security = request.app.state.admin_security
    session = security.get_session(session_token_for_request(request))
    if session is None:
        return not_found_response()
    account = await asyncio.to_thread(_load_admin_account, db, account_id)
    if account is None or account["deleted_at"] is not None:
        return not_found_response()
    # Audit first: when the record can't be written, the data isn't shown.
    await _write_admin_audit(
        db,
        audit_log.AuditEvent(
            actor=_owner_actor(security),
            action="account_data_viewed",
            target_account_id=account["account_id"],
            source_ip=_source_ip(request),
        ),
    )
    snapshot = await asyncio.to_thread(admin_accounts_service.player_data_snapshot, db, account)
    body = _admin_nav(session.csrf_token, security.login_alert_failed, "accounts")
    body += _account_data_page(account, snapshot)
    return _document(f"Data · {account['username']}", body)


@router.post("/accounts/{account_id}/analytics-off", include_in_schema=False)
async def admin_account_analytics_off(
    request: Request, account_id: str, db: Annotated[Any, Depends(get_db)]
):
    form = await request.form()
    access = await _admin_account_action_access(request, account_id, db, form)
    if isinstance(access, Response):
        return access
    if _form_text(form, "confirmation") != "turn_off":
        return HTMLResponse("Confirm the analytics objection before continuing.", status_code=400)
    changed = await asyncio.to_thread(
        admin_accounts_service.turn_off_analytics,
        db,
        account_id,
        _owner_actor(request.app.state.admin_security),
        _source_ip(request),
    )
    if changed is None:
        return not_found_response()
    return RedirectResponse(f"/admin/accounts/{account_id}", status_code=303)


@router.post("/accounts/{account_id}/activity-counting", include_in_schema=False)
async def admin_account_activity_counting(
    request: Request, account_id: str, db: Annotated[Any, Depends(get_db)]
):
    form = await request.form()
    access = await _admin_account_action_access(request, account_id, db, form)
    if isinstance(access, Response):
        return access
    excluded_raw = _form_text(form, "excluded")
    if excluded_raw not in {"0", "1"}:
        return HTMLResponse("Invalid activity counting choice.", status_code=400)
    changed = await asyncio.to_thread(
        admin_accounts_service.set_activity_counting,
        db,
        account_id,
        excluded_raw == "1",
        _owner_actor(request.app.state.admin_security),
        _source_ip(request),
    )
    if changed is None:
        return not_found_response()
    return RedirectResponse(f"/admin/accounts/{account_id}", status_code=303)


@router.get("/accounts/{account_id}/delete", response_class=HTMLResponse, include_in_schema=False)
async def admin_account_delete_confirmation(
    request: Request,
    account_id: str,
    db: Annotated[Any, Depends(get_db)],
):
    security = request.app.state.admin_security
    session = security.get_session(session_token_for_request(request))
    if session is None:
        return not_found_response()
    account = await asyncio.to_thread(_load_admin_account, db, account_id)
    if account is None or account["deleted_at"] is not None:
        return not_found_response()
    assignments = await asyncio.to_thread(db.active_assignment_summary, account_id)
    body = _admin_nav(session.csrf_token, security.login_alert_failed, "accounts")
    body += _account_delete_confirmation_page(
        account,
        session.csrf_token,
        assignments["as_coach"] if account["is_coach"] else 0,
    )
    return _document(f"Delete account · {account['username']}", body)


@router.post("/accounts/{account_id}/delete", include_in_schema=False)
async def admin_account_delete_submit(
    request: Request,
    account_id: str,
    db: Annotated[Any, Depends(get_db)],
):
    security = request.app.state.admin_security
    form = await request.form()
    access = await _admin_account_action_access(request, account_id, db, form)
    if isinstance(access, Response):
        return access
    session, account = access
    deletion_request = account_deletion_service.OwnerDeleteRequest(
        account_id=account_id,
        actor=_owner_actor(security),
        reason=_form_text(form, "reason"),
        source_ip=_source_ip(request),
        username_confirmation=_form_text(form, "username_confirmation"),
        totp_code=_form_text(form, "totp_code"),
    )
    source_ip = deletion_request.source_ip

    def verify_step_up(code: str) -> account_deletion_service.StepUpResult:
        result = security.verify_step_up_totp(code, client_ip_bucket(source_ip or "unavailable"))
        return account_deletion_service.StepUpResult(result.value)

    outcome = await asyncio.to_thread(
        account_deletion_service.owner_delete_account,
        db,
        deletion_request,
        verify_step_up,
        client=analytics_service.client_context(request),
    )
    if outcome["outcome"] == "not_found":
        return not_found_response()
    if outcome["outcome"] == "deleted":
        return RedirectResponse("/admin/accounts?deleted=1", status_code=303)
    if outcome["outcome"] == "pending":
        return RedirectResponse("/admin/accounts?deleted=pending", status_code=303)

    assignments = await asyncio.to_thread(db.active_assignment_summary, account_id)
    body = _admin_nav(session.csrf_token, security.login_alert_failed, "accounts")
    body += _account_delete_confirmation_page(
        account,
        session.csrf_token,
        assignments["as_coach"] if account["is_coach"] else 0,
        error=outcome["error"],
    )
    response = _document(f"Delete account · {account['username']}", body)
    response.status_code = 400
    return response


def _load_admin_account(db: Any, account_id: str) -> dict[str, Any] | None:
    if re.fullmatch(r"[0-9a-f]{32}", account_id, re.IGNORECASE) is None:
        return None
    account = db.get_account(account_id)
    if account is None or (account["deleted_at"] is None and not db.is_live_account(account)):
        return None
    return account


def _live_coach_invites(db: Any, account_id: str) -> list[dict[str, Any]]:
    invites = coach_service.list_coach_invites(db, account_id)
    return [invite for invite in invites if invite["status"] == "live"]


def _coach_invite_email_availability(metadata: dict[str, Any]) -> dict[str, str | bool]:
    masked_email = metadata["recovery_email_masked"]
    if masked_email == "Not set":
        return {"available": False, "reason": "missing", "masked_email": masked_email}
    if not metadata["recovery_email_verified"]:
        return {"available": False, "reason": "unverified", "masked_email": masked_email}
    return {"available": True, "reason": "", "masked_email": masked_email}


@router.post("/accounts/{account_id}/reset-email", include_in_schema=False)
async def admin_account_reset_email(request: Request, account_id: str, db: Annotated[Any, Depends(get_db)]):
    security = request.app.state.admin_security
    access = await _admin_account_action_access(request, account_id, db)
    if isinstance(access, Response):
        return access
    outcome = await asyncio.to_thread(
        password_reset_service.owner_send_reset_email,
        db,
        account_id,
        _owner_actor(security),
        _source_ip(request),
    )
    if outcome["outcome"] == "not_found":
        return not_found_response()
    return RedirectResponse(f"/admin/accounts/{account_id}?reset={outcome['outcome']}", status_code=303)


@router.post("/accounts/{account_id}/reset-link", include_in_schema=False)
async def admin_account_reset_link(request: Request, account_id: str, db: Annotated[Any, Depends(get_db)]):
    security = request.app.state.admin_security
    access = await _admin_account_action_access(request, account_id, db)
    if isinstance(access, Response):
        return access
    session, account = access
    outcome = await asyncio.to_thread(
        password_reset_service.owner_issue_reset_link,
        db,
        account_id,
        _owner_actor(security),
        _source_ip(request),
    )
    if outcome["outcome"] == "not_found":
        return not_found_response()
    metadata = await asyncio.to_thread(admin_accounts_service.account_metadata, db, account)
    coach_invites = await asyncio.to_thread(_live_coach_invites, db, account_id)
    body = _admin_nav(session.csrf_token, security.login_alert_failed, "accounts")
    body += _account_detail_page(account, metadata, session.csrf_token, outcome, coach_invites)
    response = _document(f"Account · {account['username']}", body)
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post("/accounts/{account_id}/coach-invites", include_in_schema=False)
async def admin_issue_coach_invite(request: Request, account_id: str, db: Annotated[Any, Depends(get_db)]):
    security = request.app.state.admin_security
    form = await request.form()
    access = await _admin_account_action_access(request, account_id, db, form)
    if isinstance(access, Response):
        return access
    session, account = access
    ttl_minutes = _coach_invite_ttl_minutes(form)
    if ttl_minutes is None:
        return HTMLResponse("Invalid invite lifetime.", status_code=400)
    issued = await asyncio.to_thread(
        coach_service.issue_coach_invite,
        db,
        account["username"],
        ttl_minutes=ttl_minutes,
        actor=_owner_actor(security),
        source_ip=_source_ip(request),
        account_id=account_id,
    )
    if not issued["ok"]:
        if issued["code"] == "not_found":
            status_code = 409
        elif issued["code"] == "already_coach":
            status_code = 409
        elif issued["code"] == "invalid_ttl":
            status_code = 400
        else:
            status_code = 409
        return HTMLResponse(html.escape(issued["error"]), status_code=status_code)
    metadata = await asyncio.to_thread(admin_accounts_service.account_metadata, db, account)
    issued["email_action"] = _coach_invite_email_availability(metadata)
    return _coach_invite_result_response(
        account, issued, session.csrf_token, security.login_alert_failed
    )


@router.post("/accounts/{account_id}/coach-invites/email", include_in_schema=False)
async def admin_email_coach_invite(request: Request, account_id: str, db: Annotated[Any, Depends(get_db)]):
    form = await request.form()
    access = await _admin_account_action_access(request, account_id, db, form)
    if isinstance(access, Response):
        return access
    _, account = access
    outcome = await asyncio.to_thread(
        coach_service.owner_send_coach_invite_email,
        db,
        coach_service.OwnerCoachInviteEmailRequest(
            account_id=account_id,
            raw_code=_form_text(form, "coach_invite_code"),
            actor=_owner_actor(request.app.state.admin_security),
            source_ip=_source_ip(request),
        ),
    )
    if outcome["outcome"] == "not_found":
        return not_found_response()
    return RedirectResponse(
        f"/admin/accounts/{account['account_id']}?coach_invite_email={outcome['outcome']}",
        status_code=303,
    )


@router.post("/invites/{invite_id}/revoke", include_in_schema=False)
async def admin_revoke_coach_invite(request: Request, invite_id: str, db: Annotated[Any, Depends(get_db)]):
    security = request.app.state.admin_security
    session_token = session_token_for_request(request)
    session = security.get_session(session_token)
    if session is None:
        return not_found_response()
    form = await request.form()
    if not security.validate_session_csrf(session_token, _form_text(form, "csrf_token")):
        return HTMLResponse("Forbidden", status_code=403)
    revoked = await asyncio.to_thread(
        coach_service.revoke_coach_invite,
        db,
        invite_id,
        _owner_actor(security),
        _source_ip(request),
    )
    if not revoked["ok"]:
        return HTMLResponse(html.escape(revoked["error"]), status_code=409)
    return RedirectResponse("/admin/invites", status_code=303)


async def _admin_account_action_access(
    request: Request,
    account_id: str,
    db: Any,
    form: Any = None,
) -> tuple[admin_auth.AdminSession, dict[str, Any]] | Response:
    security = request.app.state.admin_security
    session_token = session_token_for_request(request)
    session = security.get_session(session_token)
    if session is None:
        return not_found_response()
    submitted_form = form if form is not None else await request.form()
    if not security.validate_session_csrf(session_token, _form_text(submitted_form, "csrf_token")):
        return HTMLResponse("Forbidden", status_code=403)
    account = await asyncio.to_thread(_load_admin_account, db, account_id)
    if account is None or account["deleted_at"] is not None:
        return not_found_response()
    return session, account


async def _email_lookup_response(
    db: Any,
    request: Request,
    security: admin_auth.AdminSecurity,
    email: str,
) -> RedirectResponse:
    account = await asyncio.to_thread(admin_accounts_service.find_by_any_email, db, email)
    await _write_admin_audit(
        db,
        audit_log.AuditEvent(
            actor=_owner_actor(security),
            action="account_lookup_by_email",
            target_account_id=account["account_id"] if account else None,
            source_ip=_source_ip(request),
        ),
    )
    destination = f"/admin/accounts/{account['account_id']}" if account else "/admin/accounts?lookup=not_found"
    return RedirectResponse(destination, status_code=303)


def _audit_query(
    action: Annotated[str, Query(max_length=64)] = "",
    account_id: Annotated[str, Query(max_length=128)] = "",
    page: Annotated[int, Query(ge=1, le=10000)] = 1,
) -> audit_log.AuditQuery:
    return audit_log.AuditQuery(action.strip() or None, account_id.strip() or None, page)


@router.get("/audit", response_class=HTMLResponse, include_in_schema=False)
async def admin_audit_viewer(
    request: Request,
    db: Annotated[Any, Depends(get_db)],
    query: Annotated[audit_log.AuditQuery, Depends(_audit_query)],
):
    security = request.app.state.admin_security
    session = security.get_session(session_token_for_request(request))
    if session is None:
        return not_found_response()
    entries, total = await asyncio.to_thread(audit_log.list_audit_entries, db, query)
    body = _admin_nav(session.csrf_token, security.login_alert_failed, "audit")
    body += _audit_page(entries, total, query)
    return _document("Audit log", body)


@router.get("/devices", response_class=HTMLResponse, include_in_schema=False)
async def admin_devices_page(request: Request):
    security = request.app.state.admin_security
    session = security.get_session(session_token_for_request(request))
    if session is None:
        return not_found_response()
    devices = await asyncio.to_thread(security.list_trusted_devices)
    current_device_id = session.trusted_device_id or await asyncio.to_thread(
        security.trusted_device_id_for_token,
        request.cookies.get(TRUST_COOKIE),
    )
    body = _admin_nav(session.csrf_token, security.login_alert_failed, "devices")
    body += _devices_page(devices, current_device_id, session.csrf_token)
    return _document("Trusted devices", body)


@router.post("/devices/sign-out-everywhere", include_in_schema=False)
async def admin_sign_out_everywhere(request: Request, db: Annotated[Any, Depends(get_db)]):
    security = request.app.state.admin_security
    session_token = session_token_for_request(request)
    if security.get_session(session_token) is None:
        return not_found_response()
    form = await request.form()
    if not security.validate_session_csrf(session_token, _form_text(form, "csrf_token")):
        return HTMLResponse("Forbidden", status_code=403)
    await asyncio.to_thread(security.revoke_all_sessions_and_devices)
    await _write_login_audit(db, _owner_actor(security), "signed_out_everywhere", _source_ip(request))
    response = RedirectResponse("/admin/login", status_code=303)
    _clear_cookie(response, SESSION_COOKIE)
    _clear_cookie(response, LOGIN_CSRF_COOKIE)
    _clear_cookie(response, TRUST_COOKIE)
    return response


@router.post("/devices/{device_id}/remove", include_in_schema=False)
async def admin_remove_trusted_device(
    request: Request,
    device_id: str,
    db: Annotated[Any, Depends(get_db)],
):
    security = request.app.state.admin_security
    session_token = session_token_for_request(request)
    session = security.get_session(session_token)
    if session is None:
        return not_found_response()
    form = await request.form()
    if not security.validate_session_csrf(session_token, _form_text(form, "csrf_token")):
        return HTMLResponse("Forbidden", status_code=403)
    current_trust_id = await asyncio.to_thread(
        security.trusted_device_id_for_token,
        request.cookies.get(TRUST_COOKIE),
    )
    removed = await asyncio.to_thread(security.revoke_trusted_device, device_id)
    if removed:
        await _write_login_audit(db, _owner_actor(security), "device_removed", _source_ip(request))
    if session.trusted_device_id == device_id or current_trust_id == device_id:
        response = RedirectResponse("/admin/login", status_code=303)
        _clear_cookie(response, SESSION_COOKIE)
        _clear_cookie(response, LOGIN_CSRF_COOKIE)
        _clear_cookie(response, TRUST_COOKIE)
        return response
    return RedirectResponse("/admin/devices", status_code=303)


@router.post("/logout", include_in_schema=False)
async def admin_logout(request: Request, db: Annotated[Any, Depends(get_db)]):
    security = request.app.state.admin_security
    session_token = session_token_for_request(request)
    session = security.get_session(session_token)
    if session is None:
        return not_found_response()
    form = await request.form()
    if not security.validate_session_csrf(session_token, _form_text(form, "csrf_token")):
        return HTMLResponse("Forbidden", status_code=403)
    await _write_login_audit(db, _owner_actor(security), "logout", _source_ip(request))
    security.logout(session_token)
    if session.trusted_device_id is not None:
        await asyncio.to_thread(security.revoke_trusted_device, session.trusted_device_id)
    trust_cookie = request.cookies.get(TRUST_COOKIE)
    if trust_cookie:
        await asyncio.to_thread(security.revoke_trusted_device_by_token, trust_cookie)
    response = RedirectResponse("/admin/login", status_code=303)
    _clear_cookie(response, SESSION_COOKIE)
    _clear_cookie(response, LOGIN_CSRF_COOKIE)
    _clear_cookie(response, TRUST_COOKIE)
    return response


def _login_form(security: admin_auth.AdminSecurity, message: str = "", status_code: int = 200) -> HTMLResponse:
    csrf_token = security.issue_login_csrf()
    body = _login_form_markup(csrf_token, message, security.login_alert_failed)
    response = _document("Owner login", body, page_class="login-page")
    response.status_code = status_code
    _set_admin_cookie(response, LOGIN_CSRF_COOKIE, csrf_token, max_age=admin_auth.LOGIN_CSRF_SECONDS)
    return response


def _login_form_markup(csrf_token: str, message: str, alert_failed: bool) -> str:
    escaped_message = f'<p class="alert" role="alert">{html.escape(message)}</p>' if message else ""
    return (
        '<main class="login-card">'
        + _brand_lockup()
        + _alert_banner(alert_failed)
        + '<p class="login-intro">Owner access</p><h1>Sign in</h1>'
        f"{escaped_message}<form method=\"post\" action=\"/admin/login\">"
        f'<input type="hidden" name="csrf_token" value="{html.escape(csrf_token, quote=True)}">'
        '<label for="username">Username</label><input id="username" name="username" '
        'autocomplete="username" maxlength="64" required>'
        '<label for="password">Password</label><input id="password" name="password" '
        'type="password" autocomplete="current-password" maxlength="128" required>'
        '<label for="totp_code">Verification code</label><input id="totp_code" name="totp_code" '
        'inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]{6}" maxlength="6" required>'
        '<label><input type="checkbox" name="trust_device" value="1"> Trust this device for 30 days</label>'
        '<button type="submit">Sign in</button></form></main>'
    )


def _start_session(
    security: admin_auth.AdminSecurity,
    *,
    trusted_device_id: str | None = None,
    trust_token: str | None = None,
) -> RedirectResponse:
    tokens = security.create_session(trusted_device_id=trusted_device_id)
    response = RedirectResponse("/admin", status_code=303)
    _set_admin_cookie(response, SESSION_COOKIE, tokens.session_token, max_age=tokens.max_age)
    if trust_token is not None:
        _set_admin_cookie(response, TRUST_COOKIE, trust_token, max_age=admin_auth.TRUSTED_DEVICE_SECONDS)
    _clear_cookie(response, LOGIN_CSRF_COOKIE)
    return response


def _clear_cookie(response: Response, name: str) -> None:
    _set_admin_cookie(response, name, "", max_age=0)


def _set_admin_cookie(response: Response, name: str, value: str, *, max_age: int) -> None:
    response.set_cookie(
        name,
        value,
        max_age=max_age,
        path="/admin",
        secure=True,
        httponly=True,
        samesite="strict",
    )


def _document(title: str, body: str, *, page_class: str = "") -> HTMLResponse:
    body_class = f' class="{html.escape(page_class, quote=True)}"' if page_class else ""
    page = (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        + _document_head(title)
        + f"</head><body{body_class}>{body}</body></html>"
    )
    response = self_contained_html(
        page,
        cache_control="no-store",
        style_src="self",
        form_action="self",
        img_src="self",
        font_src="self",
    )
    return response


def _document_head(title: str) -> str:
    return (
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="robots" content="noindex">'
        f'<link rel="icon" type="image/png" href="{_asset_url("favicon.png")}">'
        f'<link rel="apple-touch-icon" href="{_asset_url("apple-touch-icon.png")}">'
        f'<link rel="stylesheet" href="{_asset_url("admin.css")}">'
        f"<title>{html.escape(title)}</title>"
    )


def _asset_url(asset_name: str) -> str:
    return f"/admin/assets/{asset_name}?v={_ADMIN_ASSET_VERSIONS[asset_name]}"


def _brand_lockup() -> str:
    return (
        '<div class="brand-lockup" role="img" aria-label="MAYOS">'
        "<picture>"
        f'<source media="(prefers-color-scheme: dark)" srcset="{_asset_url("mark-bright-red.svg")}">'
        f'<img src="{_asset_url("mark-red.svg")}" alt="">'
        '</picture><span class="brand-wordmark" aria-hidden="true">MAYOS</span></div>'
    )


def _admin_nav(csrf_token: str, alert_failed: bool, active_page: str) -> str:
    brand_current = ' aria-current="page"' if active_page == "home" else ""
    nav = (
        '<nav class="admin-nav"><div class="admin-nav-main">'
        f'<a class="brand-link" href="/admin" aria-label="MAYOS owner dashboard"{brand_current}>'
        + _brand_lockup()
        + '</a><div class="admin-nav-links">'
        + _admin_nav_link("Accounts", "/admin/accounts", "accounts", active_page)
        + _admin_nav_link("Activity", "/admin/activity", "activity", active_page)
        + _admin_nav_link("Invites", "/admin/invites", "invites", active_page)
        + _admin_nav_link("Usage", "/admin/usage", "usage", active_page)
        + _admin_nav_link("Monitoring", "/admin/monitoring", "monitoring", active_page)
        + _admin_nav_link("Audit log", "/admin/audit", "audit", active_page)
        + _admin_nav_link("Trusted devices", "/admin/devices", "devices", active_page)
        + '</div></div><form method="post" action="/admin/logout">'
        f'<input type="hidden" name="csrf_token" value="{html.escape(csrf_token, quote=True)}">'
        '<button type="submit">Log out</button></form></nav>'
    )
    return _alert_banner(alert_failed) + nav


def _admin_nav_link(label: str, href: str, page: str, active_page: str) -> str:
    current = ' aria-current="page"' if page == active_page else ""
    return f'<a class="nav-link" href="{href}"{current}>{html.escape(label)}</a>'


def _admin_home_sections() -> str:
    cards = "".join(
        f'<a class="dashboard-card" href="{href}">'
        f"<h2>{html.escape(title)}</h2><p>{html.escape(description)}</p></a>"
        for title, href, description in _ADMIN_HOME_SECTIONS
    )
    return f'<section class="dashboard-grid" aria-label="Owner dashboard sections">{cards}</section>'


def _invites_page(invites: list[dict[str, Any]], view: _InvitesPageView) -> str:
    live = [invite for invite in invites if invite["status"] == "live"]
    recent = [invite for invite in invites if invite["status"] != "live"]
    live_rows = "".join(_invite_live_row(invite, view.csrf_token) for invite in live)
    recent_rows = "".join(_invite_recent_row(invite) for invite in recent)
    live_table = _invite_table(("Account", "Mode", "Expiry", "Action"), live_rows, "No live invites.")
    recent_table = _invite_table(
        ("Account", "Mode", "Status", "Time"),
        recent_rows,
        "No used, expired, or revoked invites in the last 30 days.",
    )
    return (
        '<main><h1>Coach invites</h1>'
        + _coach_invite_request_form(view)
        + '<section class="health-panel">'
        "<h2>Live invites</h2>" + live_table + "</section>"
        '<section class="health-panel"><h2>Recent invites</h2>' + recent_table + "</section></main>"
    )


async def _invites_page_response(db: Any, view: _InvitesPageView) -> HTMLResponse:
    invites = await asyncio.to_thread(coach_service.list_coach_invites, db)
    body = _admin_nav(view.csrf_token, view.login_alert_failed, "invites")
    body += _invites_page(invites, view)
    response = _document("Coach invites", body)
    response.status_code = view.status_code
    return response


def _coach_invite_request_form(view: _InvitesPageView) -> str:
    error = (
        f'<p class="alert" role="alert">{html.escape(view.error_message)}</p>'
        if view.error_message
        else ""
    )
    return (
        '<section class="health-panel"><h2>Issue coach invite</h2>'
        + error
        + '<form method="post" action="/admin/invites">'
        f'<input type="hidden" name="csrf_token" value="{html.escape(view.csrf_token, quote=True)}">'
        '<label for="coach_invite_username">Username</label>'
        f'<input id="coach_invite_username" name="username" autocomplete="off" required '
        f'value="{html.escape(view.username, quote=True)}">'
        '<label for="coach_invite_lifetime">Invite lifetime</label>'
        f'<select id="coach_invite_lifetime" name="ttl_minutes">{_coach_invite_lifetime_options()}</select>'
        '<button type="submit">Issue coach invite</button></form></section>'
    )


def _coach_invite_result_response(
    account: dict[str, Any],
    issued: dict[str, Any],
    csrf_token: str,
    login_alert_failed: bool,
) -> HTMLResponse:
    account_id = html.escape(account["account_id"], quote=True)
    username = html.escape(account["username"])
    body = _admin_nav(csrf_token, login_alert_failed, "invites") + (
        '<main><h1>Coach invite issued</h1><section class="health-panel">'
        + _issued_coach_invite(issued)
        + _coach_invite_email_action(account_id, issued, csrf_token)
        + f'<p><a href="/admin/accounts/{account_id}">Back to account: {username}</a></p>'
        '<p><a href="/admin/invites">Back to Invites</a></p>'
        "</section></main>"
    )
    response = _document("Coach invite issued", body)
    response.headers["Cache-Control"] = "no-store"
    return response


def _coach_invite_email_action(account_id: str, issued: dict[str, Any], csrf_token: str) -> str:
    availability = issued["email_action"]
    if availability["available"]:
        return (
            f'<form method="post" action="/admin/accounts/{account_id}/coach-invites/email">'
            f'<input type="hidden" name="csrf_token" value="{html.escape(csrf_token, quote=True)}">'
            '<input type="hidden" name="coach_invite_code" '
            f'value="{html.escape(str(issued["token"]), quote=True)}">'
            f'<button type="submit">Send by email to {html.escape(availability["masked_email"])}</button>'
            "</form>"
        )
    if availability["reason"] == "unverified":
        return (
            f'<p class="note">The recovery email {html.escape(availability["masked_email"])} '
            "is unverified; email delivery is unavailable.</p>"
        )
    return '<p class="note">This account has no recovery email; email delivery is unavailable.</p>'


def _invite_table(headers: tuple[str, ...], rows: str, empty: str) -> str:
    if not rows:
        return f'<p class="note">{html.escape(empty)}</p>'
    heading = "".join(f"<th>{html.escape(label)}</th>" for label in headers)
    return (
        '<div class="table-scroll"><table class="usage-table"><thead><tr>'
        f"{heading}</tr></thead><tbody>{rows}</tbody></table></div>"
    )


def _invite_live_row(invite: dict[str, Any], csrf_token: str) -> str:
    account = _invite_account_link(invite)
    expiry = _invite_time(invite["expires_at"])
    invite_id = html.escape(invite["token_hash"], quote=True)
    revoke_form = (
        f'<form method="post" action="/admin/invites/{invite_id}/revoke">'
        f'<input type="hidden" name="csrf_token" value="{html.escape(csrf_token, quote=True)}">'
        '<button type="submit">Revoke</button></form>'
    )
    return (
        f"<tr><td>{account}</td><td>{html.escape(invite['mode'])}</td>"
        f"<td>{expiry}</td><td>{revoke_form}</td></tr>"
    )


def _invite_recent_row(invite: dict[str, Any]) -> str:
    account = _invite_account_link(invite)
    timestamp = _invite_time(invite["status_at"])
    return (
        f"<tr><td>{account}</td><td>{html.escape(invite['mode'])}</td>"
        f"<td>{html.escape(invite['status'].capitalize())}</td><td>{timestamp}</td></tr>"
    )


def _invite_account_link(invite: dict[str, Any]) -> str:
    username = html.escape(str(invite["username"] or "Deleted account"))
    account_id = html.escape(invite["account_id"], quote=True)
    return f'<a href="/admin/accounts/{account_id}">{username}</a>'


def _invite_time(timestamp: str) -> str:
    instant = datetime.fromisoformat(timestamp).astimezone(UTC)
    display = instant.strftime("%Y-%m-%d %H:%M UTC")
    now = _utc_now()
    seconds = int(abs((instant - now).total_seconds()))
    amount, unit = _relative_time_unit(seconds)
    phrase = f"in {amount} {unit}" if instant >= now else f"{amount} {unit} ago"
    return f'<time datetime="{html.escape(instant.isoformat(), quote=True)}">{display} · {phrase}</time>'


def _relative_time_unit(seconds: int) -> tuple[int, str]:
    for interval, label in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= interval:
            amount = max(1, seconds // interval)
            return amount, label if amount == 1 else f"{label}s"
    return seconds, "seconds" if seconds != 1 else "second"


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _usage_page(report: dict[str, Any], off_topic_rows: list[dict[str, Any]] | None = None) -> str:
    empty_note = '<p class="note">No usage recorded yet.</p>' if not report["has_usage"] else ""
    return (
        '<main class="usage-page"><h1>Usage and cost</h1>'
        + empty_note
        + _spend_alert_panel(report["spend_alert"])
        + _limit_hits_panel(report["limit_hits"])
        + _off_topic_panel(off_topic_rows or [])
        + '<h2>Model usage totals</h2><div class="usage-period-grid">'
        + "".join(_usage_period_panel(period) for period in report["periods"])
        + "</div>"
        + _top_usage_accounts_panel(report["top_accounts"])
        + "</main>"
    )


def _spend_alert_panel(spend: dict[str, Any]) -> str:
    threshold = float(spend["threshold_usd"])
    actual = float(spend["actual_usd"])
    projected = float(spend["projected_usd"])
    progress_fill = min(max(projected, 0.0), threshold)
    threshold_ratio = projected / threshold * 100
    alert = spend["alert"]
    alert_state = _spend_alert_state(alert)
    fired = bool(alert and alert.get("fired_at"))
    notified = bool(alert and alert.get("notified_at"))
    return (
        '<section class="health-panel usage-panel" data-spend-alert '
        f'data-actual-usd="{actual:.2f}" data-projected-usd="{projected:.2f}" '
        f'data-alert-fired="{str(fired).lower()}" data-alert-notified="{str(notified).lower()}">'
        '<h2>Monthly spend alert</h2>'
        f'<p>Actual: {_usd(actual)} · Projected: {_usd(spend["projected_usd"])} · '
        f'Threshold: {_usd(threshold)} (MODEL_SPEND_ALERT_USD)</p>'
        f'<meter class="usage-progress" min="0" max="{threshold:.2f}" value="{progress_fill:.2f}" '
        'aria-label="Projected monthly spend against monthly alert threshold">'
        f'{_usd(projected)} of {_usd(threshold)}</meter>'
        f'<p>Projected spend is {threshold_ratio:.1f}% of the threshold. Monthly alert: {alert_state}</p></section>'
    )


def _spend_alert_state(alert: dict[str, Any] | None) -> str:
    if alert is None:
        return "Not fired"
    if alert.get("notified_at"):
        notified_at = html.escape(str(alert["notified_at"]))
        return f"Fired and notified at {notified_at}"
    fired_at = html.escape(str(alert.get("fired_at") or ""))
    return f"Fired at {fired_at}; notification pending"


def _limit_hits_panel(counts: dict[str, Any]) -> str:
    rows = counts["top_accounts"]
    account_rows = "".join(_limit_hit_row(row) for row in rows)
    table = _limit_hits_table(account_rows) if rows else '<p>No limit hits recorded this month.</p>'
    return (
        '<section class="health-panel usage-panel" data-limit-hits><h2>Limit hits this UTC month</h2>'
        f'<p>Daily token cap: {counts["daily_tokens"]:,} · Rate limit: {counts["rate"]:,}</p>'
        f'{table}</section>'
    )


def _off_topic_rows(db: Any) -> list[dict[str, Any]]:
    """Off-topic chat counts per lifter (#950), with the account name."""
    rows = []
    for row in db.off_topic_summary():
        account = db.get_account(row["account_id"]) or {}
        rows.append({**row, "username": account.get("username"), "deleted": not account})
    return rows


def _off_topic_panel(rows: list[dict[str, Any]]) -> str:
    """Counts only, never message text. Paused: 5 or more in the latest day (#950)."""
    from service.off_topic import PAUSE_AT

    if not rows:
        table = "<p>No off-topic chat messages in the last 7 days.</p>"
    else:
        body = "".join(
            f"<tr><td>{_usage_account_link(row)}</td><td>{row['recent_day']:,}</td>"
            f"<td>{row['week']:,}</td><td>{'Paused' if row['recent_day'] >= PAUSE_AT else ''}</td></tr>"
            for row in rows
        )
        table = (
            '<div class="table-scroll"><table class="usage-table"><thead><tr><th>Account</th>'
            "<th>Latest day (last 24 h)</th><th>Last 7 days</th><th>Chat</th></tr></thead>"
            f"<tbody>{body}</tbody></table></div>"
        )
    return (
        '<section class="health-panel usage-panel" data-off-topic><h2>Off-topic chat</h2>'
        f"<p>A warning at 3 off-topic messages in a lifter's local day; chat pauses at {PAUSE_AT}.</p>"
        f"{table}</section>"
    )


def _limit_hits_table(rows: str) -> str:
    return (
        '<div class="table-scroll"><table class="usage-table"><thead><tr><th>Account</th>'
        '<th>Daily-cap hits</th><th>Rate-limit hits</th><th>Total hits</th></tr></thead>'
        f'<tbody>{rows}</tbody></table></div>'
    )


def _limit_hit_row(row: dict[str, Any]) -> str:
    total = row["rate"] + row["daily_tokens"]
    account = _usage_account_link(row)
    return (
        f"<tr><td>{account}</td><td>{row['daily_tokens']:,}</td>"
        f"<td>{row['rate']:,}</td><td>{total:,}</td></tr>"
    )


def _usage_period_panel(period: dict[str, Any]) -> str:
    report = period["report"]
    return (
        f'<section class="health-panel usage-panel" data-period="{html.escape(period["key"], quote=True)}">'
        f'<h2>{html.escape(period["label"])}</h2>{_usage_totals(report)}'
        '<h3>By model (all usage)</h3>'
        f'{_usage_breakdown_table(period["by_model"], (("model", "Model"),), "model")}'
        '<h3>By role (all usage)</h3>'
        f'{_usage_breakdown_table(period["by_role"], (("role", "Role"),), "role")}'
        '<h3>Unattributed usage</h3><p>Calls without an account id, shown separately.</p>'
        f'{_usage_breakdown_table(period["unattributed"], (("role", "Role"), ("model", "Model")), "unattributed")}'
        '</section>'
    )


def _usage_totals(report: dict[str, Any]) -> str:
    return (
        '<dl class="usage-totals">'
        + _usage_metric("calls", "Model calls", report["total_requests"])
        + _usage_metric("input-tokens", "Input tokens", report["total_input_tokens"])
        + _usage_metric("output-tokens", "Output tokens", report["total_output_tokens"])
        + _usage_metric("cost", "Cost", _usd(report["total_cost_usd"]))
        + "</dl>"
    )


def _usage_metric(metric_key: str, metric_label: str, metric_value: Any) -> str:
    metric_text = f"{metric_value:,}" if isinstance(metric_value, int) else str(metric_value)
    return (
        f'<div data-metric="{html.escape(metric_key, quote=True)}">'
        f"<dt>{html.escape(metric_label)}</dt><dd>{html.escape(metric_text)}</dd></div>"
    )


def _usage_breakdown_table(
    rows: list[dict[str, Any]], dimensions: tuple[tuple[str, str], ...], kind: str
) -> str:
    if not rows:
        return '<p>No usage recorded.</p>'
    headings = "".join(f"<th>{html.escape(label)}</th>" for _, label in dimensions)
    body = "".join(_usage_breakdown_row(row, dimensions) for row in rows)
    return (
        f'<div class="table-scroll"><table class="usage-table" data-breakdown="{html.escape(kind, quote=True)}"><thead><tr>'
        f"{headings}<th>Calls</th><th>Input tokens</th><th>Output tokens</th><th>Cost</th><th>Estimated</th>"
        f"</tr></thead><tbody>{body}</tbody></table></div>"
    )


def _usage_breakdown_row(row: dict[str, Any], dimensions: tuple[tuple[str, str], ...]) -> str:
    labels = "".join(f"<td>{html.escape(str(row[key]))}</td>" for key, _ in dimensions)
    estimate = _estimated_usage(row["estimated_calls"])
    return (
        f"<tr>{labels}<td>{row['requests']:,}</td><td>{row['input_tokens']:,}</td>"
        f"<td>{row['output_tokens']:,}</td><td>{_usd(row['cost_usd'])}</td><td>{estimate}</td></tr>"
    )


def _estimated_usage(calls: int) -> str:
    if not calls:
        return "—"
    call_label = "call" if calls == 1 else "calls"
    return f'<span class="usage-estimate">Estimated tokens</span> · {calls:,} {call_label}'


def _top_usage_accounts_panel(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return (
            '<section class="health-panel usage-panel" data-top-accounts>'
            '<h2>Top 20 accounts by cost this UTC month</h2><p>No account usage recorded this month.</p></section>'
        )
    body = "".join(_top_usage_account_row(row) for row in rows)
    return (
        '<section class="health-panel usage-panel" data-top-accounts>'
        '<h2>Top 20 accounts by cost this UTC month</h2>'
        '<div class="table-scroll"><table class="usage-table"><thead><tr><th>Account</th>'
        '<th>Calls</th><th>Input tokens</th><th>Output tokens</th><th>Cost</th><th>Estimated</th></tr></thead>'
        f'<tbody>{body}</tbody></table></div></section>'
    )


def _top_usage_account_row(row: dict[str, Any]) -> str:
    account = _usage_account_link(row)
    estimate = _estimated_usage(row["estimated_calls"])
    return (
        f"<tr><td>{account}</td><td>{row['requests']:,}</td><td>{row['input_tokens']:,}</td>"
        f"<td>{row['output_tokens']:,}</td><td>{_usd(row['cost_usd'])}</td><td>{estimate}</td></tr>"
    )


def _account_link(name: str, account_id: str) -> str:
    escaped_id = html.escape(account_id, quote=True)
    return f'<a href="/admin/accounts/{escaped_id}">{html.escape(name)}</a> · {escaped_id}'


def _usage_account_link(row: dict[str, Any]) -> str:
    account_id = row["account_id"]
    if account_id is None:
        return "Unattributed"
    name = "Deleted account" if row["deleted"] else row["username"]
    return _account_link(name or "Deleted account", account_id)


def _usd(amount: Any) -> str:
    return f"${float(amount):,.2f}"


def _system_health_panel(db: Any) -> str:
    now = datetime.now(UTC)
    rows = (
        _safe_health_row("readiness", "Readiness", _readiness_health_value),
        _safe_health_row("backup", "Last backup", lambda: _backup_health_value(db, now)),
        _periodic_job_health_row("backup-job", "Backup job", periodic_status.DAILY_BACKUP_JOB, now),
        _safe_health_row("offsite", "Off-site (R2) upload", lambda: _offsite_health_value(db)),
        _periodic_job_health_row("alert-sweep", "Last alert sweep", periodic_status.ALERT_SWEEP_JOB, now),
        _safe_health_row("coach-ai", "Coach AI", _coach_ai_health_value),
    )
    return (
        '<section class="health-panel" aria-labelledby="system-health-title">'
        '<h2 id="system-health-title">System health</h2>'
        f'<dl class="health-list">{"".join(rows)}</dl></section>'
    )


def _safe_health_row(
    key: str,
    label: str,
    source: Callable[[], tuple[str, Literal["normal", "warning"]]],
) -> str:
    try:
        value, emphasis = source()
    except Exception as exc:
        value, emphasis = f"Unknown ({type(exc).__name__})", "warning"
    return _health_row(key, label, value, emphasis)


def _readiness_health_value() -> tuple[str, Literal["normal", "warning"]]:
    from svc.app import readiness_snapshot

    status, _ = readiness_snapshot()
    if status == "ready":
        return "Ready", "normal"
    return "Not ready", "warning"


def _backup_health_value(db: Any, now: datetime) -> tuple[str, Literal["normal", "warning"]]:
    if db is None:
        return "Unknown (DatabaseNotReady)", "warning"
    from database.backup import list_daily_backups

    snapshots = list_daily_backups(db.backups_dir)
    if not snapshots:
        return "Never", "warning"
    latest = snapshots[-1]
    created_at = datetime.fromtimestamp(latest.stat().st_mtime, UTC)
    age = now - created_at
    value = f"{created_at:%Y-%m-%d %H:%M UTC} ({_hours_ago(age)} ago)"
    emphasis = "warning" if age > timedelta(hours=26) else "normal"
    return value, emphasis


def _periodic_job_health_row(key: str, label: str, job: str, now: datetime) -> str:
    return _safe_health_row(key, label, lambda: _periodic_job_health_value(job, now))


def _periodic_job_health_value(job: str, now: datetime) -> tuple[str, Literal["normal", "warning"]]:
    run = periodic_status.get(job)
    if run is None:
        interval = periodic_status.configured_interval_seconds(job)
        age = now - periodic_status.process_started_at()
        emphasis = "warning" if age > timedelta(seconds=2 * interval) else "normal"
        return "Not run since restart", emphasis
    age = now - run.finished_at
    result = "ok" if run.ok else run.error_class or "Failed"
    value = f"{result} · {_health_time(run.finished_at, age)}"
    stale = age > timedelta(seconds=2 * run.interval_seconds)
    emphasis = "warning" if stale or not run.ok else "normal"
    return value, emphasis


def _offsite_health_value(db: Any) -> tuple[str, Literal["normal", "warning"]]:
    if db is None:
        return "Unknown (DatabaseNotReady)", "warning"
    configured = getattr(db, "offsite_backup", None) is not None
    return ("Configured" if configured else "Not configured"), "normal"


def _coach_ai_health_value() -> tuple[str, Literal["normal", "warning"]]:
    from service.coach_ai import resolve_enable_gate

    gate = resolve_enable_gate()
    enabled = gate.enabled
    value = "On" if enabled else "Off"
    if not enabled or enabled != gate.requested:
        value += f" — {gate.reason}"
    emphasis = "warning" if not enabled or enabled != gate.requested else "normal"
    return value, emphasis


def _health_row(key: str, label: str, value: str, emphasis: Literal["normal", "warning"] = "normal") -> str:
    warning_class = ' class="health-warning"' if emphasis == "warning" else ""
    return (
        f'<div class="health-row" data-health="{html.escape(key, quote=True)}">'
        f"<dt>{html.escape(label)}</dt><dd{warning_class}>{html.escape(value)}</dd></div>"
    )


def _hours_ago(age: timedelta) -> str:
    hours = max(0, int(age.total_seconds() // 3600))
    return f"{hours} hour{'s' if hours != 1 else ''}"


def _health_time(finished_at: datetime, age: timedelta) -> str:
    return f"{finished_at:%Y-%m-%d %H:%M UTC} ({_hours_ago(age)} ago)"


def _alert_banner(alert_failed: bool) -> str:
    if not alert_failed:
        return ""
    return '<p class="alert" role="alert">Login alert email could not be delivered.</p>'


def _audit_page(entries: list[dict[str, Any]], total: int, query: audit_log.AuditQuery) -> str:
    filters = _audit_filters(query)
    rows = "".join(_audit_entry(entry) for entry in entries)
    listing = f'<ol class="audit-list">{rows}</ol>' if rows else "<p>No audit entries match.</p>"
    page_count = max(1, math.ceil(total / query.page_size))
    pager = _pagination("/admin/audit", query.page, page_count, _audit_filter_params(query))
    return (
        "<main><h1>Audit log</h1>"
        f"<p>{total} matching entries · Page {query.page} of {page_count}</p>"
        f"{filters}{listing}{pager}</main>"
    )


def _audit_filters(query: audit_log.AuditQuery) -> str:
    action = html.escape(query.action or "", quote=True)
    account_id = html.escape(query.account_id or "", quote=True)
    return (
        '<form class="filters" method="get" action="/admin/audit">'
        f'<label for="action">Action</label><input id="action" name="action" value="{action}" maxlength="64">'
        '<label for="account_id">Account id</label>'
        f'<input id="account_id" name="account_id" value="{account_id}" maxlength="128">'
        '<button type="submit">Filter</button></form>'
    )


def _audit_filter_params(query: audit_log.AuditQuery) -> dict[str, str]:
    params = {}
    if query.action:
        params["action"] = query.action
    if query.account_id:
        params["account_id"] = query.account_id
    return params


def _audit_entry(entry: dict[str, Any]) -> str:
    fields = (
        ("Time", entry["created_at"]),
        ("Actor", entry["actor"]),
        ("Action", entry["action"]),
        ("Account id", entry["target_account_id"]),
        ("Source IP", entry["source_ip"]),
        ("Reason", entry["reason"]),
    )
    details = " · ".join(
        f"<span><strong>{label}:</strong> {html.escape(str(value))}</span>"
        for label, value in fields
        if value is not None
    )
    return f'<li><div class="audit-meta">{details}</div></li>'


def _accounts_page(view: _AccountsPageView) -> str:
    query = view.query
    page_count = max(1, math.ceil(view.total / admin_accounts_service.ACCOUNT_PAGE_SIZE))
    items = _account_rows(view.rows, query.show_deleted)
    empty = "No deleted accounts match." if query.show_deleted else "No accounts match."
    listing = f'<ol class="audit-list">{items}</ol>' if items else f"<p>{empty}</p>"
    summary = f"<p>{view.total} matching accounts · Page {query.page} of {page_count}</p>"
    deleted_note = (
        '<p class="note">The username, coach, onboarding, and inactivity filters do not apply to deleted accounts.</p>'
        if query.show_deleted
        else ""
    )
    deletion_messages = {
        "1": "Account deleted.",
        "pending": "Deletion recorded. Cleanup will finish automatically.",
    }
    deletion_notice = (
        f'<p class="note" role="status">{deletion_messages[view.deletion_flash]}</p>'
        if view.deletion_flash
        else ""
    )
    return (
        '<main><h1>Accounts</h1><p><a href="/admin/product-email-contacts.csv">Export opted-in product-email contacts</a></p>'
        + deletion_notice
        + _account_filter_forms(query, view.csrf_token)
        + deleted_note
        + _account_lookup_notice(query.lookup)
        + summary
        + listing
        + _pagination(
            "/admin/accounts", query.page, page_count, _account_filter_params(query)
        )
        + "</main>"
    )


def _account_filter_forms(query: AccountListQuery, csrf_token: str) -> str:
    return _username_filter_form(query) + _email_lookup_form(csrf_token)


def _username_filter_form(query: AccountListQuery) -> str:
    search_value = html.escape(query.q, quote=True)
    deleted_checked = " checked" if query.show_deleted else ""
    coach_checked = " checked" if query.coach else ""
    onboarding_checked = " checked" if query.not_onboarded else ""
    inactive_value = html.escape(str(query.inactive_days or ""), quote=True)
    return (
        '<form class="filters" method="get" action="/admin/accounts">'
        '<label for="q">Search username or account id</label>'
        f'<input id="q" name="q" value="{search_value}" maxlength="64">'
        f'<label><input type="checkbox" name="coach" value="1"{coach_checked}> Coach</label>'
        f'<label><input type="checkbox" name="not_onboarded" value="1"{onboarding_checked}> Not onboarded</label>'
        '<label for="inactive_days">Inactive for at least N days</label>'
        f'<input id="inactive_days" name="inactive_days" type="number" min="1" max="3650" value="{inactive_value}">'
        f'<label><input type="checkbox" name="show_deleted" value="1"{deleted_checked}> Show deleted accounts</label>'
        '<button type="submit">Search accounts</button></form>'
    )


def _email_lookup_form(csrf_token: str) -> str:
    return (
        '<form method="post" action="/admin/accounts/email">'
        f'<input type="hidden" name="csrf_token" value="{html.escape(csrf_token, quote=True)}">'
        '<label for="recovery_email">Find by recovery or Google email</label>'
        '<input id="recovery_email" name="email" type="email" autocomplete="off" required>'
        '<button type="submit">Find account</button></form>'
    )


def _account_lookup_notice(lookup: str) -> str:
    if lookup == "not_found":
        return '<p class="note">No account found for that recovery email.</p>'
    return ""


def _account_rows(rows: list[dict[str, Any]], show_deleted: bool) -> str:
    render_row = _deleted_account_row if show_deleted else _live_account_row
    return "".join(render_row(account) for account in rows)


def _live_account_row(account: dict[str, Any]) -> str:
    account_id = html.escape(account["account_id"], quote=True)
    username = html.escape(account["username"])
    created = html.escape(account["created_at"])
    last_seen = html.escape(account["last_seen_at"] or "Never")
    last_build = html.escape(_last_app_build(account))
    analytics_link = _analytics_person_link(account["account_id"])
    return (
        "<li>"
        f'<p><a href="/admin/accounts/{account_id}">{username}</a></p>'
        f"<p>Account id: {account_id}{analytics_link}</p><p>Created: {created}</p>"
        f"<p>Last active day: {last_seen}</p><p>Last app build: {last_build}</p>"
        f"<p>Recovery email: {html.escape(account.get('recovery_email') or 'Not set')}</p>"
        f"<p>Google email: {html.escape(account.get('google_email') or 'Not set')}</p>"
        f"<p>Capabilities: {html.escape(', '.join(_capability_labels(account)))}</p>"
        "</li>"
    )


def _analytics_person_link(account_id: str) -> str:
    project_id = os.getenv("POSTHOG_PROJECT_ID", "").strip()
    if not project_id:
        return ""
    api_host = os.getenv("POSTHOG_API_HOST", "").strip().rstrip("/")
    if not api_host:
        api_host = analytics_service.POSTHOG_EU_API_HOST
    url = f"{api_host}/project/{project_id}/person/{account_id}"
    return f' · <a href="{html.escape(url, quote=True)}">Analytics</a>'


def _deleted_account_row(account: dict[str, Any]) -> str:
    return (
        "<li>"
        f"<p>Account id: {html.escape(account['account_id'])}</p>"
        f"<p>Username: {html.escape(account['username'])}</p>"
        f"<p>Deleted at: {html.escape(str(account['deleted_at']))}</p>"
        "</li>"
    )


def _deleted_account_page(account: dict[str, Any]) -> str:
    return (
        "<main><h1>Deleted account</h1>"
        f"<p>Account id: {html.escape(account['account_id'])}</p>"
        f"<p>Username: {html.escape(account['username'])}</p>"
        f"<p>Deleted at: {html.escape(str(account['deleted_at']))}</p></main>"
    )


def _account_detail_page(
    account: dict[str, Any],
    metadata: dict[str, Any],
    csrf_token: str,
    reset_result: dict[str, str],
    coach_invites: list[dict[str, Any]],
    coach_email_result: dict[str, str] | None = None,
) -> str:
    return (
        "<main><h1>Account</h1><dl>"
        + _account_metadata_fields(account, metadata)
        + "</dl><h2>Model usage</h2>"
        + _usage_summary("This UTC month", metadata["usage_month"])
        + _usage_summary("All time", metadata["usage_all_time"])
        + "<h2>Limit hits this UTC month</h2><ul>"
        + _limit_hit_summary(metadata["limit_hits_month"])
        + "</ul>"
        + _password_card(account, metadata, csrf_token, reset_result)
        + _coach_access_card(account, csrf_token, coach_invites, coach_email_result)
        + _account_data_card(account)
        + _account_activity_counting_card(account, metadata, csrf_token)
        + _account_analytics_card(account, csrf_token)
        + _account_delete_card(account)
        + "</main>"
    )


def _account_activity_counting_card(
    account: dict[str, Any], metadata: dict[str, Any], csrf_token: str
) -> str:
    account_id = html.escape(account["account_id"], quote=True)
    csrf = html.escape(csrf_token, quote=True)
    excluded = bool(metadata.get("activity_excluded"))
    state_html = (
        '<p role="status">Not counted in Activity totals.</p>'
        if excluded
        else "<p>Counted in Activity totals.</p>"
    )
    next_value = "0" if excluded else "1"
    button_label = "Count this account again" if excluded else "Don't count this account"
    return (
        '<section class="health-panel"><h2>Activity page totals</h2>'
        + state_html
        + "<p>This only changes the Activity page totals; the account itself is not affected.</p>"
        + f'<form method="post" action="/admin/accounts/{account_id}/activity-counting">'
        + f'<input type="hidden" name="csrf_token" value="{csrf}">'
        + f'<input type="hidden" name="excluded" value="{next_value}">'
        + f'<button type="submit">{html.escape(button_label)}</button></form></section>'
    )


def _account_data_card(account: dict[str, Any]) -> str:
    account_id = html.escape(account["account_id"], quote=True)
    return (
        '<section class="health-panel"><h2>Player data</h2>'
        '<p>Chat, training log, program, Nutrition plan and injuries. Opening it is recorded in the audit log.</p>'
        f'<p><a href="/admin/accounts/{account_id}/data">Open Player data</a></p></section>'
    )


def _json_block(value: Any) -> str:
    return "<pre>" + html.escape(json.dumps(value, ensure_ascii=False, indent=2, default=str)) + "</pre>"


def _account_data_page(account: dict[str, Any], snapshot: dict[str, Any] | None) -> str:
    heading = f"<main><h1>Player data · {html.escape(account['username'])}</h1>"
    if snapshot is None:
        return heading + "<p>This Account has no Training ledger.</p></main>"
    chat_rows = "".join(
        "<li><p><strong>" + html.escape(str(row.get("role", ""))) + "</strong> · "
        + html.escape(str(row.get("created_at", "")))
        + (" · " + html.escape(str(row["assistant_route"])) if row.get("assistant_route") else "")
        + '</p><pre dir="auto">' + html.escape(str(row.get("content", ""))) + "</pre></li>"
        for row in reversed(snapshot["chat"])
    )
    sets_note = (
        f"<p>Newest {len(snapshot['sets'])} of {snapshot['set_count']} logged sets.</p>"
        if snapshot["set_count"] > len(snapshot["sets"])
        else f"<p>{snapshot['set_count']} logged sets.</p>"
    )
    return (
        heading
        + f"<h2>Assistant chat (newest first, up to {admin_accounts_service.OWNER_VIEW_CHAT_LIMIT})</h2>"
        + (f"<ol>{chat_rows}</ol>" if chat_rows else "<p>No chat messages.</p>")
        + "<h2>Injuries</h2>" + _json_block(snapshot["injuries"])
        + "<h2>Program</h2>" + _json_block(snapshot["program"])
        + "<h2>Nutrition plan</h2>" + _json_block(snapshot["nutrition_plan"])
        + "<h2>Nutrition health screening</h2>" + _json_block(snapshot["nutrition_screening"])
        + "<h2>Profile</h2>" + _json_block(snapshot["profile"])
        + "<h2>Training log</h2>" + sets_note + _json_block(snapshot["sets"])
        + "</main>"
    )


def _account_analytics_card(account: dict[str, Any], csrf_token: str) -> str:
    heading = '<section class="health-panel"><h2>Product analytics</h2>'
    if not account["analytics_allowed"]:
        return heading + '<p role="status">Analytics: Off</p></section>'
    account_id = html.escape(account["account_id"], quote=True)
    csrf = html.escape(csrf_token, quote=True)
    return (
        heading + '<p>Analytics: On</p>'
        '<details><summary>Turn off analytics</summary>'
        '<p>Record this Account\'s objection to product analytics. This action has no undo here.</p>'
        f'<form method="post" action="/admin/accounts/{account_id}/analytics-off">'
        f'<input type="hidden" name="csrf_token" value="{csrf}">'
        '<label><input type="checkbox" name="confirmation" value="turn_off" required> '
        'Confirm that this Account has objected to product analytics</label>'
        '<button type="submit">Confirm turn off analytics</button>'
        '</form></details></section>'
    )


def _account_delete_card(account: dict[str, Any]) -> str:
    account_id = html.escape(account["account_id"], quote=True)
    return (
        '<section class="health-panel danger-panel" aria-labelledby="danger-zone-title">'
        '<h2 id="danger-zone-title">Danger zone</h2>'
        '<p>Owner-initiated deletion is immediate and permanent.</p>'
        f'<a class="danger-link" href="/admin/accounts/{account_id}/delete">Delete this account</a>'
        "</section>"
    )


def _account_delete_confirmation_page(
    account: dict[str, Any],
    csrf_token: str,
    active_players: int,
    *,
    error: str = "",
) -> str:
    account_id = html.escape(account["account_id"], quote=True)
    username = html.escape(str(account["username"]))
    csrf = html.escape(csrf_token, quote=True)
    warning = (
        f'<p class="alert" role="alert">This coach has {active_players} active players.</p>'
        if account["is_coach"] and active_players > 0
        else ""
    )
    errors = {
        "confirmation_failed": "Confirmation did not match. Check the exact username and use a fresh verification code.",
        "reason_required": "Enter a reason for deletion.",
        "reason_invalid": "Use a reason of 500 characters or fewer without email addresses or links.",
    }
    error_notice = (
        f'<p class="alert" role="alert">{html.escape(errors.get(error, "Confirmation failed."))}</p>'
        if error
        else ""
    )
    return (
        '<main><h1>Delete account</h1>'
        f"{error_notice}<section class=\"health-panel danger-panel\">"
        f"<p>Account: <strong>{username}</strong></p>"
        f"{warning}"
        "<p>This deletion is immediate, irreversible, and has no undo.</p>"
        "<ul><li>The training ledger and backups will be removed.</li>"
        "<li>The recovery email and reset tokens will be removed.</li>"
        "<li>The username can be registered again only as a new account.</li></ul>"
        "<p>A deletion notice will be sent to any linked recovery email.</p>"
        f'<form method="post" action="/admin/accounts/{account_id}/delete">'
        f'<input type="hidden" name="csrf_token" value="{csrf}">'
        '<label for="username_confirmation">Type the username exactly</label>'
        '<input id="username_confirmation" name="username_confirmation" maxlength="64" required autocomplete="off">'
        '<label for="totp_code">Fresh verification code</label>'
        '<input id="totp_code" name="totp_code" inputmode="numeric" autocomplete="one-time-code" '
        'pattern="[0-9]{6}" maxlength="6" required>'
        '<label for="delete_reason">Reason for deletion</label>'
        '<textarea id="delete_reason" name="reason" maxlength="500" required></textarea>'
        '<button class="danger-button" type="submit">Delete account permanently</button>'
        "</form></section></main>"
    )


def _coach_access_card(
    account: dict[str, Any],
    csrf_token: str,
    invites: list[dict[str, Any]],
    coach_email_result: dict[str, str] | None,
) -> str:
    account_id = html.escape(account["account_id"], quote=True)
    issue_action = ""
    if account["is_coach"]:
        issue_action = "<p>Coach</p>"
    elif account["is_player"]:
        issue_action = _coach_invite_form(account_id, csrf_token)
    return (
        '<section class="health-panel" aria-labelledby="coach-access-title">'
        '<h2 id="coach-access-title">Coach access</h2>'
        + issue_action
        + _coach_invite_email_notice(coach_email_result)
        + _account_live_invites(invites, csrf_token)
        + "</section>"
    )


def _coach_invite_email_notice(outcome: dict[str, str] | None) -> str:
    if outcome is None:
        return ""
    messages = {
        "sent": f'Coach invite email sent to {outcome["masked_email"]}.',
        "send_failed": "Could not send the Coach invite email.",
        "no_recovery_email": "This account has no recovery email; email delivery is unavailable.",
        "unverified": "The recovery email is unverified; email delivery is unavailable.",
        "invite_unavailable": "This Coach invite is no longer available to email.",
    }
    message = messages.get(outcome["outcome"])
    if message is None:
        return ""
    role = "status" if outcome["outcome"] == "sent" else "alert"
    return f'<p class="note" role="{role}">{html.escape(message)}</p>'


def _coach_invite_form(account_id: str, csrf_token: str) -> str:
    return (
        f'<form method="post" action="/admin/accounts/{account_id}/coach-invites">'
        f'<input type="hidden" name="csrf_token" value="{html.escape(csrf_token, quote=True)}">'
        '<label for="coach_invite_lifetime">Invite lifetime</label>'
        f'<select id="coach_invite_lifetime" name="ttl_minutes">{_coach_invite_lifetime_options()}</select>'
        '<button type="submit">Issue coach invite</button></form>'
    )


def _coach_invite_lifetime_options() -> str:
    return (
        '<option value="60">1 hour</option>'
        '<option value="1440" selected>24 hours</option>'
        '<option value="4320">3 days</option>'
        '<option value="10080">7 days</option>'
    )


def _coach_invite_ttl_minutes(form: Any) -> int | None:
    try:
        ttl_minutes = int(_form_text(form, "ttl_minutes"))
    except ValueError:
        return None
    return ttl_minutes if ttl_minutes in {60, 1440, 4320, 10080} else None


def _issued_coach_invite(issued: dict[str, Any]) -> str:
    token = str(issued["token"])
    expires_at = datetime.fromisoformat(issued["expires_at"]).astimezone(UTC)
    expires_display = expires_at.strftime("%Y-%m-%d %H:%M:%S UTC")
    message = (
        f"Your MAYOS coach code: {token}. Redeem it in the app: Settings → Become a coach. "
        f"It works once and expires {expires_display}."
    )
    share_url = f"https://wa.me/?{urlencode({'text': message})}"
    return (
        '<p class="note" role="status">Coach invite issued. This code is shown once.</p>'
        '<label for="issued_coach_code">Coach code</label>'
        f'<input id="issued_coach_code" type="text" readonly value="{html.escape(token, quote=True)}">'
        '<label for="coach_invite_message">Ready-to-send message</label>'
        f'<textarea id="coach_invite_message" rows="4" readonly>{html.escape(message)}</textarea>'
        f'<p><a href="{html.escape(share_url, quote=True)}" target="_blank" rel="noopener noreferrer">'
        "Share on WhatsApp</a></p>"
    )


def _account_live_invites(invites: list[dict[str, Any]], csrf_token: str) -> str:
    if not invites:
        return ""
    return "<h3>Live invites</h3><ul>" + "".join(
        _live_invite_item(invite, csrf_token) for invite in invites
    ) + "</ul>"


def _live_invite_item(invite: dict[str, Any], csrf_token: str) -> str:
    invite_id = html.escape(invite["token_hash"], quote=True)
    expiry = _invite_time(invite["expires_at"])
    return (
        f'<li>Account-bound · expires {expiry}'
        f'<form method="post" action="/admin/invites/{invite_id}/revoke">'
        f'<input type="hidden" name="csrf_token" value="{html.escape(csrf_token, quote=True)}">'
        '<button type="submit">Revoke</button></form></li>'
    )


def _password_card(
    account: dict[str, Any],
    metadata: dict[str, Any],
    csrf_token: str,
    reset_result: dict[str, str],
) -> str:
    account_id = html.escape(account["account_id"], quote=True)
    masked_email = metadata["recovery_email_masked"]
    if not account["is_player"]:
        return '<section class="health-panel"><h2>Password</h2><p>Password reset is unavailable.</p></section>'
    outcome = reset_result.get("outcome", "")
    email_verified = metadata["recovery_email_verified"]
    has_unverified_email = masked_email != "Not set" and not email_verified
    action, label = (
        ("reset-link", "Create reset link")
        if masked_email == "Not set" or not email_verified
        else ("reset-email", "Send reset email")
    )
    notice_outcome = outcome or ("unverified" if has_unverified_email else "")
    return (
        '<section class="health-panel" aria-labelledby="password-title">'
        '<h2 id="password-title">Password</h2>'
        + _password_reset_notice(notice_outcome, masked_email)
        + (_issued_reset_link(reset_result) if outcome == "issued" else "")
        + _password_form(account_id, action, label, csrf_token)
        + "</section>"
    )


def _password_form(account_id: str, action: str, label: str, csrf_token: str) -> str:
    return (
        f'<form method="post" action="/admin/accounts/{account_id}/{action}">'
        f'<input type="hidden" name="csrf_token" value="{html.escape(csrf_token, quote=True)}">'
        f'<button type="submit">{label}</button></form>'
    )


def _password_reset_notice(outcome: str, masked_email: str) -> str:
    messages = {
        "sent": f"Reset email sent to {masked_email}",
        "send_failed": "Couldn't send the email; try again or create a link",
        "no_recovery_email": "No recovery email is linked; create a reset link instead.",
        "unverified": "The recovery email is unverified; create a one-time reset link instead.",
    }
    message = messages.get(outcome)
    if message is None:
        return ""
    return f'<p class="note" role="status">{html.escape(message, quote=False)}</p>'


def _issued_reset_link(reset_result: dict[str, str]) -> str:
    link = reset_result["link"]
    expires_at = datetime.fromisoformat(reset_result["expires_at"]).astimezone(UTC)
    expires_display = expires_at.strftime("%Y-%m-%d %H:%M:%S UTC")
    message = f"Your MAYOS password reset link: {link} It works once and expires {expires_display}."
    share_url = f"https://wa.me/?{urlencode({'text': message})}"
    return (
        '<label for="issued_reset_link">Reset link</label>'
        f'<input id="issued_reset_link" type="text" readonly value="{html.escape(link, quote=True)}">'
        '<label for="reset_message">Ready-to-send message</label>'
        f'<textarea id="reset_message" rows="4" readonly>{html.escape(message)}</textarea>'
        f'<p><a href="{html.escape(share_url, quote=True)}" target="_blank" rel="noopener noreferrer">'
        "Share on WhatsApp</a></p>"
    )


def _account_metadata_fields(account: dict[str, Any], metadata: dict[str, Any]) -> str:
    account_id = html.escape(account["account_id"])
    return (
        _metadata_field("Username", account["username"])
        + f"<dt>Immutable id</dt><dd>{account_id}{_analytics_person_link(account['account_id'])}</dd>"
        + _metadata_field("Created", account["created_at"])
        + _metadata_field("Days used", metadata["activity_days_used"])
        + _metadata_field("Last visit", metadata["last_visit"] or account["last_seen_at"] or "Never")
        + _metadata_field("Last app build", _last_app_build(account))
        + _metadata_field("Capabilities", ", ".join(_capability_labels(account)) or "None")
        + _metadata_field("Plans", ", ".join(_plan_labels(metadata["plans"])) or "None")
        + _metadata_field("Onboarded", "Yes" if metadata["onboarded"] else "No")
        + _metadata_field("Active assignment", _assignment_summary(metadata["assignments"]))
        + _metadata_field("Recovery email", metadata["recovery_email"])
        + _metadata_field("Google email", metadata["google_email"])
    )


def _last_app_build(account: dict[str, Any]) -> str:
    build = account.get("last_seen_build")
    return "—" if build is None else str(build)


def _capability_labels(account: dict[str, Any]) -> list[str]:
    labels = []
    if account["is_player"]:
        labels.append("Player")
    if account["is_coach"]:
        labels.append("Coach")
    return labels


def _plan_labels(plans: dict[str, Any]) -> list[str]:
    labels = []
    for capability, label in (("lifter", "Lifter"), ("coach", "Coach")):
        plan = plans.get(capability)
        if plan is not None:
            labels.append(f"{label}: {plan['plan'].capitalize()}")
    return labels


def _assignment_summary(assignments: dict[str, int]) -> str:
    summary = []
    coach_count = assignments["as_coach"]
    if coach_count:
        noun = "player" if coach_count == 1 else "players"
        summary.append(f"Coach of {coach_count} active {noun}")
    if assignments["as_player"]:
        summary.append("Has an active coach")
    return "; ".join(summary) or "None"


def _limit_hit_summary(counts: dict[str, int]) -> str:
    return (
        f"<li>Daily token cap hits: {counts['daily_tokens']}</li>"
        f"<li>Rate limit hits: {counts['rate']}</li>"
    )


def _metadata_field(label: str, value: Any) -> str:
    return f"<dt>{html.escape(label)}</dt><dd>{html.escape(str(value))}</dd>"


def _usage_summary(label: str, usage: dict[str, int | float]) -> str:
    calls = int(usage["calls"])
    call_label = "call" if calls == 1 else "calls"
    return (
        f"<section><h3>{html.escape(label)}</h3><ul>"
        f"<li>Calls: {calls} {call_label}</li>"
        f"<li>Input tokens: {int(usage['input_tokens'])}</li>"
        f"<li>Output tokens: {int(usage['output_tokens'])}</li>"
        f"<li>Total tokens: {int(usage['tokens'])}</li>"
        f"<li>Cost: ${float(usage['cost_usd']):.2f}</li>"
        "</ul></section>"
    )


def _account_filter_params(query: AccountListQuery) -> dict[str, str | int]:
    values = query.model_dump(exclude={"page", "lookup"}, exclude_defaults=True, exclude_none=True)
    return {key: 1 if value is True else value for key, value in values.items()}


def _pagination(path: str, page: int, page_count: int, params: dict[str, str | int]) -> str:
    links = []
    for label, page_number in (("Previous", page - 1), ("Next", page + 1)):
        if 1 <= page_number <= page_count:
            page_params = {**params, "page": page_number}
            links.append(f'<a href="{path}?{urlencode(page_params)}">{label}</a>')
    return f'<p>{" · ".join(links)}</p>' if links else ""


def _devices_page(
    devices: list[admin_auth.AdminTrustedDevice],
    current_device_id: str | None,
    csrf_token: str,
) -> str:
    csrf = html.escape(csrf_token, quote=True)
    if not devices:
        table = '<p class="note">No trusted devices.</p>'
    else:
        rows = "".join(_device_row(device, current_device_id, csrf) for device in devices)
        table = (
            '<div class="table-scroll"><table class="usage-table"><thead><tr>'
            "<th>Device</th><th>Created</th><th>Last used</th><th>Expires</th><th>Action</th>"
            f"</tr></thead><tbody>{rows}</tbody></table></div>"
        )
    return (
        "<main><h1>Trusted devices</h1>"
        f'<section class="health-panel"><h2>Active trusted devices</h2>{table}</section>'
        '<section class="health-panel danger-panel"><h2>Sign out everywhere</h2>'
        "<p>Revokes every active owner session and every trusted device. "
        "You will need your password and verification code to sign in again.</p>"
        '<form method="post" action="/admin/devices/sign-out-everywhere">'
        f'<input type="hidden" name="csrf_token" value="{csrf}">'
        '<button class="danger-button" type="submit">Sign out everywhere</button>'
        "</form></section></main>"
    )


def _device_row(
    device: admin_auth.AdminTrustedDevice,
    current_device_id: str | None,
    escaped_csrf: str,
) -> str:
    label = html.escape(device.label)
    if device.id == current_device_id:
        label += " · <strong>This device</strong>"
    device_id = html.escape(device.id, quote=True)
    remove_form = (
        f'<form method="post" action="/admin/devices/{device_id}/remove">'
        f'<input type="hidden" name="csrf_token" value="{escaped_csrf}">'
        '<button type="submit">Remove</button></form>'
    )
    return (
        f"<tr><td>{label}</td><td>{_device_time(device.created_at)}</td>"
        f"<td>{_device_time(device.last_used_at)}</td><td>{_device_time(device.expires_at)}</td>"
        f"<td>{remove_form}</td></tr>"
    )


def _device_time(timestamp: float) -> str:
    instant = datetime.fromtimestamp(timestamp, UTC)
    display = instant.strftime("%Y-%m-%d %H:%M UTC")
    return f'<time datetime="{html.escape(instant.isoformat(), quote=True)}">{display}</time>'


async def _send_login_alert(
    request: Request,
    source_ip: str | None,
    *,
    trusted_device_label: str | None = None,
) -> bool:
    destination = os.getenv("OWNER_ALERT_EMAIL", "").strip()
    if not destination:
        return False
    security = request.app.state.admin_security
    login_time = datetime.fromtimestamp(security.clock(), UTC).isoformat(timespec="seconds")
    return await asyncio.to_thread(
        email_sender.send_owner_login_alert_email,
        destination,
        login_time,
        source_ip or "unavailable",
        request.headers.get("user-agent", "unavailable"),
        trusted_device_label=trusted_device_label,
    )


async def _write_login_audit(db: Any, actor: str, action: str, source_ip: str | None) -> None:
    event = audit_log.AuditEvent(actor=actor, action=action, source_ip=source_ip)
    await _write_admin_audit(db, event)


async def _write_admin_audit(db: Any, event: audit_log.AuditEvent) -> None:
    await asyncio.to_thread(audit_log.write_audit_entry, db, event)


def _form_text(form: Any, name: str) -> str:
    value = form.get(name, "")
    return value if isinstance(value, str) else ""


def _source_ip(request: Request) -> str | None:
    try:
        return ipaddress.ip_address(client_ip(request)).compressed
    except ValueError:
        return None


def _owner_actor(security: admin_auth.AdminSecurity) -> str:
    return security.config.username or "owner"
