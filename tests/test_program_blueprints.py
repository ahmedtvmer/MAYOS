"""Blueprint-level guarantees: slot resolution, weekly coverage and Arabic schema."""

import sys
from dataclasses import replace
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.append(str(BASE_DIR))

from agent import program_generator
from agent.movement_signatures import matches_movement_signature
from agent.ProgramState import CustomDayPlan, DynamicSplitPlan
from agent.program_blueprints import (
    ANTERIOR_POSTERIOR_DAYS,
    ARNOLD_DAYS,
    ARNOLD_X_UL_DAYS,
    FAT_LOSS_CARDIO_BODYWEIGHT_NOTE,
    FAT_LOSS_CARDIO_NOTE,
    FB_DAYS,
    FEMALE_FB_DAYS,
    MAX_RECOVERY_CUTS_PER_DAY,
    PPL_DAYS,
    SLOT_FALLBACKS,
    SLOT_SPECS,
    SLOT_STAPLES,
    SPLIT_DAY_POOLS,
    SPLIT_SUPPORTED_FREQUENCIES,
    UL_DAYS,
    WARMUP_FAMILIES,
    WARMUP_SPECS,
    body_parts_to_slots,
    classify_goal,
    experience_level_for_training_age,
    is_fat_loss_goal,
    is_poor_recovery,
    match_split_keyword,
    prescription_class,
    validate_slot_signatures,
)
from agent.program_rules import (
    apply_rep_preference,
    fetch_slot_candidates,
    fetch_warmup_candidates,
    get_default_split,
    get_split_plan,
    resolve_split,
    valid_splits_for,
)


def test_legacy_muscle_targets_route_to_lats_and_traps_slots():
    assert body_parts_to_slots(["lats"]) == [
        "vertical_pull", "pullover", "horizontal_row",
    ]
    assert body_parts_to_slots(["traps", "upper back"]) == [
        "horizontal_row", "upper_back_pull", "shrug",
    ]


def test_each_supported_split_frequency_has_authored_day_order_reason():
    plans = [
        get_split_plan(split_type, frequency)
        for split_type, frequencies in SPLIT_SUPPORTED_FREQUENCIES.items()
        for frequency in frequencies
    ]
    assert all(plan is not None for plan in plans)
    assert all(plan.day_order_reason_code != "day_order.template" for plan in plans)
    assert get_split_plan("ppl_x_ul", 5).day_order_reason_code == "day_order.ppl_x_ul_spaces_leg_days"
from utils.equipment_access import (
    BODYWEIGHT_ONLY,
    COMMERCIAL_GYM,
    EQUIPMENT_ACCESS_VALUES,
    HOME_GYM,
    equipment_access_allows,
)

db = None
BODYWEIGHT_UNAVAILABLE_SLOTS = {
    "shrug",
}


@pytest.fixture(autouse=True)
def _bind_store(fresh_store):
    """Each test runs against its own catalog/ledger store (ADR 041)."""
    global db
    db = fresh_store
    return fresh_store


ALL_BLUEPRINTS = FB_DAYS + FEMALE_FB_DAYS + UL_DAYS + ARNOLD_DAYS + ARNOLD_X_UL_DAYS + ANTERIOR_POSTERIOR_DAYS + PPL_DAYS


def _candidate_matches_slot_signature(slot_key, candidate):
    spec = SLOT_SPECS[slot_key]
    entry = db.get_exercise_library_entry(str(candidate["id"]))
    return (
        entry is not None
        and matches_movement_signature(
            entry.get("primary_action"), entry.get("primary_muscle"), spec
        )
    )

EXPECTED_PRESCRIPTION_RANGES = {
    "calf_abs": {"rest_seconds": (90, 120), "warmup_sets": (0, 0)},
    "isolation": {"rest_seconds": (120, 180), "warmup_sets": (0, 0)},
    "medium_compound": {"rest_seconds": (180, 240), "warmup_sets": (1, 2)},
    "heavy_compound": {"rest_seconds": (180, 240), "warmup_sets": (2, 4)},
}

EXPECTED_RIR_RANGES = {
    ("beginner", "calf_abs"): (1, 1),
    ("beginner", "isolation"): (1, 1),
    ("beginner", "medium_compound"): (2, 2),
    ("beginner", "heavy_compound"): (2, 2),
    ("intermediate", "calf_abs"): (0, 0),
    ("intermediate", "isolation"): (0, 0),
    ("intermediate", "medium_compound"): (1, 1),
    ("intermediate", "heavy_compound"): (1, 1),
    ("advanced", "calf_abs"): (0, 0),
    ("advanced", "isolation"): (0, 0),
    ("advanced", "medium_compound"): (1, 1),
    ("advanced", "heavy_compound"): (1, 1),
}


@pytest.mark.parametrize("blueprint", ALL_BLUEPRINTS, ids=lambda b: b.name)
def test_every_blueprint_slot_resolves_to_a_catalog_exercise(blueprint):
    for slot_key in blueprint.slots:
        spec = SLOT_SPECS.get(slot_key)
        assert spec is not None, f"Unknown slot '{slot_key}' in {blueprint.name}"
        candidates = fetch_slot_candidates(slot_key, "commercial gym", "None", limit=4, ledger=db.ledger)
        assert candidates, f"Slot '{slot_key}' ({blueprint.name}) resolved no catalog exercises"


def test_hidden_exercise_is_not_a_program_slot_candidate(seed_exercise_curation):
    staple_ids = {exercise_id for ids in SLOT_STAPLES.values() for exercise_id in ids}
    candidates = fetch_slot_candidates(
        "incline_press", "commercial gym", "None", limit=100, ledger=db.ledger
    )
    hidden_id = next(
        str(candidate["id"])
        for candidate in candidates
        if str(candidate["id"]) not in staple_ids
    )
    seed_exercise_curation(db, {hidden_id: {"hidden": True}})

    candidates = fetch_slot_candidates(
        "incline_press", "commercial gym", "None", limit=100, ledger=db.ledger
    )

    assert hidden_id not in {str(candidate["id"]) for candidate in candidates}


@pytest.mark.parametrize("warmup_key", list(WARMUP_SPECS))
def test_every_warmup_spec_resolves(warmup_key):
    candidates = fetch_warmup_candidates(warmup_key, "commercial gym", "None", limit=2, ledger=db.ledger)
    assert candidates, f"Warm-up '{warmup_key}' resolved no catalog exercises"


def test_rotation_and_pallof_warmup_specs_reach_curated_movements():
    internal_rotation = fetch_warmup_candidates("internal_rotation", limit=100, ledger=db.ledger)
    external_rotation = fetch_warmup_candidates("external_rotation", limit=100, ledger=db.ledger)
    pallof_press = fetch_warmup_candidates("pallof_press", limit=100, ledger=db.ledger)

    assert "216" in {str(candidate["id"]) for candidate in internal_rotation}
    assert {"235", "864"}.issubset({str(candidate["id"]) for candidate in external_rotation})
    assert {"979", "1015"}.issubset({str(candidate["id"]) for candidate in pallof_press})


def test_all_slot_keys_are_referenced_by_a_blueprint():
    referenced = {slot for blueprint in ALL_BLUEPRINTS for slot in blueprint.slots}
    assert referenced == set(SLOT_SPECS), f"Unused slots: {set(SLOT_SPECS) - referenced}"


@pytest.mark.parametrize(
    ("field", "invalid_signature", "message"),
    [
        ("primary_actions", ("Unknown action",), "unknown Primary action"),
        ("primary_muscles", ("Unknown muscle",), "unknown Primary muscle"),
    ],
)
def test_slot_signature_validation_rejects_values_outside_curated_vocabulary(
    field, invalid_signature, message
):
    invalid_slot = replace(SLOT_SPECS["flat_press"], **{field: invalid_signature})

    with pytest.raises(ValueError, match=f"flat_press.*{message}"):
        validate_slot_signatures({"flat_press": invalid_slot})


def test_warmup_families_reference_known_specs():
    for family in WARMUP_FAMILIES:
        for key in WARMUP_FAMILIES[family]:
            assert key in WARMUP_SPECS


def _generate(
    gender,
    frequency,
    preference=None,
    goal="hypertrophy",
    long_term_goal="progressive overload",
    recovery="normal",
    limitations="None",
    training_age_years=3.0,
    equipment_access="Commercial gym",
):
    suffix = (preference or "default").replace(" ", "_").replace("/", "_")
    tags = "".join(
        f"_{value.replace(' ', '_').replace(',', '')}"
        for value in (goal, recovery if recovery != "normal" else "", limitations if limitations != "None" else "")
        if value
    )
    user = f"test_blueprint_{gender}_{frequency}_{equipment_access.replace(' ', '_')}{tags}_{suffix}"
    db.switch_user(user)
    db.ledger.upsert_player_profile(
        {
            "gender": gender,
            "proportions": "balanced",
            "age": 28,
            "weight_kg": 80.0,
            "height_cm": 175.0,
            "rep_preference": "balanced",
            "current_goal": goal,
            "long_term_goal": long_term_goal,
            "weekly_frequency": frequency,
            "training_age_years": training_age_years,
            "equipment_access": equipment_access,
            "injuries_or_limitations": limitations,
            "stress_and_sleep": recovery,
        }
    )
    return program_generator.generate_program_pipeline(user_split_override=preference, ledger=db.ledger)[0]


@pytest.mark.parametrize("gender,frequency", [("male", 1), ("male", 3), ("male", 4), ("male", 5), ("female", 3)])
def test_generated_programs_have_belghamdi_day_sizes(gender, frequency):
    program = _generate(gender, frequency)
    assert len(program.days) == frequency
    minimum = {1: 8, 3: 9, 4: 6, 5: 5}[frequency]
    for day in program.days:
        assert len(day.exercises) >= minimum, f"{day.day_name} only has {len(day.exercises)} exercises"
        assert 2 <= len(day.warmup_exercises) <= 3, f"{day.day_name} warm-up block is missing"


def test_unrecognised_player_split_override_keeps_default_split_behavior():
    """Regression for #288: coach-only rejection leaves player fallback intact."""
    default_split = get_default_split(4, gender="male")

    generated = _generate("male", 4, preference="Broccoli split")

    assert generated.split_type == default_split.split_name


@pytest.mark.parametrize(
    ("equipment_access", "allowed_equipment"),
    [
        (COMMERCIAL_GYM, {"cable", "band", "body weight"}),
        (HOME_GYM, {"dumbbell", "band", "body weight"}),
        (BODYWEIGHT_ONLY, {"body weight"}),
    ],
    ids=["commercial-gym", "home-gym", "bodyweight-only"],
)
def test_generated_upper_and_full_warmups_follow_equipment_access(equipment_access, allowed_equipment, request):
    global db
    if equipment_access != COMMERCIAL_GYM:
        # The assertions require exact library ids 3011/3021; tracked sources
        # name neither row, so invented warmups cannot stand in for them.
        db = request.getfixturevalue("real_library_store")
    upper_program = _generate("male", 4, preference="Upper/Lower", equipment_access=equipment_access)
    full_program = _generate("male", 3, preference="Full Body", equipment_access=equipment_access)
    upper_days = [day for day in upper_program.days if "upper" in day.day_name.lower()]

    assert upper_days
    for day in [*upper_days, *full_program.days]:
        warmup_ids = {movement.exercise_id for movement in day.warmup_exercises}
        equipment_categories = {
            db.get_exercise_library_entry(movement.exercise_id)["equipment"].casefold()
            for movement in day.warmup_exercises
        }
        assert len(day.warmup_exercises) == 3
        assert len(warmup_ids) == 3
        assert equipment_categories <= allowed_equipment

    if equipment_access == COMMERCIAL_GYM:
        for day in upper_days:
            warmup_ids = {movement.exercise_id for movement in day.warmup_exercises}
            assert {"216", "235"}.issubset(warmup_ids)
            assert warmup_ids & {"979", "1015"}
    elif equipment_access == HOME_GYM:
        for day in upper_days:
            warmup_ids = {movement.exercise_id for movement in day.warmup_exercises}
            assert "864" in warmup_ids
            assert warmup_ids & {"3011", "3021"}
    else:
        for day in upper_days:
            warmup_ids = {movement.exercise_id for movement in day.warmup_exercises}
            assert {"3011", "3021", "3699"}.issubset(warmup_ids)


@pytest.mark.parametrize(
    "gender,frequency,preference",
    [("male", 3, None), ("male", 4, None), ("female", 3, None), ("male", 5, "PPL")],
)
def test_weekly_muscle_coverage_guarantees(gender, frequency, preference):
    program = _generate(gender, frequency, preference=preference)
    slots = {exercise.slot_key for day in program.days for exercise in day.exercises}
    for required in ["incline_press", "flat_press", "vertical_pull", "horizontal_row", "side_delts", "rear_delts", "calf", "adductors", "abs"]:
        assert required in slots, f"Weekly coverage missing '{required}': {sorted(slots)}"
    arm_slots = {"biceps_preacher", "biceps_alt"}
    triceps_slots = {"triceps_pushdown", "triceps_overhead"}
    assert len(arm_slots & slots) >= 2, f"Biceps direct work missing: {sorted(slots)}"
    assert len(triceps_slots & slots) >= 2, f"Triceps direct work missing: {sorted(slots)}"
    assert {"forearm_wrist", "forearm_reverse"} & slots, "Forearm work missing"
    slots_by_day = {
        day.day_name: {exercise.slot_key for exercise in day.exercises}
        for day in program.days
    }
    if frequency == 3:
        # Rows on two days carry the traps; no shrug (Thomas, 2026-12-15).
        assert "horizontal_row" in slots_by_day["Full Body #2"]
        assert {"vertical_pull", "horizontal_row"} <= slots_by_day["Full Body #3"]
        return
    assert "shrug" in slots, "Shrug (Kelso nearest-match) work missing"
    if frequency == 4:
        assert "horizontal_row" in slots_by_day["Upper 1"]
        assert "shrug" in slots_by_day["Upper 2"]
    else:
        assert "chest_fly" in slots_by_day["Push"]
        assert "shrug" in slots_by_day["Pull"]


@pytest.mark.parametrize("gender,frequency", [("male", 3), ("female", 3)])
def test_incline_and_front_pulldown_reach_programs(gender, frequency):
    program = _generate(gender, frequency)
    names = {exercise.exercise_name.lower() for day in program.days for exercise in day.exercises}
    assert any("incline" in name and ("press" in name or "bench" in name) for name in names), names
    assert any(("pulldown" in name or "pull-up" in name or "pull up" in name) for name in names), names


def test_commercial_gym_vertical_pull_prescribes_lat_pulldown():
    program = _generate("male", 3, preference="Push/Pull/Legs")
    vertical_pulls = [
        exercise
        for day in program.days
        for exercise in day.exercises
        if exercise.slot_key == "vertical_pull"
    ]
    assert vertical_pulls
    assert all(exercise.exercise_name == "Lat Pulldown (Cable)" for exercise in vertical_pulls)
    assert vertical_pulls[0].suggested_substitutes[0].exercise_name == "Standing Single-Arm Pulldown (Cable)"


def test_generation_is_repeatable_and_offers_ordered_staple_substitutes():
    first = _generate("male", 4, preference="Upper/Lower")
    second = _generate("male", 4, preference="Upper/Lower")
    assert first.model_dump() == second.model_dump()
    loaded = db.ledger.get_active_program()
    assert loaded is not None
    assert [day.model_dump() for day in loaded.days] == [day.model_dump() for day in second.days]

    exercises = [exercise for day in first.days for exercise in day.exercises]
    assert any(exercise.suggested_substitutes for exercise in exercises)
    ham_curls = [exercise for exercise in exercises if exercise.slot_key == "ham_curl"]
    assert ham_curls and "seated leg curl" in ham_curls[0].exercise_name.lower()
    triceps_overhead = [exercise for exercise in exercises if exercise.slot_key == "triceps_overhead"]
    assert triceps_overhead and triceps_overhead[0].exercise_name == "Overhead Rope Triceps Extension (Cable)"
    biceps_alternatives = [exercise for exercise in exercises if exercise.slot_key == "biceps_alt"]
    assert biceps_alternatives and biceps_alternatives[0].exercise_id == "318"


def test_equipment_access_generation_uses_staples_then_signature_substitutes(scripted_chat_model):
    # The custom Glute Specialized preference needs a structured plan; all
    # catalog assertions below depend only on exercise-slot resolution.
    scripted_chat_model.default_turn = get_default_split(5)
    preferences = (
        ("Full Body", 5),
        ("Upper/Lower", 5),
        ("Push/Pull/Legs", 5),
        ("Arnold", 3),
        ("Anterior/Posterior", 4),
        ("Glute Specialized", 5),
    )
    programs = {
        access: [
            _generate("female" if index % 2 else "male", frequency, preference, equipment_access=access)
            for index, (preference, frequency) in enumerate(preferences)
        ]
        for access in EQUIPMENT_ACCESS_VALUES
    }

    for access, access_programs in programs.items():
        for program in access_programs:
            for day in program.days:
                day_ids = {exercise.exercise_id for exercise in day.exercises}
                for exercise in day.exercises:
                    slot = exercise.slot_key
                    candidates = fetch_slot_candidates(slot, access, "None", limit=100, ledger=db.ledger)
                    source_slot = slot
                    allowed = [
                        candidate for staple_id in SLOT_STAPLES[slot]
                        for candidate in candidates if str(candidate["id"]) == staple_id
                    ]
                    prior = [item.exercise_id for item in day.exercises if item is not exercise]
                    expected = next((item for item in allowed if str(item["id"]) not in prior), None)
                    if expected is None:
                        signature_matches = [
                            item for item in candidates
                            if _candidate_matches_slot_signature(slot, item)
                        ]
                        expected = next(
                            (item for item in signature_matches if str(item["id"]) not in prior),
                            None,
                        )
                    if expected is None:
                        fallback_options = (
                            *SLOT_FALLBACKS.get(slot, {}).get(None, ()),
                            *SLOT_FALLBACKS.get(slot, {}).get(access, ()),
                        )
                        for fallback_slot in fallback_options:
                            fallback_candidates = fetch_slot_candidates(
                                fallback_slot, access, "None", limit=100, ledger=db.ledger
                            )
                            allowed = [
                                candidate for staple_id in SLOT_STAPLES[fallback_slot]
                                for candidate in fallback_candidates
                                if str(candidate["id"]) == staple_id
                            ]
                            expected = next((item for item in allowed if str(item["id"]) not in prior), None)
                            if expected is not None:
                                source_slot = fallback_slot
                                break
                    assert expected is not None, f"{access} has no allowed Staple or signature match for {slot}"
                    expected_is_staple = any(
                        str(item["id"]) == str(expected["id"]) for item in allowed
                    )
                    if not expected_is_staple:
                        assert _candidate_matches_slot_signature(source_slot, expected)
                        assert not any(str(item["id"]) not in prior for item in allowed), (
                            f"{access} skipped an unused Staple for {slot}"
                        )
                    else:
                        assert any(str(item["id"]) == exercise.exercise_id for item in allowed), (
                            f"{access} prescribed non-Staple {exercise.exercise_name} for {slot}"
                        )
                    assert exercise.exercise_id == str(expected["id"])
                    suggestion_pool = fetch_slot_candidates(
                        source_slot, access, "None", limit=100, ledger=db.ledger
                    )
                    suggestion_by_id = {
                        str(candidate["id"]): candidate for candidate in suggestion_pool
                    }
                    staple_ids = set(SLOT_STAPLES[source_slot])
                    suggestion_options = [
                        suggestion_by_id[staple_id]
                        for staple_id in SLOT_STAPLES[source_slot]
                        if staple_id in suggestion_by_id
                    ]
                    suggestion_options.extend(
                        candidate
                        for candidate in suggestion_pool
                        if str(candidate["id"]) not in staple_ids
                        and _candidate_matches_slot_signature(source_slot, candidate)
                    )
                    expected_substitutes = [
                        str(item["id"]) for item in suggestion_options
                        if str(item["id"]) != exercise.exercise_id and str(item["id"]) not in day_ids
                    ][:2]
                    actual_substitutes = [item.exercise_id for item in exercise.suggested_substitutes]
                    assert actual_substitutes == expected_substitutes, (
                        f"{access} {slot} {exercise.exercise_id}"
                    )
                    assert len(actual_substitutes) == len(set(actual_substitutes))
                    assert exercise.exercise_id not in actual_substitutes
                    assert all(
                        equipment_access_allows(
                            access,
                            db.get_exercise_library_entry(substitute_id)["equipment"],
                        )
                        for substitute_id in actual_substitutes
                    )
        for slot in SLOT_SPECS:
            direct = fetch_slot_candidates(slot, access, "None", limit=100, ledger=db.ledger)
            direct_staples = [item for item in direct if str(item["id"]) in SLOT_STAPLES[slot]]
            direct_signatures = [
                item for item in direct if _candidate_matches_slot_signature(slot, item)
            ]
            if direct_staples or direct_signatures:
                continue
            if access == BODYWEIGHT_ONLY and slot in BODYWEIGHT_UNAVAILABLE_SLOTS:
                continue
            options = (
                *SLOT_FALLBACKS.get(slot, {}).get(None, ()),
                *SLOT_FALLBACKS.get(slot, {}).get(access, ()),
            )
            assert any(
                any(
                    str(item["id"]) in SLOT_STAPLES[fallback_slot]
                    for item in fetch_slot_candidates(fallback_slot, access, "None", limit=100, ledger=db.ledger)
                )
                for fallback_slot in options
            ), f"{access} has neither a direct Staple nor an allowed fallback for {slot}"


def test_generated_staples_do_not_use_known_wrong_name_matches(monkeypatch):
    wrong_ids = {"1414", "104", "102", "1432", "741", "744", "329", "190"}
    for access in EQUIPMENT_ACCESS_VALUES:
        program = _generate("male", 5, "Full Body", equipment_access=access)
        for day in program.days:
            for exercise in day.exercises:
                assert exercise.exercise_id not in wrong_ids
                assert all(item.exercise_id not in wrong_ids for item in exercise.suggested_substitutes)

    focused_plan = DynamicSplitPlan(
        split_name="Staple Match Cases",
        days=[CustomDayPlan(
            day_order=1,
            day_name="Match Cases",
            target_slots=["biceps_preacher", "forearm_wrist", "quad_compound", "vertical_pull"],
        )],
    )
    monkeypatch.setattr(program_generator, "resolve_split", lambda **_kwargs: focused_plan)
    focused = _generate("male", 3, "Full Body", equipment_access=COMMERCIAL_GYM)
    prescribed = {exercise.slot_key: exercise.exercise_id for exercise in focused.days[0].exercises}
    expected = {
        "biceps_preacher": "592",
        "forearm_wrist": "1412",
        "quad_compound": "743",
        "vertical_pull": "150",
    }
    # The one-day week also gets its missing essential muscles (#1038); the four match cases hold.
    assert {slot: prescribed.get(slot) for slot in expected} == expected
    assert all(
        substitute.exercise_id not in wrong_ids
        for exercise in focused.days[0].exercises
        for substitute in exercise.suggested_substitutes
    )


@pytest.mark.parametrize("preference", [None, "Full Body"])
@pytest.mark.parametrize("frequency", [3, 4, 5])
def test_the_first_forearm_exercise_is_a_reverse_curl(frequency, preference):
    """#788: a reverse curl leads forearm work; wrist curls come second.

    The Full Body choice spreads muscle groups by load, so it is checked too.
    """
    program = _generate("male", frequency, preference)
    forearm = [
        exercise
        for day in program.days
        for exercise in day.exercises
        if exercise.slot_key in {"forearm_wrist", "forearm_reverse"}
    ]
    assert forearm, "Forearm work missing"
    assert forearm[0].slot_key == "forearm_reverse"
    assert forearm[0].exercise_id == "80"  # Reverse Curl (Barbell), the first staple
    assert all(exercise.slot_key == "forearm_wrist" for exercise in forearm[1:])


def test_forearm_staples_fit_their_slots():
    from agent.focus_muscles import FOCUS_EXTRA_TABLE

    assert FOCUS_EXTRA_TABLE["forearms"]["main_slot"] == "forearm_reverse"
    assert SLOT_STAPLES["forearm_reverse"] == ("80", "451", "382", "206", "mayos:7")
    assert SLOT_STAPLES["forearm_wrist"][0] == "1412"
    assert SLOT_SPECS["forearm_reverse"].primary_actions == ("Elbow Flexion",)
    assert "Wrist Extension" in SLOT_SPECS["forearm_wrist"].primary_actions


def test_no_duplicate_exercises_within_a_day():
    program = _generate("male", 4)
    for day in program.days:
        ids = [exercise.exercise_id for exercise in day.exercises]
        assert len(ids) == len(set(ids)), f"Duplicate exercise inside {day.day_name}"


def test_generated_programs_leave_catalog_technique_out_of_exercise_notes():
    program = _generate("male", 4)
    assert program.instructions == ""
    for day in program.days:
        for exercise in day.exercises:
            assert exercise.notes == "", exercise.exercise_name
    stored = db.ledger.get_active_program()
    assert stored is not None
    assert all(not exercise.notes for day in stored.days for exercise in day.exercises)


def test_prescriptions_follow_reference_scheme():
    program = _generate("male", 4)
    for day in program.days:
        for exercise in day.exercises:
            assert 0 <= exercise.warmup_sets <= 4
            assert 1 <= exercise.working_sets <= 2
            assert exercise.target_reps_min >= 4
            assert exercise.target_reps_max <= 30
            spec = SLOT_SPECS[exercise.slot_key]
            expected_reps = apply_rep_preference(spec.reps, "balanced")
            assert (exercise.target_reps_min, exercise.target_reps_max) == expected_reps
            assert exercise.rest_seconds == spec.rest_seconds
            assert exercise.warmup_sets == spec.warmup_sets


def test_every_slot_spec_matches_its_class_prescription_ranges():
    assert {prescription_class(SLOT_SPECS[key]) for key in ("calf", "abs")} == {"calf_abs"}
    for spec in SLOT_SPECS.values():
        ranges = EXPECTED_PRESCRIPTION_RANGES[prescription_class(spec)]
        rest_min, rest_max = ranges["rest_seconds"]
        warmup_min, warmup_max = ranges["warmup_sets"]
        assert rest_min <= spec.rest_seconds <= rest_max, spec.key
        assert warmup_min <= spec.warmup_sets <= warmup_max, spec.key


@pytest.mark.parametrize(
    "training_age_years,expected_experience",
    [(0.5, "beginner"), (2.0, "intermediate"), (5.0, "advanced")],
    ids=["beginner", "intermediate", "advanced"],
)
def test_generation_prescribes_effort_by_experience(training_age_years, expected_experience):
    assert experience_level_for_training_age(training_age_years) == expected_experience
    program = _generate("male", 4, training_age_years=training_age_years)
    for day in program.days:
        for exercise in day.exercises:
            exercise_class = prescription_class(SLOT_SPECS[exercise.slot_key])
            minimum_rir, maximum_rir = EXPECTED_RIR_RANGES[(expected_experience, exercise_class)]
            assert len(exercise.set_groups) == 1, (day.day_name, exercise.slot_key)
            actual_rir = exercise.set_groups[0].target_rir
            assert exercise.target_rpe == 10 - actual_rir
            reason_day = next(item for item in program.program_rationale["days"] if item["day_order"] == day.day_order)
            reason = next(item["rationale"] for item in reason_day["exercises"] if item["exercise_id"] == exercise.exercise_id)
            rir_reason = reason["prescription"]["rir"]
            if rir_reason["code"] == "rir.before_related_compound":
                # Trained before a related compound: RIR 2 unless working effort is easier (#823).
                working_rir = rir_reason["params"]["working_rir"]
                assert minimum_rir <= working_rir <= maximum_rir, (day.day_name, exercise.slot_key)
                assert actual_rir == max(working_rir, 2.0), (day.day_name, exercise.slot_key)
            else:
                assert rir_reason["code"] == "rir.test_set_rule"
                assert minimum_rir <= actual_rir <= maximum_rir, (day.day_name, exercise.slot_key)


@pytest.mark.parametrize(
    "training_age_years,expected_phrase",
    [
        (0.5, "stop 0–1 reps short of failure"),
        (2.0, "technical failure: the last full-range rep that looks like the first"),
        (5.0, "technical failure: the last full-range rep that looks like the first"),
    ],
    ids=["beginner", "intermediate", "advanced"],
)
def test_isolation_cue_matches_player_experience(training_age_years, expected_phrase):
    experience = experience_level_for_training_age(training_age_years)
    cue = program_generator.get_biomechanical_cue("lateral raise", experience)
    assert expected_phrase in cue


def test_default_templates_keep_weekly_working_set_totals_low():
    """Default templates keep daily volume bounded while weekly muscle work repeats."""
    expected_ranges = {
        ("male", 3): (18, 18),
        ("male", 4): (12, 16),
        ("male", 5): (10, 12),
        ("female", 3): (18, 18),
    }
    for (gender, frequency), (low, high) in expected_ranges.items():
        program = _generate(gender, frequency)
        totals = [sum(exercise.working_sets for exercise in day.exercises) for day in program.days]
        for total, day in zip(totals, program.days, strict=True):
            assert low <= total <= high, f"{gender} {frequency}d {day.day_name}: {total} working sets"
        weekly = sum(totals)
        assert weekly <= 56, f"{gender} {frequency}d weekly working sets too high: {weekly}"


def test_coach_pattern_days_apply_two_sets_per_slot():
    program = _generate("male", 3)
    for day in program.days:
        plan = next(
        plan_day
            for plan_day in get_split_plan("full_body", 3, "male").days
            if plan_day.day_name == day.day_name
        )
        assert plan.sets_family == "coach"
        assert len(plan.double_slots) <= 2
        for exercise in day.exercises:
            assert exercise.working_sets == 2, f"{day.day_name}/{exercise.slot_key} should carry 2 sets"


def test_anterior_posterior_split_preset_exists():
    plan = get_split_plan("anterior_posterior", 4, "male")
    assert plan is not None
    names = [day.day_name for day in plan.days]
    assert names == ["Anterior", "Posterior", "Anterior 2", "Posterior 2"]
    assert all(day.target_slots for day in plan.days)
    assert plan.days[0].warmup_family == "upper"
    assert plan.days[1].warmup_family == "upper"


def test_arnold_split_preset_matches_sample_shape():
    plan = get_split_plan("arnold", 3, "male")
    assert plan is not None
    counts = [len(day.target_slots) for day in plan.days]
    assert counts == [7, 7, 7]
    assert [day.day_name for day in plan.days] == ["Chest, Lats & Traps", "Shoulders & Arms", "Legs"]


def test_arnold_x_ul_matches_belghamdi_day_sizes():
    plan = get_split_plan("arnold_x_ul", 5, "male")
    assert plan is not None
    assert [len(day.target_slots) for day in plan.days] == [7, 7, 6, 7, 6]


def test_arnold_hybrid_is_only_available_at_five_days():
    plan_5 = get_split_plan("arnold", 5, "male")
    assert plan_5.split_name == "Arnold × Upper/Lower"
    assert [day.day_name for day in plan_5.days] == ["Chest, Lats & Traps", "Shoulders & Arms", "Lower A", "Upper", "Lower B"]
    assert [len(day.target_slots) for day in plan_5.days] == [7, 7, 6, 7, 6]

    assert get_split_plan("arnold", 4, "male") is None
    assert get_split_plan("arnold_x_ul", 4, "male") is None
    assert get_split_plan("arnold_x_ul", 3, "male") is None

    plan_3 = get_split_plan("arnold", 3, "male")
    assert plan_3 is not None
    assert [day.day_name for day in plan_3.days] == ["Chest, Lats & Traps", "Shoulders & Arms", "Legs"]


def test_five_day_ppl_upper_lower_has_balanced_volume():
    program = _generate("male", 5, preference="PPL")

    assert program.split_type == "PPL × UL"
    assert [day.day_name for day in program.days] == ["Upper", "Lower", "Push", "Pull", "Legs"]
    slots_by_day = {
        day.day_name: [exercise.slot_key for exercise in day.exercises]
        for day in program.days
    }
    assert slots_by_day["Push"] == [
        "incline_press", "side_delts", "shoulder_press", "chest_fly",
        "triceps_overhead",
    ]
    assert slots_by_day["Upper"] == [
        "flat_press", "vertical_pull", "horizontal_row", "forearm_reverse",
        "biceps_preacher", "triceps_pushdown",
    ]
    assert slots_by_day["Lower"] == [
        "quad_compound", "adductors", "ham_curl", "glute_thrust", "calf", "abs",
    ]
    assert slots_by_day["Pull"] == [
        "vertical_pull", "rear_delts", "shrug", "biceps_alt", "forearm_wrist",
    ]
    assert {
        day.day_name for day in program.days
        if any(exercise.slot_key == "vertical_pull" for exercise in day.exercises)
    } == {"Upper", "Pull"}
    chest_days = [
        [exercise for exercise in day.exercises if exercise.slot_key in {"incline_press", "flat_press", "chest_fly"}]
        for day in program.days
    ]
    assert sum(exercise.working_sets for day in chest_days for exercise in day) == 6
    assert sum(bool(day) for day in chest_days) == 2
    totals = [sum(exercise.working_sets for exercise in day.exercises) for day in program.days]
    assert all(10 <= total <= 15 for total in totals), totals
    assert totals == [12, 12, 10, 10, 12]
    assert sum(totals) == 56


@pytest.mark.parametrize(
    ("frequency", "preference"),
    [
        (2, "PPL"),
        (4, "PPL"),
        (2, "Arnold"),
        (3, "Arnold × Upper/Lower"),
        (4, "Arnold × Upper/Lower"),
    ],
)
def test_player_generation_falls_back_for_removed_split_combinations(frequency, preference):
    program = _generate("male", frequency, preference=preference)

    assert program.split_type == get_default_split(frequency, "male").split_name


def test_anterior_posterior_five_day_has_unique_day_names():
    plan = get_split_plan("anterior_posterior", 5, "male")
    assert plan is not None
    names = [day.day_name for day in plan.days]
    assert names == ["Anterior", "Posterior", "Anterior 2", "Posterior 2", "Anterior 3"]
    assert len(names) == len(set(names))
    assert all(len(day.target_slots) >= 6 for day in plan.days)


def test_keyword_matching_is_not_hijacked_by_body_part_phrases():
    assert match_split_keyword("I have lower back pain, keep the program easy") is None
    assert match_split_keyword("focus on upper chest please") is None
    assert match_split_keyword("posterior chain focus with more back volume") is None
    assert match_split_keyword("give me an upper lower split") == "upper_lower"
    assert match_split_keyword("I want Upper, Lower, and an isolated Arms & Shoulders day") == "upper_lower"
    assert match_split_keyword("push/pull/legs") == "ppl"
    assert match_split_keyword("PPL") == "ppl"
    assert match_split_keyword("fullbody please") == "full_body"
    assert match_split_keyword("total body") == "full_body"
    assert match_split_keyword("anterior posterior") == "anterior_posterior"
    assert match_split_keyword("arnold style") == "arnold"


@pytest.mark.parametrize(
    "preference",
    [
        "ppl, chest x back, full arms",
        "PPL + chest & back + arms",
        "push pull legs then chest and back and an arms day",
        "change my routine from ppl ul to ppl chestxback fullarm",
    ],
)
def test_ppl_chest_back_arms_requests_pick_the_new_split(preference):
    assert match_split_keyword(preference) == "ppl_x_chest_back_arms"


def test_ppl_chest_back_arms_keywords_leave_other_splits_alone():
    assert match_split_keyword("ppl x ul") == "ppl_x_ul"
    assert match_split_keyword("PPL upper/lower") == "ppl_x_ul"
    assert match_split_keyword("push/pull/legs") == "ppl"
    assert match_split_keyword("my chest and back are sore") is None


def test_ppl_chest_back_arms_plan_has_five_named_days():
    assert SPLIT_SUPPORTED_FREQUENCIES["ppl_x_chest_back_arms"] == (5,)
    plan = get_split_plan("ppl_x_chest_back_arms", 5)
    assert plan is not None
    assert [day.day_name for day in plan.days] == ["Push", "Pull", "Legs", "Chest & Back", "Arms"]
    assert plan.split_name == "PPL × Chest & Back × Arms"
    assert get_split_plan("ppl_x_chest_back_arms", 4) is None
    assert "ppl_x_chest_back_arms" not in {key for key, _ in valid_splits_for(5)}


def test_ppl_chest_back_arms_program_covers_every_muscle_group():
    program = _generate("male", 5, preference="ppl, chest x back, full arms")
    assert [day.day_name for day in program.days] == ["Push", "Pull", "Legs", "Chest & Back", "Arms"]
    slots = {exercise.slot_key for day in program.days for exercise in day.exercises}
    for required in (
        "incline_press", "flat_press", "chest_fly", "vertical_pull", "horizontal_row",
        "side_delts", "rear_delts", "calf", "adductors", "abs", "shrug",
    ):
        assert required in slots, f"Weekly coverage missing '{required}': {sorted(slots)}"
    assert {"biceps_preacher", "biceps_alt"} <= slots
    assert {"triceps_pushdown", "triceps_overhead"} <= slots


@pytest.mark.parametrize(
    ("preference", "expected_split"),
    [
        (
            "Arrange four weekly sessions by front-side and back-side movement emphasis, "
            "with a glute priority.",
            None,
        ),
        ("Full Body (Glute Priority)", None),
        ("female_full_body", None),
    ],
)
def test_glute_priority_is_not_matched_as_a_new_split(preference, expected_split):
    assert match_split_keyword(preference) == expected_split
    if preference in {"Full Body (Glute Priority)", "female_full_body"}:
        assert resolve_split(3, preference).split_name == get_default_split(3).split_name


def test_retired_glute_split_is_not_a_selectable_split():
    for frequency in range(1, 6):
        assert all(split_id != "female_full_body" for split_id, _ in valid_splits_for(frequency))


@pytest.mark.parametrize(
    ("saved_weak_points", "expected_weak_points"),
    [
        (None, [{"muscle": "glutes", "source": "migrated"}]),
        ([], []),
    ],
)
def test_retired_glute_split_migrates_only_an_unanswered_weak_point_answer(
    saved_weak_points, expected_weak_points
):
    first = _generate("female", 3)
    legacy_program = first.model_dump()
    legacy_program["split_type"] = "Full Body (Glute Priority)"
    legacy_program["program_name"] = "Full Body (Glute Priority)"
    db.ledger.save_training_program(legacy_program)
    legacy_version = db.ledger.get_active_program().version
    if saved_weak_points is not None:
        profile = db.ledger.get_player_profile()
        profile["weak_points"] = saved_weak_points
        db.ledger.upsert_player_profile(profile)

    regenerated = program_generator.generate_program_pipeline(ledger=db.ledger)[0]
    profile = db.ledger.get_player_profile()

    assert regenerated.split_type == "Full Body Tri-Phase"
    assert profile["weak_points"] == expected_weak_points
    assert db.ledger.get_program_by_version(legacy_version).split_type == "Full Body (Glute Priority)"


def test_legacy_glute_regeneration_honors_upper_lower_request_and_migrates_focus():
    first = _generate("female", 4)
    legacy_program = first.model_dump()
    legacy_program["split_type"] = "Full Body (Glute Priority)"
    legacy_program["program_name"] = "Full Body (Glute Priority)"
    db.ledger.save_training_program(legacy_program)

    regenerated = program_generator.generate_program_pipeline(
        user_split_override="Upper/Lower", ledger=db.ledger
    )[0]

    assert regenerated.split_type == "Upper / Lower (Arms & Delts Augmented)"
    focus = regenerated.program_rationale["focus_muscles"]
    assert len(focus) == 1
    assert (focus[0]["muscle"], focus[0]["source"], focus[0]["status"]) == (
        "glutes", "migrated", "added"
    )


def test_coach_split_id_is_preserved_with_a_legacy_glute_active_program():
    first = _generate("female", 4)
    legacy_program = first.model_dump()
    legacy_program["split_type"] = "Full Body (Glute Priority)"
    legacy_program["program_name"] = "Full Body (Glute Priority)"
    db.ledger.save_training_program(legacy_program)

    draft, _ = program_generator.generate_program_draft_pipeline(
        program_generator.ProgramGenerationRequest(
            frequency_override=4, split_id_override="upper_lower"
        ),
        ledger=db.ledger,
    )

    assert draft.split_type == "Upper / Lower (Arms & Delts Augmented)"
    assert db.ledger.get_active_program().split_type == "Full Body (Glute Priority)"


def test_unsupported_keyword_frequency_falls_back_to_default():
    assert resolve_split(1, "arnold split").split_name == resolve_split(1).split_name
    assert resolve_split(1, "ppl").split_name == resolve_split(1).split_name
    assert resolve_split(1, "upper lower").split_name == resolve_split(1).split_name


@pytest.mark.parametrize(
    ("frequency", "preference"),
    [
        (2, "PPL"),
        (4, "PPL"),
        (2, "Arnold"),
        (3, "Arnold × Upper/Lower"),
        (4, "Arnold × Upper/Lower"),
        (3, "PPL × UL"),
        (4, "PPL × UL"),
    ],
)
def test_removed_split_frequencies_fall_back_to_the_frequency_default(frequency, preference):
    plan = resolve_split(frequency, preference)

    default_plan = get_default_split(frequency)
    assert plan.days == default_plan.days
    assert plan.split_reason_code == "split.unsupported_frequency"


def test_every_offered_split_and_auto_has_leg_training():
    leg_slots = {
        "quad_compound",
        "quad_lunge",
        "quad_iso",
        "ham_curl",
        "ham_hinge",
        "glute_thrust",
        "glute_iso",
        "adductors",
        "calf",
    }
    for gender in ("male", "female"):
        for frequency in range(1, 6):
            plans = [get_default_split(frequency, gender)]
            plans.extend(
                get_split_plan(split_id, frequency, gender)
                for split_id, _display_name in valid_splits_for(frequency, gender)
            )
            for plan in plans:
                assert plan is not None
                assert any(
                    len(leg_slots.intersection(day.target_slots)) >= 2
                    for day in plan.days
                ), f"{gender} {frequency}d {plan.split_name} has no leg day"


def test_resolve_split_routes_preferences_deterministically():
    assert resolve_split(3, "give me an arnold split").split_name.startswith("Arnold")
    assert "Anterior" in resolve_split(2, "anterior posterior").split_name
    assert resolve_split(3, "I want upper lower").split_name.startswith("Upper / Lower")
    assert resolve_split(3, "push pull legs").split_name.startswith("Push / Pull / Legs")


def test_schema_round_trip_persists_warmups_and_slots():
    program = _generate("male", 3)
    loaded = db.ledger.get_active_program()
    assert loaded is not None
    assert loaded.instructions == program.instructions
    for generated_day, stored_day in zip(program.days, loaded.days, strict=True):
        assert len(stored_day.exercises) == len(generated_day.exercises)
        assert len(stored_day.warmup_exercises) == len(generated_day.warmup_exercises)
        for generated_ex, stored_ex in zip(generated_day.exercises, stored_day.exercises, strict=True):
            assert stored_ex.slot_key == generated_ex.slot_key
            assert stored_ex.warmup_sets == generated_ex.warmup_sets
            assert stored_ex.notes == (generated_ex.notes or "")


def test_split_day_pools_cover_all_defined_days():
    for split_type, pool in SPLIT_DAY_POOLS.items():
        for day in pool:
            assert day.slots, f"{split_type}/{day.name} has no slots"
            assert all(slot in SLOT_SPECS for slot in day.slots)


def test_is_fat_loss_goal_patterns():
    assert is_fat_loss_goal("fat loss")
    assert is_fat_loss_goal("Losing weight")
    assert is_fat_loss_goal("lose weight for summer")
    assert is_fat_loss_goal("lose some weight")
    assert is_fat_loss_goal("losing a bit of weight")
    assert is_fat_loss_goal("weight loss")
    assert is_fat_loss_goal("cutting phase")
    assert is_fat_loss_goal("cut")
    assert is_fat_loss_goal("get lean")
    assert is_fat_loss_goal("shredding")
    assert is_fat_loss_goal("burn fat")
    assert is_fat_loss_goal("burning body fat")
    assert is_fat_loss_goal("reduce my body fat")
    assert is_fat_loss_goal("drop some fat")
    assert is_fat_loss_goal("lower body fat percentage")
    assert is_fat_loss_goal("fat reduction")
    assert is_fat_loss_goal("slim down")
    assert is_fat_loss_goal("slimming down")
    assert is_fat_loss_goal("get more defined")
    assert is_fat_loss_goal("look defined")
    assert is_fat_loss_goal("recomp")
    assert is_fat_loss_goal("recomposition")
    assert is_fat_loss_goal("tone up")
    assert is_fat_loss_goal("get toned")
    assert is_fat_loss_goal("toning")
    assert is_fat_loss_goal(None, "reach 12% body fat and lose weight")
    assert not is_fat_loss_goal("hypertrophy")
    assert not is_fat_loss_goal("bulking")
    assert not is_fat_loss_goal("muscle gain")
    assert not is_fat_loss_goal("gain weight")
    assert not is_fat_loss_goal("strength")
    assert not is_fat_loss_goal("progressive overload")
    assert not is_fat_loss_goal("get healthy")
    assert not is_fat_loss_goal("build more defined arms")
    assert not is_fat_loss_goal("well-defined shoulders")
    assert not is_fat_loss_goal("a ton of muscle")
    assert not is_fat_loss_goal(None, None)


def test_shared_goal_classifier_handles_english_arabic_and_boundaries():
    for goal in (
        "fat loss", "خسارة الدهون", "حرق الدهون", "تنشيف", "تخسيس", "أخس", "اخس",
        "نزول الوزن", "خسارة وزن", "خسارة الوزن", "إنقاص الوزن", "انقاص وزن",
        "تقليل الدهون", "خساره الدهون", "خَسَارَة الدهون", "خسـارة الدهون",
    ):
        assert classify_goal(goal) == "lose", goal
    for goal in (
        "bulk", "gain weight", "mass", "تضخيم", "زيادة الوزن", "زيادة وزن", "تضخم",
        "اتضخم", "عايز اتضخم", "زياده الوزن",
    ):
        assert classify_goal(goal) == "gain", goal
    for goal in ("lower back pain", "get stronger", "bodybuilding", "زيادة الوزنات"):
        assert classify_goal(goal) is None, goal
    assert classify_goal("bulk", "lose weight") == "gain"
    assert classify_goal("get stronger", "lose weight") == "lose"


@pytest.mark.parametrize("gender,frequency", [("male", 3), ("female", 3)])
def test_fat_loss_goal_adds_cardio_finisher_to_every_day(gender, frequency):
    program = _generate(gender, frequency, goal="fat loss")
    for day in program.days:
        assert day.cardio.model_dump(exclude_none=True) == FAT_LOSS_CARDIO_NOTE
    loaded = db.ledger.get_active_program()
    assert loaded is not None
    for day in loaded.days:
        assert day.cardio.model_dump(exclude_none=True) == FAT_LOSS_CARDIO_NOTE


def test_bodyweight_only_fat_loss_uses_outdoor_cardio():
    program = _generate("male", 3, goal="fat loss", equipment_access="Bodyweight only")
    assert all(
        day.cardio.model_dump(exclude_none=True) == FAT_LOSS_CARDIO_BODYWEIGHT_NOTE
        for day in program.days
    )


def test_arabic_fat_loss_goal_adds_cardio_finisher_to_every_day():
    program = _generate("male", 4, goal="خسارة الدهون")
    assert all(
        day.cardio.model_dump(exclude_none=True) == FAT_LOSS_CARDIO_NOTE
        for day in program.days
    )


def test_long_term_fat_loss_goal_keeps_cardio_when_current_goal_is_bulk():
    program = _generate("male", 4, goal="bulk", long_term_goal="lose weight")
    assert all(
        day.cardio.model_dump(exclude_none=True) == FAT_LOSS_CARDIO_NOTE
        for day in program.days
    )


def test_other_goals_keep_default_cardio():
    for goal in ("hypertrophy", "bulking", "strength"):
        program = _generate("male", 4, goal=goal)
        for day in program.days:
            assert day.cardio and day.cardio.startswith("Light cardio:"), f"{goal}/{day.day_name}: {day.cardio}"
    full_body = _generate("male", 3, goal="bulking")
    assert all(day.cardio is None for day in full_body.days)


def test_goal_changes_only_the_cardio_layer():
    fat_loss = _generate("male", 4, goal="fat loss")
    hypertrophy = _generate("male", 4, goal="hypertrophy")
    assert [day.day_name for day in fat_loss.days] == [day.day_name for day in hypertrophy.days]
    for fl_day, hy_day in zip(fat_loss.days, hypertrophy.days, strict=True):
        fl_shape = [
            (ex.slot_key, ex.working_sets, ex.warmup_sets, ex.target_reps_min, ex.target_reps_max, ex.rest_seconds)
            for ex in fl_day.exercises
        ]
        hy_shape = [
            (ex.slot_key, ex.working_sets, ex.warmup_sets, ex.target_reps_min, ex.target_reps_max, ex.rest_seconds)
            for ex in hy_day.exercises
        ]
        assert fl_shape == hy_shape, f"Lifting program changed for {fl_day.day_name}"
        assert fl_day.cardio.model_dump(exclude_none=True) == FAT_LOSS_CARDIO_NOTE
        assert hy_day.cardio is None or isinstance(hy_day.cardio, str)


def test_is_poor_recovery_patterns():
    assert is_poor_recovery("high stress, 5 hours sleep")
    assert is_poor_recovery("poor sleep")
    assert is_poor_recovery("I get 4 hours most nights")
    assert is_poor_recovery("insomnia lately")
    assert is_poor_recovery("sleep deprivation")
    assert is_poor_recovery("stressed")
    assert is_poor_recovery("lots of stress at work")
    assert not is_poor_recovery("good sleep, 8 hours, low stress")
    assert not is_poor_recovery("normal")
    assert not is_poor_recovery("7 hours sleep, low stress")
    assert not is_poor_recovery("well rested")
    assert not is_poor_recovery(None)


def test_poor_recovery_cuts_escalated_sets_only():
    normal = _generate("male", 4)
    poor = _generate("male", 4, recovery="high stress, 5 hours sleep")
    compound_slots = {
        "quad_compound",
        "ham_hinge",
        "horizontal_row",
        "upper_back_pull",
        "flat_press",
        "incline_press",
        "vertical_pull",
        "shoulder_press",
        "glute_thrust",
    }
    for n_day, p_day in zip(normal.days, poor.days, strict=True):
        assert [e.slot_key for e in n_day.exercises] == [e.slot_key for e in p_day.exercises]
        cuts = 0
        for n_ex, p_ex in zip(n_day.exercises, p_day.exercises, strict=True):
            if n_ex.working_sets != p_ex.working_sets:
                assert p_ex.working_sets == 1, f"{p_day.day_name}/{p_ex.slot_key} dropped below 1 set"
                cuts += 1
            if n_ex.slot_key in compound_slots or n_ex.slot_key == "calf":
                assert p_ex.working_sets == n_ex.working_sets, f"{p_day.day_name}/{p_ex.slot_key} lost a set"
        assert cuts <= MAX_RECOVERY_CUTS_PER_DAY, f"{p_day.day_name} cut {cuts} sets"
    normal_weekly = sum(e.working_sets for d in normal.days for e in d.exercises)
    poor_weekly = sum(e.working_sets for d in poor.days for e in d.exercises)
    reduction = (normal_weekly - poor_weekly) / normal_weekly
    assert 0.10 <= reduction <= 0.19, f"Recovery cut {reduction:.0%} outside the designed dose"


def test_recovery_cut_composes_with_fat_loss_goal():
    program = _generate("male", 4, goal="fat loss", recovery="poor sleep")
    normal_weekly = sum(
        e.working_sets for d in _generate("male", 4).days for e in d.exercises
    )
    weekly = sum(e.working_sets for d in program.days for e in d.exercises)
    assert weekly < normal_weekly
    for day in program.days:
        assert day.cardio.model_dump(exclude_none=True) == FAT_LOSS_CARDIO_NOTE


def test_back_limitation_substitutes_hamstring_alternative():
    program = _generate("male", 4, limitations="lower back tightness")
    names = [e.exercise_name.lower() for d in program.days for e in d.exercises]
    assert not any("deadlift" in name or "good morning" in name for name in names)
    assert not any("clean" in name or "snatch" in name for name in names)
    for day in program.days:
        assert len(day.exercises) >= 6, f"{day.day_name} shrank to {len(day.exercises)} exercises"
    plan = get_default_split(4, "male")
    hinge_day_name = next(day.day_name for day in plan.days if "ham_hinge" in day.target_slots)
    hinge_day = next(day for day in program.days if day.day_name == hinge_day_name)
    assert not any(e.slot_key == "ham_hinge" for e in hinge_day.exercises)
    assert any(e.slot_key == "ham_curl" and e.exercise_id == "599" for e in hinge_day.exercises)

    full_body = _generate("male", 3, limitations="lower back tightness")
    for day in full_body.days:
        assert len(day.exercises) == 9, f"{day.day_name} lost an exercise to the back rule"


def test_mobility_limitations_leave_program_unchanged():
    baseline = _generate("male", 4)
    mobility = _generate("male", 4, limitations="shoulder lack of flexibility, lower body stiffness")
    for b_day, m_day in zip(baseline.days, mobility.days, strict=True):
        b_shape = [
            (ex.slot_key, ex.working_sets, ex.warmup_sets, ex.target_reps_min, ex.target_reps_max, ex.rest_seconds)
            for ex in b_day.exercises
        ]
        m_shape = [
            (ex.slot_key, ex.working_sets, ex.warmup_sets, ex.target_reps_min, ex.target_reps_max, ex.rest_seconds)
            for ex in m_day.exercises
        ]
        assert b_shape == m_shape, f"Mobility limitation changed the lifting plan for {b_day.day_name}"


@pytest.mark.parametrize(
    "request_text", ["ppl x upper/lower", "PPL × UL", "ppl upper lower", "hybrid ppl / upper-lower"]
)
def test_ppl_x_ul_requests_are_not_taken_as_upper_lower(request_text):
    assert match_split_keyword(request_text.lower()) == "ppl_x_ul"


@pytest.mark.parametrize("gender", ["male", "female"])
def test_three_day_full_body_days_open_with_push_pull_then_legs(gender):
    """Each day keeps push, pull and lower, and the main lift rotates (Thomas, 2026-12-15)."""
    from agent.program_session_time import _REGIONS

    program = _generate(gender, 3)
    for day, lead in zip(program.days, ("push", "pull", "lower"), strict=True):
        slots = [exercise.slot_key for exercise in day.exercises]
        assert all(any(slot in _REGIONS[region] for slot in slots) for region in _REGIONS), (day.day_name, slots)
        assert sum(exercise.working_sets for exercise in day.exercises) == 18, day.day_name
        assert slots[0] in _REGIONS[lead], (day.day_name, slots)


def test_bodyweight_only_upper_lower_includes_authored_bodyweight_staples():
    program = _generate("male", 4, equipment_access=BODYWEIGHT_ONLY)
    ids = {exercise.exercise_id for day in program.days for exercise in day.exercises}
    assert {"mayos:5", "mayos:6", "mayos:9"} <= ids
    assert program.program_name == "Upper / Lower (Arms & Delts Augmented)"
    assert program.split_type == "Upper / Lower (Arms & Delts Augmented)"


def test_upper_lower_without_side_or_rear_delts_uses_plain_name(monkeypatch):
    real_fetch = program_generator.fetch_slot_candidates

    def _without_delts(slot_key, *args, **kwargs):
        if slot_key in {"side_delts", "rear_delts"}:
            return []
        return real_fetch(slot_key, *args, **kwargs)

    monkeypatch.setattr(program_generator, "fetch_slot_candidates", _without_delts)
    program = _generate("male", 4)
    assert not any(
        exercise.slot_key in {"side_delts", "rear_delts"}
        for day in program.days
        for exercise in day.exercises
    )
    assert program.program_name == "Upper / Lower"
    assert program.split_type == "Upper / Lower (Arms & Delts Augmented)"
