"""Public-interface tests for ``agent.exercise_match`` (#1088 step 1)."""

from types import SimpleNamespace

import pytest

from agent.exercise_match import (
    SUBSTITUTION_SOURCE_SIMILARITY_THRESHOLD,
    closest_program_exercise_names,
    is_exact_exercise_match,
    match_program_exercise,
    normalize_arabic_match_text,
    program_exercise_similarity,
    program_has_exercise_named,
    resolve_arabic_program_exercise,
    resolve_program_exercise,
    resolve_program_exercise_by_whole_words,
    singular_exercise_words,
    tied_program_exercises,
    translate_arabic_exercise_name,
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
