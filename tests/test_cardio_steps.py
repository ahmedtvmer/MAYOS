"""The fat-loss walk starts at the right step and changes with the Player (#1337)."""

from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from core import cardio_steps as rules
from core.cardio_steps import CardioSession, StepChange, next_change
from service import cardio_steps
from service.programs import program_position_fields

DAY_ONE = date(2027, 1, 4)
PLAYER = "00000000-0000-4000-8000-000000000001"


def _session(feel="right", minutes=25):
    return CardioSession(minutes, 25, feel)


@pytest.mark.parametrize(
    ("feel", "weight_kg", "expected"),
    [
        ("hard", 70, 1), ("not_sure", 70, 1), ("ok", 70, 2), ("easy", 70, 3),
        ("easy", 91.8, 3), ("easy", 91.9, 2), ("ok", 120, 2), ("hard", 120, 1),
    ],
)
def test_start_step_follows_the_answer_and_the_bmi_limit(feel, weight_kg, expected):
    assert rules.start_step(feel, height_cm=175, weight_kg=weight_kg) == expected


@pytest.mark.parametrize(
    ("sessions", "days", "pain", "expected"),
    [
        ([_session()] * 3, 7, False, StepChange(3, "ready")),
        ([_session()] * 3, 6, False, None),
        ([_session()] * 2, 30, False, None),
        ([_session()] * 3, 7, True, None),
        ([_session(), _session(None), _session()], 7, False, None),
        ([_session(), _session(minutes=24), _session()], 7, False, None),
        ([_session("too_hard"), _session(), _session()], 7, False, None),
        ([_session("too_hard")], 0, False, None),
        ([_session("too_hard"), _session("too_hard")], 0, False, StepChange(1, "too_hard")),
        ([_session("too_hard"), _session(), _session("too_hard")], 9, False, None),
        ([_session("too_hard", minutes=10)], 0, False, StepChange(1, "too_hard")),
        ([], 9, False, None),
    ],
)
def test_sessions_move_the_step_up_down_or_hold(sessions, days, pain, expected):
    assert next_change(2, sessions, days_on_step=days, has_pain=pain) == expected


def test_steps_stop_at_both_ends():
    assert next_change(5, [_session("easy")] * 3, days_on_step=30, has_pain=False) is None
    assert next_change(1, [_session("too_hard")] * 2, days_on_step=30, has_pain=False) is None
    assert rules.change_after_break(1, 30) is None


def test_a_break_counts_from_fourteen_days():
    assert rules.change_after_break(3, 13) is None
    assert rules.change_after_break(3, 14) == StepChange(2, "break")


@pytest.mark.parametrize("minutes", [10, 15, 25])
def test_short_sessions_keep_the_fat_loss_reason(minutes):
    from agent.ProgramState import CardioPrescriptionSchema
    from agent.program_rationale import CARDIO_FAT_LOSS_FINISHER, _day_rationale

    for settings in (
        {"machine": "treadmill", **rules.step_settings(1)},
        {"machine": "outdoor_walk_run"},
    ):
        cardio = CardioPrescriptionSchema.model_validate({**settings, "minutes": minutes})
        day = SimpleNamespace(cardio=cardio, warmup_exercises=[], day_order=1)
        assert _day_rationale(day, None)["cardio"]["code"] == CARDIO_FAT_LOSS_FINISHER


class _NoAssignments:
    def get_active_assignment_for_player(self, _account_id):
        return None


class _CoachedPlayer:
    def get_active_assignment_for_player(self, _account_id):
        return {"coach_account_id": "coach-1", "started_at": "2000-01-01"}


@pytest.fixture
def walk(fresh_store, monkeypatch):
    monkeypatch.setenv("CARDIO_STEPS_ENABLED", "1")
    return _Walk(fresh_store.ledger)


class _Walk:
    """A two-day Program with the walk on both days, and workouts logged on it."""

    def __init__(self, ledger):
        self.ledger = ledger
        self.db = _NoAssignments()
        self.count = 0

    def program(self, step, *, coach=None):
        cardio = {"machine": "treadmill", "minutes": 25, **rules.step_settings(step)}
        self.ledger.save_training_program(
            {
                "program_name": "Fat loss", "weekly_frequency": 2, "split_type": "custom",
                "days": [
                    {"day_name": f"Day {order}", "day_order": order, "cardio": cardio,
                     "exercises": [{"exercise_id": "unused", "target_sets": 1,
                                    "target_reps_min": 8, "target_reps_max": 8}]}
                    for order in (1, 2)
                ],
            },
            published_by_coach_account_id=coach,
        )

    def log(self, feel, day, *, minutes=25, version=None):
        self.count += 1
        session_id = f"walk-{self.count}"
        performed = (DAY_ONE + timedelta(days=day)).isoformat()
        self.ledger.conn.execute(
            "INSERT INTO workout_sessions (id,session_date,split_name,started_at,completed_at,"
            "program_version,program_week_order,program_day_order) VALUES (?,?,?,?,?,?,1,1)",
            (session_id, performed, "Day 1", performed, performed,
             version or self.ledger.get_active_program().version),
        )
        self.ledger.log_session_cardio(
            session_id, [{"machine": "treadmill", "minutes": minutes}], performed
        )
        self.ledger.log_session_cardio_feel(session_id, feel, performed)
        cardio_steps.after_session(self.db, self.ledger, PLAYER, session_id, performed)
        return session_id

    @property
    def steps(self):
        return [rules.step_of(day.cardio) for day in self.ledger.get_active_program().days]

    @property
    def state(self):
        return cardio_steps.state(
            self.ledger, self.ledger.get_active_program(), player_controls=True
        )


def test_old_walk_too_hard_moves_to_step_two_once(walk):
    walk.program(5)
    assert walk.state == {"step": 5, "ask_start": False, "change": None}
    walk.log("too_hard", 0)
    assert walk.steps == [2, 2]
    assert walk.state["change"]["reason"] == "old_walk_too_hard"
    assert walk.state["change"]["before"] == {"speed_kmh": 5.0, "incline_pct": 10.0}
    assert walk.state["change"]["now"] == {"speed_kmh": 3.0, "incline_pct": 8.0}


@pytest.mark.parametrize("feel", [None, "easy", "right"])
def test_old_walk_stays_without_a_too_hard_answer(walk, feel):
    walk.program(5)
    version = walk.ledger.get_active_program().version
    walk.log(feel, 0)
    assert walk.steps == [5, 5]
    assert walk.ledger.get_active_program().version == version


def test_three_good_sessions_step_up_and_keep_the_old_version(walk):
    walk.program(1)
    first_version = walk.ledger.get_active_program().version
    for day in (0, 3, 7):
        assert walk.steps == [1, 1]
        walk.log("right", day)
    assert walk.steps == [2, 2]
    old = walk.ledger.get_program_by_version(first_version)
    assert [rules.step_of(day.cardio) for day in old.days] == [1, 1]


def test_no_start_answer_begins_at_step_one_and_still_follows_the_rules(walk):
    walk.program(1)
    assert walk.state["ask_start"] is True
    walk.log(None, 0)
    assert walk.state["ask_start"] is False


def test_start_answer_moves_the_walk_and_is_asked_once(walk):
    walk.program(1)
    cardio_steps.answer_start(walk.db, walk.ledger, PLAYER, "ok", DAY_ONE)
    assert walk.steps == [2, 2]
    assert walk.state == {"step": 2, "ask_start": False, "change": None}
    with pytest.raises(cardio_steps.CardioStepError):
        cardio_steps.answer_start(walk.db, walk.ledger, PLAYER, "easy", DAY_ONE)


def test_an_edited_program_payload_keeps_the_walk_step(walk):
    """#1360: an edit or a swap answers with a payload, not the stored Program."""
    walk.program(1)
    stored = walk.ledger.get_active_program()

    from_store = program_position_fields(walk.ledger, stored, player_controls=True)
    from_edit = program_position_fields(
        walk.ledger, stored.model_dump(), player_controls=True
    )

    assert from_edit == from_store
    assert from_edit["cardio_step"]["step"] == 1


def test_keep_the_old_one_restores_the_step_and_counts_again(walk):
    walk.program(1)
    for day in (0, 3, 7):
        walk.log("right", day)
    change = walk.state["change"]
    cardio_steps.keep_old(walk.db, walk.ledger, PLAYER, change["id"], DAY_ONE + timedelta(days=7))
    assert walk.steps == [1, 1]
    assert walk.state["change"] is None
    walk.log("right", 9)
    assert walk.steps == [1, 1]
    with pytest.raises(cardio_steps.CardioStepError):
        cardio_steps.keep_old(walk.db, walk.ledger, PLAYER, change["id"], DAY_ONE)


def test_a_change_is_shown_until_the_next_walk(walk):
    walk.program(5)
    walk.log("too_hard", 0)
    assert walk.state["change"] is not None
    walk.log("right", 2)
    assert walk.state["change"] is None


def test_a_break_steps_down_once(walk):
    walk.program(1)
    cardio_steps.answer_start(walk.db, walk.ledger, PLAYER, "easy", DAY_ONE)
    start = walk.steps[0]
    walk.log("right", 1)

    def check(day):
        return cardio_steps.check_break(
            walk.db, walk.ledger, PLAYER, DAY_ONE + timedelta(days=day)
        )

    assert check(14) is False
    assert check(15) is True
    assert walk.steps == [start - 1] * 2
    assert check(60) is False


def test_walking_pain_blocks_a_step_up(walk):
    walk.program(1)
    walk.ledger.conn.execute(
        "INSERT INTO injury_records (id,body_area,description,reported_at,status)"
        " VALUES ('i1','knee','Knee pain','2027-01-04','reported')"
    )
    for day in (0, 3, 7):
        walk.log("easy", day)
    assert walk.steps == [1, 1]


def test_a_coach_program_is_never_changed(walk):
    walk.program(5, coach="coach-1")
    walk.db = _CoachedPlayer()
    walk.log("too_hard", 0)
    assert walk.steps == [5, 5]
    with pytest.raises(cardio_steps.CardioStepError):
        cardio_steps.answer_start(walk.db, walk.ledger, PLAYER, "ok", DAY_ONE)


def test_a_late_upload_from_an_older_program_does_not_count(walk):
    walk.program(5)
    old_version = walk.ledger.get_active_program().version
    walk.log("too_hard", 0)
    walk.log("too_hard", 1, version=old_version)
    walk.log("too_hard", 2, version=old_version)
    assert walk.steps == [2, 2]


def test_past_cardio_calories_keep_the_walk_of_that_day(walk):
    from service.nutrition import _prescribed_cardio_calories

    walk.program(5)
    walk.log("too_hard", 0)
    sessions, _ = walk.ledger.get_cardio_day_records(DAY_ONE.isoformat())
    expected = rules.step_settings(5)
    from core.cardio_calories import estimate_cardio_calories

    assert _prescribed_cardio_calories(walk.ledger, sessions, 80.0) == estimate_cardio_calories(
        {"machine": "treadmill", "minutes": 25, **expected}, 80.0
    )["kcal"]


def test_new_programs_keep_the_players_step(walk):
    assert cardio_steps.step_for_new_program(walk.ledger) == 1
    walk.program(5)
    assert cardio_steps.step_for_new_program(walk.ledger) == 5
    walk.log("too_hard", 0)
    assert cardio_steps.step_for_new_program(walk.ledger) == 2


def test_switched_off_changes_nothing(walk, monkeypatch):
    monkeypatch.delenv("CARDIO_STEPS_ENABLED")
    walk.program(5)
    walk.log("too_hard", 0)
    assert walk.steps == [5, 5]
    assert walk.state is None
    assert cardio_steps.step_for_new_program(walk.ledger) is None


ASSIGNMENT = {"coach_account_id": "coach-1", "started_at": "2000-01-01"}


@pytest.fixture
def coached(walk):
    walk.db = _CoachedPlayer()
    return walk


def _suggested(walk, day):
    from service import coach_cardio

    found = coach_cardio.suggestion(
        walk.ledger, ASSIGNMENT, walk.ledger.get_active_program(), DAY_ONE + timedelta(days=day)
    )
    return found and (found["from_step"], found["to_step"], found["reason"])


def test_a_coached_player_is_asked_how_the_walk_felt_and_nothing_else(coached):
    coached.program(3, coach="coach-1")
    assert cardio_steps.state(
        coached.ledger, coached.ledger.get_active_program(), player_controls=False
    ) == {"step": 3, "ask_start": False, "change": None}


@pytest.mark.parametrize(
    ("sessions", "today", "expected"),
    [
        ([("too_hard", 0, 25)], 0, None),
        ([("too_hard", 0, 25), ("too_hard", 2, 25)], 2, (3, 2, "too_hard")),
        ([("too_hard", 0, 10)], 0, (3, 2, "too_hard_short")),
        ([("right", 0, 25), ("easy", 3, 25), ("right", 7, 25)], 7, (3, 4, "ready")),
        ([("right", 0, 25), ("easy", 3, 25), ("right", 6, 25)], 6, None),
        ([(None, 0, 25)], 13, None),
        ([(None, 0, 25)], 14, (3, 2, "break")),
    ],
)
def test_the_coach_gets_a_suggestion_and_the_program_stays(coached, sessions, today, expected):
    coached.program(3, coach="coach-1")
    for feel, day, minutes in sessions:
        coached.log(feel, day, minutes=minutes)
    assert _suggested(coached, today) == expected
    assert coached.steps == [3, 3]


def test_a_break_never_suggests_a_harder_walk(coached):
    coached.program(1, coach="coach-1")
    for day in (0, 3, 7):
        coached.log("right", day)
    assert _suggested(coached, 7) == (1, 2, "ready")
    assert _suggested(coached, 21) is None


def test_a_coach_edit_keeps_the_count_while_the_walk_is_the_same(coached):
    coached.program(3, coach="coach-1")
    coached.log("too_hard", 0)
    coached.program(3, coach="coach-1")
    coached.log("too_hard", 2)
    assert _suggested(coached, 2) == (3, 2, "too_hard")
    coached.program(4, coach="coach-1")
    assert _suggested(coached, 2) is None
    coached.log("too_hard", 4)
    assert _suggested(coached, 4) is None


def test_no_suggestion_when_the_player_controls_it_or_it_is_switched_off(coached, monkeypatch):
    coached.program(3)
    coached.log("too_hard", 0, minutes=10)
    assert _suggested(coached, 0) is None
    coached.program(3, coach="coach-1")
    coached.log("too_hard", 1, minutes=10)
    assert _suggested(coached, 1) == (3, 2, "too_hard_short")
    monkeypatch.setenv("CARDIO_STEPS_ENABLED", "0")
    assert _suggested(coached, 1) is None
