"""Program generation, retrieval, and editing."""

import asyncio
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse

from service import analytics, cardio_steps, programs as programs_service
from service.focus_extras import cross_day_explanation
from service.messages import MessageMetadata, http_error_message
from svc.errors import message_http_exception
from service.program_analytics import ProgramAnalyticsActor
from service.schedule import local_today
from service.program_edit import (
    ProgramEdit,
    ProgramEditErrorCode,
    ProgramEditExercise,
    edit_active_program_day,
)
from service import volume_review
from service.program_substitution import (
    ProgramSubstitution,
    ProgramSubstitutionUndo,
    SubstitutionErrorCode,
    substitute_active_program_exercise as substitute_active_program_exercise_service,
    undo_active_program_substitution,
)
from svc.dependencies import account_id_of, get_db, get_ledger, get_verified_player
from svc.llm import InferenceScope, inference_turn, register_ai_analytics_background_tasks, run_inference_sync
from svc.rate_limit import PROGRAM_MUTATE_LIMIT, limiter
from svc.schemas import (
    ActiveProgramOut,
    CardioKeepOldIn,
    CardioStartIn,
    ProgramEditIn,
    ProgramEditOut,
    ProgramGenerateIn,
    ProgramDesignOfferAcceptIn,
    ProgramRepeatIn,
    ProgramSubstitutionIn,
    ProgramSubstitutionOut,
    ProgramSubstitutionUndoIn,
)

router = APIRouter(prefix="/programs", tags=["programs"])


def _volume_review_error_response(exc: ValueError) -> JSONResponse:
    code = str(exc)
    return JSONResponse(
        status_code=403 if code == "coach_controlled" else 409,
        content={"detail": code, "code": code},
    )


@router.get("/volume-reviews")
async def list_volume_reviews(
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    """Returns pending proposals only while the player holds Program authority."""
    if not programs_service.player_controls_program(db, ledger, account_id_of(player)):
        return []
    program = ledger.get_active_program_view()
    if program is None:
        return []
    return await asyncio.to_thread(volume_review.list_pending, ledger, int(program.version))


@router.post("/volume-reviews/{review_id}/accept")
@limiter.limit(PROGRAM_MUTATE_LIMIT)
async def accept_volume_review(
    request: Request,
    review_id: str,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    try:
        return await asyncio.to_thread(volume_review.accept_review, db, ledger, account_id_of(player), review_id)
    except ValueError as exc:
        return _volume_review_error_response(exc)


@router.post("/volume-reviews/{review_id}/dismiss")
@limiter.limit(PROGRAM_MUTATE_LIMIT)
async def dismiss_volume_review(
    request: Request,
    review_id: str,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    try:
        return await asyncio.to_thread(volume_review.dismiss_review, db, ledger, account_id_of(player), review_id)
    except ValueError as exc:
        return _volume_review_error_response(exc)


@router.post("/design-offer/accept", response_model=ActiveProgramOut)
@limiter.limit(PROGRAM_MUTATE_LIMIT)
async def accept_design_regeneration_offer(
    request: Request,
    background_tasks: BackgroundTasks,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
    body: ProgramDesignOfferAcceptIn = ProgramDesignOfferAcceptIn(),
):
    register_ai_analytics_background_tasks(request, background_tasks)

    def _run():
        account_id = account_id_of(player)
        try:
            program = programs_service.accept_design_regeneration_offer(
                db,
                ledger,
                ProgramAnalyticsActor(account_id, "player"),
                analytics.client_context(request),
                background_tasks,
                body.weak_points,
            )
        except PermissionError as exc:
            raise message_http_exception(
                status.HTTP_403_FORBIDDEN,
                programs_service.COACH_CONTROLLED_ERROR,
                MessageMetadata("program.coach_controls.v1"),
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        return {
            **programs_service.active_program_response(db, ledger, account_id, program),
            "focus_cross_day_explanation": cross_day_explanation(ledger),
        }

    return await asyncio.to_thread(_run)


@router.post("/design-offer/dismiss", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit(PROGRAM_MUTATE_LIMIT)
async def dismiss_design_regeneration_offer(
    request: Request,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    dismissed = await asyncio.to_thread(
        programs_service.dismiss_design_regeneration_offer,
        db,
        ledger,
        account_id_of(player),
    )
    if not dismissed:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This program has no regeneration offer.")
    return None


def _program_mutation_error_response(
    result: dict[str, Any], statuses: dict[Any, int]
) -> JSONResponse:
    code = result["code"]
    http_status = statuses.get(code, status.HTTP_400_BAD_REQUEST)
    return JSONResponse(
        status_code=http_status,
        content={
            "detail": result["error"],
            "code": code.value,
            **http_error_message(
                http_status,
                result["error"],
                message_metadata=MessageMetadata(result.get("message_code")),
            ),
            **(
                {"exercise_position": result["exercise_position"]}
                if "exercise_position" in result
                else {}
            ),
        },
    )


def _substitution_error_response(substitution: dict[str, Any]) -> JSONResponse:
    return _program_mutation_error_response(
        substitution,
        {
            SubstitutionErrorCode.COACH_CONTROLLED: status.HTTP_403_FORBIDDEN,
            SubstitutionErrorCode.NO_ACTIVE_PROGRAM: status.HTTP_404_NOT_FOUND,
            SubstitutionErrorCode.RESTORE_VERSION_NOT_FOUND: status.HTTP_404_NOT_FOUND,
            SubstitutionErrorCode.REPLACEMENT_NOT_FOUND: status.HTTP_404_NOT_FOUND,
            SubstitutionErrorCode.PROGRAM_CHANGED: status.HTTP_409_CONFLICT,
        },
    )


def _program_edit_error_response(edit: dict[str, Any]) -> JSONResponse:
    return _program_mutation_error_response(
        edit,
        {
            ProgramEditErrorCode.COACH_CONTROLLED: status.HTTP_403_FORBIDDEN,
            ProgramEditErrorCode.NO_ACTIVE_PROGRAM: status.HTTP_404_NOT_FOUND,
            ProgramEditErrorCode.PROGRAM_CHANGED: status.HTTP_409_CONFLICT,
        },
    )


def _program_edit_command(body: ProgramEditIn, player: Any, request: Request) -> ProgramEdit:
    account_id = account_id_of(player)
    return ProgramEdit(
        day_name=body.day_name,
        expected_active_version=body.expected_active_version,
        exercises=[
            ProgramEditExercise(
                source_index=exercise.source_index,
                exercise_id=exercise.exercise_id,
                target_sets=exercise.target_sets,
                show_all_equipment=exercise.show_all_equipment,
            )
            for exercise in body.exercises
        ],
        week_order=body.week_order,
        day_order=body.day_order,
        player_account_id=account_id,
        actor=ProgramAnalyticsActor(account_id, "player"),
        client=analytics.client_context(request),
        preview=body.preview,
    )


@router.post("/generate", response_model=ActiveProgramOut)
async def generate_program(
    request: Request,
    background_tasks: BackgroundTasks,
    body: ProgramGenerateIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    register_ai_analytics_background_tasks(request, background_tasks)

    def _run():
        account_id = account_id_of(player)
        if not programs_service.player_controls_program(db, ledger, account_id):
            raise message_http_exception(
                status.HTTP_403_FORBIDDEN,
                programs_service.COACH_CONTROLLED_ERROR,
                MessageMetadata("program.coach_controls.v1"),
            )
        try:
            program = programs_service.generate_program_version(
                db,
                ledger,
                ProgramAnalyticsActor(account_id, "player"),
                "player_request",
                user_split_override=body.user_split_override,
                rep_preference_override=body.rep_preference_override,
                frequency_override=body.frequency_override,
                client=analytics.client_context(request),
                background_tasks=background_tasks,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        return {
            **programs_service.active_program_response(db, ledger, account_id, program),
            "focus_cross_day_explanation": cross_day_explanation(ledger),
        }

    return await asyncio.to_thread(_run)


@router.get("/active", response_model=ActiveProgramOut | None)
async def read_active_program(
    request: Request,
    background_tasks: BackgroundTasks,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    register_ai_analytics_background_tasks(request, background_tasks)

    def _run():
        account_id = account_id_of(player)
        # Reads of a missing program can synthesize model output. Keep that
        # path metered without putting it in the Lifter chat request allowance.
        saved = ledger.get_active_program_view()
        needs_generation = saved is None and bool(ledger.get_player_profile()) and programs_service.player_controls_program(
            db, ledger, account_id, saved
        )
        scope = InferenceScope(
            account_id=account_id,
            role="player",
            purpose="program_active",
            # Program synthesis remains metered but outside the Lifter chat
            # request allowance; #263 should assess launch resource coverage.
            admit=False,
            store=db,
            client=analytics.client_context(request),
        )
        if needs_generation:
            with inference_turn(scope, background_tasks=background_tasks):
                program = run_inference_sync(
                    programs_service.ensure_active_program,
                    db,
                    str(player),
                    player_account_id=account_id,
                    ledger=ledger,
                    initial_program=saved,
                    client=analytics.client_context(request),
                    scope=scope,
                )
        else:
            program = run_inference_sync(
                programs_service.ensure_active_program,
                db,
                str(player),
                player_account_id=account_id,
                ledger=ledger,
                initial_program=saved,
                client=analytics.client_context(request),
                scope=scope,
            )
        if program is None:
            return None
        if cardio_steps.check_break(db, ledger, account_id, local_today(db, str(player), ledger=ledger)):
            program = ledger.get_active_program()
        return programs_service.active_program_response(db, ledger, account_id, program)

    return await asyncio.to_thread(_run)


@router.post("/active/cardio-start", response_model=ActiveProgramOut)
@limiter.limit(PROGRAM_MUTATE_LIMIT)
async def answer_cardio_start(
    request: Request,
    body: CardioStartIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    """Sets the first walk from how a 20-minute brisk walk feels (#1337)."""
    return await asyncio.to_thread(
        _change_walk, db, ledger, player,
        lambda account_id, today: cardio_steps.answer_start(db, ledger, account_id, body.feel, today),
    )


@router.post("/active/cardio-step/keep-old", response_model=ActiveProgramOut)
@limiter.limit(PROGRAM_MUTATE_LIMIT)
async def keep_old_cardio_step(
    request: Request,
    body: CardioKeepOldIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    """Turns back the last change MAYOS made to the walk (#1337)."""
    return await asyncio.to_thread(
        _change_walk, db, ledger, player,
        lambda account_id, today: cardio_steps.keep_old(db, ledger, account_id, body.change_id, today),
    )


def _change_walk(db: Any, ledger: Any, player: Any, change: Any) -> dict[str, Any]:
    account_id = account_id_of(player)
    try:
        program = change(account_id, local_today(db, str(player), ledger=ledger))
    except cardio_steps.CardioStepError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return programs_service.active_program_response(db, ledger, account_id, program)


@router.post("/active/repeat-from-week-1", response_model=ActiveProgramOut)
@limiter.limit(PROGRAM_MUTATE_LIMIT)
async def repeat_active_program_from_week_one(
    request: Request,
    body: ProgramRepeatIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    """Starts a completed self-controlled Program block again at Week 1."""

    def _run():
        account_id = account_id_of(player)
        program = programs_service.repeat_program_from_week_one(
            db, ledger, account_id, body.expected_active_version
        )
        return programs_service.active_program_response(db, ledger, account_id, program)

    try:
        return await asyncio.to_thread(_run)
    except programs_service.ProgramRepeatError as exc:
        error_status = {
            "coach_controlled": status.HTTP_403_FORBIDDEN,
            "no_active_program": status.HTTP_404_NOT_FOUND,
            "program_changed": status.HTTP_409_CONFLICT,
            "final_week_incomplete": status.HTTP_409_CONFLICT,
        }.get(exc.code, status.HTTP_400_BAD_REQUEST)
        return JSONResponse(
            status_code=error_status,
            content={"detail": str(exc), "code": exc.code},
        )


@router.post("/active/substitutions", response_model=ProgramSubstitutionOut)
@limiter.limit(PROGRAM_MUTATE_LIMIT)
async def substitute_active_program_exercise(
    request: Request,
    body: ProgramSubstitutionIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    """Permanently swaps one slot (or all occurrences) and returns the new version."""

    def _run():
        substitution = substitute_active_program_exercise_service(
            db,
            ledger,
            account_id_of(player),
            ProgramSubstitution(
                day_name=body.day_name,
                exercise_id=body.exercise_id,
                replacement_exercise_id=body.replacement_exercise_id,
                week_order=body.week_order,
                day_order=body.day_order,
                all_occurrences=body.all_occurrences,
                expected_active_version=body.expected_active_version,
            ),
            actor=ProgramAnalyticsActor(account_id_of(player), "player"),
            client=analytics.client_context(request),
        )
        if "code" in substitution:
            return substitution
        substitution["player_controls_program"] = programs_service.player_controls_program(
            db, ledger, account_id_of(player)
        )
        return {
            **programs_service.with_library_equipment(substitution, db, ledger),
            **programs_service.program_position_fields(
                ledger, substitution, player_controls=substitution["player_controls_program"]
            ),
        }

    substitution = await asyncio.to_thread(_run)
    if "code" in substitution:
        return _substitution_error_response(substitution)
    return substitution


@router.post("/active/edits", response_model=ProgramEditOut)
@limiter.limit(PROGRAM_MUTATE_LIMIT)
async def edit_active_program_day_route(
    request: Request,
    body: ProgramEditIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    """Apply one complete working-set edit to a day of the active program."""
    account_id = account_id_of(player)
    edit = await asyncio.to_thread(
        edit_active_program_day,
        db,
        ledger,
        _program_edit_command(body, player, request),
    )
    if "code" in edit:
        return _program_edit_error_response(edit)
    edit["player_controls_program"] = programs_service.player_controls_program(db, ledger, account_id)

    def _with_position():
        return {
            **programs_service.with_library_equipment(edit, db, ledger),
            **programs_service.program_position_fields(
                ledger, edit, player_controls=edit["player_controls_program"]
            ),
        }

    return await asyncio.to_thread(_with_position)


@router.post("/active/substitutions/undo", response_model=ProgramSubstitutionOut)
@limiter.limit(PROGRAM_MUTATE_LIMIT)
async def undo_active_program_exercise_substitution(
    request: Request,
    body: ProgramSubstitutionUndoIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    """Restore an exact earlier program snapshot as a new version."""

    def _run():
        restoration = undo_active_program_substitution(
            db,
            ledger,
            account_id_of(player),
            ProgramSubstitutionUndo(
                restore_version=body.restore_version,
                expected_active_version=body.expected_active_version,
            ),
            actor=ProgramAnalyticsActor(account_id_of(player), "player"),
            client=analytics.client_context(request),
        )
        if "code" in restoration:
            return restoration
        restoration["player_controls_program"] = programs_service.player_controls_program(
            db, ledger, account_id_of(player)
        )
        return {
            **programs_service.with_library_equipment(restoration, db, ledger),
            **programs_service.program_position_fields(
                ledger, restoration, player_controls=restoration["player_controls_program"]
            ),
        }

    restoration = await asyncio.to_thread(_run)
    if "code" in restoration:
        return _substitution_error_response(restoration)
    return restoration
