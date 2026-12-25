"""Issue #978: a Player can make their Nutrition plan cheaper from chat.

A budget request routes in code, never to the model. Chat prices the plan
(Player price over MAYOS list, always labeled), finds cheaper same-part
foods through the swap machinery — restrictions, practical portions and
macro tolerances all hold — and changes nothing until the Player answers
yes. No prices means an honest no-cost reply. No test calls a model.
"""

import json
from datetime import UTC, date, datetime

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from agent.assistant_graph import (
    _budget_amount,
    _is_nutrition_budget_request,
    _is_nutrition_cost_question,
    stream_assistant_turn,
)
from core.food_swap import swap_day
from core.meal_generator import TARGET_KEYS
from core.meal_limits import MAX_ORGAN_MEAT_MEALS_PER_DAY, ORGAN_MEAT_IDS
from core.meal_search import fit_error
from database.food_library.builder import NUTRIENTS
from database.food_library.seeding import FoodLibraryPaths, seed_food_library
from database.ledger.nutrition_meals import resolve_variant, reviewed_staples
from service import food_budget, nutrition
from service.food_budget import weekly_food_cost
from tests.test_808_routing_swaps import (  # noqa: F401 - fixtures used by name
    COACHING_REPLY,
    _scripted,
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


def _ask(store, monkeypatch, message):
    _scripted(monkeypatch, [], default_turn=COACHING_REPLY)
    state = _turn(message)
    reply = "".join(stream_assistant_turn(state, ledger=store.ledger, store=store))
    return state, reply


def _answer(store, monkeypatch, first, offer, answer):
    _scripted(monkeypatch, [], default_turn=COACHING_REPLY)
    state = _turn(answer)
    state["messages"] = [HumanMessage(content=first), AIMessage(content=offer), HumanMessage(content=answer)]
    reply = "".join(stream_assistant_turn(state, ledger=store.ledger, store=store))
    return state, reply


def _plans(ledger):
    return [dict(row) for row in ledger.conn.execute("SELECT * FROM nutrition_plan_versions ORDER BY id")]


def _seed_prices(store, ledger, plan_ids_expensive=(), expensive=200.0, cheap=20.0):
    """Prices every reviewed staple: plan foods expensive, the rest cheap."""
    plan_ids = set(plan_ids_expensive)
    rows = []
    for staple in reviewed_staples(ledger):
        price = expensive if staple["id"] in plan_ids else cheap
        rows.append((staple["id"], price, "kg", TODAY, "test list"))
    with store._catalog_lock:
        store.catalog_conn.execute("DELETE FROM food_prices")
        store.catalog_conn.executemany(
            "INSERT OR REPLACE INTO food_prices (food_id, price_egp, unit, checked_on, source)"
            " VALUES (?, ?, ?, ?, ?)",
            rows,
        )
        store._commit_catalog()


def _plan_food_ids(ledger, store):
    active, payload = food_budget._active_payload(ledger)
    return {
        food["id"]
        for day_type in payload["generation_requests"]
        for meal in resolve_variant(ledger, active, payload, day_type).get("meals", [])
        for food in meal.get("foods", [])
    }


def _budget_store(program_store, tmp_path):
    """A Player whose plan uses the expensive staples; cheaper same-part
    alternatives with identical macros exist in the catalog."""
    store = program_store
    ledger = store.ledger
    paths = FoodLibraryPaths(*(tmp_path / name for name in (
        "budget_foods.csv", "budget_portions.csv", "budget_curation.csv",
        "budget_recipes.csv", "budget_allergens.csv")))
    # Expensive foods come first in curation order, so generation picks them;
    # the cheaper alternatives carry identical macros, so any swap keeps the
    # day tolerances exactly.
    sources = [
        {"id": "protein", "name": "Chicken breast", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128},
        {"id": "alt_protein", "name": "Chicken gizzards", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128},
        {"id": "carb", "name": "Rice", "carbohydrate_g": 50, "energy_kcal": 200},
        {"id": "alt_carb", "name": "Pasta", "carbohydrate_g": 50, "energy_kcal": 200},
        {"id": "fat", "name": "Olive oil", "fat_g": 100, "energy_kcal": 900},
    ]
    _csv(paths.foods, ["id", "name", "category", "source", *NUTRIENTS], [
        {**dict.fromkeys(NUTRIENTS, 0), "category": "Food", "source": "SR Legacy", **row} for row in sources])
    _csv(paths.curation, ["id", "display_name", "reviewed", "hidden", "staple_roles", "portion_label", "portion_grams"], [
        {"id": row["id"], "display_name": row["name"], "reviewed": "true", "hidden": "false",
         "staple_roles": "protein" if "protein" in row["id"]
         else "carb" if "carb" in row["id"] else "vegetable_fat",
         "portion_label": "local portion" if row["id"] == "fat" else None,
         "portion_grams": 1 if row["id"] == "fat" else None}
        for row in sources
    ])
    _csv(paths.portions, ["food_id", "label", "gram_weight"], [])
    _csv(paths.recipes, ["id", "display_name", "ingredient_fdc_id", "grams"], [])
    _csv(paths.allergens, ["id", "allergens", "reviewed"], [])
    with store.catalog_locked() as connection:
        seed_food_library(connection, paths)
    ledger.upsert_player_profile(PROFILE)
    assert nutrition.setup(ledger, SETUP)["state"] == "ready"
    _seed_prices(store, ledger, plan_ids_expensive=_plan_food_ids(ledger, store))
    return store


@pytest.fixture
def budget_store(program_store, tmp_path):
    return _budget_store(program_store, tmp_path)


# --- routing -------------------------------------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "make it cheaper",
        "make my plan cheaper",
        "cheapest food plan please",
        "cut my food costs",
        "spend less on groceries",
        "my budget is 1500 a week",
        "خليها أرخص",
        "عايز اكل ارخص",
        "ميزانيتي ١٥٠٠ في الأسبوع",
        "قلل تكلفة الأكل",
        "arkhas khshit el akil",
        "رخص الخطة",
        "رخص الخطه",
        "رخصلي الاكل",
        "قلل المصاريف",
        "نزل التكلفه شويه",
        "وفرلي في الأكل",
        "ميزانيتي ضيقة",
        "عايز اكل على قد ميزانيتي",
        "rakhas el khotta",
    ],
    ids=[
        "make-it-cheaper", "plan-cheaper", "cheapest", "cut-costs", "spend-less",
        "budget-amount", "ar-make-cheaper", "ar-cheaper-food", "ar-budget-amount",
        "ar-reduce-cost", "franco", "ar-cheapen-plan", "ar-cheapen-plan-typo",
        "ar-cheapen-food-short", "ar-cut-spending", "ar-lower-cost", "ar-save-on-food",
        "ar-tight-budget", "ar-within-budget", "franco-cheapen-plan",
    ],
)
def test_budget_requests_route_in_code(message):
    assert _is_nutrition_budget_request(message) is True


@pytest.mark.parametrize(
    "message",
    [
        "how much does my food cost?",
        "what's the cheapest protein source?",
        "don't make it cheaper",
        "why is food expensive in Egypt?",
        "متخليهاش أرخص",
        "ليه الأكل غالي؟",
        "خفف التمرين",
        "نزل الوزن",
        "قلل السيتات",
        "خليها 4 مجموعات",
        "قلل الأكل",
        "ميزانيه",
        "ميزانيتي",
        "الفراخ ب 200 جنيه",
        "nazel el wazn",
    ],
    ids=[
        "cost-question", "advice-question", "negation", "general", "ar-negation", "ar-question",
        "ar-lighter-workout", "ar-lose-weight", "ar-fewer-sets", "ar-four-sets", "ar-eat-less",
        "ar-budget-word-only", "ar-my-budget-only", "ar-price-statement", "franco-lose-weight",
    ],
)
def test_other_messages_stay_off_the_budget_route(message):
    assert _is_nutrition_budget_request(message) is False


def test_the_budget_amount_is_extracted():
    assert _budget_amount("my budget is 1500 a week") == 1500.0
    assert _budget_amount("ميزانيتي ١٥٠٠ في الأسبوع") == 1500.0
    assert _budget_amount("خطة أرخص من ٨٠٠ جنيه") == 800.0
    assert _budget_amount("make it cheaper") is None


# --- weekly cost and prices -------------------------------------------------------


def test_the_override_price_wins_and_is_labeled(budget_store):
    store, ledger = budget_store, budget_store.ledger
    staple = reviewed_staples(ledger)[0]
    prices = food_budget.resolved_prices(ledger, store, [staple["id"]])
    assert prices[staple["id"]]["label"] == "MAYOS list"
    assert prices[staple["id"]]["checked_on"] == TODAY

    ledger.upsert_food_price_override(staple["id"], 33.0)
    prices = food_budget.resolved_prices(ledger, store, [staple["id"]])
    assert prices[staple["id"]]["price_egp"] == 33.0
    assert prices[staple["id"]]["label"] == "your price"


def test_unit_prices_use_the_portion_grams():
    price = {"price_egp": 4.0, "unit": "unit", "label": "MAYOS list"}
    assert food_budget.food_cost(150.0, price, portion_grams=50.0) == 12.0  # 3 units
    assert food_budget.food_cost(150.0, price, portion_grams=None) is None
    assert food_budget.food_cost(500.0, {"price_egp": 100.0, "unit": "kg"}, None) == 50.0


def test_weekly_cost_counts_training_and_rest_days(budget_store):
    store, ledger = budget_store, budget_store.ledger
    cost = weekly_food_cost(ledger, store)
    assert cost["state"] == "ready"
    assert cost["training_days"] + cost["rest_days"] == 7
    assert cost["has_schedule"] is False
    assert cost["weekly"] > 0

    today = date.today()
    ledger.append_training_schedule(
        ledger.ledger_id, [today.isoweekday()], "Africa/Cairo", today.isoformat(),
        datetime.now(UTC).isoformat(),
    )
    cost = weekly_food_cost(ledger, store)
    assert cost["training_days"] == 1
    assert cost["rest_days"] == 6


def test_without_any_prices_the_state_is_honest(budget_store, monkeypatch):
    store, ledger = budget_store, budget_store.ledger
    with store._catalog_lock:
        store.catalog_conn.execute("DELETE FROM food_prices")
        store._commit_catalog()

    state, reply = _ask(store, monkeypatch, "make it cheaper")

    assert state["intent"] == "nutrition_budget"
    assert "has a price yet" in reply
    # The MAYOS price list is live (#996): the reply never says to wait for it.
    assert "price list is live" not in reply
    assert ledger.get_pending_nutrition_budget() is None


# --- preview, confirm, and the proof ------------------------------------------------


def test_preview_finds_cheaper_swaps_and_writes_nothing(budget_store, monkeypatch):
    store, ledger = budget_store, budget_store.ledger
    before = _plans(ledger)
    cost = weekly_food_cost(ledger, store)

    state, offer = _ask(store, monkeypatch, "make it cheaper")

    assert state["intent"] == "nutrition_budget"
    assert _plans(ledger) == before  # nothing changed before yes
    assert "→" in offer and "you save" in offer
    assert "MAYOS list" in offer
    assert "Reply yes" in offer
    pending = ledger.get_pending_nutrition_budget()
    assert pending is not None and pending["plan_id"] == cost["plan_id"]

    # The offered plan keeps the day macros inside the tolerances.
    preview = food_budget.budget_preview(ledger, store)
    assert preview["state"] == "ready"
    assert preview["saving"] > 0
    assert preview["after"]["weekly"] < preview["before"]["weekly"]


def test_yes_applies_the_cheaper_plan(budget_store, monkeypatch):
    store, ledger = budget_store, budget_store.ledger
    before = _plans(ledger)
    state, offer = _ask(store, monkeypatch, "make my plan cheaper")
    assert ledger.get_pending_nutrition_budget() is not None

    state, reply = _answer(store, monkeypatch, "make my plan cheaper", offer, "yes")

    plans = _plans(ledger)
    assert len(plans) == len(before) + 1
    assert plans[-1]["author"] == "Player"
    assert state["nutrition_updated"] is True
    assert ledger.get_pending_nutrition_budget() is None
    assert "Applied the cheaper plan" in reply
    payload = json.loads(plans[-1]["meals_json"])
    assert payload.get("deferred_swaps")


def test_yes_on_an_arabic_offer_applies_it(budget_store, monkeypatch):
    store = budget_store
    # The Arabic router classifies first: this is a plain budget request.
    _scripted(monkeypatch, [{"intent": "coaching_qa"}], default_turn=COACHING_REPLY)
    state = _turn("خليها أرخص")
    offer = "".join(stream_assistant_turn(state, ledger=store.ledger, store=store))
    assert "رد بـ «أيوه»" in offer

    state = _turn("أيوه")
    state["messages"] = [
        HumanMessage(content="خليها أرخص"), AIMessage(content=offer), HumanMessage(content="أيوه"),
    ]
    _scripted(monkeypatch, [], default_turn=COACHING_REPLY)
    reply = "".join(stream_assistant_turn(state, ledger=store.ledger, store=store))

    assert state["nutrition_updated"] is True
    assert "اتطبقت" in reply
    assert "جنيه" in reply


def test_no_cancels_and_nothing_changes(budget_store, monkeypatch):
    store, ledger = budget_store, budget_store.ledger
    before = _plans(ledger)
    state, offer = _ask(store, monkeypatch, "make it cheaper")

    state, reply = _answer(store, monkeypatch, "make it cheaper", offer, "لا")

    assert _plans(ledger) == before
    assert state["nutrition_updated"] is not True
    assert ledger.get_pending_nutrition_budget() is None
    assert "cancelled" in reply


def test_an_unrelated_message_drops_the_offer(budget_store, monkeypatch):
    store, ledger = budget_store, budget_store.ledger
    state, offer = _ask(store, monkeypatch, "make it cheaper")

    _scripted(monkeypatch, [COACHING_REPLY], default_turn=COACHING_REPLY)
    state = _turn("what should I eat before training?")
    state["messages"] = [
        HumanMessage(content="make it cheaper"), AIMessage(content=offer),
        HumanMessage(content="what should I eat before training?"),
    ]
    "".join(stream_assistant_turn(state, ledger=store.ledger, store=store))

    assert ledger.get_pending_nutrition_budget() is None


def test_a_changed_plan_makes_the_offer_stale(budget_store, monkeypatch):
    store, ledger = budget_store, budget_store.ledger
    state, offer = _ask(store, monkeypatch, "make it cheaper")
    # The Player edits the plan elsewhere before answering.
    active = ledger.get_active_nutrition_plan()
    with ledger.ledger_transaction(immediate=True):
        from database.ledger.nutrition import NutritionPlanVersion

        ledger.save_nutrition_plan(NutritionPlanVersion(
            goal=active["goal"], reason={"code": "player"}, intensity=active["intensity"],
            daily_activity=active["daily_activity"], targets=json.loads(active["targets_json"]),
            author="Player", provenance="player_consented",
        ))

    state, reply = _answer(store, monkeypatch, "make it cheaper", offer, "yes")

    assert "changed after I showed" in reply
    assert state["nutrition_updated"] is not True


def _day_fit_gap(variant):
    targets = {
        key: sum(meal["targets"].get(key, 0.0) for meal in variant.get("meals", []))
        for key in TARGET_KEYS
    }
    return fit_error(
        [variant.get("totals", {}).get(key, 0.0) for key in TARGET_KEYS],
        [targets[key] for key in TARGET_KEYS],
    )[0]


def _custom_budget_store(program_store, tmp_path, sources, prices_by_id):
    """Build a store with explicit staples and per-food prices."""
    store = program_store
    ledger = store.ledger
    paths = FoodLibraryPaths(*(tmp_path / name for name in (
        "budget_foods.csv", "budget_portions.csv", "budget_curation.csv",
        "budget_recipes.csv", "budget_allergens.csv")))
    _csv(paths.foods, ["id", "name", "category", "source", *NUTRIENTS], [
        {**dict.fromkeys(NUTRIENTS, 0), "category": "Food", "source": "SR Legacy",
         **{k: v for k, v in row.items() if k not in ("role", "portion_label", "portion_grams")}}
        for row in sources
    ])
    _csv(paths.curation, ["id", "display_name", "reviewed", "hidden", "staple_roles", "portion_label", "portion_grams"], [
        {
            "id": row["id"], "display_name": row["name"], "reviewed": "true", "hidden": "false",
            "staple_roles": row["role"],
            "portion_label": row.get("portion_label"),
            "portion_grams": row.get("portion_grams"),
        }
        for row in sources
    ])
    _csv(paths.portions, ["food_id", "label", "gram_weight"], [])
    _csv(paths.recipes, ["id", "display_name", "ingredient_fdc_id", "grams"], [])
    _csv(paths.allergens, ["id", "allergens", "reviewed"], [])
    with store.catalog_locked() as connection:
        seed_food_library(connection, paths)
    ledger.upsert_player_profile(PROFILE)
    assert nutrition.setup(ledger, SETUP)["state"] == "ready"
    rows = [(food_id, price, "kg", TODAY, "test list") for food_id, price in prices_by_id.items()]
    with store._catalog_lock:
        store.catalog_conn.execute("DELETE FROM food_prices")
        store.catalog_conn.executemany(
            "INSERT OR REPLACE INTO food_prices (food_id, price_egp, unit, checked_on, source)"
            " VALUES (?, ?, ?, ?, ?)",
            rows,
        )
        store._commit_catalog()
    return store


def test_no_cheaper_alternative_is_unchanged(budget_store, monkeypatch):
    store, ledger = budget_store, budget_store.ledger
    # Every alternative costs the same as the plan's foods: nothing to save.
    _seed_prices(store, ledger, plan_ids_expensive=(), expensive=100.0, cheap=100.0)

    state, reply = _ask(store, monkeypatch, "make it cheaper")

    assert "With the prices I have, I couldn't find a cheaper swap that keeps your calories and macros." in reply
    # It says what the plan costs, so "how much a week?" can't contradict it.
    weekly = weekly_food_cost(ledger, store)["weekly"]
    assert f"It costs about {round(weekly):,} EGP a week." in reply
    assert ledger.get_pending_nutrition_budget() is None
    assert state["nutrition_updated"] is not True


def test_no_cheaper_alternative_is_unchanged_in_arabic(budget_store, monkeypatch):
    store, ledger = budget_store, budget_store.ledger
    _seed_prices(store, ledger, plan_ids_expensive=(), expensive=100.0, cheap=100.0)
    weekly = weekly_food_cost(ledger, store)["weekly"]

    _scripted(monkeypatch, [{"intent": "coaching_qa"}], default_turn=COACHING_REPLY)
    state = _turn("خليها أرخص")
    reply = "".join(stream_assistant_turn(state, ledger=ledger, store=store))

    assert "بالأسعار اللي عندي، ملقتش بديل أرخص يحافظ على سعراتك وماكروزك." in reply
    assert f"تكلفتها حوالي {round(weekly):,} جنيه في الأسبوع." in reply
    assert ledger.get_pending_nutrition_budget() is None
    assert state["nutrition_updated"] is not True


def test_cheapest_candidate_breaking_fit_falls_back_to_second_cheapest(program_store, tmp_path):
    """#1150: a cheaper candidate that breaks day fit must not block the second cheapest."""
    sources = [
        {"id": "protein", "name": "Chicken breast", "role": "protein",
         "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128},
        {"id": "carb", "name": "Rice", "role": "carb",
         "carbohydrate_g": 50, "energy_kcal": 200},
        {"id": "fat", "name": "Olive oil", "role": "vegetable_fat",
         "fat_g": 100, "energy_kcal": 900, "portion_label": "local portion", "portion_grams": 1},
        {"id": "bad_cheap_protein", "name": "Fatty mince", "role": "protein",
         "protein_g": 10, "fat_g": 25, "energy_kcal": 265},
        {"id": "good_alt_protein", "name": "Turkey breast", "role": "protein",
         "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128},
    ]
    store = _custom_budget_store(
        program_store, tmp_path, sources,
        {"protein": 200.0, "carb": 100.0, "fat": 100.0, "bad_cheap_protein": 5.0, "good_alt_protein": 50.0},
    )
    ledger = store.ledger
    active, payload = food_budget._active_payload(ledger)
    assert "protein" in _plan_food_ids(ledger, store)

    bad_food = next(s for s in reviewed_staples(ledger) if s["id"] == "bad_cheap_protein")
    originals = {}
    for day_type in payload["generation_requests"]:
        variant = resolve_variant(ledger, active, payload, day_type)
        originals[day_type] = variant
        baseline = _day_fit_gap(variant)
        first_slot = variant["meals"][0]["slot"]
        broken = swap_day(variant, [{"slot": first_slot, "role": "protein", "food": bad_food}])
        assert _day_fit_gap(broken) > baseline + 1e-9

    preview = food_budget.budget_preview(ledger, store)
    assert preview["state"] == "ready"
    protein_swaps = [s for s in preview["swaps"] if s["role"] == "protein"]
    assert protein_swaps
    assert all(s["food_id"] == "good_alt_protein" for s in protein_swaps)
    assert all(s["food_id"] != "bad_cheap_protein" for s in preview["swaps"])

    for day_type, original in originals.items():
        updated = resolve_variant(ledger, active, preview["payload"], day_type)
        assert _day_fit_gap(updated) <= _day_fit_gap(original) + 1e-9


def test_bad_first_part_candidate_does_not_drop_good_later_swaps(program_store, tmp_path):
    """#1150: a rejected first-part candidate never drops good swaps on later parts."""
    sources = [
        {"id": "protein", "name": "Chicken breast", "role": "protein",
         "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128},
        {"id": "carb", "name": "Rice", "role": "carb",
         "carbohydrate_g": 50, "energy_kcal": 200},
        {"id": "fat", "name": "Olive oil", "role": "vegetable_fat",
         "fat_g": 100, "energy_kcal": 900, "portion_label": "local portion", "portion_grams": 1},
        {"id": "bad_cheap_protein", "name": "Fatty mince", "role": "protein",
         "protein_g": 10, "fat_g": 25, "energy_kcal": 265},
        {"id": "alt_carb", "name": "Pasta", "role": "carb",
         "carbohydrate_g": 50, "energy_kcal": 200},
    ]
    store = _custom_budget_store(
        program_store, tmp_path, sources,
        {"protein": 200.0, "carb": 200.0, "fat": 100.0, "bad_cheap_protein": 5.0, "alt_carb": 20.0},
    )
    ledger = store.ledger
    active, payload = food_budget._active_payload(ledger)
    bad_food = next(s for s in reviewed_staples(ledger) if s["id"] == "bad_cheap_protein")
    originals = {}
    for day_type in payload["generation_requests"]:
        variant = resolve_variant(ledger, active, payload, day_type)
        originals[day_type] = variant
        first_slot = variant["meals"][0]["slot"]
        broken = swap_day(variant, [{"slot": first_slot, "role": "protein", "food": bad_food}])
        assert _day_fit_gap(broken) > _day_fit_gap(variant) + 1e-9

    preview = food_budget.budget_preview(ledger, store)
    assert preview["state"] == "ready"
    chosen_ids = {s["food_id"] for s in preview["swaps"]}
    assert "bad_cheap_protein" not in chosen_ids
    assert "alt_carb" in chosen_ids

    for day_type, original in originals.items():
        updated = resolve_variant(ledger, active, preview["payload"], day_type)
        assert _day_fit_gap(updated) <= _day_fit_gap(original) + 1e-9


def test_preview_is_deterministic_and_yes_saves_exact_previewed_plan(budget_store, monkeypatch):
    """#1150: repeated previews match in order, and yes saves that exact plan and cost."""
    store, ledger = budget_store, budget_store.ledger
    first = food_budget.budget_preview(ledger, store)
    second = food_budget.budget_preview(ledger, store)

    assert first["state"] == "ready"
    assert first["swaps"] == second["swaps"]
    assert first["after"]["weekly"] == second["after"]["weekly"]
    assert first["payload"] == second["payload"]

    state, offer = _ask(store, monkeypatch, "make my plan cheaper")
    state, _reply = _answer(store, monkeypatch, "make my plan cheaper", offer, "yes")

    assert state["nutrition_updated"] is True
    saved = _plans(ledger)[-1]
    assert json.loads(saved["meals_json"]) == first["payload"]
    assert weekly_food_cost(ledger, store)["weekly"] == first["after"]["weekly"]


def test_organ_meat_limit_holds_across_multiple_passes(program_store, tmp_path):
    """#1150: organ meat stays in at most one meal a day even across multiple passes."""
    sources = [
        {"id": "protein", "name": "Chicken breast", "role": "protein",
         "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128},
        {"id": "2706165", "name": "Chicken gizzards", "role": "protein",
         "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128},
        {"id": "carb", "name": "Rice", "role": "carb",
         "carbohydrate_g": 50, "energy_kcal": 200},
        {"id": "alt_carb", "name": "Pasta", "role": "carb",
         "carbohydrate_g": 50, "energy_kcal": 200},
        {"id": "fat", "name": "Olive oil", "role": "vegetable_fat",
         "fat_g": 100, "energy_kcal": 900, "portion_label": "local portion", "portion_grams": 1},
    ]
    store = _custom_budget_store(
        program_store, tmp_path, sources,
        {"protein": 200.0, "2706165": 10.0, "carb": 200.0, "alt_carb": 20.0, "fat": 100.0},
    )
    ledger = store.ledger
    active, payload = food_budget._active_payload(ledger)

    preview = food_budget.budget_preview(ledger, store)
    assert preview["state"] == "ready"
    for day_type in payload["generation_requests"]:
        organ_swaps = [
            s for s in preview["swaps"]
            if s["day_type"] == day_type and s["food_id"] in ORGAN_MEAT_IDS
        ]
        assert len(organ_swaps) == MAX_ORGAN_MEAT_MEALS_PER_DAY
        updated = resolve_variant(ledger, active, preview["payload"], day_type)
        organ_meals = sum(
            1 for meal in updated["meals"]
            if any(food["id"] in ORGAN_MEAT_IDS for food in meal["foods"])
        )
        assert organ_meals == MAX_ORGAN_MEAT_MEALS_PER_DAY


# --- what the plan costs a week (Thomas, 2026-12-07) ------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "الخطة دي هاخليني اصرف كام كل اسبوع؟",
        "هصرف كام في الأسبوع على الأكل؟",
        "الأكل ده بكام",
        "تكلفة الخطة كام",
        "how much will this plan cost per week?",
        "how much does my food cost?",
        "how much will I spend on food a week",
        "what's my weekly food cost",
        "ha2sraf kam fel esboo3",
    ],
)
def test_weekly_cost_questions_route_in_code(message):
    assert _is_nutrition_cost_question(message) is True


@pytest.mark.parametrize(
    "message",
    [
        "الفراخ بكام",
        "خلي الاكل ارخص",
        "كام جرام بروتين",
        "اصرف كام على الجيم",
        "اشتراك الجيم بكام في الشهر",
        "how much protein should I eat",
        "how much does creatine cost",
        "what does my plan look like",
    ],
)
def test_other_questions_are_not_weekly_cost_questions(message):
    assert _is_nutrition_cost_question(message) is False


def test_a_weekly_cost_question_gets_the_computed_cost(budget_store, monkeypatch):
    store, ledger = budget_store, budget_store.ledger
    weekly = weekly_food_cost(ledger, store)["weekly"]

    state, reply = _ask(store, monkeypatch, "how much will this plan cost per week?")

    assert state["intent"] == "nutrition_budget"
    assert f"about {round(weekly):,} EGP a week" in reply
    assert COACHING_REPLY not in reply
    assert ledger.get_pending_nutrition_budget() is None
    assert state["nutrition_updated"] is not True


def test_an_arabic_weekly_cost_question_answers_in_arabic(budget_store, monkeypatch):
    store, ledger = budget_store, budget_store.ledger
    weekly = weekly_food_cost(ledger, store)["weekly"]

    state, reply = _ask(store, monkeypatch, "الخطة دي هاخليني اصرف كام كل اسبوع؟")

    assert state["intent"] == "nutrition_budget"
    assert f"حوالي {round(weekly):,} جنيه في الأسبوع" in reply


def test_a_cost_answer_names_the_foods_it_could_not_price(budget_store, monkeypatch):
    store, ledger = budget_store, budget_store.ledger
    food_ids = sorted(_plan_food_ids(ledger, store))
    with store._catalog_lock:
        store.catalog_conn.execute("DELETE FROM food_prices WHERE food_id = ?", (food_ids[0],))
        store._commit_catalog()
    cost = weekly_food_cost(ledger, store)
    assert cost["unpriced"], "the fixture must leave one plan food unpriced"

    state, reply = _ask(store, monkeypatch, "how much does my food cost?")

    assert "no price yet" in reply
    assert cost["unpriced"][0] in reply


def test_a_named_budget_is_carried_into_the_preview(budget_store, monkeypatch):
    store, ledger = budget_store, budget_store.ledger

    state, offer = _ask(store, monkeypatch, "my budget is 100 a week")

    pending = ledger.get_pending_nutrition_budget()
    assert pending is not None
    assert pending["weekly_budget"] == 100.0
    assert "budget" in offer
