"""Budget nutrition: the weekly food cost, computed by code, and a cheaper plan (#978).

Prices resolve Player override over MAYOS list and are always labeled. The
cheaper plan re-picks meal-part foods through the existing swap machinery —
role fits, restrictions, allergens, practical portions and macro preservation
all come from ``core.food_swap`` — so the model never invents an alternative
and nothing changes before the Player answers the pending offer.
"""

from __future__ import annotations

import copy
import json
import re
from datetime import date
from typing import Any

from core.food_search import normalize_food_query
from core.food_swap import replacement_portion, swap_day
from core.meal_generator import ROLES, TARGET_KEYS, role_matches
from core.meal_limits import (
    MAX_ORGAN_MEAT_MEALS_PER_DAY,
    counted_organ_meat,
    is_liver,
    is_organ_meat,
    liver_allowed,
)
from core.meal_search import fit_error
from database.ledger.nutrition_meals import (
    _swaps,
    generate_variants,
    meal_switch_enabled,
    resolve_variant,
    reviewed_staples,
)
from database.ledger.nutrition_swap_foods import swap_allowed
from service.meals import _save_player_meals

#: A swap must save at least this much per week to be worth a change (#978).
MIN_SWAP_SAVING_EGP = 5.0
DAY_TYPES = ("training_day", "rest_day")


# --- price resolution ---------------------------------------------------------


def resolved_prices(ledger: Any, store: Any, food_ids: list[str]) -> dict[str, dict[str, Any]]:
    """The price per food, Player override first, MAYOS list second (#978)."""
    wanted = [str(food_id) for food_id in food_ids if food_id]
    if not wanted:
        return {}
    overrides = (
        {
            str(override["food_id"]): override
            for override in ledger.list_food_price_overrides()
        }
        if ledger is not None
        else {}
    )
    mayos = {}
    if store is not None:
        try:
            mayos = store.mayos_food_prices(wanted)
        except Exception:
            mayos = {}
    prices = {}
    for food_id in dict.fromkeys(wanted):
        override = overrides.get(food_id)
        if override is not None:
            updated_at = str(override.get("updated_at") or "").strip()
            prices[food_id] = {
                "price_egp": float(override["price_egp"]),
                "unit": str(override["unit"]),
                "label": "your price",
                "checked_on": updated_at[:10] if len(updated_at) >= 10 else None,
                "source": None,
                "stale": False,
            }
            continue
        listed = mayos.get(food_id)
        if listed is not None:
            prices[food_id] = {
                "price_egp": float(listed["price_egp"]),
                "unit": str(listed["unit"]),
                "label": "MAYOS list",
                "checked_on": listed["checked_on"],
                "source": listed["source"],
                "stale": bool(listed.get("stale")),
            }
    return prices


#: Filler words stripped on a fallback lookup when a caller passes a full
#: phrase like "سعر القوانص كيلو مصر" or "price of chicken gizzards per kg" (#1011).
_PRICE_QUERY_FILLER_RE = re.compile(
    r"\b(?:price|prices|cost|costs|of|for|per|the|a|an|in|egp|le|kg|kilo|kilos|"
    r"kilogram|kilograms|unit|piece|egypt|egyptian|today|current|average|how|much|is|are)\b|"
    r"(?<!\w)(?:سعر|اسعار|سعرها|سعره|بكام|كام|كم|كيلو|الكيلو|كجم|جرام|جم|مصر|في|ف|"
    r"اليوم|النهارده|متوسط|الواحده|القطعه|من|علي|عن)(?!\w)",
    re.IGNORECASE,
)


def _priced_food_matches(
    candidates: list[dict[str, Any]], ledger: Any, store: Any
) -> list[dict[str, Any]]:
    if not candidates:
        return []
    prices = resolved_prices(ledger, store, [str(food["id"]) for food in candidates])
    matched: list[dict[str, Any]] = []
    for food in candidates:
        food_id = str(food["id"])
        price = prices.get(food_id)
        if price is None:
            continue
        is_player = price["label"] == "your price"
        entry: dict[str, Any] = {
            "food_id": food_id,
            "name": food["name"],
            **({"arabic_name": food["arabic_name"]} if food.get("arabic_name") else {}),
            "price_egp": price["price_egp"],
            "unit": price["unit"],
            **(
                {"portion_label": food["portion_label"], "portion_grams": food["portion_grams"]}
                if price["unit"] == "unit" and food.get("portion_label")
                else {}
            ),
            "label": price["label"],
            "label_ar": "سعرك" if is_player else "قايمة MAYOS",
            "checked_on": price["checked_on"],
            "source": "your price" if is_player else price["source"],
            "stale": bool(price.get("stale")),
        }
        matched.append(entry)
    matched.sort(key=lambda item: 0 if item["label"] == "your price" else 1)
    return matched


def lookup_food_price(
    query: str, *, ledger: Any, store: Any, limit: int = 5
) -> dict[str, Any]:
    """Read-only price lookup for a named food: Player override first, MAYOS list second (#1011)."""
    cleaned = " ".join((query or "").split()).strip()
    if store is None or not callable(getattr(store, "search_food_library", None)):
        return {"status": "unavailable", "prices": []}
    if not cleaned:
        return {"status": "not_found", "query": "", "prices": []}
    candidates = store.search_food_library(cleaned, limit=50)
    matched = _priced_food_matches(candidates, ledger, store)
    if not matched:
        normalized = normalize_food_query(cleaned)
        stripped = " ".join(_PRICE_QUERY_FILLER_RE.sub(" ", normalized).split())
        if stripped and stripped != normalized:
            matched = _priced_food_matches(
                store.search_food_library(stripped, limit=50), ledger, store
            )
    if not matched:
        return {
            "status": "not_found",
            "query": cleaned,
            "prices": [],
            "note": (
                "No saved Player price or MAYOS list price was found for this food. "
                "You may use web_search with kind='food_price' if web search is available."
            ),
        }
    return {
        "status": "ok",
        "query": cleaned,
        "prices": matched[:limit],
        "note": (
            "Answer from these prices directly and do NOT call web_search for them. "
            "Label each price with its source ('your price' / 'سعرك' or 'MAYOS list' / 'قايمة MAYOS') "
            "and date (checked_on). If stale is true, mention that the price may be out of date. "
            "If the Player's word fits several of these foods (e.g. beef and chicken liver), "
            "give each one's price instead of picking one."
        ),
    }


def food_cost(grams: float, price: dict[str, Any], portion_grams: Any = None) -> float | None:
    """One food's cost in EGP; ``None`` when the unit price can't apply."""
    if not price or grams is None or grams <= 0:
        return None
    if price["unit"] == "kg":
        return round(grams / 1000.0 * price["price_egp"], 2)
    try:
        per_unit_grams = float(portion_grams)
    except (TypeError, ValueError):
        return None
    if per_unit_grams <= 0:
        return None
    return round(grams / per_unit_grams * price["price_egp"], 2)


def _price_note(price: dict[str, Any]) -> str:
    """The label a cost line always shows (#978): whose price, and how fresh."""
    if price["label"] == "your price":
        return "your price"
    date_part = f", {price['checked_on']}" if price.get("checked_on") else ""
    return f"MAYOS list{date_part}"


def _variant_cost(
    ledger: Any, store: Any, variant: dict[str, Any]
) -> tuple[float, list[dict[str, Any]], list[str]]:
    """One day variant's cost: total, per-food lines, unpriced food names."""
    foods = [food for meal in variant.get("meals", []) for food in meal["foods"]]
    prices = resolved_prices(ledger, store, [food["id"] for food in foods])
    lines: list[dict[str, Any]] = []
    unpriced: list[str] = []
    total = 0.0
    for food in foods:
        price = prices.get(food["id"])
        cost = food_cost(food.get("grams"), price, food.get("portion_grams")) if price else None
        if cost is None:
            unpriced.append(str(food.get("name") or food["id"]))
            continue
        total += cost
        lines.append(
            {
                "food_id": food["id"], "name": food.get("name"),
                "grams": food.get("grams"), "cost": cost,
                "label": price["label"], "checked_on": price.get("checked_on"),
                "price_note": _price_note(price), "stale": bool(price.get("stale")),
            }
        )
    return round(total, 2), lines, unpriced


# --- the weekly cost -----------------------------------------------------------


def _active_plan(ledger: Any) -> dict[str, Any] | None:
    """The active plan as a dict; the ledger returns a ``sqlite3.Row``."""
    active = ledger.get_active_nutrition_plan()
    if active is None:
        return None
    return active if isinstance(active, dict) else dict(active)


def _active_payload(ledger: Any) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    active = _active_plan(ledger)
    if active is None or active.get("author") != "Player":
        return None, None
    payload = json.loads(active["meals_json"]) if active.get("meals_json") else None
    if not payload or not payload.get("enabled"):
        # A fresh plan pins its generation inputs lazily, the way the swap
        # path does; generate_variants only computes, it never writes.
        payload = generate_variants(ledger, json.loads(active["targets_json"]), payload or {})
    return active, payload


def weekly_food_cost(
    ledger: Any, store: Any, *, active: dict[str, Any] | None = None, payload: dict[str, Any] | None = None
) -> dict[str, Any]:
    """The plan's weekly food cost: training and rest variants times the schedule.

    ``active``/``payload`` override the ledger read, so a preview can price a
    modified payload without writing anything.
    """
    if active is None or payload is None:
        active, payload = _active_payload(ledger)
    if active is None or payload is None:
        return {"state": "no_plan"}
    if not meal_switch_enabled(ledger, active, payload):
        return {"state": "meals"}
    day_types = list(payload.get("generation_requests") or {})
    if not day_types:
        return {"state": "meals"}
    variants = {day_type: resolve_variant(ledger, active, payload, day_type) for day_type in day_types}
    if any(variant.get("status") != "ready" for variant in variants.values()):
        return {"state": "meals"}

    schedule = ledger.get_schedule_effective_on(ledger.ledger_id, date.today().isoformat())
    training_days = len(schedule["weekdays"]) if schedule else 0
    day_costs = {}
    unpriced: list[str] = []
    for day_type, variant in variants.items():
        total, lines, names = _variant_cost(ledger, store, variant)
        day_costs[day_type] = {"cost": total, "lines": lines}
        unpriced.extend(names)
    training = day_costs.get("training_day", {"cost": 0.0})["cost"]
    rest = day_costs.get("rest_day", {"cost": 0.0})["cost"]
    weekly = round(training_days * training + (7 - training_days) * rest, 2)
    return {
        "state": "ready" if lines_priced(day_costs) else "no_prices",
        "plan_id": active["id"],
        "training_days": training_days,
        "rest_days": 7 - training_days,
        "has_schedule": bool(schedule),
        "day_costs": day_costs,
        "weekly": weekly,
        "unpriced": sorted(set(unpriced)),
    }


def lines_priced(day_costs: dict[str, Any]) -> bool:
    return any(day["lines"] for day in day_costs.values())


# --- the cheaper plan ---------------------------------------------------------


def _day_targets(variant: dict[str, Any]) -> dict[str, float]:
    return {
        key: sum(meal["targets"].get(key, 0.0) for meal in variant.get("meals", []))
        for key in TARGET_KEYS
    }


def _cheaper_swaps_for_variant(
    ledger: Any, store: Any, variant: dict[str, Any], prices: dict[str, dict[str, Any]],
    staples: list[dict[str, Any]], restrictions: dict[str, Any], liver_ok: bool = True,
) -> list[dict[str, Any]]:
    """Greedy per-part re-picks: same part, allowed, priced, and cheaper.

    Macro preservation comes from ``replacement_portion`` (calories and
    protein); the day-level tolerance check runs after all swaps are chosen.
    Organ meats keep their limits (core/meal_limits.py): at most one meal a
    day, and liver only on a menu that repeats at most two days a week.
    """
    swaps: list[dict[str, Any]] = []
    organ_meals = {
        meal["slot"] for meal in variant.get("meals", []) if counted_organ_meat(meal.get("foods", []))
    }
    for meal in variant.get("meals", []):
        for role in ROLES:
            current = next((food for food in meal["foods"] if food["role"] == role), None)
            if current is None:
                continue
            current_price = prices.get(current["id"])
            current_cost = (
                food_cost(current.get("grams"), current_price, current.get("portion_grams"))
                if current_price else None
            )
            if current_cost is None:
                continue  # an unpriced food's saving can't be proven
            best = None
            for candidate in staples:
                if candidate["id"] == current["id"] or not role_matches(candidate, meal["slot"], role):
                    continue
                if not swap_allowed(candidate, restrictions):
                    continue
                if is_liver(candidate) and not liver_ok:
                    continue
                if is_organ_meat(candidate) and len(organ_meals - {meal["slot"]}) >= MAX_ORGAN_MEAT_MEALS_PER_DAY:
                    continue
                price = prices.get(candidate["id"])
                if price is None:
                    continue
                try:
                    portion = replacement_portion(meal, role, candidate)
                except ValueError:
                    continue
                cost = food_cost(portion.get("grams"), price, candidate.get("portion_grams"))
                if cost is None or cost >= current_cost - MIN_SWAP_SAVING_EGP / 2:
                    continue
                if best is None or cost < best[0]:
                    best = (cost, candidate)
            if best is not None:
                swaps.append({
                    "slot": meal["slot"], "role": role, "food": best[1],
                    "replaces": {"id": current["id"], "name": current.get("name")},
                })
                others = [food for food in meal["foods"] if food is not current]
                if is_organ_meat(best[1]) or counted_organ_meat(others):
                    organ_meals.add(meal["slot"])
                else:
                    organ_meals.discard(meal["slot"])
    return swaps


def _tolerated(variant: dict[str, Any], swaps: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Applies the swaps, dropping from the end until the day's macro fit is
    no worse than the plan's own fit (#978): a cheaper food may not degrade
    what the plan already achieves, and an off-target plan stays as close as
    it was."""
    targets = _day_targets(variant)
    keys = list(TARGET_KEYS)

    def gap_of(day: dict[str, Any]) -> float:
        return fit_error(
            [day.get("totals", {}).get(key, 0.0) for key in keys],
            [targets[key] for key in keys],
        )[0]

    baseline = gap_of(variant)
    kept = list(swaps)
    while True:
        updated = swap_day(variant, kept) if kept else variant
        if gap_of(updated) <= baseline + 1e-9 or not kept:
            return updated, kept
        kept = kept[:-1]


def budget_preview(ledger: Any, store: Any, weekly_budget: float | None = None) -> dict[str, Any]:
    """The cheaper plan, computed by code; nothing is written (#978)."""
    cost = weekly_food_cost(ledger, store)
    if cost["state"] != "ready":
        return cost
    active, payload = _active_payload(ledger)
    if active is None or payload is None:  # cleared between the two reads
        return {"state": "no_plan"}

    restrictions = ledger.get_meal_setup()["restrictions"]
    staples = reviewed_staples(ledger)
    variant_food_ids = [
        line["food_id"]
        for day in cost["day_costs"].values()
        for line in day["lines"]
    ]
    prices = resolved_prices(
        ledger, store,
        variant_food_ids + [staple["id"] for staple in staples],
    )

    payload = copy.deepcopy(payload)
    swap_notes: list[dict[str, Any]] = []
    for day_type, variant in {
        day_type: resolve_variant(ledger, active, payload, day_type)
        for day_type in cost["day_costs"]
    }.items():
        if variant.get("status") != "ready":
            continue
        days = cost["training_days"] if day_type == "training_day" else cost["rest_days"]
        swaps = _cheaper_swaps_for_variant(
            ledger, store, variant, prices, staples, restrictions, liver_ok=liver_allowed(days),
        )
        updated, kept = _tolerated(variant, swaps)
        if not kept:
            continue
        for replacement in kept:
            payload.setdefault("deferred_swaps", {}).setdefault(day_type, []).append(replacement)
            if day_type in payload.get("variants", {}):
                payload["variants"][day_type] = swap_day(payload["variants"][day_type], [replacement])
                payload.setdefault("swaps", {})[day_type] = _swaps(payload["variants"][day_type])
        day_cost, _lines, _names = _variant_cost(ledger, store, updated)
        for replacement in kept:
            swap_notes.append(
                {
                    "day_type": day_type, "slot": replacement["slot"], "role": replacement["role"],
                    "food_id": replacement["food"]["id"], "food_name": replacement["food"].get("name"),
                    "replaces_name": (replacement.get("replaces") or {}).get("name"),
                    "price_note": _price_note(prices.get(replacement["food"]["id"], {})),
                    "stale": bool((prices.get(replacement["food"]["id"]) or {}).get("stale")),
                    "day_cost": day_cost,
                }
            )

    new_cost = (
        weekly_food_cost(ledger, store, active=active, payload=payload)
        if swap_notes else cost
    )
    old_weekly, new_weekly = cost["weekly"], new_cost["weekly"]
    saving = round(old_weekly - new_weekly, 2)
    if not swap_notes or saving < MIN_SWAP_SAVING_EGP:
        return {
            "state": "unchanged", "plan_id": cost["plan_id"], "weekly": old_weekly,
            "unpriced": cost.get("unpriced", []),
        }
    budget_note = None
    if weekly_budget is not None and weekly_budget > 0:
        budget_note = (
            "within" if new_weekly <= weekly_budget else round(new_weekly - weekly_budget, 2)
        )
    return {
        "state": "ready",
        "plan_id": cost["plan_id"],
        "before": {"weekly": old_weekly, "day_costs": cost["day_costs"],
                   "training_days": cost["training_days"], "rest_days": cost["rest_days"]},
        "after": {"weekly": new_weekly, "day_costs": new_cost["day_costs"]},
        "saving": saving,
        "swaps": swap_notes,
        "unpriced": cost["unpriced"],
        "budget": weekly_budget,
        "budget_note": budget_note,
        "payload": payload,
    }


def apply_budget(ledger: Any, store: Any, plan_id: Any, weekly_budget: float | None = None) -> dict[str, Any]:
    """Saves the cheaper plan after the Player's yes; recomputed, never replayed."""
    preview = budget_preview(ledger, store, weekly_budget)
    if preview["state"] != "ready":
        return preview
    if str(preview["plan_id"]) != str(plan_id):
        return {"state": "stale"}
    with ledger.ledger_transaction(immediate=True):
        active = _active_plan(ledger)
        if active is None or str(active["id"]) != str(plan_id):
            return {"state": "stale"}
        version_id = _save_player_meals(ledger, active, preview["payload"])
    return {
        "state": "applied", "plan_version_id": version_id,
        "weekly": preview["after"]["weekly"], "saving": preview["saving"],
    }
