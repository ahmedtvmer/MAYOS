"""Cheapest day that fits the targets, for the Low budget option (#1192).

The normal builder (``core/meal_search.py``) keeps the best-fitting meals and
never looks at money. Here every stage also keeps cheap meals, and the day
search is a wide array search: among days that fit the targets equally well,
the lowest cost wins. Limits stay hard, as in ``choose_day``.
"""

from dataclasses import dataclass
from itertools import combinations

import numpy as np

from core.meal_limits import WHOLE_EGG_GRAMS, is_oily_fish, is_organ_meat, is_red_meat, is_whole_egg
from core.meal_search import (
    TOLERANCES,
    Candidate,
    _duplicate_meal_caps,
    _practical_foods,
    _select_foods,
    fitted_portions,
)

#: Added per food without a known price: unknown is never treated as free, and
#: a priced food always wins over an unpriced one when both fit.
UNPRICED_COST = 1000.0
_CHEAP_FOODS_PER_PART = 3
_TUPLES_PER_SCORE = 4
_PORTIONS_PER_SCORE = 5
_MEALS_PER_SCORE = 24
_COST_BANDS = 10
_MEALS_PER_BAND = 5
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


def _tolerance_band(targets):
    """How far each total may be from its target, a hair wider than ``_errors`` allows."""
    return np.maximum(targets, _TARGET_FLOOR) * (np.asarray(TOLERANCES) + 1e-6)


def _lowest(values, limit):
    """Mask of the ``limit`` lowest values of every group; the first of equal ones wins."""
    if values.shape[1] <= limit:
        return np.ones(values.shape, dtype=bool)
    last = np.partition(values, limit - 1, axis=1)[:, limit - 1:limit]
    lower, equal = values < last, values == last
    return lower | (equal & (np.cumsum(equal, axis=1) <= limit - lower.sum(axis=1, keepdims=True)))


def _kept_rows(totals, costs, targets, limit, real):
    """Mask of the rows of every group worth keeping; ``real`` is False on padding.

    Kept are the best fits, the cheapest near fits and the cheapest nutrients.
    """
    relative = np.abs(totals - targets) / np.maximum(targets, _TARGET_FLOOR)
    over = np.maximum(relative - np.asarray(TOLERANCES) - 1e-9, 0)
    gaps, errors = (over ** 2).sum(axis=-1), (relative ** 2).sum(axis=-1)
    costs = np.where(real, costs, np.inf)
    fit = np.empty(costs.shape, dtype=complex)  # numpy orders these by gap, then by error
    fit.real, fit.imag = np.where(real, gaps, np.inf), errors
    kept = _lowest(fit, limit)
    for price in _ERROR_PRICES:
        kept |= _lowest(costs + price * errors, limit)
    for nutrient in range(3):
        kept |= _lowest(costs / np.maximum(totals[..., nutrient], 1.0), limit)
    return kept & real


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


@dataclass(frozen=True)
class _Combination:
    """One combination's foods to try: every tuple of one option per part."""

    options: list
    tuples: np.ndarray
    nutrients: np.ndarray
    lower: np.ndarray
    upper: np.ndarray
    step: np.ndarray
    midpoint: np.ndarray
    rate: np.ndarray
    unpriced: np.ndarray
    key: tuple


def _combination(options, prices):
    sizes = [len(part) for part in options]
    tuples = np.indices(sizes).reshape(len(sizes), -1).T
    known = [[_rate(option.food, prices) for option in part] for part in options]

    def _columns(values):
        return np.stack(
            [np.asarray(part, dtype=float)[tuples[:, index]] for index, part in enumerate(values)], axis=1,
        )

    return _Combination(
        options, tuples,
        nutrients=_columns([[option.nutrients for option in part] for part in options]),
        lower=_columns([[option.lower for option in part] for part in options]),
        upper=_columns([[option.upper for option in part] for part in options]),
        step=_columns([[option.step for option in part] for part in options]),
        midpoint=_columns([[option.midpoint for option in part] for part in options]),
        rate=_columns([[rate or 0.0 for rate in part] for part in known]),
        unpriced=_columns([[rate is None for rate in part] for part in known]) > 0,
        key=tuple(
            tuple(
                (str(option.food["id"]), option.food.get("role"), option.nutrients, option.lower, option.upper,
                 option.step, option.midpoint, rate)
                for option, rate in zip(part, rates)
            )
            for part, rates in zip(options, known)
        ),
    )


def _padded(rows_per_group):
    """Row numbers per group as one array, with a mask of the real ones."""
    counts = np.asarray(rows_per_group)
    real = np.arange(counts.max()) < counts[:, None]
    index = np.cumsum(counts)[:, None] - counts[:, None] + np.arange(counts.max())
    return np.where(real, index, 0), real


def _portion_choices(optima, lower, upper, step, is_protein, *, keep_low_protein):
    """Grams to try around every optimum, as ``_portion_neighborhood`` does, with a mask of real rows."""
    count, parts = optima.shape
    nearest = np.floor(optima / step + .5)[:, :, None] + np.arange(-2, 3)
    nearby = np.round(np.clip(nearest * step[:, :, None], lower[:, :, None], upper[:, :, None]), 6)
    fresh = np.ones(nearby.shape, dtype=bool)
    fresh[:, :, 1:] = nearby[:, :, 1:] != nearby[:, :, :-1]
    grid = np.indices((nearby.shape[2],) * parts).reshape(parts, -1)
    columns = np.arange(parts)[:, None]
    grams = nearby[:, columns, grid].transpose(0, 2, 1)
    real = fresh[:, columns, grid].all(axis=1)

    # Endpoints preserve nutrient extremes without enumerating each portion step.
    closest = np.abs(nearby - optima[:, :, None]).argmin(axis=2)
    snapped = np.take_along_axis(nearby, closest[:, :, None], axis=2)[:, :, 0]
    extremes = [lower, upper]
    for part in range(parts):
        for endpoint in (lower, upper):
            row = snapped.copy()
            row[:, part] = endpoint[:, part]
            extremes.append(row)
    if keep_low_protein:
        # Under a protein ceiling, also minimum protein with high-calorie other parts.
        extremes += [np.where(is_protein, lower, upper), np.where(is_protein, lower, snapped)]
    extremes = np.stack(extremes, axis=1)
    known = (extremes[:, :, :, None] == nearby[:, None]).any(axis=3).all(axis=2)
    same = (extremes[:, :, None] == extremes[:, None]).all(axis=3)
    repeated = np.tril(same, k=-1).any(axis=2)
    grams, real = np.concatenate((grams, extremes), axis=1), np.concatenate((real, ~known & ~repeated), axis=1)
    # Rows run from the smallest portions up, so equal meals always rank the same way.
    order = np.argsort(grams @ (1024.0 ** np.arange(parts - 1, -1, -1)), axis=-1, kind="stable")
    return np.take_along_axis(grams, order[:, :, None], axis=1), np.take_along_axis(real, order, axis=1)


#: Meals per (targets, foods) already worked out in this process. The refining
#: passes and the two animal rules ask for many of the same ones.
_COMBINATION_MEALS = {}
_COMBINATION_MEALS_LIMIT = 600


def _solve_combinations(combinations_, targets, *, keep_low_protein, meal_amount_limits):
    """``(tuple numbers, grams, totals, costs)`` of the kept meals of each combination.

    All of them have the same number of parts, so they are solved as one array.
    """
    def _joined(name):
        return np.concatenate([getattr(combination, name) for combination in combinations_])

    vectors, lower, upper = _joined("nutrients"), _joined("lower"), _joined("upper")
    rates, unpriced = _joined("rate"), _joined("unpriced")
    optima = fitted_portions(vectors, lower, upper, targets)
    totals = (vectors * optima[:, :, None]).sum(axis=1)
    costs = (rates * optima).sum(axis=1) + UNPRICED_COST * unpriced.sum(axis=1)
    index, real = _padded([len(combination.tuples) for combination in combinations_])
    group, column = np.nonzero(_kept_rows(totals[index], costs[index], targets, _TUPLES_PER_SCORE, real))
    owners = index[group, column]

    optima, vectors, rates, unpriced = optima[owners], vectors[owners], rates[owners], unpriced[owners]
    items = [
        [part[choice] for part, choice in zip(combinations_[owner].options, combinations_[owner].tuples[row])]
        for owner, row in zip(group.tolist(), column.tolist())
    ]
    caps = {}
    if meal_amount_limits:
        for row, item in enumerate(items):
            shared = _duplicate_meal_caps(item)
            for parts, cap in shared.values():
                amount = optima[row, parts].sum()
                if amount > cap:
                    optima[row, parts] *= cap / amount
            if shared:
                caps[row] = shared
    grams, real = _portion_choices(
        optima, lower[owners], upper[owners], _joined("step")[owners],
        np.asarray([[option.food.get("role") == "protein" for option in item] for item in items]),
        keep_low_protein=keep_low_protein,
    )
    for row, shared in caps.items():
        for parts, cap in shared.values():
            real[row] &= grams[row][:, parts].sum(axis=1) <= cap + 1e-6
    # Most padding is gone after this: rows only as long as the longest real one.
    index, solid = _padded(real.sum(axis=1))
    grams, real = grams[real][index], solid
    meal_totals = grams @ vectors
    meal_costs = (
        (grams @ rates[:, :, None])[:, :, 0] + UNPRICED_COST * ((grams > 0) & unpriced[:, None, :]).sum(axis=2)
    )
    rows, choices = np.nonzero(_kept_rows(meal_totals, meal_costs, targets, _PORTIONS_PER_SCORE, real))
    solved = []
    for number in range(len(combinations_)):
        mine = group[rows] == number
        at = rows[mine], choices[mine]
        solved.append((column[at[0]], grams[at], meal_totals[at], meal_costs[at]))
    return solved


def cheap_slot_meals(
    combinations_, targets, nutrient_keys, prices, *,
    keep_low_protein=False, meal_amount_limits=False, keeps_animal=None, every_cost=False,
    suits=None,
):
    """The meals one slot brings to the day search, cheap ones and best fits.

    ``combinations_`` holds ``(order prefix, foods per part, nutrient per part)``.
    With ``keeps_animal`` (the one-meal rule), a test of a meal's foods, meals of
    both kinds are kept and marked. ``every_cost`` also keeps well-fitting meals
    over the whole range of costs, for plans that use a budget (#1245). ``suits``
    tells from the totals of all meals together which ones the slot may have.
    """
    targets = np.asarray(targets, dtype=float)
    settings = (tuple(targets.tolist()), keep_low_protein, meal_amount_limits)
    prepared = []
    for prefix, choices, nutrients in combinations_:
        cheap = _CHEAP_FOODS_PER_PART if len(choices) <= 3 else _CHEAP_FOODS_PER_PART - 1
        options = [
            _part_foods(
                foods, targets, nutrient, nutrient_keys, prices,
                keep_low_protein=keep_low_protein, meal_amount_limits=meal_amount_limits, cheap=cheap,
            )
            for foods, nutrient in zip(choices, nutrients)
        ]
        if all(options):
            prepared.append((prefix, _combination(options, prices)))

    solved = {}
    missing = {}
    for _prefix, combination in prepared:
        key = (settings, combination.key)
        if key in _COMBINATION_MEALS:
            solved[combination.key] = _COMBINATION_MEALS[key]
        else:
            missing.setdefault(len(combination.options), {})[combination.key] = combination
    if len(_COMBINATION_MEALS) + len(prepared) > _COMBINATION_MEALS_LIMIT:
        _COMBINATION_MEALS.clear()
    for same_size in missing.values():
        found = _solve_combinations(
            list(same_size.values()), targets,
            keep_low_protein=keep_low_protein, meal_amount_limits=meal_amount_limits,
        )
        for key, meals in zip(same_size, found):
            solved[key] = _COMBINATION_MEALS[settings, key] = meals

    pools = [(prefix, combination, solved[combination.key]) for prefix, combination in prepared]
    if suits is not None and pools:
        kept = suits(np.concatenate([meals[2] for _prefix, _combination, meals in pools]))
        ends = np.cumsum([len(meals[0]) for _prefix, _combination, meals in pools])[:-1]
        pools = [
            (prefix, combination, tuple(part[rows] for part in meals))
            for (prefix, combination, meals), rows in zip(pools, np.split(kept, ends))
        ]
    pools = [pool for pool in pools if len(pool[2][0])]
    if not pools:
        return []
    return _slot_shortlist(pools, targets, keeps_animal, every_cost)


def _slot_shortlist(pools, targets, keeps_animal, every_cost):
    totals = np.concatenate([meals[2] for _prefix, _combination, meals in pools])
    costs = np.concatenate([meals[3] for _prefix, _combination, meals in pools])
    places = [(pool, row) for pool, (_p, _c, meals) in enumerate(pools) for row in range(len(meals[0]))]
    proteins, animal = [], []
    for _prefix, combination, (tuple_rows, grams, _totals, _costs) in pools:
        known = {}
        for tuple_row, used in zip(tuple_rows.tolist(), map(tuple, (grams > 0).tolist())):
            if (tuple_row, used) not in known:
                foods = [
                    part[choice].food
                    for part, choice, eaten in zip(combination.options, combination.tuples[tuple_row], used) if eaten
                ]
                known[tuple_row, used] = (
                    next((str(food["id"]) for food in foods if food.get("role") == "protein"), ""),
                    keeps_animal is None or keeps_animal(foods),
                )
            protein, keeps = known[tuple_row, used]
            proteins.append(protein)
            animal.append(keeps)
    proteins, animal = np.unique(proteins, return_inverse=True)[1], np.asarray(animal, dtype=bool)

    shortlist = []
    for kind in (True, False):
        rows = np.flatnonzero(animal == kind)
        if len(rows) == 0:
            continue
        kept = _kept_rows(
            totals[rows][None], costs[rows][None], targets, _MEALS_PER_SCORE, np.ones((1, len(rows)), dtype=bool),
        )[0]
        # The cheapest close fit for every protein food, so the limits (liver, red
        # meat, eggs) never leave a slot without another food to use.
        _gaps, errors = _errors(totals[rows], targets)
        ranked = np.lexsort((costs[rows] + _ERROR_PRICES[1] * errors, proteins[rows]))
        kept[ranked[np.unique(proteins[rows][ranked], return_index=True)[1]]] = True
        if every_cost:
            by_cost = np.argsort(costs[rows], kind="stable")
            for band in np.array_split(by_cost, _COST_BANDS):
                kept[band[np.argsort(errors[band], kind="stable")[:_MEALS_PER_BAND]]] = True
        shortlist += [_priced_meal(pools[places[row][0]], places[row][1], kind) for row in rows[kept].tolist()]
    return shortlist


def _priced_meal(pool, row, keeps_animal):
    prefix, combination, (tuple_rows, grams, totals, costs) = pool
    item = [part[choice] for part, choice in zip(combination.options, combination.tuples[tuple_rows[row]])]
    amounts = tuple(grams[row].tolist())
    return PricedMeal(
        Candidate(
            tuple(totals[row].tolist()),
            sum(((amount - option.midpoint) / option.midpoint) ** 2 for option, amount in zip(item, amounts)),
            (*prefix, tuple(option.order for option in item), amounts),
            tuple((option.food, amount) for option, amount in zip(item, amounts) if amount > 0),
        ),
        float(costs[row]),
        keeps_animal,
    )


def limit_caps(limits):
    """The day's highest ``_limit_columns`` sums."""
    return np.array([
        limits["organ_meat_meals_per_day"],
        limits["red_meat_max_grams_per_day"],
        limits["oily_fish_max_grams_per_day"],
        limits["max_whole_eggs_per_day"] * WHOLE_EGG_GRAMS,
    ], dtype=float) + 1e-6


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
    keys = np.zeros(len(costs), dtype=np.int64)
    for column in (*cells.T, animal):
        keys = keys * (int(column.max()) + 1) + column
    order = np.lexsort((costs, keys))
    keys = keys[order]
    first = np.ones(len(order), dtype=bool)
    first[1:] = keys[1:] != keys[:-1]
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

    band = _tolerance_band(targets)
    path = list(path)
    best = _day(path)
    tried = {}
    for _ in range(_PAIR_ROUNDS):
        before = best
        for first, second in combinations(range(len(slots)), 2):
            if tried.get((first, second)) == path:
                continue
            others = [index for index in range(len(slots)) if index not in (first, second)]
            fixed = [sum((slots[i][column][path[i]] for i in others), np.zeros(size))
                     for column, size in enumerate((4, 4, ()))]
            costs = fixed[2] + slots[first][2][:, None] + slots[second][2][None, :]
            if best[0] == 0:
                # The day already fits, so only a pair that fits and is not dearer can replace it.
                possible = costs <= best[1] + 0.01
                for nutrient, amounts in enumerate(fixed[0]):
                    sums = amounts + slots[first][0][:, None, nutrient] + slots[second][0][None, :, nutrient]
                    possible &= np.abs(sums - targets[nutrient]) <= band[nutrient]
                left, right = np.nonzero(possible)
            else:
                left, right = np.indices(costs.shape).reshape(2, -1)
            allowed = (fixed[1] + slots[first][1][left] + slots[second][1][right] <= caps).all(axis=1)
            if require_animal and not any(slots[i][3][path[i]] for i in others):
                allowed &= slots[first][3][left] | slots[second][3][right]
            left, right = left[allowed], right[allowed]
            totals = fixed[0] + slots[first][0][left] + slots[second][0][right]
            if protein_ceiling is not None:
                under = totals[:, 1] <= protein_ceiling + 1e-6
                left, right, totals = left[under], right[under], totals[under]
            if len(left) == 0:
                continue
            gaps, errors = _errors(totals, targets)
            row = np.lexsort((errors, np.round(costs[left, right], 2), np.round(gaps, 12)))[0]
            trial = [*path]
            trial[first], trial[second] = int(left[row]), int(right[row])
            score = _day(trial)
            if score < best:
                path, best = trial, score
            tried[first, second] = list(path)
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
    caps = limit_caps(limits)
    band = _tolerance_band(targets)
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
        close = np.flatnonzero(used.max(axis=0) + meal_used.max(axis=0) > caps)
        if len(close):
            allowed = (used[:, None, close] + meal_used[None, :, close] <= caps[close]).all(axis=2).ravel()
            if not allowed.any():
                return None, "limits"
            left, right = left[allowed], right[allowed]
        next_totals = totals[left] + meal_totals[right]
        if protein_ceiling is not None:
            under = next_totals[:, 1] <= protein_ceiling + 1e-6
            if not under.any():
                return None, "protein_limit"
            left, right, next_totals = left[under], right[under], next_totals[under]
        next_costs = costs[left] + meal_costs[right]
        next_animal = animal[left] | meal_animal[right]
        if step != last:
            keep = _pruned(next_totals, next_costs, next_animal, consumed)
        else:
            # Days outside the calorie band cannot fit; keep them only when no day is inside it.
            keep = np.flatnonzero(np.abs(next_totals[:, 0] - targets[0]) <= band[0])
            if len(keep) == 0 or (_errors(next_totals[keep], targets)[0] > 0).all():
                keep = np.arange(len(left))
        left, right = left[keep], right[keep]
        totals, used = next_totals[keep], used[left] + meal_used[right]
        costs, animal = next_costs[keep], next_animal[keep]
        paths = np.column_stack((paths[left], right))

    if require_animal:
        if not animal.any():
            return None, "staples"
        totals, costs, paths = totals[animal], costs[animal], paths[animal]
    gaps, errors = _errors(totals, targets)
    fitting = np.flatnonzero(gaps <= gaps.min() + 1e-12)
    rounded = np.round(costs[fitting], 2)
    cheapest = fitting[rounded == rounded.min()]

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
