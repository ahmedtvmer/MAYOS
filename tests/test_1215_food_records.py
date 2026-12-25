"""Ticket #1215: a curated food name must match the nutrition record behind it.

``data/food_library.csv`` is not in git, so the record names come from
``data/food_vegan.csv``, which keeps them next to each reviewed food.
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from database.ledger import nutrition_meals
from database.ledger.nutrition_swap_foods import RETIRED_STAPLES

DATA = Path(__file__).resolve().parents[1] / "data"
COOKED = r"\b(boiled|cooked|roasted|baked|fried|grilled|poached|scrambled)\b"
#: Words that say how a food is prepared, not which food it is.
PREPARATION = {
    "raw", "cooked", "boiled", "baked", "roasted", "grilled", "fried", "dry", "dried", "fresh", "canned",
    "with", "without", "from", "and", "added", "salt", "unsalted", "salted", "fat", "low", "skin", "plain",
    "whole", "drained", "peeled", "seed",
}
#: Checked by hand: the record uses another name for the same food.
SAME_FOOD = {"169354"}  # Molokhia is jute


def _rows(name):
    with (DATA / name).open(newline="", encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def _stem(word):
    return re.sub(r"(ies|es|e|s|y)$", "", word)


def _food_words(name):
    skip = {_stem(word) for word in PREPARATION}
    return {_stem(word) for word in re.findall(r"[a-z]+", name.lower()) if len(word) > 2} - skip


def _mismatch(name, record):
    name, record = name.lower(), record.lower().replace("from raw", "")
    if re.search(COOKED, name) and re.search(r"\braw\b", record):
        return "cooked name, raw record"
    if re.search(r"\braw\b|\bdry\b(?!-)", name) and re.search(COOKED, record):
        return "raw name, cooked record"
    if "boiled" in name and re.search(r"\b(baked|roasted|fried)\b", record):
        return "boiled name, other cooking in the record"
    if "potato" in name and record.endswith("skin"):
        return "record is only the skin"
    if not _food_words(name) & _food_words(record):
        return "another food"
    return None


def test_every_curated_name_matches_its_record():
    records = {row["id"]: row["name"] for row in _rows("food_vegan.csv")}
    wrong = {
        row["id"]: (row["display_name"], records[row["id"]], problem)
        for row in _rows("food_curation.csv")
        if row["id"] in records and row["id"] not in SAME_FOOD and not row["id"].startswith("mayos:")
        and (problem := _mismatch(row["display_name"], records[row["id"]]))
    }
    assert wrong == {}


@pytest.mark.parametrize(("name", "record"), [
    ("Boiled chickpeas, unsalted", "Chickpeas (garbanzo beans, bengal gram), mature seeds, raw"),
    ("Boiled split peas", "Vitasoy USA Nasoya, Lite Silken Tofu"),
    ("Boiled potato, peeled", "Potatoes, baked, skin, without salt"),
    ("Peach", "Blackberries, raw"),
    ("Raw cauliflower", "Broccoli, NS as to form, cooked"),
    ("Brown rice, raw", "Oats (Includes foods for USDA's Food Distribution Program)"),
    ("Raw potato", "Potatoes, raw, skin"),
])
def test_the_seven_known_mismatches_would_be_caught(name, record):
    assert _mismatch(name, record)


def test_new_plans_cannot_use_a_retired_record():
    assert not RETIRED_STAPLES & {row["id"] for row in _rows("food_curation.csv")}
    combinations = json.dumps(json.loads((DATA / "meal_combinations.json").read_text(encoding="utf-8")))
    assert not [food_id for food_id in RETIRED_STAPLES if f'"{food_id}"' in combinations]


def _food(food_id, **extra):
    return {"id": food_id, "allergens": [], "allergens_reviewed": True, "vegetarian": True,
            "category": "Food", "vegan": True, "reviewed": False, "staple_roles": [], **extra}


@pytest.mark.parametrize(("allergies", "readable"), [([], True), (["soy"], False)])
def test_saved_meals_with_a_retired_food_stay_unless_the_player_cannot_eat_it(monkeypatch, allergies, readable):
    library = {"173784": _food("173784", allergens=["soy"]), "gone": _food("gone")}
    monkeypatch.setattr(nutrition_meals, "reviewed_staples", lambda _ledger: [_food("rice", reviewed=True)])
    monkeypatch.setattr(nutrition_meals, "library_food", lambda _ledger, food_id: library.get(food_id))
    ledger = SimpleNamespace(get_meal_setup=lambda: {
        "restrictions": {"allergies": allergies, "dislikes": [], "vegetarian": False}})
    day = [{"foods": [{"id": "rice"}, {"id": "173784"}]}]
    assert nutrition_meals.meals_still_allowed(ledger, day) is readable
    # Any other food that left the staple list still hides the day.
    assert not nutrition_meals.meals_still_allowed(ledger, [{"foods": [{"id": "gone"}]}])
