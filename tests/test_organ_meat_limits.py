"""Organ meats in automatic plans (Thomas, 2026-12-07).

Chicken gizzards join the protein Staples with a cited price. Gizzards and
chicken and beef liver are cheap, so the meal builder and the cheaper plan
keep organ meats to one meal a day, and liver to a menu that repeats on at
most two days a week. A Player's own swap is never undone.
"""

import csv
from pathlib import Path

import pytest

from core.meal_generator import MealGenerationInput, generate_meals
from core.meal_limits import (
    LIVER_IDS,
    ORGAN_MEAT_IDS,
    counted_organ_meat,
    liver_allowed,
)
from service.food_budget import _cheaper_swaps_for_variant

GIZZARD = "2706165"
CHICKEN_LIVER = "2706154"
RESTRICTIONS = {"allergies": [], "dislikes": [], "vegetarian": False}
DATA = Path(__file__).resolve().parent.parent / "data"


def _food(food_id, role, protein=0, carbs=0, fat=0, **curation):
    return {"id": food_id, "name": food_id, "reviewed": True, "vegetarian": False,
            "allergens": [], "allergens_reviewed": True, "staple_roles": [role],
            "portion_label": None, "portion_grams": None,
            "nutrients": {"energy_kcal": 4 * protein + 4 * carbs + 9 * fat,
                          "protein_g": protein, "carbohydrate_g": carbs, "fat_g": fat}, **curation}


def _request(best_protein_id, *, liver_ok=True, swaps=None):
    """The first protein fits every meal best; the second is a much worse fit."""
    return MealGenerationInput(
        targets={"calories": 2610, "protein_g": 150, "carbs_g": 300, "fat_g": 90},
        setup={"meal_count": 3, "training_time": "evening", "restrictions": RESTRICTIONS},
        training_day=False,
        staples=[_food(best_protein_id, "protein", protein=30),
                 _food("fish", "protein", protein=8, fat=30),
                 _food("carb", "carb", carbs=50),
                 _food("Oil", "vegetable_fat", fat=100, portion_label="local portion", portion_grams=1)],
        swaps=swaps or {},
        liver_allowed=liver_ok,
    )


def _protein_ids(generated):
    return [next(food["id"] for food in meal["foods"] if food["role"] == "protein")
            for meal in generated["meals"]]


def test_the_best_protein_fills_several_meals_when_it_is_not_an_organ_meat():
    # The control: without the limit the best fit takes more than one meal.
    generated = generate_meals(_request("lean_protein"))
    assert generated["status"] == "ready"
    assert _protein_ids(generated).count("lean_protein") >= 2


@pytest.mark.parametrize("organ", [GIZZARD, CHICKEN_LIVER])
def test_an_organ_meat_is_in_at_most_one_meal_a_day(organ):
    generated = generate_meals(_request(organ))
    assert generated["status"] == "ready"
    assert _protein_ids(generated).count(organ) == 1


def test_liver_is_left_out_of_a_menu_that_repeats_more_than_twice_a_week():
    generated = generate_meals(_request(CHICKEN_LIVER, liver_ok=False))
    assert generated["status"] == "ready"
    assert CHICKEN_LIVER not in _protein_ids(generated)


def test_gizzards_are_not_limited_by_the_liver_rule():
    generated = generate_meals(_request(GIZZARD, liver_ok=False))
    assert _protein_ids(generated).count(GIZZARD) == 1


def test_a_players_own_organ_meat_swaps_are_kept():
    slots = [meal["slot"] for meal in generate_meals(_request("lean_protein"))["meals"]]
    swaps = {slot: {"protein": GIZZARD} for slot in slots}
    generated = generate_meals(_request(GIZZARD, swaps=swaps))
    assert _protein_ids(generated) == [GIZZARD] * 3


@pytest.mark.parametrize(("days", "allowed"), [(0, False), (1, True), (2, True), (3, False), (7, False)])
def test_liver_days_per_week(days, allowed):
    assert liver_allowed(days) is allowed


def test_both_livers_and_gizzards_are_organ_meats():
    assert LIVER_IDS == {"2706153", "2706154"}
    assert ORGAN_MEAT_IDS == LIVER_IDS | {GIZZARD}
    assert counted_organ_meat([{"id": GIZZARD}]) is True
    assert counted_organ_meat([{"id": GIZZARD, "swapped": True}]) is False


# --- the cheaper plan --------------------------------------------------------


def _priced(food_ids, cheap_ids):
    return {food_id: {"price_egp": 20.0 if food_id in cheap_ids else 400.0, "unit": "kg",
                      "label": "MAYOS list"} for food_id in food_ids}


def _cheaper(organ, liver_ok=True):
    variant = generate_meals(_request("beef"))
    staples = [_food("beef", "protein", protein=30), _food(organ, "protein", protein=30),
               _food("carb", "carb", carbs=50),
               _food("Oil", "vegetable_fat", fat=100, portion_label="local portion", portion_grams=1)]
    prices = _priced(["beef", organ, "carb", "Oil"], cheap_ids={organ})
    swaps = _cheaper_swaps_for_variant(None, None, variant, prices, staples, RESTRICTIONS, liver_ok=liver_ok)
    return [swap["food"]["id"] for swap in swaps if swap["role"] == "protein"]


@pytest.mark.parametrize("organ", [GIZZARD, CHICKEN_LIVER])
def test_the_cheaper_plan_swaps_in_an_organ_meat_for_one_meal_only(organ):
    assert _cheaper(organ) == [organ]


def test_the_cheaper_plan_skips_liver_on_a_menu_that_repeats_too_often():
    assert _cheaper(CHICKEN_LIVER, liver_ok=False) == []


# --- the data ----------------------------------------------------------------


def _row(name, food_id):
    with (DATA / name).open(encoding="utf-8", newline="") as handle:
        return next(row for row in csv.DictReader(handle) if row.get("id", row.get("food_id")) == food_id)


def test_gizzards_are_a_reviewed_protein_staple_with_arabic_names_and_a_cited_price():
    curation = _row("food_curation.csv", GIZZARD)
    assert curation["display_name"] == "Chicken gizzards"
    assert curation["arabic_name"] == "قوانص فراخ"
    assert "قوانص" in curation["aliases_ar"].split("|")
    assert curation["staple_roles"] == "main_protein"
    assert curation["reviewed"] == "true"
    assert _row("food_allergens.csv", GIZZARD)["reviewed"] == "true"
    price = _row("food_prices.csv", GIZZARD)
    buying = _row("food_buying.csv", GIZZARD)
    assert float(price["price_egp"]) == round(65.0 * float(buying["bought_per_plan_gram"]), 2) == 118.18
    assert price["unit"] == "kg"
    assert price["checked_on"] == "2026-12-07"
    assert price["source"].count("https://") >= 2
