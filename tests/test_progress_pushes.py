"""Progress pushes: checkpoint reviews, ranks, program ending, new Nutrition targets."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from database import push as storage
from database.ledger.push import PushIntent
from service import progress_pushes, web_push
from service.push_messages import EVENT_COPY, ROUTES

NOW = datetime(2026, 11, 29, 12, tzinfo=UTC)


class _Ledger:
    def __init__(self, program=None, current_week=1, dates=()):
        self.intents = []
        self._program = program
        self._week = current_week
        self._dates = list(dates)

    def list_performed_dates(self):
        return self._dates

    def record_push_intent(self, intent):
        self.intents.append(intent)

    def get_active_program_view(self):
        return self._program

    def get_program_position(self, _program):
        return SimpleNamespace(current_week=self._week)


def _program(weeks, frequency=0):
    return SimpleNamespace(version=3, weekly_frequency=frequency, weeks=[{"week_order": order, "week_name": f"W{order}", "days": []}
                                             for order in range(1, weeks + 1)])


@pytest.fixture(autouse=True)
def _weeks(monkeypatch):
    import agent.program_weeks as program_weeks

    monkeypatch.setattr(program_weeks, "normalize_program_weeks", lambda program: program.weeks)


def test_a_rank_up_and_the_final_week_each_record_one_push():
    ledger = _Ledger(_program(4), current_week=4)
    progress_pushes.after_commit(ledger, {"xp": {"rank_up": {"id": "silver"}}}, NOW.isoformat())
    assert [(i.account_id, i.event, i.dedupe_key) for i in ledger.intents] == [
        ("", "rank_reached", "rank:silver"), ("", "program_ending", "program-ending:3")]


@pytest.mark.parametrize(("weeks", "current"), [(4, 3), (1, 1)])
def test_no_program_ending_push_before_the_last_week_or_for_one_week_programs(weeks, current):
    ledger = _Ledger(_program(weeks), current_week=current)
    progress_pushes.after_commit(ledger, {"xp": {"rank_up": None}}, NOW.isoformat())
    assert ledger.intents == []


def test_checkpoint_and_pace_pushes_are_keyed_to_their_fact():
    ledger = _Ledger()
    progress_pushes.checkpoint_review_ready(ledger, 10, NOW.isoformat())
    progress_pushes.pace_proposal(ledger, 7, NOW.isoformat())
    assert [i.dedupe_key for i in ledger.intents] == ["checkpoint-review:10", "pace-proposal:7"]


def test_every_progress_push_has_safe_copy_and_a_known_destination():
    for event in progress_pushes.EVENTS:
        english, arabic = EVENT_COPY[event]
        assert english and arabic
        assert ROUTES[event] in {"/home?push=progress", "/home?push=player", "/home?push=program",
                                 "/home?push=nutrition"}


@pytest.fixture
def lifter(fresh_store, monkeypatch):
    for name in ("VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT"):
        monkeypatch.setenv(name, "test-only")
    account_id = fresh_store.create_account("progress-lifter")
    account = fresh_store.get_account(account_id)
    storage.save_preferences(fresh_store, account_id, {**storage.DEFAULTS, "quiet_start": "00:00", "quiet_end": "00:00"})
    storage.subscribe(fresh_store, account_id, "phone", "https://fcm.googleapis.com/phone",
                      {"p256dh": "x", "auth": "y"}, NOW.isoformat())
    return fresh_store, account


def test_the_sweep_delivers_ownerless_intents_to_the_ledger_owner(lifter):
    db, account = lifter
    with db.open_ledger(account["ledger_id"]) as ledger:
        with ledger.ledger_transaction(immediate=True):
            ledger.record_push_intent(PushIntent("", "rank_reached", "rank:silver", NOW.isoformat()))
        # A caller that does not know the owner leaves the intent in place.
        web_push.drain_push_intents(db, ledger)
        assert len(ledger.pending_push_intents()) == 1
        web_push.drain_push_intents(db, ledger, account["account_id"])
        assert ledger.pending_push_intents() == []
    with db.catalog_locked() as conn:
        rows = list(conn.execute("SELECT account_id, notification_type FROM push_events"))
    assert rows == [(account["account_id"], "progress_updates")]


def test_the_progress_updates_setting_turns_them_off(lifter):
    db, account = lifter
    storage.save_preferences(db, account["account_id"],
                             {**storage.preferences(db, account["account_id"]), "progress_updates": False})
    with db.catalog_transaction(immediate=True):
        web_push.queue_event(db.catalog_conn, account["account_id"], "checkpoint_review_ready", "k", NOW.isoformat())
    sent = []
    assert web_push.deliver_pending(db, NOW, lambda _sub, payload: sent.append(payload)) == 0
    assert sent == []


def _events(ledger):
    return [(intent.event, intent.dedupe_key) for intent in ledger.intents]


def test_coming_back_after_a_week_off_is_encouraged():
    ledger = _Ledger(dates=["2026-11-18", "2026-11-28"])
    progress_pushes.after_commit(ledger, {"xp": {}}, NOW.isoformat())
    assert _events(ledger) == [("back_after_break", "encourage:2026-11-29")]


def test_finishing_the_planned_week_is_encouraged_once_it_is_reached():
    # Thursday 2026-11-26 is the third workout of a three-day week.
    done = _Ledger(_program(1, frequency=3), dates=["2026-11-23", "2026-11-25", "2026-11-26"])
    progress_pushes.after_commit(done, {"xp": {}}, NOW.isoformat())
    assert _events(done) == [("week_complete", "encourage:2026-11-29")]
    short = _Ledger(_program(1, frequency=3), dates=["2026-11-23", "2026-11-25"])
    progress_pushes.after_commit(short, {"xp": {}}, NOW.isoformat())
    assert short.intents == []


def test_a_record_is_pushed_only_when_the_workout_synced_later():
    live = _Ledger(dates=["2026-11-28"])
    progress_pushes.after_commit(live, {"xp": {}, "new_prs": [{"exercise_id": "bp"}]}, NOW.isoformat())
    assert live.intents == []
    synced = _Ledger(dates=["2026-11-28"])
    progress_pushes.after_commit(synced, {"xp": {}, "new_prs": [{"exercise_id": "bp"}]}, NOW.isoformat(),
                                 captured_offline=True)
    assert _events(synced) == [("record_synced", "encourage:2026-11-29")]


def test_at_most_one_encouraging_push_a_day(fresh_store):
    account = fresh_store.get_account(fresh_store.create_account("encouraged"))
    with fresh_store.open_ledger(account["ledger_id"]) as ledger:
        with ledger.ledger_transaction(immediate=True):
            progress_pushes.encourage(ledger, progress_pushes.WEEK_COMPLETE, NOW.isoformat())
            progress_pushes.encourage(ledger, progress_pushes.BACK_AFTER_BREAK, NOW.isoformat())
        assert [intent["event"] for intent in ledger.pending_push_intents()] == ["week_complete"]
        with ledger.ledger_transaction(immediate=True):
            progress_pushes.encourage(ledger, progress_pushes.SLIP_RECOVERED,
                                      NOW.replace(day=30).isoformat())
        assert len(ledger.pending_push_intents()) == 2
