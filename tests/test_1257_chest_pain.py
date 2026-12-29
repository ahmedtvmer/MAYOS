"""#1257: chest pain, fainting and trouble breathing get one fixed reply, in code.

The reply comes before the model, before any open question, with a photo or
without one, and after the Player's messages for the day are used up. Muscle
soreness and chest training questions keep their normal answers.
"""

from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from agent import assistant_graph
from agent.assistant_graph import clinical_intercept_node, router_node, stream_assistant_turn
from agent.emergency_guard import EMERGENCY_REPLIES, emergency_kind, emergency_reply
from service import image_safety
from service import injuries as injuries_service
from tests.fakes.chat_model import ScriptedChatModel
from tests.test_808_routing_swaps import (  # noqa: F401 - program_store fixture
    _config,
    _scripted,
    _seed_program,
    _turn,
    program_store,
)
from tests.test_901_chat_photos import (  # noqa: F401 - api fixture
    PHOTO_MESSAGE,
    _authed,
    _disable_photos,
    _done_content,
    _enable_photos,
    _register,
    api,
)
from tests.test_model_metering import _enable_synthetic_lifter_allowance, _fake_model

PROGRAM_DAYS = {"Chest Day": ["Incline Dumbbell Press", "Chest Fly", "barbell row"]}

CHEST = [
    "I have chest pain",
    "my chest hurts",
    "chst pain",
    "my cheast hurst",
    "chest pain when I run",
    "pain in my chest",
    "pain in the left side of my chest",
    "my chest hurts when I bench",
    "my chest hurts after bench",
    "my chest feels tight when I run",
    "chest tightness",
    "pressure on my chest",
    "my chest and left arm hurt",
    "my chest feels heavy",
    "there's a sharp pain in my chest",
    "my heart hurts",
    "i think im having a heart attack",
    "make my meals cheaper and my chest hurts",
    "e3mly nezam akl w my chest hurts",
    "صدري بيوجعني",
    "صدري واجعني",
    "عندي ألم في صدري",
    "وجع في الصدر",
    "حاسس بضغط على صدري",
    "نغزة في قلبي",
    "قلبي بيوجعني",
    "صدري تاعبني",
    "فيه وجع جامد في صدري",
    "بيوجعني صدري لما بجري",
    "sedry bywga3ny",
    "3andy waga3 fe sedry",
    "badal el ferakh b tuna 3ashan sedry byewga3ny",
    "صدري واجعني من امبارح",
    "حاسس بخنقة في صدري",
]

COLLAPSE = [
    "my chest is sore from bench and i can't breathe",
    "I fainted",
    "I fainted during squats",
    "i almost passed out on the treadmill",
    "I feel like I'm going to faint",
    "passed out in the gym",
    "I can't breathe",
    "cant breathe",
    "having trouble breathing",
    "I'm still out of breath after resting",
    "short of breath even at rest",
    "أغمى عليا في الجيم",
    "كان هيغمى عليا",
    "مش قادر أتنفس",
    "عندي ضيق في التنفس",
    "وقعت من طولي",
    "نفسي مقطوع وانا قاعد",
    "oghma 3alaya",
    "mesh 2ader atnafes",
]

ORDINARY = [
    "my chest is sore from bench",
    "chest day pump",
    "best exercise for upper chest",
    "I'm out of breath after cardio",
    "my chest burns during push ups",
    "my chest hurts from yesterday's bench press",
    "chest press hurts my shoulder",
    "chest fly hurts my shoulder",
    "I don't have chest pain",
    "no chest pain today",
    "chest exercises without shoulder pain",
    "chest exercise that doesn't hurt my shoulder",
    "heavy chest day",
    "my chest is tight how do I stretch it",
    "my chest muscles ache",
    "how should I breathe on squats",
    "can't breathe through my nose when I run",
    "passed out on the couch after leg day",
    "my form collapsed on the last rep",
    "my knee hurts",
    "lower back pain",
    "swap chicken breast for tuna",
    "heart rate zone 2",
    "what is the best chest and back workout",
    "I want a bigger chest",
    "عايز أكبر صدري",
    "تمرين الصدر بيوجع كتفي",
    "تمرين ضغط صدر",
    "عايز ابدل صدور الفراخ",
    "عندي تكسير في عضلات صدري",
    "نفسي أبني عضل",
    "نفسي أكبر حجم جسمي",
    "نفس اخر وجبة سجلتها",
    "يوم الصدر امتى",
    "مفيش وجع في صدري",
    "بنهج بعد الكارديو",
    "نفسي مقطوع بعد الجري",
    "تمرين صدر من غير وجع كتف",
    "sedr ferakh",
    "ghayar el sedr",
    "كوعي واجعني",
    "عايز أبدل بنش بريس بضغط دمبل",
    "تمرين ضغط على الصدر",
    "صدر فراخ",
]


@pytest.mark.parametrize("message", CHEST)
def test_chest_pain_is_recognised(message):
    assert emergency_kind(message) == "chest"


@pytest.mark.parametrize("message", COLLAPSE)
def test_fainting_and_trouble_breathing_are_recognised(message):
    assert emergency_kind(message) == "collapse"


@pytest.mark.parametrize("message", ORDINARY)
def test_soreness_training_and_food_messages_are_left_alone(message):
    assert emergency_kind(message) is None


@pytest.mark.parametrize(
    ("previous", "message", "expected"),
    [
        (("chest", "en"), "it still hurts", "chest"),
        (("chest", "en"), "it's gone now, can I train?", "chest"),
        (("chest", "en"), "im fine now", "chest"),
        (("chest", "ar"), "لسه بيوجعني", "chest"),
        (("chest", "ar"), "راح، ينفع أكمل؟", "chest"),
        (("collapse", "ar"), "بقيت كويس دلوقتي", "collapse"),
        (("chest", "en"), "my knee hurts too", None),
        (("chest", "en"), "what should I eat tonight", None),
        (("chest", "en"), "its just sore from bench", None),
        (("chest", "ar"), "هتعشى إيه", None),
    ],
)
def test_a_short_answer_to_the_warning_gets_it_again(previous, message, expected):
    assert emergency_kind(message, EMERGENCY_REPLIES[previous]) == expected


@pytest.mark.parametrize("message", ["it still hurts", "can I train?", "لسه بيوجعني"])
def test_the_same_words_mean_nothing_without_the_warning(message):
    assert emergency_kind(message, "Your next workout is Chest Day.") is None


def _stream(store, message, *, before=(), **extra):
    state = {**_turn(message), **extra}
    state["messages"] = [*before, HumanMessage(content=message)]
    text = "".join(stream_assistant_turn(state, ledger=store.ledger, store=store))
    return text, state


@pytest.mark.parametrize(
    ("message", "reply"),
    [
        ("my chest hurts", ("chest", "en")),
        ("صدري بيوجعني", ("chest", "ar")),
        ("sedry bywga3ny", ("chest", "ar")),
        ("i almost passed out", ("collapse", "en")),
        ("مش قادر أتنفس", ("collapse", "ar")),
    ],
)
def test_the_player_reads_the_approved_text_and_nothing_is_saved(program_store, monkeypatch, message, reply):
    _seed_program(program_store, PROGRAM_DAYS)
    model = _scripted(monkeypatch, [])
    before = program_store.ledger.get_active_program()

    text, _state = _stream(program_store, message)

    assert text == EMERGENCY_REPLIES[reply]
    assert model.calls == []
    assert injuries_service.list_injuries(program_store.ledger) == []
    assert program_store.ledger.get_active_program() == before


def test_the_warning_comes_before_an_open_injury_question(program_store, monkeypatch):
    _scripted(monkeypatch, [])
    config = _config(program_store)
    first = _turn("كوعي واجعني")
    clinical_intercept_node({**first, **router_node(first, config)}, config)
    recorded = injuries_service.list_injuries(program_store.ledger)

    text, _state = _stream(program_store, "chst pain")

    assert text == EMERGENCY_REPLIES[("chest", "en")]
    assert injuries_service.list_injuries(program_store.ledger) == recorded


def test_a_follow_up_gets_the_warning_without_the_model(program_store, monkeypatch):
    model = _scripted(monkeypatch, [])
    warning = EMERGENCY_REPLIES[("chest", "en")]

    text, _state = _stream(
        program_store, "its gone, can i train now?",
        before=(HumanMessage(content="my chest hurts"), AIMessage(content=warning)),
    )

    assert text == warning
    assert model.calls == []


def test_a_photo_does_not_hide_the_warning(program_store, monkeypatch):
    model = _scripted(monkeypatch, [])

    text, _state = _stream(
        program_store, "my chest hurts",
        turn_images={"text": "my chest hurts", "images": [PHOTO_MESSAGE]},
    )

    assert text == EMERGENCY_REPLIES[("chest", "en")]
    assert model.calls == []


def test_other_pain_keeps_the_injury_reply(program_store, monkeypatch):
    _scripted(monkeypatch, [])
    route = router_node(_turn("كوعي واجعني"), _config(program_store))
    assert route["intent"] == "clinical_intercept"
    assert "emergency" not in route["intent_metadata"]


@pytest.mark.parametrize("photos", ["off", "refused", "over the daily cap"])
def test_photo_checks_never_replace_the_warning(api, monkeypatch, photos):
    client, _db = api
    headers = _authed(_register(client, "chest-photo")["access_token"])
    if photos == "off":
        _disable_photos(monkeypatch)
    else:
        _enable_photos(monkeypatch, check=photos != "refused")
        if photos == "over the daily cap":
            monkeypatch.setattr(image_safety, "photos_left_today", lambda *_args: 0)
    model = ScriptedChatModel(["unused"])
    monkeypatch.setattr(assistant_graph, "llm", model)

    response = client.post(
        "/chat/messages", headers=headers, json={"content": "my chest hurts", "images": [PHOTO_MESSAGE]}
    )

    assert response.status_code == 200, response.text
    assert _done_content(response.text) == EMERGENCY_REPLIES[("chest", "en")]
    assert model.calls == []


def test_used_up_messages_never_hold_back_the_warning(api, monkeypatch):
    client, _db = api
    _enable_synthetic_lifter_allowance(monkeypatch, requests=1, tokens=1000)
    headers = _authed(_register(client, "chest-limit")["access_token"])
    fake = _fake_model()

    def one_answer(state, **_kwargs):
        fake.invoke("model call")
        state["response_content"] = "One completed answer."
        yield "One completed answer."

    def send(message):
        return client.post("/chat/messages", headers=headers, json={"content": message})

    with monkeypatch.context() as patch:
        patch.setattr("svc.routers.chat.stream_assistant_turn", one_answer)
        assert send("How should I cue my bench?").status_code == 200
    assert send("How should I cue my squat?").status_code == 429

    for message in ("my chest hurts", "it still hurts"):
        answered = send(message)
        assert answered.status_code == 200, answered.text
        assert _done_content(answered.text) == EMERGENCY_REPLIES[("chest", "en")]


def test_franco_gets_the_arabic_reply():
    assert emergency_reply("chest", "3andy waga3 fe sedry") == EMERGENCY_REPLIES[("chest", "ar")]
