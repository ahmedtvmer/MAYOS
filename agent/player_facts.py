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

_KIDNEY_LIVER_CONDITIONS = frozenset({"kidney_failure", "liver_failure", "kidney", "liver"})
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_ARABIC_DIACRITICS_RE = re.compile(r"[\u064b-\u065f\u0670\u0640]")
_PROTEIN_WORD_RE = re.compile(r"\bprotein\b|بروتين|بروتيين", re.IGNORECASE)
_GRAMS_NUMBER_RE = re.compile(
    r"\d+(?:[.,]\d+)?\s*(?:"
    r"(?:g|gm|gms|grams?)(?![a-zA-Z])|"
    r"(?<![\u0600-\u06ff])(?:جرامات|غرامات|جرام|غرام|جم)(?![\u0600-\u06ff])"
    r")",
    re.IGNORECASE,
)
_DOCTOR_SOURCE_RE = re.compile(
    r"\b(?:doctor|dr\.?|doc|nephrologist|hepatologist|dietitian|dietician|nutritionist|physician|"
    r"prescribed|recommended|advised|told|said|gave)\b|"
    r"دكتور(?:ي|ة|تي)?|الدكتور(?:ة)?|طبيب|الطبيب|أخصائي|اخصائي|قال(?:لي|ي|تلي|ولي)?|حدد(?:لي|هولي)?|كتب(?:لي)?",
    re.IGNORECASE,
)
_PROTEIN_LIMIT_RE = re.compile(
    r"\b(?:limit(?:ed)?|cap(?:ped)?|max(?:imum)?|restrict(?:ed|ion)?|allowance|allowed|quota|"
    r"no\s+more\s+than|at\s+most|per\s+day|a\s+day|daily|/\s*day|target|intake)\b|"
    r"حد(?:\s+أقصى|\s+اقصى|\s+البروتين|ي)?|الحد|مسموح|بالكتير|أقصى|اقصى|في\s+اليوم|يوميا|تقليل|مقيد",
    re.IGNORECASE,
)


def is_refused_protein_limit_fact(ledger: Any, fact: str) -> bool:
    """True when ``fact`` states a doctor's protein amount or protein limit for a saved kidney/liver condition."""
    reader = getattr(ledger, "list_health_conditions", None)
    if not callable(reader):
        return False
    saved = {row["condition"] for row in reader() if row.get("condition")}
    if not (saved & _KIDNEY_LIVER_CONDITIONS):
        return False
    normalized = _ARABIC_DIACRITICS_RE.sub("", unicodedata.normalize("NFKC", str(fact or ""))).translate(_ARABIC_DIGITS)
    has_protein = bool(_PROTEIN_WORD_RE.search(normalized))
    has_grams = bool(_GRAMS_NUMBER_RE.search(normalized))
    if not (has_protein or has_grams):
        return False
    has_number = bool(re.search(r"\d", normalized))
    has_doctor = bool(_DOCTOR_SOURCE_RE.search(normalized))
    has_limit = bool(_PROTEIN_LIMIT_RE.search(normalized))
    if has_protein and (has_limit or (has_number and has_doctor)):
        return True
    if has_grams and has_doctor:
        return True
    return False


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


def _typed_answer_to_health_question(
    ledger: Any, query: str, latest_assistant: str, language: str,
    latest_actions: Sequence[dict[str, Any]] | None,
) -> dict[str, Any] | None:
    """A typed yes or no to the "Should I remember this?" card under the last reply (#1341).

    A reply that ends with its own question keeps the answer for itself.
    """
    from database.ledger.fact_updates import FactUpdateConflict
    from service import allergy_meals

    answer = _decision(query)
    reader = getattr(ledger, "open_fact_question", None)
    if answer is None or latest_actions or not callable(reader):
        return None
    if (latest_assistant or "").rstrip().endswith(("?", "؟")):
        return None
    question = reader()
    if question is None:
        return None
    try:
        line = allergy_meals.decide(ledger, question["id"], answer)
    except FactUpdateConflict as conflict:
        return {"response_content": conflict_text(conflict.reason, language)}
    if answer == "no":
        return {"response_content": "Okay, I won't save that." if language == "en" else "تمام، مش هحفظها."}
    note = (line or {}).get("meals")
    added = f"\n\n{note['en' if language == 'en' else 'ar']}" if note else ""
    return {"response_content": saved_text(question["text"], language) + added}


def saved_text(fact: str, language: str) -> str:
    return (
        f"Saved: “{fact}”. You can edit or delete it in Settings."
        if language == "en"
        else f"اتحفظت: «{fact}». تقدر تعدّلها أو تمسحها من الإعدادات."
    )


def conflict_text(reason: str, language: str) -> str:
    if reason == "full":
        return (
            "You have 50 saved facts, the limit. Delete one in Settings, then tell me again."
            if language == "en"
            else "عندك 50 معلومة محفوظة، وده الحد الأقصى. امسح واحدة من الإعدادات وقولّي تاني."
        )
    return (
        "That fact changed since then. You can edit it in Settings."
        if language == "en"
        else "المعلومة دي اتغيّرت من ساعتها. تقدر تعدّلها من الإعدادات."
    )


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
    typed = _typed_answer_to_health_question(ledger, query, latest_assistant, language, latest_actions)
    if typed is not None:
        return typed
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
        return {"response_content": conflict_text("full", language)}
    return {"response_content": saved_text(fact["text"], language)}
