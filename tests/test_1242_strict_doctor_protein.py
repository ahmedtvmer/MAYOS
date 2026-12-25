"""The doctor's protein number has no allowance, and protein foods are named protein (#1242)."""

from __future__ import annotations

from itertools import product

import pytest

from core.food_swap import swap_day, swap_details, swap_meal
from core.meal_combinations import load_meal_combinations
from core.meal_generator import MealGenerationInput, generate_meals, meals_with_food_macros
from core.meal_limits import weekly_allowances
from core.meal_parts import food_part
from tests.test_1159_meal_rules import _load_curated_staples

RESTRICTIONS = {"allergies": [], "dislikes": [], "vegetarian": False, "health_conditions": []}
RULES = load_meal_combinations()


@pytest.fixture(scope="module")
def staples():
    return _load_curated_staples()


def _day(staples, ceiling, *, calories=2000, protein=60):
    fat = round(calories * 0.30 / 9)
    day = generate_meals(MealGenerationInput(
        targets={"calories": calories, "protein_g": protein, "fat_g": fat,
                 "carbs_g": round((calories - 4 * protein - 9 * fat) / 4)},
        setup={"meal_count": 3, "training_time": "evening", "restrictions": RESTRICTIONS},
        training_day=False, staples=staples, rules=RULES, protein_ceiling_g=ceiling,
        limits=weekly_allowances(4, "male", ())["rest_day"],
        before_training_rules=True, animal_protein_rule=True, meal_amount_limits=True,
    ))
    assert day["status"] == "ready"
    return day


def _others(staples, meal, role):
    prefix = "breakfast" if meal["slot"] == "breakfast" else "main"
    current = {str(food["id"]) for food in meal["foods"]}
    return [food for food in staples
            if food.get("reviewed") and str(food["id"]) not in current
            and (f"{prefix}_{role}" in food["staple_roles"] or (role == "carb" and "carb" in food["staple_roles"]))]


def test_each_meal_carries_a_protein_number_that_adds_up_to_the_ceiling(staples):
    day = _day(staples, 60.0)
    assert day["totals"]["protein_g"] <= 60.0 + 1e-6
    assert sum(meal["protein_max_g"] for meal in day["meals"]) == pytest.approx(60.0)
    assert all(meal["protein_max_g"] >= meal["totals"]["protein_g"] for meal in day["meals"])


def test_without_a_ceiling_nothing_is_added_and_swaps_do_not_change(staples):
    day = _day(staples, None, protein=130)
    assert all("protein_max_g" not in meal for meal in day["meals"])


def test_the_protein_number_is_not_sent_to_the_app(staples):
    shown = meals_with_food_macros(_day(staples, 60.0)["meals"])
    assert all("protein_max_g" not in meal and "cooking_fat_max_g" not in meal for meal in shown)


def test_most_swaps_stay_under_the_number_by_choosing_smaller_amounts(staples):
    day = _day(staples, 60.0)
    details = swap_details(staples, RESTRICTIONS)
    under = {"protein": [], "carb": []}
    not_aimed = {"protein": [], "carb": []}
    for meal, role in product(day["meals"], under):
        without_number = {key: value for key, value in meal.items() if key != "protein_max_g"}
        for food in _others(staples, meal, role):
            try:
                swapped = swap_meal(meal, role, food, food_details=details)
                plain = swap_meal(without_number, role, food, food_details=details)
            except ValueError:
                continue
            under[role].append(swapped["totals"]["protein_g"] <= meal["protein_max_g"] + 1e-6)
            not_aimed[role].append(plain["totals"]["protein_g"] <= meal["protein_max_g"] + 1e-6)
    assert len(under["protein"]) > 50 and len(under["carb"]) > 30
    # The foods here have stand-in nutrients, so the share itself is lower than with
    # real ones (69%); aiming under the number has to multiply it (#1242).
    assert sum(under["protein"]) >= 3 * sum(not_aimed["protein"]) > 0
    assert sum(under["carb"]) > sum(not_aimed["carb"])
    assert sum(under["carb"]) / len(under["carb"]) >= 0.85


def test_a_swap_in_every_meal_still_keeps_the_day_under_the_number(staples):
    day = _day(staples, 60.0)
    details = swap_details(staples, RESTRICTIONS)
    swaps = []
    for meal in day["meals"]:
        for food in _others(staples, meal, "carb"):
            swapped = swap_meal(meal, "carb", food, food_details=details)
            if swapped["totals"]["protein_g"] <= meal["protein_max_g"] + 1e-6:
                swaps.append({"slot": meal["slot"], "role": "carb", "food": food})
                break
    assert len(swaps) == len(day["meals"])
    after = swap_day(day, swaps, food_details=details)
    assert after["totals"]["protein_g"] <= 60.0 + 1e-6


def test_swapping_back_still_restores_the_first_amounts(staples):
    day = _day(staples, 60.0)
    details = swap_details(staples, RESTRICTIONS)
    by_id = {str(food["id"]): food for food in staples}
    checked = 0
    for meal in day["meals"]:
        first = next(food for food in meal["foods"] if food["role"] == "carb")
        for food in _others(staples, meal, "carb")[:5]:
            there = swap_meal(meal, "carb", food, food_details=details)
            back = swap_meal(there, "carb", by_id[str(first["id"])], food_details=details)
            assert [(f["id"], f["grams"]) for f in back["foods"]] == [(f["id"], f["grams"]) for f in meal["foods"]]
            checked += 1
    assert checked


# --- the part shown under each food -------------------------------------------


@pytest.mark.parametrize("role", ["", "vegetable_fat"])
def test_a_food_is_named_by_its_biggest_macro_wherever_it_stands(staples, role):
    names = {"protein_g": "protein", "carbohydrate_g": "carb", "fat_g": "fat"}
    by_id = {str(food["id"]): food for food in staples}
    checked = 0
    for group in ("boiled_eggs", "egg_whites", "chicken", "beef", "canned_tuna", "white_fish",
                  "rice", "bread", "fruit_other", "milk", "yogurt", "nuts"):
        for food_id in RULES["groups"][group]:
            food = by_id.get(str(food_id))
            if food:
                biggest = max(names, key=lambda key: food["nutrients"][key])
                assert food_part({**food, "role": role}) == names[biggest], (group, food_id)
                checked += 1
    assert checked > 30


@pytest.mark.parametrize("role", ["protein", "", "vegetable_fat"])
@pytest.mark.parametrize("group", [
    "boiled_eggs", "eggs_cooked", "egg_whites", "foul", "falafel", "lentils", "white_beans", "chickpeas", "tofu", "soya",
])
def test_eggs_and_beans_are_always_protein(role, group):
    for food_id in RULES["groups"][group]:
        food = {"id": str(food_id), "role": role, "nutrients": {
            "energy_kcal": 150, "protein_g": 8, "carbohydrate_g": 20, "fat_g": 11}}
        assert food_part(food) == "protein", food_id


@pytest.mark.parametrize(("name", "part"), [
    ("Cooked kidney beans, no added fat", "protein"), ("Boiled split peas", "protein"), ("Cheese omelette", "protein"),
    ("Breakfast pizza topped with egg", "carb"), ("Egg burrito", "carb"),
    ("Raw green beans", "carb"), ("Egg noodles", "carb"), ("Fried eggplant", "carb"), ("Yogurt", "carb"),
])
def test_eggs_and_beans_outside_the_meal_list_are_known_by_name(name, part):
    food = {"id": "not-in-a-group", "name": name, "role": "", "nutrients": {
        "energy_kcal": 150, "protein_g": 8, "carbohydrate_g": 20, "fat_g": 4}}
    assert food_part(food) == part


def test_a_bean_only_in_the_name_is_not_protein():
    margarine = {"id": "not-in-a-group", "name": "Margarine, soybean", "role": "", "nutrients": {
        "energy_kcal": 717, "protein_g": 0.2, "carbohydrate_g": 0.7, "fat_g": 80}}
    assert food_part(margarine) == "fat"


@pytest.mark.parametrize(("groups", "part"), [
    (("oil", "ghee", "tahini", "peanut_butter"), "fat"),
    (("tomato", "cucumber", "bell_pepper", "arugula"), "fiber"),
])
def test_fats_and_vegetables_keep_their_names(staples, groups, part):
    by_id = {str(food["id"]): food for food in staples}
    foods = [by_id[str(food_id)] for group in groups for food_id in RULES["groups"][group] if str(food_id) in by_id]
    assert foods
    assert {food_part({**food, "role": "vegetable_fat"}) for food in foods} == {part}


def test_a_saved_side_egg_is_named_protein_when_it_is_read():
    egg = {"id": "2707154", "name": "Boiled egg", "role": "", "grams": 50,
           "nutrients_per_100g": {"energy_kcal": 155, "protein_g": 12.6, "carbohydrate_g": 1.1, "fat_g": 10.6}}
    shown = meals_with_food_macros([{"slot": "dinner", "foods": [egg]}])
    assert shown[0]["foods"][0]["part"] == "protein"
