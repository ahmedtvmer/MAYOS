"""The part a meal food plays, named for beginners: protein, carb, fat or fiber (#974).

A food is named by its biggest macro in grams, wherever it stands in the meal
(Thomas, 2026-12-25, #1252). Vegetables are fiber. By calories a boiled egg would
be fat, so grams decide.
"""

from math import isfinite

from core.meal_combinations import food_groups, load_meal_combinations

# A food at or under this energy per 100 g counts as a vegetable.
VEGETABLE_MAX_KCAL_PER_100G = 60
#: Peas and the like have more energy; above this a vegetable is a dressed dish.
_KNOWN_VEGETABLE_MAX_KCAL_PER_100G = 100
PARTS = ("protein", "carb", "fat", "fiber")
_VEGETABLE_GROUPS = frozenset({
    "tomato", "cucumber", "arugula", "bell_pepper", "onion", "peppers_onions", "salad_other",
    "molokhia", "okra", "peas", "cooked_veg_other",
})
_ROLE_PARTS = {"protein": "protein", "carb": "carb", "vegetable_fat": "fiber"}


def _macros(food):
    """Energy and the grams of each macro per 100 g; None without usable numbers."""
    nutrients = food.get("nutrients_per_100g") or food.get("nutrients") or {}
    try:
        energy = float(nutrients["energy_kcal"])
        grams = {"protein": float(nutrients["protein_g"]),
                 "carb": float(nutrients["carbohydrate_g"]),
                 "fat": float(nutrients["fat_g"])}
    except (KeyError, TypeError, ValueError):
        return None, None
    if not all(isfinite(value) and value >= 0 for value in (energy, *grams.values())):
        return None, None
    return energy, grams


def _is_vegetable(food, role, energy):
    groups = food_groups(load_meal_combinations(), str(food.get("id") or ""))
    if groups:
        return bool(groups & _VEGETABLE_GROUPS) and energy <= _KNOWN_VEGETABLE_MAX_KCAL_PER_100G
    return role not in ("protein", "carb") and energy <= VEGETABLE_MAX_KCAL_PER_100G


def food_part(food):
    """Return protein, carb, fat or fiber; None when nothing can tell."""
    role = food.get("role") or ""
    energy, grams = _macros(food)
    if energy is None or not any(grams.values()):
        return _ROLE_PARTS.get(role)
    if _is_vegetable(food, role, energy):
        return "fiber"
    return max(grams, key=grams.get)
