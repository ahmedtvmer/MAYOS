"""Chat photos: capabilities, validation, refusal, model input, storage (#901).

Photos are never stored anywhere — not in the ledger, on disk, in logs or in
analytics. Only the per-message count is. The image-safety hook fails closed:
while no checker is configured, photos stay off and every photo turn is
refused with the fixed reply without calling the model.
"""

import base64
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import HumanMessage
from agent import assistant_graph
from agent.player_prompt import EARLIER_PHOTO_NOTE, IMAGE_RULES, get_message_text
from database.database_manager import DatabaseManager
from database.migration_manager import (
    CURRENT_LEDGER_SCHEMA_VERSION,
    apply_lazy_migrations,
    get_ledger_schema_version,
    set_ledger_schema_version,
)
from service import image_safety
from svc.app import create_app
from svc.dependencies import get_db
from tests.fakes.chat_model import ScriptedChatModel

TEST_JWT_SECRET = "test-secret-key-0123456789abcdef"

#: A 1x1 PNG (67 bytes) with the correct magic number.
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGBgAAAABQAB"
    "h6FO1AAAAABJRU5ErkJggg=="
)
BASE64_PNG = base64.b64encode(PNG_BYTES).decode()

PHOTO_MESSAGE = {"media_type": "image/png", "data": BASE64_PNG}


def _image_b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


@pytest.fixture
def api(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    from svc.rate_limit import limiter

    limiter._storage.reset()
    catalog_path = tmp_path / "catalog.db"
    cat_conn = sqlite3.connect(catalog_path)
    cat_conn.execute(
        "CREATE TABLE exercises (id TEXT PRIMARY KEY, name TEXT, body_part TEXT, target_muscle TEXT,"
        " equipment TEXT, image_path TEXT, gif_path TEXT, instructions TEXT);"
    )
    cat_conn.execute("CREATE TABLE exercise_secondary_muscles (exercise_id TEXT, muscle TEXT);")
    cat_conn.execute(
        "INSERT INTO exercises (id, name, body_part, target_muscle, equipment) VALUES"
        " ('sq', 'Squat', 'Upper Legs', 'Quads', 'Barbell'),"
        " ('bp', 'Bench Press', 'Chest', 'Chest', 'Barbell');"
    )
    cat_conn.commit()
    cat_conn.close()
    db = DatabaseManager(
        catalog_path=catalog_path,
        ledgers_dir=tmp_path / "users",
        backups_dir=tmp_path / "backups",
        default_ledger_id="bootstrap",
    )
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    try:
        with TestClient(app) as client:
            yield client, db
    finally:
        if db.ledger_conn is not None:
            db.ledger_conn.close()
        db.catalog_conn.close()


def _register(client, username, password="correct-horse-1"):
    resp = client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": username, "password": password})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _authed(token):
    return {"Authorization": f"Bearer {token}"}


def _force_free_form_coaching_intent(monkeypatch):
    monkeypatch.setattr(
        assistant_graph,
        "_classify_intent_with_llm",
        lambda _query, *_context: assistant_graph.IntentClassification(intent="coaching_qa"),
    )
    monkeypatch.setattr(
        assistant_graph,
        "_classify_arabic_intent",
        lambda _query, _config, *_context: {"intent": "coaching_qa", "intent_metadata": {}},
    )


def _enable_photos(monkeypatch, *, configured=True, check=True):
    """The full capability: env flag, image-capable player model, safety checker."""
    monkeypatch.setenv("CHAT_PHOTOS_ENABLED", "1")
    monkeypatch.setenv("LLM_MODEL", "deepseek-ai/DeepSeek-V4.1-Flash")
    monkeypatch.setattr(image_safety, "image_safety_configured", lambda: configured)
    if configured:
        monkeypatch.setattr(image_safety, "check_images", lambda images: check)


def _disable_photos(monkeypatch):
    """No flag, no image-capable model, no checker: exactly the shipped default."""
    monkeypatch.delenv("CHAT_PHOTOS_ENABLED", raising=False)
    monkeypatch.setenv("LLM_MODEL", "deepseek-ai/DeepSeek-V4-Flash")
    monkeypatch.setattr(image_safety, "image_safety_configured", lambda: False)


def _done_frames(body: str) -> list[dict]:
    return [
        json.loads(line.removeprefix("data: "))
        for line in body.splitlines()
        if line.startswith("data: ")
    ]


def _done_payload(body: str) -> dict:
    return next(frame for frame in _done_frames(body) if frame.get("done"))


def _done_content(body: str) -> str:
    return _done_payload(body)["response_content"]


# ---------------------------------------------------------------------------
# Capabilities
# ---------------------------------------------------------------------------


def test_capabilities_report_no_photos_by_default(api, monkeypatch):
    client, _ = api
    _disable_photos(monkeypatch)
    headers = _authed(_register(client, "caps-default")["access_token"])

    response = client.get("/chat/capabilities", headers=headers)

    assert response.status_code == 200, response.text
    assert response.json() == {
        "photos": False, "max_photos": 2, "max_photo_bytes": 2000000,
        "photos_left_today": 10,
    }


@pytest.mark.parametrize("missing", ["env", "model", "checker"])
def test_capabilities_photos_need_flag_capable_model_and_checker(api, monkeypatch, missing):
    client, _ = api
    headers = _authed(_register(client, f"caps-missing-{missing}")["access_token"])
    _enable_photos(monkeypatch)
    if missing == "env":
        monkeypatch.delenv("CHAT_PHOTOS_ENABLED")
    elif missing == "model":
        monkeypatch.setenv("LLM_MODEL", "deepseek-ai/DeepSeek-V4-Flash")
    else:
        monkeypatch.setattr(image_safety, "image_safety_configured", lambda: False)

    response = client.get("/chat/capabilities", headers=headers)

    assert response.status_code == 200
    assert response.json()["photos"] is False


def test_capabilities_photos_true_with_flag_capable_model_and_checker(api, monkeypatch):
    client, _ = api
    headers = _authed(_register(client, "caps-all-on")["access_token"])
    _enable_photos(monkeypatch)

    response = client.get("/chat/capabilities", headers=headers)

    assert response.status_code == 200
    assert response.json() == {
        "photos": True, "max_photos": 2, "max_photo_bytes": 2000000,
        "photos_left_today": 10,
    }


# ---------------------------------------------------------------------------
# Schema and format validation
# ---------------------------------------------------------------------------


def test_empty_content_without_images_is_rejected(api):
    client, _ = api
    headers = _authed(_register(client, "schema-empty")["access_token"])

    response = client.post("/chat/messages", headers=headers, json={"content": ""})

    assert response.status_code == 422


def test_a_schema_rejection_never_echoes_photo_data(api):
    # FastAPI's 422 echoes each error's input; a chat body holds photo base64.
    client, _ = api
    headers = _authed(_register(client, "nine-o-one-echo")["access_token"])
    sentinel = "U0VOVElORUw" * 4
    images = [{"media_type": "image/jpeg", "data": sentinel}] * 11  # over the parse-time bound

    response = client.post("/chat/messages", headers=headers, json={"images": images})

    assert response.status_code == 422
    assert sentinel not in response.text


def test_empty_content_with_an_image_passes_the_schema(api, monkeypatch):
    client, _ = api
    headers = _authed(_register(client, "schema-photo-only")["access_token"])
    _enable_photos(monkeypatch, configured=True, check=False)  # the refusal path still accepts it

    response = client.post("/chat/messages", headers=headers, json={"images": [PHOTO_MESSAGE]})

    assert response.status_code == 200, response.text
    assert _done_content(response.text) == image_safety.PHOTO_REFUSAL_EN


@pytest.mark.parametrize(
    "images",
    [
        [PHOTO_MESSAGE] * 3,
        [{"media_type": "image/gif", "data": BASE64_PNG}],
        [{"media_type": "image/png", "data": _image_b64(b"not-a-png")}],
        [{"media_type": "image/png", "data": "not base64!!"}],
        [{"media_type": "image/png", "data": _image_b64(b"x" * (image_safety.MAX_CHAT_PHOTO_BYTES + 1))}],
    ],
    ids=["too_many", "media_type", "magic", "base64", "oversized"],
)
def test_photo_format_rejections_get_the_fixed_422(api, monkeypatch, images):
    client, _ = api
    headers = _authed(_register(client, "photo-format")["access_token"])
    _enable_photos(monkeypatch)

    response = client.post(
        "/chat/messages", headers=headers, json={"content": "what is this", "images": images}
    )

    assert response.status_code == 422, response.text
    assert response.json()["detail"] == image_safety.PHOTO_INVALID_EN


def test_webp_magic_bytes_are_accepted_shape(api, monkeypatch):
    client, _ = api
    headers = _authed(_register(client, "photo-webp")["access_token"])
    _enable_photos(monkeypatch)
    monkeypatch.setattr(assistant_graph, "llm", ScriptedChatModel(["Nice photo."]))
    _force_free_form_coaching_intent(monkeypatch)
    webp = b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 4

    response = client.post(
        "/chat/messages", headers=headers,
        json={"content": "what is this", "images": [{"media_type": "image/webp", "data": _image_b64(webp)}]},
    )

    assert response.status_code == 200, response.text
    assert _done_content(response.text) == "Nice photo."


def test_oversized_image_is_rejected_before_the_model(api, monkeypatch):
    client, _ = api
    headers = _authed(_register(client, "photo-cap")["access_token"])
    _enable_photos(monkeypatch)
    oversized = b"\x89PNG" + b"\x00" * image_safety.MAX_CHAT_PHOTO_BYTES

    response = client.post(
        "/chat/messages", headers=headers,
        json={"content": "what is this", "images": [{"media_type": "image/png", "data": _image_b64(oversized)}]},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == image_safety.PHOTO_INVALID_EN


# ---------------------------------------------------------------------------
# Photos off
# ---------------------------------------------------------------------------


def test_photos_off_rejects_any_image_request_with_the_fixed_422(api, monkeypatch):
    client, _ = api
    _disable_photos(monkeypatch)
    headers = _authed(_register(client, "photos-off")["access_token"])

    response = client.post(
        "/chat/messages", headers=headers, json={"content": "look", "images": [PHOTO_MESSAGE]}
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "Photos aren't available in chat right now."


# ---------------------------------------------------------------------------
# Daily photo cap
# ---------------------------------------------------------------------------


def _seed_photos(db, username: str, count: int, *, created_at: str | None = None) -> None:
    """Seeds ``count`` one-photo user messages, optionally back-dated."""
    with db.open_ledger(username) as ledger:
        for index in range(count):
            ledger.add_chat_message("user", f"photo {index}", photo_count=1)
        if created_at is not None:
            ledger.conn.execute(
                "UPDATE chat_history SET created_at = ? WHERE role = 'user' AND photo_count > 0",
                (created_at,),
            )
            ledger._commit_ledger()


def test_daily_cap_refuses_a_message_that_would_go_over(api, monkeypatch):
    client, db = api
    username = "photo-cap-429"
    headers = _authed(_register(client, username)["access_token"])
    _enable_photos(monkeypatch)
    model = ScriptedChatModel(["unused"])
    monkeypatch.setattr(assistant_graph, "llm", model)
    _seed_photos(db, username, 9)

    response = client.post(
        "/chat/messages", headers=headers,
        json={"content": "two more", "images": [PHOTO_MESSAGE, PHOTO_MESSAGE]},
    )

    assert response.status_code == 429, response.text
    assert response.json()["detail"] == image_safety.PHOTO_DAILY_LIMIT_EN
    assert model.calls == []
    with db.open_ledger(username) as ledger:
        rows = ledger.get_chat_history()
    assert len([row for row in rows if row["role"] == "user"]) == 9
    assert all(row["content"] != "two more" for row in rows)


def test_daily_cap_allows_the_final_photo(api, monkeypatch):
    client, db = api
    username = "photo-cap-last"
    headers = _authed(_register(client, username)["access_token"])
    _enable_photos(monkeypatch)
    model = ScriptedChatModel(["Keep the elbows tucked."])
    monkeypatch.setattr(assistant_graph, "llm", model)
    _force_free_form_coaching_intent(monkeypatch)
    _seed_photos(db, username, 9)

    response = client.post(
        "/chat/messages", headers=headers,
        json={"content": "How should I cue my bench?", "images": [PHOTO_MESSAGE]},
    )

    assert response.status_code == 200, response.text
    assert _done_content(response.text) == "Keep the elbows tucked."
    capabilities = client.get("/chat/capabilities", headers=headers)
    assert capabilities.json()["photos_left_today"] == 0


def test_daily_cap_ignores_photos_sent_before_today(api, monkeypatch):
    client, db = api
    username = "photo-cap-yesterday"
    headers = _authed(_register(client, username)["access_token"])
    _enable_photos(monkeypatch)
    model = ScriptedChatModel(["Keep the elbows tucked."])
    monkeypatch.setattr(assistant_graph, "llm", model)
    _force_free_form_coaching_intent(monkeypatch)
    _seed_photos(
        db, username, 10,
        created_at=(datetime.now(UTC) - timedelta(days=2)).isoformat(),
    )

    capabilities = client.get("/chat/capabilities", headers=headers)
    assert capabilities.json()["photos_left_today"] == 10

    response = client.post(
        "/chat/messages", headers=headers,
        json={"content": "How should I cue my bench?", "images": [PHOTO_MESSAGE, PHOTO_MESSAGE]},
    )

    assert response.status_code == 200, response.text
    assert _done_content(response.text) == "Keep the elbows tucked."


def test_daily_cap_never_affects_text_only_messages(api, monkeypatch):
    client, db = api
    username = "photo-cap-text"
    headers = _authed(_register(client, username)["access_token"])
    _enable_photos(monkeypatch)
    model = ScriptedChatModel(["Keep the elbows tucked."])
    monkeypatch.setattr(assistant_graph, "llm", model)
    _force_free_form_coaching_intent(monkeypatch)
    _seed_photos(db, username, 10)

    capabilities = client.get("/chat/capabilities", headers=headers)
    assert capabilities.json()["photos_left_today"] == 0

    response = client.post(
        "/chat/messages", headers=headers, json={"content": "How should I cue my bench?"}
    )

    assert response.status_code == 200, response.text
    assert _done_content(response.text) == "Keep the elbows tucked."
    assert model.calls, "the model was never called"


def test_text_only_messages_never_run_the_photo_check(api, monkeypatch):
    """The photo check runs only on a photo send: a text message never reaches it (#901)."""
    client, _ = api
    headers = _authed(_register(client, "photo-check-text")["access_token"])
    _enable_photos(monkeypatch)
    checked: list[int] = []
    monkeypatch.setattr(
        image_safety, "check_images", lambda images: checked.append(len(images)) or True
    )
    monkeypatch.setattr(
        image_safety, "_moderation_scores",
        lambda _image: pytest.fail("a text message reached the photo checker"),
    )
    model = ScriptedChatModel(["Keep the elbows tucked."])
    monkeypatch.setattr(assistant_graph, "llm", model)
    _force_free_form_coaching_intent(monkeypatch)

    response = client.post(
        "/chat/messages", headers=headers, json={"content": "How should I cue my bench?"}
    )

    assert response.status_code == 200, response.text
    assert _done_content(response.text) == "Keep the elbows tucked."
    assert checked == []


def test_safety_refused_photos_count_toward_the_cap(api, monkeypatch):
    client, db = api
    username = "photo-cap-refused"
    headers = _authed(_register(client, username)["access_token"])
    _enable_photos(monkeypatch, configured=True, check=False)
    _seed_photos(db, username, 9)

    refused = client.post(
        "/chat/messages", headers=headers,
        json={"content": "what is this", "images": [PHOTO_MESSAGE]},
    )
    assert refused.status_code == 200, refused.text
    assert _done_content(refused.text) == image_safety.PHOTO_REFUSAL_EN
    with db.open_ledger(username) as ledger:
        rows = ledger.get_chat_history()
    assert rows[-2]["photo_count"] == 1  # the refused photos were sent and count

    capabilities = client.get("/chat/capabilities", headers=headers)
    assert capabilities.json()["photos_left_today"] == 0

    _enable_photos(monkeypatch, configured=True, check=True)
    over = client.post(
        "/chat/messages", headers=headers,
        json={"content": "one more", "images": [PHOTO_MESSAGE]},
    )
    assert over.status_code == 429, over.text
    assert over.json()["detail"] == image_safety.PHOTO_DAILY_LIMIT_EN


# ---------------------------------------------------------------------------
# Image-safety refusal path
# ---------------------------------------------------------------------------


def test_unsafe_photos_get_the_fixed_refusal_and_never_call_the_model(api, monkeypatch):
    client, db = api
    username = "photo-refusal"
    headers = _authed(_register(client, username)["access_token"])
    _enable_photos(monkeypatch, configured=True, check=False)
    model = ScriptedChatModel(["unused"])
    monkeypatch.setattr(assistant_graph, "llm", model)
    _force_free_form_coaching_intent(monkeypatch)

    response = client.post(
        "/chat/messages", headers=headers, json={"content": "what is this", "images": [PHOTO_MESSAGE]}
    )

    assert response.status_code == 200, response.text
    assert _done_content(response.text) == image_safety.PHOTO_REFUSAL_EN
    assert model.calls == []
    with db.open_ledger(username) as ledger:
        rows = ledger.get_chat_history()
    assert [row["role"] for row in rows] == ["user", "assistant"]
    assert rows[0]["content"] == "what is this"
    assert rows[0]["photo_count"] == 1
    assert rows[1]["content"] == image_safety.PHOTO_REFUSAL_EN


def test_photo_refusal_is_stored_in_the_reply_language(api, monkeypatch):
    client, db = api
    username = "photo-refusal-ar"
    registered = _register(client, username)
    headers = _authed(registered["access_token"])
    client.put("/auth/display-language", headers=headers, json={"display_language": "ar"})
    _enable_photos(monkeypatch, configured=True, check=False)

    response = client.post(
        "/chat/messages", headers=headers, json={"content": "ايه ده", "images": [PHOTO_MESSAGE]}
    )

    assert response.status_code == 200, response.text
    assert _done_content(response.text) == image_safety.PHOTO_REFUSAL_AR
    with db.open_ledger(username) as ledger:
        rows = ledger.get_chat_history()
    assert rows[1]["content"] == image_safety.PHOTO_REFUSAL_AR


# ---------------------------------------------------------------------------
# Happy path: the model sees the photos for this turn only
# ---------------------------------------------------------------------------


def test_photo_turn_sends_text_plus_image_parts_and_image_rules(api, monkeypatch):
    client, db = api
    username = "photo-happy"
    headers = _authed(_register(client, username)["access_token"])
    _enable_photos(monkeypatch)
    model = ScriptedChatModel(["Keep the elbows tucked."])
    monkeypatch.setattr(assistant_graph, "llm", model)
    _force_free_form_coaching_intent(monkeypatch)

    response = client.post(
        "/chat/messages", headers=headers,
        json={"content": "How should I cue my bench?", "images": [PHOTO_MESSAGE]},
    )

    assert response.status_code == 200, response.text
    assert _done_content(response.text) == "Keep the elbows tucked."
    assert model.calls, "the model was never called"
    messages = model.calls[-1]["messages"]
    last_user = messages[-1]
    assert isinstance(last_user, HumanMessage)
    assert isinstance(last_user.content, list)
    assert last_user.content[0] == {"type": "text", "text": "How should I cue my bench?"}
    assert last_user.content[1] == {
        "type": "image_url",
        "image_url": {"url": f"data:image/png;base64,{BASE64_PNG}"},
    }
    system_text = "\n".join(
        str(getattr(message, "content", "")) for message in messages if message.type == "system"
    )
    assert IMAGE_RULES.strip() in system_text


def test_photo_only_turn_reaches_the_model_without_text(api, monkeypatch):
    client, _ = api
    headers = _authed(_register(client, "photo-only")["access_token"])
    _enable_photos(monkeypatch)
    model = ScriptedChatModel(["Nice progress."])
    monkeypatch.setattr(assistant_graph, "llm", model)
    _force_free_form_coaching_intent(monkeypatch)

    response = client.post(
        "/chat/messages", headers=headers, json={"images": [PHOTO_MESSAGE]}
    )

    assert response.status_code == 200, response.text
    assert _done_content(response.text) == "Nice progress."
    assert model.calls, "the model was never called"
    last_user = model.calls[-1]["messages"][-1]
    assert last_user.content[0] == {"type": "text", "text": ""}
    assert last_user.content[1]["type"] == "image_url"


def test_next_turn_resends_no_images(api, monkeypatch):
    client, _ = api
    username = "photo-next-turn"
    headers = _authed(_register(client, username)["access_token"])
    _enable_photos(monkeypatch)
    model = ScriptedChatModel(["First reply.", "Second reply."])
    monkeypatch.setattr(assistant_graph, "llm", model)
    _force_free_form_coaching_intent(monkeypatch)

    first = client.post(
        "/chat/messages", headers=headers,
        json={"content": "How is my bench?", "images": [PHOTO_MESSAGE]},
    )
    assert first.status_code == 200, first.text
    second = client.post(
        "/chat/messages", headers=headers, json={"content": "And my squat?"}
    )
    assert second.status_code == 200, second.text

    assert len(model.calls) == 2
    second_messages = model.calls[1]["messages"]
    assert all('"image_url"' not in str(message.content) for message in second_messages)
    last_user = second_messages[-1]
    assert isinstance(last_user.content, str)
    assert last_user.content == "And my squat?"
    system_text = "\n".join(
        str(getattr(message, "content", "")) for message in second_messages if message.type == "system"
    )
    assert IMAGE_RULES.strip() not in system_text


def test_next_turn_tells_the_model_the_earlier_photo_is_gone(api, monkeypatch):
    # Thomas, 2026-12-07: after a physique photo the assistant offered a
    # body-fat estimate, then refused it on the next message because the photo
    # was no longer there. The earlier message now says so.
    client, _ = api
    headers = _authed(_register(client, "photo-gone")["access_token"])
    _enable_photos(monkeypatch)
    model = ScriptedChatModel(["First reply.", "Second reply."])
    monkeypatch.setattr(assistant_graph, "llm", model)
    _force_free_form_coaching_intent(monkeypatch)

    first = client.post(
        "/chat/messages", headers=headers,
        json={"content": "What do you think of my level?", "images": [PHOTO_MESSAGE]},
    )
    assert first.status_code == 200, first.text
    second = client.post("/chat/messages", headers=headers, json={"content": "Estimate my body fat"})
    assert second.status_code == 200, second.text

    first_messages = model.calls[0]["messages"]
    assert all(EARLIER_PHOTO_NOTE not in str(message.content) for message in first_messages)
    second_messages = model.calls[1]["messages"]
    earlier = [m for m in second_messages if m.type == "human" and "What do you think of my level?" in str(m.content)]
    assert len(earlier) == 1
    assert EARLIER_PHOTO_NOTE in str(earlier[0].content)
    assert second_messages[-1].content == "Estimate my body fat"


def test_image_rules_say_photos_are_seen_only_once():
    assert "never offer to do more with them later" in IMAGE_RULES
    # Thomas, 2026-12-07: asked to rate his arm, it blamed the distance instead.
    assert "Asked to rate a physique or a muscle" in IMAGE_RULES
    # Thomas, 2026-12-07: it offered to log koshary "if you tell me the grams",
    # then could not on the next message. The card goes out on the photo turn.
    assert "call propose_food_log\n  now with your estimated grams" in IMAGE_RULES
    assert "Never ask them to reply with the amount" in IMAGE_RULES


def test_the_earlier_photo_note_takes_the_players_correction():
    # Thomas corrected "reverse pec deck" to "a regular fly" after the photo
    # was gone; the assistant should accept it, not ask for the photo again.
    assert "If the Player corrects what you said about it, take their word" in EARLIER_PHOTO_NOTE


# ---------------------------------------------------------------------------
# Storage and privacy: only the count is stored
# ---------------------------------------------------------------------------


def test_history_returns_photo_count_and_never_the_photos(api, monkeypatch):
    client, db = api
    username = "photo-history"
    headers = _authed(_register(client, username)["access_token"])
    _enable_photos(monkeypatch)
    monkeypatch.setattr(assistant_graph, "llm", ScriptedChatModel(["Keep the elbows tucked."]))
    _force_free_form_coaching_intent(monkeypatch)

    response = client.post(
        "/chat/messages", headers=headers,
        json={"content": "How should I cue my bench?", "images": [PHOTO_MESSAGE]},
    )
    assert response.status_code == 200, response.text

    history = client.get("/chat/history", headers=headers)
    assert history.status_code == 200, history.text
    messages = history.json()
    user_message = next(message for message in messages if message["role"] == "user")
    assert user_message["photo_count"] == 1
    plain_user = next(
        (message for message in messages if message["role"] == "user" and message["content"] != "How should I cue my bench?"),
        None,
    )
    if plain_user is not None:
        assert "photo_count" not in plain_user
    assert BASE64_PNG not in history.text
    assert "data:image" not in history.text

    # Scan every stored column of every chat row: the base64 never lands there.
    with db.open_ledger(username) as ledger:
        cursor = ledger.conn.execute("SELECT * FROM chat_history")
        columns = [description[0] for description in cursor.description]
        rows = cursor.fetchall()
    assert any(row[columns.index("photo_count")] for row in rows if row[columns.index("role")] == "user")
    for row in rows:
        for value in row:
            assert BASE64_PNG not in str(value)


def test_chat_fts_never_indexes_photo_bytes(api, monkeypatch):
    client, db = api
    username = "photo-fts"
    headers = _authed(_register(client, username)["access_token"])
    _enable_photos(monkeypatch)
    monkeypatch.setattr(assistant_graph, "llm", ScriptedChatModel(["Keep the elbows tucked."]))
    _force_free_form_coaching_intent(monkeypatch)

    response = client.post(
        "/chat/messages", headers=headers,
        json={"content": "How should I cue my bench?", "images": [PHOTO_MESSAGE]},
    )
    assert response.status_code == 200, response.text

    with db.open_ledger(username) as ledger:
        fts = ledger.conn.execute("SELECT search_text FROM chat_history_fts").fetchall()
    assert all(BASE64_PNG not in str(row[0]) for row in fts)


def test_add_chat_message_round_trips_photo_count(api):
    client, db = api
    username = "photo-count-round-trip"
    _register(client, username)
    with db.open_ledger(username) as ledger:
        ledger.add_chat_message("user", "with photo", photo_count=2)
        ledger.add_chat_message("assistant", "reply")
        rows = ledger.get_chat_history()
    assert rows[0]["photo_count"] == 2
    assert rows[1]["photo_count"] == 0


# ---------------------------------------------------------------------------
# get_message_text
# ---------------------------------------------------------------------------


def test_get_message_text_returns_only_text_parts():
    message = HumanMessage(content=[
        {"type": "text", "text": "Read this."},
        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{BASE64_PNG}"}},
    ])
    assert get_message_text(message) == "Read this."


def test_get_message_text_never_returns_base64():
    message = HumanMessage(content=[
        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{BASE64_PNG}"}},
    ])
    assert BASE64_PNG not in get_message_text(message)
    assert get_message_text(message) == ""


def test_get_message_text_keeps_string_and_dict_rows():
    assert get_message_text("hello") == "hello"
    assert get_message_text({"role": "user", "content": "stored"}) == "stored"


# ---------------------------------------------------------------------------
# Migration v70
# ---------------------------------------------------------------------------


def test_v70_round_trip_adds_photo_count_and_preserves_rows(tmp_path):
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE chat_history ("
        " id TEXT PRIMARY KEY,"
        " role TEXT CHECK(role IN ('user', 'assistant', 'system')) NOT NULL,"
        " content TEXT NOT NULL,"
        " created_at TEXT NOT NULL,"
        " reply_language TEXT,"
        " assistant_route TEXT,"
        " assistant_model TEXT,"
        " assistant_prompt_version TEXT)"
    )
    conn.execute("CREATE INDEX idx_chat_created ON chat_history(created_at)")
    conn.execute(
        "INSERT INTO chat_history (id, role, content, created_at) "
        "VALUES ('m1', 'user', 'old message', '2026-11-01T10:00:00')"
    )
    set_ledger_schema_version(conn, 69)
    conn.commit()

    apply_lazy_migrations(conn, "photo-count", tmp_path / "users", tmp_path / "backups")
    apply_lazy_migrations(conn, "photo-count", tmp_path / "users", tmp_path / "backups")

    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION
    columns = {row[1] for row in conn.execute("PRAGMA table_info(chat_history)")}
    assert "photo_count" in columns
    row = conn.execute("SELECT content, photo_count FROM chat_history WHERE id = 'm1'").fetchone()
    assert row == ("old message", 0)
    conn.execute(
        "INSERT INTO chat_history (id, role, content, created_at, photo_count) "
        "VALUES ('m2', 'user', 'with photo', '2026-11-02T10:00:00', 2)"
    )
    assert conn.execute("SELECT photo_count FROM chat_history WHERE id = 'm2'").fetchone()[0] == 2
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert "body_composition_tests" in tables
    assert conn.execute("SELECT COUNT(*) FROM body_composition_tests").fetchone()[0] == 0


def test_fresh_ledger_chat_history_has_photo_count(api):
    client, db = api
    _register(client, "fresh-photo-count")
    with db.open_ledger("fresh-photo-count") as ledger:
        columns = {row[1] for row in ledger.conn.execute("PRAGMA table_info(chat_history)")}
        ledger.add_chat_message("user", "hello")
        rows = ledger.get_chat_history()
    assert "photo_count" in columns
    assert rows[0]["photo_count"] == 0
