"""Staging fixes for batch 1220 (#991): bounded clearance choice buttons,
non-sticky disambiguation with 30-minute expiry, and fixed doctor-permission
question replies without calling the model.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from agent.assistant_graph import stream_assistant_turn
from agent.ProgramState import (
    GeneratedProgramSchema,
    ProgramDaySchema,
    ProgramExerciseSchema,
)
from agent.prompts import ARABIC_CLINICAL_SAFEGUARD_RESPONSE
from tests.fakes.chat_model import ScriptedChatModel

BACK_SQUAT_ID = "43"
HACK_SQUAT_ID = "743"
LEG_EXTENSION_ID = "585"
LEG_PRESS_ID = "739"
BENCH_SMITH_ID = "748"
INCLINE_BENCH_SMITH_ID = "757"

BODY_AREA_WORDS = (
    "knee", "shoulder", "back", "elbow", "wrist", "hip", "ankle", "neck",
    "ركبة", "ركبتي", "الركبة", "كتف", "الكتف", "كتفي", "ظهر", "ضهر", "كوع", "رسغ", "كاحل",
)


def _slot_by_id(store, exercise_id: str) -> ProgramExerciseSchema:
    entry = store.get_exercise_library_entry(exercise_id)
    assert entry is not None, f"exercise {exercise_id} missing from catalog"
    return ProgramExerciseSchema(
        exercise_id=str(entry["id"]),
        exercise_name=str(entry["name"]),
        target_reps_min=8,
        target_reps_max=12,
    )


def _seed_program_with_two_squats(store):
    ledger = store.ledger
    ledger.upsert_player_profile(
        {"weekly_frequency": 2, "equipment_access": "Commercial gym"}
    )
    program = GeneratedProgramSchema(
        program_name="Batch 1220 Test Program",
        split_type="Upper/Lower",
        weekly_frequency=2,
        days=[
            ProgramDaySchema(
                day_name="Lower A",
                day_order=1,
                exercises=[
                    _slot_by_id(store, BACK_SQUAT_ID),
                    _slot_by_id(store, HACK_SQUAT_ID),
                    _slot_by_id(store, LEG_EXTENSION_ID),
                ],
            ),
            ProgramDaySchema(
                day_name="Upper A",
                day_order=2,
                exercises=[
                    _slot_by_id(store, BENCH_SMITH_ID),
                    _slot_by_id(store, INCLINE_BENCH_SMITH_ID),
                    _slot_by_id(store, LEG_PRESS_ID),
                ],
            ),
        ],
    )
    ledger.save_training_program(program.model_dump())
    return ledger.get_active_program()


def _seed_program_with_one_squat(store):
    ledger = store.ledger
    ledger.upsert_player_profile(
        {"weekly_frequency": 2, "equipment_access": "Commercial gym"}
    )
    program = GeneratedProgramSchema(
        program_name="Single Squat Program",
        split_type="Upper/Lower",
        weekly_frequency=2,
        days=[
            ProgramDaySchema(
                day_name="Lower A",
                day_order=1,
                exercises=[
                    _slot_by_id(store, BACK_SQUAT_ID),
                    _slot_by_id(store, LEG_EXTENSION_ID),
                    _slot_by_id(store, LEG_PRESS_ID),
                ],
            ),
            ProgramDaySchema(
                day_name="Upper A",
                day_order=2,
                exercises=[
                    _slot_by_id(store, BENCH_SMITH_ID),
                    _slot_by_id(store, INCLINE_BENCH_SMITH_ID),
                    _slot_by_id(store, LEG_EXTENSION_ID),
                ],
            ),
        ],
    )
    ledger.save_training_program(program.model_dump())
    return ledger.get_active_program()


def _turn_state(messages) -> dict:
    if isinstance(messages, str):
        messages = [HumanMessage(content=messages)]
    return {
        "messages": list(messages),
        "trainee_id": "fix-1221",
        "player_account_id": None,
        "coach_tone": "Direct",
        "custom_instructions": "",
        "telemetry_context": "",
        "intent": None,
        "intent_metadata": {},
        "program_updated": False,
        "response_content": None,
    }


def _setup_two_squats_and_injury(fresh_store):
    _seed_program_with_two_squats(fresh_store)
    injury, _created = fresh_store.ledger.create_injury_record(
        "knee", "Pain during squats"
    )
    # Confirm the library has many squats (> 5) so capping is exercised.
    assert len(fresh_store.find_exercises_by_name("squat", limit=None)) > 5
    return injury


def test_arabic_no_squats_shows_at_most_five_buttons_program_first_and_no_numbered_list(
    fresh_store, monkeypatch
):
    injury = _setup_two_squats_and_injury(fresh_store)
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))

    state = _turn_state("الدكتور قالي بلاش سكوات")
    reply = "".join(
        stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store)
    )

    assert state["intent"] == "exercise_clearance_update"
    actions = state.get("reply_actions") or []
    assert 1 <= len(actions) <= 5
    assert actions[0]["label_en"] == "All of them in my program"
    assert actions[0]["label_ar"] == "كل اللي في برنامجي"
    assert actions[-1]["label_en"] == "Another exercise"
    assert actions[-1]["label_ar"] == "تمرين تاني"

    exercise_labels = [action["label_en"] for action in actions[1:-1]]
    assert exercise_labels[:2] == [
        "Back Squat (Barbell)",
        "Hack Squat (Plate-Loaded)",
    ]
    assert not re.search(r"(?m)^\s*1\.\s", reply)
    assert "\n2." not in reply
    assert fresh_store.ledger.get_pending_exercise_clearance(injury["id"]) is not None


def test_tapping_all_button_saves_both_program_squats(fresh_store, monkeypatch):
    injury = _setup_two_squats_and_injury(fresh_store)
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))

    first = _turn_state("الدكتور قالي بلاش سكوات")
    first_reply = "".join(
        stream_assistant_turn(first, ledger=fresh_store.ledger, store=fresh_store)
    )
    all_button = first["reply_actions"][0]

    second = _turn_state([
        HumanMessage(content="الدكتور قالي بلاش سكوات"),
        AIMessage(
            content=first_reply,
            additional_kwargs={"reply_actions": first["reply_actions"]},
        ),
        HumanMessage(content=all_button["answer"]),
    ])
    "".join(stream_assistant_turn(second, ledger=fresh_store.ledger, store=fresh_store))

    assert second["intent"] == "exercise_clearance_disambiguation"
    assert fresh_store.ledger.get_pending_exercise_clearance(injury["id"]) is None
    saved = fresh_store.ledger.list_exercise_clearances(injury["id"])
    assert len(saved) == 2
    assert {(row["exercise_id"], row["verdict"]) for row in saved} == {
        (BACK_SQUAT_ID, "not_cleared"),
        (HACK_SQUAT_ID, "not_cleared"),
    }


def test_typing_ay_squat_saves_both_program_squats(fresh_store, monkeypatch):
    injury = _setup_two_squats_and_injury(fresh_store)
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))

    first = _turn_state("الدكتور قالي بلاش سكوات")
    first_reply = "".join(
        stream_assistant_turn(first, ledger=fresh_store.ledger, store=fresh_store)
    )

    second = _turn_state([
        HumanMessage(content="الدكتور قالي بلاش سكوات"),
        AIMessage(
            content=first_reply,
            additional_kwargs={"reply_actions": first["reply_actions"]},
        ),
        HumanMessage(content="اي سكوات"),
    ])
    "".join(stream_assistant_turn(second, ledger=fresh_store.ledger, store=fresh_store))

    assert second["intent"] == "exercise_clearance_disambiguation"
    assert fresh_store.ledger.get_pending_exercise_clearance(injury["id"]) is None
    saved = fresh_store.ledger.list_exercise_clearances(injury["id"])
    assert len(saved) == 2
    assert {(row["exercise_id"], row["verdict"]) for row in saved} == {
        (BACK_SQUAT_ID, "not_cleared"),
        (HACK_SQUAT_ID, "not_cleared"),
    }


def test_tapping_one_squat_saves_only_that_exercise(fresh_store, monkeypatch):
    injury = _setup_two_squats_and_injury(fresh_store)
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))

    first = _turn_state("الدكتور قالي بلاش سكوات")
    first_reply = "".join(
        stream_assistant_turn(first, ledger=fresh_store.ledger, store=fresh_store)
    )
    back_squat_button = next(
        action
        for action in first["reply_actions"]
        if action["label_en"] == "Back Squat (Barbell)"
    )

    second = _turn_state([
        HumanMessage(content="الدكتور قالي بلاش سكوات"),
        AIMessage(
            content=first_reply,
            additional_kwargs={"reply_actions": first["reply_actions"]},
        ),
        HumanMessage(content=back_squat_button["answer"]),
    ])
    "".join(stream_assistant_turn(second, ledger=fresh_store.ledger, store=fresh_store))

    assert second["intent"] == "exercise_clearance_disambiguation"
    saved = fresh_store.ledger.list_exercise_clearances(injury["id"])
    assert [(row["exercise_id"], row["verdict"]) for row in saved] == [
        (BACK_SQUAT_ID, "not_cleared")
    ]


def test_another_exercise_then_typing_hack_squat_saves_hack_squat(
    fresh_store, monkeypatch
):
    injury = _setup_two_squats_and_injury(fresh_store)
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))

    first = _turn_state("الدكتور قالي بلاش سكوات")
    first_reply = "".join(
        stream_assistant_turn(first, ledger=fresh_store.ledger, store=fresh_store)
    )
    other_button = first["reply_actions"][-1]
    assert other_button["label_en"] == "Another exercise"

    second = _turn_state([
        HumanMessage(content="الدكتور قالي بلاش سكوات"),
        AIMessage(
            content=first_reply,
            additional_kwargs={"reply_actions": first["reply_actions"]},
        ),
        HumanMessage(content=other_button["answer"]),
    ])
    second_reply = "".join(
        stream_assistant_turn(second, ledger=fresh_store.ledger, store=fresh_store)
    )
    assert second["intent"] == "exercise_clearance_disambiguation"
    assert not second.get("reply_actions")

    third = _turn_state([
        HumanMessage(content="الدكتور قالي بلاش سكوات"),
        AIMessage(content=first_reply),
        HumanMessage(content=other_button["answer"]),
        AIMessage(content=second_reply),
        HumanMessage(content="هاك سكوات"),
    ])
    "".join(stream_assistant_turn(third, ledger=fresh_store.ledger, store=fresh_store))

    assert third["intent"] == "exercise_clearance_disambiguation"
    assert fresh_store.ledger.get_pending_exercise_clearance(injury["id"]) is None
    saved = fresh_store.ledger.list_exercise_clearances(injury["id"])
    assert [(row["exercise_id"], row["verdict"]) for row in saved] == [
        (HACK_SQUAT_ID, "not_cleared")
    ]


def test_unrelated_message_clears_pending_question_and_is_handled_normally(
    fresh_store, monkeypatch
):
    injury = _setup_two_squats_and_injury(fresh_store)
    monkeypatch.setattr(
        "agent.assistant_graph.llm",
        ScriptedChatModel(
            [{"intent": "coaching_qa"}],
            default_turn="خفّف الحمل شوية وخد راحة كافية، وراجع دكتورك لو الألم مستمر.",
        ),
    )

    first = _turn_state("الدكتور قالي بلاش سكوات")
    first_reply = "".join(
        stream_assistant_turn(first, ledger=fresh_store.ledger, store=fresh_store)
    )
    assert fresh_store.ledger.get_pending_exercise_clearance(injury["id"]) is not None

    unrelated = "ركبتي واجعلني شوية من سكوات انبارح ازاي اخفف التمرين"
    second = _turn_state([
        HumanMessage(content="الدكتور قالي بلاش سكوات"),
        AIMessage(
            content=first_reply,
            additional_kwargs={"reply_actions": first["reply_actions"]},
        ),
        HumanMessage(content=unrelated),
    ])
    "".join(stream_assistant_turn(second, ledger=fresh_store.ledger, store=fresh_store))

    assert second["intent"] != "exercise_clearance_disambiguation"
    assert fresh_store.ledger.get_pending_exercise_clearance(injury["id"]) is None
    assert fresh_store.ledger.list_exercise_clearances(injury["id"]) == []


def test_answer_after_31_minutes_is_not_taken(fresh_store, monkeypatch):
    injury = _setup_two_squats_and_injury(fresh_store)
    monkeypatch.setattr(
        "agent.assistant_graph.llm",
        ScriptedChatModel(
            [{"intent": "coaching_qa"}],
            default_turn="Got it.",
        ),
    )

    first = _turn_state("الدكتور قالي بلاش سكوات")
    first_reply = "".join(
        stream_assistant_turn(first, ledger=fresh_store.ledger, store=fresh_store)
    )
    all_button = first["reply_actions"][0]

    expired_at = (datetime.now(UTC) - timedelta(minutes=31)).isoformat()
    fresh_store.ledger.conn.execute(
        "UPDATE pending_exercise_clearances SET updated_at = ? WHERE injury_id = ?",
        (expired_at, injury["id"]),
    )
    fresh_store.ledger._commit_ledger()

    second = _turn_state([
        HumanMessage(content="الدكتور قالي بلاش سكوات"),
        AIMessage(
            content=first_reply,
            additional_kwargs={"reply_actions": first["reply_actions"]},
        ),
        HumanMessage(content=all_button["answer"]),
    ])
    "".join(stream_assistant_turn(second, ledger=fresh_store.ledger, store=fresh_store))

    assert second["intent"] != "exercise_clearance_disambiguation"
    assert fresh_store.ledger.get_pending_exercise_clearance(injury["id"]) is None
    assert fresh_store.ledger.list_exercise_clearances(injury["id"]) == []


def test_single_program_match_saves_without_asking(fresh_store, monkeypatch):
    _seed_program_with_one_squat(fresh_store)
    injury, _created = fresh_store.ledger.create_injury_record(
        "knee", "Pain during squats"
    )
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))

    state = _turn_state("الدكتور قالي بلاش سكوات")
    "".join(stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store))

    assert state["intent"] == "exercise_clearance_update"
    assert not state.get("reply_actions")
    assert fresh_store.ledger.get_pending_exercise_clearance(injury["id"]) is None
    saved = fresh_store.ledger.list_exercise_clearances(injury["id"])
    assert [(row["exercise_id"], row["verdict"]) for row in saved] == [
        (BACK_SQUAT_ID, "not_cleared")
    ]


def test_english_no_squats_flow_with_buttons_and_all_selection(
    fresh_store, monkeypatch
):
    injury = _setup_two_squats_and_injury(fresh_store)
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))

    first = _turn_state("my doctor said no squats")
    first_reply = "".join(
        stream_assistant_turn(first, ledger=fresh_store.ledger, store=fresh_store)
    )

    assert first["intent"] == "exercise_clearance_update"
    actions = first.get("reply_actions") or []
    assert 1 <= len(actions) <= 5
    assert actions[0]["label_en"] == "All of them in my program"
    assert actions[-1]["label_en"] == "Another exercise"
    assert [action["label_en"] for action in actions[1:3]] == [
        "Back Squat (Barbell)",
        "Hack Squat (Plate-Loaded)",
    ]
    assert not re.search(r"(?m)^\s*1\.\s", first_reply)

    second = _turn_state([
        HumanMessage(content="my doctor said no squats"),
        AIMessage(
            content=first_reply,
            additional_kwargs={"reply_actions": actions},
        ),
        HumanMessage(content="any squat"),
    ])
    "".join(stream_assistant_turn(second, ledger=fresh_store.ledger, store=fresh_store))

    assert second["intent"] == "exercise_clearance_disambiguation"
    saved = fresh_store.ledger.list_exercise_clearances(injury["id"])
    assert len(saved) == 2
    assert {(row["exercise_id"], row["verdict"]) for row in saved} == {
        (BACK_SQUAT_ID, "not_cleared"),
        (HACK_SQUAT_ID, "not_cleared"),
    }


def test_arabic_doctor_permission_question_returns_fixed_reply_without_model_or_body_part(
    fresh_store, monkeypatch
):
    injury = _setup_two_squats_and_injury(fresh_store)
    model = ScriptedChatModel([])
    monkeypatch.setattr("agent.assistant_graph.llm", model)

    state = _turn_state("هو الدكتور ممكن يسمحلي بليج بريس؟")
    reply = "".join(
        stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store)
    )

    assert state["intent"] == "injury_doctor_permission"
    assert model.calls == []
    assert reply == (
        "القرار ده عند دكتورك لأنه هو اللي كاشف عليك. "
        "اسأله عن \u206645° Leg Press (Plate-Loaded)\u2069، "
        "ولما يرد قولّي قالك إيه وأنا أسجّله وأظبط برنامجك على أساسه."
    )
    assert ARABIC_CLINICAL_SAFEGUARD_RESPONSE not in reply
    assert fresh_store.ledger.list_exercise_clearances(injury["id"]) == []
    assert fresh_store.ledger.get_injury_record(injury["id"])["status"] == "reported"
    assert not any(word in reply.casefold() for word in BODY_AREA_WORDS)


def test_english_doctor_permission_question_returns_fixed_reply_without_model_or_body_part(
    fresh_store, monkeypatch
):
    injury = _setup_two_squats_and_injury(fresh_store)
    model = ScriptedChatModel([])
    monkeypatch.setattr("agent.assistant_graph.llm", model)

    state = _turn_state("will my doctor let me squat?")
    reply = "".join(
        stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store)
    )

    assert state["intent"] == "injury_doctor_permission"
    assert model.calls == []
    assert reply == (
        "Only your doctor can decide that, because they examined you. "
        "Ask them about squat, and when they answer, tell me what they said; "
        "I'll save it and adjust your program."
    )
    assert fresh_store.ledger.list_exercise_clearances(injury["id"]) == []
    assert fresh_store.ledger.get_injury_record(injury["id"])["status"] == "reported"
    assert not any(word in reply.casefold() for word in BODY_AREA_WORDS)


def test_doctor_permission_question_with_pain_still_gets_stop_reply(
    fresh_store, monkeypatch
):
    _setup_two_squats_and_injury(fresh_store)
    model = ScriptedChatModel([])
    monkeypatch.setattr("agent.assistant_graph.llm", model)

    state = _turn_state("هو الدكتور ممكن يسمحلي بليج بريس؟ ركبتي بتوجعني")
    reply = "".join(
        stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store)
    )

    assert state["intent"] == "clinical_intercept"
    assert model.calls == []
    assert reply.startswith(ARABIC_CLINICAL_SAFEGUARD_RESPONSE)


@pytest.mark.parametrize(
    "message",
    [
        "will my doctor let me squat with a herniated disc?",
        "can my doctor allow bench with my torn ACL?",
        "will my physio let me deadlift after a meniscus tear?",
        "can my doctor clear me to squat with a slipped disc?",
    ],
)
def test_english_doctor_permission_question_with_named_condition_gets_stop_reply(
    fresh_store, monkeypatch, message
):
    _setup_two_squats_and_injury(fresh_store)
    model = ScriptedChatModel([])
    monkeypatch.setattr("agent.assistant_graph.llm", model)

    state = _turn_state(message)
    reply = "".join(
        stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store)
    )

    assert state["intent"] == "clinical_intercept"
    assert model.calls == []
    assert "Only your doctor can decide that" not in reply


@pytest.mark.parametrize(
    "message",
    [
        "هو الدكتور ممكن يسمحلي بسكوات وعندي فتق؟",
        "هو الدكتور ممكن يسمحلي بسكوات وعندي غضروف؟",
        "هو الدكتور ممكن يسمحلي بسكوات وعندي رباط صليبي؟",
        "هو الدكتور ممكن يسمحلي بسكوات وعندي تمزق؟",
    ],
)
def test_arabic_doctor_permission_question_with_named_condition_gets_stop_reply(
    fresh_store, monkeypatch, message
):
    _setup_two_squats_and_injury(fresh_store)
    model = ScriptedChatModel([])
    monkeypatch.setattr("agent.assistant_graph.llm", model)

    state = _turn_state(message)
    reply = "".join(
        stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store)
    )

    assert state["intent"] == "clinical_intercept"
    assert model.calls == []
    assert reply.startswith(ARABIC_CLINICAL_SAFEGUARD_RESPONSE)
    assert "القرار ده عند دكتورك" not in reply


@pytest.mark.parametrize(
    "message",
    [
        "will my doctor let me do knee extensions?",
        "can my doctor allow shoulder press?",
    ],
)
def test_english_doctor_permission_question_with_body_part_exercise_name_gets_fixed_reply(
    fresh_store, monkeypatch, message
):
    injury = _setup_two_squats_and_injury(fresh_store)
    model = ScriptedChatModel([])
    monkeypatch.setattr("agent.assistant_graph.llm", model)

    state = _turn_state(message)
    reply = "".join(
        stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store)
    )

    assert state["intent"] == "injury_doctor_permission"
    assert model.calls == []
    assert reply.startswith(
        "Only your doctor can decide that, because they examined you. Ask them about "
    )
    assert fresh_store.ledger.list_exercise_clearances(injury["id"]) == []
    assert fresh_store.ledger.get_injury_record(injury["id"])["status"] == "reported"
