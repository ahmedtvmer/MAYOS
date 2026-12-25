"""Issue #1151: food swaps in chat (Part A), non-repeating budget follow-up (Part B),
and Arabic food names in nutrition replies (Part C).

Everything tested here is deterministic code: no test calls a model.
"""

from __future__ import annotations

import json
from datetime import date

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from agent.assistant_graph import _is_program_change_request, stream_assistant_turn
from database.food_library.builder import NUTRIENTS
from database.food_library.seeding import FoodLibraryPaths, seed_food_library
from database.ledger.nutrition import NutritionPlanVersion
from database.ledger.nutrition_meals import resolve_variant
from service import food_swaps, nutrition
from service.food_budget import weekly_food_cost
from tests.test_808_routing_swaps import (  # noqa: F401 - fixtures used by name
    COACHING_REPLY,
    _scripted,
    _seed_program,
    _turn,
    program_store,
)
from tests.test_food_log_api import _csv

PROFILE = {"age": 30, "height_cm": 180.0, "weight_kg": 90.0, "gender": "male", "weekly_frequency": 3}
SETUP = {
    "sex": "male",
    "daily_activity": "mostly_sitting",
    "screening": {"pregnant_or_breastfeeding": False, "medical_condition": False, "eating_disorder": False},
}
TODAY = date.today().isoformat()


def _ask(store, monkeypatch, message, *, display_language="en"):
    _scripted(monkeypatch, [], default_turn=COACHING_REPLY)
    state = _turn(message)
    state["display_language"] = display_language
    reply = "".join(stream_assistant_turn(state, ledger=store.ledger, store=store))
    return state, reply


def _follow(store, monkeypatch, history, message, *, display_language="en"):
    _scripted(monkeypatch, [], default_turn=COACHING_REPLY)
    state = _turn(message)
    state["display_language"] = display_language
    state["messages"] = [*history, HumanMessage(content=message)]
    reply = "".join(stream_assistant_turn(state, ledger=store.ledger, store=store))
    return state, reply


def _ensure_rice_in_all_meals(store):
    """Put rice in every meal's carb slot, on both days, through the swap code so
    multi-meal and named-meal tests have a deterministic precondition (#10)."""
    ledger = store.ledger
    pf = food_swaps.plan_foods(ledger)
    assert pf["state"] == "ready"
    swaps = [
        {"slot": meal["slot"], "role": "carb", "day_types": [day_type], "food_id": "rice"}
        for day_type, variant in pf["variants"].items()
        for meal in variant["meals"]
        if any(f["role"] == "carb" and f["id"] != "rice" for f in meal["foods"])
    ]
    if swaps:
        res = food_swaps.apply_chat_swaps(ledger, store, pf["plan_id"], swaps)
        assert res["state"] == "applied"
    pf_after = food_swaps.plan_foods(ledger)
    rice = next(f for f in pf_after["foods"] if f["id"] == "rice")
    slots = {occ["slot"] for occ in rice["occurrences"]}
    assert len(slots) >= 2
    return slots


def _plans(ledger):
    return [dict(row) for row in ledger.conn.execute("SELECT * FROM nutrition_plan_versions ORDER BY id")]


def _seed_store(
    program_store,
    tmp_path,
    sources,
    prices_by_id=None,
    allergens_rows=None,
    setup_nutrition=True,
):
    store = program_store
    ledger = store.ledger
    paths = FoodLibraryPaths(*(tmp_path / name for name in (
        "swap_foods.csv", "swap_portions.csv", "swap_curation.csv",
        "swap_recipes.csv", "swap_allergens.csv",
    )))
    _csv(paths.foods, ["id", "name", "category", "source", *NUTRIENTS], [
        {
            **dict.fromkeys(NUTRIENTS, 0),
            "category": row.get("category", "Food"),
            "source": "SR Legacy",
            **{
                k: v for k, v in row.items()
                if k not in (
                    "role", "arabic_name", "aliases_en", "aliases_ar",
                    "portion_label", "portion_grams", "reviewed", "hidden",
                )
            },
        }
        for row in sources
    ])
    _csv(
        paths.curation,
        [
            "id", "display_name", "arabic_name", "aliases_en", "aliases_ar",
            "reviewed", "hidden", "staple_roles", "portion_label", "portion_grams",
        ],
        [
            {
                "id": row["id"],
                "display_name": row["name"],
                "arabic_name": row.get("arabic_name", ""),
                "aliases_en": row.get("aliases_en", ""),
                "aliases_ar": row.get("aliases_ar", ""),
                "reviewed": row.get("reviewed", "true"),
                "hidden": row.get("hidden", "false"),
                "staple_roles": row["role"],
                "portion_label": row.get("portion_label"),
                "portion_grams": row.get("portion_grams"),
            }
            for row in sources
        ],
    )
    _csv(paths.portions, ["food_id", "label", "gram_weight"], [])
    _csv(paths.recipes, ["id", "display_name", "ingredient_fdc_id", "grams"], [])
    _csv(paths.allergens, ["id", "allergens", "reviewed"], allergens_rows or [])
    with store.catalog_locked() as connection:
        seed_food_library(connection, paths)
    ledger.upsert_player_profile(PROFILE)
    if setup_nutrition:
        assert nutrition.setup(ledger, SETUP)["state"] == "ready"
    if prices_by_id is not None:
        rows = [(fid, price, "kg", TODAY, "test list") for fid, price in prices_by_id.items()]
        with store._catalog_lock:
            store.catalog_conn.execute("DELETE FROM food_prices")
            if rows:
                store.catalog_conn.executemany(
                    "INSERT OR REPLACE INTO food_prices (food_id, price_egp, unit, checked_on, source)"
                    " VALUES (?, ?, ?, ?, ?)",
                    rows,
                )
            store._commit_catalog()
    return store


def _default_sources():
    """Breakfast protein is Cooked egg whites (بياض بيض); main protein is Chicken breast (صدور فراخ).
    Alternatives include Chicken gizzards (قوانص فراخ, organ meat id 2706165), Beef liver & Chicken liver,
    Pasta, Tuna, and an allergen-restricted Peanuts protein.
    """
    return [
        {
            "id": "egg_whites", "name": "Cooked egg whites", "arabic_name": "بياض بيض",
            "aliases_en": "egg whites|eggs", "aliases_ar": "بيض|البيض",
            "role": "breakfast_protein", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "chicken_breast", "name": "Chicken breast", "arabic_name": "صدور فراخ",
            "aliases_en": "chicken", "aliases_ar": "فراخ|دجاج",
            "role": "main_protein", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "2706165", "name": "Chicken gizzards", "arabic_name": "قوانص فراخ",
            "aliases_en": "gizzards", "aliases_ar": "قوانص|القوانص",
            "role": "protein", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "tuna", "name": "Canned tuna", "arabic_name": "تونة",
            "aliases_en": "tuna", "aliases_ar": "تونه|تونة",
            "role": "protein", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "baladi_cheese", "name": "Baladi cheese", "arabic_name": "جبنة بلدي",
            "aliases_en": "baladi cheese", "aliases_ar": "جبنه بلدي|جبنة بلدي",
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
            "id": "unreviewed_protein", "name": "Mystery whey", "arabic_name": "واي غير مراجع",
            "aliases_en": "mystery whey", "aliases_ar": "واي غير مراجع",
            "role": "protein", "reviewed": "false", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "salmon", "name": "Baked salmon", "arabic_name": "سلمون",
            "aliases_en": "salmon", "aliases_ar": "سالمون",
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
            "id": "mozzarella", "name": "Mozzarella cheese", "arabic_name": "موتزاريلا",
            "aliases_en": "mozzarella", "aliases_ar": "موتزاريلا",
            "role": "carb", "carbohydrate_g": 50, "energy_kcal": 200,
        },
        {
            "id": "banana", "name": "Banana", "arabic_name": "موز",
            "aliases_en": "banana", "aliases_ar": "موز",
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
def swap_store(program_store, tmp_path):
    prices = {
        "egg_whites": 180.0,
        "chicken_breast": 220.0,
        "2706165": 90.0,
        "tuna": 150.0,
        "baladi_cheese": 170.0,
        "2706153": 120.0,
        "2706154": 110.0,
        "peanut_protein": 100.0,
        "salmon": 400.0,
        "rice": 50.0,
        "pasta": 35.0,
        "mozzarella": 200.0,
        "banana": 30.0,
        "olive_oil": 300.0,
    }
    allergens = [{"id": "peanut_protein", "allergens": "peanuts", "reviewed": "true"}]
    return _seed_store(program_store, tmp_path, _default_sources(), prices, allergens_rows=allergens)


# --- Wordings: Arabic, Franco, English ----------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "بدل البيض بقوانص عشان نرخص الدايت شوية",
        "عايز أبدل البيض بتونة",
        "شيل البيض وحط قوانص علشان السعر",
        "بدل ما آكل بياض بيض خليها قوانص",
        "غيرلي البييض بقوانص",
        "ممكن ابدل الرز بمكرونة لأن الرز غالي",
    ],
    ids=["ar-reason", "ar-want-swap", "ar-remove-put", "ar-instead-of-eating", "ar-typo", "ar-can-reason"],
)
def test_arabic_food_swap_wordings_route_to_food_swap(swap_store, monkeypatch, message):
    state, reply = _ask(swap_store, monkeypatch, message, display_language="ar")
    assert state["intent"] == "food_swap"
    assert state["intent"] not in {"change_help", "exercise_substitution"}
    assert COACHING_REPLY not in reply


@pytest.mark.parametrize(
    "message",
    [
        "badel el beid bel awanes 3ashan nerakhas el diet",
        "3ayez abadel el eggs b tuna",
        "ghayar el roz bel makarona",
        "sheel el beid w hot awanes",
        "badal el ferakh b tuna 3shan arkhas",
    ],
    ids=["franco-reason", "franco-en-mix", "franco-ghayar", "franco-sheel-hot", "franco-partial-reason"],
)
def test_franco_food_swap_wordings_route_to_food_swap(swap_store, monkeypatch, message):
    state, reply = _ask(swap_store, monkeypatch, message)
    assert state["intent"] == "food_swap"
    assert state["intent"] not in {"change_help", "exercise_substitution"}
    assert COACHING_REPLY not in reply
    if "awanes" in message:
        assert "قوانص" in reply
        assert (
            swap_store.ledger.get_pending_food_swap() is not None
            or swap_store.ledger.get_pending_food_swap_question() is not None
        )


@pytest.mark.parametrize(
    "message",
    [
        "swap eggs for gizzards so the diet gets cheaper",
        "replace egg whites with tuna because it's easier",
        "switch out rice to pasta",
        "swap chiken for tuna",
        "change my eggs to gizzards",
    ],
    ids=["en-reason-so", "en-reason-because", "en-switch-out", "en-misspelled", "en-short-possessive"],
)
def test_english_food_swap_wordings_route_to_food_swap(swap_store, monkeypatch, message):
    state, reply = _ask(swap_store, monkeypatch, message)
    assert state["intent"] == "food_swap"
    assert state["intent"] not in {"change_help", "exercise_substitution"}
    assert COACHING_REPLY not in reply


# --- Exercise swaps stay exercise swaps even with an active meal plan ---------


@pytest.mark.parametrize(
    ("message", "allowed_intents"),
    [
        ("swap Incline Dumbbell Press for Dumbbell Press", {"exercise_substitution", "telemetry_intercept"}),
        (
            "بدل Incline Dumbbell Press بـ Dumbbell Press",
            {"exercise_substitution", "telemetry_intercept", "arabic_swap_clarification"},
        ),
        ("badel Incline Dumbbell Press bel Dumbbell Press", {"exercise_substitution", "telemetry_intercept"}),
    ],
    ids=["en-exercise", "ar-exercise", "franco-exercise"],
)
def test_exercise_swaps_stay_exercise_swaps_with_active_meal_plan(
    swap_store, monkeypatch, message, allowed_intents
):
    _seed_program(
        swap_store,
        {"Upper": ["Incline Dumbbell Press", "Chest Fly", "Shoulder Press (Dumbbell)"]},
    )
    state, _reply = _ask(swap_store, monkeypatch, message)
    assert state["intent"] != "food_swap"
    assert state["intent"] in allowed_intents


# --- One meal, several meals, "all of them" -----------------------------------


def test_one_meal_preview_and_yes_saves_exact_preview(swap_store, monkeypatch):
    store, ledger = swap_store, swap_store.ledger
    before_plans = _plans(ledger)

    # Cooked egg whites is only in breakfast.
    state, offer = _ask(store, monkeypatch, "swap eggs for gizzards so the diet gets cheaper")

    assert state["intent"] == "food_swap"
    assert _plans(ledger) == before_plans
    assert "Cooked egg whites" in offer
    assert "Chicken gizzards" in offer
    assert "training days" in offer.lower() and "rest days" in offer.lower()
    assert "kcal" in offer and "protein" in offer
    assert "Weekly food cost" in offer
    actions = state.get("reply_actions") or []
    assert any(a.get("offer_kind") == "food_swap" for a in actions)

    pending = ledger.get_pending_food_swap()
    assert pending is not None
    expected_preview = food_swaps.preview_chat_swaps(ledger, store, pending["swaps"])
    assert expected_preview["state"] == "ready"

    state2, reply2 = _follow(
        store, monkeypatch,
        [HumanMessage(content="swap eggs for gizzards so the diet gets cheaper"), AIMessage(content=offer)],
        "yes",
    )
    assert state2["intent"] == "food_swap"
    assert state2.get("nutrition_updated") is True
    assert ledger.get_pending_food_swap() is None

    plans = _plans(ledger)
    assert len(plans) == len(before_plans) + 1
    saved_payload = json.loads(plans[-1]["meals_json"])
    assert saved_payload == expected_preview["payload"]
    assert weekly_food_cost(ledger, store)["weekly"] == expected_preview["after_weekly"]
    for day_type, expected_tot in expected_preview["day_totals"].items():
        saved_variant = resolve_variant(ledger, plans[-1], saved_payload, day_type)
        assert round(saved_variant["totals"]["calories"]) == expected_tot["after"]["calories"]
        assert round(saved_variant["totals"]["protein_g"]) == expected_tot["after"]["protein_g"]


def test_several_meals_asks_which_meal_and_all_of_them_saves_in_one_transaction(swap_store, monkeypatch):
    store, ledger = swap_store, swap_store.ledger
    _ensure_rice_in_all_meals(store)
    before_plans = _plans(ledger)

    # Rice is in all meals (breakfast, lunch, dinner).
    state, question = _ask(store, monkeypatch, "swap rice for pasta")
    assert state["intent"] == "food_swap"
    actions = state.get("reply_actions") or []
    assert actions
    assert all(a.get("offer_kind") == "food_swap_question" for a in actions)
    answers = [a["answer"] for a in actions]
    assert "meal:all" in answers
    assert ledger.get_pending_food_swap_question() is not None

    # Choose "All of them"
    state2, offer = _follow(
        store, monkeypatch,
        [HumanMessage(content="swap rice for pasta"), AIMessage(content=question)],
        "meal:all",
    )
    assert state2["intent"] == "food_swap"
    assert ledger.get_pending_food_swap() is not None
    pending_swaps = ledger.get_pending_food_swap()["swaps"]
    assert len(pending_swaps) > 1

    # Confirm with Yes -> saves all chosen meals in ONE new plan version.
    state3, _reply = _follow(
        store, monkeypatch,
        [
            HumanMessage(content="swap rice for pasta"),
            AIMessage(content=question),
            HumanMessage(content="meal:all"),
            AIMessage(content=offer),
        ],
        "yes",
    )
    assert state3.get("nutrition_updated") is True
    plans = _plans(ledger)
    assert len(plans) == len(before_plans) + 1
    saved_payload = json.loads(plans[-1]["meals_json"])
    for day_type in ("training_day", "rest_day"):
        variant = resolve_variant(ledger, plans[-1], saved_payload, day_type)
        carb_ids = {f["id"] for m in variant["meals"] for f in m["foods"] if f["role"] == "carb"}
        assert carb_ids == {"pasta"}


def test_no_cancels_changed_plan_is_stale_and_unrelated_drops_offer(swap_store, monkeypatch):
    store, ledger = swap_store, swap_store.ledger
    before_plans = _plans(ledger)

    # 1. No saves nothing.
    _, offer = _ask(store, monkeypatch, "swap eggs for tuna")
    state_no, reply_no = _follow(
        store, monkeypatch,
        [HumanMessage(content="swap eggs for tuna"), AIMessage(content=offer)],
        "no",
    )
    assert _plans(ledger) == before_plans
    assert state_no.get("nutrition_updated") is not True
    assert "cancelled" in reply_no.lower()
    assert ledger.get_pending_food_swap() is None

    # 2. Unrelated message drops the offer.
    _, offer2 = _ask(store, monkeypatch, "swap eggs for tuna")
    assert ledger.get_pending_food_swap() is not None
    _follow(
        store, monkeypatch,
        [HumanMessage(content="swap eggs for tuna"), AIMessage(content=offer2)],
        "how much water should I drink?",
    )
    assert ledger.get_pending_food_swap() is None

    # 3. Changed plan saves nothing.
    _, offer3 = _ask(store, monkeypatch, "swap eggs for tuna")
    active = ledger.get_active_nutrition_plan()
    with ledger.ledger_transaction(immediate=True):
        ledger.save_nutrition_plan(NutritionPlanVersion(
            goal=active["goal"], reason={"code": "player"}, intensity=active["intensity"],
            daily_activity=active["daily_activity"], targets=json.loads(active["targets_json"]),
            author="Player", provenance="player_consented",
        ))
    plans_after_edit = _plans(ledger)
    state_stale, reply_stale = _follow(
        store, monkeypatch,
        [HumanMessage(content="swap eggs for tuna"), AIMessage(content=offer3)],
        "yes",
    )
    assert "changed" in reply_stale.lower()
    assert state_stale.get("nutrition_updated") is not True
    assert _plans(ledger) == plans_after_edit


# --- Unclear target, disallowed target, unpriced, not in plan, no plan, coach, organ meat ---


def test_ambiguous_target_asks_with_up_to_3_buttons(swap_store, monkeypatch):
    store, ledger = swap_store, swap_store.ledger
    # "liver" matches both Beef liver and Chicken liver equally.
    state, reply = _ask(store, monkeypatch, "swap eggs for liver")
    assert state["intent"] == "food_swap"
    actions = state.get("reply_actions") or []
    assert 2 <= len(actions) <= 3
    labels = {a["label_en"] for a in actions}
    assert {"Beef liver", "Chicken liver"} <= labels
    assert ledger.get_pending_food_swap_question() is not None

    # Picking one button starts the Part A offer.
    state2, offer = _follow(
        store, monkeypatch,
        [HumanMessage(content="swap eggs for liver"), AIMessage(content=reply)],
        actions[0]["answer"],
    )
    assert state2["intent"] == "food_swap"
    assert ledger.get_pending_food_swap() is not None
    assert "Reply yes" in offer


def test_disallowed_targets_explain_why_and_offer_cheapest_alternatives(swap_store, monkeypatch):
    store, ledger = swap_store, swap_store.ledger

    # 1. Wrong part (pasta is carb, eggs is protein).
    state_part, reply_part = _ask(store, monkeypatch, "swap eggs for pasta")
    assert state_part["intent"] == "food_swap"
    assert "part of the meal" in reply_part.lower()
    actions = state_part.get("reply_actions") or []
    assert 1 <= len(actions) <= 3
    # MAYOS suggestions respect meal role (no main_protein chicken_breast for breakfast)
    # and never suggest organ meats over the weekly limit: cheapest allowed before peanut allergy
    # is Peanut powder (100 EGP/kg), followed by Canned tuna (150 EGP/kg).
    suggested_labels = [a["label_en"] for a in actions]
    assert actions[0]["label_en"] == "Peanut powder"
    assert "Canned tuna" in suggested_labels
    assert "Chicken gizzards" not in suggested_labels
    assert "Chicken breast" not in suggested_labels

    # 2. Restricted (peanut allergy): Peanut powder is absent, Canned tuna is present,
    #    and order matches cheapest_allowed_for_part in ascending portion cost (#5).
    setup = ledger.get_meal_setup()
    setup["restrictions"]["allergies"] = ["peanuts"]
    ledger.save_meal_setup(setup)
    state_rest, reply_rest = _ask(store, monkeypatch, "swap eggs for peanuts")
    assert state_rest["intent"] == "food_swap"
    assert "restriction" in reply_rest.lower()
    rest_actions = state_rest.get("reply_actions") or []
    assert 1 <= len(rest_actions) <= 3
    rest_labels = [a["label_en"] for a in rest_actions]
    assert "Peanut powder" not in rest_labels
    assert "Canned tuna" in rest_labels
    pf_rest = food_swaps.plan_foods(ledger)
    first_meal = next(
        m for m in next(iter(pf_rest["variants"].values()))["meals"] if m["slot"] == "breakfast"
    )
    expected_alts = food_swaps.cheapest_allowed_for_part(
        ledger, store, first_meal, "protein", "egg_whites", setup["restrictions"], limit=3
    )
    assert rest_labels == [a["name"] for a in expected_alts]
    costs = [a["cost"] for a in expected_alts if a["cost"] is not None]
    assert costs == sorted(costs)

    # 3. Unreviewed / incomplete data returns 'unavailable', never 'restricted' (#7).
    state_unavail, reply_unavail = _ask(store, monkeypatch, "swap eggs for mystery whey")
    assert state_unavail["intent"] == "food_swap"
    assert "complete data" in reply_unavail.lower()
    assert "restriction" not in reply_unavail.lower()

    # 4. Not found.
    state_nf, reply_nf = _ask(store, monkeypatch, "swap eggs for dragonfruit_xyz")
    assert state_nf["intent"] == "food_swap"
    assert "couldn't find" in reply_nf.lower()
    assert 1 <= len(state_nf.get("reply_actions") or []) <= 3


def test_unpriced_food_says_plainly_which_price_is_missing(swap_store, monkeypatch):
    store = swap_store
    with store._catalog_lock:
        store.catalog_conn.execute("DELETE FROM food_prices WHERE food_id = 'tuna'")
        store._commit_catalog()

    state, offer = _ask(store, monkeypatch, "swap eggs for tuna")
    assert state["intent"] == "food_swap"
    assert "no price yet" in offer.lower()
    assert "Canned tuna" in offer


def test_food_not_in_plan_asks_which_plan_food(swap_store, monkeypatch):
    state, reply = _ask(swap_store, monkeypatch, "swap salmon for tuna")
    assert state["intent"] == "food_swap"
    assert "salmon" in reply.lower()
    assert "planned meals" in reply.lower()


def test_no_plan_and_meals_off_use_existing_nutrition_texts(program_store, tmp_path, monkeypatch):
    store = _seed_store(
        program_store, tmp_path, _default_sources(), prices_by_id={}, setup_nutrition=False
    )
    # 1. No active Nutrition plan.
    state, reply = _ask(store, monkeypatch, "swap eggs for gizzards")
    assert state["intent"] == "food_swap"
    assert "don't have a Nutrition plan yet" in reply

    # 2. Meals off.
    assert nutrition.setup(store.ledger, SETUP)["state"] == "ready"
    store.ledger.set_nutrition_meal_preference(False)
    state2, reply2 = _ask(store, monkeypatch, "بدل البيض بقوانص", display_language="ar")
    assert state2["intent"] == "food_swap"
    assert "الوجبات المخططة مقفولة" in reply2


def test_coach_authority_returns_existing_refusal_only(swap_store, monkeypatch):
    monkeypatch.setattr(
        nutrition, "coach_holds_nutrition_authority", lambda *_args, **_kwargs: True
    )
    state, reply = _ask(swap_store, monkeypatch, "swap eggs for gizzards")
    assert state["intent"] == "food_swap"
    assert "Your Coach controls your Nutrition plan" in reply
    assert not state.get("reply_actions")
    assert swap_store.ledger.get_pending_food_swap() is None


def test_organ_meat_weekly_warning_and_one_meal_note(swap_store, monkeypatch):
    store, ledger = swap_store, swap_store.ledger
    # Swapping eggs for gizzards updates both menus -> 7 days/week (> 2):
    # warns with MAYOS advice, gout/uric acid/cholesterol sentence, no pregnancy line, still allows saving.
    _, offer1 = _ask(store, monkeypatch, "swap eggs for gizzards")
    assert "7 days a week" in offer1
    assert "MAYOS advises at most 2 days a week" in offer1
    assert "gout" in offer1.lower() and "cholesterol" in offer1.lower()
    assert "pregnancy" not in offer1.lower()
    assert "1 meal a day" not in offer1  # weekly warning replaces 1-meal-a-day note
    assert ledger.get_pending_food_swap() is not None

    state_yes, _ = _follow(
        store, monkeypatch,
        [HumanMessage(content="swap eggs for gizzards"), AIMessage(content=offer1)],
        "yes",
    )
    assert state_yes.get("nutrition_updated") is True

    # Swapping chicken breast for beef liver also warns AND adds pregnancy line (still one warning).
    state2, q = _ask(store, monkeypatch, "swap chicken breast for beef liver at lunch")
    assert state2["intent"] == "food_swap"
    assert "7 days a week" in q
    assert "pregnancy" in q.lower()
    assert "1 meal a day" not in q

    # When only the 1-meal-a-day limit is passed (days <= 2), the 1-meal-a-day note shows instead.
    from agent.food_swap_chat import _organ_meat_warning_text

    note_en = _organ_meat_warning_text(
        {"organ_meat_over_days": False, "organ_meat_over_limit": True}, "en"
    )
    assert note_en is not None and "1 meal a day" in note_en and "allowed" in note_en.lower()
    note_ar = _organ_meat_warning_text(
        {"organ_meat_over_days": True, "organ_meat_days_per_week": 7, "organ_meat_is_liver": True}, "ar"
    )
    assert note_ar is not None and "نصيحة MAYOS" in note_ar and "يومين في الأسبوع" in note_ar and "الحمل" in note_ar


def test_arabic_food_guard_never_routes_to_change_help(swap_store, monkeypatch):
    assert _is_program_change_request("بدل البيض بقوانص عشان نرخص الدايت شوية") is False
    assert _is_program_change_request("عايز أبدل أكلة في الدايت") is False
    assert _is_program_change_request("بدل البنش بريس بـ دامبل") is True

    state, reply = _ask(swap_store, monkeypatch, "عايز أبدل أكلة في الدايت", display_language="ar")
    assert state["intent"] == "food_swap"
    assert state["intent"] != "change_help"
    assert "تقصد تبدّل أنهي أكلة" in reply


# --- Part B: budget reply must not repeat itself ------------------------------


def test_budget_unchanged_never_repeats_across_four_turns_and_buttons_stay_live(program_store, tmp_path, monkeypatch):
    # Test Part B's "unchanged" fallback: with balanced swaps off, slight_drift fails
    # strict fit_error (so budget_preview is unchanged) while staying within 15%
    # day kcal/protein drift; extreme_drift is cheaper still but moves >15% so Part B skips it.
    monkeypatch.setenv("BALANCED_SWAPS_ENABLED", "0")
    sources = [
        {
            "id": "protein", "name": "Chicken breast", "arabic_name": "صدور فراخ",
            "role": "protein", "protein_g": 20, "fat_g": 4, "energy_kcal": 116,
        },
        {
            "id": "slight_drift", "name": "Turkey mince", "arabic_name": "تركي مفروم",
            "role": "protein", "protein_g": 17, "fat_g": 8, "energy_kcal": 140,
        },
        {
            "id": "extreme_drift", "name": "Fatty sausage", "arabic_name": "سجق دهني",
            "role": "protein", "protein_g": 5, "fat_g": 40, "energy_kcal": 380,
        },
        {
            "id": "carb", "name": "Rice", "arabic_name": "رز",
            "role": "carb", "carbohydrate_g": 50, "energy_kcal": 200,
        },
        {
            "id": "fat", "name": "Olive oil", "arabic_name": "زيت زيتون",
            "role": "vegetable_fat", "fat_g": 100, "energy_kcal": 900,
            "portion_label": "local portion", "portion_grams": 1,
        },
    ]
    prices = {"protein": 250.0, "slight_drift": 50.0, "extreme_drift": 10.0, "carb": 50.0, "fat": 200.0}
    store = _seed_store(program_store, tmp_path, sources, prices)

    # Turn 1: unchanged budget reply.
    state1, reply1 = _ask(store, monkeypatch, "make it cheaper")
    assert state1["intent"] == "nutrition_budget"
    assert "couldn't find a cheaper swap" in reply1

    # Turn 2: Player disagrees -> concrete options with buttons; skips >15% drift Fatty sausage.
    preview_calls = 0
    real_preview = food_swaps.preview_chat_swaps

    def counting_preview(*args, **kwargs):
        nonlocal preview_calls
        preview_calls += 1
        return real_preview(*args, **kwargs)

    monkeypatch.setattr(food_swaps, "preview_chat_swaps", counting_preview)
    state2, reply2 = _follow(
        store, monkeypatch,
        [HumanMessage(content="make it cheaper"), AIMessage(content=reply1)],
        "no, it can be cheaper, let's think together",
    )
    assert preview_calls <= 3
    assert state2["intent"] == "nutrition_budget"
    assert reply2 != reply1
    assert "Chicken breast" in reply2 and "Turkey mince" in reply2
    assert "Fatty sausage" not in reply2
    assert "kcal" in reply2 and "protein" in reply2
    actions2 = state2.get("reply_actions") or []
    assert actions2 and actions2[0]["offer_kind"] == "food_swap_question"

    # Turn 3: asking again returns distinct text AND live buttons.
    state3, reply3 = _follow(
        store, monkeypatch,
        [
            HumanMessage(content="make it cheaper"),
            AIMessage(content=reply1),
            HumanMessage(content="no, it can be cheaper, let's think together"),
            AIMessage(content=reply2),
        ],
        "make it cheaper",
    )
    assert state3["intent"] == "nutrition_budget"
    assert reply3 != reply1 and reply3 != reply2
    actions3 = state3.get("reply_actions") or []
    assert actions3 and actions3[0]["offer_kind"] == "food_swap_question"

    # Tapping a button after Turn 3 starts the Part A swap offer (#5).
    state_tap, offer = _follow(
        store, monkeypatch,
        [
            HumanMessage(content="make it cheaper"),
            AIMessage(content=reply1),
            HumanMessage(content="no, it can be cheaper, let's think together"),
            AIMessage(content=reply2),
            HumanMessage(content="make it cheaper"),
            AIMessage(content=reply3),
        ],
        actions3[0]["answer"],
    )
    assert state_tap["intent"] == "food_swap"
    assert store.ledger.get_pending_food_swap() is not None
    assert "Reply yes" in offer

    # Turn 4: asking a fourth time in a row does not repeat Turn 3 or Turn 1 (#5).
    store.ledger.clear_pending_food_swap()
    state4, reply4 = _follow(
        store, monkeypatch,
        [
            HumanMessage(content="make it cheaper"),
            AIMessage(content=reply1),
            HumanMessage(content="no, it can be cheaper, let's think together"),
            AIMessage(content=reply2),
            HumanMessage(content="make it cheaper"),
            AIMessage(content=reply3),
        ],
        "make it cheaper",
    )
    assert state4["intent"] == "nutrition_budget"
    assert reply4 != reply1 and reply4 != reply2 and reply4 != reply3


def test_budget_third_turn_without_options_does_not_mention_buttons(program_store, tmp_path, monkeypatch):
    sources = [
        {
            "id": "protein", "name": "Chicken breast", "arabic_name": "صدور فراخ",
            "role": "protein", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "carb", "name": "Rice", "arabic_name": "رز",
            "role": "carb", "carbohydrate_g": 50, "energy_kcal": 200,
        },
        {
            "id": "fat", "name": "Olive oil", "arabic_name": "زيت زيتون",
            "role": "vegetable_fat", "fat_g": 100, "energy_kcal": 900,
            "portion_label": "local portion", "portion_grams": 1,
        },
    ]
    prices = {"protein": 200.0, "carb": 50.0, "fat": 200.0}
    store = _seed_store(program_store, tmp_path, sources, prices)

    _, r1 = _ask(store, monkeypatch, "make it cheaper")
    _, r2 = _follow(store, monkeypatch, [HumanMessage(content="make it cheaper"), AIMessage(content=r1)], "make it cheaper")
    s3, r3 = _follow(
        store, monkeypatch,
        [HumanMessage(content="make it cheaper"), AIMessage(content=r1),
         HumanMessage(content="make it cheaper"), AIMessage(content=r2)],
        "make it cheaper",
    )
    assert not s3.get("reply_actions")
    assert "tap" not in r3.lower() and "button" not in r3.lower()
    assert "still can't find a cheaper swap that fits" in r3.lower()
    assert r3 != r1 and r3 != r2

    # Fourth turn in a row with no options also differs from Turn 3 and Turn 1 (#5).
    s4, r4 = _follow(
        store, monkeypatch,
        [HumanMessage(content="make it cheaper"), AIMessage(content=r1),
         HumanMessage(content="make it cheaper"), AIMessage(content=r2),
         HumanMessage(content="make it cheaper"), AIMessage(content=r3)],
        "make it cheaper",
    )
    assert not s4.get("reply_actions")
    assert r4 != r1 and r4 != r2 and r4 != r3


def test_budget_followup_with_nothing_cheaper_points_to_unpriced_foods(program_store, tmp_path, monkeypatch):
    sources = [
        {
            "id": "protein", "name": "Chicken breast", "arabic_name": "صدور فراخ",
            "role": "protein", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "carb", "name": "Rice", "arabic_name": "رز",
            "role": "carb", "carbohydrate_g": 50, "energy_kcal": 200,
        },
        {
            "id": "fat", "name": "Olive oil", "arabic_name": "زيت زيتون",
            "role": "vegetable_fat", "fat_g": 100, "energy_kcal": 900,
            "portion_label": "local portion", "portion_grams": 1,
        },
    ]
    # Leave fat unpriced, and no cheaper protein/carb alternatives exist.
    prices = {"protein": 200.0, "carb": 50.0}
    store = _seed_store(program_store, tmp_path, sources, prices)

    _, reply1 = _ask(store, monkeypatch, "خليها أرخص", display_language="ar")
    assert "ملقتش بديل أرخص" in reply1
    assert "زيت زيتون" in reply1

    _, reply2 = _follow(
        store, monkeypatch,
        [HumanMessage(content="خليها أرخص"), AIMessage(content=reply1)],
        "لا ينفع تبقى أرخص، تعالى نفكر سوا",
        display_language="ar",
    )
    assert reply2 != reply1
    assert "مفيش بديل أرخص" in reply2
    assert "زيت زيتون" in reply2


# --- Part C: Arabic food names ------------------------------------------------


def test_part_c_arabic_names_in_cost_budget_and_food_swap_preview(swap_store, monkeypatch):
    store = swap_store
    # Leave olive oil unpriced so it shows up in the unpriced list.
    with store._catalog_lock:
        store.catalog_conn.execute("DELETE FROM food_prices WHERE food_id = 'olive_oil'")
        store._commit_catalog()

    # 1. Weekly cost answer in Arabic uses arabic_name for unpriced food.
    _, cost_reply = _ask(store, monkeypatch, "هصرف كام في الأسبوع على الأكل؟", display_language="ar")
    assert "زيت زيتون" in cost_reply
    assert "Olive oil" not in cost_reply

    # 2. Budget preview in Arabic uses arabic_name for old, new, and unpriced foods.
    _, budget_reply = _ask(store, monkeypatch, "خليها أرخص", display_language="ar")
    assert "قوانص فراخ" in budget_reply or "مكرونة" in budget_reply
    assert "زيت زيتون" in budget_reply
    assert "Olive oil" not in budget_reply
    store.ledger.clear_pending_nutrition_budget()

    # 3. Food swap preview in Arabic uses arabic_name.
    _, swap_reply = _ask(store, monkeypatch, "بدل البيض بقوانص عشان نرخص الدايت شوية", display_language="ar")
    assert "بياض بيض" in swap_reply
    assert "قوانص فراخ" in swap_reply
    assert "Cooked egg whites" not in swap_reply
    assert "Chicken gizzards" not in swap_reply


# --- Correction round 1 tests (#1–#8 and Small) -------------------------------


def test_arabic_split_points_handle_ba_in_source_and_target(swap_store, monkeypatch):
    # #1: «بدل بياض بيض بتونة» must split as («بياض بيض», «تونة»), not («بياض», «يض بتونة»).
    state1, reply1 = _ask(swap_store, monkeypatch, "بدل بياض بيض بتونة", display_language="ar")
    assert state1["intent"] == "food_swap"
    assert "بياض بيض" in reply1 and "تونة" in reply1
    assert swap_store.ledger.get_pending_food_swap() is not None
    swap_store.ledger.clear_pending_food_swap()

    # #1: «بدل الفراخ ببيض» (target starts with ب after preposition ب).
    state2, reply2 = _ask(swap_store, monkeypatch, "بدل الفراخ ببيض", display_language="ar")
    assert state2["intent"] == "food_swap"
    assert "صدور فراخ" in reply2 and "بياض بيض" in reply2
    swap_store.ledger.clear_pending_food_swap()
    swap_store.ledger.clear_pending_food_swap_question()

    # #1: target itself has a word starting with ب («جبنة بلدي»).
    state3, reply3 = _ask(swap_store, monkeypatch, "بدل بياض بيض بجبنة بلدي", display_language="ar")
    assert state3["intent"] == "food_swap"
    assert "بياض بيض" in reply3 and "جبنة بلدي" in reply3
    assert swap_store.ledger.get_pending_food_swap() is not None


@pytest.mark.parametrize(
    ("message", "display_language", "expected_slot"),
    [
        ("swap rice for pasta at lunch", "en", "lunch"),
        ("swap rice for pasta for dinner", "en", "dinner"),
        ("بدل الرز بمكرونة في الغدا", "ar", "lunch"),
        ("badel el roz bel makarona fel ghada", "en", "lunch"),
    ],
    ids=["en-at-lunch", "en-for-dinner", "ar-lunch", "franco-lunch"],
)
def test_meal_in_sentence_skips_which_meal_question(
    swap_store, monkeypatch, message, display_language, expected_slot
):
    # #2 / #10: Ensure rice is in at least two meals including the named one.
    slots = _ensure_rice_in_all_meals(swap_store)
    assert expected_slot in slots
    state, offer = _ask(swap_store, monkeypatch, message, display_language=display_language)
    assert state["intent"] == "food_swap"
    assert swap_store.ledger.get_pending_food_swap_question() is None
    pending = swap_store.ledger.get_pending_food_swap()
    assert pending is not None
    assert len(pending["swaps"]) == 1
    assert pending["swaps"][0]["slot"] == expected_slot
    assert "→" in offer


def test_meal_in_sentence_when_food_not_in_that_meal_asks_among_actual_meals(swap_store, monkeypatch):
    # #2: Cooked egg whites is only in breakfast, not dinner.
    state, reply = _ask(swap_store, monkeypatch, "swap eggs for tuna at dinner")
    assert state["intent"] == "food_swap"
    assert "isn't in dinner" in reply.lower()
    actions = state.get("reply_actions") or []
    assert actions and actions[0]["answer"] == "meal:breakfast"
    assert swap_store.ledger.get_pending_food_swap_question() is not None


def test_ambiguous_plan_source_asks_which_plan_food_then_continues(program_store, tmp_path, monkeypatch):
    # #3: Two different plan foods both match "chicken" equally (breakfast vs main).
    sources = [
        {
            "id": "chicken_egg", "name": "Chicken sausage", "arabic_name": "سجق فراخ",
            "aliases_en": "chicken", "role": "breakfast_protein",
            "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "chicken_breast", "name": "Chicken breast", "arabic_name": "صدور فراخ",
            "aliases_en": "chicken", "role": "main_protein",
            "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "tuna", "name": "Canned tuna", "arabic_name": "تونة",
            "role": "protein", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "rice", "name": "Rice", "arabic_name": "رز",
            "role": "carb", "carbohydrate_g": 50, "energy_kcal": 200,
        },
        {
            "id": "olive_oil", "name": "Olive oil", "arabic_name": "زيت زيتون",
            "role": "vegetable_fat", "fat_g": 100, "energy_kcal": 900,
            "portion_label": "local portion", "portion_grams": 1,
        },
    ]
    prices = {"chicken_egg": 150.0, "chicken_breast": 200.0, "tuna": 120.0, "rice": 50.0, "olive_oil": 300.0}
    store = _seed_store(program_store, tmp_path, sources, prices)

    state, question = _ask(store, monkeypatch, "swap chicken for tuna")
    assert state["intent"] == "food_swap"
    actions = state.get("reply_actions") or []
    assert len(actions) == 2
    assert {a["label_en"] for a in actions} == {"Chicken sausage", "Chicken breast"}
    assert store.ledger.get_pending_food_swap_question()["mode"] == "choose_source"

    # Pick Chicken sausage (1 meal: breakfast) -> continues straight to offer with tuna.
    sausage_btn = next(a for a in actions if a["label_en"] == "Chicken sausage")
    state2, offer = _follow(
        store, monkeypatch,
        [HumanMessage(content="swap chicken for tuna"), AIMessage(content=question)],
        sausage_btn["answer"],
    )
    assert state2["intent"] == "food_swap"
    assert store.ledger.get_pending_food_swap() is not None
    assert "Chicken sausage" in offer and "Canned tuna" in offer


@pytest.mark.parametrize(
    ("message", "expected_not_intent"),
    [
        ("خلي الأكل أرخص من غير ما تقلل البروتين", "food_swap"),
        ("عايز وجبة من غير فراخ", "food_swap"),
        ("هي الدهون بتتغير ازاي", "food_swap"),
        ("بدل يوم الصدر بيوم الضهر", "food_swap"),
        ("غير صدر بضهر", "food_swap"),
        ("swap leg day for back day", "food_swap"),
        ("change my back to legs", "food_swap"),
        ("change my goal to fat loss", "food_swap"),
        ("change breakfast to 7 am", "food_swap"),
    ],
    ids=[
        "ar-budget-without", "ar-meal-without", "ar-fat-question",
        "ar-chest-back-day", "ar-chest-back", "en-leg-back-day",
        "en-back-legs", "en-goal-fat-loss", "en-breakfast-time",
    ],
)
def test_non_food_swap_requests_stay_off_food_swap_route(swap_store, monkeypatch, message, expected_not_intent):
    # #4a & #4b: none of these may route to food_swap.
    state, _reply = _ask(swap_store, monkeypatch, message)
    assert state["intent"] != expected_not_intent


def test_whole_diet_and_budget_without_take_expected_routes(swap_store, monkeypatch):
    # #4a: budget with «من غير» keeps nutrition_budget.
    state_budget, _ = _ask(swap_store, monkeypatch, "خلي الأكل أرخص من غير ما تقلل البروتين", display_language="ar")
    assert state_budget["intent"] == "nutrition_budget"

    # #4: whole-diet change never hits change_help; asks one short question with the 3 options.
    for phrase in ("غير خطة الأكل", "غيرلي الدايت كله"):
        assert _is_program_change_request(phrase) is False
        state_wd, reply_wd = _ask(swap_store, monkeypatch, phrase, display_language="ar")
        assert state_wd["intent"] == "food_swap"
        assert state_wd["intent"] != "change_help"
        assert "بدل X بـ Y" in reply_wd and "خلي الأكل أرخص" in reply_wd and "خطة أكل جديدة" in reply_wd

    # #4c: training program requests stay program change requests.
    assert _is_program_change_request("غيرلي التمرين عشان الدايت") is True
    assert _is_program_change_request("غير خطة التمرين") is True
    assert _is_program_change_request("بدل البيض بقوانص") is False


def test_restrictions_changed_refuses_preview_and_save(swap_store, monkeypatch):
    # #8: changing food restrictions after meals were built blocks both preview and save.
    store, ledger = swap_store, swap_store.ledger
    # Swap breakfast eggs -> peanuts before adding peanut allergy, or add an allergy that blocks an active plan food.
    _, offer = _ask(store, monkeypatch, "swap eggs for peanuts")
    assert ledger.get_pending_food_swap() is not None
    state_yes, _ = _follow(
        store, monkeypatch,
        [HumanMessage(content="swap eggs for peanuts"), AIMessage(content=offer)],
        "yes",
    )
    assert state_yes.get("nutrition_updated") is True

    # Now enable peanut allergy so meals_still_allowed becomes False.
    setup = ledger.get_meal_setup()
    setup["restrictions"]["allergies"] = ["peanuts"]
    ledger.save_meal_setup(setup)

    preview = food_swaps.preview_chat_swaps(
        ledger, store, [{"slot": "breakfast", "role": "protein", "food_id": "tuna"}]
    )
    assert preview["state"] == "restrictions_changed"

    active = ledger.get_active_nutrition_plan()
    saved = food_swaps.apply_chat_swaps(
        ledger, store, active["id"], [{"slot": "breakfast", "role": "protein", "food_id": "tuna"}]
    )
    assert saved["state"] == "restrictions_changed"


def test_franco_alias_moz_wins_over_mozzarella_prefix(swap_store, monkeypatch):
    # Small / #6: Franco message gets an Arabic reply; "moz" resolves to Banana (موز), not Mozzarella.
    slots = _ensure_rice_in_all_meals(swap_store)
    assert "lunch" in slots
    state, offer = _ask(swap_store, monkeypatch, "badel el roz b moz fel ghada")
    assert state["intent"] == "food_swap"
    assert "→ موز" in offer
    assert "موتزاريلا" not in offer


def test_franco_symptom_still_clinical_intercept_and_ordinary_franco_refused(swap_store, monkeypatch):
    # #2: Franco food swap + symptom must still hit clinical_intercept.
    for msg in (
        "badel el beid bel awanes 3ashan rokbety wag3any",
        "badal el ferakh b tuna 3ashan sedry byewga3ny",
    ):
        state, _ = _ask(swap_store, monkeypatch, msg)
        assert state["intent"] == "clinical_intercept"

    # #2: Ordinary Franco sentence still gets today's input-language refusal.
    state_ord, _ = _ask(swap_store, monkeypatch, "3ayez a3raf a3mel eh fel gym")
    assert state_ord["intent"] == "clinical_intercept"


def test_franco_food_swap_semantic_guard_exemption(swap_store, monkeypatch):
    import agent.assistant_graph as assistant_graph

    monkeypatch.setattr(
        assistant_graph, "evaluate_clinical_semantic_guard", lambda *_args, **_kwargs: (True, 0.9)
    )

    state_ok, _ = _ask(
        swap_store, monkeypatch, "badel el beid bel awanes 3ashan nerakhas el diet"
    )
    assert state_ok["intent"] == "food_swap"

    for msg in (
        "badel el beid bel awanes 3ashan ana ta3ban awy",
        "badel el beid bel awanes because my knee feels weird",
        "badel el beid bel awanes ana ta3ban",
    ):
        state_clin, _ = _ask(swap_store, monkeypatch, msg)
        assert state_clin["intent"] == "clinical_intercept"


def test_every_franco_food_alias_key_is_found():
    from agent.food_swap_chat import (
        _FRANCO_FOOD_ALIASES,
        _franco_priority_queries,
        _lookup_franco_alias,
    )

    for key, expected in _FRANCO_FOOD_ALIASES.items():
        assert _lookup_franco_alias(key) == expected
        assert _franco_priority_queries(key) == list(expected)


def test_chicken_legs_is_not_blocked_as_muscle_word(program_store, tmp_path, monkeypatch):
    # #7: "chicken legs" has a poultry word so it is allowed as a food swap.
    sources = [
        {
            "id": "chicken_legs", "name": "Chicken legs", "arabic_name": "وراك فراخ",
            "role": "breakfast_protein", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "tuna", "name": "Canned tuna", "arabic_name": "تونة",
            "role": "main_protein", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128,
        },
        {
            "id": "rice", "name": "Rice", "arabic_name": "رز",
            "role": "carb", "carbohydrate_g": 50, "energy_kcal": 200,
        },
        {
            "id": "olive_oil", "name": "Olive oil", "arabic_name": "زيت زيتون",
            "role": "vegetable_fat", "fat_g": 100, "energy_kcal": 900,
            "portion_label": "local portion", "portion_grams": 1,
        },
    ]
    prices = {"chicken_legs": 180.0, "tuna": 150.0, "rice": 50.0, "olive_oil": 300.0}
    store = _seed_store(program_store, tmp_path, sources, prices)

    state, reply = _ask(store, monkeypatch, "swap chicken legs for tuna at breakfast")
    assert state["intent"] == "food_swap"
    assert "Chicken legs" in reply and "Canned tuna" in reply


def test_kidney_protein_cap_blocks_player_swap_and_filters_suggestions(program_store, tmp_path, monkeypatch):
    # #6: Kidney condition sets a daily protein cap; swaps exceeding it are refused in preview and save,
    # and MAYOS suggestions skip foods that would exceed the cap.
    sources = [
        {
            "id": "lean_base", "name": "Egg whites", "arabic_name": "بياض بيض",
            "role": "breakfast_protein", "protein_g": 10, "fat_g": 5, "energy_kcal": 150,
        },
        {
            "id": "safe_prot", "name": "Cottage cheese", "arabic_name": "جبنة قريش",
            "role": "protein", "protein_g": 10, "fat_g": 5, "energy_kcal": 150,
        },
        {
            "id": "high_prot", "name": "Pure whey isolate", "arabic_name": "واي ايزوليت",
            "role": "protein", "protein_g": 80, "fat_g": 1, "energy_kcal": 350,
        },
        {
            "id": "rice", "name": "Rice", "arabic_name": "رز",
            "role": "carb", "carbohydrate_g": 50, "energy_kcal": 200,
        },
        {
            "id": "olive_oil", "name": "Olive oil", "arabic_name": "زيت زيتون",
            "role": "vegetable_fat", "fat_g": 100, "energy_kcal": 900,
            "portion_label": "local portion", "portion_grams": 1,
        },
    ]
    prices = {"lean_base": 200.0, "high_prot": 20.0, "safe_prot": 100.0, "rice": 50.0, "olive_oil": 300.0}
    store = _seed_store(program_store, tmp_path, sources, prices)
    ledger = store.ledger

    # Ensure breakfast has lean_base on every day type before patching the cap (#7).
    pf = food_swaps.plan_foods(ledger)
    if any(
        any(f["role"] == "protein" and f["id"] != "lean_base" for f in m["foods"])
        for v in pf["variants"].values()
        for m in v["meals"]
        if m["slot"] == "breakfast"
    ):
        res = food_swaps.apply_chat_swaps(
            ledger, store, pf["plan_id"], [{"slot": "breakfast", "role": "protein", "food_id": "lean_base"}]
        )
        assert res["state"] == "applied"
        pf = food_swaps.plan_foods(ledger)
    for variant in pf["variants"].values():
        b_meal = next(m for m in variant["meals"] if m["slot"] == "breakfast")
        assert any(f["role"] == "protein" and f["id"] == "lean_base" for f in b_meal["foods"])

    # Compute the cap from the highest day's protein after setup (#7).
    highest_prot = round(max(v["totals"]["protein_g"] for v in pf["variants"].values()))
    monkeypatch.setattr(nutrition, "health_protein_cap", lambda _ledger, _w: highest_prot)

    # 1. Player's own swap to high_prot exceeds the cap -> refused in chat, preview, and save.
    state, reply = _ask(store, monkeypatch, "swap egg whites for pure whey isolate at breakfast")
    assert state["intent"] == "food_swap"
    assert "protein limit" in reply.lower() and "doctor" in reply.lower()
    assert ledger.get_pending_food_swap() is None

    active = ledger.get_active_nutrition_plan()
    saved = food_swaps.apply_chat_swaps(
        ledger, store, active["id"], [{"slot": "breakfast", "role": "protein", "food_id": "high_prot"}]
    )
    assert saved["state"] == "protein_cap"

    # 2. Re-read plan before testing MAYOS suggestions (#7).
    pf = food_swaps.plan_foods(ledger)
    first_v = next(iter(pf["variants"].values()))
    breakfast_meal = next(m for m in first_v["meals"] if m["slot"] == "breakfast")
    alts = food_swaps.cheapest_allowed_for_part(
        ledger, store, breakfast_meal, "protein", "lean_base", pf["restrictions"], limit=3
    )
    assert all(a["id"] != "high_prot" for a in alts)
    opts = food_swaps.budget_relax_options(ledger, store, limit=3)
    assert all(o["target_id"] != "high_prot" for o in opts.get("options", []))


def test_different_foods_across_day_types_updates_only_the_changing_day(swap_store, monkeypatch):
    # #3: training_day breakfast already has tuna while rest_day breakfast has egg_whites.
    store, ledger = swap_store, swap_store.ledger
    active = ledger.get_active_nutrition_plan()
    resolved = food_swaps._resolved_plan_state(ledger)
    assert resolved["state"] == "ready"
    payload = resolved["payload"]
    payload["variants"] = resolved["variants"]
    tuna_food = food_swaps.library_food(ledger, "tuna")
    payload["variants"]["training_day"] = food_swaps.swap_day(
        payload["variants"]["training_day"],
        [{"slot": "breakfast", "role": "protein", "food": tuna_food}],
    )
    payload.setdefault("swaps", {})["training_day"] = food_swaps._swaps(payload["variants"]["training_day"])
    training_before = payload["variants"]["training_day"]
    with ledger.ledger_transaction(immediate=True):
        food_swaps._save_player_meals(ledger, active, payload)

    state, offer = _ask(store, monkeypatch, "swap eggs for tuna at breakfast")
    assert state["intent"] == "food_swap"
    assert "Rest days" in offer
    assert "Training days" not in offer
    assert "Canned tuna (" not in offer.split("→")[0]
    pending = ledger.get_pending_food_swap()
    assert pending is not None
    expected_preview = food_swaps.preview_chat_swaps(ledger, store, pending["swaps"])
    assert expected_preview["state"] == "ready"
    assert expected_preview["day_types"] == ["rest_day"]

    state_yes, _ = _follow(
        store, monkeypatch,
        [HumanMessage(content="swap eggs for tuna at breakfast"), AIMessage(content=offer)],
        "yes",
    )
    assert state_yes.get("nutrition_updated") is True
    saved_active = ledger.get_active_nutrition_plan()
    saved_payload = json.loads(saved_active["meals_json"])
    assert saved_payload == expected_preview["payload"]
    rest_b = next(m for m in saved_payload["variants"]["rest_day"]["meals"] if m["slot"] == "breakfast")
    assert any(f["role"] == "protein" and f["id"] == "tuna" for f in rest_b["foods"])
    assert saved_payload["variants"]["training_day"] == training_before


def _breakfast_protein(payload, day_type):
    meal = next(m for m in payload["variants"][day_type]["meals"] if m["slot"] == "breakfast")
    return next(f["id"] for f in meal["foods"] if f["role"] == "protein")


def _save_training_breakfast_protein(ledger, food_id):
    active = ledger.get_active_nutrition_plan()
    resolved = food_swaps._resolved_plan_state(ledger)
    payload = resolved["payload"]
    payload["variants"] = resolved["variants"]
    payload["variants"]["training_day"] = food_swaps.swap_day(
        payload["variants"]["training_day"],
        [{"slot": "breakfast", "role": "protein", "food": food_swaps.library_food(ledger, food_id)}],
    )
    payload.setdefault("swaps", {})["training_day"] = food_swaps._swaps(payload["variants"]["training_day"])
    with ledger.ledger_transaction(immediate=True):
        food_swaps._save_player_meals(ledger, active, payload)
    return payload


def test_a_chat_swap_never_replaces_a_food_the_player_did_not_name(swap_store, monkeypatch):
    """#1221: the other day type has a third food in that meal part, so it stays as it is."""
    store, ledger = swap_store, swap_store.ledger
    named = _breakfast_protein({"variants": food_swaps.plan_foods(ledger)["variants"]}, "rest_day")
    assert named not in ("baladi_cheese", "tuna")
    before = _save_training_breakfast_protein(ledger, "baladi_cheese")
    assert _breakfast_protein(before, "training_day") == "baladi_cheese"

    _, offer = _ask(store, monkeypatch, "swap eggs for tuna at breakfast")
    assert "Rest days" in offer
    assert "Training days" not in offer
    swaps = ledger.get_pending_food_swap()["swaps"]
    assert [swap["day_types"] for swap in swaps] == [["rest_day"]]

    saved = food_swaps.apply_chat_swaps(ledger, store, ledger.get_active_nutrition_plan()["id"], swaps)
    assert saved["state"] == "applied"
    assert _breakfast_protein(saved["payload"], "rest_day") == "tuna"
    assert saved["payload"]["variants"]["training_day"] == before["variants"]["training_day"]


def test_a_chat_swap_changes_both_days_when_both_hold_the_named_food(swap_store, monkeypatch):
    store, ledger = swap_store, swap_store.ledger
    _ask(store, monkeypatch, "swap eggs for tuna at breakfast")
    swaps = ledger.get_pending_food_swap()["swaps"]
    assert [sorted(swap["day_types"]) for swap in swaps] == [["rest_day", "training_day"]]
    preview = food_swaps.preview_chat_swaps(ledger, store, swaps)
    assert sorted(preview["day_types"]) == ["rest_day", "training_day"]


@pytest.mark.parametrize(("intent", "allowed"), [
    ("nutrition_rebuild", False), ("nutrition_budget", False), ("food_swap", False),
    ("food_log_request", False), ("coaching_qa", True),
])
def test_the_injury_question_never_follows_a_food_reply(intent, allowed):
    from agent.assistant_graph import _can_append_physician_followup

    assert _can_append_physician_followup(intent, "Built fresh meals.", False) is allowed
