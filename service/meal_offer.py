"""The "Better meals are ready" offer for plans built under older meal rules (#1159).

Saved meals never change by themselves. A Player whose saved meals miss a newer
rule is asked once per rules version; "No" keeps the meals as they are.
"""

from __future__ import annotations

import json
from typing import Any

from database.ledger.nutrition_meals import MEAL_GENERATION_CACHE_VERSION, built_under_older_rules
from service import nutrition
from utils.env_flags import env_flag

BETTER_MEALS_OFFER_ENV = "BETTER_MEALS_OFFER_ENABLED"


class MealOfferError(ValueError):
    """The offer cannot be followed, with the message code the app translates."""

    def __init__(self, message: str, message_code: str) -> None:
        self.message_code = message_code
        super().__init__(message)


def _offered_plan(ledger: Any) -> Any | None:
    """The Player's own active plan when its saved meals should be offered again, else None."""
    if not env_flag(BETTER_MEALS_OFFER_ENV, default=True) or nutrition.targets_blocked(ledger):
        return None
    if ledger.get_declined_meal_rules_version() == MEAL_GENERATION_CACHE_VERSION:
        return None
    active = ledger.get_active_nutrition_plan()
    # Meals that were never saved are built with today's rules on every read.
    if active is None or active["author"] != "Player" or not active["meals_json"]:
        return None
    if not built_under_older_rules(ledger, json.loads(active["meals_json"])):
        return None
    return active if nutrition.saved_meals_break_rules(ledger, active) else None


def read(ledger: Any) -> dict[str, Any]:
    plan = _offered_plan(ledger)
    return {"offered": plan is not None, "plan_version_id": plan["id"] if plan is not None else None}


def _require_offered(ledger: Any, plan_version_id: int) -> Any:
    plan = _offered_plan(ledger)
    if plan is None or plan["id"] != plan_version_id:
        raise MealOfferError(
            "Your Nutrition plan changed. Refresh and try again.", "meal_offer.changed.v1",
        )
    return plan


def accept(ledger: Any, plan_version_id: int) -> dict[str, Any]:
    plan = _require_offered(ledger, plan_version_id)
    if nutrition.save_refreshed_meals(ledger, plan):
        return {"offered": False, "plan_version_id": None}
    active = ledger.get_active_nutrition_plan()
    if active is None or active["id"] != plan_version_id:
        _require_offered(ledger, plan_version_id)
    # No day follows every rule for this Player: keep the meals and stop asking.
    ledger.decline_meal_rules_version(MEAL_GENERATION_CACHE_VERSION)
    raise MealOfferError(
        "New meals don't fit your targets and Food restrictions yet, so your meals stay as they are.",
        "meal_offer.unavailable.v1",
    )


def decline(ledger: Any, plan_version_id: int) -> dict[str, Any]:
    _require_offered(ledger, plan_version_id)
    ledger.decline_meal_rules_version(MEAL_GENERATION_CACHE_VERSION)
    return {"offered": False, "plan_version_id": None}
