"""Confirmed Player facts: offered after a reply, saved only on the Player's yes (#899)."""

import sqlite3

import pytest

from agent import player_facts
from agent.player_tools import PlayerFactProposalArgs, _propose_player_fact
from database.ledger.chat import MAX_PLAYER_FACTS
from database.migration_manager import MIGRATION_REGISTRY, PLAYER_FACTS_DDL
from tests.test_player_chat_privacy import (  # noqa: F401 - api is a pytest fixture
    _authed,
    _done_content,
    _force_free_form_coaching_intent,
    _register,
    api,
)
from tests.fakes.chat_model import ScriptedChatModel, ToolCallsTurn


def test_v68_migration_adds_fact_tables_and_is_repeatable():
    conn = sqlite3.connect(":memory:")

    MIGRATION_REGISTRY[67](conn)
    MIGRATION_REGISTRY[67](conn)

    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"player_facts", "player_fact_pending", "player_tone"} <= tables
    conn.execute("INSERT INTO player_facts VALUES ('f1', 'Works night shifts', 't', 't')")
    assert conn.execute("SELECT text FROM player_facts").fetchall() == [("Works night shifts",)]
    assert len(PLAYER_FACTS_DDL) == 4


def test_fact_round_trip_and_limits(fresh_store):
    ledger = fresh_store.ledger

    fact = ledger.add_player_fact("  Works   night shifts ")
    assert fact["text"] == "Works night shifts"
    assert ledger.update_player_fact(fact["id"], "Works day shifts now")["text"] == "Works day shifts now"
    assert [item["text"] for item in ledger.list_player_facts()] == ["Works day shifts now"]
    with pytest.raises(ValueError):
        ledger.add_player_fact("x" * 201)
    assert ledger.delete_player_fact(fact["id"]) is True
    assert ledger.list_player_facts() == []

    for index in range(MAX_PLAYER_FACTS):
        ledger.add_player_fact(f"fact {index}")
    assert ledger.add_player_fact("one too many") is None


def test_proposal_holds_the_fact_without_saving_it(fresh_store):
    ledger = fresh_store.ledger

    result = _propose_player_fact(ledger, PlayerFactProposalArgs(fact="Trains fasted in Ramadan"))

    assert result["status"] == "offer_added"
    assert ledger.list_player_facts() == []
    assert ledger.get_pending_player_fact()["text"] == "Trains fasted in Ramadan"


def test_proposal_of_a_saved_fact_is_not_offered_again(fresh_store):
    ledger = fresh_store.ledger
    ledger.add_player_fact("Gym has no leg press")

    result = _propose_player_fact(ledger, PlayerFactProposalArgs(fact="gym has  NO leg press"))

    assert result == {"status": "already_saved"}
    assert ledger.get_pending_player_fact() is None


@pytest.mark.parametrize("query", [
    "Should I train fasted if I work nights?",
    "هل ينفع أتمرن وأنا صايم؟",
    "is it ok that my gym has no leg press",
])
def test_questions_never_get_an_offer(fresh_store, query):
    ledger = fresh_store.ledger
    ledger.set_pending_player_fact("Works night shifts")

    assert player_facts.offer_chunk(ledger, query, "en", "Train after your main meal.") is None
    assert ledger.get_pending_player_fact() is None


@pytest.mark.parametrize("query,language,expected", [
    ("I work night shifts", "en", "Should I remember this about you? “Works night shifts”. Reply yes or no."),
    ("أنا بشتغل شيفتات بالليل", "ar", "أفتكر المعلومة دي عنك؟ «Works night shifts». رد بأيوه أو لأ."),
])
def test_statement_gets_the_fixed_offer_with_its_marker(fresh_store, query, language, expected):
    ledger = fresh_store.ledger
    offer_id = ledger.set_pending_player_fact("Works night shifts")

    offered = player_facts.offer_turn(ledger, query, language, "Train before your shift.")

    assert offered is not None
    chunk, actions = offered
    assert chunk == f"\n\n{expected}"
    assert "<!--fact-offer:" not in chunk
    assert [action["answer"] for action in actions] == [f"yes {offer_id}", f"no {offer_id}"]
    assert ledger.get_pending_player_fact()["shown"] is True


def _shown_offer(ledger, text="Works night shifts"):
    offer_id = ledger.set_pending_player_fact(text)
    chunk = player_facts.offer_chunk(ledger, "I work night shifts", "en", "Noted.")
    return offer_id, "Noted." + chunk


@pytest.mark.parametrize("answer", ["yes", "Yes please", "أيوه", "اه", "aywa", "تمام"])
def test_yes_saves_the_fact(fresh_store, answer):
    ledger = fresh_store.ledger
    _offer_id, latest = _shown_offer(ledger)

    reply = player_facts.confirmation_reply(ledger, answer, latest, "en")

    assert reply == {"response_content": "Saved: “Works night shifts”. You can edit or delete it in Settings."}
    assert [item["text"] for item in ledger.list_player_facts()] == ["Works night shifts"]
    assert ledger.get_pending_player_fact() is None


@pytest.mark.parametrize("answer", ["no", "لأ", "la2", "مش عايز"])
def test_no_saves_nothing(fresh_store, answer):
    ledger = fresh_store.ledger
    _offer_id, latest = _shown_offer(ledger)

    reply = player_facts.confirmation_reply(ledger, answer, latest, "ar")

    assert reply == {"response_content": "تمام، مش هحفظها."}
    assert ledger.list_player_facts() == []


def test_button_answer_saves_by_offer_id(fresh_store):
    ledger = fresh_store.ledger
    offer_id, _latest = _shown_offer(ledger)

    player_facts.confirmation_reply(ledger, f"yes {offer_id}", "an unrelated latest reply", "en")

    assert [item["text"] for item in ledger.list_player_facts()] == ["Works night shifts"]


def test_any_other_message_drops_the_offer(fresh_store):
    ledger = fresh_store.ledger
    _offer_id, latest = _shown_offer(ledger)

    assert player_facts.confirmation_reply(ledger, "how many sets today?", latest, "en") is None
    assert player_facts.confirmation_reply(ledger, "yes", latest, "en") is None
    assert ledger.list_player_facts() == []


def test_unshown_offer_from_a_failed_turn_is_dropped(fresh_store):
    ledger = fresh_store.ledger
    ledger.set_pending_player_fact("Works night shifts")

    assert player_facts.confirmation_reply(ledger, "yes", "anything", "en") is None
    assert ledger.get_pending_player_fact() is None


def test_chat_offer_confirm_and_card(api, monkeypatch):
    from agent import assistant_graph

    _force_free_form_coaching_intent(monkeypatch)
    client, db = api
    headers = _authed(_register(client, "fact-player")["access_token"])
    model = ScriptedChatModel([
        ToolCallsTurn(calls=[{"name": "propose_player_fact", "args": {"fact": "Works night shifts"}, "id": "fact-1"}]),
        "Train before your shift and eat your main meal after.",
        "Keep the same plan.",
    ])
    monkeypatch.setattr(assistant_graph, "llm", model)

    with client.stream("POST", "/chat/messages", headers=headers, json={"content": "I work night shifts"}) as response:
        first_body = response.read().decode("utf-8")
        first = _done_content(first_body)
    assert first.startswith("Train before your shift and eat your main meal after.")
    assert "Should I remember this about you? “Works night shifts”. Reply yes or no." in first
    assert "<!--fact-offer:" not in first
    history = client.get("/chat/history", headers=headers).json()
    assert [a["offer_kind"] for a in history[-1]["actions"]] == ["player_fact", "player_fact"]
    assert client.get("/chat/facts", headers=headers).json() == []

    with client.stream("POST", "/chat/messages", headers=headers, json={"content": "yes"}) as response:
        second = _done_content(response.read().decode("utf-8"))
    assert second == "Saved: “Works night shifts”. You can edit or delete it in Settings."
    facts = client.get("/chat/facts", headers=headers).json()
    assert [fact["text"] for fact in facts] == ["Works night shifts"]

    assert client.delete("/chat/history", headers=headers).status_code == 204
    assert [fact["text"] for fact in client.get("/chat/facts", headers=headers).json()] == ["Works night shifts"]

    with client.stream("POST", "/chat/messages", headers=headers, json={"content": "what should I eat before training?"}) as response:
        response.read()
    prompt = model.calls[-1]["messages"][0].content
    assert '- Player fact (confirmed): "Works night shifts"' in prompt


def test_fact_api_edits_and_deletes_only_own_facts(api):
    client, db = api
    headers = _authed(_register(client, "fact-owner")["access_token"])
    other = _authed(_register(client, "fact-other")["access_token"])
    with db.open_ledger("fact-owner") as ledger:
        fact = ledger.add_player_fact("Trains fasted in Ramadan")

    edited = client.put(f"/chat/facts/{fact['id']}", headers=headers, json={"text": "Trains after iftar in Ramadan"})
    assert edited.status_code == 200 and edited.json()["text"] == "Trains after iftar in Ramadan"
    assert client.put(f"/chat/facts/{fact['id']}", headers=headers, json={"text": ""}).status_code == 422
    assert client.delete(f"/chat/facts/{fact['id']}", headers=other).status_code == 404
    assert client.delete(f"/chat/facts/{fact['id']}", headers=headers).status_code == 204
    assert client.get("/chat/facts", headers=headers).json() == []
