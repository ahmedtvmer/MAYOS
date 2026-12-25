"""Our own sums for made-up Players: food cost, totals, cheaper swaps, training records.

These never call the code that writes the replies. Only the shared meal rules in
``core/`` are reused, to know which swaps are allowed at all.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from tests.player_check.rules import MealFood

#: A swap keeps the calories and macros when no day total moves more than this.
SAME_TOTALS = 0.02
_MAIN_SLOTS = ("lunch", "dinner")


def fits_part(food_role: str, slot: str, role: str) -> bool:
    """``breakfast_protein`` fits breakfast, ``main_protein`` lunch and dinner, ``protein`` any."""
    if food_role == role:
        return True
    family = "breakfast" if slot == "breakfast" else "main" if slot in _MAIN_SLOTS else "snack"
    return food_role == f"{family}_{role}"


def day_weights(training_days: int) -> dict[str, int]:
    return {"training_day": training_days, "rest_day": 7 - training_days}


def weekly_cost(plan: Iterable[MealFood], foods, training_days: int) -> float | None:
    """EGP a week for the priced foods, or None when nothing in the plan has a price."""
    plan = list(plan)
    if not any(foods[item.food_id].price is not None for item in plan):
        return None
    weights = day_weights(training_days)
    return sum(
        weights[item.day_type] * item.grams / 1000 * foods[item.food_id].price
        for item in plan if foods[item.food_id].price is not None
    )


def day_totals(plan: Iterable[MealFood], foods) -> dict[str, tuple[float, float]]:
    totals: dict[str, list[float]] = {}
    for item in plan:
        day = totals.setdefault(item.day_type, [0.0, 0.0])
        day[0] += item.grams / 100 * foods[item.food_id].kcal
        day[1] += item.grams / 100 * foods[item.food_id].protein
    return {day_type: (kcal, protein) for day_type, (kcal, protein) in totals.items()}


def cheaper_swaps(plan: Sequence[MealFood], foods, training_days: int) -> tuple[float, str]:
    """EGP a week saved by the plainest swaps: same calories, same macros, lower price.

    It looks for less than the app does, one food for one food, so anything it
    finds really exists.
    """
    from core.meal_combinations import load_meal_combinations, meal_matches_combination
    from core.meal_limits import is_organ_meat, is_red_meat

    rules = load_meal_combinations()
    weights = day_weights(training_days)
    saved, best, example = 0.0, 0.0, ""
    for item in plan:
        now = foods[item.food_id]
        if now.price is None or not now.kcal or not item.role:
            continue
        day = [other for other in plan if other.day_type == item.day_type]
        meal = [other for other in day if other.slot == item.slot]
        now_fits = meal_matches_combination(rules, item.slot, _meal_rows(meal))
        options = []
        for food in foods.values():
            if food.id == now.id or food.price is None or not food.kcal or food.allergens:
                continue
            if is_organ_meat({"id": food.id}) or is_red_meat({"id": food.id}):
                continue  # these have weekly limits; leave them out rather than guess
            if not fits_part(food.role, item.slot, item.role):
                continue
            grams = item.grams * now.kcal / food.kcal
            if not _keeps_macros(day, foods, item, now, food, grams):
                continue
            swapped = [
                {"id": food.id, "role": item.role} if other is item else row
                for other, row in zip(meal, _meal_rows(meal))
            ]
            if now_fits and not meal_matches_combination(rules, item.slot, swapped):
                continue
            weekly = weights[item.day_type] * (item.grams * now.price - grams * food.price) / 1000
            options.append((weekly, food))
        if options:
            weekly, food = max(options, key=lambda option: option[0])
            if weekly > 0:
                saved += weekly
            if weekly > best:
                best, example = weekly, f"{food.name} instead of {now.name}"
    return saved, example


def _meal_rows(meal: Iterable[MealFood]) -> list[dict[str, str]]:
    return [{"id": item.food_id, "role": item.role} for item in meal]


def _keeps_macros(day, foods, item, now, food, grams) -> bool:
    for macro in ("protein", "carbs", "fat"):
        total = sum(other.grams / 100 * getattr(foods[other.food_id], macro) for other in day)
        moved = grams / 100 * getattr(food, macro) - item.grams / 100 * getattr(now, macro)
        if abs(moved) > SAME_TOTALS * total + 1e-6:
            return False
    return True


def broken_meal_rules(
    before: Sequence[MealFood], after: Sequence[MealFood], training_days: int,
) -> list[str]:
    """Approved meals and weekly limits a change the app suggested itself made worse."""
    from core.meal_combinations import load_meal_combinations, meal_matches_combination
    from service.meal_rules import excess_increased, limit_excess

    rules = load_meal_combinations()
    problems = []
    for key in sorted({(item.day_type, item.slot) for item in after}):
        rows = [
            _meal_rows(item for item in plan if (item.day_type, item.slot) == key)
            for plan in (before, after)
        ]
        if meal_matches_combination(rules, key[1], rows[0]) and not meal_matches_combination(
            rules, key[1], rows[1]
        ):
            problems.append(f"made {key[1]} a meal that is not on the approved list")
    weights = day_weights(training_days)
    worse = excess_increased(
        limit_excess(_variants(before), weights), limit_excess(_variants(after), weights),
    )
    if worse:
        problems.append(f"goes over the food limits: {', '.join(worse)}")
    return problems


def _variants(plan: Iterable[MealFood]) -> dict[str, dict]:
    days: dict[str, dict[str, list[dict]]] = {}
    for item in plan:
        days.setdefault(item.day_type, {}).setdefault(item.slot, []).append(
            {"id": item.food_id, "role": item.role, "grams": item.grams}
        )
    return {
        day_type: {
            "status": "ready",
            "meals": [{"slot": slot, "foods": foods} for slot, foods in meals.items()],
        }
        for day_type, meals in days.items()
    }


def records(
    workouts: Sequence[Sequence[tuple[float, int, float]]],
) -> tuple[dict[int, float], float | None]:
    """Best weight per rep count and best estimated max that count as records.

    The first workout of an exercise only sets the starting point (ADR 042).
    """
    by_reps: dict[int, float] = {}
    estimated = None
    for index, sets in enumerate(workouts):
        earlier = [item for workout in workouts[:index] for item in workout]
        if not earlier or not sets:
            continue
        for reps in {item[1] for item in sets}:
            best = max(weight for weight, set_reps, _rpe in sets if set_reps == reps)
            if best > max((weight for weight, set_reps, _rpe in earlier if set_reps == reps), default=0):
                by_reps[reps] = best
        if best_estimated_max(sets) > best_estimated_max(earlier):
            estimated = best_estimated_max(sets)
    return by_reps, estimated


def best_estimated_max(sets: Iterable[tuple[float, int, float]]) -> float:
    """Epley with reps in reserve: weight × (1 + (reps + 10 − RPE) / 30)."""
    return max(weight * (1 + (reps + 10 - rpe) / 30) for weight, reps, rpe in sets)
