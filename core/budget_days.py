"""Days that use a weekly food budget instead of being as cheap as possible (#1245).

One search lists fitting days over the whole range of costs. ``split_week`` then
picks a training day and a rest day together: what one leaves over goes to the other.
"""

from dataclasses import dataclass

import numpy as np

from core.cheapest_meals import UNPRICED_COST, _errors, _limit_columns, _lowest, limit_caps
from core.meal_search import Candidate

#: A plan should end at most this far under the weekly budget (Thomas, 2026-12-25).
BUDGET_WINDOW_EGP = 20.0
_COST_BANDS = 16
_STATES_PER_BAND = 12
_COST_STEP = 0.5
_DAYS_PER_STEP = 2


@dataclass(frozen=True)
class PricedDay:
    """A fitting day; ``lunch`` and ``dinner`` say which of them has animal protein."""

    cost: float
    lunch: bool
    dinner: bool
    #: Lower is better: variety first, then the closer fit.
    quality: float
    day: Candidate

    @property
    def summary(self):
        return [self.cost, int(self.lunch), int(self.dinner), self.quality]


def day_cost(day, prices):
    """The day's cost as the plan cost counts it; foods without a price add nothing."""
    return round(sum(
        round(float(prices.get(str(food["id"])) or 0.0) * grams, 2) for meal in day.choices for food, grams in meal.choices
    ), 2)


def _spread(totals, costs, kinds, consumed):
    """The best-fitting partial days in every cost band, for each kind."""
    _gaps, errors = _errors(totals, consumed)
    kept = []
    for kind in np.unique(kinds):
        rows = np.flatnonzero(kinds == kind)
        edges = np.linspace(costs[rows].min(), costs[rows].max(), _COST_BANDS + 1)[1:-1]
        bands = np.searchsorted(edges, costs[rows])
        for band in np.unique(bands):
            here = rows[bands == band]
            kept.append(here[_lowest(errors[here][None], _STATES_PER_BAND)[0]])
    return np.sort(np.concatenate(kept))


def _fitting_days(slot_meals, slots, targets, shares, caps, most_gap, *, animal_slots, protein_ceiling, require_animal):
    """``(day, kind, error)`` of the closest fits at every cost step, from one set of meal sizes."""
    totals, used, costs = np.zeros((1, 4)), np.zeros((1, 4)), np.zeros(1)
    kinds, paths = np.zeros(1, dtype=int), np.zeros((1, 0), dtype=np.int32)
    consumed = np.zeros(4)
    for step, (slot, meals, share) in enumerate(zip(slots, slot_meals, shares)):
        consumed = consumed + np.asarray(share, dtype=float)
        # Lunch and dinner count one by one, any other animal meal only for the one-meal rule.
        flag = {"lunch": 4, "dinner": 2}.get(slot, 1) if slot in animal_slots else 0
        left = np.repeat(np.arange(len(costs)), len(meals))
        right = np.tile(np.arange(len(meals)), len(costs))
        next_used = used[left] + np.asarray([_limit_columns(item.meal) for item in meals])[right]
        next_totals = totals[left] + np.asarray([item.meal.totals for item in meals])[right]
        allowed = (next_used <= caps).all(axis=1)
        if protein_ceiling is not None:
            allowed &= next_totals[:, 1] <= protein_ceiling + 1e-6
        left, right = left[allowed], right[allowed]
        if len(left) == 0:
            return []
        totals, used = next_totals[allowed], next_used[allowed]
        costs = costs[left] + np.asarray([item.cost for item in meals])[right]
        kinds = kinds[left] | flag * np.asarray([item.keeps_animal for item in meals], dtype=int)[right]
        if step < len(slot_meals) - 1:
            keep = _spread(totals, costs, kinds, consumed)
            left, right = left[keep], right[keep]
            totals, used, costs, kinds = totals[keep], used[keep], costs[keep], kinds[keep]
        paths = np.column_stack((paths[left], right))

    gaps, errors = _errors(totals, targets)
    rows = np.flatnonzero((gaps <= most_gap + 1e-12) & ((kinds > 0) | (not require_animal)))
    if len(rows) == 0:
        return []
    group = (costs[rows] / _COST_STEP).astype(int) * 8 + kinds[rows]
    order = np.lexsort((errors[rows], group))
    rows, group = rows[order], group[order]
    starts = np.flatnonzero(np.r_[True, group[1:] != group[:-1]])
    rank = np.arange(len(rows)) - np.repeat(starts, np.diff(np.r_[starts, len(rows)]))
    found = []
    for row in rows[rank < _DAYS_PER_STEP].tolist():
        chosen = tuple(slot_meals[step][meal].meal for step, meal in enumerate(paths[row]))
        found.append((Candidate(
            tuple(float(amount) for amount in totals[row]), sum(meal.normality for meal in chosen),
            tuple(meal.order for meal in chosen), chosen,
        ), int(kinds[row]), float(errors[row])))
    return found


def priced_days(meals_by_size, slots, targets, limits, prices, *, cheapest, animal_slots,
                has_animal, quality, protein_ceiling=None, require_animal=False):
    """Fitting days of every cost, cheapest first, always with the ``cheapest`` day itself.

    Every day fits the targets at least as well as ``cheapest`` and keeps the same
    limits. ``meals_by_size`` holds ``(meals per slot, targets per slot)`` for each
    way to divide the day. ``animal_slots`` are the meals the animal protein rule is
    about, and ``has_animal(slot, foods)`` tests one of them.
    """
    targets = np.asarray(targets, dtype=float)

    gaps, errors = _errors(np.asarray([cheapest.totals]), targets)
    found = []
    for slot_meals, shares in meals_by_size:
        # An unknown price cannot be counted against a budget.
        slot_meals = [[item for item in meals if item.cost < UNPRICED_COST] for meals in slot_meals]
        if all(slot_meals):
            found += _fitting_days(
                slot_meals, slots, targets, shares, limit_caps(limits), float(gaps[0]),
                animal_slots=animal_slots, protein_ceiling=protein_ceiling, require_animal=require_animal,
            )
    flags = [
        slot in animal_slots and has_animal(slot, [food for food, _grams in meal.choices])
        for slot, meal in zip(slots, cheapest.choices)
    ]
    lowest = PricedDay(
        day_cost(cheapest, prices), any(flag for slot, flag in zip(slots, flags) if slot == "lunch"),
        any(flag for slot, flag in zip(slots, flags) if slot == "dinner"),
        quality(cheapest) + float(errors[0]), cheapest,
    )
    best = {}
    for day, kind, error in found:
        score = quality(day) + error
        entry = PricedDay(day_cost(day, prices), bool(kind & 4), bool(kind & 2), score, day)
        if entry.cost <= lowest.cost:
            continue
        step = int(entry.cost / _COST_STEP), entry.lunch, entry.dinner
        if step not in best or score < best[step].quality:
            best[step] = entry
    return [lowest, *sorted(best.values(), key=lambda entry: (entry.cost, *_rank(entry)))]


def _rank(entry):
    return -entry.lunch, -entry.dinner, entry.quality


def pick_day(days, amount):
    """The listed day that costs ``amount``, else the best one below it, else the cheapest."""
    affordable = [entry for entry in days if entry.cost <= amount + 0.005]
    if not affordable:
        return days[0]
    exact = [entry for entry in affordable if entry.cost >= amount - 0.005]
    if exact:
        return min(exact, key=_rank)
    return min(affordable, key=lambda entry: (-entry.lunch, -entry.dinner, -entry.cost, entry.quality))


def split_week(days, counts, weekly_budget):
    """What each day type may cost, from its ``PricedDay.summary`` rows and its days a week.

    In order: at or under the budget, within ``BUDGET_WINDOW_EGP`` of it, animal
    protein at more lunches, then at more dinners, then variety, less money left
    over and fit. A budget below the cheapest week gives that week.
    """
    names = list(days)
    rows = [np.asarray(days[name], dtype=float) for name in names] + [np.zeros((1, 4))] * (2 - len(names))
    first, second = rows[0][:, None], rows[1][None, :]
    weights = [counts[name] for name in names] + [0] * (2 - len(names))
    cost, lunches, dinners, quality = (
        weights[0] * first[..., column] + weights[1] * second[..., column] for column in range(4)
    )
    cost = np.round(cost, 2)
    affordable = cost <= weekly_budget + 0.005
    if not affordable.any():
        chosen = np.unravel_index(np.argmin(cost), cost.shape)
    else:
        close = affordable & (cost >= weekly_budget - BUDGET_WINDOW_EGP)
        # Nothing ends close to the budget: then money left over counts after animal protein.
        left_over = weekly_budget - cost
        rest = quality + left_over / BUDGET_WINDOW_EGP if close.any() else left_over
        rows_, columns = np.nonzero(close if close.any() else affordable)
        order = np.lexsort((rest[rows_, columns], -dinners[rows_, columns], -lunches[rows_, columns]))[0]
        chosen = rows_[order], columns[order]
    return {name: float(rows[index][chosen[index]][0]) for index, name in enumerate(names)}
