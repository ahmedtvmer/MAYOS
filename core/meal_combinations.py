"""Approved meal combinations loader and validator (#1159)."""

from __future__ import annotations

import csv
import json
from functools import lru_cache
from math import isfinite
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
COMBINATIONS_PATH = DATA_DIR / "meal_combinations.json"
CURATION_PATH = DATA_DIR / "food_curation.csv"

VALID_SLOTS = frozenset({"breakfast", "main", "lunch", "dinner", "snack"})
VALID_ROLES = frozenset({"protein", "carb", "vegetable_fat", ""})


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

    for food in foods:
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


def meal_matches_combination(
    rules: dict[str, Any],
    slot: str,
    foods: list[dict[str, Any]],
    *,
    strict: bool = False,
    vegetarian: bool | None = None,
) -> bool:
    """True when ``foods`` matches at least one combination allowed in ``slot``."""
    food_to_groups, _ = _rules_index(rules)
    for combo in rules.get("combinations") or ():
        if vegetarian is False and combo.get("vegetarian_only"):
            continue
        if slot_allowed_for_combination(slot, combo.get("slots") or ()):
            if _foods_match_combo(combo, foods, food_to_groups, strict=strict):
                return True
    return False


def suggestion_fits_meal(
    rules: dict[str, Any],
    meal: dict[str, Any],
    role: str,
    candidate: dict[str, Any] | str,
    *,
    before_training_kind: str | None = None,
    vegetarian: bool | None = None,
) -> bool:
    """True when suggesting ``candidate`` for ``(meal, role)`` follows the meal rules (#1159, #1176).

    Combinations flagged ``vegetarian_only`` count only when ``vegetarian is True``;
    ``False`` and ``None`` (unknown) exclude them.
    """
    slot = meal["slot"]
    foods = meal.get("foods") or []
    cand_id = str(candidate["id"]) if isinstance(candidate, dict) else str(candidate)
    food_to_groups, forbidden_pairs = _rules_index(rules)
    cand_groups = food_to_groups.get(cand_id, frozenset())
    if not cand_groups:
        return False
    if before_training_kind is not None and not food_allowed_before_training(rules, cand_id, before_training_kind):
        return False

    slot_combos = [
        combo
        for combo in (rules.get("combinations") or ())
        if slot_allowed_for_combination(slot, combo.get("slots") or ())
        and (vegetarian is True or not combo.get("vegetarian_only"))
        and (before_training_kind == "snack" or not combo.get("before_training_only"))
    ]
    if any(_foods_match_combo(combo, foods, food_to_groups) for combo in slot_combos):
        replaced = [
            {"id": cand_id, "role": role} if (food.get("role") or "") == role else food
            for food in foods
        ]
        if not any((food.get("role") or "") == role for food in foods):
            replaced.append({"id": cand_id, "role": role})
        return any(
            _combo_accepts_candidate_for_role(combo, role, cand_groups)
            and _foods_match_combo(combo, replaced, food_to_groups)
            for combo in slot_combos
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
