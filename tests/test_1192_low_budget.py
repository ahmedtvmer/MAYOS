"""Ticket #1192: weekly food budget and the Low budget button."""

from __future__ import annotations

import csv
import json
import time
from dataclasses import asdict, replace
from pathlib import Path

import pytest

from agent import low_budget_chat
from agent.assistant_graph import _route_player_turn
from agent.player_prompt import recent_history_messages
from core.meal_combinations import (
    ANIMAL_PROTEIN_GROUPS,
    RELAXED_ANIMAL_MODE,
    food_groups,
    load_meal_combinations,
    meal_satisfies_animal_mode,
    one_meal_slot_modes,
    swap_breaks_animal_rule,
)
from core.meal_generator import generate_meals
from database.ledger.nutrition_meals import _variant_requests, generate_variants, resolve_variant
from database.migration_manager import (
    CURRENT_LEDGER_SCHEMA_VERSION,
    apply_lazy_migrations,
    get_ledger_schema_version,
    set_ledger_schema_version,
)
from service import food_budget, food_swaps, low_budget, meal_rules, meals, nutrition, plans
from service.chat import build_tail_messages
from service.food_swaps import SwapCommand, SwapTarget
from tests.test_808_routing_swaps import program_store  # noqa: F401 - fixture used by name
from tests.test_1159_meal_rules import _load_curated_staples
from tests.test_1159_swap_rules import _seed_combo_store
from tests.test_meals_api import _enable, _ledger_id, api, meals_api  # noqa: F401 - fixtures used by name

PRICES_PATH = Path(__file__).resolve().parents[1] / "data" / "food_prices.csv"
MAIN_SLOTS = ("breakfast", "lunch", "dinner")
BUDGET_KEYS = {
    "available", "state", "weekly_budget_egp", "low_budget", "plan_weekly_cost", "minimum_full_rule",
    "minimum_low_budget", "rule_in_force", "over_budget_by", "unpriced", "stale_prices", "calculating",
}


def _settled(read):
    """The budget once the lowest costs, worked out in the background, are there (#1240)."""
    deadline = time.monotonic() + 120
    while (state := read())["calculating"]:
        assert time.monotonic() < deadline, "the lowest costs never arrived"
        time.sleep(0.05)
    return state


def _read(ledger, store):
    return _settled(lambda: low_budget.read(ledger, store))


def _small_catalog():
    """One food a group keeps every real combination while the search stays quick."""
    staples = {food["id"]: food for food in _load_curated_staples()}
    kept = set()
    for ids in load_meal_combinations()["groups"].values():
        kept.update([str(food_id) for food_id in ids if str(food_id) in staples][:1])
    return [food for food_id, food in staples.items() if food_id in kept]


def _catalog_rows():
    rows = []
    for staple in _small_catalog():
        rows.append({
            "id": staple["id"], "name": staple["name"], "arabic_name": staple["arabic_name"],
            "category": staple["category"] or "Food", "role": "|".join(staple["staple_roles"]),
            "portion_label": staple["portion_label"], "portion_grams": staple["portion_grams"],
            "allergens": staple["allergens"], **staple["nutrients"],
        })
    return rows


def _prices(*, animal_factor=1.0):
    """The MAYOS list; ``animal_factor`` makes animal protein dearer so the one-meal rule pays off."""
    groups = load_meal_combinations()["groups"]
    animal = {
        str(food_id)
        for group in (
            "boiled_eggs", "eggs_cooked", "egg_whites", "milk", "yogurt", "cottage_cheese", "feta",
            "cheddar_mozzarella", "labneh",
        )
        for food_id in groups[group]
    }
    staples = {food["id"]: food for food in _load_curated_staples()}
    animal |= {food_id for food_id, food in staples.items() if not food["vegetarian"]}
    listed = {}
    with PRICES_PATH.open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            price = float(row["price_egp"])
            if row["unit"] == "kg":
                listed[row["food_id"]] = price
            elif row["food_id"] in staples:
                listed[row["food_id"]] = price / staples[row["food_id"]]["portion_grams"] * 1000
    return {
        food_id: price * (animal_factor if food_id in animal else 1.0)
        for food_id, price in listed.items()
    }


@pytest.fixture
def budget_store(program_store, tmp_path):  # noqa: F811
    store = _seed_combo_store(
        program_store, tmp_path, sources=_catalog_rows(), prices_by_id=_prices(animal_factor=6.0),
    )
    return store


def _payload(ledger):
    return json.loads(ledger.get_active_nutrition_plan()["meals_json"])


def _day(ledger, day_type="training_day"):
    active = ledger.get_active_nutrition_plan()
    variant = resolve_variant(ledger, active, json.loads(active["meals_json"]), day_type)
    assert variant["status"] == "ready", variant
    return variant


def _full_modes(ledger, variant):
    rules = meal_rules.rules_for(ledger)
    return rules, {meal["slot"]: meal_rules.animal_protein_mode_for(ledger, meal["slot"]) for meal in variant["meals"]}


def _animal_slots(ledger, variant):
    rules, modes = _full_modes(ledger, variant)
    return [
        meal["slot"] for meal in variant["meals"]
        if modes[meal["slot"]] != "off"
        and meal_satisfies_animal_mode(rules, meal["slot"], meal["foods"], modes[meal["slot"]])
    ]


def _targets_met(variant, targets):
    assert abs(variant["totals"]["calories"] - targets["calories"]) <= targets["calories"] * 0.06
    assert variant["totals"]["protein_g"] >= targets["protein_g"] * 0.9


# --- the button ----------------------------------------------------------------


def test_button_on_and_off_follows_the_budget_and_never_moves_targets(budget_store):
    store, ledger = budget_store, budget_store.ledger
    before = _read(ledger, store)
    assert set(before) == BUDGET_KEYS
    assert before["available"] is True and before["low_budget"] is False
    assert before["rule_in_force"] == "full"
    assert before["minimum_low_budget"] < before["minimum_full_rule"] <= before["plan_weekly_cost"]
    targets = json.loads(ledger.get_active_nutrition_plan()["targets_json"])
    normal_days = {day: _day(ledger, day)["meals"] for day in low_budget.DAY_TYPES}

    # Off, with a budget the full rule cannot meet: its cheapest plan, and the card says it is over (#1267).
    low_budget.set_weekly_budget(ledger, store, before["minimum_low_budget"])
    short = _read(ledger, store)
    assert short["over_budget_by"] > 0 and short["rule_in_force"] == "full"
    assert short["plan_weekly_cost"] == pytest.approx(before["minimum_full_rule"], abs=1.0)

    # On, with a budget the full rule cannot meet: one animal meal a day is enough.
    low_budget.set_low_budget(ledger, store, True)
    on = _read(ledger, store)
    assert on["low_budget"] is True and on["rule_in_force"] == "one_meal"
    assert on["plan_weekly_cost"] == pytest.approx(on["minimum_low_budget"], abs=1.0)
    for day in low_budget.DAY_TYPES:
        variant = _day(ledger, day)
        assert variant["one_animal_meal"] is True
        assert len(_animal_slots(ledger, variant)) >= 1
        _targets_met(variant, targets.get(day) or targets.get("daily") or targets)
        assert not nutrition.variants_break_meal_rules(ledger, {day: variant})
    assert json.loads(ledger.get_active_nutrition_plan()["targets_json"]) == targets

    # The same tap twice changes nothing.
    version = ledger.get_active_nutrition_plan()["id"]
    low_budget.set_low_budget(ledger, store, True)
    assert ledger.get_active_nutrition_plan()["id"] == version

    # A budget the full rule can meet puts the full rule back.
    low_budget.set_weekly_budget(ledger, store, on["minimum_full_rule"] + 100)
    full = _read(ledger, store)
    assert full["low_budget"] is True and full["rule_in_force"] == "full" and full["over_budget_by"] == 0
    for day in low_budget.DAY_TYPES:
        variant = _day(ledger, day)
        assert set(MAIN_SLOTS) & {meal["slot"] for meal in variant["meals"]} <= set(_animal_slots(ledger, variant))

    # A higher budget under the same rule is used too (#1245).
    version = ledger.get_active_nutrition_plan()["id"]
    low_budget.set_weekly_budget(ledger, store, on["minimum_full_rule"] + 200)
    assert ledger.get_active_nutrition_plan()["id"] != version

    # Off: the budget stays saved and is still kept (#1267).
    low_budget.set_low_budget(ledger, store, False)
    off = _read(ledger, store)
    assert off["low_budget"] is False and off["rule_in_force"] == "full" and off["over_budget_by"] == 0
    assert off["weekly_budget_egp"] == pytest.approx(on["minimum_full_rule"] + 200)

    # Off without a budget: the normal meals come back exactly.
    low_budget.set_weekly_budget(ledger, store, None)
    assert {day: _day(ledger, day)["meals"] for day in low_budget.DAY_TYPES} == normal_days


def test_no_budget_keeps_the_full_rule_and_budget_below_the_lowest_says_so(budget_store):
    store, ledger = budget_store, budget_store.ledger
    low_budget.set_low_budget(ledger, store, True)
    state = _read(ledger, store)
    assert state["rule_in_force"] == "full" and state["over_budget_by"] is None
    low_budget.set_weekly_budget(ledger, store, 50)
    state = _read(ledger, store)
    assert state["rule_in_force"] == "one_meal"
    assert state["over_budget_by"] == pytest.approx(state["plan_weekly_cost"] - 50)


def test_failed_rebuild_changes_neither_the_button_nor_the_plan(budget_store, monkeypatch):
    store, ledger = budget_store, budget_store.ledger
    _read(ledger, store)
    version = ledger.get_active_nutrition_plan()["id"]
    real = low_budget._rebuilt_payload
    calls = []

    def _fails_when_saving(*args):
        calls.append(1)
        if len(calls) == 2:
            raise low_budget._meals_unavailable()
        return real(*args)

    monkeypatch.setattr(low_budget, "_rebuilt_payload", _fails_when_saving)
    with pytest.raises(low_budget.LowBudgetError) as error:
        low_budget.set_low_budget(ledger, store, True)
    assert error.value.message_code == "nutrition_budget.meals_unavailable.v1"
    assert len(calls) == 2
    assert ledger.get_nutrition_budget()["low_budget"] is False
    assert ledger.get_active_nutrition_plan()["id"] == version


def test_later_rebuilds_keep_the_choice_and_coach_drafts_ignore_it(budget_store):
    store, ledger = budget_store, budget_store.ledger
    low_budget.set_weekly_budget(ledger, store, 50)
    low_budget.set_low_budget(ledger, store, True)
    targets = json.loads(ledger.get_active_nutrition_plan()["targets_json"])
    again = generate_variants(ledger, targets, _payload(ledger))
    assert all(request["one_animal_meal"] for request in again["generation_requests"].values())
    coach = generate_variants(ledger, targets, {}, low_budget=False)
    assert all(request.get("food_prices") is None for request in coach["generation_requests"].values())
    assert low_budget.rule_in_force(coach) == "full"


# --- swaps -----------------------------------------------------------------------


def test_one_meal_modes_hold_only_the_last_animal_meal():
    rules = load_meal_combinations()
    chicken, beans = rules["groups"]["chicken"][0], rules["groups"]["lentils"][0]
    lunch = {"slot": "lunch", "foods": [{"id": chicken, "role": "protein", "grams": 150}]}
    plant = {"slot": "dinner", "foods": [{"id": beans, "role": "protein", "grams": 200}]}
    modes = _main_modes(rules)
    assert "off" not in modes.values()
    assert one_meal_slot_modes(rules, [lunch, plant], modes) == {
        "lunch": modes["lunch"], "dinner": RELAXED_ANIMAL_MODE,
    }
    both = [lunch, {**plant, "foods": lunch["foods"]}]
    assert set(one_meal_slot_modes(rules, both, modes).values()) == {RELAXED_ANIMAL_MODE}
    held = one_meal_slot_modes(rules, both, modes, hold_first=True)
    assert held == {"lunch": modes["lunch"], "dinner": RELAXED_ANIMAL_MODE}


def _main_modes(rules):
    from core.meal_combinations import animal_protein_slot_mode

    staples = _load_curated_staples()
    return {slot: animal_protein_slot_mode(
        rules, slot, staples, {"allergies": [], "dislikes": [], "vegetarian": False}, enabled=True,
    ) for slot in ("lunch", "dinner")}


def test_last_animal_meal_cannot_be_swapped_away(budget_store):
    store, ledger = budget_store, budget_store.ledger
    low_budget.set_weekly_budget(ledger, store, 50)
    low_budget.set_low_budget(ledger, store, True)
    variant = _day(ledger)
    slots = _animal_slots(ledger, variant)
    rules, modes = _full_modes(ledger, variant)
    effective = meal_rules.variant_animal_modes(ledger, variant, rules=rules)
    if len(slots) == 1:
        assert effective[slots[0]] == modes[slots[0]]
    assert all(
        effective[slot] == RELAXED_ANIMAL_MODE
        for slot, mode in modes.items()
        if mode not in ("off", "plant_fallback") and slots != [slot]
    )
    # Taking animal protein out of every meal breaks the day.
    # The cheapest breakfast can carry its egg as a side, so go by food group, not by role.
    vegetables = [
        {**meal, "foods": [food for food in meal["foods"] if not food_groups(rules, food) & ANIMAL_PROTEIN_GROUPS]}
        for meal in variant["meals"]
    ]
    assert meal_rules.lost_the_animal_meal(ledger, {**variant, "meals": vegetables}, rules=rules)
    assert nutrition.variants_break_meal_rules(ledger, {"training_day": {**variant, "meals": vegetables}})

    if len(slots) == 1:
        held = next(meal for meal in variant["meals"] if meal["slot"] == slots[0])
        animal_roles = [food["role"] for food in held["foods"] if food_groups(rules, food) & ANIMAL_PROTEIN_GROUPS]
        assert animal_roles
        lentils = str(rules["groups"]["lentils"][0])
        if len(animal_roles) == 1:
            assert swap_breaks_animal_rule(rules, held, animal_roles[0], lentils, effective[slots[0]])

    if len(slots) == 1 and slots[0] in ("lunch", "dinner"):
        active = ledger.get_active_nutrition_plan()
        beans = str(rules["groups"]["lentils"][0])
        with pytest.raises(ValueError) as error:
            food_swaps.make_swap(ledger, SwapCommand(
                SwapTarget(active["id"], "training_day", slots[0], "protein"), beans,
            ))
        assert getattr(error.value, "message_code", "").startswith("food_swap.")


def test_refusals_have_their_own_codes_and_words():
    last = meal_rules.AnimalRuleSwapError("lunch", "any", one_meal=True)
    assert last.message_code == "food_swap.last_animal_meal.v1"
    assert "only one" in last.message("en") and last.message("ar") != last.message("en")
    breakfast = meal_rules.AnimalRuleSwapError("breakfast", RELAXED_ANIMAL_MODE, one_meal=True)
    assert breakfast.message_code == "food_swap.breakfast_no_meat.v1"
    assert meal_rules.AnimalRuleSwapError("lunch", "any").message_code == (
        "food_swap.main_meal_needs_animal_protein.v1"
    )


# --- the builder ------------------------------------------------------------------


def test_builder_without_prices_is_unchanged_and_with_prices_is_cheaper(budget_store):
    ledger = budget_store.ledger
    targets = json.loads(ledger.get_active_nutrition_plan()["targets_json"])
    requests, _swaps = _variant_requests(ledger, targets, {}, low_budget=False)
    request = requests["training_day"]
    assert request.food_prices is None and request.one_animal_meal is None
    prices = low_budget.plan_gram_prices(ledger, request.staples)
    normal = generate_meals(request)
    assert generate_meals(replace(request, one_animal_meal=True)) == normal
    cheap = generate_meals(replace(request, food_prices=prices))
    assert "one_animal_meal" not in cheap
    assert low_budget._day_cost(cheap, prices) < low_budget._day_cost(normal, prices)
    assert generate_meals(replace(request, food_prices=prices)) == cheap
    # Every full-rule day is also a one-meal day, so the one-meal rule can never cost more.
    for factor in (1.0, 6.0, 15.0):
        dearer = {food_id: price / 1000 for food_id, price in _prices(animal_factor=factor).items()}
        full = generate_meals(replace(request, food_prices=dearer))
        one = generate_meals(replace(request, food_prices=dearer, one_animal_meal=True))
        assert one["one_animal_meal"] is True
        assert low_budget._day_cost(one, dearer) <= low_budget._day_cost(full, dearer)


def test_prices_are_per_plan_gram_and_the_players_own_price_wins(budget_store):
    store, ledger = budget_store, budget_store.ledger
    requests, _swaps = _variant_requests(
        ledger, json.loads(ledger.get_active_nutrition_plan()["targets_json"]), {}, low_budget=False,
    )
    staples = requests["training_day"].staples
    prices = low_budget.plan_gram_prices(ledger, staples)
    listed = food_budget.resolved_prices(ledger, store, [food["id"] for food in staples])
    assert set(prices) == set(listed)
    food_id = next(food_id for food_id, price in listed.items() if price["unit"] == "kg")
    assert prices[food_id] == pytest.approx(listed[food_id]["price_egp"] / 1000)
    ledger.upsert_food_price_override(food_id, 77.0, unit="kg", basis="plan")
    assert low_budget.plan_gram_prices(ledger, staples)[food_id] == pytest.approx(0.077)


def test_minimums_are_solved_once_for_the_same_inputs(budget_store, monkeypatch):
    store, ledger = budget_store, budget_store.ledger
    first = _read(ledger, store)

    def _no_solve(*_args):
        raise AssertionError("the minimums were solved again")

    monkeypatch.setattr(low_budget._Minimums, "_solve", _no_solve)
    assert _read(ledger, store) == first


# --- who may use it ------------------------------------------------------------------


def test_free_lifter_sees_only_the_plan_cost(budget_store, monkeypatch):
    store, ledger = budget_store, budget_store.ledger
    monkeypatch.setenv(plans.LIFTER_CLOSED_TRIAL_OVERRIDE_ENV, "0")
    monkeypatch.setattr(
        low_budget._Minimums, "_solve", lambda *_args: pytest.fail("a Free read must not solve minimums"),
    )
    state = _read(ledger, store)
    assert state["available"] is False and state["plan_weekly_cost"] > 0
    assert state["minimum_full_rule"] is None and state["minimum_low_budget"] is None
    for change in (
        lambda: low_budget.set_weekly_budget(ledger, store, 500),
        lambda: low_budget.set_low_budget(ledger, store, True),
    ):
        with pytest.raises(low_budget.LowBudgetError) as error:
            change()
        assert error.value.status_code == 403
        assert error.value.message_code == "nutrition_budget.pro_required.v1"
    assert ledger.get_nutrition_budget()["updated_at"] is None


def test_switch_off_ignores_a_saved_choice(budget_store, monkeypatch):
    store, ledger = budget_store, budget_store.ledger
    ledger.save_nutrition_budget(weekly_budget_egp=50, low_budget=True)
    monkeypatch.setenv(low_budget.LOW_BUDGET_ENV, "0")
    targets = json.loads(ledger.get_active_nutrition_plan()["targets_json"])
    requests, _swaps = _variant_requests(ledger, targets, {})
    assert all(asdict(request)["food_prices"] is None for request in requests.values())
    assert _read(ledger, store)["available"] is False


# --- API --------------------------------------------------------------------------------


def test_api_reads_saves_and_refuses(meals_api, monkeypatch):  # noqa: F811
    client, db, headers, _today = meals_api
    refused = client.put("/nutrition/budget/low", headers=headers, json={"enabled": True})
    assert refused.status_code == 409, refused.text
    assert refused.json()["message_code"] == "nutrition_budget.meals_off.v1"

    _enable(client, headers)
    refused = client.put("/nutrition/budget", headers=headers, json={"weekly_budget_egp": 700})
    assert refused.json()["message_code"] == "nutrition_budget.no_prices.v1"

    for food_id in ("protein", "alternative", "carb", "fat"):
        saved = client.put(
            f"/nutrition/food-prices/{food_id}", headers=headers, json={"price_egp": 90, "unit": "kg"},
        )
        assert saved.status_code == 200, saved.text
    saved = client.put("/nutrition/budget", headers=headers, json={"weekly_budget_egp": 700})
    assert saved.status_code == 200, saved.text
    assert set(saved.json()) == BUDGET_KEYS and saved.json()["weekly_budget_egp"] == 700
    on = client.put("/nutrition/budget/low", headers=headers, json={"enabled": True})
    assert on.status_code == 200 and on.json()["low_budget"] is True
    settled = _settled(lambda: client.get("/nutrition/budget", headers=headers).json())
    waited = {"calculating", "minimum_full_rule", "minimum_low_budget"}
    assert {key: settled[key] for key in BUDGET_KEYS - waited} == {
        key: on.json()[key] for key in BUDGET_KEYS - waited
    }
    off = client.put("/nutrition/budget/low", headers=headers, json={"enabled": False})
    assert off.json()["low_budget"] is False and off.json()["weekly_budget_egp"] == 700
    cleared = client.put("/nutrition/budget", headers=headers, json={"weekly_budget_egp": None})
    assert cleared.json()["weekly_budget_egp"] is None
    for bad in (49, 20_001, "x"):
        assert client.put(
            "/nutrition/budget", headers=headers, json={"weekly_budget_egp": bad},
        ).status_code == 422
    assert client.put("/nutrition/budget/low", headers=headers, json={"enabled": "yes"}).status_code == 422

    monkeypatch.setenv(plans.LIFTER_CLOSED_TRIAL_OVERRIDE_ENV, "0")
    refused = client.put("/nutrition/budget/low", headers=headers, json={"enabled": True})
    assert refused.status_code == 403
    assert refused.json()["message_code"] == "nutrition_budget.pro_required.v1"
    account_id = db.get_active_account_by_username("meal-player")["account_id"]
    plans.set_plan(db, account_id, plans.CAPABILITY_LIFTER, plans.PLAN_PRO)
    assert client.put("/nutrition/budget/low", headers=headers, json={"enabled": True}).status_code == 200
    with db.open_ledger(_ledger_id(db)) as ledger:
        assert ledger.get_nutrition_budget()["low_budget"] is True


# --- chat --------------------------------------------------------------------------------


NAMED = [
    "turn on low budget", "turn off the low budget button", "low budget button?", "what is low budget",
    "enable low buget", "is low budget on?", "شغل ميزانية قليلة", "اقفل ميزانية قليلة",
    "زرار الميزانية القليلة فين", "يعني ايه ميزانية قليلة", "شغل low budget", "shaghal el low budget",
    "sha8al mezaneya 2olayela", "what's my weekly budget", "change my weekly budget", "remove my budget",
    "ميزانيتي كام", "غير ميزانيتي", "emsa7 el mezaneya", "mezanety kam",
]
OTHER = [
    "make it cheaper", "my budget is 1500 a week", "ميزانيتي ضيقة", "عايز اكل على قد ميزانيتي",
    "how much does my food plan cost?", "how can i eat on a low budget", "ميزانيتي قليلة ايه اللي اكله",
    "turn on reminders", "what should i eat today",
]


@pytest.mark.parametrize("message", NAMED)
def test_chat_answers_in_code(budget_store, message):
    routed = _routed(budget_store, message)
    assert routed["intent"] == "telemetry_intercept"
    assert routed["intent_metadata"]["response_content"] in low_budget_chat.REPLIES.values()
    assert budget_store.ledger.get_nutrition_budget()["updated_at"] is None


@pytest.mark.parametrize("message", OTHER)
def test_chat_leaves_other_messages_alone(budget_store, message):
    content = (_routed(budget_store, message).get("intent_metadata") or {}).get("response_content")
    assert content not in low_budget_chat.REPLIES.values()


def _routed(store, message, before=()):
    state = {
        "messages": build_tail_messages([*before, {"role": "user", "content": message}]),
        "trainee_id": store.ledger.ledger_id, "display_language": "en",
    }
    return _route_player_turn(state, {"configurable": {"ledger": store.ledger, "store": store}})


def test_short_follow_up_and_switch_off(budget_store, monkeypatch):
    before = [
        {"role": "user", "content": "what is low budget"},
        {"role": "assistant", "content": low_budget_chat.REPLIES["en"]},
    ]
    follow_up = _routed(budget_store, "ok turn it on", before)
    assert follow_up["intent_metadata"]["response_content"] == low_budget_chat.REPLIES["en"]
    monkeypatch.setenv(low_budget.LOW_BUDGET_ENV, "0")
    content = (_routed(budget_store, "turn on low budget").get("intent_metadata") or {}).get("response_content")
    assert content not in low_budget_chat.REPLIES.values()


def test_model_history_never_holds_the_question_or_the_reply():
    records = [
        {"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"},
        {"role": "user", "content": "turn on low budget"},
        {"role": "assistant", "content": low_budget_chat.REPLIES["en"]},
        {"role": "user", "content": "يعني ايه ميزانية قليلة"},
        {"role": "assistant", "content": low_budget_chat.REPLIES["ar"]},
        {"role": "user", "content": "what is my next workout"},
    ]
    kept = [message.content for message in recent_history_messages(build_tail_messages(records), window_size=20)]
    assert kept == ["hi", "hello", "what is my next workout"]


# --- storage ------------------------------------------------------------------------------


def test_migration_v83_to_v84_matches_a_fresh_ledger(fresh_store, tmp_path):
    account_id = fresh_store.create_account("mig-1192")
    account = fresh_store.get_account(account_id)
    tables = ("nutrition_budget", "nutrition_budget_minimums")
    with fresh_store.open_ledger(account["ledger_id"]) as ledger:
        conn = ledger.conn

        def _shape():
            return {table: [tuple(col) for col in conn.execute(f"PRAGMA table_info({table})")] for table in tables}

        fresh = _shape()
        assert all(fresh.values())
        for table in tables:
            conn.execute(f"DROP TABLE {table}")
        set_ledger_schema_version(conn, 83)
        conn.commit()
        apply_lazy_migrations(conn, "mig-1192", tmp_path / "ledgers", tmp_path / "backups")
        apply_lazy_migrations(conn, "mig-1192", tmp_path / "ledgers", tmp_path / "backups")
        assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION == 91
        assert _shape() == fresh
        assert ledger.get_nutrition_budget() == {
            "weekly_budget_egp": None, "low_budget": False, "updated_at": None,
        }
        ledger.save_nutrition_budget(weekly_budget_egp=700, low_budget=True)
        assert ledger.get_nutrition_budget()["weekly_budget_egp"] == 700


def test_meals_screen_reads_the_rebuilt_plan(budget_store):
    store, ledger = budget_store, budget_store.ledger
    low_budget.set_low_budget(ledger, store, True)
    from datetime import date

    state = meals.read(ledger, date.today())
    assert state["status"] == "ready"
