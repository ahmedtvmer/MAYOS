"""Everyday goal statements, wishes, unclear goals, and photo turns (#1106)."""

from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from agent import assistant_graph
from agent.ProgramState import (
    PersistedProgramDaySchema,
    PersistedProgramExerciseSchema,
    PersistedProgramSchema,
)
from service.chat import build_turn_state
from tests.fakes.chat_model import ScriptedChatModel

ACCOUNT_ID = "00000000-0000-4000-8000-000000000001"
PNG = "iVBORw0KGgo="
PHOTO = {"images": [{"media_type": "image/png", "data": PNG}]}
PHOTO_REPLY = "Good depth on that squat."

GOAL_LABELS = {
    "lose_fat": ("Lose fat", "خسارة دهون"),
    "build_muscle": ("Build muscle", "بناء عضل"),
    "stay_fit": ("Stay fit and healthy", "لياقة وصحة"),
}


@pytest.fixture(autouse=True)
def _fresh_request_limit():
    # One account asks for many rebuilds here; the per-minute limit is not under test.
    from service.model_limits import reset_model_limits

    reset_model_limits()
    yield
    reset_model_limits()


@pytest.fixture
def player(fresh_store, monkeypatch):
    ledger = fresh_store.ledger
    rows = fresh_store.catalog_conn.execute(
        "SELECT id, name FROM exercises ORDER BY id LIMIT 2"
    ).fetchall()
    days = [
        PersistedProgramDaySchema(
            day_name=f"Leg {name}",
            day_order=order,
            exercises=[
                PersistedProgramExerciseSchema(
                    exercise_id=str(row[0]),
                    exercise_name=str(row[1]),
                    target_sets=3,
                    target_reps_min=8,
                    target_reps_max=12,
                )
            ],
        )
        for order, (name, row) in enumerate(zip("AB", rows), 1)
    ]
    ledger.save_training_program(
        PersistedProgramSchema(
            program_name="Plan", split_type="Lower", weekly_frequency=2, days=days
        ).model_dump()
    )
    ledger.upsert_player_profile(
        {
            "gender": "male",
            "age": 30,
            "height_cm": 175,
            "weight_kg": 80,
            "equipment_access": "Commercial gym",
            "injuries_or_limitations": "None",
            "weekly_frequency": 4,
            "training_age_years": 3,
            "rep_preference": "balanced",
            "current_goal": "stay_fit",
        }
    )
    monkeypatch.setattr(
        "service.profile.generate_program_draft_pipeline",
        lambda *_args, **_kwargs: (None, None),
    )
    return fresh_store


def _stub_model(monkeypatch, reply: str = PHOTO_REPLY):
    model = ScriptedChatModel([reply, reply])
    monkeypatch.setattr(assistant_graph, "llm", model)
    monkeypatch.setattr(
        assistant_graph,
        "_classify_intent_with_llm",
        lambda _query, *_context: assistant_graph.IntentClassification(intent="coaching_qa"),
    )
    monkeypatch.setattr(
        assistant_graph,
        "_classify_arabic_intent",
        lambda _query, _config, *_context: {"intent": "coaching_qa", "intent_metadata": {}},
    )
    return model


def _turn(store, messages, display_language=None, **extra):
    state = build_turn_state("player", messages, player_account_id=ACCOUNT_ID, **extra)
    if display_language is not None:
        state["display_language"] = display_language
    streamed = "".join(
        assistant_graph.stream_assistant_turn(state, ledger=store.ledger, store=store)
    )
    return state, streamed


CLEAR_STATEMENTS = [
    ("هدفي اخسر دهون", "lose_fat", "ar"),
    ("هدفي هو أخسر دهون", "lose_fat", "ar"),
    ("هدفي تنشيف", "lose_fat", "ar"),
    ("هدفي انشف", "lose_fat", "ar"),
    ("هدفي أخس", "lose_fat", "ar"),
    ("هدفي اضخم", "build_muscle", "ar"),
    ("هدفي ابني عضل", "build_muscle", "ar"),
    ("هدفي لياقة وصحة", "stay_fit", "ar"),
    ("my goal is to lose fat", "lose_fat", "en"),
    ("my goal is to loose fat", "lose_fat", "en"),
    ("goal: lose fat", "lose_fat", "en"),
    ("goal: build muscle", "build_muscle", "en"),
    ("my goal is stay fit and healthy", "stay_fit", "en"),
]


@pytest.mark.parametrize("with_photo", [False, True])
@pytest.mark.parametrize(("query", "expected_goal", "lang"), CLEAR_STATEMENTS)
def test_clear_goal_statements_save_and_confirm_with_and_without_photo(
    player, monkeypatch, query, expected_goal, lang, with_photo
):
    # Start from a different goal so every test proves a real write.
    initial_goal = "build_muscle" if expected_goal == "stay_fit" else "stay_fit"
    player.ledger.upsert_player_profile({"current_goal": initial_goal})
    _stub_model(monkeypatch)

    extra = {"turn_images": PHOTO} if with_photo else {}
    state, streamed = _turn(player, [HumanMessage(content=query)], display_language=lang, **extra)

    stored = player.ledger.get_player_profile()["current_goal"]
    assert stored == expected_goal
    expected_label = GOAL_LABELS[stored][0 if lang == "en" else 1]
    assert expected_label in state["response_content"]
    assert streamed.strip() == state["response_content"].strip()
    if with_photo:
        assert state["response_content"].endswith(PHOTO_REPLY)


WISHES = [
    ("عايز أخس", "lose_fat", "ar", "أيوه"),
    ("عايز انشف", "lose_fat", "ar", "أيوه"),
    ("نفسي أبني عضل", "build_muscle", "ar", "أيوه"),
    ("عايز اضخم", "build_muscle", "ar", "أيوه"),
    ("عايز ابني عضل", "build_muscle", "ar", "أيوه"),
    ("I want to cut", "lose_fat", "en", "yes"),
    ("I want to loose fat", "lose_fat", "en", "yes"),
    ("I want to stay fit", "stay_fit", "en", "yes"),
]


@pytest.mark.parametrize("with_photo", [False, True])
@pytest.mark.parametrize(("query", "expected_goal", "lang", "yes_text"), WISHES)
def test_wishes_ask_with_yes_no_buttons_and_save_only_after_yes(
    player, monkeypatch, query, expected_goal, lang, yes_text, with_photo
):
    initial_goal = "build_muscle" if expected_goal == "stay_fit" else "stay_fit"
    player.ledger.upsert_player_profile({"current_goal": initial_goal})
    _stub_model(monkeypatch)

    extra = {"turn_images": PHOTO} if with_photo else {}
    asked, _ = _turn(player, [HumanMessage(content=query)], display_language=lang, **extra)

    # Wish must not save before yes.
    assert player.ledger.get_player_profile()["current_goal"] == initial_goal
    actions = asked.get("reply_actions") or []
    assert len(actions) == 2
    assert {action.get("offer_kind") for action in actions} == {"goal_change"}
    if with_photo:
        assert asked["response_content"].endswith(PHOTO_REPLY)

    # Confirm via button tap (without photo) or typed yes (with photo).
    follow_msg = yes_text if with_photo else actions[0]["answer"]
    confirmed, _ = _turn(
        player,
        [
            HumanMessage(content=query),
            AIMessage(content=asked["response_content"], additional_kwargs={"reply_actions": actions}),
            HumanMessage(content=follow_msg),
        ],
        display_language=lang,
    )
    stored = player.ledger.get_player_profile()["current_goal"]
    assert stored == expected_goal
    expected_label = GOAL_LABELS[stored][0 if lang == "en" else 1]
    assert expected_label in confirmed["response_content"]


def test_wish_declined_with_no_button_leaves_goal_unchanged(player, monkeypatch):
    player.ledger.upsert_player_profile({"current_goal": "build_muscle"})
    _stub_model(monkeypatch)

    asked, _ = _turn(player, [HumanMessage(content="I want to cut")], display_language="en")
    actions = asked["reply_actions"]
    declined, _ = _turn(
        player,
        [
            HumanMessage(content="I want to cut"),
            AIMessage(content=asked["response_content"], additional_kwargs={"reply_actions": actions}),
            HumanMessage(content=actions[1]["answer"]),
        ],
        display_language="en",
    )
    assert player.ledger.get_player_profile()["current_goal"] == "build_muscle"
    assert "unchanged" in declined["response_content"]


@pytest.mark.parametrize("with_photo", [False, True])
@pytest.mark.parametrize(
    ("query", "lang", "pick_index", "expected_goal"),
    [
        ("my goal is to get faster", "en", 0, "lose_fat"),
        ("هدفي أبقى أسرع", "ar", 1, "build_muscle"),
    ],
)
def test_unclear_goal_statement_asks_three_buttons_and_saves_chosen(
    player, monkeypatch, query, lang, pick_index, expected_goal, with_photo
):
    player.ledger.upsert_player_profile({"current_goal": "stay_fit"})
    _stub_model(monkeypatch)

    extra = {"turn_images": PHOTO} if with_photo else {}
    asked, _ = _turn(player, [HumanMessage(content=query)], display_language=lang, **extra)

    assert player.ledger.get_player_profile()["current_goal"] == "stay_fit"
    actions = asked.get("reply_actions") or []
    assert len(actions) == 3
    assert [action["label_en"] for action in actions] == [
        "Lose fat",
        "Build muscle",
        "Stay fit and healthy",
    ]
    assert [action["label_ar"] for action in actions] == [
        "خسارة دهون",
        "بناء عضل",
        "لياقة وصحة",
    ]
    assert {action["offer_kind"] for action in actions} == {"goal_choice"}
    if with_photo:
        assert asked["response_content"].endswith(PHOTO_REPLY)

    picked = actions[pick_index]["answer"]
    saved_turn, _ = _turn(
        player,
        [
            HumanMessage(content=query),
            AIMessage(content=asked["response_content"], additional_kwargs={"reply_actions": actions}),
            HumanMessage(content=picked),
        ],
        display_language=lang,
    )
    stored = player.ledger.get_player_profile()["current_goal"]
    assert stored == expected_goal
    expected_label = GOAL_LABELS[stored][0 if lang == "en" else 1]
    assert expected_label in saved_turn["response_content"]


def test_franco_goal_respects_franco_setting(player, monkeypatch):
    _stub_model(monkeypatch)
    player.ledger.upsert_player_profile({"current_goal": "stay_fit"})

    # Default (off): Franco is refused, goal unchanged.
    monkeypatch.delenv("FRANCO_UNDERSTANDING_ENABLED", raising=False)
    refused, _ = _turn(player, [HumanMessage(content="hadafi a5sar dohon")], display_language="en")
    assert refused["intent"] == "clinical_intercept"
    assert player.ledger.get_player_profile()["current_goal"] == "stay_fit"

    # Enabled: clear Franco statement saves; Franco wish asks first.
    monkeypatch.setenv("FRANCO_UNDERSTANDING_ENABLED", "1")
    saved, _ = _turn(player, [HumanMessage(content="hadafi a5sar dohon")], display_language="ar")
    assert player.ledger.get_player_profile()["current_goal"] == "lose_fat"
    assert "خسارة دهون" in saved["response_content"]

    asked, _ = _turn(player, [HumanMessage(content="3ayez ada5am")], display_language="ar")
    assert player.ledger.get_player_profile()["current_goal"] == "lose_fat"
    assert len(asked.get("reply_actions") or []) == 2


# A code whose first group reads like a Franco word: one digit, then letters.
FRANCO_LOOKING_CODE = "3abcdefa-1111-4111-8111-111111111111"


def test_goal_button_works_when_its_code_looks_like_franco(player, monkeypatch):
    player.ledger.upsert_player_profile({"current_goal": "stay_fit"})
    _stub_model(monkeypatch)
    query = "هدفي أبقى أسرع"
    with monkeypatch.context() as patch:
        patch.setattr("database.ledger.chat.uuid.uuid4", lambda: FRANCO_LOOKING_CODE)
        asked, _ = _turn(player, [HumanMessage(content=query)], display_language="ar")
    actions = asked["reply_actions"]
    assert actions[1]["answer"].endswith(FRANCO_LOOKING_CODE)

    _turn(player, [
        HumanMessage(content=query),
        AIMessage(content=asked["response_content"], additional_kwargs={"reply_actions": actions}),
        HumanMessage(content=actions[1]["answer"]),
    ], display_language="ar")
    assert player.ledger.get_player_profile()["current_goal"] == "build_muscle"


@pytest.mark.parametrize("answer", ["goal build_muscle", "clearance_choice 12", "yes"])
def test_button_codes_are_never_screened_as_words(answer):
    assert assistant_graph.is_franco_arabic(FRANCO_LOOKING_CODE)
    assert assistant_graph._clinical_turn_metadata(f"{answer} {FRANCO_LOOKING_CODE}") is None


@pytest.mark.parametrize("words", ["I tore my rotator cuff", "ana 3ayez akol"])
def test_words_next_to_a_button_code_are_still_screened(words):
    typed = f"{words} {FRANCO_LOOKING_CODE}"
    screened = assistant_graph._clinical_turn_metadata(typed)
    assert screened is not None
    assert screened["raw_query"] == typed


IGNORED_MESSAGES = [
    # Questions
    "هدفي ينفع يكون تنشيف؟",
    "is cutting a good goal?",
    "should my goal be lose fat?",
    "هدفي إيه دلوقتي؟",
    "what is my goal?",
    "ينفع أبني عضل وأخس دهون؟",
    "هدفي من البروتين كام؟",
    # Negations
    "مش عايز أخس",
    "مش عايز أضخم",
    "I don't want to cut",
    "I do not want to lose weight",
    "my goal is not to lose fat",
    "بلاش تنشيف دلوقتي",
    # Lifts, exercises, training parameters
    "عايز أزود وزن البنش",
    "عايز أزود حجم التمرين",
    "I want to cut my rest time",
    "I want to cut my sets",
    "my goal is a 100kg bench press",
    "هدفي أرفع 120 كيلو سكوات",
    # Food / meal / macro talk
    "عايز وجبة تنشيف",
    "I want a cutting meal",
    "I want to cut carbs",
    "عايز أزود البروتين بعد التمرين",
    # Program / split talk
    "عايز برنامج تنشيف",
    "I want a cutting program",
    "عايز أزود أيام التمرين لأربعة",
    # Goal words inside another request
    "I want to see my health data",
    "I need to check my size chart",
    "I want to know what maintenance means",
    "عايز أكبر الخط في التطبيق",
    "عايز أعرف يعني إيه تضخيم",
]


@pytest.mark.parametrize("message", IGNORED_MESSAGES)
def test_questions_negations_and_domain_talk_do_not_change_goal(player, monkeypatch, message):
    assert len(IGNORED_MESSAGES) >= 20
    player.ledger.upsert_player_profile({"current_goal": "stay_fit"})
    _stub_model(monkeypatch)

    state = build_turn_state("player", [HumanMessage(content=message)], player_account_id=ACCOUNT_ID)
    route = assistant_graph.router_node(
        state, {"configurable": {"ledger": player.ledger, "store": player}}
    )
    assert route["intent"] != "telemetry_intercept", (message, route)
    assert player.ledger.get_player_profile()["current_goal"] == "stay_fit"
    assert player.ledger.get_pending_goal_weak_point_suggestion() is None


def test_injury_food_and_program_routes_keep_priority_over_goal(player):
    player.ledger.upsert_player_profile({"current_goal": "stay_fit"})

    injury_state = build_turn_state(
        "player", [HumanMessage(content="ركبتي بتوجعني وعايز أخس")], player_account_id=ACCOUNT_ID
    )
    injury_route = assistant_graph.router_node(
        injury_state, {"configurable": {"ledger": player.ledger, "store": player}}
    )
    assert injury_route["intent"] == "clinical_intercept"
    assert player.ledger.get_player_profile()["current_goal"] == "stay_fit"

    food_state = build_turn_state(
        "player", [HumanMessage(content="make my food cheaper to lose fat")], player_account_id=ACCOUNT_ID
    )
    food_route = assistant_graph.router_node(
        food_state, {"configurable": {"ledger": player.ledger, "store": player}}
    )
    assert food_route["intent"] == "nutrition_budget"
    assert player.ledger.get_player_profile()["current_goal"] == "stay_fit"

    program_state = build_turn_state(
        "player", [HumanMessage(content="عايز أزود أيام التمرين لأربعة")], player_account_id=ACCOUNT_ID
    )
    program_route = assistant_graph.router_node(
        program_state, {"configurable": {"ledger": player.ledger, "store": player}}
    )
    assert program_route["intent"] in {"program_edit", "program_mutation"}
    assert player.ledger.get_player_profile()["current_goal"] == "stay_fit"


@pytest.mark.parametrize(("query", "lang", "expected_fragment"), [
    ("my goal is to lose fat", "en", "couldn't save"),
    ("هدفي اخسر دهون", "ar", "مقدرتش أحفظ"),
])
def test_save_failure_is_reported_honestly(player, monkeypatch, query, lang, expected_fragment):
    player.ledger.upsert_player_profile({"current_goal": "stay_fit"})
    monkeypatch.setattr(
        "service.profile.update_profile",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("db locked")),
    )

    state, _ = _turn(player, [HumanMessage(content=query)], display_language=lang)
    assert player.ledger.get_player_profile()["current_goal"] == "stay_fit"
    assert expected_fragment in state["response_content"]
    assert "Lose fat" not in state["response_content"]
    assert "خسارة دهون" not in state["response_content"]


@pytest.mark.parametrize(("outcome", "lang", "fragment", "refreshes"), [
    ("program_rebuilt", "en", "I also rebuilt your Training program", True),
    ("program_rebuilt", "ar", "عملت برنامج التمرين من جديد", True),
    ("program_blocked", "en", "Your coach manages your Training program", False),
    ("program_blocked", "ar", "برنامج التمرين مع مدربك", False),
    (None, "en", None, False),
])
def test_a_saved_goal_says_what_happened_to_the_program(
    player, monkeypatch, outcome, lang, fragment, refreshes
):
    from service import profile as profile_service

    save = profile_service.update_profile
    gates = []

    def saved_with_outcome(*args, **kwargs):
        gates.append(kwargs.get("inference_gate_held"))
        result = save(*args, **kwargs)
        return {**result, outcome: True} if outcome else result

    monkeypatch.setattr("service.profile.update_profile", saved_with_outcome)
    _stub_model(monkeypatch)
    query = "my goal is to lose fat" if lang == "en" else "هدفي اخسر دهون"
    state, _ = _turn(player, [HumanMessage(content=query)], display_language=lang)

    assert player.ledger.get_player_profile()["current_goal"] == "lose_fat"
    assert gates == [True]  # the chat turn already holds the slot
    assert bool(state["program_updated"]) is refreshes
    if fragment is None:
        assert "program" not in state["response_content"].lower()
    else:
        assert fragment in state["response_content"]
