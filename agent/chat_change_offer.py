"""One-word confirm for a Program change the assistant's reply names (#933, #934).

The model and its prompt stay as they are. After the model answers, code looks
for a change it can run: a swap command in «…» or a whole program written out
day by day. Code then replaces the reply with a short code-built question, and
the Player confirms with one word (or a button). Nothing changes before yes.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from typing import Any

from agent.player_facts import _decision
from agent.reply_actions import actions_have_offer_id, parse_offer_decision, yes_no_actions

KIND = "chat_change"
# Legacy marker pattern kept only to answer pre-v73 stored messages (#1013).
MARKER_RE = re.compile(r"<!--change-offer:([0-9a-f-]{36})-->")
BUTTON_RE = re.compile(r"\s*(yes|no)\s+([0-9a-f-]{36})\s*", re.IGNORECASE)
_QUOTED_RE = re.compile(r"«\s*([^«»\n]{3,200}?)\s*»|“([^”\n]{3,200}?)”|\"([^\"\n]{3,200}?)\"")
MAX_LISTED_DAYS = 5


def new_offer_id() -> str:
    return str(uuid.uuid4())


def quoted_commands(reply: str) -> list[str]:
    """Quoted text in the reply, in order; candidates for a command the Player could send."""
    return [next(group for group in match.groups() if group).strip(" .،,") for match in _QUOTED_RE.finditer(reply or "")]


def offer_actions(offer_id: str) -> list[dict[str, Any]]:
    """Structured Yes/No reply actions for a Program change offer (#1013)."""
    return yes_no_actions(
        offer_id,
        offer_kind="chat_change",
        yes_en="Yes, do it",
        yes_ar="آه، نفّذ",
        no_en="No",
        no_ar="لأ",
    )


def swap_offer_text(
    source: str, target: str, language: str, offer_id: str | None = None
) -> str:
    del offer_id  # Carried on structured reply actions (#1013), never as hidden HTML.
    if language == "ar":
        return f"تمام. هبدّل {source} بـ {target} في برنامجك. أنفّذ؟"
    return f"Got it. I'll swap {source} for {target} in your program. Shall I do it?"


def own_program_offer_text(
    days: list[dict[str, Any]], language: str, offer_id: str | None = None
) -> str:
    del offer_id  # Carried on structured reply actions (#1013), never as hidden HTML.
    count = sum(len(day["exercises"]) for day in days)
    names = [day["name"] for day in days[:MAX_LISTED_DAYS]]
    if language == "ar":
        listed = "، ".join(names)
        days_label = "يومين" if len(days) == 2 else f"{len(days)} أيام"
        return f"تمام. هغيّر برنامجك لـ {days_label}: {listed} ({count} تمرين). أنفّذ؟"
    listed = ", ".join(names)
    return (
        f"Got it. I'll change your program to {len(days)} days: {listed} ({count} exercises). Shall I do it?"
    )


def unknown_exercises_text(names: list[str], language: str) -> str:
    listed = ", ".join(names[:6])
    if language == "ar":
        return f"مش لاقي التمارين دي في مكتبة التمارين: {listed}. مفيش حاجة اتغيرت؛ ابعتلي أساميها بالظبط وأنا أجهزه."
    return (f"I can't find these in the Exercise library: {listed}. Nothing changed; "
            "send me their exact names and I'll set it up.")


def blocked_text(reason: str, language: str) -> str:
    if reason == "coach_controlled":
        return ("برنامجك من الكوتش، فمقدرش أغيّره من هنا. مفيش حاجة اتغيرت." if language == "ar"
                else "Your Coach manages your program, so I can't change it here. Nothing changed.")
    return ("في تمرين من دول ممنوع عليك بسبب قيود الحركة المسجّلة. مفيش حاجة اتغيرت." if language == "ar"
            else "One of these exercises is blocked by your saved movement restrictions. Nothing changed.")


def answer(
    query: str,
    latest_assistant: str,
    offer_id: str,
    *,
    offer_text: str | None = None,
    latest_actions: Sequence[dict[str, Any]] | None = None,
) -> str | None:
    """"yes" or "no" when this message answers the open offer; None otherwise."""
    decision, is_button = parse_offer_decision(query, offer_id)
    if is_button:
        return decision
    latest = (latest_assistant or "").strip()
    marker = MARKER_RE.search(latest)
    matches_offer = (
        actions_have_offer_id(latest_actions, offer_id)
        or (marker is not None and marker.group(1) == offer_id)
        or (offer_text is not None and latest == offer_text.strip())
        or (
            offer_text is None
            and latest_actions is None
            and latest.endswith(("Shall I do it?", "أنفّذ؟"))
        )
    )
    if not matches_offer:
        return None
    return _decision(query)


def cancelled_text(language: str) -> str:
    return "تمام، مفيش حاجة اتغيرت." if language == "ar" else "Okay, nothing changed."


def saved_own_program_text(days: int, language: str) -> str:
    if language == "ar":
        label = "يومين" if days == 2 else f"{days} أيام"
        return f"حفظت برنامجك الجديد ({label}). تقدر تشوفه في تبويب البرنامج."
    return f"I saved your new {days}-day program. You can see it in the Program tab."


def stale_text(language: str) -> str:
    return ("برنامجك اتغير من وقت ما سألتك، فمنفذتش حاجة. اطلبها تاني." if language == "ar"
            else "Your program changed since I asked, so I didn't change anything. Ask me again.")
