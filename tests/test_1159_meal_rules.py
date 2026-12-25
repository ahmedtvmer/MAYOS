"""Approved meal combinations, weekly limits, and protein ceiling (#1159)."""

from __future__ import annotations

import copy
import csv
from datetime import date
from pathlib import Path

import numpy as np
import pytest

from core.food_swap import replacement_portion, swap_meal, swap_role_fits
from core.meal_combinations import (
    load_meal_combinations,
    slot_allowed_for_combination,
    validate_meal_combinations,
)
from core.meal_generator import (
    BANANA_IDS,
    MAX_BANANA_GRAMS_PER_MEAL,
    MealGenerationInput,
    generate_meals,
    meals_with_food_macros,
    slot_targets,
)
from core.meal_limits import (
    MAX_CANNED_TUNA_DAYS_PER_WEEK,
    MAX_OILY_FISH_PORTIONS_FEMALE,
    MAX_OILY_FISH_PORTIONS_MALE,
    MAX_ORGAN_MEAT_DAYS_PER_WEEK,
    MAX_RED_MEAT_GRAMS_PER_WEEK,
    MAX_WHOLE_EGGS_PER_DAY,
    MAX_WHOLE_EGGS_PER_DAY_LOWER,
    OILY_FISH_PORTION_G,
    weekly_allowances,
)
from core.meal_search import PortionFood, _nearby_amounts, fit_error
from database.ledger.nutrition_meals import (
    MEAL_GENERATION_CACHE_VERSION,
    _variant_requests,
    meal_combinations_enabled,
)
from service import food_budget, food_swaps, meals as meals_service
from service.nutrition_assistant_meals import meal_context

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
CURATION_PATH = DATA_DIR / "food_curation.csv"
ALLERGENS_PATH = DATA_DIR / "food_allergens.csv"

EXPECTED_COMBINATION_IDS = {
    "1_foul_bread_tahini",
    "2_foul_bread_oil",
    "3_eggs_bread_veg",
    "4_cottage_feta_bread_veg",
    "5_cheddar_mozzarella_bread_veg",
    "6_eggs_bread_labneh",
    "7_falafel_bread_salad_tahini",
    "8_oats_milk_banana_nuts",
    "9_oats_yogurt_fruit_nuts",
    "10_cottage_feta_bread_halawa",
    "11_chicken_rice_veg",
    "12_chicken_rice_bread_molokhia",
    "13_chicken_potato_veg",
    "14_chicken_pasta_veg",
    "15_chicken_bulgur_couscous_veg",
    "16_beef_rice_veg",
    "17_minced_beef_pasta_veg",
    "18_beef_potato_veg",
    "19_fish_rice_salad",
    "20_fish_bread_salad_tahini",
    "21_tuna_carb_veg",
    "22_sardines_bread_veg",
    "23_shellfish_rice_salad",
    "24_liver_carb_veg",
    "25_gizzards_carb_salad",
    "26_lentils_carb_salad",
    "27_white_beans_rice_salad",
    "28_poultry_other_rice_veg",
    # 29 = dinner allows breakfast 1..7 (checked via slots on 1..7)
    "30_yogurt_fruit_nuts_honey",
    "31_milk_dates",
    "32_milk_banana_peanut_butter",
    "33_boiled_eggs_fruit",
    "34_cottage_cheese_fruit",
    "35_fruit_nuts",
    "36_eggs_potato_salad",
    "37_cottage_cheese_potato_salad",
    "38_fruit_before_training",
    "39_foul_eggs_bread_tahini",
    "40_foul_eggs_bread_oil",
    "41_falafel_eggs_bread_salad_tahini",
    "42_cottage_feta_eggs_bread_veg",
    "43_cottage_feta_bread_veg_dinner",
    "44_cheddar_mozzarella_eggs_bread_veg",
    "45_cheddar_mozzarella_bread_veg_dinner",
    "46_cottage_feta_eggs_bread_halawa",
    "47_oats_milk_banana_nuts_eggs",
    "48_oats_yogurt_fruit_nuts_eggs",
    "49_beef_white_beans_rice_salad",
    "50_chicken_white_beans_rice_salad",
    "51_chicken_lentils_carb_salad",
    "52_lentils_carb_salad_eggs",
    "53_lentils_carb_salad_yogurt",
    "54_white_beans_rice_salad_eggs",
    # 55..62 are the Fasting / vegan meals (#1177).
    "55_tofu_bread_veg",
    "56_chickpeas_bread_tahini",
    "57_soya_carb_veg",
    "58_tofu_carb_veg",
    "59_chickpeas_carb_salad",
    "60_koshary_salad",
    "61_chickpeas_vegetables",
    "62_foul_tofu_potato_veg",
}

FORBIDDEN_LEFT_OUT_IDS = {
    "789951",   # All-purpose wheat flour
    "169715",   # Semolina
    "2003589",  # Fine semolina
    "174928",   # Plain dry breadcrumbs
    "169697",   # Whole-grain yellow cornmeal
    "2709769",  # Raw green beans
    "169228",   # Raw eggplant
    "2685568",  # Raw zucchini
    "2709647",  # Raw cauliflower
    "2685573",  # Raw cauliflower
    "2709777",  # Raw cauliflower
    "173418",   # Cream cheese
    "2705728",  # Grated Parmesan cheese
    "168462",   # Raw spinach (removed from salad_other)
    "170379",   # Raw broccoli (removed from salad_other)
}

# Realistic per-100g macros by group so tests run cleanly without data/food_library.csv.
_GROUP_NUTRIENTS = {
    "boiled_eggs": {"energy_kcal": 155, "protein_g": 12.6, "carbohydrate_g": 1.1, "fat_g": 10.6},
    "eggs_cooked": {"energy_kcal": 155, "protein_g": 11.0, "carbohydrate_g": 1.5, "fat_g": 11.5},
    "egg_whites": {"energy_kcal": 52, "protein_g": 10.9, "carbohydrate_g": 0.7, "fat_g": 0.2},
    "foul": {"energy_kcal": 110, "protein_g": 7.6, "carbohydrate_g": 19.7, "fat_g": 0.4},
    "falafel": {"energy_kcal": 333, "protein_g": 13.3, "carbohydrate_g": 31.8, "fat_g": 17.8},
    "lentils": {"energy_kcal": 116, "protein_g": 9.0, "carbohydrate_g": 20.1, "fat_g": 0.4},
    "white_beans": {"energy_kcal": 139, "protein_g": 9.7, "carbohydrate_g": 25.1, "fat_g": 0.4},
    "chicken": {"energy_kcal": 165, "protein_g": 31.0, "carbohydrate_g": 0.0, "fat_g": 3.6},
    "beef": {"energy_kcal": 217, "protein_g": 26.0, "carbohydrate_g": 0.0, "fat_g": 12.0},
    "minced_beef": {"energy_kcal": 250, "protein_g": 26.0, "carbohydrate_g": 0.0, "fat_g": 15.0},
    "liver": {"energy_kcal": 175, "protein_g": 26.5, "carbohydrate_g": 3.8, "fat_g": 5.3},
    "gizzards": {"energy_kcal": 154, "protein_g": 30.4, "carbohydrate_g": 0.0, "fat_g": 2.7},
    "canned_tuna": {"energy_kcal": 116, "protein_g": 25.5, "carbohydrate_g": 0.0, "fat_g": 0.8},
    "cooked_tuna": {"energy_kcal": 132, "protein_g": 28.0, "carbohydrate_g": 0.0, "fat_g": 1.3},
    "sardines": {"energy_kcal": 208, "protein_g": 24.6, "carbohydrate_g": 0.0, "fat_g": 11.5},
    "oily_fish_main": {"energy_kcal": 208, "protein_g": 20.4, "carbohydrate_g": 0.0, "fat_g": 13.4},
    "white_fish": {"energy_kcal": 128, "protein_g": 26.0, "carbohydrate_g": 0.0, "fat_g": 2.7},
    "shellfish": {"energy_kcal": 99, "protein_g": 24.0, "carbohydrate_g": 0.2, "fat_g": 0.3},
    "poultry_other": {"energy_kcal": 187, "protein_g": 28.5, "carbohydrate_g": 0.0, "fat_g": 7.4},
    "milk": {"energy_kcal": 61, "protein_g": 3.2, "carbohydrate_g": 4.8, "fat_g": 3.3},
    "yogurt": {"energy_kcal": 73, "protein_g": 5.3, "carbohydrate_g": 4.7, "fat_g": 3.5},
    "cottage_cheese": {"energy_kcal": 82, "protein_g": 11.1, "carbohydrate_g": 3.4, "fat_g": 2.3},
    "feta": {"energy_kcal": 264, "protein_g": 14.2, "carbohydrate_g": 4.1, "fat_g": 21.3},
    "cheddar_mozzarella": {"energy_kcal": 300, "protein_g": 24.0, "carbohydrate_g": 2.2, "fat_g": 22.0},
    "rice": {"energy_kcal": 130, "protein_g": 2.7, "carbohydrate_g": 28.2, "fat_g": 0.3},
    "oats": {"energy_kcal": 71, "protein_g": 2.5, "carbohydrate_g": 12.0, "fat_g": 1.5},
    "pasta": {"energy_kcal": 131, "protein_g": 5.0, "carbohydrate_g": 25.0, "fat_g": 1.1},
    "bulgur_couscous": {"energy_kcal": 112, "protein_g": 3.8, "carbohydrate_g": 23.2, "fat_g": 0.2},
    "bread": {"energy_kcal": 250, "protein_g": 8.5, "carbohydrate_g": 49.0, "fat_g": 1.8},
    "potato": {"energy_kcal": 87, "protein_g": 1.9, "carbohydrate_g": 20.1, "fat_g": 0.1},
    "banana": {"energy_kcal": 89, "protein_g": 1.1, "carbohydrate_g": 22.8, "fat_g": 0.3},
    "dates": {"energy_kcal": 277, "protein_g": 1.8, "carbohydrate_g": 75.0, "fat_g": 0.2},
    "fruit_other": {"energy_kcal": 52, "protein_g": 0.5, "carbohydrate_g": 13.8, "fat_g": 0.2},
    "honey": {"energy_kcal": 304, "protein_g": 0.3, "carbohydrate_g": 82.4, "fat_g": 0.0},
    "tomato": {"energy_kcal": 18, "protein_g": 0.9, "carbohydrate_g": 3.9, "fat_g": 0.2},
    "cucumber": {"energy_kcal": 15, "protein_g": 0.7, "carbohydrate_g": 3.6, "fat_g": 0.1},
    "arugula": {"energy_kcal": 25, "protein_g": 2.6, "carbohydrate_g": 3.7, "fat_g": 0.7},
    "bell_pepper": {"energy_kcal": 26, "protein_g": 1.0, "carbohydrate_g": 6.0, "fat_g": 0.3},
    "onion": {"energy_kcal": 40, "protein_g": 1.1, "carbohydrate_g": 9.3, "fat_g": 0.1},
    "peppers_onions": {"energy_kcal": 35, "protein_g": 1.0, "carbohydrate_g": 7.5, "fat_g": 0.2},
    "salad_other": {"energy_kcal": 25, "protein_g": 1.5, "carbohydrate_g": 4.8, "fat_g": 0.2},
    "molokhia": {"energy_kcal": 34, "protein_g": 3.5, "carbohydrate_g": 5.5, "fat_g": 0.3},
    "okra": {"energy_kcal": 33, "protein_g": 1.9, "carbohydrate_g": 7.5, "fat_g": 0.2},
    "peas": {"energy_kcal": 81, "protein_g": 5.4, "carbohydrate_g": 14.5, "fat_g": 0.4},
    "cooked_veg_other": {"energy_kcal": 30, "protein_g": 2.0, "carbohydrate_g": 5.8, "fat_g": 0.3},
    "tahini": {"energy_kcal": 595, "protein_g": 17.0, "carbohydrate_g": 21.0, "fat_g": 53.8},
    "oil": {"energy_kcal": 884, "protein_g": 0.0, "carbohydrate_g": 0.0, "fat_g": 100.0},
    "ghee": {"energy_kcal": 900, "protein_g": 0.0, "carbohydrate_g": 0.0, "fat_g": 100.0},
    "nuts": {"energy_kcal": 579, "protein_g": 21.2, "carbohydrate_g": 21.6, "fat_g": 49.9},
    "peanut_butter": {"energy_kcal": 588, "protein_g": 25.1, "carbohydrate_g": 20.0, "fat_g": 50.4},
    "halawa": {"energy_kcal": 516, "protein_g": 12.0, "carbohydrate_g": 54.0, "fat_g": 28.0},
    "chickpeas": {"energy_kcal": 164, "protein_g": 8.9, "carbohydrate_g": 27.4, "fat_g": 2.6},
    "tofu": {"energy_kcal": 78, "protein_g": 9.0, "carbohydrate_g": 2.9, "fat_g": 4.2},
    "soya": {"energy_kcal": 122, "protein_g": 17.0, "carbohydrate_g": 11.0, "fat_g": 1.1},
    "koshary": {"energy_kcal": 158, "protein_g": 5.6, "carbohydrate_g": 28.4, "fat_g": 2.4},
    "labneh": {"energy_kcal": 150, "protein_g": 7.0, "carbohydrate_g": 4.0, "fat_g": 12.0},
}

_NON_VEGETARIAN_GROUPS = frozenset({
    "chicken", "beef", "minced_beef", "liver", "gizzards",
    "canned_tuna", "cooked_tuna", "sardines", "oily_fish_main",
    "white_fish", "shellfish", "poultry_other",
})


def _num(raw: str | None) -> float | None:
    return float(raw) if raw else None


def _load_curated_staples() -> list[dict]:
    rules = load_meal_combinations()
    group_by_id = {
        str(fid): gname
        for gname, ids in rules["groups"].items()
        for fid in ids
    }
    allergens_by_id: dict[str, tuple[list[str], bool]] = {}
    if ALLERGENS_PATH.is_file():
        with ALLERGENS_PATH.open(newline="", encoding="utf-8-sig") as stream:
            for row in csv.DictReader(stream):
                fid = (row.get("id") or "").strip()
                tags = [
                    t.strip()
                    for t in (row.get("allergens") or "").replace(";", "|").split("|")
                    if t.strip()
                ]
                reviewed = (row.get("reviewed") or "").strip().lower() == "true"
                allergens_by_id[fid] = (tags, reviewed)

    staples = []
    with CURATION_PATH.open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            roles = [r for r in (row.get("staple_roles") or "").split("|") if r]
            if not roles or row.get("reviewed") != "true" or row.get("hidden") == "true":
                continue
            fid = row["id"].strip()
            gname = group_by_id.get(fid)
            if gname in _GROUP_NUTRIENTS:
                nutrients = dict(_GROUP_NUTRIENTS[gname])
            elif any(r.endswith("protein") for r in roles):
                nutrients = {"energy_kcal": 160, "protein_g": 25, "carbohydrate_g": 2, "fat_g": 6}
            elif any(r.endswith("carb") for r in roles):
                nutrients = {"energy_kcal": 150, "protein_g": 4, "carbohydrate_g": 32, "fat_g": 1}
            else:
                nutrients = {"energy_kcal": 40, "protein_g": 1.5, "carbohydrate_g": 6, "fat_g": 0.5}
            tags, allergens_rev = allergens_by_id.get(fid, ([], False))
            staples.append({
                "id": fid,
                "name": row["display_name"],
                "arabic_name": row["arabic_name"],
                "category": "Vegetable" if gname in {"tomato", "cucumber", "arugula", "bell_pepper", "onion", "peppers_onions", "salad_other", "molokhia", "okra", "peas", "cooked_veg_other"} else "",
                "staple_roles": roles,
                "reviewed": True,
                "hidden": False,
                "vegetarian": gname not in _NON_VEGETARIAN_GROUPS,
                "allergens": tags,
                "allergens_reviewed": allergens_rev,
                "portion_label": row["portion_label"] or None,
                "portion_grams": _num(row["portion_grams"]),
                "min_grams": _num(row["min_grams"]),
                "max_grams": _num(row["max_grams"]),
                "nutrients": nutrients,
            })
    return staples


def _meal_matches_combination(slot: str, meal: dict, rules: dict) -> bool:
    groups = rules["groups"]
    meal_foods = meal["foods"]
    for combo in rules["combinations"]:
        if not slot_allowed_for_combination(slot, combo["slots"]):
            continue
        req_parts = combo["parts"]
        extras = combo.get("extra", [])
        if not (len(req_parts) <= len(meal_foods) <= len(req_parts) + len(extras)):
            continue
        # Match required parts in order, then any subset of extras in order.
        ok = True
        for food, part in zip(meal_foods[:len(req_parts)], req_parts):
            allowed_ids = {str(fid) for g in part["groups"] for fid in groups[g]}
            if food["role"] != part["role"] or str(food["id"]) not in allowed_ids:
                ok = False
                break
        if not ok:
            continue
        remaining = meal_foods[len(req_parts):]
        if not remaining:
            return True
        extra_idx = 0
        matched_all = True
        for food in remaining:
            found = False
            while extra_idx < len(extras):
                part = extras[extra_idx]
                extra_idx += 1
                allowed_ids = {str(fid) for g in part["groups"] for fid in groups[g]}
                if food["role"] == part["role"] and str(food["id"]) in allowed_ids:
                    found = True
                    break
            if not found:
                matched_all = False
                break
        if matched_all:
            return True
    return False


def _meal_breaks_never_together(meal: dict, rules: dict) -> bool:
    groups = rules["groups"]
    meal_ids = {str(food["id"]) for food in meal["foods"]}
    meal_groups = {
        gname for gname, ids in groups.items() if meal_ids & {str(fid) for fid in ids}
    }
    return any(left in meal_groups and right in meal_groups for left, right in rules["never_together"])


# --- 1. Data file validation --------------------------------------------------


def test_data_file_loads_and_covers_all_35_approved_combinations():
    rules = load_meal_combinations()
    by_id = {combo["id"]: combo for combo in rules["combinations"]}
    assert set(by_id) == EXPECTED_COMBINATION_IDS

    # #29: breakfast 1..7 are also allowed at dinner.
    for prefix in ("1_", "2_", "3_", "4_", "5_", "6_", "7_"):
        combo = next(c for cid, c in by_id.items() if cid.startswith(prefix))
        assert set(combo["slots"]) == {"breakfast", "dinner"}

    # #11..#28 are main meals with optional cooking fat (oil/ghee) role "".
    for num in range(11, 29):
        combo = next(c for cid, c in by_id.items() if cid.startswith(f"{num}_"))
        assert combo["slots"] == ["main"]
        extras = combo.get("extra", [])
        assert any(e["groups"] == ["oil", "ghee"] and e["role"] == "" for e in extras)

    # Explicitly excluded foods must not appear in any group.
    all_ids = {str(fid) for ids in rules["groups"].values() for fid in ids}
    assert not (all_ids & FORBIDDEN_LEFT_OUT_IDS)


def test_validator_rejects_broken_never_together_unknown_id_and_unused_group():
    base = copy.deepcopy(load_meal_combinations())

    # Unknown food id
    bad_id = copy.deepcopy(base)
    bad_id["groups"]["foul"].append("999999999")
    with pytest.raises(ValueError, match="unknown food id"):
        validate_meal_combinations(bad_id, CURATION_PATH)

    # Unreviewed food id (173424 = Hard-boiled egg, reviewed=false)
    bad_rev = copy.deepcopy(base)
    bad_rev["groups"]["boiled_eggs"].append("173424")
    with pytest.raises(ValueError, match="unreviewed food id"):
        validate_meal_combinations(bad_rev, CURATION_PATH)

    # Unused group
    bad_unused = copy.deepcopy(base)
    bad_unused["groups"]["unused_extra"] = ["2707154"]
    with pytest.raises(ValueError, match="Unused groups"):
        validate_meal_combinations(bad_unused, CURATION_PATH)

    # Never-together violation
    bad_pair = copy.deepcopy(base)
    bad_pair["combinations"][0]["parts"].append({"groups": ["oats"], "role": ""})
    bad_pair["combinations"][0]["parts"][0]["groups"] = ["chicken"]
    with pytest.raises(ValueError, match="never_together"):
        validate_meal_combinations(bad_pair, CURATION_PATH)

    # Occasional group validation
    assert set(base["occasional"]) == {"poultry_other", "shellfish"}
    bad_occ = copy.deepcopy(base)
    bad_occ["occasional"].append("unknown_group")
    with pytest.raises(ValueError, match="occasional references unknown group"):
        validate_meal_combinations(bad_occ, CURATION_PATH)


# --- 2. Real curated foods grid -----------------------------------------------


@pytest.mark.parametrize(("calories", "protein_g"), [(1600, 110), (2200, 150), (2800, 180)])
@pytest.mark.parametrize("meal_count", [3, 4, 5])
@pytest.mark.parametrize("training_day", [False, True])
@pytest.mark.parametrize(
    "restrictions",
    [
        {"allergies": [], "dislikes": [], "vegetarian": False},
        {"allergies": [], "dislikes": [], "vegetarian": True},
        {"allergies": ["milk"], "dislikes": [], "vegetarian": False},
        {"allergies": ["wheat_gluten"], "dislikes": [], "vegetarian": False},
    ],
)
def test_real_curated_grid_matches_approved_combinations_and_never_together(
    calories, protein_g, meal_count, training_day, restrictions,
):
    rules = load_meal_combinations()
    staples = _load_curated_staples()
    allowances = weekly_allowances(4, "male", ())
    fat_g = round(calories * 0.25 / 9)
    carbs_g = max(40, round((calories - 4 * protein_g - 9 * fat_g) / 4))
    request = MealGenerationInput(
        targets={"calories": calories, "protein_g": protein_g, "carbs_g": carbs_g, "fat_g": fat_g},
        setup={"meal_count": meal_count, "training_time": "evening", "restrictions": restrictions},
        training_day=training_day,
        staples=staples,
        rules=rules,
        limits=allowances["training_day" if training_day else "rest_day"],
    )
    generated = generate_meals(request)
    assert generated["status"] == "ready", generated
    staples_by_id = {str(s["id"]): s for s in staples}
    restricted_allergens = set(restrictions.get("allergies") or ())
    for meal in generated["meals"]:
        assert _meal_matches_combination(meal["slot"], meal, rules), (meal["slot"], meal["foods"])
        assert not _meal_breaks_never_together(meal, rules), meal["foods"]
        if restricted_allergens:
            for food in meal["foods"]:
                food_allergens = set(staples_by_id[str(food["id"])].get("allergens") or ())
                assert not (food_allergens & restricted_allergens), (
                    food["id"], food_allergens, restricted_allergens,
                )
        # Unique non-empty roles per meal
        non_empty_roles = [f["role"] for f in meal["foods"] if f["role"]]
        assert len(non_empty_roles) == len(set(non_empty_roles))


# --- 3. Weekly allowances for 0..7 training days, both sexes ------------------


@pytest.mark.parametrize("training_days", range(8))
@pytest.mark.parametrize("sex", ["male", "female"])
def test_weekly_allowances_never_exceed_any_limit(training_days, sex):
    allowances = weekly_allowances(training_days, sex, ())
    t_lim = allowances["training_day"]
    r_lim = allowances["rest_day"]
    t = training_days
    r = 7 - training_days

    assert t_lim["days_per_week"] == t
    assert r_lim["days_per_week"] == r

    # Organ meats (gizzards + liver): at most 2 days/week, 1 meal/day.
    assert t_lim["organ_meat_meals_per_day"] <= 1
    assert r_lim["organ_meat_meals_per_day"] <= 1
    organ_days = (t if t_lim["organ_meat_meals_per_day"] > 0 else 0) + (
        r if r_lim["organ_meat_meals_per_day"] > 0 else 0
    )
    assert organ_days <= MAX_ORGAN_MEAT_DAYS_PER_WEEK

    # Beef and lamb: at most 500 g cooked / week.
    weekly_red_meat = t * t_lim["red_meat_max_grams_per_day"] + r * r_lim["red_meat_max_grams_per_day"]
    assert weekly_red_meat <= MAX_RED_MEAT_GRAMS_PER_WEEK

    # Oily fish: 4 x 140g men, 2 x 140g women.
    oily_cap_g = (
        MAX_OILY_FISH_PORTIONS_FEMALE if sex == "female" else MAX_OILY_FISH_PORTIONS_MALE
    ) * OILY_FISH_PORTION_G
    weekly_oily_g = t * t_lim["oily_fish_max_grams_per_day"] + r * r_lim["oily_fish_max_grams_per_day"]
    assert weekly_oily_g <= oily_cap_g

    # Canned tuna: at most 3 days/week.
    tuna_days = (t if t_lim["canned_tuna_allowed"] else 0) + (r if r_lim["canned_tuna_allowed"] else 0)
    assert tuna_days <= MAX_CANNED_TUNA_DAYS_PER_WEEK

    # Whole eggs default 4/day.
    assert t_lim["max_whole_eggs_per_day"] == MAX_WHOLE_EGGS_PER_DAY
    assert r_lim["max_whole_eggs_per_day"] == MAX_WHOLE_EGGS_PER_DAY


@pytest.mark.parametrize("condition", ["diabetes", "heart_disease"])
def test_diabetes_and_heart_disease_lower_whole_egg_limit(condition):
    allowances = weekly_allowances(4, "male", [condition])
    assert allowances["training_day"]["max_whole_eggs_per_day"] == MAX_WHOLE_EGGS_PER_DAY_LOWER
    assert allowances["rest_day"]["max_whole_eggs_per_day"] == MAX_WHOLE_EGGS_PER_DAY_LOWER


def test_limits_are_never_broken_as_fallback():
    rules = load_meal_combinations()
    # Only liver + rice + salad available, but organ_meat_meals_per_day = 0.
    staples = [f for f in _load_curated_staples() if f["id"] in {"2706153", "169753", "2709719"}]
    allowances = weekly_allowances(4, "male", ())
    request = MealGenerationInput(
        targets={"calories": 1800, "protein_g": 120, "carbs_g": 200, "fat_g": 55},
        setup={"meal_count": 2, "training_time": "evening",
               "restrictions": {"allergies": [], "dislikes": [], "vegetarian": False}},
        training_day=True,
        staples=staples,
        rules=rules,
        limits=allowances["training_day"],
    )
    generated = generate_meals(request)
    assert generated["status"] == "unavailable"
    assert generated["reason"] == "limits"
    assert generated["meals"] == []


# --- 4. Protein ceilings 40 / 50 / 60 / 80 g ---------------------------------


@pytest.mark.parametrize("ceiling", [40, 50, 60, 80])
@pytest.mark.parametrize("calories", [1600, 2200, 2800])
@pytest.mark.parametrize("meal_count", [3, 4, 5])
def test_protein_ceiling_is_never_exceeded_or_reports_protein_limit(ceiling, calories, meal_count):
    rules = load_meal_combinations()
    staples = _load_curated_staples()
    allowances = weekly_allowances(4, "male", ())
    fat_g = round(calories * 0.30 / 9)
    carbs_g = max(40, round((calories - 4 * ceiling - 9 * fat_g) / 4))
    request = MealGenerationInput(
        targets={"calories": calories, "protein_g": ceiling, "carbs_g": carbs_g, "fat_g": fat_g},
        setup={"meal_count": meal_count, "training_time": "evening",
               "restrictions": {"allergies": [], "dislikes": [], "vegetarian": False}},
        training_day=False,
        staples=staples,
        rules=rules,
        limits=allowances["rest_day"],
        protein_ceiling_g=ceiling,
    )
    generated = generate_meals(request)
    if generated["status"] == "ready":
        assert generated["totals"]["protein_g"] <= ceiling + 1e-6
    else:
        assert generated["status"] == "unavailable"
        assert generated["reason"] == "protein_limit"
        assert generated["meals"] == []


def test_impossible_protein_ceiling_returns_protein_limit():
    rules = load_meal_combinations()
    staples = _load_curated_staples()
    request = MealGenerationInput(
        targets={"calories": 2200, "protein_g": 5, "carbs_g": 380, "fat_g": 70},
        setup={"meal_count": 3, "training_time": "evening",
               "restrictions": {"allergies": [], "dislikes": [], "vegetarian": False}},
        training_day=False,
        staples=staples,
        rules=rules,
        limits=weekly_allowances(4, "male", ())["rest_day"],
        protein_ceiling_g=5,
    )
    assert generate_meals(request) == {"status": "unavailable", "reason": "protein_limit", "meals": []}


# --- 5. Frozen old request without new fields ---------------------------------


def test_frozen_old_request_without_new_fields_reproduces_old_builder():
    frozen = {
        "targets": {"calories": 2400, "protein_g": 150, "carbs_g": 270, "fat_g": 80},
        "setup": {"meal_count": 3, "training_time": "evening",
                  "restrictions": {"allergies": [], "dislikes": [], "vegetarian": False}},
        "training_day": False,
        "staples": [
            {"id": "legacy_p", "name": "Chicken", "reviewed": True, "vegetarian": False,
             "allergens": [], "allergens_reviewed": True, "staple_roles": ["protein"],
             "portion_label": None, "portion_grams": None,
             "nutrients": {"energy_kcal": 165, "protein_g": 31, "carbohydrate_g": 0, "fat_g": 3.6}},
            {"id": "legacy_c", "name": "Rice", "reviewed": True, "vegetarian": True,
             "allergens": [], "allergens_reviewed": True, "staple_roles": ["carb"],
             "portion_label": None, "portion_grams": None,
             "nutrients": {"energy_kcal": 130, "protein_g": 2.7, "carbohydrate_g": 28, "fat_g": 0.3}},
            {"id": "legacy_f", "name": "Olive oil", "reviewed": True, "vegetarian": True,
             "allergens": [], "allergens_reviewed": True, "staple_roles": ["vegetable_fat"],
             "portion_label": "local portion", "portion_grams": 1,
             "nutrients": {"energy_kcal": 900, "protein_g": 0, "carbohydrate_g": 0, "fat_g": 100}},
        ],
        "swaps": {},
        "swap_foods": {},
        "liver_allowed": True,
    }
    request = MealGenerationInput(**frozen)
    assert request.rules is None
    assert request.limits is None
    assert request.protein_ceiling_g is None
    generated = generate_meals(request)
    assert generated["status"] == "ready"
    assert len(generated["meals"]) == 3
    assert all(len(meal["foods"]) == 3 for meal in generated["meals"])


# --- 6. MEAL_COMBINATIONS_ENABLED setting -------------------------------------


def test_meal_combinations_setting_defaults_on_and_off_uses_old_builder(monkeypatch):
    assert MEAL_GENERATION_CACHE_VERSION >= 6
    monkeypatch.delenv("MEAL_COMBINATIONS_ENABLED", raising=False)
    assert meal_combinations_enabled() is True

    monkeypatch.setenv("MEAL_COMBINATIONS_ENABLED", "0")
    assert meal_combinations_enabled() is False

    class _StubLedger:
        ledger_id = "stub"

        def get_meal_setup(self):
            return {"meal_count": 3, "training_time": "evening",
                    "restrictions": {"allergies": [], "dislikes": [], "vegetarian": False, "health_conditions": []}}

        def get_schedule_effective_on(self, _lid, _day):
            return {"weekdays": [1, 3, 5]}

        def get_nutrition_budget(self):
            return {"weekly_budget_egp": None, "low_budget": False}

        def get_nutrition_profile(self):
            return {"gender": "male", "weight_kg": 80}

    monkeypatch.setattr("database.ledger.nutrition_meals.reviewed_staples", lambda _l: _load_curated_staples())
    requests, _swaps = _variant_requests(
        _StubLedger(),
        {"calories": 2200, "protein_g": 150, "carbs_g": 240, "fat_g": 70},
        {},
    )
    assert requests["training_day"].rules is None
    assert requests["rest_day"].rules is None

    monkeypatch.setenv("MEAL_COMBINATIONS_ENABLED", "1")
    requests_on, _ = _variant_requests(
        _StubLedger(),
        {"calories": 2200, "protein_g": 150, "carbs_g": 240, "fat_g": 70},
        {},
    )
    assert requests_on["training_day"].rules is not None
    assert requests_on["training_day"].limits is not None


# --- 7. Meal with a role == "" food: read, log, price, unswappable ------------


def test_empty_role_food_can_be_read_logged_priced_and_not_swapped():
    meal = {
        "slot": "breakfast",
        "targets": {"calories": 600, "protein_g": 25, "carbs_g": 75, "fat_g": 20},
        "foods": [
            {"id": "2705385", "name": "Whole milk", "arabic_name": "حليب كامل الدسم",
             "portion_label": None, "portion_grams": None, "role": "protein", "swapped": False,
             "grams": 250, "nutrients_per_100g": _GROUP_NUTRIENTS["milk"]},
            {"id": "2346396", "name": "Rolled oats", "arabic_name": "شوفان ملفوف",
             "portion_label": None, "portion_grams": None, "role": "carb", "swapped": False,
             "grams": 100, "nutrients_per_100g": _GROUP_NUTRIENTS["oats"]},
            {"id": "2346393", "name": "Raw almonds", "arabic_name": "لوز نيء",
             "portion_label": None, "portion_grams": None, "role": "vegetable_fat", "swapped": False,
             "grams": 20, "nutrients_per_100g": _GROUP_NUTRIENTS["nuts"]},
            {"id": "173944", "name": "Banana", "arabic_name": "موز",
             "portion_label": None, "portion_grams": None, "role": "", "swapped": False,
             "grams": 150, "nutrients_per_100g": _GROUP_NUTRIENTS["banana"]},
        ],
        "totals": {"calories": 472.5, "protein_g": 16.4, "carbs_g": 62.5, "fat_g": 20.2},
    }

    # Read (macros + part + assistant meal_context)
    enriched = meals_with_food_macros([meal])
    banana = enriched[0]["foods"][3]
    assert banana["role"] == ""
    assert banana["part"] == "carb"
    assert banana["macros"]["calories"] == pytest.approx(133.5)
    ctx = meal_context({"target_day_type": "rest_day", "meals_enabled": True, "meals": enriched})
    assert len(ctx["meals"][0]["foods"]) == 4

    # Log entry construction
    entry = meals_service._entry(banana, enriched[0], date(2026, 12, 24))
    assert entry["food_id"] == "173944"
    assert entry["grams"] == 150
    assert entry["nutrients"]["energy_kcal"] == pytest.approx(133.5)

    # Price calculation
    class _PriceStore:
        def mayos_food_prices(self, food_ids):
            return {
                fid: {"price_egp": 50.0, "unit": "kg", "checked_on": "2026-12-01", "source": "test", "stale": False}
                for fid in food_ids
            }

    total_cost, lines, unpriced = food_budget._variant_cost(None, _PriceStore(), {"meals": [meal]})
    assert not unpriced
    assert any(line["food_id"] == "173944" and line["cost"] > 0 for line in lines)
    assert total_cost > 0

    # Unswappable at core and service layers
    replacement = {
        "id": "171688", "name": "Apple with skin", "arabic_name": "تفاح بقشره",
        "portion_label": None, "portion_grams": None, "staple_roles": ["snack_carb"],
        "nutrients": _GROUP_NUTRIENTS["fruit_other"],
    }
    assert swap_role_fits(replacement, "") is False
    with pytest.raises(ValueError, match="cannot be swapped"):
        replacement_portion(meal, "", replacement)
    with pytest.raises(ValueError, match="cannot be swapped"):
        swap_meal(meal, "", replacement)
    with pytest.raises(ValueError, match="cannot be swapped"):
        food_swaps._target_meal(
            {"meals": [meal]},
            food_swaps.SwapTarget(plan_version_id=1, day_type="rest_day", slot="breakfast", role=""),
        )


# --- 8. Second pass, everyday vs occasional, banana cap, regression -----------


def test_second_pass_recovers_when_snack_cannot_reach_its_share():
    rules = load_meal_combinations()
    staples = _load_curated_staples()
    targets = {"calories": 3200, "protein_g": 180, "carbs_g": 420, "fat_g": 89}
    request = MealGenerationInput(
        targets=targets,
        setup={"meal_count": 4, "training_time": "evening",
               "restrictions": {"allergies": [], "dislikes": [], "vegetarian": False}},
        training_day=True,
        staples=staples,
        rules=rules,
        limits=weekly_allowances(4, "male", ())["training_day"],
    )
    generated = generate_meals(request)
    assert generated["status"] == "ready"
    # Reported meal targets stay the original shares.
    original_shares = slot_targets(request, targets)
    for meal in generated["meals"]:
        assert meal["targets"] == original_shares[meal["slot"]]
    # Day lands within tolerance (gap == 0.0).
    gap, _ = fit_error(
        tuple(generated["totals"][k] for k in ("calories", "protein_g", "carbs_g", "fat_g")),
        tuple(targets[k] for k in ("calories", "protein_g", "carbs_g", "fat_g")),
    )
    assert gap == 0.0


def test_everyday_foods_preferred_over_occasional_foods():
    rules = load_meal_combinations()
    staples = _load_curated_staples()
    occasional_ids = {
        str(fid)
        for gname in rules["occasional"]
        for fid in rules["groups"][gname]
    }
    request = MealGenerationInput(
        targets={"calories": 2400, "protein_g": 150, "carbs_g": 280, "fat_g": 75},
        setup={"meal_count": 3, "training_time": "evening",
               "restrictions": {"allergies": [], "dislikes": [], "vegetarian": False}},
        training_day=False,
        staples=staples,
        rules=rules,
        limits=weekly_allowances(4, "male", ())["rest_day"],
    )
    generated = generate_meals(request)
    assert generated["status"] == "ready"
    used_ids = {str(food["id"]) for meal in generated["meals"] for food in meal["foods"]}
    assert not (used_ids & occasional_ids)


def test_occasional_food_is_used_when_nothing_else_is_allowed():
    rules = load_meal_combinations()
    staples = _load_curated_staples()
    occasional_ids = {
        str(fid)
        for gname in rules["occasional"]
        for fid in rules["groups"][gname]
    }
    # Dislike every main protein except occasional foods (poultry_other + shellfish).
    non_occasional_main_proteins = {
        str(fid)
        for gname in (
            "chicken", "beef", "minced_beef", "liver", "gizzards",
            "canned_tuna", "cooked_tuna", "sardines", "oily_fish_main",
            "white_fish", "lentils", "white_beans",
        )
        for fid in rules["groups"][gname]
    }
    request = MealGenerationInput(
        targets={"calories": 2000, "protein_g": 130, "carbs_g": 230, "fat_g": 60},
        setup={"meal_count": 2, "training_time": "evening",
               "restrictions": {
                   "allergies": [],
                   "dislikes": sorted(non_occasional_main_proteins),
                   "vegetarian": False,
               }},
        training_day=False,
        staples=staples,
        rules=rules,
        limits=weekly_allowances(4, "male", ())["rest_day"],
    )
    generated = generate_meals(request)
    assert generated["status"] == "ready"
    used_ids = {str(food["id"]) for meal in generated["meals"] for food in meal["foods"]}
    assert used_ids & occasional_ids


def test_banana_is_capped_at_240g_per_meal_in_rules_path():
    rules = load_meal_combinations()
    # Keep only banana-based breakfast/snack + one main combo so banana is chosen.
    keep_ids = {
        "2705385", "2346396", "173944", "2262072",  # milk, oats, banana, peanut butter
        "2705956", "169753", "2709719", "2710186",  # chicken, rice, tomato, olive oil
    }
    staples = [f for f in _load_curated_staples() if f["id"] in keep_ids]
    request = MealGenerationInput(
        targets={"calories": 3000, "protein_g": 150, "carbs_g": 400, "fat_g": 90},
        setup={"meal_count": 4, "training_time": "evening",
               "restrictions": {"allergies": [], "dislikes": [], "vegetarian": False}},
        training_day=True,
        staples=staples,
        rules=rules,
        limits=weekly_allowances(4, "male", ())["training_day"],
    )
    generated = generate_meals(request)
    assert generated["status"] == "ready"
    banana_grams = [
        food["grams"]
        for meal in generated["meals"]
        for food in meal["foods"]
        if str(food["id"]) in BANANA_IDS
    ]
    assert banana_grams
    assert all(grams <= MAX_BANANA_GRAMS_PER_MEAL for grams in banana_grams)


@pytest.mark.parametrize(
    ("lower", "upper", "step", "optimum"),
    [
        (100.0, 250.0, 25.0, 162.5),
        (100.0, 250.0, 25.0, 100.0),
        (100.0, 250.0, 25.0, 260.0),
        (5.0, 15.0, 5.0, 7.5),
        (5.0, 15.0, 1.0, 10.4),
        (50.0, 200.0, 50.0, 125.0),
    ],
)
def test_nearby_amounts_matches_original_numpy_formula(lower, upper, step, optimum):
    option = PortionFood({}, 0, (1.0, 0.0, 0.0, 0.0), lower, upper, step, (lower + upper) / 2)
    unit = optimum / option.step
    nearest = int(np.floor(unit + .5))
    expected = sorted({
        round(float(np.clip(index * option.step, option.lower, option.upper)), 6)
        for index in range(nearest - 2, nearest + 3)
    })
    assert _nearby_amounts(option, optimum) == expected


def test_old_path_pinned_exact_foods_and_grams_regression():
    request = MealGenerationInput(
        targets={"calories": 2460, "protein_g": 180, "carbs_g": 300, "fat_g": 60},
        setup={"meal_count": 3, "training_time": "evening",
               "restrictions": {"allergies": [], "dislikes": [], "vegetarian": False}},
        training_day=False,
        staples=[
            {"id": "p1", "name": "Chicken", "reviewed": True, "vegetarian": False,
             "allergens": [], "allergens_reviewed": True, "staple_roles": ["protein"],
             "portion_label": None, "portion_grams": None,
             "nutrients": {"energy_kcal": 165, "protein_g": 30, "carbohydrate_g": 0, "fat_g": 5}},
            {"id": "c1", "name": "Rice", "reviewed": True, "vegetarian": True,
             "allergens": [], "allergens_reviewed": True, "staple_roles": ["carb"],
             "portion_label": None, "portion_grams": None,
             "nutrients": {"energy_kcal": 200, "protein_g": 0, "carbohydrate_g": 50, "fat_g": 0}},
            {"id": "f1", "name": "Olive oil", "reviewed": True, "vegetarian": True,
             "allergens": [], "allergens_reviewed": True, "staple_roles": ["vegetable_fat"],
             "portion_label": "local portion", "portion_grams": 1,
             "nutrients": {"energy_kcal": 900, "protein_g": 0, "carbohydrate_g": 0, "fat_g": 100}},
        ],
    )
    generated = generate_meals(request)
    assert generated["status"] == "ready"
    actual = [
        (meal["slot"], [(food["id"], food["role"], food["grams"]) for food in meal["foods"]])
        for meal in generated["meals"]
    ]
    assert actual == [
        ("breakfast", [("p1", "protein", 200.0), ("c1", "carb", 200.0), ("f1", "vegetable_fat", 10.0)]),
        ("lunch", [("p1", "protein", 200.0), ("c1", "carb", 200.0), ("f1", "vegetable_fat", 10.0)]),
        ("dinner", [("p1", "protein", 200.0), ("c1", "carb", 200.0), ("f1", "vegetable_fat", 10.0)]),
    ]
