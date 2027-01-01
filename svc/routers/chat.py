"""Dialogue history and assistant turns.

JSON responses for now; todo 8 upgrades ``POST /chat/messages`` to SSE
without changing the persisted contract.
"""

import asyncio
import base64
import binascii
import logging
import json
import queue
import re
import threading
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from langchain_core.messages import HumanMessage

from agent import fact_memory, player_facts
from agent.assistant_graph import stream_assistant_turn
from agent.emergency_guard import emergency_kind
from agent.prompts import DEFAULT_ASSISTANT_STYLE
from agent.reply_actions import sanitize_reply_actions
from core.reply_language import resolve_reply_language
from database.ledger.fact_updates import FactUpdateConflict
from database.registry.model_usage import FACT_MEMORY_PURPOSE
from service import allergy_meals, analytics, image_safety, programs as programs_service
from service import chat as chat_service
from service.assistant_feedback import (
    record_report,
    record_vote,
    report_context_redact_terms,
    resolve_feedback_context,
    resolve_player_feedback_context,
)
from service.program_analytics import ProgramAnalyticsActor
from service.image_safety import (
    ALLOWED_CHAT_PHOTO_MEDIA_TYPES,
    MAX_CHAT_PHOTOS,
    MAX_CHAT_PHOTO_BYTES,
    PHOTO_ROUTING_TEXT,
)
from service._base import ledger_scope
from service.messages import chat_error_message
from service.model_limits import ModelAdmissionContext, admit_model_request
from svc.dependencies import account_id_of, get_db, get_ledger, get_verified_player
from svc.llm import (
    InferenceScope,
    InferenceTurnState,
    bound_stream,
    inference_turn,
    run_inference_sync,
    register_ai_analytics_background_tasks,
)
from svc.rate_limit import CHAT_LIMIT, FEEDBACK_LIMIT, limiter
from svc.schemas import (
    AssistantPreferenceOut,
    AssistantPreferenceUpdateIn,
    FactSettingsIn,
    FactSettingsOut,
    FactUpdateDecisionIn,
    FactUpdateOut,
    PhysiqueNoteOut,
    PlayerFactOut,
    PlayerFactUpdateIn,
    PlayerToneIn,
    PlayerToneOut,
    AssistantFeedbackReportIn,
    AssistantFeedbackVoteIn,
    ChatMessageIn,
    ChatProgramEditDecisionIn,
)
from utils.text_scrubber import pipeline_error_response

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("/program-edit-previews/decision")
async def decide_program_edit_preview(
    body: ChatProgramEditDecisionIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    from service.chat_program_edit import resolve_chat_program_edit

    result = await asyncio.to_thread(
        resolve_chat_program_edit, db, ledger, account_id_of(player), body.preview_id,
        confirm=body.confirm, include_optional=body.include_optional,
        record_chat_message=True,
    )
    if result.get("error") == "preview_expired":
        raise HTTPException(status_code=409, detail="Program edit preview expired.")
    if result.get("error") == "program_changed":
        raise HTTPException(status_code=409, detail="Program changed since preview.")
    if result.get("error"):
        raise HTTPException(status_code=400, detail=result.get("message", "Program edit failed."))
    response: dict[str, Any] = {
        "cancelled": bool(result.get("cancelled")),
        "version": result.get("version"),
    }
    if result.get("chat_message"):
        response["chat_message"] = result["chat_message"]
    return response


@router.get("/capabilities")
async def read_capabilities(
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
):
    """What this chat session supports (#901); ``photos`` stays false until the
    image-safety checker is configured."""
    return await asyncio.to_thread(
        image_safety.chat_photos_capabilities, ledger, str(player)
    )


@router.get("/history")
async def read_history(
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    return await asyncio.to_thread(
        chat_service.get_history, db, str(player), ledger,
        player_account_id=account_id_of(player),
    )


@router.delete("/history", status_code=status.HTTP_204_NO_CONTENT)
async def clear_history(
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    await asyncio.to_thread(chat_service.clear_history, db, str(player), ledger)
    return None


@router.post("/feedback/vote")
@limiter.limit(FEEDBACK_LIMIT)
async def vote_reply(
    request: Request,
    body: AssistantFeedbackVoteIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    """Stores or clears one 👍/👎 on an assistant reply; owner-visible only.

    Redaction terms ride along because a 👎 with a reason or a note is sent to
    the owner's Discord like a report (#764).
    """
    account_id = account_id_of(player)
    context, error = await asyncio.to_thread(
        resolve_feedback_context, account_id, ledger, db,
        client_context=body.context.model_dump() if body.context else None,
        message_id=body.context.message_id if body.context else body.message_id,
        with_redact_terms=True,
    )
    if error or context is None:
        raise HTTPException(status_code=400, detail=error or "Invalid feedback context.")
    return await asyncio.to_thread(record_vote, ledger, account_id, context, body)


@router.post("/feedback/report")
@limiter.limit(FEEDBACK_LIMIT)
async def report_reply(
    request: Request,
    body: AssistantFeedbackReportIn,
    player: Annotated[Any, Depends(get_verified_player)],
    ledger: Annotated[Any, Depends(get_ledger)],
    db: Annotated[Any, Depends(get_db)],
):
    """Records one report of an assistant reply and forwards it to the owner."""
    account_id = account_id_of(player)
    context, error = await asyncio.to_thread(
        resolve_feedback_context, account_id, ledger, db,
        client_context=body.context.model_dump() if body.context else None,
        message_id=body.context.message_id if body.context else body.message_id,
        with_redact_terms=True,
    )
    if error or context is None:
        raise HTTPException(status_code=400, detail=error or "Invalid feedback context.")
    return await asyncio.to_thread(record_report, ledger, account_id, context, body)


@router.get("/preferences", response_model=list[AssistantPreferenceOut])
async def read_preferences(
    ledger: Annotated[Any, Depends(get_ledger)],
):
    return await asyncio.to_thread(ledger.list_assistant_preferences)


@router.put("/preferences/{preference_id}", response_model=AssistantPreferenceOut)
async def update_preference(
    preference_id: str,
    body: AssistantPreferenceUpdateIn,
    ledger: Annotated[Any, Depends(get_ledger)],
):
    try:
        preference = await asyncio.to_thread(
            ledger.update_assistant_preference, preference_id, body.text
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    if preference is None:
        raise HTTPException(status_code=404, detail="Assistant preference not found.")
    return preference


@router.delete("/preferences/{preference_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_preference(
    preference_id: str,
    ledger: Annotated[Any, Depends(get_ledger)],
):
    deleted = await asyncio.to_thread(ledger.delete_assistant_preference, preference_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Assistant preference not found.")


@router.get("/facts", response_model=list[PlayerFactOut])
async def read_player_facts(
    ledger: Annotated[Any, Depends(get_ledger)],
):
    """Facts the Player confirmed in chat; the assistant sees them in the Player card (#899)."""
    return await asyncio.to_thread(ledger.list_player_facts)


@router.put("/facts/{fact_id}", response_model=PlayerFactOut)
async def update_player_fact(
    fact_id: str,
    body: PlayerFactUpdateIn,
    ledger: Annotated[Any, Depends(get_ledger)],
):
    try:
        fact = await asyncio.to_thread(ledger.update_player_fact, fact_id, body.text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    if fact is None:
        raise HTTPException(status_code=404, detail="Player fact not found.")
    return fact


@router.delete("/facts/{fact_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_player_fact(
    fact_id: str,
    ledger: Annotated[Any, Depends(get_ledger)],
):
    deleted = await asyncio.to_thread(ledger.delete_player_fact, fact_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Player fact not found.")


@router.post("/fact-updates/{update_id}", response_model=FactUpdateOut)
async def decide_fact_update(
    update_id: str,
    body: FactUpdateDecisionIn,
    ledger: Annotated[Any, Depends(get_ledger)],
):
    """Undo, or the answer to "Should I remember this?", for one line in the chat (#1341)."""
    try:
        line = await asyncio.to_thread(allergy_meals.decide, ledger, update_id, body.decision)
    except FactUpdateConflict as conflict:
        raise HTTPException(
            status_code=409, detail=player_facts.conflict_text(conflict.reason, "en")
        ) from None
    if line is None:
        raise HTTPException(status_code=404, detail="Fact not found.")
    return line


@router.get("/fact-settings", response_model=FactSettingsOut)
async def read_fact_settings(ledger: Annotated[Any, Depends(get_ledger)]):
    return {
        "available": fact_memory.auto_facts_enabled(),
        "auto_save": await asyncio.to_thread(ledger.auto_save_facts),
    }


@router.put("/fact-settings", response_model=FactSettingsOut)
async def update_fact_settings(
    body: FactSettingsIn, ledger: Annotated[Any, Depends(get_ledger)],
):
    return {
        "available": fact_memory.auto_facts_enabled(),
        "auto_save": await asyncio.to_thread(ledger.set_auto_save_facts, body.auto_save),
    }


@router.get("/consent")
async def read_chat_consent(
    ledger: Annotated[Any, Depends(get_ledger)],
):
    """Whether the Player has agreed to hosted AI chat (asked once, ever)."""
    at = await asyncio.to_thread(ledger.chat_consent_at)
    return {"acknowledged": at is not None, "acknowledged_at": at}


@router.post("/consent")
async def record_chat_consent(
    ledger: Annotated[Any, Depends(get_ledger)],
):
    at = await asyncio.to_thread(ledger.record_chat_consent)
    return {"acknowledged": True, "acknowledged_at": at}


@router.get("/physique-notes", response_model=list[PhysiqueNoteOut])
async def read_physique_notes(
    ledger: Annotated[Any, Depends(get_ledger)],
):
    """Notes from the last 5 physique photo ratings, newest first (#1025)."""
    return await asyncio.to_thread(ledger.list_physique_notes)


@router.delete("/physique-notes/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_physique_note(
    note_id: str,
    ledger: Annotated[Any, Depends(get_ledger)],
):
    deleted = await asyncio.to_thread(ledger.delete_physique_note, note_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Physique note not found.")


@router.get("/tone", response_model=PlayerToneOut)
async def read_player_tone(
    ledger: Annotated[Any, Depends(get_ledger)],
):
    """How the assistant talks to the Player, learned from chat or set here (#899)."""
    return await asyncio.to_thread(ledger.get_player_tone)


@router.put("/tone", response_model=PlayerToneOut)
async def update_player_tone(
    body: PlayerToneIn,
    ledger: Annotated[Any, Depends(get_ledger)],
):
    return await asyncio.to_thread(ledger.set_player_tone, body.dialect, body.register)


@router.delete("/tone", status_code=status.HTTP_204_NO_CONTENT)
async def clear_player_tone(
    ledger: Annotated[Any, Depends(get_ledger)],
):
    await asyncio.to_thread(ledger.clear_player_tone)


def _error_reply_language(db: Any, account_id: str, message: str) -> str:
    """The reply language for a failed turn; a failed account read falls back to the message (#871)."""
    try:
        display_language = (db.get_account(account_id) or {}).get("display_language", "en")
    except Exception:
        display_language = "en"
    return resolve_reply_language(message, display_language)


_PHOTO_MAGIC: dict[str, bytes] = {
    "image/jpeg": bytes.fromhex("FFD8FF"),
    "image/png": bytes.fromhex("89504E47"),
}


def _photo_magic_matches(media_type: str, data: bytes) -> bool:
    if media_type == "image/webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return data.startswith(_PHOTO_MAGIC[media_type])


def _photo_error(detail: str, status_code: int = 422) -> HTTPException:
    return HTTPException(status_code=status_code, detail=detail)


def _photos_left(db: Any, player: Any) -> int:
    """Photos the Player may still send today, from their mounted ledger (#901)."""
    with ledger_scope(db, None, str(player)) as ledger:
        return image_safety.photos_left_today(ledger, str(player))


def _decode_chat_images(images: list[Any], language: str) -> list[bytes]:
    """Decodes this turn's chat photos; anything else is one fixed 422 (#901).

    The decoded bytes live only for this request: they reach ``check_images``
    and this turn's model input, and are never stored, logged or reported.
    """
    if len(images) > MAX_CHAT_PHOTOS:
        raise _photo_error(image_safety.photo_invalid_message(language))
    decoded: list[bytes] = []
    for image in images:
        media_type = str(getattr(image, "media_type", "") or "").strip().lower()
        if media_type not in ALLOWED_CHAT_PHOTO_MEDIA_TYPES:
            raise _photo_error(image_safety.photo_invalid_message(language))
        raw = re.sub(r"\s+", "", str(getattr(image, "data", "") or ""))
        # A cheap pre-decode bound: base64 is never longer than 4/3 of the bytes.
        if len(raw) > (MAX_CHAT_PHOTO_BYTES + 2) // 3 * 4:
            raise _photo_error(image_safety.photo_invalid_message(language))
        try:
            data = base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError):
            raise _photo_error(image_safety.photo_invalid_message(language)) from None
        if not data or len(data) > MAX_CHAT_PHOTO_BYTES:
            raise _photo_error(image_safety.photo_invalid_message(language))
        if not _photo_magic_matches(media_type, data):
            raise _photo_error(image_safety.photo_invalid_message(language))
        decoded.append(data)
    return decoded


def _remember_facts(
    db: Any, player: Any, content: str, previous_reply: str, reply_message_id: str,
    state: dict[str, Any], scope: InferenceScope,
) -> list[dict[str, Any]]:
    """Finds and saves lasting facts after the reply is out (#1341); a failure only means no line."""
    try:
        with db.open_ledger(str(player)) as ledger:
            user_message_id = ledger.latest_user_message_id()
            if user_message_id is None or ledger.has_fact_updates_for(user_message_id):
                return []
            account = db.get_account(scope.account_id) or {}
            request = fact_memory.build_request(
                ledger, db, content, previous_reply, account.get("display_language", "en")
            )
        # No ledger is open during the model call. The purpose keeps the call
        # out of the Player's allowance; it has no turn of its own to count.
        found = run_inference_sync(
            fact_memory.extract, request,
            scope=InferenceScope(
                account_id=scope.account_id, role=scope.role, purpose=FACT_MEMORY_PURPOSE,
                admit=False, store=db, client=scope.client,
            ),
        )
        if not found:
            return []
        with db.open_ledger(str(player)) as ledger:
            if not ledger.auto_save_facts():
                return []
            return fact_memory.save_facts(
                ledger, request, found,
                user_message_id=user_message_id, reply_message_id=reply_message_id,
                # The reply already asks something, or just saved a restriction.
                can_ask=not state.get("reply_actions") and not state.get("movement_restrictions_updated"),
            )
    except Exception:
        logger.exception("Could not check a chat message for facts")
        return []


def _run_turn(
    db: Any,
    player: Any,
    content: str,
    turn_images: dict[str, Any] | None,
    refuse_images: bool,
    photo_count: int,
    out: "queue.Queue[tuple[str, Any]]",
    account_id: str,
    scope: InferenceScope,
    turn: InferenceTurnState,
    disconnected: threading.Event,
    worker_done: threading.Event,
    shows_fact_updates: bool = False,
) -> None:
    """Executes the sync turn on a worker thread, bridging chunks into the queue.

    The worker owns its ledger handle lifetime: it opens one for the duration of
    the turn, so a client disconnect that closes the request handle can never
    close the connection mid-write, and the assistant reply is still persisted.
    Gate-then-mount holds: the request dependency already ran the registry and
    revocation gate, and ``open_ledger`` repeats the deleted-ledger refusal.

    ``turn_images`` carries this turn's photos (#901). They reach the model only
    for the turn they were sent in, on the latest user message; routing,
    classifiers, the clinical guard and history keep working on the text alone.
    ``refuse_images`` marks a turn whose photos failed the safety hook: the
    fixed refusal is stored and the model is never called.

    The route already admitted this account for one request, so the stream is
    admitted with ``admit=False`` (it still runs under the account/role usage
    context, so every model call in the turn is attributed). The worker threads
    the same explicit ledger handle through the assistant graph's run config.
    """
    try:
        with inference_turn(scope, state=turn, wait_for=worker_done):
            with db.open_ledger(str(player)) as ledger:
                profile = ledger.get_player_profile() or {}
                history = chat_service.prepare_user_turn(
                    db, content, ledger, photo_count=photo_count
                )
                auto_facts = (
                    shows_fact_updates
                    and fact_memory.auto_facts_enabled()
                    and ledger.auto_save_facts()
                )
                previous_reply = next(
                    (str(row["content"]) for row in reversed(history) if row["role"] == "assistant"), ""
                )
                tail = chat_service.build_tail_messages(history)
                if photo_count and not content:
                    # Routing-only text for a photo message with no text; it is
                    # never stored and never shown (#901).
                    tail[-1] = HumanMessage(content=PHOTO_ROUTING_TEXT)
                state = chat_service.build_turn_state(
                    str(player),
                    tail,
                    coach_tone=profile.get("coach_tone", DEFAULT_ASSISTANT_STYLE),
                    custom_instructions=profile.get("custom_instructions", ""),
                    player_account_id=account_id,
                    turn_images=turn_images,
                    auto_facts=auto_facts,
                )
                if refuse_images:
                    language = _error_reply_language(db, account_id, content)
                    state["response_content"] = image_safety.image_refusal_message(language)
                    state["intent"] = "assistant"
                else:
                    for piece in bound_stream(
                        stream_assistant_turn,
                        state,
                        ledger=ledger,
                        store=db,
                        status_callback=lambda status_text: out.put(("status", status_text)),
                        scope=scope,
                    ):
                        delivered = threading.Event()
                        out.put(("token", (piece, delivered)))
                        while not delivered.wait(timeout=0.1):
                            if disconnected.is_set():
                                break
                reply = state.get("response_content")
                reply_actions = (
                    []
                    if refuse_images
                    else sanitize_reply_actions(state.get("reply_actions"))
                )
                if state.get("off_topic") or refuse_images:
                    # Off-topic, paused and refused-photo turns never use the
                    # allowance (#950, #901).
                    try:
                        db.exempt_turn_model_usage(turn.turn_id, account_id)
                    except Exception:
                        logger.exception("Could not exempt a turn without model use from the allowance")
                # Persist the reply exactly once, with the metadata feedback
                # re-derivation needs. Metadata and redaction terms are best
                # effort: a failure never breaks the turn and never re-persists.
                feedback_language = "en"
                feedback_route = "assistant"
                feedback_message_id = None
                redact_terms: list[str] = []
                metadata = None
                if reply:
                    try:
                        from service.assistant_feedback import (
                            assistant_reply_metadata,
                            configured_reply_model,
                            player_prompt_version,
                        )

                        account_row = db.get_account(account_id) or {}
                        feedback_language = resolve_reply_language(
                            content, account_row.get("display_language", "en")
                        )
                        feedback_route = str(state.get("intent") or "assistant")
                        metadata = assistant_reply_metadata(
                            language=feedback_language,
                            route=feedback_route,
                            model=configured_reply_model("production"),
                            prompt_version=player_prompt_version(),
                        )
                    except Exception:
                        metadata = None
                    feedback_message_id = chat_service.persist_assistant_message(
                        ledger, reply, metadata=metadata, actions=reply_actions
                    )
                    try:
                        redact_terms = report_context_redact_terms(db, account_id, ledger)
                    except Exception:
                        redact_terms = []
                if disconnected.is_set():
                    turn.mark_interrupted()
                else:
                    turn.mark_answer_completed(state.get("response_content"))
                change = state.get("program_change")
                persisted = ledger.get_active_program() if change else None
                if change and persisted is not None:
                    programs_service.record_program_change(
                        ProgramAnalyticsActor(account_id, "player"),
                        change,
                        persisted,
                        client=scope.client,
                    )
        if disconnected.is_set():
            turn.mark_interrupted()
        allowance = None
        if turn.answer_outcome == "completed":
            from service.ai_allowance import get_lifter_allowance, lifter_plan

            allowance = get_lifter_allowance(
                db, account_id, lifter_plan(db, account_id)
            )
        done_payload = {
            "response_content": state.get("response_content") or "",
            "program_updated": bool(state.get("program_updated")),
            "movement_restrictions_updated": bool(state.get("movement_restrictions_updated")),
            "nutrition_updated": bool(state.get("nutrition_updated")),
            "outcome": turn.answer_outcome,
        }
        if allowance is not None:
            done_payload["lifter_allowance"] = allowance
        if state.get("request_suggestion") is not None:
            done_payload["request_suggestion"] = state["request_suggestion"]
        if state.get("program_edit_preview") is not None:
            done_payload["program_edit_preview"] = state["program_edit_preview"]
        if state.get("photo_proposals"):
            # Confirm-before-save cards from this turn's photos (#901 §3); the
            # app saves their values only when the Player confirms.
            done_payload["photo_proposals"] = state["photo_proposals"]
        if reply_actions:
            # Structured code-made reply actions (#1013); never emitted by the model.
            done_payload["actions"] = reply_actions
        # Feedback context rides the done frame so the client can vote or report
        # without another round trip. A signing failure never breaks the turn.
        context = (
            resolve_player_feedback_context(
                account_id,
                message_id=feedback_message_id or "",
                question_text=content,
                reply_text=reply or "",
                language=feedback_language,
                route=feedback_route,
                redact_terms=redact_terms,
            )
            if feedback_message_id
            else None
        )
        if context is not None:
            done_payload["feedback_context"] = context
        out.put(("done", done_payload))
        # The answer is finished for the Player; the check adds nothing to its wait.
        if (
            auto_facts
            and feedback_message_id
            and turn.answer_outcome == "completed"
            and not refuse_images
            and not state.get("off_topic")
            and emergency_kind(content, previous_reply) is None
            and fact_memory.worth_checking(content)
        ):
            lines = _remember_facts(
                db, player, content, previous_reply, feedback_message_id, state, scope
            )
            if lines:
                out.put(("facts", {"fact_updates": lines}))
    except Exception:
        if disconnected.is_set():
            turn.mark_interrupted()
        error_reply = pipeline_error_response(_error_reply_language(db, account_id, content))
        out.put(
            (
                "error",
                {
                    "detail": error_reply,
                    **chat_error_message(error_reply),
                },
            )
        )
    finally:
        worker_done.set()
        out.put(("end", None))


@router.post("/messages")
@limiter.limit(CHAT_LIMIT)
async def post_message(
    request: Request,
    background_tasks: BackgroundTasks,
    body: ChatMessageIn,
    player: Annotated[Any, Depends(get_verified_player)],
    db: Annotated[Any, Depends(get_db)],
):
    register_ai_analytics_background_tasks(request, background_tasks)
    account_id = account_id_of(player)
    # Chest pain, fainting or trouble breathing gets its fixed reply with no model
    # call, so no photo check and no message limit may come first (#1257).
    emergency = await asyncio.to_thread(
        chat_service.is_emergency_message, db, str(player), body.content
    )
    # Photos are validated before anything is admitted or started (#901): the
    # decoded bytes live only in this request and are never stored or logged.
    turn_images: dict[str, Any] | None = None
    refuse_images = False
    if body.images and not emergency:
        language = _error_reply_language(db, account_id, body.content)
        if not image_safety.photos_available():
            raise _photo_error(image_safety.photos_unavailable_message(language))
        decoded = _decode_chat_images(body.images, language)
        # The daily cap refuses before the safety check and the model: a message
        # that would go over today's 10 photos stores nothing (#901).
        left = await asyncio.to_thread(_photos_left, db, player)
        if len(body.images) > left:
            raise _photo_error(
                image_safety.photo_daily_limit_message(language), status_code=429
            )
        # The checker runs a model on CPU: keep it off the event loop.
        if await asyncio.to_thread(image_safety.check_images, decoded):
            turn_images = {
                "text": body.content,
                "images": [image.model_dump() for image in body.images],
            }
        else:
            refuse_images = True
    # Refuse before the stream starts so the app-wide handler can return a
    # structured JSON 429 before any SSE response begins.
    client = analytics.client_context(request)
    scope = InferenceScope(
        account_id=account_id,
        role="player",
        purpose="chat",
        admit=False,
        store=db,
        client=client,
    )
    if not emergency:
        from service.ai_allowance import launch_allowances_enabled

        admit_model_request(
            account_id,
            guard=False,
            db=db,
            context=ModelAdmissionContext(
                role="player",
                client=client,
                background_tasks=background_tasks,
                skip_daily_token_limit=launch_allowances_enabled(),
            ),
        )
    turn = InferenceTurnState(scope)
    from service.ai_allowance import admit_lifter_turn

    if not emergency:
        turn.allowance_reserved = admit_lifter_turn(
            db, account_id, turn.turn_id, scope.purpose
        )

    out: "queue.Queue[tuple[str, Any]]" = queue.Queue()
    disconnected = threading.Event()
    worker_done = threading.Event()
    background_tasks.add_task(turn.emit_after, worker_done)
    worker = threading.Thread(
        target=_run_turn,
        args=(
            db, player, body.content, turn_images, refuse_images, len(body.images), out,
            account_id, scope, turn, disconnected, worker_done, body.fact_updates,
        ),
        daemon=True,
    )
    worker.start()

    async def event_stream():
        try:
            while True:
                kind, payload = await asyncio.to_thread(out.get)
                if kind == "end":
                    break
                if await request.is_disconnected():
                    disconnected.set()
                    break
                if kind == "token":
                    token_text, delivered = payload
                    try:
                        yield f"data: {json.dumps({'token': token_text})}\n\n"
                    finally:
                        delivered.set()
                elif kind == "status":
                    yield f"event: status\ndata: {json.dumps({'status': payload})}\n\n"
                elif kind == "done":
                    yield f"data: {json.dumps({'done': True, **payload})}\n\n"
                elif kind == "facts":
                    yield f"event: facts\ndata: {json.dumps(payload)}\n\n"
                elif kind == "error":
                    yield f"event: error\ndata: {json.dumps(payload)}\n\n"
        finally:
            if not worker_done.is_set():
                disconnected.set()
                turn.mark_interrupted()

    return StreamingResponse(event_stream(), media_type="text/event-stream", background=background_tasks)
