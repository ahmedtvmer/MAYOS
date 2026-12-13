"""Log food from chat text, follow-ups and photos using MAYOS data first (#1010)."""

import json

import pytest

from agent import assistant_graph, photo_proposals
from agent.player_prompt import STATIC_SYSTEM_CORE
from database.food_library.seeding import _create_food_table
from service.weight_history import player_local_date
from tests.fakes.chat_model import ScriptedChatModel, ToolCallsTurn
from tests.test_901_chat_photos import (  # noqa: F401 - shared app fixture
    PHOTO_MESSAGE,
    _authed,
    _done_payload,
    _enable_photos,
    _register,
    api,
)


def _seed_sample_food_library(db) -> None:
    """Seeds a small real Food library slice into the test catalog."""
    with db.catalog_locked() as conn:
        _create_food_table(conn)
        rows = [
            (
                "mayos:koshari", "Koshari", "Koshari", "كشري",
                json.dumps({"energy_kcal": 154.0, "protein_g": 4.9, "carbohydrate_g": 27.8, "fat_g": 2.6}),
                json.dumps([]),
                json.dumps(["kushari", "koshary"]),
                json.dumps(["كشري", "كشرى"]),
                json.dumps([]),
                0, 1, "plate", 350.0, json.dumps([]),
                "Egyptian dish", 1, json.dumps([]), 1, 0, None, None,
            ),
            (
                "2705956", "Roasted chicken breast, no skin", "Chicken breast, roasted", "صدر دجاج مشوي بدون جلد",
                json.dumps({"energy_kcal": 165.0, "protein_g": 31.0, "carbohydrate_g": 0.0, "fat_g": 3.6}),
                json.dumps([{"label": "1 breast", "grams": 172.0}]),
                json.dumps(["chicken breast"]),
                json.dumps(["فراخ", "صدر فراخ"]),
                json.dumps(["main_protein"]),
                0, 1, None, None, json.dumps([]),
                "Poultry", 0, json.dumps([]), 1, 1, None, None,
            ),
            (
                "2646170", "Raw chicken breast, skinless", "Chicken breast, raw", "صدر دجاج نيء بدون جلد",
                json.dumps({"energy_kcal": 120.0, "protein_g": 22.5, "carbohydrate_g": 0.0, "fat_g": 2.6}),
                json.dumps([]),
                json.dumps(["chicken breast"]),
                json.dumps(["فراخ", "صدر فراخ"]),
                json.dumps([]),
                0, 1, None, None, json.dumps([]),
                "Poultry", 0, json.dumps([]), 1, 2, None, None,
            ),
            (
                "999001", "Plain Oats", "Plain Oats", "شوفان سادة",
                json.dumps({"energy_kcal": 380.0, "protein_g": 13.0, "carbohydrate_g": 67.0, "fat_g": 6.5}),
                json.dumps([]),
                json.dumps([]),
                json.dumps([]),
                json.dumps(["carb"]),
                0, 1, None, None, json.dumps([]),
                "Grains", 1, json.dumps([]), 1, 3, None, None,
            ),
        ]
        conn.executemany(
            """INSERT INTO foods
            (id, name, source_name, arabic_name, nutrients_json, portions_json,
             aliases_en_json, aliases_ar_json, staple_roles_json, hidden, reviewed,
             portion_label, portion_grams, ingredients_json, category, vegetarian,
             allergens_json, allergens_reviewed, staple_order, min_grams, max_grams)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )
        conn.commit()


# ---------------------------------------------------------------------------
# Routing: EN, AR, Franco, short and typo'd wording
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("message", [
    "log 300 g koshary",
    "log 300g",
    "log it",
    "log koshary",
    "lg 300g koshry",
    "add 250g koshary to my day",
    "log 5g butter",
    "سجل ٣٠٠جم",
    "سجله انت",
    "سجله",
    "سجل 300 جم كشري",
    "سجل كشري",
    "سجلها",
    "ضيف 300 جم كشري ليومي",
    "ممكن تسجل كشري؟",
    "sagel 300g koshary",
    "sagelo",
    "sagelo enta",
    "3ayez asagel 300g koshary",
    "3awz asagelo",
    "sgl 300g koshry",
    "7ot 300g koshary",
])
def test_food_log_requests_route_to_model_in_en_ar_and_franco(api, monkeypatch, message):
    _client, db = api
    # Franco food logging works even while FRANCO_UNDERSTANDING_ENABLED is off.
    monkeypatch.delenv("FRANCO_UNDERSTANDING_ENABLED", raising=False)
    monkeypatch.setattr(
        assistant_graph, "_classify_arabic_intent",
        lambda *_a, **_k: pytest.fail("food-log request should bypass Arabic LLM router"),
    )
    monkeypatch.setattr(
        assistant_graph, "_classify_intent_with_llm",
        lambda *_a, **_k: pytest.fail("food-log request should bypass English LLM router"),
    )
    with db.open_ledger("route-food") as ledger:
        state = {
            "messages": [assistant_graph.HumanMessage(content=message)],
            "trainee_id": "route-food",
            "player_account_id": None,
            "coach_tone": "direct",
            "custom_instructions": "",
            "display_language": "en",
            "preferred_name": None,
            "telemetry_context": "",
            "intent": None,
            "intent_metadata": {},
            "active_intents": None,
            "program_updated": False,
            "program_change": None,
            "response_content": None,
            "request_suggestion": None,
            "pipeline_error": None,
        }
        route = assistant_graph.router_node(state, {"configurable": {"ledger": ledger, "store": db}})

    assert route["intent"] == "coaching_qa", message
    assert route["intent_metadata"].get("food_log_request") is True, message


def test_clinical_franco_is_still_intercepted_even_with_log_wording(monkeypatch):
    monkeypatch.delenv("FRANCO_UNDERSTANDING_ENABLED", raising=False)

    metadata = assistant_graph._clinical_turn_metadata("3ayez asagel w rokbety bt wag3ny")

    assert metadata is not None
    assert metadata.get("franco") is True


def test_non_food_franco_stays_refused_when_flag_is_off(monkeypatch):
    monkeypatch.delenv("FRANCO_UNDERSTANDING_ENABLED", raising=False)

    metadata = assistant_graph._clinical_turn_metadata("a5er mara 3amalt leg curl kam kilo?")

    assert metadata == {"raw_query": "a5er mara 3amalt leg curl kam kilo?", "franco": True}


@pytest.mark.parametrize("message", [
    "add bench press to leg day",
    "ضيف تمرين بنش ليوم الرجل",
    "سجل تمريني النهارده",
    "log 3 sets of 80kg bench",
    "سجل وزني 82 كيلو",
])
def test_workout_and_program_commands_are_not_food_log_requests(message):
    assert assistant_graph._is_food_log_request(message) is False


# ---------------------------------------------------------------------------
# Card payload: MAYOS library data vs usual portion vs estimate
# ---------------------------------------------------------------------------


def test_library_food_uses_mayos_macros_scaled_to_stated_grams(api):
    _client, db = api
    _seed_sample_food_library(db)

    proposal = photo_proposals.normalize_food(
        photo_proposals.ProposeFoodLogArgs(items=[
            # Even if the model passes wrong rough numbers, MAYOS data wins.
            {"name": "koshary", "grams": 300, "calories": 999, "protein_g": 1, "carbs_g": 1, "fat_g": 1},
        ]),
        store=db,
        language="en",
    )

    assert proposal == {
        "kind": "food",
        "items": [{
            "name": "Koshari",
            "grams": 300.0,
            "energy_kcal": 462.0,
            "protein_g": 14.7,
            "carbohydrate_g": 83.4,
            "fat_g": 7.8,
            "source": "library",
            "food_id": "mayos:koshari",
            "nutrients_per_100g": {
                "energy_kcal": 154.0,
                "protein_g": 4.9,
                "carbohydrate_g": 27.8,
                "fat_g": 2.6,
            },
        }],
    }


@pytest.mark.parametrize(("query_name", "language", "expected_name"), [
    ("كشري", "ar", "كشري"),
    ("الكشري", "ar", "كشري"),
    ("كوشري", "ar", "كشري"),
    ("koshry", "en", "Koshari"),
])
def test_library_lookup_handles_arabic_article_and_typos(api, query_name, language, expected_name):
    _client, db = api
    _seed_sample_food_library(db)

    proposal = photo_proposals.normalize_food(
        photo_proposals.ProposeFoodLogArgs(items=[{"name": query_name, "grams": 200}]),
        store=db,
        language=language,
    )

    assert proposal is not None
    item = proposal["items"][0]
    assert item["food_id"] == "mayos:koshari"
    assert item["name"] == expected_name
    assert item["source"] == "library"
    assert item["grams"] == 200.0
    assert item["energy_kcal"] == 308.0


def test_library_food_without_grams_uses_usual_portion(api):
    _client, db = api
    _seed_sample_food_library(db)

    # Curated portion (Koshari: plate = 350 g)
    koshari = photo_proposals.normalize_food(
        photo_proposals.ProposeFoodLogArgs(items=[{"name": "Koshari"}]),
        store=db,
        language="en",
    )
    assert koshari is not None
    item = koshari["items"][0]
    assert item["grams"] == 350.0
    assert item["portion_label"] == "plate"
    assert item["energy_kcal"] == 539.0
    assert item["protein_g"] == 17.15
    assert item["carbohydrate_g"] == 97.3
    assert item["fat_g"] == 9.1
    assert item["source"] == "library"

    # Staple cooked chicken breast uses USDA portion when curated portion_grams is None
    chicken = photo_proposals.normalize_food(
        photo_proposals.ProposeFoodLogArgs(items=[{"name": "chicken breast"}]),
        store=db,
        language="en",
    )
    assert chicken is not None
    assert chicken["items"][0]["food_id"] == "2705956"
    assert chicken["items"][0]["grams"] == 172.0
    assert chicken["items"][0]["portion_label"] == "1 breast"

    # No portions at all falls back to 100 g
    oats = photo_proposals.normalize_food(
        photo_proposals.ProposeFoodLogArgs(items=[{"name": "Plain Oats"}]),
        store=db,
        language="en",
    )
    assert oats is not None
    assert oats["items"][0]["grams"] == 100.0
    assert "portion_label" not in oats["items"][0]
    assert oats["items"][0]["energy_kcal"] == 380.0


def test_personal_food_uses_personal_macros_before_estimate(api):
    client, db = api
    _seed_sample_food_library(db)
    username = "personal-food-card"
    _register(client, username)
    with db.open_ledger(username) as ledger:
        with ledger.ledger_transaction():
            ledger.insert_personal_food({
                "id": "personal:shake-1",
                "name": "Post-workout shake",
                "nutrients": {"energy_kcal": 100.0, "protein_g": 20.0, "carbohydrate_g": 5.0, "fat_g": 1.0},
                "portion_label": "bottle",
                "portion_grams": 250.0,
                "created_at": "2026-12-01T10:00:00Z",
            })
        proposal = photo_proposals.normalize_food(
            photo_proposals.ProposeFoodLogArgs(items=[{"name": "Post-workout shake"}]),
            store=db,
            ledger=ledger,
        )

    assert proposal is not None
    item = proposal["items"][0]
    assert item["source"] == "personal"
    assert item["food_id"] == "personal:shake-1"
    assert item["grams"] == 250.0
    assert item["portion_label"] == "bottle"
    assert item["energy_kcal"] == 250.0
    assert item["protein_g"] == 50.0


def test_unknown_food_uses_model_estimate_labelled_as_estimate(api):
    _client, db = api
    _seed_sample_food_library(db)

    proposal = photo_proposals.normalize_food(
        photo_proposals.ProposeFoodLogArgs(items=[
            {"name": "Dragon fruit smoothie", "grams": 250, "calories": 210,
             "protein_g": 4, "carbs_g": 45, "fat_g": 2},
        ]),
        store=db,
        language="en",
    )

    assert proposal == {
        "kind": "food",
        "items": [{
            "name": "Dragon fruit smoothie",
            "grams": 250.0,
            "energy_kcal": 210.0,
            "protein_g": 4.0,
            "carbohydrate_g": 45.0,
            "fat_g": 2.0,
            "source": "estimate",
        }],
    }


# ---------------------------------------------------------------------------
# End-to-end SSE turns and confirm-only save
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("username", "message", "item_args", "expected_name"), [
    ("text-en", "log 300 g koshary", {"name": "koshary", "grams": 300}, "Koshari"),
    ("text-ar", "سجل ٣٠٠ جم كشري", {"name": "كشري", "grams": 300}, "كشري"),
    ("text-franco", "3ayez asagel 300g koshary", {"name": "koshary", "grams": 300}, "Koshari"),
])
def test_text_turn_shows_library_food_card_and_saves_only_on_confirm(
    api, monkeypatch, username, message, item_args, expected_name,
):
    client, db = api
    _seed_sample_food_library(db)
    monkeypatch.delenv("FRANCO_UNDERSTANDING_ENABLED", raising=False)
    headers = _authed(_register(client, username)["access_token"])
    model = ScriptedChatModel([
        ToolCallsTurn(calls=[{
            "name": "propose_food_log",
            "args": {"items": [item_args]},
            "id": "food-text-1",
        }]),
        "Check the card and tap Save.",
    ])
    monkeypatch.setattr(assistant_graph, "llm", model)

    response = client.post("/chat/messages", headers=headers, json={"content": message})

    assert response.status_code == 200, response.text
    bound = set(model.calls[0].get("tools", ()))
    assert "propose_food_log" in bound
    assert not (bound & photo_proposals.PHOTO_ONLY_PROPOSAL_TOOL_NAMES)

    proposals = _done_payload(response.text)["photo_proposals"]
    assert len(proposals) == 1
    assert proposals[0]["kind"] == "food"
    item = proposals[0]["items"][0]
    assert item["name"] == expected_name
    assert item["grams"] == 300.0
    assert item["energy_kcal"] == 462.0
    assert item["protein_g"] == 14.7
    assert item["carbohydrate_g"] == 83.4
    assert item["fat_g"] == 7.8
    assert item["source"] == "library"

    # Tool result hands the exact library numbers back to the model and says nothing is saved.
    tool_reply = next(m for m in model.calls[-1]["messages"] if m.type == "tool")
    tool_payload = json.loads(tool_reply.content)
    assert tool_payload["status"] == "shown_to_player"
    assert tool_payload["items"][0]["energy_kcal"] == 462.0
    assert "Nothing is saved yet" in tool_payload["note"]

    # Nothing saved before the Player confirms.
    before = client.get("/nutrition/food-log", headers=headers)
    assert before.status_code == 200
    assert before.json()["entries"] == []

    # Confirming writes the Player's confirmed entry.
    with db.open_ledger(username) as ledger:
        today = player_local_date(ledger, username).isoformat()
    saved = client.post("/nutrition/food-log/chat-items", headers=headers, json={
        "entry_date": today,
        "meal_label": "lunch",
        "items": [{
            "name": item["name"],
            "energy_kcal": item["energy_kcal"],
            "protein_g": item["protein_g"],
            "carbohydrate_g": item["carbohydrate_g"],
            "fat_g": item["fat_g"],
        }],
    })
    assert saved.status_code == 201, saved.text
    after = client.get("/nutrition/food-log", headers=headers).json()["entries"]
    assert len(after) == 1
    assert after[0]["name"] == expected_name
    assert after[0]["nutrients"]["energy_kcal"] == 462.0


def test_followup_after_photo_shows_food_card_and_saves_nothing(api, monkeypatch):
    client, db = api
    _seed_sample_food_library(db)
    _enable_photos(monkeypatch)
    headers = _authed(_register(client, "photo-followup-food")["access_token"])
    model = ScriptedChatModel([
        "ده طبق كشري.",
        ToolCallsTurn(calls=[{
            "name": "propose_food_log",
            "args": {"items": [{"name": "كشري", "grams": 300}]},
            "id": "food-followup-1",
        }]),
        "جهزتلك كارت لـ 300 جم كشري، راجعه ودوس حفظ.",
    ])
    monkeypatch.setattr(assistant_graph, "llm", model)

    first = client.post(
        "/chat/messages", headers=headers,
        json={"content": "what dish is this?", "images": [PHOTO_MESSAGE]},
    )
    assert first.status_code == 200, first.text

    second = client.post("/chat/messages", headers=headers, json={"content": "سجل ٣٠٠جم"})
    assert second.status_code == 200, second.text
    proposals = _done_payload(second.text)["photo_proposals"]
    assert len(proposals) == 1
    assert proposals[0]["items"][0]["name"] == "كشري"
    assert proposals[0]["items"][0]["grams"] == 300.0
    assert proposals[0]["items"][0]["energy_kcal"] == 462.0
    assert proposals[0]["items"][0]["source"] == "library"
    assert client.get("/nutrition/food-log", headers=headers).json()["entries"] == []


def test_food_photo_turn_uses_library_macros_and_saves_nothing(api, monkeypatch):
    client, db = api
    _seed_sample_food_library(db)
    _enable_photos(monkeypatch)
    headers = _authed(_register(client, "food-photo-library")["access_token"])
    model = ScriptedChatModel([
        ToolCallsTurn(calls=[{
            "name": "propose_food_log",
            "args": {"items": [{"name": "Koshari"}]},
            "id": "food-photo-1",
        }]),
        "Here's a plate of koshari to confirm.",
    ])
    monkeypatch.setattr(assistant_graph, "llm", model)

    response = client.post(
        "/chat/messages", headers=headers,
        json={"content": "log this", "images": [PHOTO_MESSAGE]},
    )

    assert response.status_code == 200, response.text
    proposals = _done_payload(response.text)["photo_proposals"]
    assert len(proposals) == 1
    assert proposals[0]["items"][0]["food_id"] == "mayos:koshari"
    assert proposals[0]["items"][0]["grams"] == 350.0
    assert proposals[0]["items"][0]["portion_label"] == "plate"
    assert proposals[0]["items"][0]["source"] == "library"
    assert client.get("/nutrition/food-log", headers=headers).json()["entries"] == []


def test_player_prompt_directs_text_and_followup_food_logging_to_propose_food_log():
    assert "Logging food from chat:" in STATIC_SYSTEM_CORE
    assert "call propose_food_log now" in STATIC_SYSTEM_CORE
    assert "never tell them to log it in the Nutrition tab" in STATIC_SYSTEM_CORE
    assert "never ask for grams first" in STATIC_SYSTEM_CORE
    assert "never say you saved or logged it" in STATIC_SYSTEM_CORE
