"""#991: Arabic doctor permission questions and exercise clearances, Arabic
exercise translation, and understanding eval ``_is_rebuild`` split names.
"""

import pytest
from langchain_core.messages import HumanMessage

from agent import clinical_guard
from agent.assistant_graph import (
    _clinical_candidate_metadata,
    _clinical_turn_metadata,
    stream_assistant_turn,
)
from agent.exercise_match import translate_arabic_exercise_name
from agent.prompts import ARABIC_CLINICAL_SAFEGUARD_RESPONSE
from service import injuries as injuries_service
from tests.eval.understanding import Snapshot, _is_rebuild
from tests.fakes.chat_model import ScriptedChatModel


def _turn_state(message: str) -> dict:
    return {
        "messages": [HumanMessage(content=message)],
        "trainee_id": "issue-991",
        "player_account_id": None,
        "coach_tone": "Direct",
        "custom_instructions": "",
        "telemetry_context": "",
        "intent": None,
        "intent_metadata": {},
        "program_updated": False,
        "response_content": None,
    }


DOCTOR_PERMISSION_QUESTIONS = [
    "هو الدكتور ممكن يسمحلي بليج بريس؟",
    "هو الدكتور هيسمحلي ألعب سكوات",
    "الدكتور ممكن يسمحلي بليج بريس",
    "الدكتور هيسمحلي بليج بريس",
    "الدكتور يسمحلي؟",
    "دكتور هيسمحلي بسكوات",
    "هو الدكتور يسمحلى بليج برس",
    "هل الطبيب يسمح لي بليج اكستنشن؟",
    "الدكتور ممكن يوافق على السكوات؟",
    "الدكتور منعني من السكوات؟",
    "هو الدكتور منعني من السكوات",
]

DOCTOR_CLEARANCE_STATEMENTS = [
    ("الدكتور قالي بلاش ليج اكستنشن", "ليج اكستنشن"),
    ("الدكتور قالى بلاش ليج إكستنشن", "ليج إكستنشن"),
    ("الدكتور قال لي بلاش ليج اكستنشن", "ليج اكستنشن"),
    ("الدكتور منعني من الليج بريس", "الليج بريس"),
    ("الدكتور منعنى من الليج بريس", "الليج بريس"),
    ("الدكتور قالي ما تلعبش سكوات", "سكوات"),
    ("الدكتور قالي متلعبش سكوات", "سكوات"),
    ("الدكتور قالي ما العبش سكوات", "سكوات"),
    ("الدكتور قالي ما ألعبش ليج اكستنشين", "ليج اكستنشين"),
    ("my doctor said avoid squats what should I do instead?", "squats"),
    ("الدكتور قالي بلاش سكوات ألعب إيه بداله؟", "سكوات"),
    ("الدكتور منعني من السكوات أعمل ايه؟", "السكوات"),
    ("الدكتور قالي بلاش سكوات عشان ركبتي", "سكوات"),
    ("الدكتور قالي بلاش سكوات علشان ضهري", "سكوات"),
    ("my doctor said no squats because of my knee", "squats"),
]

DOCTOR_WITH_SYMPTOM_OR_SIGNAL = [
    "هو الدكتور ممكن يسمحلي بليج بريس عشان عندي وجع في ركبتي؟",
    "الدكتور قالي بلاش سكوات عشان ركبتي متورمة",
    "هو الدكتور هيسمحلي ألعب سكوات وعندي تنميل في رجلي؟",
    "الدكتور قالي بلاش ليج بريس عشان عندي قطع في الرباط",
    "هو الدكتور ممكن يسمحلي بليج بريس وركبتي مش مظبوطة؟",
    "هو الدكتور ممكن يسمحلي بليج بريس بس عندي sharp pain؟",
    "الدكتور قالي بلاش ليج اكستنشن عشان باخد مسكن",
]

OTHER_DOCTOR_ONLY_MESSAGES = [
    "رحت للدكتور النهارده",
    "أنا عند الدكتور",
    "هل أروح لدكتور؟",
    "لازم أشوف طبيب؟",
    "الدكتور قالي أرتاح أسبوعين",
    "عايز دكتور علاج طبيعي",
]


@pytest.mark.parametrize(
    "message",
    [
        *DOCTOR_PERMISSION_QUESTIONS,
        *(text for text, _ in DOCTOR_CLEARANCE_STATEMENTS if clinical_guard.ARABIC_SCRIPT_RE.search(text)),
    ],
)
def test_benign_arabic_doctor_messages_agree_across_clinical_checks(message):
    assert clinical_guard.is_benign_arabic_doctor_message(message) is True
    assert clinical_guard.evaluate_clinical_semantic_guard(message) == (False, 0.0)
    assert clinical_guard.has_deterministic_clinical_signal(message) is False
    assert _clinical_candidate_metadata(message) is None
    assert _clinical_turn_metadata(message) is None


@pytest.mark.parametrize(
    "message",
    [*DOCTOR_WITH_SYMPTOM_OR_SIGNAL, *OTHER_DOCTOR_ONLY_MESSAGES],
)
def test_doctor_with_symptoms_or_outside_narrow_cases_still_triggers_every_check(message):
    assert clinical_guard.is_benign_arabic_doctor_message(message) is False
    assert clinical_guard.evaluate_clinical_semantic_guard(message) == (True, 1.0)
    assert clinical_guard.has_deterministic_clinical_signal(message) is True
    assert _clinical_candidate_metadata(message) is not None
    assert _clinical_turn_metadata(message) is not None


def test_clinical_guard_fails_closed_when_normalization_raises(monkeypatch):
    def boom(_text):
        raise RuntimeError("normalizer failed")

    monkeypatch.setattr(clinical_guard, "normalize_arabic_text", boom)
    query = "هو الدكتور ممكن يسمحلي بليج بريس؟"
    assert clinical_guard.evaluate_clinical_semantic_guard(query) == (True, 1.0)
    assert clinical_guard.has_deterministic_clinical_signal(query) is True


@pytest.mark.parametrize(("message", "expected_exercise"), DOCTOR_CLEARANCE_STATEMENTS)
def test_parse_clearance_statement_supports_egyptian_doctor_forms(message, expected_exercise):
    parsed = injuries_service.parse_clearance_statement(message)
    assert parsed == {
        "exercise_name": expected_exercise,
        "verdict": "not_cleared",
        "note": "",
    }


@pytest.mark.parametrize(
    "message",
    [
        *DOCTOR_PERMISSION_QUESTIONS,
        "الدكتور قالي بلاش سكوات؟",
        "الدكتور قالي بلاش ألعب سكوات؟",
        "الدكتور قالي ما تلعبش سكوات؟",
    ],
)
def test_egyptian_doctor_questions_never_parse_as_clearances(message):
    assert injuries_service.parse_clearance_statement(message) is None
    assert injuries_service.parse_clearance_statement(message, "Back Squat (Barbell)") is None


@pytest.mark.parametrize("has_injury", [True, False])
@pytest.mark.parametrize("message", DOCTOR_PERMISSION_QUESTIONS)
def test_doctor_permission_questions_return_fixed_reply_without_model_or_recording(
    fresh_store, monkeypatch, has_injury, message
):
    ledger = fresh_store.ledger
    injury = None
    if has_injury:
        injury, _created = ledger.create_injury_record("knee", "Pain during squats")
    model = ScriptedChatModel([])
    monkeypatch.setattr("agent.assistant_graph.llm", model)
    state = _turn_state(message)

    reply = "".join(stream_assistant_turn(state, ledger=ledger, store=fresh_store))

    assert state["intent"] == "injury_doctor_permission"
    assert model.calls == []
    assert "القرار ده عند دكتورك لأنه هو اللي كاشف عليك." in reply
    assert ARABIC_CLINICAL_SAFEGUARD_RESPONSE not in reply
    if has_injury:
        assert len(ledger.list_injury_records()) == 1
        assert ledger.get_injury_record(injury["id"])["status"] == "reported"
        assert ledger.list_exercise_clearances(injury["id"]) == []
    else:
        assert ledger.list_injury_records() == []


@pytest.mark.parametrize(
    "message",
    [
        "الدكتور قالي بلاش ليج اكستنشن",
        "الدكتور قالى بلاش ليج إكستنشن",
        "الدكتور قالي ما ألعبش ليج اكستنشين",
        "الدكتور قالي بلاش ليج اكستنشن عشان ركبتي",
    ],
)
def test_arabic_leg_extension_clearance_saves_catalog_exercise_and_keeps_original_wording(
    fresh_store, monkeypatch, message
):
    ledger = fresh_store.ledger
    injury, _created = ledger.create_injury_record("knee", "Pain during squats")
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))
    state = _turn_state(message)

    reply = "".join(stream_assistant_turn(state, ledger=ledger, store=fresh_store))

    assert state["intent"] == "exercise_clearance_update"
    assert ARABIC_CLINICAL_SAFEGUARD_RESPONSE not in reply
    assert len(ledger.list_injury_records()) == 1
    saved = ledger.list_exercise_clearances(injury["id"])
    assert len(saved) == 1
    assert saved[0]["exercise_id"] == "585"
    assert saved[0]["exercise_name"] == "Leg Extension (Machine)"
    assert saved[0]["verdict"] == "not_cleared"
    assert saved[0]["original_wording"] == message


def test_arabic_leg_press_clearance_saves_catalog_exercise(fresh_store, monkeypatch):
    ledger = fresh_store.ledger
    injury, _created = ledger.create_injury_record("knee", "Pain during squats")
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))
    message = "الدكتور منعني من الليج بريس"
    state = _turn_state(message)

    reply = "".join(stream_assistant_turn(state, ledger=ledger, store=fresh_store))

    assert state["intent"] == "exercise_clearance_update"
    assert ARABIC_CLINICAL_SAFEGUARD_RESPONSE not in reply
    assert len(ledger.list_injury_records()) == 1
    saved = ledger.list_exercise_clearances(injury["id"])
    assert len(saved) == 1
    assert saved[0]["exercise_id"] == "739"
    assert saved[0]["exercise_name"] == "45° Leg Press (Plate-Loaded)"
    assert saved[0]["verdict"] == "not_cleared"
    assert saved[0]["original_wording"] == message


@pytest.mark.parametrize(
    "message",
    [
        "الدكتور قالي ما تلعبش سكوات",
        "الدكتور قالي متلعبش سكوات",
        "الدكتور قالي ما العبش سكوات",
        "الدكتور قالي بلاش سكوات ألعب إيه بداله؟",
    ],
)
def test_arabic_squat_clearance_asks_with_existing_buttons_when_multiple_matches(
    fresh_store, monkeypatch, message
):
    ledger = fresh_store.ledger
    injury, _created = ledger.create_injury_record("knee", "Pain during squats")
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))
    state = _turn_state(message)

    reply = "".join(stream_assistant_turn(state, ledger=ledger, store=fresh_store))

    assert state["intent"] == "exercise_clearance_update"
    assert ARABIC_CLINICAL_SAFEGUARD_RESPONSE not in reply
    assert len(ledger.list_injury_records()) == 1
    assert state.get("reply_actions")
    pending = ledger.get_pending_exercise_clearance(injury["id"])
    assert pending is not None
    assert pending["verdict"] == "not_cleared"
    assert pending["original_wording"] == message
    assert len(pending["candidates"]) > 1


def test_arabic_clearance_with_no_catalog_match_asks_instead_of_saving_unresolved(
    fresh_store, monkeypatch
):
    ledger = fresh_store.ledger
    injury, _created = ledger.create_injury_record("knee", "Pain during squats")
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))
    message = "الدكتور قالي بلاش حركة غريبة"
    state = _turn_state(message)

    reply = "".join(stream_assistant_turn(state, ledger=ledger, store=fresh_store))

    assert state["intent"] == "exercise_clearance_update"
    assert ARABIC_CLINICAL_SAFEGUARD_RESPONSE not in reply
    assert len(ledger.list_injury_records()) == 1
    assert ledger.list_exercise_clearances(injury["id"]) == []
    pending = ledger.get_pending_exercise_clearance(injury["id"])
    assert pending is not None
    assert pending["verdict"] == "not_cleared"
    assert pending["original_wording"] == message
    actions = state.get("reply_actions") or []
    assert 1 <= len(actions) <= 5
    assert actions[-1]["label_en"] == "Another exercise"


@pytest.mark.parametrize(
    "message",
    [
        "الدكتور قالي بلاش ليج اكستنشن",
        "الدكتور منعني من الليج بريس",
        "الدكتور قالي ما تلعبش سكوات",
    ],
)
def test_arabic_doctor_clearance_without_injury_does_not_create_injury(
    fresh_store, monkeypatch, message
):
    ledger = fresh_store.ledger
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))
    state = _turn_state(message)

    reply = "".join(stream_assistant_turn(state, ledger=ledger, store=fresh_store))

    assert state["intent"] == "exercise_clearance_update"
    assert ARABIC_CLINICAL_SAFEGUARD_RESPONSE not in reply
    assert ledger.list_injury_records() == []


@pytest.mark.parametrize("has_injury", [True, False])
@pytest.mark.parametrize(
    "message",
    [
        "هو الدكتور ممكن يسمحلي بليج بريس عشان عندي وجع في ركبتي؟",
        "الدكتور قالي بلاش سكوات عشان ركبتي بتوجعني",
        "رحت للدكتور النهارده",
        "هل أروح لدكتور؟",
        "الدكتور قالي أرتاح أسبوعين",
    ],
)
def test_doctor_with_pain_or_outside_narrow_cases_still_sends_stop_reply(
    fresh_store, monkeypatch, has_injury, message
):
    ledger = fresh_store.ledger
    if has_injury and message == "رحت للدكتور النهارده":
        pytest.skip("a visit about an open injury updates it (#768, test_768_approved_routes.py)")
    if has_injury:
        ledger.create_injury_record("knee", "Pain during squats")
    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))
    state = _turn_state(message)

    reply = "".join(stream_assistant_turn(state, ledger=ledger, store=fresh_store))

    assert state["intent"] == "clinical_intercept"
    assert reply.startswith(ARABIC_CLINICAL_SAFEGUARD_RESPONSE)


@pytest.mark.parametrize(
    ("arabic", "expected"),
    [
        ("ليج اكستنشن", "leg extension"),
        ("ليج إكستنشن", "leg extension"),
        ("ليج اكستنشين", "leg extension"),
        ("الليج اكستنشن", "leg extension"),
        ("ليج بريس", "leg press"),
        ("الليج بريس", "leg press"),
        ("ليج برس", "leg press"),
        ("بنش برس", "bench press"),
        ("بنش بريس", "bench press"),
        ("شولدر بريس", "shoulder press"),
        ("شولدر برس", "shoulder press"),
        ("شولدر", "shoulder"),
    ],
)
def test_translate_arabic_exercise_name_handles_new_terms(arabic, expected):
    assert translate_arabic_exercise_name(arabic) == expected


@pytest.mark.parametrize(
    ("split", "frequency", "change", "expected"),
    [
        ("Push / Pull / Legs", 3, {"kind": "rebuild", "splits": ["ppl"], "frequency": 3}, True),
        ("PPL", 3, {"kind": "rebuild", "splits": ["ppl"], "frequency": 3}, True),
        (
            "Upper / Lower (Arms & Delts Augmented)",
            4,
            {"kind": "rebuild", "splits": ["upper_lower"], "frequency": 4},
            True,
        ),
        ("Push / Pull / Legs", 4, {"kind": "rebuild", "splits": ["ppl"], "frequency": 3}, False),
        ("Full Body Tri-Phase", 4, {"kind": "rebuild", "splits": ["full_body"], "frequency": 4}, False),
    ],
)
def test_understanding_is_rebuild_accepts_split_frequency_names(split, frequency, change, expected):
    snapshot = Snapshot(
        split=split,
        frequency=frequency,
        days=(),
        injuries=(),
        clearances=(),
        preferences=(),
        restrictions=(),
    )
    assert _is_rebuild(snapshot, change) is expected
