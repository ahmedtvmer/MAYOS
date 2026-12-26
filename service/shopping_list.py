"""7-day Shopping list built from the Player's dated Nutrition plan (#1157).

Resolves each of the 7 dated days independently (its own schedule version,
day-type switch, plan version for past days, and Today's swaps), merges foods
sharing a buy name into one line, computes bought amounts from
``core.food_buying``, prices every food from plan grams x plan price, and
evaluates saved ticks against the current needed amount.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from core.food_buying import (
    BUYING_CATEGORIES,
    CATEGORY_ORDER,
    FoodBuyingEntry,
    get_food_buying,
)
from database.ledger.nutrition_meals import (
    generate_variants,
    meal_switch_enabled,
    resolve_variant,
)
from database.ledger.nutrition_swap_foods import library_food
from service import food_budget, nutrition as nutrition_service

SHOPPING_LIST_DAYS = 7
GRAM_UNTICK_THRESHOLD = 1.0
_EPSILON = 1e-9


@dataclass
class _ItemBucket:
    key: str
    name_en: str
    name_ar: str
    category: str
    unit: str  # "g" or "egg"
    amount_basis: str  # "bought" or "plan"
    plan_grams: float = 0.0
    raw_amount: float = 0.0
    cost_egp: float = 0.0
    has_unpriced: bool = False
    has_player_price: bool = False
    has_players_price: bool = False
    has_mayos_price: bool = False
    players_count: int | None = None
    needs_basis_check: bool = False
    food_ids: set[str] = field(default_factory=set)
    needs_basis_check_food_ids: set[str] = field(default_factory=set)
    unpriced_food_ids: set[str] = field(default_factory=set)
    all_factor_one: bool = True
    portions: set[tuple[str, float]] = field(default_factory=set)
    missing_portion: bool = False


def _is_item_ticked(unit: str, current_amount: float | int, tick: dict[str, Any] | None) -> bool:
    if tick is None:
        return False
    ticked_amount = float(tick["amount"])
    if unit == "egg":
        return float(current_amount) <= ticked_amount + _EPSILON
    return (float(current_amount) - ticked_amount) < (GRAM_UNTICK_THRESHOLD - _EPSILON)


def _item_key_and_meta(
    food: dict[str, Any], entry: FoodBuyingEntry | None
) -> tuple[str, str, str, str, str, str]:
    food_id = str(food["id"])
    if entry is not None:
        key = f"buy:{entry.buy_name_en}"
        if entry.bought_per_plan_gram is not None:
            unit = "egg" if entry.buy_unit == "egg" else "g"
            amount_basis = "bought"
        else:
            unit = "g"
            amount_basis = "plan"
        return (
            key,
            entry.buy_name_en,
            entry.buy_name_ar,
            entry.category,
            unit,
            amount_basis,
        )
    name_en = str(food.get("name") or food_id)
    name_ar = str(food.get("arabic_name") or name_en)
    return f"food:{food_id}", name_en, name_ar, "other", "g", "plan"


def _food_portion(
    ledger: Any, food: dict[str, Any], portion_cache: dict[str, tuple[str, float] | None]
) -> tuple[str, float] | None:
    label = food.get("portion_label")
    grams = food.get("portion_grams")
    if label and grams is not None:
        try:
            grams_val = float(grams)
        except (TypeError, ValueError):
            grams_val = 0.0
        if grams_val > 0:
            return str(label), grams_val
    food_id = str(food["id"])
    if food_id not in portion_cache:
        lib = library_food(ledger, food_id)
        if lib and lib.get("portion_label") and lib.get("portion_grams"):
            try:
                grams_val = float(lib["portion_grams"])
            except (TypeError, ValueError):
                grams_val = 0.0
            portion_cache[food_id] = (
                (str(lib["portion_label"]), grams_val) if grams_val > 0 else None
            )
        else:
            portion_cache[food_id] = None
    return portion_cache[food_id]


def _extract_today_swaps(meals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    swaps: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for meal in meals:
        for food in meal.get("foods", []):
            today_swap = food.get("today_swap")
            if not today_swap:
                continue
            original_id = str(today_swap.get("original_id") or "")
            new_id = str(food.get("id") or "")
            pair = (original_id, new_id)
            if pair in seen:
                continue
            seen.add(pair)
            swaps.append(
                {
                    "original_food_id": original_id,
                    "original_name": today_swap.get("original_name"),
                    "original_arabic_name": today_swap.get("original_arabic_name"),
                    "new_food_id": new_id,
                    "new_name": food.get("name"),
                    "new_arabic_name": food.get("arabic_name"),
                }
            )
    return swaps


def _planned_foods(meals: list[dict[str, Any]]) -> list[tuple[str, str, float]]:
    """The planned foods and grams, with today-only changes read as the foods they replaced."""
    return sorted(
        (
            str(meal.get("slot")),
            str((food.get("today_swap") or {}).get("original_id") or food["id"]),
            0.0 if food.get("today_swap") else round(float(food["grams"]), 2),
        )
        for meal in meals
        for food in (meal.get("edited_today") or {}).get("planned") or meal.get("foods", [])
        if food.get("grams") is not None
    )


def _uses_earlier_plan(
    ledger: Any,
    active: Any,
    payload: dict[str, Any] | None,
    day: dict[str, Any],
    resolved_variants: dict[str, dict[str, Any]],
) -> bool:
    """Whether a past day's meals differ from what the current plan has for such a day (#1270)."""
    if day.get("plan_id") is None or str(day["plan_id"]) == str(active["id"]):
        return False
    day_type = day["day_type"]
    if day_type not in resolved_variants:
        resolved_variants[day_type] = resolve_variant(ledger, active, payload or {}, day_type)
    current = resolved_variants[day_type]
    if current.get("status") != "ready":
        return False
    before, now = _planned_foods(day["meals"]), _planned_foods(current.get("meals", []))
    swapped = {(slot, food_id) for slot, food_id, grams in before if not grams}
    return before != sorted(
        (slot, food_id, 0.0 if (slot, food_id) in swapped else grams) for slot, food_id, grams in now
    )


def _resolve_plan_and_state(
    ledger: Any,
) -> tuple[str | None, Any | None, dict[str, Any] | None]:
    if nutrition_service.targets_blocked(ledger) or nutrition_service.plan_exceeds_doctor_protein(ledger):
        return "blocked", None, None
    active = ledger.get_active_nutrition_plan()
    if active is None:
        return "no_plan", None, None
    payload = json.loads(active["meals_json"]) if active["meals_json"] else None
    if not meal_switch_enabled(ledger, active, payload):
        return "meals", active, None
    if active["author"] == "Player" and (not payload or not payload.get("enabled")):
        payload = generate_variants(ledger, json.loads(active["targets_json"]), payload or {})
    return None, active, payload


def _build_shopping_list(
    ledger: Any,
    store: Any,
    today: date,
    *,
    force_start: bool = False,
    allow_autostart: bool = True,
) -> dict[str, Any]:
    error_state, active, active_payload = _resolve_plan_and_state(ledger)
    if error_state is not None:
        return {"state": error_state}

    current_list = ledger.get_shopping_list()
    need_start = force_start
    if not need_start:
        if current_list is None:
            need_start = True
        else:
            saved_start = date.fromisoformat(current_list["start_date"])
            if today > saved_start + timedelta(days=SHOPPING_LIST_DAYS - 1):
                need_start = True

    start_date = today if need_start else date.fromisoformat(current_list["start_date"])
    end_date = start_date + timedelta(days=SHOPPING_LIST_DAYS - 1)

    resolved_variants: dict[str, dict[str, Any]] = {}
    day_entries: list[tuple[date, list[dict[str, Any]]]] = []
    past_days: list[dict[str, Any]] = []
    missing_days = 0
    today_meals: list[dict[str, Any]] = []

    for offset in range(SHOPPING_LIST_DAYS):
        entry_date = start_date + timedelta(days=offset)
        day_result = nutrition_service.meals_for_shopping_day(
            ledger,
            entry_date,
            today,
            active_plan=active,
            active_payload=active_payload,
            resolved_variants=resolved_variants,
        )
        status = day_result["status"]
        if entry_date < today:
            if status != "ready":
                missing_days += 1
                continue
        else:
            if status != "ready":
                return {"state": "meals"}
        meals = day_result["meals"]
        if entry_date < today:
            past_days.append(day_result)
        if entry_date == today:
            today_meals = meals
        day_entries.append((entry_date, meals))

    if need_start and allow_autostart:
        if force_start:
            ledger.start_shopping_list(start_date)
        else:
            ledger.ensure_shopping_list_started(start_date, window_days=SHOPPING_LIST_DAYS)

    all_food_ids = [
        str(food["id"])
        for _, meals in day_entries
        for meal in meals
        for food in meal.get("foods", [])
        if food.get("id")
    ]
    prices = food_budget.resolved_prices(ledger, store, all_food_ids)
    ticks = {} if (need_start and not allow_autostart) else ledger.list_shopping_list_ticks()

    buckets: dict[str, _ItemBucket] = {}
    portion_cache: dict[str, tuple[str, float] | None] = {}
    day_totals: list[float] = []
    any_priced_food = False

    for _entry_date, meals in day_entries:
        day_cost = 0.0
        for meal in meals:
            for food in meal.get("foods", []):
                grams_raw = food.get("grams")
                if grams_raw is None:
                    continue
                grams = float(grams_raw)
                if grams <= 0:
                    continue
                food_id = str(food["id"])
                entry = get_food_buying(food_id)
                key, name_en, name_ar, category, unit, amount_basis = _item_key_and_meta(
                    food, entry
                )
                bucket = buckets.get(key)
                if bucket is None:
                    bucket = _ItemBucket(
                        key=key,
                        name_en=name_en,
                        name_ar=name_ar,
                        category=category,
                        unit=unit,
                        amount_basis=amount_basis,
                    )
                    buckets[key] = bucket

                bucket.food_ids.add(food_id)
                bucket.plan_grams += grams
                if entry is not None and entry.bought_per_plan_gram is not None:
                    bucket.raw_amount += grams * entry.bought_per_plan_gram
                    if entry.bought_per_plan_gram == 1.0:
                        portion = _food_portion(ledger, food, portion_cache)
                        if portion is not None:
                            bucket.portions.add(portion)
                        else:
                            bucket.missing_portion = True
                    else:
                        bucket.all_factor_one = False
                else:
                    bucket.raw_amount += grams
                    bucket.all_factor_one = False

                price = prices.get(food_id)
                occurrence_cost = (
                    food_budget.food_cost(grams, price, food.get("portion_grams"))
                    if price is not None
                    else None
                )
                if occurrence_cost is None:
                    bucket.has_unpriced = True
                    bucket.unpriced_food_ids.add(food_id)
                else:
                    any_priced_food = True
                    day_cost += occurrence_cost
                    bucket.cost_egp += occurrence_cost
                    if price["label"] == "your price":
                        bucket.has_player_price = True
                    elif price["label"] == "Players' price":
                        bucket.has_players_price = True
                        if price.get("players_count") is not None:
                            bucket.players_count = int(price["players_count"])
                    else:
                        bucket.has_mayos_price = True
                    if price.get("needs_basis_check"):
                        bucket.needs_basis_check = True
                        bucket.needs_basis_check_food_ids.add(food_id)
        day_totals.append(round(day_cost, 2))

    # Past days come first in the list, so their costs line up with the first totals.
    earlier_costs = [
        cost for day, cost in zip(past_days, day_totals)
        if _uses_earlier_plan(ledger, active, active_payload, day, resolved_variants)
    ]

    priced_by_category: dict[str, list[dict[str, Any]]] = {
        cat: [] for cat in BUYING_CATEGORIES
    }
    unpriced_items: list[dict[str, Any]] = []

    for bucket in buckets.values():
        if bucket.unit == "egg":
            amount: int | float = int(math.ceil(bucket.raw_amount - _EPSILON))
        else:
            amount = round(bucket.raw_amount, 2)

        ticked = _is_item_ticked(bucket.unit, amount, ticks.get(bucket.key))
        portion_label: str | None = None
        portion_grams: float | None = None
        if (
            bucket.all_factor_one
            and not bucket.missing_portion
            and len(bucket.portions) == 1
        ):
            portion_label, portion_grams = next(iter(bucket.portions))

        if bucket.has_unpriced:
            cost_egp: float | None = None
            price_label: str | None = None
            price_source: str | None = None
        else:
            cost_egp = round(bucket.cost_egp, 2)
            if bucket.has_player_price:
                price_label = "your price"
                price_source = "own"
            elif bucket.has_players_price:
                price_label = "Players' price"
                price_source = "players"
            else:
                price_label = "MAYOS list"
                price_source = "mayos"

        sorted_food_ids = sorted(bucket.food_ids)
        if bucket.needs_basis_check_food_ids:
            price_food_id = sorted(bucket.needs_basis_check_food_ids)[0]
        elif bucket.unpriced_food_ids:
            price_food_id = sorted(bucket.unpriced_food_ids)[0]
        else:
            price_food_id = sorted_food_ids[0] if sorted_food_ids else None

        item: dict[str, Any] = {
            "key": bucket.key,
            "name_en": bucket.name_en,
            "name_ar": bucket.name_ar,
            "category": bucket.category,
            "amount": amount,
            "unit": bucket.unit,
            "amount_basis": bucket.amount_basis,
            "plan_grams": round(bucket.plan_grams, 2),
            "cost_egp": cost_egp,
            "price_label": price_label,
            "price_source": price_source,
            **(
                {"players_count": bucket.players_count}
                if price_source == "players" and bucket.players_count is not None
                else {}
            ),
            "needs_basis_check": bucket.needs_basis_check,
            "food_ids": sorted_food_ids,
            "price_food_id": price_food_id,
            "ticked": ticked,
        }
        if portion_label is not None and portion_grams is not None:
            item["portion_label"] = portion_label
            item["portion_grams"] = portion_grams

        if bucket.has_unpriced:
            unpriced_items.append(item)
        else:
            priced_by_category[bucket.category].append(item)

    categories: list[dict[str, Any]] = []
    flat_items: list[dict[str, Any]] = []
    for cat in BUYING_CATEGORIES:
        cat_items = sorted(priced_by_category[cat], key=lambda it: (it["name_en"].lower(), it["key"]))
        if cat_items:
            categories.append({"category": cat, "items": cat_items})
            flat_items.extend(cat_items)

    unpriced_items.sort(
        key=lambda it: (CATEGORY_ORDER.get(it["category"], len(BUYING_CATEGORIES)), it["name_en"].lower(), it["key"])
    )
    flat_items.extend(unpriced_items)

    stored_day_type = ledger.get_nutrition_day_type(today)
    scheduled_today = nutrition_service.scheduled_day_type(ledger, today)
    day_type_switched = stored_day_type is not None and stored_day_type != scheduled_today
    today_day_type = nutrition_service.day_type_for_day(ledger, today)

    return {
        "state": "ready",
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "days": SHOPPING_LIST_DAYS,
        "missing_days": missing_days,
        "earlier_plan_days": len(earlier_costs),
        "earlier_plan_egp": round(sum(earlier_costs), 2) if any(earlier_costs) else None,
        "total_egp": round(sum(day_totals), 2) if any_priced_food else None,
        "unpriced_count": len(unpriced_items),
        "categories": categories,
        "unpriced_items": unpriced_items,
        "items": flat_items,
        "today_changes": {
            "day_type_switched": day_type_switched,
            "day_type": today_day_type,
            "swaps": _extract_today_swaps(today_meals),
        },
    }


def read_shopping_list(
    ledger: Any, store: Any, today: date, *, preview: bool = False
) -> dict[str, Any]:
    """Read the current 7-day shopping list.

    When ``preview`` is False, starts a new list at ``today`` if none exists or
    the 7-day window is over. When ``preview`` is True, never writes to the
    list or clears ticks, and shows 7 unticked days from ``today`` if no active
    list exists.
    """
    return _build_shopping_list(
        ledger, store, today, force_start=False, allow_autostart=not preview
    )


def start_new_shopping_list(ledger: Any, store: Any, today: date) -> dict[str, Any]:
    """Restart the 7-day shopping list at ``today`` and clear all ticks."""
    return _build_shopping_list(ledger, store, today, force_start=True, allow_autostart=True)


def set_shopping_list_item_tick(
    ledger: Any, store: Any, today: date, item_key: str, ticked: bool
) -> dict[str, Any]:
    """Tick or untick one shopping-list item using the server's current needed amount."""
    with ledger.ledger_transaction(immediate=True):
        current = _build_shopping_list(
            ledger, store, today, force_start=False, allow_autostart=True
        )
        if current.get("state") != "ready":
            raise LookupError("Shopping list is not ready.")
        match = next(
            (item for item in current["items"] if item["key"] == item_key),
            None,
        )
        if match is None:
            raise LookupError("Shopping list item not found.")
        if ticked:
            ledger.set_shopping_list_tick(item_key, float(match["amount"]))
        else:
            ledger.delete_shopping_list_tick(item_key)
    return _build_shopping_list(ledger, store, today, force_start=False, allow_autostart=False)


__all__ = [
    "SHOPPING_LIST_DAYS",
    "read_shopping_list",
    "set_shopping_list_item_tick",
    "start_new_shopping_list",
]
