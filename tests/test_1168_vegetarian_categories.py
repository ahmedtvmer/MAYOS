"""Vegetarian category exclusions and saved-request fallback (#1168)."""

from __future__ import annotations

import pytest

from core.meal_generator import MealGenerationInput, generate_meals
from core.meal_setup import restriction_reasons, vegetarian_category


@pytest.mark.parametrize("category", [
    "Beef, excludes ground",
    "Ground beef",
    "Liver and organ meats",
    "Lamb, goat, game",
    "Turkey, duck, other poultry",
    "Burgers",
    "Chicken fillet sandwiches",
    "Deli and cured meat sandwiches",
    "Frankfurter sandwiches",
    "Meat and BBQ sandwiches",
    "Seafood sandwiches",
    "Baby food: meat and dinners",
    "Beef Products",
    "Poultry Products",
    "Lamb, Veal, and Game Products",
    "Finfish and Shellfish Products",
    "Chicken, whole pieces",
    "Fish",
    "Shellfish",
])
def test_non_vegetarian_categories_return_false(category):
    assert vegetarian_category(category) is False


@pytest.mark.parametrize("category", [
    "Cheese",
    "Eggs and omelets",
    "Beans, peas, legumes",
    "Vegetable sandwiches/burgers",
    "Soy and meat-alternative products",
    "Rice",
    "Yogurt, Greek",
    "Milk, whole",
    "Dairy and Egg Products",
    "",
    None,
])
def test_vegetarian_and_missing_categories_return_true(category):
    assert vegetarian_category(category) is True


def test_restriction_reasons_catches_non_vegetarian_category_with_stale_flag():
    food = {
        "id": "flank-steak",
        "name": "Flank steak",
        "category": "Beef, excludes ground",
        "vegetarian": True,
        "allergens": [],
        "allergens_reviewed": True,
    }
    veg_restrictions = {"allergies": [], "dislikes": [], "vegetarian": True}
    non_veg_restrictions = {"allergies": [], "dislikes": [], "vegetarian": False}

    assert "vegetarian" in restriction_reasons(food, veg_restrictions)
    assert "vegetarian" not in restriction_reasons(food, non_veg_restrictions)

    no_category_veg = {"id": "plain-veg", "vegetarian": True, "allergens": [], "allergens_reviewed": True}
    no_category_non_veg = {"id": "plain-meat", "vegetarian": False, "allergens": [], "allergens_reviewed": True}
    assert "vegetarian" not in restriction_reasons(no_category_veg, veg_restrictions)
    assert "vegetarian" in restriction_reasons(no_category_non_veg, veg_restrictions)


def _staple(food_id, role, category, protein=0, carbs=0, fat=0):
    return {
        "id": food_id,
        "name": food_id,
        "category": category,
        "reviewed": True,
        "vegetarian": True,
        "allergens": [],
        "allergens_reviewed": True,
        "staple_roles": [role],
        "portion_label": None,
        "portion_grams": None,
        "nutrients": {
            "energy_kcal": 4 * protein + 4 * carbs + 9 * fat,
            "protein_g": protein,
            "carbohydrate_g": carbs,
            "fat_g": fat,
        },
    }


def _saved_request(vegetarian):
    beef = _staple("flank-steak", "protein", "Beef, excludes ground", protein=28, fat=6)
    veg_protein = _staple("tofu", "protein", "Soy and meat-alternative products", protein=28, fat=6)
    carb = _staple("rice", "carb", "Rice", carbs=50)
    fat = {
        **_staple("olive-oil", "vegetable_fat", "Fats and Oils", fat=100),
        "portion_label": "local portion",
        "portion_grams": 1,
    }
    return MealGenerationInput(
        targets={"calories": 2610, "protein_g": 150, "carbs_g": 300, "fat_g": 90},
        setup={
            "meal_count": 3,
            "training_time": "evening",
            "restrictions": {"allergies": [], "dislikes": [], "vegetarian": vegetarian},
        },
        training_day=False,
        staples=[beef, veg_protein, carb, fat],
    )


def test_generate_meals_filters_stale_beef_staple_for_vegetarian_only():
    veg_request = _saved_request(vegetarian=True)
    generated_veg = generate_meals(veg_request)
    assert generated_veg["status"] == "ready"
    veg_food_ids = {
        food["id"]
        for meal in generated_veg["meals"]
        for food in meal["foods"]
    }
    assert "flank-steak" not in veg_food_ids
    assert "tofu" in veg_food_ids

    non_veg_request = _saved_request(vegetarian=False)
    beef = non_veg_request.staples[0]
    assert "vegetarian" not in restriction_reasons(beef, non_veg_request.setup["restrictions"])
    generated_non_veg = generate_meals(non_veg_request)
    assert generated_non_veg["status"] == "ready"
