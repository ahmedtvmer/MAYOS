"""Dialogue-history helpers and assistant-turn entry points."""

from typing import Any

from langchain_core.messages import AIMessage, HumanMessage

from agent.chat_markers import chat_message_kind
from agent.emergency_guard import emergency_kind
from agent.prompts import DEFAULT_ASSISTANT_STYLE
from agent.reply_actions import (
    legacy_marker_actions,
    parse_stored_reply_actions,
    sanitize_reply_actions,
)
from service._base import ledger_scope


def get_history(
    db: Any, ledger_id: str, ledger: Any | None = None,
    *, player_account_id: str | None = None,
) -> list[dict[str, Any]]:
    with ledger_scope(db, ledger, ledger_id) as ledger:
        history = ledger.get_chat_history()
        # Label the session-commit pointer as a debrief so the client renders it
        # distinctly without re-deriving the wording (ADR 036).
        for message in history:
            message["kind"] = chat_message_kind(
                str(message.get("role", "")), str(message.get("content", ""))
            )
            # Photos are never returned (#901): a user message carries only the
            # count of photos it had, and only when it had any.
            if message.get("role") != "user" or not message.get("photo_count"):
                message.pop("photo_count", None)
            raw_actions = message.pop("actions_json", None)
            if message.get("role") == "assistant":
                # Pre-v73 rows have actions_json IS NULL and may carry legacy
                # hidden offer markers; post-v73 rows store explicit JSON ('[]'
                # when empty), so model text can never synthesize actions (#1013).
                actions = (
                    legacy_marker_actions(str(message.get("content", "")))
                    if raw_actions is None
                    else parse_stored_reply_actions(raw_actions)
                )
                if actions:
                    message["actions"] = actions
        # Attach the account's own vote/report state to every assistant reply
        # so the client can restore the 👍/👎 bar and the reported-hidden card.
        # A reply never voted on gets its server message id as the feedback id.
        assistant_ids = [
            str(message["id"]) for message in history if message.get("role") == "assistant"
        ]
        if assistant_ids and player_account_id:
            feedback = ledger.get_assistant_feedback_for_messages(player_account_id, assistant_ids)
            for message in history:
                if message.get("role") != "assistant":
                    continue
                state = feedback.get(str(message["id"]))
                message["feedback"] = state or {
                    "feedback_id": str(message["id"]), "vote": None, "reported": False,
                }
        fact_lines = ledger.fact_updates_by_reply()
        for message in history:
            if lines := fact_lines.get(str(message["id"])):
                message["fact_updates"] = lines
        pending = ledger.get_pending_chat_program_edit()
        if pending is not None:
            active = ledger.get_active_program_view()
            from service.programs import player_controls_program
            if (active is None or active.version != pending["proposal"].get("expected_version")
                    or not player_controls_program(db, ledger, player_account_id or ledger_id)):
                ledger.clear_pending_chat_program_edit()
            else:
                message = next((item for item in reversed(history)
                                if item.get("role") == "assistant"
                                and item.get("content", "").strip() == pending["offer_text"].strip()), None)
                if message is not None:
                    proposal = pending["proposal"]
                    message["program_edit_preview"] = {
                        "id": pending["offer_id"], "days": proposal.get("preview_days", []),
                        "warnings": proposal.get("warnings", []),
                        "optional": proposal.get("optional", []),
                    }
        return history


def add_user_message(db: Any, ledger_id: str, content: str, ledger: Any | None = None) -> None:
    with ledger_scope(db, ledger, ledger_id) as ledger:
        ledger.add_chat_message("user", content)


def is_emergency_message(db: Any, ledger_id: str, content: str) -> bool:
    """Whether this message gets the fixed emergency reply, which no limit may hold back (#1257)."""
    if emergency_kind(content) is not None:
        return True
    with ledger_scope(db, None, ledger_id) as ledger:
        history = ledger.get_chat_history()
    previous = next((row["content"] for row in reversed(history) if row["role"] == "assistant"), "")
    return emergency_kind(content, previous or "") is not None


def prepare_user_turn(
    db: Any, content: str, ledger: Any, *, photo_count: int = 0
) -> list[dict[str, Any]]:
    """Persists a user turn idempotently and returns the full history to run against.

    A turn persists the user message *before* the model runs, so a failed turn
    leaves it unanswered in the ledger. Retrying that exact message must not
    insert a second user row: when the most recent stored message is a ``user``
    message with identical content and no assistant reply follows it, the turn
    runs against the existing history instead. Reusing the stored row also
    means the retried turn sees the same tail context as the original attempt.

    ``photo_count`` is the only trace a photo message leaves (#901): the photos
    themselves are never stored.
    """
    history = ledger.get_chat_history()
    if history and history[-1]["role"] == "user" and history[-1]["content"] == content:
        return history
    ledger.add_chat_message("user", content, photo_count=photo_count)
    return history + [{"role": "user", "content": content}]


def clear_history(db: Any, ledger_id: str, ledger: Any | None = None) -> None:
    with ledger_scope(db, ledger, ledger_id) as ledger:
        ledger.clear_chat_history()


def build_tail_messages(records: list[dict[str, Any]]) -> list:
    tail = []
    last = len(records) - 1
    for index, record in enumerate(records):
        if record["role"] == "user":
            # An earlier photo message keeps only its count, so the prompt can
            # tell the model the photo is gone (Thomas, 2026-12-07). The
            # current turn's photos ride ``turn_images`` instead.
            photos = int(record.get("photo_count") or 0) if index < last else 0
            tail.append(HumanMessage(
                content=record["content"],
                additional_kwargs={"photo_count": photos} if photos else {},
            ))
        elif record["role"] == "assistant":
            actions: list[dict[str, Any]] = []
            if isinstance(record.get("actions"), list):
                actions = sanitize_reply_actions(record["actions"])
            elif "actions_json" in record:
                raw_actions = record.get("actions_json")
                actions = (
                    legacy_marker_actions(str(record.get("content", "")))
                    if raw_actions is None
                    else parse_stored_reply_actions(raw_actions)
                )
            tail.append(AIMessage(
                content=record["content"],
                additional_kwargs={"reply_actions": actions} if actions else {},
            ))
    return tail


def build_turn_state(
    ledger_id: str,
    tail_messages: list,
    coach_tone: str = DEFAULT_ASSISTANT_STYLE,
    custom_instructions: str = "",
    player_account_id: str | None = None,
    turn_images: dict[str, Any] | None = None,
    auto_facts: bool = False,
) -> dict[str, Any]:
    return {
        # The separate check saves facts after the reply, so the model gets no
        # tool to ask about them (#1341).
        "auto_facts": auto_facts,
        "messages": tail_messages,
        "trainee_id": ledger_id,
        "player_account_id": player_account_id,
        "coach_tone": coach_tone,
        "custom_instructions": custom_instructions,
        "telemetry_context": None,
        "weight_context": None,
        "intent": None,
        "intent_metadata": {},
        "program_updated": False,
        "program_change": None,
        "response_content": None,
        "request_suggestion": None,
        # This turn's photos only (#901): they ride the state for the one turn
        # they were sent in and are never rebuilt from the ledger later.
        "turn_images": turn_images,
    }


def persist_assistant_message(
    ledger: Any,
    response: str | None,
    metadata: dict[str, Any] | None = None,
    *,
    actions: list[dict[str, Any]] | None = None,
) -> str | None:
    if response:
        return ledger.add_chat_message(
            "assistant",
            response,
            feedback_metadata=metadata,
            actions=actions,
        )
    return None
