"""App journeys: a made-up Player uses the app through the real API, and our sums check the answers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json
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

    def chat(self, message: str) -> dict:
        response = self.client.post("/chat/messages", headers=self.headers, json={"content": message})
        self.outcome.lines.append(f"Player: {message}")
        assert response.status_code == 200, (
            f"chat {message!r}: POST /chat/messages answered {response.status_code}: {response.text[:300]}"
        )
        payloads = [
            json.loads(line.removeprefix("data: "))
            for line in response.text.splitlines()
            if line.startswith("data: ")
        ]
        done = next((payload for payload in payloads if payload.get("done")), None)
        assert done is not None, f"chat {message!r}: missing done frame in SSE stream"
        reply = str(done.get("response_content") or "")
        self.outcome.lines.append("MAYOS: " + reply.replace("\n", "\n       "))
        actions = done.get("actions") or []
        if actions:
            self.outcome.lines.append("  [buttons: " + " | ".join(b["label_en"] for b in actions) + "]")
        return done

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
    shown = app.call("opens personal records", "GET", "/dashboard/personal-records", params={"limit": 100})
    for exercise_id, name, *_ in EXERCISES:
        by_reps, estimated = truth.records([
            [(weight, reps, rpe) for weight, reps, rpe, warm_up in workout[exercise_id] if not warm_up]
            for workout in WORKOUTS
        ])
        rows = [row for row in shown if row["exercise_id"] == exercise_id]
        app.expect(
            f"{name}, best weight by reps",
            sorted((row["reps"], row["value"]) for row in rows if row["record_type"] == "max_weight"),
            sorted(by_reps.items()),
        )
        app.expect(
            f"{name}, estimated one-rep max",
            [row["value"] for row in rows if row["record_type"] == "max_e1rm"],
            [round(estimated, 2)] if estimated else [],
        )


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


def _seed_everyday_program(app: App) -> dict[str, str]:
    """Seed the made-up EVERYDAY Player's program onto this journey's account.

    Returns ``{seed_name: stored_exercise_name}`` from the seeded program.
    """
    from agent.ProgramState import GeneratedProgramSchema, ProgramDaySchema
    from tests.test_808_routing_swaps import _exercise_slot

    stored_names: dict[str, str] = {}
    days = []
    for day_order, (day_name, names) in enumerate(players.PROGRAM.items(), start=1):
        slots = []
        for name in names:
            slot = _exercise_slot(app.store, name)
            stored_names[name] = slot.exercise_name
            slots.append(slot)
        days.append(ProgramDaySchema(day_name=day_name, day_order=day_order, exercises=slots))
    program = GeneratedProgramSchema(
        program_name="Check everyday program",
        split_type="Upper / Lower",
        weekly_frequency=len(days),
        days=days,
    )
    with app.ledger() as ledger:
        ledger.upsert_player_profile({**players.PROFILE, "equipment_access": "Commercial gym"})
        ledger.save_training_program(program.model_dump())
    return stored_names


def _day_sets(program: dict, day_name: str) -> list[tuple[str, int]]:
    from agent.ProgramState import program_exercise_working_sets

    day = next(item for item in program["days"] if item["day_name"] == day_name)
    return [(item["exercise_name"], program_exercise_working_sets(item)) for item in day["exercises"]]


def _exercise_sets(program: dict, day_name: str, exercise_name: str) -> int:
    day = _day_sets(program, day_name)
    match = next(
        (sets for name, sets in day if name.casefold() == exercise_name.casefold()),
        None,
    )
    assert match is not None, (
        f"{exercise_name!r} not found on {day_name!r} day (exercises: {[name for name, _ in day]})"
    )
    return match


def _preview_day_sets(preview: dict, day_name: str) -> list[tuple[str, int]]:
    day = next(item for item in preview["days"] if item["day_name"] == day_name)
    return [(item["name"], int(item["sets"])) for item in day["exercises"]]


def _outcome_lines_between(history: list[dict], preview_text: str, user_text: str) -> list[str]:
    preview_idx = next(
        idx for idx in range(len(history) - 1, -1, -1)
        if history[idx]["role"] == "assistant" and history[idx]["content"].strip() == preview_text.strip()
    )
    user_idx = next(
        idx for idx in range(preview_idx + 1, len(history))
        if history[idx]["role"] == "user" and history[idx]["content"] == user_text
    )
    return [
        item["content"]
        for item in history[preview_idx + 1 : user_idx]
        if item["role"] == "assistant"
    ]


def program_edit_card_outcome(app: App) -> None:
    """#1107: Program edit card confirm/cancel writes one outcome line; open ack keeps edit open."""
    app.outcome.lines.append("  [issue: #1107]")
    app.sign_up()
    stored_names = _seed_everyday_program(app)
    leg_press_name = stored_names["leg press"]
    chest_fly_name = stored_names["Chest Fly"]

    # 1. Confirm with the card, then send a short English acknowledgement.
    before_confirm = app.call("opens the program before confirm", "GET", "/programs/active")
    current_leg_press = _exercise_sets(before_confirm, "Lower", leg_press_name)
    assert current_leg_press != 4, (
        f"case 1 must change {leg_press_name!r} sets, but it is already {current_leg_press}"
    )
    confirm_preview = app.chat("put 4 sets on leg press")
    preview_payload = confirm_preview.get("program_edit_preview")
    assert preview_payload, "expected a program_edit_preview on confirm case"
    decision = app.call(
        "confirms the Program edit with the card button",
        "POST",
        "/chat/program-edit-previews/decision",
        json={"preview_id": preview_payload["id"], "confirm": True},
    )
    ack_after_confirm = app.chat("cool")
    after_confirm = app.call("opens the program after card confirm", "GET", "/programs/active")
    history_after_confirm = app.call("loads chat history after card confirm", "GET", "/chat/history")
    confirm_outcomes = _outcome_lines_between(
        history_after_confirm, confirm_preview["response_content"], "cool"
    )
    app.expect("version after card confirm", after_confirm["version"], before_confirm["version"] + 1)
    app.expect("saved Lower day matches preview", _day_sets(after_confirm, "Lower"), _preview_day_sets(preview_payload, "Lower"))
    app.expect("outcome lines after confirm preview", len(confirm_outcomes), 1)
    app.expect(
        "confirm outcome line wording",
        confirm_outcomes[0] if confirm_outcomes else None,
        "I saved the Program edit as one new version.",
    )
    app.expect("confirm endpoint chat_message", decision.get("chat_message"), "I saved the Program edit as one new version.")
    waiting_confirm = any(
        phrase in str(ack_after_confirm.get("response_content") or "").casefold()
        for phrase in ("not saved", "haven't saved", "confirm or cancel")
    )
    app.expect("reply after confirm claims it is still waiting", waiting_confirm, False)

    # 2. Cancel with the card in Egyptian Arabic, then send a short Arabic acknowledgement.
    before_cancel = app.call("opens the program before cancel", "GET", "/programs/active")
    current_chest_fly_cancel = _exercise_sets(before_cancel, "Upper", chest_fly_name)
    assert current_chest_fly_cancel != 4, (
        f"case 2 must change {chest_fly_name!r} sets, but it is already {current_chest_fly_cancel}"
    )
    cancel_preview = app.chat("خلي Chest Fly ٤ سيتات")
    cancel_payload = cancel_preview.get("program_edit_preview")
    assert cancel_payload, "expected a program_edit_preview on Arabic cancel case"
    cancel_decision = app.call(
        "cancels the Program edit with the card button",
        "POST",
        "/chat/program-edit-previews/decision",
        json={"preview_id": cancel_payload["id"], "confirm": False},
    )
    ack_after_cancel = app.chat("تمام")
    after_cancel = app.call("opens the program after card cancel", "GET", "/programs/active")
    history_after_cancel = app.call("loads chat history after card cancel", "GET", "/chat/history")
    cancel_outcomes = _outcome_lines_between(
        history_after_cancel, cancel_preview["response_content"], "تمام"
    )
    app.expect("version unchanged after card cancel", after_cancel["version"], before_cancel["version"])
    app.expect("Upper day unchanged after card cancel", _day_sets(after_cancel, "Upper"), _day_sets(before_cancel, "Upper"))
    app.expect("outcome lines after cancel preview", len(cancel_outcomes), 1)
    app.expect(
        "cancel outcome line wording",
        cancel_outcomes[0] if cancel_outcomes else None,
        "تمام، ألغيت تعديل البرنامج.",
    )
    app.expect("cancel endpoint chat_message", cancel_decision.get("chat_message"), "تمام، ألغيت تعديل البرنامج.")
    waiting_cancel = any(
        phrase in str(ack_after_cancel.get("response_content") or "")
        for phrase in ("لسه ما حفظتش", "أكد أو ألغِ")
    )
    app.expect("reply after cancel claims it is still waiting", waiting_cancel, False)

    # 3. Acknowledge with a short misspelling while the edit is still open, then type yes.
    before_open_ack = app.call("opens the program before open ack", "GET", "/programs/active")
    current_chest_fly_open = _exercise_sets(before_open_ack, "Upper", chest_fly_name)
    assert current_chest_fly_open != 3, (
        f"case 3 must change {chest_fly_name!r} sets, but it is already {current_chest_fly_open}"
    )
    open_preview = app.chat("make Chest Fly 3 sets")
    open_payload = open_preview.get("program_edit_preview")
    assert open_payload, "expected a program_edit_preview on open-ack case"
    reprompt = app.chat("ncie")
    mid_program = app.call("checks program is still unchanged after open ack", "GET", "/programs/active")
    app.expect("version still unchanged after open ack", mid_program["version"], before_open_ack["version"])
    reprompt_actions = reprompt.get("actions") or []
    app.expect(
        "open-ack reply buttons",
        [action["answer"] for action in reprompt_actions],
        [f"yes {open_payload['id']}", f"no {open_payload['id']}"],
    )
    saved_reply = app.chat("yes")
    after_open_ack = app.call("opens the program after typed yes", "GET", "/programs/active")
    app.expect("version saved after open ack then yes", after_open_ack["version"], before_open_ack["version"] + 1)
    app.expect(
        "saved Upper day matches preview after open ack",
        _day_sets(after_open_ack, "Upper"),
        _preview_day_sets(open_payload, "Upper"),
    )
    app.expect(
        "typed yes outcome wording after open ack",
        saved_reply.get("response_content"),
        "I saved the Program edit as one new version.",
    )


JOURNEYS = {
    "sign-up-and-onboarding": sign_up_and_onboarding,
    "training-volume": training_volume,
    "personal-records": personal_records,
    "weekly-food-cost": weekly_food_cost,
    "food-log-totals": food_log_totals,
    "program-edit-card-outcome": program_edit_card_outcome,
}
