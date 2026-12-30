"""The level exam's rules (#1289): questions, strength cut-offs and the level."""

import ast
from pathlib import Path

import pytest

from agent.program_blueprints import experience_level_for_profile, prescription_level_for_profile
from core import level_exam as exam
from core.level_exam import ExamPlayer, LevelAnswerError

ROOT = Path(__file__).resolve().parents[1]
MAN = ExamPlayer(sex="male", weight_kg=80, age=30, equipment_access="Commercial gym")
WOMAN = ExamPlayer(sex="female", weight_kg=65, age=30, equipment_access="Commercial gym")


def _answers(time="3_plus_years", now="yes", progress="most_months", **lifts):
    answers = {"level_training_time": time, "level_training_now": now, "level_progress": progress}
    if lifts:
        # One rep, so the weight is the estimated max.
        answers["level_lifts"] = {
            "unit": "kg", "lifts": {name: {"weight": weight, "reps": 1} for name, weight in lifts.items()},
        }
    return answers


@pytest.mark.parametrize("answers, player, last", [
    ({}, MAN, "level_lifts"),
    (_answers(time="under_2_years"), MAN, "level_training_time"),
    (_answers(now="stopped_over_3_months"), MAN, "level_training_now"),
    (_answers(now="stopped_under_3_months"), MAN, "level_lifts"),
    (_answers(progress="most_weeks"), MAN, "level_progress"),
    (_answers(progress="rarely"), MAN, "level_lifts"),
    (_answers(time="2_to_3_years"), MAN, "level_lifts"),
    (_answers(), ExamPlayer("male", 80, 30, "Bodyweight only"), "level_progress"),
    (_answers(), ExamPlayer("male", 80, 17, "Commercial gym"), "level_progress"),
    (_answers(), ExamPlayer("male", 80, 18, "Commercial gym"), "level_lifts"),
])
def test_only_questions_that_can_change_the_level_are_asked(answers, player, last):
    asked = exam.questions_for(answers, player)
    assert asked == exam.LEVEL_QUESTIONS[: exam.LEVEL_QUESTIONS.index(last) + 1]


@pytest.mark.parametrize("player, lift, low, strong", [
    (MAN, "bench_press", 48, 80), (MAN, "squat", 64, 96), (MAN, "deadlift", 80, 120),
    (WOMAN, "bench_press", 26, 39), (WOMAN, "squat", 39, 65), (WOMAN, "deadlift", 52, 78),
])
def test_cut_offs_at_the_reference_weight(player, lift, low, strong):
    def band(weight):
        return exam.lift_bands(_answers(**{lift: weight})["level_lifts"], player)[lift]

    assert [band(low - 0.5), band(low), band(strong - 0.5), band(strong)] == ["low", "middle", "middle", "strong"]


def test_a_heavier_player_needs_a_lower_multiple_but_a_higher_weight():
    heavy = ExamPlayer(sex="male", weight_kg=120, age=30)
    # 80 x (120 / 80) ^ 0.67 = 104.97 kg, not 120.
    assert exam.lift_bands(_answers(bench_press=104)["level_lifts"], heavy) == {"bench_press": "middle"}
    assert exam.lift_bands(_answers(bench_press=106)["level_lifts"], heavy) == {"bench_press": "strong"}


def test_pounds_are_converted():
    lifts = {"unit": "lb", "lifts": {"bench_press": {"weight": 177, "reps": 1}}}
    assert exam.lift_bands(lifts, MAN) == {"bench_press": "strong"}
    assert exam.lift_bands({**lifts, "unit": "kg"}, MAN) == {"bench_press": "strong"}
    lifts["lifts"]["bench_press"]["weight"] = 175
    assert exam.lift_bands(lifts, MAN) == {"bench_press": "middle"}


@pytest.mark.parametrize("answers, level, reason", [
    (_answers(time="under_2_years", bench_press=150, squat=200), "beginner", "under_2_years"),
    (_answers(bench_press=40, squat=60), "beginner", "low_lifts"),
    (_answers(progress="most_weeks"), "beginner", "most_weeks"),
    (_answers(bench_press=85, squat=100), "advanced", "strong_lifts"),
    (_answers(progress="rarely", bench_press=85, squat=100, deadlift=100), "advanced", "strong_lifts"),
    (_answers(bench_press=85, squat=100, deadlift=70), "intermediate", "years_and_progress"),
    (_answers(bench_press=85), "intermediate", "years_and_progress"),
    (_answers(bench_press=40), "intermediate", "years_and_progress"),
    (_answers(time="2_to_3_years", bench_press=85, squat=100), "intermediate", "years_and_progress"),
    (_answers(), "intermediate", "years_and_progress"),
    (_answers(now="stopped_over_3_months"), "intermediate", "back_after_break"),
])
def test_first_matching_rule_decides(answers, level, reason):
    result = exam.decide_level(answers, MAN)
    assert (result.level, result.reason) == (level, reason)


def test_result_names_the_lifts_behind_it():
    assert exam.decide_level(_answers(squat=100, bench_press=85), MAN).reason_lifts == ("bench_press", "squat")
    assert exam.decide_level(_answers(deadlift=60, squat=50), MAN).reason_lifts == ("squat", "deadlift")


@pytest.mark.parametrize("answers, reason", [
    (_answers(), "kept_lifts_skipped"),
    (_answers(now="stopped_over_3_months"), "kept_after_break"),
    (_answers(bench_press=85), "kept_level"),
    (_answers(time="2_to_3_years", bench_press=85, squat=100), "kept_level"),
])
def test_an_advanced_level_is_kept(answers, reason):
    result = exam.decide_level(answers, MAN, "advanced")
    assert (result.level, result.reason) == ("advanced", reason)


@pytest.mark.parametrize("answers", [
    _answers(time="under_2_years"), _answers(progress="most_weeks"), _answers(bench_press=40, squat=60),
])
def test_only_a_beginner_answer_lowers_an_advanced_level(answers):
    assert exam.decide_level(answers, MAN, "advanced").level == "beginner"


def test_only_a_long_break_gives_the_easier_start():
    assert exam.decide_level(_answers(now="stopped_over_3_months"), MAN).easier_start is True
    assert exam.decide_level(_answers(now="stopped_over_3_months"), MAN, "advanced").easier_start is True
    assert exam.decide_level(_answers(now="stopped_under_3_months"), MAN).easier_start is False


def test_adding_lifts_is_offered_only_when_it_could_help():
    assert exam.decide_level(_answers(), MAN).lifts_could_raise is True
    assert exam.decide_level(_answers(time="2_to_3_years"), MAN).lifts_could_raise is False
    assert exam.decide_level(_answers(now="stopped_over_3_months"), MAN).lifts_could_raise is False
    assert exam.decide_level(_answers(), ExamPlayer("male", 80, 16)).lifts_could_raise is False
    assert exam.decide_level(_answers(bench_press=60), MAN).lifts_could_raise is False


def test_numbers_far_above_strong_are_questioned():
    assert exam.unlikely_lifts(_answers(bench_press=160, squat=200)["level_lifts"], MAN) == ("squat",)
    assert exam.unlikely_lifts(_answers(bench_press=161)["level_lifts"], MAN) == ("bench_press",)


@pytest.mark.parametrize("entry", [
    {"weight": 60}, {"reps": 5}, {"weight": 0, "reps": 5}, {"weight": -5, "reps": 5},
    {"weight": 501, "reps": 5}, {"weight": 60, "reps": 0}, {"weight": 60, "reps": 11},
    {"weight": 60, "reps": 5.5}, {"weight": True, "reps": 5}, {"weight": "60", "reps": 5},
    {"weight": float("nan"), "reps": 5}, 60,
])
def test_wrong_lift_numbers_are_refused(entry):
    with pytest.raises(LevelAnswerError):
        exam.validate_level_answer("level_lifts", {"unit": "kg", "lifts": {"squat": entry}})


def test_a_refused_number_is_not_repeated_in_the_error():
    with pytest.raises(LevelAnswerError) as error:
        exam.validate_level_answer("level_lifts", {"unit": "kg", "lifts": {"squat": {"weight": 7319, "reps": 5}}})
    assert "7319" not in str(error.value)


def test_checking_a_stored_answer_again_changes_nothing():
    once = exam.validate_level_answer(
        "level_lifts", {"unit": "lb", "lifts": {"squat": {"weight": 225, "reps": 5}, "deadlift": None}}
    )
    assert once == {"unit": "lb", "lifts": {"squat": {"weight": 225.0, "reps": 5}}}
    assert exam.validate_level_answer("level_lifts", once) == once
    assert exam.validate_level_answer("level_lifts", None) == {"unit": "kg", "lifts": {}}


def test_levels_read_from_a_profile():
    assert experience_level_for_profile({"training_age_years": 6}) == "advanced"
    assert experience_level_for_profile({"training_age_years": None}) == "beginner"
    stored = {"training_age_years": 6, "experience_level": "intermediate"}
    assert experience_level_for_profile(stored) == prescription_level_for_profile(stored) == "intermediate"
    returning = {**stored, "level_return_started_at": "2026-12-01T00:00:00+00:00"}
    assert experience_level_for_profile(returning) == "intermediate"
    assert prescription_level_for_profile(returning) == "beginner"


def test_nothing_turns_years_into_a_level_on_its_own():
    # Read the level through experience_level_for_profile or prescription_level_for_profile:
    # a direct call would ignore the level the Player's check gave.
    name = "experience_level_for_training_age"
    home = ROOT / "agent" / "program_blueprints.py"
    found = []
    for folder in ("agent", "core", "database", "scripts", "service", "svc", "utils"):
        for path in (ROOT / folder).rglob("*.py"):
            if path == home:
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
                used = (
                    isinstance(node, ast.Name) and node.id == name
                    or isinstance(node, ast.Attribute) and node.attr == name
                    or isinstance(node, ast.ImportFrom) and any(alias.name == name for alias in node.names)
                )
                if used:
                    found.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert found == []
