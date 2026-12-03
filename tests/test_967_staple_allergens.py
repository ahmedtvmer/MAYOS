"""Every reviewed Staple has reviewed allergens, so Food restrictions act on them (#967)."""

import csv
from pathlib import Path

import pytest

from core.meal_generator import generate_meals
from core.meal_setup import ALLERGENS, restriction_reasons
from tests.test_966_meals import _curated_staples, _request

DATA = Path(__file__).resolve().parents[1] / "data"
# Foods a Player with the allergy must never get; named here, independent of the allergen file.
MUST_EXCLUDE = {
    "peanuts": {"Peanut butter", "Dry-roasted peanuts, unsalted"},
    "sesame": {"Tahini", "Roasted sesame seeds"},
    "milk": {"Butter", "Ghee", "Feta cheese", "Whole milk", "Low-fat plain yogurt"},
    "wheat_gluten": {"Cooked pasta", "White pita bread", "Cooked bulgur", "Semolina"},
    "eggs": {"Boiled egg", "Scrambled eggs"},
    "fish": {"Canned tuna", "Grilled tilapia"},
    "tree_nuts": {"Raw almonds", "Dry-roasted cashews"},
}


def _allergen_rows():
    with (DATA / "food_allergens.csv").open(encoding="utf-8") as source:
        return {row["id"]: row for row in csv.DictReader(source)}


def _staples_with_allergens():
    rows = _allergen_rows()
    staples = _curated_staples()
    for food in staples:
        row = rows[food["id"]]
        food["allergens"] = [tag for tag in row["allergens"].split(";") if tag]
        food["allergens_reviewed"] = row["reviewed"] == "true"
    return staples


def test_every_reviewed_staple_has_a_reviewed_allergen_row():
    rows = _allergen_rows()
    missing = [food["name"] for food in _curated_staples()
               if food["id"] not in rows or rows[food["id"]]["reviewed"] != "true"]

    assert missing == []
    assert all(set(filter(None, row["allergens"].split(";"))) <= set(ALLERGENS) for row in rows.values())


@pytest.mark.parametrize("allergy", sorted(MUST_EXCLUDE))
def test_an_allergy_removes_its_staples_from_the_swap_list_and_generated_meals(allergy):
    staples = _staples_with_allergens()
    restrictions = {"allergies": [allergy], "dislikes": [], "vegetarian": False}
    blocked = {food["name"] for food in staples if restriction_reasons(food, restrictions)}

    # The Staple Swap list drops every food restriction_reasons names.
    assert MUST_EXCLUDE[allergy] <= blocked
    for count in (3, 5):
        generated = generate_meals(_request(count, True, staples, {"allergies": [allergy]}))
        assert generated["status"] == "ready", (allergy, count, generated)
        served = {food["name"] for meal in generated["meals"] for food in meal["foods"]}
        assert not served & blocked, (allergy, count, served & blocked)
