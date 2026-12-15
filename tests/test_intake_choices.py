"""What each intake choice does to the Program, Nutrition and recovery (#1037)."""

from __future__ import annotations

from datetime import date

import pytest

from agent.ProgramState import (
    CardioPrescriptionSchema,
    CustomDayPlan,
    ProgramDaySchema,
    ProgramExerciseSchema,
)
from agent.program_blueprints import (
    classify_goal,
    experience_level_for_training_age,
    is_fat_loss_goal,
    is_poor_recovery_profile,
)
from agent.program_cardio import apply_program_cardio
from agent.program_session_time import estimate_day_minutes, fit_days_to_session
from core import intake_choices as choices
from service.intake import goal_choice_from_text, profile_values_from_answers
from service.nutrition import resolve_goal


# --- goal --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("choice", "fat_loss", "nutrition"),
    [("lose_fat", True, "lose"), ("build_muscle", False, "gain"), ("stay_fit", False, "maintain")],
)
def test_each_goal_choice_sets_cardio_and_the_nutrition_direction(choice, fat_loss, nutrition):
    # A legacy long-term goal never overrides the chosen goal.
    assert is_fat_loss_goal(choice, "lose weight") is fat_loss
    goal, reason = resolve_goal(choice, "bulk up", 80.0, None)
    assert goal == nutrition
    assert reason == {
        "code": "current_goal",
        "goal_text": choices.GOAL_LABELS[choice],
        "goal_choice": choice,
    }


def test_goal_choice_adds_fat_loss_cardio_only_for_lose_fat():
    for choice, expected in (("lose_fat", 25), ("build_muscle", None), ("stay_fit", None)):
        days = [ProgramDaySchema(day_name="Upper", day_order=1, exercises=[_exercise(0)])]
        apply_program_cardio(days, [_plan()], {"current_goal": choice}, None)
        minutes = days[0].cardio.minutes if days[0].cardio is not None else None
        assert minutes == expected, choice


def test_legacy_text_goals_keep_the_keyword_path():
    assert classify_goal("lose weight") == "lose"
    assert classify_goal("bulk", None) == "gain"
    assert classify_goal("hypertrophy", "lose some fat") == "lose"
    assert is_fat_loss_goal("hypertrophy", "fat loss") is True
    assert resolve_goal("hypertrophy", "progressive overload", 80.0, None) == (
        "maintain", {"code": "default"}
    )


@pytest.mark.parametrize(
    ("text", "choice"),
    [
        ("lose fat", "lose_fat"),
        ("Lose weight", "lose_fat"),
        ("shred", "lose_fat"),
        ("build muscle", "build_muscle"),
        ("bigger arms", "build_muscle"),
        ("bulk", "build_muscle"),
        ("عايز اتضخم", "build_muscle"),
        ("stay fit", "stay_fit"),
        ("Stay fit and healthy", "stay_fit"),
        ("لياقة", "stay_fit"),
        ("خسارة دهون", "lose_fat"),
        ("lose fat and build muscle", None),
        ("pure lat width", "build_muscle"),
        ("maintain chest and back", "stay_fit"),
        ("grow as fast as possible", None),
        ("", None),
    ],
)
def test_chat_and_profile_goal_phrases_map_to_a_choice_or_none(text, choice):
    assert goal_choice_from_text(text) == choice


# --- experience and recovery --------------------------------------------------------


@pytest.mark.parametrize(
    ("choice", "level"),
    [("under_2", "beginner"), ("2_to_5", "intermediate"), ("5_plus", "advanced")],
)
def test_experience_choices_map_to_the_three_levels(choice, level):
    profile = profile_values_from_answers({"training_experience": choice})
    assert experience_level_for_training_age(profile["training_age_years"]) == level


@pytest.mark.parametrize(
    ("stress", "sleep", "poor"),
    [
        ("high", "8_plus", True),
        ("low", "under_6", True),
        ("moderate", "6_to_7", False),
        ("low", "8_plus", False),
        ("moderate", "8_plus", False),
    ],
)
def test_high_stress_or_under_six_hours_triggers_the_recovery_cut(stress, sleep, poor):
    profile = profile_values_from_answers({"stress_level": stress, "sleep_hours": sleep})
    # The choice decides, never a keyword in the derived text.
    profile["stress_and_sleep"] = "terrible sleep" if not poor else "great sleep"
    assert is_poor_recovery_profile(profile) is poor


def test_legacy_recovery_text_keeps_the_keyword_path():
    assert is_poor_recovery_profile({"stress_and_sleep": "high stress, 5 hours"}) is True
    assert is_poor_recovery_profile({"stress_and_sleep": "good sleep, low stress"}) is False


# --- minutes per session ---------------------------------------------------------------


def _plan() -> CustomDayPlan:
    return CustomDayPlan(day_order=1, day_name="Upper", target_slots=["flat_press"])


def _exercise(index: int) -> ProgramExerciseSchema:
    return ProgramExerciseSchema(
        exercise_id=f"ex{index}", exercise_name=f"Exercise {index}",
        target_reps_min=8, target_reps_max=12, target_sets=3, warmup_sets=1, rest_seconds=150,
    )


def _day(count: int = 7) -> ProgramDaySchema:
    return ProgramDaySchema(
        day_name="Upper", day_order=1, exercises=[_exercise(i) for i in range(count)]
    )


@pytest.mark.parametrize(("minutes", "cardio"), [(30, 10), (45, 15), (60, 25), (75, 25), (None, 25)])
def test_fat_loss_cardio_shrinks_to_fit_the_session(minutes, cardio):
    days = [ProgramDaySchema(day_name="Upper", day_order=1, exercises=[_exercise(0)])]
    apply_program_cardio(days, [_plan()], {"current_goal": "lose_fat", "session_minutes": minutes}, None)
    assert days[0].cardio.minutes == cardio


@pytest.mark.parametrize("minutes", [30, 45, 60])
def test_session_minutes_limit_the_days_work(minutes):
    day = _day()
    rationale = [{"day_order": 1, "exercises": [{"exercise_id": f"ex{i}"} for i in range(7)]}]
    fit_days_to_session([day], rationale, minutes)
    assert len(day.exercises) >= 3
    assert estimate_day_minutes(day) <= minutes or len(day.exercises) == 3
    # The extras at the end of the day go first; the first exercises stay.
    assert [item.exercise_id for item in day.exercises] == [f"ex{i}" for i in range(len(day.exercises))]
    assert [entry["exercise_id"] for entry in rationale[0]["exercises"]] == [
        item.exercise_id for item in day.exercises
    ]


def test_cardio_counts_inside_the_session():
    plain, with_cardio = _day(), _day()
    with_cardio.cardio = CardioPrescriptionSchema(machine="treadmill", minutes=25)
    fit_days_to_session([plain], [], 60)
    fit_days_to_session([with_cardio], [], 60)
    assert len(with_cardio.exercises) < len(plain.exercises)


@pytest.mark.parametrize("minutes", [None, 75, 90])
def test_unset_or_75_plus_minutes_change_nothing(minutes):
    day = _day()
    fit_days_to_session([day], [], minutes)
    assert len(day.exercises) == 7


# --- birthday --------------------------------------------------------------------------


def test_age_comes_from_the_birthday():
    assert choices.age_on(date(2000, 6, 15), date(2026, 6, 14)) == 25
    assert choices.age_on(date(2000, 6, 15), date(2026, 6, 15)) == 26
    assert choices.parse_birthday("15/06/2000") == date(2000, 6, 15)
    with pytest.raises(ValueError):
        choices.parse_birthday("June 2000")


def test_stored_birthday_drives_the_profile_age(fresh_store):
    with fresh_store.open_ledger("birthday-player") as ledger:
        ledger.upsert_player_profile({"age": 30, "gender": "male"})
        assert ledger.get_player_profile()["age"] == 30
        assert ledger.get_player_profile()["birthday"] is None
        today = date.today()
        ledger.upsert_player_profile({"birthday": f"{today.year - 41}-01-01"})
        profile = ledger.get_player_profile()
        assert profile["birthday"] == f"{today.year - 41}-01-01"
        assert profile["age"] == 41
        # A later write that leaves the choice columns out keeps them.
        ledger.upsert_player_profile({"gender": "male", "weight_kg": 80.0})
        assert ledger.get_player_profile()["birthday"] == f"{today.year - 41}-01-01"


def test_short_sessions_drop_small_extras_before_main_lifts():
    """A coach-style Upper day opens with a forearm curl; at 30 minutes the row
    must stay and the forearm curl go (staging, 2026-12-15)."""
    slots = ["forearm_reverse", "flat_press", "vertical_pull", "horizontal_row",
             "biceps_preacher", "triceps_pushdown", "abs"]
    day = ProgramDaySchema(day_name="Upper", day_order=1, exercises=[
        _exercise(index).model_copy(update={"slot_key": slot}) for index, slot in enumerate(slots)
    ])
    # Arms and core also come on another day of the week, so Upper may lose them.
    arms = ProgramDaySchema(day_name="Arms", day_order=2, exercises=[
        _exercise(20 + index).model_copy(update={"slot_key": slot})
        for index, slot in enumerate(["biceps_alt", "triceps_overhead", "abs"])
    ])
    fit_days_to_session([day, arms], [], 30)
    kept = [item.slot_key for item in day.exercises]
    assert {"flat_press", "vertical_pull", "horizontal_row"} <= set(kept)
    assert "forearm_reverse" not in kept and "abs" not in kept
    # What stays keeps its order.
    assert kept == [slot for slot in slots if slot in kept]


def _slot_day(order: int, slots: list[str]) -> ProgramDaySchema:
    return ProgramDaySchema(day_name=f"Full Body #{order}", day_order=order, exercises=[
        _exercise(order * 100 + index).model_copy(update={
            "slot_key": slot, "target_sets": 2, "rest_seconds": 240, "warmup_sets": 2,
        })
        for index, slot in enumerate(slots)
    ])


def test_thirty_minutes_keeps_every_essential_muscle_in_the_week():
    """Staging, 2026-12-15: a 30-minute 3-day full body (10 of it cardio) lost
    quads, triceps and core. Rests shrink first, and the week's last exercise
    for an essential muscle is never dropped."""
    from agent.program_session_time import ESSENTIAL_GROUPS

    days = [
        _slot_day(1, ["incline_press", "vertical_pull", "shoulder_press", "biceps_preacher",
                      "triceps_pushdown", "quad_iso", "ham_curl", "adductors", "calf"]),
        _slot_day(2, ["flat_press", "shrug", "side_delts", "biceps_alt", "triceps_overhead",
                      "forearm_reverse", "glute_thrust", "calf", "abs"]),
        _slot_day(3, ["vertical_pull", "horizontal_row", "rear_delts", "forearm_wrist",
                      "quad_iso", "ham_hinge", "glute_iso", "adductors", "abs"]),
    ]
    for day in days:
        day.cardio = CardioPrescriptionSchema(machine="treadmill", minutes=10)
    fit_days_to_session(days, [], 30, full_body=[True, True, True])
    week = {exercise.slot_key for day in days for exercise in day.exercises}
    for group, slots in ESSENTIAL_GROUPS.items():
        assert week & slots, group
    for day in days:
        assert all(exercise.rest_seconds <= 90 for exercise in day.exercises)
        assert sum(1 for exercise in day.exercises if exercise.warmup_sets) <= 1
        assert len(day.exercises) >= 3


def test_every_full_body_day_gets_push_pull_and_lower():
    from agent.program_session_time import missing_region_slots

    assert missing_region_slots(["flat_press", "shrug", "biceps_alt", "glute_thrust"]) == ["horizontal_row"]
    assert missing_region_slots(["vertical_pull", "ham_hinge", "abs"]) == ["flat_press"]
    assert missing_region_slots(["flat_press", "vertical_pull", "quad_iso"]) == []


def test_a_week_without_an_essential_muscle_gets_one_on_its_lightest_day():
    from agent.program_session_time import missing_essential_slots

    week = [
        ["incline_press", "horizontal_row", "side_delts", "biceps_preacher", "triceps_pushdown",
         "ham_curl", "quad_iso"],
        ["quad_compound", "ham_curl", "horizontal_row", "flat_press", "shoulder_press", "abs"],
    ]
    # No glute work and the RDL is absent: a hip thrust goes to the day with fewer lower slots.
    assert missing_essential_slots(week) == {0: ["glute_thrust"]}
    # An RDL counts for glutes.
    assert missing_essential_slots([[*week[0], "ham_hinge"], week[1]]) == {}


def test_one_day_program_carries_core():
    from agent.program_blueprints import build_split_days

    for gender in ("male", "female"):
        assert "abs" in build_split_days("full_body", 1, gender)[0].slots


def test_full_body_arm_and_core_turns_rotate_across_the_week():
    from agent.program_session_time import accessory_plan

    days = [
        _slot_day(1, ["incline_press", "vertical_pull", "quad_iso", "biceps_preacher", "triceps_pushdown"]),
        _slot_day(2, ["flat_press", "horizontal_row", "glute_thrust", "biceps_alt", "triceps_overhead"]),
        _slot_day(3, ["flat_press", "horizontal_row", "ham_hinge", "abs"]),
    ]
    assert accessory_plan(days, [True, True, True]) == {"triceps": 0, "biceps": 1, "core": 2}


def test_thirty_minute_full_body_days_keep_their_shape():
    from agent.program_session_time import _REGIONS

    days = [
        _slot_day(1, ["incline_press", "vertical_pull", "shoulder_press", "biceps_preacher",
                      "triceps_pushdown", "quad_iso", "ham_curl", "adductors", "calf"]),
        _slot_day(2, ["flat_press", "shrug", "side_delts", "biceps_alt", "triceps_overhead",
                      "forearm_reverse", "glute_thrust", "calf", "abs", "horizontal_row"]),
        _slot_day(3, ["vertical_pull", "horizontal_row", "rear_delts", "forearm_wrist",
                      "quad_iso", "ham_hinge", "glute_iso", "adductors", "abs", "flat_press"]),
    ]
    for day in days:
        day.cardio = CardioPrescriptionSchema(machine="treadmill", minutes=10)
    fit_days_to_session(days, [], 30, full_body=[True, True, True])
    for day in days:
        slots = {exercise.slot_key for exercise in day.exercises}
        for region, region_slots in _REGIONS.items():
            assert slots & region_slots, (day.day_name, region, slots)


def test_a_missing_region_trades_a_small_extra_so_the_day_keeps_its_size():
    from agent.program_session_time import with_region_slots

    day = ["flat_press", "shrug", "side_delts", "biceps_alt", "triceps_overhead",
           "forearm_reverse", "glute_thrust", "calf", "abs"]
    other_days = [["calf", "quad_compound"], ["forearm_wrist", "vertical_pull", "horizontal_row"]]
    shaped = with_region_slots(day, other_days)
    assert len(shaped) == len(day)
    # The shrug gives way: the row trains the traps too, so trap work keeps two days.
    assert "horizontal_row" in shaped and "shrug" not in shaped and "calf" in shaped
    # Nothing to trade: the slot is added on top.
    assert with_region_slots(["flat_press", "quad_iso"], []) == ["flat_press", "quad_iso", "horizontal_row"]


def test_lead_region_puts_the_days_lead_compounds_first_after_the_opener():
    from agent.program_session_time import with_lead_region

    slots = ["calf", "incline_press", "vertical_pull", "quad_compound", "ham_curl"]
    assert with_lead_region(slots, 0)[:2] == ["calf", "incline_press"]
    assert with_lead_region(slots, 1)[:2] == ["calf", "vertical_pull"]
    assert with_lead_region(slots, 2)[:2] == ["calf", "quad_compound"]
    assert sorted(with_lead_region(slots, 2)) == sorted(slots)
