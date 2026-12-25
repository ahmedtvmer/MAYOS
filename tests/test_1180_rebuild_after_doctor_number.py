"""#1180: rebuild food plan from chat after a doctor's daily protein number,
unified food-plan rebuild matcher with typos, rebuild offers replacing
blocked_player_protein, fresh meals when targets match but saved meals break
active rules, and model safety line. No test calls a model.
"""

from __future__ import annotations

import json
import re
from datetime import date

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from agent import assistant_graph, food_swap_chat
from agent.assistant_graph import (
    _is_blocked_food_plan_request,
    _is_nutrition_rebuild_request,
    stream_assistant_turn,
)
from agent.player_prompt import STATIC_SYSTEM_CORE
from core.meal_combinations import meal_matches_combination
from core.meal_generator import _meal_food, meal_totals
from database.food_library.lookup import _food
from database.ledger.nutrition import NutritionPlanVersion
from database.ledger.nutrition_meals import resolve_variant
from service import meal_rules, nutrition
from tests.test_1159_swap_rules import (
    BOILED_EGGS,
    BREAD,
    CHICKEN,
    LIVER,
    MILK,
    RICE,
    TOMATO,
    _seed_combo_store,
)
from tests.test_808_routing_swaps import (  # noqa: F401 - fixtures used by name
    program_store,
)

TODAY = date(2026, 12, 24)
PROFILE = {
    "age": 30,
    "height_cm": 180.0,
    "weight_kg": 85.0,
    "gender": "male",
    "weekly_frequency": 3,
}
CLEAN_SCREENING = {
    "pregnant_or_breastfeeding": False,
    "medical_condition": False,
    "eating_disorder": False,
}
SETUP = {
    "sex": "male",
    "daily_activity": "mostly_sitting",
    "screening": dict(CLEAN_SCREENING),
}


def _forbid_model(monkeypatch):
    class _NeverCalledModel:
        def bind_tools(self, _tools):
            return self

        def invoke(self, _messages):
            raise AssertionError("Model must not be called in deterministic #1180 tests")

        def stream(self, _messages):
            raise AssertionError("Model must not be called in deterministic #1180 tests")

    monkeypatch.setattr(assistant_graph, "llm", _NeverCalledModel())
    monkeypatch.setattr(assistant_graph, "get_llm", lambda *_args, **_kwargs: _NeverCalledModel(), raising=False)


def _plans(ledger):
    return [dict(row) for row in ledger.conn.execute("SELECT * FROM nutrition_plan_versions ORDER BY id")]


def _run_turn(store, monkeypatch, query, *, history=None, display_language="ar", player_account_id=None):
    _forbid_model(monkeypatch)
    messages = list(history or [])
    messages.append(HumanMessage(content=query))
    state = {
        "messages": messages,
        "display_language": display_language,
        "player_account_id": player_account_id,
    }
    reply = "".join(stream_assistant_turn(state, ledger=store.ledger, store=store))
    return state, reply


def _offer_id_from_state(state) -> str:
    actions = state.get("reply_actions") or []
    assert len(actions) == 2
    return actions[0]["offer_id"]


def _seed_kidney_failure_above_limit(ledger, *, doctor_protein_g=100, language="ar"):
    ledger.upsert_health_condition(
        "kidney_failure",
        status="saved",
        step=None,
        offer_id=None,
        doctor_protein_g=doctor_protein_g,
        language=language,
    )


def _seed_coach_plan(ledger, *, targets, assignment_id="assign-1"):
    with ledger.ledger_transaction():
        return ledger.save_nutrition_plan(
            NutritionPlanVersion(
                goal="maintain",
                reason={"code": "coach"},
                intensity=None,
                daily_activity="mostly_sitting",
                targets=targets,
                author="Coach",
                provenance="coach",
                authority_assignment_id=assignment_id,
                goal_source_snapshot=nutrition._goal_source(ledger.get_nutrition_profile()),
            )
        )


def _food_from_catalog(ledger, food_id: str, grams: float, role: str, *, swapped: bool = False) -> dict:
    row = ledger.conn.execute("SELECT * FROM catalog.foods WHERE id = ?", (food_id,)).fetchone()
    assert row is not None, f"Missing catalog food {food_id}"
    food = {**_food(row), "role": role, "swapped": swapped}
    return _meal_food(food, grams)


def _meal(slot: str, foods: list[dict]) -> dict:
    return {"slot": slot, "foods": foods, "totals": meal_totals(foods)}


def _variant(meals: list[dict]) -> dict:
    totals = {
        key: round(sum(float(m["totals"][key]) for m in meals), 1)
        for key in ("calories", "protein_g", "carbs_g", "fat_g")
    }
    return {"status": "ready", "meals": meals, "totals": totals}


# --- 1. Full staging conversation (auto-rebuild works & raises once) ---------


def test_staging_conversation_when_reapply_works(program_store, tmp_path, monkeypatch):
    store = _seed_combo_store(program_store, tmp_path, profile=PROFILE, setup=SETUP)
    ledger = store.ledger
    active_before = ledger.get_active_nutrition_plan()
    assert json.loads(active_before["targets_json"])["protein_g"] > 100

    ledger.upsert_health_condition(
        "kidney_failure", status="saved", step="failure_limit", offer_id=None, doctor_protein_g=None, language="ar"
    )

    state, reply = _run_turn(store, monkeypatch, "١٠٠ جم", display_language="ar")

    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] == 100
    assert "خطة الأكل اتحدثت دلوقتي على رقم دكتورك" in reply
    assert not nutrition.plan_exceeds_doctor_protein(ledger)
    active = ledger.get_active_nutrition_plan()
    targets = json.loads(active["targets_json"])
    assert targets["protein_g"] <= 100
    payload = json.loads(active["meals_json"])
    for day_type in ("training_day", "rest_day"):
        variant = resolve_variant(ledger, active, payload, day_type)
        assert variant["status"] == "ready"
        assert variant["totals"]["protein_g"] <= 100 + 1e-6


def test_staging_conversation_when_reapply_raises_once(program_store, tmp_path, monkeypatch):
    store = _seed_combo_store(program_store, tmp_path, profile=PROFILE, setup=SETUP)
    ledger = store.ledger
    active_before = ledger.get_active_nutrition_plan()
    assert json.loads(active_before["targets_json"])["protein_g"] > 100

    ledger.upsert_health_condition(
        "kidney_failure", status="saved", step="failure_limit", offer_id=None, doctor_protein_g=None, language="ar"
    )

    real_reapply = nutrition.reapply_health_rules
    raised_once = {"done": False}

    def _raise_once(*args, **kwargs):
        if not raised_once["done"]:
            raised_once["done"] = True
            raise RuntimeError("transient rebuild failure")
        return real_reapply(*args, **kwargs)

    monkeypatch.setattr(nutrition, "reapply_health_rules", _raise_once)

    # Turn 1: «١٠٠ جم» saves 100 g, reapply raises -> offers rebuild with Yes/No
    state1, reply1 = _run_turn(store, monkeypatch, "١٠٠ جم", display_language="ar")
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] == 100
    assert nutrition.plan_exceeds_doctor_protein(ledger)
    assert "خطة الأكل الحالية أعلى من رقم دكتورك" in reply1
    assert len(state1.get("reply_actions") or []) == 2
    assert ledger.get_pending_nutrition_rebuild() is not None

    history = [HumanMessage(content="١٠٠ جم"), AIMessage(content=reply1)]

    # Turn 2: typo «اعملي نشام اكل جديد» -> routes to rebuild offer, never model
    state2, reply2 = _run_turn(store, monkeypatch, "اعملي نشام اكل جديد", history=history, display_language="ar")
    assert state2["intent"] == "nutrition_rebuild"
    assert "خطة الأكل الحالية أعلى من رقم دكتورك" in reply2
    assert len(state2.get("reply_actions") or []) == 2
    history += [HumanMessage(content="اعملي نشام اكل جديد"), AIMessage(content=reply2)]

    # Turn 3: MAYOS's own words «إعادة بناء خطة الاكل» -> routes to rebuild offer
    state3, reply3 = _run_turn(store, monkeypatch, "إعادة بناء خطة الاكل", history=history, display_language="ar")
    assert state3["intent"] == "nutrition_rebuild"
    assert "خطة الأكل الحالية أعلى من رقم دكتورك" in reply3
    assert len(state3.get("reply_actions") or []) == 2
    history += [HumanMessage(content="إعادة بناء خطة الاكل"), AIMessage(content=reply3)]

    # Turn 4: «عايز اكل ارخص» -> routes to budget, offers rebuild with Yes/No
    state4, reply4 = _run_turn(store, monkeypatch, "عايز اكل ارخص", history=history, display_language="ar")
    assert state4["intent"] == "nutrition_budget"
    assert "خطة الأكل الحالية أعلى من رقم دكتورك" in reply4
    assert len(state4.get("reply_actions") or []) == 2
    history += [HumanMessage(content="عايز اكل ارخص"), AIMessage(content=reply4)]

    # Turn 5: typed «أيوه» -> rebuilds plan; protein <= 100 g in targets AND every day
    state5, reply5 = _run_turn(store, monkeypatch, "أيوه", history=history, display_language="ar")
    assert state5["intent"] == "nutrition_rebuild"
    assert state5["nutrition_updated"] is True
    assert "اتبنت من جديد" in reply5
    assert not nutrition.plan_exceeds_doctor_protein(ledger)

    active = ledger.get_active_nutrition_plan()
    assert active["id"] > active_before["id"]
    targets = json.loads(active["targets_json"])
    assert targets["protein_g"] <= 100
    payload = json.loads(active["meals_json"])
    for day_type in ("training_day", "rest_day"):
        variant = resolve_variant(ledger, active, payload, day_type)
        assert variant["status"] == "ready"
        assert variant["totals"]["protein_g"] <= 100 + 1e-6


# --- 2. Phrases MAYOS tells the Player to use are accepted by the matcher ----


def test_messages_and_rebuild_texts_phrases_are_accepted_by_matcher(fresh_store):
    for key in ("blocked_player_protein", "blocked_coach_protein"):
        en_text, ar_text = nutrition.MESSAGES[key]
        en_match = re.search(r"rebuild your Nutrition plan", en_text, re.IGNORECASE)
        ar_match = re.search(r"إعادة بناء خطة الأكل", ar_text)
        assert en_match is not None, f"Expected EN rebuild phrase in {key}"
        assert ar_match is not None, f"Expected AR rebuild phrase in {key}"
        assert _is_nutrition_rebuild_request(en_match.group(0)) is True
        assert _is_nutrition_rebuild_request(ar_match.group(0)) is True

    whole_en = food_swap_chat.food_swap_reply(
        {"action": "whole_diet_question"}, fresh_store.ledger, fresh_store, None, "en"
    )["response_content"]
    whole_ar = food_swap_chat.food_swap_reply(
        {"action": "whole_diet_question"}, fresh_store.ledger, fresh_store, None, "ar"
    )["response_content"]
    en_quoted = re.search(r'"(rebuild my nutrition plan)"', whole_en)
    ar_quoted = re.search(r"«(اعمل خطة أكل جديدة)»", whole_ar)
    assert en_quoted is not None and _is_nutrition_rebuild_request(en_quoted.group(1)) is True
    assert ar_quoted is not None and _is_nutrition_rebuild_request(ar_quoted.group(1)) is True


# --- 3. Parametrized matcher tests (must-match, must-not-match, typos) -------


@pytest.mark.parametrize("text", [
    "اعملي نظام اكل جديد",
    "عايز نظام اكل جديد",
    "اعملي نشام اكل جديد",
    "إعادة بناء خطة الأكل",
    "اطلب إعادة بناء خطة الأكل",
    "عايز إعادة بناء خطة الأكل",
    "ابني خطة الاكل من جديد",
    "rebuild my food plan",
    "make me a new food plan",
    "make me a food plan",
    "create a meal plan for me",
    "new meal plan",
    "اعملي خطة أكل",
    "اعملي نظام اكل",
    "اعمل لي خطة أكل جديدة",
    "اعمل ليا نظام اكل جديد",
    "ممكن تعمل لي نظام اكل جديد؟",
    "ابني لي خطة اكل",
    "اعمل لي نظام اكل",
    "عايز منك نظام اكل جديد",
    "عايزك تعمل لي خطة اكل جديدة",
    "محتاج نظام اكل جديد",
    "اعملي نظام اكل صحي جديد",
    "عايز خطة اكل كاملة جديدة",
    "خطة الأكل ابنيها من جديد",
    "خطة الاكل عايز اعملها من جديد",
    "نظام الاكل غيره من جديد",
    "e3mly nezam akl",
    "e3mly nezam akl gded",
    "e3mly nezam akl sehy gded",
    "e3mel ly nezam akl gded",
    "3ayez nezam akl gdeed",
    # Existing must-match phrases
    "rebuild my nutrition plan",
    "Rebuild my diet plan please",
    "can you rebuild my nutrition plan?",
    "recalculate my macros",
    "make me a new nutrition plan",
    "please update my nutrition targets",
    "ظبطلي خطة الأكل من جديد",
    "أعد بناء خطة التغذية",
    "اعملي خطة أكل جديدة",
    "جددلي خطة الأكل",
    "ممكن تعيد حساب خطة الأكل؟",
    "عيد بناء النظام الغذائي بتاعي",
    # Single-letter typos in plan words only
    "اعملي خطت أكل جديدة",
    "إعادة بناء خطة التغزية",
    "e3mly nzam akl gded",
    "rebuild my nutrtion plan",
    "rebuild my nutritionn plan",
])
def test_matcher_accepts_must_match_and_plan_word_typos(text):
    assert _is_nutrition_rebuild_request(text) is True
    assert _is_blocked_food_plan_request(text) is True


@pytest.mark.parametrize("text", [
    # Questions
    "is my nutrition plan good?",
    "how do I rebuild my nutrition plan?",
    "should I recalculate my macros?",
    "خطة الأكل بتاعتي كويسة؟",
    "ليه خطة الأكل كدا؟",
    "هل أعيد حساب خطة التغذية؟",
    # Negations & "may I"
    "don't rebuild my nutrition plan",
    "may I rebuild my food plan?",
    "can I rebuild my food plan?",
    "ممكن أعيد بناء خطة الأكل؟",
    "مش عايز أغير خطة الأكل",
    "متعملش خطة أكل جديدة",
    "msh 3ayez nezam akl gded",
    # Food logs
    "اكلت نظام دايت كولا",
    "3ayez diet coke",
    "اكلت فراخ النهارده",
    "update my meal log",
    # One-meal or food swap requests
    "swap chicken for beef",
    "بدل الفراخ باللحمة",
    "غير الفطار",
    # Cheaper-plan requests
    "عايز اكل ارخص",
    "خلي خطة الأكل أرخص",
    "make my food plan cheaper",
    "cheaper meal plan",
    # Training program requests
    "اعملي نظام تمرين جديد",
    "ظبطلي البرنامج من جديد",
    "rebuild my program",
    "rebuild my split",
    "e3mly barnameg tamreen gded",
    # Viewing / showing an existing plan (not a rebuild)
    "show me my food plan",
    "give me my food plan",
    "وريني خطة الأكل",
    "عايز اشوف خطة الاكل",
    "عايز اعرف خطة الاكل",
    "3ayez ashof nezam el akl",
    # A new food inside/to the plan (not a new plan)
    "عايز اكل جديد في خطة الاكل",
    "عايز أكلة جديدة في خطة الأكل",
    "ضيف اكل جديد لخطة الاكل",
    "I want a new food in my food plan",
    "add a new food to my meal plan",
    "3ayez akla gdeda fe nezam el akl",
    "خطة الأكل فيها اكل جديد",
    "عايز في خطة الاكل فراخ جديدة",
    "اعملي اكلة جديدة من خطة الاكل",
    "عايز نظام تمرين جديد مع خطة الاكل",
    # Typo near-neighbours (real words, not typos)
    "نظم أكل جديد",
    "اعملي خطوة أكل جديدة",
    "اعملي عظام اكل جديد",
    "حطه في الأكل الجديد",
])
def test_matcher_rejects_must_not_match_and_typo_neighbours(text):
    assert _is_nutrition_rebuild_request(text) is False
    assert _is_blocked_food_plan_request(text) is False


def test_adjust_without_new_word_stays_false_normally_and_true_when_held_back():
    assert _is_nutrition_rebuild_request("ظبطلي خطة الأكل") is False
    assert _is_blocked_food_plan_request("ظبطلي خطة الأكل") is True


def test_clinical_guard_allows_franco_rebuild_when_above_number_but_keeps_real_clinical(
    program_store, tmp_path, monkeypatch
):
    store = _seed_combo_store(program_store, tmp_path, profile=PROFILE, setup=SETUP)
    _seed_kidney_failure_above_limit(store.ledger, doctor_protein_g=100, language="ar")
    monkeypatch.setattr(assistant_graph, "franco_understanding_enabled", lambda: False)

    config = {"configurable": {"ledger": store.ledger, "store": store}}
    ok = assistant_graph._route_player_turn(
        {"messages": [HumanMessage(content="e3mly nezam akl gded")], "display_language": "ar"},
        config,
    )
    assert ok["intent"] == "nutrition_rebuild"

    clinical = assistant_graph._route_player_turn(
        {"messages": [HumanMessage(content="e3mly nezam akl gded w 3andy wag3 fe dahry")], "display_language": "ar"},
        config,
    )
    assert clinical["intent"] == "clinical_intercept"


# --- 4. Cheaper-plan, weekly-cost and food-swap replies offer rebuild --------


@pytest.mark.parametrize(("query", "expected_intent", "lang"), [
    ("عايز اكل ارخص", "nutrition_budget", "ar"),
    ("make it cheaper", "nutrition_budget", "en"),
    ("خطة أكلي بتكلف كام في الأسبوع؟", "nutrition_budget", "ar"),
    ("how much does my meal plan cost a week?", "nutrition_budget", "en"),
    ("بدل الفراخ باللحمة", "food_swap", "ar"),
    ("swap chicken for beef", "food_swap", "en"),
])
def test_cheaper_cost_and_swap_on_plan_above_number_offer_rebuild(
    program_store, tmp_path, monkeypatch, query, expected_intent, lang
):
    store = _seed_combo_store(program_store, tmp_path, profile=PROFILE, setup=SETUP)
    ledger = store.ledger
    _seed_kidney_failure_above_limit(ledger, doctor_protein_g=100, language=lang)
    before = _plans(ledger)

    state, reply = _run_turn(store, monkeypatch, query, display_language=lang)

    assert state["intent"] == expected_intent
    assert len(state.get("reply_actions") or []) == 2
    assert ledger.get_pending_nutrition_rebuild() is not None
    assert _plans(ledger) == before
    if lang == "ar":
        assert "خطة الأكل الحالية أعلى من رقم دكتورك" in reply
    else:
        assert "above your doctor's number" in reply


@pytest.mark.parametrize(("yes_input", "lang", "use_button"), [
    ("اه", "ar", False),
    ("أيوه", "ar", False),
    ("yes", "en", False),
    (None, "ar", True),
    (None, "en", True),
])
def test_typed_yes_and_button_yes_rebuild_from_offer(
    program_store, tmp_path, monkeypatch, yes_input, lang, use_button
):
    store = _seed_combo_store(program_store, tmp_path, profile=PROFILE, setup=SETUP)
    ledger = store.ledger
    _seed_kidney_failure_above_limit(ledger, doctor_protein_g=100, language=lang)

    first = "عايز اكل ارخص" if lang == "ar" else "make it cheaper"
    state1, offer = _run_turn(store, monkeypatch, first, display_language=lang)
    offer_id = _offer_id_from_state(state1)
    answer = f"yes {offer_id}" if use_button else yes_input

    state2, reply2 = _run_turn(
        store,
        monkeypatch,
        answer,
        history=[HumanMessage(content=first), AIMessage(content=offer)],
        display_language=lang,
    )

    assert state2["intent"] == "nutrition_rebuild"
    assert state2["nutrition_updated"] is True
    assert not nutrition.plan_exceeds_doctor_protein(ledger)
    assert json.loads(ledger.get_active_nutrition_plan()["targets_json"])["protein_g"] <= 100
    assert ("اتبنت من جديد" in reply2) if lang == "ar" else ("Rebuilt your Nutrition plan" in reply2)


@pytest.mark.parametrize(("no_input", "lang"), [("لا", "ar"), ("no", "en")])
def test_no_cancels_doctor_protein_rebuild_offer(program_store, tmp_path, monkeypatch, no_input, lang):
    store = _seed_combo_store(program_store, tmp_path, profile=PROFILE, setup=SETUP)
    ledger = store.ledger
    _seed_kidney_failure_above_limit(ledger, doctor_protein_g=100, language=lang)
    before = _plans(ledger)

    first = "عايز اكل ارخص" if lang == "ar" else "make it cheaper"
    _state1, offer = _run_turn(store, monkeypatch, first, display_language=lang)

    state2, _reply2 = _run_turn(
        store,
        monkeypatch,
        no_input,
        history=[HumanMessage(content=first), AIMessage(content=offer)],
        display_language=lang,
    )

    assert state2["intent"] == "telemetry_intercept"
    assert _plans(ledger) == before
    assert ledger.get_pending_nutrition_rebuild() is None


# --- 5. Coach's plan, positive screening, and under-18 get no offer ----------


def test_coach_plan_above_number_gets_no_offer(program_store, tmp_path, monkeypatch):
    store = _seed_combo_store(program_store, tmp_path, profile=PROFILE, setup=SETUP)
    ledger = store.ledger
    _seed_coach_plan(
        ledger,
        targets={"daily": {"calories": 2200, "protein_g": 140, "carbs_g": 250, "fat_g": 70}},
    )
    _seed_kidney_failure_above_limit(ledger, doctor_protein_g=100, language="en")

    state, reply = _run_turn(store, monkeypatch, "make it cheaper", display_language="en")

    assert not state.get("reply_actions")
    assert ledger.get_pending_nutrition_rebuild() is None
    assert "Coach" in reply


def test_positive_screening_gets_no_offer(program_store, tmp_path, monkeypatch):
    store = _seed_combo_store(program_store, tmp_path, profile=PROFILE, setup=SETUP)
    ledger = store.ledger
    _seed_kidney_failure_above_limit(ledger, doctor_protein_g=100, language="en")
    with ledger.ledger_transaction():
        ledger.save_nutrition_setup(
            nutrition.NutritionSetup(
                "male", "mostly_sitting", {**CLEAN_SCREENING, "medical_condition": True}, None
            )
        )

    state, reply = _run_turn(store, monkeypatch, "make it cheaper", display_language="en")

    assert not state.get("reply_actions")
    assert ledger.get_pending_nutrition_rebuild() is None
    assert reply == nutrition.MESSAGES["blocked"][0]


def test_under_18_player_gets_no_offer(program_store, tmp_path, monkeypatch):
    store = _seed_combo_store(program_store, tmp_path, profile=PROFILE, setup=SETUP)
    ledger = store.ledger
    _seed_kidney_failure_above_limit(ledger, doctor_protein_g=100, language="en")
    ledger.upsert_player_profile({**PROFILE, "age": 16})

    state, _reply = _run_turn(store, monkeypatch, "make it cheaper", display_language="en")

    assert not state.get("reply_actions")
    assert ledger.get_pending_nutrition_rebuild() is None


# --- 6. Failure after Yes ----------------------------------------------------


@pytest.mark.parametrize("lang", ["ar", "en"])
def test_failure_after_yes_keeps_plan_unchanged_and_replies_honestly(
    program_store, tmp_path, monkeypatch, lang
):
    store = _seed_combo_store(program_store, tmp_path, profile=PROFILE, setup=SETUP)
    ledger = store.ledger
    _seed_kidney_failure_above_limit(ledger, doctor_protein_g=100, language=lang)
    before = _plans(ledger)

    first = "إعادة بناء خطة الأكل" if lang == "ar" else "rebuild my food plan"
    state1, offer = _run_turn(store, monkeypatch, first, display_language=lang)
    offer_id = _offer_id_from_state(state1)

    monkeypatch.setattr(
        nutrition,
        "rebuild",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("save failed")),
    )

    state2, reply2 = _run_turn(
        store,
        monkeypatch,
        f"yes {offer_id}",
        history=[HumanMessage(content=first), AIMessage(content=offer)],
        display_language=lang,
    )

    assert state2["intent"] == "nutrition_rebuild"
    assert _plans(ledger) == before
    assert ledger.get_pending_nutrition_rebuild() is None
    if lang == "ar":
        assert "مقدرتش أبني خطة الأكل دلوقتي" in reply2
        assert "هتفضل واقفة عشان سلامتك" in reply2
        assert "اطلبها تاني" not in reply2
    else:
        assert "couldn't build your food plan right now" in reply2
        assert "stays held back for safety" in reply2
        assert "ask again" not in reply2.lower()


# --- 7. D: Targets already right, but old saved meals break active rules -----


def _seed_plan_with_saved_meals(ledger, active_plan, variants):
    """Insert an immutable new plan version with the same targets and explicit saved meals."""
    payload = {"enabled": True, "variants": variants, "swaps": {}, "targets_changed": False}
    snapshot = ledger.get_nutrition_goal_offer_snapshot(active_plan["id"])
    with ledger.ledger_transaction():
        ledger.save_nutrition_plan(
            NutritionPlanVersion(
                goal=active_plan["goal"],
                reason=json.loads(active_plan["goal_reason_data_json"]),
                intensity=active_plan["intensity"],
                daily_activity=active_plan["daily_activity"],
                targets=json.loads(active_plan["targets_json"]),
                meals=payload,
                goal_source_snapshot=json.loads(snapshot[0]) if snapshot else None,
            )
        )


def test_unchanged_targets_with_rule_breaking_meals_offers_fresh_meals_and_rebuilds(
    program_store, tmp_path, monkeypatch
):
    store = _seed_combo_store(program_store, tmp_path, profile=PROFILE, setup=SETUP)
    ledger = store.ledger
    active = ledger.get_active_nutrition_plan()
    targets_before = json.loads(active["targets_json"])

    # Invalid combination: chicken + milk in breakfast, plus 6 boiled eggs (daily limit violation)
    bad_breakfast = _meal("breakfast", [
        _food_from_catalog(ledger, CHICKEN, 150, "protein", swapped=True),
        _food_from_catalog(ledger, MILK, 200, "carb"),
    ])
    bad_lunch = _meal("lunch", [
        _food_from_catalog(ledger, BOILED_EGGS, 300, "protein"),  # 6 eggs > 4/day
        _food_from_catalog(ledger, RICE, 200, "carb"),
        _food_from_catalog(ledger, TOMATO, 100, "vegetable_fat"),
    ])
    bad_dinner = _meal("dinner", [
        _food_from_catalog(ledger, LIVER, 150, "protein"),
        _food_from_catalog(ledger, BREAD, 100, "carb"),
        _food_from_catalog(ledger, TOMATO, 100, "vegetable_fat"),
    ])
    bad_variant = _variant([bad_breakfast, bad_lunch, bad_dinner])
    _seed_plan_with_saved_meals(ledger, active, {"training_day": bad_variant, "rest_day": bad_variant})
    plans_before = _plans(ledger)

    # Preview offers fresh meals and warns that old swaps won't carry over.
    state1, offer = _run_turn(store, monkeypatch, "rebuild my food plan", display_language="en")
    assert state1["intent"] == "nutrition_rebuild"
    assert len(state1.get("reply_actions") or []) == 2
    assert "old swaps won't carry over" in offer.lower()
    assert _plans(ledger) == plans_before

    # Confirming saves a new plan version with same targets and valid fresh meals.
    state2, reply2 = _run_turn(
        store,
        monkeypatch,
        "yes",
        history=[HumanMessage(content="rebuild my food plan"), AIMessage(content=offer)],
        display_language="en",
    )
    assert state2["intent"] == "nutrition_rebuild"
    assert state2["nutrition_updated"] is True
    assert "fresh meals" in reply2.lower()

    plans_after = _plans(ledger)
    assert len(plans_after) == len(plans_before) + 1
    saved = plans_after[-1]
    assert json.loads(saved["targets_json"]) == targets_before
    saved_payload = json.loads(saved["meals_json"])
    rules = meal_rules.rules_for(ledger)
    assert rules is not None
    variants = saved_payload["variants"]
    for day_type in ("training_day", "rest_day"):
        assert variants[day_type]["status"] == "ready"
        for meal in variants[day_type]["meals"]:
            assert meal_matches_combination(rules, meal["slot"], meal["foods"])
            assert all(not food.get("swapped") for food in meal["foods"])
    day_weights, sex, conditions = meal_rules.player_limit_context(ledger)
    excess = meal_rules.limit_excess(variants, day_weights, sex, conditions)
    assert all(val == 0 for val in excess.values())

    # Asking again on the compliant plan keeps the targets and offers different meals (#1241).
    state3, reply3 = _run_turn(store, monkeypatch, "rebuild my food plan", display_language="en")
    assert state3["intent"] == "nutrition_rebuild"
    assert "already match your current profile" in reply3
    assert "different meals for those targets" in reply3
    assert [action["label_en"] for action in state3["reply_actions"]] == ["Yes, new meals", "No"]
    assert _plans(ledger) == plans_after


def test_meals_refresh_unavailable_keeps_old_plan_unchanged(program_store, tmp_path, monkeypatch):
    store = _seed_combo_store(program_store, tmp_path, profile=PROFILE, setup=SETUP)
    ledger = store.ledger
    active = ledger.get_active_nutrition_plan()
    bad_breakfast = _meal("breakfast", [
        _food_from_catalog(ledger, CHICKEN, 150, "protein"),
        _food_from_catalog(ledger, MILK, 200, "carb"),
    ])
    bad_variant = _variant([bad_breakfast])
    _seed_plan_with_saved_meals(ledger, active, {"training_day": bad_variant, "rest_day": bad_variant})
    plans_before = _plans(ledger)

    _state1, offer = _run_turn(store, monkeypatch, "إعادة بناء خطة الأكل", display_language="ar")
    assert "التبديلات القديمة مش هتتنقل" in offer

    monkeypatch.setattr(nutrition, "generate_fresh_meals_payload", lambda *_args, **_kwargs: None)

    state2, reply2 = _run_turn(
        store,
        monkeypatch,
        "أيوه",
        history=[HumanMessage(content="إعادة بناء خطة الأكل"), AIMessage(content=offer)],
        display_language="ar",
    )
    assert state2["intent"] == "nutrition_rebuild"
    assert not state2.get("nutrition_updated")
    assert _plans(ledger) == plans_before
    assert "مقدرتش أعمل وجبات جديدة دلوقتي" in reply2


def test_meals_refresh_rejects_generated_meals_that_still_break_rules(
    program_store, tmp_path, monkeypatch
):
    store = _seed_combo_store(program_store, tmp_path, profile=PROFILE, setup=SETUP)
    ledger = store.ledger
    active = ledger.get_active_nutrition_plan()
    bad_breakfast = _meal("breakfast", [
        _food_from_catalog(ledger, CHICKEN, 150, "protein"),
        _food_from_catalog(ledger, MILK, 200, "carb"),
    ])
    bad_variant = _variant([bad_breakfast])
    _seed_plan_with_saved_meals(ledger, active, {"training_day": bad_variant, "rest_day": bad_variant})
    plans_before = _plans(ledger)

    _state1, offer = _run_turn(store, monkeypatch, "rebuild my food plan", display_language="en")
    assert "old swaps won't carry over" in offer.lower()

    # If the generator returns meals that still fail saved_meals_break_rules,
    # treat them as unavailable so the Player is never stuck in an endless offer loop.
    bad_payload = {
        "enabled": True,
        "variants": {"training_day": bad_variant, "rest_day": bad_variant},
        "swaps": {},
        "targets_changed": False,
    }
    monkeypatch.setattr(nutrition, "generate_fresh_meals_payload", lambda *_args, **_kwargs: bad_payload)

    state2, reply2 = _run_turn(
        store,
        monkeypatch,
        "yes",
        history=[HumanMessage(content="rebuild my food plan"), AIMessage(content=offer)],
        display_language="en",
    )
    assert state2["intent"] == "nutrition_rebuild"
    assert not state2.get("nutrition_updated")
    assert _plans(ledger) == plans_before
    assert "couldn't generate new meals" in reply2.lower()


# --- 8. E: Model safety prompt line ------------------------------------------


def test_player_prompt_states_food_plan_rebuilds_happen_in_chat():
    assert (
        "Food plan rebuilds: you can't do them; "
        'tell the Player to send "rebuild my nutrition plan" («اعمل خطة أكل جديدة») here, '
        "never to use the Nutrition tab."
    ) in STATIC_SYSTEM_CORE
