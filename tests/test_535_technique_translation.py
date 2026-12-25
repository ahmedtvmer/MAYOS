"""HTTP contract tests for lazy Egyptian Arabic exercise techniques (#535, ADR 136)."""

from __future__ import annotations

import logging
import sqlite3
import threading
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from database.database_manager import DatabaseManager
from database.registry.coach_exercises import CoachExerciseCreate
from database.registry.model_usage import TECHNIQUE_TRANSLATION_PURPOSE
from service import technique_translation
from svc.app import create_app
from svc.dependencies import get_db
from tests.fakes.chat_model import ScriptedChatModel
from utils.model_metering import MeteringCallback

TEST_JWT_SECRET = "test-secret-key-0123456789abcdef"
MODEL_ID = "deepseek-ai/DeepSeek-V4-Flash"

BP_ENGLISH = (
    "1. Lie flat on the bench and grip the barbell slightly wider than shoulder width.\n"
    "2. Lower the bar under control to your mid-chest.\n"
    "3. Press the bar back up until your elbows are extended."
)
BP_ARABIC_STEPS = [
    "1. نام مفرود على البنش وامسك البار أوسع شوية من عرض كتفك.",
    "2. نزّل البار بتحكم لحد نص الصدر.",
    "3. ازق البار لفوق تاني لحد ما تفرد كوعك.",
]
BP_ARABIC_EXPECTED = "\n".join(BP_ARABIC_STEPS)

MAYOS_ENGLISH = (
    "1. Set a cable handle low and brace your chest against an incline bench.\n"
    "2. Draw your shoulder blades together and slightly down."
)
MAYOS_ARABIC_STEPS = [
    "ظبط مقبض الكابل تحت واسند صدرك على بنش مايل.",
    "اسحب لوح الكتف للخلف ولتحت شوية.",
]
MAYOS_ARABIC_EXPECTED = (
    "1. ظبط مقبض الكابل تحت واسند صدرك على بنش مايل.\n"
    "2. اسحب لوح الكتف للخلف ولتحت شوية."
)


class _BlockingScriptedModel(ScriptedChatModel):
    """Scripted model that signals entry and waits on an event for concurrency tests."""

    def __init__(
        self,
        turns: list[Any],
        *,
        entered: threading.Event,
        release: threading.Event,
        **kwargs: Any,
    ) -> None:
        super().__init__(turns=turns, **kwargs)
        self._entered = entered
        self._release = release

    def _next_turn(self, messages: list[Any], *, mode: str, **kwargs: Any) -> Any:
        self._entered.set()
        assert self._release.wait(timeout=5.0), "timed out waiting to release concurrent translator"
        return super()._next_turn(messages, mode=mode, **kwargs)


def _make_fake_model(*turns: Any, **kwargs: Any) -> ScriptedChatModel:
    return ScriptedChatModel(
        turns=list(turns),
        model_name=MODEL_ID,
        usage_metadata={"input_tokens": 120, "output_tokens": 45, "total_tokens": 165},
        callbacks=[MeteringCallback(MODEL_ID)],
        **kwargs,
    )


@pytest.fixture
def api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    monkeypatch.delenv("TECHNIQUE_TRANSLATION_ENABLED", raising=False)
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
        "INSERT INTO exercises (id, name, body_part, target_muscle, equipment, instructions, image_path, gif_path)"
        " VALUES ('bp', 'Bench Press', 'Chest', 'Chest', 'barbell', ?, 'images/bp.jpg', 'videos/bp.gif'),"
        " ('mayos:1', 'Kelso Shrug', 'Back', 'Traps', 'cable', ?, NULL, NULL),"
        " ('coach:custom-1', 'Coach Custom Press', 'Chest', 'Chest', 'dumbbell',"
        " 'Press the dumbbells slowly.', NULL, NULL);",
        (BP_ENGLISH, MAYOS_ENGLISH),
    )
    cat_conn.execute(
        "INSERT INTO exercise_secondary_muscles (exercise_id, muscle)"
        " VALUES ('bp', 'triceps'), ('bp', 'shoulders');"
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


def _register(
    client: TestClient,
    username: str,
    *,
    display_language: str = "ar",
    password: str = "correct-horse-1",
) -> dict[str, Any]:
    resp = client.post(
        "/auth/register",
        json={
            "accept_privacy_policy": True,
            "trainee_id": username,
            "password": password,
            "display_language": display_language,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _authed(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_pending_then_ready_and_second_player_reuses_without_second_call(
    api, monkeypatch: pytest.MonkeyPatch
):
    client, db = api
    monkeypatch.setenv("TECHNIQUE_TRANSLATION_ENABLED", "true")
    fake_model = _make_fake_model({"steps": BP_ARABIC_STEPS})
    monkeypatch.setattr("utils.model_downloader.get_llm", lambda: fake_model)

    player1 = _register(client, "arabic_p1", display_language="ar")
    player2 = _register(client, "arabic_p2", display_language="ar")

    first = client.get("/workouts/exercises/bp", headers=_authed(player1["access_token"]))
    assert first.status_code == 200, first.text
    first_body = first.json()
    assert first_body["technique_status"] == "pending"
    assert first_body["technique"] == BP_ENGLISH
    assert first_body["technique_english"] == BP_ENGLISH
    assert first_body["instructions"] == BP_ENGLISH
    assert len(fake_model.calls) == 1

    # Stored in shared catalog with reviewed=False and timestamps.
    source_hash = technique_translation.technique_source_hash(BP_ENGLISH)
    stored = db.get_exercise_technique_translation("bp", source_hash)
    assert stored is not None
    assert stored["arabic_text"] == BP_ARABIC_EXPECTED
    assert stored["reviewed"] is False
    assert stored["created_at"]
    assert stored["updated_at"]

    # Second open by same Player returns ready Arabic text with no new model call.
    second = client.get("/workouts/exercises/bp", headers=_authed(player1["access_token"]))
    assert second.status_code == 200, second.text
    second_body = second.json()
    assert second_body["technique_status"] == "ready"
    assert second_body["technique"] == BP_ARABIC_EXPECTED
    assert second_body["technique_english"] == BP_ENGLISH
    # Old response fields stay completely unchanged.
    assert second_body["instructions"] == BP_ENGLISH
    assert second_body["id"] == "bp"
    assert second_body["name"] == "Bench Press"
    assert second_body["category"] == "Chest"
    assert second_body["body_part"] == "Chest"
    assert second_body["equipment"] == "barbell"
    assert second_body["equipment_category"] == "Free weight"
    assert second_body["primary_muscles"] == ["Chest"]
    assert second_body["secondary_muscles"] == ["shoulders", "triceps"]
    assert second_body["image_path"] == "images/bp.jpg"
    assert second_body["gif_path"] == "videos/bp.gif"
    assert second_body["provenance"] == "ExerciseDB"
    assert len(fake_model.calls) == 1

    # Second Arabic Player reuses the shared translation with zero additional model calls.
    reused = client.get("/workouts/exercises/bp", headers=_authed(player2["access_token"]))
    assert reused.status_code == 200, reused.text
    reused_body = reused.json()
    assert reused_body["technique_status"] == "ready"
    assert reused_body["technique"] == BP_ARABIC_EXPECTED
    assert reused_body["instructions"] == BP_ENGLISH
    assert len(fake_model.calls) == 1


def test_mayos_authored_catalog_exercise_translates_lazily(api, monkeypatch: pytest.MonkeyPatch):
    client, _ = api
    monkeypatch.setenv("TECHNIQUE_TRANSLATION_ENABLED", "true")
    fake_model = _make_fake_model({"steps": MAYOS_ARABIC_STEPS})
    monkeypatch.setattr("utils.model_downloader.get_llm", lambda: fake_model)

    token = _register(client, "mayos_ar_player", display_language="ar")["access_token"]
    first = client.get("/workouts/exercises/mayos:1", headers=_authed(token))
    assert first.status_code == 200, first.text
    assert first.json()["technique_status"] == "pending"
    assert len(fake_model.calls) == 1

    second = client.get("/workouts/exercises/mayos:1", headers=_authed(token))
    assert second.status_code == 200, second.text
    assert second.json()["technique_status"] == "ready"
    assert second.json()["technique"] == MAYOS_ARABIC_EXPECTED
    assert second.json()["instructions"] == MAYOS_ENGLISH
    assert len(fake_model.calls) == 1


def test_concurrent_opens_make_one_model_call(api, monkeypatch: pytest.MonkeyPatch):
    client, _ = api
    monkeypatch.setenv("TECHNIQUE_TRANSLATION_ENABLED", "true")
    entered = threading.Event()
    release = threading.Event()
    blocking_model = _BlockingScriptedModel(
        [{"steps": BP_ARABIC_STEPS}],
        entered=entered,
        release=release,
        model_name=MODEL_ID,
        callbacks=[MeteringCallback(MODEL_ID)],
    )
    monkeypatch.setattr("utils.model_downloader.get_llm", lambda: blocking_model)

    token1 = _register(client, "concurrent_p1", display_language="ar")["access_token"]
    token2 = _register(client, "concurrent_p2", display_language="ar")["access_token"]

    first_result: dict[str, Any] = {}

    def _open_first() -> None:
        resp = client.get("/workouts/exercises/bp", headers=_authed(token1))
        first_result["status"] = resp.status_code
        first_result["body"] = resp.json()

    worker = threading.Thread(target=_open_first)
    worker.start()
    assert entered.wait(timeout=5.0), "first translation did not start"

    # Second concurrent open while first translation is in-flight.
    second = client.get("/workouts/exercises/bp", headers=_authed(token2))
    assert second.status_code == 200, second.text
    assert second.json()["technique_status"] == "pending"
    assert second.json()["technique"] == BP_ENGLISH

    release.set()
    worker.join(timeout=5.0)
    assert not worker.is_alive()
    assert first_result["status"] == 200
    assert first_result["body"]["technique_status"] == "pending"
    assert len(blocking_model.calls) == 1

    ready = client.get("/workouts/exercises/bp", headers=_authed(token2))
    assert ready.status_code == 200, ready.text
    assert ready.json()["technique_status"] == "ready"
    assert ready.json()["technique"] == BP_ARABIC_EXPECTED
    assert len(blocking_model.calls) == 1


def test_changed_english_source_retranslates(api, monkeypatch: pytest.MonkeyPatch):
    client, db = api
    monkeypatch.setenv("TECHNIQUE_TRANSLATION_ENABLED", "true")
    updated_english = (
        "1. Set your shoulder blades tight against the bench.\n"
        "2. Lower the bar to your lower chest and press up."
    )
    updated_arabic_steps = [
        "1. ثبّت لوح الكتف كويس على البنش.",
        "2. نزّل البار لأسفل الصدر وازقه لفوق.",
    ]
    fake_model = _make_fake_model(
        {"steps": BP_ARABIC_STEPS},
        {"steps": updated_arabic_steps},
    )
    monkeypatch.setattr("utils.model_downloader.get_llm", lambda: fake_model)

    token = _register(client, "retranslate_player", display_language="ar")["access_token"]
    client.get("/workouts/exercises/bp", headers=_authed(token))
    assert len(fake_model.calls) == 1

    # Update the English catalog source text.
    with db._catalog_lock, db.catalog_conn:
        db.catalog_conn.execute(
            "UPDATE exercises SET instructions = ? WHERE id = 'bp'", (updated_english,)
        )

    pending = client.get("/workouts/exercises/bp", headers=_authed(token))
    assert pending.status_code == 200, pending.text
    assert pending.json()["technique_status"] == "pending"
    assert pending.json()["technique"] == updated_english
    assert pending.json()["technique_english"] == updated_english
    assert len(fake_model.calls) == 2

    ready = client.get("/workouts/exercises/bp", headers=_authed(token))
    assert ready.status_code == 200, ready.text
    assert ready.json()["technique_status"] == "ready"
    assert ready.json()["technique"] == "\n".join(updated_arabic_steps)
    assert ready.json()["instructions"] == updated_english
    assert len(fake_model.calls) == 2

    old_hash = technique_translation.technique_source_hash(BP_ENGLISH)
    new_hash = technique_translation.technique_source_hash(updated_english)
    assert old_hash != new_hash
    assert db.get_exercise_technique_translation("bp", old_hash) is not None
    assert db.get_exercise_technique_translation("bp", new_hash) is not None


def test_coach_exercise_is_never_translated(api, monkeypatch: pytest.MonkeyPatch):
    client, db = api
    monkeypatch.setenv("TECHNIQUE_TRANSLATION_ENABLED", "true")
    fake_model = _make_fake_model()
    monkeypatch.setattr("utils.model_downloader.get_llm", lambda: fake_model)

    player = _register(client, "coach_guard_player", display_language="ar")
    account_id = db.get_account_by_ledger_id("coach_guard_player")["account_id"]
    created = db.create_coach_exercise(
        account_id,
        CoachExerciseCreate(name="Coach Press", body_part="Chest", note="Keep elbows tucked."),
    )

    # Normal Coach exercise (only in coach_exercises table): 404 and zero model calls.
    missing = client.get(
        f"/workouts/exercises/{created['id']}", headers=_authed(player["access_token"])
    )
    assert missing.status_code == 404
    assert len(fake_model.calls) == 0

    # Even if a coach: id row exists in exercises, it is NEVER translated.
    resp = client.get(
        "/workouts/exercises/coach:custom-1", headers=_authed(player["access_token"])
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["technique_status"] == "unavailable"
    assert body["technique"] == "Press the dumbbells slowly."
    assert body["instructions"] == "Press the dumbbells slowly."
    assert len(fake_model.calls) == 0


def test_english_player_triggers_nothing(api, monkeypatch: pytest.MonkeyPatch):
    client, _ = api
    monkeypatch.setenv("TECHNIQUE_TRANSLATION_ENABLED", "true")
    fake_model = _make_fake_model()
    monkeypatch.setattr("utils.model_downloader.get_llm", lambda: fake_model)

    token = _register(client, "english_player", display_language="en")["access_token"]
    resp = client.get("/workouts/exercises/bp", headers=_authed(token))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["technique_status"] == "ready"
    assert body["technique"] == BP_ENGLISH
    assert body["technique_english"] == BP_ENGLISH
    assert body["instructions"] == BP_ENGLISH
    assert len(fake_model.calls) == 0


def test_setting_off_makes_no_call_and_returns_unavailable(api, monkeypatch: pytest.MonkeyPatch):
    client, _ = api
    fake_model = _make_fake_model()
    monkeypatch.setattr("utils.model_downloader.get_llm", lambda: fake_model)

    token = _register(client, "flag_off_player", display_language="ar")["access_token"]

    # Default (unset) is OFF.
    default_resp = client.get("/workouts/exercises/bp", headers=_authed(token))
    assert default_resp.status_code == 200, default_resp.text
    assert default_resp.json()["technique_status"] == "unavailable"
    assert default_resp.json()["technique"] == BP_ENGLISH
    assert default_resp.json()["instructions"] == BP_ENGLISH
    assert len(fake_model.calls) == 0

    # Explicit false is OFF.
    monkeypatch.setenv("TECHNIQUE_TRANSLATION_ENABLED", "false")
    explicit_resp = client.get("/workouts/exercises/bp", headers=_authed(token))
    assert explicit_resp.status_code == 200, explicit_resp.text
    assert explicit_resp.json()["technique_status"] == "unavailable"
    assert len(fake_model.calls) == 0


@pytest.mark.parametrize(
    "bad_turn",
    [
        {"steps": ["   ", "   ", "   "]},
        {"steps": ["Lie flat on the bench.", "Lower the bar.", "Press it back up."]},
        {"steps": ["نام مفرود على البنش.", "ازق البار لفوق."]},
        RuntimeError("provider boom"),
    ],
    ids=["empty_steps", "mostly_english", "wrong_step_count", "model_exception"],
)
def test_bad_model_output_is_rejected_without_broken_row_or_tight_retry(
    api, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, bad_turn: Any
):
    client, db = api
    monkeypatch.setenv("TECHNIQUE_TRANSLATION_ENABLED", "true")
    fake_model = _make_fake_model(bad_turn)
    monkeypatch.setattr("utils.model_downloader.get_llm", lambda: fake_model)

    token = _register(client, "bad_output_player", display_language="ar")["access_token"]
    with caplog.at_level(logging.WARNING, logger="service.technique_translation"):
        first = client.get("/workouts/exercises/bp", headers=_authed(token))
    assert first.status_code == 200, first.text
    assert first.json()["technique_status"] == "pending"
    assert len(fake_model.calls) == 1

    # No broken row stored.
    source_hash = technique_translation.technique_source_hash(BP_ENGLISH)
    assert db.get_exercise_technique_translation("bp", source_hash) is None

    # Warning logged without exercise text or model content.
    assert any("exercise_id=bp" in record.getMessage() for record in caplog.records)
    for record in caplog.records:
        message = record.getMessage()
        assert "Lie flat" not in message
        assert "provider boom" not in message
        assert "البنش" not in message

    # Immediate reopen does not retry in a tight loop.
    second = client.get("/workouts/exercises/bp", headers=_authed(token))
    assert second.status_code == 200, second.text
    assert second.json()["technique_status"] == "unavailable"
    assert second.json()["technique"] == BP_ENGLISH
    assert len(fake_model.calls) == 1


def test_usage_recorded_as_system_with_no_account_and_outside_player_allowance(
    api, monkeypatch: pytest.MonkeyPatch
):
    client, db = api
    monkeypatch.setenv("TECHNIQUE_TRANSLATION_ENABLED", "true")
    fake_model = _make_fake_model({"steps": BP_ARABIC_STEPS})
    monkeypatch.setattr("utils.model_downloader.get_llm", lambda: fake_model)

    player = _register(client, "metered_ar_player", display_language="ar")
    account_id = db.get_account_by_ledger_id("metered_ar_player")["account_id"]

    resp = client.get("/workouts/exercises/bp", headers=_authed(player["access_token"]))
    assert resp.status_code == 200, resp.text
    assert len(fake_model.calls) == 1

    with db._catalog_lock:
        rows = db.catalog_conn.execute(
            "SELECT account_id, role, purpose, input_tokens, output_tokens FROM model_usage"
        ).fetchall()
    assert len(rows) == 1
    assert rows[0][0] is None
    assert rows[0][1] == "system"
    assert rows[0][2] == TECHNIQUE_TRANSLATION_PURPOSE
    assert rows[0][3] == 120
    assert rows[0][4] == 45

    # Never counts toward the Player's AI allowance or per-account usage.
    allowance = db.ai_allowance_usage(account_id, "lifter")
    assert allowance == {"requests_used": 0, "resource_used": 0}
    assert db.sum_model_tokens_for_account(account_id, "2000-01-01T00:00:00+00:00") == 0
    assert db.count_model_turns_for_account(account_id, "2000-01-01T00:00:00+00:00") == 0


def test_prompt_contains_glossary_and_no_player_data(api, monkeypatch: pytest.MonkeyPatch):
    client, db = api
    monkeypatch.setenv("TECHNIQUE_TRANSLATION_ENABLED", "true")
    fake_model = _make_fake_model({"steps": BP_ARABIC_STEPS})
    monkeypatch.setattr("utils.model_downloader.get_llm", lambda: fake_model)

    username = "secret_player_canary_991"
    player = _register(client, username, display_language="ar")
    account_id = db.get_account_by_ledger_id(username)["account_id"]
    ledger = db.open_ledger(username)
    try:
        ledger.upsert_player_profile(
            {
                "gender": "male",
                "daily_activity": "sedentary",
                "proportions": "average",
                "age": 29,
                "weight_kg": 80.0,
                "height_cm": 178.0,
                "current_goal": "hypertrophy",
                "long_term_goal": "strength",
                "weekly_frequency": 4,
                "training_age_years": 2.0,
                "equipment_access": "Commercial gym",
                "injuries_or_limitations": "unique_injury_canary_772",
                "stress_and_sleep": "normal",
            }
        )
    finally:
        ledger.close()

    resp = client.get("/workouts/exercises/bp", headers=_authed(player["access_token"]))
    assert resp.status_code == 200, resp.text
    assert len(fake_model.calls) == 1

    messages = fake_model.calls[0]["messages"]
    combined_prompt = "\n".join(str(getattr(msg, "content", msg)) for msg in messages)
    # Fixed glossary muscle/equipment terms, everyday Egyptian verb rules, and example pair.
    assert "اللاتس (الظهر العريض)" in combined_prompt
    assert "الترابيس" in combined_prompt
    assert "كابل" in combined_prompt
    assert "ثني الركبة" in combined_prompt
    for verb in ("افرد", "اتني", "نزّل", "ارفع", "زُق", "اسحب", "ثبّت", "شد"):
        assert verb in combined_prompt
    assert "كوع" in combined_prompt
    assert "Example:" in combined_prompt
    assert "only when the english step explicitly names the movement itself" in combined_prompt.lower()
    # Zero Player data appears anywhere in the prompt.
    assert username not in combined_prompt
    assert account_id not in combined_prompt
    assert "unique_injury_canary_772" not in combined_prompt


def test_stuck_claim_expires_and_late_release_cannot_break_newer_claim(
    api, monkeypatch: pytest.MonkeyPatch
):
    client, db = api
    monkeypatch.setenv("TECHNIQUE_TRANSLATION_ENABLED", "true")
    now = [1000.0]
    monkeypatch.setattr(technique_translation, "_monotonic", lambda: now[0])
    fake_model = _make_fake_model({"steps": BP_ARABIC_STEPS})
    monkeypatch.setattr("utils.model_downloader.get_llm", lambda: fake_model)

    token = _register(client, "stuck_claim_player", display_language="ar")["access_token"]

    # Simulate a claim whose background job never starts.
    detail = db.get_exercise_library_detail("bp")
    abandoned_job = technique_translation.attach_exercise_technique(
        db, detail, display_language="ar"
    )
    assert abandoned_job is not None
    assert detail["technique_status"] == "pending"

    # Before the TTL expires, another open sees pending and makes no model call.
    now[0] += technique_translation.IN_FLIGHT_CLAIM_TTL_SECONDS - 1.0
    still_pending = client.get("/workouts/exercises/bp", headers=_authed(token))
    assert still_pending.status_code == 200, still_pending.text
    assert still_pending.json()["technique_status"] == "pending"
    assert len(fake_model.calls) == 0

    # After the TTL expires, a new open re-claims and runs the one model call.
    now[0] += 2.0
    reclaimed = client.get("/workouts/exercises/bp", headers=_authed(token))
    assert reclaimed.status_code == 200, reclaimed.text
    assert reclaimed.json()["technique_status"] == "pending"
    assert len(fake_model.calls) == 1

    ready = client.get("/workouts/exercises/bp", headers=_authed(token))
    assert ready.status_code == 200, ready.text
    assert ready.json()["technique_status"] == "ready"
    assert ready.json()["technique"] == BP_ARABIC_EXPECTED
    assert len(fake_model.calls) == 1

    # Verify a late release from a stale token never breaks a newer active claim.
    coordinator = technique_translation._coordinator_for(db)
    key = ("mayos:1", technique_translation.technique_source_hash(MAYOS_ENGLISH))
    old_token = coordinator.claim(key)
    assert old_token is not None
    now[0] += technique_translation.IN_FLIGHT_CLAIM_TTL_SECONDS + 1.0
    new_token = coordinator.claim(key)
    assert new_token is not None and new_token != old_token
    coordinator.release(key, old_token, failed=True)
    assert coordinator.is_in_flight(key) is True
    assert coordinator.is_cooling_down(key) is False
    coordinator.release(key, new_token, failed=False)
    assert coordinator.is_in_flight(key) is False
