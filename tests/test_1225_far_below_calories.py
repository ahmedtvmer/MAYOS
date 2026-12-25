"""A day that misses its targets is searched for wider, never left far below its calories (#1225)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from core import meal_generator
from core.meal_generator import generate_meals
from core.meal_limits import MAX_WHOLE_EGGS_PER_DAY, WHOLE_EGG_GRAMS, is_whole_egg
from core.meal_search import Candidate, choose_day, fit_error, wide_fit_error
from tests.test_1176_before_training_meals import _setup
from tests.test_1176_training_snack import _request

EGGS, OTHER = {"id": "egg"}, {"id": "other"}


def _no_milk_vegetarian(meal_count, **fields):
    return _setup(meal_count, "evening", vegetarian=True, allergies=["milk"], **fields)


def _egg_grams(variant):
    return sum(food["grams"] for meal in variant["meals"] for food in meal["foods"] if is_whole_egg(food))


# These days were 1,947 to 1,991 kcal: every kept part of the day used all four eggs before dinner.
@pytest.mark.parametrize(("calories", "protein_g", "meal_count"), [
    (2800, 210, 3), (3000, 225, 3), (2400, 150, 4), (3000, 188, 4),
])
def test_a_vegetarian_without_milk_gets_close_to_the_calories(calories, protein_g, meal_count):
    variant = generate_meals(_request(calories, protein_g, setup=_no_milk_vegetarian(meal_count)))
    assert variant["status"] == "ready"
    assert variant["totals"]["calories"] >= 0.88 * calories
    assert _egg_grams(variant) <= MAX_WHOLE_EGGS_PER_DAY * WHOLE_EGG_GRAMS + 1e-6
    assert not [key for key in variant if key.endswith("_relaxed")]


def test_the_wider_search_keeps_the_doctors_protein_number():
    request = _request(2800, 90, setup=_no_milk_vegetarian(3), protein_ceiling_g=90.0)
    variant = generate_meals(request)
    assert variant["status"] == "ready"
    assert variant["totals"]["protein_g"] <= 90.0 + 1e-6


@pytest.fixture
def searches(monkeypatch):
    """Whether each search of the day was the wide one."""
    wide = []

    def _spy(*args, **options):
        wide.append(options.get("limited_food") is not None)
        return choose_day(*args, **options)

    monkeypatch.setattr(meal_generator, "choose_day", _spy)
    return wide


def test_a_day_on_target_is_never_searched_wider(searches):
    variant = generate_meals(_request(2200, 150))
    assert variant["status"] == "ready" and variant["gap_note"] is None
    assert searches and not any(searches)


def test_only_a_day_still_off_target_is_searched_wider(searches):
    generate_meals(_request(3000, 225, setup=_no_milk_vegetarian(3)))
    assert searches == [False, False, True, True]


def test_low_budget_keeps_its_own_search(searches):
    request = _request(3000, 225, setup=_no_milk_vegetarian(3))
    prices = {str(food["id"]): 0.1 for food in request.staples}
    assert generate_meals(replace(request, food_prices=prices))["status"] == "ready"
    assert searches == []


def _meal(name, calories, egg_grams):
    food = EGGS if egg_grams else OTHER
    return Candidate((calories, 0.0, 0.0, 0.0), 0.0, (name,), ((food, egg_grams or 100.0),))


def _eggs(day):
    return sum(grams for meal in day.choices for food, grams in meal.choices if food is EGGS)


def test_partial_days_with_room_for_a_limited_food_are_kept():
    # Forty close breakfasts use every egg; the best dinner needs eggs too.
    breakfasts = [_meal(f"a{index:02}", 1000.0 + index / 100, 200.0) for index in range(40)]
    breakfasts += [_meal("no eggs", 900.0, 0), _meal("small", 100.0, 0)]
    dinners = [_meal("eggs", 1000.0, 200.0), _meal("salad", 100.0, 0)]
    targets, shares = (2000.0, 0.0, 0.0, 0.0), [(1000.0, 0.0, 0.0, 0.0)] * 2
    options = {"state_allowed": lambda day: _eggs(day) <= 200.0}

    wide, reason = choose_day(
        [breakfasts, dinners], targets, shares,
        limited_food=lambda meal: (sum(grams for food, grams in meal.choices if food is EGGS),), **options,
    )
    assert reason is None and _eggs(wide) <= 200.0
    assert wide.order == (("no eggs",), ("eggs",))
    normal, _reason = choose_day([breakfasts, dinners], targets, shares, **options)
    assert normal.totals[0] < wide.totals[0]


def test_missing_calories_count_more_far_below_the_target():
    targets = (2000.0, 100.0, 200.0, 60.0)
    near, far = (1800.0, 100.0, 200.0, 60.0), (1400.0, 100.0, 200.0, 60.0)
    assert wide_fit_error(near, targets) == pytest.approx(fit_error(near, targets)[0])
    assert wide_fit_error(far, targets) == pytest.approx(fit_error(far, targets)[0] + 0.2)
