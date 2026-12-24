"""Shared meal-combination and weekly-limit checks for swaps and budget plans (#1159)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any

from core.food_swap import swap_meal
from core.meal_combinations import (
    RELAXED_ANIMAL_MODE,
    animal_protein_slot_mode,
    before_training_exclusions_apply,
    day_has_animal_meal,
    one_meal_slot_modes,
    suggestion_fits_meal,
    swap_breaks_animal_rule as _swap_breaks_animal_rule,
)
from core.meal_setup import ADDED_SNACK_SLOT, training_meal_window
from core.meal_limits import (
    MAX_CANNED_TUNA_DAYS_PER_WEEK,
    MAX_OILY_FISH_PORTIONS_FEMALE,
    MAX_OILY_FISH_PORTIONS_MALE,
    MAX_ORGAN_MEAT_DAYS_PER_WEEK,
    MAX_ORGAN_MEAT_MEALS_PER_DAY,
    MAX_RED_MEAT_GRAMS_PER_WEEK,
    MAX_WHOLE_EGGS_PER_DAY,
    MAX_WHOLE_EGGS_PER_DAY_LOWER,
    OILY_FISH_PORTION_G,
    WHOLE_EGG_GRAMS,
    is_canned_tuna,
    is_liver,
    is_oily_fish,
    is_organ_meat,
    is_red_meat,
    is_whole_egg,
)
from database.ledger.nutrition_meals import (
    active_meal_rules,
    animal_protein_meals_enabled,
    before_training_meals_enabled,
    reviewed_staples,
)

PER_DAY_LIMIT_KEYS = ("organ_meat_meals", "whole_eggs")
ALL_LIMIT_KEYS = (
    "organ_meat_days",
    "organ_meat_meals",
    "red_meat",
    "oily_fish",
    "canned_tuna",
    "whole_eggs",
)
_ARABIC_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


def _to_arabic_digits(value: int) -> str:
    return str(int(value)).translate(_ARABIC_DIGITS)


def rules_for(ledger: Any, staples: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """Return active meal rules for ``ledger``/``staples``, or ``None`` when inactive."""
    if staples is None:
        staples = reviewed_staples(ledger)
    return active_meal_rules(staples)


def before_training_kind_for(
    setup: Mapping[str, Any] | None,
    day_type: str | None,
    slot: str,
    *,
    enabled: bool | None = None,
    ledger: Any = None,
    staples: list[dict[str, Any]] | None = None,
    rules: dict[str, Any] | None = None,
    animal_mode: str | None = None,
) -> str | None:
    """Return the before-training kind for ``(setup, day_type, slot)``, or None (#1176, #1191)."""
    if not setup or not day_type:
        return None
    if enabled is False:
        return None
    if enabled is None and not before_training_meals_enabled():
        return None
    # With 3 meals the afternoon snack exists only when it was added before
    # evening training; the flag changes nothing for 4 or 5 meals.
    window = training_meal_window(setup, day_type, training_snack=slot == ADDED_SNACK_SLOT)
    if window.before_slot != slot or window.before_kind is None:
        return None
    if staples is not None or ledger is not None:
        eff_staples = staples if staples is not None else reviewed_staples(ledger)
        eff_rules = rules if rules is not None else (active_meal_rules(eff_staples) if eff_staples else None)
        if eff_rules is not None:
            eff_animal_mode = (
                animal_mode
                if animal_mode is not None
                else animal_protein_mode_for(
                    ledger, slot, setup=setup, staples=eff_staples, rules=eff_rules,
                )
            )
            if not before_training_exclusions_apply(
                eff_rules,
                slot,
                window.before_kind,
                eff_staples,
                setup.get("restrictions"),
                animal_mode=eff_animal_mode,
                allow_vegetarian_only=vegetarian_combos_allowed(setup),
            ):
                return None
    return window.before_kind


def vegetarian_combos_allowed(
    setup: Mapping[str, Any] | None,
    *,
    enabled: bool | None = None,
) -> bool:
    """Return whether vegetarian-only combinations may be suggested for ``setup`` (#1176, #1191)."""
    if not setup:
        return False
    if enabled is False:
        return False
    if enabled is None and not (before_training_meals_enabled() or animal_protein_meals_enabled()):
        return False
    return bool((setup.get("restrictions") or {}).get("vegetarian"))


def animal_protein_mode_for(
    ledger: Any,
    slot: str,
    *,
    setup: Mapping[str, Any] | None = None,
    restrictions: Mapping[str, Any] | None = None,
    staples: list[dict[str, Any]] | None = None,
    rules: dict[str, Any] | None = None,
    enabled: bool | None = None,
) -> str:
    """Return the animal-protein rule mode for ``(ledger, slot)``, including fallback (#1191)."""
    if enabled is False:
        return "off"
    if enabled is None and not animal_protein_meals_enabled():
        return "off"
    if staples is None:
        staples = reviewed_staples(ledger) if ledger is not None else []
    if rules is None:
        rules = active_meal_rules(staples) if staples else None
    if rules is None:
        return "off"
    if restrictions is None:
        if setup is None and ledger is not None and hasattr(ledger, "get_meal_setup"):
            setup = ledger.get_meal_setup()
        restrictions = (setup or {}).get("restrictions") or {}
    return animal_protein_slot_mode(
        rules, slot, staples, restrictions, enabled=True,
    )


def variant_animal_modes(
    ledger: Any,
    variant: Mapping[str, Any],
    *,
    setup: Mapping[str, Any] | None = None,
    restrictions: Mapping[str, Any] | None = None,
    staples: list[dict[str, Any]] | None = None,
    rules: dict[str, Any] | None = None,
    hold_first: bool = False,
) -> dict[str, str]:
    """The animal-protein mode of every meal in one saved day, under the rule it was built with.

    A day built with the one-meal rule (#1192) binds only its last meal with
    animal protein; ``hold_first`` binds the first one even when there are more.
    """
    meals = list(variant.get("meals") or ())
    if variant.get("animal_protein_relaxed"):
        return {meal["slot"]: "off" for meal in meals}
    modes = {
        meal["slot"]: animal_protein_mode_for(
            ledger, meal["slot"], setup=setup, restrictions=restrictions, staples=staples, rules=rules,
        )
        for meal in meals
    }
    if variant.get("one_animal_meal") and rules is not None:
        return one_meal_slot_modes(rules, meals, modes, hold_first=hold_first)
    return modes


def lost_the_animal_meal(
    ledger: Any,
    variant: Mapping[str, Any],
    *,
    setup: Mapping[str, Any] | None = None,
    staples: list[dict[str, Any]] | None = None,
    rules: dict[str, Any] | None = None,
) -> bool:
    """True when a day built with the one-meal rule has no animal protein meal left (#1192)."""
    if rules is None or not variant.get("one_animal_meal") or variant.get("animal_protein_relaxed"):
        return False
    meals = list(variant.get("meals") or ())
    modes = {
        meal["slot"]: animal_protein_mode_for(
            ledger, meal["slot"], setup=setup, staples=staples, rules=rules,
        )
        for meal in meals
    }
    return not day_has_animal_meal(rules, meals, modes)


def animal_mode_in_variant(
    ledger: Any,
    variant: Mapping[str, Any],
    slot: str,
    full_mode: str,
    *,
    setup: Mapping[str, Any] | None = None,
    staples: list[dict[str, Any]] | None = None,
    rules: dict[str, Any] | None = None,
) -> str:
    """``full_mode`` for ``slot``, or what the day's own rule makes of it (#1192)."""
    if variant.get("animal_protein_relaxed"):
        return "off"
    if not variant.get("one_animal_meal") or full_mode in ("off", "plant_fallback"):
        return full_mode
    return variant_animal_modes(
        ledger, variant, setup=setup, staples=staples, rules=rules,
    ).get(slot, full_mode)


def swap_breaks_animal_rule(
    rules: dict[str, Any] | None,
    meal: Mapping[str, Any],
    role: str,
    replacement: dict[str, Any] | str,
    animal_mode: str,
    *,
    allow_ungrouped: bool = False,
) -> bool:
    """Shared check for whether swapping ``role`` in ``meal`` breaks the animal-protein rule (#1191)."""
    return _swap_breaks_animal_rule(
        rules, meal, role, replacement, animal_mode, allow_ungrouped=allow_ungrouped,
    )


def animal_rule_swap_error(slot: str, animal_mode: str, language: str = "en") -> str:
    """Actionable refusal when a swap would break the animal-protein rule (#1191)."""
    is_ar = str(language or "").strip().lower().startswith("ar")
    if slot == "breakfast":
        if animal_mode == "dairy":
            return (
                "الفطار لازم يكون فيه ألبان ومينفعش يكون فيه لحمة أو فراخ أو سمك. "
                "اختار لبن أو زبادي أو جبنة."
                if is_ar
                else "Breakfast needs dairy and cannot include meat, chicken, or fish. "
                "Choose milk, yogurt, or cheese."
            )
        return (
            "الفطار لازم يكون فيه بيض ومينفعش يكون فيه لحمة أو فراخ أو سمك. "
            "اختار بيض."
            if is_ar
            else "Breakfast needs eggs and cannot include meat, chicken, or fish. "
            "Choose eggs."
        )
    return (
        "الغدا والعشا لازم يكون فيهم بروتين حيواني. "
        "اختار لحمة أو فراخ أو سمك أو بيض أو ألبان."
        if is_ar
        else "Lunch and dinner need an animal protein. "
        "Choose meat, chicken, fish, eggs, or dairy."
    )


def _one_meal_swap_error(animal_mode: str, language: str) -> str:
    """Refusal under the one-meal rule (#1192): the day's last animal protein, or meat at breakfast."""
    is_ar = str(language or "").strip().lower().startswith("ar")
    if animal_mode == RELAXED_ANIMAL_MODE:
        return (
            "الفطار مينفعش يكون فيه لحمة أو فراخ أو سمك. اختار أكلة تانية."
            if is_ar
            else "Breakfast cannot include meat, chicken, or fish. Choose another food."
        )
    return (
        "لازم وجبة واحدة على الأقل في اليوم يكون فيها بروتين حيواني، ودي الوجبة الوحيدة. "
        "اختار بروتين حيواني تاني يناسبها."
        if is_ar
        else "At least one meal a day needs animal protein, and this is the only one. "
        "Choose another animal protein that fits it."
    )


def animal_rule_swap_message_code(slot: str, animal_mode: str) -> str:
    """Stable structured message code for an animal-protein swap refusal (#1191)."""
    if slot == "breakfast":
        if animal_mode == "dairy":
            return "food_swap.breakfast_needs_dairy.v1"
        return "food_swap.breakfast_needs_eggs.v1"
    return "food_swap.main_meal_needs_animal_protein.v1"


class MealRuleSwapError(ValueError):
    """A swap refused by a meal rule, with its reason in both languages."""

    message_code: str

    def message(self, language: str = "en") -> str:
        raise NotImplementedError


class NotForBreakfastError(MealRuleSwapError):
    """Refused swap that would put a lunch dish such as koshary at breakfast (#1177)."""

    message_code = "food_swap.not_for_breakfast.v1"

    def __init__(self) -> None:
        super().__init__(self.message("en"))

    def message(self, language: str = "en") -> str:
        if str(language or "").strip().lower().startswith("ar"):
            return "الأكلة دي مش للفطار. اختار أكلة تانية."
        return "This food is not for breakfast. Choose another food."


class AnimalRuleSwapError(MealRuleSwapError):
    """Refused swap that would remove required animal protein or breakfast eggs (#1191)."""

    def __init__(self, slot: str, animal_mode: str, *, one_meal: bool = False) -> None:
        self.slot = slot
        self.animal_mode = animal_mode
        self.one_meal = one_meal
        if one_meal:
            self.message_code = (
                "food_swap.breakfast_no_meat.v1"
                if animal_mode == RELAXED_ANIMAL_MODE
                else "food_swap.last_animal_meal.v1"
            )
        else:
            self.message_code = animal_rule_swap_message_code(slot, animal_mode)
        super().__init__(self.message("en"))

    def message(self, language: str = "en") -> str:
        if self.one_meal:
            return _one_meal_swap_error(self.animal_mode, language)
        return animal_rule_swap_error(self.slot, self.animal_mode, language)


def suggestion_fits(
    rules: dict[str, Any] | None,
    meal: dict[str, Any],
    role: str,
    candidate: dict[str, Any] | str,
    *,
    before_training_kind: str | None = None,
    vegetarian: bool | None = None,
    animal_mode: str = "off",
) -> bool:
    """True when ``candidate`` fits ``(meal, role)`` under ``rules`` (always True if None)."""
    if rules is None:
        return True
    return suggestion_fits_meal(
        rules, meal, role, candidate,
        before_training_kind=before_training_kind,
        vegetarian=vegetarian,
        animal_mode=animal_mode,
    )


def player_limit_context(ledger: Any) -> tuple[dict[str, int], str | None, tuple[str, ...]]:
    """Return ``(day_weights, sex, health_conditions)`` for ``ledger``."""
    schedule = ledger.get_schedule_effective_on(ledger.ledger_id, date.today().isoformat())
    training_days = len(schedule["weekdays"]) if schedule else 0
    day_weights = {"training_day": training_days, "rest_day": 7 - training_days}
    profile = (
        ledger.get_nutrition_profile() if hasattr(ledger, "get_nutrition_profile") else None
    ) or {}
    sex = profile.get("gender")
    setup = ledger.get_meal_setup() if hasattr(ledger, "get_meal_setup") else {}
    conditions = tuple((setup.get("restrictions") or {}).get("health_conditions") or ())
    return day_weights, sex, conditions


def _oily_fish_portions_limit(sex: str | None) -> int:
    is_female = str(sex or "").strip().casefold() == "female"
    return MAX_OILY_FISH_PORTIONS_FEMALE if is_female else MAX_OILY_FISH_PORTIONS_MALE


def _whole_eggs_limit(conditions: Iterable[str]) -> int:
    cond_set = {str(c).strip().casefold() for c in (conditions or ())}
    return (
        MAX_WHOLE_EGGS_PER_DAY_LOWER
        if cond_set & {"diabetes", "heart_disease"}
        else MAX_WHOLE_EGGS_PER_DAY
    )


def limit_excess(
    variants: Mapping[str, Mapping[str, Any]],
    day_weights: Mapping[str, int],
    sex: str | None = None,
    conditions: Iterable[str] = (),
) -> dict[str, float | int]:
    """Return how far ``variants`` go over each limit in ``core/meal_limits.py``.

    A menu counts once for each day it repeats (``day_weights``). Every food is
    counted, swapped or not.
    """
    oily_limit_g = _oily_fish_portions_limit(sex) * OILY_FISH_PORTION_G
    whole_eggs_max = _whole_eggs_limit(conditions)

    organ_days = 0
    organ_meals_excess = 0
    red_meat_g = 0.0
    oily_fish_g = 0.0
    tuna_days = 0
    whole_eggs_excess = 0.0

    for day_type, variant in (variants or {}).items():
        if not variant or variant.get("status") != "ready":
            continue
        weight = int(day_weights.get(day_type, 0))
        if weight <= 0:
            continue
        day_organ_meals = 0
        day_has_tuna = False
        day_red_meat_g = 0.0
        day_oily_fish_g = 0.0
        day_whole_egg_g = 0.0

        for meal in variant.get("meals") or ():
            meal_has_organ = False
            for food in meal.get("foods") or ():
                grams = float(food.get("grams") or 0.0)
                if is_organ_meat(food):
                    meal_has_organ = True
                if is_red_meat(food):
                    day_red_meat_g += grams
                if is_oily_fish(food):
                    day_oily_fish_g += grams
                if is_canned_tuna(food):
                    day_has_tuna = True
                if is_whole_egg(food):
                    day_whole_egg_g += grams
            if meal_has_organ:
                day_organ_meals += 1

        if day_organ_meals > 0:
            organ_days += weight
        if day_organ_meals > MAX_ORGAN_MEAT_MEALS_PER_DAY:
            organ_meals_excess += day_organ_meals - MAX_ORGAN_MEAT_MEALS_PER_DAY
        if day_has_tuna:
            tuna_days += weight
        red_meat_g += weight * day_red_meat_g
        oily_fish_g += weight * day_oily_fish_g
        if day_whole_egg_g > whole_eggs_max * WHOLE_EGG_GRAMS + 1e-6:
            whole_eggs_excess += day_whole_egg_g / WHOLE_EGG_GRAMS - whole_eggs_max

    return {
        "organ_meat_days": max(0, organ_days - MAX_ORGAN_MEAT_DAYS_PER_WEEK),
        "organ_meat_meals": organ_meals_excess,
        "red_meat": (
            0.0
            if red_meat_g <= MAX_RED_MEAT_GRAMS_PER_WEEK + 1e-6
            else round(red_meat_g - MAX_RED_MEAT_GRAMS_PER_WEEK, 6)
        ),
        "oily_fish": (
            0.0
            if oily_fish_g <= oily_limit_g + 1e-6
            else round(oily_fish_g - oily_limit_g, 6)
        ),
        "canned_tuna": max(0, tuna_days - MAX_CANNED_TUNA_DAYS_PER_WEEK),
        "whole_eggs": round(whole_eggs_excess, 6),
    }


def excess_increased(
    before: Mapping[str, float | int],
    after: Mapping[str, float | int],
    *,
    per_day_only: bool = False,
) -> list[str]:
    """Return limit keys whose excess was created or increased."""
    keys = PER_DAY_LIMIT_KEYS if per_day_only else ALL_LIMIT_KEYS
    return [key for key in keys if after.get(key, 0) > before.get(key, 0) + 1e-6]


def organ_meat_warning(
    days_count: int,
    *,
    over_days: bool = False,
    over_meals: bool = False,
    has_liver: bool = False,
) -> dict[str, str] | None:
    """Organ-meat warning using the existing chat wording."""
    if over_days:
        limit_phrase = (
            "يومين في الأسبوع"
            if MAX_ORGAN_MEAT_DAYS_PER_WEEK == 2
            else f"{MAX_ORGAN_MEAT_DAYS_PER_WEEK} أيام في الأسبوع"
        )
        ar = (
            f"خلي بالك: ده هيحط الكبدة أو القوانص في {days_count} أيام في الأسبوع. "
            f"نصيحة MAYOS إنها متزيدش عن {limit_phrase}، "
            "وتقدر تسجّل بروتين تاني في باقي الأيام. "
            "لو عندك نقرس أو يوريك أسيد عالي أو كوليسترول عالي، اسأل دكتور الأول."
        )
        en = (
            f"Heads up: this puts organ meat on {days_count} days a week. "
            f"MAYOS advises at most {MAX_ORGAN_MEAT_DAYS_PER_WEEK} days a week, "
            "so you can log another protein on the other days. "
            "If you have gout, high uric acid, or high cholesterol, ask a doctor first."
        )
        if has_liver:
            ar += " وبلاش كبدة في الحمل."
            en += " Avoid liver in pregnancy."
        return {"group": "organ_meat", "en": en, "ar": ar}
    if over_meals:
        return {
            "group": "organ_meat",
            "en": "Note: automatic plans keep organ meats to 1 meal a day, but your own choice is allowed.",
            "ar": "ملحوظة: الخطة التلقائية بتخلي الكبدة والقوانص وجبة واحدة في اليوم، بس اختيارك مسموح عادي.",
        }
    return None


def limit_warnings_for_change(
    before_variants: Mapping[str, Mapping[str, Any]],
    after_variants: Mapping[str, Mapping[str, Any]],
    day_weights: Mapping[str, int],
    sex: str | None = None,
    conditions: Iterable[str] = (),
    *,
    per_day_only: bool = False,
) -> list[dict[str, str]]:
    """Return ``{"group", "en", "ar"}`` warnings for every limit created or increased."""
    before = limit_excess(before_variants, day_weights, sex, conditions)
    after = limit_excess(after_variants, day_weights, sex, conditions)
    increased = set(excess_increased(before, after, per_day_only=per_day_only))
    if not increased:
        return []

    warnings: list[dict[str, str]] = []
    if "organ_meat_days" in increased or "organ_meat_meals" in increased:
        organ_days = 0
        has_liver = False
        for day_type, variant in (after_variants or {}).items():
            if not variant or variant.get("status") != "ready":
                continue
            weight = int(day_weights.get(day_type, 0))
            if weight <= 0:
                continue
            foods = [food for meal in (variant.get("meals") or ()) for food in (meal.get("foods") or ())]
            if any(is_organ_meat(food) for food in foods):
                organ_days += weight
            if any(is_liver(food) for food in foods):
                has_liver = True
        warn = organ_meat_warning(
            organ_days,
            over_days="organ_meat_days" in increased,
            over_meals="organ_meat_meals" in increased,
            has_liver=has_liver,
        )
        if warn is not None:
            warnings.append(warn)

    if "red_meat" in increased:
        warnings.append(
            {
                "group": "red_meat",
                "en": f"That makes more than {MAX_RED_MEAT_GRAMS_PER_WEEK} g of beef and lamb a week.",
                "ar": f"كده هتعدّي {_to_arabic_digits(MAX_RED_MEAT_GRAMS_PER_WEEK)} جرام لحمة بقري وضاني في الأسبوع.",
            }
        )

    if "oily_fish" in increased:
        n = _oily_fish_portions_limit(sex)
        warnings.append(
            {
                "group": "oily_fish",
                "en": f"That makes more than {n} portions of oily fish a week.",
                "ar": f"كده هتعدّي {_to_arabic_digits(n)} حصص سمك دهني في الأسبوع.",
            }
        )

    if "canned_tuna" in increased:
        warnings.append(
            {
                "group": "canned_tuna",
                "en": f"That makes canned tuna more than {MAX_CANNED_TUNA_DAYS_PER_WEEK} days a week.",
                "ar": f"كده هتاكل تونة معلبة أكتر من {_to_arabic_digits(MAX_CANNED_TUNA_DAYS_PER_WEEK)} أيام في الأسبوع.",
            }
        )

    if "whole_eggs" in increased:
        n = _whole_eggs_limit(conditions)
        warnings.append(
            {
                "group": "whole_eggs",
                "en": (
                    "That makes more than 1 whole egg a day."
                    if n == 1
                    else f"That makes more than {n} whole eggs a day."
                ),
                "ar": (
                    "كده هتعدّي بيضة كاملة واحدة في اليوم."
                    if n == 1
                    else f"كده هتعدّي {_to_arabic_digits(n)} بيض كامل في اليوم."
                ),
            }
        )

    return warnings


def swapped_variants_for_check(
    variants: Mapping[str, Mapping[str, Any]],
    slot: str,
    role: str,
    food: dict[str, Any],
    *,
    precomputed: Mapping[str, dict[str, Any]] | None = None,
    food_details: Any = None,
) -> dict[str, dict[str, Any]] | None:
    """Return a shallow copy of ``variants`` with ``(slot, role)`` swapped to ``food``."""
    updated: dict[str, dict[str, Any]] = {}
    for day_type, variant in (variants or {}).items():
        if not variant or variant.get("status") != "ready":
            continue
        meals = list(variant.get("meals") or ())
        new_meals = []
        for meal in meals:
            if meal["slot"] == slot and any(f.get("role") == role for f in (meal.get("foods") or ())):
                if precomputed and day_type in precomputed:
                    new_meals.append(precomputed[day_type])
                else:
                    try:
                        new_meals.append(swap_meal(meal, role, food, food_details=food_details))
                    except ValueError:
                        return None
            else:
                new_meals.append(meal)
        totals = {
            key: sum(float((m.get("totals") or {}).get(key) or 0.0) for m in new_meals)
            for key in ("calories", "protein_g", "carbs_g", "fat_g")
        }
        updated[day_type] = {**variant, "meals": new_meals, "totals": totals}
    return updated
