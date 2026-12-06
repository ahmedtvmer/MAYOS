"""Player supplements and daily ticks (#975)."""

import asyncio
from datetime import date, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from service import food_log, supplements
from service.weight_history import player_local_date
from svc.dependencies import get_ledger, get_verified_player
from svc.rate_limit import ASSIGNMENT_MUTATE_LIMIT, limiter

router = APIRouter(prefix="/supplements", tags=["supplements"])
Player = Annotated[Any, Depends(get_verified_player)]
Ledger = Annotated[Any, Depends(get_ledger)]
Clock = Annotated[str, Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]


class SupplementFoodIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    energy_kcal: float = Field(ge=0, le=5000, allow_inf_nan=False)
    protein_g: float = Field(ge=0, le=5000, allow_inf_nan=False)
    carbohydrate_g: float = Field(ge=0, le=5000, allow_inf_nan=False)
    fat_g: float = Field(ge=0, le=5000, allow_inf_nan=False)


class SupplementIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=60)
    amount: float = Field(gt=0, le=10000, allow_inf_nan=False)
    unit: Literal["capsule", "tablet", "g", "scoop", "ml"]
    times: list[Clock] = Field(default_factory=list, max_length=supplements.MAX_TIMES)
    cue: Literal["after_training", "with_meal"] | None = None
    days: Literal["every_day", "training_days"] = "every_day"
    remind: StrictBool = True
    # Nutrients of one dose; set to count the supplement in the Food log.
    food: SupplementFoodIn | None = None


class DoseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entry_date: date
    dose: int = Field(ge=0, lt=supplements.MAX_TIMES)


def _error(error):
    status = 404 if isinstance(error, supplements.SupplementNotFound) else (
        403 if isinstance(error, food_log.FoodLogReadOnly) else 400)
    return HTTPException(status_code=status, detail=str(error))


@router.get("")
async def list_supplements(player: Player, ledger: Ledger, entry_date: date | None = Query(default=None)):
    today = player_local_date(ledger, str(player))
    day = entry_date or today
    if day > today or day < today - timedelta(days=1):
        raise HTTPException(status_code=400, detail="Supplements can be read for today and yesterday.")
    return {"entry_date": day.isoformat(), "supplements": await asyncio.to_thread(supplements.day, ledger, day)}


@router.post("", status_code=201)
@limiter.limit(ASSIGNMENT_MUTATE_LIMIT)
async def create_supplement(request: Request, body: SupplementIn, player: Player, ledger: Ledger):
    try:
        return await asyncio.to_thread(supplements.create, ledger, body.model_dump())
    except ValueError as error:
        raise _error(error) from None


@router.put("/{supplement_id}")
@limiter.limit(ASSIGNMENT_MUTATE_LIMIT)
async def update_supplement(request: Request, supplement_id: str, body: SupplementIn, player: Player,
                            ledger: Ledger):
    try:
        return await asyncio.to_thread(supplements.update, ledger, supplement_id, body.model_dump())
    except (ValueError, supplements.SupplementNotFound) as error:
        raise _error(error) from None


@router.delete("/{supplement_id}", status_code=204)
@limiter.limit(ASSIGNMENT_MUTATE_LIMIT)
async def archive_supplement(request: Request, supplement_id: str, player: Player, ledger: Ledger):
    try:
        await asyncio.to_thread(supplements.archive, ledger, supplement_id)
    except supplements.SupplementNotFound as error:
        raise _error(error) from None
    return Response(status_code=204)


@router.put("/{supplement_id}/doses")
@limiter.limit(ASSIGNMENT_MUTATE_LIMIT)
async def take_dose(request: Request, supplement_id: str, body: DoseIn, player: Player, ledger: Ledger):
    today = player_local_date(ledger, str(player))
    try:
        items = await asyncio.to_thread(supplements.take, ledger, supplement_id, body.entry_date, body.dose,
                                        today, food_log.local_time(ledger, str(player)))
    except (ValueError, supplements.SupplementNotFound) as error:
        raise _error(error) from None
    return {"entry_date": body.entry_date.isoformat(), "supplements": items}


@router.delete("/{supplement_id}/doses")
@limiter.limit(ASSIGNMENT_MUTATE_LIMIT)
async def untake_dose(request: Request, supplement_id: str, player: Player, ledger: Ledger,
                      entry_date: date = Query(), dose: int = Query(ge=0, lt=supplements.MAX_TIMES)):
    today = player_local_date(ledger, str(player))
    try:
        items = await asyncio.to_thread(supplements.untake, ledger, supplement_id, entry_date, dose, today)
    except ValueError as error:
        raise _error(error) from None
    return {"entry_date": entry_date.isoformat(), "supplements": items}
