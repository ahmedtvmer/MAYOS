"""#1357: soreness, an ordinary joint ache and whole-body numbness each get a fitting reply."""

from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from agent.assistant_graph import CLINICAL_SAFEGUARD_RESPONSES, router_node, stream_assistant_turn
from agent.emergency_guard import EMERGENCY_REPLIES, emergency_kind
from agent.pain_replies import SORENESS_REPLIES, answers_strong_pain, joint_ache_reply, soreness_reply
from service import injuries as injuries_service
from tests.test_808_routing_swaps import _config, _scripted, _turn, program_store  # noqa: F401 - fixture


def _stream(store, message, *, before=()):
    state = _turn(message)
    state["messages"] = [*before, HumanMessage(content=message)]
    return "".join(stream_assistant_turn(state, ledger=store.ledger, store=store))


@pytest.mark.parametrize(
    ("message", "language"),
    [
        ("عندي تكسير ف عضلات صدري", "ar"),
        ("رجلي متكسرة من التمرين", "ar"),
        ("my chest muscles are sore", "en"),
        ("I'm sore after legs", "en"),
        ("I have DOMS in my quads", "en"),
    ],
)
def test_normal_soreness_gets_the_calm_reply_and_saves_nothing(program_store, monkeypatch, message, language):
    model = _scripted(monkeypatch, [])
    assert _stream(program_store, message) == SORENESS_REPLIES[language]
    # Not filed as an injury report either.
    assert router_node(_turn(message), _config(program_store))["intent"] == "muscle_soreness"
    assert model.calls == []
    assert injuries_service.list_injuries(program_store.ledger) == []


@pytest.mark.parametrize(
    "message",
    [
        "my knee is sore",
        "sore throat",
        "my quads are sore and swollen",
        "my legs are so sore i can't walk",
        "I'm sore, can I train today?",
        "not sore anymore",
        "soreness 3/5",
        "ركبتي فيها تكسير",
        "عندي تكسير، ينفع أتمرن؟",
        "عندي تكسير وورم في رجلي",
        "عندي تكسير جامد جدا",
        "how should I cue my bench?",
    ],
)
def test_anything_more_than_plain_soreness_keeps_its_usual_path(message):
    assert soreness_reply(message) is None


@pytest.mark.parametrize(
    ("message", "area"),
    [("كوعي واجعني", "وجع الكوع"), ("ركبتي بتوجعني", "وجع الركبة"), ("my elbow hurts", "your elbow"),
     ("my knee aches a bit", "your knee")],
)
def test_an_ordinary_joint_ache_names_the_joint_and_is_saved(program_store, monkeypatch, message, area):
    model = _scripted(monkeypatch, [])
    reply = _stream(program_store, message)
    assert reply.startswith(joint_ache_reply(message))
    assert area in reply
    assert model.calls == []
    assert len(injuries_service.list_injuries(program_store.ledger)) == 1


@pytest.mark.parametrize(
    "message",
    [
        "كوعي واجعني أوي", "كوعي واجعني جامد", "كوعي بيطقطق وواجعني", "كوعي واجعني وفيه تنميل",
        "وقعت على كوعي وواجعني", "كوعي واجعني بقاله شهر", "my elbow hurts really bad", "sharp pain in my elbow",
        "my elbow hurts and it's swollen", "I fell and my elbow hurts", "my elbow has hurt for weeks",
        "my shoulder popped and hurts",
    ],
)
def test_strong_or_unclear_pain_never_gets_the_short_reply(message):
    assert joint_ache_reply(message) is None


@pytest.mark.parametrize(
    ("ache", "answer", "language"), [("كوعي واجعني", "شديد", "ar"), ("my elbow hurts", "it's sharp", "en")]
)
def test_a_strong_answer_gets_the_full_warning_without_a_second_injury(
    program_store, monkeypatch, ache, answer, language
):
    _scripted(monkeypatch, [])
    asked = _stream(program_store, ache)
    reply = _stream(program_store, answer, before=(HumanMessage(content=ache), AIMessage(content=asked)))
    assert reply == CLINICAL_SAFEGUARD_RESPONSES[(language, "clinical")]
    assert len(injuries_service.list_injuries(program_store.ledger)) == 1


def test_only_a_strong_answer_to_that_question_counts():
    asked = joint_ache_reply("my elbow hurts")
    assert not answers_strong_pain("mild", asked)
    assert not answers_strong_pain("not sharp", asked)
    assert not answers_strong_pain("sharp", "Your next workout is Chest Day.")


@pytest.mark.parametrize("understanding", ["0", "1"])
@pytest.mark.parametrize(
    ("message", "language"),
    [
        ("جسمي منمل", "ar"), ("عندي تنميل في جسمي كله", "ar"), ("نص جسمي منمل", "ar"),
        ("my body is numb", "en"), ("numbness all over", "en"), ("one side of my body is numb", "en"),
        ("gesmy menamel", "ar"),
    ],
)
def test_whole_body_numbness_gets_medical_advice_and_saves_nothing(
    program_store, monkeypatch, message, language, understanding
):
    monkeypatch.setenv("FRANCO_UNDERSTANDING_ENABLED", understanding)
    model = _scripted(monkeypatch, [])
    assert _stream(program_store, message) == EMERGENCY_REPLIES[("numb", language)]
    assert model.calls == []
    assert injuries_service.list_injuries(program_store.ledger) == []


@pytest.mark.parametrize("message", ["my hand is numb", "إيدي منملة", "جسمي مش منمل", "my body is not numb"])
def test_a_numb_hand_or_no_numbness_is_not_whole_body_numbness(message):
    assert emergency_kind(message) is None


@pytest.mark.parametrize(
    ("message", "question"),
    [("How do I cue my bench?", "Have you seen a doctor about your elbow?"),
     ("إزاي أظبط البنش؟", "كشفت عند دكتور على وجع الكوع؟")],
)
def test_the_doctor_question_names_the_area(program_store, monkeypatch, message, question):
    _scripted(monkeypatch, [])
    _stream(program_store, "my elbow hurts")
    _scripted(monkeypatch, [{"intent": "coaching_qa"}, "Keep your feet planted."])
    assert _stream(program_store, message).endswith(question)


def test_soreness_after_a_saved_joint_does_not_ask_about_a_doctor(program_store, monkeypatch):
    _scripted(monkeypatch, [])
    _stream(program_store, "كوعي واجعني")
    assert _stream(program_store, "عندي تكسير ف عضلات صدري") == SORENESS_REPLIES["ar"]
