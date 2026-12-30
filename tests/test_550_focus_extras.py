"""Focus extras on opposite push/pull days: isolation only, tagged, explained once (#550)."""

import copy
import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from agent import program_generator as generator
from agent.focus_muscles import FOCUS_SIDE, push_pull_role
from agent.player_tools import build_player_read_tools
from agent.program_blueprints import SLOT_SPECS
from agent.program_generator import (
    PROGRAM_DESIGN_VERSION,
    ProgramGenerationRequest,
    generate_program_draft_pipeline,
)
from agent.program_rules import SPLIT_OPTIONS_BY_FREQUENCY, exercise_mechanic
from core.weak_points import WEAK_POINT_MUSCLES
from service.focus_extras import _muscle_names, cross_day_explanation
from service.programs import with_library_equipment

PUSH_TORSO = {"flat_press", "incline_press", "chest_fly", "shoulder_press"}
PULL_TORSO = {"vertical_pull", "horizontal_row", "upper_back_pull", "pullover", "shrug"}


def _draft(db, split_type, frequency, muscles=(), *, equipment="Commercial gym"):
    profile = {
        "gender": "male", "proportions": "balanced", "age": 28, "weight_kg": 70.0,
        "height_cm": 175.0, "rep_preference": "balanced", "current_goal": "hypertrophy",
        "long_term_goal": "progressive overload", "weekly_frequency": frequency,
        "training_age_years": 3.0, "equipment_access": equipment,
        "injuries_or_limitations": "None", "stress_and_sleep": "normal",
        "weak_points": [{"muscle": muscle, "source": "named"} for muscle in muscles],
    }
    request = ProgramGenerationRequest(
        user_split_override=split_type, frequency_override=frequency
    )
    return generate_program_draft_pipeline(request, ledger=db.ledger, profile=profile)[0]


def _extras(program):
    """(day, exercise, rationale) for each Focus extra."""
    return [
        (day, next(ex for ex in day.exercises if ex.exercise_id == item["exercise_id"]), item["rationale"])
        for day, reasons in zip(program.days, program.program_rationale["days"])
        for item in reasons["exercises"]
        if item["rationale"]["selection"]["code"] == "selection.focus_muscle_extra"
    ]


def _save(db, program, *, coach=None):
    payload = program if isinstance(program, dict) else program.model_dump()
    db.ledger.save_training_program(
        {**payload, "design_version": PROGRAM_DESIGN_VERSION}, published_by_coach_account_id=coach
    )
    return db.ledger.get_active_program()


def _without_cross_day(program):
    """The same Program as saved before #550."""
    payload = copy.deepcopy(program.model_dump())
    for day in payload["program_rationale"]["days"]:
        for item in day["exercises"]:
            params = (item["rationale"].get("day_choice") or {}).get("params", {})
            params.pop("cross_day", None)
            params.pop("weekly_exposures", None)
    return payload


@pytest.mark.parametrize(("family", "slots", "role"), [
    ("upper", ["incline_press", "side_delts", "triceps_pushdown", "abs"], "push"),
    ("upper", ["vertical_pull", "shrug", "rear_delts", "biceps_alt"], "pull"),
    ("upper", ["flat_press", "horizontal_row"], None),
    # Biceps on a chest day don't make it a pull day.
    ("upper", ["incline_press", "chest_fly", "biceps_alt"], "push"),
    ("upper", ["side_delts", "triceps_overhead"], "push"),
    ("lower", ["quad_compound", "side_delts", "triceps_pushdown"], None),
    ("lower", ["ham_hinge", "upper_back_pull", "biceps_alt"], "pull"),
    ("arms", ["shoulder_press", "triceps_pushdown"], None),
    ("full", ["flat_press", "quad_compound"], None),
    ("upper", [], None),
])
def test_push_pull_role(family, slots, role):
    assert push_pull_role(family, slots) == role


@pytest.mark.parametrize("equipment", ["Commercial gym", "Home gym", "Bodyweight only"])
def test_cross_day_extras_are_isolations_for_every_split_and_weak_point(
    fresh_store, monkeypatch, equipment
):
    fresh_store.switch_user("focus_cross_day_matrix")
    original = generator._generate_program_days
    generated = {}

    def shared_days(profile, request, split_plan, ledger):
        # The days before Focus extras don't depend on the Weak point: build them once.
        key = (request.user_split_override, request.frequency_override)
        if key not in generated:
            generated[key] = original(profile, request, split_plan, ledger)
        return copy.deepcopy(generated[key])

    monkeypatch.setattr(generator, "_generate_program_days", shared_days)
    cross_day_extras = 0
    for frequency, splits in SPLIT_OPTIONS_BY_FREQUENCY.items():
        for split_type, _name in splits or (("full_body", "Full Body"),):
            baseline_slots = {
                day.day_order: {exercise.slot_key for exercise in day.exercises}
                for day in _draft(fresh_store, split_type, frequency, equipment=equipment).days
            }
            for muscle in WEAK_POINT_MUSCLES:
                case = (split_type, frequency, equipment, muscle)
                program = _draft(fresh_store, split_type, frequency, (muscle,), equipment=equipment)
                own, opposite = (
                    (PUSH_TORSO, PULL_TORSO) if FOCUS_SIDE.get(muscle) == "push"
                    else (PULL_TORSO, PUSH_TORSO)
                )
                for day, exercise, rationale in _extras(program):
                    slots = baseline_slots[day.day_order]
                    choice = rationale["day_choice"]["params"]
                    mixed_day = "Full Body" in day.day_name or "Arms" in day.day_name
                    if muscle in FOCUS_SIDE and slots & opposite and not slots & own and not mixed_day:
                        assert choice["cross_day"] is True, case
                    if choice["cross_day"]:
                        cross_day_extras += 1
                        assert muscle in FOCUS_SIDE, case
                        assert SLOT_SPECS[exercise.slot_key].archetype == "isolation", case
                        entry = fresh_store.get_exercise_library_entry(exercise.exercise_id)
                        assert exercise_mechanic(entry) == "isolation", case
                    dose = rationale["prescription"]["sets"]["params"]
                    assert dose["target_weekly_sets"] == generator._focus_target_weekly_sets(
                        dose["baseline_weekly_sets"]
                    ), case
                focus = program.program_rationale["focus_muscles"][0]
                if focus["status"] == "added" and "reason" not in focus:
                    assert dose["actual_weekly_sets"] >= dose["target_weekly_sets"], case
                else:
                    assert focus["reason"]["code"] in {
                        "focus.unavailable", "focus.already_at_target",
                    }, case
    if equipment == "Commercial gym":
        assert cross_day_extras > 0


def test_chest_extra_on_pull_is_a_fly_when_every_chest_slot_is_already_used(fresh_store):
    """The five-day PPL × Upper/Lower week has all three chest slots before the extra."""
    fresh_store.switch_user("focus_chest_pull_fly")
    program = _draft(fresh_store, "ppl_x_ul", 5, ("chest",))
    day, exercise, rationale = _extras(program)[0]
    assert day.day_name == "Pull"
    assert exercise.slot_key == "chest_fly"
    assert rationale["day_choice"]["code"] == "focus.new_weekly_exposure"
    assert rationale["day_choice"]["params"]["cross_day"] is True
    assert rationale["day_choice"]["params"]["weekly_exposures"] == 3


@pytest.mark.parametrize("flies", ["none", "compound"])
def test_without_an_isolation_the_extra_stays_on_a_chest_day(fresh_store, monkeypatch, flies):
    fresh_store.switch_user("focus_chest_no_isolation")
    original_days = generator._generate_program_days
    original_fetch = generator._fetch_generation_candidates
    days_done = False

    def generate_days(*args, **kwargs):
        nonlocal days_done
        result = original_days(*args, **kwargs)
        days_done = True
        return result

    def fetch(slot_key, context, excluded_ids, *, ledger):
        candidates, limited = original_fetch(slot_key, context, excluded_ids, ledger=ledger)
        if days_done and slot_key == "chest_fly":
            # A slot name alone doesn't prove the exercise is an isolation.
            candidates = [] if flies == "none" else [
                {**candidate, "mechanic": "compound"} for candidate in candidates
            ]
        return candidates, limited

    monkeypatch.setattr(generator, "_generate_program_days", generate_days)
    monkeypatch.setattr(generator, "_fetch_generation_candidates", fetch)
    extras = _extras(_draft(fresh_store, "ppl_x_ul", 5, ("chest",)))
    assert extras
    for day, _exercise, rationale in extras:
        assert day.day_name in {"Upper", "Push"}
        assert rationale["day_choice"]["code"] == "focus.lightest_training_day"
        assert rationale["day_choice"]["params"]["cross_day"] is False


def test_tag_is_derived_on_read_and_never_stored(fresh_store):
    fresh_store.switch_user("focus_tag_read_time")
    program = _save(fresh_store, _draft(fresh_store, "ppl_x_ul", 5, ("chest",)))
    assert "focus_extra" not in program.model_dump_json()
    payload = with_library_equipment(program, fresh_store, fresh_store.ledger)
    tags = {
        (day["day_name"], exercise["exercise_id"]): exercise["focus_extra"]
        for day in payload["days"] for exercise in day["exercises"] if "focus_extra" in exercise
    }
    extras = _extras(program)
    assert set(tags) == {(day.day_name, exercise.exercise_id) for day, exercise, _ in extras}
    pull = next(tag for (day_name, _id), tag in tags.items() if day_name == "Pull")
    assert (pull["muscle"], pull["kind"]) == ("chest", "weekly_session")
    assert pull["reason"]["en"] == "Added to Pull to train chest a third day this week."
    assert "الصدر" in pull["reason"]["ar"] and "3 أيام" in pull["reason"]["ar"]


def test_reasons_name_muscles_as_the_app_tag_does():
    catalog = (
        Path(__file__).resolve().parents[1]
        / "mobile/lib/src/core/display_language/catalog.dart"
    ).read_text(encoding="utf-8")
    names = catalog.split("String weakPointMuscle(", 1)[1].split("_ => key", 1)[0]
    app = {
        muscle: (english, arabic)
        for muscle, arabic, english in re.findall(
            r"'(\w+)' => isArabic \? '([^']*)' : '([^']*)'", names
        )
    }
    assert set(app) == set(WEAK_POINT_MUSCLES)
    assert {muscle: _muscle_names(muscle) for muscle in app} == app


def test_extra_sets_tag_and_programs_saved_before_550(fresh_store):
    fresh_store.switch_user("focus_tag_old_program")
    # Upper/Lower trains chest on both upper days, so the extra adds sets there.
    program = _save(fresh_store, _without_cross_day(_draft(fresh_store, "upper_lower", 4, ("chest",))))
    payload = with_library_equipment(program, fresh_store, fresh_store.ledger)
    tags = [
        (day["day_name"], exercise["focus_extra"])
        for day in payload["days"] for exercise in day["exercises"] if "focus_extra" in exercise
    ]
    assert tags
    for day_name, tag in tags:
        assert tag["kind"] == "sets"
        assert tag["reason"]["en"].startswith(f"Added to {day_name} for extra chest sets")
        assert "مجموعات زيادة" in tag["reason"]["ar"]


@pytest.mark.parametrize("rationale", [
    None, {}, {"days": None}, {"days": ["x", {"exercises": [None, {"rationale": "x"}]}]},
    {"days": [{"day_order": 1, "exercises": [{"exercise_id": "1", "rationale": {
        "selection": {"code": "selection.focus_muscle_extra"},
        "day_choice": {"code": "focus.new_weekly_exposure"},
    }}]}]},
])
def test_unreadable_rationale_gives_no_tag_and_no_explanation(fresh_store, rationale):
    fresh_store.switch_user("focus_tag_unreadable")
    payload = _draft(fresh_store, "ppl", 3).model_dump()
    payload["program_rationale"] = rationale
    program = _save(fresh_store, payload)
    served = with_library_equipment(program, fresh_store, fresh_store.ledger)
    assert all("focus_extra" not in ex for day in served["days"] for ex in day["exercises"])
    assert cross_day_explanation(fresh_store.ledger) is None


def test_a_coach_draft_cannot_carry_a_tag():
    from svc.schemas import ProgramDraftExerciseIn

    exercise = {"exercise_id": "0025", "exercise_name": "Barbell Bench Press"}
    ProgramDraftExerciseIn.model_validate(exercise)
    with pytest.raises(ValidationError, match="focus_extra"):
        ProgramDraftExerciseIn.model_validate({**exercise, "focus_extra": {"muscle": "chest"}})


def test_rationale_tool_returns_the_cross_day_choice(fresh_store):
    fresh_store.switch_user("focus_rationale_tool")
    program = _save(fresh_store, _draft(fresh_store, "ppl_x_ul", 5, ("chest",)))
    exercise_id = next(
        exercise.exercise_id for day, exercise, _ in _extras(program) if day.day_name == "Pull"
    )
    tools, _definitions = build_player_read_tools(fresh_store.ledger)
    tool = next(tool for tool in tools if tool.name == "get_program_rationale")
    response = json.loads(tool.invoke({"exercise_id": exercise_id}))
    record = next(item for day in response["days"] for item in day["exercises"])
    choice = record["day_choice"]
    assert choice.get("params", choice.get("p"))["cross_day"] is True


def test_explanation_is_given_once(fresh_store):
    fresh_store.switch_user("focus_told_once")
    _save(fresh_store, _draft(fresh_store, "ppl_x_ul", 5))
    assert cross_day_explanation(fresh_store.ledger) is None
    _save(fresh_store, _draft(fresh_store, "ppl_x_ul", 5, ("chest",)))
    explanation = cross_day_explanation(fresh_store.ledger)
    assert explanation["en"] == (
        "Chest now trains 3× a week, including a fly on Pull, "
        "to give your weak point more frequency."
    )
    assert "الصدر" in explanation["ar"] and "3 مرات" in explanation["ar"] and "Pull" in explanation["ar"]
    _save(fresh_store, _draft(fresh_store, "ppl", 3, ("lats",)))
    assert cross_day_explanation(fresh_store.ledger) is None


def test_plural_muscle_wording(fresh_store):
    fresh_store.switch_user("focus_told_lats")
    _save(fresh_store, _draft(fresh_store, "ppl", 3, ("lats",)))
    assert cross_day_explanation(fresh_store.ledger)["en"].startswith(
        "Lats now train 2× a week, including a pullover on Push"
    )


def test_earlier_programs_that_never_told_the_player_do_not_count(fresh_store):
    fresh_store.switch_user("focus_told_earlier")
    cross_day = _draft(fresh_store, "ppl_x_ul", 5, ("chest",))
    _save(fresh_store, _without_cross_day(cross_day))
    assert cross_day_explanation(fresh_store.ledger) is None
    _save(fresh_store, cross_day, coach="coach-account")
    assert cross_day_explanation(fresh_store.ledger) is None
    _save(fresh_store, cross_day)
    assert cross_day_explanation(fresh_store.ledger) is not None


def test_same_side_extra_is_not_explained(fresh_store):
    fresh_store.switch_user("focus_no_cross_day")
    _save(fresh_store, _draft(fresh_store, "upper_lower", 4, ("chest",)))
    assert cross_day_explanation(fresh_store.ledger) is None
