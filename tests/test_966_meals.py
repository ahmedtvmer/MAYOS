"""Snack meals, same-part swaps, and peanut butter and butter as staples (#966)."""

import csv
from pathlib import Path

import pytest

from core.food_swap import swap_role_fits
from core.meal_generator import MealGenerationInput, generate_meals, role_matches
from core.meal_portions import limit_category
from core.meal_setup import MEAL_LAYOUTS
from tests.test_food_swaps_api import _add_search_food, _candidates, _swap, _target  # noqa: F401
from tests.test_meals_api import _enable, meals_api  # noqa: F401
from tests.test_nutrition_api import api  # noqa: F401

CURATION = Path(__file__).resolve().parents[1] / "data" / "food_curation.csv"
TARGETS = {"calories": 2600, "protein_g": 150, "carbs_g": 300, "fat_g": 85}
# Plausible per-100 g values by part; the real nutrients live in the USDA file,
# which CI does not have. Roles, names and limits come from the real curation.
NUTRIENTS = {
    "protein": {"energy_kcal": 160, "protein_g": 25, "carbohydrate_g": 2, "fat_g": 6},
    "carb": {"energy_kcal": 150, "protein_g": 4, "carbohydrate_g": 32, "fat_g": 1},
    "vegetable_fat": {"energy_kcal": 600, "protein_g": 10, "carbohydrate_g": 10, "fat_g": 58},
}


def _number(raw):
    return float(raw) if raw else None


def _curated_staples():
    staples = []
    with CURATION.open(encoding="utf-8") as source:
        for row in csv.DictReader(source):
            roles = [role for role in row["staple_roles"].split("|") if role]
            if not roles or row["reviewed"] != "true" or row["hidden"] == "true":
                continue
            family = next(part for part in NUTRIENTS if any(role.endswith(part) for role in roles))
            staples.append({
                "id": row["id"], "name": row["display_name"], "arabic_name": row["arabic_name"],
                "category": "", "staple_roles": roles, "reviewed": True, "hidden": False,
                "vegetarian": True, "allergens": [], "allergens_reviewed": False,
                "portion_label": row["portion_label"] or None, "portion_grams": _number(row["portion_grams"]),
                "min_grams": _number(row["min_grams"]), "max_grams": _number(row["max_grams"]),
                "nutrients": dict(NUTRIENTS[family]),
            })
    return staples


def _request(count, training, staples=None, restrictions=None):
    return MealGenerationInput(
        targets=dict(TARGETS),
        setup={"meal_count": count, "training_time": "evening",
               "restrictions": {"allergies": [], "dislikes": [], "vegetarian": False, **(restrictions or {})}},
        training_day=training, staples=staples if staples is not None else _curated_staples(),
    )


@pytest.mark.parametrize("training", [False, True])
@pytest.mark.parametrize("count", [2, 3, 4, 5])
def test_the_real_staple_list_fills_every_meal_layout(count, training):
    # 4 and 5 meals have snacks; no curated staple fitted a snack's protein before #966.
    generated = generate_meals(_request(count, training))

    assert generated["status"] == "ready", generated
    assert [meal["slot"] for meal in generated["meals"]] == list(MEAL_LAYOUTS[count])


def test_snacks_use_the_snack_lists_and_breakfast_proteins():
    staples = {food["id"]: food for food in _curated_staples()}
    generated = generate_meals(_request(5, False))

    snacks = [meal for meal in generated["meals"] if meal["slot"].endswith("_snack")]
    assert len(snacks) == 2
    for meal in snacks:
        roles = {food["role"]: set(staples[food["id"]]["staple_roles"]) for food in meal["foods"]}
        assert "snack_carb" in roles["carb"]
        assert "snack_vegetable_fat" in roles["vegetable_fat"]
        assert roles["protein"] & {"protein", "breakfast_protein"}


def test_snacks_fall_back_to_the_general_list_when_restrictions_remove_the_snack_list():
    staples = _curated_staples()
    snack_fats = [food["id"] for food in staples if "snack_vegetable_fat" in food["staple_roles"]]
    generated = generate_meals(_request(4, False, staples, {"dislikes": snack_fats}))

    snack = next(meal for meal in generated["meals"] if meal["slot"] == "afternoon_snack")
    fat = next(food for food in snack["foods"] if food["role"] == "vegetable_fat")
    assert fat["id"] not in snack_fats


def test_a_part_emptied_by_restrictions_is_named_with_its_meal():
    staples = _curated_staples()
    proteins = [food["id"] for food in staples
                if role_matches(food, "breakfast", "protein")]
    generated = generate_meals(_request(3, False, staples, {"dislikes": proteins}))

    assert generated["status"] == "unavailable"
    assert (generated["reason"], generated["missing_slot"], generated["missing_role"]) == (
        "staples", "breakfast", "protein")


def test_a_missing_staple_list_is_not_blamed_on_restrictions():
    staples = [food for food in _curated_staples() if not food["staple_roles"][0].endswith("protein")]
    generated = generate_meals(_request(3, False, staples))

    assert generated == {"status": "unavailable", "reason": "staples", "meals": []}


def test_peanut_butter_and_butter_are_reviewed_fat_staples_with_small_amounts():
    staples = {food["name"]: food for food in _curated_staples()}

    for name in ("Peanut butter", "Butter"):
        assert staples[name]["staple_roles"] == ["vegetable_fat"]
    assert limit_category(staples["Peanut butter"]) == "nuts_tahini"
    # Butter and ghee were sized like vegetables (100-300 g) before #966.
    assert limit_category(staples["Butter"]) == "oils"
    assert limit_category(staples["Ghee"]) == "oils"


@pytest.mark.parametrize(("nutrients", "category", "role"), [
    ({"energy_kcal": 165, "protein_g": 31, "carbohydrate_g": 0, "fat_g": 3.6}, "Poultry", "protein"),
    ({"energy_kcal": 157, "protein_g": 5.8, "carbohydrate_g": 30.7, "fat_g": 0.9}, "Pasta", "carb"),
    ({"energy_kcal": 884, "protein_g": 0, "carbohydrate_g": 0, "fat_g": 100}, "Oils", "vegetable_fat"),
    ({"energy_kcal": 15, "protein_g": 0.7, "carbohydrate_g": 3.6, "fat_g": 0.1}, "Vegetables", "vegetable_fat"),
    # Low-energy fruit is a carb, not a vegetable.
    ({"energy_kcal": 52, "protein_g": 0.3, "carbohydrate_g": 13.8, "fat_g": 0.2}, "Fruits", "carb"),
])
def test_a_searched_food_fits_only_the_part_most_of_its_calories_come_from(nutrients, category, role):
    food = {"staple_roles": [], "category": category, "nutrients": nutrients}

    assert [part for part in ("protein", "carb", "vegetable_fat") if swap_role_fits(food, part)] == [role]


def test_staples_fit_their_own_part_in_any_meal_and_incomplete_foods_fit_none():
    assert swap_role_fits({"staple_roles": ["breakfast_protein", "main_protein"]}, "protein")
    assert not swap_role_fits({"staple_roles": ["breakfast_protein"]}, "carb")
    assert swap_role_fits({"staple_roles": ["snack_carb"]}, "carb")
    assert not swap_role_fits({"staple_roles": [], "nutrients": {"energy_kcal": 100}}, "protein")


def test_swap_search_lists_only_foods_for_the_swapped_part_and_refuses_others(meals_api):
    client, db, headers, _today = meals_api
    _add_search_food(db, "Searched pasta")
    with db.catalog_locked() as connection:
        connection.execute(
            "UPDATE foods SET nutrients_json=? WHERE id='searched'",
            ('{"energy_kcal": 157, "protein_g": 5.8, "carbohydrate_g": 30.7, "fat_g": 0.9}',),
        )
        connection.commit()
    plan = _enable(client, headers)

    # The target is the breakfast protein: pasta is a carb.
    assert _candidates(client, headers, plan, "pasta")["search"] == []
    refused = _swap(client, headers, plan, "searched")
    assert refused.status_code == 409
    assert "protein" in refused.json()["detail"]
