"""Issue #808: weekly program-volume routing and swap source resolution.

Three staging failures: a weekly sets/volume question about the program was
answered as exercise history, a partial exercise name («ال crunch») failed to
match Kneeling Crunch, and a source that is not on the program got the generic
which-exercise question. The classifier stays scripted; no test calls a model.
"""

import pytest
from types import SimpleNamespace

from langchain_core.messages import HumanMessage

import agent.assistant_graph as assistant_graph
from agent.assistant_graph import router_node, stream_assistant_turn
from agent.exercise_match import resolve_program_exercise_by_whole_words
from agent.ProgramState import GeneratedProgramSchema, ProgramDaySchema, ProgramExerciseSchema
from tests.fakes.chat_model import ScriptedChatModel

ARABIC_SWAP_CLARIFICATION = "أنهي تمرين عايز تغيّره؟"
COACHING_REPLY = "خد راحة كفاية حسب إحساسك، وخلّي مجهودك مناسب لحالتك."

# Catalog rows inserted with exact display names: the swap fixtures name
# Kneeling Crunch on a leg day, Incline Dumbbell Press and Chest Fly, and no
# plain Bench Press.
FIXTURE_EXERCISES = (
    ("808-kneeling-crunch", "Kneeling Crunch", "waist", "abs", "body weight"),
    ("808-crunch-floor", "Crunch Floor", "waist", "abs", "body weight"),
    ("808-plank", "Plank", "waist", "abs", "body weight"),
    ("808-chest-fly", "Chest Fly", "chest", "pectorals", "cable"),
    ("808-incline-db-press", "Incline Dumbbell Press", "chest", "pectorals", "dumbbell"),
    ("808-dumbbell-press", "Dumbbell Press", "chest", "pectorals", "dumbbell"),
    ("808-shoulder-press", "Shoulder Press (Dumbbell)", "shoulders", "delts", "dumbbell"),
    ("808-incline-press-machine", "Incline Press (Machine)", "chest", "pectorals", "leverage machine"),
    ("808-flat-press-machine", "Flat Press (Machine)", "chest", "pectorals", "leverage machine"),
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


def _exercise_slot(store, name):
    entry = (
        store.get_exercise_library_entry(FIXTURE_IDS[name])
        if name in FIXTURE_IDS else None
    )
    if entry is None:
        matches = store.find_exercises_by_name(name, limit=1)
        assert matches, f"{name} is missing from the catalog"
        entry = store.get_exercise_library_entry(str(matches[0]["id"]))
    assert entry is not None, f"{name} has no library entry"
    return ProgramExerciseSchema(
        exercise_id=str(entry["id"]),
        exercise_name=entry["name"],
        target_reps_min=6,
        target_reps_max=10,
    )


def _seed_program(store, day_exercise_names):
    ledger = store.ledger
    ledger.upsert_player_profile({"weekly_frequency": 3, "equipment_access": "Commercial gym"})
    days = [
        ProgramDaySchema(
            day_name=day_name,
            day_order=day_order,
            exercises=[_exercise_slot(store, name) for name in names],
        )
        for day_order, (day_name, names) in enumerate(day_exercise_names.items(), start=1)
    ]
    program = GeneratedProgramSchema(
        program_name="Issue 808 program",
        split_type="Full Body",
        weekly_frequency=3,
        days=days,
    )
    ledger.save_training_program(program.model_dump())
    return ledger.get_active_program()


def _turn(message):
    return {
        "messages": [HumanMessage(content=message)],
        "trainee_id": "issue-808",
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


# --- 1. Weekly program sets/volume is coaching, not history ------------------


def test_issue_808_weekly_program_volume_pattern():
    assert assistant_graph._is_weekly_program_volume_question(
        "البرنامج بتاعي فيه كام set في الأسبوع؟"
    )
    assert assistant_graph._is_weekly_program_volume_question(
        "كم مجموعة في برنامجي أسبوعيًا؟"
    )
    assert assistant_graph._is_weekly_program_volume_question(
        "how many sets a week is my program?"
    )
    # «خامس» must not read as the «امس» past marker (anchored pattern).
    assert assistant_graph._is_weekly_program_volume_question(
        "اليوم الخامس في البرنامج فيه كام set؟"
    )
    # Past-session phrasing stays out even with a sets word.
    assert not assistant_graph._is_weekly_program_volume_question(
        "آخر مرة عملت كام set في البنش؟"
    )
    assert not assistant_graph._is_weekly_program_volume_question(
        "how many sets did I do on bench last time?"
    )
    assert not assistant_graph._is_weekly_program_volume_question(
        "بدل ال crunch بال plank"
    )


@pytest.mark.parametrize(
    "message",
    [
        "البرنامج بتاعي فيه كام set في الأسبوع؟",
        "كم مجموعة في برنامجي أسبوعيًا؟",
        "how many sets a week is my program?",
    ],
    ids=["egyptian", "msa", "english"],
)
def test_issue_808_weekly_program_sets_question_is_coaching_qa(
    program_store, monkeypatch, message
):
    _seed_program(
        program_store,
        {
            "Leg Day": ["Kneeling Crunch", "barbell squat", "leg press"],
            "Chest Day": ["Incline Dumbbell Press", "Chest Fly", "barbell row"],
        },
    )
    # The staging failure: the classifier called the message exercise_history.
    _scripted(monkeypatch, [{"intent": "exercise_history"}])
    state = _turn(message)

    route = router_node(state, _config(program_store))

    assert route["intent"] == "coaching_qa"


@pytest.mark.parametrize(
    ("message", "classification"),
    [
        (
            "آخر مرة عملت كام set في البنش؟",
            {"intent": "exercise_history", "history_exercise": "Bench Press"},
        ),
    ],
    ids=["arabic"],
)
def test_issue_808_past_session_sets_question_stays_history(
    program_store, monkeypatch, message, classification
):
    _seed_program(
        program_store,
        {
            "Leg Day": ["Kneeling Crunch", "barbell squat", "leg press"],
            "Chest Day": ["Incline Dumbbell Press", "Chest Fly", "barbell row"],
        },
    )
    _scripted(monkeypatch, [classification])

    route = assistant_graph._classify_arabic_intent(message, _config(program_store))

    assert route["intent"] == "exercise_history"
    assert route["intent_metadata"]["arabic_history"] is True


def test_issue_808_arabic_last_session_sets_question_routes_as_history(
    program_store, monkeypatch
):
    _seed_program(
        program_store,
        {
            "Leg Day": ["Kneeling Crunch", "barbell squat", "leg press"],
            "Chest Day": ["Incline Dumbbell Press", "Chest Fly", "barbell row"],
        },
    )
    _scripted(monkeypatch, [])
    state = _turn("آخر مرة عملت كام set في البنش؟")

    route = router_node(state, _config(program_store))

    assert route["intent"] == "exercise_history"
    assert route["intent_metadata"]["arabic_history"] is True


def test_issue_808_english_last_session_sets_question_routes_as_history(
    program_store, monkeypatch
):
    _seed_program(
        program_store,
        {
            "Leg Day": ["Kneeling Crunch", "barbell squat", "leg press"],
            "Chest Day": ["Incline Dumbbell Press", "Chest Fly", "barbell row"],
        },
    )
    _scripted(monkeypatch, [])
    state = _turn("how many sets did I do on bench last session?")

    route = router_node(state, _config(program_store))

    assert route["intent"] == "exercise_history"


# --- 2. A partial exercise name matches one program exercise -----------------


@pytest.mark.parametrize(
    ("message", "classification"),
    [
        (
            "بدل ال crunch بال plank",
            {
                "intent": "exercise_substitution",
                "source_exercise": "ال crunch",
                "target_exercise": "Plank",
            },
        ),
        (
            "استبدل الكرنش بالبلانك",
            {
                "intent": "exercise_substitution",
                "source_exercise": "Kneeling Crunch",
                "target_exercise": "Plank",
            },
        ),
        ("swap the crunch for plank", None),
    ],
    ids=["egyptian-partial", "msa", "english-partial"],
)
def test_issue_808_partial_source_name_swaps_the_single_program_match(
    program_store, monkeypatch, message, classification
):
    before = _seed_program(
        program_store,
        {
            "Leg Day": ["Kneeling Crunch", "barbell squat", "leg press"],
            "Chest Day": ["Incline Dumbbell Press", "Chest Fly", "barbell row"],
        },
    )
    if classification is None:
        # English "swap ... for ..." routes without the classifier.
        _scripted(monkeypatch)
    else:
        _scripted(monkeypatch, [classification], default_turn=COACHING_REPLY)
    state = _turn(message)

    "".join(stream_assistant_turn(state, ledger=program_store.ledger, store=program_store))

    after = program_store.ledger.get_active_program()
    leg_names = [exercise.exercise_name for exercise in after.days[0].exercises]
    assert state["intent"] == "exercise_substitution"
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    assert "Plank" in leg_names
    assert "Kneeling Crunch" not in leg_names


def test_issue_808_same_exercise_on_two_days_is_one_source(program_store, monkeypatch):
    # Staging 2026-11-24: Kneeling Crunch on Lower and Legs read as ambiguous and
    # got the generic which-exercise question. The whole-word rule places the
    # source, and the owner decision (2026-11-24) swaps it on every day that
    # holds it while naming both days in the reply.
    before = _seed_program(
        program_store,
        {
            "Lower": ["Kneeling Crunch", "barbell squat", "leg press"],
            "Chest Day": ["Incline Dumbbell Press", "Chest Fly", "barbell row"],
            "Legs": ["leg press", "barbell squat", "Kneeling Crunch"],
        },
    )
    _scripted(
        monkeypatch,
        [{
            "intent": "exercise_substitution",
            "source_exercise": "Kneeling Crunch",
            "target_exercise": "Plank",
            "target_day": "",
        }],
        default_turn=COACHING_REPLY,
    )
    state = _turn("بدل ال crunch بال plank")

    response = "".join(
        stream_assistant_turn(state, ledger=program_store.ledger, store=program_store)
    )

    after = program_store.ledger.get_active_program()
    lower_names = [exercise.exercise_name for exercise in after.days[0].exercises]
    legs_names = [exercise.exercise_name for exercise in after.days[2].exercises]
    assert state["intent"] == "exercise_substitution"
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    assert "Plank" in lower_names and "Kneeling Crunch" not in lower_names
    assert "Plank" in legs_names and "Kneeling Crunch" not in legs_names
    assert "تمام، بدّلت التمرين في يوم Lower ويوم Legs." in response


@pytest.mark.parametrize(
    ("message", "reply_prefix"),
    [
        ("بدل ال crunch بال plank", "هل تقصد **Kneeling Crunch** أو **Crunch Floor**؟"),
        ("swap the crunch for plank", "Did you mean **Kneeling Crunch** or **Crunch Floor**?"),
    ],
    ids=["arabic", "english"],
)
def test_issue_808_partial_source_with_two_program_matches_asks_with_the_list(
    program_store, monkeypatch, message, reply_prefix
):
    before = _seed_program(
        program_store,
        {
            "Leg Day": ["Kneeling Crunch", "Crunch Floor", "leg press"],
            "Chest Day": ["Incline Dumbbell Press", "Chest Fly", "barbell row"],
        },
    )
    _scripted(
        monkeypatch,
        (
            []
            if message.startswith("swap")
            else [{
                "intent": "exercise_substitution",
                "source_exercise": "ال crunch",
                "target_exercise": "Plank",
            }]
        ),
        default_turn=COACHING_REPLY,
    )
    state = _turn(message)

    response = "".join(
        stream_assistant_turn(state, ledger=program_store.ledger, store=program_store)
    )

    assert response == reply_prefix
    assert state["program_updated"] is False
    after = program_store.ledger.get_active_program()
    assert after.version == before.version


def test_issue_808_whole_word_rule_ignores_four_or_more_matches():
    def exercise(exercise_id, name):
        return SimpleNamespace(exercise_id=exercise_id, exercise_name=name)

    days = [
        SimpleNamespace(exercises=[exercise(f"crunch-{index}", f"Crunch Variant {index}")])
        for index in range(4)
    ]

    resolved = resolve_program_exercise_by_whole_words(days, "crunch")

    assert resolved.source is None
    assert resolved.candidates == ()


# --- 3. A source that is not on the program gets a specific answer -----------


@pytest.mark.parametrize(
    "message",
    [
        "تمام بس بدل Bench Press بـ Dumbbell Bench Press",
        "استبدل Bench Press بـ Dumbbell Bench Press",
    ],
    ids=["egyptian", "msa"],
)
def test_issue_808_source_not_in_program_names_the_closest_exercises(
    program_store, monkeypatch, message
):
    before = _seed_program(
        program_store,
        {
            "Leg Day": ["Kneeling Crunch", "barbell squat", "seated leg curl"],
            "Chest Day": ["Chest Fly", "Pec Deck (Machine)", "barbell row"],
        },
    )
    _scripted(monkeypatch)
    state = _turn(message)

    response = "".join(
        stream_assistant_turn(state, ledger=program_store.ledger, store=program_store)
    )

    assert state["intent"] == "arabic_swap_clarification"
    assert state["intent_metadata"]["clarification_kind"] == "source_not_in_program"
    assert state["intent_metadata"]["requested_source"] == "Bench Press"
    closest = state["intent_metadata"]["closest_exercises"]
    assert 1 <= len(closest) <= 3
    assert "Chest Fly" in closest
    assert response.startswith("Bench Press مش موجود في برنامجك. الأقرب: ")
    assert response.endswith("تقصد أنهي واحد؟")
    assert "Chest Fly" in response
    assert state["program_updated"] is False
    after = program_store.ledger.get_active_program()
    assert after.version == before.version


def test_issue_808_english_source_not_in_program_keeps_the_routine_reply(
    program_store, monkeypatch
):
    before = _seed_program(
        program_store,
        {
            "Leg Day": ["Kneeling Crunch", "barbell squat", "seated leg curl"],
            "Chest Day": ["Chest Fly", "Pec Deck (Machine)", "barbell row"],
        },
    )
    _scripted(monkeypatch)
    state = _turn("swap Bench Press for Dumbbell Bench Press")

    response = "".join(
        stream_assistant_turn(state, ledger=program_store.ledger, store=program_store)
    )

    assert state["intent"] == "exercise_substitution"
    assert "Could not identify" in response
    assert "bench press" in response.lower()
    assert state["program_updated"] is False
    after = program_store.ledger.get_active_program()
    assert after.version == before.version


def test_issue_808_bench_press_source_still_resolves_to_the_program_press_slot(
    program_store, monkeypatch
):
    # The unchanged similarity rule: the press slot is the clear best match for
    # "Bench Press", so the staging swap still applies when the program has one.
    before = _seed_program(
        program_store,
        {
            "Leg Day": ["Kneeling Crunch", "barbell squat", "leg press"],
            "Chest Day": ["Incline Dumbbell Press", "Chest Fly", "barbell row"],
        },
    )
    _scripted(monkeypatch)
    state = _turn("تمام بس بدل Bench Press بـ Dumbbell Bench Press")

    "".join(stream_assistant_turn(state, ledger=program_store.ledger, store=program_store))

    after = program_store.ledger.get_active_program()
    chest_names = [exercise.exercise_name for exercise in after.days[1].exercises]
    assert state["intent"] == "exercise_substitution"
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    assert "Bench Press (Dumbbell)" in chest_names
    assert "Incline Dumbbell Press" not in chest_names


@pytest.mark.parametrize(
    "message",
    [
        "تمام بس بدل Bench Press بـ Dumbbell Bench Press",
        "استبدل Bench Press بـ Dumbbell Bench Press",
    ],
    ids=["egyptian", "msa"],
)
def test_issue_808_tied_press_sources_name_the_closest_exercises(
    program_store, monkeypatch, message
):
    # #1089 Rule 3 replaces the older #808 source_not_in_program wording:
    # when two or three program exercises tie for "Bench Press" (Incline
    # Dumbbell Press and Dumbbell Press; Shoulder Press is excluded), ask with
    # one choice button per tied exercise and save nothing.
    before = _seed_program(
        program_store,
        {
            "Chest Day": [
                "Incline Dumbbell Press",
                "Dumbbell Press",
                "Shoulder Press (Dumbbell)",
                "Chest Fly",
            ],
        },
    )
    _scripted(monkeypatch)
    state = _turn(message)

    response = "".join(
        stream_assistant_turn(state, ledger=program_store.ledger, store=program_store)
    )

    assert state["intent"] == "arabic_swap_clarification"
    candidates = state["intent_metadata"]["clarification_candidates"]
    candidate_names = [item["name"] for item in candidates]
    assert set(candidate_names) == {"Incline Dumbbell Press", "Dumbbell Press"}
    actions = state.get("reply_actions") or []
    assert len(actions) == 2
    assert {action["label_ar"] for action in actions} == {
        "Incline Dumbbell Press",
        "Dumbbell Press",
    }
    assert all(
        action["kind"] == "reply" and action["style"] == "choice" for action in actions
    )
    assert "Incline Dumbbell Press" in response and "Dumbbell Press" in response
    assert state["program_updated"] is False
    after = program_store.ledger.get_active_program()
    assert after.version == before.version


def test_issue_808_four_tied_press_sources_keep_the_generic_question(
    program_store, monkeypatch
):
    # #1089 Rule 4 replaces the older #808 generic question: when four or more
    # program exercises tie, ask for a fuller name and show the closest three
    # as choice buttons, without saving anything.
    before = _seed_program(
        program_store,
        {
            "Chest Day": [
                "Incline Dumbbell Press",
                "Dumbbell Press",
                "Incline Press (Machine)",
                "Flat Press (Machine)",
                "Chest Fly",
            ],
        },
    )
    _scripted(monkeypatch)
    state = _turn("تمام بس بدل Bench Press بـ Dumbbell Bench Press")

    response = "".join(
        stream_assistant_turn(state, ledger=program_store.ledger, store=program_store)
    )

    assert state["intent"] == "arabic_swap_clarification"
    assert state["intent_metadata"].get("more_than_three") is True
    assert "اكتب اسم التمرين كامل" in response
    actions = state.get("reply_actions") or []
    assert len(actions) == 3
    assert all(
        action["kind"] == "reply" and action["style"] == "choice" for action in actions
    )
    assert state["program_updated"] is False
    after = program_store.ledger.get_active_program()
    assert after.version == before.version


def test_issue_808_swap_without_a_named_source_keeps_the_generic_question(
    program_store, monkeypatch
):
    before = _seed_program(
        program_store,
        {
            "Leg Day": ["Kneeling Crunch", "barbell squat", "leg press"],
            "Chest Day": ["Incline Dumbbell Press", "Chest Fly", "barbell row"],
        },
    )
    _scripted(
        monkeypatch, [{"intent": "exercise_substitution"}], default_turn=COACHING_REPLY
    )
    state = _turn("عايز أبدّل تمرين")

    response = "".join(
        stream_assistant_turn(state, ledger=program_store.ledger, store=program_store)
    )

    assert state["intent"] == "arabic_swap_clarification"
    assert response == ARABIC_SWAP_CLARIFICATION
    assert state["program_updated"] is False
    after = program_store.ledger.get_active_program()
    assert after.version == before.version


# --- 4. A plank target with no plain hit in the catalog (#808 follow-up) ------
# Staging 2026-11-24: «بدل ال crunch بال plank» failed because the catalog holds
# only plank variants (Side Plank, Front Plank (Weighted), Power Point Plank)
# below the fuzzy threshold, plus Shoulder Tap whose alias contains "plank".
# The synthetic seed already carries Kneeling Crunch (Cable), Side Plank,
# Side Plank Hip Abduction and Shoulder Tap; the fixtures below add the two
# missing variants. The single-variant fixture hides the synthetic Side Plank
# and Side Plank Hip Abduction display names so exactly one compatible plank
# hit remains.

SIDE_PLANK_EXERCISE_ID = "705"
SIDE_PLANK_HIP_ABDUCTION_EXERCISE_ID = "1774"
PLANK_FIXTURE_EXERCISES = (
    ("808-front-plank-weighted", "Front Plank (Weighted)", "waist", "abs", "body weight"),
    ("808-power-point-plank", "Power Point Plank", "waist", "abs", "body weight"),
)
INCLINE_PLANK_FIXTURE_EXERCISES = (
    ("808-front-incline-plank", "Front Incline Plank", "waist", "abs", "body weight"),
    ("808-side-incline-plank", "Side Incline Plank", "waist", "abs", "body weight"),
    ("808-power-point-incline-plank", "Power Point Incline Plank", "waist", "abs", "body weight"),
)
HOLLOW_FIXTURE_EXERCISES = (
    ("808-front-hollow", "Front Hollow", "waist", "abs", "body weight"),
    ("808-side-hollow", "Side Hollow", "waist", "abs", "body weight"),
    ("808-power-point-hollow", "Power Point Hollow", "waist", "abs", "body weight"),
)
PLANK_PROGRAM_DAYS = {
    "Lower": ["Kneeling Crunch (Cable)", "Back Squat (Barbell)", "barbell row"],
    "Chest Day": ["Bench Press (Barbell)", "Fly (Dumbbell)", "barbell row"],
    "Legs": ["Romanian Deadlift (Barbell)", "Back Squat (Barbell)", "Kneeling Crunch (Cable)"],
}


@pytest.fixture
def plank_variants_store(fresh_store):
    """The staging catalog: plank variants but no plain Plank (#808)."""
    _seed_plank_catalog(fresh_store, single_plank=False)
    return fresh_store


@pytest.fixture
def incline_plank_variants_store(fresh_store):
    """Non-shortcut multi-variant abs target for clarification/resume tests (#858, #900, #1013, #1053)."""
    with fresh_store.catalog_locked() as conn:
        for exercise_id, name, body_part, muscle, equipment in (
            *INCLINE_PLANK_FIXTURE_EXERCISES,
            *HOLLOW_FIXTURE_EXERCISES,
        ):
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
    _seed_program(fresh_store, PLANK_PROGRAM_DAYS)
    return fresh_store


@pytest.fixture
def single_plank_store(fresh_store):
    """One compatible plank hit: the synthetic Side Plank display is hidden."""
    _seed_plank_catalog(fresh_store, single_plank=True)
    return fresh_store


def _seed_plank_catalog(store, *, single_plank: bool):
    with store.catalog_locked() as conn:
        if single_plank:
            # One plank hit: hide the synthetic Side Plank and Side Plank Hip
            # Abduction display names, so "Plank" whole-word matches the
            # inserted variant only.
            conn.execute(
                "DELETE FROM exercise_display_names WHERE exercise_id IN (?, ?)",
                (SIDE_PLANK_EXERCISE_ID, SIDE_PLANK_HIP_ABDUCTION_EXERCISE_ID),
            )
        for exercise_id, name, body_part, muscle, equipment in PLANK_FIXTURE_EXERCISES:
            if single_plank and exercise_id != "808-front-plank-weighted":
                continue
            existing = conn.execute(
                "SELECT e.id FROM exercises e "
                "LEFT JOIN exercise_display_names d ON d.exercise_id = e.id "
                "WHERE LOWER(COALESCE(d.display_name, e.name)) = LOWER(?) "
                "OR LOWER(e.name) = LOWER(?) LIMIT 1",
                (name, name),
            ).fetchone()
            if existing is not None:
                continue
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
    return _seed_program(store, PLANK_PROGRAM_DAYS)


def test_issue_808_plank_without_a_plain_hit_clarifies_with_plank_variants(
    plank_variants_store, monkeypatch
):
    # #1089: owner-reviewed shortcut maps plain "plank" to Front Plank (Weighted).
    before = plank_variants_store.ledger.get_active_program()
    _scripted(
        monkeypatch,
        [{
            "intent": "exercise_substitution",
            "source_exercise": "ال crunch",
            "target_exercise": "Plank",
        }],
        default_turn=COACHING_REPLY,
    )
    state = _turn("بدل ال crunch بال plank")

    response = "".join(
        stream_assistant_turn(
            state, ledger=plank_variants_store.ledger, store=plank_variants_store
        )
    )

    after = plank_variants_store.ledger.get_active_program()
    lower_names = [exercise.exercise_name for exercise in after.days[0].exercises]
    legs_names = [exercise.exercise_name for exercise in after.days[2].exercises]
    assert state["intent"] == "exercise_substitution"
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    assert "Front Plank (Weighted)" in lower_names
    assert "Kneeling Crunch (Cable)" not in lower_names
    assert "Front Plank (Weighted)" in legs_names
    assert "Kneeling Crunch (Cable)" not in legs_names
    assert "تمام، بدّلت التمرين في يوم Lower ويوم Legs." in response


def test_issue_808_single_plank_variant_swaps_every_source_day(
    single_plank_store, monkeypatch
):
    before = single_plank_store.ledger.get_active_program()
    _scripted(
        monkeypatch,
        [{
            "intent": "exercise_substitution",
            "source_exercise": "Kneeling Crunch",
            "target_exercise": "Plank",
            "target_day": "",
        }],
        default_turn=COACHING_REPLY,
    )
    state = _turn("بدل ال crunch بال plank")

    response = "".join(
        stream_assistant_turn(
            state, ledger=single_plank_store.ledger, store=single_plank_store
        )
    )

    after = single_plank_store.ledger.get_active_program()
    lower_names = [exercise.exercise_name for exercise in after.days[0].exercises]
    legs_names = [exercise.exercise_name for exercise in after.days[2].exercises]
    assert state["intent"] == "exercise_substitution"
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    assert "Front Plank (Weighted)" in lower_names
    assert "Kneeling Crunch (Cable)" not in lower_names
    assert "Front Plank (Weighted)" in legs_names
    assert "Kneeling Crunch (Cable)" not in legs_names
    assert "تمام، بدّلت التمرين في يوم Lower ويوم Legs." in response


def test_issue_808_named_day_swap_changes_that_day_only(single_plank_store, monkeypatch):
    before = single_plank_store.ledger.get_active_program()
    _scripted(monkeypatch, default_turn=COACHING_REPLY)
    state = _turn("بدل Kneeling Crunch بـ Plank في يوم Legs")

    "".join(
        stream_assistant_turn(
            state, ledger=single_plank_store.ledger, store=single_plank_store
        )
    )

    after = single_plank_store.ledger.get_active_program()
    lower_names = [exercise.exercise_name for exercise in after.days[0].exercises]
    legs_names = [exercise.exercise_name for exercise in after.days[2].exercises]
    assert state["intent"] == "exercise_substitution"
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    assert "Kneeling Crunch (Cable)" in lower_names
    assert "Front Plank (Weighted)" not in lower_names
    assert "Front Plank (Weighted)" in legs_names
    assert "Kneeling Crunch (Cable)" not in legs_names


def test_issue_808_english_swap_without_a_day_changes_both_days(
    single_plank_store, monkeypatch
):
    before = single_plank_store.ledger.get_active_program()
    _scripted(monkeypatch)
    state = _turn("swap Kneeling Crunch for Plank")

    response = "".join(
        stream_assistant_turn(
            state, ledger=single_plank_store.ledger, store=single_plank_store
        )
    )

    after = single_plank_store.ledger.get_active_program()
    lower_names = [exercise.exercise_name for exercise in after.days[0].exercises]
    legs_names = [exercise.exercise_name for exercise in after.days[2].exercises]
    assert state["intent"] == "exercise_substitution"
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    assert "Front Plank (Weighted)" in lower_names
    assert "Kneeling Crunch (Cable)" not in lower_names
    assert "Front Plank (Weighted)" in legs_names
    assert "Kneeling Crunch (Cable)" not in legs_names
    assert "Routine Slot Updated (Lower, Legs)" in response


def test_issue_808_target_without_any_catalog_hit_reports_the_target(
    plank_variants_store, monkeypatch
):
    before = plank_variants_store.ledger.get_active_program()
    _scripted(
        monkeypatch,
        [{
            "intent": "exercise_substitution",
            "source_exercise": "ال crunch",
            "target_exercise": "xyzzy",
        }],
        default_turn=COACHING_REPLY,
    )
    state = _turn("بدل ال crunch بال xyzzy")

    response = "".join(
        stream_assistant_turn(
            state, ledger=plank_variants_store.ledger, store=plank_variants_store
        )
    )

    assert state["intent"] == "arabic_swap_clarification"
    assert state["intent_metadata"]["clarification_kind"] == "target_not_found"
    assert state["intent_metadata"]["requested_target"] == "xyzzy"
    assert state["program_updated"] is False
    assert response == (
        "مش لاقي xyzzy في مكتبة التمارين. "
        "اكتب اسم التمرين بالظبط اللي عايزه بدل Kneeling Crunch (Cable)."
    )
    after = plank_variants_store.ledger.get_active_program()
    assert after.version == before.version


def test_issue_808_english_plank_with_variants_asks_with_the_list(
    plank_variants_store, monkeypatch
):
    # #1089: owner-reviewed shortcut maps plain "Plank" to Front Plank (Weighted).
    before = plank_variants_store.ledger.get_active_program()
    _scripted(monkeypatch)
    state = _turn("swap Kneeling Crunch for Plank")

    response = "".join(
        stream_assistant_turn(
            state, ledger=plank_variants_store.ledger, store=plank_variants_store
        )
    )

    after = plank_variants_store.ledger.get_active_program()
    lower_names = [exercise.exercise_name for exercise in after.days[0].exercises]
    legs_names = [exercise.exercise_name for exercise in after.days[2].exercises]
    assert state["intent"] == "exercise_substitution"
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    assert "Front Plank (Weighted)" in lower_names
    assert "Kneeling Crunch (Cable)" not in lower_names
    assert "Front Plank (Weighted)" in legs_names
    assert "Kneeling Crunch (Cable)" not in legs_names
    assert "Routine Slot Updated (Lower, Legs)" in response


def test_issue_808_english_target_without_a_catalog_hit_keeps_the_advice_route(
    single_plank_store, monkeypatch
):
    # "xyzzy" has no catalog hit at all: today's advice route, no swap.
    before = single_plank_store.ledger.get_active_program()
    _scripted(monkeypatch)
    state = _turn("swap Kneeling Crunch for xyzzy")

    route = router_node(state, _config(single_plank_store))

    assert route["intent"] == "coaching_qa"
    assert route["intent_metadata"]["advice_request"] is True
    after = single_plank_store.ledger.get_active_program()
    assert after.version == before.version
