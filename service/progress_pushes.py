"""Progress pushes for every lifter (#741 follow-on, owner request 2026-11-29).

Four moments a lifter would otherwise only find in the app:

* a checkpoint review is ready (Progress tab);
* a new rank is reached (Home);
* the final week of a multi-week program has started (Program tab);
* a nutrition pace check proposes new targets (Nutrition tab).

Each records a push intent inside the ledger transaction that created the
fact, so a rolled-back write sends nothing. The intent names no account: the
push sweep delivers it to the ledger's owner. The copy is generic and
lock-screen safe (``service.push_messages``); the ``progress_updates``
preference turns all four off.
"""

from __future__ import annotations

from typing import Any

from database.ledger.push import PushIntent

CHECKPOINT_REVIEW = "checkpoint_review_ready"
RANK_REACHED = "rank_reached"
PROGRAM_ENDING = "program_ending"
PACE_PROPOSAL = "pace_proposal"

# Encouraging pushes share one key per day, so a lifter gets at most one a
# day: the first win of the day is sent and the rest are deduplicated.
WEEK_COMPLETE = "week_complete"
RECORD_SYNCED = "record_synced"
BACK_AFTER_BREAK = "back_after_break"
SLIP_RECOVERED = "slip_recovered"
ENCOURAGING = (WEEK_COMPLETE, RECORD_SYNCED, BACK_AFTER_BREAK, SLIP_RECOVERED)
BREAK_DAYS = 7
EVENTS = (CHECKPOINT_REVIEW, RANK_REACHED, PROGRAM_ENDING, PACE_PROPOSAL, *ENCOURAGING)


def _record(ledger: Any, event: str, key: str, now_iso: str) -> None:
    # The dedupe key makes a replayed commit or sweep send nothing new.
    ledger.record_push_intent(PushIntent("", event, key, now_iso))


def checkpoint_review_ready(ledger: Any, checkpoint: int, now_iso: str) -> None:
    _record(ledger, CHECKPOINT_REVIEW, f"checkpoint-review:{checkpoint}", now_iso)


def pace_proposal(ledger: Any, proposal_id: int, now_iso: str) -> None:
    _record(ledger, PACE_PROPOSAL, f"pace-proposal:{proposal_id}", now_iso)


def encourage(ledger: Any, event: str, now_iso: str) -> None:
    """One encouraging push, capped at one a day across all four kinds."""
    _record(ledger, event, f"encourage:{now_iso[:10]}", now_iso)


def after_commit(ledger: Any, body: dict[str, Any], now_iso: str, *, captured_offline: bool = False) -> None:
    """A committed workout's progress and encouraging pushes, inside its transaction."""
    rank_up = (body.get("xp") or {}).get("rank_up")
    if rank_up:
        _record(ledger, RANK_REACHED, f"rank:{rank_up['id']}", now_iso)
    version = _final_week_started(ledger)
    if version is not None:
        _record(ledger, PROGRAM_ENDING, f"program-ending:{version}", now_iso)
    # A record logged live is celebrated on screen; one logged offline
    # reaches the lifter only when the workout syncs.
    if captured_offline and body.get("new_prs"):
        encourage(ledger, RECORD_SYNCED, now_iso)
    dates = sorted({str(day)[:10] for day in ledger.list_performed_dates()})
    if _back_after_break(dates):
        encourage(ledger, BACK_AFTER_BREAK, now_iso)
    if _week_complete(ledger, dates):
        encourage(ledger, WEEK_COMPLETE, now_iso)


def _back_after_break(dates: list[str]) -> bool:
    from datetime import date

    if len(dates) < 2:
        return False
    return (date.fromisoformat(dates[-1]) - date.fromisoformat(dates[-2])).days >= BREAK_DAYS


def _week_complete(ledger: Any, dates: list[str]) -> bool:
    """The newest workout made this week's count reach the planned frequency."""
    from datetime import date

    program = ledger.get_active_program_view()
    frequency = int(program.weekly_frequency) if program is not None and program.weekly_frequency else 0
    if frequency <= 0 or not dates:
        return False
    week = date.fromisoformat(dates[-1]).isocalendar()[:2]
    return sum(date.fromisoformat(day).isocalendar()[:2] == week for day in dates) == frequency


def _final_week_started(ledger: Any) -> int | None:
    """The active program's version once its last week has begun, if it has several."""
    from agent.program_weeks import normalize_program_weeks

    program = ledger.get_active_program_view()
    if program is None or program.version is None:
        return None
    weeks = normalize_program_weeks(program)
    if len(weeks) < 2:
        return None
    final_week = int(weeks[-1]["week_order"])
    if ledger.get_program_position(program).current_week != final_week:
        return None
    return int(program.version)


__all__ = ["ENCOURAGING", "EVENTS", "after_commit", "checkpoint_review_ready", "encourage", "pace_proposal"]
