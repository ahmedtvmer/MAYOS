"""Clear past-training questions preload a workout-history read before the model runs (#899)."""

import json

import pytest
from langchain_core.messages import HumanMessage

from agent import context_router
from agent.player_tools import build_player_read_tools

BENCH_ID = "25"  # Bench Press (Barbell) in the tracked synthetic curation.


def _call(store, query):
    text = context_router._normalize(query)
    return context_router._workout_history_call(text, query, store.ledger, store)


@pytest.mark.parametrize("query,args", [
    ("What did I do in my last workout?", {"scope": "last_session"}),
    ("how heavy did I lift last session", {"scope": "last_session"}),
    ("عملت إيه في آخر تمرين؟", {"scope": "last_session"}),
    ("رفعت كام امبارح؟", {"scope": "date", "date": "yesterday"}),
    ("What did I lift on 2026-11-18?", {"scope": "date", "date": "2026-11-18"}),
    ("What did I train this week?", {"scope": "recent_sessions", "limit": 5}),
    ("How much did I bench press last workout?", {"scope": "exercise", "exercise": BENCH_ID}),
])
def test_past_training_questions_route_to_history(fresh_store, query, args):
    call = _call(fresh_store, query)

    assert call is not None
    assert call["name"] == "get_workout_history"
    assert call["args"] == args


@pytest.mark.parametrize("query", [
    "How should I warm up for bench?",
    "If I did 5 sets yesterday, should I rest today?",
    "Did I hit my protein target today?",
    "What cardio did I do last week?",
    "I lifted heavy today",
])
def test_other_messages_are_not_history_reads(fresh_store, query):
    assert _call(fresh_store, query) is None


def test_routed_history_lands_in_the_model_messages(fresh_store):
    ledger = fresh_store.ledger
    ledger.log_workout_session("s1", "2026-11-18", "Upper", "2026-11-18T10:00:00+00:00", "2026-11-18T11:00:00+00:00")
    ledger.log_workout_set("s1-1", "s1", BENCH_ID, 1, 80.0, 8, 8)
    tools, definitions = build_player_read_tools(ledger, fresh_store, "history-player")

    routed = context_router.route_player_context(
        [HumanMessage(content="What did I do in my last workout?")], ledger, fresh_store,
        {"tools": tools, "definitions": definitions, "language": "en"},
    )

    assert routed.topics == (context_router.WORKOUT_HISTORY_TOPIC,)
    result = json.loads(routed.messages[-1].content)
    assert result["sessions"][0]["date"] == "2026-11-18"
