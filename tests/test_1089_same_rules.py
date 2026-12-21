"""Issue #1089 step 2: the same four matching rules and choice buttons everywhere.

Covers swap sources, set changes, and workout history through
``stream_assistant_turn`` with ``ScriptedChatModel`` (never calling a live
model) in English, Egyptian Arabic, and mixed wording:
- Rule 1: exact name wins over similar variants.
- Rule 2: one fit uses it directly.
- Rule 3: two or three fits ask with choice buttons; tapping and typing resume.
- Rule 4: more than three fits ask for a fuller name and show the closest three
  as buttons; tapping a button or typing a fuller name resumes.
- Short/nickname, partial, misspelled, and Franco wording.
- Unrelated message drops the stored question; changed program version drops it.
- No user-facing reply text or button label ever contains an exercise id.
"""

from __future__ import annotations

import json
import re
from typing import Any

import pytest
from langchain_core.messages import HumanMessage

from agent.ProgramState import (
    PersistedProgramDaySchema,
    PersistedProgramExerciseSchema,
    PersistedProgramSchema,
    program_exercise_working_sets,
)
from agent.assistant_graph import stream_assistant_turn
from tests.fakes.chat_model import ScriptedChatModel

ACCOUNT_ID = "00000000-0000-4000-8000-000000001089"
COACHING_REPLY = "Keep your protein steady around your daily target."

# Distinctive ids so _assert_no_exercise_id catches any leak immediately.
CATALOG_EXERCISES: tuple[tuple[str, str, str, str, str], ...] = (
    ("ex-1089-bench-bb", "Bench Press (Barbell)", "chest", "pectorals", "barbell"),
    ("ex-1089-incline-db", "Incline Bench Press (Dumbbell)", "chest", "pectorals", "dumbbell"),
    ("ex-1089-decline-bb", "Decline Bench Press (Barbell)", "chest", "pectorals", "barbell"),
    ("ex-1089-cg-bench", "Close-Grip Bench Press", "chest", "pectorals", "barbell"),
    ("ex-1089-chest-press", "Chest Press (Machine)", "chest", "pectorals", "machine"),
    ("ex-1089-cable-fly", "Cable Fly", "chest", "pectorals", "cable"),
    ("ex-1089-lat-pulldown", "Lat Pulldown (Cable)", "back", "lats", "cable"),
    ("ex-1089-seated-row", "Seated Row (Cable)", "back", "lats", "cable"),
    ("ex-1089-biceps-curl", "Biceps Curl (Dumbbell)", "upper arms", "biceps", "dumbbell"),
    ("ex-1089-hammer-curl", "Hammer Curl (Dumbbell)", "upper arms", "biceps", "dumbbell"),
    ("ex-1089-preacher-curl", "Preacher Curl (Dumbbell)", "upper arms", "biceps", "dumbbell"),
    ("ex-1089-reverse-curl", "Reverse Curl (Barbell)", "upper arms", "biceps", "barbell"),
    ("ex-1089-back-squat", "Back Squat (Barbell)", "upper legs", "quads", "barbell"),
    ("ex-1089-rdl", "Romanian Deadlift (Barbell)", "upper legs", "hamstrings", "barbell"),
    ("ex-1089-calf-raise", "Standing Calf Raise (Machine)", "lower legs", "calves", "machine"),
)
EXERCISE_IDS = {name: ex_id for ex_id, name, *_ in CATALOG_EXERCISES}
ALL_SEEDED_IDS = frozenset(EXERCISE_IDS.values())
_BRACKET_ID_RE = re.compile(r"\[ex-1089-[^\]]+\]")


@pytest.fixture
def store_1089(fresh_store):
    seeded_names = [name.casefold() for _, name, *_ in CATALOG_EXERCISES]
    placeholders = ",".join("?" for _ in seeded_names)
    with fresh_store.catalog_locked() as conn:
        colliding_ids = [
            str(row[0])
            for row in conn.execute(
                f"SELECT id FROM exercises WHERE LOWER(name) IN ({placeholders}) "
                f"UNION SELECT exercise_id FROM exercise_display_names "
                f"WHERE LOWER(display_name) IN ({placeholders})",
                (*seeded_names, *seeded_names),
            ).fetchall()
        ]
        if colliding_ids:
            id_placeholders = ",".join("?" for _ in colliding_ids)
            for table, col in (
                ("exercise_aliases", "exercise_id"),
                ("exercise_display_names", "exercise_id"),
                ("exercise_curated_fields", "exercise_id"),
                ("exercises", "id"),
            ):
                conn.execute(
                    f"DELETE FROM {table} WHERE {col} IN ({id_placeholders})",
                    colliding_ids,
                )
        for ex_id, name, body_part, muscle, equipment in CATALOG_EXERCISES:
            conn.execute(
                "INSERT INTO exercises (id, name, body_part, target_muscle, equipment) "
                "VALUES (?, ?, ?, ?, ?)",
                (ex_id, name, body_part, muscle, equipment),
            )
            conn.execute(
                "INSERT INTO exercise_display_names (exercise_id, display_name, is_reviewed) "
                "VALUES (?, ?, 1)",
                (ex_id, name),
            )
        conn.commit()
    fresh_store.ledger.upsert_player_profile(
        {"weekly_frequency": 3, "equipment_access": "Commercial gym"}
    )
    return fresh_store


def _seed_program(store, day_map: dict[str, list[tuple[str, int]]]):
    days = []
    for day_order, (day_name, entries) in enumerate(day_map.items(), start=1):
        assert len(entries) >= 3, f"Program day {day_name!r} must have at least 3 exercises"
        days.append(
            PersistedProgramDaySchema(
                day_name=day_name,
                day_order=day_order,
                exercises=[
                    PersistedProgramExerciseSchema(
                        exercise_id=EXERCISE_IDS[name],
                        exercise_name=name,
                        target_sets=sets,
                        target_reps_min=8,
                        target_reps_max=12,
                    )
                    for name, sets in entries
                ],
            )
        )
    store.ledger.save_training_program(
        PersistedProgramSchema(
            program_name="Issue 1089 Program",
            split_type="Push Pull Legs",
            weekly_frequency=len(days),
            days=days,
        ).model_dump()
    )
    return store.ledger.get_active_program()


def _log_session(
    store,
    session_id: str,
    session_date: str,
    split_name: str,
    exercise_sets: list[tuple[str, float, int]],
) -> None:
    store.ledger.log_workout_session(
        session_id=session_id,
        session_date=session_date,
        split_name=split_name,
        started_at=f"{session_date}T10:00:00+00:00",
        completed_at=f"{session_date}T10:45:00+00:00",
    )
    for idx, (name, weight_kg, reps) in enumerate(exercise_sets, start=1):
        store.ledger.log_workout_set(
            set_id=f"{session_id}-set-{idx}",
            session_id=session_id,
            exercise_id=EXERCISE_IDS[name],
            set_index=1,
            weight_kg=weight_kg,
            reps=reps,
            rpe=8.0,
            is_warmup=0,
        )


def _run_turn(
    store,
    monkeypatch,
    messages: list[Any],
    *,
    turns: tuple[Any, ...] = (),
    default_turn: str = COACHING_REPLY,
    display_language: str = "en",
) -> tuple[dict[str, Any], str]:
    model = ScriptedChatModel(list(turns), default_turn=default_turn)
    monkeypatch.setattr("agent.assistant_graph.llm", model)
    state: dict[str, Any] = {
        "messages": list(messages),
        "trainee_id": "issue-1089",
        "player_account_id": ACCOUNT_ID,
        "display_language": display_language,
        "coach_tone": "Direct",
        "custom_instructions": "",
        "telemetry_context": "",
        "intent": None,
        "intent_metadata": {},
        "program_updated": False,
        "response_content": None,
    }
    streamed = "".join(stream_assistant_turn(state, ledger=store.ledger, store=store))
    return state, streamed


def _assert_no_exercise_id(reply_text: str, actions: list[dict[str, Any]] | None = None) -> None:
    assert not _BRACKET_ID_RE.search(reply_text), f"Bracketed id leaked in reply: {reply_text!r}"
    for ex_id in ALL_SEEDED_IDS:
        assert ex_id not in reply_text, f"Exercise id {ex_id!r} leaked in reply: {reply_text!r}"
    for action in actions or ():
        for label_field in ("label_en", "label_ar"):
            label = str(action.get(label_field) or "")
            assert not _BRACKET_ID_RE.search(label), f"Bracketed id leaked in {label_field}: {label!r}"
            for ex_id in ALL_SEEDED_IDS:
                assert ex_id not in label, f"Exercise id {ex_id!r} leaked in {label_field}: {label!r}"


def _program_exercise_names(store) -> set[str]:
    program = store.ledger.get_active_program()
    return {
        ex.exercise_name
        for day in program.days
        for ex in day.exercises
    }


def _program_sets_for(store, exercise_name: str, day_name: str | None = None) -> list[int]:
    program = store.ledger.get_active_program()
    return [
        program_exercise_working_sets(ex)
        for day in program.days
        if day_name is None or day.day_name == day_name
        for ex in day.exercises
        if ex.exercise_name == exercise_name
    ]


def _arabic_swap_json(source: str, target: str) -> str:
    return json.dumps(
        {
            "intent": "exercise_substitution",
            "source_exercise": source,
            "target_exercise": target,
            "target_day": "",
            "has_swap": True,
            "has_additional_request": False,
        },
        ensure_ascii=False,
    )


# =============================================================================
# A. Swap source: one fit, 2-3 fits (buttons + tap/typed), >3 fits, exact wins
# =============================================================================


@pytest.mark.parametrize(
    ("query", "lang", "turns"),
    [
        ("swap Lat Pulldown (Cable) for Seated Row (Cable)", "en", ()),
        ("بدل اللات بول داون بـ Seated Row (Cable)", "ar", (_arabic_swap_json("اللات بول داون", "Seated Row (Cable)"),)),
        ("swap اللات بول داون for Seated Row (Cable)", "en", ()),
    ],
)
def test_swap_source_one_fit(store_1089, monkeypatch, query, lang, turns):
    _seed_program(
        store_1089,
        {
            "Pull Day": [
                ("Lat Pulldown (Cable)", 3),
                ("Biceps Curl (Dumbbell)", 3),
                ("Romanian Deadlift (Barbell)", 3),
            ],
        },
    )
    state, streamed = _run_turn(
        store_1089, monkeypatch, [HumanMessage(content=query)], turns=turns, display_language=lang
    )
    _assert_no_exercise_id(streamed, state.get("reply_actions"))
    assert state["program_updated"] is True
    names = _program_exercise_names(store_1089)
    assert "Seated Row (Cable)" in names
    assert "Lat Pulldown (Cable)" not in names


@pytest.mark.parametrize(
    ("query", "lang", "turns", "typed_answer"),
    [
        ("swap curl for Reverse Curl (Barbell)", "en", (), "hammer"),
        ("بدل الكيرل بـ Reverse Curl (Barbell)", "ar", (_arabic_swap_json("الكيرل", "Reverse Curl (Barbell)"),), "هامر"),
        ("swap الكيرل for Reverse Curl (Barbell)", "en", (), "hammer"),
    ],
)
@pytest.mark.parametrize("answer_mode", ["tap", "typed"])
def test_swap_source_two_or_three_fits_buttons_resume(
    store_1089, monkeypatch, query, lang, turns, typed_answer, answer_mode
):
    _seed_program(
        store_1089,
        {
            "Pull Day": [
                ("Biceps Curl (Dumbbell)", 3),
                ("Hammer Curl (Dumbbell)", 3),
                ("Preacher Curl (Dumbbell)", 3),
            ],
        },
    )
    first_state, first_reply = _run_turn(
        store_1089, monkeypatch, [HumanMessage(content=query)], turns=turns, display_language=lang
    )
    actions = first_state.get("reply_actions") or []
    _assert_no_exercise_id(first_reply, actions)
    assert first_state["program_updated"] is False
    assert len(actions) == 3
    labels = {a["label_en"] for a in actions}
    assert labels == {
        "Biceps Curl (Dumbbell)",
        "Hammer Curl (Dumbbell)",
        "Preacher Curl (Dumbbell)",
    }

    if answer_mode == "tap":
        hammer_btn = next(a for a in actions if a["label_en"] == "Hammer Curl (Dumbbell)")
        followup = hammer_btn["answer"]
    else:
        followup = typed_answer

    second_state, second_reply = _run_turn(
        store_1089,
        monkeypatch,
        list(first_state["messages"]) + [HumanMessage(content=followup)],
        display_language=lang,
    )
    _assert_no_exercise_id(second_reply, second_state.get("reply_actions"))
    assert second_state["program_updated"] is True
    names = _program_exercise_names(store_1089)
    assert "Reverse Curl (Barbell)" in names
    assert "Hammer Curl (Dumbbell)" not in names


@pytest.mark.parametrize(
    ("query", "lang", "turns"),
    [
        ("swap press for Cable Fly", "en", ()),
        ("بدل البريس بـ Cable Fly", "ar", (_arabic_swap_json("البريس", "Cable Fly"),)),
        ("swap البريس for Cable Fly", "en", ()),
    ],
)
def test_swap_source_more_than_three_fits_shows_closest_three_and_resumes(
    store_1089, monkeypatch, query, lang, turns
):
    _seed_program(
        store_1089,
        {
            "Push Day": [
                ("Bench Press (Barbell)", 3),
                ("Incline Bench Press (Dumbbell)", 3),
                ("Decline Bench Press (Barbell)", 3),
                ("Close-Grip Bench Press", 3),
            ],
        },
    )
    first_state, first_reply = _run_turn(
        store_1089, monkeypatch, [HumanMessage(content=query)], turns=turns, display_language=lang
    )
    actions = first_state.get("reply_actions") or []
    _assert_no_exercise_id(first_reply, actions)
    assert first_state["program_updated"] is False
    assert len(actions) == 3
    if lang == "ar":
        assert "كامل" in first_reply
    else:
        assert "fuller name" in first_reply.lower()

    chosen_label = actions[0]["label_en"]
    second_state, second_reply = _run_turn(
        store_1089,
        monkeypatch,
        list(first_state["messages"]) + [HumanMessage(content=actions[0]["answer"])],
        display_language=lang,
    )
    _assert_no_exercise_id(second_reply, second_state.get("reply_actions"))
    assert second_state["program_updated"] is True
    names = _program_exercise_names(store_1089)
    assert "Cable Fly" in names
    assert chosen_label not in names


@pytest.mark.parametrize(
    ("query", "lang"),
    [
        ("swap Bench Press (Barbell) for Chest Press (Machine)", "en"),
        ("بدل Bench Press (Barbell) بـ Chest Press (Machine)", "ar"),
        ("swap Bench Press (Barbell) for تشست برس", "en"),
    ],
)
def test_swap_source_exact_name_wins_among_similar(store_1089, monkeypatch, query, lang):
    _seed_program(
        store_1089,
        {
            "Push Day": [
                ("Bench Press (Barbell)", 3),
                ("Incline Bench Press (Dumbbell)", 3),
                ("Decline Bench Press (Barbell)", 3),
            ],
        },
    )
    state, streamed = _run_turn(
        store_1089, monkeypatch, [HumanMessage(content=query)], display_language=lang
    )
    _assert_no_exercise_id(streamed, state.get("reply_actions"))
    assert state["program_updated"] is True
    names = _program_exercise_names(store_1089)
    assert "Chest Press (Machine)" in names
    assert "Bench Press (Barbell)" not in names
    assert "Incline Bench Press (Dumbbell)" in names


# =============================================================================
# B. Set changes: one fit, 2-3 fits (buttons + tap/typed), >3 fits, exact wins
# =============================================================================


@pytest.mark.parametrize(
    ("query", "lang"),
    [
        ("make lat pulldown 4 sets", "en"),
        ("خلي اللات بول داون 4 مجموعات", "ar"),
        ("make اللات بول داون 4 sets", "en"),
    ],
)
def test_set_change_one_fit_previews_and_confirms(store_1089, monkeypatch, query, lang):
    _seed_program(
        store_1089,
        {
            "Pull Day": [
                ("Lat Pulldown (Cable)", 3),
                ("Seated Row (Cable)", 3),
                ("Biceps Curl (Dumbbell)", 3),
            ],
        },
    )
    before_version = store_1089.ledger.get_active_program().version
    first_state, first_reply = _run_turn(
        store_1089, monkeypatch, [HumanMessage(content=query)], display_language=lang
    )
    _assert_no_exercise_id(first_reply, first_state.get("reply_actions"))
    assert first_state.get("program_edit_preview") is not None
    assert store_1089.ledger.get_active_program().version == before_version

    confirm_text = "أيوه" if lang == "ar" else "yes"
    second_state, second_reply = _run_turn(
        store_1089,
        monkeypatch,
        list(first_state["messages"]) + [HumanMessage(content=confirm_text)],
        display_language=lang,
    )
    _assert_no_exercise_id(second_reply, second_state.get("reply_actions"))
    assert second_state["program_updated"] is True
    assert _program_sets_for(store_1089, "Lat Pulldown (Cable)") == [4]


@pytest.mark.parametrize(
    ("query", "lang", "typed_answer"),
    [
        ("make curl 4 sets on Pull Day", "en", "hammer"),
        ("خلي الكيرل 4 مجموعات يوم البول", "ar", "هامر"),
        ("make الكيرل 4 sets on Pull Day", "en", "hammer"),
    ],
)
@pytest.mark.parametrize("answer_mode", ["tap", "typed"])
def test_set_change_two_or_three_fits_buttons_resume_with_sets_and_day(
    store_1089, monkeypatch, query, lang, typed_answer, answer_mode
):
    _seed_program(
        store_1089,
        {
            "Pull Day": [
                ("Biceps Curl (Dumbbell)", 3),
                ("Hammer Curl (Dumbbell)", 3),
                ("Preacher Curl (Dumbbell)", 3),
            ],
            "Push Day": [
                ("Bench Press (Barbell)", 3),
                ("Hammer Curl (Dumbbell)", 3),
                ("Cable Fly", 3),
            ],
        },
    )
    first_state, first_reply = _run_turn(
        store_1089, monkeypatch, [HumanMessage(content=query)], display_language=lang
    )
    actions = first_state.get("reply_actions") or []
    _assert_no_exercise_id(first_reply, actions)
    assert first_state.get("program_edit_preview") is None
    assert len(actions) == 3

    if answer_mode == "tap":
        hammer_btn = next(a for a in actions if a["label_en"] == "Hammer Curl (Dumbbell)")
        followup = hammer_btn["answer"]
    else:
        followup = typed_answer

    # Resumes into the preview (confirmation before saving still holds).
    second_state, second_reply = _run_turn(
        store_1089,
        monkeypatch,
        list(first_state["messages"]) + [HumanMessage(content=followup)],
        display_language=lang,
    )
    _assert_no_exercise_id(second_reply, second_state.get("reply_actions"))
    assert second_state.get("program_edit_preview") is not None
    assert second_state["program_updated"] is False

    confirm_text = "أيوه" if lang == "ar" else "yes"
    third_state, third_reply = _run_turn(
        store_1089,
        monkeypatch,
        list(second_state["messages"]) + [HumanMessage(content=confirm_text)],
        display_language=lang,
    )
    _assert_no_exercise_id(third_reply, third_state.get("reply_actions"))
    assert third_state["program_updated"] is True
    # Only Pull Day changed to 4 sets; Push Day stayed at 3.
    assert _program_sets_for(store_1089, "Hammer Curl (Dumbbell)", day_name="Pull Day") == [4]
    assert _program_sets_for(store_1089, "Hammer Curl (Dumbbell)", day_name="Push Day") == [3]


@pytest.mark.parametrize(
    ("query", "lang"),
    [
        ("make press 4 sets", "en"),
        ("خلي البريس 4 مجموعات", "ar"),
        ("make البريس 4 sets", "en"),
    ],
)
def test_set_change_more_than_three_fits_shows_closest_three_and_resumes(
    store_1089, monkeypatch, query, lang
):
    _seed_program(
        store_1089,
        {
            "Push Day": [
                ("Bench Press (Barbell)", 3),
                ("Incline Bench Press (Dumbbell)", 3),
                ("Decline Bench Press (Barbell)", 3),
                ("Close-Grip Bench Press", 3),
            ],
        },
    )
    first_state, first_reply = _run_turn(
        store_1089, monkeypatch, [HumanMessage(content=query)], display_language=lang
    )
    actions = first_state.get("reply_actions") or []
    _assert_no_exercise_id(first_reply, actions)
    assert len(actions) == 3
    if lang == "ar":
        assert "كامل" in first_reply
    else:
        assert "fuller name" in first_reply.lower()

    second_state, second_reply = _run_turn(
        store_1089,
        monkeypatch,
        list(first_state["messages"]) + [HumanMessage(content=actions[0]["answer"])],
        display_language=lang,
    )
    _assert_no_exercise_id(second_reply, second_state.get("reply_actions"))
    assert second_state.get("program_edit_preview") is not None


@pytest.mark.parametrize(
    ("query", "lang"),
    [
        ("make Bench Press (Barbell) 4 sets", "en"),
        ("خلي Bench Press (Barbell) 4 مجموعات", "ar"),
        ("خلي Bench Press (Barbell) 4 sets", "ar"),
    ],
)
def test_set_change_exact_name_wins_among_similar(store_1089, monkeypatch, query, lang):
    _seed_program(
        store_1089,
        {
            "Push Day": [
                ("Bench Press (Barbell)", 3),
                ("Incline Bench Press (Dumbbell)", 3),
                ("Decline Bench Press (Barbell)", 3),
            ],
        },
    )
    state, streamed = _run_turn(
        store_1089, monkeypatch, [HumanMessage(content=query)], display_language=lang
    )
    _assert_no_exercise_id(streamed, state.get("reply_actions"))
    assert state.get("program_edit_preview") is not None
    assert "Bench Press (Barbell)" in streamed


# =============================================================================
# C. History: logged first, 1 fit, 2-3 fits (buttons + tap/typed), >3 fits, exact wins
# =============================================================================


@pytest.mark.parametrize(
    ("query", "lang"),
    [
        ("how did I do on curl last session?", "en"),
        ("عملت ايه في الكيرل اخر تمرين؟", "ar"),
        ("how did I do on الكيرل last session?", "en"),
    ],
)
def test_history_one_fit_prefers_logged_over_program(store_1089, monkeypatch, query, lang):
    _seed_program(
        store_1089,
        {
            "Pull Day": [
                ("Biceps Curl (Dumbbell)", 3),
                ("Hammer Curl (Dumbbell)", 3),
                ("Lat Pulldown (Cable)", 3),
            ],
        },
    )
    # Only Biceps Curl was logged, even though Hammer Curl is also in the program.
    _log_session(
        store_1089,
        "sess-1089-one",
        "2026-12-18",
        "Pull Day",
        [("Biceps Curl (Dumbbell)", 15.0, 10)],
    )
    state, streamed = _run_turn(
        store_1089, monkeypatch, [HumanMessage(content=query)], display_language=lang
    )
    _assert_no_exercise_id(streamed, state.get("reply_actions"))
    assert "Biceps Curl (Dumbbell)" in streamed
    assert "15 kg" in streamed
    assert not state.get("reply_actions")


@pytest.mark.parametrize(
    ("query", "lang", "typed_answer"),
    [
        ("how did I do on curl last session?", "en", "hammer"),
        ("عملت ايه في الكيرل اخر تمرين؟", "ar", "هامر"),
        ("how did I do on الكيرل last session?", "en", "hammer"),
    ],
)
@pytest.mark.parametrize("answer_mode", ["tap", "typed"])
def test_history_two_or_three_fits_buttons_resume(
    store_1089, monkeypatch, query, lang, typed_answer, answer_mode
):
    _seed_program(
        store_1089,
        {
            "Pull Day": [
                ("Biceps Curl (Dumbbell)", 3),
                ("Hammer Curl (Dumbbell)", 3),
                ("Lat Pulldown (Cable)", 3),
            ],
        },
    )
    _log_session(
        store_1089,
        "sess-1089-two",
        "2026-12-18",
        "Pull Day",
        [
            ("Biceps Curl (Dumbbell)", 15.0, 10),
            ("Hammer Curl (Dumbbell)", 18.0, 8),
        ],
    )
    first_state, first_reply = _run_turn(
        store_1089, monkeypatch, [HumanMessage(content=query)], display_language=lang
    )
    actions = first_state.get("reply_actions") or []
    _assert_no_exercise_id(first_reply, actions)
    assert len(actions) == 2
    assert {a["label_en"] for a in actions} == {
        "Biceps Curl (Dumbbell)",
        "Hammer Curl (Dumbbell)",
    }

    if answer_mode == "tap":
        hammer_btn = next(a for a in actions if a["label_en"] == "Hammer Curl (Dumbbell)")
        followup = hammer_btn["answer"]
    else:
        followup = typed_answer

    second_state, second_reply = _run_turn(
        store_1089,
        monkeypatch,
        list(first_state["messages"]) + [HumanMessage(content=followup)],
        display_language=lang,
    )
    _assert_no_exercise_id(second_reply, second_state.get("reply_actions"))
    assert "Hammer Curl (Dumbbell)" in second_reply
    assert "18 kg" in second_reply


@pytest.mark.parametrize(
    ("query", "lang"),
    [
        ("how did I do on press last session?", "en"),
        ("عملت ايه في البريس اخر تمرين؟", "ar"),
        ("how did I do on البريس last session?", "en"),
    ],
)
def test_history_more_than_three_fits_shows_closest_three_and_resumes(
    store_1089, monkeypatch, query, lang
):
    _seed_program(
        store_1089,
        {
            "Push Day": [
                ("Bench Press (Barbell)", 3),
                ("Incline Bench Press (Dumbbell)", 3),
                ("Decline Bench Press (Barbell)", 3),
                ("Close-Grip Bench Press", 3),
            ],
        },
    )
    _log_session(
        store_1089,
        "sess-1089-four",
        "2026-12-18",
        "Push Day",
        [
            ("Bench Press (Barbell)", 100.0, 8),
            ("Incline Bench Press (Dumbbell)", 32.0, 10),
            ("Decline Bench Press (Barbell)", 90.0, 8),
            ("Close-Grip Bench Press", 70.0, 10),
        ],
    )
    first_state, first_reply = _run_turn(
        store_1089, monkeypatch, [HumanMessage(content=query)], display_language=lang
    )
    actions = first_state.get("reply_actions") or []
    _assert_no_exercise_id(first_reply, actions)
    assert len(actions) == 3
    if lang == "ar":
        assert "كامل" in first_reply
    else:
        assert "fuller name" in first_reply.lower()

    chosen_label = actions[0]["label_en"]
    second_state, second_reply = _run_turn(
        store_1089,
        monkeypatch,
        list(first_state["messages"]) + [HumanMessage(content=actions[0]["answer"])],
        display_language=lang,
    )
    _assert_no_exercise_id(second_reply, second_state.get("reply_actions"))
    assert chosen_label in second_reply


@pytest.mark.parametrize(
    ("query", "lang"),
    [
        ("how did I do on Bench Press (Barbell) last session?", "en"),
        ("عملت ايه في Bench Press (Barbell) اخر تمرين؟", "ar"),
        ("عملت ايه في Bench Press (Barbell) last session؟", "ar"),
    ],
)
def test_history_exact_name_wins_among_similar(store_1089, monkeypatch, query, lang):
    _seed_program(
        store_1089,
        {
            "Push Day": [
                ("Bench Press (Barbell)", 3),
                ("Incline Bench Press (Dumbbell)", 3),
                ("Decline Bench Press (Barbell)", 3),
            ],
        },
    )
    _log_session(
        store_1089,
        "sess-1089-exact",
        "2026-12-18",
        "Push Day",
        [
            ("Bench Press (Barbell)", 100.0, 8),
            ("Incline Bench Press (Dumbbell)", 32.0, 10),
            ("Decline Bench Press (Barbell)", 90.0, 8),
        ],
    )
    state, streamed = _run_turn(
        store_1089, monkeypatch, [HumanMessage(content=query)], display_language=lang
    )
    _assert_no_exercise_id(streamed, state.get("reply_actions"))
    assert "Bench Press (Barbell)" in streamed
    assert "100 kg" in streamed
    assert not state.get("reply_actions")


# =============================================================================
# D. Short/nickname, partial, misspelled, and Franco wording
# =============================================================================


def test_short_partial_and_misspelled_wording_match_everywhere(store_1089, monkeypatch):
    _seed_program(
        store_1089,
        {
            "Full Day": [
                ("Romanian Deadlift (Barbell)", 3),
                ("Lat Pulldown (Cable)", 3),
                ("Incline Bench Press (Dumbbell)", 3),
            ],
        },
    )
    _log_session(
        store_1089,
        "sess-1089-fuzzy",
        "2026-12-18",
        "Full Day",
        [
            ("Romanian Deadlift (Barbell)", 110.0, 8),
            ("Lat Pulldown (Cable)", 65.0, 10),
            ("Incline Bench Press (Dumbbell)", 34.0, 10),
        ],
    )

    # Short / nickname ("rdl"), partial ("pulldown"), misspelled ("inclne bench press") in history
    for query, expected_name, expected_kg in (
        ("how did I do on rdl last session?", "Romanian Deadlift (Barbell)", "110 kg"),
        ("how did I do on pulldown last session?", "Lat Pulldown (Cable)", "65 kg"),
        ("how did I do on inclne bench press last session?", "Incline Bench Press (Dumbbell)", "34 kg"),
    ):
        state, streamed = _run_turn(store_1089, monkeypatch, [HumanMessage(content=query)])
        _assert_no_exercise_id(streamed, state.get("reply_actions"))
        assert expected_name in streamed
        assert expected_kg in streamed

    # Same short, partial, and misspelled wording in set changes
    for query, expected_name in (
        ("make rdl 4 sets", "Romanian Deadlift (Barbell)"),
        ("make pulldown 4 sets", "Lat Pulldown (Cable)"),
        ("make inclne bench press 4 sets", "Incline Bench Press (Dumbbell)"),
    ):
        state, streamed = _run_turn(store_1089, monkeypatch, [HumanMessage(content=query)])
        _assert_no_exercise_id(streamed, state.get("reply_actions"))
        assert state.get("program_edit_preview") is not None
        assert expected_name in streamed
        store_1089.ledger.clear_pending_chat_program_edit()

    # Same misspelled wording in swap source
    swap_state, swap_reply = _run_turn(
        store_1089,
        monkeypatch,
        [HumanMessage(content="swap inclne bench press for Chest Press (Machine)")],
    )
    _assert_no_exercise_id(swap_reply, swap_state.get("reply_actions"))
    assert swap_state["program_updated"] is True
    assert "Chest Press (Machine)" in _program_exercise_names(store_1089)


def test_franco_wording_swap_and_ordinal_resume(store_1089, monkeypatch):
    _seed_program(
        store_1089,
        {
            "Pull Day": [
                ("Biceps Curl (Dumbbell)", 3),
                ("Hammer Curl (Dumbbell)", 3),
                ("Lat Pulldown (Cable)", 3),
            ],
        },
    )
    first_state, first_reply = _run_turn(
        store_1089,
        monkeypatch,
        [HumanMessage(content="baddel el curl b Reverse Curl (Barbell)")],
    )
    actions = first_state.get("reply_actions") or []
    _assert_no_exercise_id(first_reply, actions)
    assert len(actions) == 2

    # Franco ordinal "tany" picks the second candidate (Hammer Curl).
    second_state, second_reply = _run_turn(
        store_1089,
        monkeypatch,
        list(first_state["messages"]) + [HumanMessage(content="tany")],
    )
    _assert_no_exercise_id(second_reply, second_state.get("reply_actions"))
    assert second_state["program_updated"] is True
    names = _program_exercise_names(store_1089)
    assert "Reverse Curl (Barbell)" in names
    assert "Hammer Curl (Dumbbell)" not in names


# =============================================================================
# E. Question lifecycle: unrelated message drops it; changed program drops it
# =============================================================================


@pytest.mark.parametrize(
    ("flow", "query"),
    [
        ("swap", "swap curl for Reverse Curl (Barbell)"),
        ("set_change", "make curl 4 sets"),
        ("history", "how did I do on curl last session?"),
    ],
)
def test_unrelated_message_drops_pending_question(store_1089, monkeypatch, flow, query):
    _seed_program(
        store_1089,
        {
            "Pull Day": [
                ("Biceps Curl (Dumbbell)", 3),
                ("Hammer Curl (Dumbbell)", 3),
                ("Lat Pulldown (Cable)", 3),
            ],
        },
    )
    _log_session(
        store_1089,
        "sess-1089-drop",
        "2026-12-18",
        "Pull Day",
        [
            ("Biceps Curl (Dumbbell)", 15.0, 10),
            ("Hammer Curl (Dumbbell)", 18.0, 8),
        ],
    )
    first_state, first_reply = _run_turn(store_1089, monkeypatch, [HumanMessage(content=query)])
    _assert_no_exercise_id(first_reply, first_state.get("reply_actions"))
    assert store_1089.ledger.get_pending_swap_question() is not None

    second_state, second_reply = _run_turn(
        store_1089,
        monkeypatch,
        list(first_state["messages"]) + [HumanMessage(content="how much protein do I need per day?")],
    )
    _assert_no_exercise_id(second_reply, second_state.get("reply_actions"))
    assert store_1089.ledger.get_pending_swap_question() is None
    assert second_state["program_updated"] is False
    assert second_state.get("program_edit_preview") is None
    assert COACHING_REPLY in second_reply


@pytest.mark.parametrize(
    ("flow", "query"),
    [
        ("swap", "swap curl for Reverse Curl (Barbell)"),
        ("set_change", "make curl 4 sets"),
        ("history", "how did I do on curl last session?"),
    ],
)
def test_changed_program_version_drops_pending_question(store_1089, monkeypatch, flow, query):
    _seed_program(
        store_1089,
        {
            "Pull Day": [
                ("Biceps Curl (Dumbbell)", 3),
                ("Hammer Curl (Dumbbell)", 3),
                ("Lat Pulldown (Cable)", 3),
            ],
        },
    )
    _log_session(
        store_1089,
        "sess-1089-ver",
        "2026-12-18",
        "Pull Day",
        [
            ("Biceps Curl (Dumbbell)", 15.0, 10),
            ("Hammer Curl (Dumbbell)", 18.0, 8),
        ],
    )
    first_state, first_reply = _run_turn(store_1089, monkeypatch, [HumanMessage(content=query)])
    actions = first_state.get("reply_actions") or []
    _assert_no_exercise_id(first_reply, actions)
    assert store_1089.ledger.get_pending_swap_question() is not None

    # Program changes to a newer version before the Player answers.
    _seed_program(
        store_1089,
        {
            "Pull Day": [
                ("Biceps Curl (Dumbbell)", 4),
                ("Hammer Curl (Dumbbell)", 3),
                ("Lat Pulldown (Cable)", 3),
            ],
        },
    )
    version_after_edit = store_1089.ledger.get_active_program().version

    second_state, second_reply = _run_turn(
        store_1089,
        monkeypatch,
        list(first_state["messages"]) + [HumanMessage(content=actions[0]["answer"])],
    )
    _assert_no_exercise_id(second_reply, second_state.get("reply_actions"))
    assert store_1089.ledger.get_pending_swap_question() is None
    assert second_state["program_updated"] is False
    assert second_state.get("program_edit_preview") is None
    assert store_1089.ledger.get_active_program().version == version_after_edit
