"""Issue #1087: swap source matching must never replace the wrong exercise.

Rules:
1. An exact name always wins (same words ignoring case, order and punctuation,
   including equipment words: "Barbell Bench Press" == "Bench Press (Barbell)").
2. Otherwise, if only one program exercise fits, use it (0.95 all words present,
   0.90 loose fit dropping equipment/filler words, or <= 0.89 typo tolerance
   without crossing distinguishing-word conflicts).
3. If several DIFFERENT exercises fit equally well, ask which one and change
   nothing. The same exercise on several days is one match, not an ambiguity.
4. Never pick silently between different exercises.
5. A request that names a word the exercise does not have (such as "preacher"
   against Seated Leg Curl, or "incline" against Decline Bench Press) is not a
   full fit for it.

Every chat test runs through the production chat turn (`stream_assistant_turn`)
with the scripted model; no test calls a live model.
"""

from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from agent.assistant_graph import router_node, stream_assistant_turn
from agent.exercise_match import (
    SUBSTITUTION_SOURCE_SIMILARITY_THRESHOLD,
    program_exercise_similarity,
    resolve_program_exercise,
)
from agent.ProgramState import (
    GeneratedProgramSchema,
    ProgramDaySchema,
    ProgramExerciseSchema,
    program_exercise_working_sets,
)
from tests.fakes.chat_model import ScriptedChatModel

ACCOUNT_ID = "00000000-0000-4000-8000-000000000001"
COACHING_REPLY = "Use controlled reps."
FILLERS = ("Plank", "Standing Calf Raise", "Cable Crunch")

FIXTURE_EXERCISES = (
    ("1087-incline-db-bench", "Incline Dumbbell Bench Press", "chest", "pectorals", "dumbbell"),
    ("1087-barbell-bench", "Barbell Bench Press", "chest", "pectorals", "barbell"),
    ("1087-decline-bb-bench", "Decline Barbell Bench Press", "chest", "pectorals", "barbell"),
    ("1087-decline-bench-barbell", "Decline Bench Press (Barbell)", "chest", "pectorals", "barbell"),
    ("1087-smith-bench", "Smith Machine Bench Press", "chest", "pectorals", "smith machine"),
    ("1087-chest-press-plate", "Chest Press (Plate-Loaded)", "chest", "pectorals", "leverage machine"),
    ("1087-chest-press-cable", "Chest Press (Cable)", "chest", "pectorals", "cable"),
    ("1087-cable-chest-fly", "Cable Chest Fly", "chest", "pectorals", "cable"),
    ("1087-seated-leg-curl", "Seated Leg Curl", "upper legs", "hamstrings", "leverage machine"),
    ("1087-preacher-curl", "Preacher Curl", "upper arms", "biceps", "barbell"),
    ("1087-biceps-curl-cable", "Biceps Curl (Cable)", "upper arms", "biceps", "cable"),
    ("1087-zottman-curl", "Zottman Curl", "upper arms", "biceps", "dumbbell"),
    ("1087-barbell-hack-squat", "Barbell Hack Squat", "upper legs", "quads", "barbell"),
    ("1087-barbell-squat", "Barbell Squat", "upper legs", "quads", "barbell"),
    ("1087-hip-thrust-barbell", "Hip Thrust (Barbell)", "upper legs", "glutes", "barbell"),
    ("1087-leg-press", "Leg Press", "upper legs", "quads", "leverage machine"),
    ("1087-belt-squat", "Belt Squat", "upper legs", "quads", "leverage machine"),
    ("1087-plank", "Plank", "waist", "abs", "body weight"),
    ("1087-standing-calf-raise", "Standing Calf Raise", "lower legs", "calves", "leverage machine"),
    ("1087-cable-crunch", "Cable Crunch", "waist", "abs", "cable"),
)
FIXTURE_IDS = {name: exercise_id for exercise_id, name, *_ in FIXTURE_EXERCISES}


@pytest.fixture
def swap_store(fresh_store):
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


def _exercise_slot(store, name_or_id, *, sets=3):
    if name_or_id in FIXTURE_IDS:
        entry = store.get_exercise_library_entry(FIXTURE_IDS[name_or_id])
    else:
        entry = store.get_exercise_library_entry(str(name_or_id))
    assert entry is not None, f"{name_or_id} is missing from the catalog"
    return ProgramExerciseSchema(
        exercise_id=str(entry["id"]),
        exercise_name=entry["name"],
        target_sets=sets,
        target_reps_min=6,
        target_reps_max=10,
    )


def _pad_day(items):
    """Pad a day to at least 3 exercises with neutral fillers; return (padded, added_fillers)."""
    padded = list(items)
    added = []
    for filler in FILLERS:
        if len(padded) >= 3:
            break
        if filler not in padded:
            padded.append(filler)
            added.append(filler)
    return padded, added


def _seed_program(store, day_exercises):
    ledger = store.ledger
    ledger.upsert_player_profile({"weekly_frequency": len(day_exercises), "equipment_access": "Commercial gym"})
    days = []
    fillers_by_day = {}
    for day_order, (day_name, items) in enumerate(day_exercises.items(), start=1):
        padded, added = _pad_day(items)
        fillers_by_day[day_name] = added
        days.append(
            ProgramDaySchema(
                day_name=day_name,
                day_order=day_order,
                exercises=[_exercise_slot(store, item) for item in padded],
            )
        )
    program = GeneratedProgramSchema(
        program_name="Issue 1087 program",
        split_type="Full Body",
        weekly_frequency=len(days),
        days=days,
    )
    ledger.save_training_program(program.model_dump())
    return ledger.get_active_program(), fillers_by_day


def _assert_fillers_unchanged(program, fillers_by_day):
    by_day = {
        day.day_name: [ex.exercise_name for ex in day.exercises]
        for day in program.days
    }
    for day_name, fillers in fillers_by_day.items():
        for filler in fillers:
            assert filler in by_day[day_name]


def _turn(message, *, history=(), player_account_id=None):
    return {
        "messages": [*history, HumanMessage(content=message)],
        "trainee_id": "issue-1087",
        "player_account_id": player_account_id,
        "coach_tone": "Direct",
        "custom_instructions": "",
        "telemetry_context": "",
        "intent": None,
        "intent_metadata": {},
        "program_updated": False,
        "response_content": None,
    }


def _run_turn(store, monkeypatch, message, *, history=(), turns=(), player_account_id=None):
    model = ScriptedChatModel(list(turns), default_turn=COACHING_REPLY)
    monkeypatch.setattr("agent.assistant_graph.llm", model)
    state = _turn(message, history=history, player_account_id=player_account_id)
    reply = "".join(stream_assistant_turn(state, ledger=store.ledger, store=store))
    return state, reply


# --- 0. Unit tests for similarity tiers, loose fit, and conflict guards ------


def _fake_day(*names):
    return SimpleNamespace(
        day_name="Day 1",
        exercises=[
            SimpleNamespace(exercise_id=f"ex-{idx}", exercise_name=name)
            for idx, name in enumerate(names)
        ],
    )


@pytest.mark.parametrize(
    ("request_name", "exercise_name", "expected_min", "expected_max"),
    [
        ("Barbell Bench Press", "Bench Press (Barbell)", 1.0, 1.0),
        ("machine chest press", "Chest Press (Plate-Loaded)", 0.90, 0.90),
        ("cable lateral raise", "Lateral Raise (Machine)", 0.90, 0.90),
        ("dumbbell bench press", "Bench Press (Barbell)", 0.90, 0.90),
        ("leg press machine", "45° Leg Press (Plate-Loaded)", 0.90, 0.90),
        ("hip thrusts on smith", "Hip Thrust (Barbell)", 0.90, 0.90),
        ("Bench Press", "Incline Dumbbell Press", 0.90, 0.90),
        ("inclne bench press", "Incline Bench Press (Barbell)", 0.70, 0.89),
    ],
    ids=[
        "exact-word-order",
        "loose-machine-chest-press",
        "loose-cable-lateral-raise",
        "loose-dumbbell-bench-press",
        "loose-leg-press-machine",
        "loose-hip-thrusts-on-smith",
        "loose-bench-press-to-incline-db-press",
        "typo-inclne-matches-incline",
    ],
)
def test_similarity_positive_tiers(request_name, exercise_name, expected_min, expected_max):
    ex = SimpleNamespace(exercise_id="ex-1", exercise_name=exercise_name)
    score = program_exercise_similarity(request_name, "", ex)
    assert expected_min <= score <= expected_max
    resolved = resolve_program_exercise([_fake_day(exercise_name, *FILLERS)], request_name)
    assert resolved.exercise is not None
    assert resolved.exercise.exercise_name == exercise_name


@pytest.mark.parametrize(
    ("request_name", "exercise_name"),
    [
        ("incline bench press", "Decline Bench Press (Barbell)"),
        ("inclne bench press", "Decline Bench Press (Barbell)"),
        ("hamstring curl", "Biceps Curl (Cable)"),
        ("bench press", "Leg Press"),
        ("bench press", "45° Leg Press (Plate-Loaded)"),
        ("bench press", "Shoulder Press (Dumbbell)"),
        ("Preacher Curl", "Seated Leg Curl"),
    ],
    ids=[
        "incline-vs-decline",
        "typo-inclne-vs-decline",
        "hamstring-curl-vs-biceps-curl",
        "bench-press-vs-leg-press",
        "bench-press-vs-45-leg-press",
        "bench-press-vs-shoulder-press",
        "preacher-vs-seated-leg-curl",
    ],
)
def test_similarity_rejects_conflicting_or_unrelated_exercises(request_name, exercise_name):
    ex = SimpleNamespace(exercise_id="ex-1", exercise_name=exercise_name)
    score = program_exercise_similarity(request_name, "", ex)
    assert score < SUBSTITUTION_SOURCE_SIMILARITY_THRESHOLD


# --- 1. Exact name always wins, in both program orders -----------------------


@pytest.mark.parametrize(
    ("request_source", "other", "target", "first_is_other"),
    [
        ("Barbell Bench Press", "Incline Dumbbell Bench Press", "Cable Chest Fly", True),
        ("Barbell Bench Press", "Incline Dumbbell Bench Press", "Cable Chest Fly", False),
        ("Preacher Curl", "Seated Leg Curl", "Zottman Curl", True),
        ("Preacher Curl", "Seated Leg Curl", "Zottman Curl", False),
        ("Barbell Squat", "Barbell Hack Squat", "Belt Squat", True),
        ("Barbell Squat", "Barbell Hack Squat", "Belt Squat", False),
    ],
    ids=[
        "bench-other-first",
        "bench-exact-first",
        "preacher-other-first",
        "preacher-exact-first",
        "squat-other-first",
        "squat-exact-first",
    ],
)
def test_exact_source_name_wins_in_both_program_orders(
    swap_store, monkeypatch, request_source, other, target, first_is_other
):
    order = [other, request_source] if first_is_other else [request_source, other]
    before, fillers = _seed_program(swap_store, {"Full Body": order})

    state, _ = _run_turn(swap_store, monkeypatch, f"swap {request_source} for {target}")

    after = swap_store.ledger.get_active_program()
    names = [ex.exercise_name for ex in after.days[0].exercises]
    assert state["intent"] == "exercise_substitution"
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    assert target in names
    assert request_source not in names
    assert other in names
    _assert_fillers_unchanged(after, fillers)


@pytest.mark.parametrize("first_is_incline", [True, False], ids=["incline-first", "barbell-first"])
def test_exact_match_ignores_word_order_and_punctuation(swap_store, monkeypatch, first_is_incline):
    # Catalog id 314 = "Incline Bench Press (Dumbbell)", id 25 = "Bench Press (Barbell)".
    order = ["314", "25"] if first_is_incline else ["25", "314"]
    before, fillers = _seed_program(swap_store, {"Push": order})

    state, _ = _run_turn(swap_store, monkeypatch, "swap Barbell Bench Press for Cable Chest Fly")

    after = swap_store.ledger.get_active_program()
    names = [ex.exercise_name for ex in after.days[0].exercises]
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    assert "Cable Chest Fly" in names
    assert "Bench Press (Barbell)" not in names
    assert "Incline Bench Press (Dumbbell)" in names
    _assert_fillers_unchanged(after, fillers)


# --- 2. Loose fit (0.90) & conflict refusal through stream_assistant_turn ----


def test_loose_fit_machine_chest_press_swaps_plate_loaded_chest_press(swap_store, monkeypatch):
    before, fillers = _seed_program(swap_store, {"Push": ["Chest Press (Plate-Loaded)"]})

    state, _ = _run_turn(
        swap_store, monkeypatch, "swap machine chest press for Cable Chest Fly"
    )

    after = swap_store.ledger.get_active_program()
    names = [ex.exercise_name for ex in after.days[0].exercises]
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    assert "Cable Chest Fly" in names
    assert "Chest Press (Plate-Loaded)" not in names
    _assert_fillers_unchanged(after, fillers)


def test_loose_fit_hip_thrusts_on_smith_swaps_barbell_hip_thrust(swap_store, monkeypatch):
    before, fillers = _seed_program(swap_store, {"Lower": ["Hip Thrust (Barbell)"]})

    state, _ = _run_turn(
        swap_store, monkeypatch, "swap hip thrusts on smith for Belt Squat"
    )

    after = swap_store.ledger.get_active_program()
    names = [ex.exercise_name for ex in after.days[0].exercises]
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    assert "Belt Squat" in names
    assert "Hip Thrust (Barbell)" not in names
    _assert_fillers_unchanged(after, fillers)


def test_loose_fit_tie_machine_chest_press_asks_and_saves_nothing(swap_store, monkeypatch):
    before, fillers = _seed_program(
        swap_store,
        {"Push": ["Chest Press (Plate-Loaded)", "Chest Press (Cable)"]},
    )

    state, question = _run_turn(
        swap_store, monkeypatch, "swap machine chest press for Cable Chest Fly"
    )

    after = swap_store.ledger.get_active_program()
    assert state["program_updated"] is False
    assert after.version == before.version
    assert "**Chest Press (Plate-Loaded)**" in question
    assert "**Chest Press (Cable)**" in question
    _assert_fillers_unchanged(after, fillers)


def test_incline_bench_press_does_not_replace_decline_bench_press(swap_store, monkeypatch):
    before, fillers = _seed_program(
        swap_store, {"Push": ["Decline Bench Press (Barbell)"]}
    )

    state, _ = _run_turn(
        swap_store, monkeypatch, "swap incline bench press for Cable Chest Fly"
    )

    after = swap_store.ledger.get_active_program()
    names = [ex.exercise_name for ex in after.days[0].exercises]
    assert state["program_updated"] is False
    assert after.version == before.version
    assert "Decline Bench Press (Barbell)" in names
    _assert_fillers_unchanged(after, fillers)


def test_hamstring_curl_does_not_replace_biceps_curl(swap_store, monkeypatch):
    before, fillers = _seed_program(swap_store, {"Pull": ["Biceps Curl (Cable)"]})

    state, _ = _run_turn(
        swap_store, monkeypatch, "swap hamstring curl for Zottman Curl"
    )

    after = swap_store.ledger.get_active_program()
    names = [ex.exercise_name for ex in after.days[0].exercises]
    assert state["program_updated"] is False
    assert after.version == before.version
    assert "Biceps Curl (Cable)" in names
    _assert_fillers_unchanged(after, fillers)


def test_bench_press_does_not_replace_leg_press(swap_store, monkeypatch):
    before, fillers = _seed_program(swap_store, {"Legs": ["Leg Press"]})

    state, _ = _run_turn(swap_store, monkeypatch, "swap bench press for Belt Squat")

    after = swap_store.ledger.get_active_program()
    names = [ex.exercise_name for ex in after.days[0].exercises]
    assert state["program_updated"] is False
    assert after.version == before.version
    assert "Leg Press" in names
    _assert_fillers_unchanged(after, fillers)


# --- 3. Ambiguous source asks, saves nothing, and answering resumes ----------


def test_ambiguous_bench_press_asks_and_answer_resumes_swap(swap_store, monkeypatch):
    before, fillers = _seed_program(
        swap_store,
        {"Push": ["Incline Dumbbell Bench Press", "Barbell Bench Press"]},
    )

    state1, question = _run_turn(
        swap_store, monkeypatch, "swap bench press for Cable Chest Fly"
    )

    assert state1["program_updated"] is False
    assert swap_store.ledger.get_active_program().version == before.version
    assert "**Incline Dumbbell Bench Press**" in question
    assert "**Barbell Bench Press**" in question

    history = [
        HumanMessage(content="swap bench press for Cable Chest Fly"),
        AIMessage(content=question),
    ]
    state2, _ = _run_turn(swap_store, monkeypatch, "barbell", history=history)

    after = swap_store.ledger.get_active_program()
    names = [ex.exercise_name for ex in after.days[0].exercises]
    assert state2["program_updated"] is True
    assert after.version == before.version + 1
    assert "Cable Chest Fly" in names
    assert "Barbell Bench Press" not in names
    assert "Incline Dumbbell Bench Press" in names
    _assert_fillers_unchanged(after, fillers)


def test_more_than_three_fits_shows_closest_three_and_asks_for_fuller_name(
    swap_store, monkeypatch
):
    before, fillers = _seed_program(
        swap_store,
        {
            "Push": [
                "Incline Dumbbell Bench Press",
                "Barbell Bench Press",
                "Decline Barbell Bench Press",
                "Smith Machine Bench Press",
            ]
        },
    )

    state, reply = _run_turn(
        swap_store, monkeypatch, "swap bench press for Cable Chest Fly"
    )

    after = swap_store.ledger.get_active_program()
    assert state["program_updated"] is False
    assert after.version == before.version
    listed = [
        name
        for name in (
            "Incline Dumbbell Bench Press",
            "Barbell Bench Press",
            "Decline Barbell Bench Press",
            "Smith Machine Bench Press",
        )
        if f"**{name}**" in reply
    ]
    assert len(listed) == 3
    assert "fuller name" in reply.lower() or "which one" in reply.lower()
    _assert_fillers_unchanged(after, fillers)


# --- 4. Same exercise on two days is NOT ambiguous ---------------------------


def test_same_exercise_on_two_days_is_not_ambiguous_and_replaces_both(
    swap_store, monkeypatch
):
    before, fillers = _seed_program(
        swap_store,
        {
            "Push A": ["Barbell Bench Press", "Preacher Curl"],
            "Push B": ["Barbell Bench Press", "Barbell Squat"],
        },
    )

    state, _ = _run_turn(swap_store, monkeypatch, "swap bench press for Cable Chest Fly")

    after = swap_store.ledger.get_active_program()
    day_a = [ex.exercise_name for ex in after.days[0].exercises]
    day_b = [ex.exercise_name for ex in after.days[1].exercises]
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    assert "Cable Chest Fly" in day_a and "Barbell Bench Press" not in day_a
    assert "Cable Chest Fly" in day_b and "Barbell Bench Press" not in day_b
    _assert_fillers_unchanged(after, fillers)


# --- 5. A named day decides between two candidates ---------------------------


def test_named_day_decides_between_two_bench_press_candidates(swap_store, monkeypatch):
    before, fillers = _seed_program(
        swap_store,
        {
            "Push": ["Barbell Bench Press"],
            "Upper": ["Incline Dumbbell Bench Press"],
        },
    )

    state, _ = _run_turn(
        swap_store, monkeypatch, "swap bench press on Push day for Cable Chest Fly"
    )

    after = swap_store.ledger.get_active_program()
    push_names = [ex.exercise_name for ex in after.days[0].exercises]
    upper_names = [ex.exercise_name for ex in after.days[1].exercises]
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    assert "Cable Chest Fly" in push_names
    assert "Barbell Bench Press" not in push_names
    assert "Incline Dumbbell Bench Press" in upper_names
    _assert_fillers_unchanged(after, fillers)


# --- 6. Typo tolerance still finds its exercise ------------------------------


def test_typo_still_finds_its_exercise(swap_store, monkeypatch):
    before, fillers = _seed_program(
        swap_store,
        {"Push": ["Incline Dumbbell Bench Press", "Barbell Bench Press"]},
    )

    state, _ = _run_turn(
        swap_store, monkeypatch, "swap barbel bench pres for Cable Chest Fly"
    )

    after = swap_store.ledger.get_active_program()
    names = [ex.exercise_name for ex in after.days[0].exercises]
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    assert "Cable Chest Fly" in names
    assert "Barbell Bench Press" not in names
    assert "Incline Dumbbell Bench Press" in names
    _assert_fillers_unchanged(after, fillers)


# --- 7. Rule 5: missing request word never silently matches another lift -----


def test_request_word_missing_from_exercise_does_not_replace_it(swap_store, monkeypatch):
    before, fillers = _seed_program(swap_store, {"Legs": ["Seated Leg Curl"]})

    state, _ = _run_turn(swap_store, monkeypatch, "swap Preacher Curl for Zottman Curl")

    after = swap_store.ledger.get_active_program()
    names = [ex.exercise_name for ex in after.days[0].exercises]
    assert state["program_updated"] is False
    assert after.version == before.version
    assert "Seated Leg Curl" in names
    _assert_fillers_unchanged(after, fillers)


# --- 8. Set change by name picks the exact exercise --------------------------


def test_set_change_by_name_picks_exact_exercise(swap_store, monkeypatch):
    before, fillers = _seed_program(
        swap_store,
        {"Push": ["Incline Dumbbell Bench Press", "Barbell Bench Press"]},
    )

    state1, preview = _run_turn(
        swap_store,
        monkeypatch,
        "make Barbell Bench Press 4 sets",
        player_account_id=ACCOUNT_ID,
    )

    assert state1["program_updated"] is False
    assert swap_store.ledger.get_active_program().version == before.version
    assert "Barbell Bench Press" in preview

    history = [
        HumanMessage(content="make Barbell Bench Press 4 sets"),
        AIMessage(content=preview),
    ]
    state2, _ = _run_turn(
        swap_store,
        monkeypatch,
        "yes",
        history=history,
        player_account_id=ACCOUNT_ID,
    )

    after = swap_store.ledger.get_active_program()
    sets_by_name = {
        ex.exercise_name: program_exercise_working_sets(ex)
        for ex in after.days[0].exercises
    }
    assert state2["program_updated"] is True
    assert after.version == before.version + 1
    assert sets_by_name["Barbell Bench Press"] == 4
    assert sets_by_name["Incline Dumbbell Bench Press"] == 3
    _assert_fillers_unchanged(after, fillers)


# --- 9. Exact-wins case in Arabic --------------------------------------------


@pytest.mark.parametrize("other_first", [True, False], ids=["other-first", "exact-first"])
def test_arabic_exact_source_name_wins_in_both_orders(swap_store, monkeypatch, other_first):
    order = (
        ["Incline Dumbbell Bench Press", "Barbell Bench Press"]
        if other_first
        else ["Barbell Bench Press", "Incline Dumbbell Bench Press"]
    )
    before, fillers = _seed_program(swap_store, {"Push": order})

    state, _ = _run_turn(
        swap_store,
        monkeypatch,
        "بدل Barbell Bench Press بـ Cable Chest Fly",
    )

    after = swap_store.ledger.get_active_program()
    names = [ex.exercise_name for ex in after.days[0].exercises]
    assert state["intent"] == "exercise_substitution"
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    assert "Cable Chest Fly" in names
    assert "Barbell Bench Press" not in names
    assert "Incline Dumbbell Bench Press" in names
    _assert_fillers_unchanged(after, fillers)


# --- 10. Arabic history questions clean non-exercise words -------------------


@pytest.mark.parametrize(
    "message",
    [
        "آخر مرة عملت كام set في البنش؟",
        "آخر مرة عملت كام sets في البنش؟",
        "آخر مرة عملت كام مجموعة في البنش؟",
    ],
    ids=["set", "sets", "arabic-group"],
)
def test_arabic_history_sets_question_resolves_bench_press_not_leg_press(
    swap_store, monkeypatch, message
):
    _seed_program(
        swap_store,
        {
            "Leg Day": ["Leg Press", "Barbell Squat", "Plank"],
            "Chest Day": ["Incline Dumbbell Bench Press", "Cable Chest Fly", "Standing Calf Raise"],
        },
    )
    model = ScriptedChatModel([], default_turn=COACHING_REPLY)
    monkeypatch.setattr("agent.assistant_graph.llm", model)
    state = _turn(message)

    route = router_node(
        state, {"configurable": {"ledger": swap_store.ledger, "store": swap_store}}
    )

    assert route["intent"] == "exercise_history"
    assert route["intent_metadata"]["arabic_history"] is True
    assert route["intent_metadata"]["history_exercise_name"] == "Incline Dumbbell Bench Press"
    assert route["intent_metadata"]["history_exercise_id"] == FIXTURE_IDS["Incline Dumbbell Bench Press"]
