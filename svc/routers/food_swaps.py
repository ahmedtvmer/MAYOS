"""Player-only permanent and today-only Food swaps, guarded by the authored plan version."""

import asyncio
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from service import analytics, food_swaps
from service.messages import MessageMetadata
from service.weight_history import player_local_date
from svc.dependencies import account_id_of
from svc.errors import message_http_exception
from svc.food_swap_schemas import (
    FoodSwapCandidatesOut,
    FoodSwapIn,
    FoodSwapTargetIn,
    TodaySwapUndoIn,
)
from svc.routers.food_log import Ledger, Player, Store

router = APIRouter(prefix="/nutrition/meals", tags=["nutrition"])


def _http_error(error):
    status_code = 403 if isinstance(error, PermissionError) else 409
    message_code = getattr(error, "message_code", None)
    if message_code:
        return message_http_exception(status_code, str(error), MessageMetadata(message_code))
    return HTTPException(status_code=status_code, detail=str(error))


@router.get("/swap-candidates", response_model=FoodSwapCandidatesOut)
async def swap_candidates(player: Player, ledger: Ledger, db: Store,
                          target: Annotated[FoodSwapTargetIn, Depends()],
                          q: str = Query(default="", max_length=200),
                          scope: Literal["always", "today"] = Query(default="always")):
    today = player_local_date(ledger, str(player))
    try:
        return await asyncio.to_thread(food_swaps.candidates, db, ledger,
                                       food_swaps.SwapTarget(**target.model_dump()), q,
                                       scope=scope, today=today)
    except (PermissionError, ValueError) as error:
        raise _http_error(error) from None


@router.post("/swap", status_code=201)
async def swap_food(request: Request, body: FoodSwapIn, player: Player, ledger: Ledger):
    target = food_swaps.SwapTarget(**body.model_dump(exclude={"food_id", "scope", "entry_date"}))
    try:
        if body.scope == "today":
            today = player_local_date(ledger, str(player))
            command = food_swaps.TodaySwapCommand(target, body.food_id, body.entry_date)
            saved = await asyncio.to_thread(food_swaps.make_today_swap, ledger, command, today)
            domain_key = (
                f"{player}:today-swap:{body.entry_date.isoformat()}:"
                f"{body.slot}:{body.role}:{body.food_id}"
            )
        else:
            command = food_swaps.SwapCommand(target, body.food_id)
            saved = await asyncio.to_thread(food_swaps.make_swap, ledger, command)
            domain_key = f"{player}:food-swap:{saved['plan_version_id']}"
    except (PermissionError, ValueError) as error:
        raise _http_error(error) from None
    analytics.capture_for_request(request, analytics.AnalyticsEvent(
        account_id=account_id_of(player), event="nutrition_food_swapped", role="player",
        domain_key=domain_key, properties={},
    ))
    return saved


@router.delete("/swap")
async def undo_today_swap(player: Player, ledger: Ledger,
                          target: Annotated[TodaySwapUndoIn, Depends()]):
    today = player_local_date(ledger, str(player))
    try:
        return await asyncio.to_thread(
            food_swaps.undo_today_swap,
            ledger,
            today,
            target.entry_date,
            target.day_type,
            target.slot,
            target.role,
        )
    except (PermissionError, ValueError) as error:
        raise _http_error(error) from None
