"""Owner account metadata and analytics objections (ADR 051/040)."""

from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, Field

from service import analytics, audit_log, model_metering, password_reset, plans as plans_service

ACCOUNT_PAGE_SIZE = 50


def turn_off_analytics(db: Any, account_id: str, actor: str, source_ip: str | None) -> bool | None:
    """Atomically records an objection and its audit entry; sends only after commit.

    Returns None for a non-live Account, False if already off, or True on change.
    """
    with db.catalog_transaction(immediate=True):
        changed = db.set_account_analytics_allowed(account_id, False)
        if changed:
            audit_log.write_audit_entry(
                db,
                audit_log.AuditEvent(
                    actor=actor,
                    action="account_analytics_turned_off",
                    target_account_id=account_id,
                    source_ip=source_ip,
                    reason="Product analytics objection",
                ),
            )
    if changed:
        analytics.record_opt_out_change(account_id, True)
    return changed


def set_activity_counting(
    db: Any,
    account_id: str,
    excluded: bool,
    actor: str,
    source_ip: str | None,
) -> bool | None:
    """Atomically updates Activity page exclusion and writes an audit entry on change.

    Returns None for a non-live Account, False if already in that state, or True on change.
    """
    action = "account_activity_excluded" if excluded else "account_activity_included"
    reason = (
        "Excluded account from Activity page totals"
        if excluded
        else "Included account in Activity page totals"
    )
    with db.catalog_transaction(immediate=True):
        changed = db.set_account_activity_excluded(account_id, excluded)
        if changed:
            audit_log.write_audit_entry(
                db,
                audit_log.AuditEvent(
                    actor=actor,
                    action=action,
                    target_account_id=account_id,
                    source_ip=source_ip,
                    reason=reason,
                ),
            )
    return changed


class AccountListQuery(BaseModel):
    q: str = Field(default="", max_length=64)
    coach: bool = False
    not_onboarded: bool = False
    inactive_days: int | None = Field(default=None, ge=1, le=3650)
    show_deleted: bool = False
    page: int = Field(default=1, ge=1, le=10000)
    lookup: str = Field(default="", max_length=32)


def account_onboarded(db: Any, account: dict[str, Any]) -> bool:
    """Reads only whether the account ledger has a player profile."""
    if not db.ledger_exists(account["ledger_id"]):
        return False
    with db.open_ledger(account["ledger_id"]) as ledger:
        return bool(ledger.get_player_profile())


def list_account_rows(
    db: Any,
    filters: AccountListQuery,
    now: datetime | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Filters accounts, then returns one newest-first page and the total."""
    accounts = db.list_accounts(include_deleted=filters.show_deleted)
    for account in accounts:
        account["recovery_email"] = db.get_account_email(account["account_id"])
        account["google_email"] = db.get_linked_sign_in_email(account["account_id"])
    if filters.show_deleted:
        total = len(accounts)
        offset = (filters.page - 1) * ACCOUNT_PAGE_SIZE
        return accounts[offset : offset + ACCOUNT_PAGE_SIZE], total
    search = filters.q.strip().casefold()
    if search:
        accounts = [
            account
            for account in accounts
            if search in account["username"].casefold()
            or account["account_id"].casefold().startswith(search)
        ]
    accounts = _filter_live_accounts(db, accounts, filters, now)
    total = len(accounts)
    offset = (filters.page - 1) * ACCOUNT_PAGE_SIZE
    return accounts[offset : offset + ACCOUNT_PAGE_SIZE], total


def _filter_live_accounts(
    db: Any,
    accounts: list[dict[str, Any]],
    filters: AccountListQuery,
    now: datetime | None,
) -> list[dict[str, Any]]:
    if filters.coach:
        accounts = [account for account in accounts if account["is_coach"]]
    if filters.inactive_days is not None:
        moment = (now or datetime.now(UTC)).astimezone(UTC)
        cutoff = (moment.date() - timedelta(days=filters.inactive_days)).isoformat()
        accounts = [
            account
            for account in accounts
            if account["last_seen_at"] is None or str(account["last_seen_at"]) <= cutoff
        ]
    if filters.not_onboarded:
        accounts = [account for account in accounts if not account_onboarded(db, account)]
    return accounts


def find_by_recovery_email(db: Any, email: Any) -> dict[str, Any] | None:
    """Resolves an exact normalized recovery email to a live account."""
    normalized = password_reset.normalize_email(email)
    if normalized is None:
        return None
    account_id = db.get_account_by_email(normalized)
    account = db.get_account(account_id) if account_id else None
    return account if db.is_live_account(account) else None


def find_by_any_email(db: Any, email: Any) -> dict[str, Any] | None:
    normalized = password_reset.normalize_email(email)
    if normalized is None:
        return None
    account_id = db.get_account_by_email(normalized)
    if account_id is None:
        with db.catalog_locked() as conn:
            row = conn.execute(
                "SELECT account_id FROM linked_sign_ins WHERE provider = 'google' AND email = ?",
                (normalized,),
            ).fetchone()
        account_id = str(row[0]) if row else None
    account = db.get_account(account_id) if account_id else None
    return account if db.is_live_account(account) else None


def mask_recovery_email(email: str | None) -> str:
    """Returns the owner-view mask without exposing the local part."""
    if not email or "@" not in email:
        return "Not set"
    local, domain = email.rsplit("@", 1)
    if not local or not domain:
        return "Not set"
    prefix = "*" if len(local) == 1 else f"{local[0]}***"
    return f"{prefix}@{domain}"


def account_metadata(db: Any, account: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    """Builds the allowed owner metadata and operational totals for one live account."""
    moment = (now or datetime.now(UTC)).astimezone(UTC)
    month_start, month_end = model_metering.month_bounds(moment)
    account_id = account["account_id"]
    activity_summary = db.account_activity_summary(account_id)
    return {
        "onboarded": account_onboarded(db, account),
        "plans": plans_service.plans_for_account(db, account),
        "assignments": db.active_assignment_summary(account_id),
        "recovery_email": db.get_account_email(account_id) or "Not set",
        "recovery_email_masked": mask_recovery_email(db.get_account_email(account_id)),
        "google_email": db.get_linked_sign_in_email(account_id) or "Not set",
        "recovery_email_verified": db.is_recovery_email_verified(account_id),
        "activity_days_used": activity_summary["days_used"],
        "last_visit": activity_summary["last_visit"],
        "activity_excluded": activity_summary["excluded"],
        "usage_month": model_metering.account_usage_totals(
            db, account_id, month_start.isoformat(), month_end.isoformat()
        ),
        "usage_all_time": model_metering.account_usage_totals(db, account_id),
        "limit_hits_month": db.count_model_limit_hits(account_id, month_start.isoformat()),
    }


#: Newest chat messages and set rows shown on the owner data page (#880).
OWNER_VIEW_CHAT_LIMIT = 500
OWNER_VIEW_SET_LIMIT = 500


def _jsonable(value: Any) -> Any:
    """Ledger rows, Pydantic models and plain values as JSON-ready data."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if hasattr(value, "keys"):  # sqlite3.Row
        return {key: _jsonable(value[key]) for key in value.keys()}
    return str(value)


def player_data_snapshot(db: Any, account: dict[str, Any]) -> dict[str, Any] | None:
    """Read-only Training ledger view for the owner (#880); None when there is no ledger.

    The caller writes the owner audit record before it calls this.
    """
    if not db.ledger_exists(account["ledger_id"]):
        return None
    with db.open_ledger(account["ledger_id"]) as ledger:
        sets = ledger.get_session_log()
        return {
            "profile": _jsonable(ledger.get_player_profile()),
            "program": _jsonable(ledger.get_active_program()),
            "nutrition_plan": _jsonable(ledger.get_active_nutrition_plan()),
            "nutrition_screening": _jsonable(ledger.get_nutrition_screening()),
            "injuries": _jsonable(ledger.list_injury_records()),
            "sets": _jsonable(sets[-OWNER_VIEW_SET_LIMIT:]),
            "set_count": len(sets),
            "chat": _jsonable(ledger.get_chat_history(limit=OWNER_VIEW_CHAT_LIMIT)),
        }
