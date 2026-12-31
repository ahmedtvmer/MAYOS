"""Suggests a different fat-loss walk to the Coach who controls the Program (#1337).

MAYOS never changes a Coach's Program by itself. The Coach takes the suggestion,
which publishes a new version, or puts it off until new workouts give a reason.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from agent.program_weeks import final_week_is_complete
from core import cardio_steps as rules
from service import cardio_steps
from service.assignments import authorized_player_ledger
from service.coach_programs import create_program_published_notice
from service.programs import coach_controls_program
from service.schedule import local_today

REASON_TOO_HARD_SHORT = "too_hard_short"


class SuggestionChanged(ValueError):
    """The suggestion the Coach answered is no longer the current one."""


def suggestion(
    ledger: Any, assignment: dict[str, Any], program: Any, today: date
) -> dict[str, Any] | None:
    """The walk change to offer this Coach now; None when there is nothing to suggest."""
    if not rules.cardio_steps_enabled() or not coach_controls_program(assignment, program):
        return None
    step = cardio_steps.program_step(program)
    if step is None or final_week_is_complete(
        program, ledger.completed_program_days(int(program.version))
    ):
        return None
    latest = ledger.get_latest_cardio_step_change()
    rows = _sessions_on_step(ledger, latest, step)
    if not rows:
        return None
    sessions = cardio_steps.cardio_sessions(program, rows)
    last_day = _day(rows[-1]["session_date"])
    days_without_cardio = (today - _day(ledger.last_cardio_date())).days
    if days_without_cardio >= rules.BREAK_DAYS:
        # After a break the walk only gets easier, whatever the last workouts said.
        change = rules.change_after_break(step, days_without_cardio)
    else:
        change = rules.next_change(
            step, sessions, days_on_step=(last_day - _started(latest, step, rows)).days,
            has_pain=cardio_steps.has_walking_pain(ledger),
        )
    if change is None:
        return None
    reason = change.reason
    if reason == rules.REASON_TOO_HARD and not (
        len(sessions) > 1 and sessions[-2].feel == "too_hard"
    ):
        reason = REASON_TOO_HARD_SHORT
    return {
        "program_version": int(program.version),
        "from_step": step,
        "to_step": change.step,
        "reason": reason,
        "before": rules.step_settings(step),
        "now": rules.step_settings(change.step),
    }


def decide(
    db: Any, coach_account_id: str, assignment_id: str, *,
    program_version: int, to_step: int, use: bool,
) -> bool:
    """Takes or puts off the suggestion. False when the Coach has no such active assignment."""
    authorized = authorized_player_ledger(db, coach_account_id, assignment_id)
    if authorized is None:
        return False
    ledger, context = authorized
    published = None
    with ledger:
        today = local_today(db, context["player"]["ledger_id"], ledger=ledger)
        with ledger.ledger_transaction():
            program = ledger.get_active_program()
            current = suggestion(ledger, context["assignment"], program, today)
            if current is None or (current["program_version"], current["to_step"]) != (
                program_version, to_step
            ):
                raise SuggestionChanged("The suggestion changed.")
            step = current["from_step"]
            if use:
                reason = (
                    rules.REASON_TOO_HARD if current["reason"] == REASON_TOO_HARD_SHORT
                    else current["reason"]
                )
                cardio_steps.save_step(
                    ledger, program, step, rules.StepChange(to_step, reason),
                    coach_account_id=coach_account_id,
                )
                published = ledger.get_active_program()
            ledger.add_cardio_step_change(
                from_step=step, to_step=to_step if use else step,
                reason=rules.REASON_COACH_USED if use else rules.REASON_COACH_KEPT,
                program_version=int((published or program).version),
                after_entry_id=ledger.last_cardio_entry_id(), started_on=today.isoformat(),
            )
    if published is not None:
        create_program_published_notice(db, context, published.version, datetime.now(UTC))
    return True


def _sessions_on_step(
    ledger: Any, latest: dict[str, Any] | None, step: int
) -> list[dict[str, Any]]:
    """The latest unbroken run of treadmill sessions whose Program had this step.

    A Coach's edit makes a new version, so the run goes on across versions while
    the walk stays the same.
    """
    steps: dict[int | None, int | None] = {}
    run: list[dict[str, Any]] = []
    rows = ledger.list_treadmill_sessions(
        after_entry_id=int(latest["after_entry_id"]) if latest else 0, from_version=None
    )
    for row in reversed(rows):
        version = row["program_version"]
        if version not in steps:
            steps[version] = (
                None if version is None
                else cardio_steps.program_step(ledger.get_program_by_version(int(version)))
            )
        if steps[version] != step:
            break
        run.append(row)
    return run[::-1]


def _started(latest: dict[str, Any] | None, step: int, rows: list[dict[str, Any]]) -> date:
    first = _day(rows[0]["session_date"])
    if latest is None or latest["to_step"] != step:
        return first
    return min(first, _day(latest["started_on"]))


def _day(value: Any) -> date:
    return date.fromisoformat(str(value)[:10])
