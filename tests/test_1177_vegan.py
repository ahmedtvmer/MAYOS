"""Ticket #1177: the Fasting / vegan option."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from core.food_swap import swap_role_fits
from core.meal_combinations import load_meal_combinations
from core.meal_generator import MealGenerationInput, generate_meals, vegan_gap_note
from core.meal_limits import weekly_allowances
from core.meal_setup import restriction_reasons
from database.food_library import builder
from service import food_swaps, meal_rules
from service.food_swaps import SwapCommand, SwapTarget, TodaySwapCommand
from tests.test_808_routing_swaps import program_store  # noqa: F401 - fixture used by name
from tests.test_1159_meal_rules import _load_curated_staples
from tests.test_1159_swap_rules import _seed_combo_store
from tests.test_food_log_api import food_api  # noqa: F401 - fixture used by name
from tests.test_meals_api import meals_api  # noqa: F401 - fixture used by name
from tests.test_nutrition_api import api  # noqa: F401 - fixture used by name

DATA = Path(__file__).resolve().parents[1] / "data"
KOSHARY = "mayos:koshari"
VEGAN = {"allergies": [], "dislikes": [], "vegetarian": True, "vegan": True}
TARGETS = {"calories": 2200, "protein_g": 130, "carbs_g": 290, "fat_g": 61}


def _rows(name):
    with (DATA / name).open(newline="", encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def _vegan_answers():
    """The reviewed answers for foods and recipes, built the way the seed builds them."""
    answers = builder._vegan_reviews(DATA / "food_vegan.csv")
    parts = {}
    for row in _rows("food_recipes.csv"):
        parts.setdefault(f"mayos:{row['id']}", []).append(answers.get(row["ingredient_fdc_id"]))
    return answers | {food_id: builder._recipe_vegan(found) for food_id, found in parts.items()}


@pytest.fixture(scope="module")
def staples():
    answers = _vegan_answers()
    return [{**food, "vegan": answers.get(food["id"])} for food in _load_curated_staples()]


def _day(staples, *, allergies=(), count=3, training=True, time="evening", vegan=True, animal_rule=True):
    restrictions = {**VEGAN, "vegan": vegan, "allergies": list(allergies), "health_conditions": []}
    return generate_meals(MealGenerationInput(
        targets=TARGETS, setup={"meal_count": count, "training_time": time, "restrictions": restrictions},
        training_day=training, staples=staples, rules=load_meal_combinations(),
        limits=weekly_allowances(4, "male", ())["training_day" if training else "rest_day"],
        before_training_rules=True, animal_protein_rule=animal_rule, meal_amount_limits=True, liver_allowed=False,
    ))


# --- the reviewed data -----------------------------------------------------------


def test_every_food_from_an_animal_is_marked_not_vegan(staples):
    groups = load_meal_combinations()["groups"]
    animal = {
        str(food_id) for name in (
            "boiled_eggs", "eggs_cooked", "egg_whites", "milk", "yogurt", "cottage_cheese", "feta",
            "cheddar_mozzarella", "labneh", "ghee", "honey", "chicken", "beef", "liver", "canned_tuna", "white_fish",
        ) for food_id in groups[name]
    }
    answers = _vegan_answers()
    assert {food_id for food_id in animal if answers.get(food_id) is not False} == set()
    dairy_or_eggs = {
        row["id"] for row in _rows("food_allergens.csv")
        if {"milk", "eggs", "fish", "shellfish"} & set(row["allergens"].replace(";", "|").split("|"))
    }
    assert {food_id for food_id in dairy_or_eggs if answers.get(food_id) is True} == set()
    assert not [food["name"] for food in staples if food["vegan"] is True and not food["vegetarian"]]


def test_a_recipe_is_vegan_only_when_every_ingredient_is():
    assert builder._recipe_vegan([True, True]) is True
    assert builder._recipe_vegan([True, None]) is None
    assert builder._recipe_vegan([None, False]) is False
    answers = _vegan_answers()
    assert answers[KOSHARY] is True and answers["mayos:cooked_soya"] is True
    assert answers["mayos:belila_skim_milk"] is False


def test_bad_vegan_rows_stop_the_build(tmp_path):
    path = tmp_path / "vegan.csv"
    for body in ("1,Food,maybe\n", "1,Food,true\n1,Food,false\n"):
        path.write_text("id,name,vegan\n" + body, encoding="utf-8")
        with pytest.raises(ValueError):
            builder._vegan_reviews(path)


def test_unreviewed_food_is_never_offered_to_a_vegan():
    food = {"id": "x", "category": "", "vegetarian": True, "allergens": [], "allergens_reviewed": True}
    assert restriction_reasons({**food, "vegan": True}, VEGAN) == []
    assert restriction_reasons({**food, "vegan": False}, VEGAN) == ["vegan"]
    assert restriction_reasons(food, VEGAN) == ["vegan_unreviewed"]
    vegetarian = {**VEGAN, "vegan": False}
    assert restriction_reasons({**food, "vegan": False}, vegetarian) == []
    assert restriction_reasons({**food, "vegetarian": False}, VEGAN) == ["vegetarian"]


# --- the meals ---------------------------------------------------------------------


@pytest.mark.parametrize("case", [
    {}, {"training": False}, {"count": 2}, {"count": 4, "time": "afternoon"}, {"count": 5},
    {"time": "morning"}, {"allergies": ("wheat_gluten",)}, {"allergies": ("soy",)},
])
def test_vegan_days_hold_only_reviewed_vegan_foods(staples, case):
    by_id = {food["id"]: food for food in staples}
    day = _day(staples, **case)
    assert day["status"] == "ready", day
    for meal in day["meals"]:
        for food in meal["foods"]:
            assert by_id[food["id"]]["vegan"] is True, food["name"]
            assert not set(by_id[food["id"]]["allergens"]) & set(case.get("allergies", ())), food["name"]


@pytest.mark.parametrize("animal_rule", [True, False])
@pytest.mark.parametrize("count,time", [(3, "evening"), (4, "afternoon"), (5, "morning")])
def test_a_vegetarian_keeps_egg_and_dairy_meals(staples, animal_rule, count, time):
    rules = load_meal_combinations()
    plant_foods = {
        str(food_id) for group in ("tofu", "soya", "koshary", "chickpeas") for food_id in rules["groups"][group]
    }
    day = _day(staples, vegan=False, count=count, time=time, animal_rule=animal_rule)
    assert day["status"] == "ready", day
    assert not plant_foods & {str(food["id"]) for meal in day["meals"] for food in meal["foods"]}


def test_a_vegetarian_who_cannot_eat_eggs_or_dairy_gets_the_plant_meals(staples):
    day = _day(staples, vegan=False, allergies=("eggs", "milk"))
    assert day["status"] == "ready", day


def test_koshary_is_a_lunch_and_never_a_breakfast(staples):
    rules = load_meal_combinations()
    assert rules["never_breakfast"] == ["koshary"]
    slots = {slot for combo in rules["combinations"] for slot in combo["slots"]
             if any("koshary" in part["groups"] for part in combo["parts"])}
    assert slots == {"lunch"}
    assert KOSHARY in {food["id"] for food in staples}


# --- swaps -------------------------------------------------------------------------


@pytest.fixture
def swap_store(program_store, tmp_path):  # noqa: F811
    rows = [{
        "id": food["id"], "name": food["name"], "arabic_name": food["arabic_name"],
        "category": food["category"] or "Food", "role": "|".join(food["staple_roles"]),
        "portion_label": food["portion_label"], "portion_grams": food["portion_grams"],
        "allergens": food["allergens"], **food["nutrients"],
    } for food in _load_curated_staples()]
    return _seed_combo_store(program_store, tmp_path, sources=rows)


def test_koshary_cannot_be_swapped_into_breakfast_in_the_app_or_chat(swap_store):
    ledger = swap_store.ledger
    plan = ledger.get_active_nutrition_plan()
    target = SwapTarget(plan["id"], "training_day", "breakfast", "protein")
    found = food_swaps.candidates(swap_store, ledger, target, "koshari")
    assert KOSHARY not in {option["food"]["id"] for option in found["search"] + found["staples"]}
    with pytest.raises(meal_rules.NotForBreakfastError) as refused:
        food_swaps.make_swap(ledger, SwapCommand(target, KOSHARY))
    assert refused.value.message_code == "food_swap.not_for_breakfast.v1"
    preview = food_swaps.preview_chat_swaps(
        ledger, swap_store, [{"slot": "breakfast", "role": "protein", "food_id": KOSHARY}])
    assert preview["state"] == "invalid" and "not for breakfast" in preview["error"] and preview["error_ar"]
    food = {"id": KOSHARY, "staple_roles": ["main_protein"]}
    assert swap_role_fits(food, "protein", "lunch") and swap_role_fits(food, "protein")
    assert not swap_role_fits(food, "protein", "breakfast")


def test_koshary_cannot_be_todays_breakfast_either(swap_store):
    from service import nutrition
    from service.weight_history import player_local_date

    ledger = swap_store.ledger
    today = player_local_date(ledger, str(ledger.ledger_id))

    plan = ledger.get_active_nutrition_plan()
    target = SwapTarget(plan["id"], nutrition.day_type_for_day(ledger, today), "breakfast", "protein")
    with pytest.raises(meal_rules.NotForBreakfastError):
        food_swaps.make_today_swap(ledger, TodaySwapCommand(target, KOSHARY, today), today)


# --- a day short of protein ------------------------------------------------------------


def _meals(**totals):
    targets = {"calories": 2000, "protein_g": 120, "carbs_g": 250, "fat_g": 60}
    return [{"targets": targets, "totals": {**targets, **totals}}]


def test_a_vegan_day_short_of_protein_points_to_a_dietitian():
    note = vegan_gap_note(_meals(protein_g=90))
    assert note["en"] == ("About 30 g protein under. The vegan foods that suit you have less protein. "
                          "Talk to a dietitian if you need to make it up.")
    assert "30" in note["ar"] and "أخصائي تغذية" in note["ar"]
    # Other amounts that are off stay named.
    assert "kcal under" in vegan_gap_note(_meals(protein_g=90, calories=1800))["en"]
    assert vegan_gap_note(_meals()) is None
    assert vegan_gap_note(_meals(calories=1800)) is None
    assert vegan_gap_note(_meals(protein_g=150)) is None


@pytest.mark.parametrize("vegan", [True, False])
def test_the_meals_read_uses_the_vegan_note_only_for_vegans(meals_api, monkeypatch, vegan):  # noqa: F811
    from service import meals

    client, db, headers, _today = meals_api
    with db.catalog_locked() as connection:
        connection.execute("UPDATE foods SET vegan = 1")
        connection.commit()
    _save(client, headers, vegetarian=True, vegan=vegan)
    note = {"en": "vegan note", "ar": "vegan note"}
    monkeypatch.setattr(meals, "vegan_gap_note", lambda _meals: note)
    assert client.post("/nutrition/meals/enable", headers=headers).status_code == 200
    body = client.get("/nutrition/meals", headers=headers).json()
    assert body["status"] == "ready", body
    assert (body["gap_note"] == note) is vegan


# --- saving the choice ---------------------------------------------------------------


def _save(client, headers, **restrictions):
    body = {"meal_count": 3, "training_time": "evening",
            "restrictions": {"allergies": [], "dislikes": [], "vegetarian": False, **restrictions}}
    response = client.put("/nutrition/meal-setup", headers=headers, json=body)
    assert response.status_code == 200, response.text
    return response.json()["restrictions"]


def test_vegan_includes_vegetarian_and_an_older_app_keeps_it(food_api, monkeypatch):  # noqa: F811
    client, _db, headers, _today = food_api
    assert client.get("/nutrition/meal-setup", headers=headers).json()["vegan_available"] is True
    saved = _save(client, headers, vegan=True)
    assert saved["vegan"] is True and saved["vegetarian"] is True
    # An older app sends Vegetarian without knowing about vegan.
    assert _save(client, headers, vegetarian=True)["vegan"] is True

    monkeypatch.setenv("VEGAN_OPTION_ENABLED", "0")
    off = client.get("/nutrition/meal-setup", headers=headers).json()
    assert off["vegan_available"] is False
    assert off["restrictions"]["vegetarian"] is True and "vegan" not in off["restrictions"]
    monkeypatch.delenv("VEGAN_OPTION_ENABLED")

    assert "vegan" not in _save(client, headers, vegetarian=True, vegan=False)
    _save(client, headers, vegan=True)
    assert "vegan" not in _save(client, headers, vegetarian=False)
