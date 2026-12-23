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

from collections.abc import Iterable, Mapping
from typing import Any

#: Beef liver, chicken liver (FNDDS ids in data/food_curation.csv).
LIVER_IDS = frozenset({"2706153", "2706154"})
#: Every organ meat a plan may pick: the livers and chicken gizzards.
ORGAN_MEAT_IDS = LIVER_IDS | {"2706165"}

MAX_ORGAN_MEAT_MEALS_PER_DAY = 1
MAX_LIVER_DAYS_PER_WEEK = 2
#: Chat-only weekly advisory for organ meats (liver and gizzards together, #1151).
MAX_ORGAN_MEAT_DAYS_PER_WEEK = 2


def is_organ_meat(food: dict[str, Any]) -> bool:
    return str(food.get("id")) in ORGAN_MEAT_IDS


def is_liver(food: dict[str, Any]) -> bool:
    return str(food.get("id")) in LIVER_IDS


def liver_allowed(days_per_week: int) -> bool:
    """Liver may join a day menu that repeats on at most two days a week."""
    return 0 < days_per_week <= MAX_LIVER_DAYS_PER_WEEK


def counted_organ_meat(foods: Iterable[dict[str, Any]]) -> bool:
    """True when a meal holds an organ meat the plan chose (not a Player swap)."""
    return any(is_organ_meat(food) and not food.get("swapped") for food in foods)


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
