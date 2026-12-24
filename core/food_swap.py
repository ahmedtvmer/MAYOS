"""Practical single-food replacements, preserving the meal's calories and protein."""

from math import isfinite

from core.meal_generator import NUTRIENT_KEYS, TARGET_KEYS, _meal_food, day_gap_note, meal_target_deviation, meal_totals
from core.meal_parts import VEGETABLE_MAX_KCAL_PER_100G  # one threshold for swaps and part labels
from core.meal_portions import portion_amounts, portion_normality

_ROLE_PREFIXES = ("breakfast_", "main_", "snack_")


_SWAPPABLE_ROLES = frozenset({"protein", "carb", "vegetable_fat"})


def _role_family(tag):
    return next((tag[len(prefix):] for prefix in _ROLE_PREFIXES if tag.startswith(prefix)), tag)


def swap_role_fits(food, role):
    """A swap replaces a meal part with the same part (#966).

    Staple foods carry their part in their Staple roles. Other foods count for
    the part supplying most of their calories; low-energy vegetables count for
    vegetable/fat. Foods with an empty role cannot be swapped (#1159).
    """
    if role not in _SWAPPABLE_ROLES:
        return False
    if food.get("staple_roles"):
        return role in {_role_family(tag) for tag in food["staple_roles"]}
    nutrients = food.get("nutrients") or {}
    try:
        energy = float(nutrients["energy_kcal"])
        calories = {"protein": 4 * float(nutrients["protein_g"]),
                    "carb": 4 * float(nutrients["carbohydrate_g"]),
                    "vegetable_fat": 9 * float(nutrients["fat_g"])}
    except (KeyError, TypeError, ValueError):
        return False
    if not all(isfinite(value) and value >= 0 for value in (energy, *calories.values())):
        return False
    category = (food.get("category") or "").casefold()
    if energy <= VEGETABLE_MAX_KCAL_PER_100G and "fruit" not in category:
        return role == "vegetable_fat"
    return max(calories, key=calories.get) == role and calories[role] > 0


def replacement_portion(meal, role, replacement):
    """Minimize squared relative meal calorie/protein error on practical units.

    Other foods stay fixed. Missing/invalid nutrients and zero-energy foods
    cannot yield a usable replacement; ties prefer normal amounts, then smaller.
    """
    if role not in _SWAPPABLE_ROLES:
        raise ValueError("This food cannot be swapped.")
    nutrients = [replacement["nutrients"].get(key) for key in NUTRIENT_KEYS]
    replacement = {**replacement, "role": role}
    amounts = portion_amounts(replacement)
    if (any(amount is None or not isfinite(amount) or amount < 0 for amount in nutrients)
            or not amounts or nutrients[0] <= 0):
        raise ValueError("This food needs complete nutrients and a practical portion before it can be swapped.")
    others = [food for food in meal["foods"] if food["role"] != role]
    targets = meal_totals(meal["foods"])
    consumed = meal_totals(others)
    keys = ("calories", "protein_g")
    grams = min(amounts, key=lambda grams: (
        sum(((consumed[key] + amount * grams / 100 - targets[key]) / max(targets[key], 1)) ** 2
            for key, amount in zip(keys, nutrients[:2])), portion_normality(replacement, grams), grams))
    return _meal_food({**replacement, "swapped": True}, grams)


def swap_meal(meal, role, replacement):
    if role not in _SWAPPABLE_ROLES:
        raise ValueError("This food cannot be swapped.")
    portion = replacement_portion(meal, role, replacement)
    foods = [portion if food["role"] == role else food for food in meal["foods"]]
    totals = meal_totals(foods)
    return {**meal, "foods": foods, "totals": totals,
            "target_deviation": meal_target_deviation(totals, meal.get("targets", {}))}


def swap_day(variant, replacements):
    """Replay swaps in order, preserving other foods and refreshing the day's gap."""
    if variant["status"] != "ready" or not replacements:
        return variant
    meals = variant["meals"]
    for replacement in replacements:
        meals = [swap_meal(meal, replacement["role"], replacement["food"])
                 if meal["slot"] == replacement["slot"] else meal for meal in meals]
    totals = {key: sum(meal["totals"][key] for meal in meals) for key in TARGET_KEYS}
    targets = {key: sum(meal["targets"][key] for meal in meals) for key in TARGET_KEYS}
    return {**variant, "meals": meals, "totals": totals, "gap_note": day_gap_note(totals, targets)}
