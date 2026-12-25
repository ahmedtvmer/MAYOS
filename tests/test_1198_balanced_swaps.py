"""Ticket #1198: whole-meal balancing on Food swaps (server part)."""

from __future__ import annotations

import json
import statistics
import time
from datetime import date

import pytest

from agent.food_swap_chat import _format_offer_text
from core.food_swap import (
    _is_up_or_down_other,
    _other_food_amounts,
    _swap_portion,
    adjusted_foods,
    balanced_swaps_enabled,
    meal_balance_score,
    prepare_meal_balancer,
    replacement_portion,
    swap_meal,
)
from core.meal_combinations import load_meal_combinations
from core.meal_generator import (
    BANANA_IDS,
    MAX_BANANA_GRAMS_PER_MEAL,
    MealGenerationInput,
    _meal_food,
    generate_meals,
    meal_target_deviation,
    meal_totals,
)
from core.meal_limits import weekly_allowances
from core.meal_portions import limit_category, portion_amounts
from database.food_library.builder import build_food_prices
from database.ledger.nutrition_meals import _swaps, reviewed_staples
from service import food_budget, food_swaps, meals as meals_service
from service.food_swaps import SwapCommand, SwapTarget, TodaySwapCommand
from tests.test_808_routing_swaps import program_store  # noqa: F401
from tests.test_1159_meal_rules import DATA_DIR, _load_curated_staples
from tests.test_1159_swap_rules import (
    BEEF,
    BOILED_EGGS,
    BREAD,
    CHICKEN,
    CUCUMBER,
    FOUL,
    OILY_FISH,
    OLIVE_OIL,
    PASTA,
    RICE,
    TAHINI,
    TOMATO,
    _combo_catalog_sources,
    _seed_combo_store,
    _set_plan_variants,
)
from tests.test_food_swaps_api import _candidates, _swap
from tests.test_meals_api import _enable, meals_api  # noqa: F401
from tests.test_nutrition_api import api  # noqa: F401

WHITE_BEANS = "2707355"
LENTILS = "2707425"
ARUGULA = "2709791"
POTATO = "170111"


def _curated_by_id():
    staples = _load_curated_staples()
    return staples, {str(food["id"]): food for food in staples}


def _build_meal(by_id, items, *, slot="lunch", targets=None):
    foods = [
        _meal_food({**by_id[str(fid)], "role": role, "swapped": swapped}, grams)
        for fid, role, grams, swapped in items
    ]
    totals = meal_totals(foods)
    t = targets if targets is not None else dict(totals)
    return {
        "slot": slot,
        "targets": t,
        "foods": foods,
        "totals": totals,
        "target_deviation": meal_target_deviation(totals, t),
    }


def _old_swap(meal, role, replacement):
    return swap_meal(meal, role, replacement, balanced=False)


def _setup(meal_count: int, *, vegetarian: bool = False) -> dict:
    return {
        "meal_count": meal_count,
        "training_time": "evening",
        "restrictions": {
            "allergies": [],
            "dislikes": [],
            "vegetarian": vegetarian,
            "health_conditions": [],
        },
    }


def _targets_for_kcal(kcal: int) -> dict:
    protein_g = round(kcal * 0.28 / 4)
    fat_g = round(kcal * 0.25 / 9)
    carbs_g = round((kcal - 4 * protein_g - 9 * fat_g) / 4)
    return {"calories": kcal, "protein_g": protein_g, "carbs_g": carbs_g, "fat_g": fat_g}


# --- 1. Beans to chicken (real curated foods) ---------------------------------


def test_beans_to_chicken_keeps_calories_close_and_raises_rice():
    staples, by_id = _curated_by_id()
    meal = _build_meal(
        by_id,
        [
            (WHITE_BEANS, "protein", 225, False),
            (RICE, "carb", 100, False),
            (ARUGULA, "vegetable_fat", 100, False),
            (OLIVE_OIL, "", 15, False),
        ],
    )
    ref_kcal = meal["totals"]["calories"]

    swapped = swap_meal(meal, "protein", by_id[CHICKEN], food_details=by_id)

    assert len(swapped["foods"]) == len(meal["foods"])
    assert [f["role"] for f in swapped["foods"]] == ["protein", "carb", "vegetable_fat", ""]
    assert swapped["foods"][0]["id"] == CHICKEN
    assert swapped["foods"][0]["swapped"] is True

    cal_diff_pct = abs(swapped["totals"]["calories"] - ref_kcal) / ref_kcal
    assert cal_diff_pct <= 0.08
    rice_after = next(f for f in swapped["foods"] if f["id"] == RICE)
    assert rice_after["grams"] > 100
    oil_after = next(f for f in swapped["foods"] if f["id"] == OLIVE_OIL)
    assert oil_after["grams"] <= 15
    assert "swap_base" in swapped


# --- 2. Rice already at its maximum -------------------------------------------


def test_rice_already_at_maximum_stays_within_limits():
    _staples, by_id = _curated_by_id()
    rice_max = max(portion_amounts({**by_id[RICE], "role": "carb"}))
    meal = _build_meal(
        by_id,
        [
            (WHITE_BEANS, "protein", 225, False),
            (RICE, "carb", rice_max, False),
            (ARUGULA, "vegetable_fat", 100, False),
            (OLIVE_OIL, "", 15, False),
        ],
    )

    swapped = swap_meal(meal, "protein", by_id[CHICKEN], food_details=by_id)

    assert len(swapped["foods"]) == 4
    rice_after = next(f for f in swapped["foods"] if f["id"] == RICE)
    assert rice_after["grams"] <= 350  # a swap may pass the builder's 300 g (#1220)
    for food in swapped["foods"]:
        detail = by_id[str(food["id"])]
        allowed = portion_amounts(_swap_portion({**detail, "role": food["role"]}))
        assert food["grams"] <= max(allowed) + 1e-6


# --- 3. Property test over generated plans ------------------------------------


def test_property_over_generated_plans_never_worse_and_low_median_beans_to_chicken():
    staples, by_id = _curated_by_id()
    rules = load_meal_combinations()
    chicken = by_id[CHICKEN]
    white_beans = by_id[WHITE_BEANS]
    potato = by_id[POTATO]

    beans_or_lentils = {WHITE_BEANS, LENTILS, "173746", "2707426", "172421"}
    meat_ids = set(rules["groups"]["chicken"]) | set(rules["groups"]["beef"]) | set(rules["groups"]["minced_beef"])

    beans_to_chicken_kcal_diffs: list[float] = []
    checked_swaps = 0

    for meal_count in (3, 4):
        for training_day in (True, False):
            for vegetarian in (False, True):
                setup = _setup(meal_count, vegetarian=vegetarian)
                allowances = weekly_allowances(3, "male", ())
                day_limits = allowances["training_day" if training_day else "rest_day"]
                for kcal in (1800, 2200, 2700, 3000):
                    req = MealGenerationInput(
                        targets=_targets_for_kcal(kcal),
                        setup=setup,
                        training_day=training_day,
                        staples=staples,
                        rules=rules,
                        limits=day_limits,
                        before_training_rules=True,
                        animal_protein_rule=True,
                        meal_amount_limits=True,
                    )
                    variant = generate_meals(req)
                    if variant.get("status") != "ready":
                        continue

                    for meal in variant["meals"]:
                        ref_totals = meal_totals(meal["foods"])
                        swaps_to_try = []
                        prot = next((f for f in meal["foods"] if f.get("role") == "protein"), None)
                        carb = next((f for f in meal["foods"] if f.get("role") == "carb"), None)
                        if prot is not None:
                            if str(prot["id"]) in beans_or_lentils:
                                swaps_to_try.append(("protein", chicken, True))
                            elif str(prot["id"]) in meat_ids:
                                swaps_to_try.append(("protein", white_beans, False))
                        if carb is not None and str(carb["id"]) != POTATO:
                            swaps_to_try.append(("carb", potato, False))

                        for role, rep, is_legume_to_chicken in swaps_to_try:
                            old = _old_swap(meal, role, rep)
                            new = swap_meal(meal, role, rep, food_details=by_id)
                            checked_swaps += 1

                            old_score = meal_balance_score(old["totals"], ref_totals, 0)
                            changed_others = len(adjusted_foods(meal, new, role))
                            new_score = meal_balance_score(new["totals"], ref_totals, changed_others)
                            assert new_score <= old_score + 1e-9

                            # Verify every food is within its allowed amounts and down-only never goes up.
                            for before_f, after_f in zip(meal["foods"], new["foods"]):
                                if before_f.get("role") == role:
                                    rep_allowed = portion_amounts(_swap_portion({**rep, "role": role}))
                                    assert any(abs(after_f["grams"] - g) <= 1e-6 for g in rep_allowed)
                                    continue
                                detail = by_id.get(str(before_f["id"]))
                                allowed, merged = _other_food_amounts(
                                    before_f, detail, float(before_f["grams"]), meal_amount_limits=True,
                                    cooking_fat_max_g=meal["cooking_fat_max_g"],
                                )
                                assert any(abs(after_f["grams"] - g) <= 1e-6 for g in allowed)
                                is_oil = merged is not None and limit_category(merged) == "oils"
                                if merged is None or not (is_oil or _is_up_or_down_other(merged)):
                                    assert after_f["grams"] <= before_f["grams"] + 1e-6
                                if str(after_f["id"]) in BANANA_IDS:
                                    assert after_f["grams"] <= max(MAX_BANANA_GRAMS_PER_MEAL, before_f["grams"]) + 1e-6

                            if is_legume_to_chicken:
                                beans_to_chicken_kcal_diffs.append(
                                    abs(new["totals"]["calories"] - ref_totals["calories"])
                                )

    assert checked_swaps > 0
    assert beans_to_chicken_kcal_diffs, "Expected at least one beans/lentils -> chicken meal in generated plans"
    assert statistics.median(beans_to_chicken_kcal_diffs) < 70.0


# --- 4. Five swaps in a row then back to first foods --------------------------


def test_five_swaps_in_a_row_then_back_restores_base_meal_exactly():
    _staples, by_id = _curated_by_id()
    base = _build_meal(
        by_id,
        [
            (WHITE_BEANS, "protein", 225, False),
            (RICE, "carb", 100, False),
            (ARUGULA, "vegetable_fat", 100, False),
            (OLIVE_OIL, "", 15, False),
        ],
    )

    m1 = swap_meal(base, "protein", by_id[CHICKEN], food_details=by_id)
    assert "swap_base" in m1
    m2 = swap_meal(m1, "carb", by_id[POTATO], food_details=by_id)
    m3 = swap_meal(m2, "protein", by_id[BEEF], food_details=by_id)
    m4 = swap_meal(m3, "vegetable_fat", by_id[CUCUMBER], food_details=by_id)
    m5 = swap_meal(m4, "carb", by_id[BREAD], food_details=by_id)
    assert m5["swap_base"] == m1["swap_base"]

    # Swap back to the original foods in any order; once all match swap_base, restore exactly.
    b1 = swap_meal(m5, "carb", by_id[RICE], food_details=by_id)
    assert "swap_base" in b1
    b2 = swap_meal(b1, "vegetable_fat", by_id[ARUGULA], food_details=by_id)
    assert "swap_base" in b2
    restored = swap_meal(b2, "protein", by_id[WHITE_BEANS], food_details=by_id)

    assert "swap_base" not in restored
    assert all(not f.get("swapped") for f in restored["foods"])
    assert [(f["id"], f["role"], f["grams"]) for f in restored["foods"]] == [
        (f["id"], f["role"], f["grams"]) for f in base["foods"]
    ]
    assert restored["totals"] == pytest.approx(base["totals"])


@pytest.mark.parametrize("protein_id", [BEEF, BOILED_EGGS, OILY_FISH])
def test_second_swap_never_raises_previously_swapped_down_only_food_and_restores_base(protein_id):
    _staples, by_id = _curated_by_id()
    base = _build_meal(
        by_id,
        [
            (WHITE_BEANS, "protein", 225, False),
            (RICE, "carb", 100, False),
            (ARUGULA, "vegetable_fat", 100, False),
            (OLIVE_OIL, "", 15, False),
        ],
    )

    first = swap_meal(base, "protein", by_id[protein_id], food_details=by_id)
    protein_after_first = next(f["grams"] for f in first["foods"] if f["role"] == "protein")

    # Second swap on carb: the swapped-in protein is down-only and must not inherit white beans' 225 g cap.
    second = swap_meal(first, "carb", by_id[PASTA], food_details=by_id)
    protein_after_second = next(f["grams"] for f in second["foods"] if f["role"] == "protein")
    assert protein_after_second <= protein_after_first + 1e-6

    # Swapping back to all original foods still restores the base meal exactly.
    back_carb = swap_meal(second, "carb", by_id[RICE], food_details=by_id)
    restored = swap_meal(back_carb, "protein", by_id[WHITE_BEANS], food_details=by_id)
    assert "swap_base" not in restored
    assert all(not f.get("swapped") for f in restored["foods"])
    assert [(f["id"], f["role"], f["grams"]) for f in restored["foods"]] == [
        (f["id"], f["role"], f["grams"]) for f in base["foods"]
    ]
    assert restored["totals"] == pytest.approx(base["totals"])


def test_same_food_swap_without_swap_base_leaves_amounts_and_creates_no_swap_base():
    _staples, by_id = _curated_by_id()
    meal = _build_meal(
        by_id,
        [
            (CHICKEN, "protein", 150, False),
            (RICE, "carb", 200, False),
            (CUCUMBER, "vegetable_fat", 150, False),
        ],
    )
    res = swap_meal(meal, "protein", by_id[CHICKEN], food_details=by_id)
    assert "swap_base" not in res
    assert [(f["id"], f["grams"], f.get("swapped")) for f in res["foods"]] == [
        (CHICKEN, 150, False),
        (RICE, 200, False),
        (CUCUMBER, 150, False),
    ]


def test_replayed_swaps_keep_swapped_marks_and_survive_second_rebuild():
    _staples, by_id = _curated_by_id()
    fresh = _build_meal(
        by_id,
        [
            (CHICKEN, "protein", 150, False),
            (RICE, "carb", 200, False),
            (CUCUMBER, "vegetable_fat", 150, False),
        ],
    )

    # 1) One replayed swap equal to the fresh food: exact base amounts, swapped=True, no leftover swap_base.
    one_eq = swap_meal(fresh, "protein", by_id[CHICKEN], food_details=by_id, replay=True)
    assert "swap_base" not in one_eq
    assert [(f["id"], f["grams"], f["swapped"]) for f in one_eq["foods"]] == [
        (CHICKEN, 150, True),
        (RICE, 200, False),
        (CUCUMBER, 150, False),
    ]

    # 2) Two replayed swaps both equal to the fresh meal: exact base amounts, both swapped=True, no leftover swap_base.
    two_eq = swap_meal(one_eq, "carb", by_id[RICE], food_details=by_id, replay=True)
    assert "swap_base" not in two_eq
    assert [(f["id"], f["grams"], f["swapped"]) for f in two_eq["foods"]] == [
        (CHICKEN, 150, True),
        (RICE, 200, True),
        (CUCUMBER, 150, False),
    ]

    # 3) One equal and one different (both orders): both replayed parts keep swapped=True.
    eq_then_diff = swap_meal(one_eq, "carb", by_id[POTATO], food_details=by_id, replay=True)
    assert eq_then_diff["foods"][0]["id"] == CHICKEN and eq_then_diff["foods"][0]["swapped"] is True
    assert eq_then_diff["foods"][1]["id"] == POTATO and eq_then_diff["foods"][1]["swapped"] is True

    diff_first = swap_meal(fresh, "carb", by_id[POTATO], food_details=by_id, replay=True)
    diff_then_eq = swap_meal(diff_first, "protein", by_id[CHICKEN], food_details=by_id, replay=True)
    assert diff_then_eq["foods"][0]["id"] == CHICKEN and diff_then_eq["foods"][0]["swapped"] is True
    assert diff_then_eq["foods"][1]["id"] == POTATO and diff_then_eq["foods"][1]["swapped"] is True

    # 4) Second rebuild after that still records and replays both Player choices.
    saved = _swaps({"meals": [two_eq]})
    assert saved == {"lunch": {"protein": CHICKEN, "carb": RICE}}
    rebuilt = _build_meal(
        by_id,
        [
            (BEEF, "protein", 150, False),
            (PASTA, "carb", 200, False),
            (CUCUMBER, "vegetable_fat", 150, False),
        ],
    )
    replayed = rebuilt
    for role, fid in saved["lunch"].items():
        replayed = swap_meal(replayed, role, by_id[fid], food_details=by_id, replay=True)
    assert _swaps({"meals": [replayed]}) == {"lunch": {"protein": CHICKEN, "carb": RICE}}
    assert replayed["foods"][0]["id"] == CHICKEN and replayed["foods"][0]["swapped"] is True
    assert replayed["foods"][1]["id"] == RICE and replayed["foods"][1]["swapped"] is True


# --- 5. Old saved meal with a swap and no swap_base ---------------------------


def test_legacy_swapped_meal_without_swap_base_uses_targets_and_fallback_totals():
    _staples, by_id = _curated_by_id()
    legacy_with_targets = _build_meal(
        by_id,
        [
            (WHITE_BEANS, "protein", 225, True),
            (RICE, "carb", 100, False),
            (ARUGULA, "vegetable_fat", 100, False),
            (OLIVE_OIL, "", 15, False),
        ],
        targets={"calories": 620.0, "protein_g": 30.0, "carbs_g": 85.0, "fat_g": 17.0},
    )
    assert "swap_base" not in legacy_with_targets

    res1 = swap_meal(legacy_with_targets, "protein", by_id[CHICKEN], food_details=by_id)
    assert "swap_base" not in res1
    assert res1["foods"][0]["id"] == CHICKEN
    assert next(f for f in res1["foods"] if f["id"] == RICE)["grams"] > 100

    legacy_no_targets = {k: v for k, v in legacy_with_targets.items() if k != "targets"}
    res2 = swap_meal(legacy_no_targets, "protein", by_id[CHICKEN], food_details=by_id)
    assert "swap_base" not in res2
    assert res2["foods"][0]["id"] == CHICKEN


# --- 6 & 7 & 10. Preview == saved, undo today swap, swap_base hidden, adjusted_foods ---


def _beans_chicken_store(
    program_store, tmp_path, *, include_rice_price: bool = True, doctor_protein_g: int | None = None,
):
    sources = _combo_catalog_sources() + [
        {
            "id": WHITE_BEANS,
            "name": "Cooked white beans",
            "arabic_name": "فاصوليا بيضاء",
            "category": "Legumes and Legume Products",
            "role": "main_protein",
            "protein_g": 9.7,
            "carbohydrate_g": 25.1,
            "fat_g": 0.35,
            "energy_kcal": 139.0,
        },
        {
            "id": ARUGULA,
            "name": "Arugula",
            "arabic_name": "جرجير",
            "category": "Vegetables and Vegetable Products",
            "role": "vegetable_fat",
            "protein_g": 2.6,
            "carbohydrate_g": 3.7,
            "fat_g": 0.7,
            "energy_kcal": 25.0,
        },
    ]
    for row in sources:
        if row["id"] == RICE:
            row["category"] = "Cereal Grains and Pasta"
        elif row["id"] == OLIVE_OIL:
            row["category"] = "Fats and Oils"
        elif row["id"] == CHICKEN:
            row["category"] = "Poultry Products"
    prices = {
        WHITE_BEANS: 300.0,
        CHICKEN: 120.0,
        BEEF: 450.0,
        BOILED_EGGS: 140.0,
        FOUL: 80.0,
        BREAD: 40.0,
        TOMATO: 25.0,
        CUCUMBER: 25.0,
        ARUGULA: 20.0,
        OLIVE_OIL: 300.0,
        TAHINI: 180.0,
    }
    if include_rice_price:
        prices[RICE] = 40.0
    if doctor_protein_g is not None:
        program_store.ledger.upsert_health_condition(
            "kidney_failure", status="saved", doctor_protein_g=doctor_protein_g,
        )
    store = _seed_combo_store(program_store, tmp_path, sources=sources, prices_by_id=prices)
    ledger = store.ledger

    def _custom_meal(slot, items, *, target_overrides=None):
        by_id = {r["id"]: r for r in sources}
        foods = []
        for fid, role, grams in items:
            src = by_id[fid]
            foods.append({
                "id": fid,
                "name": src["name"],
                "arabic_name": src.get("arabic_name"),
                "portion_label": src.get("portion_label"),
                "portion_grams": src.get("portion_grams"),
                "role": role,
                "swapped": False,
                "grams": grams,
                "nutrients_per_100g": {
                    "energy_kcal": float(src["energy_kcal"]),
                    "protein_g": float(src["protein_g"]),
                    "carbohydrate_g": float(src.get("carbohydrate_g", 0.0)),
                    "fat_g": float(src.get("fat_g", 0.0)),
                },
            })
        totals = meal_totals(foods)
        meal_targets = {**totals, **(target_overrides or {})}
        return {
            "slot": slot,
            "targets": meal_targets,
            "foods": foods,
            "totals": totals,
            "target_deviation": meal_target_deviation(totals, meal_targets),
        }

    lunch_train = _custom_meal(
        "lunch",
        [(WHITE_BEANS, "protein", 225), (RICE, "carb", 100), (ARUGULA, "vegetable_fat", 100), (OLIVE_OIL, "", 15)],
        target_overrides={"protein_g": 36.3},
    )
    lunch_rest = _custom_meal(
        "lunch",
        [(WHITE_BEANS, "protein", 200), (RICE, "carb", 100), (ARUGULA, "vegetable_fat", 100), (OLIVE_OIL, "", 10)],
        target_overrides={"protein_g": 34.0},
    )
    bf = _custom_meal("breakfast", [(BOILED_EGGS, "protein", 150), (BREAD, "carb", 100), (TOMATO, "vegetable_fat", 150)])
    dinner = _custom_meal(
        "dinner",
        [(CHICKEN, "protein", 150), (RICE, "carb", 200), (CUCUMBER, "vegetable_fat", 150), (OLIVE_OIL, "", 15)],
    )

    def _var(ms):
        tots = {k: sum(m["totals"][k] for m in ms) for k in ("calories", "protein_g", "carbs_g", "fat_g")}
        return {"status": "ready", "meals": ms, "totals": tots, "gap_note": None}

    _set_plan_variants(
        ledger,
        {"training_day": _var([bf, lunch_train, dinner]), "rest_day": _var([bf, lunch_rest, dinner])},
    )
    return store


def test_preview_equals_saved_for_always_today_chat_and_undo_restores(program_store, tmp_path):
    store = _beans_chicken_store(program_store, tmp_path)
    ledger = store.ledger
    today = date(2026, 12, 23)  # Wednesday (weekday 3 -> training_day)
    active = ledger.get_active_nutrition_plan()
    target = SwapTarget(active["id"], "training_day", "lunch", "protein")

    # 1) Today-only swap: preview == overlaid read, and undo restores plan's meal.
    plan_before = meals_service.read(ledger, today)
    today_cands = food_swaps.candidates(store, ledger, target, "", scope="today", today=today)
    chicken_today = next(opt for opt in today_cands["staples"] if opt["food"]["id"] == CHICKEN)
    assert chicken_today["allowed"] is True
    assert chicken_today["adjusted_foods"], "Rice should adjust in today-only preview"

    food_swaps.make_today_swap(ledger, TodaySwapCommand(target, CHICKEN, today), today)
    overlaid = meals_service.read(ledger, today)
    overlaid_lunch = next(m for m in overlaid["meals"] if m["slot"] == "lunch")
    assert "swap_base" not in overlaid_lunch
    assert overlaid_lunch["totals"] == pytest.approx(chicken_today["totals"])
    assert next(f for f in overlaid_lunch["foods"] if f["role"] == "protein")["grams"] == chicken_today["grams"]
    for adj in chicken_today["adjusted_foods"]:
        f = next(x for x in overlaid_lunch["foods"] if str(x["id"]) == adj["food_id"] and (x.get("role") or "") == adj["role"])
        assert f["grams"] == adj["grams_after"]

    food_swaps.undo_today_swap(ledger, today, today, "training_day", "lunch", "protein")
    restored = meals_service.read(ledger, today)
    assert restored["meals"] == plan_before["meals"]

    # 2) Chat swap: preview == saved, and offer text names adjusted foods in EN & AR.
    chat_preview = food_swaps.preview_chat_swaps(
        ledger, store, [{"slot": "lunch", "role": "protein", "food_id": CHICKEN}],
    )
    assert chat_preview["state"] == "ready"
    lunch_change = next(c for c in chat_preview["meal_changes"] if c["day_type"] == "training_day")
    assert lunch_change["adjusted_foods"]
    en_text = _format_offer_text(chat_preview, "en")
    ar_text = _format_offer_text(chat_preview, "ar")
    assert "goes from" in en_text
    assert "هيتعدل من" in ar_text

    applied = food_swaps.apply_chat_swaps(
        ledger, store, active["id"], [{"slot": "lunch", "role": "protein", "food_id": CHICKEN}],
    )
    assert applied["state"] == "applied"
    after_chat = meals_service.read(ledger, today)
    after_chat_lunch = next(m for m in after_chat["meals"] if m["slot"] == "lunch")
    assert "swap_base" not in after_chat_lunch
    assert next(f for f in after_chat_lunch["foods"] if f["role"] == "protein")["grams"] == lunch_change["new_grams"]
    for adj in lunch_change["adjusted_foods"]:
        f = next(x for x in after_chat_lunch["foods"] if str(x["id"]) == adj["food_id"])
        assert f["grams"] == adj["grams_after"]


def test_preview_equals_saved_for_always_swap_and_swap_base_never_in_api(meals_api):
    client, db, headers, _today = meals_api
    before = _enable(client, headers)
    cands = _candidates(client, headers, before)
    opt = cands["staples"][0]
    assert "adjusted_foods" in opt
    assert isinstance(opt["adjusted_foods"], list)

    res = _swap(client, headers, before)
    assert res.status_code == 201
    after_meals = client.get("/nutrition/meals", headers=headers).json()
    after_nutrition = client.get("/nutrition", headers=headers).json()

    assert "swap_base" not in json.dumps(after_meals)
    assert "swap_base" not in json.dumps(after_nutrition)
    assert "swap_base" not in json.dumps(cands)
    assert after_meals["meals"][0]["totals"] == pytest.approx(opt["totals"])
    assert after_meals["meals"][0]["foods"][0]["grams"] == opt["grams"]


# --- 8. Doctor's protein limit & weekly limits --------------------------------


def test_doctor_protein_limit_refuses_balanced_swap_and_weekly_limits_stay_safe(program_store, tmp_path):
    # The plan has 109 g; with 75 g of chicken (#1220) the day reaches 115 g, over 107 g + 5%.
    store = _beans_chicken_store(program_store, tmp_path, doctor_protein_g=107)
    ledger = store.ledger
    active = ledger.get_active_nutrition_plan()

    target = SwapTarget(active["id"], "training_day", "lunch", "protein")
    with pytest.raises(ValueError, match="doctor's protein limit"):
        food_swaps.make_swap(ledger, SwapCommand(target, CHICKEN))

    # Weekly limits: red meat (beef) as another food in the meal is down-only and can never go up.
    _staples, by_id = _curated_by_id()
    meal_with_beef = _build_meal(
        by_id,
        [
            (BEEF, "protein", 150, False),
            (RICE, "carb", 200, False),
            (ARUGULA, "vegetable_fat", 100, False),
        ],
    )
    swapped_carb = swap_meal(meal_with_beef, "carb", by_id[POTATO], food_details=by_id)
    beef_after = next(f for f in swapped_carb["foods"] if f["id"] == BEEF)
    assert beef_after["grams"] <= 150


# --- 9. Cheaper plan: whole-meal cost, preview == saved, unpriced adjusted skipped ---


def test_cheaper_plan_counts_all_foods_and_preview_equals_saved(program_store, tmp_path):
    store = _beans_chicken_store(program_store, tmp_path, include_rice_price=True)
    ledger = store.ledger
    preview = food_budget.budget_preview(ledger, store)
    assert preview["state"] == "ready"
    assert any(n["slot"] == "lunch" and n["food_id"] == CHICKEN for n in preview["swaps"])
    assert preview["after"]["weekly"] < preview["before"]["weekly"]
    assert preview["saving"] == round(preview["before"]["weekly"] - preview["after"]["weekly"], 2)

    applied = food_budget.apply_budget(ledger, store, preview["plan_id"])
    assert applied["state"] == "applied"
    assert applied["weekly"] == preview["after"]["weekly"]
    after_cost = food_budget.weekly_food_cost(ledger, store)
    assert after_cost["weekly"] == preview["after"]["weekly"]


def test_cheaper_plan_skips_swap_when_adjusted_other_food_has_no_price(program_store, tmp_path):
    # With rice priced, the same store chooses the lunch beans -> chicken swap (which adjusts rice).
    priced_dir = tmp_path / "with_rice"
    priced_dir.mkdir()
    store_priced = _beans_chicken_store(program_store, priced_dir, include_rice_price=True)
    preview_priced = food_budget.budget_preview(store_priced.ledger, store_priced)
    assert preview_priced["state"] == "ready"
    assert any(n["slot"] == "lunch" and n["food_id"] == CHICKEN for n in preview_priced["swaps"])

    # Without rice's price, the lunch beans -> chicken swap must NOT be chosen.
    unpriced_dir = tmp_path / "without_rice"
    unpriced_dir.mkdir()
    store_unpriced = _beans_chicken_store(program_store, unpriced_dir, include_rice_price=False)
    preview_unpriced = food_budget.budget_preview(store_unpriced.ledger, store_unpriced)
    chosen_swaps = preview_unpriced.get("swaps") or []
    assert not any(n["slot"] == "lunch" and n["food_id"] == CHICKEN for n in chosen_swaps)


def test_curated_cheaper_plan_saving_reaches_at_least_80_percent_of_old_method(
    program_store, tmp_path, monkeypatch,
):
    curated = _load_curated_staples()
    shipped_prices = build_food_prices(DATA_DIR / "food_prices.csv")
    today_str = date.today().isoformat()

    sources = [
        {
            "id": str(food["id"]),
            "name": food["name"],
            "arabic_name": food.get("arabic_name") or "",
            "category": food.get("category") or "Food",
            "role": "|".join(food.get("staple_roles") or ()),
            "portion_label": food.get("portion_label"),
            "portion_grams": food.get("portion_grams"),
            "allergens": food.get("allergens") or (),
            **{k: float(v) for k, v in (food.get("nutrients") or {}).items()},
        }
        for food in curated
    ]
    store = _seed_combo_store(program_store, tmp_path, sources=sources, prices_by_id={})
    with store._catalog_lock:
        for food in curated:
            if food.get("min_grams") is not None or food.get("max_grams") is not None:
                store.catalog_conn.execute(
                    "UPDATE foods SET min_grams=?, max_grams=? WHERE id=?",
                    (food.get("min_grams"), food.get("max_grams"), str(food["id"])),
                )
        store.catalog_conn.executemany(
            "INSERT OR REPLACE INTO food_prices (food_id, price_egp, unit, checked_on, source)"
            " VALUES (?, ?, ?, ?, ?)",
            [
                (item["food_id"], item["price_egp"], item["unit"], today_str, item["source"])
                for item in shipped_prices
            ],
        )
        store._commit_catalog()

    ledger = store.ledger
    db_staples = reviewed_staples(ledger)
    rules = load_meal_combinations()
    allowances = weekly_allowances(3, "male", ())

    total_off = 0.0
    total_on = 0.0
    for kcal in (2200, 2700):
        targets = _targets_for_kcal(kcal)
        variants = {}
        for day_type in ("training_day", "rest_day"):
            variant = generate_meals(
                MealGenerationInput(
                    targets=targets,
                    setup=_setup(3),
                    training_day=(day_type == "training_day"),
                    staples=db_staples,
                    rules=rules,
                    limits=allowances[day_type],
                    before_training_rules=True,
                    animal_protein_rule=True,
                )
            )
            assert variant["status"] == "ready"
            variants[day_type] = variant
        _set_plan_variants(ledger, variants)

        monkeypatch.setenv("BALANCED_SWAPS_ENABLED", "0")
        off_preview = food_budget.budget_preview(ledger, store)
        off_saving = float(off_preview.get("saving") or 0.0) if off_preview["state"] == "ready" else 0.0

        monkeypatch.setenv("BALANCED_SWAPS_ENABLED", "1")
        on_preview = food_budget.budget_preview(ledger, store)
        on_saving = float(on_preview.get("saving") or 0.0) if on_preview["state"] == "ready" else 0.0

        total_off += off_saving
        total_on += on_saving

    assert total_off > 0.0, "Expected old method to find weekly savings on curated 2200/2700 kcal plans"
    assert total_on >= 0.8 * total_off, (
        f"Balanced cheaper plan saved {total_on:.2f} EGP vs {total_off:.2f} EGP with switch off"
    )


# --- 11. Off switch -----------------------------------------------------------


def test_off_switch_reproduces_old_behavior_and_loads_saved_balanced_plans(program_store, tmp_path, monkeypatch):
    _staples, by_id = _curated_by_id()
    meal = _build_meal(
        by_id,
        [
            (WHITE_BEANS, "protein", 225, False),
            (RICE, "carb", 100, False),
            (ARUGULA, "vegetable_fat", 100, False),
            (OLIVE_OIL, "", 15, False),
        ],
    )

    monkeypatch.setenv("BALANCED_SWAPS_ENABLED", "0")
    assert balanced_swaps_enabled() is False
    off_result = swap_meal(meal, "protein", by_id[CHICKEN], food_details=by_id)
    old_portion = replacement_portion(meal, "protein", by_id[CHICKEN])
    assert off_result["foods"][0] == old_portion
    assert off_result["foods"][1:] == meal["foods"][1:]
    assert "swap_base" not in off_result

    # Saved plan created with switch ON still loads and shows cleanly with switch OFF.
    monkeypatch.setenv("BALANCED_SWAPS_ENABLED", "1")
    store = _beans_chicken_store(program_store, tmp_path)
    ledger = store.ledger
    today = date(2026, 12, 23)
    active = ledger.get_active_nutrition_plan()
    food_swaps.make_swap(ledger, SwapCommand(SwapTarget(active["id"], "training_day", "lunch", "protein"), CHICKEN))

    monkeypatch.setenv("BALANCED_SWAPS_ENABLED", "0")
    shown = meals_service.read(ledger, today)
    assert shown["status"] == "ready"
    assert "swap_base" not in json.dumps(shown)


# --- 12. Performance: 80 candidates under 1 s --------------------------------


def test_eighty_candidates_balance_under_one_second():
    staples, by_id = _curated_by_id()
    meal = _build_meal(
        by_id,
        [
            (WHITE_BEANS, "protein", 225, False),
            (RICE, "carb", 100, False),
            (ARUGULA, "vegetable_fat", 100, False),
            (OLIVE_OIL, "", 15, False),
        ],
    )
    # Build 80 realistic candidates from curated staples (repeating if catalog has fewer).
    usable = [
        f for f in staples
        if f.get("nutrients") and float(f["nutrients"].get("energy_kcal") or 0) > 0
        and portion_amounts({**f, "role": "protein"})
    ]
    batch = [usable[i % len(usable)] for i in range(80)]

    start = time.perf_counter()
    balancer = prepare_meal_balancer(meal, "protein", by_id)
    results = [swap_meal(meal, "protein", cand, food_details=by_id, balancer=balancer) for cand in batch]
    elapsed = time.perf_counter() - start

    assert len(results) == 80
    assert elapsed < 1.0, f"80 candidates took {elapsed:.3f}s"
