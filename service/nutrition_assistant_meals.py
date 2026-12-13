"""Minimal saved-meal facts and bounded pages for Player inference."""

import csv
from functools import lru_cache
import json

from core import meal_limits
from database.food_library.builder import CURATION_PATH


@lru_cache(maxsize=1)
def _curation_food_names():
    """Curated English/Arabic names by food id, for unseeded or synthetic catalogs."""
    if not CURATION_PATH.is_file():
        return {}
    names = {}
    with CURATION_PATH.open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            food_id = (row.get("id") or "").strip()
            name = (row.get("display_name") or "").strip()
            if not food_id or not name:
                continue
            arabic_name = (row.get("arabic_name") or "").strip() or None
            names[food_id] = {"name": name, "arabic_name": arabic_name}
    return names


def limited_food_names(ledger):
    """Catalog names (falling back to curated CSV) for every id in ``core.meal_limits``."""
    target_ids = sorted(meal_limits.ORGAN_MEAT_IDS | meal_limits.LIVER_IDS)
    if not target_ids:
        return {}
    foods = {}
    lookup = getattr(ledger, "food_names_by_ids", None)
    if callable(lookup):
        try:
            found = lookup(target_ids)
        except Exception:  # noqa: BLE001 - closed/mocked ledger falls back to curation CSV
            found = None
        if isinstance(found, dict):
            foods.update(found)
    curation = _curation_food_names()
    for food_id in target_ids:
        if food_id not in foods and food_id in curation:
            foods[food_id] = curation[food_id]
    return foods


def plan_food_limits_context(ledger):
    """Structured plan food limits for Nutrition tool results (#1012)."""
    return meal_limits.plan_food_limits(limited_food_names(ledger))


def plan_food_limits_card_line(ledger):
    """Single-line plan food limits for the Player card (#1012)."""
    return meal_limits.render_plan_food_limits_line(limited_food_names(ledger))


def _food_summary(food):
    summary = {"name": food["name"][:80], "grams": food["grams"]}
    if food.get("part"):
        # The part shown to the Player (#974), so replies name the same part.
        summary["part"] = food["part"]
    if len(food["name"]) > 80:
        summary["name_truncated"] = True
    if food.get("arabic_name"):
        summary["arabic_name"] = food["arabic_name"][:80]
        if len(food["arabic_name"]) > 80:
            summary["arabic_name_truncated"] = True
    return summary


def meal_context(state):
    return {
        "day_type": state["target_day_type"],
        "meals_enabled": state.get("meals_enabled", False),
        "meals_targets_changed": state.get("meals_targets_changed", False),
        "meals": [{"slot": meal["slot"], "foods": [_food_summary(food) for food in meal["foods"]]}
                  for meal in state.get("meals", [])],
    }


def _group_foods(foods):
    meals = []
    for slot, food in foods:
        if not meals or meals[-1]["slot"] != slot:
            meals.append({"slot": slot, "foods": []})
        meals[-1]["foods"].append(food)
    return meals


def meal_page(projection, offset, max_bytes):
    # Empty / single / many foods and multibyte names must keep valid JSON.
    if "meals" not in projection:
        return projection
    foods = [(meal["slot"], food) for meal in projection["meals"] for food in meal["foods"]]
    summary = {key: value for key, value in projection.items() if key != "meals"}
    summary["food_count"] = len(foods)
    if offset >= len(foods):
        return {**summary, "meals": [], "next_offset": None}
    for end in range(len(foods), offset, -1):
        page = {**summary, "meals": _group_foods(foods[offset:end]),
                "next_offset": end if end < len(foods) else None}
        rendered = json.dumps(page, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        if len(rendered.encode("utf-8")) <= max_bytes:
            return page
    return {"status": "truncated", "message": "The Nutrition details exceeded the tool result limit."}
