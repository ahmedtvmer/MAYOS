"""Issue #1013: generic reply-action protocol on every code-made offer & choice question.

Covers:
1. Yes/No reply actions on every code-made offer (EN and AR), tap-to-apply and
   tap-to-cancel through the existing deterministic routes, plus typed answers:
   - Cheaper plan (#978, nutrition_budget)
   - Nutrition rebuild (nutrition_rebuild)
   - Program rebuild (program_rebuild)
   - Swap & change offers (chat_change: swap command & own program)
   - Player facts (player_fact)
   - Movement restrictions (movement_restriction)
   - Goal change / weak point suggestions & assistant preference deletion
   - Injury resolution & physician follow-up
2. Choice buttons (one button per option) on code-made choice questions:
   - Swap exercise disambiguation (EN and AR, including long exercise names)
   - Exercise clearance disambiguation
   - Swap alternative suggestions
3. Storage, SSE done frame, GET /chat/history, legacy marker backward
   compatibility (pre-v73 NULL actions_json), and model inability to forge buttons.
"""

from __future__ import annotations

import json
import re
import uuid

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from agent import assistant_graph, player_facts, reply_actions
from agent.assistant_graph import stream_assistant_turn
from agent.swap_question import match_swap_answer
from service import injuries as injuries_service
from tests.fakes.chat_model import ScriptedChatModel, ToolCallsTurn
from tests.test_808_routing_swaps import (  # noqa: F401 - fixtures used by name
    COACHING_REPLY,
    _scripted,
    _seed_program,
    _turn,
    incline_plank_variants_store,
    plank_variants_store,
    program_store,
)
from tests.test_861_nutrition_rebuild import (  # noqa: F401 - fixture used by name
    _calories,
    _plans,
    nutrition_store,
)
from tests.test_867_rebuild_confirmation import (  # noqa: F401 - fixture used by name
    ARABIC_PPL,
    rebuild_store,
)
from tests.test_978_budget_chat import (  # noqa: F401 - fixture used by name
    budget_store,
)
from tests.test_player_chat_privacy import (  # noqa: F401 - fixture used by name
    _authed,
    _force_free_form_coaching_intent,
    _register,
    api,
)

PLANK_CLASSIFICATION = {
    "intent": "exercise_substitution",
    "source_exercise": "ال crunch",
    "target_exercise": "Plank",
}


def _done_frame(sse_body: str) -> dict:
    for line in sse_body.splitlines():
        if not line.startswith("data: "):
            continue
        payload = json.loads(line[len("data: "):])
        if payload.get("done") is True:
            return payload
    raise AssertionError(f"No done frame in SSE body: {sse_body!r}")


def _run_turn(store, monkeypatch, messages, *, turns=(), default_turn=COACHING_REPLY, display_language="en"):
    _scripted(monkeypatch, list(turns), default_turn=default_turn)
    state = _turn(messages[-1].content)
    state["display_language"] = display_language
    state["messages"] = list(messages)
    streamed = "".join(stream_assistant_turn(state, ledger=store.ledger, store=store))
    return state, streamed


def _assert_yes_no_actions(actions: list[dict], expected_offer_kind: str) -> tuple[dict, dict]:
    assert len(actions) == 2
    yes_action, no_action = actions
    assert yes_action["kind"] == "reply"
    assert no_action["kind"] == "reply"
    assert yes_action["offer_kind"] == expected_offer_kind
    assert no_action["offer_kind"] == expected_offer_kind
    assert yes_action["offer_id"] == no_action["offer_id"]
    assert yes_action["label_en"] and yes_action["label_ar"]
    assert no_action["label_en"] and no_action["label_ar"]
    assert yes_action["answer"] == f"yes {yes_action['offer_id']}"
    assert no_action["answer"] == f"no {no_action['offer_id']}"
    assert yes_action["style"] == "primary"
    assert no_action["style"] == "secondary"
    return yes_action, no_action


# --- Unit: offer ids are dashed UUIDs or 32-hex injury ids --------------------


def test_parse_offer_decision_accepts_dashed_uuid_and_32_hex_ids():
    injury_id = uuid.uuid4().hex
    assert reply_actions.parse_offer_decision(f"yes {injury_id}", injury_id) == ("yes", True)
    assert reply_actions.parse_offer_decision(f"no {injury_id}", injury_id) == ("no", True)
    # A different offer's id is a button tap, but not for this offer.
    assert reply_actions.parse_offer_decision(f"yes {uuid.uuid4().hex}", injury_id) == (None, True)
    # Dashed UUID ids keep working (every other offer kind).
    dashed = str(uuid.uuid4())
    assert reply_actions.parse_offer_decision(f"yes {dashed}", dashed) == ("yes", True)
    # Case-insensitive on both sides.
    assert reply_actions.parse_offer_decision(
        f"YES {injury_id.upper()}", injury_id.upper()
    ) == ("yes", True)
    # Ordinary text (and a too-short id) is not a button tap at all.
    assert reply_actions.parse_offer_decision(f"yes {'a' * 20}", None) == (None, False)
    assert reply_actions.parse_offer_decision("yes, I saw a physician", injury_id) == (None, False)


# --- 1. Cheaper plan (#978, nutrition_budget) --------------------------------


@pytest.mark.parametrize(
    ("request_text", "language", "confirm"),
    [
        ("make my plan cheaper", "en", True),
        ("make my plan cheaper", "en", False),
        ("خلي الأكل أرخص", "ar", True),
        ("خلي الأكل أرخص", "ar", False),
    ],
)
def test_cheaper_plan_offer_actions_apply_and_cancel(
    budget_store, monkeypatch, request_text, language, confirm
):
    store = budget_store
    before_count = len(_plans(store.ledger))

    offer_state, _ = _run_turn(
        store, monkeypatch, [HumanMessage(content=request_text)], display_language=language
    )
    yes_action, no_action = _assert_yes_no_actions(
        offer_state["reply_actions"], "nutrition_budget"
    )
    assert "<!--" not in offer_state["response_content"]
    assert len(_plans(store.ledger)) == before_count

    chosen = yes_action if confirm else no_action
    reply_state, _ = _run_turn(
        store,
        monkeypatch,
        [
            HumanMessage(content=request_text),
            AIMessage(
                content=offer_state["response_content"],
                additional_kwargs={"reply_actions": offer_state["reply_actions"]},
            ),
            HumanMessage(content=chosen["answer"]),
        ],
        display_language=language,
    )
    if confirm:
        assert reply_state["nutrition_updated"] is True
        assert len(_plans(store.ledger)) == before_count + 1
    else:
        assert reply_state["nutrition_updated"] is False
        assert len(_plans(store.ledger)) == before_count
    assert store.ledger.get_pending_nutrition_budget() is None


# --- 2. Nutrition rebuild ----------------------------------------------------


@pytest.mark.parametrize(
    ("request_text", "language", "confirm"),
    [
        ("rebuild my nutrition plan", "en", True),
        ("rebuild my nutrition plan", "en", False),
        ("ظبطلي خطة الأكل من جديد", "ar", True),
        ("ظبطلي خطة الأكل من جديد", "ar", False),
    ],
)
def test_nutrition_rebuild_offer_actions_apply_and_cancel(
    nutrition_store, monkeypatch, request_text, language, confirm
):
    store = nutrition_store
    before_count = len(_plans(store.ledger))

    offer_state, _ = _run_turn(
        store, monkeypatch, [HumanMessage(content=request_text)], display_language=language
    )
    yes_action, no_action = _assert_yes_no_actions(
        offer_state["reply_actions"], "nutrition_rebuild"
    )
    assert "<!--" not in offer_state["response_content"]

    chosen = yes_action if confirm else no_action
    reply_state, _ = _run_turn(
        store,
        monkeypatch,
        [
            HumanMessage(content=request_text),
            AIMessage(
                content=offer_state["response_content"],
                additional_kwargs={"reply_actions": offer_state["reply_actions"]},
            ),
            HumanMessage(content=chosen["answer"]),
        ],
        display_language=language,
    )
    if confirm:
        assert reply_state["nutrition_updated"] is True
        assert len(_plans(store.ledger)) == before_count + 1
    else:
        assert reply_state["nutrition_updated"] is False
        assert len(_plans(store.ledger)) == before_count
    assert store.ledger.get_pending_nutrition_rebuild() is None


# --- 3. Program rebuild ------------------------------------------------------


@pytest.mark.parametrize(
    ("request_text", "turns", "language", "confirm"),
    [
        ("rebuild my program as a 3-day PPL", (), "en", True),
        ("rebuild my program as a 3-day PPL", (), "en", False),
        ("اعملي برنامج PPL 3 أيام", (ARABIC_PPL,), "ar", True),
        ("اعملي برنامج PPL 3 أيام", (ARABIC_PPL,), "ar", False),
    ],
)
def test_program_rebuild_offer_actions_apply_and_cancel(
    rebuild_store, monkeypatch, request_text, turns, language, confirm
):
    store = rebuild_store
    before = store.ledger.get_active_program()

    offer_state, _ = _run_turn(
        store, monkeypatch, [HumanMessage(content=request_text)], turns=turns, display_language=language
    )
    yes_action, no_action = _assert_yes_no_actions(
        offer_state["reply_actions"], "program_rebuild"
    )
    assert "<!--" not in offer_state["response_content"]

    chosen = yes_action if confirm else no_action
    reply_state, _ = _run_turn(
        store,
        monkeypatch,
        [
            HumanMessage(content=request_text),
            AIMessage(
                content=offer_state["response_content"],
                additional_kwargs={"reply_actions": offer_state["reply_actions"]},
            ),
            HumanMessage(content=chosen["answer"]),
        ],
        display_language=language,
    )
    if confirm:
        assert reply_state["program_updated"] is True
        assert store.ledger.get_active_program().version == before.version + 1
        if language == "ar":
            assert "ظبطتلك البرنامج التدريبي" in reply_state["response_content"]
    else:
        assert reply_state["program_updated"] is False
        assert store.ledger.get_active_program().version == before.version
        if language == "ar":
            assert "ألغيت" in reply_state["response_content"]
    assert store.ledger.get_pending_program_rebuild() is None


@pytest.mark.parametrize(
    ("request_text", "turns", "language", "expected"),
    [
        ("rebuild my program as a 3-day PPL", (), "en", "a fly on Pull"),
        ("اعملي برنامج PPL 3 أيام", (ARABIC_PPL,), "ar", "تمرين تفتيح في يوم Pull"),
    ],
)
def test_confirmed_program_rebuild_explains_a_cross_day_focus_extra(
    rebuild_store, monkeypatch, request_text, turns, language, expected
):
    """#550: the preview stays silent; the rebuild the Player confirms explains it."""
    from agent import assistant_graph

    store = rebuild_store
    build = assistant_graph.generate_program_pipeline

    def with_cross_day_extra(*args, ledger, **kwargs):
        program, markdown = build(*args, ledger=ledger, **kwargs)
        day = program.days[1]
        exercise_id = day.exercises[0].exercise_id
        day.day_name = "Pull"
        program.program_rationale = {"days": [{"day_order": day.day_order, "exercises": [{
            "position": 1, "exercise_id": exercise_id, "rationale": {
                "selection": {"code": "selection.focus_muscle_extra", "params": {
                    "muscle": "chest", "slot": "chest_fly", "exercise_id": exercise_id}},
                "day_choice": {"code": "focus.new_weekly_exposure", "params": {
                    "exposures_after": 2, "weekly_exposures": 2, "cross_day": True}},
            },
        }]}]}
        ledger.save_training_program(program.model_dump())
        return program, markdown

    monkeypatch.setattr(assistant_graph, "generate_program_pipeline", with_cross_day_extra)
    offer_state, _ = _run_turn(
        store, monkeypatch, [HumanMessage(content=request_text)], turns=turns, display_language=language
    )
    assert expected not in offer_state["response_content"]
    yes_action, _no = _assert_yes_no_actions(offer_state["reply_actions"], "program_rebuild")
    reply_state, _ = _run_turn(
        store,
        monkeypatch,
        [
            HumanMessage(content=request_text),
            AIMessage(
                content=offer_state["response_content"],
                additional_kwargs={"reply_actions": offer_state["reply_actions"]},
            ),
            HumanMessage(content=yes_action["answer"]),
        ],
        display_language=language,
    )
    assert reply_state["program_updated"] is True
    assert expected in reply_state["response_content"]


# --- 4. Swap & change offers (chat_change) -----------------------------------


@pytest.mark.parametrize("confirm", [True, False])
def test_chat_change_offer_migrated_off_hidden_marker(program_store, monkeypatch, confirm):
    before = _seed_program(
        program_store,
        {
            "Leg Day": ["Kneeling Crunch", "barbell squat", "leg press"],
            "Chest Day": ["Incline Dumbbell Press", "Chest Fly", "barbell row"],
        },
    )
    swap_reply = (
        'Plank keeps your abs working. To make the change, send "swap Kneeling Crunch for Plank".'
    )
    offer_state, _ = _run_turn(
        program_store,
        monkeypatch,
        [HumanMessage(content="any tips for my abs on leg day?")],
        default_turn=swap_reply,
    )
    assert "<!--change-offer:" not in offer_state["response_content"]
    yes_action, no_action = _assert_yes_no_actions(
        offer_state["reply_actions"], "chat_change"
    )
    chosen = yes_action if confirm else no_action
    reply_state, _ = _run_turn(
        program_store,
        monkeypatch,
        [
            HumanMessage(content="any tips for my abs on leg day?"),
            AIMessage(
                content=offer_state["response_content"],
                additional_kwargs={"reply_actions": offer_state["reply_actions"]},
            ),
            HumanMessage(content=chosen["answer"]),
        ],
    )
    if confirm:
        assert reply_state["program_updated"] is True
        assert program_store.ledger.get_active_program().version == before.version + 1
    else:
        assert reply_state["program_updated"] is False
        assert program_store.ledger.get_active_program().version == before.version
        assert reply_state["response_content"] == "Okay, nothing changed."


# --- 5. Movement restrictions (EN & AR, no hidden marker) --------------------


@pytest.mark.parametrize(
    ("query", "language", "confirm"),
    [
        ("I tore my ACL and cannot perform knee flexion", "en", True),
        ("I tore my ACL and cannot perform knee flexion", "en", False),
        # "تمزق" (tear) is a deterministic Arabic clinical stem, so the message
        # intercepts without the Arabic LLM classifier, like production does.
        ("عندي تمزق في الرباط الصليبي ومقدرش أثني ركبتي", "ar", True),
        ("عندي تمزق في الرباط الصليبي ومقدرش أثني ركبتي", "ar", False),
        # A bare «قطع» next to the ligament is caught the same way (#1036).
        ("عندي قطع في الرباط الصليبي ومقدرش أثني ركبتي", "ar", True),
    ],
)
def test_movement_restriction_offer_migrated_off_hidden_marker(
    fresh_store, monkeypatch, query, language, confirm
):
    ledger = fresh_store.ledger
    ledger.upsert_player_profile({"movement_restrictions": []})
    offer_state, _ = _run_turn(
        fresh_store, monkeypatch, [HumanMessage(content=query)], display_language=language
    )
    assert "<!--movement-offer:" not in offer_state["response_content"]
    yes_action, no_action = _assert_yes_no_actions(
        offer_state["reply_actions"], "movement_restriction"
    )

    chosen = yes_action if confirm else no_action
    reply_state, _ = _run_turn(
        fresh_store,
        monkeypatch,
        [
            HumanMessage(content=query),
            AIMessage(
                content=offer_state["response_content"],
                additional_kwargs={"reply_actions": offer_state["reply_actions"]},
            ),
            HumanMessage(content=chosen["answer"]),
        ],
        display_language=language,
    )
    saved = ledger.get_player_profile()["movement_restrictions"]
    if confirm:
        assert reply_state["movement_restrictions_updated"] is True
        assert "Knee flexion" in saved
        if language == "ar":
            assert "حفظت قيود الحركة" in reply_state["response_content"]
    else:
        assert saved == []
        if language == "ar":
            assert "تركت برنامجك" in reply_state["response_content"]


# --- 6. Player facts (EN & AR, no hidden marker) -----------------------------


@pytest.mark.parametrize(
    ("statement", "language", "confirm"),
    [
        ("I work night shifts", "en", True),
        ("I work night shifts", "en", False),
        ("أنا بشتغل شيفتات بالليل", "ar", True),
        ("أنا بشتغل شيفتات بالليل", "ar", False),
    ],
)
def test_player_fact_offer_actions_in_en_and_ar(
    fresh_store, monkeypatch, statement, language, confirm
):
    ledger = fresh_store.ledger
    offer_id = ledger.set_pending_player_fact("Works night shifts")
    offered = player_facts.offer_turn(ledger, statement, language, "Noted.")
    assert offered is not None
    chunk, actions = offered
    assert "<!--fact-offer:" not in chunk
    yes_action, no_action = _assert_yes_no_actions(actions, "player_fact")
    assert yes_action["offer_id"] == offer_id

    chosen = yes_action if confirm else no_action
    reply_state, _ = _run_turn(
        fresh_store,
        monkeypatch,
        [
            HumanMessage(content=statement),
            AIMessage(
                content="Noted." + chunk,
                additional_kwargs={"reply_actions": actions},
            ),
            HumanMessage(content=chosen["answer"]),
        ],
        display_language=language,
    )
    if confirm:
        assert [item["text"] for item in ledger.list_player_facts()] == ["Works night shifts"]
        if language == "ar":
            assert "اتحفظت" in reply_state["response_content"]
    else:
        assert ledger.list_player_facts() == []
        if language == "ar":
            assert "مش هحفظها" in reply_state["response_content"]


# --- 7. Choice questions: one button per option ------------------------------


@pytest.mark.parametrize(
    ("message", "turns", "language"),
    [
        (
            "بدل ال crunch بال incline plank",
            ({"intent": "exercise_substitution", "source_exercise": "ال crunch", "target_exercise": "Incline Plank"},),
            "ar",
        ),
        ("swap the crunch for incline plank", (), "en"),
    ],
)
def test_swap_choice_question_emits_one_button_per_option_and_tap_resolves(
    incline_plank_variants_store, monkeypatch, message, turns, language
):
    # #1089 maps plain "plank" directly to Front Plank (Weighted); use a
    # non-shortcut multi-variant target to test the choice-button flow.
    store = incline_plank_variants_store
    before = store.ledger.get_active_program()

    question_state, _ = _run_turn(
        store, monkeypatch, [HumanMessage(content=message)], turns=turns, display_language=language
    )
    actions = question_state["reply_actions"]
    assert len(actions) == 3
    names = [action["answer"] for action in actions]
    assert set(names) == {"Side Incline Plank", "Power Point Incline Plank", "Front Incline Plank"}
    for action in actions:
        assert action["kind"] == "reply"
        assert action["offer_kind"] == "swap_choice"
        assert action["style"] == "choice"
        assert action["label_en"] == action["label_ar"] == action["answer"]
        assert action["offer_id"] == actions[0]["offer_id"]

    # Tapping "Front Incline Plank" answers the clarification deterministically.
    front = next(action for action in actions if action["answer"] == "Front Incline Plank")
    reply_state, _ = _run_turn(
        store,
        monkeypatch,
        [
            HumanMessage(content=message),
            AIMessage(
                content=question_state["response_content"],
                additional_kwargs={"reply_actions": actions},
            ),
            HumanMessage(content=front["answer"]),
        ],
        display_language=language,
    )
    assert reply_state["intent"] == "exercise_substitution"
    assert reply_state["program_updated"] is True
    after = store.ledger.get_active_program()
    assert after.version == before.version + 1
    assert store.ledger.get_pending_swap_question() is None


def test_long_exercise_choice_name_matches_exact_button_tap():
    candidates = [
        {"id": "1", "name": "Single Arm Cable Overhead Triceps Extension Seated Bench"},
        {"id": "2", "name": "Cable Triceps Pushdown"},
    ]
    matched = match_swap_answer(candidates[0]["name"], candidates)
    assert matched == [candidates[0]]


# --- 8. Other code-made offers: preference delete & goal weak point ----------


def test_preference_deletion_offer_has_yes_no_actions(fresh_store, monkeypatch):
    ledger = fresh_store.ledger
    pref = ledger.add_assistant_preference("Keep workouts under 45 minutes")

    offer_state, _ = _run_turn(
        fresh_store, monkeypatch, [HumanMessage(content="forget my preference about 45 minutes")]
    )
    yes_action, _no_action = _assert_yes_no_actions(
        offer_state["reply_actions"], "preference_delete"
    )
    assert yes_action["offer_id"] == pref["id"]

    reply_state, _ = _run_turn(
        fresh_store,
        monkeypatch,
        [
            HumanMessage(content="forget my preference about 45 minutes"),
            AIMessage(
                content=offer_state["response_content"],
                additional_kwargs={"reply_actions": offer_state["reply_actions"]},
            ),
            HumanMessage(content=yes_action["answer"]),
        ],
    )
    assert "forgot that preference" in reply_state["response_content"].lower()
    assert ledger.list_assistant_preferences() == []


# --- 9. Next message closes the open offer -----------------------------------


def test_unrelated_next_message_drops_offer_so_stale_tap_does_nothing(
    nutrition_store, monkeypatch
):
    store = nutrition_store
    before_count = len(_plans(store.ledger))

    offer_state, _ = _run_turn(
        store, monkeypatch, [HumanMessage(content="rebuild my nutrition plan")]
    )
    yes_action, _ = _assert_yes_no_actions(offer_state["reply_actions"], "nutrition_rebuild")

    # Player sends another message instead of answering.
    other_state, _ = _run_turn(
        store,
        monkeypatch,
        [
            HumanMessage(content="rebuild my nutrition plan"),
            AIMessage(
                content=offer_state["response_content"],
                additional_kwargs={"reply_actions": offer_state["reply_actions"]},
            ),
            HumanMessage(content="how much protein is in chicken breast?"),
        ],
    )
    assert store.ledger.get_pending_nutrition_rebuild() is None

    # A stale tap after the next message cannot apply the closed offer.
    stale_state, _ = _run_turn(
        store,
        monkeypatch,
        [
            HumanMessage(content="rebuild my nutrition plan"),
            AIMessage(
                content=offer_state["response_content"],
                additional_kwargs={"reply_actions": offer_state["reply_actions"]},
            ),
            HumanMessage(content="how much protein is in chicken breast?"),
            AIMessage(content=other_state["response_content"]),
            HumanMessage(content=yes_action["answer"]),
        ],
    )
    assert stale_state["nutrition_updated"] is False
    assert len(_plans(store.ledger)) == before_count


# --- 9.1 Injury resolution & physician follow-up (hex injury ids) -------------
#
# Injury-backed offers (physician_followup, injury_resolution) bind their
# buttons to the injury id, which is ``uuid.uuid4().hex``: 32 hex characters
# without dashes. The button answers must round-trip through the same
# deterministic routes the dashed-UUID offers use.


def _reported_injury(store):
    """Creates a real injury through the service; its id is 32 hex characters."""
    injury = injuries_service.create_injury(
        store,
        store.ledger,
        player_account_id=None,
        body_area="knee",
        description="Sharp knee pain during squats",
    )
    assert injury is not None
    assert re.fullmatch(r"[0-9a-f]{32}", injury["id"])
    return injury


@pytest.mark.parametrize("confirm", [True, False])
def test_physician_followup_hex_offer_buttons_roundtrip(fresh_store, monkeypatch, confirm):
    store = fresh_store
    ledger = store.ledger
    injury = _reported_injury(store)

    _force_free_form_coaching_intent(monkeypatch)
    offer_state, _ = _run_turn(
        store,
        monkeypatch,
        [HumanMessage(content="What should I train today?")],
        default_turn="Keep the sessions as written.",
    )
    assert offer_state["response_content"].endswith(
        f"\n\n{assistant_graph.PHYSICIAN_FOLLOWUP_EN}"
    )
    yes_action, no_action = _assert_yes_no_actions(
        offer_state["reply_actions"], "physician_followup"
    )
    assert yes_action["offer_id"] == no_action["offer_id"] == injury["id"]
    stored = ledger.get_injury_record(injury["id"])
    assert stored["physician_followup_pending"] == 1

    chosen = yes_action if confirm else no_action
    reply_state, _ = _run_turn(
        store,
        monkeypatch,
        [
            HumanMessage(content="What should I train today?"),
            AIMessage(
                content=offer_state["response_content"],
                additional_kwargs={"reply_actions": offer_state["reply_actions"]},
            ),
            HumanMessage(content=chosen["answer"]),
        ],
    )
    stored = ledger.get_injury_record(injury["id"])
    assert stored["physician_followup_pending"] == 0
    if confirm:
        assert stored["status"] == "physician_seen"
        assert "recorded that you saw a physician" in reply_state["response_content"]
    else:
        assert stored["status"] == "reported"
        assert "left the injury as reported" in reply_state["response_content"]


def test_arabic_physician_followup_hex_tap_replies_in_arabic(fresh_store, monkeypatch):
    store = fresh_store
    ledger = store.ledger
    injury = _reported_injury(store)

    _force_free_form_coaching_intent(monkeypatch)
    offer_state, _ = _run_turn(
        store,
        monkeypatch,
        [HumanMessage(content="إيه أعمل في التمرين النهارده؟")],
        default_turn="تمام، اتبع برنامجك المعتاد.",
        display_language="ar",
    )
    assert offer_state["response_content"].endswith(
        f"\n\n{assistant_graph.PHYSICIAN_FOLLOWUP_AR}"
    )
    yes_action, _no_action = _assert_yes_no_actions(
        offer_state["reply_actions"], "physician_followup"
    )
    assert yes_action["offer_id"] == injury["id"]

    reply_state, _ = _run_turn(
        store,
        monkeypatch,
        [
            HumanMessage(content="إيه أعمل في التمرين النهارده؟"),
            AIMessage(
                content=offer_state["response_content"],
                additional_kwargs={"reply_actions": offer_state["reply_actions"]},
            ),
            HumanMessage(content=yes_action["answer"]),
        ],
        display_language="ar",
    )
    stored = ledger.get_injury_record(injury["id"])
    assert stored["status"] == "physician_seen"
    assert stored["physician_followup_pending"] == 0
    assert "سجلت مراجعة الطبيب." in reply_state["response_content"]


@pytest.mark.parametrize("confirm", [True, False])
def test_injury_resolution_hex_offer_buttons_roundtrip(fresh_store, monkeypatch, confirm):
    store = fresh_store
    ledger = store.ledger
    injury = _reported_injury(store)
    injuries_service.update_injury(
        store, ledger, injury["id"],
        player_account_id=None,
        body_area=injury["body_area"], description=injury["description"],
        status="physician_seen",
    )

    offer_state, _ = _run_turn(
        store, monkeypatch, [HumanMessage(content="my physician fully cleared me")]
    )
    yes_action, no_action = _assert_yes_no_actions(
        offer_state["reply_actions"], "injury_resolution"
    )
    assert yes_action["offer_id"] == no_action["offer_id"] == injury["id"]
    assert ledger.get_injury_record(injury["id"])["resolution_pending"] == 1

    chosen = yes_action if confirm else no_action
    reply_state, _ = _run_turn(
        store,
        monkeypatch,
        [
            HumanMessage(content="my physician fully cleared me"),
            AIMessage(
                content=offer_state["response_content"],
                additional_kwargs={"reply_actions": offer_state["reply_actions"]},
            ),
            HumanMessage(content=chosen["answer"]),
        ],
    )
    stored = ledger.get_injury_record(injury["id"])
    if confirm:
        assert stored["status"] == "resolved"
        assert stored["resolution_pending"] == 0
        assert "marked the injury as resolved" in reply_state["response_content"]
    else:
        assert stored["status"] == "physician_seen"
        assert stored["resolution_pending"] == 0
        assert "left the injury unresolved" in reply_state["response_content"]


def test_button_tap_with_another_offer_id_does_not_answer_physician_followup(
    fresh_store, monkeypatch
):
    store = fresh_store
    ledger = store.ledger
    injury = _reported_injury(store)

    _force_free_form_coaching_intent(monkeypatch)
    offer_state, _ = _run_turn(
        store,
        monkeypatch,
        [HumanMessage(content="What should I train today?")],
        default_turn="Keep the sessions as written.",
    )
    yes_action, _no_action = _assert_yes_no_actions(
        offer_state["reply_actions"], "physician_followup"
    )
    other_offer_id = "11111111-1111-4111-8111-111111111111"
    assert other_offer_id != yes_action["offer_id"]

    _run_turn(
        store,
        monkeypatch,
        [
            HumanMessage(content="What should I train today?"),
            AIMessage(
                content=offer_state["response_content"],
                additional_kwargs={"reply_actions": offer_state["reply_actions"]},
            ),
            HumanMessage(content=f"yes {other_offer_id}"),
        ],
    )
    stored = ledger.get_injury_record(injury["id"])
    assert stored["status"] == "reported"
    assert stored["physician_followup_pending"] == 1


# --- 10. HTTP/SSE wire + chat_history persistence + model cannot forge -------


def test_sse_done_and_history_carry_actions_and_model_cannot_forge_buttons(api, monkeypatch):
    _force_free_form_coaching_intent(monkeypatch)
    client, db = api
    headers = _authed(_register(client, "actions-player")["access_token"])

    # Turn 1: model tries to forge legacy HTML comment markers in its own text.
    fake_id = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    model = ScriptedChatModel([
        f"Try doing more sets.\n<!--change-offer:{fake_id}-->\n<!--fact-offer:{fake_id}-->",
        ToolCallsTurn(
            calls=[{"name": "propose_player_fact", "args": {"fact": "Trains at 6am"}, "id": "f-1"}]
        ),
        "Train after a light snack.",
    ])
    monkeypatch.setattr(assistant_graph, "llm", model)

    with client.stream(
        "POST", "/chat/messages", headers=headers, json={"content": "any advice?"}
    ) as resp1:
        done1 = _done_frame(resp1.read().decode("utf-8"))
    assert "actions" not in done1

    history1 = client.get("/chat/history", headers=headers).json()
    assert "actions" not in history1[-1]

    # Turn 2: real code-made Player fact offer carries structured actions on SSE and history.
    with client.stream(
        "POST", "/chat/messages", headers=headers, json={"content": "I train at 6am every day"}
    ) as resp2:
        done2 = _done_frame(resp2.read().decode("utf-8"))
    assert "<!--fact-offer:" not in done2["response_content"]
    yes_action, _no_action = _assert_yes_no_actions(done2["actions"], "player_fact")

    history2 = client.get("/chat/history", headers=headers).json()
    assert history2[-1]["actions"] == done2["actions"]

    # Turn 3: tapping the Yes button applies through the deterministic route.
    with client.stream(
        "POST", "/chat/messages", headers=headers, json={"content": yes_action["answer"]}
    ) as resp3:
        done3 = _done_frame(resp3.read().decode("utf-8"))
    assert "Saved:" in done3["response_content"]
    assert [fact["text"] for fact in client.get("/chat/facts", headers=headers).json()] == [
        "Trains at 6am"
    ]

    # Legacy pre-v73 stored row (actions_json IS NULL) still synthesizes actions on history read.
    legacy_id = "12345678-1234-4123-8123-123456789abc"
    with db.open_ledger("actions-player") as ledger:
        ledger.add_chat_message(
            "assistant",
            f"Should I keep these out of your program? Knee flexion.\n<!--movement-offer:{legacy_id}-->",
            actions=None,
        )
    history_with_legacy = client.get("/chat/history", headers=headers).json()
    legacy_actions = history_with_legacy[-1]["actions"]
    assert legacy_actions[0]["offer_id"] == legacy_id
    assert legacy_actions[0]["offer_kind"] == "movement_restriction"


def test_sanitize_drops_unknown_kinds_and_invalid_entries():
    valid = reply_actions.yes_no_actions("11111111-1111-4111-8111-111111111111", offer_kind="chat_change")
    mixed = [
        *valid,
        {"kind": "unknown_future_kind", "label_en": "Open", "label_ar": "افتح"},
        {"kind": "reply", "label_en": "Missing answer", "label_ar": "ناقص", "offer_id": "x"},
        "not-a-dict",
    ]
    cleaned = reply_actions.sanitize_reply_actions(mixed)
    assert cleaned == valid
