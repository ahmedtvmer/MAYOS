"""The part a meal food plays, named for beginners: protein, carb, fat or fiber (#974).

The generator fills three roles; its vegetable-or-fat role is shown as fat for
energy-dense, fat-led foods (oil, ghee, tahini, nuts, halawa) and as fiber for
vegetables. A food without a role (a Coach-written meal) is named by the part
most of its calories come from; low-energy foods count as fiber.
"""

from math import isfinite

# A food at or under this energy per 100 g counts as a vegetable.
VEGETABLE_MAX_KCAL_PER_100G = 60
# In the vegetable-or-fat role, a food is "fat" when fat gives at least this share of its energy.
FAT_SHARE = 0.4
PARTS = ("protein", "carb", "fat", "fiber")


def _calories(nutrients):
    try:
        energy = float(nutrients["energy_kcal"])
        parts = {"protein": 4 * float(nutrients["protein_g"]),
                 "carb": 4 * float(nutrients["carbohydrate_g"]),
                 "fat": 9 * float(nutrients["fat_g"])}
    except (KeyError, TypeError, ValueError):
        return None, None
    if not all(isfinite(value) and value >= 0 for value in (energy, *parts.values())):
        return None, None
    return energy, parts


def food_part(food):
    """Return protein, carb, fat or fiber; None when the nutrients cannot tell."""
    role = food.get("role") or ""
    if role in ("protein", "carb"):
        return role
    energy, calories = _calories(food.get("nutrients_per_100g") or food.get("nutrients") or {})
    if energy is None:
        return "fiber" if role == "vegetable_fat" else None
    if energy <= VEGETABLE_MAX_KCAL_PER_100G:
        return "fiber"
    if role == "vegetable_fat":
        return "fat" if calories["fat"] >= FAT_SHARE * energy else "fiber"
    if not any(calories.values()):
        return None
    return max(calories, key=calories.get)
