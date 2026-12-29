"""The Meal check's Players cover what a Player can choose, and it never uses the sample foods (#1259)."""

from __future__ import annotations

from typing import get_args

import pytest

from core.meal_setup import ALLERGENS as APP_ALLERGENS
from core.nutrition_targets import ACTIVITY_FACTORS, PACE_RATES
from svc.schemas import MealSetupIn, NutritionScreeningIn
from tests.catalog import FIXTURES
from tests.meal_check import kitchen, players
from tests.meal_check.players import PLAYERS


def _all(name):
    return {getattr(player, name) for player in PLAYERS}


def test_the_list_covers_every_choice():
    assert _all("goal") == set(PACE_RATES) and _all("pace") == set(PACE_RATES["lose"])
    assert _all("activity") == set(ACTIVITY_FACTORS) and _all("sex") == {"male", "female"}
    assert _all("meals") == set(get_args(MealSetupIn.model_fields["meal_count"].annotation))
    assert _all("training_days") == set(range(1, 7)) and _all("training_time") == set(players.TIMES)
    assert _all("diet") == set(players.DIETS)
    assert min(_all("weight_kg")) < 45 and max(_all("weight_kg")) > 150
    assert {allergen for player in PLAYERS for allergen in player.allergies} == set(APP_ALLERGENS)
    assert {None} < _all("weekly_budget") and sum(player.low_budget for player in PLAYERS) > 100


def test_the_list_covers_every_health_condition():
    [choices] = get_args(NutritionScreeningIn.model_fields["conditions"].annotation)
    assert {name for player in PLAYERS for name in player.conditions} == set(get_args(choices))
    for player in PLAYERS:
        needs_number = bool(set(player.conditions) & set(players.DOCTOR_CONDITIONS))
        assert (player.doctor_protein_g is not None) == needs_number, player.id


def test_the_list_is_mostly_ordinary_players_with_their_own_names():
    ordinary = [player for player in PLAYERS if not player.safety]
    assert 250 <= len(PLAYERS) <= 330 and len(ordinary) > len(PLAYERS) / 2
    assert len({player.id for player in PLAYERS}) == len(PLAYERS)
    assert all(len(player.id) <= 60 for player in PLAYERS)


def test_every_safety_player_gets_both_builds():
    assert all(player.low_budget for player in PLAYERS if player.safety)
    ordinary = [player for player in PLAYERS if player.low_budget and not player.safety]
    assert {player.goal for player in ordinary} == set(PACE_RATES)


def test_missing_food_values_stop_the_check(monkeypatch, tmp_path):
    monkeypatch.delenv(kitchen.INPUTS_ENV, raising=False)
    with pytest.raises(kitchen.FoodValuesMissing, match="Set MAYOS_FOOD_INPUTS"):
        kitchen.food_values()
    monkeypatch.setenv(kitchen.INPUTS_ENV, str(tmp_path))
    with pytest.raises(kitchen.FoodValuesMissing, match="can't be read"):
        kitchen.food_values()


def test_the_sample_is_never_taken_for_the_real_food_values(monkeypatch, tmp_path):
    for sample, name in (("smoke_food_library.csv", "food_library.csv"), ("smoke_food_portions.csv", "food_portions.csv")):
        (tmp_path / name).write_bytes((FIXTURES / sample).read_bytes())
    monkeypatch.setenv(kitchen.INPUTS_ENV, str(tmp_path))
    with pytest.raises(kitchen.FoodValuesMissing, match="isn't production's file"):
        kitchen.food_values()
