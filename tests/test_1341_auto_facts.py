"""Facts saved from chat by a separate check, with Undo (#1341)."""

import json
import sqlite3

import pytest

from agent import assistant_graph, fact_memory, player_facts
from agent.fact_memory import ExtractedFact, ExtractedFacts, FactRequest
from database.ledger.chat import MAX_PLAYER_FACTS
from database.ledger.fact_updates import FactUpdateConflict
from database.migration_manager import MIGRATION_REGISTRY
from database.registry.model_usage import FACT_MEMORY_PURPOSE
from tests.fakes.chat_model import ScriptedChatModel
from tests.test_player_chat_privacy import (  # noqa: F401 - api is a pytest fixture
    _authed,
    _force_free_form_coaching_intent,
    _register,
    api,
)
from utils.model_metering import MeteringCallback


def _fact(text, evidence, **changes):
    values = {"about_player": True, "lasting": True, "health": False, "replaces": None} | changes
    return ExtractedFact(text=text, evidence=evidence, **values)


def _request(ledger, message, language="en"):
    return FactRequest(
        message=message, language=language, previous_reply="",
        saved=tuple(ledger.list_player_facts()), stored="",
    )


def _turn(ledger, message="I work nights", reply="Noted."):
    user = ledger.add_chat_message("user", message)
    return {"user_message_id": user, "reply_message_id": ledger.add_chat_message("assistant", reply)}


def _save(ledger, message, *found, **kwargs):
    return fact_memory.save_facts(
        ledger, _request(ledger, message), list(found), **_turn(ledger, message), **kwargs
    )


def _texts(ledger):
    return [fact["text"] for fact in ledger.list_player_facts()]


def test_v92_migration_adds_the_tables_and_is_repeatable():
    conn = sqlite3.connect(":memory:")
    MIGRATION_REGISTRY[91](conn)
    MIGRATION_REGISTRY[91](conn)
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"player_fact_updates", "player_fact_settings"} <= tables


# --- What is saved ---------------------------------------------------------


@pytest.mark.parametrize("message,text,evidence", [
    ("I work night shifts so I train at 6am", "You work night shifts", "I work night shifts"),
    ("hate tuna", "You don't like tuna", "hate tuna"),
    ("i dnt hav a blendr, give me breakfast", "You don't have a blender", "i dnt hav a blendr"),
    ("أنا بشتغل بالليل", "بتشتغل بالليل", "أنا بشتغل بالليل"),
    ("مش بحب التونه، آكل ايه؟", "مش بتحب التونة", "مش بحب التونه"),
    ("ana bashtaghal bel leil", "بتشتغل بالليل", "ana bashtaghal bel leil"),
    ("اخويا بيحب المكرونة وانا بحب الرز", "بتحب الرز", "انا بحب الرز"),
])
def test_ordinary_facts_are_saved_without_a_question(fresh_store, message, text, evidence):
    ledger = fresh_store.ledger
    lines = _save(ledger, message, _fact(text, evidence))
    assert [(line["text"], line["state"], line["previous_text"]) for line in lines] == [(text, "saved", None)]
    assert _texts(ledger) == [text]


@pytest.mark.parametrize("message,found", [
    ("Should I train if I work nights?", _fact("You work nights", "Should I train if I work nights?")),
    ("what if I work nights", _fact("You work nights", "I work nights")),
    ("ينفع أتمرن وأنا صايم؟", _fact("بتتمرن وأنت صايم", "ينفع أتمرن وأنا صايم؟")),
    ("لو بشتغل بالليل أتمرن امتى", _fact("بتشتغل بالليل", "بشتغل بالليل")),
    ("I'm tired today", _fact("You are tired", "I'm tired today", lasting=False)),
    ("my brother hates tuna", _fact("Your brother hates tuna", "my brother hates tuna", about_player=False)),
    ("give me a leg day", _fact("You love leg day", "I love leg day so much")),
    ("my number is 01012345678", _fact("Your number is 01012345678", "my number is 01012345678")),
    ("I like it", _fact("Do you like it?", "I like it")),
], ids=["question", "if", "question-ar", "if-ar", "temporary", "other-person", "invented", "phone", "asks-back"])
def test_false_facts_are_not_saved(fresh_store, message, found):
    ledger = fresh_store.ledger
    assert _save(ledger, message, found) == []
    assert _texts(ledger) == []


def test_a_saved_fact_is_not_saved_again_in_other_letters(fresh_store):
    ledger = fresh_store.ledger
    ledger.add_player_fact("You don't like tuna.")
    assert _save(ledger, "I hate tuna", _fact("you don't like Tuna", "I hate tuna")) == []


def test_at_most_three_facts_come_from_one_message(fresh_store):
    ledger = fresh_store.ledger
    message = "I hate tuna eggs rice milk"
    found = [_fact(f"You don't like {food}", "I hate tuna eggs rice milk") for food in message.split()[2:]]
    assert len(_save(ledger, message, *found)) == 3


@pytest.mark.parametrize("message,worth", [
    ("yes", False), ("لأ", False), ("80", False), ("3x10", True), ("hate tuna", True), ("نباتي", True),
    ("yes 3f0f2f2e-8f47-4d11-9d6b-3b0f5f0b7c11", False),
])
def test_only_messages_that_can_hold_a_fact_are_checked(message, worth):
    assert fact_memory.worth_checking(message) is worth


# --- Health details --------------------------------------------------------


@pytest.mark.parametrize("message,text", [
    ("I have a peanut allergy", "You are allergic to peanuts"),
    ("I tore my ACL two years ago", "You tore your ACL"),
    ("I am pregnant", "You are pregnant"),
    ("I take insulin", "You take insulin"),
    ("my doctor told me to avoid squats", "You avoid squats"),
    ("عندي حساسية من اللبن", "عندك حساسية من اللبن"),
    ("أنا حامل", "أنتِ حامل"),
    ("عملت عملية في الركبة", "عملت عملية في الركبة"),
    ("باخد دوا للضغط", "بتاخد دوا للضغط"),
    ("3andy 7asaseya men el laban", "عندك حساسية من اللبن"),
])
def test_health_facts_wait_for_a_yes_even_when_the_model_misses_them(fresh_store, message, text):
    ledger = fresh_store.ledger
    lines = _save(ledger, message, _fact(text, message, health=False))
    assert [line["state"] for line in lines] == ["asked"]
    assert _texts(ledger) == []
    assert ledger.decide_fact_update(lines[0]["id"], "yes")["state"] == "saved"
    assert _texts(ledger) == [text]


@pytest.mark.parametrize("text", [
    "You work night shifts", "You don't like tuna", "You don't have a blender", "بتشتغل بالليل",
    "مش بتحب التونة", "دوامك بالليل", "مش بتحب الدواجن", "مش بتحب الكبدة", "بتتمرن في البيت",
    "الجيم بتاعك مفيهوش جهاز رجل ضغط", "بتكره تمرين الضغط", "بتحب ضغط الصدر",
])
def test_ordinary_facts_are_not_taken_for_health(text):
    assert fact_memory.is_health_fact(text) is False


@pytest.mark.parametrize("text", [
    "عندك ضغط عالي", "ضغطك عالي", "مريض ضغط", "بعد التمرين ضغطك بيعلى", "بعد التمرين الضغط بيعلى",
])
def test_blood_pressure_is_still_health_next_to_training_words(text):
    assert fact_memory.is_health_fact(text) is True


def test_a_condition_the_app_already_asks_about_is_not_asked_twice(fresh_store):
    ledger = fresh_store.ledger
    assert _save(ledger, "I have asthma", _fact("You have asthma", "I have asthma", health=True)) == []


def test_only_one_health_question_and_none_when_the_reply_asks_something(fresh_store):
    ledger = fresh_store.ledger
    message = "I have a nut allergy and take painkillers"
    found = [_fact("You have a nut allergy", "I have a nut allergy"), _fact("You take painkillers", "take painkillers")]
    assert len(_save(ledger, message, *found)) == 1
    assert _save(ledger, message, *found, can_ask=False) == []


def test_saying_no_keeps_nothing(fresh_store):
    ledger = fresh_store.ledger
    line = _save(ledger, "I am pregnant", _fact("You are pregnant", "I am pregnant"))[0]
    assert ledger.decide_fact_update(line["id"], "no")["state"] == "declined"
    assert _texts(ledger) == []
    with pytest.raises(FactUpdateConflict):
        ledger.decide_fact_update(line["id"], "yes")


@pytest.mark.parametrize("answer,reply,saved", [
    ("yes", "Saved: “You are pregnant”. You can edit or delete it in Settings.", ["You are pregnant"]),
    ("no", "Okay, I won't save that.", []),
])
def test_a_typed_answer_works_like_the_buttons(fresh_store, answer, reply, saved):
    ledger = fresh_store.ledger
    _save(ledger, "I am pregnant", _fact("You are pregnant", "I am pregnant"))
    ledger.add_chat_message("user", answer)
    assert player_facts.confirmation_reply(ledger, answer, "Noted.", "en") == {"response_content": reply}
    assert _texts(ledger) == saved


def test_a_typed_yes_belongs_to_the_replys_own_question(fresh_store):
    ledger = fresh_store.ledger
    _save(ledger, "I am pregnant", _fact("You are pregnant", "I am pregnant"))
    assert player_facts.confirmation_reply(ledger, "yes", "Want a lighter plan?", "en") is None
    assert _texts(ledger) == []


# --- Undo and contradictions -----------------------------------------------


def test_undo_removes_the_fact_and_the_same_message_never_saves_it_again(fresh_store):
    ledger = fresh_store.ledger
    turn = _turn(ledger)
    request, found = _request(ledger, "I work nights"), [_fact("You work nights", "I work nights")]
    line = fact_memory.save_facts(ledger, request, found, **turn)[0]

    assert ledger.decide_fact_update(line["id"], "undo")["state"] == "undone"
    assert ledger.decide_fact_update(line["id"], "undo")["state"] == "undone"
    assert fact_memory.save_facts(ledger, request, found, **turn) == []
    assert _texts(ledger) == []


def test_a_contradiction_replaces_the_old_fact_and_undo_brings_it_back(fresh_store):
    ledger = fresh_store.ledger
    ledger.add_player_fact("You don't like tuna")
    ledger.add_player_fact("Your gym has no hack squat machine")
    message = "my new gym has a hack squat machine"
    line = _save(ledger, message, _fact("Your gym has a hack squat machine", message, replaces=2))[0]

    assert (line["state"], line["previous_text"]) == ("saved", "Your gym has no hack squat machine")
    assert _texts(ledger) == ["You don't like tuna", "Your gym has a hack squat machine"]
    ledger.decide_fact_update(line["id"], "undo")
    assert _texts(ledger) == ["You don't like tuna", "Your gym has no hack squat machine"]


def test_undo_refuses_when_a_later_message_changed_the_fact(fresh_store):
    ledger = fresh_store.ledger
    first = _save(ledger, "I work nights", _fact("You work nights", "I work nights"))[0]
    second = _save(ledger, "I work days now", _fact("You work days", "I work days now", replaces=1))[0]

    with pytest.raises(FactUpdateConflict):
        ledger.decide_fact_update(first["id"], "undo")
    shown = [line["id"] for lines in ledger.fact_updates_by_reply().values() for line in lines]
    assert shown == [second["id"]]
    ledger.decide_fact_update(second["id"], "undo")
    ledger.decide_fact_update(first["id"], "undo")
    assert _texts(ledger) == []


def test_a_number_that_is_not_in_the_list_replaces_nothing(fresh_store):
    ledger = fresh_store.ledger
    ledger.add_player_fact("You don't like tuna")
    _save(ledger, "I work nights", _fact("You work nights", "I work nights", replaces=7))
    assert _texts(ledger) == ["You don't like tuna", "You work nights"]


def test_deleting_or_editing_the_fact_takes_its_line_away(fresh_store):
    ledger = fresh_store.ledger
    _save(ledger, "I work nights", _fact("You work nights", "I work nights"))
    _save(ledger, "I hate tuna", _fact("You don't like tuna", "I hate tuna"))
    nights, tuna = ledger.list_player_facts()
    ledger.update_player_fact(nights["id"], "You work nights on weekdays")
    ledger.delete_player_fact(tuna["id"])
    assert ledger.fact_updates_by_reply() == {}


def test_a_full_list_saves_nothing_and_a_yes_says_so(fresh_store):
    ledger = fresh_store.ledger
    asked = _save(ledger, "I am pregnant", _fact("You are pregnant", "I am pregnant"))[0]
    for index in range(MAX_PLAYER_FACTS):
        ledger.add_player_fact(f"fact {index}")
    assert _save(ledger, "I work nights", _fact("You work nights", "I work nights")) == []
    with pytest.raises(FactUpdateConflict) as conflict:
        ledger.decide_fact_update(asked["id"], "yes")
    assert conflict.value.reason == "full"


def test_clearing_the_chat_keeps_facts_and_drops_their_lines(fresh_store):
    ledger = fresh_store.ledger
    _save(ledger, "I work nights", _fact("You work nights", "I work nights"))
    ledger.clear_chat_history()
    assert ledger.fact_updates_by_reply() == {}
    assert _texts(ledger) == ["You work nights"]


# --- What the model is asked ------------------------------------------------


@pytest.mark.parametrize("message,language", [
    ("I work nights", "English"), ("أنا بشتغل بالليل", "Egyptian Arabic"), ("ana msh ba7eb el tuna", "Egyptian Arabic"),
])
def test_the_check_writes_in_the_players_language(fresh_store, message, language):
    ledger = fresh_store.ledger
    ledger.add_player_fact("You don't like eggs")
    request = fact_memory.build_request(ledger, fresh_store, message, "Hello", "en")
    system, user = fact_memory.build_messages(request)
    assert f"Write it in {language}" in system.content
    assert "1. You don't like eggs" in user.content
    assert user.content.endswith(message)


# --- The whole turn ----------------------------------------------------------


def _facts_frame(body):
    for block in body.split("\n\n"):
        if block.startswith("event: facts"):
            return json.loads(block.split("data: ", 1)[1])["fact_updates"]
    return None


def _send(client, headers, content, **body):
    with client.stream(
        "POST", "/chat/messages", headers=headers, json={"content": content, "fact_updates": True, **body}
    ) as response:
        assert response.status_code == 200
        return response.read().decode("utf-8")


NIGHTS = ExtractedFacts(facts=[_fact("You work night shifts", "I work night shifts")])


@pytest.fixture
def player(api, monkeypatch):  # noqa: F811
    _force_free_form_coaching_intent(monkeypatch)
    client, db = api
    headers = _authed(_register(client, "auto-facts")["access_token"])

    def script(*turns):
        model = ScriptedChatModel(list(turns), callbacks=[MeteringCallback("test-model")])
        monkeypatch.setattr(assistant_graph, "llm", model)
        return model

    return client, db, headers, script


def test_a_fact_is_saved_after_the_reply_shown_in_history_and_undone(player):
    client, db, headers, script = player
    model = script("Train before your shift.", NIGHTS, "Eat after training.", ExtractedFacts())

    body = _send(client, headers, "I work night shifts")
    lines = _facts_frame(body)
    assert [(line["text"], line["state"]) for line in lines] == [("You work night shifts", "saved")]
    assert body.index('"done": true') < body.index("event: facts")
    assert "Should I remember" not in body
    assert "propose_player_fact" not in json.dumps(model.calls[0], default=str)
    assert client.get("/chat/history", headers=headers).json()[-1]["fact_updates"] == lines

    _send(client, headers, "what should I eat before training?")
    assert "You work night shifts" in model.calls[2]["messages"][0].content

    undone = client.post(f"/chat/fact-updates/{lines[0]['id']}", headers=headers, json={"decision": "undo"})
    assert undone.json()["state"] == "undone"
    assert client.get("/chat/facts", headers=headers).json() == []


def test_the_check_is_metered_but_does_not_use_the_allowance(player):
    client, db, headers, script = player
    script("Train before your shift.", NIGHTS)
    account_id = db.get_active_account_by_username("auto-facts")["account_id"]

    _send(client, headers, "I work night shifts")

    rows = db.catalog_conn.execute(
        "SELECT purpose, turn_id, input_tokens + output_tokens FROM model_usage WHERE account_id = ?", (account_id,)
    ).fetchall()
    checks = [row for row in rows if row[0] == FACT_MEMORY_PURPOSE]
    assert len(checks) == 1 and checks[0][1] is None
    start = "2000-01-01T00:00:00+00:00"
    assert db.count_model_turns_for_account(account_id, start) == 1
    assert db.sum_model_tokens_for_account_role(account_id, "player", start) == sum(
        row[2] for row in rows if row[0] != FACT_MEMORY_PURPOSE
    )


def test_older_apps_keep_the_question(player):
    client, _db, headers, script = player
    model = script("Train before your shift.")
    body = _send(client, headers, "I work night shifts", fact_updates=False)
    assert _facts_frame(body) is None
    assert len(model.calls) == 1
    assert client.get("/chat/facts", headers=headers).json() == []


@pytest.mark.parametrize("off", ["player", "server"])
def test_switched_off_nothing_is_checked(player, monkeypatch, off):
    client, _db, headers, script = player
    assert client.get("/chat/fact-settings", headers=headers).json() == {"available": True, "auto_save": True}
    if off == "player":
        saved = client.put("/chat/fact-settings", headers=headers, json={"auto_save": False})
        assert saved.json() == {"available": True, "auto_save": False}
    else:
        monkeypatch.setenv("CHAT_AUTO_FACTS_ENABLED", "0")
        assert client.get("/chat/fact-settings", headers=headers).json()["available"] is False
    model = script("Train before your shift.")
    assert _facts_frame(_send(client, headers, "I work night shifts")) is None
    assert len(model.calls) == 1


def test_a_failed_check_never_touches_the_reply(player, monkeypatch):
    client, _db, headers, script = player
    script("Train before your shift.")

    def fail(_request):
        raise RuntimeError("model is down")

    monkeypatch.setattr(fact_memory, "extract", fail)
    body = _send(client, headers, "I work night shifts")
    assert "Train before your shift." in body
    assert "event: error" not in body and _facts_frame(body) is None


def test_only_the_owner_can_decide_a_line(player):
    client, _db, headers, script = player
    script("Train before your shift.", NIGHTS)
    line = _facts_frame(_send(client, headers, "I work night shifts"))[0]
    other = _authed(_register(client, "auto-facts-other")["access_token"])
    url = f"/chat/fact-updates/{line['id']}"
    assert client.post(url, headers=other, json={"decision": "undo"}).status_code == 404
    assert client.post(url, headers=headers, json={"decision": "later"}).status_code == 422
    assert client.post(url, headers=headers, json={"decision": "yes"}).status_code == 200
