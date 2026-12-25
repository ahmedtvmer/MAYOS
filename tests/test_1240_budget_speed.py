"""Ticket #1240: the Food budget opens at once and never runs the same search twice."""

from __future__ import annotations

import json
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace

import pytest

from core import meal_execution, meal_generator
from core.meal_generator import generate_meals, list_budget_days
from database.ledger.nutrition import NutritionPlanVersion
from database.ledger.nutrition_meals import _cheapest_generation_key, _variant_requests, request_inputs
from service import low_budget
from tests.test_1192_low_budget import _day, _read, budget_store  # noqa: F401 - fixture used by name
from tests.test_808_routing_swaps import program_store  # noqa: F401 - fixture used by name


class _CountingPool:
    """Runs the searches in this process and remembers every one."""

    def __init__(self) -> None:
        self._pool = ThreadPoolExecutor(max_workers=1)
        self.requests = []
        self.listed = []
        self.fail = False

    def submit(self, function, request) -> Future:
        (self.listed if function is list_budget_days else self.requests).append(request)
        if self.fail:
            future: Future = Future()
            future.set_exception(RuntimeError("search failed"))
            return future
        return self._pool.submit(function, request)

    def searches(self):
        """Searches for a lowest cost; a day picked for a budget (#1245) is not one."""
        return [
            (request.training_day, bool(request.one_animal_meal))
            for request in self.requests if request.day_budget_egp is None
        ]

    def for_budgets(self):
        return [
            [(request.training_day, bool(request.one_animal_meal)) for request in requests]
            for requests in (self.listed, [r for r in self.requests if r.day_budget_egp is not None])
        ]


@pytest.fixture
def searches(monkeypatch):
    pool = _CountingPool()
    monkeypatch.setattr(meal_execution, "_cheapest_pools", {True: pool, False: pool})
    monkeypatch.setattr(meal_execution, "_completed", type(meal_execution._completed)())
    monkeypatch.setattr(low_budget, "_background", low_budget._BackgroundMinimums())
    yield pool
    pool._pool.shutdown()


ALL_FOUR = [(True, False), (False, False), (True, True), (False, True)]


def test_minimums_and_saved_meals_share_every_search(budget_store, searches):  # noqa: F811
    store, ledger = budget_store, budget_store.ledger
    # The plan was made on an earlier day: its date must not matter to the search.
    active = ledger.get_active_nutrition_plan()
    with ledger.ledger_transaction(immediate=True):
        ledger.save_nutrition_plan(NutritionPlanVersion(
            goal=active["goal"], reason=json.loads(active["goal_reason_data_json"]),
            intensity=active["intensity"], daily_activity=active["daily_activity"],
            targets=json.loads(active["targets_json"]), author=active["author"], provenance=active["provenance"],
            meals=json.loads(active["meals_json"]) if active["meals_json"] else None,
            created_at="2026-01-02T08:00:00+00:00",
        ))
    assert ledger.get_active_nutrition_plan()["created_at"].startswith("2026-01-02")
    state = _read(ledger, store)
    assert searches.searches() == ALL_FOUR

    low_budget.set_low_budget(ledger, store, True)
    low_budget.set_weekly_budget(ledger, store, state["minimum_low_budget"])
    assert _read(ledger, store)["rule_in_force"] == "one_meal"
    assert all(_day(ledger, day)["meals"] for day in low_budget.DAY_TYPES)
    assert searches.searches() == ALL_FOUR
    # Using the budget (#1245) lists each day type's days once and builds each day once.
    assert searches.for_budgets() == [[(True, True), (False, True)]] * 2


def test_first_read_answers_before_the_search_ends(budget_store, searches, monkeypatch):  # noqa: F811
    store, ledger = budget_store, budget_store.ledger
    release = threading.Event()

    def _slow(request):
        assert release.wait(60)
        return generate_meals(request)

    monkeypatch.setattr(meal_execution, "generate_meals", _slow)
    # The plan's own meals are not part of the wait.
    monkeypatch.setattr(meal_execution, "_generation_pool", _DirectPool())
    first = low_budget.read(ledger, store)
    assert first["calculating"] is True
    assert first["minimum_full_rule"] is None and first["minimum_low_budget"] is None
    assert first["plan_weekly_cost"] > 0
    # Reads while it runs join the same job and hold no lock on the ledger.
    assert all(low_budget.read(ledger, store)["calculating"] for _ in range(3))
    ledger.save_nutrition_budget(weekly_budget_egp=900, low_budget=False)
    # Both day types of the first rule, side by side.
    assert searches.searches() == ALL_FOUR[:2]
    release.set()
    done = _read(ledger, store)
    assert done["minimum_low_budget"] <= done["minimum_full_rule"]
    assert searches.searches() == ALL_FOUR


class _DirectPool:
    def submit(self, _function, request) -> Future:
        future: Future = Future()
        future.set_result(generate_meals(request))
        return future


def test_a_failure_shows_the_card_and_is_not_repeated(budget_store, searches, monkeypatch):  # noqa: F811
    store, ledger = budget_store, budget_store.ledger
    searches.fail = True
    for _ in range(3):
        state = _read(ledger, store)
        assert state["calculating"] is False and state["plan_weekly_cost"] > 0
        assert state["minimum_full_rule"] is None and state["minimum_low_budget"] is None
    assert searches.searches() == ALL_FOUR[:2]

    # After the pause it is tried once more.
    searches.fail = False
    now = low_budget.time.monotonic()
    monkeypatch.setattr(low_budget.time, "monotonic", lambda: now + low_budget.FAILED_RETRY_SECONDS + 1)
    assert low_budget.read(ledger, store)["calculating"] is True
    monkeypatch.undo()


def test_a_restart_only_means_calculating_again(budget_store, searches, monkeypatch):  # noqa: F811
    store, ledger = budget_store, budget_store.ledger
    before = _read(ledger, store)
    ledger.conn.execute("DELETE FROM nutrition_budget_minimums")
    ledger.commit_ledger()
    monkeypatch.setattr(low_budget, "_background", low_budget._BackgroundMinimums())
    monkeypatch.setattr(meal_execution, "_completed", type(meal_execution._completed)())
    assert low_budget.read(ledger, store)["calculating"] is True
    assert _read(ledger, store) == before


def test_one_search_key_for_the_same_inputs(budget_store):  # noqa: F811
    ledger = budget_store.ledger
    targets = json.loads(ledger.get_active_nutrition_plan()["targets_json"])
    request = _variant_requests(ledger, targets, {}, low_budget=False)[0]["training_day"]
    request = replace(request, food_prices=low_budget.plan_gram_prices(ledger, request.staples))
    key = _cheapest_generation_key(ledger, "training_day", request)
    assert _cheapest_generation_key(ledger, "training_day", replace(request, swaps={"lunch": {}})) == key
    for change in (
        {"swaps": {"lunch": {"protein": "1"}}}, {"one_animal_meal": True}, {"protein_ceiling_g": 60.0},
    ):
        assert _cheapest_generation_key(ledger, "training_day", replace(request, **change)) != key


def test_the_one_meal_search_starts_from_the_remembered_full_day(budget_store, monkeypatch):  # noqa: F811
    ledger = budget_store.ledger
    targets = json.loads(ledger.get_active_nutrition_plan()["targets_json"])
    request = _variant_requests(ledger, targets, {}, low_budget=False)[0]["training_day"]
    request = replace(request, food_prices=low_budget.plan_gram_prices(ledger, request.staples))
    passes = []
    real = meal_generator.choose_cheapest_day

    def _counted(*args, **kwargs):
        passes.append(kwargs["require_animal"])
        return real(*args, **kwargs)

    monkeypatch.setattr(meal_generator, "choose_cheapest_day", _counted)
    monkeypatch.setattr(meal_generator, "_CHEAPEST_DAYS", {})
    alone = generate_meals(replace(request, one_animal_meal=True))
    assert False in passes and True in passes

    monkeypatch.setattr(meal_generator, "_CHEAPEST_DAYS", {})
    full = generate_meals(request)
    passes.clear()
    assert generate_meals(replace(request, one_animal_meal=True)) == alone
    assert passes and all(passes)
    passes.clear()
    assert generate_meals(request) == full and passes == []


def test_a_request_read_back_from_a_plan_repeats_no_search(budget_store, monkeypatch):  # noqa: F811
    """The minimums ask with no swaps, a rebuild with empty ones and a read with the saved request."""
    ledger = budget_store.ledger
    targets = json.loads(ledger.get_active_nutrition_plan()["targets_json"])
    request = _variant_requests(ledger, targets, {}, low_budget=False)[0]["training_day"]
    request = replace(request, food_prices=low_budget.plan_gram_prices(ledger, request.staples), one_animal_meal=True)
    passes = []
    for name in ("choose_cheapest_day", "priced_days"):
        real = getattr(meal_generator, name)
        monkeypatch.setattr(meal_generator, name, lambda *a, _real=real, _name=name, **k: (
            passes.append(_name) or _real(*a, **k)))
    monkeypatch.setattr(meal_generator, "_CHEAPEST_DAYS", {})
    monkeypatch.setattr(meal_generator, "_BUDGET_DAYS", {})
    amount = list_budget_days(request)[-1][0]
    assert "priced_days" in passes
    passes.clear()
    rebuilt = replace(request, day_budget_egp=amount, swaps={"lunch": {}, "dinner": {}})
    saved = type(request)(**json.loads(json.dumps(request_inputs(rebuilt), sort_keys=True)))
    assert generate_meals(rebuilt) == generate_meals(saved)
    assert passes == []
