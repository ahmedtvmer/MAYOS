"""Ticket #1191: animal protein in every main meal; eggs at breakfast."""

from __future__ import annotations

import copy
from datetime import date

import pytest

from agent import food_swap_chat
from core.meal_combinations import (
    ANIMAL_PROTEIN_GROUPS,
    DAIRY_GROUPS,
    EGG_GROUPS,
    MAIN_SLOTS,
    MEAT_POULTRY_FISH_GROUPS,
    animal_protein_slot_mode,
    before_training_max_cooking_fat_g,
    food_groups,
    load_meal_combinations,
    suggestion_fits_meal,
    validate_meal_combinations,
)
from core.meal_generator import (
    MAX_SIDE_EGG_GRAMS_PER_MEAL,
    MAX_SIDE_LEGUME_GRAMS_PER_MEAL,
    SIDE_EGG_STEP_GRAMS,
    MealGenerationInput,
    generate_meals,
)
from core.meal_limits import (
    MAX_WHOLE_EGGS_PER_DAY_LOWER,
    WHOLE_EGG_GRAMS,
    is_whole_egg,
    weekly_allowances,
)
from database.ledger.nutrition_meals import (
    MEAL_GENERATION_CACHE_VERSION,
    _meal_cache_fingerprint,
    _variant_requests,
    animal_protein_meals_enabled,
)
from service import food_budget, food_swaps, meal_rules, nutrition
from service.food_swaps import SwapCommand, SwapTarget, TodaySwapCommand
from tests.test_808_routing_swaps import (  # noqa: F401 - fixture used by name
    program_store,
)
from tests.test_1159_meal_rules import (
    CURATION_PATH,
    _load_curated_staples,
)
from tests.test_1159_swap_rules import (
    BOILED_EGGS,
    BREAD,
    CHICKEN,
    CUCUMBER,
    EGG_WHITES,
    FOUL,
    OLIVE_OIL,
    RICE,
    TAHINI,
    TOMATO,
    _combo_catalog_sources,
    _make_full_variant,
    _seed_combo_store,
    _set_plan_variants,
)

FRIED_EGG = "2707156"
SCRAMBLED_EGG = "172187"
BAKED_TILAPIA = "2706319"
LENTILS = "2707425"
WHITE_BEANS = "2707355"
FALAFEL = "172455"
COTTAGE_CHEESE = "173417"
FETA = "2705714"
YOGURT = "170886"
ALL_EGG_IDS = [BOILED_EGGS, SCRAMBLED_EGG, FRIED_EGG, EGG_WHITES]
LEGUME_GROUPS = frozenset({"lentils", "white_beans"})


def _setup(
    meal_count: int,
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


def _targets(calories: int, protein_g: int) -> dict:
    fat_g = round(calories * 0.25 / 9)
    carbs_g = max(40, round((calories - 4 * protein_g - 9 * fat_g) / 4))
    return {"calories": calories, "protein_g": protein_g, "carbs_g": carbs_g, "fat_g": fat_g}


def _meal_groups(rules: dict, meal: dict) -> set[str]:
    groups: set[str] = set()
    for food in meal["foods"]:
        groups.update(food_groups(rules, food))
    return groups


def _assert_no_allergens(variant: dict, staples_by_id: dict[str, dict], allergies: list[str]) -> None:
    restricted = set(allergies)
    if not restricted:
        return
    for meal in variant["meals"]:
        for food in meal["foods"]:
            food_allergens = set(staples_by_id[str(food["id"])].get("allergens") or ())
            assert not (food_allergens & restricted), (food["id"], food_allergens, restricted)


def _extended_sources() -> list[dict]:
    base = [dict(row) for row in _combo_catalog_sources()]
    for row in base:
        if row["id"] in (BOILED_EGGS, EGG_WHITES):
            row.setdefault("allergens", ["eggs"])
        elif row["id"] == "2705385":  # Whole milk
            row.setdefault("allergens", ["milk"])
    existing_ids = {row["id"] for row in base}
    extras = [
        {
            "id": LENTILS, "name": "Cooked lentils", "arabic_name": "عدس مطبوخ",
            "role": "main_protein", "protein_g": 9.0, "carbohydrate_g": 20.0, "fat_g": 0.4, "energy_kcal": 116,
        },
        {
            "id": WHITE_BEANS, "name": "Cooked white beans", "arabic_name": "فاصوليا بيضاء",
            "role": "main_protein", "protein_g": 9.7, "carbohydrate_g": 25.0, "fat_g": 0.4, "energy_kcal": 139,
        },
        {
            "id": FALAFEL, "name": "Falafel", "arabic_name": "طعمية",
            "role": "breakfast_protein", "protein_g": 13.3, "carbohydrate_g": 31.8, "fat_g": 17.8, "energy_kcal": 333,
        },
        {
            "id": COTTAGE_CHEESE, "name": "Cottage cheese", "arabic_name": "جبنة قريش",
            "role": "breakfast_protein", "protein_g": 11.1, "carbohydrate_g": 3.4, "fat_g": 4.3, "energy_kcal": 98,
            "allergens": ["milk"],
        },
        {
            "id": FETA, "name": "Feta cheese", "arabic_name": "جبنة فيتا",
            "role": "breakfast_protein", "protein_g": 14.2, "carbohydrate_g": 4.1, "fat_g": 21.3, "energy_kcal": 264,
            "allergens": ["milk"],
        },
        {
            "id": YOGURT, "name": "Plain yogurt", "arabic_name": "زبادي",
            "role": "breakfast_protein", "protein_g": 3.5, "carbohydrate_g": 4.7, "fat_g": 3.3, "energy_kcal": 61,
            "allergens": ["milk"],
        },
        {
            "id": BAKED_TILAPIA, "name": "Baked tilapia", "arabic_name": "بلطي مشوي",
            "role": "main_protein", "protein_g": 26.2, "carbohydrate_g": 0.0, "fat_g": 2.7, "energy_kcal": 128,
            "allergens": ["fish"],
        },
    ]
    return base + [row for row in extras if row["id"] not in existing_ids]


def _make_meal_from(sources: list[dict], slot: str, items: list[tuple[str, str, float]]) -> dict:
    by_id = {row["id"]: row for row in sources}
    foods = []
    totals = {"calories": 0.0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0}
    for fid, role, grams in items:
        row = by_id[fid]
        per100 = {
            "energy_kcal": float(row["energy_kcal"]),
            "protein_g": float(row["protein_g"]),
            "carbohydrate_g": float(row["carbohydrate_g"]),
            "fat_g": float(row["fat_g"]),
        }
        foods.append({
            "id": fid,
            "name": row["name"],
            "arabic_name": row.get("arabic_name"),
            "portion_label": row.get("portion_label"),
            "portion_grams": row.get("portion_grams"),
            "role": role,
            "swapped": False,
            "grams": float(grams),
            "nutrients_per_100g": per100,
        })
        totals["calories"] += per100["energy_kcal"] * grams / 100.0
        totals["protein_g"] += per100["protein_g"] * grams / 100.0
        totals["carbs_g"] += per100["carbohydrate_g"] * grams / 100.0
        totals["fat_g"] += per100["fat_g"] * grams / 100.0
    return {
        "slot": slot,
        "targets": dict(totals),
        "foods": foods,
        "totals": totals,
        "target_deviation": {"calories": 0.0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0},
    }


# --- 1. Data & validator ------------------------------------------------------


def test_data_flags_and_validator_refuses_chicken_at_breakfast():
    rules = load_meal_combinations()
    assert validate_meal_combinations(copy.deepcopy(rules), CURATION_PATH)

    by_id = {c["id"]: c for c in rules["combinations"]}
    before_ids = {
        "1_foul_bread_tahini",
        "2_foul_bread_oil",
        "4_cottage_feta_bread_veg",
        "5_cheddar_mozzarella_bread_veg",
        "7_falafel_bread_salad_tahini",
        "8_oats_milk_banana_nuts",
        "9_oats_yogurt_fruit_nuts",
        "10_cottage_feta_bread_halawa",
        "26_lentils_carb_salad",
        "27_white_beans_rice_salad",
    }
    for cid in before_ids:
        assert by_id[cid].get("before_animal_rule") is True

    # Validator rejects chicken at breakfast.
    bad_breakfast = copy.deepcopy(rules)
    bad_breakfast["combinations"].append({
        "id": "99_chicken_breakfast",
        "slots": ["breakfast"],
        "parts": [
            {"groups": ["chicken"], "role": "protein"},
            {"groups": ["bread"], "role": "carb"},
            {"groups": ["tomato"], "role": "vegetable_fat"},
        ],
    })
    with pytest.raises(ValueError, match="must not contain meat, chicken, or fish"):
        validate_meal_combinations(bad_breakfast, CURATION_PATH)

    # Validator rejects non-boolean flags and conflicting flags.
    bad_flag = copy.deepcopy(rules)
    bad_flag["combinations"][0]["animal_rule_only"] = "yes"
    with pytest.raises(ValueError, match="animal_rule_only"):
        validate_meal_combinations(bad_flag, CURATION_PATH)

    both_flags = copy.deepcopy(rules)
    both_flags["combinations"][0]["animal_rule_only"] = True
    both_flags["combinations"][0]["before_animal_rule"] = True
    with pytest.raises(ValueError, match="cannot set both"):
        validate_meal_combinations(both_flags, CURATION_PATH)


# --- 2. Full target / layout / training grid (normal & vegetarian) ------------


@pytest.mark.parametrize("vegetarian", [False, True])
@pytest.mark.parametrize("meal_count", [3, 4, 5])
@pytest.mark.parametrize("training_time", ["morning", "evening"])
@pytest.mark.parametrize("training_day", [True, False])
@pytest.mark.parametrize("cal_prot", [(1800, 90), (2200, 150), (2700, 108), (3200, 190)])
def test_grid_every_main_meal_has_animal_protein_and_breakfast_has_eggs(
    vegetarian, meal_count, training_time, training_day, cal_prot,
):
    rules = load_meal_combinations()
    staples = _load_curated_staples()
    allowances = weekly_allowances(4, "male", ())
    day_limits = allowances["training_day" if training_day else "rest_day"]
    cal, prot = cal_prot
    setup = _setup(meal_count, training_time, vegetarian=vegetarian)
    res = generate_meals(MealGenerationInput(
        targets=_targets(cal, prot),
        setup=setup,
        training_day=training_day,
        staples=staples,
        rules=rules,
        limits=day_limits,
        before_training_rules=True,
        animal_protein_rule=True,
    ))
    assert res["status"] == "ready", (vegetarian, meal_count, training_time, training_day, cal_prot, res)
    assert not res.get("animal_protein_relaxed")

    for meal in res["meals"]:
        slot = meal["slot"]
        groups = _meal_groups(rules, meal)
        if slot == "breakfast":
            assert groups & EGG_GROUPS, (slot, meal["foods"])
            assert not (groups & MEAT_POULTRY_FISH_GROUPS), (slot, meal["foods"])
        if slot in MAIN_SLOTS:
            assert groups & ANIMAL_PROTEIN_GROUPS, (slot, meal["foods"])
        # Side egg & legume portion rules.
        for food in meal["foods"]:
            if (food.get("role") or "") == "":
                if is_whole_egg(food):
                    grams = float(food["grams"])
                    assert WHOLE_EGG_GRAMS <= grams <= MAX_SIDE_EGG_GRAMS_PER_MEAL
                    assert grams % SIDE_EGG_STEP_GRAMS == 0
                if food_groups(rules, food) & LEGUME_GROUPS:
                    assert float(food["grams"]) <= MAX_SIDE_LEGUME_GRAMS_PER_MEAL + 1e-6


def test_vegetarian_combos_36_37_available_when_before_training_off(monkeypatch):
    rules = load_meal_combinations()
    staples = _load_curated_staples()
    allowances = weekly_allowances(4, "male", ())
    setup = _setup(3, "afternoon", vegetarian=True)
    res = generate_meals(MealGenerationInput(
        targets=_targets(2200, 150),
        setup=setup,
        training_day=True,
        staples=staples,
        rules=rules,
        limits=allowances["training_day"],
        before_training_rules=False,
        animal_protein_rule=True,
    ))
    assert res["status"] == "ready"
    lunch = next(m for m in res["meals"] if m["slot"] == "lunch")
    assert _meal_groups(rules, lunch) & ANIMAL_PROTEIN_GROUPS

    monkeypatch.setenv("BEFORE_TRAINING_MEALS_ENABLED", "0")
    monkeypatch.setenv("ANIMAL_PROTEIN_MEALS_ENABLED", "1")
    assert meal_rules.vegetarian_combos_allowed(setup) is True


# --- 3. Restrictions & fallback -----------------------------------------------


@pytest.mark.parametrize(
    "case_name,allergies,dislikes,vegetarian,expected_bf_mode,expected_lunch_mode",
    [
        ("egg_allergy", ["eggs"], [], False, "dairy", "animal"),
        ("egg_dislike", [], ALL_EGG_IDS, False, "dairy", "animal"),
        ("milk_allergy", ["milk"], [], False, "eggs", "animal"),
        ("egg_and_milk_allergy", ["eggs", "milk"], [], False, "plant_fallback", "animal"),
        ("vegetarian_egg_allergy", ["eggs"], [], True, "dairy", "animal"),
    ],
)
def test_restrictions_fallback_builds_wherever_today_builds(
    case_name, allergies, dislikes, vegetarian, expected_bf_mode, expected_lunch_mode,
):
    rules = load_meal_combinations()
    staples = _load_curated_staples()
    staples_by_id = {str(s["id"]): s for s in staples}
    allowances = weekly_allowances(4, "male", ())
    setup = _setup(
        3, "evening", vegetarian=vegetarian, allergies=allergies, dislikes=dislikes,
    )
    assert animal_protein_slot_mode(
        rules, "breakfast", staples, setup["restrictions"], enabled=True,
    ) == expected_bf_mode
    assert animal_protein_slot_mode(
        rules, "lunch", staples, setup["restrictions"], enabled=True,
    ) == expected_lunch_mode

    for cal, prot in ((1800, 90), (2200, 150)):
        targets = _targets(cal, prot)
        old_res = generate_meals(MealGenerationInput(
            targets=targets, setup=setup, training_day=False, staples=staples,
            rules=rules, limits=allowances["rest_day"],
            before_training_rules=True, animal_protein_rule=False,
        ))
        new_res = generate_meals(MealGenerationInput(
            targets=targets, setup=setup, training_day=False, staples=staples,
            rules=rules, limits=allowances["rest_day"],
            before_training_rules=True, animal_protein_rule=True,
        ))
        if old_res["status"] == "ready":
            assert new_res["status"] == "ready", (case_name, cal, prot, new_res)
            _assert_no_allergens(new_res, staples_by_id, allergies)
            bf = next(m for m in new_res["meals"] if m["slot"] == "breakfast")
            bf_groups = _meal_groups(rules, bf)
            assert not (bf_groups & MEAT_POULTRY_FISH_GROUPS)
            if expected_bf_mode == "eggs":
                assert bf_groups & EGG_GROUPS
            elif expected_bf_mode == "dairy":
                assert bf_groups & DAIRY_GROUPS
                assert not (bf_groups & EGG_GROUPS)
            for slot in ("lunch", "dinner"):
                meal = next(m for m in new_res["meals"] if m["slot"] == slot)
                if expected_lunch_mode == "animal":
                    assert _meal_groups(rules, meal) & ANIMAL_PROTEIN_GROUPS


def test_curated_staples_helper_splits_semicolon_allergens():
    """#1191 P1: multi-allergen rows in food_allergens.csv use ';' (e.g. scrambled eggs: eggs;milk)."""
    staples_by_id = {str(s["id"]): s for s in _load_curated_staples()}
    assert set(staples_by_id[SCRAMBLED_EGG]["allergens"]) >= {"eggs", "milk"}


@pytest.mark.parametrize("meal_count", [3, 4, 5])
@pytest.mark.parametrize("training_day", [True, False])
@pytest.mark.parametrize("animal_rule", [True, False])
def test_eggs_and_milk_allergy_morning_training_falls_back_in_before_training_slot(
    meal_count, training_day, animal_rule,
):
    """#1191 P1: eggs+milk allergy + morning training builds cleanly with no allergens."""
    rules = load_meal_combinations()
    staples = _load_curated_staples()
    staples_by_id = {str(s["id"]): s for s in staples}
    allowances = weekly_allowances(4, "male", ())
    day_limits = allowances["training_day" if training_day else "rest_day"]
    setup = _setup(meal_count, "morning", allergies=["eggs", "milk"])
    res = generate_meals(MealGenerationInput(
        targets=_targets(2200, 150),
        setup=setup,
        training_day=training_day,
        staples=staples,
        rules=rules,
        limits=day_limits,
        before_training_rules=True,
        animal_protein_rule=animal_rule,
    ))
    assert res["status"] == "ready", (meal_count, training_day, animal_rule, res)
    _assert_no_allergens(res, staples_by_id, ["eggs", "milk"])
    if training_day:
        bf = next(m for m in res["meals"] if m["slot"] == "breakfast")
        max_fat = before_training_max_cooking_fat_g(rules)
        for food in bf["foods"]:
            if food_groups(rules, food) & {"oil", "ghee"}:
                assert float(food["grams"]) <= max_fat + 1e-6


def test_eggs_and_milk_allergy_morning_training_saved_plan_and_suggestions_agree(
    program_store, tmp_path,
):
    boiled_fava = "173798"
    sources = _extended_sources() + [{
        "id": boiled_fava, "name": "Boiled fava beans", "arabic_name": "فول مسلوق",
        "role": "breakfast_protein", "protein_g": 7.6, "carbohydrate_g": 19.7, "fat_g": 0.4, "energy_kcal": 110,
    }]
    store = _seed_combo_store(program_store, tmp_path, sources=sources, weekdays=[0, 2, 4])
    ledger = store.ledger
    setup = _setup(3, "morning", allergies=["eggs", "milk"])
    with ledger.ledger_transaction(immediate=True):
        ledger.save_meal_setup(setup)

    bf_foul = _make_meal_from(sources, "breakfast", [(FOUL, "protein", 200), (BREAD, "carb", 100), (TAHINI, "vegetable_fat", 15)])
    lunch_ch = _make_meal_from(sources, "lunch", [(CHICKEN, "protein", 180), (RICE, "carb", 200), (TOMATO, "vegetable_fat", 150)])
    dinner_fish = _make_meal_from(sources, "dinner", [(BAKED_TILAPIA, "protein", 180), (RICE, "carb", 200), (CUCUMBER, "vegetable_fat", 150)])
    variant = _make_full_variant([bf_foul, lunch_ch, dinner_fish])
    active = _set_plan_variants(ledger, {"training_day": variant, "rest_day": copy.deepcopy(variant)})

    assert nutrition.saved_meals_break_rules(ledger, active) is False
    assert meal_rules.before_training_kind_for(setup, "training_day", "breakfast", ledger=ledger) is None
    cands = food_swaps.candidates(
        store, ledger, SwapTarget(active["id"], "training_day", "breakfast", "protein"), "",
    )
    suggested = {opt["food"]["id"] for opt in cands["staples"]}
    assert boiled_fava in suggested
    assert FALAFEL not in suggested  # fried food is never suggested (#1247)


def test_whole_day_relaxation_sets_animal_protein_relaxed():
    """When daily limits prevent building the whole day with the rule, relax as today and flag it."""
    rules = load_meal_combinations()
    staples = _load_curated_staples()
    staples_by_id = {str(s["id"]): s for s in staples}
    # Vegetarian + milk allergy + diabetes (max 1 whole egg/day):
    # breakfast needs eggs, lunch only has whole-egg veg combos (36, 52, 54) -> 2 eggs > 1 egg limit.
    # Whole-day relaxation falls back to today's plant meals and sets animal_protein_relaxed=True.
    setup = _setup(3, "evening", vegetarian=True, allergies=["milk"], health_conditions=["diabetes"])
    allowances = weekly_allowances(4, "male", ["diabetes"])
    targets = _targets(2200, 110)

    old_res = generate_meals(MealGenerationInput(
        targets=targets, setup=setup, training_day=False, staples=staples,
        rules=rules, limits=allowances["rest_day"],
        before_training_rules=True, animal_protein_rule=False,
    ))
    new_res = generate_meals(MealGenerationInput(
        targets=targets, setup=setup, training_day=False, staples=staples,
        rules=rules, limits=allowances["rest_day"],
        before_training_rules=True, animal_protein_rule=True,
    ))
    if old_res["status"] == "ready":
        assert new_res["status"] == "ready"
        assert new_res.get("animal_protein_relaxed") is True
        _assert_no_allergens(new_res, staples_by_id, ["milk"])
        whole_egg_g = sum(
            float(f["grams"])
            for m in new_res["meals"]
            for f in m["foods"]
            if is_whole_egg(f)
        )
        assert whole_egg_g <= MAX_WHOLE_EGGS_PER_DAY_LOWER * WHOLE_EGG_GRAMS + 1e-6


# --- 4. Diabetes egg limit & doctor's protein ceiling -------------------------


@pytest.mark.parametrize("meal_count", [3, 4, 5])
def test_diabetes_keeps_whole_eggs_at_most_one_per_day(meal_count):
    rules = load_meal_combinations()
    staples = _load_curated_staples()
    setup = _setup(meal_count, "evening", health_conditions=["diabetes"])
    allowances = weekly_allowances(4, "male", ["diabetes"])
    res = generate_meals(MealGenerationInput(
        targets=_targets(2200, 150),
        setup=setup,
        training_day=False,
        staples=staples,
        rules=rules,
        limits=allowances["rest_day"],
        before_training_rules=True,
        animal_protein_rule=True,
    ))
    assert res["status"] == "ready"
    whole_egg_g = sum(
        float(f["grams"])
        for m in res["meals"]
        for f in m["foods"]
        if is_whole_egg(f)
    )
    assert whole_egg_g <= MAX_WHOLE_EGGS_PER_DAY_LOWER * WHOLE_EGG_GRAMS + 1e-6
    bf = next(m for m in res["meals"] if m["slot"] == "breakfast")
    assert _meal_groups(rules, bf) & EGG_GROUPS


@pytest.mark.parametrize("ceiling", [60.0, 80.0])
@pytest.mark.parametrize("meal_count", [3, 4, 5])
def test_doctors_protein_number_60_and_80_never_passed(ceiling, meal_count):
    rules = load_meal_combinations()
    staples = _load_curated_staples()
    setup = _setup(meal_count, "evening")
    allowances = weekly_allowances(4, "male", ())
    res = generate_meals(MealGenerationInput(
        targets=_targets(1800, int(ceiling)),
        setup=setup,
        training_day=False,
        staples=staples,
        rules=rules,
        limits=allowances["rest_day"],
        protein_ceiling_g=ceiling,
        before_training_rules=True,
        animal_protein_rule=True,
    ))
    assert res["status"] == "ready"
    assert res["totals"]["protein_g"] <= ceiling + 1e-6


# --- 5. Swap paths (app, chat, cheaper plan) & suggestions --------------------


def test_all_swap_paths_refuse_removing_last_animal_protein_or_breakfast_eggs(
    program_store, tmp_path,
):
    sources = _extended_sources()
    # Make plant foods and cheese super cheap so budget_preview / cheapest suggestions
    # would eagerly pick them if the rule weren't enforced.
    prices = {
        CHICKEN: 220.0,
        BAKED_TILAPIA: 220.0,
        BOILED_EGGS: 200.0,
        COTTAGE_CHEESE: 10.0,
        FETA: 15.0,
        FOUL: 10.0,
        FALAFEL: 10.0,
        LENTILS: 10.0,
        WHITE_BEANS: 10.0,
        RICE: 30.0,
        BREAD: 20.0,
        TOMATO: 15.0,
        CUCUMBER: 15.0,
        TAHINI: 60.0,
        OLIVE_OIL: 100.0,
    }
    store = _seed_combo_store(
        program_store, tmp_path, sources=sources, weekdays=[0, 2, 4], prices_by_id=prices,
    )
    ledger = store.ledger
    with ledger.ledger_transaction(immediate=True):
        ledger.save_meal_setup(_setup(3, "evening"))

    bf = _make_meal_from(sources, "breakfast", [(BOILED_EGGS, "protein", 150), (BREAD, "carb", 100), (TOMATO, "vegetable_fat", 100)])
    lunch = _make_meal_from(sources, "lunch", [(CHICKEN, "protein", 180), (RICE, "carb", 200), (TOMATO, "vegetable_fat", 150)])
    dinner = _make_meal_from(sources, "dinner", [(BAKED_TILAPIA, "protein", 180), (RICE, "carb", 200), (CUCUMBER, "vegetable_fat", 150)])
    variant = _make_full_variant([bf, lunch, dinner])
    active = _set_plan_variants(ledger, {"training_day": variant, "rest_day": copy.deepcopy(variant)})

    # 1. App swap (permanent): refuses removing breakfast eggs or lunch's last animal protein.
    with pytest.raises(ValueError, match="Choose eggs"):
        food_swaps.make_swap(
            ledger,
            SwapCommand(SwapTarget(active["id"], "training_day", "breakfast", "protein"), FOUL),
        )
    with pytest.raises(ValueError, match="Choose eggs"):
        food_swaps.make_swap(
            ledger,
            SwapCommand(SwapTarget(active["id"], "training_day", "breakfast", "protein"), COTTAGE_CHEESE),
        )
    with pytest.raises(ValueError, match="Choose eggs"):
        food_swaps.make_swap(
            ledger,
            SwapCommand(SwapTarget(active["id"], "training_day", "breakfast", "protein"), CHICKEN),
        )
    with pytest.raises(ValueError, match="meat, chicken, fish, eggs, or dairy"):
        food_swaps.make_swap(
            ledger,
            SwapCommand(SwapTarget(active["id"], "training_day", "lunch", "protein"), LENTILS),
        )

    # 2. App today swap: also refuses.
    today = date.today()
    day_type = nutrition.day_type_for_day(ledger, today)
    with pytest.raises(ValueError, match="Choose eggs"):
        food_swaps.make_today_swap(
            ledger,
            TodaySwapCommand(SwapTarget(active["id"], day_type, "breakfast", "protein"), FOUL, today),
            today,
        )
    with pytest.raises(ValueError, match="meat, chicken, fish, eggs, or dairy"):
        food_swaps.make_today_swap(
            ledger,
            TodaySwapCommand(SwapTarget(active["id"], day_type, "lunch", "protein"), LENTILS, today),
            today,
        )

    # 3. App swap candidates: staples exclude foul/cottage cheese at breakfast and lentils at lunch;
    #    search marks them allowed=False.
    bf_cands = food_swaps.candidates(
        store, ledger, SwapTarget(active["id"], "training_day", "breakfast", "protein"), "foul",
    )
    assert FOUL not in {opt["food"]["id"] for opt in bf_cands["staples"]}
    assert COTTAGE_CHEESE not in {opt["food"]["id"] for opt in bf_cands["staples"]}
    foul_search = next((opt for opt in bf_cands["search"] if opt["food"]["id"] == FOUL), None)
    assert foul_search is not None and foul_search["allowed"] is False

    lunch_cands = food_swaps.candidates(
        store, ledger, SwapTarget(active["id"], "training_day", "lunch", "protein"), "lentils",
    )
    assert LENTILS not in {opt["food"]["id"] for opt in lunch_cands["staples"]}
    lentils_search = next((opt for opt in lunch_cands["search"] if opt["food"]["id"] == LENTILS), None)
    assert lentils_search is not None and lentils_search["allowed"] is False

    # 4. Chat swaps (preview & apply): refuse removing breakfast eggs or lunch animal protein.
    chat_bf = food_swaps.preview_chat_swaps(
        ledger, store, [{"slot": "breakfast", "role": "protein", "food_id": FOUL}],
    )
    assert chat_bf["state"] == "invalid"
    chat_bf_apply = food_swaps.apply_chat_swaps(
        ledger, store, active["id"], [{"slot": "breakfast", "role": "protein", "food_id": COTTAGE_CHEESE}],
    )
    assert chat_bf_apply["state"] == "invalid"
    chat_lunch = food_swaps.preview_chat_swaps(
        ledger, store, [{"slot": "lunch", "role": "protein", "food_id": LENTILS}],
    )
    assert chat_lunch["state"] == "invalid"

    # Chat suggestions & budget_relax_options also exclude them.
    chat_bf_alts = food_swaps.cheapest_allowed_for_part(
        ledger, store, bf, "protein", BOILED_EGGS, ledger.get_meal_setup()["restrictions"], limit=10,
    )
    assert not ({a["id"] for a in chat_bf_alts} & {FOUL, COTTAGE_CHEESE, FALAFEL, CHICKEN})
    chat_lunch_alts = food_swaps.cheapest_allowed_for_part(
        ledger, store, lunch, "protein", CHICKEN, ledger.get_meal_setup()["restrictions"], limit=10,
    )
    assert not ({a["id"] for a in chat_lunch_alts} & {LENTILS, WHITE_BEANS, FOUL})

    # 5. Cheaper plan: never removes breakfast eggs or lunch/dinner animal protein.
    rules = load_meal_combinations()
    preview = food_budget.budget_preview(ledger, store)
    if preview["state"] == "ready":
        for dt, var in preview["payload"]["variants"].items():
            for meal in var["meals"]:
                groups = _meal_groups(rules, meal)
                if meal["slot"] == "breakfast":
                    assert groups & EGG_GROUPS, (dt, meal)
                    assert not (groups & MEAT_POULTRY_FISH_GROUPS), (dt, meal)
                if meal["slot"] in MAIN_SLOTS:
                    assert groups & ANIMAL_PROTEIN_GROUPS, (dt, meal)

    # 6. Valid animal-protein swap (chicken -> baked tilapia at lunch) is still allowed!
    ok = food_swaps.make_swap(
        ledger,
        SwapCommand(SwapTarget(active["id"], "training_day", "lunch", "protein"), BAKED_TILAPIA),
    )
    assert ok["plan_version_id"] is not None


def test_pre_rule_saved_meal_still_allows_carb_and_veg_suggestions_but_refuses_plant_protein():
    """#1191 P2: on a saved meal lacking eggs/animal protein, bread/veg suggestions still work."""
    rules = load_meal_combinations()
    other_bread = next(fid for fid in rules["groups"]["bread"] if fid != BREAD)

    old_bf = {
        "slot": "breakfast",
        "foods": [
            {"id": FALAFEL, "role": "protein"},
            {"id": BREAD, "role": "carb"},
            {"id": TOMATO, "role": "vegetable_fat"},
        ],
    }
    assert suggestion_fits_meal(rules, old_bf, "carb", other_bread, animal_mode="eggs") is True
    assert suggestion_fits_meal(rules, old_bf, "vegetable_fat", CUCUMBER, animal_mode="eggs") is True
    assert suggestion_fits_meal(rules, old_bf, "protein", FOUL, animal_mode="eggs") is False
    assert suggestion_fits_meal(rules, old_bf, "protein", BOILED_EGGS, animal_mode="eggs") is True

    old_lunch = {
        "slot": "lunch",
        "foods": [
            {"id": LENTILS, "role": "protein"},
            {"id": RICE, "role": "carb"},
            {"id": TOMATO, "role": "vegetable_fat"},
        ],
    }
    assert suggestion_fits_meal(rules, old_lunch, "vegetable_fat", CUCUMBER, animal_mode="animal") is True
    assert suggestion_fits_meal(rules, old_lunch, "protein", WHITE_BEANS, animal_mode="animal") is False
    assert suggestion_fits_meal(rules, old_lunch, "protein", CHICKEN, animal_mode="animal") is True


def test_explicit_swap_allows_ungrouped_personal_food_while_suggestions_exclude_it(
    program_store, tmp_path,
):
    """#1191 P2: Player's own explicit ungrouped food stays allowed (#1185); plant groups refused."""
    personal_id = "9900191"
    sources = [
        *_extended_sources(),
        {
            "id": personal_id, "name": "Homemade turkey patty", "arabic_name": "",
            "category": "Poultry Products", "role": "",
            "protein_g": 24.0, "carbohydrate_g": 2.0, "fat_g": 7.0, "energy_kcal": 170,
            "portion_label": "patty", "portion_grams": 100,
        },
    ]
    store = _seed_combo_store(program_store, tmp_path, sources=sources, weekdays=[0, 2, 4])
    ledger = store.ledger
    with ledger.ledger_transaction(immediate=True):
        ledger.save_meal_setup(_setup(3, "evening"))

    bf = _make_meal_from(sources, "breakfast", [(BOILED_EGGS, "protein", 150), (BREAD, "carb", 100), (TOMATO, "vegetable_fat", 100)])
    lunch = _make_meal_from(sources, "lunch", [(CHICKEN, "protein", 180), (RICE, "carb", 200), (TOMATO, "vegetable_fat", 150)])
    dinner = _make_meal_from(sources, "dinner", [(BAKED_TILAPIA, "protein", 180), (RICE, "carb", 200), (CUCUMBER, "vegetable_fat", 150)])
    variant = _make_full_variant([bf, lunch, dinner])
    active = _set_plan_variants(ledger, {"training_day": variant, "rest_day": copy.deepcopy(variant)})

    # Automatic suggestions never offer ungrouped foods.
    rules = load_meal_combinations()
    assert suggestion_fits_meal(rules, lunch, "protein", personal_id, animal_mode="animal") is False

    # Explicit app search marks the ungrouped food allowed=True.
    search_cands = food_swaps.candidates(
        store, ledger, SwapTarget(active["id"], "training_day", "lunch", "protein"), "turkey patty",
    )
    patty_opt = next((opt for opt in search_cands["search"] if opt["food"]["id"] == personal_id), None)
    assert patty_opt is not None and patty_opt["allowed"] is True

    # Explicit chat swap allows the Player's ungrouped personal food.
    chat_ok = food_swaps.preview_chat_swaps(
        ledger, store, [{"slot": "lunch", "role": "protein", "food_id": personal_id}],
    )
    assert chat_ok["state"] == "ready"

    # Explicit app swap also allows it.
    app_ok = food_swaps.make_swap(
        ledger,
        SwapCommand(SwapTarget(active["id"], "training_day", "lunch", "protein"), personal_id),
    )
    assert app_ok["plan_version_id"] is not None


def test_animal_rule_swap_error_has_actionable_english_and_arabic_in_chat(
    program_store, tmp_path,
):
    """#1191 P2: swap refusal is localized in Arabic and English and names what to choose."""
    en_bf = meal_rules.animal_rule_swap_error("breakfast", "eggs", "en")
    ar_bf = meal_rules.animal_rule_swap_error("breakfast", "eggs", "ar")
    assert "eggs" in en_bf.lower()
    assert "بيض" in ar_bf

    en_dairy = meal_rules.animal_rule_swap_error("breakfast", "dairy", "en")
    ar_dairy = meal_rules.animal_rule_swap_error("breakfast", "dairy", "ar")
    assert "milk" in en_dairy.lower() and "cheese" in en_dairy.lower()
    assert "لبن" in ar_dairy and "جبنة" in ar_dairy

    en_lunch = meal_rules.animal_rule_swap_error("lunch", "animal", "en")
    ar_lunch = meal_rules.animal_rule_swap_error("lunch", "animal", "ar")
    assert all(word in en_lunch.lower() for word in ("meat", "chicken", "fish", "eggs", "dairy"))
    assert all(word in ar_lunch for word in ("لحمة", "فراخ", "سمك", "بيض", "ألبان"))

    sources = _extended_sources()
    store = _seed_combo_store(program_store, tmp_path, sources=sources, weekdays=[0, 2, 4])
    ledger = store.ledger
    with ledger.ledger_transaction(immediate=True):
        ledger.save_meal_setup(_setup(3, "evening"))
    bf = _make_meal_from(sources, "breakfast", [(BOILED_EGGS, "protein", 150), (BREAD, "carb", 100), (TOMATO, "vegetable_fat", 100)])
    lunch = _make_meal_from(sources, "lunch", [(CHICKEN, "protein", 180), (RICE, "carb", 200), (TOMATO, "vegetable_fat", 150)])
    dinner = _make_meal_from(sources, "dinner", [(BAKED_TILAPIA, "protein", 180), (RICE, "carb", 200), (CUCUMBER, "vegetable_fat", 150)])
    variant = _make_full_variant([bf, lunch, dinner])
    _set_plan_variants(ledger, {"training_day": variant, "rest_day": copy.deepcopy(variant)})

    preview = food_swaps.preview_chat_swaps(
        ledger, store, [{"slot": "breakfast", "role": "protein", "food_id": FOUL}],
    )
    assert preview["state"] == "invalid"
    assert preview["reason"] == "animal_rule"
    assert "بيض" in food_swap_chat._plan_state_text(preview["state"], "ar", ledger=ledger, preview=preview)["response_content"]
    assert "Choose eggs" in food_swap_chat._plan_state_text(preview["state"], "en", ledger=ledger, preview=preview)["response_content"]


# --- 6. Saved plans (saved_meals_break_rules) ---------------------------------


def test_saved_meals_break_rules_flags_egg_free_breakfast_and_plant_only_lunch(
    program_store, tmp_path,
):
    sources = _extended_sources()
    store = _seed_combo_store(program_store, tmp_path, sources=sources, weekdays=[0, 2, 4])
    ledger = store.ledger
    with ledger.ledger_transaction(immediate=True):
        ledger.save_meal_setup(_setup(3, "evening"))

    # Old plan with foul-only breakfast (no eggs) -> saved_meals_break_rules is True.
    bf_foul = _make_meal_from(sources, "breakfast", [(FOUL, "protein", 200), (BREAD, "carb", 100), (TAHINI, "vegetable_fat", 15)])
    lunch_ch = _make_meal_from(sources, "lunch", [(CHICKEN, "protein", 180), (RICE, "carb", 200), (TOMATO, "vegetable_fat", 150)])
    dinner_cheese = _make_meal_from(sources, "dinner", [(COTTAGE_CHEESE, "protein", 180), (BREAD, "carb", 100), (CUCUMBER, "vegetable_fat", 150)])
    v_old_bf = _make_full_variant([bf_foul, lunch_ch, dinner_cheese])
    active = _set_plan_variants(ledger, {"training_day": v_old_bf, "rest_day": copy.deepcopy(v_old_bf)})
    assert nutrition.saved_meals_break_rules(ledger, active) is True

    # Plan with eggs at breakfast, chicken at lunch, and cheese at dinner -> valid!
    bf_eggs = _make_meal_from(sources, "breakfast", [(BOILED_EGGS, "protein", 150), (BREAD, "carb", 100), (TOMATO, "vegetable_fat", 100)])
    v_good = _make_full_variant([bf_eggs, lunch_ch, dinner_cheese])
    active_good = _set_plan_variants(ledger, {"training_day": v_good, "rest_day": copy.deepcopy(v_good)})
    assert nutrition.saved_meals_break_rules(ledger, active_good) is False

    # Plan with lentil-only lunch -> saved_meals_break_rules is True.
    lunch_lentils = _make_meal_from(sources, "lunch", [(LENTILS, "protein", 200), (RICE, "carb", 200), (TOMATO, "vegetable_fat", 150)])
    v_old_lunch = _make_full_variant([bf_eggs, lunch_lentils, dinner_cheese])
    active_lentils = _set_plan_variants(ledger, {"training_day": v_old_lunch, "rest_day": copy.deepcopy(v_old_lunch)})
    assert nutrition.saved_meals_break_rules(ledger, active_lentils) is True

    # Egg-allergic Player with dairy-only breakfast -> valid (fallback is dairy)!
    with ledger.ledger_transaction(immediate=True):
        ledger.save_meal_setup(_setup(3, "evening", allergies=["eggs"]))
    bf_dairy = _make_meal_from(sources, "breakfast", [(COTTAGE_CHEESE, "protein", 180), (BREAD, "carb", 100), (CUCUMBER, "vegetable_fat", 150)])
    v_dairy = _make_full_variant([bf_dairy, lunch_ch, dinner_cheese])
    active_dairy = _set_plan_variants(ledger, {"training_day": v_dairy, "rest_day": copy.deepcopy(v_dairy)})
    assert nutrition.saved_meals_break_rules(ledger, active_dairy) is False


# --- 7. Kill switch & exact pre-#1191 compatibility ---------------------------


def test_switch_off_and_field_false_match_today_exactly(monkeypatch):
    assert MEAL_GENERATION_CACHE_VERSION >= 9
    rules = load_meal_combinations()
    rules_without_new = copy.deepcopy(rules)
    rules_without_new["combinations"] = [
        {k: v for k, v in c.items() if k != "before_animal_rule"}
        for c in rules_without_new["combinations"]
        if not c.get("animal_rule_only")
    ]
    staples = _load_curated_staples()
    allowances = weekly_allowances(4, "male", ())
    targets = _targets(2200, 150)

    for vegetarian in (False, True):
        for training_day in (True, False):
            setup = _setup(4, "evening", vegetarian=vegetarian)
            day_limits = allowances["training_day" if training_day else "rest_day"]
            res_today = generate_meals(MealGenerationInput(
                targets=targets, setup=setup, training_day=training_day, staples=staples,
                rules=rules_without_new, limits=day_limits, before_training_rules=True,
                animal_protein_rule=None,
            ))
            res_none = generate_meals(MealGenerationInput(
                targets=targets, setup=setup, training_day=training_day, staples=staples,
                rules=rules, limits=day_limits, before_training_rules=True,
                animal_protein_rule=None,
            ))
            res_false = generate_meals(MealGenerationInput(
                targets=targets, setup=setup, training_day=training_day, staples=staples,
                rules=rules, limits=day_limits, before_training_rules=True,
                animal_protein_rule=False,
            ))
            assert res_none == res_today
            assert res_false == res_today

    monkeypatch.delenv("ANIMAL_PROTEIN_MEALS_ENABLED", raising=False)
    assert animal_protein_meals_enabled() is True
    monkeypatch.setenv("ANIMAL_PROTEIN_MEALS_ENABLED", "0")
    assert animal_protein_meals_enabled() is False

    setup = _setup(4, "evening")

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
    assert req_off["training_day"].animal_protein_rule is False

    monkeypatch.setenv("ANIMAL_PROTEIN_MEALS_ENABLED", "1")
    req_on, _ = _variant_requests(_StubLedger(), targets, {})
    assert req_on["training_day"].animal_protein_rule is True

    fp_none = _meal_cache_fingerprint(
        targets, setup, True, "rev:1", rules_enabled=True, before_training_rules=True, animal_protein_rule=None,
    )
    fp_false = _meal_cache_fingerprint(
        targets, setup, True, "rev:1", rules_enabled=True, before_training_rules=True, animal_protein_rule=False,
    )
    fp_true = _meal_cache_fingerprint(
        targets, setup, True, "rev:1", rules_enabled=True, before_training_rules=True, animal_protein_rule=True,
    )
    assert fp_true != fp_false
    assert fp_true != fp_none
