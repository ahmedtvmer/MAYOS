"""The Player's own foods and grams for a planned meal: read, check, then save (#1271)."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from service import analytics, meal_edit
from service.weight_history import player_local_date
from svc.dependencies import account_id_of
from svc.meal_edit_schemas import MealEditIn, MealTargetIn
from svc.routers.food_log import Ledger, Player, Store
from svc.routers.food_swaps import _http_error

router = APIRouter(prefix="/nutrition/meals/edit", tags=["nutrition"])


async def _run(call, *args):
    try:
        return await asyncio.to_thread(call, *args)
    except (PermissionError, ValueError) as error:
        raise _http_error(error) from None


def _edit(body: MealEditIn) -> meal_edit.MealEdit:
    return meal_edit.MealEdit(
        target=meal_edit.MealTarget(body.plan_version_id, body.day_type, body.slot),
        scope=body.scope,
        foods=tuple((food.food_id, food.grams) for food in body.foods),
        entry_date=body.entry_date,
    )


@router.get("")
async def read_meal(player: Player, ledger: Ledger, target: Annotated[MealTargetIn, Depends()]):
    today = player_local_date(ledger, str(player))
    return await _run(meal_edit.read, ledger, meal_edit.MealTarget(**target.model_dump()), today)


@router.get("/foods")
async def foods_to_add(_player: Player, ledger: Ledger, db: Store, q: str = Query(default="", max_length=200)):
    return {"foods": await _run(meal_edit.foods_to_add, ledger, db, q)}


@router.post("/preview")
async def preview_meal(body: MealEditIn, player: Player, ledger: Ledger, db: Store):
    today = player_local_date(ledger, str(player))
    return await _run(meal_edit.preview, ledger, db, _edit(body), today)


@router.post("", status_code=201)
async def save_meal(request: Request, body: MealEditIn, player: Player, ledger: Ledger):
    today = player_local_date(ledger, str(player))
    saved = await _run(meal_edit.save, ledger, _edit(body), today)
    changed = f"{body.entry_date}:{body.slot}" if body.scope == "today" else saved["plan_version_id"]
    analytics.capture_for_request(request, analytics.AnalyticsEvent(
        account_id=account_id_of(player), event="nutrition_meal_edited", role="player",
        domain_key=f"{player}:meal-edit:{changed}", properties={},
    ))
    return saved
