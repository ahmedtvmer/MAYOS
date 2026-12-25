"""Player Nutrition setup and read endpoints."""

import asyncio
import logging
from datetime import UTC, date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from service import analytics, nutrition as nutrition_service
from service import nutrition_alerts, meals
from service.weight_history import player_local_date
from svc.dependencies import account_id_of, get_db, get_ledger, get_verified_player
from svc.schemas import (
    FoodPriceIn,
    NutritionActivityIn,
    NutritionAdherenceIn,
    NutritionDayTypeIn,
    NutritionGoalSaveIn,
    NutritionPaceIn,
    NutritionPaceProposalDecisionIn,
    NutritionSetupIn,
    LogPlannedMealIn,
    LowBudgetIn,
    MealOfferAnswerIn,
    ShoppingListTickIn,
    WeeklyBudgetIn,
)

router = APIRouter(prefix="/nutrition", tags=["nutrition"])
logger = logging.getLogger(__name__)


@router.get("/meals")
async def read_meals(request: Request,
                     player: Annotated[Any, Depends(get_verified_player)],
                     ledger: Annotated[Any, Depends(get_ledger)],
                     db: Annotated[Any, Depends(get_db)]):
    today, assignment, _language = _player_context(player, ledger, db, request)
    state = await asyncio.to_thread(meals.read, ledger, today)
    _apply_meal_permissions(state, ledger, assignment)
    if state.get("status") != "ready":
        request.state.activity_skip = True
    return state


@router.put("/day-type")
async def set_day_type(
    request: Request,
    body: NutritionDayTypeIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    today, assignment, _language = _player_context(player, ledger, db, request)
    try:
        await asyncio.to_thread(
            nutrition_service.set_day_type, ledger, today, body.date, body.day_type
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    state = await asyncio.to_thread(meals.read, ledger, today)
    _apply_meal_permissions(state, ledger, assignment)
    return state


@router.delete("/day-type")
async def clear_day_type(
    request: Request,
    entry_date: Annotated[date, Query(alias="date")],
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    today, assignment, _language = _player_context(player, ledger, db, request)
    try:
        await asyncio.to_thread(nutrition_service.clear_day_type, ledger, today, entry_date)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    state = await asyncio.to_thread(meals.read, ledger, today)
    _apply_meal_permissions(state, ledger, assignment)
    return state


@router.get("/day-comparison")
async def read_day_comparison(
    request: Request,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    today, _assignment, _language = _player_context(player, ledger, db, request)
    try:
        return await asyncio.to_thread(meals.day_comparison, ledger, today)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from None


@router.post("/training-days-prompt/seen", status_code=204)
async def mark_training_days_prompt_seen(
    ledger: Annotated[Any, Depends(get_ledger)],
):
    await asyncio.to_thread(ledger.record_training_days_prompt_seen)
    return Response(status_code=204)


@router.get("/weekly-cost")
async def read_weekly_cost(player: Annotated[Any, Depends(get_verified_player)],
                           ledger: Annotated[Any, Depends(get_ledger)],
                           db: Annotated[Any, Depends(get_db)]):
    """The plan's weekly food cost, computed by code (#978). Read-only."""
    from service import food_budget

    return await asyncio.to_thread(food_budget.weekly_food_cost, ledger, db)


@router.get("/shopping-list")
async def read_shopping_list(
    request: Request,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
    preview: Annotated[bool, Query()] = False,
):
    """7-day Shopping list from the Player's Nutrition plan (#1157)."""
    from service import shopping_list

    def _run():
        today = player_local_date(ledger, str(player))
        return shopping_list.read_shopping_list(ledger, db, today, preview=preview)

    result = await asyncio.to_thread(_run)
    if preview or result.get("state") != "ready":
        request.state.activity_skip = True
    return result


@router.put("/shopping-list/items")
async def set_shopping_list_item(
    body: ShoppingListTickIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    """Tick or untick one item on the Shopping list (#1157)."""
    from service import shopping_list

    def _run():
        today = player_local_date(ledger, str(player))
        return shopping_list.set_shopping_list_item_tick(
            ledger, db, today, body.key, body.ticked
        )

    try:
        return await asyncio.to_thread(_run)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from None


@router.post("/shopping-list/start")
async def start_shopping_list(
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    """Start a fresh 7-day Shopping list at today and clear ticks (#1157)."""
    from service import shopping_list

    def _run():
        today = player_local_date(ledger, str(player))
        return shopping_list.start_new_shopping_list(ledger, db, today)

    return await asyncio.to_thread(_run)


@router.get("/food-prices")
async def list_food_prices(ledger: Annotated[Any, Depends(get_ledger)]):
    """The lifter's own food prices; each overrides the MAYOS list (#978, #1157)."""
    from service import food_budget

    return {"prices": await asyncio.to_thread(food_budget.list_player_food_prices, ledger)}


@router.get("/food-prices/{food_id}")
async def read_food_price(
    food_id: str,
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    """Price-sheet details for one food (#1157)."""
    from service import food_budget

    try:
        return await asyncio.to_thread(food_budget.food_price_detail, ledger, db, food_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from None


@router.put("/food-prices/{food_id}")
async def set_food_price(body: FoodPriceIn,
                         food_id: str,
                         player: Annotated[Any, Depends(get_verified_player)],
                         ledger: Annotated[Any, Depends(get_ledger)],
                         db: Annotated[Any, Depends(get_db)]):
    from service import players_prices

    def _run():
        saved = ledger.upsert_food_price_override(
            food_id,
            body.price_egp,
            unit=body.unit,
            basis=body.basis,
        )
        players_prices.sync_player_price_change(db, account_id_of(player), ledger, food_id)
        return saved

    try:
        return await asyncio.to_thread(_run)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None


@router.delete("/food-prices/{food_id}")
async def delete_food_price(food_id: str,
                            player: Annotated[Any, Depends(get_verified_player)],
                            ledger: Annotated[Any, Depends(get_ledger)],
                            db: Annotated[Any, Depends(get_db)]):
    from service import players_prices

    def _run():
        deleted = ledger.delete_food_price_override(food_id)
        if deleted:
            players_prices.sync_player_price_change(db, account_id_of(player), ledger, food_id)
        return deleted

    deleted = await asyncio.to_thread(_run)
    if not deleted:
        raise HTTPException(status_code=404, detail="No price set for this food.")
    return {"deleted": True}


@router.get("/budget")
async def read_budget(
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    """The weekly food budget, the Low budget button and what each rule costs (#1192)."""
    from service import low_budget

    return await asyncio.to_thread(low_budget.read, ledger, db)


async def _change_budget(request: Request, player: Any, ledger: Any, db: Any, change) -> dict[str, Any]:
    """Run one budget change off the event loop and return the budget as it is now."""
    from service import low_budget
    from service.messages import MessageMetadata
    from svc.errors import message_http_exception

    _today, assignment, _language = _player_context(player, ledger, db, request)
    _require_player_authority(ledger, assignment)

    def _run():
        change(low_budget)
        return low_budget.read(ledger, db)

    try:
        return await asyncio.to_thread(_run)
    except low_budget.LowBudgetError as error:
        raise message_http_exception(
            error.status_code, str(error), MessageMetadata(error.message_code),
        ) from None


@router.put("/budget")
async def set_budget(request: Request,
                     body: WeeklyBudgetIn,
                     player: Annotated[Any, Depends(get_verified_player)],
                     ledger: Annotated[Any, Depends(get_ledger)],
                     db: Annotated[Any, Depends(get_db)]):
    return await _change_budget(
        request, player, ledger, db,
        lambda low_budget: low_budget.set_weekly_budget(ledger, db, body.weekly_budget_egp),
    )


@router.put("/budget/low")
async def set_low_budget(request: Request,
                         body: LowBudgetIn,
                         player: Annotated[Any, Depends(get_verified_player)],
                         ledger: Annotated[Any, Depends(get_ledger)],
                         db: Annotated[Any, Depends(get_db)]):
    return await _change_budget(
        request, player, ledger, db,
        lambda low_budget: low_budget.set_low_budget(ledger, db, body.enabled),
    )


@router.get("/meals/offer")
async def read_meal_offer(ledger: Annotated[Any, Depends(get_ledger)]):
    """Whether the Player's saved meals can be rebuilt under newer meal rules (#1159)."""
    from service import meal_offer

    return await asyncio.to_thread(meal_offer.read, ledger)


@router.post("/meals/offer")
async def answer_meal_offer(request: Request,
                            body: MealOfferAnswerIn,
                            player: Annotated[Any, Depends(get_verified_player)],
                            ledger: Annotated[Any, Depends(get_ledger)],
                            db: Annotated[Any, Depends(get_db)]):
    """Yes rebuilds the meals for the same targets; No keeps them until the rules change (#1159)."""
    from service import meal_offer
    from service.messages import MessageMetadata
    from svc.errors import message_http_exception

    _today, assignment, _language = _player_context(player, ledger, db, request)
    _require_player_authority(ledger, assignment)
    answer = meal_offer.accept if body.accept else meal_offer.decline
    try:
        return await asyncio.to_thread(answer, ledger, body.plan_version_id)
    except meal_offer.MealOfferError as error:
        raise message_http_exception(
            409, str(error), MessageMetadata(error.message_code),
        ) from None


@router.post("/meals/enable")
async def enable_meals(request: Request,
                       player: Annotated[Any, Depends(get_verified_player)],
                       ledger: Annotated[Any, Depends(get_ledger)],
                       db: Annotated[Any, Depends(get_db)]):
    today, assignment, _language = _player_context(player, ledger, db, request)
    _require_player_authority(ledger, assignment)
    previous = ledger.get_active_nutrition_plan()
    try:
        state = await asyncio.to_thread(meals.enable, ledger, today)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    if previous is not None and previous["id"] != state["plan_version_id"]:
        analytics.capture_for_request(request, analytics.AnalyticsEvent(
            account_id=account_id_of(player), event="nutrition_meals_turned_on",
            domain_key=f"{player}:meals:{state['plan_version_id']}", role="player", properties={},
        ))
    _apply_meal_permissions(state, ledger, assignment)
    return state


@router.post("/meals/disable")
async def disable_meals(request: Request,
                        player: Annotated[Any, Depends(get_verified_player)],
                        ledger: Annotated[Any, Depends(get_ledger)],
                        db: Annotated[Any, Depends(get_db)]):
    today, assignment, _language = _player_context(player, ledger, db, request)
    _require_player_authority(ledger, assignment)
    previous = ledger.get_active_nutrition_plan()
    try:
        state = await asyncio.to_thread(meals.disable, ledger, today)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    version_id = state.get("plan_version_id")
    if previous is not None and version_id is not None and previous["id"] != version_id:
        analytics.capture_for_request(request, analytics.AnalyticsEvent(
            account_id=account_id_of(player), event="nutrition_meals_turned_off",
            domain_key=f"{player}:meals:{version_id}", role="player", properties={},
        ))
    _apply_meal_permissions(state, ledger, assignment)
    return state


def _apply_meal_permissions(state, ledger, assignment):
    state["can_enable"] = not _coach_holds_authority(ledger.get_active_nutrition_plan(), assignment)
    state["can_request_swap"] = not state["can_enable"] and state["status"] == "ready"


@router.post("/meals/log", status_code=201)
async def log_planned_meal(request: Request, body: LogPlannedMealIn,
                           player: Annotated[Any, Depends(get_verified_player)],
                           ledger: Annotated[Any, Depends(get_ledger)]):
    today = player_local_date(ledger, str(player))
    try:
        entries = await asyncio.to_thread(meals.log_meal, ledger, meals.LogMealCommand(
            body.slot, body.plan_version_id, body.entry_date, today))
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    for entry in entries:
        analytics.capture_for_request(request, analytics.AnalyticsEvent(
            account_id=account_id_of(player), event="food_logged", role="player",
            domain_key=f"{player}:food:{entry['id']}",
            properties={"food_kind": entry["kind"], "meal_label": entry["meal_label"]},
        ))
    return {"entries": entries}


def _player_context(player: Any, ledger: Any, db: Any, request: Request | None = None):
    today = player_local_date(ledger, str(player))
    assignment = db.get_active_assignment_for_player(account_id_of(player))
    language = "ar" if request and request.headers.get("accept-language", "").lower().startswith("ar") else "en"
    return today, assignment, language


def _coach_holds_authority(active_plan: Any, assignment: dict[str, Any] | None) -> bool:
    return bool(
        active_plan is not None and assignment is not None
        and active_plan["author"] == "Coach"
        and active_plan["authority_assignment_id"] == assignment["assignment_id"]
    )


def _apply_authority_view(state: dict[str, Any], assignment: dict[str, Any] | None) -> None:
    coach_holds_authority = (
        assignment is not None
        and state.get("author") == "Coach"
        and state.get("authority_assignment_id") == assignment["assignment_id"]
    )
    state["authority"] = "coach" if coach_holds_authority else "player"
    state.pop("authority_assignment_id", None)


def _require_player_authority(ledger: Any, assignment: dict[str, Any] | None) -> None:
    if _coach_holds_authority(ledger.get_active_nutrition_plan(), assignment):
        raise HTTPException(
            status_code=403,
            detail="Your Coach controls Nutrition targets while the Assignment is active.",
        )


@router.post("/setup")
async def setup_nutrition(
    request: Request,
    body: NutritionSetupIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    today, assignment, language = _player_context(player, ledger, db, request)
    _require_player_authority(ledger, assignment)
    try:
        setup_state = await asyncio.to_thread(
            nutrition_service.setup, ledger,
            {**body.model_dump(), "screening": body.screening.model_dump(), "language": language},
            today,
        )
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    if setup_state["state"] != "incomplete":
        analytics.capture_for_request(
            request,
            analytics.AnalyticsEvent(
                account_id=account_id_of(player), event="nutrition_setup_completed",
                domain_key=f"{player}:{setup_state.get('state')}:{setup_state.get('goal', 'blocked')}",
                role="player", properties={"blocked": setup_state["state"] in ("blocked", "under_18")},
            ),
        )
    state = await asyncio.to_thread(nutrition_service.read, ledger, language, today=today)
    state["today_water_glasses"] = ledger.get_water_glasses(today)
    state["coach_sees_adherence"] = assignment is not None
    _apply_authority_view(state, assignment)
    return state


@router.get("")
async def read_nutrition(
    request: Request,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    today, assignment, language = _player_context(player, ledger, db, request)
    state = await asyncio.to_thread(nutrition_service.read, ledger, language, today=today)
    state["today_water_glasses"] = ledger.get_water_glasses(today)
    state["coach_sees_adherence"] = assignment is not None
    _apply_authority_view(state, assignment)
    return state


@router.put("/adherence")
async def log_adherence(
    request: Request,
    body: NutritionAdherenceIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    today, assignment, _language = _player_context(player, ledger, db, request)
    try:
        state, updated_at = await asyncio.to_thread(
            nutrition_service.log_adherence, ledger, body.value, today, body.entry_date
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    if assignment is not None:
        try:
            await asyncio.to_thread(
                nutrition_alerts.evaluate_assignment, db, assignment, datetime.now(UTC)
            )
        except Exception:
            logger.exception("Nutrition alert evaluation failed after adherence write")
    state["coach_sees_adherence"] = assignment is not None
    _apply_authority_view(state, assignment)
    analytics.capture_for_request(request, analytics.AnalyticsEvent(
        account_id=account_id_of(player), event="nutrition_adherence_logged",
        domain_key=f"{player}:{(body.entry_date or today).isoformat()}:{body.value}:{updated_at}", role="player",
        properties={"value": body.value},
    ))
    return state


@router.post("/water")
async def add_water_glass(
    request: Request,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    today, assignment, _language = _player_context(player, ledger, db)
    try:
        count, updated_at = await asyncio.to_thread(nutrition_service.change_water, ledger, today, 1)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    analytics.capture_for_request(request, analytics.AnalyticsEvent(
        account_id=account_id_of(player), event="water_log_changed",
        domain_key=f"{player}:{today.isoformat()}:{count}:{updated_at}", role="player",
        properties={"water_glasses": count},
    ))
    return {"today_water_glasses": count}


@router.delete("/water")
async def undo_water_glass(
    request: Request,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    today, _assignment, _language = _player_context(player, ledger, db)
    try:
        count, updated_at = await asyncio.to_thread(nutrition_service.change_water, ledger, today, -1)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    analytics.capture_for_request(request, analytics.AnalyticsEvent(
        account_id=account_id_of(player), event="water_log_changed",
        domain_key=f"{player}:{today.isoformat()}:{count}:{updated_at}", role="player",
        properties={"water_glasses": count},
    ))
    return {"today_water_glasses": count}


@router.put("/activity")
async def update_activity(
    body: NutritionActivityIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    today, assignment, _language = _player_context(player, ledger, db)
    _require_player_authority(ledger, assignment)
    state = await asyncio.to_thread(
        nutrition_service.update_activity, ledger, body.daily_activity, today
    )
    state["coach_sees_adherence"] = assignment is not None
    _apply_authority_view(state, assignment)
    return state


@router.post("/preview")
async def preview_nutrition(
    body: NutritionPaceIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    today, _assignment, _language = _player_context(player, ledger, db)
    return await asyncio.to_thread(nutrition_service.preview, ledger, body.goal, body.intensity, today)


@router.put("/goal")
async def save_nutrition_goal(
    request: Request,
    body: NutritionGoalSaveIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    today, assignment, _language = _player_context(player, ledger, db, request)
    _require_player_authority(ledger, assignment)
    previous_plan = await asyncio.to_thread(ledger.get_active_nutrition_plan)
    try:
        result = await asyncio.to_thread(
            nutrition_service.save_goal, ledger, body.goal, body.intensity, today,
            body.screening.model_dump() if body.screening else None,
        )
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    result["coach_sees_adherence"] = assignment is not None
    _apply_authority_view(result, assignment)
    if result.get("state") == "ready":
        active_plan = await asyncio.to_thread(ledger.get_active_nutrition_plan)
        if previous_plan is None or active_plan["id"] != previous_plan["id"]:
            analytics.capture_for_request(request, analytics.AnalyticsEvent(
                account_id=account_id_of(player), event="nutrition_goal_saved",
                domain_key=f"{player}:{active_plan['id']}", role="player",
                properties={"goal": result["goal"], "intensity": result.get("intensity") or "none",
                            "floor_applied": result["targets"]["floor_applied"]},
            ))
    return result


@router.post("/goal-offer/dismiss")
async def dismiss_goal_offer(
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    today, assignment, _language = _player_context(player, ledger, db)
    _require_player_authority(ledger, assignment)
    result = await asyncio.to_thread(nutrition_service.dismiss_goal_offer, ledger, today)
    result["coach_sees_adherence"] = assignment is not None
    _apply_authority_view(result, assignment)
    return result


@router.post("/pace-proposals/{proposal_id}/decision")
async def decide_pace_proposal(
    request: Request,
    proposal_id: int,
    body: NutritionPaceProposalDecisionIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    today, assignment, _language = _player_context(player, ledger, db, request)
    _require_player_authority(ledger, assignment)
    try:
        result = await asyncio.to_thread(
            nutrition_service.decide_pace_proposal, ledger,
            nutrition_service.PaceProposalDecision(
                proposal_id, body.decision, "player", None, today),
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    _apply_authority_view(result, assignment)
    analytics.capture_for_request(request, analytics.AnalyticsEvent(
        account_id=account_id_of(player), event="nutrition_pace_proposal_decided",
        domain_key=f"{player}:pace:{proposal_id}:{body.decision}:player", role="player",
        properties={"proposal_decision": body.decision, "decision_actor": "player"},
    ))
    return result
