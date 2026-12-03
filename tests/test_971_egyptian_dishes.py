"""Egyptian recipe dishes are reviewed, searchable in Arabic and have a household portion (#971)."""

import csv
from pathlib import Path

import pytest

from database.food_library.builder import build_food_library

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


@pytest.fixture(scope="module")
def built():
    rows = build_food_library(
        food_path=FIXTURES / "smoke_food_library.csv", portion_path=FIXTURES / "smoke_food_portions.csv",
        curation_path=ROOT / "data" / "food_curation.csv", recipe_path=ROOT / "data" / "food_recipes.csv",
        allergen_path=ROOT / "data" / "food_allergens.csv",
    )
    return {row["id"]: row for row in rows}


def _recipe_ids():
    with (ROOT / "data" / "food_recipes.csv").open(encoding="utf-8") as source:
        return {f"mayos:{row['id']}" for row in csv.DictReader(source)}


def test_every_dish_is_reviewed_with_arabic_search_words_a_portion_and_allergens(built):
    for dish_id in _recipe_ids():
        dish = built[dish_id]
        assert dish["reviewed"] and dish["arabic_name"] and dish["aliases_ar"], dish_id
        assert dish["portion_label"] and dish["portion_grams"] > 0, dish_id
        assert dish["allergens_reviewed"], dish_id


def test_a_curated_dish_keeps_its_recipe_nutrients(built):
    koshari = built["mayos:koshari"]

    assert koshari["category"] == "MAYOS recipe"
    assert [part["food_id"] for part in koshari["ingredients"]][:2] == ["168877", "172420"]
    # Fixture ingredients are 100 kcal/100 g: 528 g of ingredients cooked down to 1000 g.
    assert koshari["energy_kcal"] == pytest.approx(52.8)
    assert (koshari["portion_label"], koshari["portion_grams"]) == ("plate", 350)


def test_halawa_and_labneh_are_breakfast_fat_staples_with_small_amounts(built):
    halawa, labneh = built["mayos:halawa"], built["mayos:labneh"]

    assert halawa["staple_roles"] == ["breakfast_vegetable_fat", "snack_vegetable_fat"]
    assert (halawa["min_grams"], halawa["max_grams"]) == (20, 60)
    assert labneh["staple_roles"] == ["breakfast_vegetable_fat"]
    assert halawa["allergens"] == ["sesame"] and labneh["allergens"] == ["milk"]


@pytest.mark.parametrize(("query", "dish"), [
    ("كشري", "mayos:koshari"), ("محشي", "mayos:mahshi"), ("حلاوة", "mayos:halawa"),
    ("لبنة", "mayos:labneh"), ("koshary", "mayos:koshari"), ("بشاميل", "mayos:macarona_bechamel"),
])
def test_food_log_search_finds_the_dish_by_its_egyptian_name(fresh_store, query, dish):
    found = [food["id"] for food in fresh_store.search_food_library(query)]

    assert found[:1] == [dish]
