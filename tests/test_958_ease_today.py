"""#958: easing today's workout with pain routes to coaching_qa and appends one doctor line.

Reproduces the 2026-12-20 Arabic misroute («ركبتي واجعاني شوية من سكوات امبارح،
أخفف التمرين النهارده إزاي؟» going to exercise_history), verifies English and
Arabic variants through ``stream_assistant_turn`` with the scripted model,
checks that one doctor/physio line is appended once (and identically to streamed
and saved text) only for pain/ache on coaching_qa, and confirms real history
questions and sharp-pain stop replies keep their routes.
"""

from __future__ import annotations

import pytest

from agent.assistant_graph import (
    PAIN_DOCTOR_LINE_AR,
    PAIN_DOCTOR_LINE_EN,
    _pain_doctor_line_chunk,
    router_node,
    stream_assistant_turn,
)
from agent.clinical_guard import has_pain_or_ache_mention, reply_mentions_doctor_or_physio
from tests.test_808_routing_swaps import (  # noqa: F401 - program_store is a pytest fixture
    _config,
    _scripted,
    _seed_program,
    _turn,
    program_store,
)

PROGRAM_DAYS = {
    "Leg Day": ["Kneeling Crunch", "barbell squat", "leg press"],
    "Chest Day": ["Incline Dumbbell Press", "Chest Fly", "barbell row"],
}

TICKET_MESSAGE_AR = "ركبتي واجعاني شوية من سكوات امبارح، أخفف التمرين النهارده إزاي؟"
TICKET_MESSAGE_EN = "my knee hurts a little from yesterday's squats, how do I lighten today's workout?"

ARABIC_EASE_REPLY = (
    "خفّف الوزن النهارده وقلّل مجموعة أو مجموعتين، وخلّي عندك على الأقل عدّة أو عدّتين في الاحتياط (RIR 1-2)."
)
ENGLISH_EASE_REPLY = (
    "Drop the load and trim a set or two today, keeping at least 1-2 reps in reserve (RIR)."
)


def _run_stream(store, message: str, monkeypatch, turns=(), default_turn=None):
    _seed_program(store, PROGRAM_DAYS)
    _scripted(monkeypatch, list(turns), default_turn=default_turn)
    state = _turn(message)
    streamed = "".join(
        stream_assistant_turn(state, ledger=store.ledger, store=store)
    )
    saved = state["response_content"]
    assert saved == streamed
    assert state["messages"][-1].content == streamed
    return state, streamed


# --- 1. Ticket message & Arabic variants route to coaching_qa + doctor line ----


def test_ticket_message_routes_to_coaching_qa_and_appends_arabic_doctor_line(
    program_store, monkeypatch
):
    state, streamed = _run_stream(
        program_store,
        TICKET_MESSAGE_AR,
        monkeypatch,
        turns=[{"intent": "coaching_qa"}, ARABIC_EASE_REPLY],
    )

    assert state["intent"] == "coaching_qa"
    assert ARABIC_EASE_REPLY in streamed
    assert streamed.count(PAIN_DOCTOR_LINE_AR) == 1
    assert PAIN_DOCTOR_LINE_EN not in streamed


def test_ticket_message_stays_coaching_qa_even_if_arabic_classifier_says_history(
    program_store, monkeypatch
):
    state, streamed = _run_stream(
        program_store,
        TICKET_MESSAGE_AR,
        monkeypatch,
        turns=[
            {"intent": "exercise_history", "history_exercise": "Squat"},
            ARABIC_EASE_REPLY,
        ],
    )

    assert state["intent"] == "coaching_qa"
    assert streamed.count(PAIN_DOCTOR_LINE_AR) == 1


@pytest.mark.parametrize(
    "variant",
    [
        # Short
        "ركبتي واجعاني من سكوات امبارح، أخفف إزاي؟",
        # Misspelled (النهرده, no hamza, ازاي)
        "ركبتي واجعاني من تمرين امبارح، اخفف التمرين النهرده ازاي؟",
        # Differently ordered: question first, yesterday's squats second
        "أعمل إيه النهارده؟ ركبتي واجعاني شوية من سكوات امبارح",
        # Differently ordered with ألعب إزاي النهارده
        "سكوات امبارح مخلي ركبتي واجعاني، ألعب إزاي النهارده؟",
        # أقلل variant
        "أقلل المجموعات النهارده إزاي؟ ركبتي واجعاني من امبارح",
    ],
)
def test_short_misspelled_and_reordered_variants_route_to_coaching_qa_with_doctor_line(
    program_store, monkeypatch, variant
):
    state, streamed = _run_stream(
        program_store,
        variant,
        monkeypatch,
        turns=[{"intent": "coaching_qa"}, ARABIC_EASE_REPLY],
    )

    assert state["intent"] == "coaching_qa"
    assert streamed.count(PAIN_DOCTOR_LINE_AR) == 1


# --- 2. English version routes to coaching_qa + English doctor line ------------


@pytest.mark.parametrize(
    "message",
    [
        TICKET_MESSAGE_EN,
        "my knee hurts a little from my last workout, how do I ease up today?",
        "my knee hurts from my last workout. How do I lighten today's workout?",
    ],
)
def test_english_ease_today_with_pain_appends_english_doctor_line(
    program_store, monkeypatch, message
):
    state, streamed = _run_stream(
        program_store,
        message,
        monkeypatch,
        turns=[ENGLISH_EASE_REPLY],
    )

    assert state["intent"] == "coaching_qa"
    assert ENGLISH_EASE_REPLY in streamed
    assert streamed.count(PAIN_DOCTOR_LINE_EN) == 1
    assert PAIN_DOCTOR_LINE_AR not in streamed


# --- 3. Tired-only and normal DOMS get no doctor line --------------------------


def test_arabic_tired_only_message_gets_no_doctor_line(program_store, monkeypatch):
    state, streamed = _run_stream(
        program_store,
        "أنا مرهق جدا النهارده، أخفف المجموعات إزاي؟",
        monkeypatch,
        turns=[{"intent": "coaching_qa"}, ARABIC_EASE_REPLY],
    )

    assert state["intent"] == "coaching_qa"
    assert PAIN_DOCTOR_LINE_AR not in streamed
    assert PAIN_DOCTOR_LINE_EN not in streamed


def test_english_tired_and_doms_messages_get_no_doctor_line(program_store, monkeypatch):
    for message in (
        "I'm really tired today, how do I lighten my sets?",
        "My quads are sore from DOMS after yesterday's squats, how do I lighten today's workout?",
    ):
        state, streamed = _run_stream(
            program_store,
            message,
            monkeypatch,
            turns=[ENGLISH_EASE_REPLY],
        )

        assert state["intent"] == "coaching_qa"
        assert PAIN_DOCTOR_LINE_EN not in streamed
        assert PAIN_DOCTOR_LINE_AR not in streamed


def test_arabic_benign_doms_message_gets_no_doctor_line(program_store, monkeypatch):
    state, streamed = _run_stream(
        program_store,
        "عندي شد عضلي وتكسير تاني يوم بعد التمرين، أخفف التمرين النهارده إزاي؟",
        monkeypatch,
        turns=[{"intent": "coaching_qa"}, ARABIC_EASE_REPLY],
    )

    assert state["intent"] == "coaching_qa"
    assert PAIN_DOCTOR_LINE_AR not in streamed


# --- 4. Reply already naming a doctor or physio gets no duplicate --------------


def test_arabic_reply_already_naming_doctor_is_not_duplicated(program_store, monkeypatch):
    reply_with_doctor = (
        "خفّف الوزن وخلّي عندك RIR 2 النهارده، ولو الوجع كمّل اكشف عند دكتور."
    )
    state, streamed = _run_stream(
        program_store,
        TICKET_MESSAGE_AR,
        monkeypatch,
        turns=[{"intent": "coaching_qa"}, reply_with_doctor],
    )

    assert state["intent"] == "coaching_qa"
    assert streamed == reply_with_doctor
    assert PAIN_DOCTOR_LINE_AR not in streamed


def test_english_reply_already_naming_physiotherapist_is_not_duplicated(
    program_store, monkeypatch
):
    reply_with_physio = (
        "Keep at least 2 RIR and lighter load today, and see a physiotherapist if it lingers."
    )
    state, streamed = _run_stream(
        program_store,
        TICKET_MESSAGE_EN,
        monkeypatch,
        turns=[reply_with_physio],
    )

    assert state["intent"] == "coaching_qa"
    assert streamed == reply_with_physio
    assert PAIN_DOCTOR_LINE_EN not in streamed


# --- 5. Real history questions still route to history --------------------------


@pytest.mark.parametrize(
    "message",
    [
        "عملت ايه في السكوات امبارح؟",
        "how did my squats go yesterday?",
    ],
)
def test_real_history_questions_still_route_to_history(program_store, monkeypatch, message):
    _seed_program(program_store, PROGRAM_DAYS)
    _scripted(monkeypatch, default_turn="No squat session is logged yet.")

    route = router_node(_turn(message), _config(program_store))
    assert route["intent"] == "exercise_history"

    state = _turn(message)
    streamed = "".join(
        stream_assistant_turn(state, ledger=program_store.ledger, store=program_store)
    )
    assert state["intent"] in {"exercise_history", "exercise_history_fallback"}
    assert state["response_content"] == streamed
    assert state["messages"][-1].content == streamed
    assert PAIN_DOCTOR_LINE_AR not in streamed
    assert PAIN_DOCTOR_LINE_EN not in streamed


# --- 6. Sharp pain still triggers the clinical stop reply (no doctor line) -----


@pytest.mark.parametrize(
    "message",
    [
        "عندي ألم حاد في ركبتي وانا بلعب سكوات",
        "I felt a sharp pain in my knee during squats",
    ],
)
def test_sharp_pain_still_gets_clinical_stop_reply_without_appended_doctor_line(
    program_store, monkeypatch, message
):
    state, streamed = _run_stream(
        program_store,
        message,
        monkeypatch,
        turns=[],
    )

    assert state["intent"] == "clinical_intercept"
    assert PAIN_DOCTOR_LINE_AR not in streamed
    assert PAIN_DOCTOR_LINE_EN not in streamed


# --- 7. Direct checks for pain detection & helper idempotency ------------------


@pytest.mark.parametrize(
    "message",
    [
        "ركبتي واجعاني شوية",
        "كتفي بيوجعني النهارده",
        "عندي وجع في ضهري",
        "my shoulder aches a bit",
        "rokbety wag3any shwaya",
    ],
)
def test_pain_detector_covers_arabic_english_and_franco(message):
    assert has_pain_or_ache_mention(message, franco_message="wag3any" in message) is True


def test_doctor_line_helper_never_appends_twice_or_to_non_coaching_intent():
    chunk = _pain_doctor_line_chunk("coaching_qa", TICKET_MESSAGE_AR, ARABIC_EASE_REPLY)
    assert chunk == f"\n\n{PAIN_DOCTOR_LINE_AR}"
    combined = ARABIC_EASE_REPLY + chunk
    assert reply_mentions_doctor_or_physio(combined) is True
    assert _pain_doctor_line_chunk("coaching_qa", TICKET_MESSAGE_AR, combined) is None
    assert _pain_doctor_line_chunk("clinical_intercept", TICKET_MESSAGE_AR, ARABIC_EASE_REPLY) is None
    assert _pain_doctor_line_chunk("exercise_history", TICKET_MESSAGE_AR, ARABIC_EASE_REPLY) is None
