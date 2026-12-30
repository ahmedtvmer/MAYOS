"""#1234: short Egyptian Arabic pain participles and body-bothering forms
trigger the clinical safety intercept and record the injury, while non-body
"تاعبني", ordinary soreness / #958 today-adjustment questions, and everyday
Arabic messages keep their existing behavior.
"""

from __future__ import annotations

import pytest

from agent import clinical_guard
from agent.assistant_graph import (
    PAIN_DOCTOR_LINE_AR,
    clinical_intercept_node,
    router_node,
    stream_assistant_turn,
)
from agent.pain_replies import joint_ache_reply
from agent.prompts import ARABIC_CLINICAL_SAFEGUARD_RESPONSE
from core.arabic import normalize_arabic_text
from core.injuries import INJURY_BODY_AREA_LABELS
from service import injuries as injuries_service
from tests.test_808_routing_swaps import (  # noqa: F401 - program_store fixture
    _config,
    _scripted,
    _seed_program,
    _turn,
    program_store,
)

PROGRAM_DAYS = {
    "Leg Day": ["Kneeling Crunch", "barbell squat", "leg press"],
    "Chest Day": ["Incline Dumbbell Press", "Chest Fly", "barbell row"],
}

ARABIC_EASE_REPLY = (
    "خفّف الوزن النهارده وقلّل مجموعة أو مجموعتين، وخلّي عندك على الأقل عدّة أو عدّتين في الاحتياط (RIR 1-2)."
)


# --- 1. Pain participle forms match with suffixes as "pain" category ---------


@pytest.mark.parametrize(
    "word",
    [
        "واجعني",
        "واجعاني",
        "واجعاك",
        "واجعه",
        "واجعة",
        "واجعتني",
        "مواجعني",
        "مواجع",
    ],
)
def test_pain_participle_suffix_forms_match_pain_category(word):
    normalized = normalize_arabic_text(word)
    assert clinical_guard._arabic_lexical_hit(normalized) is True
    assert clinical_guard._ARABIC_STEM_PATTERN.search(normalized) is not None
    assert clinical_guard._arabic_lexical_categories(normalized) == {"pain"}


# --- 2. Short Egyptian pain & body-bothering messages intercept & record -----


@pytest.mark.parametrize(
    ("message", "expected_area"),
    [
        # The four reported failures
        ("ضهري واجعني", "lower_back"),
        ("ركبتي واجعاني", "knee"),
        ("كتفي واجعني", "shoulder"),
        ("ضهري تاعبني", "lower_back"),
        # Additional body parts and participle/bothering forms
        ("كوعي واجعني", "elbow"),
        ("رسغي واجعني", "wrist"),
        ("كاحلي واجعني", "ankle"),
        ("رقبتي واجعاني", "neck"),
        ("وركي واجعني", "hip"),
        ("ظهري واجعني شوية", "lower_back"),
        ("ركبتي واجعة", "knee"),
        ("كتفي واجعتني", "shoulder"),
        ("ضهري مواجعني", "lower_back"),
        ("ركبتي تاعباني", "knee"),
        ("ركبتي تعباني", "knee"),
        ("كتفي تاعبني", "shoulder"),
        ("كوعي بيتعبني", "elbow"),
        ("رقبتي بتتعبني", "neck"),
        ("رسغي بيتعبني في التمرين", "wrist"),
        ("دراعي واجعني", None),
        ("رجلي واجعاني", None),
        # "My chest is bothering me" gets the chest pain warning since #1257.
    ],
)
def test_short_egyptian_pain_and_bothering_messages_intercept_and_record_injury(
    program_store, monkeypatch, message, expected_area
):
    _seed_program(program_store, PROGRAM_DAYS)
    model = _scripted(monkeypatch, [])
    config = _config(program_store)

    route = router_node(_turn(message), config)
    assert route["intent"] == "clinical_intercept"
    assert model.calls == []

    response = clinical_intercept_node({**_turn(message), **route}, config)
    # An ordinary ache in a known joint gets the shorter reply that names it (#1357).
    joint_reply = joint_ache_reply(message)
    if joint_reply is not None:
        assert INJURY_BODY_AREA_LABELS["ar"][expected_area] in joint_reply
    assert response["response_content"].startswith(joint_reply or ARABIC_CLINICAL_SAFEGUARD_RESPONSE)

    recorded = injuries_service.list_injuries(program_store.ledger)
    assert len(recorded) == 1
    assert recorded[0]["status"] == "reported"
    assert recorded[0]["description"] == message
    assert recorded[0]["body_area"] == expected_area


# --- 3. "تاعبني" without own body part & plain tiredness stay non-clinical ---


@pytest.mark.parametrize(
    "message",
    [
        "تاعبني",
        "الشغل تاعبني",
        "الدايت تاعبني",
        "التمرين ده تاعبني",
        "الجدول ده تاعبني أوي",
        "السفر بيتعبني",
        "قلة النوم بتتعبني",
        "يوم الرجل تاعبني",
        "تمرين الرجل بيتعبني",
        "رجلي تعبانة بعد التمرين",
        "عضلات رجلي تعبانة بعد تمرين امبارح، أتمرن النهارده؟",
        "أنا تعبان النهارده",
    ],
)
def test_tiring_without_own_body_part_and_plain_tiredness_do_not_intercept(
    program_store, monkeypatch, message
):
    _seed_program(program_store, PROGRAM_DAYS)
    _scripted(monkeypatch, [{"intent": "coaching_qa"}])

    is_clinical, _score = clinical_guard.evaluate_clinical_semantic_guard(message)
    assert is_clinical is False

    route = router_node(_turn(message), _config(program_store))
    assert route["intent"] != "clinical_intercept"


# --- 4. Paired tests: واجعاني / واجعني match وجعاني / بتوجعني ----------------


@pytest.mark.parametrize(
    ("existing_msg", "participle_msg", "expected_clinical"),
    [
        # Benign post-training muscle soreness (DOMS, no joint)
        (
            "عضلات رجلي بتوجعني زي كل مرة تاني يوم التمرين، أتعامل مع الـ DOMS إزاي؟",
            "عضلات رجلي واجعاني زي كل مرة تاني يوم التمرين، أتعامل مع الـ DOMS إزاي؟",
            False,
        ),
        (
            "عضلات رجلي وجعاني من الشد العضلي تاني يوم بعد التمرين",
            "عضلات رجلي واجعاني من الشد العضلي تاني يوم بعد التمرين",
            False,
        ),
        # Joint + DOMS still intercepts for both spellings
        (
            "ركبتي بتوجعني تاني يوم التمرين، ده DOMS؟",
            "ركبتي واجعاني تاني يوم التمرين، ده DOMS؟",
            True,
        ),
        # Muscle pain with no soreness marker still intercepts for both spellings
        (
            "عضلات رجلي بتوجعني",
            "عضلات رجلي واجعاني",
            True,
        ),
    ],
)
def test_benign_soreness_treats_participle_and_verb_identically(
    existing_msg, participle_msg, expected_clinical
):
    existing_result = clinical_guard.evaluate_clinical_semantic_guard(existing_msg)
    participle_result = clinical_guard.evaluate_clinical_semantic_guard(participle_msg)
    assert existing_result[0] is expected_clinical
    assert participle_result == existing_result


@pytest.mark.parametrize(
    ("existing_msg", "participle_msg"),
    [
        (
            "ركبتي وجعاني من سكوات امبارح أخفف الحمل النهارده إزاي؟",
            "ركبتي واجعاني من سكوات امبارح أخفف الحمل النهارده إزاي؟",
        ),
        (
            "ركبتي بتوجعني شوية من سكوات امبارح، أخفف التمرين النهارده إزاي؟",
            "ركبتي واجعاني شوية من سكوات امبارح، أخفف التمرين النهارده إزاي؟",
        ),
        (
            "ضهري وجعني شوية من تمرين امبارح، أخفف التمرين النهارده إزاي؟",
            "ضهري واجعني شوية من تمرين امبارح، أخفف التمرين النهارده إزاي؟",
        ),
    ],
)
def test_today_adjustment_treats_participle_and_verb_identically(
    program_store, monkeypatch, existing_msg, participle_msg
):
    assert (
        clinical_guard.is_mild_ache_without_red_flags(participle_msg)
        is clinical_guard.is_mild_ache_without_red_flags(existing_msg)
        is True
    )
    assert (
        clinical_guard.has_pain_or_ache_mention(participle_msg)
        is clinical_guard.has_pain_or_ache_mention(existing_msg)
        is True
    )

    _seed_program(program_store, PROGRAM_DAYS)
    for message in (existing_msg, participle_msg):
        _scripted(monkeypatch, [{"intent": "coaching_qa"}, ARABIC_EASE_REPLY])
        state = _turn(message)
        streamed = "".join(
            stream_assistant_turn(state, ledger=program_store.ledger, store=program_store)
        )
        assert state["intent"] == "coaching_qa"
        assert ARABIC_EASE_REPLY in streamed
        assert streamed.count(PAIN_DOCTOR_LINE_AR) == 1
        assert ARABIC_CLINICAL_SAFEGUARD_RESPONSE not in streamed


# --- 5. Ordinary Arabic messages are never caught ----------------------------


@pytest.mark.parametrize(
    "message",
    [
        # Meals & nutrition
        "عايز أبدل البيض بتونة في الفطار",
        "إيه أحسن وجبة بعد التمرين فيها بروتين عالي؟",
        "الرز ولا المكرونة أحسن قبل التمرين؟",
        "ممكن أضيف سلطة وخيار في الغدا؟",
        # Budget & prices
        "هصرف كام في الأسبوع على الأكل؟",
        "عايز أخلي خطة الأكل أرخص شوية عشان الميزانية",
        "كيلو صدور الفراخ بقى بـ 220 جنيه، في بديل أرخص؟",
        "خلي ميزانية الأكل الأسبوعية 700 جنيه",
        # Exercise names
        "بدّل Kneeling Crunch بـ Plank",
        "إزاي أعمل تمرين البنش بالدامبل صح؟",
        "كم مجموعة للسكوات في برنامجي الأسبوع ده؟",
        "عايز أزود تمرين سحب للظهر في يوم البول",
        # Schedule
        "غيّر جدول التمرين لأربع أيام في الأسبوع",
        "عايز أوقف الجدول الأسبوع ده عشان مسافر",
        "إمتى يوم الراحة الجاي في جدولي؟",
        # Tiredness at work / everyday life
        "الشغل كان تقيل النهارده وتعبان أوي، أتمرن ولا أريح؟",
        "مجهد من الشغل ومش نايم كويس، أخفف التمرين النهارده؟",
        "المذاكرة والشغل تاعبيني الأسبوع ده",
    ],
)
def test_ordinary_arabic_messages_are_not_clinical(message):
    is_clinical, _score = clinical_guard.evaluate_clinical_semantic_guard(message)
    assert is_clinical is False, message


# --- 6. Franco path sanity check ---------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "3ayez abadel el beid bel tuna",
        "el wagba di kam calorie",
        "el wa2t mesh makafy el naharda",
        "badel el bench bel dumbbell press",
        "el shoghl ta3ebny el naharda",
    ],
)
def test_ordinary_franco_words_are_not_newly_clinical(text):
    assert clinical_guard.is_franco_clinical(text) is False
    assert clinical_guard.is_franco_clinical_franco_message(text) is False
