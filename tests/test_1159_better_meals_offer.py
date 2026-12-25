"""Ticket #1159 part C: the "Better meals are ready" offer for plans built under older rules."""

from __future__ import annotations

import json
from datetime import date

import pytest

from database.ledger import nutrition_meals
from database.ledger.nutrition_meals import built_under_older_rules
from database.migration_manager import (
    CURRENT_LEDGER_SCHEMA_VERSION,
    apply_lazy_migrations,
    get_ledger_schema_version,
    set_ledger_schema_version,
)
from service import meal_offer, meals, nutrition
from service.meal_offer import MealOfferError
from tests.test_1159_swap_rules import CHICKEN, MILK, _seed_combo_store
from tests.test_1180_rebuild_after_doctor_number import (
    PROFILE,
    SETUP,
    _food_from_catalog,
    _meal,
    _plans,
    _seed_coach_plan,
    _seed_plan_with_saved_meals,
    _variant,
)
from tests.test_808_routing_swaps import program_store  # noqa: F401 - fixture used by name
from tests.test_meals_api import _ledger_id, api, meals_api  # noqa: F401 - fixtures used by name

NOT_OFFERED = {"offered": False, "plan_version_id": None}


@pytest.fixture
def store(program_store, tmp_path):  # noqa: F811
    return _seed_combo_store(program_store, tmp_path, profile=PROFILE, setup=SETUP)


def _seed_old_plan(ledger):
    """A plan saved before the meal rules: chicken with milk for breakfast, no pinned input."""
    breakfast = _meal("breakfast", [
        _food_from_catalog(ledger, CHICKEN, 150, "protein"),
        _food_from_catalog(ledger, MILK, 200, "carb"),
    ])
    variant = _variant([breakfast])
    _seed_plan_with_saved_meals(
        ledger, ledger.get_active_nutrition_plan(), {"training_day": variant, "rest_day": variant})
    return ledger.get_active_nutrition_plan()


def test_plan_from_before_the_rules_is_offered_and_never_changes_by_itself(store):
    ledger = store.ledger
    plan = _seed_old_plan(ledger)
    before = _plans(ledger)
    assert meal_offer.read(ledger) == {"offered": True, "plan_version_id": plan["id"]}
    meals.read(ledger, date.today())
    assert _plans(ledger) == before


def test_yes_saves_new_meals_for_the_same_targets_and_ends_the_offer(store):
    ledger = store.ledger
    plan = _seed_old_plan(ledger)
    count = len(_plans(ledger))
    assert meal_offer.accept(ledger, plan["id"]) == NOT_OFFERED

    saved = ledger.get_active_nutrition_plan()
    assert len(_plans(ledger)) == count + 1
    assert saved["targets_json"] == plan["targets_json"]
    payload = json.loads(saved["meals_json"])
    assert {variant["status"] for variant in payload["variants"].values()} == {"ready"}
    assert not nutrition.variants_break_meal_rules(ledger, payload["variants"])
    assert not built_under_older_rules(ledger, payload)
    assert meal_offer.read(ledger) == NOT_OFFERED


def test_no_keeps_the_meals_and_asks_again_only_after_newer_rules(store, monkeypatch):
    ledger = store.ledger
    plan = _seed_old_plan(ledger)
    before = _plans(ledger)
    assert meal_offer.decline(ledger, plan["id"]) == NOT_OFFERED
    assert _plans(ledger) == before
    assert meal_offer.read(ledger) == NOT_OFFERED
    with pytest.raises(MealOfferError):
        meal_offer.accept(ledger, plan["id"])

    monkeypatch.setattr(meal_offer, "MEAL_GENERATION_CACHE_VERSION", nutrition_meals.MEAL_GENERATION_CACHE_VERSION + 1)
    assert meal_offer.read(ledger)["offered"] is True


def test_old_plan_number_is_refused_for_both_answers(store):
    ledger = store.ledger
    plan = _seed_old_plan(ledger)
    before = _plans(ledger)
    for answer in (meal_offer.accept, meal_offer.decline):
        with pytest.raises(MealOfferError) as refused:
            answer(ledger, plan["id"] - 1)
        assert refused.value.message_code == "meal_offer.changed.v1"
    assert _plans(ledger) == before
    assert meal_offer.read(ledger)["offered"] is True


def test_when_no_meals_fit_the_plan_stays_and_the_offer_stops(store, monkeypatch):
    ledger = store.ledger
    plan = _seed_old_plan(ledger)
    before = _plans(ledger)
    monkeypatch.setattr(nutrition, "generate_fresh_meals_payload", lambda *_args, **_kwargs: None)
    with pytest.raises(MealOfferError) as refused:
        meal_offer.accept(ledger, plan["id"])
    assert refused.value.message_code == "meal_offer.unavailable.v1"
    assert _plans(ledger) == before
    assert meal_offer.read(ledger) == NOT_OFFERED


def test_plan_changed_while_the_meals_were_built_is_not_overwritten(store, monkeypatch):
    ledger = store.ledger
    plan = _seed_old_plan(ledger)
    real = nutrition.generate_fresh_meals_payload

    def _changed_meanwhile(*args, **kwargs):
        payload = real(*args, **kwargs)
        _seed_old_plan(ledger)
        return payload

    monkeypatch.setattr(nutrition, "generate_fresh_meals_payload", _changed_meanwhile)
    with pytest.raises(MealOfferError) as refused:
        meal_offer.accept(ledger, plan["id"])
    assert refused.value.message_code == "meal_offer.changed.v1"
    active = ledger.get_active_nutrition_plan()
    assert active["id"] == plan["id"] + 1
    assert ledger.get_declined_meal_rules_version() is None


def _pinned_today(ledger):
    """Accept the offer, so the plan is pinned under today's rules."""
    meal_offer.accept(ledger, _seed_old_plan(ledger)["id"])
    active = ledger.get_active_nutrition_plan()
    return active, json.loads(active["meals_json"])


def test_a_players_own_swap_that_bends_a_rule_is_not_an_old_plan(store):
    ledger = store.ledger
    active, payload = _pinned_today(ledger)
    odd = _meal("breakfast", [
        _food_from_catalog(ledger, CHICKEN, 150, "protein", swapped=True),
        _food_from_catalog(ledger, MILK, 200, "carb"),
    ])
    for variant in payload["variants"].values():
        variant["meals"][0] = {**variant["meals"][0], "foods": odd["foods"], "totals": odd["totals"]}
    with ledger.ledger_transaction(immediate=True):
        meals._save_player_meals(ledger, active, payload)
    assert nutrition.saved_meals_break_rules(ledger, ledger.get_active_nutrition_plan())
    assert meal_offer.read(ledger) == NOT_OFFERED


@pytest.mark.parametrize("missing", ["before_training_rules", "animal_protein_rule", "meal_amount_limits"])
def test_each_missing_rule_makes_the_pinned_input_old_unless_it_is_switched_off(store, monkeypatch, missing):
    ledger = store.ledger
    _active, payload = _pinned_today(ledger)
    assert not built_under_older_rules(ledger, payload)
    for frozen in payload["generation_requests"].values():
        frozen[missing] = None
    assert built_under_older_rules(ledger, payload)
    monkeypatch.setenv({
        "before_training_rules": "BEFORE_TRAINING_MEALS_ENABLED",
        "animal_protein_rule": "ANIMAL_PROTEIN_MEALS_ENABLED",
        "meal_amount_limits": "MEAL_AMOUNT_LIMITS_ENABLED",
    }[missing], "0")
    assert not built_under_older_rules(ledger, payload)


def test_a_three_meal_evening_plan_without_the_snack_is_offered_it(store):
    ledger = store.ledger
    setup = ledger.get_meal_setup()
    assert (setup["meal_count"], setup["training_time"]) == (3, "evening")
    active, payload = _pinned_today(ledger)
    assert payload["generation_requests"]["training_day"]["training_snack"] is True
    payload["generation_requests"]["training_day"]["training_snack"] = None
    training = payload["variants"]["training_day"]
    training["meals"] = [meal for meal in training["meals"] if not meal.get("before_training_snack")]
    with ledger.ledger_transaction(immediate=True):
        meals._save_player_meals(ledger, active, payload)

    offer = meal_offer.read(ledger)
    assert offer["offered"] is True
    meal_offer.accept(ledger, offer["plan_version_id"])
    rebuilt = json.loads(ledger.get_active_nutrition_plan()["meals_json"])
    assert rebuilt["generation_requests"]["training_day"]["training_snack"] is True
    assert meal_offer.read(ledger) == NOT_OFFERED


def test_no_offer_for_blocked_targets_coach_plans_switched_off_meals_or_the_kill_switch(store, monkeypatch):
    ledger = store.ledger
    _seed_old_plan(ledger)
    monkeypatch.setenv("BETTER_MEALS_OFFER_ENABLED", "0")
    assert meal_offer.read(ledger) == NOT_OFFERED
    monkeypatch.delenv("BETTER_MEALS_OFFER_ENABLED")
    assert meal_offer.read(ledger)["offered"] is True

    ledger.set_nutrition_meal_preference(False)
    assert meal_offer.read(ledger) == NOT_OFFERED
    ledger.set_nutrition_meal_preference(True)

    with monkeypatch.context() as blocked:
        blocked.setattr(nutrition, "targets_blocked", lambda _ledger: True)
        assert meal_offer.read(ledger) == NOT_OFFERED

    _seed_coach_plan(ledger, targets=json.loads(ledger.get_active_nutrition_plan()["targets_json"]))
    assert meal_offer.read(ledger) == NOT_OFFERED


def test_api_reads_and_answers_the_offer(meals_api, monkeypatch):  # noqa: F811
    client, db, headers, _today = meals_api
    assert client.get("/nutrition/meals/offer", headers=headers).json() == NOT_OFFERED
    refused = client.post("/nutrition/meals/offer", headers=headers, json={"accept": True, "plan_version_id": 1})
    assert refused.status_code == 409, refused.text
    assert refused.json()["message_code"] == "meal_offer.changed.v1"

    with db.open_ledger(_ledger_id(db)) as ledger:
        plan_id = ledger.get_active_nutrition_plan()["id"]
    monkeypatch.setattr(
        meal_offer, "_offered_plan",
        lambda ledger: None if ledger.get_declined_meal_rules_version() else ledger.get_active_nutrition_plan())
    assert client.get("/nutrition/meals/offer", headers=headers).json() == {
        "offered": True, "plan_version_id": plan_id}
    declined = client.post(
        "/nutrition/meals/offer", headers=headers, json={"accept": False, "plan_version_id": plan_id})
    assert declined.status_code == 200, declined.text
    assert declined.json() == NOT_OFFERED
    assert client.get("/nutrition/meals/offer", headers=headers).json() == NOT_OFFERED
    assert client.post("/nutrition/meals/offer", headers=headers, json={"accept": "yes"}).status_code == 422


def test_migration_v84_to_v85_matches_a_fresh_ledger(store, tmp_path):
    ledger = store.ledger
    conn = ledger.conn

    def _shape():
        return [tuple(col) for col in conn.execute("PRAGMA table_info(nutrition_meal_offer)")]

    fresh = _shape()
    assert fresh
    conn.execute("DROP TABLE nutrition_meal_offer")
    set_ledger_schema_version(conn, 84)
    conn.commit()
    for _ in range(2):
        apply_lazy_migrations(conn, "mig-1159c", tmp_path / "ledgers", tmp_path / "backups")
    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION == 85
    assert _shape() == fresh
    assert ledger.get_declined_meal_rules_version() is None
