"""Moved workouts ('Tomorrow' -> moved_to) and workout/water reminder spacing (#1196)."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from agent import player_card
from database import push as storage
from database.migration_manager import (
    CURRENT_LEDGER_SCHEMA_VERSION,
    apply_lazy_migrations,
    get_ledger_schema_version,
    set_ledger_schema_version,
)
from service import (
    attendance,
    local_reminders,
    nudges,
    nutrition,
    schedule as schedule_service,
    training_status,
    web_push,
)
from service.attendance import evaluate_attendance, is_expected_day
from service.daily_reminders import WORKOUT_REMINDER_GAP
from svc.app import create_app
from svc.dependencies import get_db
from tests.test_web_push import push_store  # noqa: F401

# Schedule Mon (1), Wed (3), Sat (6) in Africa/Cairo (UTC+2).
# 2026-12-09 is a Wednesday; 2026-12-10 is Thursday; 2026-12-11 is Friday; 2026-12-16 is next Wednesday.
MON = date(2026, 12, 7)
TUE = date(2026, 12, 8)
WED = date(2026, 12, 9)
THU = date(2026, 12, 10)
FRI = date(2026, 12, 11)
SAT = date(2026, 12, 12)
NEXT_WED = date(2026, 12, 16)
CAIRO = ZoneInfo("Africa/Cairo")


def _cairo_utc(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=CAIRO).astimezone(UTC)


def _freeze_schedule_now(monkeypatch, fixed_utc: datetime) -> None:
    class _FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed_utc if tz is None else fixed_utc.astimezone(tz)

    monkeypatch.setattr(schedule_service, "datetime", _FrozenDateTime)


def _set_schedule(db, ledger_id: str, weekdays: list[int], timezone: str = "Africa/Cairo") -> None:
    with db.open_ledger(ledger_id) as ledger:
        ledger.append_training_schedule(
            ledger_id, weekdays, timezone, "2026-11-01", "2026-11-01T00:00:00+00:00"
        )


def _log_workout(db, ledger_id: str, day: date, session_id: str | None = None) -> None:
    with db.open_ledger(ledger_id) as ledger:
        ledger.conn.execute(
            "INSERT INTO workout_sessions(id, session_date, split_name, started_at) "
            "VALUES (?, ?, 'Push', ?)",
            (session_id or f"s-{day.isoformat()}", day.isoformat(), _cairo_utc(day, 18, 0).isoformat()),
        )
        ledger.conn.commit()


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
        response = client.post(
            "/auth/register",
            json={
                "accept_privacy_policy": True,
                "trainee_id": "mover",
                "password": "correct-horse-1",
            },
        )
        assert response.status_code == 201, response.text
        headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
        account = fresh_store.get_active_account_by_username("mover")
        yield client, fresh_store, fresh_store.get_account(account["account_id"]), headers
    limiter._storage.reset()


# --- Part 1: Production scenario & end-to-end moved workout --------------------------------


def test_production_scenario_wednesday_moved_to_thursday(api, monkeypatch):
    """Mon/Wed/Sat schedule, Wednesday 'Tomorrow' -> Thursday is a training day everywhere."""
    client, db, account, headers = api
    ledger_id = account["ledger_id"]
    _set_schedule(db, ledger_id, [1, 3, 6], "Africa/Cairo")
    storage.save_preferences(
        db,
        account["account_id"],
        {
            **storage.DEFAULTS,
            "workout_reminders": True,
            "reminder_time": "18:00",
            "quiet_start": "22:00",
            "quiet_end": "08:00",
            "slip_alerts": True,
            "timezone": "Africa/Cairo",
        },
    )

    with db.open_ledger(ledger_id) as ledger:
        schedules_before = ledger.list_training_schedules(ledger_id)

    # Wednesday 2026-12-09 at 19:00 Cairo: Player taps "Tomorrow".
    _freeze_schedule_now(monkeypatch, _cairo_utc(WED, 19, 0))
    resp = client.post("/nudges/tomorrow", headers=headers)
    assert resp.status_code == 200, resp.text
    pause = resp.json()["pause"]
    assert pause["starts_on"] == WED.isoformat()
    assert pause["ends_on"] == WED.isoformat()
    assert pause["moved_to"] == THU.isoformat()

    # Weekly schedule rows are untouched.
    with db.open_ledger(ledger_id) as ledger:
        assert ledger.list_training_schedules(ledger_id) == schedules_before
        versions = ledger.list_training_schedules(ledger_id)
        pauses = ledger.list_training_pauses(ledger_id)

        # Attendance / is_expected_day: Wed not expected, Thu expected, Fri rest, next Wed normal.
        assert not is_expected_day(versions, pauses, WED)
        assert is_expected_day(versions, pauses, THU)
        assert not is_expected_day(versions, pauses, FRI)
        assert is_expected_day(versions, pauses, NEXT_WED)

        # Nutrition day types: Wed is rest, Thu is training, Fri is rest, next Wed is training.
        assert nutrition.scheduled_day_type(ledger, WED) == "rest_day"
        assert nutrition.scheduled_day_type(ledger, THU) == "training_day"
        assert nutrition.scheduled_day_type(ledger, FRI) == "rest_day"
        assert nutrition.scheduled_day_type(ledger, NEXT_WED) == "training_day"

    # Web Push workout reminder: not on Wed, fires on Thu, not on Fri.
    assert not web_push.schedule_reminder(db, account, _cairo_utc(WED, 18, 5))
    assert web_push.schedule_reminder(db, account, _cairo_utc(THU, 18, 5))
    assert not web_push.schedule_reminder(db, account, _cairo_utc(FRI, 18, 5))

    # Android local reminder plan on Wed morning includes Thu (not Wed, not Fri) and next Wed.
    plan = local_reminders.reminder_plan(db, account, _cairo_utc(WED, 10, 0))
    plan_dates = [item["date"] for item in plan["reminders"]]
    assert WED.isoformat() not in plan_dates
    assert THU.isoformat() in plan_dates
    assert FRI.isoformat() not in plan_dates
    assert NEXT_WED.isoformat() in plan_dates

    # Workout nudge: not on Wed, fires on Thu (2 hours after 18:00 -> 20:00).
    prefs = storage.preferences(db, account["account_id"])
    assert not nudges.workout_nudge(db, account, prefs, _cairo_utc(WED, 20, 10))
    assert nudges.workout_nudge(db, account, prefs, _cairo_utc(THU, 20, 10))

    # Attendance evaluation on Saturday: Wednesday is NOT missed.
    ev = evaluate_attendance(
        versions=versions,
        pauses=pauses,
        performed_dates=[MON.isoformat(), THU.isoformat()],
        window_start=MON,
        now=_cairo_utc(SAT, 12, 0),
    )
    assert WED not in ev.expected_days
    assert THU in ev.expected_days
    assert WED not in ev.missed_days
    assert THU in ev.satisfied_days

    # API: GET /profile/schedule on Thursday still includes the pause (moved_to >= today).
    _freeze_schedule_now(monkeypatch, _cairo_utc(THU, 10, 0))
    sched_resp = client.get("/profile/schedule", headers=headers)
    assert sched_resp.status_code == 200, sched_resp.text
    assert len(sched_resp.json()["pauses"]) == 1
    assert sched_resp.json()["pauses"][0]["moved_to"] == THU.isoformat()

    pauses_resp = client.get("/profile/schedule/pauses", headers=headers)
    assert pauses_resp.status_code == 200, pauses_resp.text
    assert pauses_resp.json()["pauses"][0]["moved_to"] == THU.isoformat()


def test_moved_day_attendance_satisfaction_miss_and_weekly_streak():
    versions = [{"weekdays": [1, 3, 6], "timezone": "UTC", "effective_from": "2026-11-01", "created_at": "2026-11-01"}]
    pauses = [{"starts_on": WED.isoformat(), "ends_on": WED.isoformat(), "moved_to": THU.isoformat()}]

    # Training on the moved day satisfies it.
    ev_done = evaluate_attendance(
        versions=versions,
        pauses=pauses,
        performed_dates=[MON.isoformat(), THU.isoformat(), SAT.isoformat()],
        window_start=MON,
        now=datetime(2026, 12, 14, 12, 0, tzinfo=UTC),
    )
    assert ev_done.missed_days == ()
    assert THU in ev_done.satisfied_days

    # Not training on the moved day makes it missed once grace period (Thu + 2 days = Sat) passes.
    ev_missed = evaluate_attendance(
        versions=versions,
        pauses=pauses,
        performed_dates=[MON.isoformat(), SAT.isoformat()],
        window_start=MON,
        now=datetime(2026, 12, 14, 12, 0, tzinfo=UTC),
    )
    assert ev_missed.missed_days == (THU,)
    assert WED not in ev_missed.missed_days

    # Weekly streak treats the Sat-to-Fri week correctly (week of Dec 5..Dec 11 has Sat Dec 5, Mon Dec 7, Thu Dec 10 = 3).
    week_start = date(2026, 12, 5)
    facts = training_status.TrainingStatusFacts(
        versions=versions,
        pauses=pauses,
        performed_dates=[date(2026, 12, 5).isoformat(), MON.isoformat(), THU.isoformat()],
        weekly_frequency=3,
        local_today=FRI,
        mayos_workouts=3,
    )
    status = training_status.compute_training_status(facts)
    assert status.week_start == week_start
    assert status.week_target == 3
    assert status.week_done == 3
    assert status.weekly_streak == 1


def test_tomorrow_edge_cases_idempotent_chain_already_scheduled_logged_rest_busy_tz(api, monkeypatch):
    client, db, account, headers = api
    ledger_id = account["ledger_id"]
    _set_schedule(db, ledger_id, [1, 3, 6], "Africa/Cairo")

    # 1. Rest day (Tuesday) -> returns 200, stores today..today with moved_to=tomorrow.
    _freeze_schedule_now(monkeypatch, _cairo_utc(TUE, 12, 0))
    rest_resp = client.post("/nudges/tomorrow", headers=headers)
    assert rest_resp.status_code == 200, rest_resp.text
    assert rest_resp.json()["pause"]["starts_on"] == TUE.isoformat()
    assert rest_resp.json()["pause"]["ends_on"] == TUE.isoformat()
    assert rest_resp.json()["pause"]["moved_to"] == WED.isoformat()
    # Pressing twice on the rest day returns the same row.
    rest_again = client.post("/nudges/tomorrow", headers=headers)
    assert rest_again.status_code == 200
    assert rest_again.json()["pause"]["pause_id"] == rest_resp.json()["pause"]["pause_id"]
    with db.open_ledger(ledger_id) as ledger:
        assert len(ledger.list_training_pauses(ledger_id)) == 1
        # Even on a schedule where tomorrow wasn't scheduled (e.g. Mon-only, Tue->Wed),
        # moved_to makes tomorrow expected.
        mon_only = [{"weekdays": [1], "timezone": "Africa/Cairo", "effective_from": "2026-11-01", "created_at": "2026-11-01"}]
        assert is_expected_day(mon_only, ledger.list_training_pauses(ledger_id), WED)

    # 2. Wednesday pressed twice -> returns existing move, no second row.
    _freeze_schedule_now(monkeypatch, _cairo_utc(WED, 12, 0))
    first = client.post("/nudges/tomorrow", headers=headers)
    second = client.post("/nudges/tomorrow", headers=headers)
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["pause"]["pause_id"] == second.json()["pause"]["pause_id"]
    with db.open_ledger(ledger_id) as ledger:
        assert len(ledger.list_training_pauses(ledger_id)) == 2

    # 3. Thursday pressed again -> moves Thursday to Friday; only Friday is expected.
    _freeze_schedule_now(monkeypatch, _cairo_utc(THU, 12, 0))
    chain = client.post("/nudges/tomorrow", headers=headers)
    assert chain.status_code == 200, chain.text
    assert chain.json()["pause"]["starts_on"] == THU.isoformat()
    assert chain.json()["pause"]["moved_to"] == FRI.isoformat()
    with db.open_ledger(ledger_id) as ledger:
        versions = ledger.list_training_schedules(ledger_id)
        pauses = ledger.list_training_pauses(ledger_id)
        assert not is_expected_day(versions, pauses, WED)
        assert not is_expected_day(versions, pauses, THU)
        assert is_expected_day(versions, pauses, FRI)
        assert nutrition.scheduled_day_type(ledger, THU) == "rest_day"
        assert nutrition.scheduled_day_type(ledger, FRI) == "training_day"

    # 4. Already logged on Friday -> 409.
    _log_workout(db, ledger_id, FRI)
    _freeze_schedule_now(monkeypatch, _cairo_utc(FRI, 19, 0))
    assert client.post("/nudges/tomorrow", headers=headers).status_code == 409

    # 5. Tomorrow already scheduled (Fri moved to Sat when Sat is already scheduled) -> one expected day, never two.
    versions_sat = [{"weekdays": [5, 6], "timezone": "UTC", "effective_from": "2026-11-01", "created_at": "2026-11-01"}]
    pauses_sat = [{"starts_on": FRI.isoformat(), "ends_on": FRI.isoformat(), "moved_to": SAT.isoformat()}]
    ev = evaluate_attendance(
        versions=versions_sat,
        pauses=pauses_sat,
        performed_dates=[],
        window_start=FRI,
        now=datetime(2026, 12, 13, 12, 0, tzinfo=UTC),
    )
    assert ev.expected_days == (SAT,)

    # 6. Busy week pause covering a moved day wins; calling /nudges/tomorrow returns 200 and the pause still wins.
    busy_pauses = [
        {"starts_on": WED.isoformat(), "ends_on": WED.isoformat(), "moved_to": THU.isoformat()},
        {"starts_on": THU.isoformat(), "ends_on": FRI.isoformat(), "moved_to": None},
    ]
    assert not is_expected_day(versions, busy_pauses, THU)


def test_player_card_status_line_for_moved_workout(api, monkeypatch):
    _client, db, account, _headers = api
    ledger_id = account["ledger_id"]
    with db.open_ledger(ledger_id) as ledger:
        ledger.schedule_training_pause(
            ledger_id,
            WED.isoformat(),
            WED.isoformat(),
            _cairo_utc(WED, 12, 0).isoformat(),
            moved_to=THU.isoformat(),
        )
        # Day of the move itself uses "workout moved from X to Y".
        on_wed = player_card._status_line(ledger, WED)
        assert on_wed is not None and f"workout moved from {WED.isoformat()} to {THU.isoformat()}" in on_wed

        # Day after the move still shows "workout moved from X to Y".
        on_thu = player_card._status_line(ledger, THU)
        assert on_thu is not None and f"workout moved from {WED.isoformat()} to {THU.isoformat()}" in on_thu

        # With MOVED_WORKOUTS_ENABLED=0, day of the move renders as an ordinary pause line,
        # and the day after no longer includes it.
        monkeypatch.setenv("MOVED_WORKOUTS_ENABLED", "0")
        off_wed = player_card._status_line(ledger, WED)
        assert off_wed is not None
        assert f"training pause active {WED.isoformat()} to {WED.isoformat()}" in off_wed
        assert "workout moved" not in off_wed
        off_thu = player_card._status_line(ledger, THU)
        assert off_thu is None or "workout moved" not in off_thu


def test_tomorrow_uses_player_local_date_when_different_from_utc(api, monkeypatch):
    """At 2026-12-10 02:00 UTC, Pacific/Honolulu (UTC-10) is still Wednesday 2026-12-09 16:00."""
    client, db, account, headers = api
    ledger_id = account["ledger_id"]
    _set_schedule(db, ledger_id, [3], "Pacific/Honolulu")  # Wednesdays only

    # UTC is Thursday 2026-12-10 02:00, Honolulu local is Wednesday 2026-12-09 16:00.
    _freeze_schedule_now(monkeypatch, datetime(2026, 12, 10, 2, 0, tzinfo=UTC))
    resp = client.post("/nudges/tomorrow", headers=headers)
    assert resp.status_code == 200, resp.text
    pause = resp.json()["pause"]
    assert pause["starts_on"] == "2026-12-09"
    assert pause["ends_on"] == "2026-12-09"
    assert pause["moved_to"] == "2026-12-10"


def test_nutrition_ordinary_pause_and_player_day_type_choice_keep_winning(api):
    _client, db, account, _headers = api
    ledger_id = account["ledger_id"]
    _set_schedule(db, ledger_id, [1, 3, 6], "Africa/Cairo")

    with db.open_ledger(ledger_id) as ledger:
        # Ordinary pause on Monday keeps Monday as a training day in Nutrition.
        ledger.schedule_training_pause(
            ledger_id, MON.isoformat(), MON.isoformat(), _cairo_utc(MON, 8, 0).isoformat()
        )
        assert nutrition.scheduled_day_type(ledger, MON) == "training_day"

        # Moved Wednesday -> Thursday: Wed becomes rest, Thu becomes training.
        ledger.schedule_training_pause(
            ledger_id,
            WED.isoformat(),
            WED.isoformat(),
            _cairo_utc(WED, 8, 0).isoformat(),
            moved_to=THU.isoformat(),
        )
        assert nutrition.scheduled_day_type(ledger, WED) == "rest_day"
        assert nutrition.scheduled_day_type(ledger, THU) == "training_day"

        # Player's own day-type choice (#1155) overrides the moved day.
        ledger.set_nutrition_day_type(THU, "rest_day")
        assert nutrition.day_type_for_day(ledger, THU) == "rest_day"
        ledger.set_nutrition_day_type(WED, "training_day")
        assert nutrition.day_type_for_day(ledger, WED) == "training_day"


def test_moved_workouts_switch_off_restores_old_behaviour_and_ignores_moved_to(api, monkeypatch):
    client, db, account, headers = api
    ledger_id = account["ledger_id"]
    _set_schedule(db, ledger_id, [1, 3, 6], "Africa/Cairo")

    # Create a moved workout while enabled.
    _freeze_schedule_now(monkeypatch, _cairo_utc(WED, 12, 0))
    resp = client.post("/nudges/tomorrow", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["pause"]["moved_to"] == THU.isoformat()

    # Turn switch off: stored moved_to is ignored everywhere.
    monkeypatch.setenv("MOVED_WORKOUTS_ENABLED", "0")
    assert not attendance.moved_workouts_enabled()

    with db.open_ledger(ledger_id) as ledger:
        versions = ledger.list_training_schedules(ledger_id)
        pauses = ledger.list_training_pauses(ledger_id)
        assert not is_expected_day(versions, pauses, THU)
        assert nutrition.scheduled_day_type(ledger, WED) == "training_day"
        assert nutrition.scheduled_day_type(ledger, THU) == "rest_day"
        # list_active_or_upcoming_training_pauses ignores moved_to when disabled.
        assert ledger.list_active_or_upcoming_training_pauses(ledger_id, THU.isoformat()) == []

    # /nudges/tomorrow on a rest day (Tuesday) behaves as before: succeeds with moved_to=None.
    _freeze_schedule_now(monkeypatch, _cairo_utc(TUE, 12, 0))
    old_resp = client.post("/nudges/tomorrow", headers=headers)
    assert old_resp.status_code == 200, old_resp.text
    assert old_resp.json()["pause"]["moved_to"] is None


def test_migration_v82_to_v83_keeps_existing_pauses_and_matches_fresh_schema(fresh_store, tmp_path):
    account_id = fresh_store.create_account("mig-1196")
    account = fresh_store.get_account(account_id)
    with fresh_store.open_ledger(account["ledger_id"]) as ledger:
        conn = ledger.conn
        fresh_cols = conn.execute("PRAGMA table_info(training_pauses)").fetchall()
        assert [col[1] for col in fresh_cols] == [
            "id",
            "trainee_id",
            "starts_on",
            "ends_on",
            "created_at",
            "moved_to",
        ]

        # Recreate v82 training_pauses without moved_to, seed an existing pause, downgrade to v82.
        conn.execute("DROP TABLE training_pauses")
        conn.execute(
            """
            CREATE TABLE training_pauses (
                id TEXT PRIMARY KEY,
                trainee_id TEXT NOT NULL,
                starts_on TEXT NOT NULL,
                ends_on TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "INSERT INTO training_pauses (id, trainee_id, starts_on, ends_on, created_at) "
            "VALUES ('p1', ?, '2026-12-01', '2026-12-03', '2026-12-01T00:00:00+00:00')",
            (account["ledger_id"],),
        )
        set_ledger_schema_version(conn, 82)
        conn.commit()

        # Migrate twice to confirm idempotence.
        apply_lazy_migrations(conn, "mig-1196", tmp_path / "ledgers", tmp_path / "backups")
        apply_lazy_migrations(conn, "mig-1196", tmp_path / "ledgers", tmp_path / "backups")

        assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION == 83
        migrated_cols = conn.execute("PRAGMA table_info(training_pauses)").fetchall()
        assert migrated_cols == fresh_cols

        pauses = ledger.list_training_pauses(account["ledger_id"])
        assert len(pauses) == 1
        assert pauses[0]["pause_id"] == "p1"
        assert pauses[0]["starts_on"] == "2026-12-01"
        assert pauses[0]["ends_on"] == "2026-12-03"
        assert pauses[0]["moved_to"] is None


# --- Part 2: Workout reminder and water reminder apart ------------------------------------


def _push_events(db, account_id: str) -> list[tuple[str, str, str]]:
    with db.catalog_locked() as conn:
        return conn.execute(
            "SELECT notification_type, dedupe_key, created_at FROM push_events "
            "WHERE account_id=? ORDER BY created_at, rowid",
            (account_id,),
        ).fetchall()


def _setup_reminder_account(db, account, monkeypatch, **pref_overrides):
    monkeypatch.setattr(nutrition, "targets_for_day", lambda ledger, day: {"water_ml": 3000})
    _set_schedule(db, account["ledger_id"], [1, 2, 3, 4, 5, 6, 7], "Africa/Cairo")
    storage.save_preferences(
        db,
        account["account_id"],
        {
            **storage.DEFAULTS,
            "workout_reminders": True,
            "reminder_time": "18:00",
            "quiet_start": "22:00",
            "quiet_end": "08:00",
            "water_interval_minutes": 120,  # 08:00, 10:00, 12:00, 14:00, 16:00, 18:00, 20:00
            "supplement_reminders": False,
            "timezone": "Africa/Cairo",
            "notification_language": "en",
            **pref_overrides,
        },
    )


def test_web_push_same_time_queues_workout_first_and_water_15_minutes_later_once(push_store, monkeypatch):  # noqa: F811
    db, account = push_store
    _setup_reminder_account(db, account, monkeypatch)
    assert WORKOUT_REMINDER_GAP == timedelta(minutes=15)

    # 18:00 sweep: workout reminder queues, water reminder is held.
    assert web_push.schedule_reminder(db, account, _cairo_utc(WED, 18, 0)) is True
    assert web_push.schedule_daily_reminders(db, account, _cairo_utc(WED, 18, 0)) == 0

    # 18:05 and 18:10 sweeps: still inside 15 min gap -> no water queued.
    assert web_push.schedule_daily_reminders(db, account, _cairo_utc(WED, 18, 5)) == 0
    assert web_push.schedule_daily_reminders(db, account, _cairo_utc(WED, 18, 10)) == 0

    # 18:15 sweep: gap reached -> water reminder queues once.
    assert web_push.schedule_daily_reminders(db, account, _cairo_utc(WED, 18, 15)) == 1

    # Repeated sweeps at 18:20 and 18:25 never double it.
    assert web_push.schedule_daily_reminders(db, account, _cairo_utc(WED, 18, 20)) == 0
    assert web_push.schedule_daily_reminders(db, account, _cairo_utc(WED, 18, 25)) == 0

    events = _push_events(db, account["account_id"])
    assert [(kind, key) for kind, key, _ in events] == [
        ("workout_reminders", f"workout-reminder:{WED.isoformat()}"),
        ("water_reminders", f"water:{WED.isoformat()}:1800"),
    ]
    workout_at = datetime.fromisoformat(events[0][2])
    water_at = datetime.fromisoformat(events[1][2])
    assert water_at - workout_at == WORKOUT_REMINDER_GAP


def test_web_push_water_just_before_workout_is_held_until_15_minutes_after(push_store, monkeypatch):  # noqa: F811
    db, account = push_store
    # Water at 18:00 (08:00 + 10h); workout at 18:10 (10 minutes after water).
    _setup_reminder_account(db, account, monkeypatch, reminder_time="18:10", water_interval_minutes=120)

    # 18:00: workout is due in 10 min (< 15 min), and 18:25 - 18:00 = 25 min < 45 min -> held.
    assert web_push.schedule_reminder(db, account, _cairo_utc(WED, 18, 0)) is False
    assert web_push.schedule_daily_reminders(db, account, _cairo_utc(WED, 18, 0)) == 0

    # 18:05: still held.
    assert web_push.schedule_daily_reminders(db, account, _cairo_utc(WED, 18, 5)) == 0

    # 18:10: workout queues; water still held by 15 min post-workout gap.
    assert web_push.schedule_reminder(db, account, _cairo_utc(WED, 18, 10)) is True
    assert web_push.schedule_daily_reminders(db, account, _cairo_utc(WED, 18, 10)) == 0

    # 18:20: still inside 15 min gap.
    assert web_push.schedule_daily_reminders(db, account, _cairo_utc(WED, 18, 20)) == 0

    # 18:25: 15 min after workout -> water queues once.
    assert web_push.schedule_daily_reminders(db, account, _cairo_utc(WED, 18, 25)) == 1
    assert web_push.schedule_daily_reminders(db, account, _cairo_utc(WED, 18, 30)) == 0

    events = _push_events(db, account["account_id"])
    assert [(kind, key) for kind, key, _ in events] == [
        ("workout_reminders", f"workout-reminder:{WED.isoformat()}"),
        ("water_reminders", f"water:{WED.isoformat()}:1800"),
    ]


def test_web_push_45_minute_limit_lets_water_go_out_instead_of_dropping(push_store, monkeypatch):  # noqa: F811
    db, account = push_store
    # Water scheduled at 18:00; workout due at 18:35.
    # Sweep runs late at 18:25 (10 min before workout): holding until 18:50 would be 50 min > 45 min.
    _setup_reminder_account(db, account, monkeypatch, reminder_time="18:35", water_interval_minutes=120)

    assert web_push.schedule_daily_reminders(db, account, _cairo_utc(WED, 18, 25)) == 1
    events = _push_events(db, account["account_id"])
    assert [(kind, key) for kind, key, _ in events] == [
        ("water_reminders", f"water:{WED.isoformat()}:1800"),
    ]


def test_web_push_workout_reminders_off_leaves_water_unchanged(push_store, monkeypatch):  # noqa: F811
    db, account = push_store
    _setup_reminder_account(db, account, monkeypatch, workout_reminders=False)

    assert web_push.schedule_daily_reminders(db, account, _cairo_utc(WED, 18, 0)) == 1
    events = _push_events(db, account["account_id"])
    assert [(kind, key) for kind, key, _ in events] == [
        ("water_reminders", f"water:{WED.isoformat()}:1800"),
    ]


def test_android_plan_spaces_daily_reminders_and_respects_sleep_at(push_store, monkeypatch):  # noqa: F811
    db, account = push_store
    _setup_reminder_account(db, account, monkeypatch, reminder_time="18:00", water_interval_minutes=120)

    plan = local_reminders.reminder_plan(db, account, _cairo_utc(WED, 15, 0))
    wed_daily = {item["key"]: item["at"] for item in plan["daily"] if item["date"] == WED.isoformat()}

    # 16:00 is 2 hours before 18:00 -> unchanged.
    assert wed_daily[f"water:{WED.isoformat()}:1600"].endswith("T16:00:00+02:00")
    # 18:00 matches workout reminder -> shifted to 18:15, key unchanged.
    assert wed_daily[f"water:{WED.isoformat()}:1800"].endswith("T18:15:00+02:00")
    # 20:00 is 2 hours after -> unchanged.
    assert wed_daily[f"water:{WED.isoformat()}:2000"].endswith("T20:00:00+02:00")

    # If shifted time would be at or after sleep_at, keep the reminder at its original time.
    _setup_reminder_account(
        db,
        account,
        monkeypatch,
        reminder_time="21:55",
        quiet_start="22:00",
        quiet_end="09:50",
        water_interval_minutes=120,  # 09:50, 11:50, ..., 19:50, 21:50
    )
    sleep_plan = local_reminders.reminder_plan(db, account, _cairo_utc(WED, 20, 0))
    sleep_daily = {item["key"]: item for item in sleep_plan["daily"] if item["date"] == WED.isoformat()}
    kept = sleep_daily[f"water:{WED.isoformat()}:2150"]
    assert kept["at"].endswith("T21:50:00+02:00")

    # Workout reminders off -> unchanged at 18:00.
    _setup_reminder_account(
        db, account, monkeypatch, workout_reminders=False, reminder_time="18:00", water_interval_minutes=120
    )
    off_plan = local_reminders.reminder_plan(db, account, _cairo_utc(WED, 15, 0))
    off_daily = {item["key"]: item["at"] for item in off_plan["daily"] if item["date"] == WED.isoformat()}
    assert off_daily[f"water:{WED.isoformat()}:1800"].endswith("T18:00:00+02:00")


def test_android_plan_preserves_shifted_water_across_mid_gap_syncs(push_store, monkeypatch):  # noqa: F811
    db, account = push_store
    _setup_reminder_account(db, account, monkeypatch, reminder_time="18:00", water_interval_minutes=120)
    water_key = f"water:{WED.isoformat()}:1800"

    # Syncs at 17:50, 18:00, 18:05, and 18:14 all contain the 18:00 water reminder at 18:15 once.
    for hour, minute in ((17, 50), (18, 0), (18, 5), (18, 14)):
        plan = local_reminders.reminder_plan(db, account, _cairo_utc(WED, hour, minute))
        matches = [item for item in plan["daily"] if item["key"] == water_key]
        assert len(matches) == 1
        assert matches[0]["at"].endswith("T18:15:00+02:00")

    # Sync at 18:16 does not contain it anymore.
    plan_after = local_reminders.reminder_plan(db, account, _cairo_utc(WED, 18, 16))
    assert [item for item in plan_after["daily"] if item["key"] == water_key] == []

    # An unshifted reminder 10 minutes in the past (16:00 water at 16:10) does not appear.
    plan_past = local_reminders.reminder_plan(db, account, _cairo_utc(WED, 16, 10))
    assert [item for item in plan_past["daily"] if item["key"] == f"water:{WED.isoformat()}:1600"] == []

    # When today's workout is already logged, nothing shifts and an already-past water is not re-added.
    _log_workout(db, account["ledger_id"], WED)
    plan_logged = local_reminders.reminder_plan(db, account, _cairo_utc(WED, 18, 5))
    assert [item for item in plan_logged["daily"] if item["key"] == water_key] == []
