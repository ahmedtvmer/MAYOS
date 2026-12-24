"""Weekly food budget and the Low budget button (#1192).

The button's only source of truth is the ledger row. Code decides which rule is
in force for the whole week:

- button off: the normal builder, whatever the budget is;
- button on: the cheapest plan with animal protein in every main meal;
- button on and that plan still costs more than the budget: the cheapest plan
  with animal protein in at least one meal a day, but only when it is cheaper.

The assistant model is told nothing about any of this.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Callable
from dataclasses import asdict, replace
from datetime import date
from typing import Any

from core.meal_generator import MealGenerationInput
from database.food_library.lookup import FoodLookupMixin
from database.registry.player_food_prices import RegistryPlayerFoodPricesMixin
from utils.env_flags import env_flag

LOW_BUDGET_ENV = "LOW_BUDGET_ENABLED"
MIN_WEEKLY_BUDGET_EGP = 50
MAX_WEEKLY_BUDGET_EGP = 20_000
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


class _Minimums:
    """Lowest weekly cost under each rule for one set of inputs, kept in the ledger."""

    def __init__(self, ledger: Any, requests: dict[str, MealGenerationInput], prices: dict[str, float]) -> None:
        from database.ledger.nutrition_meals import MEAL_GENERATION_CACHE_VERSION, day_type_days_per_week

        self.ledger = ledger
        self.requests = {day_type: _without_swaps(request) for day_type, request in requests.items()}
        self.prices = prices
        self.days = {day_type: day_type_days_per_week(ledger, day_type) for day_type in self.requests}
        self.key = hashlib.sha256(json.dumps(
            {
                "version": MEAL_GENERATION_CACHE_VERSION, "prices": prices, "days": self.days,
                "requests": {day_type: asdict(request) for day_type, request in self.requests.items()},
            },
            sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        ).encode("utf-8")).hexdigest()
        self.costs = ledger.get_nutrition_budget_minimums(self.key)

    def weekly_cost(self, *, one_meal: bool) -> float | None:
        """``None`` when no plan fits this Player under that rule."""
        name = "one_meal" if one_meal else "full"
        if name not in self.costs:
            self.costs[name] = self._solve(one_meal)
            if not self.ledger.conn.execute("PRAGMA query_only").fetchone()[0]:
                self.ledger.save_nutrition_budget_minimums(self.key, self.costs)
        return self.costs[name]

    def _solve(self, one_meal: bool) -> float | None:
        from database.ledger.nutrition_meals import _generate_normal

        total = 0.0
        for day_type, days in self.days.items():
            if days <= 0:
                continue
            request = replace(
                self.requests[day_type], food_prices=self.prices, one_animal_meal=one_meal or None,
            )
            variant = _generate_normal(self.ledger, date.today().isoformat(), day_type, request, [])
            if variant.get("status") != "ready":
                return None
            total += days * _day_cost(variant, self.prices)
        return round(total, 2)

    def relaxed_is_needed(self, weekly_budget: float | None) -> bool:
        """The one place that decides the rule in force while the button is on."""
        if weekly_budget is None or not any(request.animal_protein_rule for request in self.requests.values()):
            return False
        full = self.weekly_cost(one_meal=False)
        if full is None or full <= weekly_budget:
            return False
        relaxed = self.weekly_cost(one_meal=True)
        return relaxed is not None and relaxed < full


def builder_fields(
    ledger: Any,
    base_requests: Callable[[], dict[str, MealGenerationInput]],
    *,
    choice: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The extra ``MealGenerationInput`` fields for this Player, empty for the normal builder.

    ``choice`` replaces the saved choice, so a change can be solved before it is saved.
    """
    chosen = choice if choice is not None else ledger.get_nutrition_budget()
    if not chosen["low_budget"] or not available(ledger):
        return {}
    requests = base_requests()
    first = next(iter(requests.values()))
    if first.rules is None:
        return {}
    prices = plan_gram_prices(ledger, first.staples)
    if not prices:
        return {}
    minimums = _Minimums(ledger, requests, prices)
    return {
        "food_prices": prices,
        "one_animal_meal": minimums.relaxed_is_needed(chosen["weekly_budget_egp"]) or None,
    }


# --- reading and changing it --------------------------------------------------


def _active(ledger: Any) -> tuple[Any, dict[str, Any] | None]:
    active = ledger.get_active_nutrition_plan()
    payload = json.loads(active["meals_json"]) if active is not None and active["meals_json"] else None
    return active, payload


def rule_in_force(payload: dict[str, Any] | None) -> str:
    requests = ((payload or {}).get("generation_requests") or {}).values()
    return "one_meal" if any(request.get("one_animal_meal") for request in requests) else "full"


def read(ledger: Any, store: Any) -> dict[str, Any]:
    """What the Nutrition tab shows. The first read after a change solves the two minimums."""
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
        full, relaxed = minimums.weekly_cost(one_meal=False), minimums.weekly_cost(one_meal=True)
        result["minimum_full_rule"] = full
        known = [amount for amount in (full, relaxed) if amount is not None]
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
    from database.ledger.nutrition_meals import generate_variants, resolve_variant, sync_payload_swaps

    previous = json.loads(active["meals_json"]) if active["meals_json"] else {}
    payload = generate_variants(ledger, json.loads(active["targets_json"]), previous, budget_choice=choice)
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
    """Save the weekly budget; with the button on, rebuild only when the rule in force changes."""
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
    rebuild = False
    if choice["low_budget"]:
        active, payload = _active(ledger)
        fields = builder_fields(
            ledger,
            lambda: _variant_requests(ledger, json.loads(active["targets_json"]), {}, low_budget=False)[0],
            choice=choice,
        )
        rebuild = bool(fields.get("one_animal_meal")) != (rule_in_force(payload) == "one_meal")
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
