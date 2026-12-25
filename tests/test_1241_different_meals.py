"""#1241: asking the assistant for a new eating plan when the targets already match.

It offers different meals for the same targets, keeps every meal rule, says so
when nothing else fits, and understands a Player who insists. No test calls a model.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, replace

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from agent import new_meals_chat
from agent.assistant_graph import _is_nutrition_rebuild_request, _normalize_nutrition_query
from core.different_meals import avoid_choices, changed_meals, main_proteins
from core.meal_combinations import load_meal_combinations
from core.meal_generator import BEFORE_TRAINING_SNACK_MIN_CARBS_G, MealGenerationInput, generate_meals
from core.meal_limits import FRIED_IDS
from database.ledger import nutrition_meals
from database.ledger.nutrition_meals import _variant_fingerprint, _variant_requests, resolve_variant
from service import low_budget, meals, nutrition
from tests.player_check import players
from tests.test_1159_swap_rules import CHICKEN, _seed_combo_store
from tests.test_1180_rebuild_after_doctor_number import _plans, _run_turn, _seed_coach_plan
from tests.test_1192_low_budget import _catalog_rows, budget_store  # noqa: F401 - fixture used by name
from tests.test_808_routing_swaps import program_store  # noqa: F401 - fixture used by name

DAY_TYPES = ("training_day", "rest_day")
ASK = "make me a new meal plan"
UNCHANGED = "Your Nutrition targets already match your current profile, so nothing changed."


@pytest.fixture
def meals_store(program_store, tmp_path):  # noqa: F811
    """One food of every approved group, so each meal has real alternatives."""
    return _seed_combo_store(program_store, tmp_path, sources=_catalog_rows())


def _payload(ledger):
    return json.loads(ledger.get_active_nutrition_plan()["meals_json"])


def _days(ledger):
    active = ledger.get_active_nutrition_plan()
    payload = json.loads(active["meals_json"])
    return {day_type: resolve_variant(ledger, active, payload, day_type) for day_type in DAY_TYPES}


def _rebuild(ledger):
    return nutrition.rebuild(ledger, ledger.get_active_nutrition_plan()["id"], different_meals=True)


def _assert_all_new_and_valid(ledger, before, after):
    for day_type in DAY_TYPES:
        assert not FRIED_IDS & {str(food["id"]) for meal in after[day_type]["meals"] for food in meal["foods"]}
        changed = changed_meals(main_proteins(before[day_type]), main_proteins(after[day_type]))
        assert {"breakfast", "lunch", "dinner"} <= changed, (day_type, changed)
        assert not after[day_type].get("animal_protein_relaxed")
    assert not nutrition.variants_break_meal_rules(ledger, after)


def _chat(store, monkeypatch, *messages, language="en"):
    """Send ``messages`` one after another and return the last state and every reply."""
    history, replies, state = [], [], {}
    for message in messages:
        state, reply = _run_turn(store, monkeypatch, message, history=history, display_language=language)
        history += [HumanMessage(content=message), AIMessage(content=reply)]
        replies.append(reply)
    return state, replies


# --- The builder -----------------------------------------------------------------


def test_nothing_to_avoid_keeps_the_meals_the_saved_inputs_and_the_cache_keys(meals_store):
    ledger = meals_store.ledger
    targets = json.loads(ledger.get_active_nutrition_plan()["targets_json"])
    requests, _swaps = _variant_requests(ledger, targets, {})
    for request in requests.values():
        assert request.avoid_proteins is None
        assert generate_meals(request) == generate_meals(replace(request, avoid_proteins={}))
        # Plans saved before #1241 and #1245 have neither field.
        newer = {"avoid_proteins", "day_budget_egp"}
        without = {key: value for key, value in asdict(request).items() if key not in newer}
        legacy = json.dumps(
            {
                "version": nutrition_meals.MEAL_GENERATION_CACHE_VERSION, "request": without,
                "replacements": [], "checked": False,
            },
            sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        )
        assert _variant_fingerprint(request, []) == hashlib.sha256(legacy.encode("utf-8")).hexdigest()
        changed = replace(request, avoid_proteins={"lunch": [CHICKEN]})
        assert _variant_fingerprint(changed, []) != _variant_fingerprint(request, [])
    assert all("avoid_proteins" not in frozen for frozen in _payload(ledger)["generation_requests"].values())


def test_a_meal_with_no_other_protein_keeps_its_own(program_store, tmp_path):  # noqa: F811
    ledger = _seed_combo_store(program_store, tmp_path).ledger
    targets = json.loads(ledger.get_active_nutrition_plan()["targets_json"])
    request = _variant_requests(ledger, targets, {})[0]["rest_day"]
    everything = [str(food["id"]) for food in request.staples]
    normal = generate_meals(request)
    kept = generate_meals(replace(request, avoid_proteins=dict.fromkeys(("breakfast", "lunch", "dinner"), everything)))
    assert kept == normal


def test_choices_start_with_the_whole_food_family():
    rules = load_meal_combinations()
    first, *rest = avoid_choices(rules, {"breakfast": "2707154", "lunch": CHICKEN, "dinner": CHICKEN})
    assert {str(food_id) for food_id in rules["groups"]["chicken"]} <= set(first["lunch"])
    assert first["lunch"] == first["dinner"]
    assert {str(food_id) for food_id in rules["groups"]["eggs_cooked"]} <= set(first["breakfast"])
    # Every choice leaves out the whole family, so chicken never comes back as another chicken (#1264).
    assert {"lunch": first["lunch"]} in rest and {"dinner": first["dinner"]} in rest
    assert avoid_choices(None, {}) == []


@pytest.mark.parametrize("before, after, changed", [
    ("173798", "2707367", False),  # foul as another foul
    ("2707425", "172421", False),  # lentils as other lentils
    ("2707154", "2707156", False),  # boiled eggs as an omelette
    ("173798", "2707425", True),
])
def test_another_record_of_the_same_food_is_not_a_change(before, after, changed):
    rules = load_meal_combinations()
    assert bool(changed_meals({"dinner": before}, {"dinner": after}, rules)) is changed


def test_choices_after_the_first_are_searched_on_both_processes(monkeypatch):
    from core import meal_execution

    used = []

    def _start(_function, request, key, *, pool=None):
        used.append((key, pool))
        found = meal_execution.Future()
        found.set_result({"for": request})
        return found

    monkeypatch.setattr(meal_execution, "_start", _start)
    meal_execution.generate_choices_bounded([("second", "a"), ("third", "b")])
    assert used == list(zip("ab", meal_execution._cheapest_pools.values()))


# --- Building and saving -----------------------------------------------------------


def test_new_meals_differ_follow_the_rules_and_stay_the_same_later(meals_store):
    ledger = meals_store.ledger
    targets = json.loads(ledger.get_active_nutrition_plan()["targets_json"])
    before = _days(ledger)

    assert _rebuild(ledger) == {"state": "different_meals", "kept": []}

    after = _days(ledger)
    _assert_all_new_and_valid(ledger, before, after)
    assert json.loads(ledger.get_active_nutrition_plan()["targets_json"]) == targets
    payload = _payload(ledger)
    assert payload["swaps"] == {"training_day": {}, "rest_day": {}}
    assert all(frozen["avoid_proteins"] for frozen in payload["generation_requests"].values())
    # Solved again from the pinned inputs alone, the meals are the same ones.
    unsolved = {**payload, "variants": {}}
    active = ledger.get_active_nutrition_plan()
    for day_type in DAY_TYPES:
        assert resolve_variant(ledger, active, unsolved, day_type)["meals"] == after[day_type]["meals"]
    assert nutrition.rebuild_preview(ledger)["state"] == "unchanged"


def test_the_snack_before_evening_training_keeps_enough_carbs(meals_store):
    ledger = meals_store.ledger
    with ledger.ledger_transaction():
        ledger.save_meal_setup({**ledger.get_meal_setup(), "meal_count": 3, "training_time": "evening"})
    assert nutrition.save_refreshed_meals(ledger, ledger.get_active_nutrition_plan())
    before = _days(ledger)
    assert _rebuild(ledger)["state"] == "different_meals"
    after = _days(ledger)
    _assert_all_new_and_valid(ledger, before, after)
    snack = next(meal for meal in after["training_day"]["meals"] if meal["slot"] == "afternoon_snack")
    assert snack["totals"]["carbs_g"] >= BEFORE_TRAINING_SNACK_MIN_CARBS_G - 1e-6


def test_asking_again_and_again_always_moves_on(meals_store):
    ledger = meals_store.ledger
    for _ in range(4):
        before = _days(ledger)
        assert _rebuild(ledger)["state"] == "different_meals"
        _assert_all_new_and_valid(ledger, before, _days(ledger))


def _restrict(ledger, **restrictions):
    """Save the restrictions and give the Player meals that follow them."""
    setup = ledger.get_meal_setup()
    with ledger.ledger_transaction():
        ledger.save_meal_setup({**setup, "restrictions": {**setup["restrictions"], **restrictions}})
    assert nutrition.save_refreshed_meals(ledger, ledger.get_active_nutrition_plan())


def test_food_allergies_hold(meals_store):
    ledger = meals_store.ledger
    _restrict(ledger, allergies=["fish", "eggs"])
    before = _days(ledger)
    assert _rebuild(ledger)["state"] == "different_meals"
    after = _days(ledger)
    for day_type in DAY_TYPES:
        assert changed_meals(main_proteins(before[day_type]), main_proteins(after[day_type]))
        assert nutrition_meals.meals_still_allowed(ledger, after[day_type]["meals"])
    assert not nutrition.variants_break_meal_rules(ledger, after)


def test_fasting_vegan_meals_stay_vegan(meals_store):
    ledger = meals_store.ledger
    _restrict(ledger, vegetarian=True, vegan=True)
    targets = {"calories": 2300, "protein_g": 100, "carbs_g": 320, "fat_g": 68}
    entry = "2026-12-25"
    frozen = nutrition_meals.generate_variants(ledger, targets, {})["generation_requests"]
    before = {
        day_type: nutrition_meals._generate_normal(ledger, entry, day_type, MealGenerationInput(**request), [])
        for day_type, request in frozen.items()
    }
    payload, _kept = nutrition_meals.generate_different_meals_payload(ledger, targets, before, None, entry)
    after = payload["variants"]
    vegan = {str(food["id"]) for food in MealGenerationInput(**frozen["rest_day"]).staples if food["vegan"] is True}
    for day_type in DAY_TYPES:
        changed = changed_meals(main_proteins(before[day_type]), main_proteins(after[day_type]))
        assert {"lunch", "dinner"} <= changed
        assert {str(food["id"]) for meal in after[day_type]["meals"] for food in meal["foods"]} <= vegan
    assert not nutrition.variants_break_meal_rules(ledger, after)


def test_meals_that_would_miss_the_targets_by_more_are_not_offered(meals_store):
    # Without animal foods this protein target is already out of reach, and tofu comes closest.
    ledger = meals_store.ledger
    _restrict(ledger, vegetarian=True, vegan=True)
    days, plans = _days(ledger), _plans(ledger)
    assert _rebuild(ledger)["state"] == "no_different_meals"
    assert _days(ledger) == days and _plans(ledger) == plans


def test_doctor_protein_number_holds(meals_store):
    ledger = meals_store.ledger
    ledger.upsert_health_condition(
        "kidney_failure", status="saved", step=None, offer_id=None, doctor_protein_g=100, language="en",
    )
    plan = nutrition.rebuild_preview(ledger)
    assert nutrition.rebuild(ledger, plan["plan_id"])["state"] == "rebuilt"
    before = _days(ledger)
    result = _rebuild(ledger)
    after = _days(ledger)
    assert result["state"] == "different_meals"
    assert after != before
    assert all(day["totals"]["protein_g"] <= 100 + 1e-6 for day in after.values())


def test_low_budget_keeps_its_rule_and_never_passes_the_budget(budget_store):  # noqa: F811
    store, ledger = budget_store, budget_store.ledger
    low_budget.set_low_budget(ledger, store, True)
    before, cheapest = _days(ledger), low_budget.read(ledger, store)["plan_weekly_cost"]

    assert nutrition.new_meals_offer(ledger) == {"state": "ready", "may_cost_more": True}
    assert _rebuild(ledger)["state"] == "different_meals"
    after, cost = _days(ledger), low_budget.read(ledger, store)["plan_weekly_cost"]
    assert any(changed_meals(main_proteins(before[day]), main_proteins(after[day])) for day in DAY_TYPES)
    assert all(frozen["food_prices"] for frozen in _payload(ledger)["generation_requests"].values())
    assert not nutrition.variants_break_meal_rules(ledger, after)
    assert cost >= cheapest - 1

    # A weekly budget the current plan meets is still met by the next meals.
    budget = round(cost + 5, 2)
    low_budget.set_weekly_budget(ledger, store, budget)
    _rebuild(ledger)
    state = low_budget.read(ledger, store)
    assert state["low_budget"] is True and state["rule_in_force"] == "full"
    assert state["plan_weekly_cost"] <= budget + 1


def test_one_meal_rule_gives_foods_the_player_calls_different(budget_store):  # noqa: F811
    """A budget under the full rule's cost keeps animal protein in one meal (#1264)."""
    store, ledger = budget_store, budget_store.ledger
    low_budget.set_low_budget(ledger, store, True)
    full = low_budget.read(ledger, store)["plan_weekly_cost"]
    budget = round(full * 0.85, 2)
    low_budget.set_weekly_budget(ledger, store, budget)
    state = low_budget.read(ledger, store)
    assert state["rule_in_force"] == "one_meal"
    before = _days(ledger)

    result = _rebuild(ledger)

    after, rules = _days(ledger), load_meal_combinations()
    if result["state"] == "no_different_meals":
        assert after == before
        return
    kept = {(day, slot) for day, slot in result["kept"]}
    for day in DAY_TYPES:
        mains = main_proteins(before[day])
        changed = changed_meals(mains, main_proteins(after[day]), rules)
        assert {slot for slot in mains if slot not in changed} == {slot for kept_day, slot in kept if kept_day == day}
    assert len(kept) < sum(len(main_proteins(before[day])) for day in DAY_TYPES)
    assert low_budget.read(ledger, store)["plan_weekly_cost"] <= max(budget, state["plan_weekly_cost"]) + 1


def test_a_budget_that_covers_the_normal_plan_also_limits_the_different_meals(budget_store):  # noqa: F811
    """Those plans are built without prices (#1245), and still may not pass the budget."""
    store, ledger = budget_store, budget_store.ledger
    budget = round(low_budget.read(ledger, store)["plan_weekly_cost"]) + 5
    low_budget.set_weekly_budget(ledger, store, budget)
    low_budget.set_low_budget(ledger, store, True)
    assert not any(frozen.get("food_prices") for frozen in _payload(ledger)["generation_requests"].values())

    for _ in range(3):
        _rebuild(ledger)
        assert low_budget.read(ledger, store)["plan_weekly_cost"] <= budget + 1


def test_the_budget_check_counts_every_food_and_refuses_one_without_a_price(budget_store):  # noqa: F811
    store, ledger = budget_store, budget_store.ledger
    current = _days(ledger)
    requests, _ = _variant_requests(ledger, json.loads(ledger.get_active_nutrition_plan()["targets_json"]), {})
    dearer = json.loads(json.dumps(current["training_day"]))
    dearer["meals"][0]["foods"][0]["grams"] *= 50
    unpriced = json.loads(json.dumps(current["training_day"]))
    unpriced["meals"][0]["foods"][0]["id"] = "no-price"

    # With the button off the budget is only information.
    assert nutrition_meals._low_budget_check(ledger, requests, current)({"training_day": dearer})
    low_budget.set_weekly_budget(ledger, store, round(low_budget.read(ledger, store)["plan_weekly_cost"]) + 5)
    low_budget.set_low_budget(ledger, store, True)
    within = nutrition_meals._low_budget_check(ledger, requests, current)
    assert within({"training_day": current["training_day"]})
    assert not within({"training_day": dearer})
    assert not within({"training_day": unpriced})


def test_a_new_budget_builds_again_after_different_meals(budget_store):  # noqa: F811
    store, ledger = budget_store, budget_store.ledger
    low_budget.set_weekly_budget(ledger, store, round(low_budget.read(ledger, store)["plan_weekly_cost"]) + 400)
    low_budget.set_low_budget(ledger, store, True)
    assert _rebuild(ledger)["state"] == "different_meals"
    low_budget.set_weekly_budget(ledger, store, round(low_budget.read(ledger, store)["plan_weekly_cost"]) + 500)
    assert not any(frozen.get("avoid_proteins") for frozen in _payload(ledger)["generation_requests"].values())


def test_one_animal_meal_a_day_also_gets_other_meals(budget_store):  # noqa: F811
    store, ledger = budget_store, budget_store.ledger
    low_budget.set_weekly_budget(ledger, store, 50)
    low_budget.set_low_budget(ledger, store, True)
    plan = ledger.get_active_nutrition_plan()["id"]
    before = low_budget.read(ledger, store)["plan_weekly_cost"]
    result = _rebuild(ledger)
    # The budget is already passed, so only meals that cost no more are allowed.
    if result["state"] == "different_meals":
        assert not nutrition.variants_break_meal_rules(ledger, _days(ledger))
        assert low_budget.read(ledger, store)["rule_in_force"] == "one_meal"
    else:
        assert result == {"state": "no_different_meals"}
        assert ledger.get_active_nutrition_plan()["id"] == plan
    assert low_budget.read(ledger, store)["plan_weekly_cost"] <= before + 1


# --- The chat -----------------------------------------------------------------------


def test_offer_yes_builds_and_no_keeps(meals_store, monkeypatch):
    store, ledger = meals_store, meals_store.ledger
    plans, before = _plans(ledger), _days(ledger)
    state, (offer,) = _chat(store, monkeypatch, ASK)
    assert offer == new_meals_chat.offer_text("en")
    assert "replace your current meals and food swaps" in offer
    assert [action["label_en"] for action in state["reply_actions"]] == ["Yes, new meals", "No"]
    assert _plans(ledger) == plans

    state, replies = _chat(store, monkeypatch, ASK, "no")
    assert "Nothing changed" in replies[-1] and _plans(ledger) == plans
    assert ledger.get_pending_nutrition_rebuild() is None

    state, replies = _chat(store, monkeypatch, ASK, "yes")
    assert replies[-1] == new_meals_chat.built_text("en") and state["nutrition_updated"] is True
    _assert_all_new_and_valid(ledger, before, _days(ledger))


def test_the_button_works_and_a_newer_plan_is_stale(meals_store, monkeypatch):
    store, ledger = meals_store, meals_store.ledger
    state, (offer,) = _chat(store, monkeypatch, ASK, language="ar")
    assert offer == new_meals_chat.offer_text("en")  # an English message gets an English reply
    yes = state["reply_actions"][0]["answer"]
    meals._save_player_meals(ledger, ledger.get_active_nutrition_plan(), _payload(ledger))
    plans = _plans(ledger)
    _state, reply = _run_turn(
        store, monkeypatch, yes, history=[HumanMessage(content=ASK), AIMessage(content=offer)], display_language="en",
    )
    assert "changed after I showed that rebuild" in reply and _plans(ledger) == plans


def test_no_other_meals_says_so_and_keeps_the_plan(program_store, tmp_path, monkeypatch):  # noqa: F811
    store = program_store
    players.move_in(players.NOTHING_CHEAPER, store, tmp_path)  # one protein food in the whole catalog
    plans = _plans(store.ledger)
    _state, replies = _chat(store, monkeypatch, ASK, "yes")
    assert replies[-1] == new_meals_chat.NOTHING_DIFFERENT[0]
    assert _plans(store.ledger) == plans


def test_a_kept_main_protein_is_named_in_the_reply():
    english = new_meals_chat.built_text("en", [("rest_day", "lunch"), ("rest_day", "dinner")])
    assert "for lunch on rest days, dinner on rest days, so it stays the same there" in english
    arabic = new_meals_chat.built_text("ar", [("training_day", "breakfast")])
    assert "فطار أيام التمرين" in arabic and "{" not in arabic


@pytest.mark.parametrize("message", [
    "no I want one", "yes give me new meals", "i wnt new mels", "just give me a diffrent plan", "another one please",
    "la ana 3ayez nezam gdeed", "3awza wagbat tanya", "لا عايزة واحدة جديدة", "بس أنا محتاج وجبات مختلفه",
])
@pytest.mark.parametrize("previous", [UNCHANGED, "offer"])
def test_insisting_reaches_the_offer(meals_store, monkeypatch, message, previous):
    store, ledger = meals_store, meals_store.ledger
    if previous == "offer":
        _state, (previous,) = _chat(store, monkeypatch, ASK)
    plans = _plans(ledger)
    state, reply = _run_turn(
        store, monkeypatch, message, display_language="en",
        history=[HumanMessage(content=ASK), AIMessage(content=previous)],
    )
    assert state["intent"] == "nutrition_rebuild"
    if previous != UNCHANGED and message.startswith("yes"):
        assert reply == new_meals_chat.built_text("en")  # a yes to the offer it follows
        return
    # The app answers some Franco sentences in Arabic, as it does everywhere else.
    arabic = message.startswith("la ana") or any("\u0600" <= char <= "\u06ff" for char in message)
    language = "ar" if arabic else "en"
    assert reply == new_meals_chat.offer_text(language, again=previous != UNCHANGED)
    assert reply != previous and _plans(ledger) == plans
    assert ledger.get_pending_nutrition_rebuild()["different_meals"] is True


@pytest.mark.parametrize("message", [
    "how much protein is in eggs", "thanks", "no thanks", "no need", "I don't want new meals", "no new meals",
    "give me a new program", "i want chicken", "i want one more set", "why?", "i want meat", "log a new meal",
    "مش عايز وجبات جديدة", "عايز تمرين جديد", "عايز اكل ارخص", "شكرا", "msh 3ayez wagbat gdeda", "3ayez tamreen gdeed",
])
def test_other_messages_are_not_taken_for_insisting(message):
    assert new_meals_chat.insists(_normalize_nutrition_query(message)) is False


def test_insisting_words_mean_nothing_after_another_reply(meals_store):
    from agent.assistant_graph import _is_new_meals_followup

    history = [HumanMessage(content="hi"), AIMessage(content="Which exercise?"), HumanMessage(content="i want another one")]
    assert _is_new_meals_followup("i want another one", history) is False
    history[1] = AIMessage(content=UNCHANGED)
    assert _is_new_meals_followup("i want another one", history) is True


@pytest.mark.parametrize(("message", "expected"), [
    ("give me new meals", True), ("can you change my meals?", True), ("عايز وجبات جديدة", True),
    ("غيرلي الوجبات", True), ("3ayez wagbat gdeda", True), ("change my meals to 4", False),
    ("log new meals", False), ("do i need new meals?", False), ("متغيرش الوجبات", False),
    ("عايز اكل تاني", False), ("don't change my meals", False),
])
def test_new_meals_without_the_word_plan(message, expected):
    assert _is_nutrition_rebuild_request(message) is expected


def test_meals_off_points_to_the_switch(meals_store, monkeypatch):
    store, ledger = meals_store, meals_store.ledger
    ledger.set_nutrition_meal_preference(False)
    _state, replies = _chat(store, monkeypatch, ASK, "no i want one")
    assert replies == [UNCHANGED, new_meals_chat.MEALS_OFF[0]]
    assert ledger.get_pending_nutrition_rebuild() is None


def test_a_coach_plan_is_never_changed(meals_store, monkeypatch):
    store, ledger = meals_store, meals_store.ledger
    _state, (offer,) = _chat(store, monkeypatch, ASK)
    targets = json.loads(ledger.get_active_nutrition_plan()["targets_json"])
    _seed_coach_plan(ledger, targets=targets)
    monkeypatch.setattr(
        store, "get_active_assignment_for_player", lambda _player: {"assignment_id": "assign-1"}, raising=False,
    )
    plans = _plans(ledger)
    history = [HumanMessage(content=ASK), AIMessage(content=offer)]
    for message in ("yes", ASK):
        _state, reply = _run_turn(
            store, monkeypatch, message, history=history, display_language="en", player_account_id="player-1",
        )
        assert "Your Coach controls your Nutrition plan" in reply
    assert _plans(ledger) == plans
    assert nutrition.planned_meals(ledger, ledger.get_active_nutrition_plan()) == {}
