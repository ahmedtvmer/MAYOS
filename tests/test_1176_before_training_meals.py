"""Ticket #1176 part A: before-training meal rules, targets, vegetarian lunches, swaps, and kill switch."""

from __future__ import annotations

import copy
import json

import pytest

from core.meal_combinations import (
    before_training_max_cooking_fat_g,
    food_allowed_before_training,
    food_groups,
    load_meal_combinations,
    meal_matches_combination,
    slot_allowed_for_combination,
    suggestion_fits_meal,
    validate_meal_combinations,
)
from core.meal_generator import (
    TARGET_KEYS,
    MealGenerationInput,
    generate_meals,
    slot_targets,
)
from core.meal_limits import (
    MAX_WHOLE_EGGS_PER_DAY,
    MAX_WHOLE_EGGS_PER_DAY_LOWER,
    WHOLE_EGG_GRAMS,
    is_whole_egg,
    weekly_allowances,
)
from core.meal_search import fit_error
from core.meal_setup import TrainingMealWindow, training_meal_window
from database.ledger.nutrition_meals import (
    MEAL_GENERATION_CACHE_VERSION,
    _meal_cache_fingerprint,
    _variant_requests,
    before_training_meals_enabled,
)
from service import food_budget, food_swaps, nutrition
from service.food_swaps import SwapCommand, SwapTarget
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
FRIED_TILAPIA = "2706322"
BAKED_TILAPIA = "2706319"
LENTILS = "2707425"
WHITE_BEANS = "2707355"
FALAFEL = "172455"
DATES = "168191"
POTATO = "170114"
COTTAGE_CHEESE = "173417"


def _setup(meal_count: int, training_time: str, *, vegetarian: bool = False,
           allergies: list[str] | None = None, dislikes: list[str] | None = None,
           health_conditions: list[str] | None = None) -> dict:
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


def _meal_signature(variant: dict) -> list[tuple[str, tuple[tuple[str, float], ...]]]:
    return [
        (meal["slot"], tuple((str(f["id"]), round(float(f["grams"]), 2)) for f in meal["foods"]))
        for meal in variant["meals"]
    ]


# --- 0. Real data file loads and has no never_together violation --------------


def test_real_data_file_loads_and_no_combination_has_never_together_pair():
    rules = load_meal_combinations()
    assert validate_meal_combinations(copy.deepcopy(rules), CURATION_PATH)
    forbidden = {
        (str(left), str(right))
        for left, right in rules["never_together"]
    } | {
        (str(right), str(left))
        for left, right in rules["never_together"]
    }
    for combo in rules["combinations"]:
        combo_groups = {
            str(g)
            for part in (*(combo.get("parts") or ()), *(combo.get("extra") or ()))
            for g in (part.get("groups") or ())
        }
        for left, right in forbidden:
            assert not (left in combo_groups and right in combo_groups), (combo["id"], left, right)

    by_id = {combo["id"]: combo for combo in rules["combinations"]}
    assert "extra" not in by_id["37_cottage_cheese_potato_salad"]
    assert by_id["38_fruit_before_training"]["before_training_only"] is True
    assert "onion" in rules["before_training"]["excluded_groups"]


# --- 1. Pure slot function: 3 training times x 3, 4, 5 meals x both day types -


@pytest.mark.parametrize(
    ("training_time", "meal_count", "expected_training"),
    [
        ("morning", 3, TrainingMealWindow("breakfast", "light", "lunch")),
        ("morning", 4, TrainingMealWindow("breakfast", "light", "lunch")),
        ("morning", 5, TrainingMealWindow("breakfast", "light", "morning_snack")),
        ("afternoon", 3, TrainingMealWindow("lunch", "main", "dinner")),
        ("afternoon", 4, TrainingMealWindow("lunch", "main", "afternoon_snack")),
        ("afternoon", 5, TrainingMealWindow("lunch", "main", "afternoon_snack")),
        ("evening", 3, TrainingMealWindow(None, None, "dinner")),
        ("evening", 4, TrainingMealWindow("afternoon_snack", "snack", "dinner")),
        ("evening", 5, TrainingMealWindow("afternoon_snack", "snack", "dinner")),
    ],
)
def test_training_meal_window_matrix(training_time, meal_count, expected_training):
    setup = _setup(meal_count, training_time)
    assert training_meal_window(setup, True) == expected_training
    assert training_meal_window(setup, "training_day") == expected_training
    assert training_meal_window(setup, False) == TrainingMealWindow(None, None, None)
    assert training_meal_window(setup, "rest_day") == TrainingMealWindow(None, None, None)


# --- 2. Targets split for main, light, snack, and after-training slot ---------


def test_slot_targets_light_breakfast_main_and_after_training():
    targets = _targets(2200, 150)

    # Morning (light breakfast): ~70% of normal meal kcal, mostly carbs, exact day sum.
    for meal_count in (3, 4, 5):
        req = MealGenerationInput(
            targets=targets,
            setup=_setup(meal_count, "morning"),
            training_day=True,
            staples=[],
            before_training_rules=True,
        )
        shares = slot_targets(req, targets)
        bf = shares["breakfast"]
        assert bf["calories"] == pytest.approx(0.7 * targets["calories"] / meal_count)
        bf_macro_cal = 4 * bf["protein_g"] + 4 * bf["carbs_g"] + 9 * bf["fat_g"]
        assert 4 * bf["carbs_g"] > 0.55 * bf_macro_cal
        for key in TARGET_KEYS:
            assert sum(s[key] for s in shares.values()) == pytest.approx(targets[key])
        after_slot = training_meal_window(req.setup, True).after_slot
        other_non_after = [s for s in shares if s not in ("breakfast", after_slot)]
        assert shares[after_slot]["carbs_g"] > shares[other_non_after[0]]["carbs_g"]
        assert shares[after_slot]["protein_g"] > 0

    # Afternoon (main lunch): higher carbs and less fat than day average.
    req_aft = MealGenerationInput(
        targets=targets,
        setup=_setup(4, "afternoon"),
        training_day=True,
        staples=[],
        before_training_rules=True,
    )
    shares_aft = slot_targets(req_aft, targets)
    assert shares_aft["lunch"]["carbs_g"] > targets["carbs_g"] / 4
    assert shares_aft["lunch"]["fat_g"] < targets["fat_g"] / 4
    assert shares_aft["afternoon_snack"]["carbs_g"] > targets["carbs_g"] / 4

    # Evening with 4 meals: lunch is normal; afternoon_snack and dinner have higher carbs.
    req_eve4 = MealGenerationInput(
        targets=targets,
        setup=_setup(4, "evening"),
        training_day=True,
        staples=[],
        before_training_rules=True,
    )
    shares_eve4 = slot_targets(req_eve4, targets)
    assert shares_eve4["lunch"]["carbs_g"] == pytest.approx(shares_eve4["breakfast"]["carbs_g"])
    assert shares_eve4["afternoon_snack"]["carbs_g"] > shares_eve4["lunch"]["carbs_g"]
    assert shares_eve4["dinner"]["carbs_g"] > shares_eve4["lunch"]["carbs_g"]


# --- 3. Training days differ by training time; rest days are identical --------


@pytest.mark.parametrize("meal_count", [3, 4, 5])
def test_training_days_differ_by_training_time_and_rest_days_match(meal_count):
    rules = load_meal_combinations()
    staples = _load_curated_staples()
    allowances = weekly_allowances(4, "male", ())
    targets = _targets(2200, 150)

    train_sigs = {}
    rest_sigs = {}
    for training_time in ("morning", "afternoon", "evening"):
        setup = _setup(meal_count, training_time)
        t_res = generate_meals(MealGenerationInput(
            targets=targets, setup=setup, training_day=True, staples=staples,
            rules=rules, limits=allowances["training_day"], before_training_rules=True,
        ))
        r_res = generate_meals(MealGenerationInput(
            targets=targets, setup=setup, training_day=False, staples=staples,
            rules=rules, limits=allowances["rest_day"], before_training_rules=True,
        ))
        assert t_res["status"] == "ready"
        assert r_res["status"] == "ready"
        train_sigs[training_time] = _meal_signature(t_res)
        rest_sigs[training_time] = _meal_signature(r_res)

    # Rest days are identical across all three training times.
    assert rest_sigs["morning"] == rest_sigs["afternoon"] == rest_sigs["evening"]

    # Training days differ: morning vs afternoon vs evening on 4 & 5 meals;
    # morning vs both afternoon and evening on 3 meals.
    assert train_sigs["morning"] != train_sigs["afternoon"]
    assert train_sigs["morning"] != train_sigs["evening"]
    if meal_count in (4, 5):
        assert train_sigs["afternoon"] != train_sigs["evening"]


# --- 4. Real-data grid: food rules, cooking fat cap, and tolerances -----------


@pytest.mark.parametrize(("calories", "protein_g"), [(1600, 110), (2400, 160), (3200, 190)])
@pytest.mark.parametrize("training_time", ["morning", "afternoon", "evening"])
@pytest.mark.parametrize("meal_count", [3, 4, 5])
@pytest.mark.parametrize("vegetarian", [False, True])
def test_real_data_grid_before_training_rules_and_tolerances(
    calories, protein_g, training_time, meal_count, vegetarian,
):
    rules = load_meal_combinations()
    staples = _load_curated_staples()
    allowances = weekly_allowances(4, "male", ())
    targets = _targets(calories, protein_g)
    setup = _setup(meal_count, training_time, vegetarian=vegetarian)
    bt = rules["before_training"]
    cooking_fat_ids = {
        str(fid) for g in ("oil", "ghee") for fid in rules["groups"][g]
    }
    max_fat_g = before_training_max_cooking_fat_g(rules)
    assert max_fat_g == 5.0

    res_old = generate_meals(MealGenerationInput(
        targets=targets, setup=setup, training_day=True, staples=staples,
        rules=rules, limits=allowances["training_day"], before_training_rules=None,
    ))
    res_new = generate_meals(MealGenerationInput(
        targets=targets, setup=setup, training_day=True, staples=staples,
        rules=rules, limits=allowances["training_day"], before_training_rules=True,
    ))
    assert res_new["status"] == "ready", (calories, protein_g, training_time, meal_count, vegetarian, res_new)

    window = training_meal_window(setup, True)
    for meal in res_new["meals"]:
        assert meal_matches_combination(rules, meal["slot"], meal["foods"], vegetarian=vegetarian)
        if window.before_slot == meal["slot"] and window.before_kind is not None:
            fat_g = sum(
                float(food["grams"])
                for food in meal["foods"]
                if str(food["id"]) in cooking_fat_ids
            )
            assert fat_g <= max_fat_g + 1e-6, (meal["slot"], fat_g, meal["foods"])
            for food in meal["foods"]:
                assert food_allowed_before_training(rules, food, window.before_kind), (
                    window, food["id"], food["name"],
                )
                fg = food_groups(rules, food)
                if window.before_kind in ("main", "light"):
                    assert not (fg & set(bt["excluded_groups"]))
                    assert str(food["id"]) not in set(bt["excluded_foods"])
                elif window.before_kind == "snack":
                    assert fg <= set(bt["snack_allowed_groups"])
                    assert not (fg & set(bt["snack_excluded_groups"]))

    target_tuple = tuple(targets[k] for k in TARGET_KEYS)
    if res_old["status"] == "ready":
        old_gap, _ = fit_error(tuple(res_old["totals"][k] for k in TARGET_KEYS), target_tuple)
        new_gap, _ = fit_error(tuple(res_new["totals"][k] for k in TARGET_KEYS), target_tuple)
        if old_gap == 0.0:
            assert new_gap <= 0.01, (
                calories, protein_g, training_time, meal_count, vegetarian, new_gap, res_new["totals"], targets,
            )


# --- 4b. Allergy & restriction readiness matrix at 2,200 kcal -----------------


@pytest.mark.parametrize(
    "allergies",
    [
        [],
        ["milk"],
        ["eggs"],
        ["milk", "eggs"],
        ["wheat_gluten"],
        ["tree_nuts", "peanuts"],
        ["fish", "shellfish"],
        ["sesame"],
    ],
)
@pytest.mark.parametrize("vegetarian", [False, True])
def test_restrictions_matrix_ready_whenever_old_plan_is_ready(allergies, vegetarian):
    rules = load_meal_combinations()
    staples = _load_curated_staples()
    staples_by_id = {str(s["id"]): s for s in staples}
    restricted = set(allergies)
    allowances = weekly_allowances(4, "male", ())
    targets = _targets(2200, 150)

    for training_time in ("morning", "afternoon", "evening"):
        for meal_count in (3, 4, 5):
            setup = _setup(meal_count, training_time, vegetarian=vegetarian, allergies=allergies)
            res_old = generate_meals(MealGenerationInput(
                targets=targets, setup=setup, training_day=True, staples=staples,
                rules=rules, limits=allowances["training_day"], before_training_rules=None,
            ))
            if res_old["status"] != "ready":
                continue
            res_new = generate_meals(MealGenerationInput(
                targets=targets, setup=setup, training_day=True, staples=staples,
                rules=rules, limits=allowances["training_day"], before_training_rules=True,
            ))
            assert res_new["status"] == "ready", (
                allergies, vegetarian, training_time, meal_count, res_new,
            )
            for meal in res_new["meals"]:
                for food in meal["foods"]:
                    food_allergens = set(staples_by_id[str(food["id"])].get("allergens") or ())
                    assert not (food_allergens & restricted), (food["id"], food_allergens, restricted)


# --- 4c. Milk allergy evening fruit-only snack only in before-training slot ---


def test_milk_allergy_evening_4_and_5_meals_fruit_only_before_training_and_not_elsewhere():
    rules = load_meal_combinations()
    staples = _load_curated_staples()
    staples_by_id = {str(s["id"]): s for s in staples}
    allowances = weekly_allowances(4, "male", ())
    targets = _targets(2200, 150)
    fruit_groups = {"banana", "dates", "fruit_other"}

    def _assert_no_milk(res):
        for meal in res["meals"]:
            for food in meal["foods"]:
                assert "milk" not in (staples_by_id[str(food["id"])].get("allergens") or ()), food["id"]

    # Milk allergy + evening + 4 meals: ready, afternoon_snack is fruit-only.
    setup_4 = _setup(4, "evening", allergies=["milk"])
    res_4 = generate_meals(MealGenerationInput(
        targets=targets, setup=setup_4, training_day=True, staples=staples,
        rules=rules, limits=allowances["training_day"], before_training_rules=True,
    ))
    assert res_4["status"] == "ready"
    _assert_no_milk(res_4)
    aft_snack = next(m for m in res_4["meals"] if m["slot"] == "afternoon_snack")
    assert len(aft_snack["foods"]) == 1
    assert food_groups(rules, aft_snack["foods"][0]) <= fruit_groups
    assert meal_matches_combination(rules, "afternoon_snack", aft_snack["foods"])

    # Milk allergy + evening + 5 meals: morning_snack is NOT plain fruit-only.
    setup_5 = _setup(5, "evening", allergies=["milk"])
    res_5 = generate_meals(MealGenerationInput(
        targets=targets, setup=setup_5, training_day=True, staples=staples,
        rules=rules, limits=allowances["training_day"], before_training_rules=True,
    ))
    assert res_5["status"] == "ready"
    _assert_no_milk(res_5)
    morn_snack = next(m for m in res_5["meals"] if m["slot"] == "morning_snack")
    assert not (
        len(morn_snack["foods"]) == 1 and food_groups(rules, morn_snack["foods"][0]) <= fruit_groups
    ), morn_snack["foods"]

    # Milk allergy + rest day (4 and 5 meals): no plain-fruit snack appears.
    for meal_count in (4, 5):
        rest_res = generate_meals(MealGenerationInput(
            targets=targets, setup=_setup(meal_count, "evening", allergies=["milk"]),
            training_day=False, staples=staples,
            rules=rules, limits=allowances["rest_day"], before_training_rules=True,
        ))
        assert rest_res["status"] == "ready"
        _assert_no_milk(rest_res)
        for meal in rest_res["meals"]:
            if meal["slot"].endswith("_snack"):
                assert not (
                    len(meal["foods"]) == 1 and food_groups(rules, meal["foods"][0]) <= fruit_groups
                ), (meal_count, meal["slot"], meal["foods"])

    # Without milk allergy, yogurt or milk with fruit is preferred over plain fruit.
    res_no_allergy = generate_meals(MealGenerationInput(
        targets=targets, setup=_setup(4, "evening"),
        training_day=True, staples=staples,
        rules=rules, limits=allowances["training_day"], before_training_rules=True,
    ))
    assert res_no_allergy["status"] == "ready"
    aft_no_allergy = next(m for m in res_no_allergy["meals"] if m["slot"] == "afternoon_snack")
    assert any(f["role"] == "protein" for f in aft_no_allergy["foods"]), aft_no_allergy["foods"]

    # Suggestions on a fruit-only snack: before_training_kind="snack" matches 38_fruit_before_training;
    # with kind=None that combination is excluded, so the lighter pre-rules check (#1159) applies.
    fruit_only_snack = {"slot": "afternoon_snack", "foods": [{"id": DATES, "role": "carb"}]}
    assert suggestion_fits_meal(rules, fruit_only_snack, "carb", "173944", before_training_kind="snack") is True
    # With no before-training kind, the fruit-only snack matches no combination, so the lighter check
    # (#1159) applies and allows one snack fruit for another.
    assert suggestion_fits_meal(rules, fruit_only_snack, "carb", "173944", before_training_kind=None) is True

    # A complete ordinary snack (yogurt with fruit) stays valid for a fruit swap with kind=None,
    # while a non-snack carb (white rice) is refused for the fruit-only snack under both kinds.
    yogurt_id = rules["groups"]["yogurt"][0]
    ordinary_snack = {
        "slot": "afternoon_snack",
        "foods": [{"id": yogurt_id, "role": "protein"}, {"id": DATES, "role": "carb"}],
    }
    assert suggestion_fits_meal(rules, ordinary_snack, "carb", "173944", before_training_kind=None) is True
    assert suggestion_fits_meal(rules, fruit_only_snack, "carb", RICE, before_training_kind=None) is False
    assert suggestion_fits_meal(rules, fruit_only_snack, "carb", RICE, before_training_kind="snack") is False


# --- 5. Vegetarian afternoon lunch + lunch-only vegetarian combos -------------


def test_vegetarian_afternoon_training_gets_approved_lunch_and_non_veg_excludes_veg_only():
    rules = load_meal_combinations()
    staples = _load_curated_staples()
    allowances = weekly_allowances(4, "male", ())
    targets = _targets(2200, 140)

    # slot_allowed_for_combination: lunch allows ["lunch"], dinner does not.
    assert slot_allowed_for_combination("lunch", ["lunch"]) is True
    assert slot_allowed_for_combination("dinner", ["lunch"]) is False
    assert slot_allowed_for_combination("breakfast", ["lunch"]) is False

    # Vegetarian who trains in the afternoon gets a lunch (boiled/scrambled eggs or cottage cheese + potato + salad).
    veg_setup = _setup(4, "afternoon", vegetarian=True)
    res = generate_meals(MealGenerationInput(
        targets=targets, setup=veg_setup, training_day=True, staples=staples,
        rules=rules, limits=allowances["training_day"], before_training_rules=True,
    ))
    assert res["status"] == "ready"
    lunch = next(m for m in res["meals"] if m["slot"] == "lunch")
    lunch_ids = {str(f["id"]) for f in lunch["foods"]}
    lunch_groups = {g for f in lunch["foods"] for g in food_groups(rules, f)}
    assert "potato" in lunch_groups
    assert lunch_groups & {"boiled_eggs", "eggs_cooked", "cottage_cheese"}
    assert FRIED_EGG not in lunch_ids
    assert not (lunch_groups & {"foul", "falafel", "lentils", "white_beans"})

    # Non-vegetarian never gets vegetarian_only lunch combos via suggestion_fits_meal.
    non_veg_lunch = {
        "slot": "lunch",
        "foods": [
            {"id": CHICKEN, "role": "protein"},
            {"id": POTATO, "role": "carb"},
            {"id": TOMATO, "role": "vegetable_fat"},
        ],
    }
    assert suggestion_fits_meal(rules, non_veg_lunch, "protein", COTTAGE_CHEESE, vegetarian=False) is False
    assert suggestion_fits_meal(rules, non_veg_lunch, "protein", COTTAGE_CHEESE, vegetarian=True) is True


def test_suggestion_fits_meal_refuses_boiled_eggs_at_lunch_unless_vegetarian_is_true():
    rules = load_meal_combinations()
    normal_lunch = {
        "slot": "lunch",
        "foods": [
            {"id": CHICKEN, "role": "protein"},
            {"id": POTATO, "role": "carb"},
            {"id": TOMATO, "role": "vegetable_fat"},
        ],
    }
    assert suggestion_fits_meal(rules, normal_lunch, "protein", BOILED_EGGS) is False
    assert suggestion_fits_meal(rules, normal_lunch, "protein", BOILED_EGGS, vegetarian=None) is False
    assert suggestion_fits_meal(rules, normal_lunch, "protein", BOILED_EGGS, vegetarian=False) is False
    assert suggestion_fits_meal(rules, normal_lunch, "protein", BOILED_EGGS, vegetarian=True) is True

    from service import meal_rules

    assert meal_rules.vegetarian_combos_allowed(None) is False


# --- 6. Doctor protein ceiling and egg limits still hold ----------------------


@pytest.mark.parametrize("training_time", ["morning", "afternoon", "evening"])
def test_protein_ceiling_and_egg_limits_hold_with_before_training_rules(training_time):
    rules = load_meal_combinations()
    staples = _load_curated_staples()
    targets = _targets(2000, 65)

    # Doctor protein ceiling (kidney/liver): never exceeded.
    allowances = weekly_allowances(4, "male", ())
    res_cap = generate_meals(MealGenerationInput(
        targets=targets,
        setup=_setup(4, training_time, vegetarian=False),
        training_day=True,
        staples=staples,
        rules=rules,
        limits=allowances["training_day"],
        protein_ceiling_g=65.0,
        before_training_rules=True,
    ))
    assert res_cap["status"] == "ready"
    assert res_cap["totals"]["protein_g"] <= 65.0 + 1e-6

    # Normal egg limit (4 whole eggs/day) and diabetes egg limit (1 whole egg/day).
    for conditions, max_eggs in (((), MAX_WHOLE_EGGS_PER_DAY), (("diabetes",), MAX_WHOLE_EGGS_PER_DAY_LOWER)):
        cond_allowances = weekly_allowances(4, "male", conditions)
        res_veg = generate_meals(MealGenerationInput(
            targets=_targets(2000, 120),
            setup=_setup(4, training_time, vegetarian=True, health_conditions=list(conditions)),
            training_day=True,
            staples=staples,
            rules=rules,
            limits=cond_allowances["training_day"],
            before_training_rules=True,
        ))
        assert res_veg["status"] == "ready"
        whole_egg_g = sum(
            float(f["grams"])
            for meal in res_veg["meals"]
            for f in meal["foods"]
            if is_whole_egg(f)
        )
        assert whole_egg_g <= max_eggs * WHOLE_EGG_GRAMS + 1e-6


# --- 7. Unavailable reason when no approved meal fits before-training slot ----


def test_unavailable_before_training_reason_never_breaks_rule():
    rules = load_meal_combinations()
    staples = _load_curated_staples()
    allowances = weekly_allowances(4, "male", ())

    # Dislike every non-bean/non-fried breakfast protein so only foul and falafel remain.
    # Under #1191, when Player restrictions leave no combination in the before-training slot,
    # that slot falls back to its normal foods (still keeping the before-training cooking-fat cap).
    non_bean_bf_proteins = {
        str(fid)
        for g in ("boiled_eggs", "eggs_cooked", "egg_whites", "cottage_cheese",
                  "feta", "cheddar_mozzarella", "milk", "yogurt")
        for fid in rules["groups"][g]
    }
    setup = _setup(3, "morning", dislikes=sorted(non_bean_bf_proteins))
    res_old = generate_meals(MealGenerationInput(
        targets=_targets(2200, 150),
        setup=setup,
        training_day=True,
        staples=staples,
        rules=rules,
        limits=allowances["training_day"],
        before_training_rules=None,
    ))
    assert res_old["status"] == "ready"
    res = generate_meals(MealGenerationInput(
        targets=_targets(2200, 150),
        setup=setup,
        training_day=True,
        staples=staples,
        rules=rules,
        limits=allowances["training_day"],
        before_training_rules=True,
    ))
    assert res["status"] == "ready"
    bf = next(m for m in res["meals"] if m["slot"] == "breakfast")
    assert all(str(f["id"]) not in non_bean_bf_proteins for f in bf["foods"])
    for f in bf["foods"]:
        if food_groups(rules, f) & {"oil", "ghee"}:
            assert float(f["grams"]) <= before_training_max_cooking_fat_g(rules) + 1e-6


# --- 8. Swap suggestions (app + chat) and cheaper plan follow rules -----------


def _extended_sources():
    return [
        *_combo_catalog_sources(),
        {
            "id": FRIED_EGG, "name": "Fried egg, no added fat", "arabic_name": "بيض مقلي",
            "role": "breakfast_protein", "protein_g": 13.6, "carbohydrate_g": 0.8, "fat_g": 14.8, "energy_kcal": 196,
            "portion_label": "egg", "portion_grams": 50,
        },
        {
            "id": FRIED_TILAPIA, "name": "Fried tilapia", "arabic_name": "بلطي مقلي",
            "role": "main_protein", "protein_g": 23.0, "carbohydrate_g": 4.0, "fat_g": 12.0, "energy_kcal": 220,
        },
        {
            "id": BAKED_TILAPIA, "name": "Baked tilapia", "arabic_name": "بلطي مشوي",
            "role": "main_protein", "protein_g": 26.0, "carbohydrate_g": 0.0, "fat_g": 2.7, "energy_kcal": 128,
        },
        {
            "id": LENTILS, "name": "Cooked lentils", "arabic_name": "عدس مطبوخ",
            "role": "main_protein", "protein_g": 9.0, "carbohydrate_g": 20.1, "fat_g": 0.4, "energy_kcal": 116,
        },
        {
            "id": WHITE_BEANS, "name": "Cooked white beans", "arabic_name": "فاصوليا بيضاء",
            "role": "main_protein", "protein_g": 9.7, "carbohydrate_g": 25.1, "fat_g": 0.4, "energy_kcal": 139,
        },
        {
            "id": FALAFEL, "name": "Falafel", "arabic_name": "فلافل",
            "role": "breakfast_protein", "protein_g": 13.3, "carbohydrate_g": 31.8, "fat_g": 17.8, "energy_kcal": 333,
        },
        {
            "id": DATES, "name": "Medjool dates", "arabic_name": "تمر",
            "role": "snack_carb", "protein_g": 1.8, "carbohydrate_g": 75.0, "fat_g": 0.2, "energy_kcal": 277,
        },
    ]


def _make_meal_from(sources, slot, foods):
    by_id = {row["id"]: row for row in sources}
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
        "targets": dict(totals),
        "foods": meal_foods,
        "totals": totals,
        "target_deviation": {"calories": 0.0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0},
    }


def test_app_chat_suggestions_and_cheaper_plan_respect_before_training_but_player_pick_allowed(
    program_store, tmp_path,
):
    sources = _extended_sources()
    # Make lentils, white beans, fried tilapia, foul, and fried egg super cheap so
    # cheaper-plan and cheapest-suggestion logic would pick them if not filtered!
    prices = {
        CHICKEN: 200.0,
        BAKED_TILAPIA: 200.0,
        BOILED_EGGS: 180.0,
        LENTILS: 10.0,
        WHITE_BEANS: 10.0,
        FRIED_TILAPIA: 10.0,
        FOUL: 10.0,
        FALAFEL: 10.0,
        FRIED_EGG: 10.0,
        RICE: 30.0,
        BREAD: 20.0,
        TOMATO: 15.0,
        CUCUMBER: 15.0,
        TAHINI: 60.0,
        OLIVE_OIL: 100.0,
    }
    store = _seed_combo_store(program_store, tmp_path, sources=sources, weekdays=[0, 2, 4], prices_by_id=prices)
    ledger = store.ledger
    # Afternoon training -> lunch is the before-training "main" slot.
    with ledger.ledger_transaction(immediate=True):
        ledger.save_meal_setup(_setup(3, "afternoon"))

    bf = _make_meal_from(sources, "breakfast", [(BOILED_EGGS, "protein", 150), (BREAD, "carb", 100), (TOMATO, "vegetable_fat", 100)])
    lunch = _make_meal_from(sources, "lunch", [(BAKED_TILAPIA, "protein", 200), (RICE, "carb", 200), (TOMATO, "vegetable_fat", 150)])
    dinner = _make_meal_from(sources, "dinner", [(CHICKEN, "protein", 200), (RICE, "carb", 200), (CUCUMBER, "vegetable_fat", 150)])
    variant = _make_full_variant([bf, lunch, dinner])
    active = _set_plan_variants(ledger, {"training_day": variant, "rest_day": copy.deepcopy(variant)})

    forbidden_lunch_ids = {LENTILS, WHITE_BEANS, FRIED_TILAPIA, FOUL, FALAFEL, FRIED_EGG}

    # 1. App swap suggestions for training_day lunch (today scope) exclude beans and fried fish.
    app_cands = food_swaps.candidates(
        store, ledger, SwapTarget(active["id"], "training_day", "lunch", "protein"), "", scope="today",
    )
    suggested_ids = {opt["food"]["id"] for opt in app_cands["staples"]}
    assert not (suggested_ids & forbidden_lunch_ids), suggested_ids

    # 2. Chat cheapest suggestions for lunch exclude beans and fried fish.
    chat_cands = food_swaps.cheapest_allowed_for_part(
        ledger, store, lunch, "protein", BAKED_TILAPIA, ledger.get_meal_setup()["restrictions"], limit=10,
    )
    chat_ids = {opt["id"] for opt in chat_cands}
    assert not (chat_ids & forbidden_lunch_ids), chat_ids

    # 3. Cheaper plan never puts beans or fried food into training_day lunch.
    preview = food_budget.budget_preview(ledger, store)
    if preview["state"] == "ready":
        td_swaps = [s for s in preview.get("swaps", []) if s["day_type"] == "training_day" and s["slot"] == "lunch"]
        for sw in td_swaps:
            assert str(sw["food_id"]) not in forbidden_lunch_ids, sw
        td_lunch = next(
            m for m in preview["payload"]["variants"]["training_day"]["meals"] if m["slot"] == "lunch"
        )
        assert not ({str(f["id"]) for f in td_lunch["foods"]} & forbidden_lunch_ids)

    # 4. A swap the Player picks themselves is NOT blocked.
    result = food_swaps.make_swap(
        ledger,
        SwapCommand(SwapTarget(active["id"], "training_day", "lunch", "protein"), FRIED_TILAPIA),
    )
    assert result["plan_version_id"] is not None
    updated_active = ledger.get_active_nutrition_plan()
    updated_payload = json.loads(updated_active["meals_json"])
    swapped_lunch = next(m for m in updated_payload["variants"]["training_day"]["meals"] if m["slot"] == "lunch")
    assert any(f["id"] == FRIED_TILAPIA for f in swapped_lunch["foods"])


# --- 9. Pinned request compatibility, kill switch, and no rebuild offer -------


def test_pinned_request_without_field_and_kill_switch_off_preserve_old_behavior(monkeypatch):
    assert MEAL_GENERATION_CACHE_VERSION >= 8
    rules = load_meal_combinations()
    staples = _load_curated_staples()
    allowances = weekly_allowances(4, "male", ())
    targets = _targets(2200, 150)
    setup = _setup(4, "morning")

    # Pinned request deserialized without before_training_rules defaults to None (today's behaviour).
    frozen_old = {
        "targets": targets,
        "setup": setup,
        "training_day": True,
        "staples": staples,
        "swaps": {},
        "swap_foods": {},
        "liver_allowed": True,
        "rules": rules,
        "limits": allowances["training_day"],
        "protein_ceiling_g": None,
    }
    req_old = MealGenerationInput(**frozen_old)
    assert req_old.before_training_rules is None
    req_off = MealGenerationInput(**frozen_old, before_training_rules=False)
    res_old = generate_meals(req_old)
    res_off = generate_meals(req_off)
    assert res_old == res_off

    # Kill switch: defaults on, turns off with BEFORE_TRAINING_MEALS_ENABLED=0.
    monkeypatch.delenv("BEFORE_TRAINING_MEALS_ENABLED", raising=False)
    assert before_training_meals_enabled() is True
    monkeypatch.setenv("BEFORE_TRAINING_MEALS_ENABLED", "0")
    assert before_training_meals_enabled() is False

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
    monkeypatch.setenv("ANIMAL_PROTEIN_MEALS_ENABLED", "0")
    requests_off, _ = _variant_requests(_StubLedger(), targets, {})
    assert requests_off["training_day"].before_training_rules is False
    assert generate_meals(requests_off["training_day"]) == res_old

    monkeypatch.setenv("BEFORE_TRAINING_MEALS_ENABLED", "1")
    requests_on, _ = _variant_requests(_StubLedger(), targets, {})
    assert requests_on["training_day"].before_training_rules is True

    # Cache fingerprint includes before_training_rules.
    fp_none = _meal_cache_fingerprint(targets, setup, True, "rev:1", rules_enabled=True, before_training_rules=None)
    fp_false = _meal_cache_fingerprint(targets, setup, True, "rev:1", rules_enabled=True, before_training_rules=False)
    fp_true = _meal_cache_fingerprint(targets, setup, True, "rev:1", rules_enabled=True, before_training_rules=True)
    assert fp_true != fp_false
    assert fp_true != fp_none


def test_setting_off_vegetarian_equals_rules_without_combinations_36_to_38(monkeypatch):
    rules = load_meal_combinations()
    rules_without_new = copy.deepcopy(rules)
    rules_without_new["combinations"] = [
        c for c in rules_without_new["combinations"]
        if c["id"] not in {
            "36_eggs_potato_salad",
            "37_cottage_cheese_potato_salad",
            "38_fruit_before_training",
        }
    ]
    staples = _load_curated_staples()
    allowances = weekly_allowances(4, "male", ())
    targets = _targets(2200, 140)

    for training_time in ("morning", "afternoon", "evening"):
        for training_day in (True, False):
            setup = _setup(4, training_time, vegetarian=True)
            day_limits = allowances["training_day" if training_day else "rest_day"]
            res_old_rules = generate_meals(MealGenerationInput(
                targets=targets, setup=setup, training_day=training_day, staples=staples,
                rules=rules_without_new, limits=day_limits, before_training_rules=None,
            ))
            res_off = generate_meals(MealGenerationInput(
                targets=targets, setup=setup, training_day=training_day, staples=staples,
                rules=rules, limits=day_limits, before_training_rules=False,
            ))
            res_none = generate_meals(MealGenerationInput(
                targets=targets, setup=setup, training_day=training_day, staples=staples,
                rules=rules, limits=day_limits, before_training_rules=None,
            ))
            assert res_off == res_old_rules
            assert res_none == res_old_rules

    # Suggestions also respect BEFORE_TRAINING_MEALS_ENABLED=0 (with #1191 off so 36/37 aren't enabled by it).
    from service import meal_rules

    veg_setup = _setup(4, "afternoon", vegetarian=True)
    monkeypatch.setenv("ANIMAL_PROTEIN_MEALS_ENABLED", "0")
    monkeypatch.setenv("BEFORE_TRAINING_MEALS_ENABLED", "0")
    assert meal_rules.vegetarian_combos_allowed(veg_setup) is False
    assert meal_rules.before_training_kind_for(veg_setup, "training_day", "lunch") is None
    monkeypatch.setenv("BEFORE_TRAINING_MEALS_ENABLED", "1")
    assert meal_rules.vegetarian_combos_allowed(veg_setup) is True
    assert meal_rules.before_training_kind_for(veg_setup, "training_day", "lunch") == "main"


def test_plan_pinned_without_before_training_field_does_not_trigger_rebuild_offer(program_store, tmp_path, monkeypatch):
    monkeypatch.setenv("ANIMAL_PROTEIN_MEALS_ENABLED", "0")
    sources = _extended_sources()
    store = _seed_combo_store(program_store, tmp_path, sources=sources, weekdays=[0, 2, 4])
    ledger = store.ledger
    # Morning training -> breakfast would forbid foul under before-training rules.
    with ledger.ledger_transaction(immediate=True):
        ledger.save_meal_setup(_setup(3, "morning"))

    # Simulate a pre-#1176 pinned plan whose saved training_day breakfast has foul
    # and whose generation_requests do not contain before_training_rules.
    bf_foul = _make_meal_from(sources, "breakfast", [(FOUL, "protein", 200), (BREAD, "carb", 100), (TAHINI, "vegetable_fat", 15)])
    lunch = _make_meal_from(sources, "lunch", [(CHICKEN, "protein", 180), (RICE, "carb", 200), (TOMATO, "vegetable_fat", 150)])
    dinner = _make_meal_from(sources, "dinner", [(BAKED_TILAPIA, "protein", 180), (RICE, "carb", 200), (CUCUMBER, "vegetable_fat", 150)])
    variant = _make_full_variant([bf_foul, lunch, dinner])

    active = ledger.get_active_nutrition_plan()
    payload = json.loads(active["meals_json"])
    for day_type in ("training_day", "rest_day"):
        if day_type in (payload.get("generation_requests") or {}):
            payload["generation_requests"][day_type].pop("before_training_rules", None)
    payload["variants"] = {"training_day": variant, "rest_day": copy.deepcopy(variant)}
    with ledger.ledger_transaction(immediate=True):
        from service.meals import _save_player_meals
        _save_player_meals(ledger, active, payload)

    active = ledger.get_active_nutrition_plan()
    assert nutrition.saved_meals_break_rules(ledger, active) is False


# --- 10. Validator rejects wrong before_training and vegetarian_only data -----


def test_validator_rejects_invalid_before_training_and_vegetarian_only():
    base = copy.deepcopy(load_meal_combinations())

    # Missing before_training
    missing = copy.deepcopy(base)
    del missing["before_training"]
    with pytest.raises(ValueError, match="before_training"):
        validate_meal_combinations(missing, CURATION_PATH)

    # Unknown group in excluded_groups
    bad_group = copy.deepcopy(base)
    bad_group["before_training"]["excluded_groups"].append("no_such_group")
    with pytest.raises(ValueError, match="excluded_groups references unknown group"):
        validate_meal_combinations(bad_group, CURATION_PATH)

    # Ungrouped food in excluded_foods
    bad_food = copy.deepcopy(base)
    bad_food["before_training"]["excluded_foods"].append("999999999")
    with pytest.raises(ValueError, match="excluded_foods references ungrouped food id"):
        validate_meal_combinations(bad_food, CURATION_PATH)

    # Overlapping snack_allowed_groups and snack_excluded_groups
    overlap = copy.deepcopy(base)
    overlap["before_training"]["snack_excluded_groups"].append("banana")
    with pytest.raises(ValueError, match="overlap"):
        validate_meal_combinations(overlap, CURATION_PATH)

    # Negative or boolean max_cooking_fat_g
    neg_fat = copy.deepcopy(base)
    neg_fat["before_training"]["max_cooking_fat_g"] = -1
    with pytest.raises(ValueError, match="max_cooking_fat_g"):
        validate_meal_combinations(neg_fat, CURATION_PATH)

    bool_fat = copy.deepcopy(base)
    bool_fat["before_training"]["max_cooking_fat_g"] = True
    with pytest.raises(ValueError, match="max_cooking_fat_g"):
        validate_meal_combinations(bool_fat, CURATION_PATH)

    # Non-boolean vegetarian_only
    bad_veg = copy.deepcopy(base)
    bad_veg["combinations"][-2]["vegetarian_only"] = "yes"
    with pytest.raises(ValueError, match="vegetarian_only"):
        validate_meal_combinations(bad_veg, CURATION_PATH)

    # Non-boolean before_training_only
    bad_bt_only = copy.deepcopy(base)
    bad_bt_only["combinations"][-1]["before_training_only"] = "yes"
    with pytest.raises(ValueError, match="before_training_only"):
        validate_meal_combinations(bad_bt_only, CURATION_PATH)
