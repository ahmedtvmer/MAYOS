"""Issue #1089 (step 1 of 2): owner-reviewed swap target shortcuts.

When a Player names the NEW exercise in a chat swap with short gym words,
the shortcut table resolves it to the owner's chosen Exercise library row.
Shortcuts apply ONLY to the swap target (English, Arabic, and mixed), never
to swap sources, set changes, history questions, or injuries. No test calls
a real model.
"""

from __future__ import annotations

import pytest
from langchain_core.messages import HumanMessage

from agent.ProgramState import (
    PersistedProgramDaySchema,
    PersistedProgramExerciseSchema,
    PersistedProgramSchema,
    program_exercise_working_sets,
)
from agent.assistant_graph import exercise_history_node, router_node, stream_assistant_turn
from agent.exercise_match import SWAP_TARGET_SHORTCUTS, resolve_swap_target_shortcut
from service.chat_program_edit import plan_chat_program_edit
from tests.fakes.chat_model import ScriptedChatModel

ACCOUNT_ID = "00000000-0000-4000-8000-000000000001"
COACHING_REPLY = "خد راحة كفاية بين المجموعات."

# Owner-reviewed table (2026-12-20): every phrase must resolve to this exact
# visible Exercise library display name in the real library.
OWNER_SHORTCUT_ROWS: tuple[tuple[str, str], ...] = (
    ("leg press", "45° Leg Press (Plate-Loaded)"),
    ("bench press", "Bench Press (Barbell)"),
    ("squat", "Back Squat (Barbell)"),
    ("back squat", "Back Squat (Barbell)"),
    ("front squat", "Front Squat (Barbell)"),
    ("hack squat", "Hack Squat (Plate-Loaded)"),
    ("goblet squat", "Goblet Squat (Dumbbell)"),
    ("deadlift", "Deadlift (Barbell)"),
    ("romanian deadlift", "Romanian Deadlift (Barbell)"),
    ("RDL", "Romanian Deadlift (Barbell)"),
    ("leg extension", "Leg Extension (Machine)"),
    ("hip adduction", "Hip Adduction (Machine)"),
    ("hip abduction", "Hip Abduction (Machine)"),
    ("lat pulldown", "Lat Pulldown (Cable)"),
    ("barbell row", "Barbell Bent Over Row"),
    ("T-bar row", "T-Bar Row (Plate-Loaded)"),
    ("pec deck", "Pec Deck (Machine)"),
    ("barbell curl", "Curl (Barbell)"),
    ("dumbbell curl", "Biceps Curl (Dumbbell)"),
    ("hammer curl", "Hammer Curl (Dumbbell)"),
    ("triceps pushdown", "Triceps Pushdown (Cable)"),
    ("cable crunch", "Kneeling Crunch (Cable)"),
    ("ab wheel", "Ab Wheel Rollout"),
    ("back extension", "Back Extension (45°)"),
    ("incline bench press", "Incline Bench Press (Dumbbell)"),
    ("chest press", "Chest Press (Machine)"),
    ("shoulder press", "Iso-Lateral Shoulder Press (Plate-Loaded)"),
    ("overhead press", "Standing Overhead Press (Smith Machine)"),
    ("military press", "Standing Overhead Press (Smith Machine)"),
    ("OHP", "Standing Overhead Press (Smith Machine)"),
    ("lateral raise", "Lateral Raise (Dumbbell)"),
    ("side raise", "Lateral Raise (Dumbbell)"),
    ("leg curl", "Seated Leg Curl (Machine)"),
    ("hamstring curl", "Seated Leg Curl (Machine)"),
    ("hip thrust", "Hip Thrust (Barbell)"),
    ("bulgarian split squat", "Bulgarian Split Squat (Dumbbell)"),
    ("BSS", "Bulgarian Split Squat (Dumbbell)"),
    ("lunge", "Lunge (Dumbbell)"),
    ("seated row", "Seated Row (Machine)"),
    ("cable row", "Seated Row (Machine)"),
    ("dumbbell row", "Single-Arm Row (Dumbbell)"),
    ("pullover", "Pullover (Machine)"),
    ("reverse curl", "Reverse Curl (Barbell)"),
    ("calf raise", "Standing Calf Raise (Machine)"),
    ("seated calf raise", "Seated Calf Raise (Plate-Loaded)"),
    ("dumbbell fly", "Incline Fly (Dumbbell)"),
    ("pull ups", "Pull-Up"),
    ("preacher curl", "Preacher Curl (Dumbbell)"),
    ("dips", "Chest Dip"),
    ("skull crusher", "Barbell Lying Triceps Extension Skull Crusher"),
    ("face pull", "Kneeling Face Pull (Cable)"),
    ("row", "Seated Row (Machine)"),
    ("curl", "Biceps Curl (Dumbbell)"),
    ("fly", "Pec Deck (Machine)"),
    ("press", "Bench Press (Barbell)"),
    ("pulldown", "Lat Pulldown (Cable)"),
    ("triceps extension", "Overhead Rope Triceps Extension (Cable)"),
    ("plank", "Front Plank (Weighted)"),
)


def _exact_entry(store, display_name: str) -> dict:
    _, exact_matches = store._find_exercises_by_name_with_exact_matches(display_name, limit=None)
    visible = [
        match
        for match in exact_matches
        if store.is_exercise_library_exercise_visible(str(match["id"]))
        and str(match.get("name") or "").strip().casefold() == display_name.casefold()
    ]
    assert len(visible) == 1, f"Expected 1 visible exercise named {display_name!r}, found {len(visible)}"
    entry = store.get_exercise_library_entry(str(visible[0]["id"]))
    assert entry is not None
    return entry


def _seed_program(store, day_map: dict[str, list[str]]):
    days = []
    for day_order, (day_name, names) in enumerate(day_map.items(), start=1):
        assert len(names) >= 3, "Every program day must have at least three exercises."
        exercises = []
        for name in names:
            entry = _exact_entry(store, name)
            exercises.append(
                PersistedProgramExerciseSchema(
                    exercise_id=str(entry["id"]),
                    exercise_name=entry["name"],
                    target_sets=3,
                    target_reps_min=8,
                    target_reps_max=12,
                )
            )
        days.append(
            PersistedProgramDaySchema(
                day_name=day_name,
                day_order=day_order,
                exercises=exercises,
            )
        )
    store.ledger.save_training_program(
        PersistedProgramSchema(
            program_name="Issue 1089 Program",
            split_type="Upper/Lower",
            weekly_frequency=len(days),
            days=days,
        ).model_dump()
    )
    return store.ledger.get_active_program()


def _turn(message: str, *, player_account_id: str | None = ACCOUNT_ID) -> dict:
    return {
        "messages": [HumanMessage(content=message)],
        "trainee_id": "issue-1089",
        "player_account_id": player_account_id,
        "coach_tone": "Direct",
        "custom_instructions": "",
        "telemetry_context": "",
        "intent": None,
        "intent_metadata": {},
        "program_updated": False,
        "response_content": None,
    }


def _scripted(monkeypatch, turns=(), **kwargs):
    model = ScriptedChatModel(list(turns), **kwargs)
    monkeypatch.setattr("agent.assistant_graph.llm", model)
    return model


def _day_names(program, day_name: str) -> list[str]:
    day = next(d for d in program.days if d.day_name == day_name)
    return [ex.exercise_name for ex in day.exercises]


# --- 1. Every phrase in the owner's table resolves in the REAL library --------


@pytest.mark.parametrize(("phrase", "expected_name"), OWNER_SHORTCUT_ROWS)
def test_every_owner_shortcut_resolves_in_real_library(real_library_store, phrase, expected_name):
    entry = resolve_swap_target_shortcut(phrase, real_library_store)
    assert entry is not None, f"Shortcut {phrase!r} did not resolve"
    assert entry["name"] == expected_name
    assert real_library_store.is_exercise_library_exercise_visible(str(entry["id"]))


def test_shortcut_table_matches_owner_rows_exactly():
    assert len(SWAP_TARGET_SHORTCUTS) == len(OWNER_SHORTCUT_ROWS)
    for phrase, expected_name in OWNER_SHORTCUT_ROWS:
        assert SWAP_TARGET_SHORTCUTS[phrase.lower()] == expected_name


@pytest.mark.parametrize(
    ("phrase", "expected_name"),
    [
        ("Leg Presses", "45° Leg Press (Plate-Loaded)"),
        ("leg-press", "45° Leg Press (Plate-Loaded)"),
        ("the leg press", "45° Leg Press (Plate-Loaded)"),
        ("T-Bar Rows", "T-Bar Row (Plate-Loaded)"),
        ("RDLs", "Romanian Deadlift (Barbell)"),
        ("Dumbbell Flies", "Incline Fly (Dumbbell)"),
        ("Pull-Ups", "Pull-Up"),
        ("dips!", "Chest Dip"),
        ("ليج برس", "45° Leg Press (Plate-Loaded)"),
        ("بنش", "Bench Press (Barbell)"),
        ("سكوات", "Back Squat (Barbell)"),
        ("كيرل", "Biceps Curl (Dumbbell)"),
    ],
)
def test_normalized_and_arabic_phrases_resolve_to_owner_exercise(
    real_library_store, phrase, expected_name
):
    entry = resolve_swap_target_shortcut(phrase, real_library_store)
    assert entry is not None
    assert entry["name"] == expected_name


# --- 2. End-to-end through stream_assistant_turn ------------------------------


def test_english_swap_hack_squat_for_leg_press(real_library_store, monkeypatch):
    before = _seed_program(
        real_library_store,
        {
            "Leg Day": [
                "Hack Squat (Plate-Loaded)",
                "Lying Leg Curl (Machine)",
                "Standing Calf Raise (Machine)",
            ]
        },
    )
    _scripted(monkeypatch, default_turn=COACHING_REPLY)
    state = _turn("swap hack squat for leg press")

    "".join(stream_assistant_turn(state, ledger=real_library_store.ledger, store=real_library_store))

    after = real_library_store.ledger.get_active_program()
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    leg_names = _day_names(after, "Leg Day")
    assert "45° Leg Press (Plate-Loaded)" in leg_names
    assert "Hack Squat (Plate-Loaded)" not in leg_names


def test_arabic_swap_hack_squat_for_leg_press(real_library_store, monkeypatch):
    before = _seed_program(
        real_library_store,
        {
            "Leg Day": [
                "Hack Squat (Plate-Loaded)",
                "Lying Leg Curl (Machine)",
                "Standing Calf Raise (Machine)",
            ]
        },
    )
    _scripted(
        monkeypatch,
        [
            {
                "intent": "exercise_substitution",
                "source_exercise": "الهاك سكوات",
                "target_exercise": "ليج برس",
            }
        ],
        default_turn=COACHING_REPLY,
    )
    state = _turn("بدل الهاك سكوات بالليج برس")

    "".join(stream_assistant_turn(state, ledger=real_library_store.ledger, store=real_library_store))

    after = real_library_store.ledger.get_active_program()
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    leg_names = _day_names(after, "Leg Day")
    assert "45° Leg Press (Plate-Loaded)" in leg_names
    assert "Hack Squat (Plate-Loaded)" not in leg_names


def test_mixed_wording_swap_hack_squat_for_leg_press(real_library_store, monkeypatch):
    before = _seed_program(
        real_library_store,
        {
            "Leg Day": [
                "Hack Squat (Plate-Loaded)",
                "Lying Leg Curl (Machine)",
                "Standing Calf Raise (Machine)",
            ]
        },
    )
    _scripted(
        monkeypatch,
        [
            {
                "intent": "exercise_substitution",
                "source_exercise": "hack squat",
                "target_exercise": "leg press",
            }
        ],
        default_turn=COACHING_REPLY,
    )
    state = _turn("بدل ال hack squat بال leg press")

    "".join(stream_assistant_turn(state, ledger=real_library_store.ledger, store=real_library_store))

    after = real_library_store.ledger.get_active_program()
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    leg_names = _day_names(after, "Leg Day")
    assert "45° Leg Press (Plate-Loaded)" in leg_names
    assert "Hack Squat (Plate-Loaded)" not in leg_names


def test_swap_for_pull_ups_installs_pull_up(real_library_store, monkeypatch):
    before = _seed_program(
        real_library_store,
        {
            "Pull Day": [
                "Lat Pulldown (Cable)",
                "Barbell Bent Over Row",
                "Biceps Curl (Dumbbell)",
            ]
        },
    )
    _scripted(monkeypatch, default_turn=COACHING_REPLY)
    state = _turn("swap Lat Pulldown (Cable) for pull ups")

    "".join(stream_assistant_turn(state, ledger=real_library_store.ledger, store=real_library_store))

    after = real_library_store.ledger.get_active_program()
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    pull_names = _day_names(after, "Pull Day")
    assert "Pull-Up" in pull_names
    assert "Lat Pulldown (Cable)" not in pull_names


def test_wide_word_row_installs_seated_row_machine(real_library_store, monkeypatch):
    before = _seed_program(
        real_library_store,
        {
            "Pull Day": [
                "Barbell Bent Over Row",
                "Lat Pulldown (Cable)",
                "Biceps Curl (Dumbbell)",
            ]
        },
    )
    _scripted(monkeypatch, default_turn=COACHING_REPLY)
    state = _turn("swap Barbell Bent Over Row for row")

    "".join(stream_assistant_turn(state, ledger=real_library_store.ledger, store=real_library_store))

    after = real_library_store.ledger.get_active_program()
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    pull_names = _day_names(after, "Pull Day")
    assert "Seated Row (Machine)" in pull_names
    assert "Barbell Bent Over Row" not in pull_names


# --- 3. Exact name beats shortcut; extra qualifying word is not a shortcut ----


def test_exact_name_beats_shortcut(real_library_store, monkeypatch):
    before = _seed_program(
        real_library_store,
        {
            "Leg Day": [
                "Hack Squat (Plate-Loaded)",
                "Lying Leg Curl (Machine)",
                "Standing Calf Raise (Machine)",
            ]
        },
    )
    _scripted(monkeypatch, default_turn=COACHING_REPLY)
    state = _turn("swap hack squat for Leg Press (Smith Machine)")

    "".join(stream_assistant_turn(state, ledger=real_library_store.ledger, store=real_library_store))

    after = real_library_store.ledger.get_active_program()
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    leg_names = _day_names(after, "Leg Day")
    assert "Leg Press (Smith Machine)" in leg_names
    assert "45° Leg Press (Plate-Loaded)" not in leg_names


@pytest.mark.parametrize(
    "phrase",
    [
        "Leg Press (Smith Machine)",
        "seated dumbbell shoulder press",
        "smith machine squat",
        "close grip lat pulldown",
    ],
)
def test_extra_qualifying_words_are_not_shortcuts(real_library_store, phrase):
    assert resolve_swap_target_shortcut(phrase, real_library_store) is None


# --- 4. Rule 5: ruled-out shortcut is never used ------------------------------


def test_bodyweight_only_player_does_not_get_machine_shortcut(real_library_store, monkeypatch):
    real_library_store.ledger.upsert_player_profile({"equipment_access": "bodyweight_only"})
    before = _seed_program(
        real_library_store,
        {
            "Leg Day": [
                "Hack Squat (Plate-Loaded)",
                "Lying Leg Curl (Machine)",
                "Standing Calf Raise (Machine)",
            ]
        },
    )
    _scripted(monkeypatch, default_turn=COACHING_REPLY)
    state = _turn("swap hack squat for leg press")

    "".join(stream_assistant_turn(state, ledger=real_library_store.ledger, store=real_library_store))

    after = real_library_store.ledger.get_active_program()
    assert state["program_updated"] is False
    assert after.version == before.version
    assert "45° Leg Press (Plate-Loaded)" not in _day_names(after, "Leg Day")


def test_player_who_skips_chosen_exercise_does_not_get_it(real_library_store, monkeypatch):
    leg_press = _exact_entry(real_library_store, "45° Leg Press (Plate-Loaded)")
    real_library_store.ledger.upsert_player_profile(
        {
            "equipment_access": "commercial_gym",
            "skipped_exercises": [
                {"exercise_id": str(leg_press["id"]), "exercise_name": leg_press["name"]}
            ],
        }
    )
    before = _seed_program(
        real_library_store,
        {
            "Leg Day": [
                "Hack Squat (Plate-Loaded)",
                "Lying Leg Curl (Machine)",
                "Standing Calf Raise (Machine)",
            ]
        },
    )
    _scripted(monkeypatch, default_turn=COACHING_REPLY)
    state = _turn("swap hack squat for leg press")

    "".join(stream_assistant_turn(state, ledger=real_library_store.ledger, store=real_library_store))

    after = real_library_store.ledger.get_active_program()
    assert state["program_updated"] is False
    assert after.version == before.version
    assert "45° Leg Press (Plate-Loaded)" not in _day_names(after, "Leg Day")


# --- 5. Rule 1: never applied to source, set changes, or history questions ----


def test_shortcut_not_applied_to_swap_source_leg_curl(real_library_store, monkeypatch):
    before = _seed_program(
        real_library_store,
        {
            "Leg Day": [
                "Hack Squat (Plate-Loaded)",
                "Lying Leg Curl (Machine)",
                "Standing Calf Raise (Machine)",
            ]
        },
    )
    _scripted(monkeypatch, default_turn=COACHING_REPLY)
    state = _turn("swap leg curl for Romanian Deadlift (Barbell)")

    "".join(stream_assistant_turn(state, ledger=real_library_store.ledger, store=real_library_store))

    after = real_library_store.ledger.get_active_program()
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    leg_names = _day_names(after, "Leg Day")
    assert "Lying Leg Curl (Machine)" not in leg_names
    assert "Romanian Deadlift (Barbell)" in leg_names


def test_shortcut_not_applied_to_swap_source_pull_ups(real_library_store, monkeypatch):
    before = _seed_program(
        real_library_store,
        {
            "Pull Day": [
                "Wide-Grip Pull-Up",
                "Barbell Bent Over Row",
                "Biceps Curl (Dumbbell)",
            ]
        },
    )
    _scripted(monkeypatch, default_turn=COACHING_REPLY)
    state = _turn("swap pull ups for Lat Pulldown (Cable)")

    "".join(stream_assistant_turn(state, ledger=real_library_store.ledger, store=real_library_store))

    after = real_library_store.ledger.get_active_program()
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    pull_names = _day_names(after, "Pull Day")
    assert "Wide-Grip Pull-Up" not in pull_names
    assert "Lat Pulldown (Cable)" in pull_names


def test_shortcut_not_applied_to_set_change(real_library_store, monkeypatch):
    before = _seed_program(
        real_library_store,
        {
            "Leg Day": [
                "Hack Squat (Plate-Loaded)",
                "Lying Leg Curl (Machine)",
                "Standing Calf Raise (Machine)",
            ]
        },
    )
    _scripted(monkeypatch, default_turn=COACHING_REPLY)
    config = {"configurable": {"ledger": real_library_store.ledger, "store": real_library_store}}

    route = router_node(_turn("make leg curl 4 sets"), config)
    assert route["intent"] == "program_edit"

    planned = plan_chat_program_edit(
        real_library_store,
        real_library_store.ledger,
        before,
        route["intent_metadata"],
        "en",
    )
    assert planned["ok"] is True
    changed = [
        ex
        for day in planned["preview"]["days"]
        for ex in day["exercises"]
        if ex.get("changed")
    ]
    assert len(changed) == 1
    assert changed[0]["exercise_name"] == "Lying Leg Curl (Machine)"
    assert program_exercise_working_sets(changed[0]) == 4


def test_shortcut_not_applied_to_history_question(real_library_store):
    lying_curl = _exact_entry(real_library_store, "Lying Leg Curl (Machine)")
    _seed_program(
        real_library_store,
        {
            "Leg Day": [
                "Hack Squat (Plate-Loaded)",
                "Lying Leg Curl (Machine)",
                "Standing Calf Raise (Machine)",
            ]
        },
    )
    real_library_store.ledger.log_workout_session(
        session_id="sess-1089-1",
        session_date="2026-12-18",
        split_name="Leg Day",
        started_at="2026-12-18T10:00:00+00:00",
        completed_at="2026-12-18T10:45:00+00:00",
    )
    real_library_store.ledger.log_workout_set(
        set_id="set-1089-1",
        session_id="sess-1089-1",
        exercise_id=str(lying_curl["id"]),
        set_index=1,
        weight_kg=45.0,
        reps=10,
        rpe=8.0,
        is_warmup=0,
    )
    config = {"configurable": {"ledger": real_library_store.ledger, "store": real_library_store}}
    state = {
        **_turn("how did I do on leg curl last session"),
        "intent": "exercise_history",
        "intent_metadata": {"raw_query": "how did I do on leg curl last session"},
    }

    result = exercise_history_node(state, config)

    content = result["response_content"]
    assert "Lying Leg Curl (Machine)" in content
    assert "Seated Leg Curl (Machine)" not in content


# --- 6. Ruled-out shortcuts report the real reason (never generic / not-found) ---


def test_ruled_out_already_on_day_arabic_gives_reason(real_library_store, monkeypatch):
    leg_press = _exact_entry(real_library_store, "45° Leg Press (Plate-Loaded)")
    before = _seed_program(
        real_library_store,
        {
            "Leg Day": [
                "Back Squat (Barbell)",
                "45° Leg Press (Plate-Loaded)",
                "Standing Calf Raise (Machine)",
            ]
        },
    )
    _scripted(monkeypatch, default_turn=COACHING_REPLY)
    state = _turn("استبدل Back Squat (Barbell) بـ Leg Press")

    reply = "".join(
        stream_assistant_turn(state, ledger=real_library_store.ledger, store=real_library_store)
    )

    after = real_library_store.ledger.get_active_program()
    assert state["program_updated"] is False
    assert after.version == before.version
    assert "أنهي تمرين عايز تغيّره؟" not in reply
    assert "موجود فعلاً في نفس اليوم" in reply
    assert str(leg_press["id"]) not in reply


def test_ruled_out_already_on_day_english_gives_reason(real_library_store, monkeypatch):
    leg_press = _exact_entry(real_library_store, "45° Leg Press (Plate-Loaded)")
    before = _seed_program(
        real_library_store,
        {
            "Leg Day": [
                "Back Squat (Barbell)",
                "45° Leg Press (Plate-Loaded)",
                "Standing Calf Raise (Machine)",
            ]
        },
    )
    _scripted(monkeypatch, default_turn=COACHING_REPLY)
    state = _turn("swap Back Squat (Barbell) for leg press")

    reply = "".join(
        stream_assistant_turn(state, ledger=real_library_store.ledger, store=real_library_store)
    )

    after = real_library_store.ledger.get_active_program()
    assert state["program_updated"] is False
    assert after.version == before.version
    assert "already on the target day" in reply.lower()
    assert str(leg_press["id"]) not in reply


def test_ruled_out_movement_restriction_english_gives_reason(real_library_store, monkeypatch):
    leg_press = _exact_entry(real_library_store, "45° Leg Press (Plate-Loaded)")
    real_library_store.ledger.upsert_player_profile(
        {
            "equipment_access": "commercial_gym",
            "movement_restrictions": ["Knee extension"],
        }
    )
    before = _seed_program(
        real_library_store,
        {
            "Leg Day": [
                "Hack Squat (Plate-Loaded)",
                "Lying Leg Curl (Machine)",
                "Standing Calf Raise (Machine)",
            ]
        },
    )
    _scripted(monkeypatch, default_turn=COACHING_REPLY)
    state = _turn("swap hack squat for leg press")

    reply = "".join(
        stream_assistant_turn(state, ledger=real_library_store.ledger, store=real_library_store)
    )

    after = real_library_store.ledger.get_active_program()
    assert state["program_updated"] is False
    assert after.version == before.version
    assert "movement restriction" in reply.lower()
    assert str(leg_press["id"]) not in reply


def test_ruled_out_movement_restriction_arabic_gives_reason(real_library_store, monkeypatch):
    leg_press = _exact_entry(real_library_store, "45° Leg Press (Plate-Loaded)")
    real_library_store.ledger.upsert_player_profile(
        {
            "equipment_access": "commercial_gym",
            "movement_restrictions": ["Knee extension"],
        }
    )
    before = _seed_program(
        real_library_store,
        {
            "Leg Day": [
                "Hack Squat (Plate-Loaded)",
                "Lying Leg Curl (Machine)",
                "Standing Calf Raise (Machine)",
            ]
        },
    )
    _scripted(
        monkeypatch,
        [
            {
                "intent": "exercise_substitution",
                "source_exercise": "الهاك سكوات",
                "target_exercise": "ليج برس",
            }
        ],
        default_turn=COACHING_REPLY,
    )
    state = _turn("بدل الهاك سكوات بالليج برس")

    reply = "".join(
        stream_assistant_turn(state, ledger=real_library_store.ledger, store=real_library_store)
    )

    after = real_library_store.ledger.get_active_program()
    assert state["program_updated"] is False
    assert after.version == before.version
    assert "أنهي تمرين عايز تغيّره؟" not in reply
    assert "حركة ممنوعة" in reply
    assert str(leg_press["id"]) not in reply


def test_ruled_out_equipment_english_gives_reason(real_library_store, monkeypatch):
    leg_press = _exact_entry(real_library_store, "45° Leg Press (Plate-Loaded)")
    real_library_store.ledger.upsert_player_profile({"equipment_access": "bodyweight_only"})
    before = _seed_program(
        real_library_store,
        {
            "Leg Day": [
                "Hack Squat (Plate-Loaded)",
                "Lying Leg Curl (Machine)",
                "Standing Calf Raise (Machine)",
            ]
        },
    )
    _scripted(monkeypatch, default_turn=COACHING_REPLY)
    state = _turn("swap hack squat for leg press")

    reply = "".join(
        stream_assistant_turn(state, ledger=real_library_store.ledger, store=real_library_store)
    )

    after = real_library_store.ledger.get_active_program()
    assert state["program_updated"] is False
    assert after.version == before.version
    assert "equipment access" in reply.lower()
    assert "45° Leg Press (Plate-Loaded)" in reply
    assert str(leg_press["id"]) not in reply


def test_ruled_out_equipment_arabic_gives_reason(real_library_store, monkeypatch):
    leg_press = _exact_entry(real_library_store, "45° Leg Press (Plate-Loaded)")
    real_library_store.ledger.upsert_player_profile({"equipment_access": "bodyweight_only"})
    before = _seed_program(
        real_library_store,
        {
            "Leg Day": [
                "Hack Squat (Plate-Loaded)",
                "Lying Leg Curl (Machine)",
                "Standing Calf Raise (Machine)",
            ]
        },
    )
    _scripted(
        monkeypatch,
        [
            {
                "intent": "exercise_substitution",
                "source_exercise": "الهاك سكوات",
                "target_exercise": "ليج برس",
            }
        ],
        default_turn=COACHING_REPLY,
    )
    state = _turn("بدل الهاك سكوات بالليج برس")

    reply = "".join(
        stream_assistant_turn(state, ledger=real_library_store.ledger, store=real_library_store)
    )

    after = real_library_store.ledger.get_active_program()
    assert state["program_updated"] is False
    assert after.version == before.version
    assert "أنهي تمرين عايز تغيّره؟" not in reply
    assert "المعدات اللي عندك" in reply
    assert "45° Leg Press (Plate-Loaded)" in reply
    assert str(leg_press["id"]) not in reply


def test_ruled_out_skipped_exercise_english_gives_reason(real_library_store, monkeypatch):
    leg_press = _exact_entry(real_library_store, "45° Leg Press (Plate-Loaded)")
    real_library_store.ledger.upsert_player_profile(
        {
            "equipment_access": "commercial_gym",
            "skipped_exercises": [
                {"exercise_id": str(leg_press["id"]), "exercise_name": leg_press["name"]}
            ],
        }
    )
    before = _seed_program(
        real_library_store,
        {
            "Leg Day": [
                "Hack Squat (Plate-Loaded)",
                "Lying Leg Curl (Machine)",
                "Standing Calf Raise (Machine)",
            ]
        },
    )
    _scripted(monkeypatch, default_turn=COACHING_REPLY)
    state = _turn("swap hack squat for leg press")

    reply = "".join(
        stream_assistant_turn(state, ledger=real_library_store.ledger, store=real_library_store)
    )

    after = real_library_store.ledger.get_active_program()
    assert state["program_updated"] is False
    assert after.version == before.version
    assert "exercises to skip" in reply.lower()
    assert "45° Leg Press (Plate-Loaded)" in reply
    assert str(leg_press["id"]) not in reply


def test_ruled_out_skipped_exercise_arabic_gives_reason(real_library_store, monkeypatch):
    leg_press = _exact_entry(real_library_store, "45° Leg Press (Plate-Loaded)")
    real_library_store.ledger.upsert_player_profile(
        {
            "equipment_access": "commercial_gym",
            "skipped_exercises": [
                {"exercise_id": str(leg_press["id"]), "exercise_name": leg_press["name"]}
            ],
        }
    )
    before = _seed_program(
        real_library_store,
        {
            "Leg Day": [
                "Hack Squat (Plate-Loaded)",
                "Lying Leg Curl (Machine)",
                "Standing Calf Raise (Machine)",
            ]
        },
    )
    _scripted(
        monkeypatch,
        [
            {
                "intent": "exercise_substitution",
                "source_exercise": "الهاك سكوات",
                "target_exercise": "ليج برس",
            }
        ],
        default_turn=COACHING_REPLY,
    )
    state = _turn("بدل الهاك سكوات بالليج برس")

    reply = "".join(
        stream_assistant_turn(state, ledger=real_library_store.ledger, store=real_library_store)
    )

    after = real_library_store.ledger.get_active_program()
    assert state["program_updated"] is False
    assert after.version == before.version
    assert "أنهي تمرين عايز تغيّره؟" not in reply
    assert "تمارين تتجنبها" in reply
    assert "45° Leg Press (Plate-Loaded)" in reply
    assert str(leg_press["id"]) not in reply


def test_ruled_out_injury_english_gives_reason(real_library_store, monkeypatch):
    leg_press = _exact_entry(real_library_store, "45° Leg Press (Plate-Loaded)")
    injury = real_library_store.ledger.create_injury_record("knee", "Knee pain on leg press")
    real_library_store.ledger.create_exercise_clearance(
        injury_id=injury["id"],
        exercise_id=str(leg_press["id"]),
        exercise_name=leg_press["name"],
        original_wording="Doctor said no leg press.",
        verdict="not_cleared",
    )
    before = _seed_program(
        real_library_store,
        {
            "Leg Day": [
                "Hack Squat (Plate-Loaded)",
                "Lying Leg Curl (Machine)",
                "Standing Calf Raise (Machine)",
            ]
        },
    )
    _scripted(monkeypatch, default_turn=COACHING_REPLY)
    state = _turn("swap hack squat for leg press")

    reply = "".join(
        stream_assistant_turn(state, ledger=real_library_store.ledger, store=real_library_store)
    )

    after = real_library_store.ledger.get_active_program()
    assert state["program_updated"] is False
    assert after.version == before.version
    assert "injury" in reply.lower()
    assert "45° Leg Press (Plate-Loaded)" in reply
    assert str(leg_press["id"]) not in reply


def test_ruled_out_injury_arabic_gives_reason(real_library_store, monkeypatch):
    leg_press = _exact_entry(real_library_store, "45° Leg Press (Plate-Loaded)")
    injury = real_library_store.ledger.create_injury_record("knee", "Knee pain on leg press")
    real_library_store.ledger.create_exercise_clearance(
        injury_id=injury["id"],
        exercise_id=str(leg_press["id"]),
        exercise_name=leg_press["name"],
        original_wording="Doctor said no leg press.",
        verdict="not_cleared",
    )
    before = _seed_program(
        real_library_store,
        {
            "Leg Day": [
                "Hack Squat (Plate-Loaded)",
                "Lying Leg Curl (Machine)",
                "Standing Calf Raise (Machine)",
            ]
        },
    )
    _scripted(
        monkeypatch,
        [
            {
                "intent": "exercise_substitution",
                "source_exercise": "الهاك سكوات",
                "target_exercise": "ليج برس",
            }
        ],
        default_turn=COACHING_REPLY,
    )
    state = _turn("بدل الهاك سكوات بالليج برس")

    reply = "".join(
        stream_assistant_turn(state, ledger=real_library_store.ledger, store=real_library_store)
    )

    after = real_library_store.ledger.get_active_program()
    assert state["program_updated"] is False
    assert after.version == before.version
    assert "أنهي تمرين عايز تغيّره؟" not in reply
    assert "الإصابة" in reply
    assert "الدكتور" in reply
    assert "45° Leg Press (Plate-Loaded)" in reply
    assert str(leg_press["id"]) not in reply


def test_ruled_out_shortcut_keeps_choice_buttons_when_other_exercises_fit_english(
    real_library_store, monkeypatch
):
    seated_curl = _exact_entry(real_library_store, "Seated Leg Curl (Machine)")
    before = _seed_program(
        real_library_store,
        {
            "Leg Day": [
                "Romanian Deadlift (Barbell)",
                "Seated Leg Curl (Machine)",
                "Standing Calf Raise (Machine)",
            ]
        },
    )
    _scripted(monkeypatch, default_turn=COACHING_REPLY)
    state = _turn("swap Romanian Deadlift (Barbell) for leg curl")

    reply = "".join(
        stream_assistant_turn(state, ledger=real_library_store.ledger, store=real_library_store)
    )

    after = real_library_store.ledger.get_active_program()
    actions = state.get("reply_actions") or []
    assert state["program_updated"] is False
    assert after.version == before.version
    assert 2 <= len(actions) <= 3
    labels = {action["label_en"] for action in actions}
    assert "Seated Leg Curl (Machine)" not in labels
    assert "Lying Leg Curl (Machine)" in labels
    assert str(seated_curl["id"]) not in reply


def test_ruled_out_shortcut_keeps_choice_buttons_when_other_exercises_fit_arabic(
    real_library_store, monkeypatch
):
    seated_curl = _exact_entry(real_library_store, "Seated Leg Curl (Machine)")
    before = _seed_program(
        real_library_store,
        {
            "Leg Day": [
                "Romanian Deadlift (Barbell)",
                "Seated Leg Curl (Machine)",
                "Standing Calf Raise (Machine)",
            ]
        },
    )
    _scripted(monkeypatch, default_turn=COACHING_REPLY)
    state = _turn("استبدل Romanian Deadlift (Barbell) بـ leg curl")

    reply = "".join(
        stream_assistant_turn(state, ledger=real_library_store.ledger, store=real_library_store)
    )

    after = real_library_store.ledger.get_active_program()
    actions = state.get("reply_actions") or []
    assert state["program_updated"] is False
    assert after.version == before.version
    assert "أنهي تمرين عايز تغيّره؟" not in reply
    assert 2 <= len(actions) <= 3
    labels = {action["label_en"] for action in actions}
    assert "Seated Leg Curl (Machine)" not in labels
    assert "Lying Leg Curl (Machine)" in labels
    assert str(seated_curl["id"]) not in reply


def test_every_substitution_error_code_matches_player_language():
    import re

    from agent.assistant_graph import (
        ARABIC_SWAP_CLARIFICATION_RESPONSE,
        _SUBSTITUTION_ERRORS_AR,
        _SUBSTITUTION_FALLBACK_AR,
        _substitution_error_message,
    )
    from service.program_substitution import SUBSTITUTION_ERRORS, SubstitutionErrorCode

    arabic_re = re.compile(r"[\u0600-\u06FF]")
    latin_re = re.compile(r"[A-Za-z]")
    sample_name = "45° Leg Press (Plate-Loaded)"

    assert set(_SUBSTITUTION_ERRORS_AR) == set(SubstitutionErrorCode)

    for code in SubstitutionErrorCode:
        payload = {"ok": False, "code": code, "error": SUBSTITUTION_ERRORS[code]}

        ar_reply = _substitution_error_message(payload, target_name=sample_name, language="ar")
        assert ar_reply != _SUBSTITUTION_FALLBACK_AR, f"{code} fell back to generic Arabic"
        assert arabic_re.search(ar_reply), f"{code} Arabic reply lacks Arabic letters: {ar_reply!r}"
        assert not latin_re.search(ar_reply.replace(sample_name, "")), (
            f"{code} Arabic reply contains English text: {ar_reply!r}"
        )

        en_reply = _substitution_error_message(payload, target_name=sample_name, language="en")
        assert en_reply
        assert not arabic_re.search(en_reply), f"{code} English reply contains Arabic: {en_reply!r}"

    unknown_ar = _substitution_error_message({"ok": False, "code": "unknown_code", "error": "English error"}, language="ar")
    assert arabic_re.search(unknown_ar)
    assert not latin_re.search(unknown_ar)

    unknown_en = _substitution_error_message({"ok": False, "code": "unknown_code", "error": ""}, language="en")
    assert unknown_en
    assert unknown_en != ARABIC_SWAP_CLARIFICATION_RESPONSE
    assert not arabic_re.search(unknown_en)
