"""#950: off-topic chat gets a rotating code reply, a warning at 3 and a pause at 5."""

from datetime import UTC, datetime, timedelta

import pytest

from agent import assistant_graph
from agent.player_prompt import STATIC_SYSTEM_CORE
from service import off_topic, weight_history
from svc.routers.admin import _off_topic_panel
from tests.fakes.chat_model import ScriptedChatModel
from tests.test_808_routing_swaps import (  # noqa: F401 - program_store is a pytest fixture
    _seed_program, _turn, program_store,
)

ACCOUNT = "acct-950"
TODAY = "2026-12-09"


@pytest.fixture(autouse=True)
def _fixed_day(monkeypatch):
    """The chat turn counts replies on TODAY, so a run that crosses midnight still passes (#1295)."""
    class _FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 9, 12, 0, tzinfo=UTC).astimezone(tz)

    # off_topic.local_day resolves the Player's day through weight_history.player_local_date.
    monkeypatch.setattr(weight_history, "datetime", _FrozenDateTime)


@pytest.mark.parametrize("text", ["OFF_TOPIC", " off_topic \n", "`OFF_TOPIC`", "**OFF_TOPIC**", "OFF-TOPIC."])
def test_the_marker_is_recognised_with_formatting_noise(text):
    assert off_topic.is_marker(text)


@pytest.mark.parametrize("text", ["", "That's off topic for me.", "OFF_TOPIC but here is the answer: 4"])
def test_a_real_answer_is_never_taken_for_the_marker(text):
    assert not off_topic.is_marker(text)


def test_every_script_has_rotating_replies_in_its_own_script():
    for script, replies in off_topic.REPLIES.items():
        assert len(replies) >= 4 and len(set(replies)) == len(replies), script
    assert all(any("؀" <= ch <= "ۿ" for ch in reply) for reply in off_topic.REPLIES["ar"])
    assert not any("؀" <= ch <= "ۿ" for reply in off_topic.REPLIES["franco"] for ch in reply)


def test_the_prompt_defines_the_scope_and_the_marker():
    assert "your whole reply is exactly OFF_TOPIC and nothing else: no answer, no explanation, no tool call" in STATIC_SYSTEM_CORE
    assert "(even 2+2)" in STATIC_SYSTEM_CORE and "writing or fixing code" in STATIC_SYSTEM_CORE
    assert "general health" in STATIC_SYSTEM_CORE and "football" in STATIC_SYSTEM_CORE


def test_consecutive_replies_never_repeat_a_wording(program_store):
    variants = [program_store.record_off_topic(ACCOUNT, f"2026-11-{day:02d}", 6)[1] for day in range(1, 21)]

    assert all(first != second for first, second in zip(variants, variants[1:]))


def test_the_pause_lifts_on_the_next_local_day(program_store):
    for _ in range(off_topic.PAUSE_AT):
        program_store.record_off_topic(ACCOUNT, "2026-11-30", 6)

    assert off_topic.paused_reply(program_store, ACCOUNT, "2026-11-30", "hi") == off_topic._PAUSED["en"]
    assert off_topic.paused_reply(program_store, ACCOUNT, "2026-12-01", "hi") is None


# --- in the chat turn ------------------------------------------------------------


def _chat(program_store, monkeypatch, message, turns):
    model = ScriptedChatModel(turns)
    monkeypatch.setattr(assistant_graph, "llm", model)
    state = {**_turn(message), "player_account_id": ACCOUNT}
    streamed = "".join(
        assistant_graph.stream_assistant_turn(state, ledger=program_store.ledger, store=program_store)
    )
    return state, streamed, model


@pytest.fixture
def seeded(program_store):
    _seed_program(program_store, {"Leg Day": ["Kneeling Crunch", "barbell squat", "leg press"]})
    return program_store


def test_an_off_topic_answer_becomes_a_counted_code_reply(seeded, monkeypatch):
    state, streamed, _model = _chat(seeded, monkeypatch, "what's the state of the US?", ["OFF_TOPIC"])

    assert state["response_content"] in off_topic.REPLIES["en"]
    assert streamed == state["response_content"]
    assert state["off_topic"] is True
    assert "OFF_TOPIC" not in str(state["messages"][-1].content)
    assert seeded.off_topic_count(ACCOUNT, TODAY) == 1


def test_an_in_scope_answer_is_not_counted(seeded, monkeypatch):
    state, _streamed, _model = _chat(seeded, monkeypatch, "how deep should I squat?", ["Hips just below knees."])

    assert state["response_content"] == "Hips just below knees."
    assert not state.get("off_topic")
    assert seeded.off_topic_count(ACCOUNT, TODAY) == 0


def test_warning_at_three_pause_at_five_then_no_model_call(seeded, monkeypatch):
    replies = [
        _chat(seeded, monkeypatch, "what's 2+2?", ["OFF_TOPIC"])[0]["response_content"]
        for _ in range(off_topic.PAUSE_AT)
    ]

    assert not any("Heads-up" in reply for reply in replies[:2])
    assert replies[2].endswith(off_topic._WARNING["en"][2])
    assert replies[3].endswith(off_topic._WARNING["en"][1])
    assert replies[4] == off_topic._PAUSED_NOW["en"]

    state, _streamed, model = _chat(seeded, monkeypatch, "ok how do I bench?", ["Should not be called."])

    assert state["response_content"] == off_topic._PAUSED["en"]
    assert state["off_topic"] is True
    assert model.calls == []


def test_an_arabic_off_topic_message_gets_an_arabic_reply(program_store):
    reply = off_topic.off_topic_reply(program_store, ACCOUNT, TODAY, "مين هيكسب الانتخابات؟")

    assert reply in off_topic.REPLIES["ar"]


# --- allowance and owner view ------------------------------------------------------


def _usage(store, turn_id, tokens):
    store.record_model_usage(
        ACCOUNT, "player", "test-model", tokens, 0, 0.0, False, purpose="chat", turn_id=turn_id
    )


def test_an_off_topic_turn_adds_nothing_to_the_daily_token_total(program_store):
    start = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    _usage(program_store, "turn-on-topic", 300)
    _usage(program_store, "turn-off-topic", 500)
    _usage(program_store, "turn-off-topic", 200)

    program_store.exempt_turn_model_usage("turn-off-topic", ACCOUNT)

    assert program_store.sum_model_tokens_for_account(ACCOUNT, start) == 300
    assert program_store.sum_model_tokens_for_account_role(ACCOUNT, "player", start) == 300


def test_the_owner_panel_shows_counts_and_the_pause_but_no_text():
    rows = [
        {"account_id": "a1", "username": "lifter1", "deleted": False, "recent_day": 5, "week": 9},
        {"account_id": "a2", "username": "lifter2", "deleted": False, "recent_day": 1, "week": 1},
    ]

    panel = _off_topic_panel(rows)

    assert "lifter1" in panel and "Paused" in panel and ">9<" in panel
    assert panel.count("Paused") == 1
    assert "No off-topic" in _off_topic_panel([])
