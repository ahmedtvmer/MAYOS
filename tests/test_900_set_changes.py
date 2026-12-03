"""Issue #900: set-count changes in chat go through the program edit preview.

Absolute and relative set-count wording, in English and Egyptian Arabic, is
detected in code before any model classifier and planned through the existing
program edit preview; confirming saves one new version, declining saves none.
The classifier stays scripted; no test calls a model.
"""

import pytest
from types import SimpleNamespace

from langchain_core.messages import HumanMessage

from agent.ProgramState import (
    PersistedProgramDaySchema,
    PersistedProgramExerciseSchema,
    PersistedProgramSchema,
    program_exercise_working_sets,
)
from service.chat_program_edit import plan_chat_program_edit, resolve_chat_program_edit
from agent.assistant_graph import router_node
from tests.fakes.chat_model import ScriptedChatModel

ACCOUNT_ID = "00000000-0000-4000-8000-000000000001"
COACHING_REPLY = "خد راحة كفاية حسب إحساسك، وخلّي مجهودك مناسب لحالتك."

# Catalog rows with exact display names: the fixtures name Seated Row (Cable)
# and Cable Lat Pulldown; Chest Fly stays out of every seeded program.
FIXTURE_EXERCISES = (
    ("900-seated-row", "Seated Row (Cable)", "back", "lats", "cable"),
    ("900-lat-pulldown", "Cable Lat Pulldown", "back", "lats", "cable"),
    ("900-chest-fly", "Chest Fly", "chest", "pectorals", "cable"),
    ("900-incline-press", "Incline Dumbbell Press", "chest", "pectorals", "dumbbell"),
)
FIXTURE_IDS = {name: exercise_id for exercise_id, name, *_ in FIXTURE_EXERCISES}


@pytest.fixture
def program_store(fresh_store):
    with fresh_store.catalog_locked() as conn:
        for exercise_id, name, body_part, muscle, equipment in FIXTURE_EXERCISES:
            conn.execute(
                "INSERT INTO exercises (id, name, body_part, target_muscle, equipment) "
                "VALUES (?, ?, ?, ?, ?)",
                (exercise_id, name, body_part, muscle, equipment),
            )
            conn.execute(
                "INSERT INTO exercise_display_names (exercise_id, display_name, is_reviewed) "
                "VALUES (?, ?, 1)",
                (exercise_id, name),
            )
        conn.commit()
    return fresh_store


def _exercise_id(store, name):
    if name in FIXTURE_IDS:
        return FIXTURE_IDS[name]
    match = store.find_exercises_by_name(name, limit=1)
    assert match, f"{name} is missing from the catalog"
    return str(match[0]["id"])


def _seed_program(store, day_map):
    ledger = store.ledger
    days = [
        PersistedProgramDaySchema(
            day_name=day_name,
            day_order=day_order,
            exercises=[
                PersistedProgramExerciseSchema(
                    exercise_id=_exercise_id(store, name),
                    exercise_name=name,
                    target_sets=sets,
                    target_reps_min=8,
                    target_reps_max=12,
                )
                for name, sets in entries
            ],
        )
        for day_order, (day_name, entries) in enumerate(day_map.items(), start=1)
    ]
    ledger.save_training_program(PersistedProgramSchema(
        program_name="Issue 900 program", split_type="Full Body",
        weekly_frequency=len(days), days=days).model_dump())
    return ledger.get_active_program()


def _turn(message):
    return {
        "messages": [HumanMessage(content=message)],
        "trainee_id": "issue-900",
        "player_account_id": None,
        "coach_tone": "Direct",
        "custom_instructions": "",
        "telemetry_context": "",
        "intent": None,
        "intent_metadata": {},
        "program_updated": False,
        "response_content": None,
    }


def _config(store):
    return {"configurable": {"ledger": store.ledger, "store": store}}


def _scripted(monkeypatch, turns=(), **kwargs):
    model = ScriptedChatModel(turns, **kwargs)
    monkeypatch.setattr("agent.assistant_graph.llm", model)
    return model


# --- Routing -----------------------------------------------------------------


SET_CHANGE_WORDINGS = [
    "4 sets of lat pulldown",
    "make lat pulldown 4 sets",
    "set lat pulldown to 4 sets",
    "change lat pulldown to 4 sets",
    "lat pulldown 4 sets",
    "put 4 sets on lat pulldown",
    "add a set to lat pulldown",
    "one more set of lat pulldown",
    "remove a set from lat pulldown",
    "one less set of lat pulldown",
    "خلي السيتد رو ٤ مجموعات",
    "خلي اللات بول داون 4 سيتات",
    "خليه السيتد رو 3 sets",
    "نزل اللات بول داون لـ 2 مجموعات",
    "خلي اللات بول داون تلات مجموعات",
    "زود مجموعة في اللات بول داون",
    "زود سيت على السيتد رو",
    "قلل مجموعة من اللات بول داون",
    "نقص سيت من اللات بول داون",
]


@pytest.mark.parametrize("message", SET_CHANGE_WORDINGS)
def test_set_change_wordings_route_to_program_edit(program_store, monkeypatch, message):
    _seed_program(program_store, {"Pull Day": [("Cable Lat Pulldown", 3), ("Seated Row (Cable)", 3)]})
    _scripted(monkeypatch, default_turn=COACHING_REPLY)  # never reached

    route = router_node(_turn(message), _config(program_store))

    assert route["intent"] == "program_edit"


@pytest.mark.parametrize("message", [
    "how many sets of lat pulldown?",
    "should I do 4 sets of lat pulldown?",
    "كام مجموعة في اللات بول داون؟",
    "عملت 4 مجموعات",
])
def test_questions_and_past_tense_do_not_route_to_program_edit(
    program_store, monkeypatch, message
):
    _seed_program(program_store, {"Pull Day": [("Cable Lat Pulldown", 3), ("Seated Row (Cable)", 3)]})
    _scripted(monkeypatch, [{"intent": "coaching_qa"}], default_turn=COACHING_REPLY)

    route = router_node(_turn(message), _config(program_store))

    assert route["intent"] != "program_edit"


# --- Planning ----------------------------------------------------------------


def test_absolute_set_change_updates_both_days_and_only_that_exercise(program_store):
    db = program_store
    ledger = db.ledger
    _seed_program(db, {
        "Pull A": [("Cable Lat Pulldown", 3), ("Seated Row (Cable)", 3)],
        "Pull B": [("Cable Lat Pulldown", 3), ("Incline Dumbbell Press", 3)],
    })

    planned = plan_chat_program_edit(db, ledger, ACCOUNT_ID, "make lat pulldown 4 sets")

    assert "proposal" in planned, planned
    by_day = {day["day_name"]: {item["exercise_id"]: item["target_sets"]
                                for item in day["exercises"]}
              for day in planned["proposal"]["days"]}
    pulldown = FIXTURE_IDS["Cable Lat Pulldown"]
    assert sorted(by_day) == ["Pull A", "Pull B"]
    assert all(items[pulldown] == 4 for items in by_day.values())
    assert by_day["Pull A"][FIXTURE_IDS["Seated Row (Cable)"]] == 3
    assert by_day["Pull B"][FIXTURE_IDS["Incline Dumbbell Press"]] == 3
    flags = {(day["day_name"], item["name"]): item["requested_edit"]
             for day in planned["proposal"]["preview_days"] for item in day["exercises"]}
    assert flags[("Pull A", "Cable Lat Pulldown")]
    assert flags[("Pull B", "Cable Lat Pulldown")]
    assert not flags[("Pull A", "Seated Row (Cable)")]


def test_named_day_set_change_changes_only_that_day(program_store):
    db = program_store
    ledger = db.ledger
    _seed_program(db, {
        "Pull Day": [("Cable Lat Pulldown", 3)],
        "Leg Day": [("Cable Lat Pulldown", 3), ("Seated Row (Cable)", 3)],
    })

    planned = plan_chat_program_edit(db, ledger, ACCOUNT_ID, "make lat pulldown 4 sets on pull day")

    assert "proposal" in planned, planned
    assert [day["day_name"] for day in planned["proposal"]["days"]] == ["Pull Day"]
    assert planned["proposal"]["days"][0]["exercises"][0]["target_sets"] == 4


def test_arabic_named_day_set_change_changes_only_that_day(program_store):
    db = program_store
    ledger = db.ledger
    _seed_program(db, {
        "Pull Day": [("Seated Row (Cable)", 3)],
        "Leg Day": [("Seated Row (Cable)", 3)],
    })

    planned = plan_chat_program_edit(db, ledger, ACCOUNT_ID,
                                     "خلي السيتد رو ٤ مجموعات في يوم البول")

    assert "proposal" in planned, planned
    assert [day["day_name"] for day in planned["proposal"]["days"]] == ["Pull Day"]
    assert planned["proposal"]["days"][0]["exercises"][0]["target_sets"] == 4


@pytest.mark.parametrize(("query", "expected_sets"), [
    ("add a set to lat pulldown", 4),
    ("one more set of lat pulldown", 4),
    ("remove a set from lat pulldown", 2),
    ("one less set of lat pulldown", 2),
])
def test_relative_set_changes_move_one_set(program_store, query, expected_sets):
    db = program_store
    ledger = db.ledger
    _seed_program(db, {"Pull Day": [("Cable Lat Pulldown", 3)]})

    planned = plan_chat_program_edit(db, ledger, ACCOUNT_ID, query)

    assert "proposal" in planned, planned
    assert planned["proposal"]["days"][0]["exercises"][0]["target_sets"] == expected_sets


def test_minus_one_at_one_set_gets_the_fixed_reply_without_a_preview(program_store):
    db = program_store
    ledger = db.ledger
    _seed_program(db, {"Pull Day": [("Cable Lat Pulldown", 1)]})
    before = ledger.get_active_program().version

    planned = plan_chat_program_edit(db, ledger, ACCOUNT_ID, "remove a set from lat pulldown")

    assert planned["error"] == "set_change_already", planned
    assert "1 set" in planned["message"]
    assert ledger.get_active_program().version == before
    assert ledger.get_pending_chat_program_edit() is None


def test_eleven_sets_is_rejected_without_a_preview(program_store):
    db = program_store
    ledger = db.ledger
    _seed_program(db, {"Pull Day": [("Cable Lat Pulldown", 3)]})
    before = ledger.get_active_program().version

    planned = plan_chat_program_edit(db, ledger, ACCOUNT_ID, "make lat pulldown 11 sets")

    assert planned["error"] == "set_change_out_of_range", planned
    assert "10" in planned["message"]
    assert ledger.get_active_program().version == before
    assert ledger.get_pending_chat_program_edit() is None


@pytest.mark.parametrize(("query", "as_written"), [
    ("make chest fly 4 sets", "chest fly"),
    ("make Chest Fly 4 sets", "Chest Fly"),
])
def test_exercise_not_in_program_gets_the_closest_exercises_reply(program_store, query, as_written):
    db = program_store
    ledger = db.ledger
    _seed_program(db, {"Pull Day": [("Cable Lat Pulldown", 3), ("Seated Row (Cable)", 3)]})
    before = ledger.get_active_program().version

    planned = plan_chat_program_edit(db, ledger, ACCOUNT_ID, query)

    assert planned["error"] == "set_change_not_in_program", planned
    # The reply names the exercise the way the Player wrote it.
    assert f"{as_written} isn't in your program." in planned["message"]
    assert "Which one did you mean?" in planned["message"]
    assert any(name in planned["message"]
               for name in ("Cable Lat Pulldown", "Seated Row (Cable)"))
    assert ledger.get_active_program().version == before


def test_arabic_exercise_not_in_program_gets_the_closest_reply(program_store):
    db = program_store
    ledger = db.ledger
    _seed_program(db, {"Pull Day": [("Cable Lat Pulldown", 3), ("Seated Row (Cable)", 3)]})

    planned = plan_chat_program_edit(db, ledger, ACCOUNT_ID, "خلي البنش ٤ مجموعات")

    assert planned["error"] == "set_change_not_in_program", planned
    assert "مش موجود في برنامجك" in planned["message"]
    assert "تقصد أنهي واحد؟" in planned["message"]


@pytest.mark.parametrize(("query", "expected_sets"), [
    ("خلي السيتد رو ٤ مجموعات", 4),
    ("خلي السيتد رو تلات مجموعات", 3),
    ("نزل السيتد رو لـ 2 مجموعات", 2),
    ("خليه السيتد رو 3 sets", 3),
])
def test_egyptian_arabic_absolute_set_counts(program_store, query, expected_sets):
    db = program_store
    ledger = db.ledger
    # 5 sets to start, so every requested count is a real change.
    _seed_program(db, {"Pull A": [("Seated Row (Cable)", 5)], "Pull B": [("Seated Row (Cable)", 5)]})

    planned = plan_chat_program_edit(db, ledger, ACCOUNT_ID, query)

    assert "proposal" in planned, planned
    by_day = {day["day_name"]: {item["exercise_id"]: item["target_sets"]
                                for item in day["exercises"]}
              for day in planned["proposal"]["days"]}
    seated = FIXTURE_IDS["Seated Row (Cable)"]
    assert sorted(by_day) == ["Pull A", "Pull B"]
    assert all(items[seated] == expected_sets for items in by_day.values())


@pytest.mark.parametrize(("query", "expected_sets"), [
    ("زود مجموعة في اللات بول داون", 4),
    ("زود سيت على اللات بول داون", 4),
    ("قلل مجموعة من اللات بول داون", 2),
    ("نقص سيت من اللات بول داون", 2),
])
def test_egyptian_arabic_relative_set_changes(program_store, query, expected_sets):
    db = program_store
    ledger = db.ledger
    _seed_program(db, {"Pull Day": [("Cable Lat Pulldown", 3)]})

    planned = plan_chat_program_edit(db, ledger, ACCOUNT_ID, query)

    assert "proposal" in planned, planned
    assert planned["proposal"]["days"][0]["exercises"][0]["target_sets"] == expected_sets


# --- Confirm / decline --------------------------------------------------------


def test_confirm_saves_new_set_counts_and_declining_saves_nothing(program_store):
    db = program_store
    ledger = db.ledger
    _seed_program(db, {
        "Pull A": [("Seated Row (Cable)", 3), ("Cable Lat Pulldown", 3)],
        "Pull B": [("Seated Row (Cable)", 3)],
    })
    planned = plan_chat_program_edit(db, ledger, ACCOUNT_ID, "خلي السيتد رو ٤ مجموعات")
    assert "proposal" in planned, planned
    before = ledger.get_active_program().version
    offer = "Program edit preview. Confirm or cancel."

    declined_id = ledger.set_pending_chat_program_edit(planned["proposal"], offer)
    declined = resolve_chat_program_edit(db, ledger, ACCOUNT_ID, declined_id, confirm=False)
    assert declined.get("cancelled") is True, declined
    assert ledger.get_active_program().version == before

    confirmed_id = ledger.set_pending_chat_program_edit(planned["proposal"], offer)
    saved = resolve_chat_program_edit(db, ledger, ACCOUNT_ID, confirmed_id, confirm=True)
    assert "error" not in saved, saved
    assert saved.get("changed") is True
    active = ledger.get_active_program()
    assert active.version == before + 1
    for day in active.days:
        for item in day.exercises:
            if str(item.exercise_id) == FIXTURE_IDS["Seated Row (Cable)"]:
                assert program_exercise_working_sets(item) == 4
            else:
                assert program_exercise_working_sets(item) == 3


# --- Existing flows -----------------------------------------------------------


def test_legacy_leg_days_set_change_still_previews_unchanged(program_store):
    db = program_store
    ledger = db.ledger
    squat = db.find_exercises_by_name("barbell squat", limit=1)[0]
    day = PersistedProgramDaySchema(day_name="Leg A", day_order=1, exercises=[
        PersistedProgramExerciseSchema(exercise_id=str(squat["id"]), exercise_name=squat["name"],
            target_sets=3, target_reps_min=8, target_reps_max=12)])
    ledger.save_training_program(PersistedProgramSchema(program_name="Plan", split_type="Lower",
        weekly_frequency=1, days=[day]).model_dump())

    planned = plan_chat_program_edit(db, ledger, ACCOUNT_ID,
                                     "change barbell squat to 4 sets on leg days")

    assert "proposal" in planned, planned
    assert planned["proposal"]["days"][0]["exercises"] == [
        {"source_index": 0, "exercise_id": str(squat["id"]), "target_sets": 4}
    ]


def test_coach_controlled_set_change_gets_the_refusal():
    from agent.assistant_graph import program_edit_chat_node

    program = PersistedProgramSchema(program_name="Plan", split_type="Upper Lower",
        weekly_frequency=1, created_at="2026-10-27T00:00:00+00:00",
        published_by_coach_account_id="coach",
        days=[PersistedProgramDaySchema(day_name="Pull Day", day_order=1, exercises=[
            PersistedProgramExerciseSchema(exercise_id="900-seated-row",
                exercise_name="Seated Row (Cable)", target_sets=3,
                target_reps_min=8, target_reps_max=12)])])
    ledger = SimpleNamespace(get_active_program=lambda: program)
    store = SimpleNamespace(
        get_active_assignment_for_player=lambda _account: {
            "coach_account_id": "coach", "started_at": "2026-10-26T00:00:00+00:00"
        }
    )
    state = {"messages": [HumanMessage(content="make lat pulldown 4 sets")],
        "player_account_id": ACCOUNT_ID, "display_language": "en", "intent_metadata": {}}

    result = program_edit_chat_node(state, {"configurable": {"ledger": ledger, "store": store}})

    assert result["program_updated"] is False
    assert result["response_content"] == (
        "Your assigned coach controls your program. "
        "You can review and send a request to your coach."
    )
