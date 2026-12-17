"""Structured reply-action protocol attached to code-made assistant messages (#1013).

Only deterministic server code constructs reply actions; the model never emits
them. Actions are stored in ``chat_history.actions_json``, sent on the SSE
``done`` frame under ``actions``, and returned on assistant messages from
``GET /chat/history``.

The ``kind`` field is the protocol discriminator so downstream features (such as
#1014 profile navigation buttons: ``open_exercise`` / ``open_food``) can share
the same storage and wire envelope without changing reply-action handling.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any

ACTION_KIND_REPLY = "reply"
# Profile buttons (#1014): open an exercise or food profile; they send nothing.
ACTION_KIND_OPEN_EXERCISE = "open_exercise"
ACTION_KIND_OPEN_FOOD = "open_food"
_OPEN_KINDS = {ACTION_KIND_OPEN_EXERCISE: "exercise_id", ACTION_KIND_OPEN_FOOD: "food_id"}
ALLOWED_ACTION_KINDS: frozenset[str] = frozenset({ACTION_KIND_REPLY, *_OPEN_KINDS})

STYLE_PRIMARY = "primary"
STYLE_SECONDARY = "secondary"
STYLE_CHOICE = "choice"
ALLOWED_STYLES: frozenset[str] = frozenset({STYLE_PRIMARY, STYLE_SECONDARY, STYLE_CHOICE})

# Matches a button-submitted Yes/No decision carrying the offer id. Offer ids
# are dashed UUIDs for most kinds, but injury-backed offers (physician_followup,
# injury_resolution) use the injury id: 32 hex characters without dashes.
OFFER_DECISION_RE = re.compile(
    r"\s*(yes|no)\s+"
    r"((?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{32}))\s*",
    re.IGNORECASE,
)

# Legacy hidden HTML comment markers stored before #1013 (v73). Used strictly
# as a read-only fallback for pre-upgrade chat_history rows where actions_json
# is NULL; never emitted for new turns.
_LEGACY_MOVEMENT_MARKER_RE = re.compile(r"<!--movement-offer:([0-9a-f-]{36})-->")
_LEGACY_FACT_MARKER_RE = re.compile(r"<!--fact-offer:([0-9a-f-]{36})-->")
_LEGACY_CHANGE_MARKER_RE = re.compile(r"<!--change-offer:([0-9a-f-]{36})-->")


def reply_action(
    *,
    label_en: str,
    label_ar: str,
    answer: str,
    offer_id: str,
    offer_kind: str | None = None,
    style: str | None = None,
) -> dict[str, Any]:
    """Constructs one validated ``reply`` action dict."""
    action: dict[str, Any] = {
        "kind": ACTION_KIND_REPLY,
        "label_en": str(label_en).strip(),
        "label_ar": str(label_ar).strip(),
        "answer": str(answer).strip(),
        "offer_id": str(offer_id).strip(),
    }
    if offer_kind:
        action["offer_kind"] = str(offer_kind).strip()
    if style in ALLOWED_STYLES:
        action["style"] = style
    return action


def open_profile_action(kind: str, target_id: str, *, label_en: str, label_ar: str) -> dict[str, Any] | None:
    """One profile button (#1014); None for an unknown kind or empty id."""
    field = _OPEN_KINDS.get(kind)
    clean_id = str(target_id or "").strip()
    if field is None or not clean_id or not label_en.strip() or not label_ar.strip():
        return None
    return {"kind": kind, "label_en": label_en.strip(), "label_ar": label_ar.strip(), field: clean_id}


def yes_no_actions(
    offer_id: str,
    *,
    offer_kind: str,
    yes_en: str = "Yes",
    yes_ar: str = "أيوه",
    no_en: str = "No",
    no_ar: str = "لا",
) -> list[dict[str, Any]]:
    """Standard two-button Yes/No reply actions bound to ``offer_id``."""
    clean_id = str(offer_id or "").strip()
    if not clean_id:
        return []
    return [
        reply_action(
            label_en=yes_en,
            label_ar=yes_ar,
            answer=f"yes {clean_id}",
            offer_id=clean_id,
            offer_kind=offer_kind,
            style=STYLE_PRIMARY,
        ),
        reply_action(
            label_en=no_en,
            label_ar=no_ar,
            answer=f"no {clean_id}",
            offer_id=clean_id,
            offer_kind=offer_kind,
            style=STYLE_SECONDARY,
        ),
    ]


def choice_actions(
    offer_id: str,
    options: Sequence[str | tuple[str, str, str]],
    *,
    offer_kind: str,
) -> list[dict[str, Any]]:
    """One button per option on a code-made choice question.

    Each option is either a string (used as both EN/AR label and fixed answer,
    e.g. an Exercise display name) or a ``(label_en, label_ar, answer)`` tuple.
    """
    clean_id = str(offer_id or "").strip()
    if not clean_id:
        return []
    built: list[dict[str, Any]] = []
    seen_answers: set[str] = set()
    for option in options:
        if isinstance(option, tuple):
            label_en, label_ar, answer = (str(part).strip() for part in option)
        else:
            label_en = label_ar = answer = str(option).strip()
        if not label_en or not label_ar or not answer:
            continue
        key = answer.casefold()
        if key in seen_answers:
            continue
        seen_answers.add(key)
        built.append(
            reply_action(
                label_en=label_en,
                label_ar=label_ar,
                answer=answer,
                offer_id=clean_id,
                offer_kind=offer_kind,
                style=STYLE_CHOICE,
            )
        )
    return built


def parse_offer_decision(
    query: str, expected_offer_id: str | None
) -> tuple[str | None, bool]:
    """Parses a button-sent ``yes/no <offer-id>`` reply against ``expected_offer_id``.

    ``offer-id`` is either a dashed UUID or a 32-character hex id (injury ids).

    Returns ``(decision, is_button)``:
    - ``("yes" | "no", True)`` when ``query`` is a button decision for this offer.
    - ``(None, True)`` when ``query`` is a button decision for a different offer id.
    - ``(None, False)`` when ``query`` is ordinary text (caller should parse typed words).
    """
    match = OFFER_DECISION_RE.fullmatch(query or "")
    if match is None:
        return None, False
    expected = str(expected_offer_id or "").strip().lower()
    if not expected or match.group(2).lower() != expected:
        return None, True
    return match.group(1).lower(), True


def actions_have_offer_id(
    actions: Sequence[dict[str, Any]] | None, offer_id: str | None
) -> bool:
    """True when ``actions`` carries at least one action bound to ``offer_id``."""
    expected = str(offer_id or "").strip().lower()
    if not expected or not actions:
        return False
    return any(
        isinstance(item, dict) and str(item.get("offer_id") or "").strip().lower() == expected
        for item in actions
    )


def sanitize_reply_actions(actions: Any) -> list[dict[str, Any]]:
    """Validates and normalizes a list of action dicts before storage or wire output."""
    if not isinstance(actions, list):
        return []
    clean: list[dict[str, Any]] = []
    for item in actions:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "").strip()
        if kind not in ALLOWED_ACTION_KINDS:
            continue
        label_en = str(item.get("label_en") or "").strip()
        label_ar = str(item.get("label_ar") or "").strip()
        if not label_en or not label_ar:
            continue
        if kind == ACTION_KIND_REPLY:
            answer = str(item.get("answer") or "").strip()
            offer_id = str(item.get("offer_id") or "").strip()
            if not answer or not offer_id:
                continue
            normalized = reply_action(
                label_en=label_en,
                label_ar=label_ar,
                answer=answer,
                offer_id=offer_id,
                offer_kind=str(item.get("offer_kind") or "").strip() or None,
                style=str(item.get("style") or "").strip() or None,
            )
            clean.append(normalized)
        elif kind in _OPEN_KINDS:
            opened = open_profile_action(
                kind, str(item.get(_OPEN_KINDS[kind]) or ""), label_en=label_en, label_ar=label_ar
            )
            if opened is not None:
                clean.append(opened)
    return clean


def parse_stored_reply_actions(raw_json: Any) -> list[dict[str, Any]]:
    """Parses ``chat_history.actions_json`` safely; corrupt values return empty."""
    if not isinstance(raw_json, str) or not raw_json.strip():
        return []
    try:
        parsed = json.loads(raw_json)
    except (TypeError, ValueError, json.JSONDecodeError):
        return []
    return sanitize_reply_actions(parsed)


def legacy_marker_actions(content: str) -> list[dict[str, Any]]:
    """Synthesizes reply actions for pre-v73 messages that still carry hidden markers."""
    text = str(content or "")
    if not text or "<!--" not in text:
        return []
    movement = _LEGACY_MOVEMENT_MARKER_RE.search(text)
    if movement is not None:
        return yes_no_actions(
            movement.group(1),
            offer_kind="movement_restriction",
            yes_en="Yes, keep them out",
            yes_ar="نعم، استبعدها",
            no_en="No",
            no_ar="لا",
        )
    fact = _LEGACY_FACT_MARKER_RE.search(text)
    if fact is not None:
        return yes_no_actions(
            fact.group(1),
            offer_kind="player_fact",
            yes_en="Yes, remember it",
            yes_ar="أيوه، افتكرها",
            no_en="No",
            no_ar="لأ",
        )
    change = _LEGACY_CHANGE_MARKER_RE.search(text)
    if change is not None:
        return yes_no_actions(
            change.group(1),
            offer_kind="chat_change",
            yes_en="Yes, do it",
            yes_ar="آه، نفّذ",
            no_en="No",
            no_ar="لأ",
        )
    return []
