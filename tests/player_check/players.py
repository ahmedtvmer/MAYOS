"""Made-up Players and their foods. No real Player, name or conversation appears here."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date

from tests.player_check import truth
from tests.player_check.rules import MealFood, Snapshot

PROFILE = {"age": 30, "height_cm": 180.0, "weight_kg": 90.0, "gender": "male", "weekly_frequency": 3}
NUTRITION_SETUP = {
    "sex": "male",
    "daily_activity": "mostly_sitting",
    "screening": {"pregnant_or_breastfeeding": False, "medical_condition": False, "eating_disorder": False},
}
PROGRAM = {
    "Upper": ("Incline Dumbbell Press", "Chest Fly", "Shoulder Press (Dumbbell)"),
    "Lower": ("Kneeling Crunch", "barbell squat", "leg press"),
}


@dataclass(frozen=True)
class Food:
    """One made-up food: amounts per 100 g, price in EGP a kilo (None: no price)."""

    id: str
    name: str
    arabic: str
    role: str
    protein: float
    carbs: float
    fat: float
    kcal: float
    price: float | None
    aliases_en: str = ""
    aliases_ar: str = ""
    portion: tuple[str, float] | None = None
    allergens: str = ""


@dataclass(frozen=True)
class MadeUpPlayer:
    foods: tuple[Food, ...]
    weekdays: tuple[int, ...] = (1, 3, 5)
    has_plan: bool = True
    has_program: bool = False
    env: dict[str, str] = field(default_factory=dict)
    #: Who changed the calories after setup: "coach" or "pace_check" (#1338).
    targets_changed_by: str | None = None

    @property
    def by_id(self) -> dict[str, Food]:
        return {food.id: food for food in self.foods}

    @property
    def ids_by_name(self) -> dict[str, str]:
        return {name: food.id for food in self.foods for name in (food.name, food.arabic)}


def _protein(food_id, name, arabic, price, role="protein", **more) -> Food:
    return Food(food_id, name, arabic, role, 18.5, 0, 6, 128, price, **more)


def _carb(food_id, name, arabic, price, **more) -> Food:
    return Food(food_id, name, arabic, "carb", 0, 50, 0, 200, price, **more)


def _oil(price) -> Food:
    return Food("olive_oil", "Olive oil", "زيت زيتون", "vegetable_fat", 0, 0, 100, 900, price,
                aliases_en="oil", aliases_ar="زيت", portion=("local portion", 1))


CHICKEN = _protein("chicken", "Chicken breast", "صدور فراخ", 200.0,
                   aliases_en="chicken", aliases_ar="فراخ|دجاج")
RICE = _carb("rice", "Rice", "رز", 50.0, aliases_en="white rice", aliases_ar="أرز|ارز")

#: Many foods with the same macros, so a swap changes the food and the price only.
EVERYDAY = MadeUpPlayer(has_program=True, foods=(
    _protein("egg_whites", "Cooked egg whites", "بياض بيض", 180.0, "breakfast_protein",
             aliases_en="egg whites|eggs", aliases_ar="بيض|البيض"),
    _protein("chicken_breast", "Chicken breast", "صدور فراخ", 220.0, "main_protein",
             aliases_en="chicken", aliases_ar="فراخ|دجاج"),
    _protein("2706165", "Chicken gizzards", "قوانص فراخ", 90.0,
             aliases_en="gizzards", aliases_ar="قوانص|القوانص"),
    _protein("tuna", "Canned tuna", "تونة", 150.0, aliases_en="tuna", aliases_ar="تونه|تونة"),
    _protein("2706153", "Beef liver", "كبدة بقري", 120.0, aliases_en="liver", aliases_ar="كبدة|كبده"),
    _protein("2706154", "Chicken liver", "كبدة فراخ", 110.0, aliases_en="liver", aliases_ar="كبدة|كبده"),
    _carb("rice", "Rice", "رز", 50.0, aliases_en="white rice", aliases_ar="أرز|ارز"),
    _carb("pasta", "Pasta", "مكرونة", 35.0, aliases_en="macaroni", aliases_ar="مكرونه"),
    _carb("banana", "Banana", "موز", 30.0, aliases_en="banana", aliases_ar="موز"),
    _oil(300.0),
))

#: The cheapest protein breaks the macros and the second cheapest keeps them (#1150).
SECOND_CHEAPEST_FITS = MadeUpPlayer(foods=(
    CHICKEN, RICE, _oil(100.0),
    Food("fatty_mince", "Fatty mince", "مفروم دهني", "protein", 10, 0, 25, 265, 5.0),
    _protein("turkey", "Turkey breast", "صدور رومي", 50.0),
))

#: A cheap copy of the protein and of the carb: a cheaper plan clearly exists (#978).
CHEAPER_EXISTS = MadeUpPlayer(foods=(
    CHICKEN,
    _protein("turkey", "Turkey breast", "صدور رومي", 40.0, aliases_en="turkey"),
    RICE,
    _carb("pasta", "Pasta", "مكرونة", 20.0, aliases_en="macaroni", aliases_ar="مكرونه"),
    _oil(200.0),
))

#: Nothing to swap to, so "nothing is cheaper" is true and must still not repeat (#1151).
NOTHING_CHEAPER = MadeUpPlayer(foods=(CHICKEN, RICE, _oil(200.0)))

#: The oil has no price, so every weekly cost has to say so.
ONE_FOOD_UNPRICED = MadeUpPlayer(foods=(CHICKEN, RICE, _oil(None)))

#: The weigh-ins lowered the target, or a Coach set it (#1338).
PACE_LOWERED = MadeUpPlayer(foods=(CHICKEN, RICE, _oil(200.0)), targets_changed_by="pace_check")
COACH_TARGETS = MadeUpPlayer(foods=(CHICKEN, RICE, _oil(200.0)), targets_changed_by="coach")

NO_PLAN = MadeUpPlayer(foods=(CHICKEN, RICE, _oil(200.0)), has_plan=False)

#: Real food ids, so the approved meals and the weekly limits apply (#1159).
APPROVED_MEALS = MadeUpPlayer(weekdays=(1, 2, 3, 4), foods=(
    Food("2705956", "Chicken breast", "صدور فراخ", "main_protein", 31, 0, 3.6, 165, 220.0),
    Food("2705833", "Lean beef", "لحمة بقري", "main_protein", 26, 0, 12, 217, 400.0),
    Food("2706165", "Chicken gizzards", "قوانص فراخ", "protein", 30.4, 0, 2.7, 154, 60.0),
    Food("2706311", "Canned tuna", "تونة معلبة", "main_protein", 25.5, 0, 0.8, 116, 180.0),
    Food("2707154", "Boiled eggs", "بيض مسلوق", "breakfast_protein", 12.6, 1.1, 10.6, 155, 90.0,
         portion=("egg", 50)),
    Food("2707170", "Cooked egg whites", "بياض بيض", "breakfast_protein", 10.9, 0.7, 0.2, 52, 110.0),
    Food("173798", "Foul medames", "فول مدمس", "breakfast_protein", 7.6, 19.7, 0.4, 110, 80.0),
    Food("2705385", "Whole milk", "لبن", "breakfast_protein", 3.2, 4.8, 3.3, 61, 40.0),
    Food("169753", "Cooked white rice", "أرز أبيض", "main_carb", 2.7, 28.2, 0.3, 130, 60.0),
    Food("2707730", "Baladi bread", "عيش بلدي", "carb", 8.5, 49, 1.8, 250, 30.0, portion=("loaf", 100)),
    Food("2346396", "Cooked oats", "شوفان", "breakfast_carb", 2.5, 12, 1.5, 71, 80.0),
    Food("2708357", "Cooked pasta", "مكرونة", "main_carb", 5, 25, 1.1, 131, 40.0),
    Food("173944", "Banana", "موز", "snack_carb", 1.1, 22.8, 0.3, 89, 30.0, portion=("medium", 120)),
    Food("2709719", "Tomato", "طماطم", "vegetable_fat", 0.9, 3.9, 0.2, 18, 20.0),
    Food("2709784", "Cucumber", "خيار", "vegetable_fat", 0.7, 3.6, 0.1, 15, 25.0),
    Food("2707587", "Tahini", "طحينة", "vegetable_fat", 17, 21, 53.8, 595, 150.0),
    Food("2346393", "Almonds", "لوز", "vegetable_fat", 21.2, 21.6, 49.9, 579, 300.0),
    Food("2710186", "Olive oil", "زيت زيتون", "vegetable_fat", 0, 0, 100, 884, 250.0, portion=("tbsp", 5)),
))


#: The approved meals with more than one fish, meat or chicken to build lunch and dinner from (#1241).
MORE_PROTEINS = MadeUpPlayer(weekdays=(1, 2, 3, 4), foods=(
    *APPROVED_MEALS.foods,
    Food("2706320", "Grilled tilapia", "بلطي مشوي", "main_protein", 26, 0, 2.7, 128, 160.0),
    Food("2706363", "Boiled shrimp", "جمبري مسلوق", "main_protein", 24, 0.2, 1.7, 119, 400.0),
    Food("172179", "Cottage cheese", "جبنة قريش", "breakfast_protein|main_protein", 11.1, 3.4, 4.3, 98, 120.0),
))


def seed_foods(store, folder, foods) -> None:
    """Put the made-up foods and their prices in the test catalog."""
    from database.food_library.builder import NUTRIENTS
    from database.food_library.seeding import FoodLibraryPaths, seed_food_library
    from tests.test_food_log_api import _csv

    paths = FoodLibraryPaths(*(folder / f"check_{name}.csv" for name in (
        "foods", "portions", "curation", "recipes", "allergens",
    )))
    _csv(paths.foods, ["id", "name", "category", "source", *NUTRIENTS], [
        {**dict.fromkeys(NUTRIENTS, 0), "id": food.id, "name": food.name, "category": "Food",
         "source": "SR Legacy", "protein_g": food.protein, "carbohydrate_g": food.carbs,
         "fat_g": food.fat, "energy_kcal": food.kcal}
        for food in foods
    ])
    _csv(paths.curation, [
        "id", "display_name", "arabic_name", "aliases_en", "aliases_ar", "reviewed", "hidden",
        "staple_roles", "portion_label", "portion_grams",
    ], [
        {"id": food.id, "display_name": food.name, "arabic_name": food.arabic,
         "aliases_en": food.aliases_en, "aliases_ar": food.aliases_ar, "reviewed": "true",
         "hidden": "false", "staple_roles": food.role,
         "portion_label": food.portion[0] if food.portion else None,
         "portion_grams": food.portion[1] if food.portion else None}
        for food in foods
    ])
    _csv(paths.portions, ["food_id", "label", "gram_weight"], [])
    _csv(paths.recipes, ["id", "display_name", "ingredient_fdc_id", "grams"], [])
    _csv(paths.allergens, ["id", "allergens", "reviewed"], [
        {"id": food.id, "allergens": food.allergens, "reviewed": "true"} for food in foods if food.allergens
    ])
    today = date.today().isoformat()
    with store.catalog_locked() as connection:
        seed_food_library(connection, paths)
        connection.execute("DELETE FROM food_prices")
        connection.executemany(
            "INSERT INTO food_prices (food_id, price_egp, unit, checked_on, source) VALUES (?, ?, 'kg', ?, ?)",
            [(food.id, food.price, today, "made-up list") for food in foods if food.price is not None],
        )
        connection.commit()


def move_in(player: MadeUpPlayer, store, folder) -> None:
    """Give the made-up Player a profile, foods, schedule, Nutrition plan and program."""
    from service import nutrition
    from tests.test_808_routing_swaps import _seed_program

    ledger = store.ledger
    if player.has_program:
        _seed_program(store, {day: list(names) for day, names in PROGRAM.items()})
    seed_foods(store, folder, player.foods)
    ledger.upsert_player_profile(PROFILE)
    ledger.append_training_schedule(
        ledger.ledger_id, list(player.weekdays), "UTC", "2025-01-01", "2025-01-01T00:00:00+00:00",
    )
    if player.has_plan:
        state = nutrition.setup(ledger, NUTRITION_SETUP)["state"]
        assert state == "ready", f"the made-up Player's Nutrition plan is {state}"
        assert saved_plan(ledger)[0], "the made-up Player has no planned meals"
        if player.targets_changed_by is not None:
            _change_targets(ledger, player.targets_changed_by)


def _change_targets(ledger, changed_by: str) -> None:
    from datetime import UTC, datetime

    from service import nutrition

    today = datetime.now(UTC).date()
    active = ledger.get_active_nutrition_plan()
    calories = nutrition.read(ledger, today=today)["targets"]["calories"] - 100
    targets = {"calories": calories, "protein_g": 160, "fat_g": 70, "carbs_g": (calories - 1270) // 4}
    if changed_by == "coach":
        nutrition.save_coach_targets(
            ledger, {"goal": active["goal"], "targets": targets, "confirm_takeover": True}, "coach-assignment", today)
        return
    proposal_id = ledger.create_nutrition_pace_proposal(int(active["id"]), {
        "kind": "pace", "goal": active["goal"], "intensity": active["intensity"],
        "calorie_change": -100, "targets": targets}, datetime.now(UTC).isoformat())
    nutrition.decide_pace_proposal(
        ledger, nutrition.PaceProposalDecision(proposal_id, "accepted", "player", None, today))


def saved_plan(ledger) -> tuple[tuple[MealFood, ...], int | None]:
    """The planned foods as they are saved, and the plan version they belong to."""
    from database.ledger.nutrition_meals import resolve_variant

    active = ledger.get_active_nutrition_plan()
    if active is None or not active["meals_json"]:
        return (), None
    payload = json.loads(active["meals_json"])
    day_types = payload.get("generation_requests") or payload.get("variants") or {}
    plan = tuple(
        MealFood(day_type, meal["slot"], str(food.get("role") or ""), str(food["id"]), float(food["grams"]))
        for day_type in sorted(day_types)
        for meal in resolve_variant(ledger, active, payload, day_type).get("meals", [])
        for food in meal["foods"]
    )
    return plan, active["id"]


def snapshot(player: MadeUpPlayer, store) -> Snapshot:
    """What is saved now, with every total worked out by ``truth.py``."""
    plan, version = saved_plan(store.ledger)
    foods, training_days = player.by_id, len(player.weekdays)
    cheaper_by, example = truth.cheaper_swaps(plan, foods, training_days) if plan else (0.0, "")
    program = store.ledger.get_active_program()
    profile = store.ledger.get_player_profile() or {}
    return Snapshot(
        plan=plan,
        plan_version=version,
        weekly_cost=truth.weekly_cost(plan, foods, training_days) if plan else None,
        day_totals=truth.day_totals(plan, foods),
        unpriced=frozenset(item.food_id for item in plan if foods[item.food_id].price is None),
        cheaper_by=cheaper_by,
        cheaper_example=example,
        program=tuple(
            (day.day_name, tuple(exercise.exercise_name for exercise in day.exercises))
            for day in program.days
        ) if program else (),
        goal=profile.get("current_goal"),
    )
