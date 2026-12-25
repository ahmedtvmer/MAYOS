"""Cheapest day that fits the targets, for the Low budget option (#1192).

The normal builder (``core/meal_search.py``) keeps the best-fitting meals and
never looks at money. Here every stage also keeps cheap meals, and the day
search is a wide array search: among days that fit the targets equally well,
the lowest cost wins. Limits stay hard, as in ``choose_day``.
"""

from dataclasses import dataclass
from itertools import combinations, product

import numpy as np

from core.meal_limits import WHOLE_EGG_GRAMS, is_oily_fish, is_organ_meat, is_red_meat, is_whole_egg
from core.meal_search import (
    TOLERANCES,
    Candidate,
    _continuous_portions,
    _portion_neighborhood,
    _practical_foods,
    _select_foods,
)

#: Added per food without a known price: unknown is never treated as free, and
#: a priced food always wins over an unpriced one when both fit.
UNPRICED_COST = 1000.0
_CHEAP_FOODS_PER_PART = 3
_TUPLES_PER_SCORE = 4
_PORTIONS_PER_SCORE = 5
_MEALS_PER_SCORE = 24
_DAY_STATES = 1000
_PAIR_ROUNDS = 4
#: EGP one unit of squared relative error is worth while ranking partial days.
_ERROR_PRICES = (3.0, 30.0, 300.0)
_TARGET_FLOOR = np.array([1.0, 1.0, 1.0, 1.0])


@dataclass(frozen=True)
class PricedMeal:
    """One possible meal with its cost and whether it keeps the animal rule."""

    meal: Candidate
    cost: float
    keeps_animal: bool = True


def _rate(food, prices):
    price = prices.get(str(food["id"]))
    return float(price) if price is not None and np.isfinite(price) and price > 0 else None


def food_cost_key(food, prices):
    """Sort key: priced foods first, then the cheapest per gram."""
    rate = _rate(food, prices)
    return rate is None, rate or 0.0, str(food["id"])


def meal_cost(choices, prices):
    """Cost of ``(food, grams)`` choices, with the penalty for unpriced foods."""
    total = 0.0
    for food, grams in choices:
        rate = _rate(food, prices)
        total += UNPRICED_COST if rate is None else rate * grams
    return total


def _errors(totals, targets):
    relative = np.abs(totals - targets) / np.maximum(targets, _TARGET_FLOOR)
    gaps = np.maximum(relative - np.asarray(TOLERANCES) - 1e-9, 0)
    return (gaps ** 2).sum(axis=1), (relative ** 2).sum(axis=1)


def _kept(totals, costs, targets, limit):
    """Indices worth keeping: best fits, cheapest near fits, cheapest nutrients."""
    gaps, errors = _errors(totals, targets)
    index = np.arange(len(totals))
    kept = set(np.lexsort((index, costs, errors, gaps))[:limit].tolist())
    for price in _ERROR_PRICES:
        kept.update(np.lexsort((index, costs + price * errors))[:limit].tolist())
    for nutrient in range(3):
        kept.update(np.lexsort((index, costs / np.maximum(totals[:, nutrient], 1.0)))[:limit].tolist())
    return sorted(kept)


def _part_foods(foods, targets, nutrient, nutrient_keys, prices, *, keep_low_protein, meal_amount_limits, cheap):
    ordered = sorted(foods, key=lambda food: food_cost_key(food, prices))
    options = _practical_foods(ordered, nutrient_keys, meal_amount_limits=meal_amount_limits)
    if not options:
        return []
    selected = {
        option.order: option
        for option in _select_foods(options, targets, nutrient, keep_low_protein=keep_low_protein)
    }
    # Options already run from the cheapest per gram; also keep the cheapest
    # source of this part's nutrient and of energy.
    for option in options[:cheap]:
        selected[option.order] = option
    for key in (nutrient, 0):
        def per_nutrient(option, key=key):
            rate = _rate(option.food, prices)
            return (rate is None, (rate or 0.0) / max(option.nutrients[key], 1e-9), option.order)

        for option in sorted(options, key=per_nutrient)[:cheap - 1]:
            selected[option.order] = option
    return sorted(selected.values(), key=lambda option: option.order)


def cheap_meal_candidates(
    choices, targets, nutrient_keys, prices, *, part_nutrients,
    keep_low_protein=False, order_prefix=(), meal_amount_limits=False,
):
    """Meals of one combination: the best fits and the cheap ones."""
    targets = np.asarray(targets, dtype=float)
    cheap = _CHEAP_FOODS_PER_PART if len(choices) <= 3 else _CHEAP_FOODS_PER_PART - 1
    options = [
        _part_foods(
            foods, targets, nutrient, nutrient_keys, prices,
            keep_low_protein=keep_low_protein, meal_amount_limits=meal_amount_limits, cheap=cheap,
        )
        for foods, nutrient in zip(choices, part_nutrients)
    ]
    if not all(options):
        return []
    tuples = list(product(*options))
    known = {str(option.food["id"]): _rate(option.food, prices) for part in options for option in part}
    rates = np.asarray([[known[str(option.food["id"])] or 0.0 for option in item] for item in tuples])
    unpriced = np.asarray([[known[str(option.food["id"])] is None for option in item] for item in tuples])
    vectors, optima = _continuous_portions(tuples, targets)
    totals = (vectors * optima[:, :, None]).sum(axis=1)
    costs = (rates * optima).sum(axis=1) + UNPRICED_COST * unpriced.sum(axis=1)
    kept = _kept(totals, costs, targets, _TUPLES_PER_SCORE)

    all_portions, all_totals, all_costs, owners = [], [], [], []
    for index in kept:
        portions = np.asarray(_portion_neighborhood(
            tuples[index], optima[index],
            keep_low_protein=keep_low_protein, meal_amount_limits=meal_amount_limits,
        ))
        if len(portions) == 0:
            continue
        portion_totals = portions @ vectors[index]
        portion_costs = portions @ rates[index] + UNPRICED_COST * ((portions > 0) & unpriced[index]).sum(axis=1)
        for row in _kept(portion_totals, portion_costs, targets, _PORTIONS_PER_SCORE):
            all_portions.append(portions[row])
            all_totals.append(portion_totals[row])
            all_costs.append(float(portion_costs[row]))
            owners.append(index)
    if not owners:
        return []
    candidates = []
    for grams, meal_totals, cost, owner in zip(all_portions, all_totals, all_costs, owners):
        item = tuples[owner]
        order = (*order_prefix, tuple(option.order for option in item), tuple(float(amount) for amount in grams))
        choices_kept = tuple(
            (option.food, float(amount)) for option, amount in zip(item, grams) if amount > 0
        )
        normality = float(sum(
            ((amount - option.midpoint) / option.midpoint) ** 2 for option, amount in zip(item, grams)
        ))
        candidates.append(PricedMeal(
            Candidate(tuple(float(amount) for amount in meal_totals), normality, order, choices_kept), cost,
        ))
    return candidates


def cheap_slot_shortlist(candidates, targets):
    """The meals one slot brings to the day search."""
    if not candidates:
        return []
    totals = np.asarray([candidate.meal.totals for candidate in candidates])
    costs = np.asarray([candidate.cost for candidate in candidates])
    kept = _kept(totals, costs, np.asarray(targets, dtype=float), _MEALS_PER_SCORE)
    # The cheapest close fit for every protein food, so the limits (liver, red
    # meat, eggs) never leave a slot without another food to use.
    _gaps, errors = _errors(totals, np.asarray(targets, dtype=float))
    best = {}
    for index, candidate in enumerate(candidates):
        protein = next(
            (str(food["id"]) for food, _g in candidate.meal.choices if food.get("role") == "protein"), "",
        )
        score = (costs[index] + _ERROR_PRICES[1] * errors[index], index)
        if protein not in best or score < best[protein]:
            best[protein] = score
    kept = sorted({*kept, *(index for _score, index in best.values())})
    return [candidates[index] for index in kept]


def _limit_columns(meal):
    """Organ-meat meal, red meat, oily fish and whole egg amounts of one meal."""
    organ, red, oily, egg = 0.0, 0.0, 0.0, 0.0
    for food, grams in meal.choices:
        if food.get("swapped"):
            continue
        organ = 1.0 if organ or is_organ_meat(food) else 0.0
        red += grams if is_red_meat(food) else 0.0
        oily += grams if is_oily_fish(food) else 0.0
        egg += grams if is_whole_egg(food) else 0.0
    return organ, red, oily, egg


def _pruned(totals, costs, animal, targets):
    """Keep the cheapest state per nutrient cell, then the best of those."""
    if len(costs) <= _DAY_STATES:
        return np.arange(len(costs))
    cells = np.floor(totals / (np.maximum(targets, _TARGET_FLOOR) * np.asarray(TOLERANCES) / 2)).astype(np.int64)
    order = np.lexsort((np.arange(len(costs)), costs, animal, cells[:, 3], cells[:, 2], cells[:, 1], cells[:, 0]))
    keys = np.column_stack((cells, animal))[order]
    first = np.ones(len(order), dtype=bool)
    first[1:] = (keys[1:] != keys[:-1]).any(axis=1)
    states = order[first]
    if len(states) <= _DAY_STATES:
        return np.sort(states)
    _gaps, errors = _errors(totals[states], targets)
    kept = set()
    share = _DAY_STATES // (2 * len(_ERROR_PRICES))
    for flag in (False, True):
        group = np.flatnonzero(animal[states] == flag)
        for price in _ERROR_PRICES:
            ranked = np.lexsort((states[group], costs[states[group]] + price * errors[group]))
            kept.update(states[group[ranked[:share]]].tolist())
    return np.asarray(sorted(kept))


def _improved_by_pairs(path, slots, targets, caps, protein_ceiling, require_animal):
    """Re-pick every two meals together, exactly, until no pair makes the day cheaper."""
    def _day(chosen):
        rows = [(slot[0][index], slot[1][index], slot[2][index], slot[3][index]) for slot, index in zip(slots, chosen)]
        gaps, errors = _errors(np.sum([row[0] for row in rows], axis=0)[None, :], targets)
        return round(float(gaps[0]), 12), round(float(sum(row[2] for row in rows)), 2), float(errors[0])

    path = list(path)
    best = _day(path)
    for _ in range(_PAIR_ROUNDS):
        before = best
        for first, second in combinations(range(len(slots)), 2):
            others = [index for index in range(len(slots)) if index not in (first, second)]
            fixed = [np.sum([slots[i][column][path[i]] for i in others], axis=0) if others else 0.0
                     for column in range(3)]
            fixed_animal = any(slots[i][3][path[i]] for i in others)
            totals = fixed[0] + slots[first][0][:, None, :] + slots[second][0][None, :, :]
            used = fixed[1] + slots[first][1][:, None, :] + slots[second][1][None, :, :]
            costs = fixed[2] + slots[first][2][:, None] + slots[second][2][None, :]
            allowed = (used <= caps).all(axis=2)
            if protein_ceiling is not None:
                allowed &= totals[:, :, 1] <= protein_ceiling + 1e-6
            if require_animal and not fixed_animal:
                allowed &= slots[first][3][:, None] | slots[second][3][None, :]
            rows = np.flatnonzero(allowed)
            if len(rows) == 0:
                continue
            gaps, errors = _errors(totals.reshape(-1, 4)[rows], targets)
            row = np.lexsort((rows, errors, np.round(costs.reshape(-1)[rows], 2), np.round(gaps, 12)))[0]
            left, right = divmod(int(rows[row]), costs.shape[1])
            trial = [*path]
            trial[first], trial[second] = left, right
            score = _day(trial)
            if score < best:
                path, best = trial, score
        if best == before:
            break
    return path


def choose_cheapest_day(
    slot_meals, targets, shares, limits, *, protein_ceiling=None, require_animal=False, tie_penalty=None,
):
    """``(Candidate, None)`` for the cheapest valid day, or ``(None, reason)``.

    ``require_animal`` asks for at least one meal of the day with
    ``keeps_animal``; it is how the relaxed rule stays a rule.
    """
    targets = np.asarray(targets, dtype=float)
    caps = np.array([
        limits["organ_meat_meals_per_day"],
        limits["red_meat_max_grams_per_day"],
        limits["oily_fish_max_grams_per_day"],
        limits["max_whole_eggs_per_day"] * WHOLE_EGG_GRAMS,
    ], dtype=float) + 1e-6
    totals = np.zeros((1, 4))
    used = np.zeros((1, 4))
    costs = np.zeros(1)
    animal = np.zeros(1, dtype=bool)
    paths = np.zeros((1, 0), dtype=np.int32)
    consumed = np.zeros(4)
    last = len(slot_meals) - 1
    slots = []
    for step, (meals, share) in enumerate(zip(slot_meals, shares)):
        consumed = consumed + np.asarray(share, dtype=float)
        meal_totals = np.asarray([item.meal.totals for item in meals])
        meal_used = np.asarray([_limit_columns(item.meal) for item in meals])
        meal_costs = np.asarray([item.cost for item in meals])
        meal_animal = np.asarray([item.keeps_animal for item in meals], dtype=bool)
        slots.append((meal_totals, meal_used, meal_costs, meal_animal))
        left = np.repeat(np.arange(len(costs)), len(meals))
        right = np.tile(np.arange(len(meals)), len(costs))
        next_used = used[left] + meal_used[right]
        allowed = (next_used <= caps).all(axis=1)
        if not allowed.any():
            return None, "limits"
        left, right, next_used = left[allowed], right[allowed], next_used[allowed]
        next_totals = totals[left] + meal_totals[right]
        if protein_ceiling is not None:
            under = next_totals[:, 1] <= protein_ceiling + 1e-6
            if not under.any():
                return None, "protein_limit"
            left, right, next_used, next_totals = left[under], right[under], next_used[under], next_totals[under]
        next_costs = costs[left] + meal_costs[right]
        next_animal = animal[left] | meal_animal[right]
        if step != last:
            keep = _pruned(next_totals, next_costs, next_animal, consumed)
            left, right = left[keep], right[keep]
            next_totals, next_used = next_totals[keep], next_used[keep]
            next_costs, next_animal = next_costs[keep], next_animal[keep]
        totals, used, costs, animal = next_totals, next_used, next_costs, next_animal
        paths = np.column_stack((paths[left], right))

    if require_animal:
        if not animal.any():
            return None, "staples"
        totals, costs, paths = totals[animal], costs[animal], paths[animal]
    gaps, errors = _errors(totals, targets)
    fitting = np.flatnonzero(gaps <= gaps.min() + 1e-12)
    cheapest = fitting[np.round(costs[fitting], 2) <= round(float(costs[fitting].min()), 2)]

    def _state(path):
        chosen = tuple(slot_meals[step][meal].meal for step, meal in enumerate(path))
        day_totals = np.sum([meal.totals for meal in chosen], axis=0)
        return Candidate(
            tuple(float(amount) for amount in day_totals), sum(meal.normality for meal in chosen),
            tuple(meal.order for meal in chosen), chosen,
        )

    def _choice_key(state):
        _gap, error = _errors(np.asarray([state.totals]), targets)
        return tie_penalty(state) if tie_penalty is not None else (), float(error[0]), state.normality, state.order

    start = paths[cheapest[np.argmin(errors[cheapest])]].tolist()
    improved = _improved_by_pairs(start, slots, targets, caps, protein_ceiling, require_animal)
    if start != improved:
        selected = _state(improved)
    else:
        # Equal cost: the day with fewer repeats, then the closer fit.
        ranked = cheapest[np.argsort(errors[cheapest], kind="stable")][:50]
        selected = min((_state(paths[index]) for index in ranked), key=_choice_key)
    return selected, None
