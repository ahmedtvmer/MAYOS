"""Kind push (#983) and the 20-minute session's server side (#984).

Owner rules: only the allowed kinds push, no blame, at most 3 nudges in 7
days, a nudge waits for two good-news pushes, three ignored nudges halve them,
voices with a Strict trial, a streak shield, comeback XP, Tomorrow and Pause
week, and supplements due together as one push.
"""

import json
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from database import push as storage
from service import daily_reminders, fcm_push, kind_push, nudges, self_alerts, web_push
from service.training_status import SHIELD_START, TrainingStatusFacts, compute_training_status
from service.xp import XP_COMEBACK, _comeback
from svc.app import create_app
from svc.dependencies import get_db

ALL_DAYS = [1, 2, 3, 4, 5, 6, 7]
# Tuesday 2026-12-08, 10:30 in Cairo (UTC+2).
NOW = datetime(2026, 12, 8, 8, 30, tzinfo=UTC)


def _event(template, at):
    return {"template_id": template, "created_at": at.isoformat(), "dedupe_key": f"{template}:{at.date()}"}


# --- Rules ------------------------------------------------------------------------


def test_a_first_nudge_goes_and_three_in_seven_days_is_the_cap():
    assert kind_push.nudge_allowed([], NOW, quiet=False)
    events = []
    for days in (6, 4, 2):
        events.append(_event(kind_push.NUDGE_WORKOUT, NOW - timedelta(days=days)))
        # Two good-news pushes after each nudge keep the next one allowed.
        events.append(_event("week_complete", NOW - timedelta(days=days, hours=-1)))
        events.append(_event("record_synced", NOW - timedelta(days=days, hours=-2)))
    assert not kind_push.nudge_allowed(events, NOW, quiet=False)
    # A week later the oldest no longer counts.
    assert kind_push.nudge_allowed(events, NOW + timedelta(days=1, hours=1), quiet=False)


def test_a_nudge_waits_for_two_good_news_pushes():
    events = [_event(kind_push.NUDGE_FOOD, NOW - timedelta(days=3))]
    assert not kind_push.nudge_allowed(events, NOW, quiet=False)
    events.append(_event("rank_reached", NOW - timedelta(days=2)))
    assert not kind_push.nudge_allowed(events, NOW, quiet=False)
    events.append(_event(kind_push.SHIELD_EARNED, NOW - timedelta(days=1)))
    assert kind_push.nudge_allowed(events, NOW, quiet=False)


def test_quieter_nudges_allow_one_a_week():
    events = [_event(kind_push.NUDGE_FOOD, NOW - timedelta(days=3)),
              _event("rank_reached", NOW - timedelta(days=2)), _event("week_complete", NOW - timedelta(days=1))]
    assert kind_push.nudge_allowed(events, NOW, quiet=False)
    assert not kind_push.nudge_allowed(events, NOW, quiet=True)


def test_three_ignored_in_a_row_is_detected_and_one_acted_on_breaks_it():
    nudges_sent = [_event(kind_push.NUDGE_WORKOUT, NOW - timedelta(days=d)) for d in (5, 3, 1)]
    assert kind_push.ignored_in_a_row(nudges_sent, lambda nudge: False)
    assert not kind_push.ignored_in_a_row(nudges_sent, lambda nudge: nudge is nudges_sent[1])
    assert not kind_push.ignored_in_a_row(nudges_sent[:2], lambda nudge: False)


def test_no_push_copy_blames_or_counts_missed_days():
    texts = kind_push.all_copy()
    assert len(texts) > 60
    for text in texts:
        lowered = text.lower()
        for word in kind_push.BLAME_WORDS:
            assert word not in lowered, text


def test_every_voice_has_its_own_nudge_and_buttons_lead_with_20_minutes():
    seen = set()
    for language in ("en", "ar"):
        for voice in kind_push.VOICES:
            message = kind_push.workout_nudge(language, voice, "Push")
            seen.add((language, message["title"]))
            assert [action["url"] for action in message["actions"]] == [kind_push.ROUTE_SHORT,
                                                                       kind_push.ROUTE_TOMORROW]
    assert len(seen) == 6


def test_the_workout_reminder_names_the_day_and_session():
    title, body = kind_push.workout_reminder("en", kind_push.GENTLE, day=date(2026, 12, 8), session_name="Push")
    assert title == "Tuesday is Push day 💪"
    title, _ = kind_push.workout_reminder("ar", kind_push.GENTLE, day=date(2026, 12, 8), session_name="Push")
    assert title == "التلات يوم Push 💪"
    title, body = kind_push.workout_reminder("en", kind_push.GENTLE, day=date(2026, 12, 8),
                                             session_name="Leg day", streak=5)
    assert title == "Leg day today 🔥" and "Week 5" in body


def test_slips_never_push_but_good_news_has_its_title(fresh_store):
    account_id = fresh_store.create_account("kind-news")
    with fresh_store.catalog_transaction(immediate=True):
        assert not web_push.queue_event(fresh_store.catalog_conn, account_id, "self_coach_slip", "slip:1",
                                        NOW.isoformat())
        assert web_push.queue_event(fresh_store.catalog_conn, account_id, "record_synced", "pr:1",
                                    NOW.isoformat())
    with fresh_store.catalog_locked() as conn:
        rows = conn.execute("SELECT payload_json, template_id FROM push_events WHERE account_id=?",
                            (account_id,)).fetchall()
    assert len(rows) == 1
    payload = json.loads(rows[0][0])
    # Notifications default to Egyptian Arabic (#1052).
    assert (payload["title"], payload["body"], rows[0][1]) == ("PR جديد 🏆", "ادخل شوفه 💪", "record_synced")


# --- Nudges in the sweep ------------------------------------------------------------


@pytest.fixture
def lifter(fresh_store):
    account_id = fresh_store.create_account("kind-lifter")
    account = fresh_store.get_account(account_id)
    with fresh_store.open_ledger(account["ledger_id"]) as ledger:
        ledger.append_training_schedule(account["ledger_id"], ALL_DAYS, "Africa/Cairo", "2026-11-01",
                                        "2026-11-01T00:00:00+00:00")
    # English copy here; the Arabic default is covered in test_1052 (#1052).
    storage.save_preferences(fresh_store, account_id, {**storage.DEFAULTS, "timezone": "Africa/Cairo",
                                                       "reminder_time": "08:00",
                                                       "notification_language": "en"})
    return fresh_store, fresh_store.get_account(account_id)


def _train(db, account, day, started="2026-12-01T06:00:00+00:00"):
    with db.open_ledger(account["ledger_id"]) as ledger:
        ledger.conn.execute("INSERT INTO workout_sessions(id, session_date, split_name, started_at) "
                            "VALUES (?, ?, 'Push', ?)", (uuid.uuid4().hex, day, started))
        ledger.conn.commit()


def _log_food(db, account, day):
    with db.open_ledger(account["ledger_id"]) as ledger:
        ledger.insert_food_log_entry({
            "id": uuid.uuid4().hex, "entry_date": day, "logged_time": "12:00", "meal_label": "lunch",
            "kind": "quick_add", "food_id": None, "name": "Rice", "arabic_name": None, "grams": None,
            "unit": None, "quantity": None, "portion_label": None, "portion_grams": None,
            "nutrients_per_100g": None, "nutrients": {"kcal": 130}, "created_at": NOW.isoformat()})
        ledger.conn.commit()


def _nudge_events(db, account):
    with db.catalog_locked() as conn:
        return [(row[0], json.loads(row[1])) for row in conn.execute(
            "SELECT template_id, payload_json FROM push_events WHERE account_id=? AND notification_type='nudges'",
            (account["account_id"],))]


def test_the_workout_nudge_comes_two_hours_after_the_usual_time_once(lifter):
    db, account = lifter
    prefs = storage.preferences(db, account["account_id"])
    # Usual time 08:00 (no workouts yet), so the nudge is due at 10:00 local.
    assert not nudges.workout_nudge(db, account, prefs, NOW - timedelta(hours=1))
    assert nudges.workout_nudge(db, account, prefs, NOW)
    assert not nudges.workout_nudge(db, account, prefs, NOW + timedelta(minutes=10))
    [(template, payload)] = _nudge_events(db, account)
    assert template == kind_push.NUDGE_WORKOUT
    assert payload["title"] == "Busy day? 🙂"
    assert [action["title"] for action in payload["actions"]] == ["20 min", "Tomorrow"]


def test_no_workout_nudge_after_training_today_or_on_a_paused_day(lifter):
    db, account = lifter
    prefs = storage.preferences(db, account["account_id"])
    _train(db, account, "2026-12-08", "2026-12-08T05:00:00+00:00")
    assert not nudges.workout_nudge(db, account, prefs, NOW)


def test_the_food_nudge_goes_in_the_evening_only_when_the_log_is_in_use(lifter):
    db, account = lifter
    prefs = storage.preferences(db, account["account_id"])
    evening = datetime(2026, 12, 8, 18, 15, tzinfo=UTC)  # 20:15 Cairo, 2 h before 22:00
    assert not nudges.food_nudge(db, account, prefs, evening)  # never used the Food log
    _log_food(db, account, "2026-12-06")
    assert nudges.food_nudge(db, account, prefs, evening)
    [(template, payload)] = _nudge_events(db, account)
    assert template == kind_push.NUDGE_FOOD and payload["title"] == "What did you eat today?"


def test_a_second_nudge_waits_for_good_news(lifter):
    db, account = lifter
    prefs = storage.preferences(db, account["account_id"])
    assert nudges.workout_nudge(db, account, prefs, NOW)
    assert not nudges.workout_nudge(db, account, prefs, NOW + timedelta(days=1))
    for key, event in (("pr:1", "record_synced"), ("week:1", "week_complete")):
        with db.catalog_transaction(immediate=True):
            web_push.queue_event(db.catalog_conn, account["account_id"], event, key,
                                 (NOW + timedelta(hours=3)).isoformat())
    assert nudges.workout_nudge(db, account, prefs, NOW + timedelta(days=1))


def test_three_ignored_nudges_go_quieter_and_say_so_on_home(lifter):
    db, account = lifter
    with db.catalog_transaction(immediate=True):
        for day in (3, 5, 7):
            web_push.queue_message(db.catalog_conn, account["account_id"], f"nudge-workout:2026-12-0{day}",
                                   "nudges", kind_push.workout_nudge("en", "gentle", "Push"),
                                   f"2026-12-0{day}T10:00:00+00:00", kind_push.NUDGE_WORKOUT)
    assert nudges.update_quiet(db, account, storage.preferences(db, account["account_id"]), NOW)
    prefs = storage.preferences(db, account["account_id"])
    assert prefs["nudges_quiet"] and not prefs["nudges_quiet_seen"]
    assert [alert["kind"] for alert in self_alerts.open_alerts(db, account)][-1] == self_alerts.QUIETER
    assert self_alerts.dismiss(db, account, self_alerts.QUIETER)
    assert self_alerts.QUIETER not in [alert["kind"] for alert in self_alerts.open_alerts(db, account)]


def test_training_after_a_nudge_counts_as_acting_on_it(lifter):
    db, account = lifter
    with db.catalog_transaction(immediate=True):
        for day in (3, 5, 7):
            web_push.queue_message(db.catalog_conn, account["account_id"], f"nudge-workout:2026-12-0{day}",
                                   "nudges", kind_push.workout_nudge("en", "gentle", "Push"),
                                   f"2026-12-0{day}T10:00:00+00:00", kind_push.NUDGE_WORKOUT)
    _train(db, account, "2026-12-06")  # the day after the second nudge
    assert not nudges.update_quiet(db, account, storage.preferences(db, account["account_id"]), NOW)


# --- Voices and the Strict trial ---------------------------------------------------


@pytest.fixture
def api(fresh_store, monkeypatch):
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("JWT_SECRET", "test-secret-key-0123456789abcdef")
    from svc.rate_limit import limiter

    limiter._storage.reset()
    app = create_app()
    app.dependency_overrides[get_db] = lambda: fresh_store
    with TestClient(app) as client:
        response = client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "kind-api",
                                                       "password": "correct-horse-1"})
        assert response.status_code == 201, response.text
        headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
        account = fresh_store.get_active_account_by_username("kind-api")
        yield client, fresh_store, fresh_store.get_account(account["account_id"]), headers
    limiter._storage.reset()


def test_strict_starts_a_trial_asks_after_two_weeks_and_returns_to_gentle_unanswered(api):
    client, db, account, headers = api
    prefs = client.post("/push/voice", headers=headers, json={"voice": "strict"}).json()
    assert prefs["voice"] == "strict" and prefs["voice_trial_started"]
    started = datetime.fromisoformat(prefs["voice_trial_started"])
    storage.update_preferences(db, account["account_id"], quiet_start="00:00", quiet_end="00:00",
                               notification_language="en")
    prefs = storage.preferences(db, account["account_id"])
    assert not nudges.strict_trial(db, account, prefs, started + timedelta(days=13))
    assert nudges.strict_trial(db, account, prefs, started + timedelta(days=14))
    with db.catalog_locked() as conn:
        payload = json.loads(conn.execute("SELECT payload_json FROM push_events WHERE template_id=?",
                                          (kind_push.STRICT_TRIAL,)).fetchone()[0])
    assert [action["title"] for action in payload["actions"]] == ["Keep Strict", "Gentle"]
    prefs = storage.preferences(db, account["account_id"])
    nudges.strict_trial(db, account, prefs, started + timedelta(days=17))
    prefs = storage.preferences(db, account["account_id"])
    assert prefs["voice"] == "gentle" and prefs["voice_returned"]
    assert self_alerts.VOICE_RETURNED in [alert["kind"] for alert in self_alerts.open_alerts(db, account)]


def test_keep_strict_after_the_question_ends_the_trial(api):
    client, db, account, headers = api
    client.post("/push/voice", headers=headers, json={"voice": "strict"})
    storage.update_preferences(db, account["account_id"], voice_trial_asked=NOW.isoformat())
    prefs = client.post("/push/voice", headers=headers, json={"voice": "strict"}).json()
    assert prefs["voice"] == "strict" and prefs["voice_trial_started"] is None


def test_older_apps_send_the_whole_map_back_and_the_voice_is_kept(api):
    client, db, account, headers = api
    client.post("/push/voice", headers=headers, json={"voice": "buddy"})
    status = client.get("/push", headers=headers).json()
    body = {**status["preferences"], "voice": "strict", "water_interval_minutes": 120}
    response = client.put("/push/preferences", headers=headers, json=body)
    assert response.status_code == 200, response.text
    assert response.json()["voice"] == "buddy" and response.json()["water_interval_minutes"] == 120


# --- Tomorrow and Pause week ----------------------------------------------------------


def test_tomorrow_pauses_today_and_refuses_once_trained(api):
    client, db, account, headers = api
    response = client.post("/nudges/tomorrow", headers=headers)
    assert response.status_code == 200, response.text
    pause = response.json()["pause"]
    assert pause["starts_on"] == pause["ends_on"]
    with db.open_ledger(account["ledger_id"]) as ledger:
        today = pause["starts_on"]
        ledger.conn.execute("INSERT INTO workout_sessions(id, session_date, split_name, started_at) "
                            "VALUES ('s1', ?, 'Push', ?)", (today, NOW.isoformat()))
        ledger.conn.commit()
    assert client.post("/nudges/tomorrow", headers=headers).status_code == 409


def test_pause_week_covers_the_whole_week_when_nothing_was_trained(api):
    client, _, _, headers = api
    pause = client.post("/nudges/pause-week", headers=headers).json()["pause"]
    starts, ends = date.fromisoformat(pause["starts_on"]), date.fromisoformat(pause["ends_on"])
    assert starts.weekday() == 5 and (ends - starts).days == 6


# --- Streak shield and comeback XP ------------------------------------------------------


def _facts(performed, today, frequency=3):
    versions = [{"weekdays": [6, 7, 1], "effective_from": "2026-11-01", "created_at": "2026-11-01"}]
    return TrainingStatusFacts(versions=versions, pauses=[], performed_dates=performed,
                               weekly_frequency=frequency, local_today=today, mayos_workouts=len(performed))


def _full_week(week_start):
    # Saturday, Sunday, Monday: every planned day of that week.
    return [(week_start + timedelta(days=offset)).isoformat() for offset in (0, 1, 2)]


def test_two_full_weeks_earn_a_shield_that_saves_an_empty_week():
    first, second, empty = SHIELD_START, SHIELD_START + timedelta(days=7), SHIELD_START + timedelta(days=14)
    performed = _full_week(first) + _full_week(second)
    status = compute_training_status(_facts(performed, empty + timedelta(days=1)))
    assert status.streak_shields == 1 and status.shield_earned_week == second.isoformat()
    after = compute_training_status(_facts(performed, empty + timedelta(days=8)))
    assert after.streak_shields == 0 and after.shield_used_week == empty.isoformat()
    assert after.weekly_streak == 2


def test_without_a_shield_an_empty_week_breaks_the_streak():
    first = SHIELD_START
    performed = _full_week(first)[:1]  # one workout: not a full week
    status = compute_training_status(_facts(performed, first + timedelta(days=15)))
    assert status.streak_shields == 0 and status.weekly_streak == 0


def test_comeback_xp_after_a_week_off_only_from_the_release():
    assert XP_COMEBACK == 50
    assert _comeback("2026-12-20", {"2026-12-10"})
    assert not _comeback("2026-12-15", {"2026-12-10"})
    assert not _comeback("2026-12-20", set())
    assert not _comeback("2026-11-20", {"2026-11-01"})


# --- Supplements due together -----------------------------------------------------------


def _reminder(kind, hour, minute=0, **extra):
    at = datetime(2026, 12, 8, hour, minute, tzinfo=UTC)
    base = {"kind": kind, "date": "2026-12-08", "at": at, "key": f"{kind}:{hour}{minute}", "url": "/nutrition",
            "action_label": "Taken", "later_label": "Later", "sleep_at": at}
    return {**base, **extra}


def test_supplements_due_together_and_water_within_30_minutes_come_as_one():
    reminders = [
        _reminder("supplement", 9, title="Omega-3", body="2 capsule.", supplement_id="a", dose=0),
        _reminder("supplement", 9, title="Creatine", body="5 g.", supplement_id="b", dose=0),
        _reminder("supplement", 13, title="Vitamin D", body="1 capsule, with a meal.", supplement_id="c", dose=0),
        _reminder("water", 13, 20, title="Time for water", body="A glass of water now."),
        _reminder("water", 15, title="Time for water", body="A glass of water now."),
    ]
    grouped = daily_reminders.grouped(reminders, "en")
    assert [item["kind"] for item in grouped] == ["group", "group", "water"]
    morning, lunch, _ = grouped
    assert morning["title"] == "Morning supplements 💊" and morning["body"] == "Omega-3 · Creatine"
    assert morning["doses"] == [{"supplement_id": "a", "dose": 0}, {"supplement_id": "b", "dose": 0}]
    assert morning["action_label"] == "All taken" and not morning["water"]
    assert lunch["title"] == "Vitamin D + water 💧" and lunch["water"]
    assert lunch["body"] == "1 capsule, with a meal, and a glass of water."
    assert lunch["action_label"] == "Done"


def test_older_android_builds_keep_one_reminder_per_supplement():
    from service import local_reminders

    assert local_reminders.GROUPED_FROM_BUILD == 13


# --- FCM buttons ------------------------------------------------------------------------


def test_a_push_with_buttons_goes_as_a_data_message():
    message = fcm_push.message_for("token-1", {**kind_push.workout_nudge("en", "gentle", "Push"), "tag": "t1"})
    body = message["message"]
    assert "notification" not in body
    assert body["data"]["title"] == "Busy day? 🙂"
    assert [action["url"] for action in json.loads(body["data"]["actions"])] == [
        kind_push.ROUTE_SHORT, kind_push.ROUTE_TOMORROW]
    plain = fcm_push.message_for("token-1", {"title": "MAYOS", "body": "Hi", "url": "/home", "tag": "t2"})
    assert plain["message"]["notification"] == {"title": "MAYOS", "body": "Hi"}


def test_reminders_the_phone_schedules_never_also_come_through_fcm(fresh_store):
    account_id = fresh_store.create_account("kind-fcm")
    storage.subscribe(fresh_store, account_id, "android-1", "f" * 40, {}, NOW.isoformat(), storage.FCM)
    with fresh_store.catalog_transaction(immediate=True):
        for key, kind in (("w:1", "water_reminders"), ("s:1", "supplement_reminders"), ("n:1", "nudges")):
            storage.enqueue(fresh_store.catalog_conn, account_id, key, kind,
                            {"title": "t", "body": "b", "url": "/home"}, NOW.isoformat())
    with fresh_store.catalog_locked() as conn:
        types = [row[0] for row in conn.execute(
            "SELECT e.notification_type FROM push_deliveries d JOIN push_events e USING(event_id)")]
    assert types == ["nudges"]


def test_a_tap_on_the_message_itself_offers_the_same_choices_in_the_app():
    # iPhone web push shows no buttons: the tap opens the app's own choice.
    assert kind_push.workout_nudge("en", "gentle", "Push")["url"] == kind_push.ROUTE_CHOOSE_WORKOUT
    assert kind_push.strict_trial_question("ar")["url"] == kind_push.ROUTE_CHOOSE_VOICE
