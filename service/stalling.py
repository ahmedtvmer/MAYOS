"""Bounded recount of roster stall length (CONTEXT.md "Stalling", #203)."""

from __future__ import annotations

import json
import logging
from typing import Any

from agent.program_weeks import normalize_program_weeks

logger = logging.getLogger(__name__)

# Four times the stall-alert threshold of eight gives a useful trend window
# while limiting every commit hook to a small roster recount.
STALL_LOOKBACK_SESSIONS = 32


def _session_order(session: dict[str, Any]) -> tuple[str, str, int]:
    return (
        str(session.get("session_date") or ""),
        str(session.get("started_at") or ""),
        int(session.get("session_order") or 0),
    )


def stalling_facts(
    sessions: list[dict[str, Any]], program_version: int, exercise_ids: set[str]
) -> tuple[int, str | None]:
    """Return Stall length and the start date using canonical ADR 042 PR results."""
    ordered = sorted(sessions, key=_session_order)
    current_version_sessions = [
        session for session in ordered if session.get("program_version") == program_version
    ]
    if not current_version_sessions:
        return 0, None
    first_program_session = current_version_sessions[0]
    first_order = _session_order(first_program_session)
    latest_record_session = _latest_program_record_session(
        ordered, _session_order(first_program_session), exercise_ids
    )
    reset_order = (
        _session_order(latest_record_session)
        if latest_record_session is not None and _session_order(latest_record_session) >= first_order
        else None
    )
    if reset_order is not None:
        run = [session for session in ordered if _session_order(session) > reset_order]
    else:
        run = [session for session in ordered if _session_order(session) >= first_order]
    length = len(run)
    window_start = str(run[0].get("session_date")) if run and run[0].get("session_date") else None
    return length, window_start


def personal_record_reference_date(
    sessions: list[dict[str, Any]], program_version: int, exercise_ids: set[str]
) -> str | None:
    """Return the latest in-program Personal record date, or the program's first session."""
    ordered = sorted(sessions, key=_session_order)
    current_version_sessions = [
        session for session in ordered if session.get("program_version") == program_version
    ]
    if not current_version_sessions:
        return None
    first_program_session = current_version_sessions[0]
    record_session = _latest_program_record_session(
        ordered, _session_order(first_program_session), exercise_ids
    )
    reference_session = record_session or first_program_session
    session_date = reference_session.get("session_date")
    return str(session_date)[:10] if session_date else None


def _latest_program_record_session(
    ordered_sessions: list[dict[str, Any]],
    first_program_order: tuple[str, str, int],
    exercise_ids: set[str],
) -> dict[str, Any] | None:
    latest_record_session = None
    for session in ordered_sessions:
        if _session_order(session) < first_program_order:
            continue
        response = session.get("commit_response")
        if not response:
            continue
        try:
            events = json.loads(response).get("new_prs", [])
        except (TypeError, ValueError):
            events = []
        if any(
            isinstance(event, dict) and str(event.get("exercise_id")) in exercise_ids
            for event in events
        ):
            latest_record_session = session
    return latest_record_session


def recount_assignment(db: Any, assignment: dict[str, Any]) -> tuple[int, str | None]:
    """Recount one assignment's stall length and write it to the catalog summary."""
    account = db.get_account(assignment["player_account_id"])
    if not db.is_live_account(account):
        return 0, None
    if not db.ledger_exists(account["ledger_id"]):
        logger.warning("Skipping stall-length recount for account %s; no ledger exists.", assignment["player_account_id"])
        return 0, None
    with db.open_ledger(account["ledger_id"]) as ledger:
        length, window_start = stall_length_for_ledger(ledger)
    db.upsert_roster_attendance(assignment["assignment_id"], stall_length=length)
    return length, window_start


def stall_length_for_ledger(ledger: Any) -> tuple[int, str | None]:
    """The open ledger's stall length and start, shared by Coach and self alerts (#741)."""
    program = ledger.get_active_program_view()
    if program is None or program.version is None:
        return 0, None
    weeks = normalize_program_weeks(program)
    exercise_ids = {
        str(exercise["exercise_id"])
        for week in weeks
        for day in week["days"]
        for exercise in day["exercises"]
        if exercise["exercise_id"]
    }
    sessions = ledger.stall_recount_facts(STALL_LOOKBACK_SESSIONS)
    return stalling_facts(sessions, int(program.version), exercise_ids)
