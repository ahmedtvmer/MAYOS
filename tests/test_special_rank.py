"""A special rank for one player, and the way back to the XP rank."""

import pytest

from database import special_ranks
from scripts import special_rank as script
from service import xp
from service.training_status import get_training_status


class _Ledger:
    """The XP reads commit_xp_summary makes, for a session that crossed 80 XP."""

    def xp_awards_for_session(self, _session_id):
        return [{"kind": "planned_workout", "xp": 5}]

    def xp_session_counted(self, _session_id):
        return True

    def xp_total(self):
        return 82


def test_special_rank_replaces_the_xp_rank_with_no_next_rank():
    progress = xp.rank_progress(700, {"name_en": "Larper", "name_ar": "لاربر"})
    assert progress["rank"] == {"id": "special", "name_en": "Larper", "name_ar": "لاربر", "threshold": 0}
    assert progress["next_rank"] is None and progress["xp_for_next_rank"] is None
    assert progress["xp_total"] == 700


def test_a_special_rank_never_ranks_up():
    normal = xp.commit_xp_summary(_Ledger(), "s1", 77)
    assert normal["rank_up"]["id"] == "regular"
    special = xp.commit_xp_summary(_Ledger(), "s1", 77, {"name_en": "Larper", "name_ar": "لاربر"})
    assert special["rank_up"] is None
    assert special["rank"]["id"] == "special" and special["xp_total"] == 82


def test_set_show_and_clear_go_back_to_the_xp_rank(fresh_store):
    account_id = fresh_store.create_account("ebrahim-2")
    account = fresh_store.get_account(account_id)
    with fresh_store.open_ledger(account["ledger_id"]):
        pass

    assert script.run(fresh_store, "show", "ebrahim-2") == "ebrahim-2: normal XP rank"
    message = script.run(fresh_store, "set", "ebrahim-2", "Larper", "لاربر")
    assert "Undo: special_rank.py clear ebrahim-2" in message
    assert special_ranks.get(fresh_store, account_id) == {"name_en": "Larper", "name_ar": "لاربر"}
    status = get_training_status(fresh_store, account["ledger_id"], account_id)
    assert status.xp["rank"]["name_en"] == "Larper" and status.xp["next_rank"] is None

    assert script.run(fresh_store, "clear", "ebrahim-2") == "ebrahim-2: back to the normal XP rank"
    status = get_training_status(fresh_store, account["ledger_id"], account_id)
    assert status.xp["rank"]["id"] == "rookie" and status.xp["next_rank"]["id"] == "regular"
    assert script.run(fresh_store, "clear", "ebrahim-2") == "ebrahim-2: had no special rank"


def test_unknown_players_and_empty_names_are_refused(fresh_store):
    with pytest.raises(LookupError):
        script.run(fresh_store, "show", "nobody")
    fresh_store.create_account("someone")
    with pytest.raises(ValueError):
        script.run(fresh_store, "set", "someone", "Larper", "  ")
