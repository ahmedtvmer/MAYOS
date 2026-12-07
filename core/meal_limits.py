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

from collections.abc import Iterable
from typing import Any

#: Beef liver, chicken liver (FNDDS ids in data/food_curation.csv).
LIVER_IDS = frozenset({"2706153", "2706154"})
#: Every organ meat a plan may pick: the livers and chicken gizzards.
ORGAN_MEAT_IDS = LIVER_IDS | {"2706165"}

MAX_ORGAN_MEAT_MEALS_PER_DAY = 1
MAX_LIVER_DAYS_PER_WEEK = 2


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
