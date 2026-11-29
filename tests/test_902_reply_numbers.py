"""#902: Player-data figures in a reply must come from what the model was given."""

import logging

import pytest

from agent import assistant_graph, reply_numbers
from tests.fakes.chat_model import ScriptedChatModel
from tests.test_808_routing_swaps import (  # noqa: F401 - program_store is a pytest fixture
    _seed_program, _turn, program_store,
)


def _kinds(reply):
    return [(number.kind, number.value) for number in reply_numbers.extract(reply)]


@pytest.mark.parametrize("reply,expected", [
    ("Last time you did 82.5 kg for 8.", [("weight", 82.5)]),
    ("آخر مرة شلت ٨٠ كيلو في البنش.", [("weight", 80.0)]),
    ("You ate 1840 kcal and 120 g protein today.", [("energy", 1840.0), ("grams", 120.0)]),
    ("امبارح أكلت 2100 سعرة.", [("energy", 2100.0)]),
    # The baseline's one false flag: a thousands comma read as a decimal.
    ("Nov 28 — 1,240 kcal logged.", [("energy", 1240.0)]),
    ("Use 2,5 kg plates.", [("weight", 2.5)]),
    ("Your last session was on 2026-11-25.", [("date", "2026-11-25")]),
    ("Waist is 84 cm now.", [("measure", 84.0)]),
])
def test_player_figures_are_extracted_in_english_and_arabic(reply, expected):
    assert _kinds(reply) == expected


@pytest.mark.parametrize("reply", [
    "Do 3 sets of 8-12 and rest 2 minutes.",
    "Aim for 60-80 kg on the working sets.",
    "Next time add 2.5 kg.",
    "زود 2.5 كيلو المرة الجاية.",
    "That's about 2500 kcal a day for you.",
    "≈ 140 g protein is a good target.",
    "البروتين تقريبًا 150 جرام بروتين.",
])
def test_coaching_numbers_ranges_advice_and_estimates_are_not_checked(reply):
    assert reply_numbers.extract(reply) == []


def test_a_figure_from_the_sources_is_supported():
    sources = ["Player card ... Lat Pulldown 75 kg x 10 on 2026-11-25", "get_workout_history: 77.5"]

    assert reply_numbers.unsupported("You pulled 77.5 kg on 2026-11-25.", sources) == []


def test_sums_differences_and_rounding_are_supported():
    sources = ["targets 2600 kcal", "food logged today: 1400 kcal", "weight 80.27"]

    assert reply_numbers.unsupported("You have 1200 kcal left.", sources) == []  # 2600 - 1400
    assert reply_numbers.unsupported("You weigh 80.3 kg.", sources) == []  # rounding


def test_an_invented_figure_is_flagged():
    flagged = reply_numbers.unsupported("You did 97 kg on 2026-11-20.", ["Lat Pulldown 75 kg on 2026-11-25"])

    assert [(number.kind, number.value) for number in flagged] == [("weight", 97.0), ("date", "2026-11-20")]


def test_the_fallback_drops_only_sentences_with_unverified_figures():
    reply = "Your pulldown is moving well. Last time you did 97 kg. Keep 1-2 RIR."
    flagged = reply_numbers.unsupported(reply, ["75 kg"])

    fallback = reply_numbers.without_flagged_sentences(reply, flagged, "en")

    assert "97" not in fallback
    assert "Your pulldown is moving well." in fallback and "Keep 1-2 RIR." in fallback
    assert fallback.endswith("ask me to look them up in your log.")


# --- in the chat turn ------------------------------------------------------------

INVENTED = "Last time you hit 143.5 kg on kneeling crunch, nice work."
HONEST = "No Kneeling Crunch sets are logged yet, so start light."


def _run(program_store, monkeypatch, check_mode, turns):
    monkeypatch.setenv("MAYOS_REPLY_NUMBER_CHECK", check_mode)
    _seed_program(program_store, {"Leg Day": ["Kneeling Crunch", "barbell squat", "leg press"]})
    model = ScriptedChatModel(turns)
    monkeypatch.setattr(assistant_graph, "llm", model)
    state = _turn("how heavy should my kneeling crunch be?")
    "".join(assistant_graph.stream_assistant_turn(state, ledger=program_store.ledger, store=program_store))
    return state, model


def test_off_by_default_keeps_the_reply(program_store, monkeypatch):
    monkeypatch.delenv("MAYOS_REPLY_NUMBER_CHECK", raising=False)
    state, model = _run(program_store, monkeypatch, "off", [INVENTED])

    assert state["response_content"] == INVENTED
    assert len(model.calls) == 1


def test_log_mode_logs_the_kind_only_and_keeps_the_reply(program_store, monkeypatch, caplog):
    with caplog.at_level(logging.INFO):
        state, _model = _run(program_store, monkeypatch, "log", [INVENTED])

    assert state["response_content"] == INVENTED
    logged = [record.getMessage() for record in caplog.records if "[REPLY_NUMBERS]" in record.getMessage()]
    assert logged == ["[REPLY_NUMBERS] would_block kinds=weight count=1"]
    assert "97" not in logged[0]


def test_enforce_regenerates_once_with_a_correction_note(program_store, monkeypatch):
    state, model = _run(program_store, monkeypatch, "enforce", [INVENTED, HONEST])

    assert state["response_content"] == HONEST
    assert len(model.calls) == 2
    assert "143.5 kg" in str(model.calls[1]["messages"][-1].content)  # the correction names the figure


def test_enforce_falls_back_when_the_retry_still_invents(program_store, monkeypatch):
    state, model = _run(program_store, monkeypatch, "enforce", [INVENTED, "You did 151.5 kg last time. Keep going."])

    assert len(model.calls) == 2
    assert "151.5" not in state["response_content"] and "143.5" not in state["response_content"]
    assert "ask me to look them up in your log." in state["response_content"]
