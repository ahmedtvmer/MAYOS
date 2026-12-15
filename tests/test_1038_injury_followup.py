"""Sign-up injury follow-up in chat and the training pause on doctor's orders (#1038).

Every question, reply and button is fixed in code. These tests drive the real
intake confirm, then answer the follow-up the way the app does (button
answers) and the way people type (short words, Arabic, "stop").
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from agent.ProgramState import GeneratedProgramSchema, ProgramDaySchema, ProgramExerciseSchema
from database.database_manager import DatabaseManager
from service import injury_followup
from service import injuries as injuries_service
from svc.app import create_app
from svc.dependencies import get_db

TEST_JWT_SECRET = "test-secret-key-0123456789abcdef"

ANSWERS: dict[str, Any] = {
    "gender": "male",
    "birthday": "1996-05-14",
    "height_cm": 178.0,
    "weight_kg": 80.0,
    "target_weight_kg": 78.0,
    "current_goal": "build_muscle",
    "training_experience": "2_to_5",
    "weekly_frequency": 4,
    "session_minutes": "60",
    "equipment_access": "commercial gym",
    "stress_level": "moderate",
    "sleep_hours": "6_to_7",
}


def _program(frequency: int = 4) -> GeneratedProgramSchema:
    exercises = [
        ProgramExerciseSchema(
            exercise_id=f"ex{i}", exercise_name=f"Exercise {i}", target_reps_min=8, target_reps_max=12
        )
        for i in (1, 2, 3)
    ]
    day = ProgramDaySchema(day_name="Day 1", day_order=1, exercises=exercises)
    return GeneratedProgramSchema(
        program_name="Player Plan", split_type="Player Plan", weekly_frequency=frequency, days=[day]
    )


@pytest.fixture
def api(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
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
        "INSERT INTO exercises (id, name, body_part, target_muscle) VALUES"
        " ('ex1', 'Exercise 1', 'Chest', 'Chest'), ('ex2', 'Exercise 2', 'Back', 'Back'),"
        " ('ex3', 'Exercise 3', 'Upper Legs', 'Quads');"
    )
    cat_conn.commit()
    cat_conn.close()
    db = DatabaseManager(
        catalog_path=catalog_path,
        ledgers_dir=tmp_path / "users",
        backups_dir=tmp_path / "backups",
        default_ledger_id="bootstrap",
    )
    generated = {"n": 0}

    def fake_generation(**kwargs):
        generated["n"] += 1
        program = _program(frequency=kwargs["ledger"].get_player_profile()["weekly_frequency"])
        kwargs["ledger"].save_training_program(program.model_dump())
        return program, "markdown"

    monkeypatch.setattr("service.programs.generate_program_pipeline", fake_generation)
    monkeypatch.setattr("agent.program_generator.generate_program_pipeline", fake_generation)

    def fake_rebuild_draft(_request, *, ledger, profile=None):
        # The keep-out confirm rebuilds through the profile draft path.
        generated["n"] += 1
        return _program(frequency=ledger.get_player_profile()["weekly_frequency"]), "markdown"

    monkeypatch.setattr("service.profile.generate_program_draft_pipeline", fake_rebuild_draft)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    try:
        with TestClient(app) as client:
            yield client, db, generated
    finally:
        if db.ledger_conn is not None:
            db.ledger_conn.close()
        db.catalog_conn.close()


def _sign_up(client: TestClient, username: str, areas: list[str], language: str = "en") -> tuple[dict, dict]:
    response = client.post(
        "/auth/register",
        json={"accept_privacy_policy": True, "trainee_id": username, "password": "correct-horse-1"},
    )
    assert response.status_code == 201, response.text
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    assert client.post("/onboarding/intake/disclosure", headers=headers).status_code == 200
    for name, value in {**ANSWERS, "injury_areas": areas}.items():
        saved = client.put(f"/onboarding/intake/answers/{name}", headers=headers, json={"value": value})
        assert saved.status_code == 200, saved.text
    confirmed = client.post("/onboarding/intake/confirm", headers=headers, json={"language": language})
    assert confirmed.status_code == 200, confirmed.text
    return headers, confirmed.json()


def _last_assistant(ledger) -> dict[str, Any]:
    return [row for row in ledger.get_chat_history() if row["role"] == "assistant"][-1]


def _actions(ledger) -> list[dict[str, Any]]:
    return json.loads(_last_assistant(ledger).get("actions_json") or "[]")


def _tap(db, ledger, label: str, *, arabic: bool = False) -> dict[str, Any]:
    """Taps the button with this label on the latest follow-up question, like the app does."""
    actions = _actions(ledger)
    key = "label_ar" if arabic else "label_en"
    action = next((item for item in actions if item[key] == label), None)
    assert action is not None, f"no button {label!r} in {[item[key] for item in actions]}"
    return _say(db, ledger, action["answer"], language="ar" if arabic else "en")


def _say(db, ledger, text: str, *, language: str = "en") -> dict[str, Any] | None:
    reply = injury_followup.handle_turn(db, ledger, text, player_account_id=None, language=language)
    if reply is not None:
        ledger.add_chat_message("user", text)
        ledger.add_chat_message("assistant", reply["content"], actions=reply.get("reply_actions") or [])
    return reply


def _one_question(text: str) -> None:
    assert len(re.findall(r"[?؟]", text)) <= 1, text


def test_sign_up_injury_opens_chat_with_the_first_fixed_question(api):
    client, db, _ = api
    _headers, confirmed = _sign_up(client, "fu-open", ["knee"])
    assert confirmed["injury_followup"] is True
    with db.open_ledger("fu-open") as ledger:
        history = [row for row in ledger.get_chat_history() if row["role"] == "assistant"]
        assert history[0]["content"].startswith("Welcome! Your program is ready: **Player Plan**")
        assert "calibrated" not in history[0]["content"]
        assert history[-1]["content"] == "About your knee injury from sign-up: has a doctor diagnosed it?"
        assert [item["label_en"] for item in _actions(ledger)] == ["Yes", "No"]


def test_no_injury_means_no_follow_up(api):
    client, db, _ = api
    _headers, confirmed = _sign_up(client, "fu-none", ["none"])
    assert confirmed["injury_followup"] is False
    with db.open_ledger("fu-none") as ledger:
        assert ledger.list_injury_followups() == []


def test_not_diagnosed_sees_a_doctor_and_changes_nothing(api):
    client, db, generated = api
    _sign_up(client, "fu-nodoc", ["knee"])
    with db.open_ledger("fu-nodoc") as ledger:
        builds = generated["n"]
        reply = _tap(db, ledger, "No")
        assert reply["content"].startswith("Please get your knee checked by a doctor or physiotherapist.")
        assert reply["reply_actions"] == []
        assert generated["n"] == builds
        assert (ledger.get_player_profile() or {}).get("movement_restrictions") in (None, [])
        assert injury_followup.is_active(ledger) is False
        # The area stays on the Player card: the injury record is kept.
        assert any(item["body_area"] == "knee" for item in ledger.list_injury_records())


def test_can_train_picks_movements_one_tap_at_a_time_then_saves_after_confirm(api):
    client, db, generated = api
    _sign_up(client, "fu-can", ["knee"])
    with db.open_ledger("fu-can") as ledger:
        assert _tap(db, ledger, "Yes")["content"] == "Did your doctor tell you to stop training?"
        assert [item["label_en"] for item in _actions(ledger)] == [
            "No, I can train", "Stop training my knee only", "Stop training completely",
        ]
        reply = _tap(db, ledger, "No, I can train")
        assert reply["content"].startswith("Which movements hurt your knee?")
        labels = [item["label_en"] for item in _actions(ledger)]
        assert labels[0] == "Bending the knee under load (leg curl)"
        assert labels[-2:] == ["Show all 9", "None of these"]
        reply = _tap(db, ledger, "Bending the knee under load (leg curl)")
        assert reply["content"].startswith("Added: Bending the knee under load (leg curl).")
        assert "Bending the knee under load (leg curl)" not in [item["label_en"] for item in _actions(ledger)]
        assert [item["label_en"] for item in _actions(ledger)][-1] == "That's all"
        _tap(db, ledger, "Deep hip bend (deep squat, lunge)")
        # Nothing is saved before the confirm.
        assert (ledger.get_player_profile() or {}).get("movement_restrictions") in (None, [])
        reply = _tap(db, ledger, "That's all")
        assert reply["content"].startswith("Should I keep these out of your program?")
        builds = generated["n"]
        reply = _tap(db, ledger, "Yes, keep them out")
        assert reply["program_updated"] is True
        assert reply["content"] == "Saved. I rebuilt your program without them."
        assert ledger.get_player_profile()["movement_restrictions"] == ["Knee flexion", "Deep hip flexion"]
        assert generated["n"] == builds + 1
        assert injury_followup.is_active(ledger) is False


def test_this_part_only_goes_to_movements_and_none_of_these_keeps_the_program(api):
    client, db, generated = api
    _sign_up(client, "fu-only", ["shoulder"])
    with db.open_ledger("fu-only") as ledger:
        _tap(db, ledger, "Yes")
        reply = _tap(db, ledger, "Stop training my shoulder only")
        assert reply["content"].startswith("Which movements hurt your shoulder?")
        builds = generated["n"]
        reply = _tap(db, ledger, "None of these")
        assert reply["content"] == "Okay, nothing to keep out for your shoulder."
        assert generated["n"] == builds


def test_stop_completely_pauses_training_and_resume_asks_the_movements(api):
    client, db, _ = api
    headers, _confirmed = _sign_up(client, "fu-pause", ["back"])
    with db.open_ledger("fu-pause") as ledger:
        _tap(db, ledger, "Yes")
        reply = _tap(db, ledger, "Stop training completely")
        assert reply["content"].startswith("Follow your doctor. I paused your program")
        assert reply["reply_actions"] == []
        assert injury_followup.paused_area(ledger) == "back"
        pauses = ledger.list_training_pauses(ledger.ledger_id)
        assert len(pauses) == 1
    status = client.get("/profile/injury-followup/status", headers=headers).json()
    assert status == {"training_paused": True, "area": "back"}
    with db.open_ledger("fu-pause") as ledger:
        # While paused, chat goes on as usual: the follow-up asks nothing.
        assert _say(db, ledger, "what should I eat today?") is None
    resumed = client.post("/profile/injury-followup/resume", headers=headers)
    assert resumed.json() == {"training_paused": False, "area": None}
    with db.open_ledger("fu-pause") as ledger:
        message = _last_assistant(ledger)
        assert message["content"].startswith("Great news! Your program and reminders are back on.")
        assert "Which movements hurt your back?" in message["content"]
        # Paused and cleared on the same day: the pause is gone, training is on today.
        assert ledger.list_training_pauses(ledger.ledger_id) == []


def test_doctor_pause_covers_the_coming_days_so_reminders_and_nudges_skip_them(api):
    from datetime import date, timedelta

    from service.attendance import pause_covers

    client, db, _ = api
    _sign_up(client, "fu-quiet", ["neck"])
    with db.open_ledger("fu-quiet") as ledger:
        _tap(db, ledger, "Yes")
        _tap(db, ledger, "Stop training completely")
        pauses = ledger.list_training_pauses(ledger.ledger_id)
    today = date.today()
    for offset in (0, 1, 7, 60):
        day = today + timedelta(days=offset)
        assert pause_covers(pauses, day), day


def test_arabic_follow_up_is_egyptian_and_typed_words_map_to_buttons(api):
    client, db, generated = api
    _sign_up(client, "fu-ar", ["knee"], language="ar")
    with db.open_ledger("fu-ar") as ledger:
        first = _last_assistant(ledger)
        assert first["content"] == "بخصوص إصابة الركبة اللي اخترتها في التسجيل: دكتور كشف عليها وشخّصها؟"
        assert first["content"] != "" and _actions(ledger)[0]["label_ar"] == "أيوه"
        reply = _say(db, ledger, "ايوه", language="ar")
        assert reply["content"] == "الدكتور قالك توقف تمرين؟"
        assert [item["label_ar"] for item in _actions(ledger)] == [
            "لا، أقدر أتمرن", "أوقف تمرين الركبة بس", "أوقف التمرين خالص",
        ]
        reply = _say(db, ledger, "لا عادي اقدر", language="ar")
        assert reply["content"].startswith("أنهي حركات بتوجع الركبة؟")
        reply = _tap(db, ledger, "ثني الركبة بوزن (ليج كيرل)", arabic=True)
        assert reply["content"].startswith("ضفت: ثني الركبة بوزن (ليج كيرل).")
        reply = _say(db, ledger, "بس كده", language="ar")
        assert reply["content"].startswith("أشيلهم من برنامجك؟")
        reply = _tap(db, ledger, "أيوه، شيلهم", arabic=True)
        assert reply["content"] == "تمام، شيلتهم وعملتلك البرنامج من جديد."
        assert ledger.get_player_profile()["movement_restrictions"] == ["Knee flexion"]


def test_arabic_stop_completely_and_not_diagnosed(api):
    client, db, _ = api
    _sign_up(client, "fu-ar2", ["hip", "neck"], language="ar")
    with db.open_ledger("fu-ar2") as ledger:
        reply = _tap(db, ledger, "لا", arabic=True)
        assert reply["content"].startswith("ياريت تكشف على الحوض عند دكتور أو أخصائي علاج طبيعي.")
        # The next area follows in the same message: still one question.
        assert reply["content"].endswith("بخصوص إصابة الرقبة اللي اخترتها في التسجيل: دكتور كشف عليها وشخّصها؟")
        _one_question(reply["content"])
        _tap(db, ledger, "أيوه", arabic=True)
        reply = _tap(db, ledger, "أوقف التمرين خالص", arabic=True)
        assert reply["content"].startswith("امشي على كلام الدكتور.")
        assert injury_followup.paused_area(ledger) == "neck"


def test_several_areas_run_one_after_another_and_other_shows_all_nine(api):
    client, db, _ = api
    _sign_up(client, "fu-many", ["knee", "other"])
    with db.open_ledger("fu-many") as ledger:
        assert "knee" in _last_assistant(ledger)["content"]
        reply = _tap(db, ledger, "No")
        assert reply["content"].endswith("About the injury you picked at sign-up: has a doctor diagnosed it?")
        _tap(db, ledger, "Yes")
        reply = _tap(db, ledger, "No, I can train")
        labels = [item["label_en"] for item in _actions(ledger)]
        assert len([label for label in labels if label not in {"None of these"}]) == 9
        assert "Show all 9" not in labels


def test_show_all_nine_lists_every_movement(api):
    client, db, _ = api
    _sign_up(client, "fu-all", ["shoulder"])
    with db.open_ledger("fu-all") as ledger:
        _tap(db, ledger, "Yes")
        _tap(db, ledger, "No, I can train")
        assert len(_actions(ledger)) == 2 + 2
        _tap(db, ledger, "Show all 9")
        assert len(_actions(ledger)) == 9 + 1


@pytest.mark.parametrize("index, word", enumerate(["stop", "Stop", "خلاص", "كفاية"]))
def test_stop_ends_the_follow_up_for_every_area_and_never_asks_again(api, index, word):
    client, db, _ = api
    _sign_up(client, f"fu-stop-{index}", ["knee", "back"])
    with db.open_ledger(f"fu-stop-{index}") as ledger:
        reply = _say(db, ledger, word, language="ar" if re.search(r"[؀-ۿ]", word) else "en")
        assert reply["reply_actions"] == []
        assert "?" not in reply["content"] and "؟" not in reply["content"]
        assert injury_followup.is_active(ledger) is False
        assert _say(db, ledger, "yes") is None


def test_unrelated_message_goes_to_the_assistant_and_the_follow_up_waits(api):
    client, db, _ = api
    _sign_up(client, "fu-wait", ["knee"])
    with db.open_ledger("fu-wait") as ledger:
        assert _say(db, ledger, "I want a summer body") is None
        assert injury_followup.is_active(ledger) is True
        assert _say(db, ledger, "yes")["content"] == "Did your doctor tell you to stop training?"


def test_old_buttons_from_another_offer_are_not_taken(api):
    client, db, _ = api
    _sign_up(client, "fu-old", ["knee"])
    with db.open_ledger("fu-old") as ledger:
        assert _say(db, ledger, "yes 0123456789abcdef0123456789abcdef") is None


def test_sign_up_injuries_never_get_the_old_physician_question(api):
    client, db, _ = api
    _sign_up(client, "fu-phys", ["knee"])
    with db.open_ledger("fu-phys") as ledger:
        assert injuries_service.pending_physician_followup(ledger, "can I train my knee?") is None
        assert injuries_service.pending_physician_followup(ledger, "what about squats") is None


def test_chat_route_answers_the_follow_up_before_the_clinical_guard(api):
    from langchain_core.messages import AIMessage, HumanMessage

    from agent.assistant_graph import _route_player_turn

    client, db, _ = api
    _sign_up(client, "fu-route", ["knee"])
    with db.open_ledger("fu-route") as ledger:
        question = _last_assistant(ledger)
        yes = next(item for item in _actions(ledger) if item["label_en"] == "Yes")["answer"]
        state = {
            "messages": [AIMessage(content=question["content"]), HumanMessage(content=yes)],
            "display_language": "en",
            "player_account_id": None,
        }
        routed = _route_player_turn(state, {"configurable": {"ledger": ledger, "store": db}})
        assert routed["intent"] == "telemetry_intercept"
        assert routed["intent_metadata"]["response_content"] == "Did your doctor tell you to stop training?"
        assert len(routed["intent_metadata"]["reply_actions"]) == 3
        # A clinical answer at the "stop" step stays in the follow-up.
        state["messages"] = [HumanMessage(content="Stop training my knee only")]
        routed = _route_player_turn(state, {"configurable": {"ledger": ledger, "store": db}})
        assert routed["intent"] == "telemetry_intercept"
        assert routed["intent_metadata"]["response_content"].startswith("Which movements hurt your knee?")


def test_player_card_says_training_is_paused(api):
    from agent.player_card import _safety

    client, db, _ = api
    _sign_up(client, "fu-card", ["knee"])
    with db.open_ledger("fu-card") as ledger:
        _tap(db, ledger, "Yes")
        _tap(db, ledger, "Stop training completely")
        assert "training paused on doctor's orders (knee)" in _safety(ledger)


def test_every_question_is_one_question_and_copy_has_no_blame():
    for text in injury_followup.all_copy():
        _one_question(text)
        assert text.strip()
    arabic = [text for text in injury_followup.all_copy() if re.search(r"[؀-ۿ]", text)]
    assert arabic, "Arabic copy exists"
    # Egyptian, not formal Arabic.
    assert not any(word in text for text in arabic for word in ("هل ", "أجب بنعم"))
