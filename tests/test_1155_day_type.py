"""Nutrition day-type switch, day comparison, prompt flag, supplements and v80 migration (#1155)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from core.meal_generator import TARGET_KEYS, slot_targets
from database import push as push_storage
from database.ledger.nutrition import NutritionPlanVersion
from database.ledger.nutrition_meals import variant_generation_requests
from database.migration_manager import (
    CURRENT_LEDGER_SCHEMA_VERSION,
    apply_lazy_migrations,
    get_ledger_schema_version,
    set_ledger_schema_version,
)
from service import (
    attendance,
    food_log_adherence,
    local_reminders,
    meals,
    nutrition,
    supplements,
)
from service.weight_history import player_local_date as real_player_local_date
from svc.routers import nutrition as nutrition_router
from tests.test_local_reminders import NOW, TODAY as REMINDER_TODAY, push_store  # noqa: F401
from tests.test_meals_api import _enable, _ledger_id, meals_api  # noqa: F401
from tests.test_nutrition_api import _backdate_active_nutrition_plan, api  # noqa: F401


def _set_schedule(db, ledger_id, weekdays, timezone="UTC", effective_from="2026-01-01"):
    with db.open_ledger(ledger_id) as ledger:
        ledger.append_training_schedule(
            ledger_id, list(weekdays), timezone, effective_from, f"{effective_from}T00:00:00+00:00"
        )


def _plan_version_count(db, ledger_id):
    with db.open_ledger(ledger_id) as ledger:
        return ledger.conn.execute("SELECT COUNT(*) FROM nutrition_plan_versions").fetchone()[0]


def test_switch_today_updates_all_nutrition_reads_logs_switched_meal_and_undo_restores(meals_api):  # noqa: F811
    client, db, headers, today = meals_api
    ledger_id = _ledger_id(db)
    _set_schedule(db, ledger_id, [today.isoweekday()])
    initial_meals = _enable(client, headers)

    assert initial_meals["day_type"] == "training_day"
    assert initial_meals["scheduled_day_type"] == "training_day"
    assert initial_meals["day_type_changed"] is False
    assert initial_meals["has_training_schedule"] is True
    assert initial_meals["training_days_prompt_seen"] is False

    initial_nutrition = client.get("/nutrition", headers=headers).json()
    initial_food_log = client.get("/nutrition/food-log", headers=headers).json()
    with db.open_ledger(ledger_id) as ledger:
        initial_targets_for_day = nutrition.targets_for_day(ledger, today)
    training_water = initial_nutrition["targets"]["water_ml"]
    assert initial_nutrition["target_day_type"] == "training_day"
    assert initial_food_log["targets"]["water_ml"] == training_water
    assert initial_targets_for_day["water_ml"] == training_water

    switched = client.put(
        "/nutrition/day-type",
        headers=headers,
        json={"date": today.isoformat(), "day_type": "rest_day"},
    )
    assert switched.status_code == 200, switched.text
    switched_body = switched.json()

    assert switched_body == client.get("/nutrition/meals", headers=headers).json()
    assert switched_body["day_type"] == "rest_day"
    assert switched_body["scheduled_day_type"] == "training_day"
    assert switched_body["day_type_changed"] is True
    assert switched_body["targets"]["water_ml"] == training_water - 500

    rest_nutrition = client.get("/nutrition", headers=headers).json()
    rest_food_log = client.get("/nutrition/food-log", headers=headers).json()
    with db.open_ledger(ledger_id) as ledger:
        rest_targets_for_day = nutrition.targets_for_day(ledger, today)
    assert rest_nutrition["target_day_type"] == "rest_day"
    assert rest_nutrition["targets"]["water_ml"] == training_water - 500
    assert rest_food_log["targets"]["water_ml"] == training_water - 500
    assert rest_targets_for_day["water_ml"] == training_water - 500

    # Logging a meal copies the switched (rest_day) meal's foods.
    rest_breakfast = next(meal for meal in switched_body["meals"] if meal["slot"] == "breakfast")
    logged = client.post(
        "/nutrition/meals/log",
        headers=headers,
        json={
            "slot": "breakfast",
            "entry_date": today.isoformat(),
            "plan_version_id": switched_body["plan_version_id"],
        },
    )
    assert logged.status_code == 201, logged.text
    copied = logged.json()["entries"]
    assert [(item["food_id"], item["grams"]) for item in copied] == [
        (food["id"], food["grams"]) for food in rest_breakfast["foods"]
    ]

    # Undo restores all views; calling DELETE twice is fine.
    undone = client.delete(f"/nutrition/day-type?date={today.isoformat()}", headers=headers)
    assert undone.status_code == 200, undone.text
    undone_again = client.delete(f"/nutrition/day-type?date={today.isoformat()}", headers=headers)
    assert undone_again.status_code == 200, undone_again.text
    assert undone.json() == undone_again.json()
    assert undone.json()["day_type"] == "training_day"
    assert undone.json()["day_type_changed"] is False
    assert client.get("/nutrition", headers=headers).json()["target_day_type"] == "training_day"
    assert client.get("/nutrition/food-log", headers=headers).json()["targets"]["water_ml"] == training_water
    with db.open_ledger(ledger_id) as ledger:
        assert nutrition.targets_for_day(ledger, today)["water_ml"] == training_water


def test_switch_does_not_change_schedule_attendance_or_weekly_streak(meals_api):  # noqa: F811
    client, db, headers, today = meals_api
    ledger_id = _ledger_id(db)
    window_start = today - timedelta(days=14)
    _set_schedule(db, ledger_id, [today.isoweekday()], effective_from=window_start.isoformat())
    now = datetime.combine(today, datetime.min.time(), tzinfo=UTC) + timedelta(hours=12)

    with db.open_ledger(ledger_id) as ledger:
        ledger.conn.execute(
            "INSERT INTO workout_sessions(id, session_date, split_name, started_at) VALUES (?, ?, ?, ?)",
            ("w1", (today - timedelta(days=7)).isoformat(), "Upper", now.isoformat()),
        )
        ledger.conn.commit()

    def _snapshot():
        with db.open_ledger(ledger_id) as ledger:
            versions = ledger.list_training_schedules(ledger_id)
            pauses = ledger.list_training_pauses(ledger_id)
            att = attendance.evaluate_attendance(
                versions=versions,
                pauses=pauses,
                performed_dates=[today - timedelta(days=7)],
                window_start=window_start,
                now=now,
            )
        status = client.get("/dashboard/training-status", headers=headers).json()
        return versions, att, status["weekly_streak"], status["longest_streak"]

    before = _snapshot()
    switched = client.put(
        "/nutrition/day-type",
        headers=headers,
        json={"date": today.isoformat(), "day_type": "rest_day"},
    )
    assert switched.status_code == 200, switched.text
    assert _snapshot() == before


def test_midnight_in_player_timezone_cairo_not_utc(meals_api, monkeypatch):  # noqa: F811
    client, db, headers, _today = meals_api
    ledger_id = _ledger_id(db)
    _set_schedule(db, ledger_id, [1, 2, 3, 4, 5, 6, 7], timezone="Africa/Cairo", effective_from="2026-11-01")

    # 2026-11-16 21:30 UTC == 2026-11-16 23:30 Africa/Cairo.
    current_now = datetime(2026, 11, 16, 21, 30, tzinfo=UTC)
    monkeypatch.setattr(
        nutrition_router,
        "player_local_date",
        lambda ledger, lid: real_player_local_date(ledger, lid, now=current_now),
    )
    switched = client.put(
        "/nutrition/day-type",
        headers=headers,
        json={"date": "2026-11-16", "day_type": "rest_day"},
    )
    assert switched.status_code == 200, switched.text
    assert switched.json()["day_type"] == "rest_day"

    # 2026-11-16 22:30 UTC == 2026-11-17 00:30 Africa/Cairo (still Nov 16 in UTC).
    current_now = datetime(2026, 11, 16, 22, 30, tzinfo=UTC)
    stale_put = client.put(
        "/nutrition/day-type",
        headers=headers,
        json={"date": "2026-11-16", "day_type": "training_day"},
    )
    assert stale_put.status_code == 409
    stale_delete = client.delete("/nutrition/day-type?date=2026-11-16", headers=headers)
    assert stale_delete.status_code == 409

    # Yesterday's stored choice is untouched; today (Nov 17) is back on the schedule.
    with db.open_ledger(ledger_id) as ledger:
        assert ledger.get_nutrition_day_type(date(2026, 11, 16)) == "rest_day"
        assert ledger.get_nutrition_day_type(date(2026, 11, 17)) is None
    next_day = client.get("/nutrition/meals", headers=headers).json()
    assert next_day["date"] == "2026-11-17"
    assert next_day["day_type"] == "training_day"
    assert next_day["day_type_changed"] is False


def test_no_schedule_defaults_to_rest_day_and_allows_switch_and_undo(meals_api):  # noqa: F811
    client, _db, headers, today = meals_api
    initial = client.get("/nutrition/meals", headers=headers).json()
    assert initial["day_type"] == "rest_day"
    assert initial["scheduled_day_type"] == "rest_day"
    assert initial["day_type_changed"] is False
    assert initial["has_training_schedule"] is False

    switched = client.put(
        "/nutrition/day-type",
        headers=headers,
        json={"date": today.isoformat(), "day_type": "training_day"},
    )
    assert switched.status_code == 200, switched.text
    assert switched.json()["day_type"] == "training_day"
    assert switched.json()["scheduled_day_type"] == "rest_day"
    assert switched.json()["day_type_changed"] is True
    assert switched.json()["has_training_schedule"] is False

    undone = client.delete(f"/nutrition/day-type?date={today.isoformat()}", headers=headers)
    assert undone.status_code == 200, undone.text
    assert undone.json()["day_type"] == "rest_day"
    assert undone.json()["day_type_changed"] is False


def test_past_day_keeps_choice_and_computed_adherence_uses_chosen_day_targets(meals_api):  # noqa: F811
    _client, db, _headers, today = meals_api
    ledger_id = _ledger_id(db)
    yesterday = today - timedelta(days=1)
    _set_schedule(db, ledger_id, [yesterday.isoweekday()], effective_from=(yesterday - timedelta(days=7)).isoformat())

    training_targets = {"calories": 2800, "protein_g": 180, "carbs_g": 340, "fat_g": 80, "water_ml": 3500}
    rest_targets = {"calories": 1800, "protein_g": 140, "carbs_g": 160, "fat_g": 65, "water_ml": 2500}
    with db.open_ledger(ledger_id) as ledger:
        with ledger.ledger_transaction():
            ledger.save_nutrition_plan(
                NutritionPlanVersion(
                    goal="maintain",
                    reason={"code": "coach"},
                    intensity=None,
                    daily_activity="mostly_sitting",
                    targets={
                        "daily": training_targets,
                        "training_day": training_targets,
                        "rest_day": rest_targets,
                    },
                    author="Coach",
                    provenance="coach",
                    authority_assignment_id="assign-1",
                )
            )
        _backdate_active_nutrition_plan(ledger, yesterday - timedelta(days=2))
        ledger.set_nutrition_day_type(yesterday, "rest_day")
        ledger.insert_food_log_entry(
            {
                "id": "qa-yesterday",
                "entry_date": yesterday.isoformat(),
                "logged_time": "13:00",
                "meal_label": "lunch",
                "kind": "quick_add",
                "food_id": None,
                "name": "Quick add",
                "arabic_name": None,
                "grams": None,
                "unit": None,
                "quantity": None,
                "portion_label": None,
                "portion_grams": None,
                "nutrients_per_100g": None,
                "nutrients": {"energy_kcal": 1800.0, "protein_g": 140.0, "carbohydrate_g": 160.0, "fat_g": 65.0},
                "created_at": datetime.now(UTC).isoformat(timespec="microseconds"),
            }
        )
        food_log_adherence.recompute_day(ledger, yesterday, today)

        assert nutrition.targets_for_day(ledger, yesterday)["calories"] == 1800
        adherence_rows = ledger.list_nutrition_adherence(yesterday.isoformat(), yesterday.isoformat())
        assert adherence_rows[0]["value"] == "on_target"
        assert adherence_rows[0]["source"] == "computed"


def test_schedule_change_after_switch_does_not_reverse_stored_choice(meals_api):  # noqa: F811
    client, db, headers, today = meals_api
    ledger_id = _ledger_id(db)
    other_weekday = (today.isoweekday() % 7) + 1
    _set_schedule(db, ledger_id, [today.isoweekday()], effective_from=(today - timedelta(days=7)).isoformat())

    switched = client.put(
        "/nutrition/day-type",
        headers=headers,
        json={"date": today.isoformat(), "day_type": "rest_day"},
    )
    assert switched.status_code == 200
    assert switched.json()["day_type"] == "rest_day"

    # Schedule now changes so today is a rest day: stored choice must stay rest_day, not flip.
    _set_schedule(db, ledger_id, [other_weekday], effective_from=today.isoformat())
    after = client.get("/nutrition/meals", headers=headers).json()
    assert after["day_type"] == "rest_day"
    assert after["scheduled_day_type"] == "rest_day"
    assert after["day_type_changed"] is False


def test_choosing_scheduled_type_stores_no_row_and_clears_existing_override(meals_api):  # noqa: F811
    client, db, headers, today = meals_api
    ledger_id = _ledger_id(db)
    _set_schedule(db, ledger_id, [today.isoweekday()])

    same = client.put(
        "/nutrition/day-type",
        headers=headers,
        json={"date": today.isoformat(), "day_type": "training_day"},
    )
    assert same.status_code == 200
    assert same.json()["day_type_changed"] is False
    with db.open_ledger(ledger_id) as ledger:
        count = ledger.conn.execute("SELECT COUNT(*) FROM nutrition_day_types").fetchone()[0]
    assert count == 0

    switched = client.put(
        "/nutrition/day-type",
        headers=headers,
        json={"date": today.isoformat(), "day_type": "rest_day"},
    )
    assert switched.status_code == 200 and switched.json()["day_type_changed"] is True

    back = client.put(
        "/nutrition/day-type",
        headers=headers,
        json={"date": today.isoformat(), "day_type": "training_day"},
    )
    assert back.status_code == 200 and back.json()["day_type_changed"] is False
    with db.open_ledger(ledger_id) as ledger:
        count_after = ledger.conn.execute("SELECT COUNT(*) FROM nutrition_day_types").fetchone()[0]
    assert count_after == 0


@pytest.mark.parametrize("separate_days", [True, False])
def test_coach_plans_allow_switch_without_new_plan_version_and_use_coach_numbers(
    meals_api, monkeypatch, separate_days  # noqa: F811
):
    client, db, headers, today = meals_api
    ledger_id = _ledger_id(db)
    _set_schedule(db, ledger_id, [today.isoweekday()])
    training_targets = {"calories": 2700, "protein_g": 190, "carbs_g": 310, "fat_g": 78, "water_ml": 3500}
    rest_targets = {"calories": 2100, "protein_g": 190, "carbs_g": 180, "fat_g": 68, "water_ml": 2750}
    daily_targets = {"calories": 2400, "protein_g": 185, "carbs_g": 250, "fat_g": 73, "water_ml": 3250}
    targets_payload = (
        {"daily": training_targets, "training_day": training_targets, "rest_day": rest_targets}
        if separate_days
        else {"daily": daily_targets, "training_day": None, "rest_day": None}
    )

    with db.open_ledger(ledger_id) as ledger:
        with ledger.ledger_transaction():
            ledger.save_nutrition_plan(
                NutritionPlanVersion(
                    goal="maintain",
                    reason={"code": "coach"},
                    intensity=None,
                    daily_activity="mostly_sitting",
                    targets=targets_payload,
                    author="Coach",
                    provenance="coach",
                    authority_assignment_id="assign-coach",
                )
            )
    monkeypatch.setattr(db, "get_active_assignment_for_player", lambda _acc: {"assignment_id": "assign-coach"})

    versions_before = _plan_version_count(db, ledger_id)
    before = client.get("/nutrition/meals", headers=headers).json()
    switched = client.put(
        "/nutrition/day-type",
        headers=headers,
        json={"date": today.isoformat(), "day_type": "rest_day"},
    )
    assert switched.status_code == 200, switched.text
    body = switched.json()
    assert _plan_version_count(db, ledger_id) == versions_before
    assert body["plan_version_id"] == before["plan_version_id"]
    assert body["day_type"] == "rest_day"
    assert body["day_type_changed"] is True
    expected = rest_targets if separate_days else daily_targets
    assert body["targets"]["calories"] == expected["calories"]
    assert body["targets"]["water_ml"] == expected["water_ml"]


def test_stale_plan_version_after_first_switch_is_refused_and_put_version_works(meals_api):  # noqa: F811
    client, db, headers, today = meals_api
    ledger_id = _ledger_id(db)
    _set_schedule(db, ledger_id, [today.isoweekday()])
    initial = _enable(client, headers)
    stale_version = initial["plan_version_id"]

    switched = client.put(
        "/nutrition/day-type",
        headers=headers,
        json={"date": today.isoformat(), "day_type": "rest_day"},
    )
    assert switched.status_code == 200, switched.text
    fresh_version = switched.json()["plan_version_id"]
    assert fresh_version > stale_version

    refused = client.post(
        "/nutrition/meals/log",
        headers=headers,
        json={"slot": "breakfast", "entry_date": today.isoformat(), "plan_version_id": stale_version},
    )
    assert refused.status_code == 409

    accepted = client.post(
        "/nutrition/meals/log",
        headers=headers,
        json={"slot": "breakfast", "entry_date": today.isoformat(), "plan_version_id": fresh_version},
    )
    assert accepted.status_code == 201, accepted.text


def test_supplement_reminders_follow_today_day_type_choice_including_during_pause(push_store):  # noqa: F811
    db, account = push_store
    ledger_id = account["ledger_id"]
    push_storage.save_preferences(
        db,
        account["account_id"],
        {
            **push_storage.DEFAULTS,
            "workout_reminders": False,
            "water_interval_minutes": 0,
            "supplement_reminders": True,
            "quiet_start": "22:00",
            "quiet_end": "08:00",
        },
    )
    tomorrow = REMINDER_TODAY + timedelta(days=1)
    with db.open_ledger(ledger_id) as ledger:
        ledger.append_training_schedule(
            ledger_id,
            [REMINDER_TODAY.isoweekday(), tomorrow.isoweekday()],
            "Africa/Cairo",
            "2026-11-01",
            "2026-11-01T00:00:00+00:00",
        )
        supplements.create(
            ledger,
            {
                "name": "Creatine",
                "amount": 5,
                "unit": "g",
                "days": "training_days",
                "times": ["21:00"],
                "cue": "after_training",
                "remind": True,
            },
        )
        supplements.create(
            ledger,
            {
                "name": "Omega-3",
                "amount": 2,
                "unit": "capsule",
                "days": "every_day",
                "times": ["21:00"],
                "cue": "with_meal",
                "remind": True,
            },
        )

    def _supplements_by_date():
        plan = local_reminders.reminder_plan(db, account, NOW)
        by_date: dict[str, set[str]] = {}
        for item in plan["daily"]:
            if item["kind"] == "supplement":
                by_date.setdefault(item["date"], set()).add(item["title"])
        return by_date

    # Rest switch removes today's training-day supplement and leaves tomorrow's; daily unaffected.
    with db.open_ledger(ledger_id) as ledger:
        ledger.set_nutrition_day_type(REMINDER_TODAY, "rest_day")
    after_rest = _supplements_by_date()
    assert after_rest[REMINDER_TODAY.isoformat()] == {"Omega-3"}
    assert after_rest[tomorrow.isoformat()] == {"Creatine", "Omega-3"}

    # During a Schedule pause, switching today to training_day still adds today's training-day supplement.
    with db.open_ledger(ledger_id) as ledger:
        ledger.clear_nutrition_day_type(REMINDER_TODAY)
        ledger.schedule_training_pause(
            ledger_id, REMINDER_TODAY.isoformat(), REMINDER_TODAY.isoformat(), NOW.isoformat()
        )
    paused = _supplements_by_date()
    assert paused[REMINDER_TODAY.isoformat()] == {"Omega-3"}

    with db.open_ledger(ledger_id) as ledger:
        ledger.set_nutrition_day_type(REMINDER_TODAY, "training_day")
    after_training = _supplements_by_date()
    assert after_training[REMINDER_TODAY.isoformat()] == {"Creatine", "Omega-3"}


@pytest.mark.parametrize("meal_count", [2, 3, 4, 5])
@pytest.mark.parametrize("training_time", ["morning", "afternoon", "evening"])
def test_day_comparison_matches_slot_targets_water_and_macros_without_saving_version(
    meals_api, monkeypatch, meal_count, training_time  # noqa: F811
):
    client, db, headers, today = meals_api
    ledger_id = _ledger_id(db)
    _set_schedule(db, ledger_id, [6, 1, 2, 4])

    if meal_count in (3, 4, 5):
        saved = client.put(
            "/nutrition/meal-setup",
            headers=headers,
            json={
                "meal_count": meal_count,
                "training_time": training_time,
                "restrictions": {"allergies": [], "dislikes": [], "vegetarian": False},
            },
        )
        assert saved.status_code == 200, saved.text
        versions_before = _plan_version_count(db, ledger_id)
        response = client.get("/nutrition/day-comparison", headers=headers)
        assert response.status_code == 200, response.text
        body = response.json()
        assert _plan_version_count(db, ledger_id) == versions_before
        with db.open_ledger(ledger_id) as ledger:
            active = ledger.get_active_nutrition_plan()
            requests = variant_generation_requests(ledger, active)
    else:
        # meal_setup table enforces CHECK(meal_count IN (3,4,5)), while MEAL_LAYOUTS supports 2.
        versions_before = _plan_version_count(db, ledger_id)
        with db.open_ledger(ledger_id) as ledger:
            monkeypatch.setattr(
                ledger,
                "get_meal_setup",
                lambda: {
                    "meal_count": 2,
                    "training_time": training_time,
                    "restrictions": {"allergies": [], "dislikes": [], "vegetarian": False, "health_conditions": []},
                },
            )
            body = meals.day_comparison(ledger, today)
            active = ledger.get_active_nutrition_plan()
            requests = variant_generation_requests(ledger, active)
        assert _plan_version_count(db, ledger_id) == versions_before

    assert body["training_days"] == [6, 1, 2, 4]
    assert body["training_time"] == training_time
    training_day = body["days"]["training_day"]
    rest_day = body["days"]["rest_day"]

    for key in ("calories", "protein_g", "carbs_g", "fat_g"):
        assert training_day[key] == rest_day[key]
    assert training_day["water_glasses"] == rest_day["water_glasses"] + 2
    assert training_day["water_ml"] == rest_day["water_ml"] + 500

    for day_type in ("training_day", "rest_day"):
        day = body["days"][day_type]
        req = requests[day_type]
        shown_targets = {key: day[key] for key in TARGET_KEYS}
        expected_slots = [
            {"slot": slot, "carbs_g": round(share["carbs_g"])}
            for slot, share in slot_targets(req, shown_targets).items()
        ]
        assert day["slots"] == expected_slots
        assert abs(sum(slot["carbs_g"] for slot in day["slots"]) - day["carbs_g"]) <= len(day["slots"])


def test_day_comparison_with_enabled_meals_reflects_updated_setup(meals_api):  # noqa: F811
    client, db, headers, _today = meals_api
    ledger_id = _ledger_id(db)
    _set_schedule(db, ledger_id, [6, 1, 2, 4])
    _enable(client, headers)

    saved = client.put(
        "/nutrition/meal-setup",
        headers=headers,
        json={
            "meal_count": 4,
            "training_time": "morning",
            "restrictions": {"allergies": [], "dislikes": [], "vegetarian": False},
        },
    )
    assert saved.status_code == 200, saved.text

    versions_before = _plan_version_count(db, ledger_id)
    response = client.get("/nutrition/day-comparison", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert _plan_version_count(db, ledger_id) == versions_before

    assert body["training_days"] == [6, 1, 2, 4]
    assert body["training_time"] == "morning"
    training_day = body["days"]["training_day"]
    rest_day = body["days"]["rest_day"]
    for key in ("calories", "protein_g", "carbs_g", "fat_g"):
        assert training_day[key] == rest_day[key]
    assert training_day["water_glasses"] == rest_day["water_glasses"] + 2
    assert training_day["water_ml"] == rest_day["water_ml"] + 500

    with db.open_ledger(ledger_id) as ledger:
        active = ledger.get_active_nutrition_plan()
        requests = variant_generation_requests(ledger, active)
    for day_type in ("training_day", "rest_day"):
        day = body["days"][day_type]
        req = requests[day_type]
        shown_targets = {key: day[key] for key in TARGET_KEYS}
        expected_slots = [
            {"slot": slot, "carbs_g": round(share["carbs_g"])}
            for slot, share in slot_targets(req, shown_targets).items()
        ]
        assert day["slots"] == expected_slots
        assert abs(sum(slot["carbs_g"] for slot in day["slots"]) - day["carbs_g"]) <= len(day["slots"])


def test_day_comparison_rejects_coach_plan_and_invalid_day_type_payload(meals_api):  # noqa: F811
    client, db, headers, today = meals_api
    ledger_id = _ledger_id(db)

    bad_type = client.put(
        "/nutrition/day-type",
        headers=headers,
        json={"date": today.isoformat(), "day_type": "cheat_day"},
    )
    assert bad_type.status_code == 422
    extra_field = client.put(
        "/nutrition/day-type",
        headers=headers,
        json={"date": today.isoformat(), "day_type": "rest_day", "extra": True},
    )
    assert extra_field.status_code == 422

    with db.open_ledger(ledger_id) as ledger:
        with ledger.ledger_transaction():
            ledger.save_nutrition_plan(
                NutritionPlanVersion(
                    goal="maintain",
                    reason={"code": "coach"},
                    intensity=None,
                    daily_activity="mostly_sitting",
                    targets={"daily": {"calories": 2200, "protein_g": 160, "carbs_g": 220, "fat_g": 70}},
                    author="Coach",
                    provenance="coach",
                    authority_assignment_id="assign-2",
                )
            )
    comparison = client.get("/nutrition/day-comparison", headers=headers)
    assert comparison.status_code == 409


def test_training_days_prompt_flag_starts_false_becomes_true_and_keeps_first_time(meals_api):  # noqa: F811
    client, db, headers, _today = meals_api
    ledger_id = _ledger_id(db)

    assert client.get("/nutrition/meals", headers=headers).json()["training_days_prompt_seen"] is False

    first = client.post("/nutrition/training-days-prompt/seen", headers=headers)
    assert first.status_code == 204
    assert client.get("/nutrition/meals", headers=headers).json()["training_days_prompt_seen"] is True
    with db.open_ledger(ledger_id) as ledger:
        first_seen_at = ledger.training_days_prompt_seen_at()
    assert first_seen_at is not None

    second = client.post("/nutrition/training-days-prompt/seen", headers=headers)
    assert second.status_code == 204
    with db.open_ledger(ledger_id) as ledger:
        assert ledger.training_days_prompt_seen_at() == first_seen_at


def test_v79_to_v80_migration_keeps_existing_data_and_matches_fresh_schema(meals_api, tmp_path):  # noqa: F811
    _client, db, _headers, today = meals_api
    ledger_id = _ledger_id(db)
    with db.open_ledger(ledger_id) as ledger:
        conn = ledger.conn
        fresh_ddls = {
            name: conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (name,)
            ).fetchone()[0]
            for name in ("nutrition_day_types", "training_days_prompt")
        }
        assert all(fresh_ddls.values())

        # Seed existing data, drop the two new tables, and downgrade version to v79.
        ledger.change_water_glasses(today, 1)
        conn.execute("DROP TABLE nutrition_day_types")
        conn.execute("DROP TABLE training_days_prompt")
        set_ledger_schema_version(conn, 79)
        conn.commit()

        apply_lazy_migrations(conn, "v79-upgrade", tmp_path / "ledgers", tmp_path / "backups")

        assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION == 84
        assert ledger.get_water_glasses(today) == 1
        for name, expected_ddl in fresh_ddls.items():
            assert conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (name,)
            ).fetchone()[0] == expected_ddl
            assert conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] == 0
