"""Happy birthday push (#1044): once a year, on the local birthday, never a nudge."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import pytest

from database import push as storage
from service import kind_push, nudges

ALL_DAYS = [1, 2, 3, 4, 5, 6, 7]
# 12:00 in Cairo on 14 May 2026.
BIRTHDAY_NOON = datetime(2026, 5, 14, 9, 0, tzinfo=UTC)


@pytest.fixture
def lifter(fresh_store):
    account_id = fresh_store.create_account("birthday-lifter")
    account = fresh_store.get_account(account_id)
    with fresh_store.open_ledger(account["ledger_id"]) as ledger:
        ledger.append_training_schedule(account["ledger_id"], ALL_DAYS, "Africa/Cairo", "2026-01-01",
                                        "2026-01-01T00:00:00+00:00")
        ledger.upsert_player_profile({"gender": "female", "birthday": "1996-05-14"})
    storage.save_preferences(fresh_store, account_id, {**storage.DEFAULTS, "timezone": "Africa/Cairo"})
    return fresh_store, fresh_store.get_account(account_id)


def _events(db, account):
    with db.catalog_locked() as conn:
        return [(row[0], json.loads(row[1])) for row in conn.execute(
            "SELECT template_id, payload_json FROM push_events WHERE account_id=?",
            (account["account_id"],))]


def _prefs(db, account):
    return storage.preferences(db, account["account_id"])


def test_one_greeting_on_the_birthday_and_none_on_other_days(lifter):
    db, account = lifter
    assert not nudges.birthday_push(db, account, _prefs(db, account), BIRTHDAY_NOON - timedelta(days=1))
    assert nudges.birthday_push(db, account, _prefs(db, account), BIRTHDAY_NOON)
    assert not nudges.birthday_push(db, account, _prefs(db, account), BIRTHDAY_NOON + timedelta(hours=3))
    [(template, payload)] = _events(db, account)
    # Not a nudge: no template, so it never counts toward the weekly cap.
    assert template is None
    assert payload["title"] == "Happy birthday 🎂"
    assert payload["url"] == "/home"
    assert kind_push.nudge_allowed(
        storage_counted(db, account), BIRTHDAY_NOON, quiet=False
    )


def storage_counted(db, account):
    with db.catalog_locked() as conn:
        return storage.counted_events(conn, account["account_id"], "2026-01-01T00:00:00+00:00")


def test_the_greeting_waits_for_the_morning_and_sleep_hours(lifter):
    db, account = lifter
    early = datetime(2026, 5, 14, 4, 0, tzinfo=UTC)  # 07:00 Cairo
    assert not nudges.birthday_push(db, account, _prefs(db, account), early)
    storage.update_preferences(db, account["account_id"], quiet_start="10:00", quiet_end="14:00")
    assert not nudges.birthday_push(db, account, _prefs(db, account), BIRTHDAY_NOON)
    assert _events(db, account) == []


def test_no_greeting_without_a_birthday_or_with_good_news_turned_off(lifter, fresh_store):
    db, account = lifter
    storage.update_preferences(db, account["account_id"], progress_updates=False)
    assert not nudges.birthday_push(db, account, _prefs(db, account), BIRTHDAY_NOON)
    other_id = fresh_store.create_account("no-birthday")
    other = fresh_store.get_account(other_id)
    with fresh_store.open_ledger(other["ledger_id"]) as ledger:
        ledger.upsert_player_profile({"gender": "male", "age": 30})
    storage.save_preferences(fresh_store, other_id, {**storage.DEFAULTS, "timezone": "Africa/Cairo"})
    assert not nudges.birthday_push(fresh_store, other, storage.preferences(fresh_store, other_id),
                                    BIRTHDAY_NOON)


@pytest.mark.parametrize("voice", kind_push.VOICES)
@pytest.mark.parametrize("language", ["en", "ar"])
def test_copy_in_every_voice_is_warm_and_asks_for_no_workout(voice, language):
    for female in (False, True):
        message = kind_push.birthday(language, voice, female=female)
        text = f"{message['title']} {message['body']}".casefold()
        assert message["title"] and message["body"]
        for word in ("missed", "failed", "skipped", "workout", "فاتك", "فشلت", "تمرين"):
            assert word not in text
    assert "انتي" in kind_push.birthday("ar", voice, female=True)["title"]


def test_leap_day_birthdays_fall_on_february_28():
    assert kind_push.is_birthday("2000-02-29", date(2027, 2, 28))
    assert not kind_push.is_birthday("2000-02-29", date(2028, 2, 28))
    assert kind_push.is_birthday("2000-02-29", date(2028, 2, 29))
    assert not kind_push.is_birthday(None, date(2027, 2, 28))
