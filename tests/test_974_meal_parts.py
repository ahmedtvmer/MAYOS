"""Each meal food names its part for beginners and for the model (#974)."""

import pytest

from core.meal_generator import meals_with_food_macros
from core.meal_parts import food_part
from service.nutrition_assistant_meals import meal_context


def _food(role, kcal, protein, carbs, fat, name="Food"):
    return {"id": name, "name": name, "role": role, "grams": 100,
            "nutrients_per_100g": {"energy_kcal": kcal, "protein_g": protein,
                                   "carbohydrate_g": carbs, "fat_g": fat}}


@pytest.mark.parametrize(("food", "part"), [
    (_food("protein", 160, 25, 2, 6), "protein"),
    (_food("carb", 130, 3, 28, 0.3), "carb"),
    # The generator's vegetable-or-fat role splits into fat and fiber.
    (_food("vegetable_fat", 595, 17, 21, 54), "fat"),        # tahini
    (_food("vegetable_fat", 490, 10, 60, 25), "fat"),        # halawa: fat 46% of energy
    (_food("vegetable_fat", 15, 0.7, 3.6, 0.1), "fiber"),    # cucumber
    (_food("vegetable_fat", 81, 5, 14, 0.4), "fiber"),       # green peas: dense but not fat-led
    (_food("vegetable_fat", 884, 0, 0, 100), "fat"),         # oil
    # Coach-written foods have no role: the largest calorie share decides.
    (_food("", 165, 31, 0, 3.6), "protein"),
    (_food("", 157, 5.8, 30.7, 0.9), "carb"),
    (_food("", 884, 0, 0, 100), "fat"),
    (_food("", 25, 1, 5, 0.2), "fiber"),
    ({"name": "Unknown", "role": "", "nutrients_per_100g": {}}, None),
])
def test_food_part(food, part):
    assert food_part(food) == part


def test_meal_output_and_the_model_context_carry_the_same_part():
    meals = meals_with_food_macros([{"slot": "lunch", "foods": [
        _food("protein", 128, 26, 0, 2.7, "Grilled tilapia"),
        _food("carb", 130, 2.7, 28, 0.3, "White rice"),
        _food("vegetable_fat", 595, 17, 21, 54, "Tahini"),
        _food("vegetable_fat", 15, 0.7, 3.6, 0.1, "Cucumber"),
    ]}])

    assert [food["part"] for food in meals[0]["foods"]] == ["protein", "carb", "fat", "fiber"]
    context = meal_context({"target_day_type": "training_day", "meals": meals})
    assert [(food["name"], food["part"]) for food in context["meals"][0]["foods"]] == [
        ("Grilled tilapia", "protein"), ("White rice", "carb"), ("Tahini", "fat"), ("Cucumber", "fiber")]
