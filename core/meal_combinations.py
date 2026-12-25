"""Approved meal combinations loader and validator (#1159)."""

from __future__ import annotations

import csv
import json
from collections.abc import Iterable, Mapping
from functools import lru_cache
from math import isfinite
from pathlib import Path
from typing import Any

from core.meal_setup import restriction_reasons

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
COMBINATIONS_PATH = DATA_DIR / "meal_combinations.json"
CURATION_PATH = DATA_DIR / "food_curation.csv"

VALID_SLOTS = frozenset({"breakfast", "main", "lunch", "dinner", "snack"})
VALID_ROLES = frozenset({"protein", "carb", "vegetable_fat", ""})
MAIN_SLOTS = frozenset({"breakfast", "lunch", "dinner"})
EGG_GROUPS = frozenset({"boiled_eggs", "eggs_cooked", "egg_whites"})
DAIRY_GROUPS = frozenset({
    "milk", "yogurt", "cottage_cheese", "feta", "cheddar_mozzarella", "labneh",
})
MEAT_POULTRY_FISH_GROUPS = frozenset({
    "chicken", "beef", "minced_beef", "liver", "gizzards",
    "canned_tuna", "cooked_tuna", "sardines", "oily_fish_main",
    "white_fish", "shellfish", "poultry_other",
})
ANIMAL_PROTEIN_GROUPS = EGG_GROUPS | DAIRY_GROUPS | MEAT_POULTRY_FISH_GROUPS
#: Main meal of a day whose animal protein comes from another meal (#1192).
RELAXED_ANIMAL_MODE = "relaxed"


def _curated_foods(curation_path: Path = CURATION_PATH) -> dict[str, dict[str, str]]:
    with curation_path.open(newline="", encoding="utf-8-sig") as stream:
        return {
            (row.get("id") or "").strip(): row
            for row in csv.DictReader(stream)
            if (row.get("id") or "").strip()
        }


def validate_meal_combinations(
    data: dict[str, Any],
    curation_path: Path | None = CURATION_PATH,
) -> dict[str, Any]:
    """Validate structure, curation ids, group usage, and never-together rules."""
    groups = data.get("groups")
    combinations = data.get("combinations")
    never_together = data.get("never_together", [])
    occasional = data.get("occasional", [])
    never_alone = data.get("never_alone", [])

    if not isinstance(groups, dict) or not groups:
        raise ValueError("meal_combinations.json must define non-empty 'groups'.")
    if not isinstance(combinations, list) or not combinations:
        raise ValueError("meal_combinations.json must define non-empty 'combinations'.")
    if not isinstance(never_together, list):
        raise ValueError("meal_combinations.json 'never_together' must be a list.")
    if not isinstance(occasional, list):
        raise ValueError("meal_combinations.json 'occasional' must be a list.")
    if not isinstance(never_alone, list):
        raise ValueError("meal_combinations.json 'never_alone' must be a list.")
    for group_name in occasional:
        if str(group_name) not in groups:
            raise ValueError(f"occasional references unknown group: {group_name!r}")

    curated = _curated_foods(curation_path) if curation_path is not None else None
    grouped_ids: set[str] = set()
    for group_name, food_ids in groups.items():
        if not isinstance(food_ids, list) or not food_ids:
            raise ValueError(f"Group {group_name!r} must be a non-empty list of food ids.")
        for food_id in food_ids:
            fid = str(food_id)
            grouped_ids.add(fid)
            if curated is not None:
                row = curated.get(fid)
                if row is None:
                    raise ValueError(f"Group {group_name!r} references unknown food id {fid!r}.")
                if row.get("reviewed", "").strip().lower() != "true":
                    raise ValueError(f"Group {group_name!r} references unreviewed food id {fid!r}.")
                if row.get("hidden", "").strip().lower() == "true":
                    raise ValueError(f"Group {group_name!r} references hidden food id {fid!r}.")

    never_breakfast = data.get("never_breakfast", [])
    if not isinstance(never_breakfast, list) or not set(map(str, never_breakfast)) <= set(groups):
        raise ValueError("meal_combinations.json 'never_breakfast' must list known groups.")

    for food_id in never_alone:
        fid = str(food_id)
        if fid in grouped_ids:
            raise ValueError(f"never_alone food id {fid!r} must not be in any group.")
        if curated is not None and fid not in curated:
            raise ValueError(f"never_alone references unknown food id {fid!r}.")

    forbidden_pairs: list[tuple[str, str]] = []
    for pair in never_together:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError(f"Invalid never_together pair: {pair!r}")
        left, right = str(pair[0]), str(pair[1])
        if left not in groups or right not in groups:
            raise ValueError(f"never_together references unknown group: {pair!r}")
        forbidden_pairs.append((left, right))

    seen_ids: set[str] = set()
    used_groups: set[str] = set()

    for combo in combinations:
        combo_id = str(combo.get("id") or "").strip()
        if not combo_id or combo_id in seen_ids:
            raise ValueError(f"Duplicate or empty combination id: {combo_id!r}")
        seen_ids.add(combo_id)

        slots = combo.get("slots")
        if not isinstance(slots, list) or not slots or not set(slots) <= VALID_SLOTS:
            raise ValueError(f"Combination {combo_id!r} has invalid slots: {slots!r}")

        if "vegetarian_only" in combo and not isinstance(combo["vegetarian_only"], bool):
            raise ValueError(
                f"Combination {combo_id!r} 'vegetarian_only' must be a boolean."
            )
        if "before_training_only" in combo and not isinstance(combo["before_training_only"], bool):
            raise ValueError(
                f"Combination {combo_id!r} 'before_training_only' must be a boolean."
            )
        if "animal_rule_only" in combo and not isinstance(combo["animal_rule_only"], bool):
            raise ValueError(
                f"Combination {combo_id!r} 'animal_rule_only' must be a boolean."
            )
        if "plant_meal" in combo and not isinstance(combo["plant_meal"], bool):
            raise ValueError(f"Combination {combo_id!r} 'plant_meal' must be a boolean.")
        if "before_animal_rule" in combo and not isinstance(combo["before_animal_rule"], bool):
            raise ValueError(
                f"Combination {combo_id!r} 'before_animal_rule' must be a boolean."
            )
        if combo.get("animal_rule_only") and combo.get("before_animal_rule"):
            raise ValueError(
                f"Combination {combo_id!r} cannot set both 'animal_rule_only' and 'before_animal_rule'."
            )

        parts = combo.get("parts")
        extras = combo.get("extra", [])
        if not isinstance(parts, list) or not parts:
            raise ValueError(f"Combination {combo_id!r} must define non-empty 'parts'.")
        if not isinstance(extras, list):
            raise ValueError(f"Combination {combo_id!r} 'extra' must be a list.")

        seen_roles: set[str] = set()
        combo_groups: set[str] = set()
        for part in (*parts, *extras):
            role = part.get("role")
            if role not in VALID_ROLES:
                raise ValueError(f"Combination {combo_id!r} has invalid role {role!r}.")
            if role:
                if role in seen_roles:
                    raise ValueError(f"Combination {combo_id!r} repeats role {role!r}.")
                seen_roles.add(role)
            part_groups = part.get("groups")
            if not isinstance(part_groups, list) or not part_groups:
                raise ValueError(f"Combination {combo_id!r} has empty part groups.")
            for group_name in part_groups:
                if group_name not in groups:
                    raise ValueError(f"Combination {combo_id!r} references unknown group {group_name!r}.")
                used_groups.add(group_name)
                combo_groups.add(group_name)

        for left, right in forbidden_pairs:
            if left in combo_groups and right in combo_groups:
                raise ValueError(
                    f"Combination {combo_id!r} violates never_together pair ({left!r}, {right!r})."
                )
        if "breakfast" in slots:
            if combo_groups & set(map(str, never_breakfast)):
                raise ValueError(f"Breakfast combination {combo_id!r} uses a never_breakfast group.")
            forbidden_breakfast = sorted(combo_groups & MEAT_POULTRY_FISH_GROUPS)
            if forbidden_breakfast:
                raise ValueError(
                    f"Breakfast combination {combo_id!r} must not contain meat, chicken, or fish: "
                    f"{forbidden_breakfast}."
                )

    unused = sorted(set(groups) - used_groups)
    if unused:
        raise ValueError(f"Unused groups in meal_combinations.json: {unused}")

    before_training = data.get("before_training")
    if not isinstance(before_training, dict):
        raise ValueError("meal_combinations.json must define 'before_training' as an object.")
    for key, allow_empty in (
        ("excluded_groups", False),
        ("snack_allowed_groups", False),
        ("snack_excluded_groups", True),
    ):
        val = before_training.get(key)
        if not isinstance(val, list) or (not allow_empty and not val):
            raise ValueError(f"before_training.{key} must be a {'non-empty ' if not allow_empty else ''}list.")
        for group_name in val:
            if str(group_name) not in groups:
                raise ValueError(f"before_training.{key} references unknown group: {group_name!r}")
    overlap = set(str(g) for g in before_training["snack_allowed_groups"]) & set(
        str(g) for g in before_training["snack_excluded_groups"]
    )
    if overlap:
        raise ValueError(f"before_training snack allowed and excluded groups overlap: {sorted(overlap)}")

    excluded_foods = before_training.get("excluded_foods")
    if not isinstance(excluded_foods, list):
        raise ValueError("before_training.excluded_foods must be a list.")
    for food_id in excluded_foods:
        fid = str(food_id)
        if fid not in grouped_ids:
            raise ValueError(f"before_training.excluded_foods references ungrouped food id {fid!r}.")
        if curated is not None and fid not in curated:
            raise ValueError(f"before_training.excluded_foods references unknown food id {fid!r}.")

    max_fat = before_training.get("max_cooking_fat_g")
    if (
        isinstance(max_fat, bool)
        or not isinstance(max_fat, (int, float))
        or not isfinite(max_fat)
        or max_fat < 0
    ):
        raise ValueError(f"before_training.max_cooking_fat_g must be a non-negative number: {max_fat!r}")

    return data


@lru_cache(maxsize=1)
def load_meal_combinations() -> dict[str, Any]:
    """Load and validate ``data/meal_combinations.json`` once per process."""
    with COMBINATIONS_PATH.open(encoding="utf-8") as stream:
        data = json.load(stream)
    return validate_meal_combinations(data, CURATION_PATH)


def slot_allowed_for_combination(slot: str, combo_slots: list[str] | tuple[str, ...]) -> bool:
    """True when ``combo_slots`` allows ``slot`` (main = lunch & dinner)."""
    if slot == "breakfast":
        return "breakfast" in combo_slots
    if slot == "lunch":
        return "main" in combo_slots or "lunch" in combo_slots
    if slot == "dinner":
        return "main" in combo_slots or "dinner" in combo_slots
    if slot.endswith("_snack") or slot == "snack":
        return "snack" in combo_slots
    return slot in combo_slots


def catalog_supports_combinations(staples: list[dict[str, Any]], rules: dict[str, Any]) -> bool:
    """True when the catalog has reviewed staples covering at least one combination."""
    available_ids = {str(food["id"]) for food in staples if food.get("reviewed") and not food.get("hidden", False)}
    if not available_ids:
        return False
    groups = rules.get("groups") or {}
    for combo in rules.get("combinations") or ():
        if all(
            any(str(fid) in available_ids for group_name in part["groups"] for fid in groups.get(group_name, ()))
            for part in combo.get("parts") or ()
        ):
            return True
    return False


_DEFAULT_INDEX_KEY: dict[str, Any] | None = None
_DEFAULT_INDEX_VAL: tuple[dict[str, frozenset[str]], frozenset[tuple[str, str]]] | None = None


def _rules_index(rules: dict[str, Any]) -> tuple[dict[str, frozenset[str]], frozenset[tuple[str, str]]]:
    """Build ``(food_id -> frozenset(groups), symmetric never_together pairs)``."""
    global _DEFAULT_INDEX_KEY, _DEFAULT_INDEX_VAL
    if _DEFAULT_INDEX_KEY is rules and _DEFAULT_INDEX_VAL is not None:
        return _DEFAULT_INDEX_VAL

    by_id: dict[str, set[str]] = {}
    for group_name, food_ids in (rules.get("groups") or {}).items():
        for fid in food_ids:
            by_id.setdefault(str(fid), set()).add(str(group_name))
    food_to_groups = {fid: frozenset(gset) for fid, gset in by_id.items()}

    forbidden: set[tuple[str, str]] = set()
    for pair in rules.get("never_together") or ():
        if len(pair) == 2:
            left, right = str(pair[0]), str(pair[1])
            forbidden.add((left, right))
            forbidden.add((right, left))
    result = (food_to_groups, frozenset(forbidden))

    if _DEFAULT_INDEX_KEY is None:
        _DEFAULT_INDEX_KEY = rules
        _DEFAULT_INDEX_VAL = result
    return result


def food_groups(rules: dict[str, Any], food: dict[str, Any] | str) -> frozenset[str]:
    """Return the combination group names containing ``food``, or empty if ungrouped."""
    fid = str(food["id"]) if isinstance(food, dict) else str(food)
    food_to_groups, _ = _rules_index(rules)
    return food_to_groups.get(fid, frozenset())


def own_foods(foods: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """The meal's own foods, without a small side a swap added (#1220): the meal rules judge these."""
    return [food for food in foods if not food.get("added")]


def never_together(rules: dict[str, Any], food: dict[str, Any] | str, others: Iterable[str]) -> bool:
    """True when ``food`` may not share a meal with one of ``others``."""
    _, forbidden = _rules_index(rules)
    mine = food_groups(rules, food)
    return any((left, right) in forbidden for other in others for left in mine for right in food_groups(rules, other))


def never_alone_ids(rules: dict[str, Any] | None) -> frozenset[str]:
    """Return food ids that are never eaten on their own (flour, semolina, breadcrumbs, cornmeal)."""
    if not rules:
        return frozenset()
    return frozenset(str(fid) for fid in (rules.get("never_alone") or ()))


def before_training_max_cooking_fat_g(rules: dict[str, Any] | None) -> float | None:
    """Return the cooking fat cap (grams) for before-training slots, or None."""
    if not rules:
        return None
    bt = rules.get("before_training")
    if not isinstance(bt, dict) or bt.get("max_cooking_fat_g") is None:
        return None
    return float(bt["max_cooking_fat_g"])


def food_allowed_before_training(
    rules: dict[str, Any] | None,
    food: dict[str, Any] | str,
    before_kind: str | None,
) -> bool:
    """True when ``food`` is allowed in a before-training slot of ``before_kind`` (#1176)."""
    if not rules or before_kind is None:
        return True
    bt = rules.get("before_training")
    if not isinstance(bt, dict):
        return True
    fid = str(food["id"]) if isinstance(food, dict) else str(food)
    excluded_foods = {str(x) for x in (bt.get("excluded_foods") or ())}
    if fid in excluded_foods:
        return False
    fg = food_groups(rules, fid)
    if before_kind in ("main", "light"):
        excluded_groups = {str(g) for g in (bt.get("excluded_groups") or ())}
        return not (fg & excluded_groups)
    if before_kind == "snack":
        excluded_groups = {str(g) for g in (bt.get("snack_excluded_groups") or ())}
        if fg & excluded_groups:
            return False
        allowed_groups = {str(g) for g in (bt.get("snack_allowed_groups") or ())}
        return bool(fg & allowed_groups) if fg else True
    return True


def _match_empty_role_foods(
    grouped_empty: list[frozenset[str]],
    req_empty: list[frozenset[str]],
    opt_empty: list[frozenset[str]],
    ungrouped_empty_count: int,
) -> bool:
    slots = [*req_empty, *opt_empty]
    req_count = len(req_empty)
    if len(grouped_empty) > len(slots):
        return False

    def _assign(idx: int, used_mask: int) -> bool:
        if idx == len(grouped_empty):
            unmatched_req = sum(1 for i in range(req_count) if not (used_mask & (1 << i)))
            return unmatched_req <= ungrouped_empty_count
        fg = grouped_empty[idx]
        for slot_idx, slot_groups in enumerate(slots):
            if not (used_mask & (1 << slot_idx)) and (fg & slot_groups):
                if _assign(idx + 1, used_mask | (1 << slot_idx)):
                    return True
        return False

    return _assign(0, 0)


def _foods_match_combo(
    combo: dict[str, Any],
    foods: list[dict[str, Any]],
    food_to_groups: dict[str, frozenset[str]],
    *,
    strict: bool = False,
) -> bool:
    parts = combo.get("parts") or ()
    extras = combo.get("extra") or ()
    req_by_role = {p["role"]: frozenset(p["groups"]) for p in parts if p.get("role")}
    opt_by_role = {p["role"]: frozenset(p["groups"]) for p in extras if p.get("role")}
    all_by_role = {**req_by_role, **opt_by_role}

    seen_roles: set[str] = set()
    grouped_empty: list[frozenset[str]] = []
    ungrouped_empty_count = 0

    for food in own_foods(foods):
        role = food.get("role") or ""
        fg = food_to_groups.get(str(food["id"]), frozenset())
        if role:
            seen_roles.add(role)
            if not fg:
                if strict:
                    return False
                continue  # Player's own food outside every group is ignored.
            allowed = all_by_role.get(role)
            if not allowed or not (fg & allowed):
                return False
        else:
            if fg:
                grouped_empty.append(fg)
            elif strict:
                return False
            else:
                ungrouped_empty_count += 1

    if not (set(req_by_role) <= seen_roles):
        return False

    req_empty = [frozenset(p["groups"]) for p in parts if not p.get("role")]
    opt_empty = [frozenset(p["groups"]) for p in extras if not p.get("role")]
    return _match_empty_role_foods(grouped_empty, req_empty, opt_empty, ungrouped_empty_count)


def _combo_accepts_candidate_for_role(
    combo: dict[str, Any],
    role: str,
    cand_groups: frozenset[str],
) -> bool:
    for part in (*(combo.get("parts") or ()), *(combo.get("extra") or ())):
        if part.get("role") == role:
            return bool(cand_groups & frozenset(part.get("groups") or ()))
    return False


def _combo_required_groups(combo: dict[str, Any]) -> frozenset[str]:
    return frozenset(
        str(g)
        for part in (combo.get("parts") or ())
        for g in (part.get("groups") or ())
    )


def combo_allowed_for_animal_mode(
    combo: dict[str, Any],
    slot: str,
    mode: str,
) -> bool:
    """True when ``combo`` is eligible for ``slot`` under animal-protein ``mode`` (#1191)."""
    if mode == "off" or slot not in MAIN_SLOTS:
        return not combo.get("animal_rule_only")
    if mode == RELAXED_ANIMAL_MODE:
        return True
    if mode == "eggs":
        return not combo.get("before_animal_rule")
    if mode == "dairy":
        req = _combo_required_groups(combo)
        return (
            not combo.get("animal_rule_only")
            and bool(req & DAIRY_GROUPS)
            and not bool(req & EGG_GROUPS)
        )
    if mode == "animal":
        return not combo.get("before_animal_rule")
    if mode == "plant_fallback":
        return not combo.get("animal_rule_only")
    return not combo.get("animal_rule_only")


def plant_meal_allowed(
    combo: Mapping[str, Any],
    restrictions: Mapping[str, Any] | None,
    mode: str,
) -> bool:
    """True unless ``combo`` is a Fasting / vegan meal this Player has no reason to get (#1177).

    Automatic plans build these for vegan Players, for Players whose own
    restrictions rule out eggs and dairy, and for the relaxed meals of a low
    budget day. Other vegetarians keep their egg and dairy meals.
    """
    if not combo.get("plant_meal"):
        return True
    return bool((restrictions or {}).get("vegan")) or mode in ("plant_fallback", RELAXED_ANIMAL_MODE)


def animal_protein_slot_mode(
    rules: dict[str, Any] | None,
    slot: str,
    staples: list[dict[str, Any]],
    restrictions: Mapping[str, Any] | None,
    *,
    enabled: bool,
) -> str:
    """Decide the animal-protein rule mode for ``(slot, staples, restrictions)`` (#1191).

    Fallback is chosen only when the Player's own restrictions (allergies, dislikes,
    vegetarian) leave no combination for that slot:
    - breakfast: ``"eggs"`` -> ``"dairy"`` -> ``"plant_fallback"``
    - lunch / dinner: ``"animal"`` -> ``"plant_fallback"``
    - snacks or disabled: ``"off"``
    """
    if not enabled or not rules or slot not in MAIN_SLOTS:
        return "off"
    restr = dict(restrictions or {})
    dislikes = {str(fid) for fid in (restr.get("dislikes") or ())}
    is_vegetarian = bool(restr.get("vegetarian"))
    available_ids = {
        str(food["id"])
        for food in staples
        if food.get("reviewed")
        and not food.get("hidden", False)
        and str(food["id"]) not in dislikes
        and not (set(restriction_reasons(food, restr)) - {"disliked"})
    }
    groups_map = rules.get("groups") or {}

    def _has_combo(mode: str) -> bool:
        for combo in rules.get("combinations") or ():
            if not slot_allowed_for_combination(slot, combo.get("slots") or ()):
                continue
            if combo.get("vegetarian_only") and not is_vegetarian:
                continue
            if combo.get("before_training_only"):
                continue
            if not combo_allowed_for_animal_mode(combo, slot, mode):
                continue
            if all(
                any(
                    str(fid) in available_ids
                    for g in (part.get("groups") or ())
                    for fid in groups_map.get(g, ())
                )
                for part in (combo.get("parts") or ())
            ):
                return True
        return False

    if slot == "breakfast":
        if _has_combo("eggs"):
            return "eggs"
        if _has_combo("dairy"):
            return "dairy"
        return "plant_fallback"
    if _has_combo("animal"):
        return "animal"
    return "plant_fallback"


def before_training_exclusions_apply(
    rules: dict[str, Any] | None,
    slot: str,
    before_kind: str | None,
    staples: list[dict[str, Any]],
    restrictions: Mapping[str, Any] | None,
    *,
    animal_mode: str = "off",
    allow_vegetarian_only: bool = False,
) -> bool:
    """True when before-training food/group exclusions leave at least one combo for ``slot`` (#1191).

    When the Player's own restrictions (allergies, dislikes, vegetarian) leave no
    combination in the before-training slot once before-training exclusions are
    applied, return False so that slot falls back to its normal foods (still keeping
    the before-training cooking-fat cap).
    """
    if not rules or before_kind is None:
        return False
    restr = dict(restrictions or {})
    dislikes = {str(fid) for fid in (restr.get("dislikes") or ())}
    is_vegetarian = bool(restr.get("vegetarian"))
    available_ids = {
        str(food["id"])
        for food in staples
        if food.get("reviewed")
        and not food.get("hidden", False)
        and str(food["id"]) not in dislikes
        and not (set(restriction_reasons(food, restr)) - {"disliked"})
        and food_allowed_before_training(rules, str(food["id"]), before_kind)
    }
    groups_map = rules.get("groups") or {}
    for combo in rules.get("combinations") or ():
        if not slot_allowed_for_combination(slot, combo.get("slots") or ()):
            continue
        if combo.get("vegetarian_only") and not (allow_vegetarian_only and is_vegetarian):
            continue
        if not plant_meal_allowed(combo, restr, animal_mode):
            continue
        if combo.get("before_training_only") and before_kind != "snack":
            continue
        if not combo_allowed_for_animal_mode(combo, slot, animal_mode):
            continue
        if all(
            any(
                str(fid) in available_ids
                for g in (part.get("groups") or ())
                for fid in groups_map.get(g, ())
            )
            for part in (combo.get("parts") or ())
        ):
            return True
    return False


def meal_satisfies_animal_mode(
    rules: dict[str, Any],
    slot: str,
    foods: list[dict[str, Any]],
    mode: str,
) -> bool:
    """True when ``foods`` in ``slot`` satisfies the animal-protein ``mode`` (#1191)."""
    if mode in ("off", "plant_fallback") or slot not in MAIN_SLOTS:
        return True
    all_groups: set[str] = set()
    for food in own_foods(foods):
        all_groups.update(food_groups(rules, food))
    if slot == "breakfast":
        if all_groups & MEAT_POULTRY_FISH_GROUPS:
            return False
        if mode == "eggs":
            return bool(all_groups & EGG_GROUPS)
        if mode == "dairy":
            return bool(all_groups & (DAIRY_GROUPS | EGG_GROUPS))
    if mode == "animal":
        return bool(all_groups & ANIMAL_PROTEIN_GROUPS)
    return True


def day_has_animal_meal(
    rules: dict[str, Any],
    meals: list[dict[str, Any]],
    full_modes: Mapping[str, str],
) -> bool:
    """True when a meal of the day keeps the full rule, or the Player's restrictions free them all (#1192)."""
    bound = {slot: mode for slot, mode in full_modes.items() if mode not in ("off", "plant_fallback")}
    return not bound or any(
        meal_satisfies_animal_mode(rules, meal["slot"], meal.get("foods") or [], bound[meal["slot"]])
        for meal in meals if meal["slot"] in bound
    )


def one_meal_slot_modes(
    rules: dict[str, Any],
    meals: list[dict[str, Any]],
    full_modes: Mapping[str, str],
    *,
    hold_first: bool = False,
) -> dict[str, str]:
    """Each slot's mode when only one meal a day must keep animal protein (#1192).

    The day's last meal that keeps the full rule stays under it; the other main
    meals are relaxed. Slots the Player's own restrictions already freed keep
    their fallback mode. ``hold_first`` keeps the first such meal under the full
    rule even when others have animal protein too, for callers that change
    several meals against one answer.
    """
    bound = {slot: mode for slot, mode in full_modes.items() if mode not in ("off", "plant_fallback")}
    keeping = [
        meal["slot"] for meal in meals
        if meal["slot"] in bound
        and meal_satisfies_animal_mode(rules, meal["slot"], meal.get("foods") or [], bound[meal["slot"]])
    ]
    held = keeping[:1] if hold_first or len(keeping) == 1 else []
    return {
        slot: mode if slot not in bound or slot in held else RELAXED_ANIMAL_MODE
        for slot, mode in full_modes.items()
    }


def swap_breaks_animal_rule(
    rules: dict[str, Any] | None,
    meal: Mapping[str, Any],
    role: str,
    replacement: dict[str, Any] | str,
    animal_mode: str,
    *,
    allow_ungrouped: bool = False,
) -> bool:
    """True when replacing ``role`` in ``meal`` with ``replacement`` breaks the animal-protein rule (#1191).

    Refuses when:
    - adding meat, chicken, or fish to breakfast;
    - removing the last animal protein of a main meal or the eggs/dairy of a breakfast;
    - replacing ``role == "protein"`` on a meal that already broke the rule with a food
      that still does not satisfy ``animal_mode``.

    When ``allow_ungrouped=True`` (explicit Player swaps in app/chat, #1185), a
    replacement outside every group in ``rules`` is allowed.
    """
    if rules is None or animal_mode in ("off", "plant_fallback"):
        return False
    slot = str(meal.get("slot") or "")
    if slot not in MAIN_SLOTS:
        return False
    foods = own_foods(meal.get("foods") or ())
    rep_id = str(replacement["id"]) if isinstance(replacement, dict) else str(replacement)
    rep_groups = food_groups(rules, rep_id)
    if allow_ungrouped and not rep_groups:
        return False
    if slot == "breakfast" and (rep_groups & MEAT_POULTRY_FISH_GROUPS):
        return True
    after_foods = [
        {"id": rep_id, "role": role} if (f.get("role") or "") == role else f
        for f in foods
    ]
    if not any((f.get("role") or "") == role for f in foods):
        after_foods.append({"id": rep_id, "role": role})
    if meal_satisfies_animal_mode(rules, slot, after_foods, animal_mode):
        return False
    if meal_satisfies_animal_mode(rules, slot, foods, animal_mode):
        return True
    return role == "protein"


def meal_matches_combination(
    rules: dict[str, Any],
    slot: str,
    foods: list[dict[str, Any]],
    *,
    strict: bool = False,
    vegetarian: bool | None = None,
    animal_mode: str | None = None,
) -> bool:
    """True when ``foods`` matches at least one combination allowed in ``slot``."""
    food_to_groups, _ = _rules_index(rules)
    for combo in rules.get("combinations") or ():
        if vegetarian is False and combo.get("vegetarian_only"):
            continue
        if animal_mode is not None and not combo_allowed_for_animal_mode(combo, slot, animal_mode):
            continue
        if slot_allowed_for_combination(slot, combo.get("slots") or ()):
            if _foods_match_combo(combo, foods, food_to_groups, strict=strict):
                return True
    return False


def never_at_breakfast(food: dict[str, Any] | str, slot: str | None) -> bool:
    """True when ``food`` is never a breakfast food, even as the Player's own swap (#1177)."""
    if slot != "breakfast":
        return False
    rules = load_meal_combinations()
    return bool(food_groups(rules, food) & set(rules.get("never_breakfast") or ()))


def suggestion_fits_meal(
    rules: dict[str, Any],
    meal: dict[str, Any],
    role: str,
    candidate: dict[str, Any] | str,
    *,
    before_training_kind: str | None = None,
    vegetarian: bool | None = None,
    animal_mode: str = "off",
) -> bool:
    """True when suggesting ``candidate`` for ``(meal, role)`` follows the meal rules (#1159, #1176, #1191).

    Combinations flagged ``vegetarian_only`` count only when ``vegetarian is True``;
    ``False`` and ``None`` (unknown) exclude them.
    """
    slot = meal["slot"]
    foods = own_foods(meal.get("foods") or [])
    cand_id = str(candidate["id"]) if isinstance(candidate, dict) else str(candidate)
    food_to_groups, forbidden_pairs = _rules_index(rules)
    cand_groups = food_to_groups.get(cand_id, frozenset())
    if not cand_groups:
        return False
    if before_training_kind is not None and not food_allowed_before_training(rules, cand_id, before_training_kind):
        return False
    if slot == "breakfast" and (cand_groups & MEAT_POULTRY_FISH_GROUPS):
        return False
    if swap_breaks_animal_rule(rules, meal, role, cand_id, animal_mode, allow_ungrouped=False):
        return False

    replaced = [
        {"id": cand_id, "role": role} if (food.get("role") or "") == role else food
        for food in foods
    ]
    if not any((food.get("role") or "") == role for food in foods):
        replaced.append({"id": cand_id, "role": role})

    slot_combos = [
        combo
        for combo in (rules.get("combinations") or ())
        if slot_allowed_for_combination(slot, combo.get("slots") or ())
        and (vegetarian is True or not combo.get("vegetarian_only"))
        and (before_training_kind == "snack" or not combo.get("before_training_only"))
        and combo_allowed_for_animal_mode(combo, slot, animal_mode)
    ]
    if any(_foods_match_combo(combo, foods, food_to_groups) for combo in slot_combos):
        return any(
            _combo_accepts_candidate_for_role(combo, role, cand_groups)
            and _foods_match_combo(combo, replaced, food_to_groups)
            for combo in slot_combos
        )

    # Pre-#1191 approved meal (e.g. a before_animal_rule combination): keep the
    # meal within an approved combination instead of falling back to the
    # pre-part-A lighter check (which could produce an unapproved meal).
    all_slot_combos = [
        combo
        for combo in (rules.get("combinations") or ())
        if slot_allowed_for_combination(slot, combo.get("slots") or ())
        and (vegetarian is True or not combo.get("vegetarian_only"))
        and (before_training_kind == "snack" or not combo.get("before_training_only"))
    ]
    if any(_foods_match_combo(combo, foods, food_to_groups) for combo in all_slot_combos):
        return any(
            _combo_accepts_candidate_for_role(combo, role, cand_groups)
            and _foods_match_combo(combo, replaced, food_to_groups)
            for combo in all_slot_combos
        )

    # Lighter check for meals from plans made before part A: candidate must appear
    # in some combination for this slot and role, with no never_together pair against
    # the meal's other foods.
    if not any(_combo_accepts_candidate_for_role(combo, role, cand_groups) for combo in slot_combos):
        return False
    other_groups: set[str] = set()
    for food in foods:
        if (food.get("role") or "") == role:
            continue
        other_groups.update(food_to_groups.get(str(food["id"]), ()))
    return not any((cg, og) in forbidden_pairs for cg in cand_groups for og in other_groups)
