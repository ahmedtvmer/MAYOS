"""#1166: Today's swap respects the doctor's daily protein limit."""

from __future__ import annotations

import json
import math

import pytest

from database.ledger.nutrition_meals import resolve_variant
from service import food_swaps, meals, nutrition
from service.today_swaps import apply_today_swaps
from tests.test_1156_today_swap import _add_catalog_food
from tests.test_1161_failure_conditions import (
    TODAY,
    _seed_swap_catalog,
    _setup_doctor_limited_meals,
    _setup_player_plan,
)


def _food_in_slot(meal_list: list[dict], slot: str, role: str) -> dict:
    meal = next(m for m in meal_list if m["slot"] == slot)
    return next(f for f in meal["foods"] if f["role"] == role)


def _has_any_today_swap(meal_list: list[dict]) -> bool:
    return any("today_swap" in food for meal in meal_list for food in meal["foods"])


def _build_hidden_today_swap_state(store, tmp_path):
    """Save a high-protein Today's swap under a high limit, then lower the limit so it is hidden."""
    ledger, initial_meals = _setup_doctor_limited_meals(store, tmp_path, doctor_protein_g=60)
    plan_id = initial_meals["plan_version_id"]
    day_type = initial_meals["day_type"]
    orig_protein = float(initial_meals["day_totals"]["protein_g"])
    plan_target_protein = int(nutrition.read(ledger, today=TODAY)["targets"]["protein_g"])

    # Temporarily raise the doctor's number so the high-protein swap can be saved.
    ledger.upsert_health_condition("kidney_failure", status="saved", doctor_protein_g=200)
    food_swaps.make_today_swap(
        ledger,
        food_swaps.TodaySwapCommand(
            food_swaps.SwapTarget(plan_id, day_type, "breakfast", "carb"),
            "high_prot_carb",
            TODAY,
        ),
        TODAY,
    )
    swapped_meals = meals.read(ledger, TODAY)
    assert _food_in_slot(swapped_meals["meals"], "breakfast", "carb")["id"] == "high_prot_carb"
    swapped_protein = float(swapped_meals["day_totals"]["protein_g"])

    lower_limit = max(plan_target_protein, math.ceil(orig_protein))
    assert orig_protein <= lower_limit * 1.05
    assert swapped_protein > lower_limit * 1.05

    ledger.upsert_health_condition("kidney_failure", status="saved", doctor_protein_g=lower_limit)
    assert not nutrition.plan_exceeds_doctor_protein(ledger)
    assert not nutrition.meals_exceed_doctor_protein(ledger, initial_meals["meals"])
    assert nutrition.meals_exceed_doctor_protein(ledger, swapped_meals["meals"])
    return ledger, plan_id, day_type, swapped_protein


def test_today_swap_refuses_over_limit_food_and_allows_safe_food(fresh_store, tmp_path):
    ledger, meals_state = _setup_doctor_limited_meals(fresh_store, tmp_path, doctor_protein_g=60)
    plan_id = meals_state["plan_version_id"]
    day_type = meals_state["day_type"]

    with pytest.raises(ValueError, match="doctor's protein limit") as exc_info:
        food_swaps.make_today_swap(
            ledger,
            food_swaps.TodaySwapCommand(
                food_swaps.SwapTarget(plan_id, day_type, "breakfast", "carb"),
                "high_prot_carb",
                TODAY,
            ),
            TODAY,
        )
    assert str(exc_info.value) == food_swaps.DOCTOR_PROTEIN_LIMIT_MESSAGE
    assert ledger.list_nutrition_today_swaps(TODAY, day_type) == []

    after_refusal = meals.read(ledger, TODAY)
    assert after_refusal["status"] == "ready"
    carb = _food_in_slot(after_refusal["meals"], "breakfast", "carb")
    assert carb["id"] == "carb"
    assert "today_swap" not in carb

    food_swaps.make_today_swap(
        ledger,
        food_swaps.TodaySwapCommand(
            food_swaps.SwapTarget(plan_id, day_type, "breakfast", "protein"),
            "safe_alt",
            TODAY,
        ),
        TODAY,
    )
    assert len(ledger.list_nutrition_today_swaps(TODAY, day_type)) == 1
    after_safe = meals.read(ledger, TODAY)
    assert after_safe["status"] == "ready"
    protein = _food_in_slot(after_safe["meals"], "breakfast", "protein")
    assert protein["id"] == "safe_alt"
    assert protein["today_swap"]["original_id"] == "protein"


def test_refused_today_swap_keeps_earlier_saved_swap_of_same_part(fresh_store, tmp_path):
    ledger, meals_state = _setup_doctor_limited_meals(fresh_store, tmp_path, doctor_protein_g=60)
    _add_catalog_food(fresh_store, "carb", food_id="safe_carb", name="Safe oats")
    plan_id = meals_state["plan_version_id"]
    day_type = meals_state["day_type"]
    target = food_swaps.SwapTarget(plan_id, day_type, "breakfast", "carb")

    food_swaps.make_today_swap(
        ledger,
        food_swaps.TodaySwapCommand(target, "safe_carb", TODAY),
        TODAY,
    )
    assert _food_in_slot(meals.read(ledger, TODAY)["meals"], "breakfast", "carb")["id"] == "safe_carb"

    with pytest.raises(ValueError, match="doctor's protein limit"):
        food_swaps.make_today_swap(
            ledger,
            food_swaps.TodaySwapCommand(target, "high_prot_carb", TODAY),
            TODAY,
        )

    rows = ledger.list_nutrition_today_swaps(TODAY, day_type)
    assert len(rows) == 1
    assert rows[0]["food"]["id"] == "safe_carb"
    carb = _food_in_slot(meals.read(ledger, TODAY)["meals"], "breakfast", "carb")
    assert carb["id"] == "safe_carb"
    assert carb["today_swap"]["original_id"] == "carb"


def test_every_allowed_today_candidate_for_breakfast_carb_can_be_saved(fresh_store, tmp_path):
    ledger, meals_state = _setup_doctor_limited_meals(fresh_store, tmp_path, doctor_protein_g=60)
    _add_catalog_food(fresh_store, "carb", food_id="safe_carb", name="Safe oats")
    plan_id = meals_state["plan_version_id"]
    day_type = meals_state["day_type"]
    target = food_swaps.SwapTarget(plan_id, day_type, "breakfast", "carb")

    result = food_swaps.candidates(fresh_store, ledger, target, "oats", scope="today", today=TODAY)
    allowed_ids = list(
        dict.fromkeys(
            opt["food"]["id"]
            for opt in [*result["staples"], *result["search"]]
            if opt["allowed"]
        )
    )
    assert allowed_ids
    assert "safe_carb" in allowed_ids
    assert "high_prot_carb" not in allowed_ids

    for food_id in allowed_ids:
        food_swaps.make_today_swap(
            ledger,
            food_swaps.TodaySwapCommand(target, food_id, TODAY),
            TODAY,
        )
        carb = _food_in_slot(meals.read(ledger, TODAY)["meals"], "breakfast", "carb")
        assert carb["id"] == food_id
        assert carb["today_swap"]["original_id"] == "carb"


def test_lowered_doctor_limit_hides_swap_and_raising_shows_it_again(fresh_store, tmp_path):
    ledger, _plan_id, day_type, swapped_protein = _build_hidden_today_swap_state(fresh_store, tmp_path)

    meals_state = meals.read(ledger, TODAY)
    assert meals_state["status"] == "ready"
    assert meals_state["meals"]
    assert _food_in_slot(meals_state["meals"], "breakfast", "carb")["id"] == "carb"
    assert not _has_any_today_swap(meals_state["meals"])

    nutrition_state = nutrition.read(ledger, today=TODAY)
    assert nutrition_state["state"] == "ready"
    assert nutrition_state["meals"]
    assert _food_in_slot(nutrition_state["meals"], "breakfast", "carb")["id"] == "carb"
    assert not _has_any_today_swap(nutrition_state["meals"])

    # Reads do not delete the saved row.
    assert len(ledger.list_nutrition_today_swaps(TODAY, day_type)) == 1

    # Raising the doctor's number again shows the saved swap again.
    high_limit = math.ceil(swapped_protein) + 10
    ledger.upsert_health_condition("kidney_failure", status="saved", doctor_protein_g=high_limit)

    meals_restored = meals.read(ledger, TODAY)
    assert meals_restored["status"] == "ready"
    restored_carb = _food_in_slot(meals_restored["meals"], "breakfast", "carb")
    assert restored_carb["id"] == "high_prot_carb"
    assert restored_carb["today_swap"]["original_id"] == "carb"

    nutrition_restored = nutrition.read(ledger, today=TODAY)
    assert nutrition_restored["state"] == "ready"
    nutr_carb = _food_in_slot(nutrition_restored["meals"], "breakfast", "carb")
    assert nutr_carb["id"] == "high_prot_carb"
    assert nutr_carb["today_swap"]["original_id"] == "carb"


def test_new_safe_today_swap_on_another_part_removes_hidden_row(fresh_store, tmp_path):
    ledger, plan_id, day_type, _swapped_protein = _build_hidden_today_swap_state(fresh_store, tmp_path)
    assert len(ledger.list_nutrition_today_swaps(TODAY, day_type)) == 1

    food_swaps.make_today_swap(
        ledger,
        food_swaps.TodaySwapCommand(
            food_swaps.SwapTarget(plan_id, day_type, "breakfast", "protein"),
            "safe_alt",
            TODAY,
        ),
        TODAY,
    )

    rows = ledger.list_nutrition_today_swaps(TODAY, day_type)
    assert len(rows) == 1
    assert (rows[0]["slot"], rows[0]["role"]) == ("breakfast", "protein")
    assert rows[0]["food"]["id"] == "safe_alt"

    after = meals.read(ledger, TODAY)
    assert after["status"] == "ready"
    protein = _food_in_slot(after["meals"], "breakfast", "protein")
    assert protein["id"] == "safe_alt"
    assert protein["today_swap"]["original_id"] == "protein"
    carb = _food_in_slot(after["meals"], "breakfast", "carb")
    assert carb["id"] == "carb"
    assert "today_swap" not in carb


def test_past_day_apply_today_swaps_keeps_swapped_food(fresh_store, tmp_path):
    ledger, _plan_id, day_type, _swapped_protein = _build_hidden_today_swap_state(fresh_store, tmp_path)
    active = ledger.get_active_nutrition_plan()
    variant = resolve_variant(ledger, active, json.loads(active["meals_json"]), day_type)

    past = apply_today_swaps(ledger, variant, TODAY, day_type, check_restrictions=False)
    past_carb = _food_in_slot(past["meals"], "breakfast", "carb")
    assert past_carb["id"] == "high_prot_carb"
    assert past_carb["today_swap"]["original_id"] == "carb"


def test_player_without_failure_condition_can_make_high_protein_today_swap(fresh_store, tmp_path):
    _seed_swap_catalog(fresh_store, tmp_path)
    ledger = fresh_store.ledger
    assert _setup_player_plan(ledger)["state"] == "ready"
    meals_state = meals.read(ledger, TODAY)
    assert meals_state["status"] == "ready"

    plan_id = meals_state["plan_version_id"]
    day_type = meals_state["day_type"]
    food_swaps.make_today_swap(
        ledger,
        food_swaps.TodaySwapCommand(
            food_swaps.SwapTarget(plan_id, day_type, "breakfast", "carb"),
            "high_prot_carb",
            TODAY,
        ),
        TODAY,
    )

    after = meals.read(ledger, TODAY)
    assert after["status"] == "ready"
    carb = _food_in_slot(after["meals"], "breakfast", "carb")
    assert carb["id"] == "high_prot_carb"
    assert carb["today_swap"]["original_id"] == "carb"
