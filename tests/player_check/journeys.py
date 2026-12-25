"""App journeys: a made-up Player uses the app through the real API, and our sums check the answers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from tests.player_check import players, truth
from tests.player_check.runner import Outcome

USERNAME = "check-player"
ANSWERS = {
    "gender": "male",
    "birthday": "1996-05-14",
    "height_cm": 178.0,
    "weight_kg": 80.0,
    "target_weight_kg": 78.0,
    "current_goal": "build_muscle",
    "training_experience": "2_to_5",
    "weekly_frequency": 4,
    "session_minutes": "60",
    "equipment_access": "commercial gym",
    "injury_areas": ["none"],
    "stress_level": "moderate",
    "sleep_hours": "6_to_7",
}
#: Three made-up exercises, each training one muscle only, so the sums are plain.
EXERCISES = (
    ("check-press", "Check Chest Press", "chest", "pectorals", "Chest"),
    ("check-extension", "Check Leg Extension", "upper legs", "quads", "Quads"),
    ("check-pulldown", "Check Pulldown", "back", "lats", "Lats"),
)
#: (weight, reps, RPE, warm-up) for each exercise, first workout and second.
WORKOUTS = (
    {
        "check-press": ((40, 10, None, True), (60, 8, 8, False), (60, 8, 9, False), (55, 10, 8, False)),
        "check-extension": ((50, 12, 8, False), (50, 12, 9, False)),
        "check-pulldown": ((45, 10, 8, False),),
    },
    {
        "check-press": ((62.5, 8, 8, False), (60, 8, 8, False)),
        "check-extension": ((45, 12, 8, False),),
        "check-pulldown": ((45, 10, 8, False), (45, 10, 9, False)),
    },
)
#: (food, grams) eaten today.
MEALS_EATEN = (("chicken", 150), ("rice", 220), ("olive_oil", 12), ("chicken", 90))
QUICK_ADD = {"energy_kcal": 310, "protein_g": 12, "carbohydrate_g": 40, "fat_g": 11}


class App:
    """The API as the app calls it, writing every step into the transcript."""

    def __init__(self, client, store, folder, name: str) -> None:
        self.client, self.store, self.folder = client, store, folder
        self.outcome = Outcome([f"Journey: {name}"])
        self.headers: dict[str, str] = {}

    def call(self, step: str, method: str, path: str, expected: int = 200, **body):
        response = self.client.request(method, path, headers=self.headers, **body)
        self.outcome.lines.append(f"Player: {step}")
        assert response.status_code == expected, (
            f"{step}: {method} {path} answered {response.status_code}: {response.text[:300]}"
        )
        return response.json() if response.content else None

    def expect(self, what: str, shown, real, tolerance: float = 0.01) -> None:
        number = isinstance(shown, (int, float)) and isinstance(real, (int, float))
        right = abs(shown - real) <= tolerance if number else shown == real
        self.outcome.lines.append(f"  [{what}: app says {shown}, our sum says {real}]")
        if not right:
            self.outcome.broke(f"True: {what} is {shown}, but it should be {real}")

    def ledger(self):
        account = self.store.get_active_account_by_username(USERNAME)
        return self.store.open_ledger(account["ledger_id"])

    def sign_up(self) -> None:
        body = {"accept_privacy_policy": True, "trainee_id": USERNAME, "password": "made-up-horse-1"}
        created = self.call("signs up", "POST", "/auth/register", 201, json=body)
        self.headers = {"Authorization": f"Bearer {created['access_token']}"}

    def onboard(self) -> dict:
        self.call("reads the privacy note", "POST", "/onboarding/intake/disclosure")
        for name, value in ANSWERS.items():
            self.call(f"answers {name}", "PUT", f"/onboarding/intake/answers/{name}", json={"value": value})
        return self.call("confirms the answers", "POST", "/onboarding/intake/confirm", json={"language": "en"})


def sign_up_and_onboarding(app: App) -> None:
    app.sign_up()
    confirmed = app.onboard()
    app.expect("training days a week", confirmed["weekly_frequency"], ANSWERS["weekly_frequency"])
    program = app.call("opens the program", "GET", "/programs/active")
    app.expect("workouts in the program", len(program["days"]), ANSWERS["weekly_frequency"])
    empty = [day["day_name"] for day in program["days"] if not day["exercises"]]
    app.expect("workouts without exercises", empty, [])
    twice = [
        day["day_name"] for day in program["days"]
        if len({exercise["exercise_id"] for exercise in day["exercises"]}) != len(day["exercises"])
    ]
    app.expect("workouts with an exercise twice", twice, [])
    with app.ledger() as ledger:
        saved = ledger.get_player_profile()
    for name in ("gender", "height_cm", "weight_kg", "target_weight_kg", "weekly_frequency"):
        app.expect(f"saved {name}", saved[name], ANSWERS[name])


def _log_workouts(app: App) -> None:
    app.sign_up()
    with app.store.catalog_locked() as connection:
        for exercise_id, name, body_part, target, _label in EXERCISES:
            connection.execute(
                "INSERT INTO exercises (id, name, body_part, target_muscle, equipment) VALUES (?, ?, ?, ?, 'machine')",
                (exercise_id, name, body_part, target),
            )
            connection.execute(
                "INSERT INTO exercise_display_names (exercise_id, display_name, is_reviewed) VALUES (?, ?, 1)",
                (exercise_id, name),
            )
        connection.commit()
    slots = [
        {"exercise_id": exercise_id, "target_sets": 3, "target_reps_min": 8, "target_reps_max": 12,
         "target_rpe": 8.5, "rest_seconds": 120}
        for exercise_id, *_ in EXERCISES
    ]
    with app.ledger() as ledger:
        ledger.upsert_player_profile({"current_goal": "Strength", "weekly_frequency": 1})
        ledger.save_training_program({
            "program_name": "Check program", "weekly_frequency": 1, "split_type": "Full Body",
            "days": [{"day_name": "Full A", "day_order": 1, "exercises": slots}],
        })
        version = ledger.get_active_program().version
    names = {exercise_id: name for exercise_id, name, *_ in EXERCISES}
    now = datetime.now(UTC)
    for days_ago, workout in zip((2, 1), WORKOUTS):
        app.call(f"logs a workout from {days_ago} days ago", "POST", "/workouts/sessions", 201, json={
            "day_order": 1, "readiness": 4, "session_notes": "",
            "sets": [
                {
                    "exercise": {**slot, "exercise_name": names[slot["exercise_id"]], "notes": None},
                    "sets": [
                        {"weight_kg": weight, "reps": reps, "rpe": rpe, "is_warmup": warm_up}
                        for weight, reps, rpe, warm_up in workout[slot["exercise_id"]]
                    ],
                }
                for slot in slots
            ],
            "client_session_id": str(uuid4()),
            "performed_date": (now - timedelta(days=days_ago)).date().isoformat(),
            "performed_timezone": "UTC", "program_version": version, "captured_at": now.isoformat(),
        })


def _working_sets(exercise_id: str) -> list[tuple[float, int, float]]:
    return [
        (weight, reps, rpe)
        for workout in WORKOUTS for weight, reps, rpe, warm_up in workout[exercise_id] if not warm_up
    ]


def training_volume(app: App) -> None:
    _log_workouts(app)
    volume = app.call("opens the week's volume", "GET", "/dashboard/volume", params={"days": 7})
    real = {label: float(len(_working_sets(exercise_id))) for exercise_id, *_rest, label in EXERCISES}
    for muscle, sets in volume.items():
        app.expect(f"{muscle} sets", sets, real.pop(muscle, 0.0))
    app.expect("trained muscles missing from the week", sorted(real), [])


def personal_records(app: App) -> None:
    _log_workouts(app)
    records = app.call("opens personal records", "GET", "/dashboard/personal-records", params={"limit": 100})
    for exercise_id, name, *_ in EXERCISES:
        sets = _working_sets(exercise_id)
        rows = [row for row in records if row["exercise_id"] == exercise_id]
        for reps in sorted({reps for _weight, reps, _rpe in sets}):
            shown = [row["value"] for row in rows if row["record_type"] == "max_weight" and row["reps"] == reps]
            app.expect(
                f"{name}, best {reps} reps", max(shown, default=None),
                float(max(weight for weight, set_reps, _rpe in sets if set_reps == reps)),
            )
        shown = [row["value"] for row in rows if row["record_type"] == "max_e1rm"]
        app.expect(
            f"{name}, estimated one-rep max", max(shown, default=None),
            round(truth.best_estimated_max(sets), 2),
        )
    # The second leg extension was lighter, so it must not be a record.
    lighter = [row for row in records if row["exercise_id"] == "check-extension" and row["value"] == 45.0]
    app.expect("records for a lighter set", len(lighter), 0)


def _set_up_nutrition(app: App) -> int:
    """Sign up, onboard, set up Nutrition. Returns training days a week."""
    app.sign_up()
    app.onboard()
    players.seed_foods(app.store, app.folder, players.CHEAPER_EXISTS.foods)
    today = datetime.now(UTC).date().isoformat()
    with app.ledger() as ledger:
        schedule = ledger.get_schedule_effective_on(ledger.ledger_id, today)
        if not schedule:
            ledger.append_training_schedule(
                ledger.ledger_id, [1, 2, 4, 5], "UTC", "2025-01-01", "2025-01-01T00:00:00+00:00",
            )
            schedule = ledger.get_schedule_effective_on(ledger.ledger_id, today)
    app.call("sets up Nutrition", "POST", "/nutrition/setup", json={
        **players.NUTRITION_SETUP, "sex_confirmed": True,
    })
    return len(schedule["weekdays"])


def weekly_food_cost(app: App) -> None:
    training_days = _set_up_nutrition(app)
    with app.ledger() as ledger:
        plan, _version = players.saved_plan(ledger)
    assert plan, "the made-up Player has no planned meals"
    cost = app.call("opens the weekly food cost", "GET", "/nutrition/weekly-cost")
    foods = players.CHEAPER_EXISTS.by_id
    app.expect("training days counted", cost["training_days"], training_days)
    app.expect("weekly food cost", cost["weekly"], round(truth.weekly_cost(plan, foods, training_days), 2), 0.5)


def food_log_totals(app: App) -> None:
    _set_up_nutrition(app)
    today = app.call("opens the food log", "GET", "/nutrition/food-log")["today"]
    for food_id, grams in MEALS_EATEN:
        app.call(f"logs {grams} g of {food_id}", "POST", "/nutrition/food-log", 201, json={
            "entry_date": today, "food_id": food_id, "quantity": grams, "unit": "grams",
            "meal_label": "lunch", "logged_time": "13:00",
        })
    app.call("quick adds a snack", "POST", "/nutrition/food-log/quick-add", 201, json={
        **QUICK_ADD, "entry_date": today, "meal_label": "snack", "logged_time": "17:00",
    })
    day = app.call("opens the food log again", "GET", "/nutrition/food-log")
    foods = players.CHEAPER_EXISTS.by_id
    for shown, ours in (
        ("energy_kcal", "kcal"), ("protein_g", "protein"), ("carbohydrate_g", "carbs"), ("fat_g", "fat"),
    ):
        eaten = sum(grams / 100 * getattr(foods[food_id], ours) for food_id, grams in MEALS_EATEN)
        app.expect(f"{shown} today", day["totals"][shown], round(eaten + QUICK_ADD[shown], 2), 0.1)
        target = {"energy_kcal": "calories", "carbohydrate_g": "carbs_g"}.get(shown, shown)
        app.expect(
            f"{shown} left", day["remaining"][shown], round(day["targets"][target] - eaten - QUICK_ADD[shown], 2), 0.1,
        )


JOURNEYS = {
    "sign-up-and-onboarding": sign_up_and_onboarding,
    "training-volume": training_volume,
    "personal-records": personal_records,
    "weekly-food-cost": weekly_food_cost,
    "food-log-totals": food_log_totals,
}
