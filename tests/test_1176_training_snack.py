"""Ticket #1176 part B: the snack added before evening training on a 3-meal day."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from core.meal_combinations import food_allowed_before_training, load_meal_combinations, meal_matches_combination
from core.meal_generator import TARGET_KEYS, MealGenerationInput, generate_meals, slot_targets
from core.meal_limits import weekly_allowances
from core.meal_search import fit_error
from core.meal_setup import MEAL_LAYOUTS, day_slots, training_meal_window
from database.ledger.nutrition_meals import _variant_requests, generate_variants
from service import food_log, meal_rules, meals
from tests.test_1159_meal_rules import _load_curated_staples
from tests.test_1176_before_training_meals import _setup, _targets
from tests.test_meals_api import _enable, _ledger_id, api, meals_api  # noqa: F401 - fixtures used by name

WITH_SNACK = ("breakfast", "lunch", "afternoon_snack", "dinner")


def _request(calories=2200, protein_g=150, *, setup=None, training_day=True, **fields):
    allowances = weekly_allowances(4, "male", ())
    return MealGenerationInput(
        targets=_targets(calories, protein_g), setup=setup or _setup(3, "evening"),
        training_day=training_day, staples=_load_curated_staples(), rules=load_meal_combinations(),
        limits=allowances["training_day" if training_day else "rest_day"],
        **{"before_training_rules": True, "animal_protein_rule": True, "meal_amount_limits": True,
           "training_snack": True, **fields},
    )


def _gap(variant, request):
    return fit_error(
        tuple(variant["totals"][key] for key in TARGET_KEYS),
        tuple(request.targets[key] for key in TARGET_KEYS),
    )[0]


@pytest.mark.parametrize("meal_count", [3, 4, 5])
@pytest.mark.parametrize("training_time", ["morning", "afternoon", "evening"])
def test_only_three_meals_with_evening_training_gain_a_slot(meal_count, training_time):
    setup = _setup(meal_count, training_time)
    gains = meal_count == 3 and training_time == "evening"
    assert day_slots(setup, True, training_snack=True) == (WITH_SNACK if gains else MEAL_LAYOUTS[meal_count])
    assert day_slots(setup, False, training_snack=True) == MEAL_LAYOUTS[meal_count]
    assert day_slots(setup, True) == MEAL_LAYOUTS[meal_count]
    window = training_meal_window(setup, True, training_snack=True)
    if gains:
        assert (window.before_slot, window.before_kind, window.after_slot) == ("afternoon_snack", "snack", "dinner")
    else:
        assert window == training_meal_window(setup, True)


def test_snack_target_is_small_mostly_carbs_and_inside_the_day():
    request = _request()
    shares = slot_targets(request, request.targets)
    assert tuple(shares) == WITH_SNACK
    snack = shares["afternoon_snack"]
    assert 100 <= snack["calories"] <= 220
    assert 4 * snack["carbs_g"] >= 0.9 * snack["calories"]
    for key in TARGET_KEYS:
        assert sum(share[key] for share in shares.values()) == pytest.approx(request.targets[key])
    # The first meal after training still gets more carbs than lunch.
    assert shares["dinner"]["carbs_g"] > shares["lunch"]["carbs_g"]


@pytest.mark.parametrize(("calories", "protein_g"), [(1600, 110), (2400, 160), (3200, 190)])
@pytest.mark.parametrize(("vegetarian", "allergies"), [(False, []), (False, ["eggs", "milk"]), (True, []), (True, ["milk"])])
def test_snack_follows_the_food_rules_and_the_day_still_fits(calories, protein_g, vegetarian, allergies):
    rules = load_meal_combinations()
    request = _request(calories, protein_g, setup=_setup(3, "evening", vegetarian=vegetarian, allergies=allergies))
    variant = generate_meals(request)
    assert variant["status"] == "ready"
    assert [meal["slot"] for meal in variant["meals"]] == list(WITH_SNACK)
    assert [meal["slot"] for meal in variant["meals"] if meal.get("before_training_snack")] == ["afternoon_snack"]
    snack = variant["meals"][2]
    assert all(food_allowed_before_training(rules, food, "snack") for food in snack["foods"])
    assert meal_matches_combination(rules, "afternoon_snack", snack["foods"], vegetarian=vegetarian)
    assert snack["totals"]["calories"] <= max(320, 0.12 * calories)
    # The snack is part of the day's totals.
    assert variant["totals"]["calories"] == pytest.approx(
        sum(meal["totals"]["calories"] for meal in variant["meals"]))
    without = generate_meals(replace(request, training_snack=None))
    # A big vegetarian day without milk is short of protein either way; the snack moves it only a little.
    assert _gap(variant, request) <= _gap(without, request) + 0.03


def test_all_three_training_times_give_different_days_with_three_meals():
    days = [
        json.dumps(generate_meals(_request(setup=_setup(3, time)))["meals"], sort_keys=True)
        for time in ("morning", "afternoon", "evening")
    ]
    assert len(set(days)) == 3


def test_rest_day_and_switched_off_builder_keep_three_meals():
    assert [meal["slot"] for meal in generate_meals(_request(training_day=False))["meals"]] == list(MEAL_LAYOUTS[3])
    plain = generate_meals(_request(training_snack=None))
    assert [meal["slot"] for meal in plain["meals"]] == list(MEAL_LAYOUTS[3])
    assert generate_meals(_request(training_snack=False)) == plain
    assert generate_meals(_request(before_training_rules=None)) == generate_meals(
        _request(before_training_rules=None, training_snack=None))


def test_doctors_protein_ceiling_holds_with_the_snack():
    request = _request(2000, 55, protein_ceiling_g=60)
    variant = generate_meals(request)
    assert variant["status"] == "ready"
    assert len(variant["meals"]) == 4
    assert variant["totals"]["protein_g"] <= 60 + 1e-6


def test_no_allowed_snack_food_keeps_the_three_meals():
    rules = load_meal_combinations()
    snack_foods = [
        str(food_id) for group in rules["before_training"]["snack_allowed_groups"]
        for food_id in rules["groups"][group]
    ]
    request = _request(setup=_setup(3, "evening", dislikes=snack_foods))
    variant = generate_meals(request)
    assert variant == generate_meals(replace(request, training_snack=None))
    assert variant["status"] == "ready"
    assert len(variant["meals"]) == 3


def test_swaps_in_the_added_snack_follow_the_before_training_rules():
    evening = _setup(3, "evening")
    assert meal_rules.before_training_kind_for(evening, "training_day", "afternoon_snack") == "snack"
    assert meal_rules.before_training_kind_for(evening, "rest_day", "afternoon_snack") is None
    assert meal_rules.before_training_kind_for(evening, "training_day", "lunch") is None


def test_builder_input_is_pinned_for_players_only_and_has_a_switch(meals_api, monkeypatch):  # noqa: F811
    _client, db, _headers, _today = meals_api
    monkeypatch.setattr("database.ledger.nutrition_meals.active_meal_rules", lambda _staples: load_meal_combinations())
    with db.open_ledger(_ledger_id(db)) as ledger:
        targets = json.loads(ledger.get_active_nutrition_plan()["targets_json"])
        ledger.save_meal_setup(_setup(3, "evening"))

        def pinned(**kwargs):
            requests, _swaps = _variant_requests(ledger, targets, {}, low_budget=False, **kwargs)
            return requests["training_day"].training_snack, requests["rest_day"].training_snack

        assert pinned() == (True, None)
        assert pinned(training_snack=False) == (None, None)
        monkeypatch.setenv("TRAINING_SNACK_ENABLED", "0")
        assert pinned() == (None, None)
        monkeypatch.delenv("TRAINING_SNACK_ENABLED")
        monkeypatch.setenv("BEFORE_TRAINING_MEALS_ENABLED", "0")
        assert pinned() == (None, None)
        monkeypatch.delenv("BEFORE_TRAINING_MEALS_ENABLED")
        ledger.save_meal_setup(_setup(4, "evening"))
        assert pinned() == (None, None)


def test_a_plan_pinned_before_this_change_keeps_its_three_meals(meals_api):  # noqa: F811
    _client, db, _headers, _today = meals_api
    with db.open_ledger(_ledger_id(db)) as ledger:
        targets = json.loads(ledger.get_active_nutrition_plan()["targets_json"])
        frozen = generate_variants(ledger, targets, {})["generation_requests"]["training_day"]
    frozen.pop("training_snack")
    assert MealGenerationInput(**frozen).training_snack is None


def _meals_with_snack(db, ledger_id):
    """Add the snack to the pinned meals of both day types, as the builder marks it."""
    with db.open_ledger(ledger_id) as ledger:
        active = ledger.get_active_nutrition_plan()
        payload = json.loads(active["meals_json"])
        for day_type in ("training_day", "rest_day"):
            variant = meals.resolve_variant(ledger, active, payload, day_type)
            lunch = next(meal for meal in variant["meals"] if meal["slot"] == "lunch")
            snack = {**lunch, "slot": "afternoon_snack", "before_training_snack": True}
            slots = [meal for meal in variant["meals"] if meal["slot"] != "dinner"]
            dinner = [meal for meal in variant["meals"] if meal["slot"] == "dinner"]
            payload["variants"][day_type] = {**variant, "meals": [*slots, snack, *dinner]}
        with ledger.ledger_transaction(immediate=True):
            meals._save_player_meals(ledger, active, payload)


def test_logging_the_snack_keeps_its_own_slot_in_the_food_log(meals_api):  # noqa: F811
    client, db, headers, today = meals_api
    _enable(client, headers)
    _meals_with_snack(db, _ledger_id(db))
    state = client.get("/nutrition/meals", headers=headers).json()
    snack = next(meal for meal in state["meals"] if meal["slot"] == "afternoon_snack")
    assert snack["before_training_snack"] is True

    logged = client.post("/nutrition/meals/log", headers=headers, json={
        "slot": "afternoon_snack", "entry_date": str(today), "plan_version_id": state["plan_version_id"]})
    assert logged.status_code in (200, 201), logged.text

    day = client.get("/nutrition/food-log", headers=headers).json()
    assert day["meal_slots"] == list(WITH_SNACK)
    assert {entry["meal_slot"] for entry in day["entries"]} == {"afternoon_snack"}
    assert {entry["logged_time"] for entry in day["entries"]} == {"17:00"}


def test_food_log_slots_stay_as_set_up_without_the_snack():
    assert food_log._day_slots(_setup(3, "evening"), {"meals": [{"slot": "lunch"}]}) == MEAL_LAYOUTS[3]
    assert food_log._day_slots(_setup(3, "evening"), {}) == MEAL_LAYOUTS[3]


def test_meal_setup_says_whether_the_snack_exists(meals_api, monkeypatch):  # noqa: F811
    client, _db, headers, _today = meals_api
    assert client.get("/nutrition/meal-setup", headers=headers).json()["training_snack_available"] is True
    monkeypatch.setenv("TRAINING_SNACK_ENABLED", "0")
    assert client.get("/nutrition/meal-setup", headers=headers).json()["training_snack_available"] is False
