"""Ticket #1245: Low budget builds a plan that uses the budget, not the cheapest possible one."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from core import meal_generator
from core.budget_days import BUDGET_WINDOW_EGP, PricedDay, pick_day, split_week
from core.meal_generator import generate_meals, list_budget_days
from core.meal_search import fit_error
from database.ledger.nutrition_meals import (
    _cheapest_generation_key,
    _generate_normal,
    _variant_requests,
    request_inputs,
)
from service import low_budget, nutrition
from tests.test_1192_low_budget import (  # noqa: F401 - fixture used by name
    MAIN_SLOTS,
    _animal_slots,
    _day,
    _payload,
    _read,
    _targets_met,
    budget_store,
)
from tests.test_808_routing_swaps import program_store  # noqa: F401 - fixture used by name


def _week(days, chosen, counts):
    return sum(counts[name] * chosen[name] for name in days)


# --- sharing the week ------------------------------------------------------------


def test_what_one_day_type_leaves_over_goes_to_the_other():
    days = {
        "training_day": [[50.0, 1, 1, 0.0], [90.0, 1, 1, 0.0]],
        "rest_day": [[40.0, 1, 1, 0.0], [60.0, 1, 1, 0.0], [81.0, 1, 1, 0.0]],
    }
    counts = {"training_day": 4, "rest_day": 3}
    assert split_week(days, counts, 610) == {"training_day": 90.0, "rest_day": 81.0}
    assert split_week(days, counts, 450) == {"training_day": 50.0, "rest_day": 81.0}
    # Below the cheapest week: the cheapest week.
    assert split_week(days, counts, 100) == {"training_day": 50.0, "rest_day": 40.0}


def test_money_goes_to_lunch_then_dinner_then_variety():
    counts = {"rest_day": 7}
    lunch, dinner = [50.0, 1, 0, 3.0], [50.5, 0, 1, 0.0]
    both, dull, varied = [51.0, 1, 1, 3.0], [51.5, 1, 1, 9.0], [50.2, 1, 1, 1.0]
    assert split_week({"rest_day": [lunch, dinner]}, counts, 358) == {"rest_day": 50.0}
    assert split_week({"rest_day": [lunch, dinner, both]}, counts, 358) == {"rest_day": 51.0}
    assert split_week({"rest_day": [lunch, dinner, both, dull, varied]}, counts, 362) == {"rest_day": 50.2}
    # Animal protein never costs the 20 EGP window, and nothing near it means the closest below.
    assert split_week({"rest_day": [[40.0, 1, 1, 0.0], dinner]}, counts, 358) == {"rest_day": 50.5}
    assert split_week({"rest_day": [[40.0, 1, 1, 0.0], [44.0, 1, 1, 5.0]]}, counts, 358) == {"rest_day": 44.0}


def test_the_day_follows_its_amount():
    days = [
        PricedDay(40.0, False, True, 0.0, None), PricedDay(45.0, True, False, 0.0, None),
        PricedDay(50.0, False, False, 0.0, None),
    ]
    assert pick_day(days, 50.0).cost == 50.0
    assert pick_day(days, 49.0).cost == 45.0
    assert pick_day(days, 44.0).cost == 40.0
    assert pick_day(days, 10.0).cost == 40.0


# --- the plan --------------------------------------------------------------------


def _normal_cost(ledger):
    targets = json.loads(ledger.get_active_nutrition_plan()["targets_json"])
    requests = _variant_requests(ledger, targets, {}, low_budget=False)[0]
    prices = low_budget.plan_gram_prices(ledger, requests["training_day"].staples)
    return low_budget._Minimums(ledger, requests, prices).normal_cost()


def test_the_plan_ends_just_under_the_budget(budget_store):  # noqa: F811
    store, ledger = budget_store, budget_store.ledger
    start = _read(ledger, store)
    targets = json.loads(ledger.get_active_nutrition_plan()["targets_json"])
    normal = _normal_cost(ledger)
    low, full = start["minimum_low_budget"], start["minimum_full_rule"]
    assert low < full < normal
    low_budget.set_low_budget(ledger, store, True)
    animal_meals = []
    for budget in (low + (full - low) * 0.5, full + (normal - full) * 0.3, full + (normal - full) * 0.7):
        budget = round(budget)
        low_budget.set_weekly_budget(ledger, store, budget)
        state = _read(ledger, store)
        assert budget - BUDGET_WINDOW_EGP <= state["plan_weekly_cost"] <= budget
        assert state["over_budget_by"] == 0
        # The two lowest costs do not move with the budget.
        assert (state["minimum_full_rule"], state["minimum_low_budget"]) == (full, low)
        assert state["rule_in_force"] == ("full" if full <= budget else "one_meal")
        variants = {day: _day(ledger, day) for day in low_budget.DAY_TYPES}
        assert not nutrition.variants_break_meal_rules(ledger, variants)
        for day, variant in variants.items():
            _targets_met(variant, targets.get(day) or targets.get("daily") or targets)
        animal_meals.append(sum(len(_animal_slots(ledger, variant)) for variant in variants.values()))
        if full <= budget:
            for variant in variants.values():
                main = {meal["slot"] for meal in variant["meals"]} & set(MAIN_SLOTS)
                assert main <= set(_animal_slots(ledger, variant))
    assert animal_meals == sorted(animal_meals)


def test_a_budget_above_the_normal_plan_keeps_the_normal_plan(budget_store):  # noqa: F811
    store, ledger = budget_store, budget_store.ledger
    before = _read(ledger, store)
    normal_days = {day: _day(ledger, day)["meals"] for day in low_budget.DAY_TYPES}
    low_budget.set_weekly_budget(ledger, store, round(_normal_cost(ledger)) + 300)
    low_budget.set_low_budget(ledger, store, True)
    state = _read(ledger, store)
    assert state["low_budget"] is True and state["rule_in_force"] == "full" and state["over_budget_by"] == 0
    assert state["plan_weekly_cost"] == before["plan_weekly_cost"]
    assert {day: _day(ledger, day)["meals"] for day in low_budget.DAY_TYPES} == normal_days
    # Still the same plan: nothing to rebuild.
    version = ledger.get_active_nutrition_plan()["id"]
    low_budget.set_weekly_budget(ledger, store, round(_normal_cost(ledger)) + 400)
    assert ledger.get_active_nutrition_plan()["id"] == version


def test_a_budget_below_the_lowest_cost_gives_the_lowest_cost(budget_store):  # noqa: F811
    store, ledger = budget_store, budget_store.ledger
    low_budget.set_weekly_budget(ledger, store, 50)
    low_budget.set_low_budget(ledger, store, True)
    state = _read(ledger, store)
    assert state["plan_weekly_cost"] == pytest.approx(state["minimum_low_budget"], abs=0.05)
    assert state["over_budget_by"] == pytest.approx(state["plan_weekly_cost"] - 50)


def test_no_budget_keeps_the_cheapest_plan_and_the_old_keys(budget_store):  # noqa: F811
    store, ledger = budget_store, budget_store.ledger
    low_budget.set_low_budget(ledger, store, True)
    state = _read(ledger, store)
    assert state["plan_weekly_cost"] == pytest.approx(state["minimum_full_rule"], abs=0.05)
    pinned = _payload(ledger)["generation_requests"]
    assert all("day_budget_egp" not in request for request in pinned.values())
    low_budget.set_weekly_budget(ledger, store, round(state["minimum_full_rule"]) + 60)
    pinned = _payload(ledger)["generation_requests"]
    assert all(request["day_budget_egp"] > 0 for request in pinned.values())


def test_the_budget_is_part_of_the_search_key(budget_store):  # noqa: F811
    ledger = budget_store.ledger
    request = _priced_request(ledger)
    key = _cheapest_generation_key(ledger, "rest_day", request)
    keys = {
        _cheapest_generation_key(ledger, "rest_day", replace(request, day_budget_egp=amount)) for amount in (60.0, 61.0)
    }
    assert len(keys) == 2 and key not in keys
    assert "day_budget_egp" not in request_inputs(request)


def _priced_request(ledger):
    targets = json.loads(ledger.get_active_nutrition_plan()["targets_json"])
    request = _variant_requests(ledger, targets, {}, low_budget=False)[0]["rest_day"]
    return replace(request, food_prices=low_budget.plan_gram_prices(ledger, request.staples))


def test_one_search_lists_the_days_for_every_budget(budget_store, monkeypatch):  # noqa: F811
    ledger = budget_store.ledger
    request = _priced_request(ledger)
    monkeypatch.setattr(meal_generator, "_BUDGET_DAYS", {})
    listed = []
    real = meal_generator.priced_days
    monkeypatch.setattr(meal_generator, "priced_days", lambda *a, **k: listed.append(1) or real(*a, **k))
    days = list_budget_days(request)
    cheapest = generate_meals(request)
    assert days[0][0] == pytest.approx(low_budget._day_cost(cheapest, request.food_prices))
    keys = ("calories", "protein_g", "carbs_g", "fat_g")
    wanted = [request.targets[key] for key in keys]
    gap = fit_error([cheapest["totals"][key] for key in keys], wanted)[0]
    for cost, _lunch, _dinner, _quality in days[:: max(1, len(days) // 12)]:
        day = generate_meals(replace(request, day_budget_egp=cost))
        assert "budget_days" not in day
        assert low_budget._day_cost(day, request.food_prices) == pytest.approx(cost)
        assert fit_error([day["totals"][key] for key in keys], wanted)[0] <= gap + 1e-9
        assert not nutrition.variants_break_meal_rules(ledger, {"rest_day": day})
    assert listed == [1]


def test_a_stricter_doctor_number_holds_at_every_cost(budget_store):  # noqa: F811
    request = _priced_request(budget_store.ledger)
    ceiling = 70.0
    targets = {**request.targets, "protein_g": 65, "carbs_g": request.targets["carbs_g"] + request.targets["protein_g"] - 65}
    request = replace(request, protein_ceiling_g=ceiling, targets=targets)
    days = list_budget_days(request)
    for cost, *_rest in days[:: max(1, len(days) // 10)]:
        assert generate_meals(replace(request, day_budget_egp=cost))["totals"]["protein_g"] <= ceiling + 1e-6


def test_the_normal_builder_ignores_the_budget_field(budget_store):  # noqa: F811
    ledger = budget_store.ledger
    request = replace(_priced_request(ledger), food_prices=None)
    assert generate_meals(replace(request, day_budget_egp=40.0)) == _generate_normal(
        ledger, "2026-01-01", "rest_day", request, [],
    )
