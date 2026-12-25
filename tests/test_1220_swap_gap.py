"""Ticket #1220: a swapped meal stays close to the first meal's calories and macros."""

from __future__ import annotations

import itertools
import statistics
import time

import pytest

from agent.food_swap_chat import _format_adjusted_sentence, _format_meal_gap
from core.food_swap import (
    SIDE_AMOUNTS,
    adjusted_foods,
    meal_gap,
    meal_reference_totals,
    prepare_meal_balancer,
    swap_details,
    swap_meal,
)
from core.meal_combinations import (
    food_groups,
    load_meal_combinations,
    meal_matches_combination,
    meal_satisfies_animal_mode,
    never_together,
    own_foods,
)
from core.meal_generator import MealGenerationInput, generate_meals, meal_totals
from core.meal_limits import weekly_allowances
from service import food_budget, food_swaps
from service.food_swaps import SwapTarget
from tests.test_808_routing_swaps import program_store  # noqa: F401 - fixture used by name
from tests.test_1159_swap_rules import CHICKEN, RICE
from tests.test_1198_balanced_swaps import (
    ARUGULA,
    WHITE_BEANS,
    _beans_chicken_store,
    _build_meal,
    _curated_by_id,
    _setup,
    _targets_for_kcal,
)

OIL, PITA, WHITE_RICE, BOILED_POTATO, YOGURT = SIDE_AMOUNTS
FRIED_TILAPIA, CARROTS, SALMON = "2706322", "170393", "2706287"
FREE = {"allergies": [], "dislikes": [], "vegetarian": False, "health_conditions": []}


@pytest.fixture(scope="module")
def foods():
    return _curated_by_id()[1]


def _details(foods, **restrictions):
    return swap_details(foods.values(), {**FREE, **restrictions})


def _sides(meal):
    return [food for food in meal["foods"] if food.get("added")]


def _amounts(meal):
    return [(food["id"], food["role"], food["grams"]) for food in meal["foods"]]


def _lunch(foods, *, oil=5, fat_max=None, rice=300):
    meal = _build_meal(foods, [
        (FRIED_TILAPIA, "protein", 100, False), (RICE, "carb", rice, False),
        (CARROTS, "vegetable_fat", 300, False), (OIL, "", oil, False),
    ])
    return meal if fat_max is None else {**meal, "cooking_fat_max_g": fat_max}


def _beans_lunch(foods):
    """Beans carry most of the carbs, and there is no oil: chicken alone cannot replace them."""
    return _build_meal(foods, [
        (WHITE_BEANS, "protein", 250, False), (RICE, "carb", 300, False), (ARUGULA, "vegetable_fat", 100, False),
    ])


@pytest.mark.parametrize("fat_max", [5.0, 15.0])
def test_oil_may_rise_but_stays_light_right_before_training(foods, fat_max):
    meal = _lunch(foods, fat_max=fat_max)
    lean = {**foods[CHICKEN], "nutrients": {**foods[CHICKEN]["nutrients"], "fat_g": 0.5}}
    fatty = {**meal, "swap_base": {"foods": [], "totals": {**meal["totals"], "fat_g": meal["totals"]["fat_g"] + 25,
                                                           "calories": meal["totals"]["calories"] + 100}}}
    oil = next(f for f in swap_meal(fatty, "protein", lean, food_details=foods)["foods"] if f["id"] == OIL)
    assert oil["grams"] == fat_max


def test_a_meal_saved_without_the_limit_keeps_light_cooking_fat_light(foods):
    for oil, most in ((5, 5), (10, 15)):
        assert prepare_meal_balancer(_lunch(foods, oil=oil), "protein", foods).cooking_fat_max_g == most


def test_one_small_side_brings_the_meal_closer_and_swapping_back_removes_it(foods):
    meal, details = _beans_lunch(foods), _details(foods)
    without = swap_meal(meal, "protein", foods[CHICKEN], food_details=foods)
    swapped = swap_meal(meal, "protein", foods[CHICKEN], food_details=details)

    (side,) = _sides(swapped)
    assert not _sides(without)
    assert side["role"] == "" and side["grams"] in SIDE_AMOUNTS[side["id"]]
    assert abs(swapped["totals"]["calories"] - meal["totals"]["calories"]) < abs(
        without["totals"]["calories"] - meal["totals"]["calories"])
    assert swapped["totals"] == pytest.approx(meal_totals(swapped["foods"]))
    assert {"food_id": side["id"], "grams_before": 0.0, "grams_after": side["grams"]}.items() <= next(
        change for change in adjusted_foods(meal, swapped, "protein") if change["food_id"] == side["id"]).items()

    back = swap_meal(swapped, "protein", foods[WHITE_BEANS], food_details=details)
    assert _amounts(back) == _amounts(meal)
    assert "swap_base" not in back
    assert any(change["grams_after"] == 0 for change in adjusted_foods(swapped, back, "protein"))


def test_many_swaps_never_stack_sides_and_give_the_same_meal_again(foods):
    meal, details = _beans_lunch(foods), _details(foods)
    first = swap_meal(meal, "protein", foods[CHICKEN], food_details=details)
    current = first
    for food_id in ("2705833", FRIED_TILAPIA, "2707154", CHICKEN):
        current = swap_meal(current, "protein", foods[food_id], food_details=details)
        assert len(_sides(current)) <= 1
        assert meal_reference_totals(current) == pytest.approx(meal["totals"])
    assert current["totals"]["calories"] == pytest.approx(first["totals"]["calories"], abs=40)


def test_sides_respect_what_the_player_cannot_or_will_not_eat(foods):
    marked = {food_id for food_id, food in _details(foods, allergies=["milk"], dislikes=[PITA]).items()
              if food.get("swap_side")}
    assert YOGURT not in marked and PITA not in marked
    assert {OIL, WHITE_RICE, BOILED_POTATO} <= marked
    meal = _beans_lunch(foods)
    nothing = _details(foods, dislikes=list(SIDE_AMOUNTS))
    assert not _sides(swap_meal(meal, "protein", foods[CHICKEN], food_details=nothing))


def test_the_off_switch_removes_sides(foods, monkeypatch):
    monkeypatch.setenv("SWAP_SIDE_ENABLED", "0")
    assert not any(food.get("swap_side") for food in _details(foods).values())


def test_the_meal_rules_judge_the_meal_without_its_side(foods):
    rules = load_meal_combinations()
    meal = [{"id": WHITE_BEANS, "role": "protein"}, {"id": RICE, "role": "carb"}]
    yogurt = {"id": YOGURT, "role": "", "added": True}
    assert not meal_satisfies_animal_mode(rules, "lunch", [*meal, yogurt], "animal")
    chicken = [{"id": CHICKEN, "role": "protein"}, {"id": RICE, "role": "carb"}, {"id": CARROTS, "role": "vegetable_fat"}]
    assert meal_matches_combination(rules, "lunch", chicken) == meal_matches_combination(
        rules, "lunch", [*chicken, yogurt])


def test_generated_meals_stay_close_and_sides_belong_in_them(foods):
    rules, details = load_meal_combinations(), _details(foods)
    groups = rules["groups"]
    fish = {fid for name in ("white_fish", "oily_fish_main", "sardines", "canned_tuna", "cooked_tuna") for fid in groups[name]}
    replacements = {
        "protein": [CHICKEN, "2705833", SALMON, "2707154", WHITE_BEANS],
        "carb": ["170111", RICE, PITA],
    }
    gaps = {"with": [], "without": []}
    for kcal, training_day in itertools.product((1800, 2300, 2800), (True, False)):
        variant = generate_meals(MealGenerationInput(
            targets=_targets_for_kcal(kcal), setup=_setup(3), training_day=training_day,
            staples=list(foods.values()), rules=rules, before_training_rules=True, animal_protein_rule=True,
            limits=weekly_allowances(3, "male", ())["training_day" if training_day else "rest_day"],
            meal_amount_limits=True,
        ))
        assert variant["status"] == "ready"
        for meal, (role, ids) in itertools.product(variant["meals"], replacements.items()):
            assert meal["cooking_fat_max_g"] in (5.0, 15.0)
            for food_id in ids:
                if food_id in {food["id"] for food in meal["foods"]}:
                    continue
                swapped = swap_meal(meal, role, foods[food_id], food_details=details)
                plain = swap_meal(meal, role, foods[food_id], food_details=foods)
                for name, result in (("with", swapped), ("without", plain)):
                    gaps[name].append(abs(result["totals"]["calories"] - meal["totals"]["calories"]))
                cooking_fat = sum(f["grams"] for f in swapped["foods"] if f["id"] == OIL)
                assert cooking_fat <= meal["cooking_fat_max_g"]
                for side in _sides(swapped):
                    others = [f["id"] for f in own_foods(swapped["foods"])]
                    assert side["id"] not in others
                    assert not never_together(rules, side["id"], others)
                    assert not food_groups(rules, side["id"]) & frozenset().union(
                        *(food_groups(rules, other) for other in others))
                    assert not (side["id"] == YOGURT and fish & set(others))
                    assert not (meal["slot"] == "breakfast" and side["id"] in (WHITE_RICE, BOILED_POTATO))
    assert statistics.median(gaps["with"]) <= 20
    assert statistics.quantiles(gaps["with"], n=10)[-1] <= 80
    assert statistics.mean(gaps["with"]) < statistics.mean(gaps["without"])


def test_a_gap_is_told_only_when_the_meal_ends_clearly_off():
    first = {"calories": 800, "protein_g": 40, "carbs_g": 100, "fat_g": 20}
    assert meal_gap({**first, "calories": 850, "fat_g": 30}, first) is None
    gap = meal_gap({**first, "calories": 724, "protein_g": 52.8}, first)
    assert gap == {"calories": -76.0, "protein_g": 12.8, "carbs_g": 0.0, "fat_g": 0.0}
    text = _format_meal_gap(gap, "en")
    assert "76 kcal less" in text and "13 g more protein" in text
    assert "76" in _format_meal_gap(gap, "ar")
    assert _format_meal_gap(None, "en") == ""


def test_chat_names_a_side_that_joins_or_leaves():
    side = {"role": "", "food_id": PITA, "name": "White pita bread", "arabic_name": "عيش", "grams_after": 45.0, "grams_before": 0.0}
    assert "is added" in _format_adjusted_sentence([side], "en")
    assert "هنضيف عيش" in _format_adjusted_sentence([side], "ar")
    gone = {**side, "grams_before": 45.0, "grams_after": 0.0}
    assert "no longer added" in _format_adjusted_sentence([gone], "en")


def test_the_cheaper_plan_counts_the_price_of_a_side():
    food = {"id": CHICKEN, "role": "protein", "grams": 100}
    side = {"id": PITA, "role": "", "grams": 100, "added": True}
    price = {"price_egp": 100.0, "unit": "kg", "source": "test"}
    before, after = {"foods": [food]}, {"foods": [food, side]}
    prices = {CHICKEN: price}
    assert food_budget.meal_swap_saving(before, after, "protein", prices) is None
    cost = food_budget.food_cost(100, price, None)
    assert food_budget.meal_swap_saving(before, after, "protein", {**prices, PITA: price}) == pytest.approx(-cost)


def test_suggested_foods_start_with_the_closest(program_store, tmp_path):  # noqa: F811
    store = _beans_chicken_store(program_store, tmp_path)
    plan = store.ledger.get_active_nutrition_plan()
    options = food_swaps.candidates(store, store.ledger, SwapTarget(plan["id"], "training_day", "lunch", "protein"), "")
    told = [option["meal_gap"] is not None for option in options["staples"]]
    assert told == sorted(told)


def test_two_hundred_foods_with_sides_are_quick(foods):
    meal, details = _beans_lunch(foods), _details(foods)
    start = time.perf_counter()
    balancer = prepare_meal_balancer(meal, "protein", details)
    for food in itertools.islice(itertools.cycle([foods[CHICKEN], foods["2705833"], foods["2707154"]]), 200):
        swap_meal(meal, "protein", food, food_details=details, balancer=balancer)
    assert time.perf_counter() - start < 3.0
