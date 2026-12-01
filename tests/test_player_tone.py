"""The assistant talks the way the Player talks; code learns the tone from chat (#899)."""

import pytest
from langchain_core.messages import HumanMessage

from agent import player_tone
from agent.player_card import build_player_card
from agent.player_prompt import build_player_chat_prompt
from tests.fakes.chat_model import ScriptedChatModel
from tests.test_player_chat_privacy import (  # noqa: F401 - api is a pytest fixture
    _authed,
    _force_free_form_coaching_intent,
    _register,
    api,
)


@pytest.mark.parametrize("message,dialect,register", [
    ("يسطا انا اتمرنت شيست النهارده", "egyptian", "street"),
    ("يا باشا عايز أزود الباي", "egyptian", "street"),
    ("عايز أعرف أعمل ايه في الرجل", "egyptian", None),
    ("ماذا يجب أن أفعل لكي أزيد قوة الصدر؟ هل هذا البرنامج مناسب؟", "msa", None),
    ("لو سمحت حضرتك ممكن تقولي البرنامج بتاع النهارده", "egyptian", "formal"),
    ("ya basha ana 3ayez a3raf el program", "franco", "street"),
    ("ana etmarant chest enaharda, keda tamam?", "franco", None),
    ("bro I hit a new bench PR today", "english", "street"),
    ("Could you please tell me how many sets I should do?", "english", "formal"),
    ("What should I eat after training?", "english", None),
])
def test_detect_reads_language_and_tone_from_markers(message, dialect, register):
    assert player_tone.detect(message) == player_tone.ToneObservation(dialect, register)


@pytest.mark.parametrize("message", ["ok", "👍", "5x5", "yes"])
def test_short_or_unclear_messages_show_no_tone(message):
    assert player_tone.detect(message) == player_tone.ToneObservation(None, None)


def test_set_notation_is_not_franco():
    assert player_tone.detect("did 5x5 at 100 then 3x8").dialect != "franco"


def test_tone_is_saved_after_three_messages_and_one_joke_changes_nothing(fresh_store):
    ledger = fresh_store.ledger

    player_tone.observe(ledger, "يسطا انا اتمرنت شيست")
    player_tone.observe(ledger, "يا باشا عايز أزود الباي")
    assert ledger.get_player_tone() == {"dialect": None, "register": None}
    player_tone.observe(ledger, "تمام يا معلم كده")
    assert ledger.get_player_tone() == {"dialect": "egyptian", "register": "street"}

    player_tone.observe(ledger, "لو سمحت حضرتك عايز البرنامج")  # one formal message
    player_tone.observe(ledger, "يسطا عايز أتمرن رجل")
    assert ledger.get_player_tone()["register"] == "street"


def test_a_new_tone_replaces_the_saved_one_after_three_messages(fresh_store):
    ledger = fresh_store.ledger
    ledger.set_player_tone("egyptian", "street")

    for _ in range(3):
        player_tone.observe(ledger, "لو سمحت حضرتك عايز أعرف البرنامج")

    assert ledger.get_player_tone() == {"dialect": "egyptian", "register": "formal"}


def test_ten_plain_messages_bring_a_street_tone_back_to_friendly(fresh_store):
    ledger = fresh_store.ledger
    ledger.set_player_tone("egyptian", "street")

    for _ in range(player_tone.QUIET_TO_RESET - 1):
        player_tone.observe(ledger, "عايز أعرف أعمل ايه النهارده")
    assert ledger.get_player_tone()["register"] == "street"
    player_tone.observe(ledger, "عايز أعرف أعمل ايه النهارده")

    assert ledger.get_player_tone()["register"] == "friendly"


def test_a_broken_ledger_never_fails_the_turn():
    class Broken:
        def get_player_tone_state(self):
            raise RuntimeError("boom")

    player_tone.observe(Broken(), "يسطا انا اتمرنت")


def test_settings_choice_and_clear(fresh_store):
    ledger = fresh_store.ledger

    assert ledger.set_player_tone("franco", None) == {"dialect": "franco", "register": None}
    with pytest.raises(ValueError):
        ledger.set_player_tone("klingon", None)
    ledger.clear_player_tone()

    assert ledger.get_player_tone() == {"dialect": None, "register": None}


def test_card_talk_line_uses_fixed_labels_only(fresh_store):
    ledger = fresh_store.ledger
    ledger.set_player_tone("franco", "street")

    card = build_player_card(ledger, fresh_store)

    assert card.talk == (
        "Talk: Franco (Egyptian Arabic in Latin letters), street-casual, like a gym buddy"
        " (يسطا، يا باشا، يا معلم). Answer the same way, familiar but respectful."
    )


def test_franco_message_gets_a_franco_reply_language():
    payload = build_player_chat_prompt(
        {"messages": [HumanMessage(content="ya basha ana 3ayez a3raf el program")]},
        prompt_budget=lambda: 100_000,
    )

    assert "Reply language for this turn: Franco (Egyptian Arabic in Latin letters" in payload[0].content


@pytest.mark.parametrize("message,franco", [
    ("ya basha ana 3ayez a3raf el program", True),
    ("a3mel kam set lel dahr fel osbo3?", True),
    ("يسطا انا اتمرنت شيست", False),
    ("how many sets for chest?", False),
])
def test_only_a_franco_turn_ends_with_the_franco_script_line(message, franco):
    # #931: the Arabic-script Egyptian rules otherwise win and the reply comes back in Arabic script.
    from agent.player_prompt import FRANCO_SCRIPT_THIS_TURN

    core = build_player_chat_prompt(
        {"messages": [HumanMessage(content=message)]}, prompt_budget=lambda: 100_000,
    )[0].content

    assert core.endswith(FRANCO_SCRIPT_THIS_TURN.strip()) is franco
    assert ("no Arabic-script letters at all" in core) is franco


def test_prompt_mirrors_street_words_but_never_insults():
    payload = build_player_chat_prompt(
        {"messages": [HumanMessage(content="يسطا انا اتمرنت شيست")]}, prompt_budget=lambda: 100_000,
    )
    core = payload[0].content

    assert "gym buddy" in core
    assert "Street words (يسطا/يا باشا/يا معلم/bro): answer with the same familiar words" in core
    assert "never copy insults, swearing or crude words" in core
    assert "no street slang" not in core


@pytest.mark.parametrize("message,saved,line", [
    ("يسطا انا اتمرنت شيست", None, "Tone for this turn: street-casual."),
    ("bro how many sets for chest?", None, "Tone for this turn: street-casual."),
    ("طب والراحة بين السيتات كام؟", {"dialect": "egyptian", "register": "street"},
     "Tone for this turn: street-casual."),
    ("لو سمحت حضرتك عايز البرنامج", {"dialect": "egyptian", "register": "street"},
     "Tone for this turn: formal; no street words."),
])
def test_the_turn_gets_a_tone_line_from_the_latest_message_then_the_saved_tone(message, saved, line):
    payload = build_player_chat_prompt(
        {"messages": [HumanMessage(content=message)], "player_tone": saved}, prompt_budget=lambda: 100_000,
    )

    assert line in payload[0].content
    assert payload[0].content.count("Tone for this turn:") == 1


def test_a_plain_turn_without_a_saved_tone_gets_no_tone_line():
    payload = build_player_chat_prompt(
        {"messages": [HumanMessage(content="how many sets for chest?")]}, prompt_budget=lambda: 100_000,
    )

    assert "Tone for this turn:" not in payload[0].content


def test_chat_learns_the_tone_and_the_next_prompt_carries_it(api, monkeypatch):
    from agent import assistant_graph

    _force_free_form_coaching_intent(monkeypatch)
    client, _db = api
    headers = _authed(_register(client, "tone-player")["access_token"])
    model = ScriptedChatModel(["عاش يا باشا"] * 4)
    monkeypatch.setattr(assistant_graph, "llm", model)

    for message in ("يسطا انا اتمرنت شيست", "يا باشا عايز أزود الباي", "تمام يا معلم كده"):
        with client.stream("POST", "/chat/messages", headers=headers, json={"content": message}) as response:
            assert response.status_code == 200
            response.read()

    assert client.get("/chat/tone", headers=headers).json() == {"dialect": "egyptian", "register": "street"}
    assert client.delete("/chat/history", headers=headers).status_code == 204
    with client.stream("POST", "/chat/messages", headers=headers, json={"content": "what now?"}) as response:
        response.read()
    system = model.calls[-1]["messages"][0].content
    assert "Talk: Egyptian Arabic, street-casual" in system
    assert "Tone for this turn: street-casual." in system  # saved tone, plain latest message


def test_tone_api_sets_validates_and_clears(api):
    client, _db = api
    headers = _authed(_register(client, "tone-settings")["access_token"])

    saved = client.put("/chat/tone", headers=headers, json={"dialect": "english", "register": "formal"})
    assert saved.status_code == 200 and saved.json() == {"dialect": "english", "register": "formal"}
    assert client.put("/chat/tone", headers=headers, json={"dialect": "klingon"}).status_code == 422
    assert client.delete("/chat/tone", headers=headers).status_code == 204
    assert client.get("/chat/tone", headers=headers).json() == {"dialect": None, "register": None}
