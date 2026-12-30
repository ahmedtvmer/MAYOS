"""Issue #1012: 'Should I add this food?': the concrete step and any limit.

Covers:
1. Prompt rule (short yes/no + one reason tied to targets, concrete step via
   Swap on that part in the meal table or "make it cheaper"/«خليها أرخص», and
   stating plan food limits from the card/Nutrition tool without guessing) plus
   prompt-ceiling compliance.
2. Player card and get_player_nutrition tool deriving limited foods and caps
   strictly from core/meal_limits.py without duplicated lists.
3. Routing (router_node + context_router + Franco reply language) across short,
   typo'd, English, Arabic, and Franco phrasings, plus negatives.
4. Review fixes: the ledger Food-name read method (no service-layer .conn) and
   polite program requests (can/could/may/would) still reaching program_edit.
"""

from datetime import date
from pathlib import Path
import json

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from agent import assistant_graph, context_router, player_tools
from agent.player_card import build_player_card
from agent.player_prompt import (
    HOSTED_PROMPT_REAL_TOKEN_SAFETY_CEILING,
    STATIC_SYSTEM_CORE,
    build_player_chat_prompt,
    prompt_token_count,
)
from agent.ProgramState import GeneratedProgramSchema, ProgramDaySchema, ProgramExerciseSchema
from core import meal_limits
from service import nutrition, nutrition_assistant_meals
from tests.fakes.chat_model import ScriptedChatModel

TODAY = date(2026, 12, 8)
PROFILE = {
    "age": 30,
    "height_cm": 178.0,
    "weight_kg": 80.0,
    "gender": "male",
    "weekly_frequency": 3,
    "current_goal": "Build muscle",
    "equipment_access": "Commercial gym",
}
NUTRITION_SETUP = {
    "sex": "male",
    "daily_activity": "mostly_sitting",
    "screening": {
        "pregnant_or_breastfeeding": False,
        "medical_condition": False,
        "eating_disorder": False,
    },
}


def _seed_player_nutrition(store) -> None:
    store.ledger.upsert_player_profile(PROFILE)
    plan = nutrition.setup(store.ledger, NUTRITION_SETUP, TODAY)
    assert plan["state"] == "ready"


def _library_exercise(store, exercise_id, *, target_sets):
    """A real Exercise library row by id, named by its display name."""
    entry = store.get_exercise_library_entry(exercise_id)
    assert entry is not None, f"Exercise {exercise_id} is missing from the exercise library"
    return ProgramExerciseSchema(
        exercise_id=str(entry["id"]),
        exercise_name=entry["name"],
        target_sets=target_sets,
        target_reps_min=6,
        target_reps_max=8,
    )


def _seed_program(store) -> None:
    """Upper/Lower program from real library rows.

    Generated training days need at least three exercises
    (``GeneratedProgramSchema.validate_minimum_exercises``), so each day
    carries three: bench stays on Upper and squats on Lower, matching the
    wording the tests route on. No Lateral/Calf Raise or arm exercise, so the
    test messages ("lateral raises", "calves"/«سمانة», "biceps"/«الباي») keep
    meaning what they say.
    """
    program = GeneratedProgramSchema(
        program_name="Upper Lower",
        split_type="Upper/Lower",
        weekly_frequency=2,
        days=[
            ProgramDaySchema(
                day_name="Upper",
                day_order=1,
                exercises=[
                    _library_exercise(store, "25", target_sets=3),   # Bench Press (Barbell)
                    _library_exercise(store, "47", target_sets=3),   # Incline Bench Press (Barbell)
                    _library_exercise(store, "587", target_sets=3),  # Shoulder Press (Plate-Loaded)
                    _library_exercise(store, "150", target_sets=3),  # Lat Pulldown (Cable)
                ],
            ),
            ProgramDaySchema(
                day_name="Lower",
                day_order=2,
                exercises=[
                    _library_exercise(store, "43", target_sets=4),   # Back Squat (Barbell)
                    _library_exercise(store, "116", target_sets=3),  # Stiff-Leg Deadlift (Barbell)
                    _library_exercise(store, "585", target_sets=3),  # Leg Extension (Machine)
                ],
            ),
        ],
    )
    store.ledger.save_training_program(program.model_dump())


def _turn_state(messages):
    return {
        "messages": list(messages),
        "trainee_id": "issue-1012",
        "player_account_id": None,
        "coach_tone": "Direct",
        "custom_instructions": "",
        "telemetry_context": "",
        "intent": None,
        "intent_metadata": {},
        "program_updated": False,
        "response_content": None,
    }


def _nutrition_tool(ledger):
    tools, _definitions = player_tools.build_player_read_tools(ledger)
    return next(tool for tool in tools if tool.name == "get_player_nutrition")


# --- 1. Prompt rule & ceiling -------------------------------------------------


def test_prompt_rule_covers_yes_no_concrete_step_and_food_limits():
    core = STATIC_SYSTEM_CORE
    assert "When asked whether to add a food to the Nutrition plan" in core
    assert "short yes or no with one reason tied to their targets" in core
    assert "tap Swap on that part in the meal table (Nutrition)" in core
    assert '"make it cheaper"' in core
    assert "«خليها أرخص»" in core
    assert "plan food limit from the card or Nutrition tool" in core
    assert "never guess limits" in core

    nutrition_def = next(
        entry for entry in player_tools.PLAYER_READ_TOOL_REGISTRY
        if entry.name == "get_player_nutrition"
    )
    assert "food_limits" in nutrition_def.description


def test_prompt_with_card_and_ten_arabic_messages_stays_within_ceiling(fresh_store):
    _seed_player_nutrition(fresh_store)
    card = build_player_card(fresh_store.ledger, fresh_store, today=TODAY).render()
    messages = []
    for index in range(8):
        messages.append(HumanMessage(content=f"سؤال رقم {index} عن الأكل والتمرين"))
        messages.append(AIMessage(content="رد قصير ومفيد " * 40))
    messages.append(HumanMessage(content="تنصحني ادخلها ف جدولي؟"))

    prompt = build_player_chat_prompt({"messages": messages, "player_card": card})

    assert "- plan food limits:" in prompt[0].content
    assert prompt[-1].content == "تنصحني ادخلها ف جدولي؟"
    assert len(prompt) - 1 == 10
    assert prompt_token_count(prompt) <= HOSTED_PROMPT_REAL_TOKEN_SAFETY_CEILING


def test_franco_add_food_prompt_asks_for_an_arabic_script_reply(fresh_store):
    _seed_player_nutrition(fresh_store)
    card = build_player_card(fresh_store.ledger, fresh_store, today=TODAY).render()

    prompt = build_player_chat_prompt(
        {"messages": [HumanMessage(content="tnsa7ny ad5lha f gdwly")], "player_card": card},
        prompt_budget=lambda: 100_000,
    )
    system = prompt[0].content

    assert "Reply language for this turn: Egyptian Arabic in Arabic script" in system
    assert "When asked whether to add a food to the Nutrition plan" in system
    assert "- plan food limits:" in system


# --- 2. Player card & tool derive food limits from core/meal_limits.py --------


def test_player_card_lists_plan_food_limits_from_core_meal_limits(fresh_store):
    _seed_player_nutrition(fresh_store)

    card = build_player_card(fresh_store.ledger, fresh_store, today=TODAY)

    assert "- plan food limits:" in card.nutrition
    assert "Beef liver / كبدة بقري" in card.nutrition
    assert "Chicken liver / كبدة دجاج" in card.nutrition
    assert "Chicken gizzards / قوانص فراخ" in card.nutrition
    assert f"at most {meal_limits.MAX_ORGAN_MEAT_MEALS_PER_DAY} meal a day" in card.nutrition
    assert f"at most {meal_limits.MAX_LIVER_DAYS_PER_WEEK} days a week" in card.nutrition


def test_nutrition_tool_returns_food_limits_on_read_only_connection(fresh_store, monkeypatch):
    _seed_player_nutrition(fresh_store)
    monkeypatch.setattr(player_tools, "player_local_date", lambda *_args: TODAY)
    ledger = fresh_store.ledger
    ledger.conn.execute("PRAGMA query_only=ON")

    raw = _nutrition_tool(ledger).invoke({})
    result = json.loads(raw)

    assert len(raw.encode("utf-8")) <= player_tools.MAX_TOOL_RESULT_BYTES
    assert result["status"] == "ok"
    by_group = {rule["group"]: rule for rule in result["food_limits"]}
    assert by_group["organ_meat"]["max_meals_per_day"] == meal_limits.MAX_ORGAN_MEAT_MEALS_PER_DAY
    assert {food["name"] for food in by_group["organ_meat"]["foods"]} == {
        "Beef liver", "Chicken gizzards", "Chicken liver",
    }
    assert {food["arabic_name"] for food in by_group["organ_meat"]["foods"]} == {
        "كبدة بقري", "قوانص فراخ", "كبدة دجاج",
    }
    assert by_group["liver"]["max_days_per_week"] == meal_limits.MAX_LIVER_DAYS_PER_WEEK
    assert {food["name"] for food in by_group["liver"]["foods"]} == {
        "Beef liver", "Chicken liver",
    }


def test_player_card_and_nutrition_tool_derive_limits_dynamically_from_meal_limits(
    fresh_store, monkeypatch
):
    _seed_player_nutrition(fresh_store)
    monkeypatch.setattr(player_tools, "player_local_date", lambda *_args: TODAY)
    with fresh_store.catalog_locked() as conn:
        conn.execute(
            "INSERT INTO foods (id, name, source_name, arabic_name, nutrients_json, "
            "portions_json, aliases_en_json, aliases_ar_json, staple_roles_json, hidden, reviewed) "
            "VALUES (?, ?, ?, ?, '{}', '[]', '[]', '[]', '[]', 0, 1)",
            ("test-organ-1", "Lamb kidneys", "Lamb kidneys", "كلاوي ضاني"),
        )
        conn.commit()
    monkeypatch.setattr(meal_limits, "LIVER_IDS", frozenset({"2706154"}))
    monkeypatch.setattr(meal_limits, "ORGAN_MEAT_IDS", frozenset({"2706154", "test-organ-1"}))
    monkeypatch.setattr(meal_limits, "MAX_ORGAN_MEAT_MEALS_PER_DAY", 2)
    monkeypatch.setattr(meal_limits, "MAX_LIVER_DAYS_PER_WEEK", 3)

    card = build_player_card(fresh_store.ledger, fresh_store, today=TODAY)
    result = json.loads(_nutrition_tool(fresh_store.ledger).invoke({}))

    assert "Lamb kidneys / كلاوي ضاني" in card.nutrition
    assert "Beef liver" not in card.nutrition
    assert "at most 2 meals a day" in card.nutrition
    assert "at most 3 days a week" in card.nutrition

    by_group = {rule["group"]: rule for rule in result["food_limits"]}
    assert by_group["organ_meat"]["max_meals_per_day"] == 2
    assert {food["name"] for food in by_group["organ_meat"]["foods"]} == {
        "Chicken liver", "Lamb kidneys",
    }
    assert by_group["liver"]["max_days_per_week"] == 3
    assert [food["name"] for food in by_group["liver"]["foods"]] == ["Chicken liver"]


def test_player_card_withholds_plan_food_limits_for_under_18_and_blocked(fresh_store):
    fresh_store.ledger.upsert_player_profile({**PROFILE, "age": 16})
    under_18_card = build_player_card(fresh_store.ledger, fresh_store, today=TODAY)
    assert "under 18" in under_18_card.nutrition
    assert "plan food limits" not in under_18_card.nutrition

    fresh_store.ledger.upsert_player_profile({**PROFILE, "age": 30})
    nutrition.setup(
        fresh_store.ledger,
        {**NUTRITION_SETUP, "screening": {**NUTRITION_SETUP["screening"], "eating_disorder": True}},
        TODAY,
    )
    blocked_card = build_player_card(fresh_store.ledger, fresh_store, today=TODAY)
    assert "health screening" in blocked_card.nutrition
    assert "plan food limits" not in blocked_card.nutrition


# --- 3. Routing with short, typo'd, EN, AR, and Franco wording ----------------


ADD_FOOD_TO_PLAN_CASES = [
    ("ar-short-typo", "تنصحني ادخلها ف جدولي؟"),
    ("ar-liver-short", "ادخل الكبدة ف خطتي؟"),
    ("ar-no-qmark", "ادخل القوانص ف جدولي"),
    ("ar-put-short", "ينفع احط قوانص ف جدولي"),
    ("ar-plan-typo", "تفتكر ادخل كبدة ف الخطه؟"),
    ("ar-attached-prefix", "اضيف الكبدة لخطتي؟"),
    ("franco-short-typo", "tnsa7ny ad5lha f gdwly"),
    ("franco-liver-short", "ad5l el kebda f 5otty?"),
    ("franco-may-i", "yenfa3 ad5lha f khotty"),
    ("franco-put", "a7ot el kebda f gdwly?"),
    ("en-short-typo", "shld i add gizzards to my plan?"),
    ("en-full", "should I add chicken liver to my meal plan?"),
    ("en-terse", "add gizzards to my plan?"),
]


@pytest.mark.parametrize(("case_id", "message"), ADD_FOOD_TO_PLAN_CASES, ids=[c[0] for c in ADD_FOOD_TO_PLAN_CASES])
def test_add_food_questions_route_to_coaching_qa_and_preload_nutrition(
    fresh_store, monkeypatch, case_id, message
):
    monkeypatch.setenv("FRANCO_UNDERSTANDING_ENABLED", "1")
    monkeypatch.setattr(player_tools, "player_local_date", lambda *_args: TODAY)
    _seed_player_nutrition(fresh_store)
    _seed_program(fresh_store)
    # No scripted turns and no default_turn: proves router_node never calls a classifier LLM.
    monkeypatch.setattr(assistant_graph, "llm", ScriptedChatModel([]))

    config = {"configurable": {"ledger": fresh_store.ledger, "store": fresh_store}}
    route = assistant_graph.router_node(_turn_state([HumanMessage(content=message)]), config)
    assert route["intent"] == "coaching_qa", (case_id, message, route)

    tools, definitions = player_tools.build_player_read_tools(fresh_store.ledger, fresh_store)
    routed = context_router.route_player_context(
        [HumanMessage(content=message)],
        fresh_store.ledger,
        fresh_store,
        {"tools": tools, "definitions": definitions, "language": "ar" if not message.isascii() else "en"},
    )
    calls = [call for msg in routed.messages for call in getattr(msg, "tool_calls", [])]
    assert [(call["name"], call["args"]) for call in calls] == [("get_player_nutrition", {})]
    tool_msg = next(msg for msg in routed.messages if isinstance(msg, ToolMessage))
    payload = json.loads(tool_msg.content)
    assert payload["status"] == "ok"
    assert payload["food_limits"]


@pytest.mark.parametrize(
    ("message", "classifier_turns"),
    [
        ("shld i add gizzards to my program?", []),
        ("تنصحني اضيف الكبدة في البرنامج؟", [{"intent": "program_change"}]),
        ("ينفع احط القوانص في يومي؟", [{"intent": "program_change"}]),
    ],
)
def test_advice_questions_naming_program_or_day_do_not_hijack_to_program_edit(
    fresh_store, monkeypatch, message, classifier_turns
):
    _seed_program(fresh_store)
    monkeypatch.setattr(assistant_graph, "llm", ScriptedChatModel(list(classifier_turns)))
    config = {"configurable": {"ledger": fresh_store.ledger, "store": fresh_store}}

    route = assistant_graph.router_node(_turn_state([HumanMessage(content=message)]), config)

    assert route["intent"] == "coaching_qa"


def test_pronoun_add_question_follows_conversation_topic(fresh_store, monkeypatch):
    monkeypatch.setattr(player_tools, "player_local_date", lambda *_args: TODAY)
    _seed_player_nutrition(fresh_store)
    _seed_program(fresh_store)
    tools, definitions = player_tools.build_player_read_tools(fresh_store.ledger, fresh_store)
    tool_ctx = {"tools": tools, "definitions": definitions, "language": "ar"}

    food_thread = [
        HumanMessage(content="كام سعر كيلو القوانص؟"),
        AIMessage(content="القوانص حوالي 65 جنيه للكيلو."),
        HumanMessage(content="تنصحني ادخلها ف جدولي؟"),
    ]
    routed_food = context_router.route_player_context(
        food_thread, fresh_store.ledger, fresh_store, tool_ctx
    )
    food_calls = [call["name"] for msg in routed_food.messages for call in getattr(msg, "tool_calls", [])]
    assert food_calls == ["get_player_nutrition"]

    exercise_thread = [
        HumanMessage(content="إيه رأيك في البنش برس؟"),
        AIMessage(content="تمرين ممتاز للصدر."),
        HumanMessage(content="تنصحني ادخلها ف جدولي؟"),
    ]
    routed_exercise = context_router.route_player_context(
        exercise_thread, fresh_store.ledger, fresh_store, tool_ctx
    )
    exercise_calls = [call["name"] for msg in routed_exercise.messages for call in getattr(msg, "tool_calls", [])]
    assert "get_player_nutrition" not in exercise_calls

    en_exercise_thread = [
        HumanMessage(content="What do you think of Bench Press?"),
        AIMessage(content="Great compound chest press."),
        HumanMessage(content="shld i add it to my plan?"),
    ]
    routed_en_exercise = context_router.route_player_context(
        en_exercise_thread, fresh_store.ledger, fresh_store, {**tool_ctx, "language": "en"}
    )
    en_calls = [call["name"] for msg in routed_en_exercise.messages for call in getattr(msg, "tool_calls", [])]
    assert "get_player_nutrition" not in en_calls


@pytest.mark.parametrize(
    "message",
    [
        "shld i add squats to my plan?",
        "تنصحني ادخل البنش ف جدولي؟",
        "should I add biceps to my plan?",
        "تنصحني ادخل الباي ف جدولي؟",
        "Don't read my nutrition plan; should I add liver to my plan?",
        "How many entries can I add to my food log?",
        "إزاي أضيف وجبة في سجل أكلي؟",
        "If I ate 2 eggs, would I hit my protein target?",
    ],
)
def test_non_food_and_declined_questions_stay_off_add_food_nutrition_route(
    fresh_store, monkeypatch, message
):
    monkeypatch.setattr(player_tools, "player_local_date", lambda *_args: TODAY)
    _seed_player_nutrition(fresh_store)
    _seed_program(fresh_store)
    tools, definitions = player_tools.build_player_read_tools(fresh_store.ledger, fresh_store)

    routed = context_router.route_player_context(
        [HumanMessage(content=message)],
        fresh_store.ledger,
        fresh_store,
        {"tools": tools, "definitions": definitions, "language": "en"},
    )
    calls = [call["name"] for msg in routed.messages for call in getattr(msg, "tool_calls", [])]
    assert "get_player_nutrition" not in calls


@pytest.mark.parametrize(
    ("messages", "expected_franco"),
    [
        (
            [
                HumanMessage(content="كام سعر كيلو القوانص؟"),
                AIMessage(content="القوانص حوالي 65 جنيه للكيلو."),
                HumanMessage(content="تنصحني ادخلها ف جدولي؟"),
            ],
            False,
        ),
        ([HumanMessage(content="tnsa7ny ad5lha f gdwly")], True),
        ([HumanMessage(content="shld i add gizzards to my plan?")], False),
    ],
    ids=["ar-followup", "franco-short", "en-typo"],
)
def test_stream_turn_gives_model_rule_card_limits_and_nutrition_tool_in_one_call(
    fresh_store, monkeypatch, messages, expected_franco
):
    monkeypatch.setenv("FRANCO_UNDERSTANDING_ENABLED", "1")
    monkeypatch.setattr(player_tools, "player_local_date", lambda *_args: TODAY)
    _seed_player_nutrition(fresh_store)
    _seed_program(fresh_store)
    model = ScriptedChatModel(["Yes, gizzards fit your protein target."])
    monkeypatch.setattr(assistant_graph, "llm", model)

    state = _turn_state(messages)
    reply = "".join(
        assistant_graph.stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store)
    )

    assert reply == "Yes, gizzards fit your protein target."
    assert len(model.calls) == 1
    sent = model.calls[0]["messages"]
    system_prompt = sent[0].content
    assert "When asked whether to add a food to the Nutrition plan" in system_prompt
    assert "- plan food limits:" in system_prompt
    assert "Chicken gizzards / قوانص فراخ" in system_prompt
    if expected_franco:
        assert "Reply language for this turn: Egyptian Arabic in Arabic script" in system_prompt
    tool_messages = [msg for msg in sent if isinstance(msg, ToolMessage)]
    assert len(tool_messages) == 1
    tool_payload = json.loads(tool_messages[0].content)
    assert tool_payload["status"] == "ok"
    assert tool_payload["targets"]
    assert tool_payload["food_limits"]


# --- 4. Review fixes: ledger Food-name read; polite program requests ----------


def _seed_limited_food_rows(store) -> None:
    """The three limited foods, in the test catalog even if its seed omits them."""
    with store.catalog_locked() as conn:
        for food_id, name, arabic_name in (
            ("2706153", "Beef liver", "كبدة بقري"),
            ("2706154", "Chicken liver", "كبدة دجاج"),
            ("2706165", "Chicken gizzards", "قوانص فراخ"),
        ):
            conn.execute(
                "INSERT INTO foods (id, name, source_name, arabic_name, nutrients_json, "
                "portions_json, aliases_en_json, aliases_ar_json, staple_roles_json, hidden, reviewed) "
                "VALUES (?, ?, ?, ?, '{}', '[]', '[]', '[]', '[]', 0, 1) "
                "ON CONFLICT(id) DO UPDATE SET name=excluded.name, arabic_name=excluded.arabic_name",
                (food_id, name, name, arabic_name),
            )
        conn.commit()


def test_ledger_food_names_by_ids_returns_limited_food_names(fresh_store):
    _seed_limited_food_rows(fresh_store)

    names = fresh_store.ledger.food_names_by_ids(["2706165", *meal_limits.LIVER_IDS])

    assert names == {
        "2706153": {"name": "Beef liver", "arabic_name": "كبدة بقري"},
        "2706154": {"name": "Chicken liver", "arabic_name": "كبدة دجاج"},
        "2706165": {"name": "Chicken gizzards", "arabic_name": "قوانص فراخ"},
    }


def test_ledger_food_names_by_ids_returns_empty_for_unknown_ids(fresh_store):
    ledger = fresh_store.ledger

    assert ledger.food_names_by_ids(["42424242", "0000000"]) == {}
    assert ledger.food_names_by_ids([]) == {}


def test_nutrition_assistant_meals_never_touches_the_ledger_connection():
    """The service reaches Food names through the ledger handle, never .conn."""
    source = Path(nutrition_assistant_meals.__file__).read_text(encoding="utf-8")

    assert '"conn"' not in source
    assert ".conn" not in source


def test_english_advice_regex_leaves_plain_requests_unmatched():
    """can/could/may/would requests are no longer advice questions (#1012 review)."""
    for message in (
        "can I add lateral raises to leg day",
        "could you move squats to friday",
        "can u add calf raises to my leg day",
    ):
        assert not assistant_graph._RE_ENGLISH_ADVICE_QUESTION.search(message), message


def test_english_advice_regex_still_matches_advice_framings():
    for message in (
        "should I add lateral raises to leg day?",
        "shud i add calves to leg day",
        "do you recommend adding calves to leg day?",
        "is it ok to add one set to bench day?",
    ):
        assert assistant_graph._RE_ENGLISH_ADVICE_QUESTION.search(message), message


@pytest.mark.parametrize(
    ("message", "classifier_turns"),
    [
        ("can I add lateral raises to leg day", []),
        ("could you move squats to friday's workout", []),
        ("can u add calf raises to my leg day", []),
        ("ضيف لاترال رايز ليوم الرجل", []),
        ("ممكن تضيف سمانة ليوم الرجل", []),
    ],
    ids=["en-can-i", "en-could-you", "en-can-u", "ar-imperative", "ar-momken-request"],
)
def test_polite_program_requests_still_reach_program_edit(
    fresh_store, monkeypatch, message, classifier_turns
):
    _seed_program(fresh_store)
    monkeypatch.setattr(assistant_graph, "llm", ScriptedChatModel(list(classifier_turns)))
    config = {"configurable": {"ledger": fresh_store.ledger, "store": fresh_store}}

    route = assistant_graph.router_node(_turn_state([HumanMessage(content=message)]), config)

    assert route["intent"] == "program_edit", (message, route)


@pytest.mark.parametrize(
    ("message", "classifier_turns"),
    [
        ("should I add lateral raises to leg day?", []),
        ("shud i add calves to leg day", []),
        ("do you recommend adding calves to leg day?", []),
        ("تنصحني اضيف سمانة ليوم الرجل؟", [{"intent": "program_change"}]),
        ("ينفع اضيف سمانة ليوم الرجل ولا لا؟", [{"intent": "program_change"}]),
    ],
    ids=["en-should-i", "en-shud-i", "en-do-you-recommend", "ar-tensa7ni", "ar-yenfa3-or-not"],
)
def test_advice_framings_stay_off_program_edit(
    fresh_store, monkeypatch, message, classifier_turns
):
    _seed_program(fresh_store)
    monkeypatch.setattr(assistant_graph, "llm", ScriptedChatModel(list(classifier_turns)))
    config = {"configurable": {"ledger": fresh_store.ledger, "store": fresh_store}}

    route = assistant_graph.router_node(_turn_state([HumanMessage(content=message)]), config)

    assert route["intent"] != "program_edit", (message, route)


# --- 5. "program" wording: a food question stays Nutrition advice ------------


@pytest.mark.parametrize(
    "message",
    ["shld i add gizzards to my program?", "تنصحني اضيف الكبدة في برنامجي؟"],
    ids=["en-program", "ar-barnamgy"],
)
def test_add_food_question_naming_program_gets_nutrition_advice_not_change_help(
    fresh_store, monkeypatch, message
):
    monkeypatch.setattr(player_tools, "player_local_date", lambda *_args: TODAY)
    _seed_player_nutrition(fresh_store)
    _seed_program(fresh_store)
    monkeypatch.setattr(assistant_graph, "llm", ScriptedChatModel([]))
    config = {"configurable": {"ledger": fresh_store.ledger, "store": fresh_store}}

    route = assistant_graph.router_node(_turn_state([HumanMessage(content=message)]), config)
    assert route["intent"] == "coaching_qa", (message, route)

    tools, definitions = player_tools.build_player_read_tools(fresh_store.ledger, fresh_store)
    routed = context_router.route_player_context(
        [HumanMessage(content=message)],
        fresh_store.ledger,
        fresh_store,
        {"tools": tools, "definitions": definitions, "language": "en" if message.isascii() else "ar"},
    )
    calls = [call["name"] for msg in routed.messages for call in getattr(msg, "tool_calls", [])]
    assert calls == ["get_player_nutrition"]


@pytest.mark.parametrize(
    "message",
    [
        "should I add squats to my program?",
        "shld i add leg curls to my program?",
        "ينفع اضيف سمانة في البرنامج؟",
        "تنصحني اضيف بنش في برنامجي؟",
    ],
)
def test_exercise_questions_naming_program_are_not_food_questions(fresh_store, message):
    _seed_program(fresh_store)

    assert not context_router.is_add_food_to_plan_question(
        message, ledger=fresh_store.ledger, store=fresh_store
    ), message
