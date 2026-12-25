"""Issue #1171: chat food swaps miss common names, drop typed answers, and make things up.

Everything tested here is deterministic code: no test calls a live model.
"""

from __future__ import annotations

import json

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from agent import food_swap_chat
from agent.assistant_graph import (
    _UNVERIFIED_CHEAPEST_REPLY_AR,
    _UNVERIFIED_CHEAPEST_REPLY_EN,
    _UNVERIFIED_LIBRARY_REPLY_AR,
    _UNVERIFIED_LIBRARY_REPLY_EN,
    _guard_unverified_food_claims,
    _is_nutrition_budget_request,
    stream_assistant_turn,
)
from agent.photo_proposals import build_photo_proposal_tools
from agent.player_prompt import STATIC_SYSTEM_CORE
from database.ledger.nutrition_meals import resolve_variant
from service import food_swaps
from tests.test_808_routing_swaps import (  # noqa: F401 - fixtures used by name
    COACHING_REPLY,
    _scripted,
    _seed_program,
    _turn,
    program_store,
)
from tests.test_1151_food_swap_chat import _plans, _seed_store


def _ensure_gizzards_in_lunch(store):
    """Ensure Chicken gizzards (2706165) is the lunch protein on every ready day type."""
    ledger = store.ledger
    pf = food_swaps.plan_foods(ledger)
    assert pf["state"] == "ready"
    ready_variants = [v for v in pf["variants"].values() if v.get("status") == "ready"]
    assert ready_variants
    already = all(
        any(
            f["role"] == "protein" and str(f["id"]) == "2706165"
            for m in variant["meals"]
            if m["slot"] == "lunch"
            for f in m["foods"]
        )
        for variant in ready_variants
    )
    if not already:
        res = food_swaps.apply_chat_swaps(
            ledger, store, pf["plan_id"], [{"slot": "lunch", "role": "protein", "food_id": "2706165"}]
        )
        assert res["state"] == "applied"
        pf = food_swaps.plan_foods(ledger)
        assert pf["state"] == "ready"
        ready_variants = [v for v in pf["variants"].values() if v.get("status") == "ready"]
    for variant in ready_variants:
        lunch = next(m for m in variant["meals"] if m["slot"] == "lunch")
        assert any(f["role"] == "protein" and str(f["id"]) == "2706165" for f in lunch["foods"])


def _ask(store, monkeypatch, message, *, display_language="en", default_turn=COACHING_REPLY):
    _scripted(monkeypatch, [], default_turn=default_turn)
    state = _turn(message)
    state["display_language"] = display_language
    reply = "".join(stream_assistant_turn(state, ledger=store.ledger, store=store))
    return state, reply


def _follow(store, monkeypatch, history, message, *, display_language="en", default_turn=COACHING_REPLY):
    _scripted(monkeypatch, [], default_turn=default_turn)
    state = _turn(message)
    state["display_language"] = display_language
    state["messages"] = [*history, HumanMessage(content=message)]
    reply = "".join(stream_assistant_turn(state, ledger=store.ledger, store=store))
    return state, reply


def _sources_1171():
    """Food library matching staging's skinless breast (2705956 + twin 171477),
    breaded pane (mayos:chicken_pane), gizzards, tuna, cheese, liver, rice, pasta,
    and a peanut-allergen protein."""
    return [
        {
            "id": "egg_whites", "name": "Cooked egg whites", "arabic_name": "بياض بيض",
            "aliases_en": "egg whites|eggs", "aliases_ar": "بيض|البيض",
            "role": "breakfast_protein", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "2706165", "name": "Chicken gizzards", "arabic_name": "قوانص فراخ",
            "aliases_en": "gizzards", "aliases_ar": "قوانص|القوانص",
            "role": "main_protein", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "2705956", "name": "Roasted chicken breast, no skin",
            "arabic_name": "صدر دجاج مشوي بدون جلد",
            "aliases_en": "chicken breast", "aliases_ar": "فراخ|صدر فراخ",
            "role": "main_protein", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "171477", "name": "Roasted chicken breast, skinless",
            "arabic_name": "صدر دجاج مشوي بدون جلد",
            "aliases_en": "chicken breast", "aliases_ar": "صدور فراخ",
            "role": "main_protein", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "mayos:chicken_pane", "name": "Chicken pane", "arabic_name": "فراخ بانيه",
            "aliases_en": "pane|breaded chicken", "aliases_ar": "بانيه|فراخ بانية",
            "role": "", "portion_label": "piece", "portion_grams": 120,
            "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "tuna", "name": "Canned tuna", "arabic_name": "تونة",
            "aliases_en": "tuna", "aliases_ar": "تونه|تونة",
            "role": "protein", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "cottage_cheese", "name": "Cottage cheese", "arabic_name": "جبنة قريش",
            "aliases_en": "cheese|cottage cheese", "aliases_ar": "جبنه|جبنة|قريش",
            "role": "protein", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "baladi_cheese", "name": "Baladi cheese", "arabic_name": "جبنة بلدي",
            "aliases_en": "cheese|baladi cheese", "aliases_ar": "جبنه بلدي|جبنة بلدي",
            "role": "protein", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "2706153", "name": "Beef liver", "arabic_name": "كبدة بقري",
            "aliases_en": "liver", "aliases_ar": "كبدة|كبده",
            "role": "protein", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "2706154", "name": "Chicken liver", "arabic_name": "كبدة فراخ",
            "aliases_en": "liver", "aliases_ar": "كبدة|كبده",
            "role": "protein", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "peanut_protein", "name": "Peanut powder", "arabic_name": "بودرة فول سوداني",
            "aliases_en": "peanuts", "aliases_ar": "فول سوداني",
            "role": "protein", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "rice", "name": "Rice", "arabic_name": "رز",
            "aliases_en": "white rice", "aliases_ar": "أرز|ارز",
            "role": "carb", "carbohydrate_g": 50, "energy_kcal": 200,
        },
        {
            "id": "pasta", "name": "Pasta", "arabic_name": "مكرونة",
            "aliases_en": "macaroni", "aliases_ar": "مكرونه",
            "role": "carb", "carbohydrate_g": 50, "energy_kcal": 200,
        },
        {
            "id": "oats", "name": "Oats", "arabic_name": "شوفان",
            "aliases_en": "oats", "aliases_ar": "شوفان",
            "role": "carb", "carbohydrate_g": 50, "energy_kcal": 200,
        },
        {
            "id": "olive_oil", "name": "Olive oil", "arabic_name": "زيت زيتون",
            "aliases_en": "oil", "aliases_ar": "زيت",
            "role": "vegetable_fat", "fat_g": 100, "energy_kcal": 900,
            "portion_label": "local portion", "portion_grams": 1,
        },
    ]


@pytest.fixture
def chat_store(program_store, tmp_path):
    prices = {
        "egg_whites": 180.0,
        "2706165": 90.0,
        "2705956": 210.0,
        "171477": 210.0,
        "mayos:chicken_pane": 230.0,
        "tuna": 150.0,
        "cottage_cheese": 130.0,
        "baladi_cheese": 170.0,
        "2706153": 120.0,
        "2706154": 110.0,
        "peanut_protein": 100.0,
        "rice": 50.0,
        "pasta": 35.0,
        "oats": 45.0,
        "olive_oil": 300.0,
    }
    allergens = [{"id": "peanut_protein", "allergens": "peanuts", "reviewed": "true"}]
    return _seed_store(program_store, tmp_path, _sources_1171(), prices, allergens_rows=allergens)


# --- Point 1: بانيه -> skinless breast, breaded pane, food logging unchanged, no twins, closest ---


@pytest.mark.parametrize(
    ("message", "display_language"),
    [
        ("بدل القوانص ببانيه في الغدا", "ar"),
        ("بدل القوانص بصدور بانيه في الغدا", "ar"),
        ("بدل القوانص بصدور فراخ في الغدا", "ar"),
        ("بدل القوانص بصدور فراخ بانيه في الغدا", "ar"),
        ("بدل القوانص ببانيةه في الغدا", "ar"),
        ("badel el awanes b panee fel ghada", "en"),
        ("swap gizzards for panee breasts at lunch", "en"),
        ("swap gizzards for chicken breasts at lunch", "en"),
    ],
    ids=[
        "pane-ar", "sodor-pane-ar", "sodor-ferakh-ar", "sodor-ferakh-pane-ar",
        "pane-typo-ar", "panee-franco", "panee-breasts-en", "chicken-breasts-en",
    ],
)
def test_pane_and_chicken_breast_preview_skinless_breast_2705956(
    chat_store, monkeypatch, message, display_language
):
    _ensure_gizzards_in_lunch(chat_store)
    store, ledger = chat_store, chat_store.ledger
    state, reply = _ask(store, monkeypatch, message, display_language=display_language)

    assert state["intent"] == "food_swap"
    assert ledger.get_pending_food_swap_question() is None
    pending = ledger.get_pending_food_swap()
    assert pending is not None
    assert all(swap["food_id"] == "2705956" for swap in pending["swaps"])
    assert any(a.get("offer_kind") == "food_swap" for a in (state.get("reply_actions") or []))
    assert COACHING_REPLY not in reply


@pytest.mark.parametrize(
    ("message", "display_language"),
    [
        ("بدل القوانص ببانيه مقلي في الغدا", "ar"),
        ("swap gizzards for breaded pane at lunch", "en"),
    ],
    ids=["fried-pane-ar", "breaded-pane-en"],
)
def test_breaded_or_fried_pane_resolves_to_chicken_pane(
    chat_store, monkeypatch, message, display_language
):
    _ensure_gizzards_in_lunch(chat_store)
    store, ledger = chat_store, chat_store.ledger
    state, _reply = _ask(store, monkeypatch, message, display_language=display_language)

    assert state["intent"] == "food_swap"
    pending = ledger.get_pending_food_swap()
    assert pending is not None
    assert all(swap["food_id"] == "mayos:chicken_pane" for swap in pending["swaps"])


@pytest.mark.parametrize(
    ("phrase", "expected"),
    [
        # Matching skinless chicken breast / panee forms (EN, AR, Franco, mixed)
        ("chicken breast", True),
        ("chicken breasts", True),
        ("panee breast", True),
        ("panee breasts", True),
        ("pane breast", True),
        ("pane breasts", True),
        ("breast panee", True),
        ("chicken panee breast", True),
        ("chicken panee breasts", True),
        ("sodor chicken", True),
        ("boneless skinless chicken breast", True),
        ("صدور فراخ بانيه", True),
        ("بانيه فراخ", True),
        ("صدور فراخ مخلية", True),
        ("صدور فراخ بدون جلد", True),
        # Non-matching forms: with skin, other cuts, turkey, bare single words, other foods, breaded
        ("chicken breast with skin", False),
        ("صدور فراخ بالجلد", False),
        ("chicken thigh", False),
        ("chicken drumstick", False),
        ("وراك فراخ", False),
        ("دبابيس فراخ", False),
        ("turkey breast", False),
        ("صدور رومي", False),
        ("breast", False),
        ("صدر", False),
        ("chicken", False),
        ("فراخ", False),
        ("chicken breast rice", False),
        ("بانيه مقلي", False),
        ("breaded chicken breast", False),
    ],
)
def test_skinless_pane_phrase_word_set_rules(phrase, expected):
    assert food_swap_chat._is_skinless_pane_phrase(phrase) is expected


def test_food_logging_of_pane_stays_breaded_dish(chat_store):
    store, ledger = chat_store, chat_store.ledger
    proposals: list[dict] = []
    tools, _defs = build_photo_proposal_tools(
        proposals, store, ledger=ledger, language="ar", include_photo_only=False
    )
    propose_tool = next(t for t in tools if t.name == "propose_food_log")
    propose_tool.invoke({"items": [{"name": "بانيه"}]})

    assert len(proposals) == 1
    item = proposals[0]["items"][0]
    assert item.get("food_id") == "mayos:chicken_pane"


def test_no_twin_buttons_for_same_shown_name_in_ambiguous_and_closest(chat_store):
    store, ledger = chat_store, chat_store.ledger
    pf = food_swaps.plan_foods(ledger)
    first_variant = next(iter(pf["variants"].values()))
    lunch_meal = next(m for m in first_variant["meals"] if m["slot"] == "lunch")

    # Both 2705956 and 171477 have arabic_name "صدر دجاج مشوي بدون جلد".
    # Ambiguous resolution with language="ar" deduplicates them to one -> status="clear".
    res_ar = food_swaps.resolve_target_candidates(
        ledger, store, "2706165", "protein", lunch_meal,
        "chicken breast", pf["restrictions"], language="ar",
    )
    assert res_ar["status"] == "clear"
    assert res_ar["food"]["id"] in {"2705956", "171477"}

    # Closest search with an unknown extra word also never returns two foods with the same shown Arabic name.
    res_closest = food_swaps.resolve_target_candidates(
        ledger, store, "2706165", "protein", lunch_meal,
        "chicken breast zzzzspecial", pf["restrictions"], language="ar",
    )
    assert res_closest["status"] == "closest"
    shown_ar = [f.get("arabic_name") or f.get("name") for f in res_closest["candidates"]]
    assert len(shown_ar) == len(set(shown_ar))


def test_closest_search_with_one_unknown_word_and_no_known_word_and_restricted(
    chat_store, monkeypatch
):
    store, ledger = chat_store, chat_store.ledger

    # 1. Phrase with one unknown word -> closest foods as buttons, never auto-picked.
    state_ar, reply_ar = _ask(
        store, monkeypatch, "بدل البيض بتونة مدخنةxyz", display_language="ar"
    )
    assert state_ar["intent"] == "food_swap"
    assert "ملقتش «تونة مدخنةxyz» بالظبط. أقرب حاجات عندي:" in reply_ar
    actions_ar = state_ar.get("reply_actions") or []
    assert 1 <= len(actions_ar) <= 3
    assert any(a["label_ar"] == "تونة" for a in actions_ar)
    assert ledger.get_pending_food_swap() is None
    assert ledger.get_pending_food_swap_question() is not None

    state_en, reply_en = _ask(
        store, monkeypatch, "swap eggs for crispyxyz cheese", display_language="en"
    )
    assert state_en["intent"] == "food_swap"
    assert 'I couldn\'t find "crispyxyz cheese" exactly. The closest foods I have:' in reply_en
    actions_en = state_en.get("reply_actions") or []
    assert 1 <= len(actions_en) <= 3
    assert any("cheese" in a["label_en"].lower() for a in actions_en)

    # 2. Phrase with two different known words covers both words in up to 3 choices.
    pf = food_swaps.plan_foods(ledger)
    first_variant = next(iter(pf["variants"].values()))
    breakfast_meal = next(m for m in first_variant["meals"] if m["slot"] == "breakfast")
    res_two = food_swaps.resolve_target_candidates(
        ledger, store, "egg_whites", "protein", breakfast_meal,
        "cheese liver", pf["restrictions"], language="en",
    )
    assert res_two["status"] == "closest"
    names_two = [f["name"].lower() for f in res_two["candidates"]]
    assert any("cheese" in n for n in names_two)
    assert any("liver" in n for n in names_two)

    # 3. Phrase with no known word keeps today's "not found" reply with cheapest alternatives.
    state_nf, reply_nf = _ask(
        store, monkeypatch, "swap eggs for dragonfruit_xyz", display_language="en"
    )
    assert state_nf["intent"] == "food_swap"
    assert 'I couldn\'t find "dragonfruit_xyz" in the Food library.' in reply_nf
    assert 1 <= len(state_nf.get("reply_actions") or []) <= 3

    # 4. Restricted food (peanuts with allergy) never appears in closest choices.
    setup = ledger.get_meal_setup()
    setup["restrictions"]["allergies"] = ["peanuts"]
    ledger.save_meal_setup(setup)
    res_rest = food_swaps.resolve_target_candidates(
        ledger, store, "egg_whites", "protein", breakfast_meal,
        "peanuts tuna", setup["restrictions"], language="en",
    )
    assert res_rest["status"] == "closest"
    cand_ids = {f["id"] for f in res_rest["candidates"]}
    assert "peanut_protein" not in cand_ids
    assert "tuna" in cand_ids


# --- Point 2: typed food answers to choose_target / choose_source + other routes ---


@pytest.mark.parametrize(
    ("typed_reply", "expected_food_id", "display_language"),
    [
        ("طب خليها تونة", "tuna", "ar"),
        ("make it cottage cheese", "cottage_cheese", "en"),
        ("khaliha tuna", "tuna", "en"),
    ],
    ids=["typed-ar", "typed-en", "typed-franco"],
)
def test_typed_food_answers_choose_target_and_yes_saves(
    chat_store, monkeypatch, typed_reply, expected_food_id, display_language
):
    store, ledger = chat_store, chat_store.ledger
    before_plans = _plans(ledger)

    # Trigger choose_target question for breakfast eggs.
    first_msg = "بدل البيض بحاجةxyz" if display_language == "ar" else "swap eggs for dragonfruit_xyz"
    state1, q_reply = _ask(store, monkeypatch, first_msg, display_language=display_language)
    assert state1["intent"] == "food_swap"
    pending_q = ledger.get_pending_food_swap_question()
    assert pending_q is not None and pending_q["mode"] == "choose_target"
    assert pending_q["target_phrase"]

    # Type a food name instead of tapping a button -> reaches preview for same source & meal.
    state2, offer = _follow(
        store, monkeypatch,
        [HumanMessage(content=first_msg), AIMessage(content=q_reply)],
        typed_reply,
        display_language=display_language,
    )
    assert state2["intent"] == "food_swap"
    pending_offer = ledger.get_pending_food_swap()
    assert pending_offer is not None
    # Eggs are at breakfast on both days, so the swap names both (#1221).
    assert pending_offer["swaps"] == [{
        "slot": "breakfast", "role": "protein", "day_types": ["training_day", "rest_day"], "food_id": expected_food_id,
    }]

    # Saying yes saves it.
    yes_word = "أيوه" if display_language == "ar" else "yes"
    state3, _saved = _follow(
        store, monkeypatch,
        [
            HumanMessage(content=first_msg),
            AIMessage(content=q_reply),
            HumanMessage(content=typed_reply),
            AIMessage(content=offer),
        ],
        yes_word,
        display_language=display_language,
    )
    assert state3.get("nutrition_updated") is True
    plans = _plans(ledger)
    assert len(plans) == len(before_plans) + 1
    saved_payload = json.loads(plans[-1]["meals_json"])
    saved_variant = resolve_variant(ledger, plans[-1], saved_payload, "training_day")
    breakfast = next(m for m in saved_variant["meals"] if m["slot"] == "breakfast")
    assert any(f["role"] == "protein" and f["id"] == expected_food_id for f in breakfast["foods"])


@pytest.mark.parametrize(
    "cancel_msg",
    ["no", "cancel", "خلاص", "مش عايز", "la2"],
    ids=["no", "cancel", "ar-khalas", "ar-mesh-3ayez", "franco-la2"],
)
def test_cancel_closes_choose_target_question_with_nothing_changed(
    chat_store, monkeypatch, cancel_msg
):
    store, ledger = chat_store, chat_store.ledger
    _, q_reply = _ask(store, monkeypatch, "swap eggs for dragonfruit_xyz")
    assert ledger.get_pending_food_swap_question() is not None

    state2, reply2 = _follow(
        store, monkeypatch,
        [HumanMessage(content="swap eggs for dragonfruit_xyz"), AIMessage(content=q_reply)],
        cancel_msg,
    )
    assert state2["intent"] == "telemetry_intercept"
    assert "nothing changed" in reply2.lower() or "مفيش حاجة اتغيرت" in reply2
    assert ledger.get_pending_food_swap_question() is None


def test_other_routes_still_win_while_choose_target_is_open(chat_store, monkeypatch):
    store, ledger = chat_store, chat_store.ledger
    _seed_program(
        store,
        {"Upper": ["Incline Dumbbell Press", "Chest Fly", "Shoulder Press (Dumbbell)"]},
    )

    cases = [
        ("make it cheaper", {"nutrition_budget"}),
        ("how much does my food plan cost?", {"nutrition_budget"}),
        ("swap Incline Dumbbell Press for Dumbbell Press", {"exercise_substitution", "telemetry_intercept"}),
        ("my knee hurts when I squat", {"clinical_intercept"}),
        ("swap rice for pasta", {"food_swap"}),
        ("how much water should I drink?", {"coaching_qa"}),
    ]
    for msg, expected_intents in cases:
        _, q_reply = _ask(store, monkeypatch, "swap eggs for dragonfruit_xyz")
        assert ledger.get_pending_food_swap_question() is not None
        state, _reply = _follow(
            store, monkeypatch,
            [HumanMessage(content="swap eggs for dragonfruit_xyz"), AIMessage(content=q_reply)],
            msg,
        )
        assert state["intent"] in expected_intents, f"Failed for {msg!r}: got {state['intent']!r}"
        if msg != "swap rice for pasta":
            assert ledger.get_pending_food_swap_question() is None
        ledger.clear_pending_food_swap()
        ledger.clear_pending_food_swap_question()
        ledger.clear_pending_nutrition_budget()


# --- Point 3: questioning/complaining about "not found" / "closest" ---


@pytest.mark.parametrize(
    ("first_msg", "complaint", "display_language", "expected_label"),
    [
        (
            "بدل القوانص بحاجةxyz في الغدا",
            "ازاي يعني معندكش الاسمين متعرفش البانيه؟",
            "ar",
            "صدر دجاج مشوي بدون جلد",
        ),
        (
            "swap eggs for dragonfruit_xyz",
            "how come you don't have tuna?",
            "en",
            "Canned tuna",
        ),
        (
            "swap eggs for dragonfruit_xyz",
            "ezay m3ndaksh kebda?",
            "en",
            "liver",
        ),
    ],
    ids=["ar-pane-complaint", "en-tuna-complaint", "franco-liver-complaint"],
)
def test_not_found_complaints_return_closest_foods_from_code(
    chat_store, monkeypatch, first_msg, complaint, display_language, expected_label
):
    if "القوانص" in first_msg:
        _ensure_gizzards_in_lunch(chat_store)
    store, ledger = chat_store, chat_store.ledger
    _, q_reply = _ask(store, monkeypatch, first_msg, display_language=display_language)
    assert ledger.get_pending_food_swap_question() is not None

    state2, reply2 = _follow(
        store, monkeypatch,
        [HumanMessage(content=first_msg), AIMessage(content=q_reply)],
        complaint,
        display_language=display_language,
    )
    assert state2["intent"] == "food_swap"
    assert COACHING_REPLY not in reply2
    actions = state2.get("reply_actions") or []
    assert 1 <= len(actions) <= 3
    labels = [
        (a["label_ar"] if display_language == "ar" else a["label_en"]).lower()
        for a in actions
    ]
    assert any(expected_label.lower() in lbl for lbl in labels)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Matching MAYOS-directed complaints (AR, EN, Franco)
        ("ازاي يعني معندكش الاسمين متعرفش البانيه؟", True),
        ("ازاي معندكش", True),
        ("متعرفش البانيه؟", True),
        ("يعني ايه مش موجود", True),
        ("معقول معندكش بانيه", True),
        ("how come you don't have it?", True),
        ("you don't have chicken?", True),
        ("don't have tuna?", True),
        ("ezay m3ndaksh kebda?", True),
        ("mat3rafsh el baneh?", True),
        # Non-matching: first person, bare general questions, bare msh 3aref / mafeesh
        ("I don't have tuna", False),
        ("I don't know", False),
        ("we don't have rice", False),
        ("يعني ايه كارب؟", False),
        ("مش عارف اختار", False),
        ("معقول؟", False),
        ("مفيش مشكلة", False),
        ("معنديش تونة", False),
        ("msh 3aref", False),
        ("mafeesh", False),
        ("m3ndeesh tuna", False),
    ],
)
def test_not_found_complaint_matching_and_non_matching(text, expected):
    assert food_swap_chat._is_not_found_complaint(text) is expected


@pytest.mark.parametrize(
    ("message", "display_language"),
    [
        ("I don't have tuna", "en"),
        ("يعني ايه كارب؟", "ar"),
        ("معنديش تونة", "ar"),
        ("m3ndeesh tuna", "en"),
    ],
    ids=["en-first-person-neg", "ar-general-question", "ar-first-person-neg", "franco-first-person-neg"],
)
def test_negated_or_general_messages_do_not_trigger_food_swap_when_choose_target_open(
    chat_store, monkeypatch, message, display_language
):
    store, ledger = chat_store, chat_store.ledger
    first_msg = "بدل البيض بحاجةxyz" if display_language == "ar" else "swap eggs for dragonfruit_xyz"
    _, q_reply = _ask(store, monkeypatch, first_msg, display_language=display_language)
    assert ledger.get_pending_food_swap_question() is not None

    state2, _reply2 = _follow(
        store, monkeypatch,
        [HumanMessage(content=first_msg), AIMessage(content=q_reply)],
        message,
        display_language=display_language,
    )
    assert state2["intent"] != "food_swap"
    assert ledger.get_pending_food_swap() is None


def test_franco_open_question_exemption_and_clinical_precedence(chat_store, monkeypatch):
    store, ledger = chat_store, chat_store.ledger

    # 1. With no open question, Franco complaint and Franco typed answer stay clinical (as on master).
    state_no_q_complaint, _ = _ask(store, monkeypatch, "ezay m3ndaksh kebda?")
    assert state_no_q_complaint["intent"] == "clinical_intercept"

    state_no_q_typed, _ = _ask(store, monkeypatch, "3ayez gebna")
    assert state_no_q_typed["intent"] == "clinical_intercept"

    # 2. With an open choose_target question, Franco complaint and Franco typed answer reach food_swap.
    _, q_reply = _ask(store, monkeypatch, "swap eggs for dragonfruit_xyz")
    assert ledger.get_pending_food_swap_question() is not None
    state_complaint, _ = _follow(
        store, monkeypatch,
        [HumanMessage(content="swap eggs for dragonfruit_xyz"), AIMessage(content=q_reply)],
        "ezay m3ndaksh kebda?",
    )
    assert state_complaint["intent"] == "food_swap"
    assert any("liver" in a["label_en"].lower() for a in (state_complaint.get("reply_actions") or []))

    _, q_reply2 = _ask(store, monkeypatch, "swap eggs for dragonfruit_xyz")
    assert ledger.get_pending_food_swap_question() is not None
    state_typed, _ = _follow(
        store, monkeypatch,
        [HumanMessage(content="swap eggs for dragonfruit_xyz"), AIMessage(content=q_reply2)],
        "3ayez gebna",
    )
    assert state_typed["intent"] == "food_swap"
    assert (
        ledger.get_pending_food_swap() is not None
        or ledger.get_pending_food_swap_question() is not None
    )

    # 3. Clinical Franco messages (pure pain, or pain + food word) stay clinical even with a question open.
    for pain_msg in ("rokbety btewga3ny", "rokbety btewga3ny 3ayez tuna"):
        ledger.clear_pending_food_swap()
        ledger.clear_pending_food_swap_question()
        _, q_open = _ask(store, monkeypatch, "swap eggs for dragonfruit_xyz")
        assert ledger.get_pending_food_swap_question() is not None
        state_pain, _ = _follow(
            store, monkeypatch,
            [HumanMessage(content="swap eggs for dragonfruit_xyz"), AIMessage(content=q_open)],
            pain_msg,
        )
        assert state_pain["intent"] == "clinical_intercept"


def test_not_found_complaint_with_no_food_word_repeats_open_question_and_buttons(
    chat_store, monkeypatch
):
    store, ledger = chat_store, chat_store.ledger
    state1, q_reply = _ask(store, monkeypatch, "swap eggs for dragonfruit_xyz")
    orig_labels = [a["label_en"] for a in (state1.get("reply_actions") or [])]
    assert orig_labels

    state2, reply2 = _follow(
        store, monkeypatch,
        [HumanMessage(content="swap eggs for dragonfruit_xyz"), AIMessage(content=q_reply)],
        "how come you don't have it?",
    )
    assert state2["intent"] == "food_swap"
    assert reply2.strip() == q_reply.strip()
    assert [a["label_en"] for a in (state2.get("reply_actions") or [])] == orig_labels
    assert ledger.get_pending_food_swap_question() is not None


# --- Point 4: doubled letters in cheaper-plan request ---


@pytest.mark.parametrize(
    "message",
    [
        "طب خلي الاكل اارخص",
        "ارخصص",
        "أرخصصص",
        "make it cheaperr",
        "arkhasss",
        "قلل تكلفة الأكل",
        "قللل تكلفة الأكل",
    ],
    ids=["ar-double-alef", "ar-double-sad", "ar-triple-sad", "en-cheaperr", "franco-arkhasss", "ar-qallel", "ar-qallell"],
)
def test_budget_request_matches_doubled_letters_and_keeps_real_doubles(message):
    assert _is_nutrition_budget_request(message) is True


@pytest.mark.parametrize(
    "message",
    [
        "متخليهاش ارخص",
        "متخليهاشش اارخص",
        "خفف التمرين",
        "is it cheaper?",
        "don't make it cheaper",
        "don't make it cheaperr",
        "how much does my food cost?",
        "قلل الأكل",
        "نزل الوزن",
        "الفراخ ب 200 جنيه",
    ],
    ids=[
        "ar-neg", "ar-neg-doubled", "ar-workout", "en-is-cheaper", "en-neg",
        "en-neg-doubled", "en-cost-q", "ar-eat-less", "ar-lose-weight", "ar-price",
    ],
)
def test_budget_request_blocks_negations_questions_and_non_budget(message):
    assert _is_nutrition_budget_request(message) is False


# --- Point 5: prompt rule + unverified food library / cheapest-plan guard ---


def test_player_prompt_includes_no_invented_food_facts_rule():
    assert "Food library" in STATIC_SYSTEM_CORE
    assert "already the cheapest" in STATIC_SYSTEM_CORE


def test_guard_replaces_unverified_claims_when_no_tool_ran():
    # 1. Arabic library claim on food-swap context, no tool.
    out_ar_lib = _guard_unverified_food_claims(
        "صدور الفراخ مش موجودة في مكتبة الأكل عندي.",
        "صدور فراخ",
        "ملقتش «صدور بانيه» في مكتبة الأكل.",
        [],
        "ar",
    )
    assert out_ar_lib == _UNVERIFIED_LIBRARY_REPLY_AR

    # 2. English library claim on food-swap context, no tool.
    out_en_lib = _guard_unverified_food_claims(
        "Sorry, chicken breast isn't in the Food library.",
        "what about chicken breast",
        'I couldn\'t find "chicken pane" in the Food library.',
        [],
        "en",
    )
    assert out_en_lib == _UNVERIFIED_LIBRARY_REPLY_EN

    # 3. Arabic already-cheapest claim on budget context, no tool.
    out_ar_cheap = _guard_unverified_food_claims(
        "خطتك بالفعل أرخص حاجة ممكنة دلوقتي.",
        "طب خلي الأكل أرخص",
        "",
        [],
        "ar",
    )
    assert out_ar_cheap == _UNVERIFIED_CHEAPEST_REPLY_AR

    # 4. English already-cheapest claim on budget context, no tool.
    out_en_cheap = _guard_unverified_food_claims(
        "Your meal plan is already the cheapest option available.",
        "can my budget be lower",
        "",
        [],
        "en",
    )
    assert out_en_cheap == _UNVERIFIED_CHEAPEST_REPLY_EN


def test_guard_leaves_reply_alone_when_tool_ran_or_topic_is_unrelated():
    tool_msg = ToolMessage(content="{}", tool_call_id="tc-1", name="get_player_nutrition")
    claim = "Your meal plan is already the cheapest option available."

    # Tool ran -> kept as is.
    assert _guard_unverified_food_claims(claim, "can my budget be lower", "", [tool_msg], "en") == claim

    # Unrelated topic -> kept as is.
    unrelated_reply = "That exercise isn't in the library, try dumbbell press instead."
    assert (
        _guard_unverified_food_claims(
            unrelated_reply,
            "how many sets of bench press should I do?",
            "You have 3 sets of bench press today.",
            [],
            "en",
        )
        == unrelated_reply
    )
