"""Confirmed Player facts: offer after the reply, save only on the Player's yes (#899).

The model can only *propose* a fact (``propose_player_fact``); code decides whether
the offer is shown, adds the fixed question, and saves on an explicit yes.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Sequence
from typing import Any

from agent.reply_actions import actions_have_offer_id, parse_offer_decision, yes_no_actions

logger = logging.getLogger(__name__)

# Legacy marker pattern kept only to answer pre-v73 stored messages (#1013).
FACT_OFFER_MARKER_RE = re.compile(r"<!--fact-offer:([0-9a-f-]{36})-->")
FACT_DECISION_RE = re.compile(r"\s*(yes|no)\s+([0-9a-f-]{36})\s*", re.IGNORECASE)

# A question is never a statement of fact about the Player, so its offer is dropped.
_QUESTION_RE = re.compile(
    r"[?؟]|^\s*(?:what|how|why|when|where|which|who|should|can|could|would|will|is|are|am|do|does|did"
    r"|هل|ليه|ليش|إزاي|ازاي|امتى|إمتى|فين|مين|ايه|إيه|كام|ينفع|اعمل\s+ايه|أعمل\s+إيه)(?:\s|$)",
    re.IGNORECASE,
)
_YES = {"yes", "yes please", "sure", "ok", "okay", "confirm", "save it", "remember it",
        "نعم", "أيوه", "أيوة", "ايوه", "ايوة", "اه", "آه", "ماشي", "تمام", "احفظ", "احفظها", "افتكر",
        "aywa", "aiwa", "aywah", "ah", "tamam", "mashy", "mashi"}
_NO = {"no", "no thanks", "cancel", "don't", "dont", "لا", "لأ", "لاء", "مش عايز", "مش عايزة",
       "مش عاوز", "متحفظش", "بلاش", "la", "la2", "laa", "mesh 3ayez", "msh 3ayez"}


def offer_text(fact: str, language: str) -> str:
    if language == "ar":
        return f"أفتكر المعلومة دي عنك؟ «{fact}». رد بأيوه أو لأ."
    return f"Should I remember this about you? “{fact}”. Reply yes or no."


def is_question(query: str) -> bool:
    return bool(_QUESTION_RE.search(query or ""))


def _decision(query: str) -> str | None:
    normalized = unicodedata.normalize("NFKC", query or "").casefold().strip()
    normalized = re.sub(r"[ً-ٰٟ]", "", normalized)
    normalized = " ".join(re.sub(r"[.!?,،؟؛]+", " ", normalized).split())
    if normalized in _YES:
        return "yes"
    if normalized in _NO:
        return "no"
    return None


def offer_actions(offer_id: str) -> list[dict[str, Any]]:
    """Structured Yes/No reply actions for a Player fact offer (#1013)."""
    return yes_no_actions(
        offer_id,
        offer_kind="player_fact",
        yes_en="Yes, remember it",
        yes_ar="أيوه، افتكرها",
        no_en="No",
        no_ar="لأ",
    )


def offer_turn(
    ledger: Any, query: str, language: str, reply: str
) -> tuple[str, list[dict[str, Any]]] | None:
    """The question chunk and structured reply actions to attach, or None."""
    getter = getattr(ledger, "get_pending_player_fact", None)
    pending = getter() if callable(getter) else None
    if pending is None or pending["shown"]:
        return None
    if is_question(query) or not reply.strip() or reply.rstrip().endswith(("?", "؟")):
        ledger.clear_pending_player_fact()
        return None
    ledger.mark_pending_player_fact_shown(pending["offer_id"])
    return (
        f"\n\n{offer_text(pending['text'], language)}",
        offer_actions(pending["offer_id"]),
    )


def offer_chunk(ledger: Any, query: str, language: str, reply: str) -> str | None:
    """The question to append after this turn's reply, or None (and the offer dropped)."""
    offered = offer_turn(ledger, query, language, reply)
    return offered[0] if offered is not None else None


def confirmation_reply(
    ledger: Any,
    query: str,
    latest_assistant: str,
    language: str,
    *,
    latest_actions: Sequence[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Saves or drops the open offer when the Player answers it; None when this turn is not an answer.

    Any other message drops an offer that was shown, so a later "yes" can't save it by surprise.
    """
    getter = getattr(ledger, "get_pending_player_fact", None)
    pending = getter() if callable(getter) else None
    if pending is None:
        return None
    if not pending["shown"]:
        ledger.clear_pending_player_fact()  # left over from a turn that failed before the offer
        return None
    decision, is_button = parse_offer_decision(query, pending["offer_id"])
    if is_button and decision is None:
        return None
    if is_button:
        answer = decision
    else:
        latest = latest_assistant or ""
        marker = FACT_OFFER_MARKER_RE.search(latest)
        matches_offer = (
            actions_have_offer_id(latest_actions, pending["offer_id"])
            or (marker is not None and marker.group(1) == pending["offer_id"])
            or offer_text(pending["text"], "en") in latest
            or offer_text(pending["text"], "ar") in latest
        )
        answer = _decision(query) if matches_offer else None
    ledger.clear_pending_player_fact()
    if answer is None:
        return None
    if answer == "no":
        return {"response_content": "Okay, I won't save that." if language == "en" else "تمام، مش هحفظها."}
    try:
        fact = ledger.add_player_fact(pending["text"])
    except ValueError:
        fact = None
        logger.warning("Pending Player fact failed validation on save")
    if fact is None:
        reply = (
            "You have 50 saved facts, the limit. Delete one in Settings, then tell me again."
            if language == "en"
            else "عندك 50 معلومة محفوظة، وده الحد الأقصى. امسح واحدة من الإعدادات وقولّي تاني."
        )
        return {"response_content": reply}
    reply = (
        f"Saved: “{fact['text']}”. You can edit or delete it in Settings."
        if language == "en"
        else f"اتحفظت: «{fact['text']}». تقدر تعدّلها أو تمسحها من الإعدادات."
    )
    return {"response_content": reply}
