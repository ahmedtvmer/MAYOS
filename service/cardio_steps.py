"""Moves the fat-loss walk between steps and says why (#1337).

A step change is saved as a new Program version, like any Program edit, so every
past workout keeps the walk and the Cardio calories it was logged against.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import date
from typing import Any

from agent.program_rationale import CARDIO_FAT_LOSS_FINISHER
from agent.program_weeks import final_week_is_complete, flatten_program_days
from core import cardio_steps as rules
from utils.logger import MayosLogger

logger = MayosLogger().get_logger(__name__)

#: Pain here stops a step up until the injury is resolved.
WALKING_PAIN_AREAS = frozenset({"knee", "hip", "lower_back", "ankle"})


class CardioStepError(ValueError):
    """The Player's walk can't be changed right now."""


def program_step(program: Any) -> int | None:
    """The step of the Program's walk; None when no day has one of our walks."""
    if program is None:
        return None
    return next((step for day in program.days if (step := rules.step_of(day.cardio))), None)


def step_for_new_program(ledger: Any) -> int | None:
    """The step a new fat-loss Program starts on; None keeps the default walk."""
    if not rules.cardio_steps_enabled() or ledger is None:
        return None
    latest = ledger.get_latest_cardio_step_change()
    if latest is not None:
        return int(latest["to_step"])
    return program_step(ledger.get_active_program()) or rules.FIRST_STEP


def state(ledger: Any, program: Any, *, player_controls: bool) -> dict[str, Any] | None:
    """What the app shows: the step, whether to ask the start question, and a new change."""
    step = program_step(program)
    if step is None or not rules.cardio_steps_enabled():
        return None
    if not player_controls:
        # The app still asks how the walk felt, so the Coach can get a suggestion.
        return {"step": step, "ask_start": False, "change": None}
    latest = ledger.get_latest_cardio_step_change()
    change = None
    if latest is not None and _can_turn_back(latest, step) and not _sessions_since(ledger, latest):
        change = {key: latest[key] for key in ("id", "from_step", "to_step", "reason")}
        change["before"] = rules.step_settings(int(latest["from_step"]))
        change["now"] = rules.step_settings(int(latest["to_step"]))
    return {
        "step": step,
        "ask_start": latest is None and step != rules.DEFAULT_WALK_STEP,
        "change": change,
    }


def answer_start(db: Any, ledger: Any, account_id: str, feel: str, today: date) -> Any:
    """Puts the walk on the step the Player's answer gives."""
    with ledger.ledger_transaction():
        program, step = _changeable_program(db, ledger, account_id)
        if ledger.get_latest_cardio_step_change() is not None or step == rules.DEFAULT_WALK_STEP:
            raise CardioStepError("The starting walk is already set.")
        profile = ledger.get_player_profile() or {}
        target = rules.start_step(
            feel, height_cm=profile.get("height_cm"), weight_kg=profile.get("weight_kg")
        )
        _apply(ledger, program, step, rules.StepChange(target, rules.REASON_START), today)
        return ledger.get_active_program()


def keep_old(db: Any, ledger: Any, account_id: str, change_id: int, today: date) -> Any:
    """Turns back the last change MAYOS made, and starts counting again."""
    with ledger.ledger_transaction():
        program, step = _changeable_program(db, ledger, account_id)
        latest = ledger.get_latest_cardio_step_change()
        if latest is None or latest["id"] != change_id or not _can_turn_back(latest, step):
            raise CardioStepError("That change was already replaced.")
        _apply(
            ledger, program, step,
            rules.StepChange(int(latest["from_step"]), rules.REASON_KEPT_OLD), today,
        )
        return ledger.get_active_program()


def after_session(
    db: Any, ledger: Any, account_id: str | None, session_id: str, performed_date: str
) -> None:
    """Best-effort: moves the walk after a workout. The workout is already saved."""
    if not rules.cardio_steps_enabled():
        return
    try:
        with ledger.ledger_transaction():
            _evaluate_session(
                db, ledger, account_id, session_id, date.fromisoformat(performed_date[:10])
            )
    except Exception:
        logger.exception("Cardio step check failed after workout commit")


def check_break(db: Any, ledger: Any, account_id: str | None, today: date) -> bool:
    """Makes the walk easier once after two weeks without cardio. True when it changed."""
    if not rules.cardio_steps_enabled():
        return False
    # Most reads stop here, without taking the ledger's write lock.
    if _break_change(ledger, ledger.get_active_program_view(), today) is None:
        return False
    with ledger.ledger_transaction():
        program = ledger.get_active_program()
        change = _break_change(ledger, program, today)
        if change is None or not _may_change(db, ledger, account_id, program):
            return False
        _apply(ledger, program, program_step(program), change, today)
        return True


def _break_change(ledger: Any, program: Any, today: date) -> rules.StepChange | None:
    step = program_step(program)
    latest = ledger.get_latest_cardio_step_change()
    if step is None or latest is None:
        return None
    last_cardio = ledger.last_cardio_date()
    started_on = str(latest["started_on"])
    if latest["reason"] == rules.REASON_BREAK and (last_cardio or "") <= started_on:
        return None
    since = max(started_on, str(last_cardio or started_on))
    return rules.change_after_break(step, (today - date.fromisoformat(since[:10])).days)


def _evaluate_session(
    db: Any, ledger: Any, account_id: str | None, session_id: str, performed: date
) -> None:
    program = ledger.get_active_program()
    step = program_step(program)
    if step is None or not _may_change(db, ledger, account_id, program):
        return
    latest = ledger.get_latest_cardio_step_change()
    if latest is None:
        logged = next(
            (item for item in ledger.list_treadmill_sessions(after_entry_id=0, from_version=None)
             if item["session_id"] == session_id), None,
        )
        if logged is None:
            return
        if step == rules.DEFAULT_WALK_STEP:
            _first_answer_on_old_walk(ledger, program, logged["feel"], performed)
            return
        # No start answer counts as "not sure": the Program is already on step 1.
        ledger.add_cardio_step_change(
            from_step=step, to_step=step, reason=rules.REASON_NO_ANSWER,
            program_version=logged["program_version"],
            after_entry_id=int(logged["first_entry_id"]) - 1, started_on=performed.isoformat(),
        )
        latest = ledger.get_latest_cardio_step_change()
    rows = _sessions_since(ledger, latest)
    if not any(row["session_id"] == session_id for row in rows):
        return
    change = rules.next_change(
        step,
        cardio_sessions(program, rows),
        days_on_step=(performed - date.fromisoformat(str(latest["started_on"])[:10])).days,
        has_pain=has_walking_pain(ledger),
    )
    if change is not None:
        _apply(ledger, program, step, change, performed)


def _first_answer_on_old_walk(ledger: Any, program: Any, feel: str | None, performed: date) -> None:
    if feel is None:
        return
    step = rules.DEFAULT_WALK_STEP
    change = (
        rules.StepChange(rules.OLD_WALK_TOO_HARD_STEP, rules.REASON_OLD_WALK_TOO_HARD)
        if feel == "too_hard" else rules.StepChange(step, rules.REASON_OLD_WALK_OK)
    )
    _apply(ledger, program, step, change, performed)


def _sessions_since(ledger: Any, latest: dict[str, Any]) -> list[dict[str, Any]]:
    return ledger.list_treadmill_sessions(
        after_entry_id=int(latest["after_entry_id"]), from_version=latest["program_version"]
    )


def _can_turn_back(latest: dict[str, Any], step: int) -> bool:
    return latest["reason"] in rules.AUTOMATIC_REASONS and latest["to_step"] == step


def cardio_sessions(program: Any, rows: list[dict[str, Any]]) -> list[rules.CardioSession]:
    prescribed = next(int(day.cardio.minutes) for day in program.days if rules.step_of(day.cardio))
    return [rules.CardioSession(int(row["minutes"]), prescribed, row["feel"]) for row in rows]


def has_walking_pain(ledger: Any) -> bool:
    return any(
        record["status"] != "resolved" and record["body_area"] in WALKING_PAIN_AREAS
        for record in ledger.list_injury_records()
    )


def _may_change(db: Any, ledger: Any, account_id: str | None, program: Any) -> bool:
    from service.programs import player_controls_program

    if not player_controls_program(db, ledger, account_id, program):
        return False
    # A new version would hide the "block finished" choice, so wait for it.
    return program.version is not None and not final_week_is_complete(
        program, ledger.completed_program_days(int(program.version))
    )


def _changeable_program(db: Any, ledger: Any, account_id: str) -> tuple[Any, int]:
    program = ledger.get_active_program()
    step = program_step(program)
    if not rules.cardio_steps_enabled() or step is None:
        raise CardioStepError("Your program has no walk to change.")
    if not _may_change(db, ledger, account_id, program):
        raise CardioStepError("Your walk can't be changed right now.")
    return program, step


def _apply(ledger: Any, program: Any, step: int, change: rules.StepChange, today: date) -> None:
    version = program.version
    if change.step != step:
        save_step(ledger, program, step, change)
        version = ledger.get_active_program().version
    ledger.add_cardio_step_change(
        from_step=step, to_step=change.step, reason=change.reason, program_version=version,
        after_entry_id=ledger.last_cardio_entry_id(), started_on=today.isoformat(),
    )


def save_step(
    ledger: Any, program: Any, step: int, change: rules.StepChange,
    *, coach_account_id: str | None = None,
) -> None:
    """Saves the walk's new step as the next version; with a Coach, as their publication."""
    from service.programs import program_copy_for_new_version

    copy = program_copy_for_new_version(program)
    changed_days = set()
    for week in copy["weeks"]:
        for day in week["days"]:
            if rules.step_of(day.get("cardio")) == step:
                day["cardio"] = {**day["cardio"], **rules.step_settings(change.step)}
                changed_days.add((int(week["week_order"]), int(day["day_order"])))
    copy["days"] = flatten_program_days(copy["weeks"])
    rationale = deepcopy(copy.get("program_rationale"))
    for day in (rationale or {}).get("days", []):
        if (int(day.get("week_order", 1)), int(day.get("day_order", 0))) in changed_days:
            day["cardio"] = {
                # A Hybrid day keeps its own reason (#1339).
                "code": (day.get("cardio") or {}).get("code") or CARDIO_FAT_LOSS_FINISHER,
                "params": {"step": change.step, "reason": change.reason},
            }
    copy["program_rationale"] = rationale
    ledger.save_training_program(
        copy, published_by_coach_account_id=coach_account_id,
        starting_position=ledger.get_program_position(program),
    )
