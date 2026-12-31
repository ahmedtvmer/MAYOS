"""An open edit preview stays answerable (#1084); a photo turn confirms what it saved (#1085)."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from agent import assistant_graph
from agent.ProgramState import (
    PersistedProgramDaySchema,
    PersistedProgramExerciseSchema,
    PersistedProgramSchema,
)
from service.chat import build_turn_state
from tests.fakes.chat_model import ScriptedChatModel

ACCOUNT_ID = "00000000-0000-4000-8000-000000000001"
PNG = "iVBORw0KGgo="


@pytest.fixture(autouse=True)
def _fresh_request_limit():
    # One account asks for many rebuilds here; the per-minute limit is not under test.
    from service.model_limits import reset_model_limits

    reset_model_limits()
    yield
    reset_model_limits()


@pytest.fixture
def player(fresh_store, monkeypatch):
    ledger = fresh_store.ledger
    rows = fresh_store.catalog_conn.execute("SELECT id, name FROM exercises ORDER BY id LIMIT 2").fetchall()
    days = [
        PersistedProgramDaySchema(day_name=f"Leg {name}", day_order=order, exercises=[
            PersistedProgramExerciseSchema(exercise_id=str(row[0]), exercise_name=str(row[1]),
                target_sets=3, target_reps_min=8, target_reps_max=12)])
        for order, (name, row) in enumerate(zip("AB", rows), 1)
    ]
    ledger.save_training_program(PersistedProgramSchema(
        program_name="Plan", split_type="Lower", weekly_frequency=2, days=days).model_dump())
    ledger.upsert_player_profile({
        "gender": "male", "age": 30, "height_cm": 175, "weight_kg": 80,
        "equipment_access": "Commercial gym", "injuries_or_limitations": "None",
        "weekly_frequency": 4, "training_age_years": 3, "rep_preference": "balanced",
        "current_goal": "build_muscle",
    })
    return fresh_store


def _turn(store, messages, **extra):
    state = build_turn_state("player", messages, player_account_id=ACCOUNT_ID, **extra)
    streamed = "".join(assistant_graph.stream_assistant_turn(state, ledger=store.ledger, store=store))
    return state, streamed


@pytest.mark.parametrize(("request_text", "yes"), [
    ("add biceps and triceps to my leg days", "yes"),
    ("ضيف بايسبس وترايسبس لأيام الرجل", "أيوه"),
])
def test_yes_still_confirms_the_edit_when_a_physician_question_is_due(player, request_text, yes):
    ledger = player.ledger
    injury, _ = ledger.create_injury_record("shoulder", "shoulder pain")
    before = ledger.get_active_program().version

    preview, _ = _turn(player, [HumanMessage(content=request_text)])
    assert preview["program_edit_preview"], preview["response_content"]
    assert ledger.get_pending_chat_program_edit()["offer_text"].strip() == preview["response_content"].strip()
    # The question is not lost: it was never marked as asked.
    assert not ledger.get_injury_record(injury["id"])["physician_followup_asked_at"]

    answer, _ = _turn(player, [
        HumanMessage(content=request_text), AIMessage(content=preview["response_content"]),
        HumanMessage(content=yes),
    ])
    assert answer["program_updated"] is True, answer["response_content"]
    assert ledger.get_active_program().version == before + 1


def _photo_model(monkeypatch, reply="Good depth on that squat."):
    model = ScriptedChatModel([reply])
    monkeypatch.setattr(assistant_graph, "llm", model)
    monkeypatch.setattr(assistant_graph, "_classify_intent_with_llm",
        lambda _query, *_context: assistant_graph.IntentClassification(intent="coaching_qa"))
    monkeypatch.setattr(assistant_graph, "_classify_arabic_intent",
        lambda _query, _config, *_context: {"intent": "coaching_qa", "intent_metadata": {}})
    return model


PHOTO = {"images": [{"media_type": "image/png", "data": PNG}]}


@pytest.mark.parametrize(("query", "confirmation"), [
    ("my goal is to lose fat", "I set your goal to"),
    ("هدفي هو تخسيس", "خليت هدفك"),
])
def test_photo_message_confirms_a_saved_goal_and_answers_the_photo(player, monkeypatch, query, confirmation):
    model = _photo_model(monkeypatch)

    state, streamed = _turn(player, [HumanMessage(content=query)], turn_images=PHOTO)

    assert player.ledger.get_player_profile()["current_goal"] != "build_muscle"
    assert state["response_content"].startswith(confirmation)
    assert state["response_content"].endswith("Good depth on that squat.")
    assert streamed.strip() == state["response_content"].strip()
    system = str(model.calls[-1]["messages"][0].content)
    assert "has already handled the change" in system and confirmation in system


def test_photo_message_confirms_a_saved_preference(player, monkeypatch):
    _photo_model(monkeypatch)
    state, _ = _turn(player, [HumanMessage(content="remember that I train in the morning")], turn_images=PHOTO)
    assert player.ledger.list_assistant_preferences()
    assert state["response_content"].startswith("I’ll remember:")
    assert state["response_content"].endswith("Good depth on that squat.")


def test_photo_message_keeps_the_buttons_of_the_question_it_stored(player, monkeypatch):
    _photo_model(monkeypatch)
    state, _ = _turn(player, [HumanMessage(content="عايز أكبر كتفي")], turn_images=PHOTO)
    assert player.ledger.get_pending_goal_weak_point_suggestion()
    assert state["reply_actions"]


def test_photo_message_without_a_change_is_only_the_model_answer(player, monkeypatch):
    model = _photo_model(monkeypatch)
    state, _ = _turn(player, [HumanMessage(content="How is my squat depth?")], turn_images=PHOTO)
    assert state["response_content"] == "Good depth on that squat."
    assert "has already handled the change" not in str(model.calls[-1]["messages"][0].content)
