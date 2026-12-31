"""Organ meats in automatic meal plans (Thomas, 2026-12-07).

Chicken gizzards and chicken and beef liver are cheap, lean protein, but
organ meats are high in cholesterol and purines, and liver in vitamin A. So
the meal builder and the cheaper plan keep them to one meal a day, and liver
(chicken and beef together) to two days a week. A plan repeats one
training-day menu and one rest-day menu all week, so liver may join only a
menu that runs on at most two days a week. A food the Player picked himself
(a swap) is his choice and is never removed or counted.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from typing import Any

#: Beef liver, chicken liver (FNDDS ids in data/food_curation.csv).
LIVER_IDS = frozenset({"2706153", "2706154"})
#: Every organ meat a plan may pick: the livers and chicken gizzards.
ORGAN_MEAT_IDS = LIVER_IDS | {"2706165"}
#: Beef and lamb cuts + minced beef (500 g cooked / week, WCRF).
RED_MEAT_IDS = frozenset({
    "2705833", "2705827", "2705847", "169500", "168679",
    "2705849", "2705906", "174754", "171800", "171795",
})
#: Oily fish: sardines, salmon, mackerel (NHS: 4x140g men, 2x140g women).
OILY_FISH_IDS = frozenset({
    "2706293", "175139", "175140", "2706287", "2706291", "2706268", "2706264",
})
#: Canned tuna (FDA: at most 3 days/week).
CANNED_TUNA_IDS = frozenset({"2706311", "334194"})
#: Whole eggs (boiled, scrambled, fried; egg whites are not counted).
WHOLE_EGG_IDS = frozenset({"2707154", "172187", "2707156"})
#: Slice/portion cheeses (data/food_curation.csv & data/meal_combinations.json, #1195).
#: Excludes cottage cheese (173417, 328841, 172179), labneh (mayos:labneh), yogurt, and milk.
CHEESE_IDS = frozenset({
    "2705714",  # Feta cheese
    "2705709",  # Cheddar cheese
    "328637",   # Cheddar cheese (roumy alias; unreviewed but swappable via search)
    "2705723",  # Part-skim mozzarella
    "2705724",  # Reduced-sodium mozzarella
    "2705728",  # Grated Parmesan cheese
    "173418",   # Cream cheese
    "323444",   # Ricotta cheese
})
#: Raw onion only (excludes cooked peppers and onions, 2710010, #1195).
RAW_ONION_IDS = frozenset({"170000"})
#: Cooked oats only (excludes dry/raw oats: 2346396, 2346397, 2708489, #1195).
COOKED_OATS_IDS = frozenset({"173905", "2708383"})

#: Fried foods MAYOS never picks or suggests by itself (Thomas, 2026-12-25, #1247).
#: A Player can still search for one, log it or swap it in.
FRIED_IDS = frozenset({
    "172455",   # Falafel
    "2706322",  # Fried tilapia
    "2707156",  # Fried egg
})

MAX_ORGAN_MEAT_MEALS_PER_DAY = 1
MAX_LIVER_DAYS_PER_WEEK = 2
#: Weekly limit for organ meats (liver and gizzards together, #1151, #1159).
MAX_ORGAN_MEAT_DAYS_PER_WEEK = 2
MAX_RED_MEAT_GRAMS_PER_WEEK = 500
OILY_FISH_PORTION_G = 140
MAX_OILY_FISH_PORTIONS_MALE = 4
MAX_OILY_FISH_PORTIONS_FEMALE = 2
MAX_CANNED_TUNA_DAYS_PER_WEEK = 3
MAX_WHOLE_EGGS_PER_DAY = 4
#: Lower daily whole-egg limit for diabetes or heart disease (#1159).
MAX_WHOLE_EGGS_PER_DAY_LOWER = 1
WHOLE_EGG_GRAMS = 50
#: Per-meal gram maximums for automatic plans and swaps (#1195).
MAX_CHEESE_GRAMS_PER_MEAL = 80
MAX_RAW_ONION_GRAMS_PER_MEAL = 50
MAX_COOKED_OATS_GRAMS_PER_MEAL = 250


def meal_amount_limits_enabled() -> bool:
    """Default-on kill switch for per-meal amount maximums (#1195).

    Controlled by ``MEAL_AMOUNT_LIMITS_ENABLED`` (set to ``0``, ``false``,
    ``off``, or ``no`` to disable).
    """
    return os.getenv("MEAL_AMOUNT_LIMITS_ENABLED", "1").strip().lower() not in {"0", "false", "off", "no"}


def meal_amount_limit_grams(food: Mapping[str, Any] | str) -> int | None:
    """Return the per-meal gram maximum for ``food`` (#1195), or None."""
    food_id = str(food.get("id")) if isinstance(food, Mapping) else str(food)
    if food_id in CHEESE_IDS:
        return MAX_CHEESE_GRAMS_PER_MEAL
    if food_id in RAW_ONION_IDS:
        return MAX_RAW_ONION_GRAMS_PER_MEAL
    if food_id in COOKED_OATS_IDS:
        return MAX_COOKED_OATS_GRAMS_PER_MEAL
    return None


def is_fried(food: Mapping[str, Any]) -> bool:
    return str(food.get("id")) in FRIED_IDS


def without_fried(foods: Iterable[Mapping[str, Any]]) -> list:
    """``foods`` MAYOS may pick or suggest by itself (#1247)."""
    return [food for food in foods if not is_fried(food)]


def is_organ_meat(food: dict[str, Any]) -> bool:
    return str(food.get("id")) in ORGAN_MEAT_IDS


def is_liver(food: dict[str, Any]) -> bool:
    return str(food.get("id")) in LIVER_IDS


def is_red_meat(food: dict[str, Any]) -> bool:
    return str(food.get("id")) in RED_MEAT_IDS


def is_oily_fish(food: dict[str, Any]) -> bool:
    return str(food.get("id")) in OILY_FISH_IDS


def is_canned_tuna(food: dict[str, Any]) -> bool:
    return str(food.get("id")) in CANNED_TUNA_IDS


def is_whole_egg(food: dict[str, Any]) -> bool:
    return str(food.get("id")) in WHOLE_EGG_IDS


def liver_allowed(days_per_week: int) -> bool:
    """Liver may join a day menu that repeats on at most two days a week."""
    return 0 < days_per_week <= MAX_LIVER_DAYS_PER_WEEK


def counted_organ_meat(foods: Iterable[dict[str, Any]]) -> bool:
    """True when a meal holds an organ meat the plan chose (not a Player swap)."""
    return any(is_organ_meat(food) and not food.get("swapped") for food in foods)


def weekly_allowances(
    training_days: int,
    sex: str | None = None,
    conditions: Iterable[str] = (),
) -> dict[str, dict[str, Any]]:
    """Split weekly food limits across training and rest menus before generation (#1159).

    A menu repeating on ``d`` days uses ``d`` days, ``d`` portions, or ``d * grams``.
    Totals over both menus never pass any weekly limit; single-menu groups are
    assigned deterministically and spread across both menus for variety.
    """
    t = max(0, min(7, int(training_days)))
    r = 7 - t
    days = {"training_day": t, "rest_day": r}
    is_female = str(sex or "").strip().casefold() == "female"
    cond_set = {str(c).strip().casefold() for c in (conditions or ())}
    whole_eggs = (
        MAX_WHOLE_EGGS_PER_DAY_LOWER
        if cond_set & {"diabetes", "heart_disease"}
        else MAX_WHOLE_EGGS_PER_DAY
    )

    assigned_count = {"training_day": 0, "rest_day": 0}

    def _pick_single_menu(max_days: int) -> str | None:
        eligible = [dt for dt in ("training_day", "rest_day") if 0 < days[dt] <= max_days]
        if not eligible:
            return None
        chosen = min(
            eligible,
            key=lambda dt: (assigned_count[dt], days[dt], 0 if dt == "training_day" else 1),
        )
        assigned_count[chosen] += 1
        return chosen

    organ_menu = _pick_single_menu(MAX_ORGAN_MEAT_DAYS_PER_WEEK)
    tuna_menu = _pick_single_menu(MAX_CANNED_TUNA_DAYS_PER_WEEK)
    oily_portions = MAX_OILY_FISH_PORTIONS_FEMALE if is_female else MAX_OILY_FISH_PORTIONS_MALE
    oily_menu = _pick_single_menu(oily_portions)
    red_meat_menu = _pick_single_menu(MAX_RED_MEAT_GRAMS_PER_WEEK // 100)

    result: dict[str, dict[str, Any]] = {}
    for day_type in ("training_day", "rest_day"):
        d = days[day_type]
        if d == 0:
            result[day_type] = {
                "days_per_week": 0,
                "organ_meat_meals_per_day": MAX_ORGAN_MEAT_MEALS_PER_DAY,
                "red_meat_max_grams_per_day": MAX_RED_MEAT_GRAMS_PER_WEEK,
                "oily_fish_max_grams_per_day": OILY_FISH_PORTION_G,
                "canned_tuna_allowed": True,
                "max_whole_eggs_per_day": whole_eggs,
            }
            continue
        result[day_type] = {
            "days_per_week": d,
            "organ_meat_meals_per_day": MAX_ORGAN_MEAT_MEALS_PER_DAY if organ_menu == day_type else 0,
            "red_meat_max_grams_per_day": (MAX_RED_MEAT_GRAMS_PER_WEEK // d) if red_meat_menu == day_type else 0,
            "oily_fish_max_grams_per_day": OILY_FISH_PORTION_G if oily_menu == day_type else 0,
            "canned_tuna_allowed": tuna_menu == day_type,
            "max_whole_eggs_per_day": whole_eggs,
        }
    return result


def _limited_food_entries(
    food_ids: Iterable[str],
    foods_by_id: Mapping[str, Mapping[str, Any]] | None,
) -> list[dict[str, str]]:
    """Sorted English/Arabic names for each food id in a limit group."""
    lookup = foods_by_id or {}
    entries: list[tuple[str, str, dict[str, str]]] = []
    for raw_id in food_ids:
        food_id = str(raw_id)
        info = lookup.get(food_id) or {}
        name = str(info.get("name") or food_id).strip() or food_id
        arabic_name = str(info.get("arabic_name") or "").strip()
        entry: dict[str, str] = {"name": name}
        if arabic_name:
            entry["arabic_name"] = arabic_name
        entries.append((name.casefold(), food_id, entry))
    entries.sort(key=lambda item: (item[0], item[1]))
    return [entry for _key, _food_id, entry in entries]


def plan_food_limits(
    foods_by_id: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Structured automatic-plan limits derived from this module's constants (#1012)."""
    rules: list[dict[str, Any]] = []
    if ORGAN_MEAT_IDS:
        rules.append(
            {
                "group": "organ_meat",
                "max_meals_per_day": MAX_ORGAN_MEAT_MEALS_PER_DAY,
                "foods": _limited_food_entries(ORGAN_MEAT_IDS, foods_by_id),
            }
        )
    if LIVER_IDS:
        rules.append(
            {
                "group": "liver",
                "max_days_per_week": MAX_LIVER_DAYS_PER_WEEK,
                "foods": _limited_food_entries(LIVER_IDS, foods_by_id),
            }
        )
    return rules


def _format_food_label(food: Mapping[str, str]) -> str:
    arabic_name = food.get("arabic_name")
    return f"{food['name']} / {arabic_name}" if arabic_name else food["name"]


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}" + ("" if count == 1 else "s")


def render_plan_food_limits_line(
    foods_by_id: Mapping[str, Mapping[str, Any]] | None = None,
) -> str:
    """Compact Player-card line naming every limited food and its cap (#1012)."""
    parts: list[str] = []
    for rule in plan_food_limits(foods_by_id):
        names = ", ".join(_format_food_label(food) for food in rule["foods"])
        if rule["group"] == "organ_meat":
            cap = _plural(int(rule["max_meals_per_day"]), "meal")
            parts.append(f"organ meats ({names}) at most {cap} a day")
        elif rule["group"] == "liver":
            cap = _plural(int(rule["max_days_per_week"]), "day")
            parts.append(f"liver ({names}) at most {cap} a week")
    return ("- plan food limits: " + "; ".join(parts) + ".") if parts else ""
