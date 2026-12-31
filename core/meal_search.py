"""Approximate day fit with fixed food, portion-neighborhood and beam budgets."""

from dataclasses import dataclass
from functools import partial
from itertools import product
from math import floor

import numpy as np

from core.meal_limits import meal_amount_limit_grams
from core.meal_portions import portion_bounds_with_cap, portion_grid, portion_limits

TOLERANCES = (.02, .05, .10, .10)
FOODS_PER_ROLE = 4
PORTION_SWEEPS = 12
MEAL_CANDIDATES = 16
DAY_BEAM = 32
#: Partial days kept for each amount of limited food in the wider search (#1225).
LIMIT_GROUP_BEAM = 3
#: The wider search counts every calorie missing below this share of the target once more (#1225).
FAR_BELOW_CALORIES = .9


@dataclass(frozen=True)
class Candidate:
    totals: tuple
    normality: float
    order: tuple
    choices: tuple


@dataclass(frozen=True)
class PortionFood:
    food: dict
    order: int
    nutrients: tuple
    lower: float
    upper: float
    step: float
    midpoint: float


def fit_error(totals, targets):
    relative = [abs(amount - target) / max(target, 1) for amount, target in zip(totals, targets)]
    gap = sum(max(0, error - tolerance - 1e-9) ** 2 for error, tolerance in zip(relative, TOLERANCES))
    return gap, sum(error ** 2 for error in relative)


def wide_fit_error(totals, targets):
    """The fit gap, plus how far the day is under 90% of its calories (#1225)."""
    return fit_error(totals, targets)[0] + max(0.0, FAR_BELOW_CALORIES - totals[0] / max(targets[0], 1))


def _rank(candidate, targets):
    return (*fit_error(candidate.totals, targets), candidate.normality, candidate.order)


def _shortlist(candidates, targets, limit, *, keep_low_protein=False, protein_diversity=False, is_everyday=None):
    best_by_totals = {}
    for candidate in candidates:
        key = tuple(round(amount, 8) for amount in candidate.totals)
        previous = best_by_totals.get(key)
        if previous is None or (candidate.normality, candidate.order) < (previous.normality, previous.order):
            best_by_totals[key] = candidate
    ordered = sorted(best_by_totals.values(), key=lambda candidate: _rank(candidate, targets))
    return _retain_diversity(
        ordered, targets, limit,
        keep_low_protein=keep_low_protein,
        protein_diversity=protein_diversity,
        is_everyday=is_everyday,
    )


def _retain_diversity(ordered, targets, limit, *, keep_low_protein=False, protein_diversity=False, is_everyday=None):
    selected = {candidate.order: candidate for candidate in ordered[:limit]}
    directions = set()
    extremes = {}
    for candidate in ordered:
        direction = tuple(amount >= target for amount, target in zip(candidate.totals, targets))
        if direction not in directions:
            selected[candidate.order] = candidate
            directions.add(direction)
        for index, amount in enumerate(candidate.totals):
            low, high = extremes.get(index, (candidate, candidate))
            extremes[index] = (candidate if amount < low.totals[index] else low,
                               candidate if amount > high.totals[index] else high)
    for low, high in extremes.values():
        selected[low.order], selected[high.order] = low, high
    if is_everyday is not None:
        everyday = [candidate for candidate in ordered if is_everyday(candidate)]
        for candidate in everyday[:limit]:
            selected[candidate.order] = candidate
        ev_directions = set()
        for candidate in everyday:
            direction = tuple(amount >= target for amount, target in zip(candidate.totals, targets))
            if direction not in ev_directions:
                selected[candidate.order] = candidate
                ev_directions.add(direction)
    if keep_low_protein:
        low_prot = sorted(ordered, key=lambda c: (c.totals[1], _rank(c, targets)))
        for candidate in low_prot[:max(4, limit // 2)]:
            selected[candidate.order] = candidate
    if protein_diversity:
        seen_proteins = set()
        ordered_for_prot = (
            [c for c in ordered if is_everyday(c)] + [c for c in ordered if not is_everyday(c)]
            if is_everyday is not None else ordered
        )
        for candidate in ordered_for_prot:
            prot_id = next((food["id"] for food, _g in candidate.choices if food.get("role") == "protein"), None)
            if prot_id is not None and prot_id not in seen_proteins:
                selected[candidate.order] = candidate
                seen_proteins.add(prot_id)
                if len(seen_proteins) >= 6:
                    break
    return sorted(selected.values(), key=lambda candidate: _rank(candidate, targets))


def _practical_foods(foods, nutrient_keys, *, meal_amount_limits=False):
    practical = {}
    for order, food in enumerate(foods):
        nutrients = [food["nutrients"].get(key) for key in nutrient_keys]
        if (any(amount is None or not np.isfinite(amount) or amount < 0 for amount in nutrients)
                or not any(nutrients)):
            continue
        effective = food
        if meal_amount_limits:
            cap = meal_amount_limit_grams(food)
            if cap is not None:
                bounded = portion_bounds_with_cap(food, cap)
                if bounded is None:
                    continue
                effective = {**food, "min_grams": bounded[0], "max_grams": bounded[1]}
        grid = portion_grid(effective)
        if grid is not None:
            lower, upper, step = grid
            midpoint = sum(portion_limits(effective)) / 2
            if effective.get("_optional_zero"):
                lower = 0.0
                midpoint = upper / 2
            key = (tuple(nutrients), (lower, upper, step), midpoint)
            practical.setdefault(key, PortionFood(effective, order, tuple(amount / 100 for amount in nutrients),
                                                   lower, upper, step, midpoint))
    return list(practical.values())


def _food_fit(option, targets, nutrient):
    vector = np.asarray(option.nutrients)
    grams = np.clip(targets[nutrient] / max(vector[nutrient], 1e-9), option.lower, option.upper)
    relative = (vector * grams - targets) / np.maximum(targets, 1)
    # Other roles can fill a deficit, but cannot undo this food's excess.
    return relative[nutrient] ** 2 + sum(np.maximum(relative, 0) ** 2), option.order


def _select_foods(options, targets, nutrient, *, keep_low_protein=False):
    if len(options) <= FOODS_PER_ROLE:
        return options
    ranked = sorted(options, key=lambda option: _food_fit(option, targets, nutrient))
    selected = {option.order: option for option in ranked[:FOODS_PER_ROLE - 2]}
    # Lean/rich alternatives let another meal compensate for an off-target slot.
    def fat_density(option):
        return option.nutrients[3] / max(option.nutrients[0], 1e-9)

    for option in (min(options, key=lambda option: (fat_density(option), option.order)),
                   min(options, key=lambda option: (-fat_density(option), option.order))):
        selected[option.order] = option
    if keep_low_protein:
        # Keep the lowest-protein-at-min-portion and lowest-protein-per-kcal options.
        low_min = min(options, key=lambda o: (o.nutrients[1] * o.lower, o.order))
        low_density = min(options, key=lambda o: (o.nutrients[1] / max(o.nutrients[0], 1e-9), o.order))
        selected[low_min.order] = low_min
        selected[low_density.order] = low_density
    for option in ranked:
        if len(selected) >= FOODS_PER_ROLE:
            break
        selected[option.order] = option
    return sorted(selected.values(), key=lambda option: option.order)


def _continuous_portions(tuples, targets):
    vectors = np.asarray([[option.nutrients for option in item] for item in tuples])
    lower = np.asarray([[option.lower for option in item] for item in tuples])
    upper = np.asarray([[option.upper for option in item] for item in tuples])
    return vectors, fitted_portions(vectors, lower, upper, targets)


def fitted_portions(vectors, lower, upper, targets):
    """Continuous grams per part that fit ``targets`` best inside the bounds."""
    n_parts = vectors.shape[1]
    grams = (lower + upper) / 2
    scaled = vectors / (np.maximum(targets, 1) * TOLERANCES)
    residual = targets / (np.maximum(targets, 1) * TOLERANCES) - (scaled * grams[:, :, None]).sum(axis=1)
    for _ in range(PORTION_SWEEPS):
        for role in range(n_parts):
            column = scaled[:, role]
            adjustment = (residual * column).sum(axis=1) / np.maximum((column ** 2).sum(axis=1), 1e-12)
            updated = np.clip(grams[:, role] + adjustment, lower[:, role], upper[:, role])
            residual -= column * (updated - grams[:, role])[:, None]
            grams[:, role] = updated
    return grams


def _nearby_amounts(option, optimum):
    # Fixed intervals collapse to one amount; off-grid bounds stay unavailable.
    # Two steps on each side keep the ±2% day calorie band reachable: a single
    # 25 g (or 5 g oil) step moves a slot by more than that band, so one-step
    # neighborhoods can leave every retained meal just outside it.
    lower, upper, step = option.lower, option.upper, option.step
    nearest = floor(float(optimum) / step + .5)
    return sorted({round(min(upper, max(lower, index * step)), 6)
                   for index in range(nearest - 2, nearest + 3)})


def _duplicate_meal_caps(item):
    if len(item) <= 1:
        return {}
    by_id = {}
    for idx, option in enumerate(item):
        by_id.setdefault(str(option.food["id"]), []).append(idx)
    caps = {}
    for fid, idxs in by_id.items():
        if len(idxs) > 1:
            cap = meal_amount_limit_grams(fid)
            if cap is not None:
                caps[fid] = (idxs, float(cap))
    return caps


def _portion_neighborhood(item, optimum, *, keep_low_protein=False, meal_amount_limits=False):
    dup_caps = _duplicate_meal_caps(item) if meal_amount_limits else {}
    eff_optimum = optimum
    if dup_caps:
        eff_optimum = np.array(optimum, dtype=float, copy=True)
        for idxs, cap in dup_caps.values():
            total = sum(float(eff_optimum[i]) for i in idxs)
            if total > cap and total > 0:
                scale = cap / total
                for i in idxs:
                    eff_optimum[i] *= scale
    nearby = [_nearby_amounts(option, grams) for option, grams in zip(item, eff_optimum)]
    portions = set(product(*nearby))
    snapped = tuple(min(amounts, key=lambda amount: (abs(amount - grams), amount))
                    for amounts, grams in zip(nearby, eff_optimum))
    # Endpoints preserve nutrient extremes without enumerating each portion step.
    for role, option in enumerate(item):
        for endpoint in (option.lower, option.upper):
            portions.add(snapped[:role] + (endpoint,) + snapped[role + 1:])
    portions.update((tuple(option.lower for option in item), tuple(option.upper for option in item)))
    if keep_low_protein:
        # Under a protein ceiling, also explore minimum protein with high-calorie non-protein parts.
        low_prot_high_cal = tuple(
            option.lower if option.food.get("role") == "protein" else option.upper
            for option in item
        )
        low_prot_mid_cal = tuple(
            option.lower if option.food.get("role") == "protein" else snapped[idx]
            for idx, option in enumerate(item)
        )
        portions.add(low_prot_high_cal)
        portions.add(low_prot_mid_cal)
    if dup_caps:
        portions = {
            combo for combo in portions
            if all(sum(combo[i] for i in idxs) <= cap + 1e-6 for idxs, cap in dup_caps.values())
        }
    return sorted(portions)


def _portion_arrays(tuples, targets, *, keep_low_protein=False, max_tuples=None, meal_amount_limits=False):
    vectors, optima = _continuous_portions(tuples, targets)
    if max_tuples is not None and len(tuples) > max_tuples:
        opt_totals = (vectors * optima[:, :, None]).sum(axis=1)
        relative = np.abs(opt_totals - targets) / np.maximum(targets, 1)
        gaps = np.maximum(relative - TOLERANCES - 1e-9, 0)
        ranked = np.lexsort((np.arange(len(tuples)), (relative ** 2).sum(axis=1), (gaps ** 2).sum(axis=1)))
        chosen = set(ranked[:max_tuples].tolist())
        if keep_low_protein:
            low_prot = np.lexsort(((gaps ** 2).sum(axis=1), opt_totals[:, 1]))
            chosen.update(low_prot[:max(4, max_tuples // 2)].tolist())
        keep = sorted(chosen)
        tuples = [tuples[i] for i in keep]
        vectors = vectors[keep]
        optima = optima[keep]
    amounts, totals, normalities, tuple_indices = [], [], [], []
    for index, (item, vector, optimum) in enumerate(zip(tuples, vectors, optima)):
        neighborhood = _portion_neighborhood(
            item, optimum, keep_low_protein=keep_low_protein, meal_amount_limits=meal_amount_limits,
        )
        if not neighborhood:
            continue
        portions = np.asarray(neighborhood)
        midpoints = np.asarray([option.midpoint for option in item])
        amounts.extend(portions)
        totals.extend(portions @ vector)
        normalities.extend((((portions - midpoints) / midpoints) ** 2).sum(axis=1))
        tuple_indices.extend([index] * len(portions))
    return tuples, np.asarray(amounts), np.asarray(totals), np.asarray(normalities), tuple_indices


def _retained_indices(totals, normalities, targets, limit=MEAL_CANDIDATES, *, keep_low_protein=False):
    normal_order = np.lexsort((np.arange(len(totals)), normalities))
    _, distinct = np.unique(np.round(totals[normal_order], 8), axis=0, return_index=True)
    indices = normal_order[distinct]
    relative = np.abs(totals[indices] - targets) / np.maximum(targets, 1)
    gaps = np.maximum(relative - TOLERANCES - 1e-9, 0)
    ranked = indices[np.lexsort((indices, normalities[indices], (relative ** 2).sum(axis=1), (gaps ** 2).sum(axis=1)))]
    selected = set(ranked[:limit].tolist())
    directions = ((totals >= targets) * (1 << np.arange(4))).sum(axis=1)
    for direction in np.unique(directions[ranked]):
        selected.add(int(ranked[directions[ranked] == direction][0]))
    selected.update(indices[np.argmin(totals[indices], axis=0)].tolist())
    selected.update(indices[np.argmax(totals[indices], axis=0)].tolist())
    if keep_low_protein:
        low_prot_order = indices[np.lexsort((normalities[indices], (gaps ** 2).sum(axis=1), totals[indices, 1]))]
        selected.update(low_prot_order[:max(4, limit // 2)].tolist())
    return sorted(selected)


def _meal_candidates(
    tuples, targets, limit=MEAL_CANDIDATES, *, keep_low_protein=False, order_prefix=(),
    max_tuples=None, meal_amount_limits=False,
):
    tuples, portions, totals, normalities, tuple_indices = _portion_arrays(
        tuples, targets, keep_low_protein=keep_low_protein, max_tuples=max_tuples,
        meal_amount_limits=meal_amount_limits,
    )
    if len(portions) == 0:
        return []
    candidates = []
    for index in _retained_indices(totals, normalities, targets, limit=limit, keep_low_protein=keep_low_protein):
        item, grams = tuples[tuple_indices[index]], portions[index]
        order = (*order_prefix, tuple(option.order for option in item), tuple(float(amount) for amount in grams))
        choices = tuple(
            (option.food, float(amount))
            for option, amount in zip(item, grams)
            if amount > 0
        )
        candidates.append(Candidate(tuple(float(amount) for amount in totals[index]), float(normalities[index]),
                                    order, choices))
    return _shortlist(candidates, targets, limit, keep_low_protein=keep_low_protein)


def meal_candidates(
    choices,
    targets,
    nutrient_keys,
    *,
    part_nutrients=None,
    limit=MEAL_CANDIDATES,
    keep_low_protein=False,
    order_prefix=(),
    max_tuples=None,
    meal_amount_limits=False,
):
    targets = np.asarray(targets)
    nutrients = part_nutrients if part_nutrients is not None else (1, 2, 3)
    options = [
        _select_foods(
            _practical_foods(foods, nutrient_keys, meal_amount_limits=meal_amount_limits),
            targets,
            nutrient,
            keep_low_protein=keep_low_protein,
        )
        for foods, nutrient in zip(choices, nutrients)
    ]
    if not all(options):
        return []
    return _meal_candidates(
        list(product(*options)),
        targets,
        limit=limit,
        keep_low_protein=keep_low_protein,
        order_prefix=order_prefix,
        max_tuples=max_tuples,
        meal_amount_limits=meal_amount_limits,
    )


def _shortlist_by_limited_food(states, targets, limited_food, **options):
    """The closest partial days for each amount of limited food they use.

    Without this, the closest partial days can all use up a limit (4 whole
    eggs), and no meal that needs it can join any more (#1225).
    """
    groups = {}
    for state in states:
        used = tuple(sum(column) for column in zip(*(limited_food(meal) for meal in state.choices)))
        groups.setdefault(used, []).append(state)
    return [
        state for used in sorted(groups)
        for state in _shortlist(groups[used], targets, LIMIT_GROUP_BEAM, **options)
    ]


def choose_day(
    candidates,
    targets,
    shares,
    counted=None,
    limit=None,
    *,
    state_allowed=None,
    protein_ceiling=None,
    tie_penalty=None,
    is_everyday=None,
    limited_food=None,
):
    """Best day under the beam.

    Legacy mode (``state_allowed is None and protein_ceiling is None``): with
    ``counted`` and ``limit``, at most ``limit`` meals of the day may be
    counted (organ meats, core/meal_limits.py); when no day can keep the limit,
    the best day without it is used.

    Constrained mode (``state_allowed`` or ``protein_ceiling`` set): hard
    constraints are never broken as a fallback. Returns ``(candidate, None)``
    when a valid day exists, or ``(None, reason)`` where ``reason`` is
    ``"protein_limit"`` or ``"limits"``. ``limited_food`` (one meal's amounts
    of the foods with a day limit) makes the wider, slower search that keeps
    room under those limits (#1225).
    """
    if state_allowed is None and protein_ceiling is None:
        return _closest_day(candidates, targets, shares, counted, limit)

    def _final_rank(candidate):
        gap, rel_sq = fit_error(candidate.totals, targets)
        penalty = tie_penalty(candidate) if (gap == 0.0 and tie_penalty is not None) else ()
        return (gap, penalty, rel_sq, candidate.normality, candidate.order)

    shortlist = (
        partial(_shortlist, limit=DAY_BEAM) if limited_food is None
        else partial(_shortlist_by_limited_food, limited_food=limited_food)
    )
    states, reason = _days_within_limits(
        candidates, shares, state_allowed, protein_ceiling,
        partial(shortlist, keep_low_protein=protein_ceiling is not None, is_everyday=is_everyday),
    )
    if states is None:
        return None, reason
    if limited_food is not None:
        return min(states, key=lambda state: (wide_fit_error(state.totals, targets), _final_rank(state))), None
    return min(states, key=_final_rank), None


def _joined_days(states, meals):
    return [Candidate(tuple(a + b for a, b in zip(state.totals, meal.totals)),
                      state.normality + meal.normality, state.order + (meal.order,), state.choices + (meal,))
            for state in states for meal in meals]


def _closest_day(candidates, targets, shares, counted, limit):
    states = [Candidate((0.,) * 4, 0., (), ())]
    consumed_targets = [0.] * 4
    for meals, share in zip(candidates, shares):
        consumed_targets = [amount + target for amount, target in zip(consumed_targets, share)]
        combined = _joined_days(states, meals)
        if counted is not None and limit is not None:
            kept = [state for state in combined if sum(1 for meal in state.choices if counted(meal)) <= limit]
            combined = kept or combined
        states = _shortlist(combined, consumed_targets, DAY_BEAM)
    return min(states, key=lambda candidate: _rank(candidate, targets))


def _days_within_limits(candidates, shares, state_allowed, protein_ceiling, shortlist):
    """``(days, None)``, or ``(None, reason)``. The hard limits are never broken as a fallback."""
    states = [Candidate((0.,) * 4, 0., (), ())]
    consumed_targets = [0.] * 4
    last_index = len(candidates) - 1
    for step, (meals, share) in enumerate(zip(candidates, shares)):
        consumed_targets = [amount + target for amount, target in zip(consumed_targets, share)]
        states = _joined_days(states, meals)
        if state_allowed is not None:
            states = [state for state in states if state_allowed(state)]
            if not states:
                return None, "limits"
        if protein_ceiling is not None:
            states = [state for state in states if state.totals[1] <= protein_ceiling + 1e-6]
            if not states:
                return None, "protein_limit"
        if step != last_index:
            states = shortlist(states, consumed_targets)
    return states, None
