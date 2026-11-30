"""One-word confirm for a Program change the assistant's reply names (#933, #934).

The model and its prompt stay as they are. After the model answers, code looks
for a change it can run: a swap command in «…» or a whole program written out
day by day. Code then replaces the reply with a short code-built question, and
the Player confirms with one word (or a button). Nothing changes before yes.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from agent.player_facts import _decision

KIND = "chat_change"
MARKER_RE = re.compile(r"<!--change-offer:([0-9a-f-]{36})-->")
BUTTON_RE = re.compile(r"\s*(yes|no)\s+([0-9a-f-]{36})\s*", re.IGNORECASE)
_QUOTED_RE = re.compile(r"«\s*([^«»\n]{3,200}?)\s*»|“([^”\n]{3,200}?)”|\"([^\"\n]{3,200}?)\"")
MAX_LISTED_DAYS = 5


def new_offer_id() -> str:
    return str(uuid.uuid4())


def quoted_commands(reply: str) -> list[str]:
    """Quoted text in the reply, in order; candidates for a command the Player could send."""
    return [next(group for group in match.groups() if group).strip(" .،,") for match in _QUOTED_RE.finditer(reply or "")]


def _with_marker(text: str, offer_id: str) -> str:
    return f"{text}\n<!--change-offer:{offer_id}-->"


def swap_offer_text(source: str, target: str, language: str, offer_id: str) -> str:
    if language == "ar":
        return _with_marker(f"تمام. هبدّل {source} بـ {target} في برنامجك. أنفّذ؟", offer_id)
    return _with_marker(f"Got it. I'll swap {source} for {target} in your program. Shall I do it?", offer_id)


def own_program_offer_text(days: list[dict[str, Any]], language: str, offer_id: str) -> str:
    count = sum(len(day["exercises"]) for day in days)
    names = [day["name"] for day in days[:MAX_LISTED_DAYS]]
    if language == "ar":
        listed = "، ".join(names)
        days_label = "يومين" if len(days) == 2 else f"{len(days)} أيام"
        return _with_marker(
            f"تمام. هغيّر برنامجك لـ {days_label}: {listed} ({count} تمرين). أنفّذ؟", offer_id)
    listed = ", ".join(names)
    return _with_marker(
        f"Got it. I'll change your program to {len(days)} days: {listed} ({count} exercises). Shall I do it?",
        offer_id)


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


def answer(query: str, latest_assistant: str, offer_id: str) -> str | None:
    """"yes" or "no" when this message answers the open offer; None otherwise."""
    button = BUTTON_RE.fullmatch(query or "")
    if button:
        return button.group(1).lower() if button.group(2) == offer_id else None
    marker = MARKER_RE.search(latest_assistant or "")
    if marker is None or marker.group(1) != offer_id:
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
