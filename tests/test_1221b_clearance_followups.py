"""Staging fixes for batch 1221b (#991): doctor-clearance chat flow bugs A–E."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from agent.assistant_graph import stream_assistant_turn
from agent.ProgramState import (
    GeneratedProgramSchema,
    ProgramDaySchema,
    ProgramExerciseSchema,
)
from service import injuries as injuries_service
from tests.fakes.chat_model import ScriptedChatModel

BACK_SQUAT_ID = "43"
HACK_SQUAT_ID = "743"
LEG_EXTENSION_ID = "585"
BENCH_SMITH_ID = "748"
INCLINE_BENCH_SMITH_ID = "757"


def _slot_by_id(store, exercise_id: str) -> ProgramExerciseSchema:
    entry = store.get_exercise_library_entry(exercise_id)
    assert entry is not None, f"exercise {exercise_id} missing from catalog"
    return ProgramExerciseSchema(
        exercise_id=str(entry["id"]),
        exercise_name=str(entry["name"]),
        target_reps_min=8,
        target_reps_max=12,
    )


def _slot_by_name(store, name: str, *, reps_min: int = 10, reps_max: int = 15) -> ProgramExerciseSchema:
    matches = store.find_exercises_by_name(name, limit=5)
    assert matches, f"{name} missing from catalog"
    entry = matches[0]
    return ProgramExerciseSchema(
        exercise_id=str(entry["id"]),
        exercise_name=str(entry["name"]),
        target_reps_min=reps_min,
        target_reps_max=reps_max,
    )


def _lateral_raise_slot(store) -> ProgramExerciseSchema:
    return _slot_by_name(store, "Lateral Raise (Cable)")


def _seed_staging_like_program(store, *, include_back_squat: bool = False):
    ledger = store.ledger
    ledger.upsert_player_profile(
        {"weekly_frequency": 2, "equipment_access": "Commercial gym"}
    )
    lower_exercises = [
        _slot_by_id(store, HACK_SQUAT_ID),
        _slot_by_id(store, LEG_EXTENSION_ID),
        _slot_by_name(store, "Kneeling Crunch"),
    ]
    if include_back_squat:
        lower_exercises.insert(0, _slot_by_id(store, BACK_SQUAT_ID))
    program = GeneratedProgramSchema(
        program_name="Staging Program",
        split_type="Upper/Lower",
        weekly_frequency=2,
        days=[
            ProgramDaySchema(
                day_name="Lower 1",
                day_order=1,
                exercises=lower_exercises,
            ),
            ProgramDaySchema(
                day_name="Upper 1",
                day_order=2,
                exercises=[
                    _slot_by_id(store, BENCH_SMITH_ID),
                    _slot_by_id(store, INCLINE_BENCH_SMITH_ID),
                    _lateral_raise_slot(store),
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
        "trainee_id": "fix-1221b",
        "player_account_id": None,
        "coach_tone": "Direct",
        "custom_instructions": "",
        "telemetry_context": "",
        "intent": None,
        "intent_metadata": {},
        "program_updated": False,
        "response_content": None,
    }


def _create_knee_and_older_shoulder_injuries(fresh_store, *, stale_followup: bool = True):
    ledger = fresh_store.ledger
    yesterday = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    shoulder, _ = ledger.create_injury_record(
        "shoulder", "Shoulder pain", status="physician_seen", reported_at=yesterday
    )
    lat_slot = _lateral_raise_slot(fresh_store)
    ledger.set_pending_exercise_followup(
        shoulder["id"], lat_slot.exercise_id, lat_slot.exercise_name
    )
    if stale_followup:
        ledger.conn.execute(
            "UPDATE injury_records SET physician_followup_asked_at = ? WHERE id = ?",
            (yesterday, shoulder["id"]),
        )
        ledger._commit_ledger()
    knee, _ = ledger.create_injury_record("knee", "Knee pain during squats")
    return knee, shoulder


# --- Bug A (P1) -------------------------------------------------------------


def test_bug_a_demonstrative_with_typo_and_leading_yes_resolves_prev_exercise_and_knee_injury(
    fresh_store, monkeypatch
):
    _seed_staging_like_program(fresh_store, include_back_squat=False)
    knee, shoulder = _create_knee_and_older_shoulder_injuries(
        fresh_store, stale_followup=False
    )
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))

    prev_bot = (
        "عندك في يوم Lower 1 تمرين \u2066Hack Squat (Plate-Loaded)\u2069. "
        "هل الدكتور قالك حاجة عنه؟"
    )
    msg = "ايوة الدكتور فالي بلاش ده"
    state = _turn_state([AIMessage(content=prev_bot), HumanMessage(content=msg)])
    reply = "".join(
        stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store)
    )

    assert state["intent"] == "exercise_clearance_update"
    knee_rows = fresh_store.ledger.list_exercise_clearances(knee["id"])
    shoulder_rows = fresh_store.ledger.list_exercise_clearances(shoulder["id"])
    assert len(knee_rows) == 1
    assert knee_rows[0]["exercise_id"] == HACK_SQUAT_ID
    assert knee_rows[0]["exercise_name"] == "Hack Squat (Plate-Loaded)"
    assert knee_rows[0]["verdict"] == "not_cleared"
    assert shoulder_rows == []
    assert "Hack Squat (Plate-Loaded)" in reply
    assert "ايوة الدكتور فالي ده" not in reply
    assert "Lateral Raise (Cable)" not in reply


def test_bug_a_demonstrative_when_bot_named_several_exercises_asks_with_buttons(
    fresh_store, monkeypatch
):
    _seed_staging_like_program(fresh_store, include_back_squat=True)
    knee, _shoulder = _create_knee_and_older_shoulder_injuries(fresh_store)
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))

    prev_bot = "You have Back Squat (Barbell) and Hack Squat (Plate-Loaded) on Lower 1."
    state = _turn_state([
        AIMessage(content=prev_bot),
        HumanMessage(content="ايوة الدكتور فالي بلاش ده"),
    ])
    "".join(stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store))

    assert state["intent"] == "exercise_clearance_update"
    assert fresh_store.ledger.list_exercise_clearances(knee["id"]) == []
    actions = state.get("reply_actions") or []
    assert 1 <= len(actions) <= 5
    assert actions[0]["label_en"] == "All of them in my program"
    assert [a["label_en"] for a in actions[1:-1]] == [
        "Back Squat (Barbell)",
        "Hack Squat (Plate-Loaded)",
    ]
    assert actions[-1]["label_en"] == "Another exercise"


def test_bug_a_unresolvable_exercise_asks_with_buttons_and_never_saves_null_id(
    fresh_store, monkeypatch
):
    _seed_staging_like_program(fresh_store, include_back_squat=False)
    knee, _shoulder = _create_knee_and_older_shoulder_injuries(fresh_store)
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))

    state = _turn_state("الدكتور فالي بلاش تمرين غريب خالص")
    "".join(stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store))

    assert state["intent"] == "exercise_clearance_update"
    assert fresh_store.ledger.list_exercise_clearances(knee["id"]) == []
    assert fresh_store.ledger.get_pending_exercise_clearance(knee["id"]) is not None
    actions = state.get("reply_actions") or []
    assert 1 <= len(actions) <= 5
    assert actions[0]["label_en"] != "All of them in my program"
    assert actions[0]["label_en"] == "Hack Squat (Plate-Loaded)"
    assert actions[-1]["label_en"] == "Another exercise"


def test_bug_a_attaches_leg_clearance_to_knee_even_when_shoulder_injury_is_newer(
    fresh_store, monkeypatch
):
    _seed_staging_like_program(fresh_store, include_back_squat=False)
    yesterday = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    knee, _ = fresh_store.ledger.create_injury_record(
        "knee", "Knee pain", reported_at=yesterday
    )
    shoulder, _ = fresh_store.ledger.create_injury_record("shoulder", "Newer shoulder pain")
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))

    state = _turn_state("الدكتور قالي بلاش ليج اكستنشن")
    "".join(stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store))

    assert state["intent"] == "exercise_clearance_update"
    knee_rows = fresh_store.ledger.list_exercise_clearances(knee["id"])
    assert len(knee_rows) == 1
    assert knee_rows[0]["exercise_id"] == LEG_EXTENSION_ID
    assert fresh_store.ledger.list_exercise_clearances(shoulder["id"]) == []


@pytest.mark.parametrize(
    ("message", "expected_exercise"),
    [
        ("ايوة الدكتور فالي بلاش ده", "ده"),
        ("أيوه الدكتوره قالتلي بلاش سكوات", "سكوات"),
        ("اه الدكتورة قالى بلاش ليج اكستنشن", "ليج اكستنشن"),
        ("لا دكتوري قلي بلاش سكوات", "سكوات"),
        ("yes, my doctor said no squats", "squats"),
        ("yeah doctor told me avoid this one", "this one"),
        ("no, my doctor said no squats", "squats"),
    ],
)
def test_bug_a_typos_and_leading_yes_no_never_leak_into_exercise_name(
    message, expected_exercise
):
    parsed = injuries_service.parse_clearance_statement(message)
    assert parsed is not None
    assert parsed["exercise_name"] == expected_exercise
    assert parsed["verdict"] == "not_cleared"


# --- Bug B (P1) -------------------------------------------------------------


def test_bug_b_typo_fali_no_squats_with_two_program_squats_shows_program_first_and_all_button(
    fresh_store, monkeypatch
):
    _seed_staging_like_program(fresh_store, include_back_squat=True)
    knee, _ = fresh_store.ledger.create_injury_record("knee", "Knee pain")
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))

    state = _turn_state("الدكتور فالي بلاش سكوات")
    "".join(stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store))

    assert state["intent"] == "exercise_clearance_update"
    assert fresh_store.ledger.list_exercise_clearances(knee["id"]) == []
    actions = state.get("reply_actions") or []
    assert 1 <= len(actions) <= 5
    assert actions[0]["label_en"] == "All of them in my program"
    assert actions[0]["label_ar"] == "كل اللي في برنامجي"
    assert [a["label_en"] for a in actions[1:3]] == [
        "Back Squat (Barbell)",
        "Hack Squat (Plate-Loaded)",
    ]
    assert actions[-1]["label_en"] == "Another exercise"


def test_bug_b_typo_fali_no_squats_with_only_hack_squat_in_program_saves_hack_squat(
    fresh_store, monkeypatch
):
    _seed_staging_like_program(fresh_store, include_back_squat=False)
    knee, _ = fresh_store.ledger.create_injury_record("knee", "Knee pain")
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))

    state = _turn_state("الدكتور فالي بلاش سكوات")
    "".join(stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store))

    assert state["intent"] == "exercise_clearance_update"
    rows = fresh_store.ledger.list_exercise_clearances(knee["id"])
    assert len(rows) == 1
    assert rows[0]["exercise_id"] == HACK_SQUAT_ID
    assert rows[0]["exercise_name"] == "Hack Squat (Plate-Loaded)"
    assert rows[0]["verdict"] == "not_cleared"


# --- Bug C (P1) -------------------------------------------------------------


@pytest.mark.parametrize(
    "reply_text",
    ["اي سكوات", "أي سكوات", "كل سكوات", "any squat", "all squats", "every squat"],
)
def test_bug_c_all_words_while_awaiting_other_save_all_matching_program_exercises(
    fresh_store, monkeypatch, reply_text
):
    _seed_staging_like_program(fresh_store, include_back_squat=True)
    knee, _ = fresh_store.ledger.create_injury_record("knee", "Knee pain")
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))

    first = _turn_state("الدكتور فالي بلاش سكوات")
    first_reply = "".join(
        stream_assistant_turn(first, ledger=fresh_store.ledger, store=fresh_store)
    )
    other_button = first["reply_actions"][-1]
    assert other_button["label_en"] == "Another exercise"

    second = _turn_state([
        HumanMessage(content="الدكتور فالي بلاش سكوات"),
        AIMessage(
            content=first_reply,
            additional_kwargs={"reply_actions": first["reply_actions"]},
        ),
        HumanMessage(content=other_button["answer"]),
    ])
    second_reply = "".join(
        stream_assistant_turn(second, ledger=fresh_store.ledger, store=fresh_store)
    )
    assert second_reply == "اكتب اسم التمرين بالظبط."

    third = _turn_state([
        HumanMessage(content="الدكتور فالي بلاش سكوات"),
        AIMessage(content=first_reply),
        HumanMessage(content=other_button["answer"]),
        AIMessage(content=second_reply),
        HumanMessage(content=reply_text),
    ])
    "".join(stream_assistant_turn(third, ledger=fresh_store.ledger, store=fresh_store))

    assert third["intent"] == "exercise_clearance_disambiguation"
    assert fresh_store.ledger.get_pending_exercise_clearance(knee["id"]) is None
    saved = fresh_store.ledger.list_exercise_clearances(knee["id"])
    assert len(saved) == 2
    assert {(row["exercise_id"], row["verdict"]) for row in saved} == {
        (BACK_SQUAT_ID, "not_cleared"),
        (HACK_SQUAT_ID, "not_cleared"),
    }


def test_bug_c_ay_squat_while_awaiting_other_saves_single_program_hack_squat(
    fresh_store, monkeypatch
):
    _seed_staging_like_program(fresh_store, include_back_squat=False)
    knee, _ = fresh_store.ledger.create_injury_record("knee", "Knee pain")
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))

    fresh_store.ledger.set_pending_exercise_clearance(
        knee["id"],
        original_wording="الدكتور فالي بلاش سكوات",
        verdict="not_cleared",
        note=None,
        candidates=[],
        program_candidates=[],
        awaiting_other=True,
        language="ar",
        query_term="سكوات",
    )
    state = _turn_state([
        AIMessage(content="اكتب اسم التمرين بالظبط."),
        HumanMessage(content="اي سكوات"),
    ])
    "".join(stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store))

    assert state["intent"] == "exercise_clearance_disambiguation"
    saved = fresh_store.ledger.list_exercise_clearances(knee["id"])
    assert len(saved) == 1
    assert saved[0]["exercise_id"] == HACK_SQUAT_ID
    assert saved[0]["exercise_name"] == "Hack Squat (Plate-Loaded)"
    assert saved[0]["verdict"] == "not_cleared"


# --- Bug D (P2) -------------------------------------------------------------


def test_bug_d_non_answer_ends_pending_exercise_followup_and_handles_normally(
    fresh_store, monkeypatch
):
    _seed_staging_like_program(fresh_store, include_back_squat=False)
    _knee, shoulder = _create_knee_and_older_shoulder_injuries(
        fresh_store, stale_followup=False
    )
    monkeypatch.setattr(
        "agent.assistant_graph.llm",
        ScriptedChatModel(
            [{"intent": "coaching_qa"}],
            default_turn="مفيش علاقة بين تمرين الكتف وإصابة الركبة.",
        ),
    )

    state = _turn_state([
        AIMessage(content="والدكتور قال إيه عن تمرين Lateral Raise (Cable)؟"),
        HumanMessage(content="ايه العلاقة بينهم؟"),
    ])
    reply = "".join(
        stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store)
    )

    assert state["intent"] != "injury_physician_followup"
    assert "Lateral Raise (Cable)" not in reply
    updated_shoulder = fresh_store.ledger.get_injury_record(shoulder["id"])
    assert updated_shoulder["pending_exercise_id"] is None
    assert updated_shoulder["pending_exercise_name"] is None


def test_bug_d_stale_pending_exercise_followup_older_than_ttl_is_dropped(
    fresh_store, monkeypatch
):
    _seed_staging_like_program(fresh_store, include_back_squat=False)
    _knee, shoulder = _create_knee_and_older_shoulder_injuries(
        fresh_store, stale_followup=True
    )
    monkeypatch.setattr(
        "agent.assistant_graph.llm",
        ScriptedChatModel(
            [{"intent": "coaching_qa"}],
            default_turn="تمام.",
        ),
    )

    state = _turn_state([
        AIMessage(content="والدكتور قال إيه عن تمرين Lateral Raise (Cable)؟"),
        HumanMessage(content="ممنوع"),
    ])
    "".join(stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store))

    assert state["intent"] != "exercise_clearance_update"
    assert state["intent"] != "injury_physician_followup"
    assert fresh_store.ledger.list_exercise_clearances(shoulder["id"]) == []
    updated_shoulder = fresh_store.ledger.get_injury_record(shoulder["id"])
    assert updated_shoulder["pending_exercise_id"] is None


# --- Bug E (P2) -------------------------------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "هو قالي بلاش ليج اكستنشن",
        "قالي بلاش ليج اكستنشن",
        "قاللي بلاش ليج اكستنشن",
        "he said no leg extension",
        "he told me no leg extension",
    ],
)
def test_bug_e_pronoun_said_after_doctor_turn_saves_leg_extension(
    fresh_store, monkeypatch, message
):
    _seed_staging_like_program(fresh_store, include_back_squat=False)
    knee, _ = fresh_store.ledger.create_injury_record("knee", "Knee pain")
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))

    prev_bot = "سجلت توصية الطبيب: \u2066Hack Squat (Plate-Loaded)\u2069 — غير مسموح."
    state = _turn_state([AIMessage(content=prev_bot), HumanMessage(content=message)])
    reply = "".join(
        stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store)
    )

    assert state["intent"] == "exercise_clearance_update"
    rows = fresh_store.ledger.list_exercise_clearances(knee["id"])
    assert len(rows) == 1
    assert rows[0]["exercise_id"] == LEG_EXTENSION_ID
    assert rows[0]["exercise_name"] == "Leg Extension (Machine)"
    assert rows[0]["verdict"] == "not_cleared"
    assert "Leg Extension (Machine)" in reply


def test_bug_e_pronoun_said_without_doctor_context_is_not_treated_as_clearance(
    fresh_store, monkeypatch
):
    _seed_staging_like_program(fresh_store, include_back_squat=False)
    knee, _ = fresh_store.ledger.create_injury_record("knee", "Knee pain")
    monkeypatch.setattr(
        "agent.assistant_graph.llm",
        ScriptedChatModel(
            [{"intent": "coaching_qa"}],
            default_turn="لو ده رأي دكتورك قولّي وأنا أسجّله.",
        ),
    )

    state = _turn_state([
        AIMessage(content="أهلاً بك! تحب نبدأ بإيه النهارده؟"),
        HumanMessage(content="هو قالي بلاش ليج اكستنشن"),
    ])
    "".join(stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store))

    assert state["intent"] != "exercise_clearance_update"
    assert fresh_store.ledger.list_exercise_clearances(knee["id"]) == []


# --- Batch 1221c regressions (BUG 1, BUG 2, BUG 3) --------------------------


def _create_staging_three_injuries(fresh_store):
    """Exact staging ledger: shoulder newest (physician_seen), lower_back, knee oldest."""
    ledger = fresh_store.ledger
    knee, _ = ledger.create_injury_record(
        "knee", "Knee pain", status="reported", reported_at="2026-11-22T10:00:00+00:00"
    )
    lower_back, _ = ledger.create_injury_record(
        "lower_back",
        "Lower back tightness",
        status="reported",
        reported_at="2026-12-17T10:00:00+00:00",
    )
    shoulder, _ = ledger.create_injury_record(
        "shoulder",
        "Shoulder pain",
        status="physician_seen",
        reported_at="2026-12-20T10:00:00+00:00",
    )
    return knee, lower_back, shoulder


def test_1221c_bug_1_squat_saves_to_knee_not_newer_shoulder_and_never_asks_lateral_raise(
    fresh_store, monkeypatch
):
    _seed_staging_like_program(fresh_store, include_back_squat=False)
    knee, lower_back, shoulder = _create_staging_three_injuries(fresh_store)
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))

    state = _turn_state("الدكتور قالي بلاش سكوات")
    reply = "".join(
        stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store)
    )

    assert state["intent"] == "exercise_clearance_update"
    knee_rows = fresh_store.ledger.list_exercise_clearances(knee["id"])
    assert len(knee_rows) == 1
    assert knee_rows[0]["injury_id"] == knee["id"]
    assert knee_rows[0]["exercise_id"] == HACK_SQUAT_ID
    assert knee_rows[0]["exercise_name"] == "Hack Squat (Plate-Loaded)"
    assert knee_rows[0]["verdict"] == "not_cleared"
    assert fresh_store.ledger.list_exercise_clearances(shoulder["id"]) == []
    assert fresh_store.ledger.list_exercise_clearances(lower_back["id"]) == []
    assert "Lateral Raise" not in reply


@pytest.mark.parametrize(
    "message",
    [
        "فالي بلاش ليج اكستنشن بردو",
        "الدكتور قالي بلاش ليج اكستنشن برضه",
        "doctor said no leg extension too",
        "my doctor also said no leg extension as well",
    ],
)
def test_1221c_bug_2_trailing_filler_words_save_leg_extension_directly_without_buttons(
    fresh_store, monkeypatch, message
):
    _seed_staging_like_program(fresh_store, include_back_squat=False)
    knee, _lower_back, shoulder = _create_staging_three_injuries(fresh_store)
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))

    prev_bot = "سجلت توصية الطبيب: \u2066Hack Squat (Plate-Loaded)\u2069 — غير مسموح."
    state = _turn_state([AIMessage(content=prev_bot), HumanMessage(content=message)])
    reply = "".join(
        stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store)
    )

    assert state["intent"] == "exercise_clearance_update"
    assert not state.get("reply_actions")
    knee_rows = fresh_store.ledger.list_exercise_clearances(knee["id"])
    assert len(knee_rows) == 1
    assert knee_rows[0]["injury_id"] == knee["id"]
    assert knee_rows[0]["exercise_id"] == LEG_EXTENSION_ID
    assert knee_rows[0]["exercise_name"] == "Leg Extension (Machine)"
    assert knee_rows[0]["verdict"] == "not_cleared"
    assert fresh_store.ledger.list_exercise_clearances(shoulder["id"]) == []
    assert "Leg Extension (Machine)" in reply


def test_1221c_bug_3_followup_skips_exercise_already_cleared_under_any_injury(
    fresh_store, monkeypatch
):
    _seed_staging_like_program(fresh_store, include_back_squat=False)
    knee, _lower_back, shoulder = _create_staging_three_injuries(fresh_store)
    # Hack Squat already has a not_cleared rule under another injury (shoulder).
    fresh_store.ledger.create_exercise_clearance(
        injury_id=shoulder["id"],
        exercise_id=HACK_SQUAT_ID,
        exercise_name="Hack Squat (Plate-Loaded)",
        original_wording="الدكتور قالي بلاش سكوات",
        verdict="not_cleared",
    )
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))

    state = _turn_state("الدكتور قالي بلاش ليج اكستنشن")
    reply = "".join(
        stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store)
    )

    assert state["intent"] == "exercise_clearance_update"
    knee_rows = fresh_store.ledger.list_exercise_clearances(knee["id"])
    assert len(knee_rows) == 1
    assert knee_rows[0]["exercise_id"] == LEG_EXTENSION_ID
    assert "Hack Squat" not in reply
    assert "Leg Extension (Machine)" in reply


def test_1221c_pending_followup_for_unmapped_body_part_keeps_knee_injury_not_newer_shoulder(
    fresh_store, monkeypatch
):
    _seed_staging_like_program(fresh_store, include_back_squat=False)
    knee, lower_back, shoulder = _create_staging_three_injuries(fresh_store)
    bench = fresh_store.get_exercise_library_entry(BENCH_SMITH_ID)
    assert bench is not None
    # "chest" maps to no injury body area in INJURY_BODY_PARTS.
    fresh_store.ledger.set_pending_exercise_followup(
        knee["id"], BENCH_SMITH_ID, str(bench["name"])
    )
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))

    state = _turn_state([
        AIMessage(content=f"والدكتور قال إيه عن تمرين {bench['name']}؟"),
        HumanMessage(content="ممنوع"),
    ])
    reply = "".join(
        stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store)
    )

    assert state["intent"] == "exercise_clearance_update"
    assert "سجلت توصية الطبيب" in reply
    knee_rows = fresh_store.ledger.list_exercise_clearances(knee["id"])
    assert len(knee_rows) == 1
    assert knee_rows[0]["injury_id"] == knee["id"]
    assert knee_rows[0]["exercise_id"] == BENCH_SMITH_ID
    assert knee_rows[0]["verdict"] == "not_cleared"
    assert fresh_store.ledger.list_exercise_clearances(shoulder["id"]) == []
    assert fresh_store.ledger.list_exercise_clearances(lower_back["id"]) == []


def test_1221d_bug_2_consecutive_clearance_does_not_repeat_unanswered_followup_question(
    fresh_store, monkeypatch
):
    ledger = fresh_store.ledger
    ledger.upsert_player_profile(
        {"weekly_frequency": 2, "equipment_access": "Commercial gym"}
    )
    hip_adduction = _slot_by_name(fresh_store, "Hip Adduction (Machine)")
    program = GeneratedProgramSchema(
        program_name="Lower Followup Test Program",
        split_type="Upper/Lower",
        weekly_frequency=2,
        days=[
            ProgramDaySchema(
                day_name="Lower 1",
                day_order=1,
                exercises=[
                    _slot_by_id(fresh_store, HACK_SQUAT_ID),
                    hip_adduction,
                    _slot_by_id(fresh_store, LEG_EXTENSION_ID),
                ],
            ),
            ProgramDaySchema(
                day_name="Upper 1",
                day_order=2,
                exercises=[
                    _slot_by_id(fresh_store, BENCH_SMITH_ID),
                    _slot_by_id(fresh_store, INCLINE_BENCH_SMITH_ID),
                    _lateral_raise_slot(fresh_store),
                ],
            ),
        ],
    )
    ledger.save_training_program(program.model_dump())
    knee, _ = ledger.create_injury_record("knee", "Knee pain")
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))

    first_msg = "الدكتور فالي بلاش سكوات"
    first = _turn_state(first_msg)
    first_reply = "".join(
        stream_assistant_turn(first, ledger=ledger, store=fresh_store)
    )
    assert first["intent"] == "exercise_clearance_update"
    assert hip_adduction.exercise_name in first_reply

    second_msg = "فالي بردو بلاش ليج اكستنشن"
    second = _turn_state([
        HumanMessage(content=first_msg),
        AIMessage(content=first_reply),
        HumanMessage(content=second_msg),
    ])
    second_reply = "".join(
        stream_assistant_turn(second, ledger=ledger, store=fresh_store)
    )

    assert second["intent"] == "exercise_clearance_update"
    assert "Leg Extension (Machine)" in second_reply
    assert hip_adduction.exercise_name not in second_reply
    saved = ledger.list_exercise_clearances(knee["id"])
    assert {row["exercise_id"] for row in saved} == {HACK_SQUAT_ID, LEG_EXTENSION_ID}



