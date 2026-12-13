"""Fixes from Thomas's staging chat after batch 1213 (#1053)."""

from __future__ import annotations

import csv
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from agent import photo_proposals
from agent.assistant_graph import stream_assistant_turn
from agent.player_prompt import STATIC_SYSTEM_CORE
from agent.swap_question import free_target_text
from database.food_library.seeding import _create_food_table
from service.food_budget import lookup_food_price
from tests.test_808_routing_swaps import (  # noqa: F401 - fixtures used by name
    COACHING_REPLY,
    _scripted,
    _turn,
    plank_variants_store,
    program_store,
)
from tests.test_901_chat_photos import _register, api  # noqa: F401 - shared app fixture

ROOT = Path(__file__).resolve().parents[1]


# --- 1. "2 eggs and a toast" picks whole eggs and bread ---------------------------


def _food_row(food_id, name, arabic, kcal, aliases_en=(), aliases_ar=(), staple=(), reviewed=1):
    return (
        food_id, name, name, arabic,
        json.dumps({"energy_kcal": kcal, "protein_g": 10.0, "carbohydrate_g": 10.0, "fat_g": 5.0}),
        json.dumps([]), json.dumps(list(aliases_en)), json.dumps(list(aliases_ar)),
        json.dumps(list(staple)), 0, reviewed, None, None, json.dumps([]),
        "", 0, json.dumps([]), 1, 0, None, None,
    )


def _seed_egg_and_toast_slice(db) -> None:
    """The staging rows behind the wrong card, with #1053's aliases."""
    with db.catalog_locked() as conn:
        _create_food_table(conn)
        conn.executemany(
            """INSERT INTO foods
            (id, name, source_name, arabic_name, nutrients_json, portions_json,
             aliases_en_json, aliases_ar_json, staple_roles_json, hidden, reviewed,
             portion_label, portion_grams, ingredients_json, category, vegetarian,
             allergens_json, allergens_reviewed, staple_order, min_grams, max_grams)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            [
                _food_row("2707170", "Cooked egg whites, no added fat", "بياض بيض مطبوخ", 52.0,
                          aliases_en=("egg whites",), aliases_ar=("بياض البيض",),
                          staple=("breakfast_protein",)),
                _food_row("2707154", "Boiled egg", "بيض مسلوق", 155.0,
                          aliases_en=("egg", "eggs", "whole egg", "whole eggs"),
                          aliases_ar=("بيض مسلوق", "بيض", "بيضة"), staple=("breakfast_protein",)),
                _food_row("2707152", "Whole egg, raw", "بيض كامل ني", 143.0, aliases_ar=("بيض",)),
                _food_row("2707598", "White bread", "خبز أبيض", 266.0,
                          aliases_en=("toast", "toast bread"), aliases_ar=("توست",), staple=("carb",)),
                _food_row("172001", "Toaster pastries, brown-sugar-cinnamon", None, 412.0, reviewed=0),
            ],
        )
        conn.commit()


@pytest.mark.parametrize(("name", "language", "food_id"), [
    ("eggs", "en", "2707154"),
    ("بيض", "ar", "2707154"),
    ("toast", "en", "2707598"),
    ("توست", "ar", "2707598"),
])
def test_eggs_and_toast_match_whole_eggs_and_bread(api, name, language, food_id):
    _client, db = api
    _seed_egg_and_toast_slice(db)

    proposal = photo_proposals.normalize_food(
        photo_proposals.ProposeFoodLogArgs(items=[{"name": name, "grams": 100, "calories": 150}]),
        store=db,
        language=language,
    )

    assert proposal["items"][0]["food_id"] == food_id


def test_loose_hit_on_unreviewed_food_uses_the_estimate(api):
    _client, db = api
    _seed_egg_and_toast_slice(db)

    proposal = photo_proposals.normalize_food(
        photo_proposals.ProposeFoodLogArgs(items=[
            {"name": "toaster", "grams": 30, "calories": 80, "protein_g": 3, "carbs_g": 15, "fat_g": 1},
        ]),
        store=db,
    )

    assert proposal["items"][0]["source"] == "estimate"
    assert proposal["items"][0]["energy_kcal"] == 80.0


def test_food_curation_names_plain_eggs_and_toast():
    with (ROOT / "data" / "food_curation.csv").open(encoding="utf-8", newline="") as handle:
        rows = {row["id"]: row for row in csv.DictReader(handle)}

    assert {"egg", "eggs"} <= set(rows["2707154"]["aliases_en"].split("|"))
    assert "بيض" in rows["2707154"]["aliases_ar"].split("|")
    assert "toast" in rows["2707598"]["aliases_en"].split("|")
    assert "توست" in rows["2707598"]["aliases_ar"].split("|")


# --- 2. "swap X for what?" -> «بلانك» resumes the swap -------------------------------


KNEELING_SWAP = "بدل الكرانش"
KNEELING_CLASSIFICATION = {
    "intent": "exercise_substitution",
    "source_exercise": "Kneeling Crunch",
    "target_exercise": "",
}


def _crunch_days(program):
    return [
        [exercise.exercise_name for exercise in day.exercises]
        for day in program.days
        if day.day_name in {"Lower", "Legs"}
    ]


def _turn_after(store, monkeypatch, history, answer, turns=()):
    _scripted(monkeypatch, list(turns), default_turn=COACHING_REPLY)
    state = _turn(answer)
    state["messages"] = [*history, HumanMessage(content=answer)]
    response = "".join(stream_assistant_turn(state, ledger=store.ledger, store=store))
    return state, response


@pytest.mark.parametrize(("answer", "expected"), [
    ("بلانك", "plank"),
    ("بلانك فرونت", "plank front"),
    ("plank", "plank"),
    ("عندك نصايح لعضلات البطن؟", None),
    ("مش بلانك", None),
])
def test_free_target_text(answer, expected):
    assert free_target_text(answer) == expected


def test_arabic_target_answer_resumes_the_swap_with_choice_buttons(plank_variants_store, monkeypatch):
    store = plank_variants_store
    before = store.ledger.get_active_program()
    _scripted(monkeypatch, [KNEELING_CLASSIFICATION], default_turn=COACHING_REPLY)
    first = _turn(KNEELING_SWAP)
    question = "".join(stream_assistant_turn(first, ledger=store.ledger, store=store))
    assert question.endswith("بإيه؟")
    assert store.ledger.get_pending_swap_question() is not None

    history = [HumanMessage(content=KNEELING_SWAP), AIMessage(content=question)]
    state, again = _turn_after(store, monkeypatch, history, "بلانك")

    assert state["program_updated"] is False
    assert again.startswith("هل تقصد ")
    assert state["reply_actions"]
    assert {action["offer_kind"] for action in state["reply_actions"]} == {"swap_choice"}
    assert store.ledger.get_active_program().version == before.version

    history = [*history, HumanMessage(content="بلانك"), AIMessage(content=again)]
    state, _ = _turn_after(store, monkeypatch, history, "فرونت")

    after = store.ledger.get_active_program()
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    assert all("Front Plank (Weighted)" in names for names in _crunch_days(after))


def test_new_question_after_target_question_drops_it(plank_variants_store, monkeypatch):
    store = plank_variants_store
    before = store.ledger.get_active_program()
    _scripted(monkeypatch, [KNEELING_CLASSIFICATION], default_turn=COACHING_REPLY)
    question = "".join(stream_assistant_turn(_turn(KNEELING_SWAP), ledger=store.ledger, store=store))

    history = [HumanMessage(content=KNEELING_SWAP), AIMessage(content=question)]
    state, _ = _turn_after(store, monkeypatch, history, "عندك نصايح لعضلات البطن؟")

    assert state["program_updated"] is False
    assert store.ledger.get_pending_swap_question() is None
    assert store.ledger.get_active_program().version == before.version


def test_prompt_never_claims_no_exercise_library_access():
    assert "never say you can't see or open the library" in STATIC_SYSTEM_CORE


# --- 3. A second "log it" after Save says it's already logged --------------------------


def _saved_entry(name, kcal, created_at):
    return {
        "id": f"entry-{name}", "entry_date": created_at[:10], "logged_time": "18:02",
        "meal_label": "dinner", "kind": "quick_add", "food_id": None, "name": name,
        "arabic_name": None, "grams": None, "unit": None, "quantity": None,
        "portion_label": None, "portion_grams": None, "nutrients_per_100g": None,
        "nutrients": {"energy_kcal": kcal, "protein_g": 20.0, "carbohydrate_g": 0.0, "fat_g": 10.0},
        "created_at": created_at,
    }


STEAK = {"name": "ستيك", "grams": 100, "calories": 250, "protein_g": 26, "carbs_g": 0, "fat_g": 15}


def _propose(db, ledger, **args):
    proposals: list = []
    tools, _definitions = photo_proposals.build_photo_proposal_tools(
        proposals, db, ledger=ledger, language="ar", include_photo_only=False
    )
    result = json.loads(tools[0].func(**args))
    return result, proposals


@pytest.mark.parametrize(("minutes_ago", "eaten_again", "shown"), [
    (10, False, False),
    (10, True, True),
    (240, False, True),
])
def test_repeat_log_request_after_save(api, minutes_ago, eaten_again, shown):
    client, db = api
    username = f"repeat-log-{minutes_ago}-{int(eaten_again)}"
    _register(client, username)
    saved_at = (datetime.now(UTC) - timedelta(minutes=minutes_ago)).isoformat()
    with db.open_ledger(username) as ledger:
        with ledger.ledger_transaction():
            ledger.insert_food_log_entry(_saved_entry("ستيك", 250.0, saved_at))
        result, proposals = _propose(db, ledger, items=[STEAK], eaten_again=eaten_again)

    if shown:
        assert result["status"] == "shown_to_player"
        assert [proposal["kind"] for proposal in proposals] == ["food"]
    else:
        assert result["status"] == "already_logged"
        assert result["items"] == ["ستيك"]
        assert proposals == []


def test_card_with_a_new_food_is_still_shown(api):
    client, db = api
    _register(client, "repeat-log-new-food")
    saved_at = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    with db.open_ledger("repeat-log-new-food") as ledger:
        with ledger.ledger_transaction():
            ledger.insert_food_log_entry(_saved_entry("ستيك", 250.0, saved_at))
        result, proposals = _propose(db, ledger, items=[
            STEAK, {"name": "سلطة", "grams": 100, "calories": 40},
        ])

    assert result["status"] == "shown_to_player"
    assert len(proposals) == 1


# --- 4 and 5. Price consistency and the PR pointer -----------------------------------


def test_price_note_asks_for_each_matching_food(api):
    _client, db = api
    with db.catalog_locked() as conn:
        _create_food_table(conn)
        conn.executemany(
            """INSERT INTO foods
            (id, name, source_name, arabic_name, nutrients_json, portions_json,
             aliases_en_json, aliases_ar_json, staple_roles_json, hidden, reviewed,
             portion_label, portion_grams, ingredients_json, category, vegetarian,
             allergens_json, allergens_reviewed, staple_order, min_grams, max_grams)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            [
                _food_row("2706153", "Beef liver", "كبدة بقري", 135.0, aliases_ar=("كبدة",)),
                _food_row("2706154", "Chicken liver", "كبدة دجاج", 119.0, aliases_ar=("كبدة فراخ",)),
            ],
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS food_prices (food_id TEXT PRIMARY KEY, price_egp REAL, "
            "unit TEXT, checked_on TEXT, source TEXT)"
        )
        conn.executemany(
            "INSERT OR REPLACE INTO food_prices VALUES (?,?,?,?,?)",
            [("2706153", 666.67, "kg", "2026-12-06", "Meat Masr"),
             ("2706154", 162.5, "kg", "2026-12-06", "Youm7")],
        )
        conn.commit()

    result = lookup_food_price("كبدة", ledger=None, store=db)

    assert {price["food_id"] for price in result["prices"]} == {"2706153", "2706154"}
    assert "give each one's price" in result["note"]


def test_prompt_ties_price_words_to_the_price_tool_and_pr_to_log_workout():
    assert "Never call a food cheap or expensive without its price from get_food_price." in STATIC_SYSTEM_CORE
    assert "record it in Log workout («تسجيل حصة تدريبية») so it counts — not Checkpoint" in STATIC_SYSTEM_CORE
