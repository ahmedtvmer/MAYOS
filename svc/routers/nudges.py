"""A way forward from a nudge or the Needs attention card (#983).

* Tomorrow: today's session moves to tomorrow. Today becomes a one-day
  training pause, so it is not counted against the lifter; the program keeps
  the same next session. Undo (#1320) takes that move back for the rest of
  the day; training today cancels it too (``service.workouts``).
* Pause week: a busy week neither breaks nor extends the Weekly streak. The
  pause covers the whole Saturday-to-Friday week when nothing was trained in
  it yet, otherwise today to Friday.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request

from service.attendance import moved_workouts_enabled
from service.schedule import current_schedule
from service.training_status import saturday_week_start
from svc.dependencies import VerifiedPlayer, get_db, get_verified_player
from svc.rate_limit import ASSIGNMENT_MUTATE_LIMIT, limiter

router = APIRouter(prefix="/nudges", tags=["nudges"])
Player = Annotated[VerifiedPlayer, Depends(get_verified_player)]
Store = Annotated[Any, Depends(get_db)]


def _pause(db: Any, ledger_id: str, *, whole_week: bool) -> dict[str, Any]:
    now_iso = datetime.now(UTC).isoformat()
    with db.open_ledger(ledger_id) as ledger:
        _, today = current_schedule(db, ledger_id, ledger=ledger)
        trained = {str(day)[:10] for day in ledger.list_performed_dates()}
        if not whole_week:
            today_iso = today.isoformat()
            if today_iso in trained:
                raise HTTPException(409, "Today's workout is already logged.")
            if moved_workouts_enabled():
                tomorrow_iso = (today + timedelta(days=1)).isoformat()
                pauses = ledger.list_training_pauses(ledger_id)
                existing = next(
                    (
                        pause
                        for pause in pauses
                        if pause["starts_on"] == today_iso
                        and pause["ends_on"] == today_iso
                        and pause.get("moved_to") == tomorrow_iso
                    ),
                    None,
                )
                if existing is not None:
                    return {"pause": existing}
                pause = ledger.schedule_training_pause(
                    ledger_id, today_iso, today_iso, now_iso, moved_to=tomorrow_iso
                )
                return {"pause": pause}
            starts_on = ends_on = today
        else:
            week_start = saturday_week_start(today)
            ends_on = week_start + timedelta(days=6)
            in_week = any(week_start.isoformat() <= day <= ends_on.isoformat() for day in trained)
            starts_on = today if in_week else week_start
        pause = ledger.schedule_training_pause(ledger_id, starts_on.isoformat(), ends_on.isoformat(), now_iso)
    return {"pause": pause}


def _undo_tomorrow(db: Any, ledger_id: str) -> dict[str, Any]:
    with db.open_ledger(ledger_id) as ledger:
        _, today = current_schedule(db, ledger_id, ledger=ledger)
        with ledger.ledger_transaction():
            undone = ledger.cancel_moved_workout(ledger_id, today.isoformat())
    return {"undone": undone}


@router.post("/tomorrow")
@limiter.limit(ASSIGNMENT_MUTATE_LIMIT)
async def tomorrow(request: Request, player: Player, db: Store):
    return await asyncio.to_thread(_pause, db, str(player), whole_week=False)


@router.delete("/tomorrow")
@limiter.limit(ASSIGNMENT_MUTATE_LIMIT)
async def undo_tomorrow(request: Request, player: Player, db: Store):
    """Takes back today's move; ``undone`` is false when today has none (#1320)."""
    return await asyncio.to_thread(_undo_tomorrow, db, str(player))


@router.post("/pause-week")
@limiter.limit(ASSIGNMENT_MUTATE_LIMIT)
async def pause_week(request: Request, player: Player, db: Store):
    return await asyncio.to_thread(_pause, db, str(player), whole_week=True)
