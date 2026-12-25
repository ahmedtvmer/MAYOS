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
    incline_plank_variants_store,
    plank_variants_store,
    program_store,
)
from tests.test_901_chat_photos import _register, api  # noqa: F401 - shared app fixture

ROOT = Path(__file__).resolve().parents[1]


# --- 1. "2 eggs and a toast" picks whole eggs and bread ---------------------------


def _food_row(food_id, name, arabic, kcal, aliases_en=(), aliases_ar=(), staple=(), reviewed=1,
              portions=(), portion_label=None, portion_grams=None):
    return (
        food_id, name, name, arabic,
        json.dumps({"energy_kcal": kcal, "protein_g": 10.0, "carbohydrate_g": 10.0, "fat_g": 5.0}),
        json.dumps(list(portions)), json.dumps(list(aliases_en)), json.dumps(list(aliases_ar)),
        json.dumps(list(staple)), 0, reviewed, portion_label, portion_grams, json.dumps([]),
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
                _food_row("2707154", "Boiled egg", "بيض مسلوق", 143.0,
                          aliases_en=("egg", "eggs", "whole egg", "whole eggs"),
                          aliases_ar=("بيض مسلوق", "بيض", "بيضة"), staple=("breakfast_protein",),
                          portion_label="large egg", portion_grams=50.0),
                _food_row("2707152", "Whole egg, raw", "بيض كامل ني", 143.0, aliases_ar=("بيض",)),
                _food_row("2707598", "White bread", "خبز أبيض", 267.0,
                          aliases_en=("toast", "toast bread"), aliases_ar=("توست",), staple=("carb",),
                          portions=[{"grams": 2.8, "label": "1 cubic inch"},
                                    {"grams": 28.0, "label": "1 medium or regular slice"},
                                    {"grams": 28.0, "label": "Quantity not specified"}]),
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
            {"name": "pastries", "grams": 30, "calories": 80, "protein_g": 3, "carbs_g": 15, "fat_g": 1},
        ]),
        store=db,
    )

    assert proposal["items"][0]["source"] == "estimate"
    assert proposal["items"][0]["energy_kcal"] == 80.0


def test_two_eggs_are_two_usual_portions_and_toast_is_a_slice(api):
    _client, db = api
    _seed_egg_and_toast_slice(db)

    proposal = photo_proposals.normalize_food(
        photo_proposals.ProposeFoodLogArgs(items=[{"name": "eggs", "count": 2}, {"name": "toast"}]),
        store=db,
    )

    eggs, toast = proposal["items"]
    assert eggs["grams"] == 100.0 and eggs["energy_kcal"] == 143.0
    assert eggs["portion_label"] == "2 × large egg"
    # USDA's first portion is a 2.8 g "cubic inch"; its own usual amount is a 28 g slice.
    assert toast["grams"] == 28.0
    assert "portion_label" not in toast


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
    ("بلانم", "plank"),
])
def test_free_target_text(answer, expected):
    assert free_target_text(answer) == expected


def test_arabic_target_answer_resumes_the_swap_with_choice_buttons(incline_plank_variants_store, monkeypatch):
    # #1089 maps plain "plank" directly to Front Plank (Weighted); use a
    # non-shortcut multi-variant target ("انكلاين بلانك") to test choice buttons.
    store = incline_plank_variants_store
    before = store.ledger.get_active_program()
    _scripted(monkeypatch, [KNEELING_CLASSIFICATION], default_turn=COACHING_REPLY)
    first = _turn(KNEELING_SWAP)
    question = "".join(stream_assistant_turn(first, ledger=store.ledger, store=store))
    assert question.endswith("بإيه؟")
    assert store.ledger.get_pending_swap_question() is not None

    history = [HumanMessage(content=KNEELING_SWAP), AIMessage(content=question)]
    state, again = _turn_after(store, monkeypatch, history, "انكلاين بلانك")

    assert state["program_updated"] is False
    assert again.startswith("هل تقصد ")
    assert state["reply_actions"]
    assert {action["offer_kind"] for action in state["reply_actions"]} == {"swap_choice"}
    assert store.ledger.get_active_program().version == before.version

    history = [*history, HumanMessage(content="انكلاين بلانك"), AIMessage(content=again)]
    state, _ = _turn_after(store, monkeypatch, history, "فرونت")

    after = store.ledger.get_active_program()
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    assert all("Front Incline Plank" in names for names in _crunch_days(after))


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


# --- Second staging chat (#1053) -------------------------------------------------------


def test_chat_food_log_reader_names_food_saved_from_chat():
    from agent.player_tools import _food_log_entry

    def entry(name):
        return {"kind": "quick_add", "name": name, "logged_time": "21:14", "meal_label": "dinner",
                "grams": None, "nutrients": {"energy_kcal": 143.0}}

    assert _food_log_entry(entry("Boiled egg"))["name"] == "Boiled egg"
    assert _food_log_entry(entry("quick_add"))["name"] == "Quick add"
    assert _food_log_entry(entry("Boiled egg"))["time"] == "21:14"


@pytest.mark.parametrize(("text", "language", "expected"), [
    ("تمام سجله", "ar", "اتسجّل ✓ Boiled egg، White bread في سجل أكل النهارده (≈ 218 kcal)."),
    ("i confirm", "en", "Saved ✓ Boiled egg, White bread are in today's Food log (≈ 218 kcal)."),
    ("هو الفول بكام؟", "ar", None),
])
def test_typed_yes_after_card_save_is_confirmed_in_code(api, text, language, expected):
    client, db = api
    username = f"card-yes-{language}-{len(text)}"
    _register(client, username)
    now = datetime.now(UTC).isoformat()
    with db.open_ledger(username) as ledger:
        with ledger.ledger_transaction():
            ledger.insert_food_log_entry({**_saved_entry("Boiled egg", 143.0, now), "id": "e1"})
            ledger.insert_food_log_entry({**_saved_entry("White bread", 75.0, now), "id": "e2"})
        assert photo_proposals.just_saved_food_reply(ledger, text, language) == expected


def test_typed_yes_without_a_recent_card_save_goes_to_the_model(api):
    client, db = api
    _register(client, "card-yes-old")
    old = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    with db.open_ledger("card-yes-old") as ledger:
        with ledger.ledger_transaction():
            ledger.insert_food_log_entry(_saved_entry("Boiled egg", 143.0, old))
            ledger.insert_food_log_entry({
                **_saved_entry("Koshari", 500.0, datetime.now(UTC).isoformat()),
                "id": "library-koshari", "kind": "library_food", "food_id": "mayos:koshari",
                "grams": 500.0, "unit": "grams", "quantity": 500.0,
                "nutrients_per_100g": {"energy_kcal": 100.0},
            })
        assert photo_proposals.just_saved_food_reply(ledger, "yes", "en") is None


def test_last_meal_question_is_not_routed_to_workout_history(program_store, monkeypatch):
    _scripted(monkeypatch, [{"intent": "exercise_history"}], default_turn=COACHING_REPLY)
    state = _turn("نفس اخر وجبة سجلتها")
    "".join(stream_assistant_turn(state, ledger=program_store.ledger, store=program_store))

    assert not str(state["intent"]).startswith("exercise_history")


def test_model_swap_command_with_several_targets_becomes_choice_buttons(incline_plank_variants_store, monkeypatch):
    # #1089 maps plain "Plank" directly to Front Plank (Weighted); use a
    # 1-word non-shortcut multi-variant target ("Hollow") to test choice buttons.
    store = incline_plank_variants_store
    before = store.ledger.get_active_program()
    reply = 'Hollow holds train the abs without flexion. To make the change, send "swap Kneeling Crunch for Hollow".'
    _scripted(monkeypatch, default_turn=reply)
    first = _turn("any tips for my abs?")
    first["messages"] = [HumanMessage(content="any tips for my abs?")]
    text = "".join(stream_assistant_turn(first, ledger=store.ledger, store=store))

    assert 'send "swap' not in first["response_content"]
    assert {action["offer_kind"] for action in first["reply_actions"]} == {"swap_choice"}
    assert store.ledger.get_active_program().version == before.version

    history = [HumanMessage(content="any tips for my abs?"),
               AIMessage(content=first["response_content"],
                         additional_kwargs={"reply_actions": first["reply_actions"]})]
    state, _ = _turn_after(store, monkeypatch, history, "front")

    after = store.ledger.get_active_program()
    assert state["program_updated"] is True
    assert all("Front Hollow" in names for names in _crunch_days(after))
    assert text


# --- Belila (#1053): three dishes, sugar logged on its own ----------------------------


def _recipe_rows(dish_id):
    with (ROOT / "data" / "food_recipes.csv").open(encoding="utf-8", newline="") as handle:
        return [row for row in csv.DictReader(handle) if row["id"] == dish_id]


def test_belila_sada_is_170_kcal_per_100g_from_usda_wheat():
    (wheat,) = _recipe_rows("belila_sada")
    # USDA 168890 hard red winter wheat: 327 kcal/100 g dry.
    assert wheat["ingredient_fdc_id"] == "168890"
    kcal_per_100g = 327 * float(wheat["grams"]) / float(wheat["cooked_yield_g"])
    assert kcal_per_100g == pytest.approx(170, abs=1)


@pytest.mark.parametrize(("dish_id", "milk_id"), [
    ("belila_full_fat_milk", "2705385"),
    ("belila_skim_milk", "171269"),
])
def test_belila_with_milk_has_no_sugar(dish_id, milk_id):
    rows = _recipe_rows(dish_id)
    assert [row["ingredient_fdc_id"] for row in rows] == ["168890", milk_id]
    assert "169655" not in {row["ingredient_fdc_id"] for row in rows}


@pytest.mark.parametrize(("query", "dish"), [
    ("بليلة", "mayos:belila_sada"),
    ("belila", "mayos:belila_sada"),
    ("بليلة باللبن", "mayos:belila_full_fat_milk"),
    ("بليلة بلبن خالي الدسم", "mayos:belila_skim_milk"),
])
def test_belila_is_found_by_its_names(fresh_store, query, dish):
    found = [food["id"] for food in fresh_store.search_food_library(query)]

    assert found[:1] == [dish]


def test_skim_milk_is_fluid_skim_milk_not_cream_substitute():
    with (ROOT / "data" / "food_curation.csv").open(encoding="utf-8", newline="") as handle:
        rows = {row["id"]: row for row in csv.DictReader(handle)}

    # 171263 is USDA "Cream substitute, powdered" (529 kcal/100 g); 171269 is fluid skim milk.
    assert "171263" not in rows
    assert rows["171269"]["display_name"] == "Skim milk"
