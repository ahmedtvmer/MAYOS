"""Weekly food budget and the Low budget button (#1192).

The button's only source of truth is the ledger row. Code decides which rule is
in force for the whole week:

- animal protein in every main meal;
- button on and the cheapest such plan costs more than the budget: animal protein
  in at least one meal a day, but only when that is cheaper.

A saved budget is kept with the button on or off (#1267). The plan uses it
(#1245): it ends at or just under the budget, and the normal plan is kept when it
costs no more. A food swap from the earlier plan is carried over only when the
week still fits the budget with it. Without a budget the button gives the cheapest
plan, and off is the normal builder.

The assistant model is told nothing about any of this.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from typing import Any

from core.budget_days import split_week
from core.meal_generator import MealGenerationInput
from database.food_library.lookup import FoodLookupMixin
from database.registry.player_food_prices import RegistryPlayerFoodPricesMixin
from utils.env_flags import env_flag

LOW_BUDGET_ENV = "LOW_BUDGET_ENABLED"
MIN_WEEKLY_BUDGET_EGP = 50
MAX_WEEKLY_BUDGET_EGP = 20_000
logger = logging.getLogger(__name__)
#: A failed calculation is not tried again for the same inputs before this.
FAILED_RETRY_SECONDS = 15 * 60
DAY_TYPES = ("training_day", "rest_day")


class LowBudgetError(ValueError):
    """A refused budget change, with the message code the app translates."""

    def __init__(self, message: str, message_code: str, status_code: int = 409) -> None:
        self.message_code = message_code
        self.status_code = status_code
        super().__init__(message)


def _pro_required() -> LowBudgetError:
    return LowBudgetError(
        "The food budget is part of Lifter Pro.", "nutrition_budget.pro_required.v1", 403,
    )


def _meals_unavailable() -> LowBudgetError:
    return LowBudgetError(
        "MAYOS couldn't build these meals, so your plan stays as it was.",
        "nutrition_budget.meals_unavailable.v1",
    )


_STATE_ERRORS = {
    "coach_plan": ("Your Coach sets your meals.", "nutrition_budget.coach_plan.v1", 403),
    "no_plan": ("Set up your Nutrition plan first.", "nutrition_budget.no_plan.v1", 409),
    "blocked": ("Your Nutrition plan is on hold.", "nutrition_budget.plan_on_hold.v1", 409),
    "meals": ("Turn on planned meals first.", "nutrition_budget.meals_off.v1", 409),
    "no_prices": ("There are no food prices for this plan yet.", "nutrition_budget.no_prices.v1", 409),
}


# --- who may use it -----------------------------------------------------------


def feature_enabled() -> bool:
    return env_flag(LOW_BUDGET_ENV, True)


def lifter_has_pro(ledger: Any) -> bool:
    """The effective Lifter plan, read for the account that owns this ledger."""
    from service.plans import CAPABILITY_LIFTER, DEFAULT_STATUS, PLAN_PRO, lifter_closed_trial_override

    if lifter_closed_trial_override():
        return True
    row = ledger.conn.execute(
        "SELECT p.plan, p.status FROM catalog.account_plans p"
        " JOIN catalog.accounts a ON a.account_id = p.account_id"
        " WHERE a.ledger_id = ? AND a.status = 'active' AND a.deleted_at IS NULL AND a.is_player = 1"
        " AND p.capability = ?",
        (str(ledger.ledger_id), CAPABILITY_LIFTER),
    ).fetchone()
    return row is not None and row[0] == PLAN_PRO and row[1] == DEFAULT_STATUS


def available(ledger: Any) -> bool:
    return feature_enabled() and lifter_has_pro(ledger)


# --- prices -------------------------------------------------------------------


class _AttachedCatalogPrices(FoodLookupMixin, RegistryPlayerFoodPricesMixin):
    """The catalog's price reads over the ledger's own attached connection.

    The builder runs below the request layer and has no registry store, so it
    reads the same tables through the same methods. Read-only.
    """

    def __init__(self, ledger: Any) -> None:
        self.catalog_conn = ledger.conn
        self._catalog_lock = threading.RLock()

    def ensure_account_schema(self) -> None:
        return None


def plan_gram_prices(ledger: Any, staples: list[dict[str, Any]]) -> dict[str, float]:
    """EGP per plan gram for every staple with a known price, in the usual price order."""
    from service.food_budget import resolved_prices

    portions = {str(food["id"]): food.get("portion_grams") for food in staples}
    prices: dict[str, float] = {}
    for food_id, price in resolved_prices(ledger, _AttachedCatalogPrices(ledger), list(portions)).items():
        if price["unit"] == "kg":
            prices[food_id] = float(price["price_egp"]) / 1000.0
        elif float(portions.get(food_id) or 0) > 0:
            prices[food_id] = float(price["price_egp"]) / float(portions[food_id])
    return prices


# --- the two lowest weekly costs ----------------------------------------------


def _without_swaps(request: MealGenerationInput) -> MealGenerationInput:
    return replace(request, swaps={}, swap_foods={}, food_prices=None, one_animal_meal=None)


def _day_cost(variant: dict[str, Any], prices: dict[str, float]) -> float:
    return sum(
        round(prices.get(str(food["id"]), 0.0) * float(food["grams"]), 2)
        for meal in variant["meals"] for food in meal["foods"]
    )


class _Searches:
    """What the day searches need, detached from the ledger connection.

    The background thread uses it after the request, and its ledger handle, are gone.
    """

    def __init__(self, ledger: Any, requests: dict[str, MealGenerationInput], prices: dict[str, float]) -> None:
        from database.ledger.nutrition_meals import _cheapest_generation_key, day_type_days_per_week

        self.days = {
            day_type: days for day_type in requests if (days := day_type_days_per_week(ledger, day_type)) > 0
        }
        self.prices = prices
        self.solves: dict[bool, dict[str, tuple[MealGenerationInput, str]]] = {}
        for one_meal in (False, True):
            solves = {
                day_type: replace(requests[day_type], food_prices=prices, one_animal_meal=one_meal or None)
                for day_type in self.days
            }
            self.solves[one_meal] = {
                day_type: (request, _cheapest_generation_key(ledger, day_type, request))
                for day_type, request in solves.items()
            }

    def weekly_cost(self, one_meal: bool) -> float | None:
        """``None`` when no plan fits this Player under that rule."""
        from core.meal_execution import generate_days_bounded

        total = 0.0
        for day_type, variant in generate_days_bounded(self.solves[one_meal]).items():
            if variant.get("status") != "ready":
                return None
            total += self.days[day_type] * _day_cost(variant, self.prices)
        return round(total, 2)

    def budget_days(self, one_meal: bool) -> dict[str, list]:
        """The days a weekly budget can choose from per day type; empty for a day that has none (#1245)."""
        from core.meal_execution import list_budget_days_bounded

        return list_budget_days_bounded(self.solves[one_meal])


class _BackgroundMinimums:
    """The two lowest costs, worked out after the response has gone (#1240).

    One thread for every Player, so at most one of these searches is queued before
    a Player who is saving. A result waits here until the next read stores it; a
    restart loses it and the next read asks again.
    """

    _KEPT = 256

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="budget-minimums")
        self._jobs: OrderedDict[str, dict[str, Any]] = OrderedDict()

    def ask(self, name: str, searches: _Searches) -> dict[str, Any]:
        """The job for these inputs, started when there is none: ``running``, ``ready`` or ``failed``."""
        with self._lock:
            job = self._jobs.get(name)
            if job is not None and job["state"] == "failed" and time.monotonic() >= job["retry_at"]:
                job = None
            if job is None:
                job = {"state": "running", "costs": {}}
                self._jobs[name] = job
                self._drop_finished()
                self._pool.submit(self._run, job, searches)
            self._jobs.move_to_end(name)
            return {**job, "costs": dict(job["costs"])}

    def _drop_finished(self) -> None:
        for name in [name for name, job in self._jobs.items() if job["state"] != "running"]:
            if len(self._jobs) <= self._KEPT:
                return
            del self._jobs[name]

    def _run(self, job: dict[str, Any], searches: _Searches) -> None:
        try:
            for name, one_meal in (("full", False), ("one_meal", True)):
                cost = searches.weekly_cost(one_meal)
                with self._lock:
                    job["costs"][name] = cost
            with self._lock:
                job["state"] = "ready"
        except Exception:
            logger.exception("The lowest food budget costs could not be calculated.")
            with self._lock:
                job.update(state="failed", retry_at=time.monotonic() + FAILED_RETRY_SECONDS)


_background = _BackgroundMinimums()


class _Minimums:
    """Lowest weekly cost under each rule for one set of inputs, kept in the ledger."""

    def __init__(self, ledger: Any, requests: dict[str, MealGenerationInput], prices: dict[str, float]) -> None:
        from database.ledger.nutrition_meals import (
            MEAL_GENERATION_CACHE_VERSION,
            day_type_days_per_week,
            request_inputs_to_hash,
        )

        self.handle = ledger
        self.requests = {day_type: _without_swaps(request) for day_type, request in requests.items()}
        #: The day types that carry food swaps over, with them (#1267).
        self.swapped = {
            day_type: replace(request, food_prices=None, one_animal_meal=None)
            for day_type, request in requests.items() if any((request.swaps or {}).values())
        }
        self.prices = prices
        days = {day_type: day_type_days_per_week(ledger, day_type) for day_type in self.requests}
        self.key = hashlib.sha256(json.dumps(
            {
                "version": MEAL_GENERATION_CACHE_VERSION, "prices": prices, "days": days,
                "requests": {day_type: request_inputs_to_hash(request) for day_type, request in self.requests.items()},
            },
            sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        ).encode("utf-8")).hexdigest()
        self.costs = ledger.get_nutrition_budget_minimums(self.key)

    def _searches(self) -> _Searches:
        return _Searches(self.handle, self.requests, self.prices)

    def _store(self) -> None:
        if not self.handle.conn.execute("PRAGMA query_only").fetchone()[0]:
            self.handle.save_nutrition_budget_minimums(self.key, self.costs)

    def weekly_cost(self, *, one_meal: bool) -> float | None:
        """``None`` when no plan fits this Player under that rule. Waits for the search."""
        name = "one_meal" if one_meal else "full"
        if name not in self.costs:
            self.costs[name] = self._solve(one_meal)
            self._store()
        return self.costs[name]

    def _solve(self, one_meal: bool) -> float | None:
        return self._searches().weekly_cost(one_meal)

    def in_background(self) -> str:
        """Fill ``costs`` without waiting: ``ready``, ``running`` or ``failed``."""
        from database.ledger.nutrition_meals import _ledger_database_identity

        names = {"full", "one_meal"}
        if names <= set(self.costs):
            return "ready"
        name = f"{self.handle.ledger_id}:{_ledger_database_identity(self.handle)}:{self.key}"
        job = _background.ask(name, self._searches())
        if set(job["costs"]) - set(self.costs):
            self.costs.update(job["costs"])
            self._store()
        return job["state"]

    def relaxed_is_needed(self, weekly_budget: float | None) -> bool:
        """The one place that decides the rule in force while the button is on."""
        if weekly_budget is None or not any(request.animal_protein_rule for request in self.requests.values()):
            return False
        full = self.weekly_cost(one_meal=False)
        if full is None or full <= weekly_budget:
            return False
        relaxed = self.weekly_cost(one_meal=True)
        return relaxed is not None and relaxed < full

    def normal_cost(self) -> float | None:
        """Weekly cost of the normal plan; ``None`` when it has no meals or a food without a price."""
        if "normal" not in self.costs:
            self.costs["normal"] = self._normal_week(self.requests, self.prices)
            self._store()
        return self.costs["normal"]

    def _normal_week(self, requests: dict[str, MealGenerationInput], prices: dict[str, float]) -> float | None:
        from database.ledger.nutrition_meals import _generate_normal, day_type_days_per_week

        total = 0.0
        for day_type, request in requests.items():
            variant = _generate_normal(self.handle, date.today().isoformat(), day_type, request, [])
            foods = [food for meal in variant.get("meals") or () for food in meal["foods"]]
            if not foods or any(str(food["id"]) not in prices for food in foods):
                return None
            total += day_type_days_per_week(self.handle, day_type) * _day_cost(variant, prices)
        return round(total, 2)

    def _swap_prices(self) -> dict[str, float]:
        """``prices`` with the swapped-in foods that are not staples, when their price is known."""
        foods = [food for request in self.swapped.values() for food in (request.swap_foods or {}).values()]
        return {**plan_gram_prices(self.handle, foods), **self.prices} if foods else self.prices

    def plan_for(self, weekly_budget: float, *, low_budget: bool = True) -> dict[str, dict[str, Any]]:
        """The builder fields per day type that keep ``weekly_budget``; empty for the normal plan (#1245).

        A day whose carried-over swaps do not fit the budget gets empty ``swaps`` (#1267).
        """
        asked = {
            "weekly_budget_egp": weekly_budget, "low_budget": bool(low_budget),
            "swaps": {day_type: request.swaps for day_type, request in self.swapped.items()},
        }
        saved = self.costs.get("plan")
        if saved is None or any(saved.get(name) != value for name, value in asked.items()):
            saved = {**asked, **self._choose(weekly_budget, low_budget)}
            self.costs["plan"] = saved
            self._store()
        if saved["normal"]:
            return {}
        kept = set(saved["kept_swaps"])
        swap_prices = self._swap_prices() if kept else self.prices
        return {
            day_type: {
                "food_prices": swap_prices if day_type in kept else self.prices,
                "one_animal_meal": saved["one_meal"] or None,
                "day_budget_egp": saved["days"].get(day_type),
                **({"swaps": {}, "swap_foods": {}} if day_type in self.swapped and day_type not in kept else {}),
            }
            for day_type in self.requests
        }

    def _choose(self, weekly_budget: float, low_budget: bool) -> dict[str, Any]:
        one_meal = low_budget and self.relaxed_is_needed(weekly_budget)
        full = self.weekly_cost(one_meal=False)
        normal_plan = {"normal": True, "one_meal": False, "days": {}, "kept_swaps": sorted(self.swapped)}
        if not one_meal:
            if full is None and not low_budget:
                # No priced plan follows the full rule, so there is nothing to choose from.
                return normal_plan
            if full is not None and full <= weekly_budget and self._normal_fits(weekly_budget):
                return normal_plan
        days, counts, kept = self._days_within(weekly_budget, one_meal)
        # A menu that is on no weekday costs nothing, but should look like the other.
        spread = {day_type: round(weekly_budget / 7, 2) for day_type in self.requests}
        chosen = {**spread, **split_week(days, counts, weekly_budget)} if days and all(days.values()) else {}
        return {"normal": False, "one_meal": one_meal, "days": chosen, "kept_swaps": sorted(kept)}

    def _normal_fits(self, weekly_budget: float) -> bool:
        cost = self.normal_cost() if not self.swapped else self._normal_week(
            {**self.requests, **self.swapped}, self._swap_prices(),
        )
        return cost is not None and cost <= weekly_budget

    def _days_within(self, weekly_budget: float, one_meal: bool) -> tuple[dict[str, list], dict[str, int], set[str]]:
        """The days to choose from, their days a week and the day types that keep their swaps.

        Swaps stay on as many day types as the budget allows (#1267).
        """
        def _fits(days: dict[str, list]) -> bool:
            return all(days.values()) and round(
                sum(counts[day_type] * rows[0][0] for day_type, rows in days.items()), 2,
            ) <= weekly_budget + 0.005

        searches = self._searches()
        counts = searches.days
        unused = {day_type for day_type in self.swapped if day_type not in counts}
        swapped = _Searches(self.handle, self.swapped, self._swap_prices()).budget_days(one_meal) if self.swapped else {}
        if swapped and len(swapped) == len(counts) and _fits(swapped):
            return swapped, counts, set(self.swapped)
        plain = searches.budget_days(one_meal)
        choices = [set(swapped), *({day_type} for day_type in swapped)] if len(swapped) > 1 else [set(swapped)]
        for kept in choices:
            days = {day_type: swapped[day_type] if day_type in kept else rows for day_type, rows in plain.items()}
            if kept and _fits(days):
                return days, counts, kept | unused
        return plain, counts, unused


def builder_fields(
    ledger: Any,
    base_requests: Callable[[], dict[str, MealGenerationInput]],
    *,
    choice: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """The extra ``MealGenerationInput`` fields per day type, empty for the normal builder.

    ``choice`` replaces the saved choice, so a change can be solved before it is saved.
    """
    chosen = choice if choice is not None else ledger.get_nutrition_budget()
    weekly_budget = chosen["weekly_budget_egp"]
    if not (chosen["low_budget"] or weekly_budget is not None) or not available(ledger):
        return {}
    requests = base_requests()
    first = next(iter(requests.values()))
    if first.rules is None:
        return {}
    prices = plan_gram_prices(ledger, first.staples)
    if not prices:
        return {}
    if weekly_budget is not None:
        return _Minimums(ledger, requests, prices).plan_for(weekly_budget, low_budget=chosen["low_budget"])
    return {day_type: {"food_prices": prices, "one_animal_meal": None} for day_type in requests}


def _built_with(fields: dict[str, Any]) -> tuple[bool, bool, float | None, bool]:
    """What the option adds to a day's builder inputs, to tell whether a plan would change.

    Different meals (#1241) were checked against the budget of that day, so a new one builds again.
    """
    return (
        bool(fields.get("food_prices")), bool(fields.get("one_animal_meal")), fields.get("day_budget_egp"),
        bool(fields.get("avoid_proteins")),
    )


# --- reading and changing it --------------------------------------------------


def _active(ledger: Any) -> tuple[Any, dict[str, Any] | None]:
    active = ledger.get_active_nutrition_plan()
    payload = json.loads(active["meals_json"]) if active is not None and active["meals_json"] else None
    return active, payload


def rule_in_force(payload: dict[str, Any] | None) -> str:
    requests = ((payload or {}).get("generation_requests") or {}).values()
    return "one_meal" if any(request.get("one_animal_meal") for request in requests) else "full"


def read(ledger: Any, store: Any) -> dict[str, Any]:
    """What the Nutrition tab shows.

    The two minimums take seconds after a change, so they are worked out in the
    background; ``calculating`` asks the app to read again.
    """
    from database.ledger.nutrition_meals import _variant_requests
    from service.food_budget import resolved_prices, weekly_food_cost

    active, _payload = _active(ledger)
    cost = weekly_food_cost(ledger, store)
    coach_plan = active is not None and active["author"] == "Coach"
    state = "coach_plan" if coach_plan and cost["state"] != "blocked" else cost["state"]
    plan_foods = {
        str(line["food_id"]) for day in (cost.get("day_costs") or {}).values() for line in day["lines"]
    }
    result: dict[str, Any] = {
        "available": state != "coach_plan" and available(ledger),
        "state": state,
        "weekly_budget_egp": None,
        "low_budget": False,
        "plan_weekly_cost": cost.get("weekly") if cost["state"] == "ready" else None,
        "minimum_full_rule": None,
        "minimum_low_budget": None,
        "rule_in_force": "full",
        "over_budget_by": None,
        "unpriced": [{"name": name, "arabic_name": arabic} for name, arabic in _unpriced_names(cost)],
        "stale_prices": any(
            price["stale"] for price in resolved_prices(ledger, store, sorted(plan_foods)).values()
        ),
        "calculating": False,
    }
    if not result["available"]:
        return result
    chosen = ledger.get_nutrition_budget()
    result["weekly_budget_egp"] = chosen["weekly_budget_egp"]
    result["low_budget"] = chosen["low_budget"]
    if state != "ready":
        return result
    # The cost read may have pinned the plan's meals for the first time.
    active, payload = _active(ledger)
    result["rule_in_force"] = rule_in_force(payload)
    if chosen["weekly_budget_egp"] is not None:
        result["over_budget_by"] = round(max(0.0, cost["weekly"] - chosen["weekly_budget_egp"]), 2)
    requests, _swaps = _variant_requests(ledger, json.loads(active["targets_json"]), {}, low_budget=False)
    prices = plan_gram_prices(ledger, requests["training_day"].staples)
    if requests["training_day"].rules is not None and prices:
        minimums = _Minimums(ledger, requests, prices)
        # A failed calculation shows the card without the numbers.
        result["calculating"] = minimums.in_background() == "running"
        result["minimum_full_rule"] = minimums.costs.get("full")
        if not result["calculating"]:
            known = [cost for name in ("full", "one_meal") if (cost := minimums.costs.get(name)) is not None]
            result["minimum_low_budget"] = min(known) if known else None
    return result


def _unpriced_names(cost: dict[str, Any]) -> list[tuple[str, str | None]]:
    names, arabic = cost.get("unpriced") or [], cost.get("unpriced_ar") or []
    return [(name, arabic[index] if len(arabic) == len(names) else None) for index, name in enumerate(names)]


def _require_changeable(ledger: Any, store: Any) -> None:
    from service.food_budget import weekly_food_cost

    if not feature_enabled():
        raise LowBudgetError(
            "The food budget isn't available right now.", "nutrition_budget.not_available.v1",
        )
    if not lifter_has_pro(ledger):
        raise _pro_required()
    active, _payload = _active(ledger)
    if active is not None and active["author"] == "Coach":
        raise LowBudgetError(*_STATE_ERRORS["coach_plan"])
    state = weekly_food_cost(ledger, store)["state"]
    if state != "ready":
        raise LowBudgetError(*_STATE_ERRORS[state])


def _rebuilt_payload(ledger: Any, active: Any, choice: dict[str, Any]) -> dict[str, Any]:
    """Fresh meals for both day types under ``choice``; the Player's allowed swaps carry over."""
    from database.ledger.nutrition_meals import (
        generate_variants,
        resolve_variant,
        search_cheapest_days,
        sync_payload_swaps,
    )

    previous = json.loads(active["meals_json"]) if active["meals_json"] else {}
    payload = generate_variants(ledger, json.loads(active["targets_json"]), previous, budget_choice=choice)
    search_cheapest_days(ledger, active, payload)
    for day_type in DAY_TYPES:
        variant = resolve_variant(ledger, active, payload, day_type)
        if variant.get("status") != "ready" or not variant.get("meals"):
            raise _meals_unavailable()
        payload["variants"][day_type] = variant
        sync_payload_swaps(payload, day_type, variant)
    return payload


def _save_choice(ledger: Any, choice: dict[str, Any], *, rebuild: bool) -> None:
    """Save the choice and, when asked, its meals: both or neither."""
    from service.meals import _save_player_meals

    if rebuild:
        # Solving takes seconds, so it happens before the ledger is locked; the
        # transaction then finds the same answers in the builder's cache.
        _rebuilt_payload(ledger, ledger.get_active_nutrition_plan(), choice)
    with ledger.ledger_transaction(immediate=True):
        ledger.save_nutrition_budget(
            weekly_budget_egp=choice["weekly_budget_egp"], low_budget=choice["low_budget"],
        )
        if rebuild:
            active = ledger.get_active_nutrition_plan()
            if active is None or active["author"] != "Player":
                raise LowBudgetError(*_STATE_ERRORS["coach_plan" if active is not None else "no_plan"])
            _save_player_meals(ledger, active, _rebuilt_payload(ledger, active, choice))


def set_weekly_budget(ledger: Any, store: Any, weekly_budget_egp: float | None) -> None:
    """Save the weekly budget and rebuild when the meals for it change, with the button on or off (#1267)."""
    from database.ledger.nutrition_meals import _variant_requests

    if weekly_budget_egp is not None and not (
        MIN_WEEKLY_BUDGET_EGP <= weekly_budget_egp <= MAX_WEEKLY_BUDGET_EGP
    ):
        raise ValueError("The weekly budget must be between 50 and 20,000 EGP.")
    _require_changeable(ledger, store)
    current = ledger.get_nutrition_budget()
    if current["weekly_budget_egp"] == weekly_budget_egp:
        return
    choice = {"weekly_budget_egp": weekly_budget_egp, "low_budget": current["low_budget"]}
    active, payload = _active(ledger)
    fields = builder_fields(
        ledger,
        lambda: _variant_requests(ledger, json.loads(active["targets_json"]), payload or {}, low_budget=False)[0],
        choice=choice,
    )
    pinned = (payload or {}).get("generation_requests") or {}
    rebuild = any(
        _built_with(fields.get(day_type) or {}) != _built_with(pinned.get(day_type) or {})
        or "swaps" in (fields.get(day_type) or {})
        for day_type in DAY_TYPES
    )
    _save_choice(ledger, choice, rebuild=rebuild)


def set_low_budget(ledger: Any, store: Any, enabled: bool) -> None:
    """Turn the button on or off and rebuild the plan with it; the same tap twice changes nothing."""
    _require_changeable(ledger, store)
    current = ledger.get_nutrition_budget()
    if current["low_budget"] == enabled:
        return
    _save_choice(
        ledger, {"weekly_budget_egp": current["weekly_budget_egp"], "low_budget": enabled}, rebuild=True,
    )
