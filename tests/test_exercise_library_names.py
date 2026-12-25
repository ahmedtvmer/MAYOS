"""Exercise library display names and aliases (ADR 053, #225)."""

import csv
from pathlib import Path

import pytest

CURATION_COLUMNS = [
    "id",
    "source_name",
    "display_name",
    "aliases",
    "primary_action",
    "secondary_actions",
    "primary_muscle",
    "load_type",
    "hidden",
    "duplicate_of",
]
NAME_SEARCH_ROWS = [
    ["lat-pulldown", "Lat Pulldown", "Back", "Lats", "cable", None, None, "Pull the bar down."],
    ["744", "Pendulum Squat", "Legs", "Quads", "leverage machine", None, None, "Squat on a sled."],
    ["cable-raise", "Cable Raise", "Shoulders", "Delts", "cable", None, None, "Raise the cable."],
    ["incline-raise", "Incline Raise", "Shoulders", "Delts", "dumbbell", None, None, "Raise on an incline."],
]


def _write_curation(path, rows):
    with path.open("w", newline="", encoding="utf-8") as curation_file:
        writer = csv.writer(curation_file)
        writer.writerow(CURATION_COLUMNS)
        for row in rows:
            exercise_id, source_name, display_name, aliases = row[:4]
            writer.writerow(
                [exercise_id, source_name, display_name, aliases, "", "", "", "", "", ""]
            )


def _write_curated_rows(path, rows):
    with path.open("w", newline="", encoding="utf-8") as curation_file:
        writer = csv.writer(curation_file)
        writer.writerow(CURATION_COLUMNS)
        writer.writerows(rows)


def _seed_minimal_library(store, path, curation_path=None):
    with path.open("w", newline="", encoding="utf-8") as seed_file:
        writer = csv.writer(seed_file)
        writer.writerow(
            ["id", "name", "bodyPart", "target", "equipment", "image_path", "gif_path", "instructions"]
        )
        writer.writerow(
            ["9001", "cable row", "back", "lats", "cable", None, None, "Pull the handle to your ribs."]
        )
    if curation_path is None:
        store.initialize_and_seed(path)
    else:
        store.initialize_and_seed(path, curation_path)


def _seed_name_matching_library(store, tmp_path):
    seed_path = tmp_path / "name-search-exercises.csv"
    with seed_path.open("w", newline="", encoding="utf-8") as seed_file:
        writer = csv.writer(seed_file)
        writer.writerow(
            ["id", "name", "bodyPart", "target", "equipment", "image_path", "gif_path", "instructions"]
        )
        writer.writerows(NAME_SEARCH_ROWS)
    curation_path = tmp_path / "name-search-curation.csv"
    _write_curation(curation_path, [])
    store.initialize_and_seed(seed_path, curation_path)


def _catalog_search_reply(store, query, language):
    from agent.assistant_graph import catalog_search_node
    from langchain_core.messages import HumanMessage

    return catalog_search_node(
        {
            "messages": [HumanMessage(content=query)],
            "intent_metadata": {"search_query": query},
            "display_language": language,
        },
        {"configurable": {"ledger": store.ledger, "store": store}},
    )


def _insert_name_alias(store, exercise_id, alias):
    from database.shared import _normalize_exercise_name

    with store.catalog_locked() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO exercise_aliases (exercise_id, alias, normalized_alias) "
            "VALUES (?, ?, ?)",
            (exercise_id, alias, _normalize_exercise_name(alias)),
        )
        conn.commit()


def _insert_matching_exercise(store, exercise_id, name, matching_entry):
    with store.catalog_locked() as conn:
        conn.execute(
            "INSERT INTO exercises (id, name, body_part, target_muscle, equipment) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                exercise_id,
                name,
                matching_entry["body_part"],
                matching_entry["target_muscle"],
                matching_entry["equipment"],
            ),
        )
        conn.commit()


@pytest.fixture
def seed_store(tmp_path, monkeypatch):
    from database.database_manager import DatabaseManager
    from database.exercise_library import embeddings
    from database.schema.definitions import EMBEDDING_DIM

    fresh_store = DatabaseManager(
        catalog_path=tmp_path / "catalog.db",
        ledgers_dir=tmp_path / "users",
        backups_dir=tmp_path / "backups",
    )

    class LocalEmbeddingStub:
        def embed_query(self, text):
            return [1.0] + [0.0] * (EMBEDDING_DIM - 1)

    monkeypatch.setattr(embeddings, "_load_embedding_model", lambda: LocalEmbeddingStub())
    try:
        yield fresh_store
    finally:
        if fresh_store.ledger_conn is not None:
            fresh_store.ledger_conn.close()
        fresh_store.catalog_conn.close()


def test_unique_exact_exercise_id_lookup_uses_names_and_rejects_ambiguity(seed_store, tmp_path):
    fresh_store = seed_store
    _seed_minimal_library(fresh_store, tmp_path / "seed.csv")

    assert fresh_store.find_unique_exercise_id_by_exact_name("Cable Row") == "9001"
    assert fresh_store.find_exercise_by_name("Cable Row")["id"] == "9001"
    with fresh_store.catalog_locked() as conn:
        conn.execute(
            "UPDATE exercise_display_names SET display_name = ? WHERE exercise_id = ?",
            ("Cable Row Display", "9001"),
        )
        conn.execute(
            "INSERT INTO exercise_aliases (exercise_id, alias, normalized_alias) VALUES (?, ?, ?)",
            ("9001", "Cable Row Alias", "cable row alias"),
        )
        conn.execute(
            "INSERT INTO exercises (id, name, body_part, target_muscle, equipment) "
            "VALUES (?, ?, ?, ?, ?)",
            ("9002", "Another Row", "back", "lats", "cable"),
        )
        conn.commit()
    assert fresh_store.find_unique_exercise_id_by_exact_name("Cable Row Display") == "9001"
    assert fresh_store.find_unique_exercise_id_by_exact_name("Cable Row Alias") == "9001"
    with fresh_store.catalog_locked() as conn:
        conn.execute(
            "INSERT INTO exercise_aliases (exercise_id, alias, normalized_alias) VALUES (?, ?, ?)",
            ("9002", "Cable Row Alias", "cable row alias"),
        )
        conn.commit()
    assert fresh_store.find_unique_exercise_id_by_exact_name("Cable Row Alias") is None
    assert fresh_store.find_exercise_by_name("Cable Row Alias") is None


@pytest.mark.parametrize("query", ["y raises", "Y-Raise", "y raise", "yraise"])
def test_real_y_raise_variants_ask_between_curated_exercises(real_library_store, query):
    matches = real_library_store.find_exercises_by_name(query, limit=3)

    assert {match["id"] for match in matches} == {"1017", "3541", "mayos:3"}
    assert real_library_store.find_unique_exercise_id_by_exact_name(query) is None
    assert real_library_store.find_exercise_by_name(query) is None

    reply = _catalog_search_reply(real_library_store, query, "en")
    assert "Did you mean" in reply["response_content"]
    assert "Band Y-Raise" in reply["response_content"]
    assert "Incline Y-Raise (Dumbbell)" in reply["response_content"]
    assert "Cable Y-Raise" in reply["response_content"]


def test_english_y_raise_swap_prefers_the_player_program_match(real_library_store):
    from agent import assistant_graph
    from langchain_core.messages import HumanMessage

    curated_entry = real_library_store.get_exercise_library_entry("3541")
    _insert_matching_exercise(
        real_library_store, "english-y-swap-source", "Cable Lateral Raise", curated_entry
    )
    real_library_store.ledger.save_training_program(
        {
            "program_name": "Y-Raise Resolution",
            "weekly_frequency": 3,
            "split_type": "Upper/Lower",
            "days": [
                {
                    "day_name": "Shoulders 1",
                    "day_order": 1,
                    "exercises": [
                        {
                            "exercise_id": "english-y-swap-source",
                            "target_sets": 3,
                            "target_reps_min": 8,
                            "target_reps_max": 12,
                            "target_rpe": 8.5,
                        }
                    ],
                },
                {
                    "day_name": "Shoulders 2",
                    "day_order": 2,
                    "exercises": [
                        {
                            "exercise_id": "3541",
                            "target_sets": 3,
                            "target_reps_min": 8,
                            "target_reps_max": 12,
                            "target_rpe": 8.5,
                        }
                    ],
                },
            ],
        }
    )
    query = "swap Cable Lateral Raise for y raises"
    result = assistant_graph.exercise_substitution_node(
        {
            "messages": [HumanMessage(content=query)],
            "intent_metadata": {
                "mode": "direct_swap",
                "source_exercise": "Cable Lateral Raise",
                "target_exercise": "y raises",
            },
        },
        {"configurable": {"ledger": real_library_store.ledger, "store": real_library_store}},
    )

    assert result["program_updated"] is True
    active_program = real_library_store.ledger.get_active_program()
    assert active_program.days[0].exercises[0].exercise_id == "3541"


@pytest.mark.parametrize("query", ["pulldown", "lat pulldwon"])
def test_real_lat_pulldown_nickname_and_typo_match_curated_row(real_library_store, query):
    matches = real_library_store.find_exercises_by_name(query, limit=3)

    assert "150" in {match["id"] for match in matches}


@pytest.mark.parametrize(
    ("query", "expected_matches"),
    [
        (
            "y raises",
            {
                "1017": "Band Y-Raise",
                "3541": "Incline Y-Raise (Dumbbell)",
                "mayos:3": "Cable Y-Raise",
            },
        ),
        (
            "Y-Raise",
            {
                "1017": "Band Y-Raise",
                "3541": "Incline Y-Raise (Dumbbell)",
                "mayos:3": "Cable Y-Raise",
            },
        ),
        (
            "yraise",
            {
                "1017": "Band Y-Raise",
                "3541": "Incline Y-Raise (Dumbbell)",
                "mayos:3": "Cable Y-Raise",
            },
        ),
        ("t bar row", {"606": "T-Bar Row (Plate-Loaded)"}),
        ("t-bar rows", {"606": "T-Bar Row (Plate-Loaded)"}),
        ("rdl", {"85": "Romanian Deadlift (Barbell)"}),
        ("RDLs", {"85": "Romanian Deadlift (Barbell)"}),
        ("lat pulldowns", {"150": "Lat Pulldown (Cable)"}),
        ("lat pull down", {"150": "Lat Pulldown (Cable)"}),
        ("pulldown", {"150": "Lat Pulldown (Cable)"}),
        ("lat pulldwon", {"150": "Lat Pulldown (Cable)"}),
        ("bulgarian split sqaut", {"410": "Bulgarian Split Squat (Dumbbell)"}),
        ("incline bench presses", {"47": "Incline Bench Press (Barbell)"}),
        ("hammer curls", {"312": "Hammer Curl (Dumbbell)"}),
        ("farmers carry", {"2133": "Farmer's Walk (Dumbbell)"}),
        ("leg extensions", {"585": "Leg Extension (Machine)"}),
        ("seated cable rows", {"180": "Seated Row (Cable)"}),
        ("pec deck", {"596": "Pec Deck (Machine)"}),
        ("hip thrusts", {"3562": "Hip Thrust (Barbell)"}),
        ("v squat", {}),
    ],
)
def test_real_catalog_name_search_contract(real_library_store, query, expected_matches):
    matches = real_library_store.find_exercises_by_name(query, limit=None)

    assert {match["id"]: match["name"] for match in matches} == expected_matches
    unique_match = real_library_store.find_exercise_by_name(query)
    if len(expected_matches) == 1:
        assert unique_match is not None
        assert unique_match["id"] == next(iter(expected_matches))
    else:
        assert unique_match is None


def test_plural_search_does_not_bypass_near_miss_exercise_safety(seed_store, tmp_path):
    _seed_name_matching_library(seed_store, tmp_path)

    assert seed_store.find_exercises_by_name("pendulum squats") == []
    assert seed_store.find_exercises_by_name("pendulum squat") == []
    assert seed_store.find_unique_exercise_id_by_exact_name("pendulum squat") is None


def test_real_exercise_curation_loads_with_normalized_duplicate_aliases():
    from database.exercise_library.curation import load_exercise_curation
    from database.shared import _normalize_exercise_name

    records = load_exercise_curation()
    aliases = records["2133"].aliases

    assert aliases == ("farmers walk", "farmer carry")
    normalized_aliases = [_normalize_exercise_name(alias) for alias in aliases]
    assert len(normalized_aliases) == len(set(normalized_aliases))


def test_curation_deduplicates_farmer_carry_plural_aliases(tmp_path):
    from database.exercise_library.curation import load_exercise_curation

    curation_path = tmp_path / "farmer-carry-curation.csv"
    _write_curation(
        curation_path,
        [("2133", "farmers walk", "Farmer's Walk", "farmer carry|farmers carry")],
    )

    assert load_exercise_curation(curation_path)["2133"].aliases == ("farmer carry",)


@pytest.mark.parametrize(
    ("variant", "canonical"),
    [
        ("أ", "ا"),
        ("إ", "ا"),
        ("آ", "ا"),
        ("ة", "ه"),
        ("ى", "ي"),
        ("تمارين", "تمرينات"),
    ],
)
def test_arabic_exercise_name_forms_normalize_together(variant, canonical):
    from database.shared import _normalize_exercise_name

    assert _normalize_exercise_name(variant) == _normalize_exercise_name(canonical)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("presses", "press"),
        ("wishes", "wish"),
        ("crunches", "crunch"),
        ("boxes", "box"),
        ("abs", "abs"),
        ("flyes", "fly"),
        ("التمرين", "التمرين"),
    ],
)
def test_exercise_singularization_preserves_required_forms(name, expected):
    from database.shared import _normalize_exercise_name

    assert _normalize_exercise_name(name) == expected


@pytest.mark.parametrize(
    ("query", "food_name"),
    [
        ("cookie", "Cookies"),
        ("brownie", "Brownies"),
        ("smoothie", "Smoothies"),
        ("chicken breast", "Chicken Breasts"),
    ],
)
def test_issue_720_food_search_keeps_matching_plural_food_names(query, food_name):
    from core.food_search import food_match_rank, normalize_food_query

    normalized_query = normalize_food_query(query)
    normalized_name = normalize_food_query(food_name)

    assert food_match_rank({normalized_name}, set(), normalized_query) == 0


@pytest.mark.parametrize(
    ("query", "expected_matches"),
    [
        ("inclne bench press", {"47": "Incline Bench Press (Barbell)"}),
        ("decilne bench press", {"33": "Decline Bench Press (Barbell)"}),
    ],
)
def test_issue_720_real_catalog_fuzzy_search_matches_movement_qualifier_typos(
    real_library_store, query, expected_matches
):
    matches = real_library_store.find_exercises_by_name(query, limit=None)

    assert {match["id"]: match["name"] for match in matches} == expected_matches


def test_issue_720_real_catalog_fuzzy_search_keeps_internal_and_external_distinct(
    real_library_store,
):
    matches = real_library_store.find_exercises_by_name("internal rotation", limit=None)

    assert all("External Rotation" not in match["name"] for match in matches)


def test_issue_720_real_catalog_fuzzy_search_keeps_opposite_movement_words_distinct(
    real_library_store,
):
    matches = real_library_store.find_exercises_by_name(
        "standing internal rotation", limit=None
    )

    assert "864" not in {match["id"] for match in matches}


def test_issue_720_real_catalog_plural_name_search_keeps_all_normalized_equivalents(
    real_library_store,
):
    matches = real_library_store.find_exercises_by_name(
        "machine chest presses", limit=None
    )

    assert {"576", "577"}.issubset({match["id"] for match in matches})
    assert real_library_store.find_exercise_by_name("machine chest presses") is None


def test_issue_720_arabic_swap_does_not_pick_a_sibling_after_source_match(
    real_library_store,
):
    from types import SimpleNamespace

    from agent import assistant_graph

    source_entry = real_library_store.get_exercise_library_entry("576")
    source = SimpleNamespace(exercise_id="576", exercise_name=source_entry["name"])
    day = SimpleNamespace(day_name="Chest", exercises=[source])
    program = SimpleNamespace(days=[day])
    classification = assistant_graph.ArabicIntentClassification(
        intent="exercise_substitution",
        source_exercise=source.exercise_name,
        target_exercise="machine chest presses",
    )
    query = f"بدل {source.exercise_name} ب machine chest presses"

    route = assistant_graph._classify_arabic_swap(
        query, classification, program, real_library_store
    )

    assert route["intent"] == "arabic_swap_clarification"


def test_issue_720_arabic_program_preference_sees_exact_matches_beyond_three(
    real_library_store,
):
    from types import SimpleNamespace

    from agent import assistant_graph

    _insert_name_alias(real_library_store, "1017", "y raise")
    _insert_name_alias(real_library_store, "3541", "y raise")
    _insert_name_alias(real_library_store, "mayos:3", "y raise")
    target_entry = real_library_store.get_exercise_library_entry("3541")
    target_id = "arabic-y-raise-long"
    _insert_matching_exercise(
        real_library_store, target_id, "Very Long Cable Y-Raise Variation", target_entry
    )
    _insert_name_alias(real_library_store, target_id, "y raise")
    _insert_matching_exercise(
        real_library_store, "arabic-y-raise-source", "Cable Lateral Raise", target_entry
    )
    source = SimpleNamespace(
        exercise_id="arabic-y-raise-source", exercise_name="Cable Lateral Raise"
    )
    target = SimpleNamespace(
        exercise_id=target_id, exercise_name="Very Long Cable Y-Raise Variation"
    )
    day = SimpleNamespace(day_name="Shoulders", exercises=[source, target])
    program = SimpleNamespace(days=[day])
    classification = assistant_graph.ArabicIntentClassification(
        intent="exercise_substitution",
        source_exercise=source.exercise_name,
        target_exercise="y raises",
    )

    ranked_matches = real_library_store.find_exercises_by_name("y raises", limit=3)
    route = assistant_graph._classify_arabic_swap(
        "بدل Cable Lateral Raise ب y raises",
        classification,
        program,
        real_library_store,
    )

    assert target_id not in {match["id"] for match in ranked_matches}
    assert route["intent"] == "exercise_substitution"
    assert route["intent_metadata"]["target_exercise_id"] == target_id


@pytest.mark.parametrize(
    ("query", "language", "expected_question", "expected_candidates"),
    [
        (
            "y raise",
            "en",
            "Did you mean",
            ("Band Y-Raise", "Cable Y-Raise", "Incline Y-Raise (Dumbbell)"),
        ),
        (
            "واي رفعة",
            "ar",
            "هل تقصد",
            ("Band Y-Raise", "Cable Y-Raise", "Incline Y-Raise (Dumbbell)"),
        ),
    ],
)
def test_ambiguous_exercise_names_ask_in_the_players_language(
    real_library_store, query, language, expected_question, expected_candidates
):
    if language == "ar":
        _insert_name_alias(real_library_store, "1017", "واي رفعة")
        _insert_name_alias(real_library_store, "3541", "واي رفعة")
        _insert_name_alias(real_library_store, "mayos:3", "واي رفعة")
    reply = _catalog_search_reply(real_library_store, query, language)

    assert expected_question in reply["response_content"]
    assert all(name in reply["response_content"] for name in expected_candidates)


@pytest.mark.parametrize("program_contains_match", [False, True])
def test_arabic_y_raise_swap_clarifies_unless_the_program_has_a_candidate(
    real_library_store, program_contains_match
):
    from types import SimpleNamespace

    from agent import assistant_graph

    _insert_name_alias(real_library_store, "1017", "واي رفعة")
    _insert_name_alias(real_library_store, "3541", "واي رفعة")
    _insert_name_alias(real_library_store, "mayos:3", "واي رفعة")
    curated_entry = real_library_store.get_exercise_library_entry("3541")
    _insert_matching_exercise(
        real_library_store, "arabic-swap-source", "Cable Lateral Raise", curated_entry
    )

    source = SimpleNamespace(
        exercise_id="arabic-swap-source", exercise_name="Cable Lateral Raise"
    )
    day = SimpleNamespace(day_name="Shoulders", exercises=[source])
    program = SimpleNamespace(days=[day])
    if program_contains_match:
        day.exercises.append(
            SimpleNamespace(exercise_id="3541", exercise_name=curated_entry["name"])
        )
    classification = assistant_graph.ArabicIntentClassification(
        intent="exercise_substitution",
        source_exercise="Cable Lateral Raise",
        target_exercise="واي رفعة",
    )
    query = "بدل Cable Lateral Raise ب واي رفعة"

    route = assistant_graph._classify_arabic_swap(
        query, classification, program, real_library_store
    )
    if program_contains_match:
        assert route["intent"] == "exercise_substitution"
        assert route["intent_metadata"]["target_exercise_id"] == "3541"
    else:
        reply = assistant_graph.arabic_swap_clarification_node(
            {"intent_metadata": route["intent_metadata"]}
        )
        assert route["intent"] == "arabic_swap_clarification"
        assert "هل تقصد" in reply["response_content"]
        assert "Band Y-Raise" in reply["response_content"]
        assert "Incline Y-Raise (Dumbbell)" in reply["response_content"]
        assert "Cable Y-Raise" in reply["response_content"]


def test_arabic_swap_keeps_a_fuzzy_english_target_match(real_library_store):
    from types import SimpleNamespace

    from agent import assistant_graph

    target = real_library_store.get_exercise_library_entry("150")
    source_id = "arabic-fuzzy-swap-source"
    _insert_matching_exercise(real_library_store, source_id, "Cable Row", target)

    source = SimpleNamespace(exercise_id=source_id, exercise_name="Cable Row")
    day = SimpleNamespace(day_name="Back", exercises=[source])
    program = SimpleNamespace(days=[day])
    classification = assistant_graph.ArabicIntentClassification(
        intent="exercise_substitution",
        source_exercise="Cable Row",
        target_exercise="lat pulldwon",
    )
    query = "بدل Cable Row ب lat pulldwon"

    route = assistant_graph._classify_arabic_swap(
        query, classification, program, real_library_store
    )

    if route["intent"] == "exercise_substitution":
        assert route["intent_metadata"]["target_exercise_id"] == "150"
    else:
        assert route["intent"] == "arabic_swap_clarification"
        candidates = route["intent_metadata"]["clarification_candidates"]
        assert "150" in {candidate["id"] for candidate in candidates}
        reply = assistant_graph.arabic_swap_clarification_node(
            {"intent_metadata": route["intent_metadata"]}
        )
        assert "هل تقصد" in reply["response_content"]
        assert target["name"] in reply["response_content"]


def test_farmer_carry_plural_still_scopes_the_curated_exercise(real_library_store):
    from types import SimpleNamespace

    from agent.context_router import _program_scopes

    exercise = real_library_store.get_exercise_library_entry("2133")
    day = SimpleNamespace(
        day_name="Day 1",
        week_order=1,
        day_order=1,
        exercises=[
            SimpleNamespace(exercise_id="2133", exercise_name=exercise["name"])
        ],
    )
    program = SimpleNamespace(days=[day])
    ledger = SimpleNamespace(
        get_active_program=lambda: program,
        get_program_position=lambda _program: SimpleNamespace(current_week=1),
    )

    assert _program_scopes("How many sets for farmers carry?", ledger, real_library_store) == [
        {"exercise_id": "2133"}
    ]


def test_unresolved_near_miss_suggests_only_safe_closest_names(seed_store, tmp_path, monkeypatch):
    from agent import assistant_graph
    from database.schema.definitions import EMBEDDING_DIM

    _seed_name_matching_library(seed_store, tmp_path)

    class FixedEmbedding:
        def embed_query(self, _text):
            return [1.0] + [0.0] * (EMBEDDING_DIM - 1)

    monkeypatch.setattr(assistant_graph, "EMBED_MODEL", FixedEmbedding())
    reply = _catalog_search_reply(seed_store, "pendulum squat", "en")

    assert "No exercises matching 'pendulum squat' were found." in reply["response_content"]
    assert "Closest names:" in reply["response_content"]
    assert "Pendulum Squat" not in reply["response_content"]


def test_current_exercise_names_batches_visibility_and_matches_per_id_behavior(fresh_store):
    import json
    from database.exercise_resolution import exercise_display_join

    ledger = fresh_store.ledger
    with fresh_store.catalog_locked() as conn:
        library_id = str(conn.execute("SELECT id FROM exercises LIMIT 1").fetchone()[0])
        conn.execute(
            "INSERT INTO coach_exercises "
            "(id, coach_account_id, name, created_at) VALUES (?, ?, ?, datetime('now'))",
            ("coach-own", "coach-a", "Coach A movement"),
        )
        conn.execute(
            "INSERT INTO coach_exercises "
            "(id, coach_account_id, name, created_at) VALUES (?, ?, ?, datetime('now'))",
            ("coach-history", "coach-b", "Historical Coach movement"),
        )
        conn.commit()
    ledger.save_training_program(
        {
            "program_name": "History fixture",
            "weekly_frequency": 1,
            "split_type": "custom",
            "days": [{"day_name": "Day 1", "day_order": 1, "exercises": [
                {"exercise_id": "coach-history", "target_sets": 3,
                 "target_reps_min": 5, "target_reps_max": 8}
            ]}],
        }
    )

    input_ids = [
        library_id,
        "coach-own",
        "coach-history",
        "unknown",
        library_id,
        None,
        "",
    ]

    def old_per_id_resolution(coach_id):
        visible_ids = []
        for raw_id in sorted({str(value) for value in input_ids if value}):
            if fresh_store.catalog_conn.execute(
                "SELECT 1 FROM exercises WHERE id = ?", (raw_id,)
            ).fetchone():
                visible_ids.append(raw_id)
            elif ledger.has_exercise_in_program_history(raw_id):
                visible_ids.append(raw_id)
            elif coach_id:
                owner = fresh_store.catalog_conn.execute(
                    "SELECT coach_account_id FROM coach_exercises WHERE id = ?", (raw_id,)
                ).fetchone()
                if owner and str(owner[0]) == coach_id:
                    visible_ids.append(raw_id)
        return {
            str(row[0]): row[1]
            for row in ledger.conn.execute(
                "SELECT ids.id, COALESCE(edn.display_name, e.name, ce.name) FROM "
                "(SELECT value AS id FROM json_each(?)) ids "
                f"{exercise_display_join('ids.id')} "
                "WHERE COALESCE(edn.display_name, e.name, ce.name) IS NOT NULL",
                (json.dumps(visible_ids),),
            ).fetchall()
        }

    for coach_id in ("coach-a", "coach-b", "coach-c"):
        actual = ledger._current_exercise_names(input_ids, coach_id)
        assert actual == old_per_id_resolution(coach_id)
        assert library_id in actual
        assert "unknown" not in actual
    assert "coach-own" in ledger._current_exercise_names(input_ids, "coach-a")
    assert "coach-own" not in ledger._current_exercise_names(input_ids, "coach-b")
    assert "coach-history" in ledger._current_exercise_names(input_ids, "coach-c")
    assert ledger._current_exercise_names(None, "coach-a") == {}
    assert ledger._current_exercise_names([], "coach-a") == {}


#: Owner-supplied demo media for authored exercises (uploaded to the media store).
AUTHORED_MEDIA = {
    "mayos:2": ("images/mayos-2-bayesian-curl.jpg", "videos/mayos-2-bayesian-curl.gif"),
    "mayos:3": ("images/mayos-3-cable-y-raise.jpg", "videos/mayos-3-cable-y-raise.gif"),
}


def test_mayos_authored_staples_are_searchable_and_have_reviewable_details(seed_store, tmp_path):
    from database.schema.definitions import EMBEDDING_DIM

    fresh_store = seed_store
    _seed_minimal_library(fresh_store, tmp_path / "seed.csv")

    # The cable Kelso shrug is hidden as a duplicate of the dumbbell Kelso shrug (305):
    # still readable by id for existing programs, never offered in search.
    kelso = fresh_store.get_exercise_library_detail("mayos:1")
    assert kelso["provenance"] == "MAYOS"
    assert fresh_store.is_exercise_library_exercise_visible("mayos:1") is False
    assert all(result["id"] != "mayos:1" for result in fresh_store.find_exercises_by_name("kelso shrug"))

    expected = {
        "mayos:2": ("Bayesian Curl", "bayesian curl", "upper arms", "biceps", ("forearms",), "cable"),
        "mayos:3": ("Cable Y-Raise", "cable y raise", "shoulders", "delts", ("traps",), "cable"),
        "mayos:4": ("Machine Hip Thrust", "machine hip thrust", "upper legs", "glutes", ("hamstrings",), "leverage machine"),
        "mayos:5": ("Backpack Lateral Raise", "backpack lateral raise", "shoulders", "delts", ("traps",), "body weight"),
        "mayos:6": ("Prone T-Raise", "prone t raise", "shoulders", "delts", ("rhomboids", "traps"), "body weight"),
        "mayos:7": ("Backpack Reverse Curl", "backpack reverse curl", "lower arms", "forearms", ("biceps",), "body weight"),
        "mayos:8": ("Backpack Wrist Curl", "backpack wrist curl", "lower arms", "forearms", (), "body weight"),
        "mayos:9": ("Single-Leg Bodyweight RDL", "single leg rdl", "upper legs", "hamstrings", ("glutes",), "body weight"),
        "mayos:10": ("Front Plank", "front plank", "waist", "abs", ("glutes", "obliques"), "body weight"),
    }
    query_vector = [1.0] + [0.0] * (EMBEDDING_DIM - 1)
    for exercise_id, (display_name, alias, body_part, target, secondary, equipment) in expected.items():
        detail = fresh_store.get_exercise_library_detail(exercise_id)
        assert detail["name"] == display_name
        assert detail["body_part"] == body_part
        assert detail["primary_muscles"] == [target]
        assert tuple(detail["secondary_muscles"]) == secondary
        assert detail["equipment"] == equipment
        assert detail["instructions"]
        assert len(detail["instructions"].splitlines()) in (3, 4)
        expected_media = AUTHORED_MEDIA.get(exercise_id, (None, None))
        assert (detail["image_path"], detail["gif_path"]) == expected_media
        assert detail["provenance"] == "MAYOS"
        assert any(result["id"] == exercise_id for result in fresh_store.find_exercises_by_name(alias))

        assert any(
            result["id"] == exercise_id
            for result in fresh_store.search_similar_exercises(query_vector, limit=20)
        )


def test_real_front_plank_search_returns_front_plank_first(real_library_store):
    matches = real_library_store.find_exercises_by_name("front plank", limit=5)

    assert matches
    assert matches[0]["id"] == "mayos:10"
    assert matches[0]["name"] == "Front Plank"


def test_bodyweight_player_swap_crunch_for_front_plank_chooses_plain_front_plank(
    real_library_store, monkeypatch
):
    from agent.assistant_graph import stream_assistant_turn
    from langchain_core.messages import HumanMessage
    from tests.fakes.chat_model import ScriptedChatModel

    real_library_store.ledger.upsert_player_profile({"equipment_access": "Bodyweight only"})
    real_library_store.ledger.save_training_program(
        {
            "program_name": "Bodyweight Plan",
            "weekly_frequency": 1,
            "split_type": "Full Body",
            "days": [
                {
                    "day_name": "Full Body 1",
                    "day_order": 1,
                    "exercises": [
                        {
                            "exercise_id": "mayos:5",
                            "target_sets": 3,
                            "target_reps_min": 10,
                            "target_reps_max": 15,
                            "target_rpe": 8.0,
                        },
                        {
                            "exercise_id": "mayos:9",
                            "target_sets": 3,
                            "target_reps_min": 8,
                            "target_reps_max": 12,
                            "target_rpe": 8.0,
                        },
                        {
                            "exercise_id": "274",
                            "target_sets": 3,
                            "target_reps_min": 12,
                            "target_reps_max": 20,
                            "target_rpe": 8.0,
                        },
                    ],
                }
            ],
        }
    )
    monkeypatch.setattr(
        "agent.assistant_graph.llm",
        ScriptedChatModel([], default_turn="Swapped Crunch for Front Plank."),
    )
    state = {
        "messages": [HumanMessage(content="swap crunch for front plank")],
        "trainee_id": "issue-1108",
        "player_account_id": "00000000-0000-4000-8000-000000001108",
        "coach_tone": "Direct",
        "custom_instructions": "",
        "telemetry_context": "",
        "intent": None,
        "intent_metadata": {},
        "program_updated": False,
        "response_content": None,
    }

    "".join(
        stream_assistant_turn(
            state, ledger=real_library_store.ledger, store=real_library_store
        )
    )

    assert state["program_updated"] is True
    active_program = real_library_store.ledger.get_active_program()
    exercise_ids = [ex.exercise_id for ex in active_program.days[0].exercises]
    assert "mayos:10" in exercise_ids
    assert "274" not in exercise_ids


def test_curation_names_and_aliases_are_upserted_on_each_seed(seed_store, tmp_path):
    fresh_store = seed_store
    seed_path = tmp_path / "seed.csv"
    curation_path = tmp_path / "curation.csv"
    _write_curation(curation_path, [("mayos:1", "Kelso shrug", "Older Kelso", "older kelso")])
    _seed_minimal_library(fresh_store, seed_path, curation_path)

    assert fresh_store.get_exercise_library_entry("mayos:1")["name"] == "Older Kelso"
    assert any(match["id"] == "mayos:1" for match in fresh_store.find_exercises_by_name("older kelso"))

    _write_curation(curation_path, [("mayos:1", "Kelso shrug", "Kelso Shrug", "kelso shrug")])
    fresh_store.initialize_and_seed(seed_path, curation_path)

    assert fresh_store.get_exercise_library_entry("mayos:1")["name"] == "Kelso Shrug"
    assert any(
        match["id"] == "mayos:1"
        for match in fresh_store.find_exercises_by_name("kelso shrug", limit=10)
    )
    assert all(
        match["id"] != "mayos:1"
        for match in fresh_store.find_exercises_by_name("older kelso", limit=10)
    )


def test_hidden_duplicate_resolves_to_kept_display_name_and_is_not_searchable(seed_store, tmp_path):
    seed_path = tmp_path / "seed.csv"
    with seed_path.open("w", newline="", encoding="utf-8") as seed_file:
        writer = csv.writer(seed_file)
        writer.writerow(
            ["id", "name", "bodyPart", "target", "equipment", "image_path", "gif_path", "instructions"]
        )
        writer.writerows([
            ["9001", "cable row duplicate", "back", "lats", "cable", None, None, "Duplicate row."],
            ["9002", "seated cable row", "back", "lats", "cable", None, None, "Kept row."],
        ])
    curation_path = tmp_path / "curation.csv"
    _write_curated_rows(
        curation_path,
        [
            ["9001", "cable row duplicate", "", "duplicate cable row", "", "", "", "", "TRUE", "9002"],
            ["9002", "seated cable row", "Seated Cable Row", "", "", "", "", "", "False", ""],
        ],
    )

    seed_store.initialize_and_seed(seed_path, curation_path)

    assert seed_store.get_exercise_library_entry("9001")["name"] == "Seated Cable Row"
    assert seed_store.get_exercise_library_detail("9001")["name"] == "Seated Cable Row"
    assert seed_store.is_exercise_library_exercise_visible("9001") is False
    assert seed_store.is_exercise_library_exercise_visible("9002") is True
    assert all(match["id"] != "9001" for match in seed_store.find_exercises_by_name("duplicate cable row"))


@pytest.mark.parametrize(
    ("hidden", "duplicate_of", "extra_rows", "message"),
    [
        ("maybe", "", [], "invalid hidden value 'maybe'"),
        ("true", "missing-id", [], "missing duplicate_of value 'missing-id'"),
        ("", "9002", [], "while hidden is false"),
        (
            "true",
            "9002",
            [["9002", "other row", "", "", "", "", "", "", "true", "9001"]],
            "hidden duplicate_of target '9002'",
        ),
    ],
)
def test_invalid_hidden_duplicate_curation_fails_load(
    seed_store, tmp_path, hidden, duplicate_of, extra_rows, message
):
    seed_path = tmp_path / "seed.csv"
    _seed_minimal_library(seed_store, seed_path)
    seed_store.catalog_conn.execute(
        "INSERT INTO exercises (id, name, body_part, target_muscle, equipment) "
        "VALUES ('9002', 'other row', 'back', 'lats', 'cable')"
    )
    seed_store.catalog_conn.commit()
    curation_path = tmp_path / "curation.csv"
    _write_curated_rows(
        curation_path,
        [["9001", "cable row", "", "", "", "", "", "", hidden, duplicate_of], *extra_rows],
    )

    with pytest.raises(ValueError, match=message):
        seed_store.initialize_and_seed(seed_path, curation_path)


def test_loading_fails_when_a_staple_is_hidden(seed_store, tmp_path):
    seed_path = tmp_path / "seed.csv"
    _seed_minimal_library(seed_store, seed_path)
    curation_path = tmp_path / "curation.csv"
    _write_curated_rows(
        curation_path,
        [["mayos:2", "Bayesian curl", "", "", "", "", "", "", "true", ""]],
    )

    with pytest.raises(ValueError, match="line 2 id 'mayos:2'.*Staple exercise hidden"):
        seed_store.initialize_and_seed(seed_path, curation_path)


def test_semantic_search_excludes_hidden_exercises(seed_store, tmp_path, seed_exercise_curation):
    from database.schema.definitions import EMBEDDING_DIM

    _seed_minimal_library(seed_store, tmp_path / "seed.csv")
    query_vector = [1.0] + [0.0] * (EMBEDDING_DIM - 1)
    visible_results = seed_store.search_similar_exercises(query_vector, limit=20)
    assert "9001" in {result["id"] for result in visible_results}

    seed_exercise_curation(seed_store, {"9001": {"hidden": True}})

    results = seed_store.search_similar_exercises(query_vector, limit=20)

    assert "9001" not in {result["id"] for result in results}


def test_semantic_search_keeps_excluding_behind_the_neck_rows_with_display_names(seed_store, tmp_path):
    from database.schema.definitions import EMBEDDING_DIM

    seed_path = tmp_path / "seed.csv"
    with seed_path.open("w", newline="", encoding="utf-8") as seed_file:
        writer = csv.writer(seed_file)
        writer.writerow(
            ["id", "name", "bodyPart", "target", "equipment", "image_path", "gif_path", "instructions"]
        )
        writer.writerow(
            ["9201", "smith behind neck press", "shoulders", "delts", "smith machine", None, None, "Press."]
        )
    curation_path = tmp_path / "curation.csv"
    _write_curated_rows(
        curation_path,
        [["9201", "smith behind neck press", "Behind-the-Neck Press (Smith Machine)", "", "", "", "", "", "", ""]],
    )
    seed_store.initialize_and_seed(seed_path, curation_path)

    results = seed_store.search_similar_exercises([1.0] + [0.0] * (EMBEDDING_DIM - 1), limit=20)

    assert "9201" not in {result["id"] for result in results}


def test_primary_muscle_curation_is_searchable_and_returned_in_detail(
    seed_store, tmp_path, seed_exercise_curation
):
    from database.exercise_library.filters import ExerciseFilters

    seed_path = tmp_path / "seed.csv"
    _seed_minimal_library(seed_store, seed_path)
    seed_exercise_curation(seed_store, {"9001": {"primary_muscle": "Upper Back"}})

    matches = seed_store.find_exercises_by_name(
        "", filters=ExerciseFilters(primary_muscles=("Upper Back",))
    )

    assert [match["id"] for match in matches] == ["9001"]
    assert matches[0]["primary_muscle"] == "Upper Back"
    assert seed_store.get_exercise_library_detail("9001")["primary_muscle"] == "Upper Back"


def test_curation_rejects_primary_muscle_outside_vocabulary(
    seed_store, tmp_path, seed_exercise_curation
):
    _seed_minimal_library(seed_store, tmp_path / "seed.csv")
    with pytest.raises(ValueError, match="line 2 id '9001'.*'Middle Back'"):
        seed_exercise_curation(
            seed_store, {"9001": {"primary_muscle": "Middle Back"}}
        )


@pytest.mark.parametrize(
    "fields, invalid_action",
    [
        ({"primary_action": "Knee Curl"}, "Knee Curl"),
        ({"secondary_actions": ["Knee Curl"]}, "Knee Curl"),
    ],
)
def test_curation_rejects_action_outside_vocabulary(
    seed_store, tmp_path, seed_exercise_curation, fields, invalid_action
):
    _seed_minimal_library(seed_store, tmp_path / "seed.csv")

    with pytest.raises(
        ValueError,
        match=f"line 2 id '9001'.*{invalid_action!r}",
    ):
        seed_exercise_curation(seed_store, {"9001": fields})


def test_curation_rejects_unknown_load_type_with_source_row_context(seed_store, tmp_path):
    curation_path = tmp_path / "bad-load-type.csv"
    seed_path = tmp_path / "seed.csv"
    _write_curated_rows(
        curation_path,
        [["9001", "cable row", "", "", "", "", "", "hydraulic", "", ""]],
    )

    with pytest.raises(ValueError, match="line 2 id '9001'.*'hydraulic'"):
        _seed_minimal_library(seed_store, seed_path, curation_path)


def test_curation_rejects_load_type_for_non_machine_equipment(seed_store, tmp_path):
    curation_path = tmp_path / "non-machine-load-type.csv"
    seed_path = tmp_path / "seed.csv"
    _write_curated_rows(
        curation_path,
        [["9001", "cable row", "", "", "", "", "", "selectorized", "", ""]],
    )

    with pytest.raises(ValueError, match="line 2 id '9001'.*'selectorized'.*non-Machine"):
        _seed_minimal_library(seed_store, seed_path, curation_path)


def test_curation_rows_for_exercises_outside_the_library_are_ignored(seed_store, tmp_path):
    curation_path = tmp_path / "rows-outside-library.csv"
    _write_curated_rows(
        curation_path,
        [
            ["9101", "lever chest press", "Chest Press (Machine)", "", "", "", "", "selectorized", "", ""],
            ["9102", "lever chest press v. 2", "", "", "", "", "", "", "true", "9103"],
        ],
    )

    _seed_minimal_library(seed_store, tmp_path / "seed.csv", curation_path)

    assert seed_store.get_exercise_library_entry("9001")["name"] == "Cable Row"
    assert seed_store.get_exercise_library_entry("9101") is None


def test_machine_load_type_is_curated_and_returned_by_search_and_detail(seed_store, tmp_path):
    from database.exercise_library.filters import ExerciseFilters

    seed_path = tmp_path / "machine-seed.csv"
    with seed_path.open("w", newline="", encoding="utf-8") as seed_file:
        writer = csv.writer(seed_file)
        writer.writerow(
            ["id", "name", "bodyPart", "target", "equipment", "image_path", "gif_path", "instructions"]
        )
        writer.writerow(["9100", "Machine press", "Chest", "Chest", "Leverage Machine", "", "", ""])
    curation_path = tmp_path / "machine-curation.csv"
    _write_curated_rows(
        curation_path,
        [["9100", "Machine press", "", "", "", "", "", "plate_loaded", "", ""]],
    )
    seed_store.initialize_and_seed(seed_path, curation_path)

    matches = seed_store.find_exercises_by_name(
        "", filters=ExerciseFilters(load_types=("plate_loaded",))
    )

    assert [match["id"] for match in matches] == ["9100"]
    assert matches[0]["equipment_category"] == "Machine"
    assert matches[0]["load_type"] == "plate_loaded"
    detail = seed_store.get_exercise_library_detail("9100")
    assert detail["equipment_category"] == "Machine"
    assert detail["load_type"] == "plate_loaded"


def test_empty_curation_file_uses_title_case_source_names(seed_store, tmp_path):
    fresh_store = seed_store
    curation_path = tmp_path / "empty-curation.csv"
    _write_curation(curation_path, [])
    _seed_minimal_library(fresh_store, tmp_path / "seed.csv", curation_path)

    assert fresh_store.get_exercise_library_entry("9001")["name"] == "Cable Row"
    assert any(
        match["id"] == "9001" and match["name"] == "Cable Row"
        for match in fresh_store.find_exercises_by_name("cable row")
    )


def test_existing_vectors_backfill_tracking_without_loading_embedding_model(seed_store, monkeypatch, tmp_path):
    from database.exercise_library import embeddings

    fresh_store = seed_store
    _seed_minimal_library(fresh_store, tmp_path / "seed.csv")
    fresh_store.catalog_conn.execute("DROP TABLE exercise_embedding_sources")
    fresh_store.catalog_conn.commit()

    def unexpected_model_load():
        pytest.fail("Existing exercise vectors should not require the embedding model.")

    monkeypatch.setattr(embeddings, "_load_embedding_model", unexpected_model_load)
    fresh_store.initialize_and_seed(tmp_path / "seed.csv")

    assert fresh_store.get_exercise_library_entry("mayos:1")["name"] == "Kelso Shrug"


def test_existing_display_name_schema_is_upgraded_on_catalog_startup(tmp_path):
    import sqlite3

    from database.database_manager import DatabaseManager

    catalog_path = tmp_path / "old-catalog.db"
    conn = sqlite3.connect(catalog_path)
    conn.executescript("""
        CREATE TABLE exercises (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            body_part TEXT NOT NULL,
            target_muscle TEXT NOT NULL,
            equipment TEXT NOT NULL,
            image_path TEXT,
            gif_path TEXT,
            instructions TEXT
        );
        CREATE TABLE exercise_display_names (
            exercise_id TEXT PRIMARY KEY,
            display_name TEXT NOT NULL
        );
        INSERT INTO exercises (id, name, body_part, target_muscle, equipment)
        VALUES ('legacy', 'cable row', 'Back', 'lats', 'cable');
        INSERT INTO exercise_display_names (exercise_id, display_name)
        VALUES ('legacy', 'Legacy Display');
    """)
    conn.commit()
    conn.close()

    store = DatabaseManager(
        catalog_path=catalog_path,
        ledgers_dir=tmp_path / "users",
        backups_dir=tmp_path / "backups",
    )
    try:
        store.create_catalog_schema()
        assert store.get_exercise_library_entry("legacy")["name"] == "Cable Row"
    finally:
        if store.ledger_conn is not None:
            store.ledger_conn.close()
        store.catalog_conn.close()


@pytest.mark.parametrize(
    "query",
    ["frontal lat pulldown", "lat pull-down", "lat pulldown", "wide grip pulldown"],
)
def test_pulldown_aliases_return_display_names(fresh_store, query):
    fresh_store.initialize_and_seed()

    matches = fresh_store.find_exercises_by_name(
        query, limit=10, target_muscle="lats"
    )

    assert "150" in {match["id"] for match in matches}
    assert {match["name"] for match in matches if match["id"] == "150"} == {
        "Lat Pulldown (Cable)"
    }


def test_equipment_access_filters_name_tier_before_limit(fresh_store):
    fresh_store.initialize_and_seed()
    fresh_store.catalog_conn.executemany(
        "INSERT INTO exercises (id, name, body_part, target_muscle, equipment) VALUES (?, ?, ?, ?, ?)",
        [(f"equipment-test-{index}", f"FixZ Calf Raise BW {index:02}", "Lower Legs", "Calves", "body weight")
         for index in range(10)]
        + [("equipment-test-available", "FixZ Calf Raise Dumbbell Option", "Lower Legs", "Calves", "dumbbell")],
    )
    fresh_store.catalog_conn.commit()

    matches = fresh_store.find_exercises_by_name(
        "fixz calf raise", limit=10, equipment_access="Commercial gym"
    )

    assert "equipment-test-available" in {match["id"] for match in matches}
    assert all(match["equipment"] != "body weight" for match in matches)


@pytest.mark.parametrize("query", ["pendulum squat", "kelso shrug", "bayesian curl"])
def test_near_miss_names_do_not_resolve(fresh_store, query, request):
    if query == "kelso shrug":
        # Preserve the real look-alike row 329 rather than passing because the
        # licensed candidate is absent from the synthetic catalog.
        fresh_store = request.getfixturevalue("real_library_store")
    fresh_store.initialize_and_seed()

    assert all(
        match["id"] not in {"744", "329", "190"}
        for match in fresh_store.find_exercises_by_name(query, limit=10)
    )


def test_confirmed_staples_use_display_names_in_library_reads(fresh_store):
    fresh_store.initialize_and_seed()
    expected = {
        "2330": ("Standing Cable Pulldown (Cable)", "standing cable pulldown"),
        "150": ("Lat Pulldown (Cable)", "frontal lat pulldown"),
        "596": ("Pec Deck (Machine)", "pec deck"),
        "602": ("Reverse Pec Deck (Machine)", "reverse pec deck"),
        "3562": ("Hip Thrust (Barbell)", "barbell hip thrust"),
        "757": ("Incline Bench Press (Smith Machine)", "smith incline press"),
        "175": ("Kneeling Crunch (Cable)", "cable crunch"),
        "3541": ("Incline Y-Raise (Dumbbell)", "incline db y raise"),
        "318": ("Incline Curl (Dumbbell)", "incline db curl"),
        "598": ("Hip Adduction (Machine)", "hip adduction"),
    }

    for exercise_id, (display_name, alias) in expected.items():
        entry = fresh_store.get_exercise_library_entry(exercise_id)
        matches = fresh_store.find_exercises_by_name(alias, limit=10)
        assert entry["name"] == display_name
        assert any(
            match["id"] == exercise_id and match["name"] == display_name
            for match in matches
        )


def test_curated_names_are_reapplied_on_catalog_startup(fresh_store, tmp_path: Path):
    exercise_ids = ("2330", "150", "596", "602", "3562", "757", "175", "3541", "318", "598")
    placeholders = ", ".join("?" for _ in exercise_ids)
    fresh_store.catalog_conn.execute(
        f"DELETE FROM exercise_aliases WHERE exercise_id IN ({placeholders})", exercise_ids
    )
    fresh_store.catalog_conn.execute(
        f"DELETE FROM exercise_display_names WHERE exercise_id IN ({placeholders})", exercise_ids
    )
    fresh_store.catalog_conn.commit()

    from database.database_manager import DatabaseManager

    startup_store = DatabaseManager(
        catalog_path=fresh_store.catalog_path,
        ledgers_dir=tmp_path / "startup-users",
        backups_dir=tmp_path / "startup-backups",
    )
    try:
        assert startup_store.get_exercise_library_entry("2330")["name"] == "Standing Cable Pulldown (Cable)"
        assert "150" in {match["id"] for match in startup_store.find_exercises_by_name("frontal lat pulldown")}
        assert "2330" in {
            match["id"] for match in startup_store.find_exercises_by_name("standing cable pulldown")
        }
    finally:
        if startup_store.ledger_conn is not None:
            startup_store.ledger_conn.close()
        startup_store.catalog_conn.close()


def test_program_and_coach_exercise_list_use_display_name(fresh_store):
    from service.dashboard import logged_exercises

    fresh_store.initialize_and_seed()
    fresh_store.ledger.save_training_program(
        {
            "program_name": "Name display test",
            "weekly_frequency": 1,
            "split_type": "custom",
            "days": [
                {
                    "day_name": "Day 1",
                    "day_order": 1,
                    "exercises": [
                        {"exercise_id": "2330"},
                        {"exercise_id": "150"},
                        {"exercise_id": "596"},
                    ],
                }
            ],
        }
    )
    fresh_store.ledger.conn.execute(
        "INSERT INTO workout_sessions (id, session_date, split_name, started_at) "
        "VALUES ('session', '2026-09-30', 'Day 1', '2026-09-30T09:00:00Z')"
    )
    fresh_store.ledger.conn.execute(
        "INSERT INTO workout_sets (id, session_id, exercise_id, set_index, weight_kg, reps, "
        "is_warmup, logged_at) VALUES ('set', 'session', '2330', 1, 40, 10, 0, '2026-09-30T09:10:00Z')"
    )
    fresh_store.ledger.conn.commit()

    assert fresh_store.ledger.get_active_program().days[0].exercises[0].exercise_name == (
        "Standing Cable Pulldown (Cable)"
    )
    assert logged_exercises(
        fresh_store, fresh_store.ledger.ledger_id, ledger=fresh_store.ledger
    ) == [{"id": "2330", "name": "Standing Cable Pulldown (Cable)"}]


def test_reseeding_upserts_source_rows_and_replaces_curated_aliases(fresh_store, tmp_path: Path):
    fresh_store.initialize_and_seed()
    original = fresh_store.catalog_conn.execute(
        "SELECT id, name, body_part, target_muscle, equipment, image_path, gif_path, instructions "
        "FROM exercises WHERE id = '2330'"
    ).fetchone()
    fresh_store.ledger.conn.execute(
        "INSERT INTO workout_sessions (id, session_date, split_name, started_at) "
        "VALUES ('seed-history', '2026-09-30', 'Pull', '2026-09-30T09:00:00Z')"
    )
    fresh_store.ledger.conn.execute(
        "INSERT INTO workout_sets (id, session_id, exercise_id, set_index, weight_kg, reps, "
        "is_warmup, logged_at) VALUES ('seed-set', 'seed-history', '2330', 1, 40, 10, 0, "
        "'2026-09-30T09:10:00Z')"
    )
    fresh_store.ledger.conn.commit()
    fresh_store.catalog_conn.execute(
        "INSERT INTO exercises VALUES ('keep', 'Keep row', 'Back', 'Lats', 'cable', NULL, NULL, '')"
    )
    fresh_store.catalog_conn.execute(
        "UPDATE exercises SET name = 'stale name' WHERE id = '2330'"
    )
    fresh_store.catalog_conn.execute(
        "UPDATE exercise_display_names SET display_name = 'Stale Display' WHERE exercise_id = '2330'"
    )
    fresh_store.catalog_conn.execute(
        "DELETE FROM exercise_aliases WHERE exercise_id = '2330'"
    )
    fresh_store.catalog_conn.commit()

    seed_path = tmp_path / "seed.csv"
    with seed_path.open("w", newline="", encoding="utf-8") as seed_file:
        writer = csv.writer(seed_file)
        writer.writerow(
            ["id", "name", "bodyPart", "target", "equipment", "image_path", "gif_path", "instructions"]
        )
        writer.writerow(original)

    fresh_store.initialize_and_seed(seed_path)
    first_alias_count = fresh_store.catalog_conn.execute(
        "SELECT COUNT(*) FROM exercise_aliases WHERE exercise_id = '2330'"
    ).fetchone()[0]
    fresh_store.initialize_and_seed(seed_path)

    restored = fresh_store.catalog_conn.execute(
        "SELECT id, name, image_path, gif_path FROM exercises WHERE id = '2330'"
    ).fetchone()
    assert restored == ("2330", original[1], original[5], original[6])
    assert fresh_store.catalog_conn.execute(
        "SELECT COUNT(*) FROM exercises WHERE id = 'keep'"
    ).fetchone()[0] == 1
    assert fresh_store.get_exercise_library_entry("2330")["name"] == "Standing Cable Pulldown (Cable)"
    assert "2330" in {
        match["id"] for match in fresh_store.find_exercises_by_name("standing cable pulldown")
    }
    assert fresh_store.ledger.conn.execute(
        "SELECT exercise_id FROM workout_sets WHERE id = 'seed-set'"
    ).fetchone()[0] == "2330"
    assert first_alias_count > 0
    assert fresh_store.catalog_conn.execute(
        "SELECT COUNT(*) FROM exercise_aliases WHERE exercise_id = '2330'"
    ).fetchone()[0] == first_alias_count


def test_seed_normalizes_source_names_and_preserves_ids_and_media(fresh_store, tmp_path: Path):
    fresh_store.initialize_and_seed()
    existing_media = fresh_store.catalog_conn.execute(
        "SELECT id, image_path, gif_path FROM exercises WHERE id = '2330'"
    ).fetchone()
    fresh_store.catalog_conn.executemany(
        "INSERT INTO exercises (id, name, body_part, target_muscle, equipment, image_path, gif_path) "
        "VALUES (?, ?, 'Back', 'Lats', 'cable', ?, ?)",
        [
            ("seed-lever", "old lever row", "old-lever-image", "old-lever-gif"),
            ("seed-version", "old version row", "old-version-image", "old-version-gif"),
        ],
    )
    fresh_store.catalog_conn.commit()

    seed_path = tmp_path / "normalized-seed.csv"
    with seed_path.open("w", newline="", encoding="utf-8") as seed_file:
        writer = csv.writer(seed_file)
        writer.writerow(
            ["id", "name", "bodyPart", "target", "equipment", "image_path", "gif_path", "instructions"]
        )
        writer.writerows(
            [
                ["seed-lever", "LeVeR seated row", "Back", "Lats", "cable", "lever-image", "lever-gif", "row"],
                ["seed-version", "Cable Fly v. 2", "Chest", "Pectorals", "cable", "version-image", "version-gif", "fly"],
            ]
        )

    count_before = fresh_store.catalog_conn.execute("SELECT COUNT(*) FROM exercises").fetchone()[0]
    fresh_store.initialize_and_seed(seed_path)
    first_rows = fresh_store.catalog_conn.execute(
        "SELECT id, name, image_path, gif_path FROM exercises WHERE id LIKE 'seed-%' ORDER BY id"
    ).fetchall()
    fresh_store.initialize_and_seed(seed_path)
    second_rows = fresh_store.catalog_conn.execute(
        "SELECT id, name, image_path, gif_path FROM exercises WHERE id LIKE 'seed-%' ORDER BY id"
    ).fetchall()

    assert first_rows == second_rows == [
        ("seed-lever", "machine seated row", "lever-image", "lever-gif"),
        ("seed-version", "Cable Fly", "version-image", "version-gif"),
    ]
    assert fresh_store.catalog_conn.execute("SELECT COUNT(*) FROM exercises").fetchone()[0] == count_before
    assert fresh_store.catalog_conn.execute(
        "SELECT id, image_path, gif_path FROM exercises WHERE id = '2330'"
    ).fetchone() == existing_media


def test_every_curation_file_id_exists_in_the_exercise_library():
    from database.exercise_library.authored import MAYOS_AUTHORED_EXERCISES
    from database.exercise_library.curation import load_exercise_curation
    from database.shared import DEFAULT_CSV_PATH

    if not Path(DEFAULT_CSV_PATH).is_file():
        pytest.skip("Full curation coverage requires optional licensed data/processed_exercises.csv")
    with open(DEFAULT_CSV_PATH, newline="", encoding="utf-8") as seed_file:
        library_ids = {row["id"] for row in csv.DictReader(seed_file)}
    library_ids |= {exercise["id"] for exercise in MAYOS_AUTHORED_EXERCISES}

    assert set(load_exercise_curation()) - library_ids == set()


def test_saved_program_shows_current_names_for_substitutes_and_warmups(fresh_store):
    fresh_store.initialize_and_seed()
    fresh_store.ledger.save_training_program(
        {
            "program_name": "Snapshot names",
            "weekly_frequency": 1,
            "split_type": "custom",
            "days": [
                {
                    "day_name": "Day 1",
                    "day_order": 1,
                    "warmup_exercises": [
                        {"exercise_id": "276", "exercise_name": "dead bug"},
                        {"exercise_id": None, "exercise_name": "Arm circles"},
                    ],
                    "exercises": [
                        {
                            "exercise_id": "150",
                            "suggested_substitutes": [
                                {"exercise_id": "2330", "exercise_name": "Wide-Grip Lat Pulldown"},
                                {"exercise_id": "unknown-id", "exercise_name": "Kept as stored"},
                            ],
                        }
                    ],
                }
            ],
        }
    )

    day = fresh_store.ledger.get_active_program().days[0]

    assert [(s.exercise_id, s.exercise_name) for s in day.exercises[0].suggested_substitutes] == [
        ("2330", "Standing Cable Pulldown (Cable)"),
        ("unknown-id", "Kept as stored"),
    ]
    assert [w.exercise_name for w in day.warmup_exercises] == ["Dead Bug", "Arm circles"]
