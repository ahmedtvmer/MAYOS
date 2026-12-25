"""Ticket #1195: per-meal amount maximums for cheese, raw onion, and cooked oats."""

from __future__ import annotations

import copy
import json
from dataclasses import replace

import pytest

from core.food_swap import replacement_portion, swap_meal
from core.meal_combinations import load_meal_combinations
from core.meal_generator import (
    NUTRIENT_KEYS,
    MealGenerationInput,
    _meal_food,
    generate_meals,
    meal_target_deviation,
    meal_totals,
)
from core.meal_limits import (
    CHEESE_IDS,
    COOKED_OATS_IDS,
    MAX_CHEESE_GRAMS_PER_MEAL,
    MAX_COOKED_OATS_GRAMS_PER_MEAL,
    MAX_RAW_ONION_GRAMS_PER_MEAL,
    RAW_ONION_IDS,
    meal_amount_limit_grams,
    meal_amount_limits_enabled,
    weekly_allowances,
)
from core.meal_portions import portion_amounts, portion_bounds_with_cap
from core.meal_search import meal_candidates
from database.ledger.nutrition import NutritionPlanVersion
from database.ledger.nutrition_meals import (
    MEAL_GENERATION_CACHE_VERSION,
    _meal_cache_fingerprint,
    _variant_requests,
    meal_amount_limits_enabled as ledger_meal_amount_limits_enabled,
)
from service import food_budget, food_swaps, nutrition
from service.food_swaps import SwapTarget
from tests.test_808_routing_swaps import program_store  # noqa: F401 - fixture used by name
from tests.test_1159_meal_rules import _load_curated_staples
from tests.test_1159_swap_rules import (
    BANANA,
    BOILED_EGGS,
    BREAD,
    CHICKEN,
    CUCUMBER,
    MILK,
    NUTS,
    OLIVE_OIL,
    RICE,
    TOMATO,
    _combo_catalog_sources,
    _seed_combo_store,
    _set_plan_variants,
)

CHEDDAR = "2705709"
FETA = "2705714"
MOZZARELLA = "2705723"
MOZZARELLA_LOW_NA = "2705724"
PARMESAN = "2705728"
CREAM_CHEESE = "173418"
RICOTTA = "323444"
ROUMY_ALIAS = "328637"
COTTAGE_1 = "173417"
COTTAGE_2 = "328841"
COTTAGE_CREAMED = "172179"
LABNEH = "mayos:labneh"
YOGURT = "170886"
RAW_ONION = "170000"
COOKED_PEPPERS_ONIONS = "2710010"
COOKED_OATS_WATER = "173905"
COOKED_OATS_MILK = "2708383"
ROLLED_OATS_DRY = "2346396"
STEEL_CUT_OATS_DRY = "2346397"
RAW_OATS_DRY = "2708489"
WHITE_BEANS = "2707355"
SARDINES = "2706293"


def _curated_by_id():
    staples = _load_curated_staples()
    return staples, {str(food["id"]): food for food in staples}


def _setup(
    meal_count: int = 4,
    training_time: str = "evening",
    *,
    vegetarian: bool = False,
    allergies: list[str] | None = None,
    dislikes: list[str] | None = None,
    health_conditions: list[str] | None = None,
) -> dict:
    return {
        "meal_count": meal_count,
        "training_time": training_time,
        "restrictions": {
            "allergies": list(allergies or ()),
            "dislikes": list(dislikes or ()),
            "vegetarian": vegetarian,
            "health_conditions": list(health_conditions or ()),
        },
    }


def _targets(kcal: int, protein_g: int | None = None) -> dict:
    prot = protein_g if protein_g is not None else round(kcal * 0.28 / 4)
    fat = round(kcal * 0.25 / 9)
    carbs = max(40, round((kcal - 4 * prot - 9 * fat) / 4))
    return {"calories": kcal, "protein_g": prot, "carbs_g": carbs, "fat_g": fat}


def _build_meal(by_id: dict[str, dict], items: list[tuple[str, str, float, bool]], *, slot: str = "lunch") -> dict:
    foods = [
        _meal_food({**by_id[str(fid)], "role": role, "swapped": swapped}, grams)
        for fid, role, grams, swapped in items
    ]
    totals = meal_totals(foods)
    return {
        "slot": slot,
        "targets": dict(totals),
        "foods": foods,
        "totals": totals,
        "target_deviation": meal_target_deviation(totals, totals),
    }


def _assert_meal_amount_limits_hold(variant: dict) -> None:
    for meal in variant.get("meals") or ():
        totals_by_id: dict[str, float] = {}
        for food in meal.get("foods") or ():
            fid = str(food["id"])
            totals_by_id[fid] = totals_by_id.get(fid, 0.0) + float(food["grams"])
        for fid, total_g in totals_by_id.items():
            cap = meal_amount_limit_grams(fid)
            if cap is not None:
                assert total_g <= cap + 1e-6, (meal["slot"], fid, total_g, cap)


# --- 1. Constants, membership by id only, and practical steps -----------------


def test_constants_and_id_only_membership():
    assert MAX_CHEESE_GRAMS_PER_MEAL == 80
    assert MAX_RAW_ONION_GRAMS_PER_MEAL == 50
    assert MAX_COOKED_OATS_GRAMS_PER_MEAL == 250

    for fid in (CHEDDAR, FETA, MOZZARELLA, MOZZARELLA_LOW_NA, PARMESAN, CREAM_CHEESE, RICOTTA, ROUMY_ALIAS):
        assert fid in CHEESE_IDS
        assert meal_amount_limit_grams({"id": fid, "name": "Unrelated"}) == 80
        assert meal_amount_limit_grams(fid) == 80

    assert RAW_ONION in RAW_ONION_IDS
    assert meal_amount_limit_grams({"id": RAW_ONION, "name": "Unrelated"}) == 50
    assert meal_amount_limit_grams({"id": COOKED_PEPPERS_ONIONS, "name": "Raw onions"}) is None

    for fid in (COOKED_OATS_WATER, COOKED_OATS_MILK):
        assert fid in COOKED_OATS_IDS
        assert meal_amount_limit_grams({"id": fid, "name": "Unrelated"}) == 250

    for fid in (
        COTTAGE_1, COTTAGE_2, COTTAGE_CREAMED, LABNEH, YOGURT, MILK,
        ROLLED_OATS_DRY, STEEL_CUT_OATS_DRY, RAW_OATS_DRY,
        "9999999",
    ):
        assert meal_amount_limit_grams({"id": fid, "name": "Cheddar cheese raw onion cooked oats"}) is None


def test_practical_steps_stay_at_or_under_maximum():
    _staples, by_id = _curated_by_id()
    for fid, role, cap, expected_max_step in (
        (CHEDDAR, "protein", 80, 75.0),
        (FETA, "protein", 80, 75.0),
        (RAW_ONION, "vegetable_fat", 50, 50.0),
        (COOKED_OATS_WATER, "carb", 250, 250.0),
        (COOKED_OATS_MILK, "carb", 250, 250.0),
    ):
        tagged = {**by_id[fid], "role": role}
        bounds = portion_bounds_with_cap(tagged, cap)
        assert bounds is not None
        clamped = {**tagged, "min_grams": bounds[0], "max_grams": bounds[1]}
        amounts = portion_amounts(clamped)
        assert amounts
        assert max(amounts) == expected_max_step
        assert max(amounts) <= cap


# --- 2. New plans (all roles including extra role "") -------------------------


def test_new_plans_respect_each_maximum_and_extra_role():
    staples, by_id = _curated_by_id()
    rules = load_meal_combinations()
    allowances = weekly_allowances(4, "male", ())
    day_limits = allowances["training_day"]

    # Force cheese at dinner (high calories/protein so uncapped cheddar would exceed 80 g).
    req_cheese = MealGenerationInput(
        targets=_targets(2800, 170),
        setup=_setup(3),
        training_day=True,
        staples=staples,
        swaps={"dinner": {"protein": CHEDDAR}},
        rules=rules,
        limits=day_limits,
        before_training_rules=True,
        animal_protein_rule=True,
        meal_amount_limits=True,
    )
    res_cheese = generate_meals(req_cheese)
    assert res_cheese["status"] == "ready"
    _assert_meal_amount_limits_hold(res_cheese)
    dinner_cheese = next(
        f for m in res_cheese["meals"] if m["slot"] == "dinner"
        for f in m["foods"] if str(f["id"]) == CHEDDAR
    )
    assert dinner_cheese["grams"] <= MAX_CHEESE_GRAMS_PER_MEAL

    # Force raw onion at lunch (high calories so uncapped onion would be 100..300 g).
    req_onion = MealGenerationInput(
        targets=_targets(2800, 170),
        setup=_setup(3),
        training_day=True,
        staples=staples,
        swaps={"lunch": {"vegetable_fat": RAW_ONION}},
        rules=rules,
        limits=day_limits,
        before_training_rules=True,
        animal_protein_rule=True,
        meal_amount_limits=True,
    )
    res_onion = generate_meals(req_onion)
    assert res_onion["status"] == "ready"
    _assert_meal_amount_limits_hold(res_onion)
    lunch_onion = next(
        f for m in res_onion["meals"] if m["slot"] == "lunch"
        for f in m["foods"] if str(f["id"]) == RAW_ONION
    )
    assert lunch_onion["grams"] <= MAX_RAW_ONION_GRAMS_PER_MEAL

    # Force cooked oats at breakfast (high carb day so uncapped oats would reach 300 g).
    req_oats = MealGenerationInput(
        targets=_targets(3200, 160),
        setup=_setup(3),
        training_day=True,
        staples=staples,
        swaps={"breakfast": {"carb": COOKED_OATS_WATER}},
        rules=rules,
        limits=day_limits,
        before_training_rules=True,
        animal_protein_rule=True,
        meal_amount_limits=True,
    )
    res_oats = generate_meals(req_oats)
    assert res_oats["status"] == "ready"
    _assert_meal_amount_limits_hold(res_oats)
    breakfast_oats = next(
        f for m in res_oats["meals"] if m["slot"] == "breakfast"
        for f in m["foods"] if str(f["id"]) == COOKED_OATS_WATER
    )
    assert breakfast_oats["grams"] <= MAX_COOKED_OATS_GRAMS_PER_MEAL

    # Extra food with role "" also respects the cap.
    extra_rules = copy.deepcopy(rules)
    extra_rules["combinations"] = [
        {
            "id": "custom_with_extra_onion",
            "slots": ["breakfast", "main", "snack"],
            "parts": [
                {"groups": ["chicken"], "role": "protein"},
                {"groups": ["bread"], "role": "carb"},
                {"groups": ["tomato"], "role": "vegetable_fat"},
                {"groups": ["onion"], "role": ""},
            ],
        }
    ]
    req_extra = MealGenerationInput(
        targets=_targets(2400, 140),
        setup=_setup(3),
        training_day=False,
        staples=staples,
        rules=extra_rules,
        limits=day_limits,
        meal_amount_limits=True,
    )
    res_extra = generate_meals(req_extra)
    assert res_extra["status"] == "ready"
    _assert_meal_amount_limits_hold(res_extra)
    assert any(
        str(f["id"]) == RAW_ONION and f["role"] == "" and f["grams"] <= MAX_RAW_ONION_GRAMS_PER_MEAL
        for m in res_extra["meals"] for f in m["foods"]
    )


# --- 3. Swaps (new food and balancer) -----------------------------------------


def test_swaps_cap_new_food_and_balancer_adjustments():
    _staples, by_id = _curated_by_id()

    # New food: swap high-protein chicken -> cheddar (balanced and unbalanced).
    protein_meal = _build_meal(
        by_id,
        [(CHICKEN, "protein", 250, False), (BREAD, "carb", 100, False), (TOMATO, "vegetable_fat", 150, False)],
        slot="dinner",
    )
    swapped_bal = swap_meal(protein_meal, "protein", by_id[CHEDDAR], food_details=by_id, meal_amount_limits=True)
    cheddar_bal = next(f for f in swapped_bal["foods"] if f["role"] == "protein")
    assert cheddar_bal["grams"] <= MAX_CHEESE_GRAMS_PER_MEAL

    swapped_unbal = swap_meal(
        protein_meal, "protein", by_id[CHEDDAR], food_details=by_id, balanced=False, meal_amount_limits=True,
    )
    cheddar_unbal = next(f for f in swapped_unbal["foods"] if f["role"] == "protein")
    assert cheddar_unbal["grams"] <= MAX_CHEESE_GRAMS_PER_MEAL

    # New food: swap tomato (300 g) -> raw onion.
    veg_meal = _build_meal(
        by_id,
        [(CHICKEN, "protein", 150, False), (RICE, "carb", 200, False), (TOMATO, "vegetable_fat", 300, False)],
        slot="lunch",
    )
    swapped_onion = swap_meal(veg_meal, "vegetable_fat", by_id[RAW_ONION], food_details=by_id, meal_amount_limits=True)
    onion_food = next(f for f in swapped_onion["foods"] if f["role"] == "vegetable_fat")
    assert onion_food["grams"] <= MAX_RAW_ONION_GRAMS_PER_MEAL

    # New food: swap high-carb rice (300 g) -> cooked oats.
    carb_meal = _build_meal(
        by_id,
        [(CHICKEN, "protein", 150, False), (RICE, "carb", 300, False), (CUCUMBER, "vegetable_fat", 150, False)],
        slot="breakfast",
    )
    swapped_oats = swap_meal(
        carb_meal, "carb", by_id[COOKED_OATS_WATER], food_details=by_id, meal_amount_limits=True,
    )
    oats_food = next(f for f in swapped_oats["foods"] if f["role"] == "carb")
    assert oats_food["grams"] <= MAX_COOKED_OATS_GRAMS_PER_MEAL

    # Balancer adjusting another food: white beans -> chicken raises cooked oats, capped at 250 g.
    oats_meal = _build_meal(
        by_id,
        [
            (WHITE_BEANS, "protein", 250, False),
            (COOKED_OATS_WATER, "carb", 200, False),
            (CUCUMBER, "vegetable_fat", 100, False),
        ],
        slot="lunch",
    )
    uncapped = swap_meal(oats_meal, "protein", by_id[CHICKEN], food_details=by_id, meal_amount_limits=False)
    capped = swap_meal(oats_meal, "protein", by_id[CHICKEN], food_details=by_id, meal_amount_limits=True)
    uncapped_oats = next(f for f in uncapped["foods"] if str(f["id"]) == COOKED_OATS_WATER)
    capped_oats = next(f for f in capped["foods"] if str(f["id"]) == COOKED_OATS_WATER)
    assert uncapped_oats["grams"] > MAX_COOKED_OATS_GRAMS_PER_MEAL
    assert capped_oats["grams"] <= MAX_COOKED_OATS_GRAMS_PER_MEAL

    # Balancer adjusting raw onion: stays <= 50 g when protein is swapped.
    onion_meal = _build_meal(
        by_id,
        [
            (WHITE_BEANS, "protein", 250, False),
            (RICE, "carb", 150, False),
            (RAW_ONION, "vegetable_fat", 50, False),
        ],
        slot="lunch",
    )
    capped_onion_swap = swap_meal(
        onion_meal, "protein", by_id[CHICKEN], food_details=by_id, meal_amount_limits=True,
    )
    onion_after = next(f for f in capped_onion_swap["foods"] if str(f["id"]) == RAW_ONION)
    assert onion_after["grams"] <= MAX_RAW_ONION_GRAMS_PER_MEAL


# --- 4. Two of the same food in one meal --------------------------------------


def test_duplicate_food_in_one_meal_counts_total():
    _staples, by_id = _curated_by_id()

    # core/meal_search.py: two raw onions in one meal must sum to <= 50 g.
    onion = {**by_id[RAW_ONION], "role": "vegetable_fat"}
    chicken = {**by_id[CHICKEN], "role": "protein"}
    cands = meal_candidates(
        [[chicken], [onion], [onion]],
        (600.0, 45.0, 30.0, 15.0),
        NUTRIENT_KEYS,
        meal_amount_limits=True,
    )
    assert cands
    for cand in cands:
        onion_total = sum(g for f, g in cand.choices if str(f["id"]) == RAW_ONION)
        assert onion_total <= MAX_RAW_ONION_GRAMS_PER_MEAL + 1e-6

    # core/meal_search.py: two oatmeal-with-milk (min 150 g each) cannot fit <= 250 g.
    oats_milk = {**by_id[COOKED_OATS_MILK], "role": "carb"}
    impossible = meal_candidates(
        [[chicken], [oats_milk], [oats_milk]],
        (800.0, 50.0, 80.0, 20.0),
        NUTRIENT_KEYS,
        meal_amount_limits=True,
    )
    assert impossible == []

    # core/food_swap.py: meal already has 50 g cheddar in extra role ""; swapping protein to cheddar
    # keeps total cheddar <= 80 g (25 g + 50 g = 75 g <= 80 g).
    dup_cheese_meal = _build_meal(
        by_id,
        [
            (CHICKEN, "protein", 200, False),
            (BREAD, "carb", 100, False),
            (CHEDDAR, "", 50, False),
        ],
        slot="dinner",
    )
    swapped_dup = swap_meal(
        dup_cheese_meal, "protein", by_id[CHEDDAR], food_details=by_id, meal_amount_limits=True,
    )
    total_cheddar = sum(f["grams"] for f in swapped_dup["foods"] if str(f["id"]) == CHEDDAR)
    assert total_cheddar <= MAX_CHEESE_GRAMS_PER_MEAL + 1e-6

    # Unbalanced replacement_portion also enforces duplicate total <= 80 g.
    unbal_portion = replacement_portion(
        dup_cheese_meal, "protein", by_id[CHEDDAR], meal_amount_limits=True,
    )
    assert unbal_portion["grams"] + 50 <= MAX_CHEESE_GRAMS_PER_MEAL + 1e-6

    # If the other row already uses the full cap (50 g raw onion), swapping another role to raw onion fails.
    full_onion_meal = _build_meal(
        by_id,
        [
            (CHICKEN, "protein", 150, False),
            (RICE, "carb", 150, False),
            (TOMATO, "vegetable_fat", 150, False),
            (RAW_ONION, "", 50, False),
        ],
        slot="lunch",
    )
    with pytest.raises(ValueError):
        swap_meal(
            full_onion_meal, "vegetable_fat", by_id[RAW_ONION],
            food_details=None, balanced=False, meal_amount_limits=True,
        )
    with pytest.raises(ValueError):
        swap_meal(
            full_onion_meal, "vegetable_fat", by_id[RAW_ONION],
            food_details=None, balanced=True, meal_amount_limits=True,
        )


# --- 5. Suggestions and cheaper plan ------------------------------------------


def _budget_and_swap_sources() -> list[dict]:
    base = [dict(row) for row in _combo_catalog_sources()]
    existing = {row["id"] for row in base}
    extras = [
        {
            "id": CHEDDAR, "name": "Cheddar cheese", "arabic_name": "جبن شيدر",
            "role": "breakfast_protein", "protein_g": 24.9, "carbohydrate_g": 1.3, "fat_g": 33.1, "energy_kcal": 403,
            "allergens": ["milk"],
        },
        {
            "id": FETA, "name": "Feta cheese", "arabic_name": "جبن فيتا",
            "role": "breakfast_protein", "protein_g": 14.2, "carbohydrate_g": 4.1, "fat_g": 21.3, "energy_kcal": 264,
            "allergens": ["milk"],
        },
        {
            "id": RAW_ONION, "name": "Raw onions", "arabic_name": "بصل طازج",
            "category": "Vegetable",
            "role": "vegetable_fat", "protein_g": 1.1, "carbohydrate_g": 9.3, "fat_g": 0.1, "energy_kcal": 40,
        },
        {
            "id": COOKED_OATS_WATER, "name": "Oatmeal, cooked with water", "arabic_name": "شوفان مطبوخ بالماء",
            "role": "carb", "protein_g": 2.5, "carbohydrate_g": 12.0, "fat_g": 1.5, "energy_kcal": 71,
        },
        {
            "id": SARDINES, "name": "Canned sardines", "arabic_name": "سردين معلب",
            "role": "main_protein", "protein_g": 24.6, "carbohydrate_g": 0.0, "fat_g": 11.5, "energy_kcal": 208,
            "allergens": ["fish"],
        },
    ]
    return base + [row for row in extras if row["id"] not in existing]


def test_suggestions_and_cheaper_plan_respect_maximums(program_store, tmp_path):
    sources = _budget_and_swap_sources()
    prices = {  # EGP per kg
        CHICKEN: 300.0,
        BOILED_EGGS: 200.0,
        BREAD: 100.0,
        RICE: 120.0,
        TOMATO: 80.0,
        CUCUMBER: 80.0,
        MILK: 40.0,
        NUTS: 200.0,
        BANANA: 40.0,
        CHEDDAR: 30.0,
        FETA: 30.0,
        RAW_ONION: 5.0,
        COOKED_OATS_WATER: 10.0,
        SARDINES: 200.0,
        OLIVE_OIL: 150.0,
    }
    store = _seed_combo_store(program_store, tmp_path, sources=sources, prices_by_id=prices)
    ledger = store.ledger
    by_id = {
        row["id"]: {
            **row,
            "nutrients": {
                "energy_kcal": float(row["energy_kcal"]),
                "protein_g": float(row["protein_g"]),
                "carbohydrate_g": float(row["carbohydrate_g"]),
                "fat_g": float(row["fat_g"]),
            },
        }
        for row in sources
    }
    breakfast_meal = _build_meal(
        by_id,
        [
            (MILK, "protein", 250, False),
            (BREAD, "carb", 200, False),
            (NUTS, "vegetable_fat", 20, False),
            (BANANA, "", 120, False),
            (BOILED_EGGS, "", 100, False),
        ],
        slot="breakfast",
    )
    training_lunch = _build_meal(
        by_id,
        [(SARDINES, "protein", 140, False), (BREAD, "carb", 150, False), (TOMATO, "vegetable_fat", 250, False)],
        slot="lunch",
    )
    rest_lunch = _build_meal(
        by_id,
        [(CHICKEN, "protein", 150, False), (RICE, "carb", 200, False), (TOMATO, "vegetable_fat", 200, False)],
        slot="lunch",
    )
    dinner_meal = _build_meal(
        by_id,
        [(BOILED_EGGS, "protein", 100, False), (BREAD, "carb", 150, False), (TOMATO, "vegetable_fat", 250, False)],
        slot="dinner",
    )
    training_variant = {
        "status": "ready",
        "meals": [breakfast_meal, training_lunch, dinner_meal],
        "totals": {
            k: sum(m["totals"][k] for m in (breakfast_meal, training_lunch, dinner_meal))
            for k in ("calories", "protein_g", "carbs_g", "fat_g")
        },
        "gap_note": None,
    }
    rest_variant = {
        "status": "ready",
        "meals": [copy.deepcopy(breakfast_meal), rest_lunch, copy.deepcopy(dinner_meal)],
        "totals": {
            k: sum(m["totals"][k] for m in (breakfast_meal, rest_lunch, dinner_meal))
            for k in ("calories", "protein_g", "carbs_g", "fat_g")
        },
        "gap_note": None,
    }
    active = _set_plan_variants(
        ledger, {"training_day": training_variant, "rest_day": rest_variant}
    )
    plan_id = active["id"]

    # Suggestions via food_swaps.candidates (staples + search).
    dinner_cands = food_swaps.candidates(
        store, ledger, SwapTarget(plan_id, "training_day", "dinner", "protein"), "cheddar",
    )
    offered = [opt for opt in [*dinner_cands["staples"], *dinner_cands["search"]] if opt["allowed"]]
    assert any(str(opt["food"]["id"]) in CHEESE_IDS for opt in offered)
    for opt in offered:
        cap = meal_amount_limit_grams(opt["food"])
        if cap is not None:
            assert opt["grams"] <= cap

    lunch_veg_cands = food_swaps.candidates(
        store, ledger, SwapTarget(plan_id, "training_day", "lunch", "vegetable_fat"), "onion",
    )
    offered = [opt for opt in [*lunch_veg_cands["staples"], *lunch_veg_cands["search"]] if opt["allowed"]]
    assert any(str(opt["food"]["id"]) in RAW_ONION_IDS for opt in offered)
    for opt in offered:
        cap = meal_amount_limit_grams(opt["food"])
        if cap is not None:
            assert opt["grams"] <= cap

    breakfast_carb_cands = food_swaps.candidates(
        store, ledger, SwapTarget(plan_id, "training_day", "breakfast", "carb"), "oatmeal",
    )
    offered = [opt for opt in [*breakfast_carb_cands["staples"], *breakfast_carb_cands["search"]] if opt["allowed"]]
    assert any(str(opt["food"]["id"]) in COOKED_OATS_IDS for opt in offered)
    for opt in offered:
        cap = meal_amount_limit_grams(opt["food"])
        if cap is not None:
            assert opt["grams"] <= cap

    # Cheaper plan via food_budget.budget_preview.
    preview = food_budget.budget_preview(ledger, store)
    assert preview["state"] == "ready"
    for day_type, day_variant in preview["payload"]["variants"].items():
        if day_variant.get("status") == "ready":
            _assert_meal_amount_limits_hold(day_variant)


# --- 6. Relaxed fallback keeps health rules -----------------------------------


def test_relaxed_fallback_builds_and_flags_while_keeping_health_rules():
    staples, by_id = _curated_by_id()
    rules = load_meal_combinations()

    # Construct a request where the only available protein for breakfast is a cheese
    # with portion_grams=100 (so no practical step fits <= 80 g).
    big_portion_cheddar = {**by_id[CHEDDAR], "portion_grams": 100.0, "portion_label": "block"}
    # Keep only big_portion_cheddar, bread, cucumber, chicken, rice, tomato so breakfast has no other choice.
    narrow_staples = [
        big_portion_cheddar,
        by_id[BREAD],
        by_id[CUCUMBER],
        by_id[CHICKEN],
        by_id[RICE],
        by_id[TOMATO],
    ]
    req = MealGenerationInput(
        targets=_targets(2000, 120),
        setup=_setup(3),
        training_day=False,
        staples=narrow_staples,
        rules=rules,
        animal_protein_rule=True,
        meal_amount_limits=True,
    )
    res = generate_meals(req)
    assert res["status"] == "ready"
    assert res.get("meal_amount_limits_relaxed") is True
    assert not res.get("animal_protein_relaxed")

    # Health rules (allergy + protein ceiling) are NEVER relaxed by the amount-limit fallback.
    allergy_req = replace(req, setup=_setup(3, allergies=["milk"]))
    allergy_res = generate_meals(allergy_req)
    assert allergy_res["status"] == "unavailable"

    ceiling_req = replace(req, protein_ceiling_g=20.0)
    ceiling_res = generate_meals(ceiling_req)
    assert ceiling_res["status"] == "unavailable"


# --- 7. Old pinned request, kill switch, and saved plans ----------------------


def test_old_pinned_request_and_kill_switch_match_pre_1195_exactly(monkeypatch):
    assert MEAL_GENERATION_CACHE_VERSION >= 10
    staples, _by_id = _curated_by_id()
    rules = load_meal_combinations()
    allowances = weekly_allowances(4, "male", ())
    day_limits = allowances["training_day"]
    targets = _targets(2600, 160)
    setup = _setup(4)

    # Old pinned request has meal_amount_limits=None -> identical to False.
    old_pinned = MealGenerationInput(
        targets=targets,
        setup=setup,
        training_day=True,
        staples=staples,
        swaps={"dinner": {"protein": CHEDDAR}},
        rules=rules,
        limits=day_limits,
        before_training_rules=True,
        animal_protein_rule=True,
    )
    explicit_off = replace(old_pinned, meal_amount_limits=False)
    assert generate_meals(old_pinned) == generate_meals(explicit_off)

    # Kill switch defaults on, turns off cleanly.
    monkeypatch.delenv("MEAL_AMOUNT_LIMITS_ENABLED", raising=False)
    assert meal_amount_limits_enabled() is True
    assert ledger_meal_amount_limits_enabled() is True

    monkeypatch.setenv("MEAL_AMOUNT_LIMITS_ENABLED", "0")
    assert meal_amount_limits_enabled() is False
    assert ledger_meal_amount_limits_enabled() is False

    class _StubLedger:
        ledger_id = "stub"

        def get_meal_setup(self):
            return setup

        def get_schedule_effective_on(self, _lid, _day):
            return {"weekdays": [0, 2, 4, 6]}

        def get_nutrition_budget(self):
            return {"weekly_budget_egp": None, "low_budget": False}

        def get_nutrition_profile(self):
            return {"gender": "male", "weight_kg": 80}

    monkeypatch.setattr("database.ledger.nutrition_meals.reviewed_staples", lambda _l: staples)
    req_off, _ = _variant_requests(_StubLedger(), targets, {})
    assert req_off["training_day"].meal_amount_limits is False

    monkeypatch.setenv("MEAL_AMOUNT_LIMITS_ENABLED", "1")
    req_on, _ = _variant_requests(_StubLedger(), targets, {})
    assert req_on["training_day"].meal_amount_limits is True

    fp_none = _meal_cache_fingerprint(
        targets, setup, True, "rev:1", rules_enabled=True, meal_amount_limits=None,
    )
    fp_false = _meal_cache_fingerprint(
        targets, setup, True, "rev:1", rules_enabled=True, meal_amount_limits=False,
    )
    fp_true = _meal_cache_fingerprint(
        targets, setup, True, "rev:1", rules_enabled=True, meal_amount_limits=True,
    )
    assert fp_true != fp_false
    assert fp_true != fp_none


def test_saved_older_plans_and_coach_plans_untouched(program_store, tmp_path):
    sources = _budget_and_swap_sources()
    store = _seed_combo_store(program_store, tmp_path, sources=sources)
    ledger = store.ledger
    by_id = {
        row["id"]: {
            **row,
            "nutrients": {
                "energy_kcal": float(row["energy_kcal"]),
                "protein_g": float(row["protein_g"]),
                "carbohydrate_g": float(row["carbohydrate_g"]),
                "fat_g": float(row["fat_g"]),
            },
        }
        for row in sources
    }
    # Plan saved with pre-#1195 amounts (200 g cheddar, 150 g raw onion, 300 g cooked oats)
    # in otherwise valid combinations is NOT marked as breaking rules.
    old_breakfast = _build_meal(
        by_id,
        [
            (MILK, "protein", 250, False),
            (COOKED_OATS_WATER, "carb", 300, False),
            (NUTS, "vegetable_fat", 20, False),
            (BANANA, "", 120, False),
            (BOILED_EGGS, "", 100, False),
        ],
        slot="breakfast",
    )
    old_training_lunch = _build_meal(
        by_id,
        [(SARDINES, "protein", 140, False), (BREAD, "carb", 100, False), (RAW_ONION, "vegetable_fat", 150, False)],
        slot="lunch",
    )
    old_rest_lunch = _build_meal(
        by_id,
        [(CHICKEN, "protein", 150, False), (RICE, "carb", 150, False), (TOMATO, "vegetable_fat", 150, False)],
        slot="lunch",
    )
    old_dinner = _build_meal(
        by_id,
        [(CHEDDAR, "protein", 200, False), (BREAD, "carb", 100, False), (TOMATO, "vegetable_fat", 100, False)],
        slot="dinner",
    )
    old_training_variant = {
        "status": "ready",
        "meals": [old_breakfast, old_training_lunch, old_dinner],
        "totals": {
            k: sum(m["totals"][k] for m in (old_breakfast, old_training_lunch, old_dinner))
            for k in ("calories", "protein_g", "carbs_g", "fat_g")
        },
        "gap_note": None,
    }
    old_rest_variant = {
        "status": "ready",
        "meals": [copy.deepcopy(old_breakfast), old_rest_lunch, copy.deepcopy(old_dinner)],
        "totals": {
            k: sum(m["totals"][k] for m in (old_breakfast, old_rest_lunch, old_dinner))
            for k in ("calories", "protein_g", "carbs_g", "fat_g")
        },
        "gap_note": None,
    }
    active_player = _set_plan_variants(
        ledger, {"training_day": old_training_variant, "rest_day": old_rest_variant}
    )
    assert nutrition.saved_meals_break_rules(ledger, active_player) is False

    # Coach-authored plan with 200 g cheddar, 150 g raw onion, 300 g cooked oats stays untouched.
    coach_payload = {
        "enabled": True,
        "variants": {"training_day": old_training_variant, "rest_day": old_rest_variant},
    }
    ledger.save_nutrition_plan(
        NutritionPlanVersion(
            goal="maintain",
            reason={},
            intensity="moderate",
            daily_activity="mostly_sitting",
            targets=_targets(2200, 140),
            author="Coach",
            provenance="coach",
            authority_assignment_id=1,
            meals=coach_payload,
        )
    )
    active_coach = ledger.get_active_nutrition_plan()
    saved_coach_meals = json.loads(active_coach["meals_json"])
    assert saved_coach_meals["variants"]["training_day"]["meals"][2]["foods"][0]["grams"] == 200
    assert saved_coach_meals["variants"]["training_day"]["meals"][1]["foods"][2]["grams"] == 150
    assert saved_coach_meals["variants"]["training_day"]["meals"][0]["foods"][1]["grams"] == 300
    assert nutrition.saved_meals_break_rules(ledger, active_coach) is False


# --- 8. Parametrized matrix: every plan that builds with switch off builds on -


@pytest.mark.parametrize(
    "kcal,meal_count,training_day,vegetarian",
    [
        (1500, 3, True, False),
        (1500, 3, False, True),
        (1500, 4, True, True),
        (1800, 3, False, False),
        (1800, 4, True, False),
        (1800, 5, False, True),
        (2200, 3, True, False),
        (2200, 4, False, False),
        (2200, 4, True, True),
        (2200, 5, True, False),
        (2700, 3, False, True),
        (2700, 4, True, False),
        (2700, 5, False, False),
        (2700, 5, True, True),
        (3200, 3, True, False),
        (3200, 4, False, True),
        (3200, 5, True, False),
        (3200, 5, False, True),
    ],
)
def test_every_plan_that_builds_with_switch_off_builds_with_switch_on(
    kcal: int, meal_count: int, training_day: bool, vegetarian: bool,
):
    staples = _load_curated_staples()
    rules = load_meal_combinations()
    allowances = weekly_allowances(4, "male", ())
    day_limits = allowances["training_day" if training_day else "rest_day"]
    setup = _setup(meal_count, vegetarian=vegetarian)
    targets = _targets(kcal)

    req_off = MealGenerationInput(
        targets=targets,
        setup=setup,
        training_day=training_day,
        staples=staples,
        rules=rules,
        limits=day_limits,
        before_training_rules=True,
        animal_protein_rule=True,
        meal_amount_limits=False,
    )
    res_off = generate_meals(req_off)
    if res_off.get("status") != "ready":
        return

    req_on = replace(req_off, meal_amount_limits=True)
    res_on = generate_meals(req_on)
    assert res_on["status"] == "ready"
    if not res_on.get("meal_amount_limits_relaxed"):
        _assert_meal_amount_limits_hold(res_on)
