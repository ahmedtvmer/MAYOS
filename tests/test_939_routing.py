"""#939: production chat misroutes. A question code can't answer goes to the model.

Production chat (2026-11-29) and the #902 tool suite showed code routes answering
before the model was asked: weekly set counts read as history, a history reply
that asked the Player to rephrase and then repeated itself, "what's my name" read
as an exercise, a food question sent to workout history, a swap offer skipped for
a fuzzy target name, a false clinical block, and Franco refused. No test calls a model.
"""

import pytest
from langchain_core.messages import HumanMessage

from agent import assistant_graph, chat_change_offer
from agent.assistant_graph import router_node, stream_assistant_turn
from tests.test_808_routing_swaps import (  # noqa: F401 - program_store is a pytest fixture
    _config, _scripted, _seed_program, _turn, program_store,
)

LEG_DAY = {"Leg Day": ["Kneeling Crunch", "barbell squat", "leg press"],
           "Chest Day": ["Incline Dumbbell Press", "Chest Fly", "barbell row"]}


def _route(store, message, monkeypatch, classifier=()):
    _seed_program(store, LEG_DAY)
    _scripted(monkeypatch, list(classifier))
    return router_node(_turn(message), _config(store))


# --- weekly set counts are program questions ----------------------------------------


def test_a_present_tense_set_count_follow_up_is_a_program_question(program_store, monkeypatch):
    # Production: «و كام مجموعة باي» after a weekly traps question went to history.
    route = _route(program_store, "و كام مجموعة باي", monkeypatch,
                   [{"intent": "exercise_history", "history_exercise": "Biceps Curl"}])

    assert route["intent"] == "coaching_qa"


def test_a_past_set_count_stays_history(program_store, monkeypatch):
    route = _route(program_store, "آخر مرة عملت كام set في البنش؟", monkeypatch)

    assert route["intent"] == "exercise_history"


# --- history the latest session can't answer goes to the model -------------------------


def test_an_exercise_missing_from_the_latest_session_goes_to_the_model(program_store, monkeypatch):
    # The fixed reply asked for "the last time it was logged" and then repeated itself.
    _seed_program(program_store, LEG_DAY)
    state = {**_turn("الإنكلاين بنش بتاعي بيتحسن ولا واقف؟"), "intent_metadata": {
        "arabic_history": True, "history_exercise_id": "808-incline-db-press",
        "history_exercise_name": "Incline Dumbbell Press"}}

    outcome = assistant_graph.exercise_history_node(state, _config(program_store))

    assert outcome["intent"] == "exercise_history_fallback"
    assert "response_content" not in outcome


@pytest.mark.parametrize("message", [
    "آخر مرة عملت كارديو كان امتى وقد إيه؟",
    "آخر مرة لعبت هاك سكوات شلت كام؟",
])
def test_an_unresolved_arabic_history_exercise_goes_to_the_model(program_store, monkeypatch, message):
    route = _route(program_store, message, monkeypatch,
                   [{"intent": "exercise_history", "history_exercise": "كارديو"}])

    assert route["intent"] != "arabic_swap_clarification"
    if route["intent"] == "exercise_history" and route["intent_metadata"].get("history_model_fallback"):
        outcome = assistant_graph.exercise_history_node({**_turn(message), **route}, _config(program_store))
        assert outcome["intent"] == "exercise_history_fallback"


def test_a_follow_up_pointing_back_goes_to_the_model(program_store, monkeypatch):
    # Production: «اخر مرا اتسجل فيها» got the last-session summary, not the exercise asked about.
    route = _route(program_store, "اخر مرا اتسجل فيها", monkeypatch,
                   [{"intent": "exercise_history", "history_whole_session": True}])

    assert route["intent_metadata"].get("history_model_fallback") is True


def test_the_exercise_not_found_question_is_gone():
    assert not hasattr(assistant_graph, "ARABIC_HISTORY_CLARIFICATION_RESPONSE")
    assert not hasattr(assistant_graph, "ARABIC_HISTORY_NO_SETS")


# --- name questions go to the model, which has the name on the card ---------------------


@pytest.mark.parametrize("message", ["و اسمي", "انا اسمي ايه", "انا اسمي ايه و اخر تمرينة عملتها امتي"])
def test_a_name_question_is_never_an_exercise(program_store, monkeypatch, message):
    route = _route(program_store, message, monkeypatch)

    assert route["intent"] == "coaching_qa"


def test_telling_the_name_still_saves_it(program_store, monkeypatch):
    route = _route(program_store, "اسمي كريم", monkeypatch)

    assert route["intent"] == "telemetry_intercept"
    assert "كريم" in route["intent_metadata"]["response_content"]


# --- food questions never reach workout history --------------------------------------


@pytest.mark.parametrize("message", [
    "what did i log for breakfast today", "how many calories did i have yesterday", "فطاري النهارده كان ايه؟",
])
def test_a_food_log_question_goes_to_the_model(program_store, monkeypatch, message):
    route = _route(program_store, message, monkeypatch, [{"intent": "coaching_qa"}])

    assert route["intent"] == "coaching_qa"


def test_a_workout_comparison_goes_to_the_models_history_tool(program_store, monkeypatch):
    # Was the fixed "requested time period is unavailable" reply.
    route = _route(program_store, "how was my last workout compared to the one before", monkeypatch)
    outcome = assistant_graph.exercise_history_node(
        {**_turn("how was my last workout compared to the one before"), **route}, _config(program_store))

    assert outcome["intent"] == "exercise_history_fallback"


# --- the #933 offer takes a target the swap path resolves ------------------------------


def test_a_swap_target_named_without_its_prefix_is_still_offered(program_store, monkeypatch):
    # Production: "Leg Press (Plate-Loaded)" is "45° Leg Press (Plate-Loaded)" in the
    # library, shared by several entries, so the exact-name check skipped the offer.
    with program_store.catalog_locked() as conn:
        for exercise_id in ("939-lp-a", "939-lp-b"):
            conn.execute("INSERT INTO exercises (id, name, body_part, target_muscle, equipment) "
                         "VALUES (?, '45° Leg Press (Plate-Loaded)', 'upper legs', 'quads', 'sled machine')",
                         (exercise_id,))
        conn.commit()
    _seed_program(program_store, LEG_DAY)
    reply = ('A sled press loads the quads without the crunch position. '
             'To make the change, send "swap Kneeling Crunch for Leg Press (Plate-Loaded)".')
    _scripted(monkeypatch, default_turn=reply)
    state = {**_turn(""), "messages": [HumanMessage(content="any tips for my legs on leg day?")]}
    "".join(stream_assistant_turn(state, ledger=program_store.ledger, store=program_store))

    # #1013: the offer is a pair of reply buttons, not a hidden marker.
    assert not chat_change_offer.MARKER_RE.search(state["response_content"])
    assert [action["offer_kind"] for action in state["reply_actions"]] == ["chat_change", "chat_change"]
    assert 'send "swap' not in state["response_content"]


# --- program exercise names don't read as symptoms ---------------------------------------


def _routing_context(store):
    return assistant_graph._SwapRoutingContext(store, store.ledger.get_active_program())


def test_a_program_exercise_name_is_not_a_symptom(program_store):
    _seed_program(program_store, LEG_DAY)

    metadata = assistant_graph._clinical_candidate_metadata(
        "why is kneeling crunch on two of my days?", _routing_context(program_store))

    assert metadata is None


def test_a_symptom_next_to_a_program_exercise_is_still_clinical(program_store):
    _seed_program(program_store, LEG_DAY)
    context = _routing_context(program_store)

    assert assistant_graph._without_program_exercise_names(
        "my knee hurts on kneeling crunch", context) == "my knee hurts on kneeling crunch"
    assert assistant_graph._clinical_candidate_metadata("my knee hurts on kneeling crunch", context) is not None


# --- Franco: refused by default; with the flag, the model answers non-clinical Franco -------

FRANCO_HISTORY = "a5er mara 3amalt leg curl kam kilo?"


def test_franco_is_refused_while_the_flag_is_off(monkeypatch):
    monkeypatch.delenv("FRANCO_UNDERSTANDING_ENABLED", raising=False)

    assert assistant_graph._clinical_turn_metadata(FRANCO_HISTORY) == {"raw_query": FRANCO_HISTORY, "franco": True}


def test_with_the_flag_non_clinical_franco_reaches_routing(monkeypatch):
    monkeypatch.setenv("FRANCO_UNDERSTANDING_ENABLED", "1")

    assert assistant_graph._clinical_turn_metadata(FRANCO_HISTORY) is None


@pytest.mark.parametrize("message", ["rokbety bt wag3ny fel squat", "my knee hurts 3ashan el squat ya basha"])
def test_with_the_flag_clinical_franco_is_still_intercepted(monkeypatch, message):
    monkeypatch.setenv("FRANCO_UNDERSTANDING_ENABLED", "1")

    assert assistant_graph._clinical_turn_metadata(message) is not None
