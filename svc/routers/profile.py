"""Profile and coach-persona endpoints. Identity comes from the JWT, never the body."""

import asyncio
import logging
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response, status

from service import analytics, profile as profile_service
from service import injuries as injuries_service
from service import body_composition as body_composition_service
from service import weight_history as weight_history_service
from service.weight_history import player_local_date
from service.weight_history import WeightTrendQuery
from service.focus_extras import with_focus_extras
from service.programs import player_controls_program
from service import schedule as schedule_service
from service import injury_followup as injury_followup_service
from service import level as level_service
from core.level_exam import LevelAnswerError
from svc.dependencies import account_id_of, get_db, get_ledger, get_verified_player
from svc.llm import register_ai_analytics_background_tasks
from svc.schemas import (
    LevelCheckIn,
    LevelCheckOut,
    LevelChoiceIn,
    LevelChoiceOut,
    LevelOut,
    TrainingPauseStatusOut,
    PersonaUpdate,
    ProfileUpdate,
    TrainingPauseCreateOut,
    TrainingPauseIn,
    TrainingPauseListOut,
    TrainingScheduleOut,
    TrainingScheduleSetOut,
    TrainingScheduleUpdateIn,
    BodyCompositionTestIn,
    WeightEntryIn,
    WeightEntryOut,
    WeightTrendOut,
    InjuryRecordCreateIn,
    InjuryRecordOut,
    InjuryRecordUpdateIn,
    ExerciseClearanceIn,
    ExerciseClearanceOut,
)

router = APIRouter(prefix="/profile", tags=["profile"])
logger = logging.getLogger(__name__)


@router.get("")
async def read_profile(
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    profile = await asyncio.to_thread(profile_service.get_profile, db, str(player), ledger)
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No profile yet; complete onboarding.")
    return {
        **profile,
        "player_controls_program": await asyncio.to_thread(
            player_controls_program, db, ledger, account_id_of(player)
        ),
    }


@router.put("")
@router.patch("")
async def update_profile(
    request: Request,
    background_tasks: BackgroundTasks,
    body: ProfileUpdate,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    register_ai_analytics_background_tasks(request, background_tasks)
    payload = {key: value for key, value in body.model_dump().items() if value is not None}
    if "weak_points" in payload and any(
        point.get("source") == "default" for point in payload["weak_points"] or []
    ) and (ledger.get_player_profile() or {}).get("gender") != "female":
        raise HTTPException(
            status_code=422,
            detail="The default glutes Weak point is only available for female profiles.",
        )
    if "preferred_name" in body.model_fields_set:
        payload["preferred_name"] = body.preferred_name
    if "target_weight_kg" in body.model_fields_set:
        payload["target_weight_kg"] = body.target_weight_kg
    try:
        result = await asyncio.to_thread(
            profile_service.update_profile,
            db,
            str(player),
            payload,
            account_id_of(player),
            ledger,
            client=analytics.client_context(request),
            background_tasks=background_tasks,
        )
    except profile_service.ProfileRevisionConflict as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    if result.get("program") is not None:
        # The app shows this copy straight after the rebuild, tags included (#550).
        result["program"] = with_focus_extras(result["program"])
    result["profile"] = {
        **(result.get("profile") or {}),
        "player_controls_program": await asyncio.to_thread(
            player_controls_program, db, ledger, account_id_of(player)
        ),
    }
    return result


def _run_level(action, *args):
    """Runs one level action and maps its refusals."""
    try:
        return action(*args)
    except level_service.ProfileMissing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No profile yet; complete onboarding."
        ) from None
    except level_service.LevelCheckOff:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="The level check is not available."
        ) from None
    except level_service.LevelNotLower:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="A higher level needs the level check."
        ) from None
    except LevelAnswerError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None


@router.get("/level", response_model=LevelOut)
async def read_level(
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
):
    """The Player's level, where it came from and their answers (#1289)."""
    return await asyncio.to_thread(_run_level, level_service.read_level, ledger)


@router.post("/level/check", response_model=LevelCheckOut)
async def check_level(
    body: LevelCheckIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    """The next question, the lifts to confirm, or the saved result. Saves only when complete."""
    answers = {
        name: getattr(body, name)
        for name in body.model_fields_set
        if name != "confirmed_lifts" and (name == "level_lifts" or getattr(body, name) is not None)
    }
    return await asyncio.to_thread(
        _run_level, level_service.check_level, db, ledger, account_id_of(player), answers,
        tuple(body.confirmed_lifts),
    )


@router.put("/level", response_model=LevelChoiceOut)
async def choose_easier_level(
    body: LevelChoiceIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    """Moves to an easier level. A higher one needs the check."""
    return await asyncio.to_thread(
        _run_level, level_service.choose_easier_level, db, ledger, account_id_of(player), body.level
    )


@router.get("/injuries", response_model=list[InjuryRecordOut])
async def read_injuries(
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
):
    return await asyncio.to_thread(injuries_service.list_injuries, ledger)


@router.post("/injuries", response_model=InjuryRecordOut, status_code=status.HTTP_201_CREATED)
async def create_injury(
    request: Request,
    body: InjuryRecordCreateIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    try:
        record = await asyncio.to_thread(
            injuries_service.create_injury,
            db,
            ledger,
            player_account_id=account_id_of(player),
            body_area=body.body_area,
            description=body.description,
            client=analytics.client_context(request),
        )
    except injuries_service.InjuryValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This injury source was previously deleted.",
        )
    return InjuryRecordOut(**record)


@router.put("/injuries/{injury_id}", response_model=InjuryRecordOut)
async def update_injury(
    request: Request,
    injury_id: str,
    body: InjuryRecordUpdateIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    try:
        record = await asyncio.to_thread(
            injuries_service.update_injury,
            db,
            ledger,
            injury_id,
            player_account_id=account_id_of(player),
            body_area=body.body_area,
            description=body.description,
            status=body.status,
            client=analytics.client_context(request),
        )
    except injuries_service.InjuryValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Injury record not found.")
    return InjuryRecordOut(**record)


@router.delete("/injuries/{injury_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_injury(
    request: Request,
    injury_id: str,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    deleted = await asyncio.to_thread(
        injuries_service.delete_injury,
        db,
        ledger,
        injury_id,
        player_account_id=account_id_of(player),
        client=analytics.client_context(request),
    )
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Injury record not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put(
    "/injuries/{injury_id}/clearances/{clearance_id}",
    response_model=ExerciseClearanceOut,
)
async def update_exercise_clearance(
    request: Request,
    injury_id: str,
    clearance_id: str,
    body: ExerciseClearanceIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    existing = await asyncio.to_thread(ledger.get_exercise_clearance, clearance_id)
    if existing is None or str(existing["injury_id"]) != injury_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exercise clearance not found.")
    try:
        record = await asyncio.to_thread(
            injuries_service.update_exercise_clearance,
            db,
            ledger,
            clearance_id,
            player_account_id=account_id_of(player),
            exercise_name=body.exercise_name,
            original_wording=body.original_wording,
            verdict=body.verdict,
            note=body.note,
            client=analytics.client_context(request),
        )
    except injuries_service.InjuryValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
    return ExerciseClearanceOut(**record)


@router.delete("/injuries/{injury_id}/clearances/{clearance_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_exercise_clearance(
    request: Request,
    injury_id: str,
    clearance_id: str,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    existing = await asyncio.to_thread(ledger.get_exercise_clearance, clearance_id)
    if existing is None or str(existing["injury_id"]) != injury_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exercise clearance not found.")
    await asyncio.to_thread(
        injuries_service.delete_exercise_clearance,
        db,
        ledger,
        clearance_id,
        player_account_id=account_id_of(player),
        client=analytics.client_context(request),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/weight", response_model=WeightEntryOut)
async def record_weight(
    body: WeightEntryIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    """Records today's weight and updates the latest Training profile value."""
    try:
        point = await asyncio.to_thread(
            profile_service.record_weight_entry,
            db,
            ledger,
            profile_service.WeightEntryCommand(
                ledger_id=str(player),
                player_account_id=account_id_of(player),
                weight_kg=body.weight_kg,
            ),
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
    try:
        from service import nutrition as nutrition_service
        await asyncio.to_thread(nutrition_service.evaluate_pace_check, ledger, point.date)
    except Exception:
        logger.exception("Nutrition pace check failed after Weight history update")
    return WeightEntryOut(entry_date=point.date.isoformat(), weight_kg=point.weight_kg)


@router.get("/body-composition")
async def read_body_composition(
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
):
    """The Player's confirmed body composition tests, oldest first (#901)."""
    return {"tests": await asyncio.to_thread(body_composition_service.list_tests, ledger)}


@router.post("/body-composition", status_code=status.HTTP_201_CREATED)
async def add_body_composition(
    body: BodyCompositionTestIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
):
    """Saves one test the Player confirmed, from a chat photo or typed in (#901)."""
    today = player_local_date(ledger, str(player))
    try:
        saved, chat_message = await asyncio.to_thread(
            body_composition_service.add_test,
            ledger,
            body.model_dump(exclude={"card_tap"}),
            today,
            card_tap=body.card_tap,
            return_chat_message=True,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
    if chat_message:
        return {**saved, "chat_message": chat_message}
    return saved


@router.delete("/body-composition/{test_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_body_composition(
    test_id: str,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
):
    deleted = await asyncio.to_thread(body_composition_service.delete_test, ledger, test_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/weight/trend", response_model=WeightTrendOut)
async def read_weight_trend(
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
    weeks: Annotated[int, Query(ge=1, le=52)] = 8,
):
    """Returns the recent dated weight series and the current target."""
    profile = await asyncio.to_thread(profile_service.get_profile, db, str(player), ledger)
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No profile yet; complete onboarding.")
    trend = await asyncio.to_thread(
        weight_history_service.get_weight_trend,
        db,
        WeightTrendQuery(ledger_id=str(player), weeks=weeks),
        ledger,
    )
    return WeightTrendOut(
        points=[
            {"date": point.date.isoformat(), "weight_kg": point.weight_kg}
            for point in trend.points
        ],
        change_kg=trend.change_kg,
        target_weight_kg=profile.get("target_weight_kg"),
    )


@router.put("/persona")
async def update_persona(
    body: PersonaUpdate,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    return await asyncio.to_thread(
        profile_service.update_persona, db, str(player), body.coach_tone, body.custom_instructions, ledger
    )


@router.get("/schedule", response_model=TrainingScheduleOut)
async def read_schedule(
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    """The player's current expected schedule, all versions, and today's active pauses."""
    return TrainingScheduleOut(**await asyncio.to_thread(
        schedule_service.get_schedule, db, str(player), ledger
    ))


@router.put("/schedule", response_model=TrainingScheduleSetOut)
async def set_schedule(
    request: Request,
    body: TrainingScheduleUpdateIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    """Appends a new effective-dated schedule version; the program is never touched."""

    def _run():
        try:
            return schedule_service.set_schedule(
                db,
                str(player),
                body.model_dump(),
                ledger=ledger,
                player_account_id=account_id_of(player),
                client=analytics.client_context(request),
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None

    return TrainingScheduleSetOut(**await asyncio.to_thread(_run))


@router.get("/schedule/pauses", response_model=TrainingPauseListOut)
async def list_pauses(
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    """All pauses the player has scheduled, newest first."""
    return TrainingPauseListOut(pauses=await asyncio.to_thread(
        schedule_service.get_pauses, db, str(player), ledger
    ))


@router.post("/schedule/pauses", status_code=status.HTTP_201_CREATED, response_model=TrainingPauseCreateOut)
async def create_pause(
    request: Request,
    body: TrainingPauseIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    """Stores a prospective pause (max 14 days, no reason) and best-effort notifies the coach."""

    def _run():
        try:
            return schedule_service.schedule_pause(
                db,
                str(player),
                body.model_dump(),
                account_id_of(player),
                ledger=ledger,
                client=analytics.client_context(request),
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None

    return TrainingPauseCreateOut(**await asyncio.to_thread(_run))


@router.get("/injury-followup/status", response_model=TrainingPauseStatusOut)
async def injury_followup_status(
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
):
    """Whether training is paused on doctor's orders (#1038): Home and Settings show it."""
    return TrainingPauseStatusOut(**await asyncio.to_thread(injury_followup_service.status, ledger))


@router.post("/injury-followup/resume", response_model=TrainingPauseStatusOut)
async def injury_followup_resume(
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
    language: Annotated[str | None, Query(pattern="^(en|ar)$")] = None,
):
    """"My doctor cleared me": ends the pause and posts the movements question to chat (#1038)."""

    def _run():
        injury_followup_service.resume_from_button(db, ledger, language=language)
        return injury_followup_service.status(ledger)

    return TrainingPauseStatusOut(**await asyncio.to_thread(_run))
