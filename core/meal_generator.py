"""Deterministic meals from reviewed Staples and explicit Food swaps; no I/O or clock.

Score realistic portions, then choose meals together against daily targets.
"""

import json
from dataclasses import asdict, dataclass, field, replace
from functools import partial
from hashlib import sha256
from math import floor, isfinite

import numpy as np

from core.budget_days import pick_day, priced_days
from core.cheapest_meals import (
    PricedMeal,
    cheap_slot_meals,
    choose_cheapest_day,
    food_cost_key,
    limit_columns,
    meal_cost,
)
from core.meal_combinations import (
    RELAXED_ANIMAL_MODE,
    animal_protein_slot_mode,
    before_training_exclusions_apply,
    before_training_max_cooking_fat_g,
    combo_allowed_for_animal_mode,
    food_allowed_before_training,
    food_groups,
    meal_satisfies_animal_mode,
    plant_meal_allowed,
    slot_allowed_for_combination,
)
from core.meal_limits import (
    MAX_ORGAN_MEAT_MEALS_PER_DAY,
    MAX_RED_MEAT_GRAMS_PER_WEEK,
    MAX_WHOLE_EGGS_PER_DAY,
    OILY_FISH_PORTION_G,
    WHOLE_EGG_GRAMS,
    counted_organ_meat,
    is_canned_tuna,
    is_liver,
    is_oily_fish,
    is_organ_meat,
    is_red_meat,
    is_whole_egg,
    meal_amount_limit_grams,
)
from core.meal_parts import food_part
from core.meal_portions import (
    CATEGORY_LIMITS,
    portion_bounds_with_cap,
    portion_limits,
    portion_step as portion_step,
)
from core.meal_search import TOLERANCES, _shortlist, choose_day, fit_error, meal_candidates, wide_fit_error
from core.meal_setup import (
    ADDED_SNACK_SLOT,
    SLOT_MINUTES,
    TRAINING_MINUTES,
    restriction_reasons,
    day_slots,
    needs_training_snack,
    training_meal_window,
)

TARGET_KEYS = ("calories", "protein_g", "carbs_g", "fat_g")
NUTRIENT_KEYS = ("energy_kcal", "protein_g", "carbohydrate_g", "fat_g")
ROLES = ("protein", "carb", "vegetable_fat")
_FAT_EXTRA_GROUPS = frozenset({"oil", "ghee", "nuts", "peanut_butter", "tahini", "halawa", "labneh"})
_PROTEIN_EXTRA_GROUPS = frozenset({"boiled_eggs", "eggs_cooked", "yogurt"})
_SIDE_LEGUME_GROUPS = frozenset({"lentils", "white_beans"})
_COOKING_FAT_GROUPS = frozenset({"oil", "ghee"})
_REPEAT_COUNTED_GROUPS = frozenset({"banana", "dates", "fruit_other", "nuts", "peanut_butter"})
BANANA_IDS = frozenset({"173944"})
#: At most 2 bananas per meal in automatic plans (#1159).
MAX_BANANA_GRAMS_PER_MEAL = 240
#: Eggs beside another protein (role "") are 1..2 eggs in 50 g steps (#1191).
MAX_SIDE_EGG_GRAMS_PER_MEAL = 100
SIDE_EGG_STEP_GRAMS = 50
#: Beans or lentils beside an animal protein (role "") are at most 150 g (#1191).
MAX_SIDE_LEGUME_GRAMS_PER_MEAL = 150
_COMBO_MAX_TUPLES = 8
_COMBO_CANDIDATES = 8
_SLOT_CANDIDATES = 24
#: The snack added before evening training (#1176): a banana or a few dates.
ADDED_SNACK_SHARE = 0.08
ADDED_SNACK_MAX_KCAL = 220
ADDED_SNACK_PROTEIN_SHARE = 0.05
#: Any snack right before training brings at least this much carbohydrate (Thomas, 2026-12-25, #1246).
BEFORE_TRAINING_SNACK_MIN_CARBS_G = 30.0
#: The added snack aims a little above that, so a normal portion reaches it.
ADDED_SNACK_CARBS_AIM_G = 35.0
#: Extra searches around the cheap day found so far (#1192).
_CHEAPEST_REFINEMENTS = 2
#: Cheapest days already found in this process, by their inputs (#1240).
_CHEAPEST_DAYS = {}
#: Days of every cost, by their inputs without the budget (#1245).
_BUDGET_DAYS = {}
_REMEMBERED_DAYS = 32


@dataclass(frozen=True)
class MealGenerationInput:
    targets: dict
    setup: dict
    training_day: bool
    staples: list[dict]
    swaps: dict = field(default_factory=dict)
    swap_foods: dict = field(default_factory=dict)
    # False when this day menu repeats on more than two days a week, so liver
    # would pass its weekly limit (core/meal_limits.py, Thomas 2026-12-07).
    liver_allowed: bool = True
    # Approved meal combinations, pinned weekly limits, and kidney/liver
    # protein ceiling (#1159). None reproduces the pre-#1159 builder exactly.
    rules: dict | None = None
    limits: dict | None = None
    protein_ceiling_g: float | None = None
    # Before-training meal rules (#1176). None/False reproduces pre-#1176 behaviour.
    before_training_rules: bool | None = None
    # Animal protein in every main meal; eggs at breakfast (#1191).
    # None/False reproduces pre-#1191 behaviour.
    animal_protein_rule: bool | None = None
    # Per-meal gram maximums for cheese, raw onion, and cooked oats (#1195).
    # None/False reproduces pre-#1195 behaviour.
    meal_amount_limits: bool | None = None
    # Low budget option (#1192): EGP per plan gram by food id. Set, the builder
    # picks the cheapest day that fits; None reproduces the normal builder.
    food_prices: dict | None = None
    # At least one main meal a day keeps animal protein, instead of every one.
    # Only read together with ``food_prices``.
    one_animal_meal: bool | None = None
    # A small snack about an hour before evening training for a 3-meal day
    # (#1176). None/False keeps the three meals.
    training_snack: bool | None = None
    # Main protein foods to leave out per slot, so the same targets give other
    # meals (#1241). A slot with nothing else keeps them; None changes nothing.
    avoid_proteins: dict | None = None
    # What this day may cost under the Player's weekly budget (#1245). Only read
    # together with ``food_prices``; None builds the cheapest day.
    day_budget_egp: float | None = None


def _avoided_proteins(request, slot) -> frozenset[str]:
    return frozenset(str(food_id) for food_id in (request.avoid_proteins or {}).get(slot) or ())


def _adds_training_snack(request) -> bool:
    return bool(
        request.training_day
        and request.training_snack
        and request.before_training_rules
        and needs_training_snack(request.setup)
    )


def _request_slots(request) -> tuple[str, ...]:
    return day_slots(request.setup, request.training_day, training_snack=_adds_training_snack(request))


def _request_window(request):
    return training_meal_window(
        request.setup, request.training_day, training_snack=_adds_training_snack(request),
    )


def _with_added_snack(request, targets):
    """Three normal meals plus a small, mostly carb snack taken out of the day (#1176)."""
    slots = _request_slots(request)
    macro_calories = 4 * targets["protein_g"] + 4 * targets["carbs_g"] + 9 * targets["fat_g"]
    snack_macro_cal = min(ADDED_SNACK_MAX_KCAL, ADDED_SNACK_SHARE * macro_calories)
    snack_protein = min(targets["protein_g"], ADDED_SNACK_PROTEIN_SHARE * snack_macro_cal / 4)
    snack_carbs = min(targets["carbs_g"], max(ADDED_SNACK_CARBS_AIM_G, snack_macro_cal / 4 - snack_protein))
    snack = {
        "protein_g": snack_protein,
        "carbs_g": snack_carbs,
        "fat_g": 0.0,
        "calories": min(targets["calories"], 4 * (snack_protein + snack_carbs)),
    }
    rest = {key: targets[key] - snack[key] for key in TARGET_KEYS}
    meals = slot_targets(replace(request, training_snack=None), rest)
    return {slot: snack if slot == ADDED_SNACK_SLOT else meals[slot] for slot in slots}


def _carb_weights(request):
    slots = _request_slots(request)
    weights = dict.fromkeys(slots, 1)
    if request.training_day:
        if request.before_training_rules:
            window = _request_window(request)
            if window.before_slot is not None and window.before_kind in ("main", "snack"):
                weights[window.before_slot] = 1.5
            if window.after_slot is not None:
                weights[window.after_slot] = 1.5
        else:
            minutes = TRAINING_MINUTES[request.setup["training_time"]]
            before = [slot for slot in slots if SLOT_MINUTES[slot] <= minutes]
            after = [slot for slot in slots if SLOT_MINUTES[slot] > minutes]
            for slot in (before[-1:] + after[:1]):
                weights[slot] = 1.5
    return weights


def slot_targets(request, targets):
    if _adds_training_snack(request):
        return _with_added_snack(request, targets)
    slots = _request_slots(request)
    weights = _carb_weights(request)
    macro_calories = (4 * targets["protein_g"] + 4 * targets["carbs_g"]
                      + 9 * targets["fat_g"])
    if request.before_training_rules and request.training_day and len(slots) > 1:
        window = _request_window(request)
        if window.before_kind == "light" and window.before_slot in slots:
            n = len(slots)
            light_cal = 0.7 * (targets["calories"] / n)
            light_macro_cal = 0.7 * (macro_calories / n)
            light_prot = min(
                targets["protein_g"],
                0.5 * (targets["protein_g"] / n),
                light_macro_cal * 0.25 / 4,
            )
            light_fat = min(
                targets["fat_g"],
                0.35 * (targets["fat_g"] / n),
                light_macro_cal * 0.15 / 9,
            )
            light_carbs = min(
                targets["carbs_g"],
                max(0.0, (light_macro_cal - 4 * light_prot - 9 * light_fat) / 4),
            )
            rem_light_cal = max(0.0, light_macro_cal - 4 * light_prot - 4 * light_carbs)
            light_fat = min(targets["fat_g"], rem_light_cal / 9)

            other_slots = [slot for slot in slots if slot != window.before_slot]
            other_n = len(other_slots)
            rem_cal = targets["calories"] - light_cal
            rem_prot = targets["protein_g"] - light_prot
            rem_carbs = targets["carbs_g"] - light_carbs
            rem_fat = targets["fat_g"] - light_fat
            rem_macro_cal = 4 * rem_prot + 4 * rem_carbs + 9 * rem_fat
            other_weight_sum = sum(weights[slot] for slot in other_slots)

            by_slot = {
                window.before_slot: {
                    "protein_g": light_prot,
                    "carbs_g": light_carbs,
                    "fat_g": light_fat,
                    "calories": light_cal,
                }
            }
            for slot in other_slots:
                slot_prot = rem_prot / other_n
                slot_carbs = rem_carbs * weights[slot] / other_weight_sum
                slot_fat = (rem_macro_cal / other_n - 4 * slot_prot - 4 * slot_carbs) / 9
                by_slot[slot] = {
                    "protein_g": slot_prot,
                    "carbs_g": slot_carbs,
                    "fat_g": slot_fat,
                    "calories": rem_cal / other_n,
                }
            return {slot: by_slot[slot] for slot in slots}
    return {slot: {
        "protein_g": targets["protein_g"] / len(slots),
        "carbs_g": targets["carbs_g"] * weights[slot] / sum(weights.values()),
        "fat_g": (macro_calories / len(slots) - 4 * targets["protein_g"] / len(slots)
                  - 4 * targets["carbs_g"] * weights[slot] / sum(weights.values())) / 9,
        "calories": targets["calories"] / len(slots),
    } for slot in slots}


def role_tiers(slot, role):
    """Staple tags for a slot's role, most specific list first (#966).

    Snacks use their own list (fruit, nuts) when one survives the Player's
    restrictions; otherwise the general list. No staple is tagged for snack
    protein, so snacks fall back to breakfast proteins (eggs, yogurt, cheese).
    """
    if slot.endswith("_snack"):
        fallback = {role, f"breakfast_{role}"} if role == "protein" else {role}
        return ({f"snack_{role}"}, fallback)
    meal_type = "breakfast" if slot == "breakfast" else "main"
    return ({role, f"{meal_type}_{role}"},)


def role_matches(food, slot, role):
    return any(tags & set(food["staple_roles"]) for tags in role_tiers(slot, role))


def _food_allowed(food, restrictions):
    return (food["reviewed"] and not food.get("hidden", False)
            and not set(restriction_reasons(food, restrictions)) - {"disliked"})


def _role_candidates(request, slot, role):
    restrictions = request.setup["restrictions"]
    allowed = [food for food in request.staples
               if role_matches(food, slot, role) and _food_allowed(food, restrictions)]
    swap_id = request.swaps.get(slot, {}).get(role)
    swap = next((food for food in allowed if food["id"] == swap_id), None)
    explicit = request.swap_foods.get(swap_id)
    if swap is None and explicit and _food_allowed(explicit, restrictions):
        swap = explicit
    if swap is not None:
        selected = [swap]
    else:
        liked = [food for food in allowed if food["id"] not in restrictions["dislikes"]]
        if not request.liver_allowed:
            # Keep liver only when nothing else is left for this part.
            liked = [food for food in liked if not is_liver(food)] or liked
        if role == "protein":
            avoided = _avoided_proteins(request, slot)
            liked = [food for food in liked if str(food["id"]) not in avoided] or liked
        tiers = ([food for food in liked if tags & set(food["staple_roles"])] for tags in role_tiers(slot, role))
        selected = next((tier for tier in tiers if tier), [])
        if "anemia" in (restrictions.get("health_conditions") or ()):
            # Anemia (#1061): iron-rich foods first where there is a choice.
            from core.health_food_rules import iron_rich

            selected = sorted(selected, key=lambda food: not iron_rich(food))
    return [{**food, "role": role, "swapped": food["id"] == swap_id} for food in selected]


def _restricted_away(request, slot, role):
    """True when reviewed Staples exist for the role but the Player's restrictions remove all."""
    return any(role_matches(food, slot, role) and food["reviewed"] and not food.get("hidden", False)
               for food in request.staples)


def _candidate_foods(request, slot):
    """Return each role's foods, or (None, role) naming a role the Player's restrictions emptied."""
    choices = [_role_candidates(request, slot, role) for role in ROLES]
    empty = [role for role, foods in zip(ROLES, choices) if not foods]
    if not empty:
        return choices, None
    # Name the part only when the Player can fix it; a missing Staple list is ours.
    return None, empty[0] if all(_restricted_away(request, slot, role) for role in empty) else None


def _nutrient_vector(food):
    return tuple(float(food["nutrients"][key]) for key in NUTRIENT_KEYS)


def _meal_food(food, grams):
    return {key: food.get(key) for key in (
        "id", "name", "arabic_name", "portion_label", "portion_grams", "role", "swapped",
    )} | {"grams": grams, "nutrients_per_100g": dict(zip(NUTRIENT_KEYS, _nutrient_vector(food)))}


def meal_totals(foods):
    return {target: sum(food["nutrients_per_100g"][nutrient] * food["grams"] / 100 for food in foods)
            for target, nutrient in zip(TARGET_KEYS, NUTRIENT_KEYS)}


def meal_food_macros(food):
    nutrients = food.get("nutrients_per_100g", {})
    grams = float(food["grams"])
    return {target: (None if nutrients.get(nutrient) is None
                     else float(nutrients[nutrient]) * grams / 100)
            for target, nutrient in zip(TARGET_KEYS, NUTRIENT_KEYS)}


#: Kept with a saved meal for later swaps, never sent to the app.
MEAL_SWAP_KEYS = frozenset({"swap_base", "cooking_fat_max_g", "protein_max_g", "planned_meal"})


def meals_with_food_macros(meals):
    return [{**{key: value for key, value in meal.items() if key not in MEAL_SWAP_KEYS},
             "foods": [{**food, "macros": meal_food_macros(food), "part": food_part(food)}
                       for food in meal["foods"]]}
            for meal in meals]


def meal_target_deviation(totals, targets):
    return {key: totals[key] - target for key, target in targets.items()}


def _portioned_meal(slot, share, foods, grams):
    portions = [_meal_food(food, amount) for food, amount in zip(foods, grams)]
    totals = meal_totals(portions)
    return {"slot": slot, "targets": share, "foods": portions, "totals": totals,
            "target_deviation": meal_target_deviation(totals, share)}


def _day_gaps(totals, targets):
    gaps = []
    labels = (("kcal", "سعرة"), ("g protein", "غ بروتين"),
              ("g carbs", "غ كربوهيدرات"), ("g fat", "غ دهون"))
    for key, tolerance, (english, arabic) in zip(TARGET_KEYS, TOLERANCES, labels):
        delta = totals[key] - targets[key]
        if abs(delta) <= targets[key] * tolerance + 1e-8:
            continue
        step = 10 if key == "calories" else 5
        amount = max(step, floor(abs(delta) / step + .5) * step)
        gaps.append((f"{amount} {english} {'over' if delta > 0 else 'under'}",
                     f"{'زيادة' if delta > 0 else 'نقص'} {amount} {arabic}", delta))
    return gaps


def day_gap_note(totals, targets):
    """Only out-of-tolerance nutrients are named, rounded to 10 kcal / 5 g."""
    gaps = _day_gaps(totals, targets)
    if not gaps:
        return None
    under, over = any(gap[2] < 0 for gap in gaps), any(gap[2] > 0 for gap in gaps)
    advice_en = ("Add a snack or a bigger portion." if under and not over else
                 "Try a smaller portion or a different food." if over and not under else
                 "Try different foods or adjust portions.")
    advice_ar = ("أضف وجبة خفيفة أو حصة أكبر." if under and not over else
                 "جرّب حصة أصغر أو طعامًا مختلفًا." if over and not under else
                 "جرّب أطعمة مختلفة أو عدّل الحصص.")
    return {"en": "About " + " and ".join(gap[0] for gap in gaps) + ". " + advice_en,
            "ar": "تقريبًا: " + " و".join(gap[1] for gap in gaps) + ". " + advice_ar}


def vegan_gap_note(meals):
    """The day's gap note when plant foods leave it short of protein, else None (#1177)."""
    totals = {key: sum(meal["totals"][key] for meal in meals) for key in TARGET_KEYS}
    targets = {key: sum(meal["targets"][key] for meal in meals) for key in TARGET_KEYS}
    if not any(english.endswith("g protein under") for english, _arabic, _delta in _day_gaps(totals, targets)):
        return None
    note = day_gap_note(totals, targets)
    # Keep every named amount; only the advice changes, a bigger portion won't fix it.
    return {
        "en": note["en"].split(". ", 1)[0] + ". The vegan foods that suit you have less protein. "
              "Talk to a dietitian if you need to make it up.",
        "ar": note["ar"].split(". ", 1)[0] + ". الأكل الصيامي المناسب ليك بروتينه أقل. "
              "كلّم أخصائي تغذية لو محتاج تكمّله.",
    }


def _day_candidates(request, shares):
    candidates = []
    cache = {}
    apply_meal_limits = bool(request.meal_amount_limits)
    for slot, share in shares.items():
        choices, missing = _candidate_foods(request, slot)
        if choices is None:
            return [], ("staples", slot, missing)
        targets = tuple(share[key] for key in TARGET_KEYS)
        cache_key = (
            tuple(tuple((food["id"], food["swapped"]) for food in foods) for foods in choices),
            targets,
            apply_meal_limits,
        )
        if cache_key not in cache:
            cache[cache_key] = meal_candidates(
                choices, targets, NUTRIENT_KEYS, meal_amount_limits=apply_meal_limits,
            )
        meals = cache[cache_key]
        if not meals:
            return [], ("portions", slot, None)
        candidates.append(meals)
    return candidates, None


def _effective_limits(limits):
    base = {
        "organ_meat_meals_per_day": MAX_ORGAN_MEAT_MEALS_PER_DAY,
        "red_meat_max_grams_per_day": MAX_RED_MEAT_GRAMS_PER_WEEK,
        "oily_fish_max_grams_per_day": OILY_FISH_PORTION_G,
        "canned_tuna_allowed": True,
        "max_whole_eggs_per_day": MAX_WHOLE_EGGS_PER_DAY,
    }
    if limits:
        base.update(limits)
    return base


def _limit_excludes_food(food, limits):
    if limits["organ_meat_meals_per_day"] <= 0 and is_organ_meat(food):
        return True
    if limits["red_meat_max_grams_per_day"] <= 0 and is_red_meat(food):
        return True
    if limits["oily_fish_max_grams_per_day"] <= 0 and is_oily_fish(food):
        return True
    if not limits["canned_tuna_allowed"] and is_canned_tuna(food):
        return True
    if limits["max_whole_eggs_per_day"] <= 0 and is_whole_egg(food):
        return True
    return False


def _adjusted_food(
    food, role, limits, protein_ceiling_g, *,
    cooking_fat_cap_g=None, is_cooking_fat=False, is_side_legume=False,
    apply_meal_limits=False,
):
    tagged = {**food, "role": role, "swapped": bool(food.get("swapped"))}
    lower, upper = portion_limits(tagged)
    changed = False
    if apply_meal_limits:
        cap = meal_amount_limit_grams(tagged)
        if cap is not None:
            bounded = portion_bounds_with_cap(tagged, cap)
            if bounded is None:
                return None
            new_lower, new_upper = bounded
            if new_lower != lower or new_upper != upper:
                lower, upper = new_lower, new_upper
                changed = True
    if protein_ceiling_g is not None and role == "protein" and lower > 50:
        lower = 50
        changed = True
    if not tagged["swapped"]:
        if role == "" and is_whole_egg(tagged):
            # 1 to 2 eggs (50..100 g) in 50 g steps beside another protein (#1191).
            lower = WHOLE_EGG_GRAMS
            upper = min(upper, MAX_SIDE_EGG_GRAMS_PER_MEAL)
            tagged["step_grams"] = SIDE_EGG_STEP_GRAMS
            changed = True
        if role == "" and is_side_legume:
            if upper > MAX_SIDE_LEGUME_GRAMS_PER_MEAL:
                upper = MAX_SIDE_LEGUME_GRAMS_PER_MEAL
                changed = True
            if lower > upper:
                lower = upper
                changed = True
        if is_cooking_fat and cooking_fat_cap_g is not None:
            if cooking_fat_cap_g < upper:
                upper = cooking_fat_cap_g
                changed = True
            if lower > upper:
                lower = upper
                changed = True
        if str(tagged["id"]) in BANANA_IDS and upper > MAX_BANANA_GRAMS_PER_MEAL:
            upper = MAX_BANANA_GRAMS_PER_MEAL
            changed = True
        if is_whole_egg(tagged):
            egg_cap = limits["max_whole_eggs_per_day"] * WHOLE_EGG_GRAMS
            if egg_cap < upper:
                upper = egg_cap
                changed = True
            if lower > upper:
                lower = upper
                changed = True
        if is_red_meat(tagged) and limits["red_meat_max_grams_per_day"] < upper:
            upper = limits["red_meat_max_grams_per_day"]
            changed = True
        if is_oily_fish(tagged) and limits["oily_fish_max_grams_per_day"] < upper:
            upper = limits["oily_fish_max_grams_per_day"]
            changed = True
    if upper < lower or upper <= 0:
        return None
    if changed:
        tagged["min_grams"] = lower
        tagged["max_grams"] = upper
    return tagged


def _part_nutrient_index(part):
    role = part.get("role", "")
    if role == "protein":
        return 1
    if role == "carb":
        return 2
    if role == "vegetable_fat":
        return 3
    groups = set(part.get("groups") or ())
    if groups and groups <= _FAT_EXTRA_GROUPS:
        return 3
    if groups and groups <= _PROTEIN_EXTRA_GROUPS:
        return 1
    return 2


def _slot_swaps(request, slot):
    restrictions = request.setup["restrictions"]
    resolved = {}
    for role, swap_id in (request.swaps.get(slot) or {}).items():
        if role not in ROLES or not swap_id:
            continue
        swap = next(
            (food for food in request.staples if str(food["id"]) == str(swap_id) and _food_allowed(food, restrictions)),
            None,
        )
        if swap is None:
            explicit = request.swap_foods.get(swap_id)
            if explicit and _food_allowed(explicit, restrictions):
                swap = explicit
        if swap is not None:
            resolved[role] = {**swap, "swapped": True}
    return resolved


def _group_foods(part_groups, groups_map, allowed_by_id, anemia):
    seen = set()
    foods = []
    for group_name in part_groups:
        for food_id in groups_map.get(group_name, ()):
            fid = str(food_id)
            if fid not in seen and fid in allowed_by_id:
                seen.add(fid)
                foods.append(allowed_by_id[fid])
    if anemia:
        from core.health_food_rules import iron_rich

        foods = sorted(foods, key=lambda food: not iron_rich(food))
    return foods


def _slot_combo_kind(slot):
    if slot == "breakfast":
        return "breakfast"
    if slot == "lunch":
        return "main"
    if slot == "dinner":
        return "main_dinner"
    return "snack"


def _keeps_full_rule(rules, slot, mode, foods):
    return meal_satisfies_animal_mode(rules, slot, foods, mode)


def _before_training_snacks(totals, *, added):
    """Which snacks may stand right before training, by their totals (#1246)."""
    enough = totals[:, TARGET_KEYS.index("carbs_g")] >= BEFORE_TRAINING_SNACK_MIN_CARBS_G - 1e-6
    if added:
        return enough & (totals[:, 0] <= ADDED_SNACK_MAX_KCAL + 1e-6)
    return enough if enough.any() else np.ones(len(totals), dtype=bool)


def _combo_slot_candidates(
    request, slot, share, limits, allowed_by_id, unlimit_by_id, occasional_ids,
    *, before_kind=None, animal_mode="off", apply_bt_exclusions=True, full_animal_mode=None, every_cost=False,
    avoided=frozenset(),
):
    rules = request.rules
    groups_map = rules.get("groups") or {}
    restrictions = request.setup["restrictions"]
    is_vegetarian = bool(restrictions.get("vegetarian"))
    anemia = "anemia" in (restrictions.get("health_conditions") or ())
    swaps = _slot_swaps(request, slot)
    ceiling = request.protein_ceiling_g
    targets = tuple(share[key] for key in TARGET_KEYS)

    cooking_fat_ids = frozenset(
        str(fid) for g in _COOKING_FAT_GROUPS for fid in groups_map.get(g, ())
    )
    side_legume_ids = frozenset(
        str(fid) for g in _SIDE_LEGUME_GROUPS for fid in groups_map.get(g, ())
    )
    cooking_fat_cap_g = (
        before_training_max_cooking_fat_g(rules) if before_kind is not None else None
    )
    if before_kind is not None and apply_bt_exclusions:
        slot_allowed_by_id = {
            fid: food
            for fid, food in allowed_by_id.items()
            if food_allowed_before_training(rules, fid, before_kind)
        }
        slot_unlimit_by_id = {
            fid: food
            for fid, food in unlimit_by_id.items()
            if food_allowed_before_training(rules, fid, before_kind)
        }
    else:
        slot_allowed_by_id = allowed_by_id
        slot_unlimit_by_id = unlimit_by_id

    # Pick one cooking fat deterministically per slot so cooked main meals are
    # searched once with an optional 0..15 g (or 0..5 g before training) cooking-fat part.
    apply_meal_limits = bool(request.meal_amount_limits)
    cooking_fat_raw = _group_foods(("oil", "ghee"), groups_map, slot_allowed_by_id, False)
    prices = request.food_prices
    if prices is not None:
        cooking_fat_raw = sorted(cooking_fat_raw, key=lambda food: food_cost_key(food, prices))
    slot_cooking_fat = None
    for fat in cooking_fat_raw:
        adj = _adjusted_food(
            fat, "", limits, ceiling,
            cooking_fat_cap_g=cooking_fat_cap_g, is_cooking_fat=True,
            apply_meal_limits=apply_meal_limits,
        )
        if adj is not None:
            slot_cooking_fat = {**adj, "_optional_zero": True}
            break

    allow_veg_only = (
        bool(request.before_training_rules) or bool(request.animal_protein_rule)
    ) and is_vegetarian
    slot_combos = [
        (combo_index, combo)
        for combo_index, combo in enumerate(rules.get("combinations") or ())
        if slot_allowed_for_combination(slot, combo.get("slots") or ())
        and (allow_veg_only or not combo.get("vegetarian_only"))
        and (before_kind == "snack" or not combo.get("before_training_only"))
        and combo_allowed_for_animal_mode(combo, slot, animal_mode)
        and plant_meal_allowed(combo, restrictions, animal_mode)
        and all(
            role in {
                p.get("role")
                for p in (*(combo.get("parts") or ()), *(combo.get("extra") or ()))
                if p.get("role")
            }
            for role in swaps
        )
    ]
    for role, swapped_food in swaps.items():
        swapped_groups = food_groups(rules, swapped_food)
        if not swapped_groups:
            continue
        matching = [
            (combo_index, combo)
            for combo_index, combo in slot_combos
            if any(
                p.get("role") == role and bool(swapped_groups & set(p.get("groups") or ()))
                for p in (*(combo.get("parts") or ()), *(combo.get("extra") or ()))
            )
        ]
        if matching:
            slot_combos = matching

    pooled = []
    priced_combos = []
    had_unrestricted_combo = False
    had_non_bt_combo = False
    for combo_index, combo in slot_combos:
        parts = combo.get("parts") or ()
        extras = combo.get("extra") or ()

        if before_kind is not None and not had_non_bt_combo:
            if all(
                (part.get("role") in swaps) or any(
                    str(fid) in allowed_by_id
                    for g in part.get("groups") or ()
                    for fid in groups_map.get(g, ())
                )
                for part in parts
            ):
                had_non_bt_combo = True

        # Check if this combo had foods before weekly limits (for unavailable reason).
        if all(
            (part.get("role") in swaps) or any(
                str(fid) in slot_unlimit_by_id
                for g in part.get("groups") or ()
                for fid in groups_map.get(g, ())
            )
            for part in parts
        ):
            had_unrestricted_combo = True

        base_choices = []
        base_nutrients = []
        valid = True
        for part in parts:
            role = part.get("role", "")
            if role in swaps:
                adj = _adjusted_food(
                    swaps[role], role, limits, ceiling, apply_meal_limits=apply_meal_limits,
                )
                part_foods = [adj] if adj is not None else []
            else:
                raw = _group_foods(part.get("groups") or (), groups_map, slot_allowed_by_id, anemia)
                if role == "protein" and avoided:
                    raw = [food for food in raw if str(food["id"]) not in avoided]
                part_foods = [
                    adj for food in raw
                    if (adj := _adjusted_food(
                        food, role, limits, ceiling,
                        cooking_fat_cap_g=cooking_fat_cap_g,
                        is_cooking_fat=str(food["id"]) in cooking_fat_ids,
                        is_side_legume=str(food["id"]) in side_legume_ids,
                        apply_meal_limits=apply_meal_limits,
                    )) is not None
                ]
            if not part_foods:
                valid = False
                break
            base_choices.append(part_foods)
            base_nutrients.append(_part_nutrient_index(part))
        if not valid:
            continue

        variants = [(base_choices, base_nutrients)]
        for extra in extras:
            role = extra.get("role", "")
            extra_groups = set(extra.get("groups") or ())
            if role == "" and extra_groups and extra_groups <= _COOKING_FAT_GROUPS:
                if slot_cooking_fat is not None:
                    variants = [
                        (choices + [[slot_cooking_fat]], nutrients + [3])
                        for choices, nutrients in variants
                    ]
                continue
            if role in swaps:
                adj = _adjusted_food(
                    swaps[role], role, limits, ceiling, apply_meal_limits=apply_meal_limits,
                )
                if adj is None:
                    variants = []
                    break
                variants = [
                    (choices + [[adj]], nutrients + [_part_nutrient_index(extra)])
                    for choices, nutrients in variants
                ]
            else:
                raw = _group_foods(extra.get("groups") or (), groups_map, slot_allowed_by_id, anemia)
                extra_foods = [
                    adj for food in raw
                    if (adj := _adjusted_food(
                        food, role, limits, ceiling,
                        cooking_fat_cap_g=cooking_fat_cap_g,
                        is_cooking_fat=str(food["id"]) in cooking_fat_ids,
                        is_side_legume=str(food["id"]) in side_legume_ids,
                        apply_meal_limits=apply_meal_limits,
                    )) is not None
                ]
                if extra_foods:
                    extra_n = _part_nutrient_index(extra)
                    variants = variants + [
                        (choices + [extra_foods], nutrients + [extra_n])
                        for choices, nutrients in variants
                    ]

        for var_index, (choices, nutrients) in enumerate(variants):
            if prices is not None:
                priced_combos.append(((combo_index, var_index), choices, nutrients))
                continue
            cands = meal_candidates(
                choices,
                targets,
                NUTRIENT_KEYS,
                part_nutrients=tuple(nutrients),
                limit=_COMBO_CANDIDATES,
                keep_low_protein=ceiling is not None,
                order_prefix=(combo_index, var_index),
                max_tuples=_COMBO_MAX_TUPLES,
                meal_amount_limits=apply_meal_limits,
            )
            pooled.extend(cands)

    suits = None
    if before_kind == "snack":
        # The added snack stays small; without a fitting one the day keeps its three meals.
        suits = partial(
            _before_training_snacks, added=slot == ADDED_SNACK_SLOT and request.setup["meal_count"] == 3,
        )
    if priced_combos:
        # One-meal rule (#1192): mark which meals keep the full rule.
        meals = cheap_slot_meals(
            priced_combos, targets, NUTRIENT_KEYS, prices,
            keep_low_protein=ceiling is not None, meal_amount_limits=apply_meal_limits,
            keeps_animal=None if full_animal_mode is None else partial(
                _keeps_full_rule, rules, slot, full_animal_mode,
            ),
            every_cost=every_cost, suits=suits,
        )
        if meals:
            return meals, None
    if pooled and suits is not None:
        pooled = [item for item, kept in zip(pooled, suits(np.array([item.totals for item in pooled]))) if kept]

    if not pooled:
        if had_unrestricted_combo:
            return [], "limits"
        if before_kind is not None and had_non_bt_combo:
            return [], "before_training"
        return [], "staples"

    def _meal_is_everyday(candidate):
        return not any(
            str(food["id"]) in occasional_ids and not food.get("swapped")
            for food, _grams in candidate.choices
        )

    return _shortlist(
        pooled,
        targets,
        _SLOT_CANDIDATES,
        keep_low_protein=ceiling is not None,
        protein_diversity=slot in ("lunch", "dinner"),
        is_everyday=_meal_is_everyday if occasional_ids else None,
    ), None


def _day_state_allowed(state, limits):
    organ_meals = 0
    red_meat_g = 0.0
    oily_fish_g = 0.0
    whole_egg_g = 0.0
    for meal in state.choices:
        meal_has_organ = False
        for food, grams in meal.choices:
            if food.get("swapped"):
                continue
            if is_organ_meat(food):
                meal_has_organ = True
            if is_red_meat(food):
                red_meat_g += grams
            if is_oily_fish(food):
                oily_fish_g += grams
            if is_whole_egg(food):
                whole_egg_g += grams
        if meal_has_organ:
            organ_meals += 1
    if organ_meals > limits["organ_meat_meals_per_day"]:
        return False
    if red_meat_g > limits["red_meat_max_grams_per_day"] + 1e-6:
        return False
    if oily_fish_g > limits["oily_fish_max_grams_per_day"] + 1e-6:
        return False
    if whole_egg_g > limits["max_whole_eggs_per_day"] * WHOLE_EGG_GRAMS + 1e-6:
        return False
    return True


def _same_lunch_dinner_protein(state, slots):
    if "lunch" not in slots or "dinner" not in slots:
        return False
    lunch_meal = state.choices[slots.index("lunch")]
    dinner_meal = state.choices[slots.index("dinner")]
    lunch_prot = next((str(food["id"]) for food, _g in lunch_meal.choices if food.get("role") == "protein"), None)
    dinner_prot = next((str(food["id"]) for food, _g in dinner_meal.choices if food.get("role") == "protein"), None)
    return lunch_prot is not None and lunch_prot == dinner_prot


def _day_tie_penalty(state, slots, occasional_ids, repeat_ids, *, bt_snack_slot=None):
    same_ld = 1 if _same_lunch_dinner_protein(state, slots) else 0
    fruit_only_bt_snack = 0
    if bt_snack_slot is not None and bt_snack_slot in slots:
        bt_meal = state.choices[slots.index(bt_snack_slot)]
        if not any(food.get("role") == "protein" for food, _grams in bt_meal.choices):
            fruit_only_bt_snack = 1
    occasional_count = sum(
        1
        for meal in state.choices
        for food, _grams in meal.choices
        if str(food["id"]) in occasional_ids and not food.get("swapped")
    )
    appearances = {}
    for meal in state.choices:
        seen_in_meal = set()
        for food, _grams in meal.choices:
            fid = str(food["id"])
            if food.get("role") == "protein" or fid in repeat_ids:
                seen_in_meal.add(fid)
        for fid in seen_in_meal:
            appearances[fid] = appearances.get(fid, 0) + 1
    repeated_count = sum(count - 1 for count in appearances.values() if count > 1)
    return (same_ld, fruit_only_bt_snack, occasional_count, repeated_count)


def _second_pass_shares(shares, targets, selected, protein_ceiling_g, *, fixed_slots=()):
    slots = list(shares.keys())
    adjustable = [
        slot for slot in slots
        if slot in ("breakfast", "lunch", "dinner") and slot not in fixed_slots
    ]
    if not adjustable:
        adjustable = [slot for slot in slots if slot in ("breakfast", "lunch", "dinner")]
    if not adjustable:
        return None
    missing = {
        key: targets[key] - selected.totals[idx]
        for idx, key in enumerate(TARGET_KEYS)
    }
    search_shares = {slot: dict(share) for slot, share in shares.items()}
    for key in TARGET_KEYS:
        total_adj = sum(shares[slot][key] for slot in adjustable)
        for slot in adjustable:
            weight = (shares[slot][key] / total_adj) if total_adj > 0 else (1.0 / len(adjustable))
            search_shares[slot][key] = max(0.0, shares[slot][key] + missing[key] * weight)
    if protein_ceiling_g is not None:
        fixed_prot = sum(search_shares[slot]["protein_g"] for slot in slots if slot not in adjustable)
        adj_prot = sum(search_shares[slot]["protein_g"] for slot in adjustable)
        max_adj_prot = max(0.0, float(protein_ceiling_g) - fixed_prot)
        if adj_prot > max_adj_prot and adj_prot > 0:
            scale = max_adj_prot / adj_prot
            for slot in adjustable:
                search_shares[slot]["protein_g"] *= scale
    return search_shares


def _variety_score(penalty):
    """The day tie penalty as one number, its first part counting most."""
    score = 0.0
    for part in penalty:
        score = score * 10 + min(part, 9)
    return score


def _remember(memory, key, value):
    while len(memory) >= _REMEMBERED_DAYS:
        memory.pop(next(iter(memory)), None)
    memory[key] = value


def _inputs_key(request, *inputs):
    """The same key for the same search, also for a request read back from a saved plan."""
    swaps = {slot: roles for slot, roles in (request.swaps or {}).items() if roles}
    searched = replace(request, swaps=swaps, swap_foods=request.swap_foods if swaps else {})
    return sha256(
        json.dumps([asdict(searched), *inputs], sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def _sizes_of(day, slots, day_targets):
    """The day's own meal sizes as slot targets, with what it misses spread over them."""
    missing = [(target - total) / len(slots) for target, total in zip(day_targets, day.totals)]
    return {
        slot: {
            key: max(0.0, meal.totals[index] + missing[index]) for index, key in enumerate(TARGET_KEYS)
        }
        for slot, meal in zip(slots, day.choices)
    }


def _refined_cheapest_day(request, selected, slots, day_targets, run_pass):
    """Search again around the cheap day's own meal sizes while that saves money (#1192)."""
    def _key(day):
        gap, rel_sq = fit_error(day.totals, day_targets)
        cost = sum(meal_cost(meal.choices, request.food_prices) for meal in day.choices)
        return round(gap, 12), round(cost, 2), rel_sq

    for _ in range(_CHEAPEST_REFINEMENTS):
        better, _reason = run_pass(_sizes_of(selected, slots, day_targets))
        if better is None or _key(better) >= _key(selected):
            break
        selected = better
    return selected


def _generate_meals_with_rules(request, targets, shares, *, _allow_animal_relax=True):
    restrictions = request.setup["restrictions"]
    limits = _effective_limits(request.limits)
    groups_map = request.rules.get("groups") or {}
    occasional_ids = frozenset(
        str(fid)
        for gname in (request.rules.get("occasional") or ())
        for fid in groups_map.get(gname, ())
    )
    repeat_ids = frozenset(
        str(fid)
        for gname in _REPEAT_COUNTED_GROUPS
        for fid in groups_map.get(gname, ())
    )
    unlimit_by_id = {
        str(food["id"]): food
        for food in request.staples
        if _food_allowed(food, restrictions) and food["id"] not in restrictions["dislikes"]
    }
    allowed_by_id = {
        fid: food for fid, food in unlimit_by_id.items() if not _limit_excludes_food(food, limits)
    }

    window = (
        _request_window(request)
        if request.before_training_rules
        else None
    )
    slot_cache = {}

    def _build_slot(slot, share, *, relaxed=False, every_cost=False):
        swaps = request.swaps.get(slot) or {}
        slot_bt_kind = (
            window.before_kind
            if window is not None and slot == window.before_slot
            else None
        )
        slot_animal_mode = animal_protein_slot_mode(
            request.rules,
            slot,
            request.staples,
            restrictions,
            enabled=bool(request.animal_protein_rule),
        )
        full_animal_mode = None
        if relaxed and slot_animal_mode not in ("off", "plant_fallback"):
            full_animal_mode, slot_animal_mode = slot_animal_mode, RELAXED_ANIMAL_MODE
        apply_bt_exclusions = (
            before_training_exclusions_apply(
                request.rules,
                slot,
                slot_bt_kind,
                request.staples,
                restrictions,
                animal_mode=slot_animal_mode,
                allow_vegetarian_only=bool(request.before_training_rules) or bool(request.animal_protein_rule),
            )
            if slot_bt_kind is not None
            else False
        )
        cache_key = (
            _slot_combo_kind(slot),
            slot_bt_kind,
            apply_bt_exclusions,
            slot_animal_mode,
            every_cost,
            tuple(round(share[key], 6) for key in TARGET_KEYS),
            tuple(sorted((role, str(fid)) for role, fid in swaps.items() if role in ROLES and fid)),
            _avoided_proteins(request, slot),
        )
        if cache_key not in slot_cache:
            for avoided in dict.fromkeys((_avoided_proteins(request, slot), frozenset())):
                slot_cache[cache_key] = _combo_slot_candidates(
                    request, slot, share, limits, allowed_by_id, unlimit_by_id, occasional_ids,
                    before_kind=slot_bt_kind,
                    animal_mode=slot_animal_mode,
                    apply_bt_exclusions=apply_bt_exclusions,
                    full_animal_mode=full_animal_mode,
                    every_cost=every_cost,
                    avoided=avoided,
                )
                if slot_cache[cache_key][0]:
                    break
        return slot_cache[cache_key]

    slots = list(shares.keys())
    day_targets_tuple = tuple(targets[key] for key in TARGET_KEYS)

    def _state_is_everyday(state):
        return not any(
            str(food["id"]) in occasional_ids and not food.get("swapped")
            for meal in state.choices
            for food, _grams in meal.choices
        )

    bt_snack_slot = (
        window.before_slot
        if window is not None and window.before_kind == "snack"
        else None
    )

    def _tie_penalty(state):
        return _day_tie_penalty(
            state, slots, occasional_ids, repeat_ids, bt_snack_slot=bt_snack_slot,
        )

    def _animal_rule(slot):
        return animal_protein_slot_mode(
            request.rules, slot, request.staples, restrictions, enabled=bool(request.animal_protein_rule),
        )

    def _slot_has_animal_rule(slot):
        return _animal_rule(slot) not in ("off", "plant_fallback")

    one_animal_meal = bool(
        request.food_prices is not None and request.one_animal_meal and request.animal_protein_rule
    )

    def _run_cheapest_pass(search_shares, one_meal=one_animal_meal):
        """The cheapest day; with ``one_meal`` one main meal carries the rule (#1192)."""
        slot_meals = []
        for slot in slots:
            meals, fail_reason = _build_slot(slot, search_shares[slot], relaxed=one_meal)
            if not meals:
                return None, fail_reason or "staples"
            if one_meal and not _slot_has_animal_rule(slot):
                meals = [PricedMeal(item.meal, item.cost, False) for item in meals]
            slot_meals.append(meals)
        selected, reason = choose_cheapest_day(
            slot_meals,
            day_targets_tuple,
            [tuple(search_shares[slot][key] for key in TARGET_KEYS) for slot in slots],
            limits,
            protein_ceiling=request.protein_ceiling_g,
            require_animal=one_meal and any(_slot_has_animal_rule(slot) for slot in slots),
            tie_penalty=_tie_penalty,
        )
        return selected, reason

    def _cheapest_day(one_meal=one_animal_meal):
        """The cheapest day under the rule and why there is none.

        The one-meal search starts at the cheapest full-rule day and keeps only
        cheaper days, so it never costs more (#1192). Both days are remembered, so
        no rule or budget searches for them again (#1240).
        """
        key = _inputs_key(replace(request, one_animal_meal=one_meal or None, day_budget_egp=None), targets, shares)
        if key not in _CHEAPEST_DAYS:
            search = partial(_run_cheapest_pass, one_meal=one_meal)
            # Different meals (#1241) only have to fit the budget, so they skip the full-rule start (#1264).
            starts_full = one_meal and not request.avoid_proteins
            day, reason = _cheapest_day(one_meal=False) if starts_full else (None, None)
            if day is None:
                day, reason = search(shares)
            if day is not None:
                day = _refined_cheapest_day(request, day, slots, day_targets_tuple, search)
            _remember(_CHEAPEST_DAYS, key, (day, reason))
        return _CHEAPEST_DAYS[key]

    def _budget_days(cheapest):
        """Fitting days over the whole range of costs, remembered for every budget (#1245)."""
        key = _inputs_key(replace(request, day_budget_egp=None), targets, shares)
        if key not in _BUDGET_DAYS:
            # The usual meal sizes and the cheap day's own: together they reach every cost.
            meals_by_size = [
                (
                    [_build_slot(slot, sizes[slot], relaxed=one_animal_meal, every_cost=True)[0] for slot in slots],
                    [tuple(sizes[slot][name] for name in TARGET_KEYS) for slot in slots],
                )
                for sizes in (shares, _sizes_of(cheapest, slots, day_targets_tuple))
            ]
            animal_slots = [slot for slot in slots if _slot_has_animal_rule(slot)]
            _remember(_BUDGET_DAYS, key, priced_days(
                meals_by_size, slots, day_targets_tuple, limits, request.food_prices, cheapest=cheapest, animal_slots=animal_slots,
                has_animal=lambda slot, foods: _keeps_full_rule(request.rules, slot, _animal_rule(slot), foods),
                quality=lambda day: _variety_score(_tie_penalty(day)),
                protein_ceiling=request.protein_ceiling_g,
                require_animal=one_animal_meal and bool(animal_slots),
            ))
        return _BUDGET_DAYS[key]

    def _run_pass(search_shares, *, limited_food=None):
        slot_candidates = []
        for slot in slots:
            cands, fail_reason = _build_slot(slot, search_shares[slot])
            if not cands:
                return None, fail_reason or "staples"
            slot_candidates.append(cands)
        return choose_day(
            slot_candidates,
            day_targets_tuple,
            [tuple(search_shares[slot][key] for key in TARGET_KEYS) for slot in slots],
            state_allowed=lambda state: _day_state_allowed(state, limits),
            protein_ceiling=request.protein_ceiling_g,
            tie_penalty=_tie_penalty,
            is_everyday=_state_is_everyday if occasional_ids else None,
            limited_food=limited_food,
        )

    selected, fail_reason = _cheapest_day() if request.food_prices is not None else _run_pass(shares)
    if selected is None:
        if request.avoid_proteins:
            # Other meals are a wish; the meal rules are not, so the wish goes first.
            return _generate_meals_with_rules(
                replace(request, avoid_proteins=None), targets, shares, _allow_animal_relax=_allow_animal_relax,
            )
        if request.meal_amount_limits:
            relaxed_request = replace(request, meal_amount_limits=False)
            relaxed_result = _generate_meals_with_rules(
                relaxed_request, targets, shares, _allow_animal_relax=False,
            )
            if relaxed_result.get("status") == "ready":
                return {**relaxed_result, "meal_amount_limits_relaxed": True}
        if _allow_animal_relax and request.animal_protein_rule:
            relaxed_request = replace(request, animal_protein_rule=False)
            relaxed_result = _generate_meals_with_rules(relaxed_request, targets, shares)
            if relaxed_result.get("status") == "ready":
                return {**relaxed_result, "animal_protein_relaxed": True}
        return {"status": "unavailable", "reason": fail_reason or "limits", "meals": []}

    budget_days = None
    if request.food_prices is not None and request.day_budget_egp is not None:
        budget_days = _budget_days(selected)
        selected = pick_day(budget_days, request.day_budget_egp).day
    gap1 = 0.0
    if request.food_prices is None:
        gap1, _ = fit_error(selected.totals, day_targets_tuple)
    if gap1 > 0.0:
        fixed_slots = (
            (window.before_slot,)
            if window is not None and window.before_kind == "light" and window.before_slot
            else ()
        )

        def _cmp_key(cand):
            gap, rel_sq = fit_error(cand.totals, day_targets_tuple)
            pen = _tie_penalty(cand) if gap == 0.0 else ()
            return (gap, pen, rel_sq, cand.normality, cand.order)

        adjusted_shares = _second_pass_shares(
            shares, targets, selected, request.protein_ceiling_g, fixed_slots=fixed_slots,
        )
        if adjusted_shares is not None:
            second, _ = _run_pass(adjusted_shares)
            if second is not None and _cmp_key(second) < _cmp_key(selected):
                selected = second
        if fit_error(selected.totals, day_targets_tuple)[0] > 0.0:
            # Still off target: search the same meals wider before accepting the day (#1225).
            wider = [
                _run_pass(sizes, limited_food=limit_columns)[0]
                for sizes in (shares, adjusted_shares) if sizes is not None
            ]
            selected = min(
                [selected, *(day for day in wider if day is not None)],
                key=lambda day: (wide_fit_error(day.totals, day_targets_tuple), _cmp_key(day)),
            )

    meals = [_portioned_meal(slot, share, [food for food, _grams in candidate.choices],
                            [grams for _food, grams in candidate.choices])
             for (slot, share), candidate in zip(shares.items(), selected.choices)]
    totals = {key: sum(meal["totals"][key] for meal in meals) for key in TARGET_KEYS}
    if window is not None:
        # A later swap may raise the cooking fat, but not right before training (#1220).
        light_cap = before_training_max_cooking_fat_g(request.rules)
        for meal in meals:
            is_light = light_cap is not None and meal["slot"] == window.before_slot
            meal["cooking_fat_max_g"] = light_cap if is_light else float(CATEGORY_LIMITS["oils"][1])
    if request.protein_ceiling_g is not None:
        # Swaps in every meal together still stay under the day's protein number (#1242).
        room = max(0.0, float(request.protein_ceiling_g) - totals["protein_g"]) / len(meals)
        for meal in meals:
            meal["protein_max_g"] = meal["totals"]["protein_g"] + room
    result = {"status": "ready", "meals": meals, "totals": totals,
              "gap_note": day_gap_note(totals, targets)}
    if one_animal_meal:
        result["one_animal_meal"] = True
    if budget_days is not None:
        result["budget_days"] = [entry.summary for entry in budget_days]
    return result


def generate_meals(request):
    """Build the day for ``request``."""
    result = _generate_with_snack(request)
    result.pop("budget_days", None)
    return result


def list_budget_days(request):
    """``PricedDay.summary`` rows of the days a budget can choose from, cheapest first (#1245)."""
    return _generate_with_snack(replace(request, day_budget_egp=0.0)).get("budget_days") or []


def _generate_with_snack(request):
    """Build the day; an added training snack is left out when no snack food fits (#1176)."""
    result = _generate_day(request)
    if not _adds_training_snack(request):
        return result
    if result["status"] != "ready":
        return _generate_day(replace(request, training_snack=None))
    return {**result, "meals": [
        {**meal, "before_training_snack": True} if meal["slot"] == ADDED_SNACK_SLOT else meal
        for meal in result["meals"]
    ]}


def _generate_day(request):
    """Keep limits inviolable; evaluate fit on the day, never require a slot fit."""
    # A plan saved without every macro key (or with an empty map fallback) has no
    # target for it; missing and None read as zero and leave the day unavailable.
    raw_targets = request.targets if isinstance(request.targets, dict) else {}
    targets = {key: raw_targets.get(key) or 0 for key in TARGET_KEYS}
    if any(not isfinite(targets[key]) or targets[key] < 0 for key in TARGET_KEYS):
        raise ValueError("Meal targets must be finite and non-negative.")
    if not any(targets[key] for key in TARGET_KEYS[1:]):
        # No macro targets to portion against: the Player needs targets first,
        # not different staples (#753).
        return {"status": "unavailable", "reason": "targets", "meals": []}
    shares = slot_targets(request, targets)
    if request.rules is not None:
        return _generate_meals_with_rules(request, targets, shares)
    candidates, problem = _day_candidates(request, shares)
    if problem:
        reason, slot, role = problem
        if request.meal_amount_limits and reason == "portions":
            relaxed_request = replace(request, meal_amount_limits=False)
            relaxed_result = _generate_day(relaxed_request)
            if relaxed_result.get("status") == "ready":
                return {**relaxed_result, "meal_amount_limits_relaxed": True}
        unavailable = {"status": "unavailable", "reason": reason, "meals": []}
        if role is not None:
            # The Player's restrictions emptied this part: name it so they can fix it (#966).
            unavailable.update(missing_slot=slot, missing_role=role)
        return unavailable
    selected = choose_day(candidates, tuple(targets[key] for key in TARGET_KEYS),
                          [tuple(share[key] for key in TARGET_KEYS) for share in shares.values()],
                          counted=lambda meal: counted_organ_meat(food for food, _grams in meal.choices),
                          limit=MAX_ORGAN_MEAT_MEALS_PER_DAY)
    meals = [_portioned_meal(slot, share, [food for food, _grams in candidate.choices],
                            [grams for _food, grams in candidate.choices])
             for (slot, share), candidate in zip(shares.items(), selected.choices)]
    totals = {key: sum(meal["totals"][key] for meal in meals) for key in TARGET_KEYS}
    return {"status": "ready", "meals": meals, "totals": totals,
            "gap_note": day_gap_note(totals, targets)}
