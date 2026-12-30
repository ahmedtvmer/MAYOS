"""Undo for Tomorrow, and training on the day after all cancels the move (#1320)."""

from datetime import timedelta

import pytest

from service import nutrition, web_push
from service.attendance import evaluate_attendance, is_expected_day
from database import push as storage
from tests.test_1196_moved_workout import (  # noqa: F401
    FRI,
    MON,
    SAT,
    THU,
    WED,
    _cairo_utc,
    _freeze_schedule_now,
    _set_schedule,
    api,
)
from tests.test_offline_workout_sync import _prepare_player, _sync_body
from tests.test_offline_workout_sync import api as sync_api  # noqa: F401


def _pauses(db, ledger_id):
    with db.open_ledger(ledger_id) as ledger:
        return ledger.list_training_pauses(ledger_id)


def test_undo_puts_today_back_everywhere(api, monkeypatch):  # noqa: F811
    client, db, account, headers = api
    ledger_id = account["ledger_id"]
    _set_schedule(db, ledger_id, [1, 3, 6])
    storage.save_preferences(db, account["account_id"], {
        **storage.DEFAULTS, "workout_reminders": True, "reminder_time": "18:00",
        "quiet_start": "22:00", "quiet_end": "08:00", "timezone": "Africa/Cairo",
    })
    _freeze_schedule_now(monkeypatch, _cairo_utc(WED, 12))
    assert client.post("/nudges/tomorrow", headers=headers).status_code == 200
    assert not web_push.schedule_reminder(db, account, _cairo_utc(WED, 18, 5))

    undo = client.delete("/nudges/tomorrow", headers=headers)
    assert undo.status_code == 200, undo.text
    assert undo.json() == {"undone": True}

    schedule = client.get("/profile/schedule", headers=headers).json()
    assert schedule["pauses"] == []
    with db.open_ledger(ledger_id) as ledger:
        versions = ledger.list_training_schedules(ledger_id)
        pauses = ledger.list_training_pauses(ledger_id)
        assert is_expected_day(versions, pauses, WED)
        assert not is_expected_day(versions, pauses, THU)
        assert nutrition.scheduled_day_type(ledger, WED) == "training_day"
        assert nutrition.scheduled_day_type(ledger, THU) == "rest_day"
    assert web_push.schedule_reminder(db, account, _cairo_utc(WED, 18, 5))

    # A second tap finds nothing and changes nothing; the move can be made again.
    again = client.delete("/nudges/tomorrow", headers=headers)
    assert again.status_code == 200 and again.json() == {"undone": False}
    assert client.post("/nudges/tomorrow", headers=headers).json()["pause"]["moved_to"] == THU.isoformat()


def test_undo_keeps_every_other_pause(api, monkeypatch):  # noqa: F811
    client, db, account, headers = api
    ledger_id = account["ledger_id"]
    _set_schedule(db, ledger_id, [1, 3, 6])
    _freeze_schedule_now(monkeypatch, _cairo_utc(WED, 12))
    assert client.post("/nudges/pause-week", headers=headers).status_code == 200
    with db.open_ledger(ledger_id) as ledger:
        ledger.schedule_training_pause(
            ledger_id, WED.isoformat(), WED.isoformat(), _cairo_utc(WED, 9).isoformat())
    before = _pauses(db, ledger_id)
    assert client.post("/nudges/tomorrow", headers=headers).status_code == 200
    assert len(_pauses(db, ledger_id)) == 3

    assert client.delete("/nudges/tomorrow", headers=headers).json() == {"undone": True}
    assert _pauses(db, ledger_id) == before


def test_undo_after_the_day_passed_leaves_the_move(api, monkeypatch):  # noqa: F811
    client, db, account, headers = api
    ledger_id = account["ledger_id"]
    _set_schedule(db, ledger_id, [1, 3, 6])
    _freeze_schedule_now(monkeypatch, _cairo_utc(WED, 23, 50))
    client.post("/nudges/tomorrow", headers=headers)
    _freeze_schedule_now(monkeypatch, _cairo_utc(THU, 0, 10))
    assert client.delete("/nudges/tomorrow", headers=headers).json() == {"undone": False}
    assert [pause["moved_to"] for pause in _pauses(db, ledger_id)] == [THU.isoformat()]


def test_undo_of_a_chain_takes_back_only_todays_move(api, monkeypatch):  # noqa: F811
    client, db, account, headers = api
    ledger_id = account["ledger_id"]
    _set_schedule(db, ledger_id, [1, 3, 6])
    for day in (WED, THU):
        _freeze_schedule_now(monkeypatch, _cairo_utc(day, 12))
        client.post("/nudges/tomorrow", headers=headers)
    assert client.delete("/nudges/tomorrow", headers=headers).json() == {"undone": True}
    with db.open_ledger(ledger_id) as ledger:
        versions = ledger.list_training_schedules(ledger_id)
    pauses = _pauses(db, ledger_id)
    assert is_expected_day(versions, pauses, THU)
    assert not is_expected_day(versions, pauses, WED)
    assert not is_expected_day(versions, pauses, FRI)


def test_undo_when_tomorrow_was_a_training_day_already(api, monkeypatch):  # noqa: F811
    client, db, account, headers = api
    ledger_id = account["ledger_id"]
    _set_schedule(db, ledger_id, [3, 4])
    _freeze_schedule_now(monkeypatch, _cairo_utc(WED, 12))
    client.post("/nudges/tomorrow", headers=headers)
    client.delete("/nudges/tomorrow", headers=headers)
    with db.open_ledger(ledger_id) as ledger:
        versions = ledger.list_training_schedules(ledger_id)
    assert is_expected_day(versions, _pauses(db, ledger_id), WED)
    assert is_expected_day(versions, _pauses(db, ledger_id), THU)


def test_undo_needs_a_signed_in_player(api):  # noqa: F811
    assert api[0].delete("/nudges/tomorrow").status_code == 401


# The shared sync fixture pins "now" to Saturday 2026-09-26, 12:00 UTC.
SYNC_DAY = "2026-09-26"


def _move(db, moved_from: str, moved_to: str) -> None:
    db.ledger.schedule_training_pause(
        db.ledger.ledger_id, moved_from, moved_from, "2026-09-20T08:00:00+00:00", moved_to=moved_to)


def _sync_pauses(db):
    db.switch_user("p1")
    return db.ledger.list_training_pauses(db.ledger.ledger_id)


@pytest.mark.parametrize("offline", [False, True])
def test_training_on_the_moved_day_cancels_the_move(sync_api, offline):  # noqa: F811
    client, db = sync_api
    headers, version = _prepare_player(client, db)
    # Trained on the 25th; the workout reaches the server on the 26th.
    performed = "2026-09-25" if offline else SYNC_DAY
    captured = "2026-09-25T18:00:00+00:00" if offline else "2026-09-26T11:30:00+00:00"
    _move(db, performed, "2026-09-26" if offline else "2026-09-27")
    db.ledger.schedule_training_pause(
        db.ledger.ledger_id, "2026-09-28", "2026-10-02", "2026-09-20T08:00:00+00:00")

    body = _sync_body(
        version=version, performed_date=performed, captured_at=captured, captured_offline=offline)
    if offline:
        body["started_at"] = "2026-09-25T17:00:00+00:00"
    response = client.post("/workouts/sessions", headers=headers, json=body)
    assert response.status_code == 201, response.text
    left = _sync_pauses(db)
    assert [(p["starts_on"], p["moved_to"]) for p in left] == [("2026-09-28", None)]


def test_training_on_the_new_day_keeps_the_move(sync_api):  # noqa: F811
    client, db = sync_api
    headers, version = _prepare_player(client, db)
    _move(db, "2026-09-25", SYNC_DAY)
    response = client.post("/workouts/sessions", headers=headers, json=_sync_body(version=version))
    assert response.status_code == 201, response.text
    assert [p["moved_to"] for p in _sync_pauses(db)] == [SYNC_DAY]


def test_correcting_a_workout_to_the_moved_day_cancels_the_move(sync_api):  # noqa: F811
    client, db = sync_api
    headers, version = _prepare_player(client, db)
    _move(db, "2026-09-25", SYNC_DAY)
    created = client.post("/workouts/sessions", headers=headers, json=_sync_body(version=version))
    session_id = created.json()["session_id"]
    response = client.patch(
        f"/workouts/sessions/{session_id}/performed-date",
        headers=headers, json={"performed_date": "2026-09-25"})
    assert response.status_code == 200, response.text
    assert _sync_pauses(db) == []


def test_after_the_move_is_cancelled_the_next_day_is_not_counted():
    versions = [{"weekdays": [1, 3, 6], "timezone": "UTC",
                 "effective_from": "2026-11-01", "created_at": "2026-11-01"}]
    result = evaluate_attendance(
        versions=versions, pauses=[], performed_dates=[MON.isoformat(), WED.isoformat(), SAT.isoformat()],
        window_start=MON, now=_cairo_utc(SAT + timedelta(days=4), 12))
    assert THU not in result.expected_days
    assert result.missed_days == () or THU not in result.missed_days
    assert WED in result.satisfied_days
