"""#1265: a Player sets their own grams for a planned meal in chat.

The new calories and protein are shown first and saved only after yes. A doctor's
protein number is never passed. No test calls a model.
"""

from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from agent import meal_amounts_chat
from core.food_swap import swap_day
from service import food_swaps, meal_amounts, nutrition
from tests.test_1151_food_swap_chat import (  # noqa: F401 - fixtures used by name
    _ask,
    _ensure_rice_in_all_meals,
    _follow,
    _plans,
    program_store,
    swap_store,
)
from tests.test_1241_different_meals import meals_store  # noqa: F401 - fixture used by name

ASK = "edit lunch to be 350 gm rice and 150 gm chicken breast roasted and the same amount of current"


@pytest.fixture
def rice_store(swap_store):  # noqa: F811
    """Rice in every meal, so lunch holds rice and chicken on both day types."""
    _ensure_rice_in_all_meals(swap_store)
    return swap_store


def _lunch(store, slot="lunch"):
    """``{day_type: {food id: grams}}`` of the saved meal."""
    variants = food_swaps.plan_foods(store.ledger)["variants"]
    return {
        day: {food["id"]: food["grams"] for meal in variant["meals"] if meal["slot"] == slot for food in meal["foods"]}
        for day, variant in variants.items()
    }


def _yes(store, monkeypatch, message, *, answer="yes"):
    _state, offer = _ask(store, monkeypatch, message)
    history = [HumanMessage(content=message), AIMessage(content=offer)]
    state, reply = _follow(store, monkeypatch, history, answer)
    return offer, state, reply


@pytest.mark.parametrize("message", [
    ASK,
    "make lunch 350g rice and 150g chicken",
    "chnge launch to rice 350 g and chicken 150 g",
    "set my lunch to 350 grams of rice and 150 chicken",
    "خلي الغدا 350 جرام رز و150 جرام فراخ",
    "خلي الرز 350 جرام والفراخ 150 جرام في الغدا",
    "عدل الغداء ٣٥٠ جم رز و ١٥٠ جم صدور فراخ",
    "5ali el ghada 350 gm roz w 150 gm ferakh",
    "khaly el ghada 350g roz we 150g sodor ferakh",
])
def test_set_amounts_are_previewed_then_saved_exactly(rice_store, monkeypatch, message):
    store = rice_store
    before, dinner, plans = _lunch(store), _lunch(store, "dinner"), _plans(store.ledger)

    offer, state, _reply = _yes(store, monkeypatch, message)

    assert "350" in offer and "150" in offer
    assert state["nutrition_updated"] is True
    after = _lunch(store)
    for day in before:
        assert after[day] == {**before[day], "rice": 350.0, "chicken_breast": 150.0}
    assert _lunch(store, "dinner") == dinner
    assert _plans(store.ledger) != plans


def test_nothing_is_saved_before_yes_or_after_no(rice_store, monkeypatch):
    store = rice_store
    before, plans = _lunch(store), _plans(store.ledger)
    offer, _state, reply = _yes(store, monkeypatch, ASK, answer="no")
    assert "Reply yes to save these amounts" in offer
    assert "kcal" in offer and "g protein" in offer and "a week" in offer
    assert reply == "Okay, I left the amounts as they were. Nothing changed."
    assert _lunch(store) == before and _plans(store.ledger) == plans


def test_an_english_message_gets_an_english_reply_with_an_arabic_app(rice_store, monkeypatch):
    _state, offer = _ask(rice_store, monkeypatch, ASK, display_language="ar")
    assert "Reply yes to save these amounts" in offer


def test_only_the_named_day_changes(rice_store, monkeypatch):
    before = _lunch(rice_store)
    _yes(rice_store, monkeypatch, "set lunch rice to 260 g on rest days")
    after = _lunch(rice_store)
    assert after["rest_day"]["rice"] == 260
    assert after["training_day"] == before["training_day"]


def test_a_food_new_to_the_meal_takes_the_place_of_the_same_part(rice_store, monkeypatch):
    before = _lunch(rice_store)
    offer, _state, _reply = _yes(rice_store, monkeypatch, "make lunch 200 g pasta")
    assert "Pasta (200 g)" in offer
    for day, foods in _lunch(rice_store).items():
        assert foods["pasta"] == 200 and "rice" not in foods
        assert foods["chicken_breast"] == before[day]["chicken_breast"]


@pytest.mark.parametrize("words, meant", [
    ("sodor ferakh", "صدور فراخ"), ("roz", "roz"), ("canned tuna", "canned tuna"), ("sedr ferakh", "صدر فراخ"),
])
def test_two_franco_words_are_read_as_one_food(words, meant):
    # Word by word, "sodor ferakh" would match any chicken in the plan.
    assert meal_amounts_chat._franco_as_arabic(words) == meant


def test_without_a_meal_it_asks_which_one(rice_store, monkeypatch):
    _state, reply = _ask(rice_store, monkeypatch, "make my rice 200 g")
    assert reply.startswith("Which meal should I change?")
    assert rice_store.ledger.get_pending_food_swap() is None


@pytest.mark.parametrize("message, says", [
    ("increase lunch rice by 50 g", "final amount"),
    ("make lunch 2 cups rice and 150 g chicken", "final amount"),
    ("make lunch 5000 g rice", "between 5 and 1000 g"),
    ("make lunch 200 g rice and 100 g qwertyfood", "qwertyfood"),
])
def test_unclear_amounts_change_nothing_and_say_why(rice_store, monkeypatch, message, says):
    plans = _plans(rice_store.ledger)
    _state, reply = _ask(rice_store, monkeypatch, message)
    assert says in reply
    assert rice_store.ledger.get_pending_food_swap() is None and _plans(rice_store.ledger) == plans


@pytest.mark.parametrize("message", [
    "i ate 200g rice for lunch",
    "how many calories in 200g rice",
    "swap rice for 200g pasta",
    "make my protein 150g",
    "make lunch 40g protein",
    "make bench press 100 kg",
    "give me a recipe to make with 200 g rice",
    "كلت 200 جرام رز في الغدا",
    "make lunch at 2 pm",
])
def test_other_messages_are_left_alone(message):
    assert meal_amounts_chat.parse(message) is None


def test_a_doctor_number_is_never_passed(meals_store, monkeypatch):  # noqa: F811
    ledger = meals_store.ledger
    ledger.upsert_health_condition(
        "kidney_failure", status="saved", step=None, offer_id=None, doctor_protein_g=100, language="en",
    )
    assert nutrition.rebuild(ledger, nutrition.rebuild_preview(ledger)["plan_id"])["state"] == "rebuilt"
    plan = food_swaps.plan_foods(ledger)
    changes = [
        {"day_type": day, "slot": "lunch", "role": "protein", "old_id": food["id"], "food_id": food["id"], "grams": 900}
        for day, variant in plan["variants"].items()
        for meal in variant["meals"] if meal["slot"] == "lunch"
        for food in meal["foods"] if food["role"] == "protein"
    ]
    before = _lunch(meals_store)
    assert meal_amounts.preview(ledger, meals_store, changes)["state"] == "protein_cap"
    assert meal_amounts.apply(ledger, plan["plan_id"], changes)["state"] == "protein_cap"
    assert _lunch(meals_store) == before


def test_over_a_protein_limit_the_reply_says_why(rice_store, monkeypatch):
    monkeypatch.setattr(food_swaps, "_player_protein_cap", lambda _ledger: 60)
    before = _lunch(rice_store)
    _state, reply = _ask(rice_store, monkeypatch, "make lunch 900 g chicken")
    assert "over your protein limit" in reply
    assert rice_store.ledger.get_pending_food_swap() is None and _lunch(rice_store) == before


def test_a_plan_changed_after_the_preview_is_not_overwritten(rice_store, monkeypatch):
    ledger = rice_store.ledger
    _state, offer = _ask(rice_store, monkeypatch, ASK)
    plan = food_swaps.plan_foods(ledger)
    assert food_swaps.apply_chat_swaps(
        ledger, rice_store, plan["plan_id"], [{"slot": "dinner", "role": "carb", "food_id": "pasta"}],
    )["state"] == "applied"
    before = _lunch(rice_store)
    history = [HumanMessage(content=ASK), AIMessage(content=offer)]
    _state, reply = _follow(rice_store, monkeypatch, history, "yes")
    assert "nothing was saved" in reply
    assert _lunch(rice_store) == before


def test_a_later_swap_keeps_the_calories_the_player_set(rice_store, monkeypatch):
    _yes(rice_store, monkeypatch, ASK)
    variant = food_swaps.plan_foods(rice_store.ledger)["variants"]["rest_day"]
    lunch = next(meal for meal in variant["meals"] if meal["slot"] == "lunch")
    assert lunch["swap_base"]["totals"] == lunch["totals"]
    pasta = food_swaps.library_food(rice_store.ledger, "pasta")
    swapped = swap_day(variant, [{"slot": "lunch", "role": "carb", "food": pasta}])
    after = next(meal for meal in swapped["meals"] if meal["slot"] == "lunch")
    assert after["totals"]["calories"] == pytest.approx(lunch["totals"]["calories"], rel=0.1)


def test_it_can_be_switched_off(rice_store, monkeypatch):
    monkeypatch.setenv("PLAYER_MEAL_AMOUNTS_ENABLED", "0")
    assert not meal_amounts.feature_enabled()
    assert meal_amounts_chat.route(ASK, rice_store.ledger, rice_store) is None


def test_no_plan_says_so(rice_store, monkeypatch):
    monkeypatch.setattr(food_swaps, "plan_foods", lambda _ledger: {"state": "no_plan"})
    _state, reply = _ask(rice_store, monkeypatch, ASK)
    assert "Nutrition plan" in reply and "Reply yes" not in reply


def test_a_coach_plan_is_never_changed(rice_store, monkeypatch):
    monkeypatch.setattr(nutrition, "coach_holds_nutrition_authority", lambda *_args: True)
    plans = _plans(rice_store.ledger)
    _state, reply = _ask(rice_store, monkeypatch, ASK)
    assert "Coach" in reply and _plans(rice_store.ledger) == plans
