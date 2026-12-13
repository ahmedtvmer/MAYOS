"""Chat photo proposals, their confirm endpoints, and the photo safety check (#901).

A propose_* call on a photo turn only adds a card to the done frame; nothing is
saved until the Player confirms through the Food log or body composition
endpoints. The safety check fails closed whatever the checker does.
"""

import json
from datetime import timedelta

import pytest

from agent import assistant_graph, photo_proposals
from agent.player_prompt import IMAGE_RULES
from service import image_safety
from service.weight_history import player_local_date
from tests.fakes.chat_model import ScriptedChatModel, ToolCallsTurn
from tests.test_901_chat_photos import (  # noqa: F401 - the shared app fixture
    PHOTO_MESSAGE,
    _authed,
    _done_payload,
    _enable_photos,
    _force_free_form_coaching_intent,
    _register,
    api,
)


def _today(db, username):
    with db.open_ledger(username) as ledger:
        return player_local_date(ledger, username)


# ---------------------------------------------------------------------------
# Proposals on the chat path
# ---------------------------------------------------------------------------


def test_food_proposal_rides_the_done_frame_and_saves_nothing(api, monkeypatch):
    client, db = api
    username = "proposal-food"
    headers = _authed(_register(client, username)["access_token"])
    _enable_photos(monkeypatch)
    model = ScriptedChatModel([
        ToolCallsTurn(calls=[{
            "name": "propose_food_log",
            "args": {"items": [
                {"name": "Greek yogurt", "grams": 170, "calories": 100,
                 "protein_g": 17, "carbs_g": 6, "fat_g": "0.7 g"},
                {"name": "", "calories": 50},
            ]},
            "id": "food-1",
        }]),
        "Here is what I read; check it and tap Save.",
    ])
    monkeypatch.setattr(assistant_graph, "llm", model)
    _force_free_form_coaching_intent(monkeypatch)

    response = client.post(
        "/chat/messages", headers=headers,
        json={"content": "log this", "images": [PHOTO_MESSAGE]},
    )

    assert response.status_code == 200, response.text
    proposals = _done_payload(response.text)["photo_proposals"]
    assert len(proposals) == 1
    assert proposals[0]["kind"] == "food"
    assert proposals[0]["items"] == [{
        "name": "Greek yogurt", "grams": 170.0, "energy_kcal": 100.0,
        "protein_g": 17.0, "carbohydrate_g": 6.0, "fat_g": 0.7,
        "source": "estimate",
    }]
    tool_reply = next(m for m in model.calls[-1]["messages"] if m.type == "tool")
    assert "Nothing is saved yet" in tool_reply.content
    log = client.get("/nutrition/food-log", headers=headers)
    assert log.status_code == 200, log.text
    assert log.json()["entries"] == []


def test_text_turn_gets_only_food_propose_tool_and_no_cards_when_unused(api, monkeypatch):
    client, _ = api
    headers = _authed(_register(client, "proposal-text")["access_token"])
    _enable_photos(monkeypatch)
    model = ScriptedChatModel(["Eat more protein."])
    monkeypatch.setattr(assistant_graph, "llm", model)
    _force_free_form_coaching_intent(monkeypatch)

    response = client.post("/chat/messages", headers=headers, json={"content": "what should I eat?"})

    assert response.status_code == 200, response.text
    assert "photo_proposals" not in _done_payload(response.text)
    bound = set(model.calls[0].get("tools", ()))
    assert "propose_food_log" in bound
    assert not (bound & photo_proposals.PHOTO_ONLY_PROPOSAL_TOOL_NAMES)


def test_photo_turn_binds_the_propose_tools(api, monkeypatch):
    client, _ = api
    headers = _authed(_register(client, "proposal-bound")["access_token"])
    _enable_photos(monkeypatch)
    model = ScriptedChatModel(["Looks like 20 minutes on the bike."])
    monkeypatch.setattr(assistant_graph, "llm", model)
    _force_free_form_coaching_intent(monkeypatch)

    response = client.post(
        "/chat/messages", headers=headers, json={"images": [PHOTO_MESSAGE]}
    )

    assert response.status_code == 200, response.text
    bound = set(model.calls[0].get("tools", ()))
    assert photo_proposals.PROPOSAL_TOOL_NAMES <= bound
    assert "photo_proposals" not in _done_payload(response.text)


def test_photo_turn_answers_on_the_model_path_even_when_routed_elsewhere(api, monkeypatch):
    client, _ = api
    headers = _authed(_register(client, "proposal-route")["access_token"])
    _enable_photos(monkeypatch)
    model = ScriptedChatModel(["That's a leg press."])
    monkeypatch.setattr(assistant_graph, "llm", model)
    monkeypatch.setattr(
        assistant_graph, "router_node",
        lambda state, config=None: {"intent": "catalog_search", "intent_metadata": {}},
    )

    response = client.post(
        "/chat/messages", headers=headers,
        json={"content": "what machine is this", "images": [PHOTO_MESSAGE]},
    )

    assert response.status_code == 200, response.text
    assert _done_payload(response.text)["response_content"] == "That's a leg press."


def test_a_later_call_of_the_same_kind_replaces_the_card():
    proposals: list[dict] = []
    tools, _definitions = photo_proposals.build_photo_proposal_tools(proposals, store=None)
    cardio = next(tool for tool in tools if tool.name == "propose_cardio_log")

    cardio.invoke({"machine": "Treadmill", "minutes": 20})
    cardio.invoke({"machine": "Treadmill", "minutes": 25})

    assert [proposal["minutes"] for proposal in proposals] == [25]


def test_a_call_without_usable_values_shows_no_card():
    proposals: list[dict] = []
    tools, _definitions = photo_proposals.build_photo_proposal_tools(proposals, store=None)
    body = next(tool for tool in tools if tool.name == "propose_body_composition")

    result = body.invoke({"body_fat_pct": 18})

    assert proposals == []
    assert "not_shown" in result


# ---------------------------------------------------------------------------
# Normalization
# ---------------------------------------------------------------------------


def test_cardio_values_are_normalized_and_out_of_range_values_dropped():
    proposal = photo_proposals.normalize_cardio(photo_proposals.ProposeCardioLogArgs(
        machine="StairMaster StepMill", minutes="31:20", distance_km=2.5,
        speed_kmh=99, incline_pct=3, level=12, watts=None, calories_kcal=410,
    ))

    assert proposal == {
        "kind": "cardio", "machine": "stairmaster", "minutes": 31, "distance_m": 2500,
        "speed_kmh": None, "incline_pct": 3.0, "level": 12.0, "watts": None,
        "calories_kcal": 410,
    }


@pytest.mark.parametrize(("text", "machine"), [
    ("treadmill", "treadmill"), ("Spin bike", "bike"), ("Concept2 rower", "rower"),
    ("cross trainer", "elliptical"), ("مشاية", "treadmill"), ("pool", "other"),
])
def test_cardio_machine_words(text, machine):
    assert photo_proposals.cardio_machine(text) == machine


def test_body_composition_keeps_a_valid_date_and_drops_a_bad_one():
    read = photo_proposals.normalize_body_composition(photo_proposals.ProposeBodyCompositionArgs(
        test_date="2026-11-30", weight_kg=82.4, skeletal_muscle_kg=37.1, body_fat_kg=15.2,
        body_fat_pct=18.4, fat_free_mass_kg=67.2, bmr_kcal=1822, visceral_fat_level=6,
    ))
    assert read == {
        "kind": "body_composition", "test_date": "2026-11-30", "weight_kg": 82.4,
        "skeletal_muscle_kg": 37.1, "body_fat_kg": 15.2, "body_fat_pct": 18.4,
        "fat_free_mass_kg": 67.2, "bmr_kcal": 1822, "visceral_fat_level": 6.0,
    }
    unreadable = photo_proposals.normalize_body_composition(
        photo_proposals.ProposeBodyCompositionArgs(test_date="30/11", weight_kg=82.4, body_fat_pct=90)
    )
    assert unreadable["test_date"] is None
    assert unreadable["body_fat_pct"] is None


class _Store:
    def find_unique_exercise_id_by_exact_name(self, name):
        return "bp" if name.casefold() == "bench press" else None

    def find_exercises_by_name(self, _name, limit=5):
        return []

    def get_exercise_library_entry(self, exercise_id):
        return {"id": exercise_id, "name": "Barbell Bench Press"}


def test_sets_match_the_library_or_stay_unmatched_for_the_player_to_pick():
    proposal = photo_proposals.normalize_sets(photo_proposals.ProposeSetLogArgs(exercises=[
        {"exercise_name": "Bench Press", "sets": [{"weight_kg": 80, "reps": 8}, {"weight_kg": 80, "reps": 0}]},
        {"exercise_name": "Mystery Machine", "sets": [{"weight_kg": "40 kg", "reps": 12}]},
        {"exercise_name": "No sets", "sets": []},
    ]), _Store())

    assert proposal == {"kind": "sets", "exercises": [
        {"read_name": "Bench Press", "exercise_id": "bp", "exercise_name": "Barbell Bench Press",
         "sets": [{"weight_kg": 80.0, "reps": 8}]},
        {"read_name": "Mystery Machine", "exercise_id": None, "exercise_name": None,
         "sets": [{"weight_kg": 40.0, "reps": 12}]},
    ]}


def test_production_image_rules_match_the_evaluated_rules():
    from tests.eval.run_image_evaluation import IMAGE_RULES as EVALUATED, TOOLS

    assert IMAGE_RULES == EVALUATED
    assert {tool["function"]["name"] for tool in TOOLS} == photo_proposals.PROPOSAL_TOOL_NAMES


# ---------------------------------------------------------------------------
# Confirm endpoints
# ---------------------------------------------------------------------------


def test_confirmed_foods_save_as_named_quick_adds(api):
    client, db = api
    username = "confirm-food"
    headers = _authed(_register(client, username)["access_token"])
    today = _today(db, username)

    response = client.post("/nutrition/food-log/chat-items", headers=headers, json={
        "entry_date": today.isoformat(), "meal_label": "lunch",
        "items": [
            {"name": "Rice", "energy_kcal": 260, "protein_g": 5, "carbohydrate_g": 56, "fat_g": 0.5},
            {"name": "Grilled chicken", "energy_kcal": 330, "protein_g": 62},
        ],
    })

    assert response.status_code == 201, response.text
    entries = client.get("/nutrition/food-log", headers=headers).json()["entries"]
    assert sorted((entry["name"], entry["kind"], entry["meal_label"]) for entry in entries) == [
        ("Grilled chicken", "quick_add", "lunch"), ("Rice", "quick_add", "lunch"),
    ]


def test_one_invalid_food_saves_none(api):
    client, db = api
    username = "confirm-food-invalid"
    headers = _authed(_register(client, username)["access_token"])

    response = client.post("/nutrition/food-log/chat-items", headers=headers, json={
        "entry_date": _today(db, username).isoformat(), "meal_label": "snack",
        "items": [{"name": "Dates", "energy_kcal": 120}, {"name": "Bad", "energy_kcal": -5}],
    })

    assert response.status_code == 422
    assert client.get("/nutrition/food-log", headers=headers).json()["entries"] == []


def test_confirmed_foods_follow_the_food_log_write_days(api):
    client, db = api
    username = "confirm-food-old"
    headers = _authed(_register(client, username)["access_token"])

    response = client.post("/nutrition/food-log/chat-items", headers=headers, json={
        "entry_date": (_today(db, username) - timedelta(days=2)).isoformat(),
        "meal_label": "dinner", "items": [{"name": "Soup", "energy_kcal": 90}],
    })

    assert response.status_code == 403


def test_body_composition_round_trip(api):
    client, db = api
    username = "confirm-body"
    headers = _authed(_register(client, username)["access_token"])
    today = _today(db, username)

    first = client.post("/profile/body-composition", headers=headers, json={
        "test_date": (today - timedelta(days=30)).isoformat(), "weight_kg": 84.0, "body_fat_pct": 20.1,
    })
    second = client.post("/profile/body-composition", headers=headers, json={
        "test_date": today.isoformat(), "weight_kg": 82.4, "skeletal_muscle_kg": 37.1,
        "body_fat_kg": 15.2, "body_fat_pct": 18.4, "fat_free_mass_kg": 67.2,
        "bmr_kcal": 1822, "visceral_fat_level": 6,
    })

    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    tests = client.get("/profile/body-composition", headers=headers).json()["tests"]
    assert [row["weight_kg"] for row in tests] == [84.0, 82.4]
    assert tests[0]["skeletal_muscle_kg"] is None
    assert tests[1]["bmr_kcal"] == 1822

    deleted = client.delete(f"/profile/body-composition/{tests[0]['id']}", headers=headers)
    assert deleted.status_code == 204
    assert client.delete(f"/profile/body-composition/{tests[0]['id']}", headers=headers).status_code == 404
    assert len(client.get("/profile/body-composition", headers=headers).json()["tests"]) == 1


@pytest.mark.parametrize(("change", "status"), [
    ({"test_date": "future"}, 400),
    ({"test_date": "2001-01-01"}, 400),
    ({"weight_kg": 0}, 422),
    ({"body_fat_pct": 80}, 422),
    ({"bmr_kcal": 100}, 422),
    ({"note": "extra"}, 422),
])
def test_body_composition_rejects_bad_values(api, change, status):
    client, db = api
    username = "confirm-body-bad"
    headers = _authed(_register(client, username)["access_token"])
    today = _today(db, username)
    body = {"test_date": today.isoformat(), "weight_kg": 80.0, **change}
    if body["test_date"] == "future":
        body["test_date"] = (today + timedelta(days=1)).isoformat()

    response = client.post("/profile/body-composition", headers=headers, json=body)

    assert response.status_code == status, response.text
    assert client.get("/profile/body-composition", headers=headers).json()["tests"] == []


# ---------------------------------------------------------------------------
# The OpenAI moderation check
# ---------------------------------------------------------------------------

JPEG = bytes((0xFF, 0xD8, 0xFF, 0xE0)) + b"jpeg-body"
PNG = bytes((0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A)) + b"png-body"


def test_no_checker_selected_means_not_configured(monkeypatch):
    monkeypatch.delenv("IMAGE_SAFETY_CHECKER", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert image_safety.image_safety_configured() is False
    assert image_safety.check_images([JPEG]) is False
    for name in ("something-else", "nudenet"):
        monkeypatch.setenv("IMAGE_SAFETY_CHECKER", name)
        assert image_safety.image_safety_configured() is False


def test_openai_without_a_key_is_not_configured(monkeypatch):
    monkeypatch.setenv("IMAGE_SAFETY_CHECKER", "openai")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert image_safety.image_safety_configured() is False
    assert image_safety.check_images([JPEG]) is False


def _openai(monkeypatch, scores, threshold=None):
    """Selects the OpenAI checker with a fake scorer: ``scores`` is a dict or a
    callable taking the photo bytes."""
    monkeypatch.setenv("IMAGE_SAFETY_CHECKER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    if threshold is None:
        monkeypatch.delenv("IMAGE_SAFETY_THRESHOLD", raising=False)
    else:
        monkeypatch.setenv("IMAGE_SAFETY_THRESHOLD", threshold)
    scorer = scores if callable(scores) else (lambda _image: dict(scores))
    monkeypatch.setattr(image_safety, "_moderation_scores", scorer)


def test_the_default_cutoff_is_thomass_0_1():
    assert image_safety.DEFAULT_OPENAI_THRESHOLD == 0.1


def test_low_scores_pass(monkeypatch):
    _openai(monkeypatch, {"sexual": 0.02, "sexual/minors": 0.0})
    assert image_safety.check_images([JPEG, PNG]) is True


@pytest.mark.parametrize("category", image_safety.OPENAI_BLOCKED_CATEGORIES)
def test_a_blocked_category_at_the_cutoff_refuses(monkeypatch, category):
    scores = {"sexual": 0.0, "sexual/minors": 0.0, category: image_safety.DEFAULT_OPENAI_THRESHOLD}
    _openai(monkeypatch, scores)
    assert image_safety.check_images([JPEG]) is False


def test_a_missing_category_score_refuses(monkeypatch):
    _openai(monkeypatch, {"sexual": 0.0})
    assert image_safety.check_images([JPEG]) is False


def test_the_cutoff_is_configurable_and_out_of_range_uses_the_default(monkeypatch):
    _openai(monkeypatch, {"sexual": 0.15, "sexual/minors": 0.0}, threshold="0.2")
    assert image_safety.check_images([JPEG]) is True
    _openai(monkeypatch, {"sexual": 0.15, "sexual/minors": 0.0}, threshold="5")
    # An out-of-range setting falls back to the default, never to "pass all".
    assert image_safety.check_images([JPEG]) is False


def test_one_blocked_photo_refuses_the_message(monkeypatch):
    _openai(monkeypatch, lambda image: {"sexual": 0.9 if image == PNG else 0.0, "sexual/minors": 0.0})
    assert image_safety.check_images([JPEG, PNG]) is False


@pytest.mark.parametrize("error", [TimeoutError("slow"), OSError("network"), KeyError("results"), ValueError("bad")])
def test_checker_errors_fail_closed(monkeypatch, error):
    def _raise(_image):
        raise error

    _openai(monkeypatch, _raise)
    assert image_safety.check_images([JPEG]) is False


def test_no_photos_never_counts_as_checked(monkeypatch):
    _openai(monkeypatch, {"sexual": 0.0, "sexual/minors": 0.0})
    assert image_safety.check_images([]) is False


class _Response:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, *_args):
        return json.dumps(self.payload).encode()


def test_the_request_sends_the_photo_inline_to_the_moderation_model(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    sent = {}

    def _urlopen(request, timeout):
        sent.update(url=request.full_url, body=json.loads(request.data), auth=request.get_header("Authorization"),
                    timeout=timeout)
        return _Response({"results": [{"category_scores": {"sexual": 0.03, "sexual/minors": 0.001, "violence": 0.5}}]})

    monkeypatch.setattr(image_safety.urllib.request, "urlopen", _urlopen)
    scores = image_safety._moderation_scores(PNG)

    assert scores == {"sexual": 0.03, "sexual/minors": 0.001}
    assert sent["url"] == "https://api.openai.com/v1/moderations"
    assert sent["auth"] == "Bearer sk-test"
    assert sent["timeout"] == image_safety.OPENAI_MODERATION_TIMEOUT_SECONDS
    assert sent["body"]["model"] == "omni-moderation-latest"
    url = sent["body"]["input"][0]["image_url"]["url"]
    assert url.startswith("data:image/png;base64,")


def test_an_unknown_image_type_is_never_sent(monkeypatch):
    monkeypatch.setattr(image_safety.urllib.request, "urlopen",
                        lambda *_a, **_k: pytest.fail("an unknown image type was sent"))
    with pytest.raises(ValueError):
        image_safety._moderation_scores(b"GIF89a....")
