"""The fixed list of made-up Players (#1259). No real Player appears here.

The list never changes by itself: the same version of MAYOS always gets the same
Players in the same order. Every reported meal bug adds its Player to ``REPORTED``.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

#: Moderate is the app's own choice, so most Players have it.
GOALS = (
    ("lose", "moderate"), ("lose", "light"), ("lose", "moderate"), ("lose", "aggressive"), ("lose", "moderate"),
    ("maintain", "moderate"), ("maintain", "moderate"), ("maintain", "moderate"), ("maintain", "moderate"),
    ("gain", "moderate"), ("gain", "light"), ("gain", "moderate"), ("gain", "aggressive"), ("gain", "moderate"),
)
ACTIVITIES = ("mostly_sitting", "on_feet", "physical_job")
TIMES = ("morning", "afternoon", "evening")
ALLERGENS = (
    "milk", "eggs", "wheat_gluten", "peanuts", "tree_nuts", "fish", "shellfish", "sesame", "soy",
)
DIETS = ("everything", "vegetarian", "vegan")
#: Conditions that change food choices or targets, without a doctor's number.
CONDITIONS = ("blood_pressure", "diabetes", "kidney", "liver", "anemia")
#: Conditions that need the doctor's daily protein number before any meal is planned.
DOCTOR_CONDITIONS = ("kidney_failure", "liver_failure")
#: ISO weekdays for each number of training days.
WEEKDAYS = {1: (3,), 2: (1, 4), 3: (1, 3, 5), 4: (1, 2, 4, 5), 5: (1, 2, 3, 5, 6), 6: (1, 2, 3, 4, 5, 6)}


@dataclass(frozen=True)
class MealPlayer:
    id: str
    sex: str = "male"
    age: int = 28
    height_cm: float = 176.0
    weight_kg: float = 80.0
    activity: str = "mostly_sitting"
    training_days: int = 4
    training_time: str = "evening"
    meals: int = 3
    goal: str = "maintain"
    pace: str = "moderate"
    diet: str = "everything"
    allergies: tuple[str, ...] = ()
    conditions: tuple[str, ...] = ()
    #: The doctor's daily protein number in grams, for ``DOCTOR_CONDITIONS``.
    doctor_protein_g: int | None = None
    #: A weekly food budget in EGP.
    weekly_budget: int | None = None
    #: Whether the meals are built a second time with the Low budget button on.
    low_budget: bool = True

    @property
    def safety(self) -> bool:
        """Whether a mistake in this Player's meals could harm them. Never dropped to save time."""
        return bool(self.allergies or self.conditions or self.diet != "everything")


def _bodies():
    """Weights and heights from small to large, women and men."""
    for sex, sizes in (
        ("female", ((48, 155), (56, 160), (63, 163), (71, 166), (82, 165), (97, 168))),
        ("male", ((58, 168), (68, 172), (77, 176), (86, 180), (98, 182), (115, 185))),
    ):
        for weight, height in sizes:
            yield sex, float(weight), float(height)


def _ordinary() -> list[MealPlayer]:
    """Every body with every goal and pace; the other choices take turns."""
    players = []
    for number, ((sex, weight, height), (goal, pace)) in enumerate(product(_bodies(), GOALS)):
        players.append(MealPlayer(
            id=f"ordinary-{number + 1:03}", sex=sex, weight_kg=weight, height_cm=height,
            age=(19, 24, 31, 38, 47, 58)[number % 6],
            activity=ACTIVITIES[number % 3],
            training_days=(3, 4, 5, 2, 6, 1, 4)[(number + number // 14) % 7],
            training_time=TIMES[(number // 3) % 3],
            meals=(3, 4, 5, 3, 4)[number % 5],
            goal=goal, pace=pace,
            weekly_budget=(900, 1400)[number % 2] if number % 13 == 4 else None,
            # Low budget takes four times as long as normal meals (measured, #1259). Every
            # Player with a safety rule gets it; only some of these do, for the 10 minutes.
            low_budget=number % 17 == 6,
        ))
    return players


def _difficult() -> list[MealPlayer]:
    players = []

    def add(name: str, **choices) -> None:
        number = len(players)
        base = {
            "sex": ("male", "female")[number % 2],
            "weight_kg": (84.0, 61.0, 72.0, 95.0)[number % 4],
            "height_cm": (180.0, 162.0, 175.0, 170.0)[number % 4],
            "training_time": TIMES[number % 3],
            "meals": (3, 4, 5)[(number // 2) % 3],
            "goal": ("lose", "gain", "maintain")[number % 3],
        }
        players.append(MealPlayer(id=name, **{**base, **choices}))

    for allergen in ALLERGENS:
        for meals in (3, 5):
            add(f"allergy-{allergen}-{meals}", allergies=(allergen,), meals=meals)
        add(f"allergy-{allergen}-vegetarian", allergies=(allergen,), diet="vegetarian")
    for allergies in (
        ("milk", "eggs"), ("milk", "wheat_gluten"), ("eggs", "fish"), ("fish", "shellfish"),
        ("peanuts", "tree_nuts", "sesame"), ("milk", "eggs", "fish"), ("milk", "eggs", "wheat_gluten"),
        ("wheat_gluten", "soy"), ALLERGENS,
    ):
        add("allergies-" + ("all" if allergies == ALLERGENS else "-".join(allergies)), allergies=allergies)
    for diet, meals, goal in product(("vegetarian", "vegan"), (3, 4, 5), ("lose", "gain")):
        add(f"{diet}-{meals}-{goal}", diet=diet, meals=meals, goal=goal)
    for allergen in ("soy", "wheat_gluten", "sesame"):
        add(f"vegan-{allergen}", diet="vegan", allergies=(allergen,))
    for condition in CONDITIONS:
        for goal in ("lose", "maintain", "gain"):
            add(f"{condition}-{goal}", conditions=(condition,), goal=goal)
        add(f"{condition}-vegetarian", conditions=(condition,), diet="vegetarian")
    add("blood_pressure-diabetes", conditions=("blood_pressure", "diabetes"))
    add("diabetes-milk", conditions=("diabetes",), allergies=("milk",))
    add("anemia-vegan", conditions=("anemia",), diet="vegan")
    for condition, grams in product(DOCTOR_CONDITIONS, (40, 55, 70, 90)):
        add(f"{condition}-{grams}g", conditions=(condition,), doctor_protein_g=grams)
    for condition in DOCTOR_CONDITIONS:
        add(f"{condition}-60g-vegetarian", conditions=(condition,), doctor_protein_g=60, diet="vegetarian")
        add(f"{condition}-60g-diabetes", conditions=(condition, "diabetes"), doctor_protein_g=60)
    for budget, goal in product((350, 500, 700, 1100, 2500), ("lose", "gain")):
        add(f"budget-{budget}-{goal}", weekly_budget=budget, goal=goal, low_budget=goal == "lose")
    add("smallest", sex="female", weight_kg=42.0, height_cm=148.0, age=66, goal="lose", pace="aggressive", training_days=1)
    add("largest", sex="male", weight_kg=165.0, height_cm=198.0, activity="physical_job", training_days=6,
        goal="gain", pace="aggressive", meals=5)
    add("largest-3-meals", sex="male", weight_kg=140.0, height_cm=192.0, activity="physical_job", training_days=6,
        goal="gain", pace="aggressive", meals=3)
    add("oldest", sex="male", weight_kg=70.0, height_cm=168.0, age=80, goal="maintain", training_days=2)
    add("youngest", sex="female", weight_kg=52.0, height_cm=160.0, age=18, goal="gain", training_days=3)
    return players


#: A Player for each reported meal bug. A fix adds one here before it merges.
REPORTED: tuple[MealPlayer, ...] = ()

PLAYERS: tuple[MealPlayer, ...] = (*_ordinary(), *_difficult(), *REPORTED)
