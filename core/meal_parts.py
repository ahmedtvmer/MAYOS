"""The part a meal food plays, named for beginners: protein, carb, fat or fiber (#974).

A food is named by its biggest macro in grams, wherever it stands in the meal
(Thomas, 2026-12-25, #1252). Eggs and beans are always protein: that is what
Players eat them for, even where another macro is a little or a lot bigger.
Vegetables are fiber.
"""

import re
from math import isfinite

from core.meal_combinations import EGG_GROUPS, food_groups, load_meal_combinations

# A food at or under this energy per 100 g counts as a vegetable.
VEGETABLE_MAX_KCAL_PER_100G = 60
#: Peas and the like have more energy; above this a vegetable is a dressed dish.
_KNOWN_VEGETABLE_MAX_KCAL_PER_100G = 100
PARTS = ("protein", "carb", "fat", "fiber")
_VEGETABLE_GROUPS = frozenset({
    "tomato", "cucumber", "arugula", "bell_pepper", "onion", "peppers_onions", "salad_other",
    "molokhia", "okra", "peas", "cooked_veg_other",
})
_ALWAYS_PROTEIN_GROUPS = EGG_GROUPS | {
    "foul", "falafel", "lentils", "white_beans", "chickpeas", "tofu", "soya",
}
# Eggs and beans that no meal combination uses, such as kidney beans or an omelette.
_EGG_OR_BEAN = re.compile(
    r"\b(eggs?|omelet(te)?s?|beans?|lentils?|chickpeas?|split peas?|soybeans?|tofu|falafel)\b", re.IGNORECASE,
)
_ONLY_IN_THE_NAME = re.compile(
    r"\b(green|string|snap|yellow|wax|coffee|cocoa|carob|vanilla|jelly|jellybeans?|noodles?|pasta|bread|rolls?|bagels?|rice|"
    r"soups?|sauce|salads?|sandwich(es)?|burritos?|tacos?|nachos?|sprouts?|oil|flour|eggnog|chocolate|cand(y|ies)|"
    r"substitute|pie|cake|cookies?|dip|chips?|crackers?|sausages?|biscuit|muffin|croissant|pizza|taquito|pupusas?|burgers?|ramen|vermicelli|shortening|margarine)\b", re.IGNORECASE,
)
#: What a food is stands in its first words: "Beans, kidney", not "Pizza topped with egg".
_NAME_WORDS = 3
#: Soybean margarine has a bean in its name but no protein to speak of.
_EGG_OR_BEAN_MIN_PROTEIN_G = 4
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


def _is_egg_or_bean(food, groups, grams):
    if groups:
        return bool(groups & _ALWAYS_PROTEIN_GROUPS)
    if grams and grams["protein"] < _EGG_OR_BEAN_MIN_PROTEIN_G:
        return False
    name = " ".join(str(food.get("name") or "").split()[:_NAME_WORDS])
    return bool(_EGG_OR_BEAN.search(name)) and not _ONLY_IN_THE_NAME.search(name)


def _is_vegetable(groups, role, energy):
    if groups:
        return bool(groups & _VEGETABLE_GROUPS) and energy <= _KNOWN_VEGETABLE_MAX_KCAL_PER_100G
    return role not in ("protein", "carb") and energy <= VEGETABLE_MAX_KCAL_PER_100G


def food_part(food):
    """Return protein, carb, fat or fiber; None when nothing can tell."""
    role = food.get("role") or ""
    groups = food_groups(load_meal_combinations(), str(food.get("id") or ""))
    energy, grams = _macros(food)
    if _is_egg_or_bean(food, groups, grams):
        return "protein"
    if energy is None or not any(grams.values()):
        return _ROLE_PARTS.get(role)
    if _is_vegetable(groups, role, energy):
        return "fiber"
    return max(grams, key=grams.get)
