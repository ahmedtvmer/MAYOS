"""Nudge rules: no good-news wait, one per local day, and Sleep-hours workout timing (#1196)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from database import push as storage
from service import kind_push, nudges

CAIRO = ZoneInfo("Africa/Cairo")
ALL_DAYS = [1, 2, 3, 4, 5, 6, 7]

MON = date(2026, 12, 7)
TUE = date(2026, 12, 8)
WED = date(2026, 12, 9)
THU = date(2026, 12, 10)
FRI = date(2026, 12, 11)
SAT = date(2026, 12, 12)


def _cairo_utc(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=CAIRO).astimezone(UTC)


def _event(template: str, at: datetime) -> dict[str, str]:
    return {"template_id": template, "created_at": at.isoformat(), "dedupe_key": f"{template}:{at.date()}"}


def _make_lifter(fresh_store, name: str, *, weekdays: list[int] | None = None, **pref_overrides):
    account_id = fresh_store.create_account(name)
    account = fresh_store.get_account(account_id)
    with fresh_store.open_ledger(account["ledger_id"]) as ledger:
        ledger.append_training_schedule(
            account["ledger_id"],
            weekdays if weekdays is not None else ALL_DAYS,
            "Africa/Cairo",
            "2026-11-01",
            "2026-11-01T00:00:00+00:00",
        )
    storage.save_preferences(
        fresh_store,
        account_id,
        {
            **storage.DEFAULTS,
            "timezone": "Africa/Cairo",
            "reminder_time": "17:00",
            "quiet_start": "22:00",
            "quiet_end": "08:00",
            "slip_alerts": True,
            "notification_language": "en",
            **pref_overrides,
        },
    )
    return fresh_store, fresh_store.get_account(account_id)


def _log_workout(db, account, day: date, started_hour: int = 17) -> None:
    with db.open_ledger(account["ledger_id"]) as ledger:
        ledger.conn.execute(
            "INSERT INTO workout_sessions(id, session_date, split_name, started_at) "
            "VALUES (?, ?, 'Push', ?)",
            (uuid.uuid4().hex, day.isoformat(), _cairo_utc(day, started_hour, 0).isoformat()),
        )
        ledger.conn.commit()


def _log_food(db, account, day: date) -> None:
    with db.open_ledger(account["ledger_id"]) as ledger:
        ledger.insert_food_log_entry(
            {
                "id": uuid.uuid4().hex,
                "entry_date": day.isoformat(),
                "logged_time": "12:00",
                "meal_label": "lunch",
                "kind": "quick_add",
                "food_id": None,
                "name": "Rice",
                "arabic_name": None,
                "grams": None,
                "unit": None,
                "quantity": None,
                "portion_label": None,
                "portion_grams": None,
                "nutrients_per_100g": None,
                "nutrients": {"kcal": 130},
                "created_at": _cairo_utc(day, 12, 0).isoformat(),
            }
        )
        ledger.conn.commit()


def _nudge_events(db, account) -> list[tuple[str, str, dict]]:
    with db.catalog_locked() as conn:
        return [
            (row[0], row[1], json.loads(row[2]))
            for row in conn.execute(
                "SELECT template_id, dedupe_key, payload_json FROM push_events "
                "WHERE account_id=? AND notification_type='nudges' ORDER BY created_at, rowid",
                (account["account_id"],),
            )
        ]


# --- 7-day cap without good news, and quieter mode ---------------------------------------


def test_three_nudges_in_seven_days_go_out_without_good_news_fourth_waits_and_quieter_allows_one(
    fresh_store,
):
    assert not hasattr(kind_push, "GOOD_NEWS_BEFORE_NUDGE")
    db, account = _make_lifter(fresh_store, "nudge-cap")
    prefs = storage.preferences(db, account["account_id"])

    # Three consecutive days go out without any good-news pushes; the 4th waits.
    assert nudges.workout_nudge(db, account, prefs, _cairo_utc(MON, 19, 10))
    assert nudges.workout_nudge(db, account, prefs, _cairo_utc(TUE, 19, 10))
    assert nudges.workout_nudge(db, account, prefs, _cairo_utc(WED, 19, 10))
    assert not nudges.workout_nudge(db, account, prefs, _cairo_utc(THU, 19, 10))
    assert len(_nudge_events(db, account)) == 3

    # Once the oldest nudge ages past 7 days, another goes out.
    assert nudges.workout_nudge(db, account, prefs, _cairo_utc(MON + timedelta(days=7), 19, 15))

    # Quieter mode allows 1 in 7 days.
    db_q, account_q = _make_lifter(fresh_store, "nudge-quiet", nudges_quiet=True)
    prefs_q = storage.preferences(db_q, account_q["account_id"])
    assert nudges.workout_nudge(db_q, account_q, prefs_q, _cairo_utc(MON, 19, 10))
    assert not nudges.workout_nudge(db_q, account_q, prefs_q, _cairo_utc(TUE, 19, 10))
    assert len(_nudge_events(db_q, account_q)) == 1


# --- At most one nudge per local day (Africa/Cairo) --------------------------------------


def test_workout_and_food_nudge_same_local_day_only_first_goes(fresh_store):
    # Workout nudge first (19:10 Cairo), food nudge later (20:10 Cairo) -> only workout goes.
    db, account = _make_lifter(fresh_store, "same-day-wf", reminder_time="17:00", quiet_start="22:00")
    _log_food(db, account, MON)
    prefs = storage.preferences(db, account["account_id"])

    assert nudges.workout_nudge(db, account, prefs, _cairo_utc(TUE, 19, 10))
    assert not nudges.food_nudge(db, account, prefs, _cairo_utc(TUE, 20, 10))
    assert [t for t, _, _ in _nudge_events(db, account)] == [kind_push.NUDGE_WORKOUT]

    # Food nudge first (20:10 Cairo), workout nudge later (21:10 Cairo, usual 20:30) -> only food goes.
    db2, account2 = _make_lifter(fresh_store, "same-day-fw", reminder_time="20:30", quiet_start="22:00")
    _log_food(db2, account2, MON)
    prefs2 = storage.preferences(db2, account2["account_id"])

    assert nudges.food_nudge(db2, account2, prefs2, _cairo_utc(TUE, 20, 10))
    assert not nudges.workout_nudge(db2, account2, prefs2, _cairo_utc(TUE, 21, 10))
    assert [t for t, _, _ in _nudge_events(db2, account2)] == [kind_push.NUDGE_FOOD]


def test_local_day_follows_cairo_timezone_including_just_after_midnight_utc():
    # Nudge at 2026-12-08 21:30 UTC = 2026-12-08 23:30 Cairo (Tuesday evening local).
    tue_late_cairo = datetime(2026, 12, 8, 21, 30, tzinfo=UTC)
    events_tue = [_event(kind_push.NUDGE_FOOD, tue_late_cairo)]
    # 2026-12-08 22:30 UTC = 2026-12-09 00:30 Cairo (Wednesday local, still Tuesday UTC): allowed.
    assert kind_push.nudge_allowed(
        events_tue, datetime(2026, 12, 8, 22, 30, tzinfo=UTC), quiet=False, zone=CAIRO
    )
    # 2026-12-09 00:15 UTC = 2026-12-09 02:15 Cairo (just after midnight UTC, Wednesday local): allowed.
    assert kind_push.nudge_allowed(
        events_tue, datetime(2026, 12, 9, 0, 15, tzinfo=UTC), quiet=False, zone=CAIRO
    )

    # Nudge at 2026-12-08 22:30 UTC = 2026-12-09 00:30 Cairo (Wednesday local, Tuesday UTC).
    wed_early_cairo = datetime(2026, 12, 8, 22, 30, tzinfo=UTC)
    events_wed = [_event(kind_push.NUDGE_WORKOUT, wed_early_cairo)]
    # Just after midnight UTC (2026-12-09 00:15 UTC = 2026-12-09 02:15 Cairo) is STILL Wednesday Cairo: blocked.
    assert not kind_push.nudge_allowed(
        events_wed, datetime(2026, 12, 9, 0, 15, tzinfo=UTC), quiet=False, zone=CAIRO
    )
    # Later on Wednesday Cairo (18:00 UTC = 20:00 Cairo): still blocked.
    assert not kind_push.nudge_allowed(
        events_wed, datetime(2026, 12, 9, 18, 0, tzinfo=UTC), quiet=False, zone=CAIRO
    )
    # Next local day (2026-12-09 22:15 UTC = 2026-12-10 00:15 Cairo): allowed.
    assert kind_push.nudge_allowed(
        events_wed, datetime(2026, 12, 9, 22, 15, tzinfo=UTC), quiet=False, zone=CAIRO
    )


# --- Workout nudge timing and Sleep hours ------------------------------------------------


def test_workout_nudge_timing_normal_shifted_unfit_and_no_sleep_hours(fresh_store):
    # 1. Usual 17:00, Sleep 22:00..08:00 -> due 19:00 as today.
    db1, acc1 = _make_lifter(fresh_store, "t-1700", reminder_time="17:00", quiet_start="22:00", quiet_end="08:00")
    p1 = storage.preferences(db1, acc1["account_id"])
    assert not nudges.workout_nudge(db1, acc1, p1, _cairo_utc(WED, 18, 59))
    assert nudges.workout_nudge(db1, acc1, p1, _cairo_utc(WED, 19, 0))
    assert not nudges.workout_nudge(db1, acc1, p1, _cairo_utc(WED, 19, 30))

    # 2. Usual 20:30, Sleep 22:00..08:00 -> due 21:00, window [21:00, 22:00) never enters Sleep.
    db2, acc2 = _make_lifter(fresh_store, "t-2030", reminder_time="20:30", quiet_start="22:00", quiet_end="08:00")
    p2 = storage.preferences(db2, acc2["account_id"])
    assert not nudges.workout_nudge(db2, acc2, p2, _cairo_utc(WED, 20, 59))
    assert not nudges.workout_nudge(db2, acc2, p2, _cairo_utc(WED, 22, 0))
    assert nudges.workout_nudge(db2, acc2, p2, _cairo_utc(WED, 21, 0))

    # 3. Usual 21:15, Sleep 22:00..08:00 -> 1 h before Sleep (21:00) < usual + 30 min (21:45): none.
    db3, acc3 = _make_lifter(fresh_store, "t-2115", reminder_time="21:15", quiet_start="22:00", quiet_end="08:00")
    p3 = storage.preferences(db3, acc3["account_id"])
    for hour, minute in ((21, 0), (21, 15), (21, 30), (21, 45), (21, 59), (22, 0), (23, 15)):
        assert not nudges.workout_nudge(db3, acc3, p3, _cairo_utc(WED, hour, minute))
    assert _nudge_events(db3, acc3) == []

    # 4. No Sleep hours (quiet_start == quiet_end): usual 20:30 stays due at 22:30 as today.
    db4, acc4 = _make_lifter(fresh_store, "t-nosleep", reminder_time="20:30", quiet_start="00:00", quiet_end="00:00")
    p4 = storage.preferences(db4, acc4["account_id"])
    assert not nudges.workout_nudge(db4, acc4, p4, _cairo_utc(WED, 21, 10))
    assert nudges.workout_nudge(db4, acc4, p4, _cairo_utc(WED, 22, 35))


def test_sleep_hours_starting_after_midnight_sends_before_sleep_on_right_day_once(fresh_store):
    # Planned Wednesday only; usual 22:00; Sleep hours 00:30..08:00 -> due Wed 23:30, window [23:30, 00:30).
    db, account = _make_lifter(
        fresh_store,
        "after-midnight",
        weekdays=[3],
        reminder_time="22:00",
        quiet_start="00:30",
        quiet_end="08:00",
    )
    prefs = storage.preferences(db, account["account_id"])

    assert not nudges.workout_nudge(db, account, prefs, _cairo_utc(WED, 23, 25))
    assert nudges.workout_nudge(db, account, prefs, _cairo_utc(WED, 23, 35))
    # Replays later in the same window (before and after midnight) never double it.
    assert not nudges.workout_nudge(db, account, prefs, _cairo_utc(WED, 23, 55))
    assert not nudges.workout_nudge(db, account, prefs, _cairo_utc(THU, 0, 10))
    assert not nudges.workout_nudge(db, account, prefs, _cairo_utc(THU, 0, 35))
    # Thursday is not a planned day.
    assert not nudges.workout_nudge(db, account, prefs, _cairo_utc(THU, 23, 35))

    events = _nudge_events(db, account)
    assert [(t, key) for t, key, _ in events] == [(kind_push.NUDGE_WORKOUT, f"nudge-workout:{WED.isoformat()}")]


# --- Logged workout and moved days -------------------------------------------------------


def test_no_nudge_after_logged_workout_or_on_moved_away_day_and_moved_to_day_gets_nudge(fresh_store):
    db, account = _make_lifter(
        fresh_store,
        "moved-nudge",
        weekdays=[1, 3, 6],
        reminder_time="20:30",
        quiet_start="22:00",
        quiet_end="08:00",
    )
    prefs = storage.preferences(db, account["account_id"])

    # Logged workout on Monday -> no nudge on Monday.
    _log_workout(db, account, MON, started_hour=20)
    assert not nudges.workout_nudge(db, account, prefs, _cairo_utc(MON, 21, 5))

    # Move Wednesday -> Thursday: no nudge on Wednesday, nudge goes on Thursday.
    with db.open_ledger(account["ledger_id"]) as ledger:
        ledger.schedule_training_pause(
            account["ledger_id"],
            WED.isoformat(),
            WED.isoformat(),
            _cairo_utc(WED, 12, 0).isoformat(),
            moved_to=THU.isoformat(),
        )
    assert not nudges.workout_nudge(db, account, prefs, _cairo_utc(WED, 21, 5))
    assert nudges.workout_nudge(db, account, prefs, _cairo_utc(THU, 21, 5))
    assert [(t, key) for t, key, _ in _nudge_events(db, account)] == [
        (kind_push.NUDGE_WORKOUT, f"nudge-workout:{THU.isoformat()}")
    ]
