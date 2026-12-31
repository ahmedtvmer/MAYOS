"""#1338: "How we got your number" in the Targets view, and the same words in chat."""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, date, datetime

import pytest

from agent import calorie_target_chat
from agent.assistant_graph import _normalize_nutrition_query, stream_assistant_turn
from core.nutrition_targets import NutritionCalculationInput, calculate_targets
from service import nutrition, nutrition_explanation
from tests.fakes.chat_model import ScriptedChatModel
from tests.test_808_routing_swaps import _turn, program_store  # noqa: F401 - fixture used by name

TODAY = date(2026, 12, 31)
PROFILE = {"age": 32, "height_cm": 168.0, "weight_kg": 107.0, "gender": "male", "weekly_frequency": 6,
           "target_weight_kg": 80.0}
SETUP = {"sex": "male", "daily_activity": "mostly_sitting", "screening": {
    "pregnant_or_breastfeeding": False, "medical_condition": False, "eating_disorder": False}}


def _explain(language="en", *, author="Player", activity="mostly_sitting", **changes):
    inputs = {"sex": "male", "age": 32, "height_cm": 168, "weight_kg": 107, "daily_activity": activity,
              "training_days": 6, "goal": "lose", "intensity": "moderate", **changes}
    targets = asdict(calculate_targets(NutritionCalculationInput(**inputs)))
    plan = {"author": author, "goal": inputs["goal"], "daily_activity": activity,
            "goal_reason_data_json": '{"code": "default"}'}
    return nutrition_explanation.explain(None, plan, targets, language)


def _set_up(ledger, **profile):
    ledger.upsert_player_profile({**PROFILE, **profile})
    state = nutrition.setup(ledger, SETUP, today=TODAY)
    assert state["state"] == "ready" and state["goal"] == "lose"
    return state


def _accept_pace_change(ledger, change):
    active = ledger.get_active_nutrition_plan()
    calories = nutrition.read(ledger, today=TODAY)["targets"]["calories"] + change
    protein, fat = 180, 70
    proposal_id = ledger.create_nutrition_pace_proposal(int(active["id"]), {
        "kind": "pace", "goal": active["goal"], "intensity": active["intensity"], "calorie_change": change,
        "targets": {"calories": calories, "protein_g": protein, "fat_g": fat,
                    "carbs_g": (calories - protein * 4 - fat * 9) // 4},
    }, datetime.now(UTC).isoformat())
    return nutrition.decide_pace_proposal(
        ledger, nutrition.PaceProposalDecision(proposal_id, "accepted", "player", None, TODAY))


def test_the_steps_lead_to_the_target():
    card = _explain()
    assert card["case"] == "steps"
    assert [step["value"] for step in card["steps"]] == ["1,965 kcal", "about 3,095 kcal", "2,510 kcal"]
    assert card["steps"][1]["reason"] == "Adds your daily movement and 6 training days a week."
    assert card["steps"][2]["reason"] == "Less than you use, so you lose fat at a steady pace."
    assert card["estimate"].startswith("This is a starting estimate.")
    assert card["note"] is None and card["text"] is None


@pytest.mark.parametrize(("goal", "words"), [
    ("maintain", "About what you use"), ("gain", "A bit more than you use"),
])
def test_the_last_step_follows_the_goal(goal, words):
    assert _explain(goal=goal)["steps"][2]["reason"].startswith(words)


@pytest.mark.parametrize(("days", "english", "arabic"), [
    (0, "Adds your daily movement.", "زوّدنا حركتك في اليوم."),
    (1, "Adds your daily movement and 1 training day a week.", "زوّدنا حركتك في اليوم ويوم تمرين واحد في الأسبوع."),
    (2, "Adds your daily movement and 2 training days a week.", "زوّدنا حركتك في اليوم ويومين تمرين في الأسبوع."),
    (7, "Adds your daily movement and 7 training days a week.", "زوّدنا حركتك في اليوم و7 أيام تمرين في الأسبوع."),
])
@pytest.mark.parametrize("activity", ["mostly_sitting", "on_feet", "physical_job"])
def test_training_days_come_from_the_saved_numbers(days, english, arabic, activity):
    assert _explain(training_days=days, activity=activity)["steps"][1]["reason"] == english
    assert _explain("ar", training_days=days, activity=activity)["steps"][1]["reason"] == arabic


def test_the_safe_minimum_says_why_we_stopped():
    card = _explain(sex="female", age=35, height_cm=160, weight_kg=62, training_days=2, intensity="aggressive")
    assert card["case"] == "floor"
    assert [step["value"] for step in card["steps"]] == ["1,284 kcal", "about 1,700 kcal", "1,290 kcal"]
    assert "eating less isn't a safe target" in card["note"]


def test_a_minimum_above_what_the_player_uses_shows_no_steps():
    card = _explain(sex="female", age=70, height_cm=145, weight_kg=42, training_days=0)
    assert card["case"] == "minimum" and card["steps"] == []
    assert card["text"] == "This is the lowest safe target for you, so we don't go below it."


def test_coach_targets_show_no_steps():
    card = _explain(author="Coach")
    assert card["case"] == "coach" and card["steps"] == [] and "Your Coach set these targets" in card["text"]
    assert nutrition_explanation.eat_less_reply(card, "en").startswith("Your Coach set your calories")


def test_targets_without_saved_steps_show_no_card():
    plan = {"author": "Player", "goal": "lose", "daily_activity": "on_feet", "goal_reason_data_json": "{}"}
    assert nutrition_explanation.explain(None, plan, {"calories": 2000}, "en") is None


def test_saved_numbers_are_explained_after_the_weight_changes(fresh_store):
    ledger = fresh_store.ledger
    before = _set_up(ledger)["explanation"]
    ledger.upsert_player_profile({**PROFILE, "weight_kg": 95.0, "weekly_frequency": 3})
    assert nutrition.read(ledger, today=TODAY)["explanation"] == before


@pytest.mark.parametrize(("change", "case", "word"), [(-100, "pace_lowered", "lowered"), (100, "pace_raised", "raised")])
def test_the_pace_check_says_which_way_it_went(fresh_store, change, case, word):
    ledger = fresh_store.ledger
    _set_up(ledger)
    card = _accept_pace_change(ledger, change)["explanation"]["en"]
    assert card["case"] == case and card["steps"] == []
    assert card["text"].startswith(f"We {word} this from your weigh-ins.")
    projection = nutrition.assistant_projection(ledger, TODAY)["target_explanation"]
    assert card["text"] in projection


def test_an_activity_change_after_the_pace_check_shows_the_steps_again(fresh_store):
    ledger = fresh_store.ledger
    _set_up(ledger)
    assert _accept_pace_change(ledger, -100)["explanation"]["en"]["case"] == "pace_lowered"
    cards = nutrition.update_activity(ledger, "on_feet", TODAY)["explanation"]
    assert cards["en"]["case"] == "steps" and len(cards["en"]["steps"]) == 3
    # Every reply carries both languages, whatever the request asked for.
    assert cards["ar"]["title"] == "حسبنا رقمك إزاي؟" and len(cards["ar"]["steps"]) == 3


def test_extra_cardio_names_both_numbers(fresh_store, monkeypatch):
    ledger = fresh_store.ledger
    _set_up(ledger)
    monkeypatch.setattr(nutrition, "_cardio_day_records", lambda *_: ([], 186))
    state = nutrition.read(ledger, today=TODAY)
    card = state["explanation"]["en"]
    usual = card["usual_kcal"]
    assert state["targets"]["calories"] == usual + 93
    assert card["steps"][2]["value"] == f"{usual:,} kcal"
    assert card["cardio"] == (
        f"Today shows {usual + 93:,} because you did extra cardio. Your usual target is {usual:,}.")
    assert f"{usual + 93:,}" in state["explanation"]["ar"]["cardio"]


def test_blocked_targets_have_no_card_and_no_chat_numbers(fresh_store):
    ledger = fresh_store.ledger
    ledger.upsert_player_profile(PROFILE)
    screening = {**SETUP["screening"], "eating_disorder": True}
    state = nutrition.setup(ledger, {**SETUP, "screening": screening}, today=TODAY)
    assert state["state"] == "blocked" and "explanation" not in state
    assert "target_explanation" not in nutrition.assistant_projection(ledger, TODAY)
    for text in ("why is my calorie target so low?", "can i eat less?"):
        assert calorie_target_chat.route(text, "", ledger, "en") is None


def test_the_card_and_the_assistant_say_the_same(fresh_store):
    ledger = fresh_store.ledger
    card = _set_up(ledger)["explanation"]["en"]
    told = nutrition.assistant_projection(ledger, TODAY)["target_explanation"]
    reply = calorie_target_chat.route("why is my calorie target this?", "", ledger, "en")
    assert reply["intent_metadata"]["response_content"] == told
    for step in card["steps"]:
        assert step["value"] in told and step["reason"] in told


@pytest.mark.parametrize("text", [
    "why is my calorie target 2510?", "how did you get my calories", "explain my calories",
    "where did my calorie number come from", "why my cals so low", "ليه هدفي 2510؟", "حسبت سعراتي ازاي؟",
    "منين جبت الرقم ده 2510", "leh el so3rat bta3ty keda", "el target bta3y leh 2500", "7asabt so3raty ezay",
])
def test_why_questions(text):
    assert calorie_target_chat.question(_normalize_nutrition_query(text)) == "why"


@pytest.mark.parametrize("text", [
    "can i eat less?", "Can I eat less than this?", "is it ok to eat less calories", "can i go below my target",
    "should i cut my calories", "ينفع آكل أقل؟", "ممكن اكل اقل من كده", "ينفع أقلل السعرات؟", "لو أكلت أقل؟",
    "yenfa3 akol a2al?", "momken akl a2al men keda",
    "يتفع اكل اقل؟", "ينغع آكل أقل؟", "yenfe3 akol a2al?", "cna i eat less?",
])
def test_eat_less_questions(text):
    assert calorie_target_chat.question(_normalize_nutrition_query(text)) == "less"


@pytest.mark.parametrize("text", [
    "why is my protein target 200", "why am i not losing weight on my calories", "how many calories in rice",
    "can i eat less rice", "can i eat less protein", "can i eat fewer meals", "why do calories matter",
    "how do i log my calories", "why did my target weight change", "why is this exercise in my program",
    "ليه وزني ثابت رغم السعرات", "ممكن اكل اقل سعر", "عايز اكل ارخص", "ازاي احسب سعرات الاكل",
    "ezay a7sb el so3rat fel akl", "why this number?",
    "ليه اكل اقل؟", "مش اكل اقل؟", "did i eat less?", "why do i eat less?", "بنتي بتاكل اقل؟",
])
def test_other_questions_keep_their_own_answers(text):
    assert calorie_target_chat.question(_normalize_nutrition_query(text)) is None


def test_a_bare_number_question_needs_calories_in_the_last_reply():
    assert calorie_target_chat.question("why this number?", "Your target is 2,510 kcal.") == "why"
    assert calorie_target_chat.question("why this number?", "Add 5 kg next time.") is None


@pytest.mark.parametrize("language", ["en", "ar"])
def test_eat_less_never_goes_below_the_floor(language):
    normal = nutrition_explanation.eat_less_reply(_explain(language), language)
    assert "2,510" in normal and "1,970" in normal
    at_floor = nutrition_explanation.eat_less_reply(
        _explain(language, sex="female", age=35, height_cm=160, weight_kg=62, training_days=2,
                 intensity="aggressive"), language)
    assert "1,290" in at_floor


@pytest.mark.parametrize(("message", "language", "expected"), [
    ("why is my calorie target this number?", "en", "Your body at rest"),
    ("leh el so3rat bta3ty keda?", "ar", "جسمك وهو مرتاح"),
    ("leh so3raty 2olayela?", "en", "جسمك وهو مرتاح"),
    ("yenfa3 akol a2al?", "ar", "أقل هدف آمن ليك"),
    ("momken akol a2al men keda?", "en", "أقل هدف آمن ليك"),
    ("can i eat less than this?", "ar", "Stick to your target"),
])
def test_chat_answers_in_code_without_the_model(program_store, monkeypatch, message, language, expected):  # noqa: F811
    model = ScriptedChatModel(default_turn="The model would answer here.")
    monkeypatch.setattr("agent.assistant_graph.llm", model)
    _set_up(program_store.ledger)
    state = _turn(message)
    state["display_language"] = language
    text = "".join(stream_assistant_turn(state, ledger=program_store.ledger, store=program_store))
    assert expected in text
    assert not model.calls
