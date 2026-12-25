"""Ticket #1159 part B: swaps, cheaper plan, saved-swap rebuild, and Baladi cheese (#1162)."""

from __future__ import annotations

import json
from datetime import date

import pytest

from agent.food_swap_chat import _format_offer_text
from core.meal_combinations import load_meal_combinations, meal_matches_combination
from core.meal_generator import MealGenerationInput, generate_meals
from core.meal_limits import (
    MAX_CANNED_TUNA_DAYS_PER_WEEK,
    MAX_OILY_FISH_PORTIONS_FEMALE,
    MAX_OILY_FISH_PORTIONS_MALE,
    MAX_ORGAN_MEAT_DAYS_PER_WEEK,
    MAX_RED_MEAT_GRAMS_PER_WEEK,
    MAX_WHOLE_EGGS_PER_DAY,
    MAX_WHOLE_EGGS_PER_DAY_LOWER,
    OILY_FISH_PORTION_G,
    WHOLE_EGG_GRAMS,
)
from core.meal_portions import limit_category
from database.food_library.builder import NUTRIENTS
from database.food_library.seeding import FoodLibraryPaths, seed_food_library
from database.ledger.nutrition_meals import resolve_variant
from service import food_budget, food_swaps, meal_rules, nutrition
from service.food_swaps import SwapTarget
from tests.test_808_routing_swaps import (  # noqa: F401 - fixtures used by name
    program_store,
)
from tests.test_food_log_api import _csv

TODAY = date.today().isoformat()
PROFILE = {"age": 30, "height_cm": 180.0, "weight_kg": 85.0, "gender": "male", "weekly_frequency": 3}
SETUP = {
    "sex": "male",
    "daily_activity": "mostly_sitting",
    "screening": {"pregnant_or_breastfeeding": False, "medical_condition": False, "eating_disorder": False},
}

# Real FNDDS ids from data/meal_combinations.json
CHICKEN = "2705956"
BEEF = "2705833"
GIZZARDS = "2706165"
LIVER = "2706153"
CANNED_TUNA = "2706311"
OILY_FISH = "2706287"
BOILED_EGGS = "2707154"
EGG_WHITES = "2707170"
FOUL = "173798"
MILK = "2705385"
YOGURT = "170886"
RICE = "169753"
BREAD = "2707730"
OATS = "2346396"
PASTA = "2708357"
BANANA = "173944"
TOMATO = "2709719"
CUCUMBER = "2709784"
TAHINI = "2707587"
NUTS = "2346393"
OLIVE_OIL = "2710186"
CUSTOM_UNGROUPED = "9999991"


def _combo_catalog_sources():
    """Minimal reviewed catalog covering real combinations for breakfast, lunch, dinner."""
    return [
        {
            "id": CHICKEN, "name": "Chicken breast", "arabic_name": "صدور فراخ",
            "role": "main_protein", "protein_g": 31.0, "carbohydrate_g": 0.0, "fat_g": 3.6, "energy_kcal": 165,
        },
        {
            "id": BEEF, "name": "Lean beef", "arabic_name": "لحمة بقري",
            "role": "main_protein", "protein_g": 26.0, "carbohydrate_g": 0.0, "fat_g": 12.0, "energy_kcal": 217,
        },
        {
            "id": GIZZARDS, "name": "Chicken gizzards", "arabic_name": "قوانص فراخ",
            "role": "protein", "protein_g": 30.4, "carbohydrate_g": 0.0, "fat_g": 2.7, "energy_kcal": 154,
        },
        {
            "id": LIVER, "name": "Beef liver", "arabic_name": "كبدة بقري",
            "role": "main_protein", "protein_g": 26.5, "carbohydrate_g": 3.8, "fat_g": 5.3, "energy_kcal": 175,
        },
        {
            "id": CANNED_TUNA, "name": "Canned tuna", "arabic_name": "تونة معلبة",
            "role": "main_protein", "protein_g": 25.5, "carbohydrate_g": 0.0, "fat_g": 0.8, "energy_kcal": 116,
        },
        {
            "id": OILY_FISH, "name": "Salmon", "arabic_name": "سلمون",
            "role": "main_protein", "protein_g": 20.4, "carbohydrate_g": 0.0, "fat_g": 13.4, "energy_kcal": 208,
        },
        {
            "id": BOILED_EGGS, "name": "Boiled eggs", "arabic_name": "بيض مسلوق",
            "role": "breakfast_protein", "protein_g": 12.6, "carbohydrate_g": 1.1, "fat_g": 10.6, "energy_kcal": 155,
            "portion_label": "egg", "portion_grams": 50,
        },
        {
            "id": EGG_WHITES, "name": "Cooked egg whites", "arabic_name": "بياض بيض",
            "role": "breakfast_protein", "protein_g": 10.9, "carbohydrate_g": 0.7, "fat_g": 0.2, "energy_kcal": 52,
        },
        {
            "id": FOUL, "name": "Foul medames", "arabic_name": "فول مدمس",
            "role": "breakfast_protein", "protein_g": 7.6, "carbohydrate_g": 19.7, "fat_g": 0.4, "energy_kcal": 110,
        },
        {
            "id": MILK, "name": "Whole milk", "arabic_name": "لبن",
            "role": "breakfast_protein", "protein_g": 3.2, "carbohydrate_g": 4.8, "fat_g": 3.3, "energy_kcal": 61,
        },
        {
            "id": RICE, "name": "Cooked white rice", "arabic_name": "أرز أبيض",
            "role": "main_carb", "protein_g": 2.7, "carbohydrate_g": 28.2, "fat_g": 0.3, "energy_kcal": 130,
        },
        {
            "id": BREAD, "name": "Baladi bread", "arabic_name": "عيش بلدي",
            "role": "carb", "protein_g": 8.5, "carbohydrate_g": 49.0, "fat_g": 1.8, "energy_kcal": 250,
            "portion_label": "loaf", "portion_grams": 100,
        },
        {
            "id": OATS, "name": "Cooked oats", "arabic_name": "شوفان",
            "role": "breakfast_carb", "protein_g": 2.5, "carbohydrate_g": 12.0, "fat_g": 1.5, "energy_kcal": 71,
        },
        {
            "id": PASTA, "name": "Cooked pasta", "arabic_name": "مكرونة",
            "role": "main_carb", "protein_g": 5.0, "carbohydrate_g": 25.0, "fat_g": 1.1, "energy_kcal": 131,
        },
        {
            "id": BANANA, "name": "Banana", "arabic_name": "موز",
            "role": "snack_carb", "protein_g": 1.1, "carbohydrate_g": 22.8, "fat_g": 0.3, "energy_kcal": 89,
            "portion_label": "medium", "portion_grams": 120,
        },
        {
            "id": TOMATO, "name": "Tomato", "arabic_name": "طماطم",
            "category": "Vegetable",
            "role": "vegetable_fat", "protein_g": 0.9, "carbohydrate_g": 3.9, "fat_g": 0.2, "energy_kcal": 18,
        },
        {
            "id": CUCUMBER, "name": "Cucumber", "arabic_name": "خيار",
            "category": "Vegetable",
            "role": "vegetable_fat", "protein_g": 0.7, "carbohydrate_g": 3.6, "fat_g": 0.1, "energy_kcal": 15,
        },
        {
            "id": TAHINI, "name": "Tahini", "arabic_name": "طحينة",
            "role": "vegetable_fat", "protein_g": 17.0, "carbohydrate_g": 21.0, "fat_g": 53.8, "energy_kcal": 595,
        },
        {
            "id": NUTS, "name": "Almonds", "arabic_name": "لوز",
            "role": "vegetable_fat", "protein_g": 21.2, "carbohydrate_g": 21.6, "fat_g": 49.9, "energy_kcal": 579,
        },
        {
            "id": OLIVE_OIL, "name": "Olive oil", "arabic_name": "زيت زيتون",
            "category": "Fats and Oils",
            "role": "vegetable_fat", "protein_g": 0.0, "carbohydrate_g": 0.0, "fat_g": 100.0, "energy_kcal": 884,
            "portion_label": "tbsp", "portion_grams": 5,
        },
    ]


def _seed_combo_store(
    program_store,
    tmp_path,
    sources=None,
    prices_by_id=None,
    profile=None,
    setup=None,
    weekdays=(1, 3, 5),
):
    store = program_store
    ledger = store.ledger
    rows = sources if sources is not None else _combo_catalog_sources()
    paths = FoodLibraryPaths(*(tmp_path / name for name in (
        "foods.csv", "portions.csv", "curation.csv", "recipes.csv", "allergens.csv",
    )))
    _csv(paths.foods, ["id", "name", "category", "source", *NUTRIENTS], [
        {
            **dict.fromkeys(NUTRIENTS, 0),
            "category": row.get("category", "Food"),
            "source": "SR Legacy",
            **{
                k: v for k, v in row.items()
                if k not in (
                    "role", "arabic_name", "aliases_en", "aliases_ar",
                    "portion_label", "portion_grams", "reviewed", "hidden",
                    "allergens",
                )
            },
        }
        for row in rows
    ])
    _csv(
        paths.curation,
        [
            "id", "display_name", "arabic_name", "aliases_en", "aliases_ar",
            "reviewed", "hidden", "staple_roles", "portion_label", "portion_grams",
        ],
        [
            {
                "id": row["id"],
                "display_name": row["name"],
                "arabic_name": row.get("arabic_name", ""),
                "aliases_en": row.get("aliases_en", ""),
                "aliases_ar": row.get("aliases_ar", ""),
                "reviewed": row.get("reviewed", "true"),
                "hidden": row.get("hidden", "false"),
                "staple_roles": row["role"],
                "portion_label": row.get("portion_label"),
                "portion_grams": row.get("portion_grams"),
            }
            for row in rows
        ],
    )
    _csv(paths.portions, ["food_id", "label", "gram_weight"], [])
    _csv(paths.recipes, ["id", "display_name", "ingredient_fdc_id", "grams"], [])
    _csv(
        paths.allergens,
        ["id", "allergens", "reviewed"],
        [
            {
                "id": row["id"],
                "allergens": (
                    ";".join(row["allergens"])
                    if isinstance(row["allergens"], (list, tuple, set))
                    else str(row["allergens"])
                ),
                "reviewed": "true",
            }
            for row in rows
            if row.get("allergens")
        ],
    )
    with store.catalog_locked() as connection:
        seed_food_library(connection, paths)

    ledger.upsert_player_profile(profile or PROFILE)
    if weekdays is not None:
        ledger.append_training_schedule(
            ledger.ledger_id, list(weekdays), "UTC", "2025-01-01", "2025-01-01T00:00:00+00:00",
        )
    assert nutrition.setup(ledger, setup or SETUP)["state"] == "ready"
    if prices_by_id is not None:
        price_rows = [(fid, price, "kg", TODAY, "test list") for fid, price in prices_by_id.items()]
        with store._catalog_lock:
            store.catalog_conn.execute("DELETE FROM food_prices")
            if price_rows:
                store.catalog_conn.executemany(
                    "INSERT OR REPLACE INTO food_prices (food_id, price_egp, unit, checked_on, source)"
                    " VALUES (?, ?, ?, ?, ?)",
                    price_rows,
                )
            store._commit_catalog()
    return store


def _meal(slot, foods):
    return {
        "slot": slot,
        "foods": [{"id": fid, "role": role, "grams": grams} for fid, role, grams in foods],
    }


def _variant(meals):
    return {"status": "ready", "meals": meals}


def _set_plan_variants(ledger, variants):
    active = ledger.get_active_nutrition_plan()
    payload = json.loads(active["meals_json"])
    payload["variants"] = variants
    with ledger.ledger_transaction(immediate=True):
        from service.meals import _save_player_meals
        _save_player_meals(ledger, active, payload)
    return ledger.get_active_nutrition_plan()


def _make_full_meal(slot, foods, targets=None):
    """Build a meal dict with nutrients_per_100g and totals so swap_meal works."""
    by_id = {row["id"]: row for row in _combo_catalog_sources()}
    meal_foods = []
    for fid, role, grams in foods:
        src = by_id[fid]
        n100 = {
            "energy_kcal": float(src["energy_kcal"]),
            "protein_g": float(src["protein_g"]),
            "carbohydrate_g": float(src.get("carbohydrate_g", 0.0)),
            "fat_g": float(src.get("fat_g", 0.0)),
        }
        meal_foods.append({
            "id": fid,
            "name": src["name"],
            "arabic_name": src["arabic_name"],
            "portion_label": src.get("portion_label"),
            "portion_grams": src.get("portion_grams"),
            "role": role,
            "swapped": False,
            "grams": float(grams),
            "nutrients_per_100g": n100,
        })
    totals = {
        "calories": sum(f["nutrients_per_100g"]["energy_kcal"] * f["grams"] / 100 for f in meal_foods),
        "protein_g": sum(f["nutrients_per_100g"]["protein_g"] * f["grams"] / 100 for f in meal_foods),
        "carbs_g": sum(f["nutrients_per_100g"]["carbohydrate_g"] * f["grams"] / 100 for f in meal_foods),
        "fat_g": sum(f["nutrients_per_100g"]["fat_g"] * f["grams"] / 100 for f in meal_foods),
    }
    return {
        "slot": slot,
        "targets": targets or dict(totals),
        "foods": meal_foods,
        "totals": totals,
        "target_deviation": {"calories": 0.0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0},
    }


def _make_full_variant(meals):
    totals = {
        key: sum(m["totals"][key] for m in meals)
        for key in ("calories", "protein_g", "carbs_g", "fat_g")
    }
    return {"status": "ready", "meals": meals, "totals": totals, "gap_note": None}


# --- 1. suggestion_fits -------------------------------------------------------


def test_suggestion_fits_rice_salad_chicken_and_oats_breakfast():
    rules = load_meal_combinations()

    lunch = _meal("lunch", [(CHICKEN, "protein", 150), (RICE, "carb", 200), (TOMATO, "vegetable_fat", 150)])
    assert meal_rules.suggestion_fits(rules, lunch, "protein", {"id": BEEF}) is True
    assert meal_rules.suggestion_fits(rules, lunch, "protein", {"id": GIZZARDS}) is True
    assert meal_rules.suggestion_fits(rules, lunch, "protein", {"id": BOILED_EGGS}) is False

    oats_breakfast = _meal(
        "breakfast",
        [(MILK, "protein", 250), (OATS, "carb", 100), (NUTS, "vegetable_fat", 20), (BANANA, "", 120)],
    )
    assert meal_rules.suggestion_fits(rules, oats_breakfast, "protein", {"id": GIZZARDS}) is False


def test_suggestion_fits_optional_oil_and_ungrouped_player_food():
    rules = load_meal_combinations()

    lunch_with_oil = _meal(
        "lunch",
        [(CHICKEN, "protein", 150), (RICE, "carb", 200), (TOMATO, "vegetable_fat", 150), (OLIVE_OIL, "", 10)],
    )
    assert meal_rules.suggestion_fits(rules, lunch_with_oil, "protein", {"id": BEEF}) is True
    assert meal_rules.suggestion_fits(rules, lunch_with_oil, "protein", {"id": BOILED_EGGS}) is False

    # Player's own food outside every group is ignored.
    lunch_with_custom = _meal(
        "lunch",
        [(CHICKEN, "protein", 150), (RICE, "carb", 200), (CUSTOM_UNGROUPED, "vegetable_fat", 100)],
    )
    assert meal_rules.suggestion_fits(rules, lunch_with_custom, "protein", {"id": BEEF}) is True
    assert meal_rules.suggestion_fits(rules, lunch_with_custom, "protein", {"id": BOILED_EGGS}) is False


def test_suggestion_fits_old_plan_uses_lighter_check_and_blocks_never_together():
    rules = load_meal_combinations()

    # Pre-part-A meal that matches no combination in lunch: milk + oats + tomato.
    old_lunch = _meal("lunch", [(MILK, "protein", 200), (OATS, "carb", 150), (TOMATO, "vegetable_fat", 100)])
    # Gizzards is in a lunch combo, but ["oats", "gizzards"] is in never_together -> refused.
    assert meal_rules.suggestion_fits(rules, old_lunch, "protein", {"id": GIZZARDS}) is False
    # Lentils ("2707425") is in a lunch combo and has no never_together with oats/tomato -> allowed.
    assert meal_rules.suggestion_fits(rules, old_lunch, "protein", {"id": "2707425"}) is True
    # Boiled eggs is not in any lunch (main) combo -> refused.
    assert meal_rules.suggestion_fits(rules, old_lunch, "protein", {"id": BOILED_EGGS}) is False


# --- 2. limit_excess across 2..6 training days --------------------------------


@pytest.mark.parametrize("training_days", [2, 3, 4, 5, 6])
def test_limit_excess_counts_both_menus_across_2_to_6_training_days(training_days):
    rest_days = 7 - training_days
    weights = {"training_day": training_days, "rest_day": rest_days}

    # Organ meat days/week & meals/day (counts swapped foods too).
    organ_variants = {
        "training_day": _variant([
            {"slot": "lunch", "foods": [{"id": GIZZARDS, "role": "protein", "grams": 150, "swapped": True}]},
            {"slot": "dinner", "foods": [{"id": LIVER, "role": "protein", "grams": 150, "swapped": False}]},
        ]),
        "rest_day": _variant([
            {"slot": "lunch", "foods": [{"id": CHICKEN, "role": "protein", "grams": 150}]},
        ]),
    }
    exc = meal_rules.limit_excess(organ_variants, weights, sex="male", conditions=())
    assert exc["organ_meat_days"] == max(0, training_days - MAX_ORGAN_MEAT_DAYS_PER_WEEK)
    assert exc["organ_meat_meals"] == 1

    # Beef & lamb grams/week (500 g limit).
    beef_variants = {
        "training_day": _variant([_meal("lunch", [(BEEF, "protein", 100)])]),
        "rest_day": _variant([_meal("lunch", [(BEEF, "protein", 50)])]),
    }
    expected_beef = training_days * 100 + rest_days * 50
    exc_beef = meal_rules.limit_excess(beef_variants, weights, sex="male", conditions=())
    assert exc_beef["red_meat"] == pytest.approx(max(0.0, expected_beef - MAX_RED_MEAT_GRAMS_PER_WEEK))

    # Oily fish grams/week: 4x140g men, 2x140g women.
    fish_variants = {
        "training_day": _variant([_meal("lunch", [(OILY_FISH, "protein", 140)])]),
        "rest_day": _variant([_meal("lunch", [(CHICKEN, "protein", 140)])]),
    }
    male_exc = meal_rules.limit_excess(fish_variants, weights, sex="male", conditions=())
    female_exc = meal_rules.limit_excess(fish_variants, weights, sex="female", conditions=())
    assert male_exc["oily_fish"] == pytest.approx(
        max(0.0, training_days * 140 - MAX_OILY_FISH_PORTIONS_MALE * OILY_FISH_PORTION_G)
    )
    assert female_exc["oily_fish"] == pytest.approx(
        max(0.0, training_days * 140 - MAX_OILY_FISH_PORTIONS_FEMALE * OILY_FISH_PORTION_G)
    )

    # Canned tuna days/week (3 days limit).
    tuna_variants = {
        "training_day": _variant([_meal("lunch", [(CANNED_TUNA, "protein", 150)])]),
        "rest_day": _variant([_meal("lunch", [(CHICKEN, "protein", 150)])]),
    }
    exc_tuna = meal_rules.limit_excess(tuna_variants, weights, sex="male", conditions=())
    assert exc_tuna["canned_tuna"] == max(0, training_days - MAX_CANNED_TUNA_DAYS_PER_WEEK)

    # Whole eggs/day: 4 normally, 1 with diabetes or heart_disease.
    egg_variants = {
        "training_day": _variant([_meal("breakfast", [(BOILED_EGGS, "protein", 5 * WHOLE_EGG_GRAMS)])]),
        "rest_day": _variant([_meal("breakfast", [(BOILED_EGGS, "protein", 2 * WHOLE_EGG_GRAMS)])]),
    }
    normal_exc = meal_rules.limit_excess(egg_variants, weights, sex="male", conditions=())
    diabetes_exc = meal_rules.limit_excess(egg_variants, weights, sex="male", conditions=("diabetes",))
    assert normal_exc["whole_eggs"] == pytest.approx(5 - MAX_WHOLE_EGGS_PER_DAY)
    assert diabetes_exc["whole_eggs"] == pytest.approx(
        (5 - MAX_WHOLE_EGGS_PER_DAY_LOWER) + (2 - MAX_WHOLE_EGGS_PER_DAY_LOWER)
    )


def test_preexisting_excess_is_not_refused_unless_increased():
    weights = {"training_day": 5, "rest_day": 2}
    before = {
        "training_day": _variant([_meal("lunch", [(BEEF, "protein", 150)])]),  # 750g/wk (250g over)
        "rest_day": _variant([_meal("lunch", [(CHICKEN, "protein", 150)])]),
    }
    same_excess = {
        "training_day": _variant([_meal("lunch", [(BEEF, "protein", 150)])]),
        "rest_day": _variant([_meal("lunch", [(GIZZARDS, "protein", 150)])]),  # 2 days organ meat -> within limit
    }
    b_exc = meal_rules.limit_excess(before, weights)
    a_exc = meal_rules.limit_excess(same_excess, weights)
    assert meal_rules.excess_increased(b_exc, a_exc) == []


# --- 3. App suggestions (candidates) -----------------------------------------


def test_app_candidates_filter_staples_by_rules_and_warn_on_search(program_store, tmp_path):
    store = _seed_combo_store(program_store, tmp_path, weekdays=(1, 3, 5))  # 3 training, 4 rest
    ledger = store.ledger

    breakfast = _make_full_meal("breakfast", [(MILK, "protein", 250), (OATS, "carb", 100), (NUTS, "vegetable_fat", 20), (BANANA, "", 120)])
    lunch = _make_full_meal("lunch", [(CHICKEN, "protein", 150), (RICE, "carb", 200), (TOMATO, "vegetable_fat", 150)])
    dinner = _make_full_meal("dinner", [(CHICKEN, "protein", 150), (RICE, "carb", 200), (TOMATO, "vegetable_fat", 150)])
    v_train = _make_full_variant([breakfast, lunch, dinner])
    v_rest = _make_full_variant([breakfast, lunch, dinner])
    active = _set_plan_variants(ledger, {"training_day": v_train, "rest_day": v_rest})

    # Permanent swap on lunch protein: both menus change -> 7 days/week.
    # Gizzards (7 days > 2) and Beef (7*150g > 500g) exceed weekly limits -> NOT in staples.
    # Boiled eggs doesn't fit lunch -> NOT in staples.
    target = SwapTarget(active["id"], "training_day", "lunch", "protein")
    res = food_swaps.candidates(store, ledger, target, "beef")
    staple_ids = {opt["food"]["id"] for opt in res["staples"]}
    assert GIZZARDS not in staple_ids
    assert BEEF not in staple_ids
    assert BOILED_EGGS not in staple_ids
    assert all("limit_warning" in opt for opt in res["staples"])
    assert all(opt["limit_warning"] is None for opt in res["staples"])

    # Searched beef is still allowed, with exact red_meat limit_warning.
    beef_opt = next(opt for opt in res["search"] if opt["food"]["id"] == BEEF)
    assert beef_opt["allowed"] is True
    assert beef_opt["limit_warning"] == {
        "group": "red_meat",
        "en": "That makes more than 500 g of beef and lamb a week.",
        "ar": "كده هتعدّي ٥٠٠ جرام لحمة بقري وضاني في الأسبوع.",
    }

    # scope="today": only per-day limits apply, so beef is allowed in staples today!
    today_res = food_swaps.candidates(store, ledger, target, "", scope="today", today=date.today())
    today_staple_ids = {opt["food"]["id"] for opt in today_res["staples"]}
    assert BEEF in today_staple_ids
    assert GIZZARDS in today_staple_ids
    assert BOILED_EGGS not in today_staple_ids


# --- 4. Cheaper plan ---------------------------------------------------------


def test_cheaper_plan_respects_combinations_and_weekly_organ_meat_cap(program_store, tmp_path):
    # 5 training days, 2 rest days: gizzards can only join rest_day (2 days <= 2), NOT training_day (5 days > 2).
    prices = {
        CHICKEN: 220.0,
        BEEF: 400.0,
        GIZZARDS: 60.0,   # super cheap, organ meat
        LIVER: 70.0,      # super cheap, organ meat
        CANNED_TUNA: 300.0,
        OILY_FISH: 450.0,
        BOILED_EGGS: 100.0,
        EGG_WHITES: 120.0,
        FOUL: 80.0,
        MILK: 40.0,
        RICE: 35.0,
        BREAD: 30.0,
        OATS: 80.0,
        PASTA: 40.0,
        BANANA: 30.0,
        TOMATO: 20.0,
        CUCUMBER: 25.0,
        TAHINI: 150.0,
        NUTS: 300.0,
        OLIVE_OIL: 250.0,
    }
    store = _seed_combo_store(program_store, tmp_path, prices_by_id=prices, weekdays=(1, 2, 3, 4, 5))
    ledger = store.ledger
    rules = load_meal_combinations()

    breakfast = _make_full_meal("breakfast", [(MILK, "protein", 250), (OATS, "carb", 100), (NUTS, "vegetable_fat", 20), (BANANA, "", 120)])
    lunch = _make_full_meal("lunch", [(CHICKEN, "protein", 150), (RICE, "carb", 200), (TOMATO, "vegetable_fat", 150)])
    dinner = _make_full_meal("dinner", [(CHICKEN, "protein", 150), (RICE, "carb", 200), (TOMATO, "vegetable_fat", 150)])
    _set_plan_variants(
        ledger,
        {
            "training_day": _make_full_variant([breakfast, lunch, dinner]),
            "rest_day": _make_full_variant([breakfast, lunch, dinner]),
        },
    )

    preview = food_budget.budget_preview(ledger, store)
    assert preview["state"] == "ready"

    active = ledger.get_active_nutrition_plan()
    after_variants = {
        dt: resolve_variant(ledger, active, preview["payload"], dt)
        for dt in ("training_day", "rest_day")
    }
    # Every meal in the cheaper plan still matches an approved combination.
    for variant in after_variants.values():
        for meal in variant["meals"]:
            assert meal_matches_combination(rules, meal["slot"], meal["foods"])

    # Organ meats (gizzards/liver) end up on at most 2 days a week across both menus.
    exc = meal_rules.limit_excess(after_variants, {"training_day": 5, "rest_day": 2})
    assert exc["organ_meat_days"] == 0
    assert exc["organ_meat_meals"] == 0


def test_cheaper_plan_returns_unchanged_when_only_cheaper_foods_break_rules(program_store, tmp_path, monkeypatch):
    # 4 training days, 3 rest days: neither menu fits organ meat (both > 2 days/week).
    # Make chicken expensive and ONLY gizzards/liver/boiled_eggs cheaper; every other
    # rule-following food on the menu is priced so no rule-following swap saves money.
    prices = {
        CHICKEN: 220.0,
        BEEF: 400.0,
        GIZZARDS: 40.0,
        LIVER: 50.0,
        CANNED_TUNA: 350.0,
        OILY_FISH: 450.0,
        BOILED_EGGS: 50.0,
        EGG_WHITES: 50.0,
        FOUL: 50.0,
        MILK: 40.0,
        RICE: 35.0,
        BREAD: 100.0,
        OATS: 30.0,
        PASTA: 100.0,
        BANANA: 30.0,
        TOMATO: 20.0,
        CUCUMBER: 50.0,
        TAHINI: 200.0,
        NUTS: 100.0,
        OLIVE_OIL: 250.0,
    }
    store = _seed_combo_store(program_store, tmp_path, prices_by_id=prices, weekdays=(1, 2, 3, 4))
    ledger = store.ledger

    breakfast = _make_full_meal("breakfast", [(MILK, "protein", 250), (OATS, "carb", 100), (NUTS, "vegetable_fat", 20), (BANANA, "", 120)])
    lunch = _make_full_meal("lunch", [(CHICKEN, "protein", 150), (RICE, "carb", 200), (TOMATO, "vegetable_fat", 150)])
    dinner = _make_full_meal("dinner", [(CHICKEN, "protein", 150), (RICE, "carb", 200), (TOMATO, "vegetable_fat", 150)])
    _set_plan_variants(
        ledger,
        {
            "training_day": _make_full_variant([breakfast, lunch, dinner]),
            "rest_day": _make_full_variant([breakfast, lunch, dinner]),
        },
    )

    # Prove the rules are the reason: with rules off, the exact same store/prices pick gizzards.
    monkeypatch.setenv("MEAL_COMBINATIONS_ENABLED", "0")
    off_preview = food_budget.budget_preview(ledger, store)
    assert off_preview["state"] == "ready"
    assert any(s["food_id"] == GIZZARDS for s in off_preview["swaps"])

    # With rules on, no rule-following swap is cheaper -> unchanged.
    monkeypatch.setenv("MEAL_COMBINATIONS_ENABLED", "1")
    preview = food_budget.budget_preview(ledger, store)
    assert preview["state"] == "unchanged"


# --- 5. Chat: named food warnings & rule-following alternatives ---------------


def test_chat_named_food_over_limit_allowed_with_warning_once_and_alternatives_follow_rules(program_store, tmp_path):
    prices = {
        CHICKEN: 220.0,
        BEEF: 350.0,
        GIZZARDS: 60.0,
        LIVER: 70.0,
        CANNED_TUNA: 180.0,
        OILY_FISH: 400.0,
        BOILED_EGGS: 90.0,
        EGG_WHITES: 110.0,
        FOUL: 80.0,
        MILK: 40.0,
        RICE: 35.0,
        BREAD: 30.0,
        OATS: 80.0,
        PASTA: 40.0,
        BANANA: 30.0,
        TOMATO: 20.0,
        CUCUMBER: 25.0,
        TAHINI: 150.0,
        NUTS: 300.0,
        OLIVE_OIL: 250.0,
    }
    store = _seed_combo_store(program_store, tmp_path, prices_by_id=prices, weekdays=(1, 2, 3, 4))  # 4 train, 3 rest
    ledger = store.ledger

    lunch = _make_full_meal("lunch", [(CHICKEN, "protein", 150), (RICE, "carb", 200), (TOMATO, "vegetable_fat", 150)])
    _set_plan_variants(
        ledger,
        {
            "training_day": _make_full_variant([lunch]),
            "rest_day": _make_full_variant([lunch]),
        },
    )

    # 1. Named food over red_meat limit (beef on 7 days) is allowed with red_meat warning once.
    beef_preview = food_swaps.preview_chat_swaps(
        ledger, store, [{"slot": "lunch", "role": "protein", "food_id": BEEF}],
    )
    assert beef_preview["state"] == "ready"
    assert [w["group"] for w in beef_preview["limit_warnings"]] == ["red_meat"]
    en_offer = _format_offer_text(beef_preview, "en")
    ar_offer = _format_offer_text(beef_preview, "ar")
    assert en_offer.count("That makes more than 500 g of beef and lamb a week.") == 1
    assert en_offer.index("That makes more than 500 g") < en_offer.index("Reply yes")
    assert ar_offer.count("كده هتعدّي ٥٠٠ جرام لحمة بقري وضاني في الأسبوع.") == 1

    # 2. Named organ meat (gizzards on 7 days) shows organ meat warning ONCE (not duplicated).
    gizz_preview = food_swaps.preview_chat_swaps(
        ledger, store, [{"slot": "lunch", "role": "protein", "food_id": GIZZARDS}],
    )
    assert gizz_preview["state"] == "ready"
    assert gizz_preview["organ_meat_over_days"] is True
    assert any(w["group"] == "organ_meat" for w in gizz_preview["limit_warnings"])
    gizz_en = _format_offer_text(gizz_preview, "en")
    assert gizz_en.count("Heads up: this puts organ meat on") == 1

    # 3. Chat alternatives (cheapest_allowed_for_part & budget_relax_options) follow the rules.
    pf = food_swaps.plan_foods(ledger)
    alts = food_swaps.cheapest_allowed_for_part(
        ledger, store, lunch, "protein", CHICKEN, pf["restrictions"], limit=10, variants=pf["variants"],
    )
    alt_ids = {a["id"] for a in alts}
    assert GIZZARDS not in alt_ids
    assert LIVER not in alt_ids
    assert BEEF not in alt_ids
    assert BOILED_EGGS not in alt_ids

    relax = food_swaps.budget_relax_options(ledger, store, limit=3)
    for opt in relax.get("options", []):
        assert opt["target_id"] not in {GIZZARDS, LIVER, BEEF, BOILED_EGGS}


# --- 6. Setting off reproduces pre-#1159 behaviour ----------------------------


def test_setting_off_keeps_old_suggestions_and_cheaper_plan(program_store, tmp_path, monkeypatch):
    monkeypatch.setenv("MEAL_COMBINATIONS_ENABLED", "0")
    prices = {
        CHICKEN: 220.0,
        BEEF: 100.0,
        GIZZARDS: 50.0,
        LIVER: 50.0,
        RICE: 35.0,
        TOMATO: 20.0,
        MILK: 40.0,
        OATS: 30.0,
        NUTS: 100.0,
        BANANA: 30.0,
    }
    store = _seed_combo_store(program_store, tmp_path, prices_by_id=prices, weekdays=(1, 2, 3, 4))
    ledger = store.ledger

    breakfast = _make_full_meal("breakfast", [(MILK, "protein", 250), (OATS, "carb", 100), (NUTS, "vegetable_fat", 20), (BANANA, "", 120)])
    lunch = _make_full_meal("lunch", [(CHICKEN, "protein", 150), (RICE, "carb", 200), (TOMATO, "vegetable_fat", 150)])
    dinner = _make_full_meal("dinner", [(CHICKEN, "protein", 150), (RICE, "carb", 200), (TOMATO, "vegetable_fat", 150)])
    active = _set_plan_variants(
        ledger,
        {
            "training_day": _make_full_variant([breakfast, lunch, dinner]),
            "rest_day": _make_full_variant([breakfast, lunch, dinner]),
        },
    )

    # With setting off, rules_for returns None.
    assert meal_rules.rules_for(ledger) is None

    # App candidates do NOT filter out beef or gizzards on weekly limits.
    target = SwapTarget(active["id"], "training_day", "lunch", "protein")
    res = food_swaps.candidates(store, ledger, target, "beef")
    staple_ids = {opt["food"]["id"] for opt in res["staples"]}
    assert BEEF in staple_ids
    assert GIZZARDS in staple_ids
    assert all(opt["limit_warning"] is None for opt in res["search"])

    # Cheaper plan picks gizzards (cheapest) under the old per-day-only organ meat rule.
    preview = food_budget.budget_preview(ledger, store)
    assert preview["state"] == "ready"
    assert any(s["food_id"] == GIZZARDS for s in preview["swaps"])


# --- 7. Rebuilding a plan with a saved swap -----------------------------------


def test_rebuilding_plan_with_saved_tuna_swap_at_dinner_uses_tuna_combination():
    rules = load_meal_combinations()
    staples = [
        {
            "id": row["id"],
            "name": row["name"],
            "arabic_name": row["arabic_name"],
            "category": row.get("category", ""),
            "staple_roles": [row["role"]],
            "reviewed": True,
            "hidden": False,
            "vegetarian": row["id"] not in {CHICKEN, BEEF, GIZZARDS, LIVER, CANNED_TUNA, OILY_FISH},
            "allergens": [],
            "allergens_reviewed": True,
            "portion_label": row.get("portion_label"),
            "portion_grams": row.get("portion_grams"),
            "min_grams": None,
            "max_grams": None,
            "nutrients": {
                "energy_kcal": row["energy_kcal"],
                "protein_g": row["protein_g"],
                "carbohydrate_g": row.get("carbohydrate_g", 0.0),
                "fat_g": row.get("fat_g", 0.0),
            },
        }
        for row in _combo_catalog_sources()
    ]
    request = MealGenerationInput(
        targets={"calories": 2100, "protein_g": 140, "carbs_g": 230, "fat_g": 65},
        setup={
            "meal_count": 3,
            "training_time": "evening",
            "restrictions": {"allergies": [], "dislikes": [], "vegetarian": False},
        },
        training_day=False,
        staples=staples,
        swaps={"dinner": {"protein": CANNED_TUNA}},
        rules=rules,
    )
    generated = generate_meals(request)
    assert generated["status"] == "ready"
    dinner = next(m for m in generated["meals"] if m["slot"] == "dinner")
    dinner_ids = {str(f["id"]) for f in dinner["foods"]}
    assert CANNED_TUNA in dinner_ids
    # Must match a tuna combination (e.g. bread/pasta + veg), NOT foul's bread + tahini.
    assert TAHINI not in dinner_ids
    assert meal_matches_combination(rules, "dinner", dinner["foods"])


# --- 8. Baladi cheese (#1162) -------------------------------------------------


def test_baladi_cheese_is_not_bread_while_baladi_bread_and_cheese_bread_stay_bread():
    assert limit_category({"name": "Baladi cheese", "role": "protein"}) != "bread"
    assert limit_category({"name": "Baladi cheese", "role": "protein"}) == "meat"
    assert limit_category({"name": "Baladi bread", "role": "carb"}) == "bread"
    assert limit_category({"name": "Cheese bread", "role": "carb"}) == "bread"
