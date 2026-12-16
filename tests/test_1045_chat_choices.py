"""#1045: closed questions get buttons; reps preference changes in chat."""

from __future__ import annotations

import json

import pytest

from agent import reps_preference_chat as reps
from agent.ask_choice import (
    MODEL_CHOICE_OFFER_KIND,
    build_ask_choice_tool,
    choice_reply_actions,
    clean_options,
)


@pytest.mark.parametrize(
    "query",
    [
        "change my reps",
        "can u chnage my reps pls",
        "I want heavier, lower reps",
        "lower reps",
        "more reps please",
        "switch my rep range",
        "update rep preference",
        "rep range",
        "reeps lower",
        "عايز عدات أقل",
        "غير العدّات",
        "عايز تكرارات اكتر",
        "3ayez 3adat a2al",
        "8ayar el reps",
    ],
)
def test_reps_requests_are_recognized_in_loose_wording(query):
    assert reps.is_reps_request(query), query


@pytest.mark.parametrize(
    "query",
    [
        "how many sets for bench?",
        "more reps on bench today?",
        "I did 8 reps",
        "what's my program",
        "عملت ٨ عدات في البنش",
        "",
    ],
)
def test_other_messages_are_not_reps_requests(query):
    assert not reps.is_reps_request(query), query


@pytest.mark.parametrize("language", ["en", "ar"])
def test_reps_question_shows_three_buttons_with_one_line_each(language):
    reply = reps.question(language, "balanced")
    actions = reply["reply_actions"]
    assert [action["answer"] for action in actions] == ["reps low", "reps balanced", "reps high"]
    assert all(action["offer_kind"] == reps.REPS_OFFER_KIND for action in actions)
    assert all(action["style"] == "choice" for action in actions)
    assert reply["response_content"].count("•") == 3
    assert [action["label_en"] for action in actions] == ["Low reps", "Balanced", "High reps"]


def test_a_tap_counts_only_on_the_latest_reps_question():
    actions = reps.question("en", None)["reply_actions"]
    assert reps.tapped_value("reps high", actions) == "high"
    assert reps.tapped_value("reps high", []) is None
    assert reps.tapped_value("high", actions) is None


class _Ledger:
    ledger_id = "player"

    def __init__(self, rep_preference="balanced"):
        self.profile = {"rep_preference": rep_preference}

    def get_player_profile(self):
        return dict(self.profile)


def test_a_tap_saves_through_the_profile_path_and_rebuilds(monkeypatch):
    calls = []

    def fake_update(store, ledger_id, payload, account_id, ledger):
        calls.append(payload)
        return {"program_rebuilt": True, "program_blocked": False}

    monkeypatch.setattr("service.profile.update_profile", fake_update)
    ledger = _Ledger("balanced")
    actions = reps.question("en", "balanced")["reply_actions"]
    reply = reps.turn("reps low", ledger, object(), "acct", actions, "en")
    assert calls == [{"rep_preference": "low"}]
    assert "Low reps" in reply["response_content"]
    assert "rebuilt" in reply["response_content"]

    ar = reps.turn("reps low", _Ledger("low"), object(), "acct", actions, "ar")
    assert calls == [{"rep_preference": "low"}]  # same value: nothing saved
    assert "أصلًا" in ar["response_content"]


def test_a_request_asks_and_other_text_passes(monkeypatch):
    ledger = _Ledger()
    asked = reps.turn("change my reps", ledger, object(), "acct", [], "en")
    assert len(asked["reply_actions"]) == 3
    assert reps.turn("what's my program", ledger, object(), "acct", [], "en") is None


def test_coach_controlled_program_saves_and_says_so(monkeypatch):
    monkeypatch.setattr(
        "service.profile.update_profile",
        lambda *a, **k: {"program_rebuilt": False, "program_blocked": True},
    )
    actions = reps.question("en", None)["reply_actions"]
    reply = reps.turn("reps high", _Ledger("balanced"), object(), "acct", actions, "en")
    assert "Coach" in reply["response_content"]


def test_options_are_cleaned_capped_and_deduplicated():
    assert clean_options(["Monday", " monday ", "• Tuesday", "", "x" * 41]) == ["Monday", "Tuesday"]
    assert len(clean_options([f"Day {i}" for i in range(10)])) == 6


def test_ask_choice_records_buttons_and_never_saves():
    choices: list = []
    tools, definitions = build_ask_choice_tool(choices)
    assert [tool.name for tool in tools] == ["ask_choice"] and "ask_choice" in definitions
    result = json.loads(tools[0].invoke({"question": "Which day?", "options": ["Monday", "Wednesday"]}))
    assert result["status"] == "buttons_shown"
    actions = choice_reply_actions(choices)
    assert [action["answer"] for action in actions] == ["Monday", "Wednesday"]
    assert all(action["offer_kind"] == MODEL_CHOICE_OFFER_KIND for action in actions)
    assert len({action["offer_id"] for action in actions}) == 1


def test_ask_choice_with_one_option_shows_nothing():
    choices: list = []
    tools, _ = build_ask_choice_tool(choices)
    result = json.loads(tools[0].invoke({"question": "Ok?", "options": ["Yes"]}))
    assert result["status"] == "not_shown"
    assert choice_reply_actions(choices) == []
