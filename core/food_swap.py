"""Practical single-food replacements and whole-meal balancing."""

from __future__ import annotations

import copy
import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from itertools import product
from math import isfinite
from typing import Any

import numpy as np

from core.meal_combinations import food_groups, load_meal_combinations, never_at_breakfast, never_together, own_foods
from core.meal_generator import (
    BANANA_IDS,
    MAX_BANANA_GRAMS_PER_MEAL,
    NUTRIENT_KEYS,
    TARGET_KEYS,
    _meal_food,
    day_gap_note,
    meal_target_deviation,
    meal_totals,
)
from core.meal_limits import meal_amount_limit_grams, meal_amount_limits_enabled
from core.meal_setup import restriction_reasons
from core.meal_parts import VEGETABLE_MAX_KCAL_PER_100G  # one threshold for swaps and part labels
from core.meal_portions import (
    CATEGORY_LIMITS,
    limit_category,
    portion_amounts,
    portion_bounds_with_cap,
    portion_normality,
)

_ROLE_PREFIXES = ("breakfast_", "main_", "snack_")
_SWAPPABLE_ROLES = frozenset({"protein", "carb", "vegetable_fat"})

# Whole-meal balance score constants (#1198).
_SCORE_WEIGHTS = np.array((2.0, 1.0, 1.0, 1.0), dtype=np.float64)
_SCORE_DENOM_FLOORS = np.array((1.0, 1.0, 30.0, 15.0), dtype=np.float64)
ADJUSTED_FOOD_PENALTY = 0.002
_SCORE_TIE_EPS = 1e-12
_EXACT_REST_LIMIT = 4096

_UP_OR_DOWN_CATEGORIES = frozenset({"grains", "bread", "vegetables", "fruit"})
_DOWN_ONLY_CATEGORY_WORDS = (
    "dairy", "milk", "cheese", "yogurt", "egg", "legume",
    "meat", "poultry", "fish", "beef", "lamb", "pork", "shellfish",
    "nut", "seed", "fat", "oil", "sweet", "sugar",
)
_DOWN_ONLY_NAME_RE = re.compile(
    r"\b(milk|yogurt|yoghurt|cheese|labneh|areesh|feta|cheddar|mozzarella|cottage|cream|"
    r"whey|casein|halawa|honey|beans?|lentils?|chickpeas?|falafel|foul|fava|hummus|"
    r"split peas?|tofu|tempeh|edamame|lupin)\b"
)


#: A swap may go past the builder's usual amounts to keep the meal's numbers (#1220).
_SWAP_LIMITS = {"grains": (50, 350), "meat": (75, 250)}

#: One small side a swap may add when the meal is still off (#1220), as grams to try.
SIDE_AMOUNTS = {
    "2710186": (5.0, 10.0, 15.0),   # Olive oil
    "174915": (45.0, 90.0),         # White pita bread, half a loaf or one
    "169753": (100.0, 150.0),       # White rice, cooked
    "170520": (100.0, 150.0),       # Boiled potato, peeled
    "2259793": (100.0, 150.0),      # Whole-milk plain yogurt
}
_OIL_SIDE, _BREAD_SIDE, _RICE_SIDE, _POTATO_SIDE, _YOGURT_SIDE = SIDE_AMOUNTS
_FISH_GROUPS = frozenset({"white_fish", "oily_fish_main", "sardines", "canned_tuna", "cooked_tuna"})
#: Foods that already carry their own starch or are a full bowl: only yogurt fits next to them.
_BOWL_GROUPS = frozenset({"oats", "koshary"})
#: A meal is still off past these, so a side is tried.
_SIDE_WHEN_OVER = (40.0, 5.0)
#: Past these the Player is told before choosing the food.
_GAP_TOLD_OVER = (50.0, 10.0)
#: A side has to earn its place in the meal.
SIDE_PENALTY = 0.004
_SIDES_REBALANCED = 4
#: How often a swap tries smaller protein amounts to stay under the meal's protein number (#1242).
_PROTEIN_CAP_TRIES = 8
#: The aim may go below zero, which only means "as little protein as the other numbers allow".
_PROTEIN_CAP_LOWEST_AIM = 100.0
_MAX_COOKING_FAT_G = 15.0
_BEFORE_TRAINING_COOKING_FAT_G = 5.0


def swap_sides_enabled() -> bool:
    """Default-on kill switch for the small side after a swap (#1220; ``SWAP_SIDE_ENABLED``)."""
    return os.getenv("SWAP_SIDE_ENABLED", "1").strip().lower() not in {"0", "false", "off", "no"}


def swap_details(staples: Iterable[Mapping[str, Any]], restrictions: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """``food_details`` for a swap, with the sides this Player may get marked (#1220)."""
    details = {str(food["id"]): food for food in staples}
    if swap_sides_enabled():
        for food_id in SIDE_AMOUNTS:
            food = details.get(food_id)
            if food is not None and not restriction_reasons(food, restrictions):
                details[food_id] = {**food, "swap_side": True}
    return details


def meal_gap(totals: Mapping[str, Any], reference: Mapping[str, Any]) -> dict[str, float] | None:
    """How far a swapped meal ends from the original, or None when it stays close (#1220)."""
    gap = {key: round(float(totals[key]) - float(reference[key]), 1) for key in TARGET_KEYS}
    return gap if _is_over(gap.values(), _GAP_TOLD_OVER) else None


def meal_reference_totals(meal: Mapping[str, Any]) -> dict[str, float]:
    """The numbers a swap in ``meal`` is compared with: the first meal's, however many swaps came after."""
    base = meal.get("swap_base")
    if isinstance(base, Mapping) and isinstance(base.get("totals"), Mapping):
        return {key: float(base["totals"][key]) for key in TARGET_KEYS}
    return meal_totals(meal["foods"])


def _is_over(gap: Iterable[float], limits: tuple[float, float]) -> bool:
    calories, *macros = (abs(float(value)) for value in gap)
    return calories > limits[0] or max(macros) > limits[1]


def _swap_portion(food: Mapping[str, Any]) -> dict[str, Any]:
    """``food`` with the wider amounts a swap may use; reviewed amounts of its own always win."""
    wider = _SWAP_LIMITS.get(limit_category(food))
    if wider is None:
        return dict(food)
    usual = CATEGORY_LIMITS[limit_category(food)]
    result = dict(food)
    for key, usual_value, wide_value in zip(("min_grams", "max_grams"), usual, wider):
        if result.get(key) is None:
            result[key] = wide_value if wide_value is not None else usual_value
    return result


def balanced_swaps_enabled() -> bool:
    """Default-on kill switch for whole-meal balancing on swaps (#1198)."""
    return os.getenv("BALANCED_SWAPS_ENABLED", "1").strip().lower() not in {"0", "false", "off", "no"}


def _role_family(tag):
    return next((tag[len(prefix):] for prefix in _ROLE_PREFIXES if tag.startswith(prefix)), tag)


def swap_role_fits(food, role, slot=None):
    """A swap replaces a meal part with the same part (#966).

    Staple foods carry their part in their Staple roles. Other foods count for
    the part supplying most of their calories; low-energy vegetables count for
    vegetable/fat. Foods with an empty role cannot be swapped (#1159). Koshary
    never fits breakfast, so callers pass the meal's ``slot`` (#1177).
    """
    if role not in _SWAPPABLE_ROLES or never_at_breakfast(food, slot):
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


def replacement_portion(meal, role, replacement, *, meal_amount_limits: bool | None = None):
    """Minimize squared relative meal calorie/protein error on practical units.

    Other foods stay fixed. Missing/invalid nutrients and zero-energy foods
    cannot yield a usable replacement; ties prefer normal amounts, then smaller.
    """
    if role not in _SWAPPABLE_ROLES:
        raise ValueError("This food cannot be swapped.")
    use_meal_limits = (
        meal_amount_limits_enabled() if meal_amount_limits is None else bool(meal_amount_limits)
    )
    nutrients = [replacement["nutrients"].get(key) for key in NUTRIENT_KEYS]
    tagged = {**replacement, "role": role}
    if use_meal_limits:
        cap = meal_amount_limit_grams(tagged)
        if cap is not None:
            bounded = portion_bounds_with_cap(tagged, cap)
            if bounded is None:
                raise ValueError(
                    "This food needs complete nutrients and a practical portion before it can be swapped."
                )
            tagged = {**tagged, "min_grams": bounded[0], "max_grams": bounded[1]}
    amounts = portion_amounts(tagged)
    if (any(amount is None or not isfinite(amount) or amount < 0 for amount in nutrients)
            or not amounts or nutrients[0] <= 0):
        raise ValueError("This food needs complete nutrients and a practical portion before it can be swapped.")
    others = [food for food in meal["foods"] if food["role"] != role]
    if use_meal_limits:
        cap = meal_amount_limit_grams(tagged)
        if cap is not None:
            swap_count = max(1, sum(1 for food in meal["foods"] if food["role"] == role))
            other_same_g = sum(
                float(food.get("grams") or 0.0)
                for food in others
                if str(food.get("id")) == str(tagged["id"])
            )
            amounts = tuple(g for g in amounts if g * swap_count + other_same_g <= cap + 1e-6)
            if not amounts:
                raise ValueError("This food exceeds the per-meal amount limit.")
    targets = meal_totals(meal["foods"])
    consumed = meal_totals(others)
    keys = ("calories", "protein_g")
    grams = min(amounts, key=lambda grams: (
        sum(((consumed[key] + amount * grams / 100 - targets[key]) / max(targets[key], 1)) ** 2
            for key, amount in zip(keys, nutrients[:2])), portion_normality(tagged, grams), grams))
    return _meal_food({**tagged, "swapped": True}, grams)


def meal_balance_score(totals, reference_totals, changed_other_count: int = 0) -> float:
    """Whole-meal balance score (#1198): calories x2, P/C/F x1, plus changed-food penalty."""
    tot = np.array([float(totals[key]) for key in TARGET_KEYS], dtype=np.float64)
    ref = np.array([float(reference_totals[key]) for key in TARGET_KEYS], dtype=np.float64)
    denom = np.maximum(ref, _SCORE_DENOM_FLOORS)
    rel = (tot - ref) / denom
    return float(np.dot(rel * rel, _SCORE_WEIGHTS) + ADJUSTED_FOOD_PENALTY * int(changed_other_count))


def adjusted_foods(before_meal: Mapping[str, Any], after_meal: Mapping[str, Any], swapped_role: str) -> list[dict[str, Any]]:
    """Other foods whose amount changed between ``before_meal`` and ``after_meal``."""
    before_list = own_foods(before_meal.get("foods") or ())
    after_list = own_foods(after_meal.get("foods") or ())
    changes: list[dict[str, Any]] = []
    for before, after in zip(before_list, after_list):
        if before.get("role") == swapped_role or str(before.get("id")) != str(after.get("id")):
            continue
        g_before = float(before.get("grams") or 0.0)
        g_after = float(after.get("grams") or 0.0)
        if abs(g_after - g_before) > 1e-6:
            changes.append({
                "role": after.get("role") or "",
                "food_id": str(after["id"]),
                "name": after.get("name"),
                "arabic_name": after.get("arabic_name"),
                "grams_before": before["grams"],
                "grams_after": after["grams"],
            })
    return changes + _changed_sides(before_meal, after_meal)


def _changed_sides(before_meal: Mapping[str, Any], after_meal: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Sides the swap added, changed or took away; 0 g means not in the meal (#1220)."""
    before, after = ({str(food["id"]): food for food in meal.get("foods") or () if food.get("added")}
                     for meal in (before_meal, after_meal))
    changes = []
    for food_id, food in {**before, **after}.items():
        g_before, g_after = (float(side[food_id]["grams"]) if food_id in side else 0.0 for side in (before, after))
        if abs(g_after - g_before) > 1e-6:
            changes.append({
                "role": "", "food_id": food_id, "name": food.get("name"), "arabic_name": food.get("arabic_name"),
                "grams_before": g_before, "grams_after": g_after,
            })
    return changes


def _food_details_map(food_details: Mapping[str, Any] | Iterable[Mapping[str, Any]] | None) -> dict[str, Mapping[str, Any]]:
    if not food_details:
        return {}
    if isinstance(food_details, Mapping):
        return {str(k): v for k, v in food_details.items() if isinstance(v, Mapping)}
    return {
        str(food["id"]): food
        for food in food_details
        if isinstance(food, Mapping) and food.get("id") is not None
    }


def _is_up_or_down_other(merged_food: Mapping[str, Any]) -> bool:
    """True when an other food may move both up and down (grains, bread, vegetables, fruit)."""
    if not merged_food.get("role"):
        return False
    category = (merged_food.get("category") or "").casefold()
    name = (merged_food.get("name") or "").casefold()
    if any(word in category for word in _DOWN_ONLY_CATEGORY_WORDS):
        return False
    if _DOWN_ONLY_NAME_RE.search(name):
        return False
    return limit_category(merged_food) in _UP_OR_DOWN_CATEGORIES


def _other_food_amounts(
    food: Mapping[str, Any],
    detail: Mapping[str, Any] | None,
    base_grams: float | None,
    *,
    meal_amount_limits: bool = False,
    cooking_fat_max_g: float | None = None,
) -> tuple[tuple[float, ...], Mapping[str, Any] | None]:
    """Return sorted allowed amounts and merged metadata for an other food."""
    current = float(food["grams"])
    if detail is None:
        return (current,), None
    merged = {
        **detail,
        "id": food["id"],
        "name": detail.get("name") or food.get("name") or "",
        "role": food.get("role") or "",
    }
    cap = meal_amount_limit_grams(merged) if meal_amount_limits else None
    if cap is not None:
        bounded = portion_bounds_with_cap(merged, cap)
        if bounded is not None:
            merged = {**merged, "min_grams": bounded[0], "max_grams": bounded[1]}
    is_cooking_fat = limit_category(merged) == "oils"
    grid = portion_amounts(_swap_portion(merged))
    if is_cooking_fat and cooking_fat_max_g is not None:
        allowed = [float(g) for g in grid if g <= max(cooking_fat_max_g, base_grams or 0.0) + 1e-6]
    elif _is_up_or_down_other(merged):
        if str(food["id"]) in BANANA_IDS:
            allowed = [float(g) for g in grid if g <= MAX_BANANA_GRAMS_PER_MEAL + 1e-6]
        else:
            allowed = [float(g) for g in grid]
    else:
        down_cap = float(base_grams) if base_grams is not None else current
        allowed = [float(g) for g in grid if g <= down_cap + 1e-6]
    if cap is not None:
        allowed = [g for g in allowed if g <= cap + 1e-6]
    if not any(abs(g - current) <= 1e-6 for g in allowed):
        if cap is None or current <= cap + 1e-6 or not allowed:
            allowed.append(current)
    unique_sorted = tuple(sorted({round(g, 6) for g in allowed}))
    return unique_sorted, merged


def _build_swap_base(meal: Mapping[str, Any]) -> dict[str, Any]:
    foods = meal.get("foods") or ()
    return {
        "foods": [
            {
                "id": str(food["id"]),
                "role": food.get("role") or "",
                "grams": food["grams"],
            }
            for food in foods
        ],
        "totals": meal_totals(foods),
    }


def _resolve_reference(
    meal: Mapping[str, Any], *, replay: bool = False,
) -> tuple[dict[str, float], dict[str, Any] | None, list[float | None]]:
    """Return ``(reference_totals, swap_base_to_store, base_grams_per_food)``."""
    foods = meal.get("foods") or ()
    existing_base = meal.get("swap_base")
    if isinstance(existing_base, Mapping) and isinstance(existing_base.get("totals"), Mapping):
        base_foods = existing_base.get("foods") or ()
        if len(base_foods) == len(foods):
            base_grams = [
                float(bf["grams"])
                if str(bf.get("id")) == str(f.get("id"))
                and (bf.get("role") or "") == (f.get("role") or "")
                else float(f["grams"])
                for f, bf in zip(foods, base_foods)
            ]
        else:
            base_grams = [float(f["grams"]) for f in foods]
        ref_totals = {key: float(existing_base["totals"][key]) for key in TARGET_KEYS}
        return ref_totals, dict(existing_base), base_grams

    has_swapped = any(food.get("swapped") for food in foods)
    if has_swapped and not replay:
        # Legacy swapped meal with no swap_base: anchor to meal targets (fallback current totals).
        current_totals = meal_totals(foods)
        targets = meal.get("targets") or {}
        ref_totals = {
            key: float(targets[key]) if key in targets and targets[key] is not None else float(current_totals[key])
            for key in TARGET_KEYS
        }
        base_grams = [float(f["grams"]) for f in foods]
        return ref_totals, None, base_grams

    # First swap on an unswapped meal (or replay on a fresh meal without swap_base): record swap_base.
    swap_base = _build_swap_base(meal)
    ref_totals = {key: float(swap_base["totals"][key]) for key in TARGET_KEYS}
    base_grams = [float(f["grams"]) for f in foods]
    return ref_totals, swap_base, base_grams


def _matches_swap_base(
    meal_foods: list[Mapping[str, Any]],
    role: str,
    replacement: Mapping[str, Any],
    swap_base: Mapping[str, Any] | None,
) -> bool:
    if not isinstance(swap_base, Mapping):
        return False
    base_foods = swap_base.get("foods")
    if not base_foods or len(base_foods) != len(meal_foods):
        return False
    rep_id = str(replacement["id"])
    for food, base in zip(meal_foods, base_foods):
        fid = rep_id if food.get("role") == role else str(food["id"])
        if fid != str(base["id"]) or (food.get("role") or "") != (base.get("role") or ""):
            return False
    return True


def _validate_replacement(
    role: str, replacement: Mapping[str, Any], *, meal_amount_limits: bool = False,
) -> tuple[dict[str, Any], tuple[float, ...], np.ndarray]:
    if role not in _SWAPPABLE_ROLES:
        raise ValueError("This food cannot be swapped.")
    nutrients_map = replacement.get("nutrients") or {}
    nutrients = [nutrients_map.get(key) for key in NUTRIENT_KEYS]
    tagged = {**replacement, "role": role}
    if meal_amount_limits:
        cap = meal_amount_limit_grams(tagged)
        if cap is not None:
            bounded = portion_bounds_with_cap(tagged, cap)
            if bounded is None:
                raise ValueError(
                    "This food needs complete nutrients and a practical portion before it can be swapped."
                )
            tagged = {**tagged, "min_grams": bounded[0], "max_grams": bounded[1]}
    amounts = portion_amounts(_swap_portion(tagged))
    if (
        any(amount is None or not isfinite(amount) or amount < 0 for amount in nutrients)
        or not amounts
        or nutrients[0] <= 0
    ):
        raise ValueError("This food needs complete nutrients and a practical portion before it can be swapped.")
    vec = np.array([float(amount) / 100.0 for amount in nutrients], dtype=np.float64)
    return tagged, amounts, vec


@dataclass(frozen=True)
class _OtherFoodPlan:
    meal_index: int
    current_grams: float
    vec: np.ndarray  # per-gram (4,)
    amounts: tuple[float, ...]
    amounts_arr: np.ndarray
    norm_arr: np.ndarray
    penalty_arr: np.ndarray
    curr_idx: int
    a: float  # sum(w_i / D_i^2 * v_i^2)


class MealSwapBalancer:
    """Precomputed meal context for fast, exact whole-meal balancing across many candidates."""

    def __init__(
        self,
        meal: Mapping[str, Any],
        role: str,
        food_details: Mapping[str, Any] | Iterable[Mapping[str, Any]] | None = None,
        *,
        replay: bool = False,
        meal_amount_limits: bool | None = None,
    ) -> None:
        # A side from an earlier swap is worked out again, never carried along (#1220).
        meal = {**meal, "foods": own_foods(meal.get("foods") or ())}
        self.meal = meal
        self.role = role
        self.replay = bool(replay)
        self.meal_amount_limits = (
            meal_amount_limits_enabled() if meal_amount_limits is None else bool(meal_amount_limits)
        )
        self.foods = list(meal.get("foods") or ())
        self.swap_indices = [i for i, f in enumerate(self.foods) if f.get("role") == role]
        self.details_map = _food_details_map(food_details)

        ref_totals, swap_base, base_grams = _resolve_reference(meal, replay=self.replay)
        self.cooking_fat_max_g = self._cooking_fat_max_g(base_grams)
        self.ref_totals = ref_totals
        self.swap_base = swap_base
        self.ref_vec = np.array([ref_totals[key] for key in TARGET_KEYS], dtype=np.float64)
        self.denom = np.maximum(self.ref_vec, _SCORE_DENOM_FLOORS)
        self.inv_denom = 1.0 / self.denom
        self.w_inv_denom_sq = _SCORE_WEIGHTS * (self.inv_denom ** 2)

        fixed_totals = np.zeros(4, dtype=np.float64)
        fixed_norm = 0.0
        var_others: list[_OtherFoodPlan] = []
        self.other_plans_by_idx: dict[int, _OtherFoodPlan] = {}
        self.fixed_other_grams: dict[int, float] = {}

        for idx, food in enumerate(self.foods):
            if food.get("role") == role:
                continue
            nutr = food["nutrients_per_100g"]
            vec = np.array([float(nutr[key]) / 100.0 for key in NUTRIENT_KEYS], dtype=np.float64)
            current = float(food["grams"])
            detail = self.details_map.get(str(food["id"]))
            amounts, merged = _other_food_amounts(
                food, detail, base_grams[idx], meal_amount_limits=self.meal_amount_limits,
                cooking_fat_max_g=self.cooking_fat_max_g,
            )
            if len(amounts) == 1:
                fixed_g = amounts[0]
                fixed_totals += vec * fixed_g
                if merged is not None:
                    fixed_norm += float(portion_normality(merged, fixed_g))
                self.fixed_other_grams[idx] = fixed_g
            else:
                amounts_arr = np.array(amounts, dtype=np.float64)
                norm_arr = np.array(
                    [float(portion_normality(merged, g)) if merged is not None else 0.0 for g in amounts],
                    dtype=np.float64,
                )
                curr_matches = [i for i, g in enumerate(amounts) if abs(g - current) <= 1e-6]
                if curr_matches:
                    curr_idx = curr_matches[0]
                    penalty_arr = np.full(len(amounts), ADJUSTED_FOOD_PENALTY, dtype=np.float64)
                    penalty_arr[curr_idx] = 0.0
                else:
                    curr_idx = min(range(len(amounts)), key=lambda i: abs(amounts[i] - current))
                    penalty_arr = np.full(len(amounts), ADJUSTED_FOOD_PENALTY, dtype=np.float64)
                a_val = float(np.dot(self.w_inv_denom_sq, vec * vec))
                plan = _OtherFoodPlan(
                    meal_index=idx,
                    current_grams=current,
                    vec=vec,
                    amounts=amounts,
                    amounts_arr=amounts_arr,
                    norm_arr=norm_arr,
                    penalty_arr=penalty_arr,
                    curr_idx=curr_idx,
                    a=a_val,
                )
                var_others.append(plan)
                self.other_plans_by_idx[idx] = plan

        self.fixed_totals = fixed_totals
        self.fixed_norm = fixed_norm
        self.var_others = var_others

        # Choose the largest-grid food with non-zero nutrients to solve analytically.
        solvable = [i for i, p in enumerate(var_others) if p.a > 1e-18]
        if solvable:
            solve_pos = max(solvable, key=lambda i: len(var_others[i].amounts))
            self.solve_food: _OtherFoodPlan | None = var_others[solve_pos]
            self.rest_others = [p for i, p in enumerate(var_others) if i != solve_pos]
        else:
            self.solve_food = None
            self.rest_others = list(var_others)

        self.sides = self._fitting_sides()

        rest_product_size = 1
        for p in self.rest_others:
            rest_product_size *= len(p.amounts)
        self.use_exact_rest = rest_product_size <= _EXACT_REST_LIMIT

        if self.use_exact_rest:
            if not self.rest_others:
                self.rest_totals = self.fixed_totals[None, :].copy()
                self.rest_penalty = np.zeros(1, dtype=np.float64)
                self.rest_norm = np.array([self.fixed_norm], dtype=np.float64)
                self.rest_idx_table = np.zeros((1, 0), dtype=np.int32)
            else:
                grids = [np.arange(len(p.amounts), dtype=np.int32) for p in self.rest_others]
                mesh = np.meshgrid(*grids, indexing="ij")
                idx_table = np.stack([m.ravel() for m in mesh], axis=1)  # (M_rest, R)
                m_rest = idx_table.shape[0]
                totals = np.broadcast_to(self.fixed_totals, (m_rest, 4)).copy()
                penalty = np.zeros(m_rest, dtype=np.float64)
                norm = np.full(m_rest, self.fixed_norm, dtype=np.float64)
                for col, p in enumerate(self.rest_others):
                    col_idx = idx_table[:, col]
                    totals += p.amounts_arr[col_idx, None] * p.vec[None, :]
                    penalty += p.penalty_arr[col_idx]
                    norm += p.norm_arr[col_idx]
                self.rest_totals = totals
                self.rest_penalty = penalty
                self.rest_norm = norm
                self.rest_idx_table = idx_table
        else:
            self.rest_totals = None
            self.rest_penalty = None
            self.rest_norm = None
            self.rest_idx_table = None

    def _assemble_meal(self, tagged_replacement: dict[str, Any], rep_grams: float, chosen_other_grams: dict[int, float]) -> dict[str, Any]:
        portion = _meal_food({**tagged_replacement, "swapped": True}, rep_grams)
        new_foods = []
        for idx, food in enumerate(self.foods):
            if food.get("role") == self.role:
                new_foods.append(portion)
            elif idx in chosen_other_grams:
                g = chosen_other_grams[idx]
                if abs(g - float(food["grams"])) > 1e-6:
                    new_foods.append({**food, "grams": g})
                else:
                    new_foods.append(food)
            elif idx in self.fixed_other_grams and abs(self.fixed_other_grams[idx] - float(food["grams"])) > 1e-6:
                new_foods.append({**food, "grams": self.fixed_other_grams[idx]})
            else:
                new_foods.append(food)
        totals = meal_totals(new_foods)
        result = {
            **self.meal,
            "foods": new_foods,
            "totals": totals,
            "target_deviation": meal_target_deviation(totals, self.meal.get("targets", {})),
        }
        if self.swap_base is not None:
            result["swap_base"] = self.swap_base
        return result

    def _restore_swap_base(self, tagged_replacement: dict[str, Any], *, keep_swapped: bool = False) -> dict[str, Any]:
        assert self.swap_base is not None
        base_foods = self.swap_base["foods"]
        restored_foods = []
        for food, base in zip(self.foods, base_foods):
            if food.get("role") == self.role:
                restored_foods.append(
                    _meal_food({**tagged_replacement, "swapped": bool(keep_swapped)}, base["grams"])
                )
            else:
                restored = {**food, "grams": base["grams"]}
                if not keep_swapped and "swapped" in restored:
                    restored["swapped"] = False
                restored_foods.append(restored)
        totals = meal_totals(restored_foods)
        return {
            **{k: v for k, v in self.meal.items() if k != "swap_base"},
            "foods": restored_foods,
            "totals": totals,
            "target_deviation": meal_target_deviation(totals, self.meal.get("targets", {})),
        }

    def _tie_key(
        self,
        score: float,
        total_norm: float,
        rep_grams: float,
        other_grams_by_idx: dict[int, float],
    ) -> tuple:
        other_tuple = tuple(
            other_grams_by_idx.get(idx, float(food["grams"]))
            for idx, food in enumerate(self.foods)
            if food.get("role") != self.role
        )
        return (round(score, 12), round(total_norm, 12), rep_grams, other_tuple)

    def _balance_coordinate_descent(
        self,
        tagged: dict[str, Any],
        rep_amounts: tuple[float, ...],
        rep_vec: np.ndarray,
        rep_norm: np.ndarray,
    ) -> tuple[float, dict[int, float]]:
        """Fallback for meals with very large Cartesian products (> _EXACT_REST_LIMIT)."""
        rep_arr = np.array(rep_amounts, dtype=np.float64)
        rep_a = float(np.dot(self.w_inv_denom_sq, rep_vec * rep_vec))
        n_rep = len(rep_amounts)

        # Start 1: old method (other foods unchanged, best replacement amount)
        other_curr_totals = self.fixed_totals.copy()
        for p in self.var_others:
            other_curr_totals += p.vec * float(p.amounts[p.curr_idx])
        tots = other_curr_totals[None, :] + rep_arr[:, None] * rep_vec[None, :]
        err = (tots - self.ref_vec[None, :]) * self.inv_denom[None, :]
        old_scores = (err * err) @ _SCORE_WEIGHTS
        best_old_k = int(np.argmin(old_scores))

        starts = [
            (best_old_k, [p.curr_idx for p in self.var_others]),
            (n_rep // 2, [len(p.amounts) // 2 for p in self.var_others]),
        ]

        best_key: tuple | None = None
        best_result: tuple[float, dict[int, float]] | None = None

        def _eval_state(k_idx: int, o_idxs: list[int]) -> tuple[float, float]:
            tot = self.fixed_totals + rep_arr[k_idx] * rep_vec
            pen = 0.0
            nrm = self.fixed_norm + float(rep_norm[k_idx])
            for p, oi in zip(self.var_others, o_idxs):
                tot = tot + p.amounts_arr[oi] * p.vec
                pen += float(p.penalty_arr[oi])
                nrm += float(p.norm_arr[oi])
            rel = (tot - self.ref_vec) * self.inv_denom
            return float(np.dot(rel * rel, _SCORE_WEIGHTS) + pen), nrm

        for start_k, start_o in starts:
            k_cur = start_k
            o_cur = list(start_o)
            for _ in range(12):
                changed = False
                # Optimize replacement
                if rep_a > 1e-18:
                    other_tot = self.fixed_totals.copy()
                    for p, oi in zip(self.var_others, o_cur):
                        other_tot += p.amounts_arr[oi] * p.vec
                    tots = other_tot[None, :] + rep_arr[:, None] * rep_vec[None, :]
                    rel = (tots - self.ref_vec[None, :]) * self.inv_denom[None, :]
                    scs = (rel * rel) @ _SCORE_WEIGHTS
                    new_k = int(np.argmin(scs))
                    if new_k != k_cur:
                        k_cur = new_k
                        changed = True
                # Optimize each variable other food
                for pos, p in enumerate(self.var_others):
                    base_tot = self.fixed_totals + rep_arr[k_cur] * rep_vec
                    for j, (pj, oj) in enumerate(zip(self.var_others, o_cur)):
                        if j != pos:
                            base_tot += pj.amounts_arr[oj] * pj.vec
                    tots = base_tot[None, :] + p.amounts_arr[:, None] * p.vec[None, :]
                    rel = (tots - self.ref_vec[None, :]) * self.inv_denom[None, :]
                    scs = (rel * rel) @ _SCORE_WEIGHTS + p.penalty_arr
                    new_oi = int(np.argmin(scs))
                    if new_oi != o_cur[pos]:
                        o_cur[pos] = new_oi
                        changed = True
                if not changed:
                    break

            sc, nrm = _eval_state(k_cur, o_cur)
            og = {p.meal_index: float(p.amounts[oi]) for p, oi in zip(self.var_others, o_cur)}
            key = self._tie_key(sc, nrm, float(rep_amounts[k_cur]), og)
            if best_key is None or key < best_key:
                best_key = key
                best_result = (float(rep_amounts[k_cur]), og)

        # Ensure we never score worse than the old-method starting point.
        old_sc, old_nrm = _eval_state(best_old_k, [p.curr_idx for p in self.var_others])
        old_og = {p.meal_index: float(p.amounts[p.curr_idx]) for p in self.var_others}
        old_key = self._tie_key(old_sc, old_nrm, float(rep_amounts[best_old_k]), old_og)
        if best_key is None or old_key < best_key:
            return float(rep_amounts[best_old_k]), old_og
        assert best_result is not None
        return best_result

    def _duplicate_meal_caps(self, replacement_id: str) -> dict[str, float]:
        if not self.meal_amount_limits:
            return {}
        counts: dict[str, int] = {}
        for idx, food in enumerate(self.foods):
            fid = replacement_id if idx in self.swap_indices else str(food["id"])
            counts[fid] = counts.get(fid, 0) + 1
        caps: dict[str, float] = {}
        for fid, count in counts.items():
            if count > 1:
                cap = meal_amount_limit_grams(fid)
                if cap is not None:
                    caps[fid] = float(cap)
        return caps

    def _balance_with_duplicate_caps(
        self,
        tagged: dict[str, Any],
        rep_amounts: tuple[float, ...],
        eff_rep_vec: np.ndarray,
        rep_norm: np.ndarray,
        dup_caps: dict[str, float],
    ) -> tuple[float, dict[int, float]]:
        rep_id = str(tagged["id"])
        rep_scale = len(self.swap_indices)
        fixed_by_fid: dict[str, float] = {}
        for idx, food in enumerate(self.foods):
            if idx in self.swap_indices or idx in self.other_plans_by_idx:
                continue
            fid = str(food["id"])
            if fid in dup_caps:
                fixed_by_fid[fid] = fixed_by_fid.get(fid, 0.0) + self.fixed_other_grams.get(
                    idx, float(food["grams"]),
                )

        var_fids = [str(self.foods[p.meal_index]["id"]) for p in self.var_others]
        best_key: tuple | None = None
        best_choice: tuple[float, dict[int, float]] | None = None

        other_index_ranges = [range(len(p.amounts)) for p in self.var_others]
        for k_i, rep_g in enumerate(rep_amounts):
            if rep_id in dup_caps and rep_g * rep_scale + fixed_by_fid.get(rep_id, 0.0) > dup_caps[rep_id] + 1e-6:
                continue
            rep_tot = rep_g * eff_rep_vec
            for o_idxs in product(*other_index_ranges):
                sums = dict(fixed_by_fid)
                if rep_id in dup_caps:
                    sums[rep_id] = sums.get(rep_id, 0.0) + rep_g * rep_scale
                valid = True
                for p, fid, oi in zip(self.var_others, var_fids, o_idxs):
                    if fid in dup_caps:
                        sums[fid] = sums.get(fid, 0.0) + float(p.amounts[oi])
                        if sums[fid] > dup_caps[fid] + 1e-6:
                            valid = False
                            break
                if not valid or any(sums.get(fid, 0.0) > cap + 1e-6 for fid, cap in dup_caps.items()):
                    continue
                tot = self.fixed_totals + rep_tot
                pen = 0.0
                nrm = self.fixed_norm + float(rep_norm[k_i])
                og: dict[int, float] = {}
                for p, oi in zip(self.var_others, o_idxs):
                    g = float(p.amounts[oi])
                    tot = tot + g * p.vec
                    pen += float(p.penalty_arr[oi])
                    nrm += float(p.norm_arr[oi])
                    og[p.meal_index] = g
                rel = (tot - self.ref_vec) * self.inv_denom
                sc = float(np.dot(rel * rel, _SCORE_WEIGHTS) + pen)
                key = self._tie_key(sc, nrm, float(rep_g), og)
                if best_key is None or key < best_key:
                    best_key = key
                    best_choice = (float(rep_g), og)

        if best_choice is None:
            raise ValueError("This food exceeds the per-meal amount limit.")
        return best_choice

    def _is_cooking_fat(self, food: Mapping[str, Any]) -> bool:
        """True for oil, butter or ghee; a food without a name or library record is not counted."""
        known = {**food, **(self.details_map.get(str(food["id"])) or {})}
        return bool(known.get("name")) and limit_category(known) == "oils"

    def _cooking_fat_max_g(self, base_grams: list[float | None]) -> float:
        """Most cooking fat this meal may have; a meal right before training stays light (#1176)."""
        if "cooking_fat_max_g" in self.meal:
            return float(self.meal["cooking_fat_max_g"])
        # Meals saved before #1220 do not say; more than 5 g means the light rule was not on.
        fat = sum(float(grams or 0.0) for food, grams in zip(self.foods, base_grams) if self._is_cooking_fat(food))
        return _MAX_COOKING_FAT_G if fat > _BEFORE_TRAINING_COOKING_FAT_G else _BEFORE_TRAINING_COOKING_FAT_G

    def _fitting_sides(self) -> list[tuple[dict[str, Any], np.ndarray, tuple[float, ...]]]:
        """The Player's allowed sides that belong in this meal, whatever food is swapped in."""
        slot = self.meal.get("slot")
        if slot not in ("breakfast", "lunch", "dinner") or not self.swap_indices:
            return []
        ids = {str(food["id"]) for food in self.foods}
        has_fat = any(self._is_cooking_fat(food) for food in self.foods)
        sides = []
        for food_id, amounts in SIDE_AMOUNTS.items():
            food = self.details_map.get(food_id)
            if food is None or not food.get("swap_side") or food_id in ids:
                continue
            if food_id == _OIL_SIDE:
                amounts = () if has_fat else tuple(g for g in amounts if g <= self.cooking_fat_max_g + 1e-6)
            if food_id in (_RICE_SIDE, _POTATO_SIDE) and slot == "breakfast":
                continue
            nutrients = [(food.get("nutrients") or {}).get(key) for key in NUTRIENT_KEYS]
            if amounts and all(value is not None and isfinite(value) for value in nutrients):
                sides.append((dict(food), np.array(nutrients, dtype=np.float64) / 100.0, tuple(amounts)))
        return sides

    def _side_fits(self, side_id: str, replacement: Mapping[str, Any]) -> bool:
        """True when the side is not a second bread or rice and goes with every food of the new meal."""
        rules = load_meal_combinations()
        others = [str(replacement["id"]), *(
            str(food["id"]) for i, food in enumerate(self.foods) if i not in self.swap_indices
        )]
        groups = frozenset().union(*(food_groups(rules, food_id) for food_id in others))
        side_groups = food_groups(rules, side_id)
        if side_id in others or side_groups & groups or never_together(rules, side_id, others):
            return False
        if groups & _BOWL_GROUPS and side_id != _YOGURT_SIDE:
            return False
        if side_id == _RICE_SIDE and "pasta" in groups:
            return False
        return not (side_id == _YOGURT_SIDE and groups & _FISH_GROUPS)

    def balance(self, replacement: Mapping[str, Any]) -> dict[str, Any]:
        """The meal with ``replacement``, under the meal's own protein number when it has one (#1242).

        A meal that cannot stay under it is returned as it is; the day check refuses it.
        """
        result = self._balance_with_side(replacement)
        cap = self.meal.get("protein_max_g")
        if cap is None:
            return result
        aim = copy.copy(self)
        for step in range(_PROTEIN_CAP_TRIES):
            over = result["totals"]["protein_g"] - float(cap)
            if over <= 1e-6 or aim.ref_vec[1] <= -_PROTEIN_CAP_LOWEST_AIM:
                break
            lower = aim.ref_vec.copy()
            lower[1] = max(-_PROTEIN_CAP_LOWEST_AIM, lower[1] - max(1.0, over) * (1.0 + step))
            aim.ref_vec = lower
            result = aim._balance_with_side(replacement)
        return result

    def _balance_with_side(self, replacement: Mapping[str, Any]) -> dict[str, Any]:
        """The balanced meal, and one small side when it is still off without it (#1220)."""
        result = self._balance_foods(replacement)
        if not self.sides or "swap_base" not in result and self.swap_base is not None:
            return result  # no side to offer, or back to the first meal
        totals = np.array([result["totals"][key] for key in TARGET_KEYS], dtype=np.float64)
        if not _is_over(totals - self.ref_vec, _SIDE_WHEN_OVER):
            return result

        def score(vec: np.ndarray) -> float:
            rel = (vec - self.ref_vec) * self.inv_denom
            return float(np.dot(rel * rel, _SCORE_WEIGHTS))

        tries = sorted(
            (score(totals + grams * vec), order, grams)
            for order, (food, vec, amounts) in enumerate(self.sides)
            if self._side_fits(str(food["id"]), replacement)
            for grams in amounts
        )[:_SIDES_REBALANCED]
        best, best_score = result, score(totals) - SIDE_PENALTY
        for _score, order, grams in tries:
            food, vec, _amounts = self.sides[order]
            # The other foods aim for what the side leaves over.
            rest = copy.copy(self)
            rest.ref_vec = self.ref_vec - grams * vec
            meal = rest._balance_foods(replacement)
            with_side = score(np.array([meal["totals"][key] for key in TARGET_KEYS]) + grams * vec)
            if with_side < best_score - _SCORE_TIE_EPS:
                foods = [*meal["foods"], {**_meal_food({**food, "role": "", "swapped": False}, grams), "added": True}]
                side_totals = meal_totals(foods)
                best_score, best = with_side, {
                    **meal, "foods": foods, "totals": side_totals,
                    "target_deviation": meal_target_deviation(side_totals, meal.get("targets", {})),
                }
        return best

    def _balance_foods(self, replacement: Mapping[str, Any]) -> dict[str, Any]:
        tagged, rep_amounts, rep_vec = _validate_replacement(
            self.role, replacement, meal_amount_limits=self.meal_amount_limits,
        )
        if not self.swap_indices:
            portion = replacement_portion(
                self.meal, self.role, replacement, meal_amount_limits=self.meal_amount_limits,
            )
            foods = [portion if food["role"] == self.role else food for food in self.foods]
            totals = meal_totals(foods)
            return {
                **self.meal,
                "foods": foods,
                "totals": totals,
                "target_deviation": meal_target_deviation(totals, self.meal.get("targets", {})),
            }

        if _matches_swap_base(self.foods, self.role, replacement, self.swap_base):
            return self._restore_swap_base(tagged, keep_swapped=self.replay)

        if (
            self.swap_base is None
            and all(str(self.foods[i]["id"]) == str(replacement["id"]) for i in self.swap_indices)
        ):
            # Legacy meal without swap_base swapped to the food already in that role: keep amounts unchanged.
            same_foods = [
                _meal_food({**tagged, "swapped": bool(self.replay or food.get("swapped"))}, food["grams"])
                if food.get("role") == self.role
                else food
                for food in self.foods
            ]
            totals = meal_totals(same_foods)
            return {
                **self.meal,
                "foods": same_foods,
                "totals": totals,
                "target_deviation": meal_target_deviation(totals, self.meal.get("targets", {})),
            }

        rep_arr = np.array(rep_amounts, dtype=np.float64)
        rep_norm = np.array([float(portion_normality(tagged, g)) for g in rep_amounts], dtype=np.float64)
        rep_scale = len(self.swap_indices)
        eff_rep_vec = rep_vec * rep_scale

        dup_caps = self._duplicate_meal_caps(str(tagged["id"]))
        if dup_caps:
            rep_g, og = self._balance_with_duplicate_caps(
                tagged, rep_amounts, eff_rep_vec, rep_norm, dup_caps,
            )
            return self._assemble_meal(tagged, rep_g, og)

        if not self.var_others:
            tots = self.fixed_totals[None, :] + rep_arr[:, None] * eff_rep_vec[None, :]
            err = (tots - self.ref_vec[None, :]) * self.inv_denom[None, :]
            scores = (err * err) @ _SCORE_WEIGHTS
            min_sc = float(scores.min())
            near = np.flatnonzero(scores <= min_sc + _SCORE_TIE_EPS)
            best_k = min(
                (int(k) for k in near),
                key=lambda k: (round(float(scores[k]), 12), round(float(rep_norm[k]), 12), float(rep_amounts[k])),
            )
            return self._assemble_meal(tagged, float(rep_amounts[best_k]), {})

        if not self.use_exact_rest:
            rep_g, og = self._balance_coordinate_descent(tagged, rep_amounts, eff_rep_vec, rep_norm)
            return self._assemble_meal(tagged, rep_g, og)

        assert self.rest_totals is not None
        assert self.rest_penalty is not None
        assert self.rest_norm is not None
        assert self.rest_idx_table is not None

        rep_totals = rep_arr[:, None] * eff_rep_vec[None, :]  # (K, 4)
        base_totals = rep_totals[:, None, :] + self.rest_totals[None, :, :]  # (K, M_rest, 4)

        if self.solve_food is None:
            err = (base_totals - self.ref_vec[None, None, :]) * self.inv_denom[None, None, :]
            scores = (err * err) @ _SCORE_WEIGHTS + self.rest_penalty[None, :]
            min_sc = float(scores.min())
            ks, ms = np.nonzero(scores <= min_sc + _SCORE_TIE_EPS)
            best_key: tuple | None = None
            best_choice: tuple[int, int] | None = None
            for k_i, m_i in zip(ks.tolist(), ms.tolist()):
                og = {
                    p.meal_index: float(p.amounts[int(self.rest_idx_table[m_i, col])])
                    for col, p in enumerate(self.rest_others)
                }
                total_norm = float(rep_norm[k_i]) + float(self.rest_norm[m_i])
                key = self._tie_key(float(scores[k_i, m_i]), total_norm, float(rep_amounts[k_i]), og)
                if best_key is None or key < best_key:
                    best_key = key
                    best_choice = (k_i, m_i)
            assert best_choice is not None
            bk, bm = best_choice
            og = {
                p.meal_index: float(p.amounts[int(self.rest_idx_table[bm, col])])
                for col, p in enumerate(self.rest_others)
            }
            return self._assemble_meal(tagged, float(rep_amounts[bk]), og)

        sf = self.solve_food
        n_s = len(sf.amounts)
        residual = self.ref_vec[None, None, :] - base_totals  # (K, M_rest, 4)
        g_star = (residual @ (sf.vec * self.w_inv_denom_sq)) / sf.a  # (K, M_rest)
        pos = np.searchsorted(sf.amounts_arr, g_star)
        idx_right = np.clip(pos, 0, n_s - 1)
        idx_left = np.clip(pos - 1, 0, n_s - 1)
        idx_curr = np.full_like(idx_right, sf.curr_idx)

        cand_indices = (idx_left, idx_right, idx_curr)
        cand_scores = []
        for c_idx in cand_indices:
            g_s = sf.amounts_arr[c_idx]
            tot = base_totals + g_s[:, :, None] * sf.vec[None, None, :]
            err = (tot - self.ref_vec[None, None, :]) * self.inv_denom[None, None, :]
            sc = (err * err) @ _SCORE_WEIGHTS + self.rest_penalty[None, :] + sf.penalty_arr[c_idx]
            cand_scores.append(sc)

        min_sc = min(float(sc.min()) for sc in cand_scores)
        best_key = None
        best_tuple: tuple[int, int, int] | None = None
        seen: set[tuple[int, int, int]] = set()
        for c_idx, sc in zip(cand_indices, cand_scores):
            ks, ms = np.nonzero(sc <= min_sc + _SCORE_TIE_EPS)
            for k_i, m_i in zip(ks.tolist(), ms.tolist()):
                s_i = int(c_idx[k_i, m_i])
                state_id = (k_i, m_i, s_i)
                if state_id in seen:
                    continue
                seen.add(state_id)
                og = {
                    p.meal_index: float(p.amounts[int(self.rest_idx_table[m_i, col])])
                    for col, p in enumerate(self.rest_others)
                }
                og[sf.meal_index] = float(sf.amounts[s_i])
                total_norm = float(rep_norm[k_i]) + float(self.rest_norm[m_i]) + float(sf.norm_arr[s_i])
                key = self._tie_key(float(sc[k_i, m_i]), total_norm, float(rep_amounts[k_i]), og)
                if best_key is None or key < best_key:
                    best_key = key
                    best_tuple = state_id

        assert best_tuple is not None
        bk, bm, bs = best_tuple
        og = {
            p.meal_index: float(p.amounts[int(self.rest_idx_table[bm, col])])
            for col, p in enumerate(self.rest_others)
        }
        og[sf.meal_index] = float(sf.amounts[bs])
        return self._assemble_meal(tagged, float(rep_amounts[bk]), og)


def prepare_meal_balancer(
    meal: Mapping[str, Any],
    role: str,
    food_details: Mapping[str, Any] | Iterable[Mapping[str, Any]] | None = None,
    *,
    replay: bool = False,
    meal_amount_limits: bool | None = None,
) -> MealSwapBalancer:
    """Precompute meal balancing structures for reuse across many candidates."""
    return MealSwapBalancer(
        meal, role, food_details, replay=replay, meal_amount_limits=meal_amount_limits,
    )


def swap_meal(
    meal,
    role,
    replacement,
    *,
    food_details=None,
    balanced: bool | None = None,
    balancer: MealSwapBalancer | None = None,
    replay: bool = False,
    meal_amount_limits: bool | None = None,
):
    if role not in _SWAPPABLE_ROLES:
        raise ValueError("This food cannot be swapped.")
    use_balanced = balanced_swaps_enabled() if balanced is None else bool(balanced)
    if not use_balanced:
        portion = replacement_portion(
            meal, role, replacement, meal_amount_limits=meal_amount_limits,
        )
        foods = [portion if food["role"] == role else food for food in meal["foods"]]
        totals = meal_totals(foods)
        return {**meal, "foods": foods, "totals": totals,
                "target_deviation": meal_target_deviation(totals, meal.get("targets", {}))}
    active_balancer = (
        balancer
        if balancer is not None
        else MealSwapBalancer(
            meal, role, food_details, replay=replay, meal_amount_limits=meal_amount_limits,
        )
    )
    return active_balancer.balance(replacement)


def set_day_amounts(variant, changes):
    """The Player's own grams for foods of a day; every other food keeps its amount (#1265).

    A change names the food by ``slot``, ``role`` and ``old_id``; ``food`` takes its
    place when given. A later swap is balanced against these amounts.
    """
    meals = []
    for meal in variant["meals"]:
        foods = list(meal["foods"])
        wanted = [change for change in changes if change["slot"] == meal["slot"]]
        for change in wanted:
            role, grams = change["role"], float(change["grams"])
            index = next(
                index for index, food in enumerate(foods)
                if food.get("role") == role and str(food["id"]) == str(change["old_id"])
            )
            if change.get("food") is None:
                foods[index] = {**foods[index], "grams": grams}
            else:
                replacement, _amounts, _nutrients = _validate_replacement(role, change["food"])
                foods[index] = _meal_food({**replacement, "swapped": True}, grams)
        if wanted:
            totals = meal_totals(foods)
            meal = {
                **meal, "foods": foods, "totals": totals,
                "target_deviation": meal_target_deviation(totals, meal.get("targets", {})),
                "swap_base": {**_build_swap_base({"foods": own_foods(foods)}), "totals": totals},
            }
        meals.append(meal)
    totals = {key: sum(meal["totals"][key] for meal in meals) for key in TARGET_KEYS}
    targets = {key: sum(meal["targets"][key] for meal in meals) for key in TARGET_KEYS}
    return {**variant, "meals": meals, "totals": totals, "gap_note": day_gap_note(totals, targets)}


def swap_day(
    variant,
    replacements,
    *,
    food_details=None,
    balanced: bool | None = None,
    replay: bool = False,
    meal_amount_limits: bool | None = None,
):
    """Replay swaps in order, balancing meals when enabled and refreshing the day's gap."""
    if variant["status"] != "ready" or not replacements:
        return variant
    meals = variant["meals"]
    details_map = _food_details_map(food_details) if food_details is not None else None
    for replacement in replacements:
        meals = [
            swap_meal(
                meal,
                replacement["role"],
                replacement["food"],
                food_details=details_map,
                balanced=balanced,
                replay=replay,
                meal_amount_limits=meal_amount_limits,
            )
            if meal["slot"] == replacement["slot"]
            else meal
            for meal in meals
        ]
    totals = {key: sum(meal["totals"][key] for meal in meals) for key in TARGET_KEYS}
    targets = {key: sum(meal["targets"][key] for meal in meals) for key in TARGET_KEYS}
    return {**variant, "meals": meals, "totals": totals, "gap_note": day_gap_note(totals, targets)}
