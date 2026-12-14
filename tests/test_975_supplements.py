"""Supplements with daily ticks, water and supplement reminders, Sleep hours (#975)."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from database import push as storage
from service import daily_reminders, local_reminders, nutrition, web_push
from tests.test_nutrition_api import api  # noqa: F401
from tests.test_web_push import NOW, push_store  # noqa: F401

WHEY = {"name": "Whey protein", "amount": 1, "unit": "scoop", "times": ["19:00"],
        "food": {"energy_kcal": 120, "protein_g": 24, "carbohydrate_g": 3, "fat_g": 1.5}}
OMEGA = {"name": "Omega-3", "amount": 2, "unit": "capsule", "times": ["09:00", "21:00"]}


def _player(client):
    registered = client.post("/auth/register", json={
        "accept_privacy_policy": True, "trainee_id": "supplement-player", "password": "correct-horse-1"}).json()
    return {"Authorization": f"Bearer {registered['access_token']}"}


def test_add_tick_untick_and_archive_supplements(api):  # noqa: F811
    client, _db = api
    headers = _player(client)

    created = client.post("/supplements", headers=headers, json=OMEGA)
    assert created.status_code == 201
    supplement_id = created.json()["id"]
    listed = client.get("/supplements", headers=headers).json()
    today = listed["entry_date"]
    assert [(item["name"], item["doses"]) for item in listed["supplements"]] == [("Omega-3", [None, None])]

    taken = client.put(f"/supplements/{supplement_id}/doses", headers=headers,
                       json={"entry_date": today, "dose": 1}).json()["supplements"][0]
    assert taken["doses"][0] is None and taken["doses"][1].startswith(today)
    # Ticking twice is harmless.
    assert client.put(f"/supplements/{supplement_id}/doses", headers=headers,
                      json={"entry_date": today, "dose": 1}).status_code == 200
    assert client.put(f"/supplements/{supplement_id}/doses", headers=headers,
                      json={"entry_date": today, "dose": 2}).status_code == 400
    untaken = client.delete(f"/supplements/{supplement_id}/doses", headers=headers,
                            params={"entry_date": today, "dose": 1}).json()["supplements"][0]
    assert untaken["doses"] == [None, None]

    edited = client.put(f"/supplements/{supplement_id}", headers=headers, json={**OMEGA, "amount": 3})
    assert edited.json()["amount"] == 3
    assert client.delete(f"/supplements/{supplement_id}", headers=headers).status_code == 204
    assert client.get("/supplements", headers=headers).json()["supplements"] == []
    assert client.put(f"/supplements/{supplement_id}/doses", headers=headers,
                      json={"entry_date": today, "dose": 0}).status_code == 404


@pytest.mark.parametrize("body", [
    {**OMEGA, "times": [], "cue": None},          # no time and no cue
    {**OMEGA, "unit": "spoon"},
    {**OMEGA, "amount": 0},
    {**OMEGA, "times": ["25:00"]},
    {**OMEGA, "name": ""},
])
def test_invalid_supplements_are_refused(api, body):  # noqa: F811
    client, _db = api
    assert client.post("/supplements", headers=_player(client), json=body).status_code in (400, 422)


def test_a_cue_without_a_time_is_one_daily_tick(api):  # noqa: F811
    client, _db = api
    headers = _player(client)
    client.post("/supplements", headers=headers,
                json={"name": "Creatine", "amount": 5, "unit": "g", "cue": "after_training"})
    assert client.get("/supplements", headers=headers).json()["supplements"][0]["doses"] == [None]


def test_whey_counts_in_the_food_log_and_unticking_removes_it(api):  # noqa: F811
    client, _db = api
    headers = _player(client)
    supplement_id = client.post("/supplements", headers=headers, json=WHEY).json()["id"]
    today = client.get("/supplements", headers=headers).json()["entry_date"]

    client.put(f"/supplements/{supplement_id}/doses", headers=headers, json={"entry_date": today, "dose": 0})
    entries = client.get("/nutrition/food-log", headers=headers, params={"day": today}).json()["entries"]
    assert [(entry["name"], entry["nutrients"]["protein_g"]) for entry in entries] == [("Whey protein", 24)]

    client.delete(f"/supplements/{supplement_id}/doses", headers=headers, params={"entry_date": today, "dose": 0})
    assert client.get("/nutrition/food-log", headers=headers, params={"day": today}).json()["entries"] == []


PREFS = {"quiet_start": "22:00", "quiet_end": "08:00"}


@pytest.mark.parametrize(("prefs", "times"), [
    ({**PREFS, "water_interval_minutes": 120}, ["08:00", "10:00", "12:00", "14:00", "16:00", "18:00", "20:00"]),
    ({**PREFS, "water_interval_minutes": 0}, []),
    # Sleep hours that end mid-morning and start after midnight: 00:30 is still awake time.
    ({"quiet_start": "01:00", "quiet_end": "09:30", "water_interval_minutes": 180},
     ["00:30", "09:30", "12:30", "15:30", "18:30", "21:30"]),
    # No Sleep hours set: a daytime default, never all night.
    ({"quiet_start": "00:00", "quiet_end": "00:00", "water_interval_minutes": 180},
     ["08:00", "11:00", "14:00", "17:00", "20:00"]),
])
def test_water_reminders_run_between_sleep_hours(prefs, times):
    assert [f"{minute // 60:02d}:{minute % 60:02d}" for minute in daily_reminders.water_minutes(prefs)] == times


def _supplement(**values):
    return {"id": "s1", "name": "Omega-3", "amount": 2, "unit": "capsule", "times": ["07:00", "13:00"],
            "cue": None, "days": "every_day", "remind": True, **values}


def _day(**values):
    arguments = dict(supplements=[_supplement()], expected_training_day=True, target_glasses=12,
                     glasses=None, taken=frozenset())
    arguments.update(values)
    prefs = {**PREFS, "water_interval_minutes": 0, "supplement_reminders": True, **arguments.pop("prefs", {})}
    return daily_reminders.day_reminders(date(2026, 12, 3), ZoneInfo("Africa/Cairo"), prefs, "en", **arguments)


def test_supplement_reminders_skip_sleep_hours_taken_doses_and_rest_days():
    # 07:00 falls in Sleep hours (22:00-08:00): skipped, not moved.
    assert [(item["dose"], item["at"].strftime("%H:%M")) for item in _day()] == [(1, "13:00")]
    assert _day(taken={("s1", 1)}) == []
    assert _day(supplements=[_supplement(days="training_days")], expected_training_day=False) == []
    assert _day(supplements=[_supplement(remind=False)]) == []
    assert _day(prefs={"supplement_reminders": False}) == []
    assert _day()[0]["body"] == "2 capsule."


def test_todays_water_reminders_stop_at_the_target():
    prefs = {"water_interval_minutes": 120}
    assert len(_day(prefs=prefs, glasses=5, supplements=[])) == 7
    assert _day(prefs=prefs, glasses=12, supplements=[]) == []


def _set_prefs(db, account, **values):
    storage.save_preferences(db, account["account_id"], {**storage.DEFAULTS, **PREFS, **values})
    with db.open_ledger(account["ledger_id"]) as ledger:
        ledger.append_training_schedule(account["ledger_id"], [1, 2, 3, 4, 5, 6, 7], "Africa/Cairo",
                                        "2026-11-01", "2026-11-01T00:00:00+00:00")


def test_android_plan_carries_water_and_supplements_under_daily(push_store, monkeypatch):  # noqa: F811
    db, account = push_store
    monkeypatch.setattr(nutrition, "targets_for_day", lambda ledger, day: {"water_ml": 3000})
    _set_prefs(db, account, water_interval_minutes=180, notification_language="en")
    with db.open_ledger(account["ledger_id"]) as ledger:
        from service import supplements
        supplements.create(ledger, OMEGA)

    plan = local_reminders.reminder_plan(db, account, NOW)  # 14:00 Cairo

    assert plan["reminders"] == []  # workout reminders stay off
    today = [item for item in plan["daily"] if item["date"] == "2026-11-16"]
    assert [(item["kind"], item["at"][11:16]) for item in today] == [
        ("water", "17:00"), ("water", "20:00"), ("supplement", "21:00")]
    assert {item["date"] for item in plan["daily"]} == {"2026-11-16", "2026-11-17", "2026-11-18"}
    assert today[0]["body"] == "A glass of water now. Today's target: 12 glasses."


def test_web_push_queues_a_due_water_reminder_once_and_drops_late_ones(push_store, monkeypatch):  # noqa: F811
    db, account = push_store
    monkeypatch.setattr(nutrition, "targets_for_day", lambda ledger, day: {"water_ml": 3000})
    _set_prefs(db, account, water_interval_minutes=120)
    at_14_10 = NOW + timedelta(minutes=10)  # 14:10 Cairo; 14:00 is due

    assert web_push.schedule_daily_reminders(db, account, at_14_10) == 1
    assert web_push.schedule_daily_reminders(db, account, at_14_10) == 0
    # An hour later the 14:00 reminder is too late to queue; 16:00 is not due yet.
    assert web_push.schedule_daily_reminders(db, account, NOW + timedelta(minutes=70)) == 0
    storage.save_preferences(db, account["account_id"], {**storage.DEFAULTS, **PREFS})
    assert web_push.schedule_daily_reminders(db, account, NOW + timedelta(hours=2, minutes=5)) == 0


def test_the_assistant_sees_recorded_supplements_but_no_advice(push_store):  # noqa: F811
    db, account = push_store
    with db.open_ledger(account["ledger_id"]) as ledger:
        from service import supplements
        supplements.create(ledger, OMEGA)
        projection = nutrition.assistant_projection(ledger, datetime(2026, 11, 16).date())
    assert projection["supplements"] == [{
        "name": "Omega-3", "amount": 2.0, "unit": "capsule", "times": ["09:00", "21:00"], "cue": None,
        "days": "every_day", "taken_today": 0, "doses_per_day": 2}]
    assert "Never suggest" in projection["supplements_note"]


@pytest.mark.parametrize(("target", "body"), [
    (12, "كوباية ماية دلوقتي. هدف النهارده: 12 كوباية."),
    (8, "كوباية ماية دلوقتي. هدف النهارده: 8 كوبايات."),
])
def test_arabic_water_reminder_counts_glasses_correctly(target, body):
    from service import daily_reminders
    assert daily_reminders._water_copy("ar", target) == ("وقت الماية", body)
