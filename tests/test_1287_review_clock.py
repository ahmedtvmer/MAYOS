"""An edit delays a Volume review only for the muscles it touches (#1287)."""

import copy
from datetime import date, datetime, time, timedelta, timezone

import pytest

from agent.ProgramState import PersistedProgramSchema
from service.training_block import continues_program
from service.volume_review import accept_review, dismiss_review, evaluate_review, list_pending, review_facts

START = date(2026, 11, 2)
EDITED = START + timedelta(days=17)
FOUR_WEEKS = START + timedelta(days=28)
PROFILE = {"training_age_years": 3, "weekly_frequency": 1}
MUSCLES = {"bench": "chest", "row": "back", "squat": "quads", "curl": "biceps", "hammer": "biceps", "preacher": "biceps"}
OTHERS = {"chest", "back", "quads"}
EDITORS = pytest.mark.parametrize("editor", [None, "coach-1"], ids=["player", "coach"])


@pytest.fixture
def lifts(fresh_store):
    """Six catalog exercises, each training one main muscle."""
    rows = fresh_store.catalog_conn.execute(
        "SELECT id, name FROM exercises ORDER BY id LIMIT ?", (len(MUSCLES),)
    ).fetchall()
    chosen = {lift: (str(row[0]), str(row[1])) for lift, row in zip(MUSCLES, rows)}
    with fresh_store.catalog_conn as conn:
        for lift, (exercise_id, _name) in chosen.items():
            conn.execute("DELETE FROM exercise_muscle_credits WHERE exercise_id = ?", (exercise_id,))
            conn.execute(
                "INSERT INTO exercise_muscle_credits (exercise_id, muscle, credit, is_primary, source) "
                "VALUES (?, ?, 1.0, 1, 'reviewed')",
                (exercise_id, MUSCLES[lift]),
            )
    return chosen


def _exercise(lifts, lift):
    exercise_id, name = lifts[lift]
    return {
        "exercise_id": exercise_id, "exercise_name": name, "target_sets": 2,
        "target_reps_min": 8, "target_reps_max": 12, "target_rpe": 8, "rest_seconds": 120, "notes": "",
    }


def _program(lifts):
    return {
        "program_name": "Block test", "split_type": "full_body", "weekly_frequency": 1,
        "days": [{
            "day_name": "Full A", "day_order": 1,
            "exercises": [_exercise(lifts, lift) for lift in ("bench", "row", "squat", "curl", "hammer")],
        }],
    }


def _save(ledger, program, day, *, editor=None, edit=True):
    active = ledger.get_active_program()
    ledger.save_training_program(
        {**copy.deepcopy(program), "created_at": day.isoformat()},
        published_by_coach_account_id=editor,
        starting_position=ledger.get_program_position(active) if edit and active else None,
    )


def _train(ledger, *offsets):
    """One session of the active Program per day offset, always the same lifts."""
    program = ledger.get_active_program()
    for offset in offsets:
        day = START + timedelta(days=offset)
        stamp = datetime.combine(day, time(), tzinfo=timezone.utc).isoformat()
        session_id = f"session-{offset}"
        ledger.log_workout_session(
            session_id, day.isoformat(), "Full A", stamp, stamp,
            readiness_score=4, program_version=program.version,
        )
        for exercise in program.days[0].exercises:
            ledger.log_workout_set(
                f"{session_id}-{exercise.exercise_id}", session_id, str(exercise.exercise_id), 1, 40, 8, 8, 0
            )


def _train_and_edit(ledger, program, edited, **save_options):
    """Two and a half weeks on the first version, then an edit, up to week four."""
    _save(ledger, program, START, editor=save_options.get("editor"), edit=False)
    _train(ledger, 1, 8, 15)
    _save(ledger, edited, EDITED, **save_options)
    _train(ledger, 22, 27)


def _facts(ledger, day):
    return review_facts(ledger, ledger.get_active_program(), PROFILE, day)


def _judged(facts):
    return {item["muscle"] for item in facts["muscles"]}


def _swap(exercises, lifts):
    exercises[3] = _exercise(lifts, "preacher")


def _add(exercises, lifts):
    exercises.append(_exercise(lifts, "preacher"))


def _remove(exercises, lifts):
    del exercises[4]


def _change_sets(exercises, lifts):
    exercises[3]["target_sets"] = 3


def _change_reps(exercises, lifts):
    exercises[3]["target_reps_max"] = 15


def _reorder(exercises, lifts):
    exercises.reverse()


def _change_rest(exercises, lifts):
    exercises[3]["rest_seconds"] = 60


def _change_notes(exercises, lifts):
    exercises[3]["notes"] = "Slow on the way down"


@EDITORS
@pytest.mark.parametrize("change", [_swap, _add, _remove, _change_sets, _change_reps])
def test_changed_work_delays_only_the_muscles_it_trains(fresh_store, lifts, editor, change):
    edited = _program(lifts)
    change(edited["days"][0]["exercises"], lifts)
    _train_and_edit(fresh_store.ledger, _program(lifts), edited, editor=editor)

    facts = _facts(fresh_store.ledger, FOUR_WEEKS)

    assert _judged(facts) == OTHERS
    assert facts["waiting"] == [{
        "muscle": "biceps", "changed_on": EDITED.isoformat(),
        "check_on": (EDITED + timedelta(days=28)).isoformat(),
    }]


@EDITORS
@pytest.mark.parametrize("change", [_reorder, _change_rest, _change_notes])
def test_order_rest_and_notes_delay_nothing(fresh_store, lifts, editor, change):
    edited = _program(lifts)
    change(edited["days"][0]["exercises"], lifts)
    _train_and_edit(fresh_store.ledger, _program(lifts), edited, editor=editor)

    facts = _facts(fresh_store.ledger, FOUR_WEEKS)

    assert _judged(facts) == OTHERS | {"biceps"}
    assert facts["waiting"] == []


@EDITORS
def test_a_new_program_starts_a_new_block_for_every_muscle(fresh_store, lifts, editor):
    _train_and_edit(fresh_store.ledger, _program(lifts), _program(lifts), editor=editor, edit=False)

    facts = _facts(fresh_store.ledger, FOUR_WEEKS)

    assert facts["eligible"] is False
    assert facts["muscles"] == facts["waiting"] == []


@EDITORS
def test_a_different_number_of_training_days_starts_a_new_block(fresh_store, lifts, editor):
    edited = _program(lifts)
    edited["weekly_frequency"] = 2
    edited["days"].append({**copy.deepcopy(edited["days"][0]), "day_name": "Full B", "day_order": 2})
    _train_and_edit(fresh_store.ledger, _program(lifts), edited, editor=editor)

    assert _facts(fresh_store.ledger, FOUR_WEEKS)["eligible"] is False


def test_changed_muscle_is_reviewed_four_weeks_after_the_edit(fresh_store, lifts):
    ledger = fresh_store.ledger
    edited = _program(lifts)
    _swap(edited["days"][0]["exercises"], lifts)
    _train_and_edit(ledger, _program(lifts), edited)
    _train(ledger, 34, 41)

    day_before = _facts(ledger, EDITED + timedelta(days=27))
    on_the_day = _facts(ledger, EDITED + timedelta(days=28))

    assert "biceps" not in _judged(day_before)
    assert "biceps" in _judged(on_the_day)
    assert on_the_day["waiting"] == []


def test_a_swap_undone_before_the_next_workout_delays_nothing(fresh_store, lifts):
    ledger = fresh_store.ledger
    _save(ledger, _program(lifts), START, edit=False)
    _train(ledger, 1, 8, 15)
    swapped = _program(lifts)
    _swap(swapped["days"][0]["exercises"], lifts)
    _save(ledger, swapped, EDITED)
    _save(ledger, _program(lifts), EDITED)
    _train(ledger, 22, 27)

    assert _facts(ledger, FOUR_WEEKS)["waiting"] == []


def test_stored_review_keeps_waiting_muscles_apart_from_verdicts(fresh_store, lifts):
    ledger = fresh_store.ledger
    edited = _program(lifts)
    _swap(edited["days"][0]["exercises"], lifts)
    _train_and_edit(ledger, _program(lifts), edited)
    program = ledger.get_active_program()

    evaluate_review(ledger, program, PROFILE, FOUR_WEEKS)

    [stored] = list_pending(ledger, int(program.version))
    assert {item["muscle"] for item in stored["muscles"]} == OTHERS
    assert [item["muscle"] for item in stored["waiting"]] == ["biceps"]


def test_pending_review_is_made_again_after_an_unrelated_edit(fresh_store, lifts):
    ledger = fresh_store.ledger
    edited = _program(lifts)
    _change_notes(edited["days"][0]["exercises"], lifts)
    _train_and_edit(ledger, _program(lifts), edited)
    old = evaluate_review(ledger, ledger.get_active_program(), PROFILE, FOUR_WEEKS)
    _save(ledger, _program(lifts), FOUR_WEEKS)

    with pytest.raises(ValueError, match="program_changed"):
        accept_review(fresh_store, ledger, "player-one", old["review_id"])
    new = evaluate_review(ledger, ledger.get_active_program(), PROFILE, FOUR_WEEKS + timedelta(days=1))

    assert old["status"] == new["status"] == "pending"
    assert _judged(new) == _judged(old)


def test_dismissed_review_stays_dismissed_for_its_week_after_an_edit(fresh_store, lifts):
    ledger = fresh_store.ledger
    _train_and_edit(ledger, _program(lifts), _program(lifts))
    review = evaluate_review(ledger, ledger.get_active_program(), PROFILE, FOUR_WEEKS)
    dismiss_review(fresh_store, ledger, "player-one", review["review_id"])
    _save(ledger, _program(lifts), FOUR_WEEKS)
    program = ledger.get_active_program()

    assert evaluate_review(ledger, program, PROFILE, FOUR_WEEKS + timedelta(days=6)) is None
    assert evaluate_review(ledger, program, PROFILE, FOUR_WEEKS + timedelta(days=7)) is not None


@pytest.mark.parametrize(
    "template, frequency, kept, expected",
    [
        ("template-1", 1, 5, True),
        ("template-1", 1, 3, True),
        ("template-1", 1, 2, False),
        ("template-2", 1, 5, False),
        ("template-1", 2, 5, False),
    ],
    ids=["same", "most kept", "most replaced", "other template", "other days"],
)
def test_coach_draft_is_an_edit_or_a_new_program(lifts, template, frequency, kept, expected):
    active = PersistedProgramSchema.model_validate({**_program(lifts), "source_template_id": "template-1"})
    draft = {**_program(lifts), "weekly_frequency": frequency}
    for index, exercise in enumerate(draft["days"][0]["exercises"][kept:]):
        exercise["exercise_id"] = f"replacement-{index}"

    assert continues_program(active, draft, template) is expected


def test_first_program_has_nothing_to_continue(lifts):
    assert continues_program(None, _program(lifts), None) is False
