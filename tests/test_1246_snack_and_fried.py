"""At least 30 g of carbs before training (#1246); MAYOS never picks fried food (#1247)."""

from __future__ import annotations

import csv
import json
from dataclasses import replace
from pathlib import Path

import pytest

from core.meal_combinations import load_meal_combinations
from core.meal_generator import (
    ADDED_SNACK_MAX_KCAL,
    BEFORE_TRAINING_SNACK_MIN_CARBS_G,
    generate_meals,
)
from core.meal_limits import FRIED_IDS, without_fried
from database.ledger.nutrition_meals import _variant_requests, built_under_older_rules
from service.food_swaps import suggested_staples_for_part
from tests.test_1159_meal_rules import _load_curated_staples
from tests.test_1176_before_training_meals import _setup
from tests.test_1176_training_snack import _request
from tests.test_meals_api import _ledger_id, api, meals_api  # noqa: F401 - fixtures used by name

TANGERINE = "2709175"


def _with_vegan_labels(staples):
    path = Path(__file__).resolve().parents[1] / "data" / "food_vegan.csv"
    with path.open(newline="", encoding="utf-8-sig") as stream:
        vegan = {row["id"]: row["vegan"].strip().lower() == "true" for row in csv.DictReader(stream)}
    return [{**food, "vegan": vegan.get(str(food["id"]), False)} for food in staples]


def _snack(variant):
    return next((meal for meal in variant["meals"] if meal["slot"] == "afternoon_snack"), None)


@pytest.mark.parametrize("meal_count", [3, 4])
@pytest.mark.parametrize(("calories", "protein_g"), [(1500, 110), (2200, 150), (3200, 190)])
def test_the_snack_before_training_has_enough_carbs(calories, protein_g, meal_count):
    variant = generate_meals(_request(calories, protein_g, setup=_setup(meal_count, "evening")))
    assert variant["status"] == "ready"
    snack = _snack(variant)
    assert snack["totals"]["carbs_g"] >= BEFORE_TRAINING_SNACK_MIN_CARBS_G
    if meal_count == 3:
        assert snack["totals"]["calories"] <= ADDED_SNACK_MAX_KCAL + 1e-6


def test_low_budget_does_not_pick_a_cheap_snack_with_few_carbs():
    request = _request()
    prices = {str(food["id"]): 0.1 for food in request.staples}
    prices[TANGERINE] = 0.0001
    variant = generate_meals(replace(request, food_prices=prices))
    assert variant["status"] == "ready"
    assert _snack(variant)["totals"]["carbs_g"] >= BEFORE_TRAINING_SNACK_MIN_CARBS_G


def test_without_a_food_that_reaches_it_the_day_keeps_three_meals():
    rules = load_meal_combinations()
    others = [
        str(food_id) for group in rules["before_training"]["snack_allowed_groups"]
        for food_id in rules["groups"][group] if str(food_id) != TANGERINE
    ]
    request = _request(setup=_setup(3, "evening", dislikes=others))
    variant = generate_meals(request)
    assert variant["status"] == "ready"
    snack = _snack(variant)
    assert snack is None or snack["totals"]["carbs_g"] >= BEFORE_TRAINING_SNACK_MIN_CARBS_G


def test_new_plans_are_built_without_fried_foods(meals_api, monkeypatch):  # noqa: F811
    _client, db, _headers, _today = meals_api
    staples = _load_curated_staples()
    assert FRIED_IDS <= {str(food["id"]) for food in staples}
    monkeypatch.setattr("database.ledger.nutrition_meals.active_meal_rules", lambda _staples: load_meal_combinations())
    monkeypatch.setattr("database.ledger.nutrition_meals.reviewed_staples", lambda _ledger: staples)
    with db.open_ledger(_ledger_id(db)) as ledger:
        targets = json.loads(ledger.get_active_nutrition_plan()["targets_json"])
        requests, _swaps = _variant_requests(ledger, targets, {}, low_budget=False)
    for request in requests.values():
        ids = {str(food["id"]) for food in request.staples}
        assert ids and not ids & FRIED_IDS
        assert len(ids) == len(staples) - len(FRIED_IDS)


def test_a_plan_built_with_fried_foods_gets_the_better_meals_offer(meals_api, monkeypatch):  # noqa: F811
    _client, db, _headers, _today = meals_api
    rules = load_meal_combinations()
    staples = _load_curated_staples()
    monkeypatch.setattr("database.ledger.nutrition_meals.active_meal_rules", lambda _staples: rules)
    pinned = {"rules": rules, "before_training_rules": True, "animal_protein_rule": True,
              "meal_amount_limits": True, "training_snack": True}

    def older(foods):
        with db.open_ledger(_ledger_id(db)) as ledger:
            return built_under_older_rules(
                ledger, {"generation_requests": {"training_day": {**pinned, "staples": foods}}})

    assert older(staples) is True
    assert older(without_fried(staples)) is False


@pytest.mark.parametrize("slot", ["breakfast", "lunch", "dinner"])
def test_fried_foods_are_not_suggested(slot):
    restrictions = {"allergies": [], "dislikes": [], "vegetarian": False, "health_conditions": []}
    ids = {str(food["id"]) for food in suggested_staples_for_part(
        _load_curated_staples(), slot, "protein", "", restrictions)}
    assert ids and not ids & FRIED_IDS


@pytest.mark.parametrize(("vegetarian", "vegan"), [(True, True), (True, False), (False, False)])
def test_days_are_still_built_without_them(vegetarian, vegan):
    setup = _setup(3, "evening", vegetarian=vegetarian)
    if vegan:
        setup["restrictions"]["vegan"] = True
    request = _request(2200, 110, setup=setup)
    variant = generate_meals(replace(request, staples=without_fried(_with_vegan_labels(request.staples))))
    assert variant["status"] == "ready"
    assert variant["gap_note"] is None or vegan
    assert not {str(food["id"]) for meal in variant["meals"] for food in meal["foods"]} & FRIED_IDS
