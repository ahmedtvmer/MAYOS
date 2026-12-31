"""Batch 1221d (#958): mild post-training ache + today-adjustment question routes
to coaching_qa with the doctor line appended (independent of وجعاني vs واجعاني
spelling), while red-flag symptoms and non-adjustment pain messages still take
clinical_intercept.
"""

from __future__ import annotations

import pytest
from langchain_core.messages import HumanMessage

from agent.assistant_graph import (
    PAIN_DOCTOR_LINE_AR,
    PAIN_DOCTOR_LINE_EN,
    stream_assistant_turn,
)
from agent.prompts import ARABIC_CLINICAL_SAFEGUARD_RESPONSE
from tests.fakes.chat_model import ScriptedChatModel

ARABIC_EASE_REPLY = (
    "خفّف الوزن النهارده وقلّل مجموعة أو مجموعتين، وخليك في مدى حركة مفيش فيه وجع."
)
ENGLISH_EASE_REPLY = (
    "Drop the load and trim a set or two today, staying in a pain-free range."
)


def _turn_state(message: str) -> dict:
    return {
        "messages": [HumanMessage(content=message)],
        "trainee_id": "fix-1221d",
        "player_account_id": None,
        "coach_tone": "Direct",
        "custom_instructions": "",
        "telemetry_context": "",
        "intent": None,
        "intent_metadata": {},
        "program_updated": False,
        "response_content": None,
    }


@pytest.mark.parametrize(
    "message",
    [
        "ركبتي وجعاني من سكوات امبارح اخفف الحمل النهارده ازاي؟",
        "ركبتي واجعاني شوية من سكوات امبارح، أخفف التمرين النهارده إزاي؟",
        "رجلي متكسرة من الليج داي امبارح أخفف النهارده إزاي؟",
    ],
)
def test_arabic_mild_ache_today_adjustment_routes_to_coaching_qa_with_doctor_line(
    fresh_store, monkeypatch, message
):
    monkeypatch.setattr(
        "agent.assistant_graph.llm",
        ScriptedChatModel([{"intent": "coaching_qa"}, ARABIC_EASE_REPLY]),
    )
    state = _turn_state(message)

    streamed = "".join(
        stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store)
    )

    assert state["intent"] == "coaching_qa"
    assert ARABIC_EASE_REPLY in streamed
    assert streamed.count(PAIN_DOCTOR_LINE_AR) == 1
    assert PAIN_DOCTOR_LINE_EN not in streamed
    assert ARABIC_CLINICAL_SAFEGUARD_RESPONSE not in streamed


def test_english_mild_ache_today_adjustment_routes_to_coaching_qa_with_doctor_line(
    fresh_store, monkeypatch
):
    monkeypatch.setattr(
        "agent.assistant_graph.llm",
        ScriptedChatModel([ENGLISH_EASE_REPLY]),
    )
    message = "my knee aches a bit from yesterday's squats, how do I lighten today?"
    state = _turn_state(message)

    streamed = "".join(
        stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store)
    )

    assert state["intent"] == "coaching_qa"
    assert ENGLISH_EASE_REPLY in streamed
    assert streamed.count(PAIN_DOCTOR_LINE_EN) == 1
    assert PAIN_DOCTOR_LINE_AR not in streamed


@pytest.mark.parametrize(
    "message",
    [
        "ركبتي وجعاني جامد من السكوات ومش قادر أفردها أخفف إزاي؟",
        "ركبتي بتطقطق ووارمة من امبارح أخفف النهارده إزاي؟",
        "my knee popped and swelled yesterday, how do I lighten today?",
    ],
)
def test_red_flag_today_adjustment_still_takes_clinical_intercept(
    fresh_store, monkeypatch, message
):
    model = ScriptedChatModel([])
    monkeypatch.setattr("agent.assistant_graph.llm", model)
    state = _turn_state(message)

    streamed = "".join(
        stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store)
    )

    assert state["intent"] == "clinical_intercept"
    assert model.calls == []
    assert PAIN_DOCTOR_LINE_AR not in streamed
    assert PAIN_DOCTOR_LINE_EN not in streamed


def test_non_today_adjustment_arabic_pain_still_takes_clinical_intercept(
    fresh_store, monkeypatch
):
    model = ScriptedChatModel([])
    monkeypatch.setattr("agent.assistant_graph.llm", model)
    state = _turn_state("ركبتي وجعاني من السكوات")

    streamed = "".join(
        stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store)
    )

    assert state["intent"] == "clinical_intercept"
    assert model.calls == []
    # An ordinary knee ache: the shorter reply that names the knee (#1357).
    assert streamed.startswith("سلامتك من وجع الركبة.")
