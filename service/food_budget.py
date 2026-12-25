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
from collections.abc import Iterable
from datetime import date
from typing import Any

from core.food_buying import (
    FoodBuyingEntry,
    get_food_buying,
    needs_basis_check,
    plan_price_from_bought,
)
from core.food_search import normalize_food_query
from core.food_swap import adjusted_foods, prepare_meal_balancer, swap_day, swap_details, swap_meal
from core.meal_combinations import meal_matches_combination, meal_satisfies_animal_mode, own_foods
from core.meal_generator import ROLES, TARGET_KEYS, role_matches
from core.meal_limits import (
    MAX_ORGAN_MEAT_MEALS_PER_DAY,
    counted_organ_meat,
    is_fried,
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
from service import meal_rules
from service.meals import _save_player_meals
from service.players_prices import resolve_players_prices

#: A swap must save at least this much per week to be worth a change (#978).
MIN_SWAP_SAVING_EGP = 5.0
#: Maximum passes over unswapped meal parts while looking for cheaper swaps (#1150).
MAX_SWAP_PASSES = 4
DAY_TYPES = ("training_day", "rest_day")


# --- price resolution ---------------------------------------------------------


def resolved_prices(ledger: Any, store: Any, food_ids: list[str]) -> dict[str, dict[str, Any]]:
    """The price per food: Player override first, Players' price second, MAYOS list third (#978, #1157, #1158)."""
    wanted = [str(food_id) for food_id in food_ids if food_id]
    if not wanted:
        return {}
    unique_wanted = list(dict.fromkeys(wanted))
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
            mayos = store.mayos_food_prices(unique_wanted)
        except Exception:
            mayos = {}
    need_players = [food_id for food_id in unique_wanted if food_id not in overrides]
    players = (
        resolve_players_prices(store, need_players, mayos_prices=mayos)
        if store is not None and need_players
        else {}
    )
    prices = {}
    for food_id in unique_wanted:
        override = overrides.get(food_id)
        if override is not None:
            updated_at = str(override.get("updated_at") or "").strip()
            basis = str(override.get("basis") or "plan")
            raw_price = float(override["price_egp"])
            raw_unit = str(override["unit"])
            buying_entry = get_food_buying(food_id)
            if (
                basis == "bought"
                and buying_entry is not None
                and buying_entry.bought_per_plan_gram is not None
            ):
                prices[food_id] = {
                    "price_egp": round(plan_price_from_bought(raw_price, buying_entry), 2),
                    "unit": "kg",
                    "label": "your price",
                    "price_source": "own",
                    "checked_on": updated_at[:10] if len(updated_at) >= 10 else None,
                    "source": None,
                    "stale": False,
                    "basis": "bought",
                    "bought_price_egp": raw_price,
                    "bought_unit": raw_unit,
                    "needs_basis_check": False,
                }
            else:
                prices[food_id] = {
                    "price_egp": raw_price,
                    "unit": raw_unit,
                    "label": "your price",
                    "price_source": "own",
                    "checked_on": updated_at[:10] if len(updated_at) >= 10 else None,
                    "source": None,
                    "stale": False,
                    "basis": basis,
                    "bought_price_egp": None,
                    "needs_basis_check": needs_basis_check(food_id, basis, raw_unit),
                }
            continue
        players_entry = players.get(food_id)
        if players_entry is not None:
            prices[food_id] = players_entry
            continue
        listed = mayos.get(food_id)
        if listed is not None:
            prices[food_id] = {
                "price_egp": float(listed["price_egp"]),
                "unit": str(listed["unit"]),
                "label": "MAYOS list",
                "price_source": "mayos",
                "checked_on": listed["checked_on"],
                "source": listed["source"],
                "stale": bool(listed.get("stale")),
                "basis": "plan",
                "bought_price_egp": None,
                "needs_basis_check": False,
            }
    return prices


def list_player_food_prices(ledger: Any) -> list[dict[str, Any]]:
    """List Player food price overrides enriched with buying metadata (#1157)."""
    rows = ledger.list_food_price_overrides()
    enriched: list[dict[str, Any]] = []
    for row in rows:
        food_id = str(row["food_id"])
        basis = str(row.get("basis") or "plan")
        unit = str(row["unit"])
        buying_entry = get_food_buying(food_id)
        enriched.append(
            {
                **row,
                "basis": basis,
                "buy_name_en": buying_entry.buy_name_en if buying_entry else None,
                "buy_name_ar": buying_entry.buy_name_ar if buying_entry else None,
                "buy_unit": buying_entry.buy_unit if buying_entry else None,
                "bought_per_plan_gram": (
                    buying_entry.bought_per_plan_gram if buying_entry else None
                ),
                "needs_basis_check": needs_basis_check(food_id, basis, unit),
            }
        )
    return enriched


def _mayos_bought_price(
    plan_price_egp: float,
    listed_unit: str,
    buying_entry: FoodBuyingEntry | None,
) -> float | None:
    """Convert a MAYOS plan price to the shop (bought) price, or None without a factor."""
    if buying_entry is None or buying_entry.bought_per_plan_gram is None:
        return None
    factor = buying_entry.bought_per_plan_gram
    if buying_entry.buy_unit == "egg":
        return (
            round(plan_price_egp, 2)
            if listed_unit == "unit"
            else round(plan_price_egp / (factor * 1000.0), 2)
        )
    return round(plan_price_egp / factor, 2)


def shown_price(
    food_id: str, price: dict[str, Any] | None
) -> dict[str, Any] | None:
    """Copy a ``resolved_prices`` entry for display to the Player or model (#1157).

    Never mutates ``price`` (cost calculations keep the plan-gram entry).
    """
    if price is None:
        return None
    result = dict(price)
    buying_entry = get_food_buying(str(food_id))

    if result.get("label") in ("your price", "Players' price"):
        if (
            result.get("basis") == "bought"
            and result.get("bought_price_egp") is not None
        ):
            display_unit = result.get("bought_unit") or (
                "unit"
                if buying_entry is not None and buying_entry.buy_unit == "egg"
                else "kg"
            )
            result["price_egp"] = float(result["bought_price_egp"])
            result["unit"] = display_unit
            result["basis"] = "bought"
            result["price_for"] = (
                "per egg, as you buy it"
                if display_unit == "unit"
                else "per kg, as you buy it"
            )
            result["price_for_ar"] = (
                "للبيضة، زي ما بتشتريها"
                if display_unit == "unit"
                else "للكيلو، زي ما بتشتريه"
            )
            if buying_entry is not None:
                result["buy_name_en"] = buying_entry.buy_name_en
                result["buy_name_ar"] = buying_entry.buy_name_ar
        return result

    # MAYOS list price
    if buying_entry is None:
        return result
    if buying_entry.bought_per_plan_gram is None:
        result["price_for"] = "per kg, weight after cooking"
        result["price_for_ar"] = "للكيلو، الوزن بعد الطبخ"
        result["buy_name_en"] = buying_entry.buy_name_en
        result["buy_name_ar"] = buying_entry.buy_name_ar
        return result

    bought_price = _mayos_bought_price(
        float(result["price_egp"]), str(result["unit"]), buying_entry
    )
    display_unit = "unit" if buying_entry.buy_unit == "egg" else "kg"
    result["price_egp"] = bought_price
    result["unit"] = display_unit
    result["basis"] = "bought"
    result["price_for"] = (
        "per egg, as you buy it"
        if display_unit == "unit"
        else "per kg, as you buy it"
    )
    result["price_for_ar"] = (
        "للبيضة، زي ما بتشتريها"
        if display_unit == "unit"
        else "للكيلو، زي ما بتشتريه"
    )
    result["buy_name_en"] = buying_entry.buy_name_en
    result["buy_name_ar"] = buying_entry.buy_name_ar
    return result


def food_price_detail(ledger: Any, store: Any, food_id: str) -> dict[str, Any]:
    """Price-sheet detail for one food: buying metadata, Player override, and MAYOS list (#1157)."""
    cleaned_id = str(food_id).strip()
    food = store.get_food_library_food(cleaned_id) if store is not None else None
    if food is None and ledger is not None:
        food = ledger.get_personal_food(cleaned_id)
    buying_entry = get_food_buying(cleaned_id)
    if food is None and buying_entry is None:
        raise LookupError("Food not found.")

    if buying_entry is not None:
        buy_name_en = buying_entry.buy_name_en
        buy_name_ar = buying_entry.buy_name_ar
        category: str | None = buying_entry.category
        buy_unit: str | None = buying_entry.buy_unit
        factor: float | None = buying_entry.bought_per_plan_gram
    else:
        buy_name_en = str(food["name"])
        buy_name_ar = str(food.get("arabic_name") or buy_name_en)
        category = None
        buy_unit = None
        factor = None

    override = ledger.get_food_price_override(cleaned_id) if ledger is not None else None
    your_price: dict[str, Any] | None = None
    if override is not None:
        basis = str(override.get("basis") or "plan")
        unit = str(override["unit"])
        your_price = {
            "price_egp": float(override["price_egp"]),
            "unit": unit,
            "basis": basis,
            "needs_basis_check": needs_basis_check(cleaned_id, basis, unit),
        }

    listed = None
    if store is not None:
        try:
            listed = store.mayos_food_prices([cleaned_id]).get(cleaned_id)
        except Exception:
            listed = None
    mayos_price: dict[str, Any] | None = None
    if listed is not None:
        plan_price_egp = float(listed["price_egp"])
        listed_unit = str(listed["unit"])
        bought_price_egp = _mayos_bought_price(
            plan_price_egp, listed_unit, buying_entry
        )
        mayos_price = {
            "plan_price_egp": plan_price_egp,
            "unit": listed_unit,
            "bought_price_egp": bought_price_egp,
            "checked_on": listed.get("checked_on"),
            "stale": bool(listed.get("stale")),
        }

    players_entry = (
        resolve_players_prices(
            store,
            [cleaned_id],
            mayos_prices={cleaned_id: listed} if listed is not None else {},
        ).get(cleaned_id)
        if store is not None
        else None
    )
    players_price: dict[str, Any] | None = None
    if players_entry is not None:
        players_price = {
            "price_egp": float(players_entry["bought_price_egp"]),
            "plan_price_egp": float(players_entry["price_egp"]),
            "unit": str(players_entry["bought_unit"]),
            "basis": "bought",
            "players_count": int(players_entry["players_count"]),
            "checked_on": players_entry.get("checked_on"),
        }

    return {
        "food_id": cleaned_id,
        "buy_name_en": buy_name_en,
        "buy_name_ar": buy_name_ar,
        "category": category,
        "buy_unit": buy_unit,
        "bought_per_plan_gram": factor,
        "your_price": your_price,
        "players_price": players_price,
        "mayos_price": mayos_price,
    }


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
        raw_price = prices.get(food_id)
        if raw_price is None:
            continue
        price = shown_price(food_id, raw_price)
        assert price is not None
        is_player = price["label"] == "your price"
        is_players = price["label"] == "Players' price"
        display_unit = price["unit"]
        entry: dict[str, Any] = {
            "food_id": food_id,
            "name": food["name"],
            **({"arabic_name": food["arabic_name"]} if food.get("arabic_name") else {}),
            "price_egp": price["price_egp"],
            "unit": display_unit,
            **({"basis": price["basis"]} if price.get("basis") == "bought" else {}),
            **({"price_for": price["price_for"]} if price.get("price_for") else {}),
            **({"price_for_ar": price["price_for_ar"]} if price.get("price_for_ar") else {}),
            **({"buy_name_en": price["buy_name_en"]} if price.get("buy_name_en") else {}),
            **({"buy_name_ar": price["buy_name_ar"]} if price.get("buy_name_ar") else {}),
            **(
                {"portion_label": food["portion_label"], "portion_grams": food["portion_grams"]}
                if display_unit == "unit" and food.get("portion_label")
                else {}
            ),
            "label": price["label"],
            "price_source": price.get("price_source"),
            "label_ar": (
                "سعرك" if is_player else ("سعر اللاعبين" if is_players else "قايمة MAYOS")
            ),
            **(
                {"players_count": price["players_count"]}
                if is_players and price.get("players_count") is not None
                else {}
            ),
            "checked_on": price["checked_on"],
            "source": "your price" if is_player else (None if is_players else price["source"]),
            "stale": bool(price.get("stale")),
        }
        matched.append(entry)
    matched.sort(
        key=lambda item: (
            0 if item["label"] == "your price" else (1 if item["label"] == "Players' price" else 2)
        )
    )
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
            "Label each price with its source ('your price' / 'سعرك', 'Players\\' price' / 'سعر اللاعبين', "
            "or 'MAYOS list' / 'قايمة MAYOS') and date (checked_on). Whenever price_for / price_for_ar is present, state it "
            "(e.g. 'per kg, as you buy it' or 'per kg, weight after cooking'). "
            "If stale is true, mention that the price may be out of date. "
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
    """The label a cost line always shows (#978, #1158): whose price, and how fresh."""
    if price.get("label") == "your price":
        return "your price"
    if price.get("label") == "Players' price":
        count = price.get("players_count")
        count_part = f" ({count})" if count else ""
        date_part = f", {price['checked_on']}" if price.get("checked_on") else ""
        return f"Players' price{count_part}{date_part}"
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
                "arabic_name": food.get("arabic_name"),
                "grams": food.get("grams"), "cost": cost,
                "label": price["label"], "price_source": price.get("price_source"),
                **(
                    {"players_count": price["players_count"]}
                    if price.get("players_count") is not None
                    else {}
                ),
                "checked_on": price.get("checked_on"),
                "price_note": _price_note(price), "stale": bool(price.get("stale")),
            }
        )
    return round(total, 2), lines, unpriced


def _variant_unpriced_arabic(
    ledger: Any, store: Any, variant: dict[str, Any]
) -> list[str]:
    """Unpriced food names in a variant, preferring arabic_name when available (#1151)."""
    foods = [food for meal in variant.get("meals", []) for food in meal["foods"]]
    prices = resolved_prices(ledger, store, [food["id"] for food in foods])
    names: list[str] = []
    for food in foods:
        price = prices.get(food["id"])
        cost = food_cost(food.get("grams"), price, food.get("portion_grams")) if price else None
        if cost is None:
            names.append(str(food.get("arabic_name") or food.get("name") or food["id"]))
    return names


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
    from service import nutrition as nutrition_service

    if nutrition_service.targets_blocked(ledger) or nutrition_service.plan_exceeds_doctor_protein(ledger):
        return {"state": "blocked"}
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
    unpriced_ar: list[str] = []
    for day_type, variant in variants.items():
        total, lines, names = _variant_cost(ledger, store, variant)
        day_costs[day_type] = {"cost": total, "lines": lines}
        unpriced.extend(names)
        unpriced_ar.extend(_variant_unpriced_arabic(ledger, store, variant))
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
        "unpriced_ar": sorted(set(unpriced_ar)),
    }


def lines_priced(day_costs: dict[str, Any]) -> bool:
    return any(day["lines"] for day in day_costs.values())


# --- the cheaper plan ---------------------------------------------------------


def _day_targets(variant: dict[str, Any]) -> dict[str, float]:
    return {
        key: sum(meal["targets"].get(key, 0.0) for meal in variant.get("meals", []))
        for key in TARGET_KEYS
    }


def _day_fit_gap(day: dict[str, Any], targets: dict[str, float]) -> float:
    keys = list(TARGET_KEYS)
    return fit_error(
        [day.get("totals", {}).get(key, 0.0) for key in keys],
        [targets[key] for key in keys],
    )[0]


def meal_swap_saving(
    before_meal: dict[str, Any],
    after_meal: dict[str, Any],
    swapped_role: str,
    prices: dict[str, dict[str, Any]],
) -> float | None:
    """Whole-meal EGP saving (before minus after) for all changed foods (#1198).

    Returns ``None`` if any food whose amount changed (or the swapped food)
    has no applicable price.
    """
    saving = 0.0
    for before, after in zip(own_foods(before_meal.get("foods") or ()), own_foods(after_meal.get("foods") or ())):
        is_swapped = before.get("role") == swapped_role
        g_before = float(before.get("grams") or 0.0)
        g_after = float(after.get("grams") or 0.0)
        if not is_swapped and abs(g_after - g_before) <= 1e-6:
            continue
        before_price = prices.get(str(before["id"]))
        after_price = prices.get(str(after["id"]))
        before_cost = (
            food_cost(before.get("grams"), before_price, before.get("portion_grams"))
            if before_price else None
        )
        after_cost = (
            food_cost(after.get("grams"), after_price, after.get("portion_grams"))
            if after_price else None
        )
        if before_cost is None or after_cost is None:
            return None
        saving += before_cost - after_cost
    sides = [food for food in (*(before_meal.get("foods") or ()), *(after_meal.get("foods") or ())) if food.get("added")]
    portions = {str(food["id"]): food.get("portion_grams") for food in sides}
    for change in adjusted_foods(before_meal, after_meal, swapped_role):
        food_id = change["food_id"]
        if food_id not in portions or change["role"]:
            continue
        price = prices.get(food_id)
        if not price:
            return None
        for sign, grams in ((1, change["grams_before"]), (-1, change["grams_after"])):
            cost = food_cost(grams, price, portions[food_id]) if grams else 0.0
            if cost is None:
                return None
            saving += sign * cost
    return round(saving, 2)


def _cheaper_swaps_for_variant(
    ledger: Any, store: Any, variant: dict[str, Any], prices: dict[str, dict[str, Any]],
    staples: list[dict[str, Any]], restrictions: dict[str, Any], liver_ok: bool = True,
    *,
    rules: dict[str, Any] | None = None,
    all_variants: dict[str, dict[str, Any]] | None = None,
    day_type: str | None = None,
    day_weights: dict[str, int] | None = None,
    sex: str | None = None,
    conditions: Iterable[str] = (),
    setup: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Multi-pass greedy re-picks: same part, allowed, priced, cheaper, and within fit (#1150).

    Tries candidates from the largest saving down against the current day so a
    cheaper food that breaks macro fit never blocks a fitting alternative or
    throws away later swaps. Re-passes unswapped parts while a pass accepts
    something, because accepted swaps change the remaining macro room.
    When ``rules`` is set (#1159), every swap must also pass ``suggestion_fits``
    and keep both menus within the weekly and daily limits in ``core/meal_limits.py``.
    When ``rules`` is None, organ meats keep their pre-#1159 limits.
    """
    if variant.get("status") != "ready" or not variant.get("meals"):
        return []

    targets = _day_targets(variant)
    keys = list(TARGET_KEYS)
    target_values = [targets[key] for key in keys]
    baseline = _day_fit_gap(variant, targets)
    min_saving = MIN_SWAP_SAVING_EGP / 2

    # Filter staples by restrictions, price, and (when rules are off) liver once up front.
    eligible_staples = [
        candidate for candidate in staples
        if swap_allowed(candidate, restrictions)
        and not is_fried(candidate)
        and (rules is not None or not (is_liver(candidate) and not liver_ok))
        and prices.get(candidate["id"]) is not None
        and (
            prices[candidate["id"]]["unit"] == "kg"
            or food_cost(100.0, prices[candidate["id"]], candidate.get("portion_grams")) is not None
        )
    ]
    if not eligible_staples:
        return []

    candidates_by_part: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for meal in variant["meals"]:
        slot = meal["slot"]
        for role in ROLES:
            candidates_by_part[(slot, role)] = [
                candidate for candidate in eligible_staples
                if role_matches(candidate, slot, role)
            ]

    active_day_type = day_type or "day"
    vegetarian = meal_rules.vegetarian_combos_allowed(setup)
    animal_mode_by_slot: dict[str, str] = {}
    if rules is not None:
        # Several meals change against this one answer, so a day under the
        # one-meal rule holds one animal meal still (#1192).
        animal_mode_by_slot = meal_rules.variant_animal_modes(
            ledger, variant, setup=setup, restrictions=restrictions, staples=staples, rules=rules,
            hold_first=True,
        )
        working_variants: dict[str, dict[str, Any]] = (
            dict(all_variants) if all_variants is not None else {active_day_type: variant}
        )
        working_variants[active_day_type] = variant
        effective_weights = day_weights if day_weights is not None else {active_day_type: 1}
        current_excess = meal_rules.limit_excess(working_variants, effective_weights, sex, conditions)
        counted_organ_parts: set[tuple[str, str]] = set()
    else:
        working_variants = {}
        effective_weights = {}
        current_excess = {}
        # Track plan- and budget-chosen organ meats by (slot, role); swap_day marks
        # replacement foods with swapped=True, so counted_organ_meat alone would not
        # see organ meats swapped in during earlier steps or passes.
        counted_organ_parts = {
            (meal["slot"], food["role"])
            for meal in variant["meals"]
            for food in meal.get("foods", [])
            if counted_organ_meat([food])
        }

    food_details = swap_details(staples, restrictions)
    current_day = variant
    accepted_swaps: list[dict[str, Any]] = []
    swapped_parts: set[tuple[str, str]] = set()
    # Per-call cache of (swapped_meal, saving, new_meal_totals) per slot, cleared whenever
    # a swap changes that slot's foods so portion work is not repeated needlessly.
    slot_cache: dict[str, dict[tuple[str, str], tuple[dict[str, Any], float, dict[str, float]] | None]] = {
        meal["slot"]: {} for meal in variant["meals"]
    }

    def _cheaper_meal_valid(slot: str, foods: list[dict[str, Any]]) -> bool:
        if rules is None:
            return True
        mode = animal_mode_by_slot.get(slot, "off")
        return (
            meal_satisfies_animal_mode(rules, slot, foods, mode)
            and meal_matches_combination(
                rules, slot, foods, vegetarian=vegetarian, animal_mode=mode,
            )
        )

    for _pass in range(MAX_SWAP_PASSES):
        ranked: list[tuple[float, str, str, str, dict[str, Any], dict[str, Any], float, dict[str, float]]] = []

        for meal in current_day["meals"]:
            slot = meal["slot"]
            cache = slot_cache[slot]
            for role in ROLES:
                if (slot, role) in swapped_parts:
                    continue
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

                bt_kind = (
                    meal_rules.before_training_kind_for(
                        setup, day_type, slot,
                        ledger=ledger, staples=staples, rules=rules,
                        animal_mode=animal_mode_by_slot.get(slot, "off"),
                    )
                    if setup
                    else None
                )
                balancer = prepare_meal_balancer(meal, role, food_details)
                for candidate in candidates_by_part[(slot, role)]:
                    if candidate["id"] == current["id"]:
                        continue
                    if rules is not None and not meal_rules.suggestion_fits(
                        rules, meal, role, candidate,
                        before_training_kind=bt_kind,
                        vegetarian=vegetarian,
                        animal_mode=animal_mode_by_slot.get(slot, "off"),
                    ):
                        continue
                    if rules is not None:
                        trial_foods = [
                            {"id": candidate["id"], "role": role} if food["role"] == role else food
                            for food in meal["foods"]
                        ]
                        if not _cheaper_meal_valid(slot, trial_foods):
                            continue
                    candidate_id = str(candidate["id"])
                    cache_key = (role, candidate_id)
                    if cache_key not in cache:
                        try:
                            swapped_meal = swap_meal(
                                meal, role, candidate, food_details=food_details, balancer=balancer,
                            )
                        except ValueError:
                            cache[cache_key] = None
                        else:
                            saving_val = meal_swap_saving(meal, swapped_meal, role, prices)
                            if saving_val is None:
                                cache[cache_key] = None
                            else:
                                cache[cache_key] = (swapped_meal, saving_val, swapped_meal["totals"])
                    cached = cache[cache_key]
                    if cached is None:
                        continue
                    _swapped_meal, saving, new_meal_totals = cached
                    if saving <= min_saving:
                        continue
                    ranked.append((
                        -saving, slot, role, candidate_id,
                        candidate, current, current_cost, new_meal_totals,
                    ))

        if not ranked:
            break

        ranked.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
        dirty_slots: set[str] = set()
        accepted_in_pass = False

        for _neg_saving, slot, role, _candidate_id, candidate, current, current_cost, new_meal_totals in ranked:
            if (slot, role) in swapped_parts:
                continue
            if rules is not None:
                if slot in dirty_slots:
                    current_meal = next(m for m in current_day["meals"] if m["slot"] == slot)
                    bt_kind = (
                        meal_rules.before_training_kind_for(
                            setup, day_type, slot,
                            ledger=ledger, staples=staples, rules=rules,
                            animal_mode=animal_mode_by_slot.get(slot, "off"),
                        )
                        if setup
                        else None
                    )
                    if not meal_rules.suggestion_fits(
                        rules, current_meal, role, candidate,
                        before_training_kind=bt_kind,
                        vegetarian=vegetarian,
                        animal_mode=animal_mode_by_slot.get(slot, "off"),
                    ):
                        continue
            else:
                organ_meals = {organ_slot for organ_slot, _organ_role in counted_organ_parts}
                if is_organ_meat(candidate) and len(organ_meals - {slot}) >= MAX_ORGAN_MEAT_MEALS_PER_DAY:
                    continue

            swap = {
                "slot": slot, "role": role, "food": candidate,
                "replaces": {
                    "id": current["id"],
                    "name": current.get("name"),
                    "arabic_name": current.get("arabic_name"),
                },
            }

            if slot not in dirty_slots:
                trial_totals = [
                    sum(
                        new_meal_totals[key] if meal["slot"] == slot else meal["totals"][key]
                        for meal in current_day["meals"]
                    )
                    for key in keys
                ]
                if fit_error(trial_totals, target_values)[0] > baseline + 1e-9:
                    continue

            before_meal = next(meal for meal in current_day["meals"] if meal["slot"] == slot)
            try:
                updated = swap_day(current_day, [swap], food_details=food_details)
            except ValueError:
                continue

            updated_meal = next(meal for meal in updated["meals"] if meal["slot"] == slot)
            if rules is not None and not _cheaper_meal_valid(slot, updated_meal["foods"]):
                continue
            real_saving = meal_swap_saving(before_meal, updated_meal, role, prices)
            if real_saving is None or real_saving <= min_saving:
                continue
            if _day_fit_gap(updated, targets) > baseline + 1e-9:
                continue

            if rules is not None:
                trial_variants = {**working_variants, active_day_type: updated}
                trial_excess = meal_rules.limit_excess(trial_variants, effective_weights, sex, conditions)
                if meal_rules.excess_increased(current_excess, trial_excess):
                    continue
                working_variants[active_day_type] = updated
                current_excess = trial_excess
            else:
                if is_organ_meat(candidate):
                    counted_organ_parts.add((slot, role))
                else:
                    counted_organ_parts.discard((slot, role))

            current_day = updated
            accepted_swaps.append(swap)
            swapped_parts.add((slot, role))
            dirty_slots.add(slot)
            slot_cache[slot].clear()
            accepted_in_pass = True

        if not accepted_in_pass:
            break

    return accepted_swaps


def budget_preview(ledger: Any, store: Any, weekly_budget: float | None = None) -> dict[str, Any]:
    """The cheaper plan, computed by code; nothing is written (#978)."""
    cost = weekly_food_cost(ledger, store)
    if cost["state"] != "ready":
        return cost
    active, payload = _active_payload(ledger)
    if active is None or payload is None:  # cleared between the two reads
        return {"state": "no_plan"}

    setup = ledger.get_meal_setup()
    restrictions = setup["restrictions"]
    staples = reviewed_staples(ledger)
    rules = meal_rules.rules_for(ledger, staples)
    day_weights = {"training_day": cost["training_days"], "rest_day": cost["rest_days"]}
    _ctx_weights, sex, conditions = meal_rules.player_limit_context(ledger)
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
    resolved_variants = {
        day_type: resolve_variant(ledger, active, payload, day_type)
        for day_type in cost["day_costs"]
    }
    food_details = swap_details(staples, restrictions)
    working_variants = copy.deepcopy(resolved_variants) if rules is not None else None
    swap_notes: list[dict[str, Any]] = []
    for day_type, variant in resolved_variants.items():
        if variant.get("status") != "ready":
            continue
        days = cost["training_days"] if day_type == "training_day" else cost["rest_days"]
        kept = _cheaper_swaps_for_variant(
            ledger, store, variant, prices, staples, restrictions, liver_ok=liver_allowed(days),
            rules=rules,
            all_variants=working_variants,
            day_type=day_type,
            day_weights=day_weights,
            sex=sex,
            conditions=conditions,
            setup=setup,
        )
        if not kept:
            continue
        updated = swap_day(variant, kept, food_details=food_details)
        from service import nutrition as nutrition_service

        if nutrition_service.meals_exceed_doctor_protein(ledger, updated):
            continue
        if working_variants is not None:
            working_variants[day_type] = updated
        for replacement in kept:
            payload.setdefault("deferred_swaps", {}).setdefault(day_type, []).append(replacement)
            if day_type in payload.get("variants", {}):
                payload["variants"][day_type] = swap_day(
                    payload["variants"][day_type], [replacement], food_details=food_details,
                )
                payload.setdefault("swaps", {})[day_type] = _swaps(payload["variants"][day_type])
        day_cost, _lines, _names = _variant_cost(ledger, store, updated)
        for replacement in kept:
            swap_notes.append(
                {
                    "day_type": day_type, "slot": replacement["slot"], "role": replacement["role"],
                    "food_id": replacement["food"]["id"], "food_name": replacement["food"].get("name"),
                    "food_arabic_name": replacement["food"].get("arabic_name"),
                    "replaces_name": (replacement.get("replaces") or {}).get("name"),
                    "replaces_arabic_name": (replacement.get("replaces") or {}).get("arabic_name"),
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
            "unpriced_ar": cost.get("unpriced_ar", []),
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
        "unpriced_ar": cost.get("unpriced_ar", []),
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
