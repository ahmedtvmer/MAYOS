"""Public-interface tests for ``agent.exercise_match`` (#1088)."""

from contextlib import contextmanager
import sqlite3
from types import SimpleNamespace

import pytest

from agent.exercise_match import (
    SUBSTITUTION_SOURCE_SIMILARITY_THRESHOLD,
    closest_program_exercise_names,
    history_exercise_matches,
    history_library_matches,
    is_exact_exercise_match,
    library_name_matches,
    library_name_similarity,
    match_program_exercise,
    normalize_arabic_match_text,
    program_exercise_similarity,
    program_has_exercise_named,
    resolve_arabic_history_exercise,
    resolve_arabic_program_exercise,
    resolve_program_exercise,
    resolve_program_exercise_by_whole_words,
    singular_exercise_words,
    target_has_latin_words,
    target_is_name_like,
    target_words_match_library,
    tied_program_exercises,
    translate_arabic_exercise_name,
    unique_library_exercise_id,
    whole_word_library_hits,
    whole_word_name_matches,
)


def _ex(exercise_id: str, name: str) -> SimpleNamespace:
    return SimpleNamespace(exercise_id=exercise_id, exercise_name=name)


def _day(day_name: str, *exercises: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(day_name=day_name, exercises=list(exercises))


def _program(*days: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(days=list(days))


def test_exact_match_wins_ignoring_order_case_and_punctuation():
    barbell_bench = _ex("bb-bench", "Bench Press (Barbell)")
    incline_bench = _ex("inc-bench", "Incline Dumbbell Bench Press")
    days = [_day("Push", incline_bench, barbell_bench)]

    assert is_exact_exercise_match("Barbell Bench Press", "Bench Press (Barbell)")
    assert program_exercise_similarity("Barbell Bench Press", "", barbell_bench) == 1.0

    resolved = resolve_program_exercise(days, "Barbell Bench Press")
    assert resolved.exercise is barbell_bench
    assert resolved.similarity == 1.0
    assert resolved.ambiguous == ()

    ex, day, score = match_program_exercise(days, "barbell bench press")
    assert ex is barbell_bench
    assert day.day_name == "Push"
    assert score == 1.0


def test_all_words_fit_scores_below_exact_and_resolves_unique_exercise():
    incline_db = _ex("inc-db", "Incline Dumbbell Bench Press")
    plank = _ex("plank", "Plank")
    days = [_day("Push", incline_db, plank)]

    score = program_exercise_similarity("incline bench press", "", incline_db)
    assert score == pytest.approx(0.95)

    resolved = resolve_program_exercise(days, "incline bench press")
    assert resolved.exercise is incline_db
    assert resolved.similarity == pytest.approx(0.95)

    whole = resolve_program_exercise_by_whole_words(days, "the incline press")
    assert whole.source == (days[0], incline_db)
    assert whole.candidates == ()


def test_loose_fit_drops_equipment_and_filler_words():
    hip_thrust = _ex("hip-thrust", "Barbell Hip Thrust")
    incline_press = _ex("inc-press", "Incline Dumbbell Press")
    days = [_day("Lower", hip_thrust), _day("Upper", incline_press)]

    assert program_exercise_similarity("hip thrusts on smith", "", hip_thrust) == pytest.approx(0.90)
    resolved = resolve_program_exercise(days, "hip thrusts on smith")
    assert resolved.exercise is hip_thrust
    assert resolved.similarity == pytest.approx(0.90)

    assert program_exercise_similarity("bench press", "", incline_press) == pytest.approx(0.90)
    resolved_press = resolve_program_exercise(days, "bench press")
    assert resolved_press.exercise is incline_press


def test_typo_matches_with_fuzzy_score_above_threshold():
    incline_bench = _ex("inc-bench", "Incline Bench Press")
    calf_raise = _ex("calf", "Standing Calf Raise")
    days = [_day("Push", incline_bench, calf_raise)]

    score = program_exercise_similarity("inclne bench press", "", incline_bench)
    assert SUBSTITUTION_SOURCE_SIMILARITY_THRESHOLD <= score <= 0.89

    resolved = resolve_program_exercise(days, "inclne bench press")
    assert resolved.exercise is incline_bench
    assert resolved.ambiguous == ()


@pytest.mark.parametrize(
    ("request_name", "exercise_name"),
    [
        ("incline bench press", "Decline Bench Press (Barbell)"),
        ("bench press", "Leg Press"),
        ("Preacher Curl", "Seated Leg Curl"),
        ("bench press", "Shoulder Press (Dumbbell)"),
    ],
)
def test_distinguishing_word_conflict_stays_below_threshold(request_name, exercise_name):
    ex = _ex("ex-1", exercise_name)
    score = program_exercise_similarity(request_name, "", ex)
    assert score < SUBSTITUTION_SOURCE_SIMILARITY_THRESHOLD


def test_suggestions_keep_conflicting_close_exercise_while_resolver_rejects_it():
    incline_db = _ex("inc-db", "Incline Dumbbell Press")
    db_press = _ex("db-press", "Dumbbell Press")
    shoulder_press = _ex("sh-press", "Shoulder Press (Dumbbell)")
    chest_fly = _ex("fly", "Chest Fly")
    plank = _ex("plank", "Plank")

    tied_program = _program(
        _day("Chest Day", incline_db, db_press, shoulder_press, chest_fly)
    )
    closest = closest_program_exercise_names(
        tied_program, "Bench Press", limit=3, preferred=[incline_db, db_press]
    )
    assert closest == [
        "Incline Dumbbell Press",
        "Dumbbell Press",
        "Shoulder Press (Dumbbell)",
    ]

    conflict_days = [_day("Upper", shoulder_press, chest_fly, plank)]
    assert closest_program_exercise_names(
        _program(*conflict_days), "Bench Press", limit=3
    )[0] == "Shoulder Press (Dumbbell)"
    assert (
        resolve_program_exercise(conflict_days, "Bench Press").similarity
        < SUBSTITUTION_SOURCE_SIMILARITY_THRESHOLD
    )

    decline_bench = _ex("dec-bench", "Decline Bench Press (Barbell)")
    decline_days = [_day("Push", decline_bench, chest_fly, plank)]
    assert closest_program_exercise_names(
        _program(*decline_days), "incline bench press", limit=3
    )[0] == "Decline Bench Press (Barbell)"
    assert (
        resolve_program_exercise(decline_days, "incline bench press").similarity
        < SUBSTITUTION_SOURCE_SIMILARITY_THRESHOLD
    )


def test_tie_returns_ambiguous_candidates_and_same_exercise_across_days_does_not():
    incline = _ex("inc-bench", "Incline Bench Press")
    decline = _ex("dec-bench", "Decline Bench Press")
    days = [_day("Push A", incline), _day("Push B", decline)]

    resolved = resolve_program_exercise(days, "bench press")
    assert resolved.exercise is None
    assert resolved.more_than_three is False
    assert [item["id"] for item in resolved.ambiguous] == ["inc-bench", "dec-bench"]
    assert match_program_exercise(days, "bench press") == (None, None, 0.0)

    best_score, tied = tied_program_exercises(_program(*days), "bench press")
    assert best_score >= SUBSTITUTION_SOURCE_SIMILARITY_THRESHOLD
    assert [ex.exercise_id for ex in tied] == ["inc-bench", "dec-bench"]

    four_days = [
        _day(f"Day {idx}", _ex(f"crunch-{idx}", f"Crunch Variant {idx}"))
        for idx in range(4)
    ]
    many = resolve_program_exercise(four_days, "crunch")
    assert many.more_than_three is True
    assert len(many.ambiguous) == 3

    whole_many = resolve_program_exercise_by_whole_words(four_days, "crunch")
    assert whole_many.source is None
    assert whole_many.candidates == ()

    repeated_days = [_day("Push A", incline), _day("Push B", incline)]
    single = resolve_program_exercise(repeated_days, "incline bench")
    assert single.exercise is incline
    assert single.day is repeated_days[0]
    assert single.ambiguous == ()


def test_none_when_empty_or_unrelated():
    plank = _ex("plank", "Plank")
    days = [_day("Core", plank)]
    program = _program(*days)

    assert resolve_program_exercise(days, "").exercise is None
    assert resolve_program_exercise([], "Bench Press").exercise is None

    unrelated = resolve_program_exercise(days, "Bulgarian Split Squat")
    assert unrelated.similarity < SUBSTITUTION_SOURCE_SIMILARITY_THRESHOLD
    assert resolve_arabic_program_exercise(program, "Bulgarian Split Squat") is None
    assert resolve_program_exercise_by_whole_words(days, "Bulgarian Split Squat").source is None
    assert program_has_exercise_named(program, "Plank") is True
    assert program_has_exercise_named(program, "Bench Press") is False
    assert closest_program_exercise_names(program, "Plank", limit=3) == ["Plank"]
    assert singular_exercise_words("crunches") == "crunch"


@pytest.mark.parametrize(
    ("arabic", "expected"),
    [
        ("البنش", "bench press"),
        ("ضغط مائل", "incline bench press"),
        ("ليج بريس", "leg press"),
        ("شولدر برس", "shoulder press"),
        ("سيتد رو", "seated row"),
        ("لات بول داون", "lat pulldown"),
        ("للقرفصاء", "squat"),
    ],
)
def test_arabic_exercise_translation_and_normalization(arabic, expected):
    assert translate_arabic_exercise_name(arabic) == expected


def test_arabic_normalization_and_program_resolution():
    assert normalize_arabic_match_text("إزاي السكواااات") == "ازاي السكوات"

    squat = _ex("squat", "Barbell Back Squat")
    program = _program(_day("Legs", squat))
    translated = translate_arabic_exercise_name("السكوات")
    matched = resolve_arabic_program_exercise(program, translated)
    assert matched == (program.days[0], squat)


class _FakeLibraryStore:
    def __init__(self, rows: list[dict], *, hidden_ids: set[str] | None = None):
        self._rows = rows
        self._hidden = hidden_ids or set()

    def find_unique_exercise_id_by_exact_name(self, name: str) -> str | None:
        key = name.strip().casefold()
        hits = [
            row for row in self._rows
            if str(row.get("name") or "").strip().casefold() == key
            or str(row.get("source_name") or "").strip().casefold() == key
        ]
        return str(hits[0]["id"]) if len(hits) == 1 else None

    def find_exercises_by_name(self, name: str, limit: int = 10) -> list[dict]:
        tokens = [tok for tok in name.casefold().split() if tok]
        scored = [
            (library_name_similarity(name, row), row)
            for row in self._rows
            if any(
                tok in str(row.get("name") or "").casefold()
                or tok in str(row.get("source_name") or "").casefold()
                or tok in str(row.get("alias") or "").casefold()
                for tok in tokens
            )
            or library_name_similarity(name, row) >= 0.70
        ]
        scored.sort(key=lambda item: item[0], reverse=True)
        return [row for _, row in scored[:limit]]

    def _find_exercises_by_name_with_exact_matches(
        self, name: str, limit: int = 3
    ) -> tuple[list[dict], list[dict]]:
        key = name.strip().casefold()
        exact = [
            row for row in self._rows
            if str(row.get("name") or "").strip().casefold() == key
            or str(row.get("source_name") or "").strip().casefold() == key
        ]
        return self.find_exercises_by_name(name, limit=limit), exact

    def is_exercise_library_exercise_visible(self, exercise_id: str) -> bool:
        return str(exercise_id) not in self._hidden

    @contextmanager
    def catalog_locked(self):
        conn = sqlite3.connect(":memory:")
        try:
            conn.execute("CREATE TABLE exercises (id TEXT, name TEXT)")
            conn.executemany(
                "INSERT INTO exercises (id, name) VALUES (?, ?)",
                [(str(row["id"]), str(row["name"])) for row in self._rows],
            )
            yield conn
        finally:
            conn.close()


def test_library_single_match():
    store = _FakeLibraryStore([
        {"id": "lib-1", "name": "Lat Pulldown", "source_name": "cable lat pulldown"},
        {"id": "lib-2", "name": "Barbell Bench Press", "source_name": "barbell bench press"},
    ])

    assert unique_library_exercise_id("Lat Pulldown", store) == "lib-1"
    assert target_words_match_library("lat pulldown", store) is True

    hits = whole_word_library_hits("Lat Pulldown", store)
    assert [hit["id"] for hit in hits] == ["lib-1"]

    matches, _near_miss, exact_ids = library_name_matches(store, "Lat Pulldown")
    assert [match["id"] for match in matches] == ["lib-1"]
    assert exact_ids == frozenset({"lib-1"})


def test_library_multiple_matches_filters_hidden_and_alias_only():
    rows = [
        {"id": "plank-1", "name": "Side Plank", "source_name": "side plank"},
        {"id": "plank-2", "name": "Front Plank", "source_name": "front plank"},
        {"id": "plank-hidden", "name": "Weighted Plank", "source_name": "weighted plank"},
        {"id": "alias-only", "name": "Shoulder Tap", "source_name": "shoulder tap", "alias": "plank shoulder tap"},
    ]
    store = _FakeLibraryStore(rows, hidden_ids={"plank-hidden"})

    hits = whole_word_library_hits("plank", store)
    assert [hit["id"] for hit in hits] == ["plank-1", "plank-2"]

    word_hits = whole_word_name_matches("plank", rows)
    assert [hit["id"] for hit in word_hits] == ["plank-1", "plank-2", "plank-hidden"]


def test_library_no_match_and_target_guards():
    store = _FakeLibraryStore([
        {"id": "lib-1", "name": "Lat Pulldown", "source_name": "cable lat pulldown"},
    ])

    assert unique_library_exercise_id("Bulgarian Split Squat", store) is None
    assert target_words_match_library("Bulgarian Split Squat", store) is False
    assert whole_word_library_hits("Bulgarian Split Squat", store) == []
    matches, _near_miss, exact_ids = library_name_matches(store, "Bulgarian Split Squat")
    assert matches == []
    assert exact_ids == frozenset()

    assert target_has_latin_words("Lat Pulldown") is True
    assert target_has_latin_words("ضغط صدر") is False
    assert target_is_name_like("lat pulldown", [{"name": "Cable Lat Pulldown"}]) is True
    assert target_is_name_like("easier on elbows", [{"name": "Cable Lat Pulldown"}]) is False


def test_history_name_in_arabic_resolves_against_program_and_library():
    squat = _ex("prog-squat", "Barbell Back Squat")
    program = _program(_day("Legs", squat))
    store = _FakeLibraryStore([
        {"id": "lib-leg-press", "name": "Leg Press", "source_name": "sled leg press"},
    ])

    translated_program = translate_arabic_exercise_name("السكوات")
    assert resolve_arabic_history_exercise(program, store, translated_program) == (
        "prog-squat",
        "Barbell Back Squat",
    )

    translated_library = translate_arabic_exercise_name("ليج برس")
    assert resolve_arabic_history_exercise(program, store, translated_library) == (
        "lib-leg-press",
        "Leg Press",
    )

    entries = [
        {"exercise_id": "prog-squat", "name": "Barbell Back Squat"},
        {"exercise_id": "lib-leg-press", "name": "Leg Press"},
    ]
    assert history_exercise_matches("leg press", entries) == [entries[1]]
    assert history_library_matches(store, "leg press") == [
        {"exercise_id": "lib-leg-press", "name": "Leg Press"}
    ]


def test_history_name_with_typo_resolves_against_program_and_library():
    incline = _ex("prog-incline", "Incline Bench Press")
    program = _program(_day("Push", incline))
    store = _FakeLibraryStore([
        {"id": "lib-pulldown", "name": "Lat Pulldown", "source_name": "cable lat pulldown"},
    ])

    assert resolve_arabic_history_exercise(program, store, "inclne bench press") == (
        "prog-incline",
        "Incline Bench Press",
    )
    assert resolve_arabic_history_exercise(program, store, "lat pulldwn") == (
        "lib-pulldown",
        "Lat Pulldown",
    )
