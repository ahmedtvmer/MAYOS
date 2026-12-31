"""Which main protein foods to leave out so the same targets give other meals (#1241).

Pure: the caller builds a day for each choice and keeps the first good one.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from core.meal_combinations import EGG_GROUPS, food_groups

MAIN_MEALS = ("lunch", "dinner")
CHANGED_MEALS = ("breakfast", *MAIN_MEALS)


def main_proteins(variant: Mapping[str, Any]) -> dict[str, str]:
    """The main protein food of breakfast, lunch and dinner, by Meal slot."""
    found = {}
    for meal in variant.get("meals") or ():
        food = next((food for food in meal["foods"] if food.get("role") == "protein"), None)
        if food is not None and meal["slot"] in CHANGED_MEALS:
            found[meal["slot"]] = str(food["id"])
    return found


def _family(rules: Mapping[str, Any] | None, food_id: str) -> set[str]:
    """Foods a Player would call the same one: chicken breast and chicken thigh, or two kinds of eggs."""
    if rules is None:
        return {food_id}
    names = set(food_groups(rules, food_id))
    if names & EGG_GROUPS:
        names |= EGG_GROUPS
    return {food_id, *(str(member) for name in names for member in (rules.get("groups") or {}).get(name, ()))}


def changed_meals(
    before: Mapping[str, str], after: Mapping[str, str], rules: Mapping[str, Any] | None = None,
) -> frozenset[str]:
    """Meals whose main protein is another food to the Player, not another record of the same one (#1264)."""
    return frozenset(
        slot for slot, food_id in after.items()
        if slot not in before or food_id not in _family(rules, before[slot])
    )


def avoid_choices(rules: Mapping[str, Any] | None, current: Mapping[str, str]) -> list[dict[str, list[str]]]:
    """What to leave out, from the biggest change to the smallest."""
    mains = {slot: current[slot] for slot in MAIN_MEALS if slot in current}
    families = {slot: _family(rules, food_id) for slot, food_id in current.items()}
    both = set().union(*(families[slot] for slot in mains)) if mains else set()
    choices: Iterable[dict[str, set[str]]] = (
        {**families, **dict.fromkeys(mains, both)},
        families,
        {slot: families[slot] for slot in mains},
        *({slot: families[slot]} for slot in (*mains, *(slot for slot in current if slot not in mains))),
    )
    unique: list[dict[str, list[str]]] = []
    for choice in choices:
        listed = {slot: sorted(ids) for slot, ids in choice.items()}
        if listed and listed not in unique:
            unique.append(listed)
    return unique
