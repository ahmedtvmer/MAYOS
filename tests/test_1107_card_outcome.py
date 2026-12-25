"""#1107: Chat card outcomes saved to history & open-edit acknowledgements.

No real model calls: ``assistant_graph.llm`` is replaced by ``ScriptedChatModel``
and the intent classifiers are stubbed, following ``test_player_chat_privacy.py``
and ``test_939_routing.py``.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from agent import assistant_graph
from agent.ProgramState import (
    PersistedProgramDaySchema,
    PersistedProgramExerciseSchema,
    PersistedProgramSchema,
)
from database.database_manager import DatabaseManager
from service.chat_program_edit import program_edit_outcome_message
from service.weight_history import player_local_date
from svc.app import create_app
from svc.dependencies import get_db
from tests.fakes.chat_model import ScriptedChatModel

TEST_JWT_SECRET = "test-secret-key-0123456789abcdef"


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
        " ('sq', 'Squat', 'Upper Legs', 'Quads', 'barbell'),"
        " ('bp', 'Bench Press', 'Chest', 'Chest', 'barbell'),"
        " ('row', 'Row', 'Back', 'Back', 'barbell');"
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


def _register(client: TestClient, username: str, password: str = "correct-horse-1") -> dict:
    resp = client.post(
        "/auth/register",
        json={"accept_privacy_policy": True, "trainee_id": username, "password": password},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _authed(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _stub_classifiers(monkeypatch) -> None:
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


def _seed_program(db: DatabaseManager, username: str) -> int:
    with db.open_ledger(username) as ledger:
        day = PersistedProgramDaySchema(
            day_name="Leg A",
            day_order=1,
            exercises=[
                PersistedProgramExerciseSchema(
                    exercise_id="sq",
                    exercise_name="Squat",
                    target_sets=3,
                    target_reps_min=8,
                    target_reps_max=12,
                ),
            ],
        )
        ledger.save_training_program(
            PersistedProgramSchema(
                program_name="Plan",
                split_type="Full Body",
                weekly_frequency=1,
                days=[day],
            ).model_dump()
        )
        return ledger.get_active_program().version


def _done_payload(body: str) -> dict:
    payloads = [
        json.loads(line.removeprefix("data: "))
        for line in body.splitlines()
        if line.startswith("data: ")
    ]
    return next(payload for payload in payloads if payload.get("done"))


def _send_chat(client: TestClient, headers: dict[str, str], content: str) -> dict:
    resp = client.post("/chat/messages", headers=headers, json={"content": content})
    assert resp.status_code == 200, resp.text
    return _done_payload(resp.text)


def _message_contents(llm: ScriptedChatModel, call_index: int = -1) -> list[str]:
    assert llm.calls, "the model was never called"
    return [str(getattr(msg, "content", msg)) for msg in llm.calls[call_index]["messages"]]


def _request_preview(client: TestClient, headers: dict[str, str], language: str) -> dict:
    prompt = "make Squat 4 sets" if language == "en" else "خلي Squat ٤ مجموعات"
    done = _send_chat(client, headers, prompt)
    assert done.get("program_edit_preview"), done
    return done


# ---------------------------------------------------------------------------
# 1 & 2. Card button confirm / cancel saves one fixed assistant outcome line
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("language", ["en", "ar"])
@pytest.mark.parametrize("confirm", [True, False])
def test_card_decision_saves_outcome_line_and_next_turn_sees_it(
    api, monkeypatch, language, confirm
):
    client, db = api
    username = f"card-outcome-{language}-{confirm}"
    headers = _authed(_register(client, username)["access_token"])
    start_version = _seed_program(db, username)
    _stub_classifiers(monkeypatch)
    model = ScriptedChatModel(["مبسوط إنه عجبك!", "Keep your elbows tucked."])
    monkeypatch.setattr(assistant_graph, "llm", model)

    preview_done = _request_preview(client, headers, language)
    preview_id = preview_done["program_edit_preview"]["id"]
    preview_text = preview_done["response_content"]

    decision = client.post(
        "/chat/program-edit-previews/decision",
        headers=headers,
        json={"preview_id": preview_id, "confirm": confirm},
    )
    assert decision.status_code == 200, decision.text
    body = decision.json()
    expected_outcome = program_edit_outcome_message(
        {"cancelled": not confirm, "changed": confirm}, language
    )
    assert body["cancelled"] is (not confirm)
    assert body["version"] == (start_version + 1 if confirm else start_version)
    assert body["chat_message"] == expected_outcome

    # With no edit open, "nice" takes the code-decided acknowledgement with no model call.
    first_followup = _send_chat(client, headers, "nice")
    assert first_followup["response_content"] == assistant_graph.ENGLISH_ACKNOWLEDGEMENT_RESPONSE
    assert not model.calls
    assert "not saved" not in first_followup["response_content"].casefold()
    assert "haven't saved" not in first_followup["response_content"].casefold()

    # «نايس» is not in _ACK_ARABIC_PHRASES, so it reaches the model; the model
    # sees the outcome line after the preview and never says it is waiting.
    second_followup = _send_chat(client, headers, "نايس")
    assert second_followup["response_content"] == "مبسوط إنه عجبك!"
    assert "لسه ما حفظتش" not in second_followup["response_content"]
    arabic_history = _message_contents(model, call_index=0)
    preview_idx = next(i for i, text in enumerate(arabic_history) if preview_text in text)
    outcome_idx = next(i for i, text in enumerate(arabic_history) if expected_outcome in text)
    assert outcome_idx > preview_idx

    # An English coaching question also reaches the model with the outcome after the preview.
    third_followup = _send_chat(client, headers, "How should I cue my bench?")
    assert third_followup["response_content"] == "Keep your elbows tucked."
    english_history = _message_contents(model, call_index=1)
    en_preview_idx = next(i for i, text in enumerate(english_history) if preview_text in text)
    en_outcome_idx = next(i for i, text in enumerate(english_history) if expected_outcome in text)
    assert en_outcome_idx > en_preview_idx


@pytest.mark.parametrize("language", ["en", "ar"])
def test_typed_yes_gives_one_line_and_repeated_tap_gives_one_line_and_error_gives_none(
    api, monkeypatch, language
):
    client, db = api
    _stub_classifiers(monkeypatch)
    monkeypatch.setattr(assistant_graph, "llm", ScriptedChatModel(["ok"]))

    # A. Typing yes gives exactly one outcome line (no duplicate).
    typed_user = f"typed-yes-{language}"
    typed_headers = _authed(_register(client, typed_user)["access_token"])
    _seed_program(db, typed_user)
    _request_preview(client, typed_headers, language)
    yes_word = "yes" if language == "en" else "تمام"
    typed_done = _send_chat(client, typed_headers, yes_word)
    expected_saved = program_edit_outcome_message({"changed": True}, language)
    assert typed_done["response_content"] == expected_saved
    with db.open_ledger(typed_user) as ledger:
        saved_lines = [
            msg for msg in ledger.get_chat_history()
            if msg["role"] == "assistant" and msg["content"] == expected_saved
        ]
        assert len(saved_lines) == 1

    # B. Tapping the card button twice gives one outcome line; second tap is 409.
    tap_user = f"double-tap-{language}"
    tap_headers = _authed(_register(client, tap_user)["access_token"])
    _seed_program(db, tap_user)
    preview_id = _request_preview(client, tap_headers, language)["program_edit_preview"]["id"]
    first = client.post(
        "/chat/program-edit-previews/decision",
        headers=tap_headers,
        json={"preview_id": preview_id, "confirm": True},
    )
    second = client.post(
        "/chat/program-edit-previews/decision",
        headers=tap_headers,
        json={"preview_id": preview_id, "confirm": True},
    )
    assert first.status_code == 200
    assert second.status_code == 409
    with db.open_ledger(tap_user) as ledger:
        saved_lines = [
            msg for msg in ledger.get_chat_history()
            if msg["role"] == "assistant" and msg["content"] == expected_saved
        ]
        assert len(saved_lines) == 1

    # C. A failed decision (program changed or edit error) saves no outcome line.
    fail_user = f"failed-decision-{language}"
    fail_headers = _authed(_register(client, fail_user)["access_token"])
    _seed_program(db, fail_user)
    stale_id = _request_preview(client, fail_headers, language)["program_edit_preview"]["id"]
    with db.open_ledger(fail_user) as ledger:
        before_count = len(ledger.get_chat_history())
        ledger.save_training_program(ledger.get_active_program().model_dump())
    stale_resp = client.post(
        "/chat/program-edit-previews/decision",
        headers=fail_headers,
        json={"preview_id": stale_id, "confirm": True},
    )
    assert stale_resp.status_code == 409
    with db.open_ledger(fail_user) as ledger:
        assert len(ledger.get_chat_history()) == before_count

    err_user = f"error-decision-{language}"
    err_headers = _authed(_register(client, err_user)["access_token"])
    _seed_program(db, err_user)
    err_id = _request_preview(client, err_headers, language)["program_edit_preview"]["id"]
    with db.open_ledger(err_user) as ledger:
        err_before = len(ledger.get_chat_history())
    with patch(
        "service.chat_program_edit.edit_active_program_days",
        return_value={"code": "invalid_edit", "message": "Edit rejected."},
    ):
        err_resp = client.post(
            "/chat/program-edit-previews/decision",
            headers=err_headers,
            json={"preview_id": err_id, "confirm": True},
        )
    assert err_resp.status_code == 400
    with db.open_ledger(err_user) as ledger:
        assert len(ledger.get_chat_history()) == err_before


# ---------------------------------------------------------------------------
# 3. Acknowledgements keep the edit open with Yes/No buttons; unrelated drops it
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("language", "ack"),
    [
        ("en", "nice"),
        ("en", "ok cool"),
        ("en", "great"),
        ("en", "ncie"),
        ("en", "graet"),
        ("ar", "نايس"),
        ("ar", "حلو"),
        ("ar", "جامد"),
        ("ar", "نااايس"),
        ("ar", "gamed"),
        ("ar", "gmed"),
    ],
)
def test_acknowledgement_keeps_edit_open_with_yes_no_buttons_and_yes_saves(
    api, monkeypatch, language, ack
):
    client, db = api
    username = f"ack-keep-{language}-{abs(hash(ack)) % 10000}"
    headers = _authed(_register(client, username)["access_token"])
    start_version = _seed_program(db, username)
    _stub_classifiers(monkeypatch)
    model = ScriptedChatModel(["Model should not be called"])
    monkeypatch.setattr(assistant_graph, "llm", model)

    preview_done = _request_preview(client, headers, language)
    preview_id = preview_done["program_edit_preview"]["id"]

    ack_done = _send_chat(client, headers, ack)
    assert not model.calls
    if language == "en":
        assert "haven't saved" in ack_done["response_content"].casefold()
    else:
        assert "لسه ما حفظتش" in ack_done["response_content"]

    actions = ack_done.get("actions") or []
    assert len(actions) == 2
    assert actions[0]["answer"] == f"yes {preview_id}"
    assert actions[1]["answer"] == f"no {preview_id}"
    assert {action["offer_id"] for action in actions} == {preview_id}
    assert {action["offer_kind"] for action in actions} == {"program_edit"}

    # Program is still unchanged until confirmed.
    with db.open_ledger(username) as ledger:
        assert ledger.get_active_program().version == start_version
        assert ledger.get_pending_chat_program_edit() is not None

    # A following typed "yes" saves the edit.
    yes_word = "yes" if language == "en" else "أيوه"
    confirm_done = _send_chat(client, headers, yes_word)
    assert confirm_done["response_content"] == program_edit_outcome_message(
        {"changed": True}, language
    )
    with db.open_ledger(username) as ledger:
        assert ledger.get_active_program().version == start_version + 1
        assert ledger.get_pending_chat_program_edit() is None


@pytest.mark.parametrize("language", ["en", "ar"])
def test_acknowledgement_followed_by_no_cancels_edit(api, monkeypatch, language):
    client, db = api
    username = f"ack-no-{language}"
    headers = _authed(_register(client, username)["access_token"])
    start_version = _seed_program(db, username)
    _stub_classifiers(monkeypatch)
    monkeypatch.setattr(assistant_graph, "llm", ScriptedChatModel(["unused"]))

    _request_preview(client, headers, language)
    _send_chat(client, headers, "nice" if language == "en" else "حلو")
    no_done = _send_chat(client, headers, "no" if language == "en" else "لا")

    assert no_done["response_content"] == program_edit_outcome_message(
        {"cancelled": True}, language
    )
    with db.open_ledger(username) as ledger:
        assert ledger.get_active_program().version == start_version
        assert ledger.get_pending_chat_program_edit() is None


@pytest.mark.parametrize("language", ["en", "ar"])
def test_tapping_yes_button_on_not_saved_yet_reply_saves_once(api, monkeypatch, language):
    client, db = api
    username = f"ack-button-{language}"
    headers = _authed(_register(client, username)["access_token"])
    start_version = _seed_program(db, username)
    _stub_classifiers(monkeypatch)
    monkeypatch.setattr(assistant_graph, "llm", ScriptedChatModel(["unused"]))

    preview_id = _request_preview(client, headers, language)["program_edit_preview"]["id"]
    ack_done = _send_chat(client, headers, "nice" if language == "en" else "جامد")
    yes_action = next(
        action for action in ack_done["actions"] if action["answer"] == f"yes {preview_id}"
    )

    tap_done = _send_chat(client, headers, yes_action["answer"])
    assert tap_done["response_content"] == program_edit_outcome_message(
        {"changed": True}, language
    )
    with db.open_ledger(username) as ledger:
        assert ledger.get_active_program().version == start_version + 1
        assert ledger.get_pending_chat_program_edit() is None

    # A second tap on the card endpoint cannot save a second version.
    second = client.post(
        "/chat/program-edit-previews/decision",
        headers=headers,
        json={"preview_id": preview_id, "confirm": True},
    )
    assert second.status_code == 409
    with db.open_ledger(username) as ledger:
        assert ledger.get_active_program().version == start_version + 1


@pytest.mark.parametrize("yes_word", ["yes", "تمام", "ماشي"])
def test_existing_yes_words_still_save_directly(api, monkeypatch, yes_word):
    client, db = api
    username = f"direct-yes-{abs(hash(yes_word)) % 10000}"
    headers = _authed(_register(client, username)["access_token"])
    start_version = _seed_program(db, username)
    _stub_classifiers(monkeypatch)
    monkeypatch.setattr(assistant_graph, "llm", ScriptedChatModel(["unused"]))

    language = "en" if yes_word == "yes" else "ar"
    _request_preview(client, headers, language)
    done = _send_chat(client, headers, yes_word)

    assert done["response_content"] == program_edit_outcome_message({"changed": True}, language)
    with db.open_ledger(username) as ledger:
        assert ledger.get_active_program().version == start_version + 1


@pytest.mark.parametrize(
    ("language", "followup"),
    [
        ("en", "How much protein should I eat today?"),
        ("en", "nice?"),
        ("ar", "آكل كام جرام بروتين النهارده؟"),
        ("ar", "حلو؟"),
    ],
)
def test_unrelated_request_or_question_drops_pending_edit_so_later_yes_saves_nothing(
    api, monkeypatch, language, followup
):
    client, db = api
    username = f"drop-edit-{language}-{abs(hash(followup)) % 10000}"
    headers = _authed(_register(client, username)["access_token"])
    start_version = _seed_program(db, username)
    _stub_classifiers(monkeypatch)
    model = ScriptedChatModel(["Here is your answer.", "Sure thing."])
    monkeypatch.setattr(assistant_graph, "llm", model)

    _request_preview(client, headers, language)
    _send_chat(client, headers, followup)

    with db.open_ledger(username) as ledger:
        assert ledger.get_pending_chat_program_edit() is None
        assert ledger.get_active_program().version == start_version

    _send_chat(client, headers, "yes" if language == "en" else "أيوه")
    with db.open_ledger(username) as ledger:
        assert ledger.get_active_program().version == start_version


# ---------------------------------------------------------------------------
# 4. Food & body composition chat cards (card_tap flag, yesterday wording)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("language", "prior_assistant", "item_name", "expected_prefix"),
    [
        ("en", "I put Boiled egg on the card — tap Save.", "Boiled egg", "Saved ✓ Boiled egg"),
        ("ar", "جهزتلك كارت لـ كشري، راجعه ودوس حفظ.", "كشري", "اتسجّل ✓ كشري"),
    ],
)
def test_food_chat_card_tap_records_one_outcome_line_for_next_turn(
    api, monkeypatch, language, prior_assistant, item_name, expected_prefix
):
    client, db = api
    username = f"food-card-tap-{language}"
    headers = _authed(_register(client, username)["access_token"])
    _stub_classifiers(monkeypatch)
    model = ScriptedChatModel(["Enjoy your meal!"])
    monkeypatch.setattr(assistant_graph, "llm", model)

    with db.open_ledger(username) as ledger:
        today = player_local_date(ledger, username).isoformat()
        ledger.add_chat_message("assistant", prior_assistant, actions=[])

    saved = client.post(
        "/nutrition/food-log/chat-items",
        headers=headers,
        json={
            "entry_date": today,
            "meal_label": "lunch",
            "card_tap": True,
            "items": [{"name": item_name, "energy_kcal": 250, "protein_g": 12}],
        },
    )
    assert saved.status_code == 201, saved.text
    payload = saved.json()
    chat_message = payload.get("chat_message") or ""
    assert chat_message.startswith(expected_prefix)
    assert all("card_tap" not in entry for entry in payload["entries"])

    with db.open_ledger(username) as ledger:
        saved_lines = [
            msg for msg in ledger.get_chat_history()
            if msg["role"] == "assistant" and msg["content"] == chat_message
        ]
        assert len(saved_lines) == 1

    # Next turn sees the saved outcome line after the card message.
    followup = "How should I cue my bench?" if language == "en" else "نايس"
    _send_chat(client, headers, followup)
    history = _message_contents(model)
    prior_idx = next(i for i, text in enumerate(history) if prior_assistant in text)
    outcome_idx = next(i for i, text in enumerate(history) if chat_message in text)
    assert outcome_idx > prior_idx


@pytest.mark.parametrize(
    ("language", "prior_assistant", "item_name", "yes_word", "marker"),
    [
        ("en", "I put Boiled egg on the card — tap Save.", "Boiled egg", "yes", "Saved ✓"),
        ("ar", "جهزتلك كارت لـ كشري، راجعه ودوس حفظ.", "كشري", "تمام", "اتسجّل ✓"),
    ],
)
def test_food_saved_without_card_tap_then_typed_yes_leaves_exactly_one_saved_line(
    api, monkeypatch, language, prior_assistant, item_name, yes_word, marker
):
    client, db = api
    username = f"food-no-tap-yes-{language}"
    headers = _authed(_register(client, username)["access_token"])
    _stub_classifiers(monkeypatch)
    monkeypatch.setattr(assistant_graph, "llm", ScriptedChatModel(["unused"]))

    with db.open_ledger(username) as ledger:
        today = player_local_date(ledger, username).isoformat()
        ledger.add_chat_message("assistant", prior_assistant, actions=[])

    # Default (card_tap omitted / false): current apps & typed-"yes" path save no chat line.
    saved = client.post(
        "/nutrition/food-log/chat-items",
        headers=headers,
        json={
            "entry_date": today,
            "meal_label": "lunch",
            "items": [{"name": item_name, "energy_kcal": 250, "protein_g": 12}],
        },
    )
    assert saved.status_code == 201, saved.text
    assert "chat_message" not in saved.json()

    # The app then sends the Player's typed "yes": just_saved_food_reply stores the one line.
    reply_done = _send_chat(client, headers, yes_word)
    assert reply_done["response_content"].startswith(marker)

    with db.open_ledger(username) as ledger:
        saved_lines = [
            msg for msg in ledger.get_chat_history()
            if msg["role"] == "assistant" and marker in msg["content"]
        ]
        assert len(saved_lines) == 1


@pytest.mark.parametrize(
    ("language", "prior_assistant", "item_name", "yes_word", "expected_day_phrase"),
    [
        ("en", "I put Oats on the card — tap Save.", "Oats", "yes", "yesterday's Food log"),
        ("ar", "جهزتلك كارت لـ شوفان، راجعه ودوس حفظ.", "شوفان", "تمام", "سجل أكل إمبارح"),
    ],
)
def test_food_saved_for_yesterday_says_yesterday_on_card_tap_and_typed_yes(
    api, monkeypatch, language, prior_assistant, item_name, yes_word, expected_day_phrase
):
    client, db = api
    _stub_classifiers(monkeypatch)
    monkeypatch.setattr(assistant_graph, "llm", ScriptedChatModel(["unused"]))

    # A. Card tap for yesterday.
    tap_user = f"food-yesterday-tap-{language}"
    tap_headers = _authed(_register(client, tap_user)["access_token"])
    with db.open_ledger(tap_user) as ledger:
        yesterday = (player_local_date(ledger, tap_user) - timedelta(days=1)).isoformat()
        ledger.add_chat_message("assistant", prior_assistant, actions=[])

    tap_resp = client.post(
        "/nutrition/food-log/chat-items",
        headers=tap_headers,
        json={
            "entry_date": yesterday,
            "meal_label": "dinner",
            "card_tap": True,
            "items": [{"name": item_name, "energy_kcal": 300}],
        },
    )
    assert tap_resp.status_code == 201, tap_resp.text
    assert expected_day_phrase in tap_resp.json()["chat_message"]

    # B. Typed "yes" path (just_saved_food_reply) for yesterday.
    yes_user = f"food-yesterday-yes-{language}"
    yes_headers = _authed(_register(client, yes_user)["access_token"])
    with db.open_ledger(yes_user) as ledger:
        yesterday = (player_local_date(ledger, yes_user) - timedelta(days=1)).isoformat()
        ledger.add_chat_message("assistant", prior_assistant, actions=[])

    save_resp = client.post(
        "/nutrition/food-log/chat-items",
        headers=yes_headers,
        json={
            "entry_date": yesterday,
            "meal_label": "dinner",
            "items": [{"name": item_name, "energy_kcal": 300}],
        },
    )
    assert save_resp.status_code == 201, save_resp.text
    yes_done = _send_chat(client, yes_headers, yes_word)
    assert expected_day_phrase in yes_done["response_content"]


@pytest.mark.parametrize(
    ("language", "prior_assistant", "expected_message"),
    [
        (
            "en",
            "I read your InBody sheet — tap Save on the card.",
            "Saved ✓ your body composition test is in Progress.",
        ),
        (
            "ar",
            "قريت ورقة الـ InBody — راجعها ودوس حفظ.",
            "اتسجّل ✓ نتيجة قياس الجسم بتاعتك بقت في التقدّم.",
        ),
    ],
)
def test_body_composition_card_tap_vs_manual_and_rejected_tests(
    api, monkeypatch, language, prior_assistant, expected_message
):
    client, db = api
    _stub_classifiers(monkeypatch)
    model = ScriptedChatModel(["Looks solid!"])
    monkeypatch.setattr(assistant_graph, "llm", model)

    # A. With card_tap=True: stores one fixed line with no measurements, returned as chat_message.
    tap_user = f"body-comp-tap-{language}"
    tap_headers = _authed(_register(client, tap_user)["access_token"])
    with db.open_ledger(tap_user) as ledger:
        today = player_local_date(ledger, tap_user)
        ledger.add_chat_message("assistant", prior_assistant, actions=[])

    tap_resp = client.post(
        "/profile/body-composition",
        headers=tap_headers,
        json={
            "test_date": today.isoformat(),
            "weight_kg": 83.4,
            "body_fat_pct": 17.8,
            "skeletal_muscle_kg": 38.2,
            "bmr_kcal": 1845,
            "card_tap": True,
        },
    )
    assert tap_resp.status_code == 201, tap_resp.text
    chat_message = tap_resp.json().get("chat_message")
    assert chat_message == expected_message
    for measurement in ("83.4", "17.8", "38.2", "1845"):
        assert measurement not in chat_message

    with db.open_ledger(tap_user) as ledger:
        saved_lines = [
            msg for msg in ledger.get_chat_history()
            if msg["role"] == "assistant" and msg["content"] == expected_message
        ]
        assert len(saved_lines) == 1

    followup = "How should I cue my bench?" if language == "en" else "نايس"
    _send_chat(client, tap_headers, followup)
    history = _message_contents(model)
    prior_idx = next(i for i, text in enumerate(history) if prior_assistant in text)
    outcome_idx = next(i for i, text in enumerate(history) if expected_message in text)
    assert outcome_idx > prior_idx

    # B. Without card_tap (manual entry in Progress): no chat line stored, no chat_message returned.
    manual_user = f"body-comp-manual-{language}"
    manual_headers = _authed(_register(client, manual_user)["access_token"])
    with db.open_ledger(manual_user) as ledger:
        today = player_local_date(ledger, manual_user)
        ledger.add_chat_message("assistant", prior_assistant, actions=[])
        before_manual = len(ledger.get_chat_history())

    manual_resp = client.post(
        "/profile/body-composition",
        headers=manual_headers,
        json={"test_date": today.isoformat(), "weight_kg": 83.4},
    )
    assert manual_resp.status_code == 201, manual_resp.text
    assert "chat_message" not in manual_resp.json()
    with db.open_ledger(manual_user) as ledger:
        assert len(ledger.get_chat_history()) == before_manual

    # C. Rejected tests (future date -> 400, invalid value -> 422) store no chat line even with card_tap=True.
    future_resp = client.post(
        "/profile/body-composition",
        headers=manual_headers,
        json={
            "test_date": (today + timedelta(days=1)).isoformat(),
            "weight_kg": 83.4,
            "card_tap": True,
        },
    )
    assert future_resp.status_code == 400
    invalid_resp = client.post(
        "/profile/body-composition",
        headers=manual_headers,
        json={
            "test_date": today.isoformat(),
            "weight_kg": -5,
            "card_tap": True,
        },
    )
    assert invalid_resp.status_code == 422
    with db.open_ledger(manual_user) as ledger:
        assert len(ledger.get_chat_history()) == before_manual
