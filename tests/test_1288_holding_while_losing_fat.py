"""Holding strength while losing fat isn't a stall (#1288)."""

import pytest

from service.volume_review import accept_review, evaluate_review, list_pending, review_facts
from tests.test_volume_review import _seed_review

LOSE_FAT = {"current_goal": "lose_fat"}


def _only_muscle(ledger, program, profile, today):
    [muscle] = review_facts(ledger, program, profile, today)["muscles"]
    return muscle


@pytest.mark.parametrize(
    "goal",
    [LOSE_FAT, {"current_goal": "I want to lose fat"}, {"long_term_goal": "I want to lose fat"}],
    ids=["chosen", "older text", "older long-term text"],
)
def test_flat_strength_while_losing_fat_is_holding(fresh_store, goal):
    ledger, program, profile, today, _ = _seed_review(fresh_store, "stalled")

    muscle = _only_muscle(ledger, program, {**profile, **goal}, today)

    assert (muscle["verdict"], muscle["set_delta"], muscle["edits"]) == ("holding", 0, [])
    assert "holding its strength" in muscle["reason"]


@pytest.mark.parametrize("goal", ["build_muscle", "stay_fit", None])
def test_flat_strength_with_another_goal_is_still_stalled(fresh_store, goal):
    ledger, program, profile, today, _ = _seed_review(fresh_store, "stalled")

    muscle = _only_muscle(ledger, program, {**profile, "current_goal": goal}, today)

    assert muscle["verdict"] == "stalled"
    assert muscle["set_delta"] > 0


@pytest.mark.parametrize("trend", ["regressing", "progressing"])
def test_other_trends_are_judged_the_same_while_losing_fat(fresh_store, trend):
    ledger, program, profile, today, _ = _seed_review(fresh_store, trend)

    assert _only_muscle(ledger, program, {**profile, **LOSE_FAT}, today) == _only_muscle(
        ledger, program, profile, today
    )


def test_flat_strength_with_poor_recovery_still_removes_sets_while_losing_fat(fresh_store):
    ledger, program, profile, today, _ = _seed_review(fresh_store, "stalled")
    program.days[0].exercises[0].set_groups[0].sets = 5
    ledger.conn.execute("UPDATE workout_sessions SET readiness_score = 1")

    muscle = _only_muscle(ledger, program, {**profile, **LOSE_FAT}, today)

    assert muscle["verdict"] == "under_recovered"
    assert muscle["set_delta"] < 0


def test_pending_added_sets_are_withdrawn_after_switching_to_losing_fat(fresh_store):
    ledger, program, profile, today, _ = _seed_review(fresh_store, "stalled")
    review = evaluate_review(ledger, program, profile, today)
    assert review["status"] == "pending"
    ledger.upsert_player_profile({**(ledger.get_player_profile() or {}), **profile, **LOSE_FAT})

    [shown] = list_pending(ledger, int(program.version))
    with pytest.raises(ValueError, match="review_not_pending"):
        accept_review(fresh_store, ledger, "player-one", review["review_id"])

    assert shown["status"] == "informational"
    assert [(item["verdict"], item["set_delta"]) for item in shown["muscles"]] == [("holding", 0)]
    assert int(ledger.get_active_program().version) == int(program.version)
