"""#1267: a saved weekly budget is kept with Low budget on or off, food swaps included.

#1268: the chat never reports meal amounts that were not saved. No test calls a model.
"""

from __future__ import annotations

import json

import pytest
from langchain_core.messages import ToolMessage

from agent import meal_amounts_chat
from agent.assistant_graph import _guard_unverified_food_claims
from core.budget_days import BUDGET_WINDOW_EGP
from core.meal_combinations import food_groups
from core.meal_generator import role_matches
from database.ledger.nutrition_meals import _variant_requests, generate_variants
from service import low_budget, nutrition
from tests.test_1192_low_budget import (  # noqa: F401 - fixture used by name
    MAIN_SLOTS,
    _animal_slots,
    _day,
    _payload,
    _read,
    budget_store,
)
from tests.test_808_routing_swaps import program_store  # noqa: F401 - fixture used by name


def _assert_full_rule(ledger):
    for day in low_budget.DAY_TYPES:
        variant = _day(ledger, day)
        assert {meal["slot"] for meal in variant["meals"]} & set(MAIN_SLOTS) <= set(_animal_slots(ledger, variant))
        assert not nutrition.variants_break_meal_rules(ledger, {day: variant})


def _swap_lunch_protein(ledger, food_id):
    """The active plan and its payload with ``food_id`` swapped in at lunch on both day types.

    The meals are not built yet: built meals carry their swaps themselves.
    """
    active = ledger.get_active_nutrition_plan()
    previous = {**_payload(ledger), "variants": {}, "swaps": {day: {"lunch": {"protein": food_id}} for day in low_budget.DAY_TYPES}}
    return active, previous


def _dear_and_cheap_lunch_protein(ledger):
    """The dearest and the cheapest lunch protein a gram that keep the full rule at lunch."""
    requests = _variant_requests(ledger, json.loads(ledger.get_active_nutrition_plan()["targets_json"]), {}, low_budget=False)[0]
    prices = low_budget.plan_gram_prices(ledger, requests["rest_day"].staples)
    rules = requests["rest_day"].rules
    mains = [
        str(food["id"]) for food in requests["rest_day"].staples
        if role_matches(food, "lunch", "protein") and str(food["id"]) in prices
        and food_groups(rules, food) & {"chicken", "beef", "minced_beef", "white_fish"}
    ]
    assert len(mains) > 1
    ranked = sorted(mains, key=lambda food_id: prices[food_id])
    return ranked[-1], ranked[0]


@pytest.mark.parametrize("extra", [1, 40])
def test_off_keeps_a_budget_above_the_lowest_full_rule_cost(budget_store, extra):  # noqa: F811
    store, ledger = budget_store, budget_store.ledger
    start = _read(ledger, store)
    budget = round(start["minimum_full_rule"]) + extra
    assert budget < start["plan_weekly_cost"]
    low_budget.set_weekly_budget(ledger, store, budget)
    costs = {}
    for button in (False, True, False):
        if button != ledger.get_nutrition_budget()["low_budget"]:
            low_budget.set_low_budget(ledger, store, button)
        state = _read(ledger, store)
        assert state["low_budget"] is button and state["rule_in_force"] == "full"
        assert budget - BUDGET_WINDOW_EGP - 1 <= state["plan_weekly_cost"] <= budget
        assert state["over_budget_by"] == 0
        _assert_full_rule(ledger)
        costs[button] = state["plan_weekly_cost"]
    # This budget does not need the button, so both give the same week.
    assert costs[True] == costs[False]


def test_off_builds_again_when_only_the_budget_changes_and_later_rebuilds_keep_it(budget_store):  # noqa: F811
    store, ledger = budget_store, budget_store.ledger
    full = _read(ledger, store)["minimum_full_rule"]
    low_budget.set_weekly_budget(ledger, store, round(full) + 10)
    version = ledger.get_active_nutrition_plan()["id"]
    low_budget.set_weekly_budget(ledger, store, round(full) + 90)
    assert ledger.get_active_nutrition_plan()["id"] != version
    targets = json.loads(ledger.get_active_nutrition_plan()["targets_json"])
    again = generate_variants(ledger, targets, _payload(ledger))
    assert all(request["day_budget_egp"] > 0 for request in again["generation_requests"].values())
    coach = generate_variants(ledger, targets, {}, low_budget=False)
    assert all(request.get("food_prices") is None for request in coach["generation_requests"].values())


@pytest.mark.parametrize("button", [False, True])
def test_a_dear_swap_never_takes_the_rebuilt_week_over_the_budget(budget_store, button):  # noqa: F811
    store, ledger = budget_store, budget_store.ledger
    budget = round(_read(ledger, store)["minimum_full_rule"]) + 2
    dear, _cheap = _dear_and_cheap_lunch_protein(ledger)
    active, previous = _swap_lunch_protein(ledger, dear)
    choice = {"weekly_budget_egp": budget, "low_budget": button}
    kept, _swaps = _variant_requests(
        ledger, json.loads(active["targets_json"]), previous, budget_choice={"weekly_budget_egp": None, "low_budget": False},
    )
    assert all(request.swaps == {"lunch": {"protein": dear}} for request in kept.values())

    with ledger.ledger_transaction(immediate=True):
        from service.meals import _save_player_meals

        _save_player_meals(ledger, active, previous)
    assert _payload(ledger)["swaps"] == previous["swaps"]
    low_budget._save_choice(ledger, choice, rebuild=True)
    state = _read(ledger, store)
    assert state["over_budget_by"] == 0 and state["plan_weekly_cost"] <= budget
    _assert_full_rule(ledger)


def test_a_swap_that_fits_the_budget_stays(budget_store):  # noqa: F811
    store, ledger = budget_store, budget_store.ledger
    full = _read(ledger, store)["minimum_full_rule"]
    dear, cheap = _dear_and_cheap_lunch_protein(ledger)
    active, previous = _swap_lunch_protein(ledger, cheap)
    requests, swaps = _variant_requests(
        ledger, json.loads(active["targets_json"]), previous,
        budget_choice={"weekly_budget_egp": round(full) + 150, "low_budget": False},
    )
    assert all(swaps[day] == {"lunch": {"protein": cheap}} for day in low_budget.DAY_TYPES)
    assert all(request.swaps == {"lunch": {"protein": cheap}} for request in requests.values())
    # The saved choice belongs to these swaps: other swaps are worked out again.
    _active, dearer = _swap_lunch_protein(ledger, dear)
    requests, swaps = _variant_requests(
        ledger, json.loads(active["targets_json"]), dearer,
        budget_choice={"weekly_budget_egp": round(full) + 1, "low_budget": False},
    )
    assert any(not swaps[day] for day in low_budget.DAY_TYPES)
    assert all(bool(requests[day].swaps) == bool(swaps[day]) for day in low_budget.DAY_TYPES)


# --- the chat --------------------------------------------------------------------

TYPO = "خالي الغدا ٣٠٠ جم رز بس"
CLAIM_AR = "تمام، الغدا دلوقتي 300 جم رز أبيض مطبوخ مع 150 جم صدر دجاج مشوي."


@pytest.mark.parametrize("message", [
    TYPO, "خلي الغدا 300 جم رز", "khaaly el ghada 300 gm roz", "5aaly el ghada 300g roz",
])
def test_misspelled_verbs_are_read_by_code(message):
    request = meal_amounts_chat.parse(message)
    assert request is not None and request.slot == "lunch"
    assert [amount[0] for amount in request.amounts] == [300]


@pytest.mark.parametrize("query, reply, language", [
    (TYPO, CLAIM_AR, "ar"),
    ("الغدا ٣٠٠ جم رز لو سمحت", CLAIM_AR, "ar"),
    ("lunch 300 g rice please", "Done, your lunch is now 300 g rice and 150 g chicken.", "en"),
    ("pls lunch 300g rice", "I updated your lunch to 300 g rice.", "en"),
])
@pytest.mark.parametrize("tools", [[], [ToolMessage(content="{}", tool_call_id="1", name="get_player_nutrition")]])
def test_a_made_up_change_is_never_shown(query, reply, language, tools):
    answer = _guard_unverified_food_claims(reply, query, "", tools, language)
    assert answer != reply
    assert ("haven't changed" in answer) if language == "en" else ("مغيّرتش" in answer)


@pytest.mark.parametrize("query, reply", [
    ("how many calories in 300 g rice at lunch", "300 g of cooked rice has about 390 calories now."),
    ("I had 300 g rice for lunch", "Done, about 390 calories."),
    ("what is my lunch", "Your lunch is now 300 g rice."),
    ("lunch 300 g rice please", "Which rice do you mean, white or brown?"),
])
def test_other_answers_are_left_alone(query, reply):
    assert _guard_unverified_food_claims(reply, query, "", [], "en") == reply


def test_a_food_log_offer_is_left_alone():
    offer = "Lunch: 300 g rice, about 390 calories. Is this right? It is not saved until you confirm now."
    tools = [ToolMessage(content="{}", tool_call_id="1", name="propose_food_log")]
    assert _guard_unverified_food_claims(offer, "lunch 300 g rice", "", tools, "en") == offer
