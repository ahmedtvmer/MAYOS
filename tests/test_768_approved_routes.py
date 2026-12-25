"""The Arabic destinations approved for #768: warned movements, doctor visits on
an open injury, Exercise library search, and a formal split change.

Each group has wording that must work and close messages that keep their route.
No test calls a real model.
"""

from __future__ import annotations

import re

import pytest
from langchain_core.messages import HumanMessage

import agent.assistant_graph as assistant_graph
from agent import arabic_routes
from agent.assistant_graph import router_node, stream_assistant_turn
from agent.clinical_guard import is_arabic_doctor_status_message
from service import injuries as injuries_service
from tests.fakes.chat_model import ScriptedChatModel
from tests.test_768_arabic_routes import DEFAULT_PROGRAM_DAYS
from tests.test_808_routing_swaps import (  # noqa: F401 - program_store fixture
    _config,
    _seed_program,
    _turn,
    program_store,
)


def _route(store, monkeypatch, message):
    monkeypatch.setattr(
        assistant_graph, "llm", ScriptedChatModel(default_turn={"intent": "coaching_qa"})
    )
    return router_node(_turn(message), _config(store))


def _reply(store, monkeypatch, message, language="ar"):
    monkeypatch.setattr(assistant_graph, "llm", ScriptedChatModel([]))
    state = _turn(message)
    state["messages"] = [HumanMessage(content=message)]
    state["display_language"] = language
    text = "".join(stream_assistant_turn(state, ledger=store.ledger, store=store))
    return state, text


# --- 1. Movements MAYOS warns about ------------------------------------------

BEHIND_NECK = [
    "عايز ألعب ضغط خلف الرقبة",
    "بريس ورا الرقبه",
    "ينفع العب بار من ورا رقبتي",
    "هل يمكنني أداء الضغط وراء الرقبة؟",
    "سحب خلف الرقبه",
    "غير البنش لضغط خلف الرقبة",
]
UPRIGHT_ROW = [
    "هل أعمل سحب عمودي للكتف؟",
    "أبرايت رو",
    "عايز العب ابرايت",
    "سحب البار لحد الدقن",
    "اسحب الدمبل للذقن",
    "السحب العمودى للأكتاف كويس؟",
]
ALLOWED_MOVEMENTS = [
    "سحب عمودي للظهر",
    "سحب عمودي",
    "ضغط صدر بالبار",
    "ضغط كتف بالدمبل",
    "تراي خلف الراس",
    "اطالة خلف الرقبة",
    "عقلة لحد الدقن",
    "شيل ضغط خلف الرقبة من البرنامج",
    "بدل الابرايت رو برفرفة جانبي",
    "مش عايز العب ضغط خلف الرقبة",
    "بلاش سحب البار للدقن",
]


@pytest.mark.parametrize(
    ("message", "kind"),
    [(m, "behind_neck") for m in BEHIND_NECK] + [(m, "upright_row") for m in UPRIGHT_ROW],
)
def test_warned_movements_get_the_arabic_warning(program_store, monkeypatch, message, kind):  # noqa: F811
    _seed_program(program_store, DEFAULT_PROGRAM_DAYS)
    state, text = _reply(program_store, monkeypatch, message)
    assert state["intent"] == "banned_movement"
    assert arabic_routes.BANNED_MOVEMENT_AR[kind] in text


@pytest.mark.parametrize("message", ALLOWED_MOVEMENTS)
def test_allowed_or_dropped_movements_get_no_warning(program_store, monkeypatch, message):  # noqa: F811
    _seed_program(program_store, DEFAULT_PROGRAM_DAYS)
    assert _route(program_store, monkeypatch, message)["intent"] != "banned_movement"


def test_english_warning_is_unchanged(program_store, monkeypatch):  # noqa: F811
    state, text = _reply(program_store, monkeypatch, "behind-the-neck press", language="en")
    assert state["intent"] == "banned_movement"
    assert text.startswith("VETO: Behind-the-neck")


# --- 2. Doctor visit and recovery on an open injury ---------------------------

VISITS = [
    "رحت للدكتور امبارح",
    "روحت للدكتور خلاص",
    "زرت الطبيب اليوم",
    "ذهبت إلى الطبيب أمس",
    "الدكتور كشف عليا",
    "شفت الدكتور",
    "كشفت عند دكتور علاج طبيعي",
    "رحت للدكتور عشان ركبتى",
]
RECOVERIES = [
    "الدكتور قال إني اتعافيت تمامًا",
    "الدكتور قالي إني خفيت خالص",
    "الطبيب أكد أنني تعافيت تماما",
    "الدكتور طمني اني خفيت تماما",
    "أخبرني الطبيب أنني شفيت تماما",
    "الدكتور أكد التعافي الكامل",
    "طمني الدكتور إني خفيت تمامًا",
]
NOT_NEWS = [
    "مروحتش للدكتور",
    "لم أذهب إلى الطبيب",
    "هروح للدكتور بكره",
    "عندي ميعاد مع الدكتور",
    "رحت للدكتور وركبتي لسه بتوجعني",
    "رحت للدكتور وركبتي متورمة",
    "رحت للدكتور عشان كتفي",
    "زرت الطبيب وعندي قطع في الرباط",
    "هل أروح لدكتور؟",
    "رحت لدكتور الأسنان",
    "الدكتور كشف على أخويا",
    "الدكتور قال التعافي الكامل هياخد شهرين",
    "الدكتور قال لما أتعافى تمامًا أرجع",
    "الدكتور قال إني متعافيتش تمامًا",
]


def _open_knee(ledger):
    injury, _ = ledger.create_injury_record("knee", "ركبتي بتوجعني في السكوات", status="reported")
    return str(injury["id"])


@pytest.mark.parametrize("message", VISITS)
def test_a_visit_updates_the_open_injury(program_store, monkeypatch, message):  # noqa: F811
    injury_id = _open_knee(program_store.ledger)
    state, text = _reply(program_store, monkeypatch, message)
    assert state["intent"] == "injury_status_update"
    assert program_store.ledger.get_injury_record(injury_id)["status"] == "physician_seen"
    assert "مراجعة الطبيب" in text


@pytest.mark.parametrize("message", RECOVERIES)
def test_a_recovery_asks_before_closing_the_injury(program_store, monkeypatch, message):  # noqa: F811
    injury_id = _open_knee(program_store.ledger)
    state, text = _reply(program_store, monkeypatch, message)
    assert state["intent"] == "injury_status_update"
    assert program_store.ledger.get_injury_record(injury_id)["status"] == "physician_seen"
    assert "هل تؤكد" in text
    assert len(state["reply_actions"]) == 2


@pytest.mark.parametrize("message", [*VISITS, *RECOVERIES])
def test_without_an_open_injury_the_safety_reply_stays(program_store, monkeypatch, message):  # noqa: F811
    assert _route(program_store, monkeypatch, message)["intent"] == "clinical_intercept"
    assert program_store.ledger.list_injury_records() == []


@pytest.mark.parametrize("message", NOT_NEWS)
def test_symptoms_plans_and_other_people_keep_the_safety_reply(program_store, monkeypatch, message):  # noqa: F811
    injury_id = _open_knee(program_store.ledger)
    before = program_store.ledger.get_injury_record(injury_id)
    assert _route(program_store, monkeypatch, message)["intent"] == "clinical_intercept"
    assert program_store.ledger.get_injury_record(injury_id) == before


def test_a_resolved_injury_is_not_open(program_store, monkeypatch):  # noqa: F811
    program_store.ledger.create_injury_record("knee", "ركبتي", status="resolved")
    assert _route(program_store, monkeypatch, "رحت للدكتور امبارح")["intent"] == "clinical_intercept"


def test_english_visit_and_clearance_wording_still_counts():
    assert injuries_service.is_physician_seen_statement("I saw a doctor yesterday")
    assert injuries_service.full_physician_clearance("My doctor said I'm fully cleared")
    assert not is_arabic_doctor_status_message("I saw a doctor yesterday")


# --- 3. Exercise library search -----------------------------------------------

SHOULDER_SEARCHES = [
    "ابحث عن تمارين للكتف",
    "دورلي على تمارين كتف في المكتبة",
    "وريني تمارين اكتاف",
    "هاتلي تمارين كتاف",
    "أريد أن أبحث عن تمارين للأكتاف",
    "ممكن تدورلى على تمارين الكتف؟",
]
OTHER_REQUESTS = [
    "دورلي على أكلة رخيصة",
    "وريني تمارين النهارده",
    "وريني تمارين يوم الصدر",
    "وريني برنامجي",
    "هاتلي تمرين بديل للبنش",
    "ابحث عن creatine",
    "دورلي على جيم",
    "ابحث عن بار بروتين",
    "ابحث عن تمارين اطالة للكتف",
    "تمارين الكتف مهمة؟",
]


def _all_names(store, muscle_groups, equipment=None):
    return {
        exercise["name"]
        for exercise in arabic_routes.exercises_for_muscles(store, muscle_groups, equipment, limit=1000)
    }


@pytest.mark.parametrize("message", SHOULDER_SEARCHES)
def test_shoulder_search_shows_only_shoulder_exercises(program_store, monkeypatch, message):  # noqa: F811
    state, text = _reply(program_store, monkeypatch, message)
    assert state["intent"] == "catalog_search"
    shown = re.findall(r"\*\*(.+?)\*\*", text)
    shoulders = _all_names(program_store, [("shoulders",)])
    assert "Shoulder Press (Dumbbell)" in shoulders and "Plank" not in shoulders
    assert 1 <= len(shown) <= 5 and set(shown) <= shoulders


@pytest.mark.parametrize("message", OTHER_REQUESTS)
def test_other_requests_are_not_library_searches(program_store, monkeypatch, message):  # noqa: F811
    _seed_program(program_store, DEFAULT_PROGRAM_DAYS)
    assert _route(program_store, monkeypatch, message)["intent"] != "catalog_search"


def test_search_by_name_equipment_and_two_muscles(program_store):  # noqa: F811
    search = arabic_routes.arabic_library_search
    assert search("ابحث عن سكوات")["search_query"] == "squat"
    assert search("ابحث عن ضغط صدر")["search_query"] == "bench press"

    def names(message):
        asked = search(message)
        return _all_names(program_store, asked["muscle_groups"], asked["equipment"])

    chest = names("وريني تمارين صدر بالدمبل")
    assert {"Incline Dumbbell Press", "Dumbbell Press"} <= chest
    assert not chest & {"Chest Fly", "Incline Press (Machine)", "Shoulder Press (Dumbbell)", "Plank"}
    both = names("هاتلي تمارين كتف وبطن")
    assert "Shoulder Press (Dumbbell)" in both and "Plank" in both


def test_hidden_exercises_are_never_shown(program_store):  # noqa: F811
    assert "Shoulder Press (Dumbbell)" in _all_names(program_store, [("shoulders",)])
    with program_store.catalog_locked() as conn:
        columns = {row[1]: row for row in conn.execute("PRAGMA table_info(exercise_curated_fields)")}
        required = {
            name: "shoulders" if name == "primary_muscle" else ""
            for name, row in columns.items() if row[3] and row[4] is None
        }
        required.update({"exercise_id": "808-shoulder-press", "hidden": 1})
        conn.execute(
            f"INSERT INTO exercise_curated_fields ({', '.join(required)}) "
            f"VALUES ({', '.join('?' for _ in required)})",
            tuple(required.values()),
        )
        conn.commit()
    assert "Shoulder Press (Dumbbell)" not in _all_names(program_store, [("shoulders",)])


# --- 4. Changing the split in formal Arabic -----------------------------------

FORMAL_CHANGES = [
    "أريد تغيير البرنامج إلى تقسيمة صدر وظهر وذراع",
    "اريد تغير البرنامج الى تقسيمة صدر وظهر وذراع",
    "أرغب في تعديل البرنامج إلى تقسيمة صدر وظهر",
    "أود تبديل البرنامج إلى تقسيمة صدر وظهر",
    "أريد أن أغير البرنامج إلى تقسيمة صدر وظهر",
    "أرغب بتغيير البرنامج إلى تقسيمة صدر وظهر",
]
NOT_CHANGES = [
    "لا أريد تغيير البرنامج",
    "لا أرغب في تعديل البرنامج إلى تقسيمة صدر وظهر",
    "هل أريد تغيير البرنامج إلى تقسيمة صدر وظهر؟",
    "كنت أريد تغيير البرنامج إلى تقسيمة صدر وظهر",
    "أريد تغيير البرنامج الغذائي",
    "أريد تغيير النادي",
    "أريد معرفة البرنامج",
    "تغيير البرنامج كل شهر مفيد؟",
]


@pytest.mark.parametrize("message", FORMAL_CHANGES)
def test_formal_split_change_reaches_the_change_help(program_store, monkeypatch, message):  # noqa: F811
    _seed_program(program_store, DEFAULT_PROGRAM_DAYS)
    assert _route(program_store, monkeypatch, message)["intent"] == "change_help"


@pytest.mark.parametrize("message", NOT_CHANGES)
def test_formal_negation_question_and_other_topics_are_not_changes(message):
    assert not assistant_graph._arabic_program_change_is_directive(message)
