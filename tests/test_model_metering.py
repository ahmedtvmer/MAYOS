"""Model metering, per-account limits, spend alerts, and owner reporting (#39, ADR 038).

No network or real model: every HTTP path is driven with a LangChain chat model
double that emits usage metadata and fires the same metering callback the cloud
and local builders attach. The catalog ledger is a temporary SQLite file.
"""

import asyncio
import json
import sqlite3
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessageChunk

from agent import assistant_graph
from agent import program_rules
from agent.program_rules import get_default_split, resolve_split
from database.database_manager import DatabaseManager
from database.registry.model_usage import AllowanceReservation
from service import coach as coach_service
from service import coach_programs as coach_programs_service
from service import model_metering as metering_service
from service.analytics import UNKNOWN_CLIENT
from service.model_limits import (
    ModelAdmissionContext,
    ModelLimitExceeded,
    admit_model_request,
    reset_model_limits,
)
from svc.app import create_app
from svc.dependencies import get_db
from svc.llm import InferenceScope, run_inference_sync
from tests.fakes.chat_model import ScriptedChatModel, ToolCallsTurn
from utils import model_metering as utils_metering
from utils.model_metering import MeteringCallback

TEST_JWT_SECRET = "test-secret-key-0123456789abcdef"
CHAT_MESSAGE = "How should I cue my bench?"


def _fake_model(
    model_id: str = "Qwen/Qwen3.5-9B",
    *,
    input_tokens: int = 120,
    output_tokens: int = 30,
    cached_input_tokens: int = 0,
    emit_usage: bool = True,
    finish_reason: str | None = None,
) -> ScriptedChatModel:
    usage_metadata = (
        {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
            "input_token_details": {"cache_read": cached_input_tokens},
        }
        if emit_usage
        else None
    )
    return ScriptedChatModel(
        ["Keep the elbows tucked."],
        default_turn="Keep the elbows tucked.",
        model_name=model_id,
        usage_metadata=usage_metadata,
        emit_usage=emit_usage,
        finish_reason=finish_reason,
        callbacks=[MeteringCallback(model_id)],
    )


class _SequentialCoachProvider:
    """Runs multiple boundary calls through the real Coach stream path."""

    def __init__(self, *providers: Any):
        self.providers = providers

    def stream(self, messages):
        for provider in self.providers:
            yield from provider.stream(messages)


class _FailAfterMeteredCoachProvider:
    """Reports usage from a provider call, then fails that call."""

    def __init__(self, model: ScriptedChatModel):
        self.model = model

    def stream(self, messages):
        self.model.invoke(messages)
        raise RuntimeError("provider failed after an earlier model call")


@pytest.fixture(autouse=True)
def _register_metering_recorder():
    """The suite registers the sink explicitly (utils never imports service)."""
    utils_metering.set_recorder(metering_service.record_model_usage)
    reset_model_limits()
    yield
    utils_metering.set_recorder(metering_service.record_model_usage)
    reset_model_limits()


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
        "INSERT INTO exercises (id, name, body_part, target_muscle) VALUES"
        " ('sq', 'Squat', 'Upper Legs', 'Quads'), ('bp', 'Bench Press', 'Chest', 'Chest'),"
        " ('row', 'Row', 'Back', 'Back');"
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
    with TestClient(app) as client:
        yield client, db
    if db.ledger_conn is not None:
        db.ledger_conn.close()
    db.catalog_conn.close()


def _register(client, username: str, password: str = "correct-horse-1") -> str:
    resp = client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": username, "password": password})
    assert resp.status_code == 201, resp.text
    return resp.json()["access_token"]


def _authed(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _account_id(db, username: str) -> str:
    account = db.get_active_account_by_username(username)
    assert account is not None
    return account["account_id"]


def _usage_rows(db, account_id: str) -> list[dict[str, Any]]:
    return [row for row in db.summarize_model_usage("2000-01-01") if row["account_id"] == account_id]


def _create_legacy_model_usage_catalog(catalog_path: Path) -> None:
    conn = sqlite3.connect(catalog_path)
    conn.execute(
        "CREATE TABLE model_usage ("
        "id TEXT PRIMARY KEY, account_id TEXT, turn_id TEXT, role TEXT NOT NULL, model TEXT NOT NULL,"
        "purpose TEXT, input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0,"
        "estimated INTEGER NOT NULL DEFAULT 0, cost_usd REAL NOT NULL DEFAULT 0, created_at TEXT NOT NULL)"
    )
    conn.execute(
        "INSERT INTO model_usage (id, account_id, role, model, input_tokens, output_tokens, created_at)"
        " VALUES ('legacy-row', 'acct-a', 'player', 'model-a', 120, 30, '2026-09-05T00:00:00+00:00')"
    )
    conn.commit()
    conn.close()


def _simple_program():
    from agent.ProgramState import GeneratedProgramSchema, ProgramDaySchema, ProgramExerciseSchema

    return GeneratedProgramSchema(
        program_name="Metered test program",
        split_type="Full Body",
        weekly_frequency=1,
        days=[
            ProgramDaySchema(
                day_name="Full A",
                day_order=1,
                exercises=[
                    ProgramExerciseSchema(
                        exercise_id=exercise_id,
                        exercise_name=name,
                        target_reps_min=5,
                        target_reps_max=8,
                    )
                    for exercise_id, name in (("sq", "Squat"), ("bp", "Bench Press"), ("row", "Row"))
                ],
            )
        ],
    )


def _assert_ai_usage_event(sink, db, account_id: str, use_case: str, calls: int) -> None:
    events = [event for event in sink.events if event["event"] == "ai_request_completed"]
    assert len(events) == 1
    properties = events[0]["properties"]
    with db.catalog_locked() as catalog:
        turn_id = catalog.execute(
            "SELECT turn_id FROM model_usage WHERE account_id = ? AND turn_id IS NOT NULL"
            " ORDER BY created_at DESC LIMIT 1",
            (account_id,),
        ).fetchone()[0]
    rows = db.model_usage_rows_for_turn(turn_id, account_id)
    usage = {
        "calls": len(rows),
        "input_tokens": sum(row["input_tokens"] for row in rows),
        "output_tokens": sum(row["output_tokens"] for row in rows),
        "cost_usd": sum(row["cost_usd"] for row in rows),
    }
    assert properties["use_case"] == use_case
    assert properties["plan"] in {"free", "pro"}
    assert properties["input_tokens"] == usage["input_tokens"]
    assert properties["output_tokens"] == usage["output_tokens"]
    assert properties["tokens"] == usage["input_tokens"] + usage["output_tokens"]
    if use_case == "checkpoint_review":
        assert properties["tokens_today"] == 0
        assert properties["turns_today"] == 0
    else:
        assert properties["tokens_today"] >= properties["tokens"]
        assert properties["turns_today"] >= 1
    assert properties["tokens_daily_limit"] >= 0
    assert properties["requests_per_minute_limit"] >= 0
    assert properties["cost_usd"] == pytest.approx(usage["cost_usd"])
    assert properties["model_count"] == 1
    assert properties["models"] == [events[0]["properties"]["models"][0]]
    assert usage["calls"] == calls
    assert all(row["turn_id"] == rows[0]["turn_id"] for row in rows)
    assert "prompt" not in repr(events[0]).lower()
    assert "response" not in repr(events[0]).lower()


def _post_chat(client, token: str):
    return client.post("/chat/messages", headers=_authed(token), json={"content": CHAT_MESSAGE})


def _make_coach(client, db, username: str, capacity: int = 5) -> dict[str, str]:
    token = _register(client, username)
    headers = _authed(token)
    issued = coach_service.issue_coach_invite(db, username, actor="cli")
    assert issued["ok"], issued
    assert client.post("/coach/invite/redeem", headers=headers, json={"token": issued["token"]}).status_code == 200
    assert (
        client.put(
            "/coach/profile",
            headers=headers,
            json={"display_name": "Coach", "bio": "b", "specialization": "s", "capacity": capacity},
        ).status_code
        == 200
    )
    return headers


def _assigned_player(client, db, player: str = "player1"):
    coach_headers = _make_coach(client, db, "coach")
    invite = client.post("/coach/assignments/invites", headers=coach_headers).json()
    player_token = _register(client, player)
    player_headers = _authed(player_token)
    redeemed = client.post(
        "/assignments/invites/redeem",
        headers=player_headers,
        json={"token": invite["token"], "consent": True},
    )
    assert redeemed.status_code == 200, redeemed.text
    assert (
        client.put(
            "/profile", headers=player_headers, json={"weekly_frequency": 4, "current_goal": "Hypertrophy"}
        ).status_code
        == 200
    )
    return coach_headers, player_headers, redeemed.json()["assignment"]["assignment_id"]


def _assign_player(client, coach_headers, username: str):
    invite = client.post("/coach/assignments/invites", headers=coach_headers).json()
    player_headers = _authed(_register(client, username))
    redeemed = client.post(
        "/assignments/invites/redeem",
        headers=player_headers,
        json={"token": invite["token"], "consent": True},
    )
    assert redeemed.status_code == 200, redeemed.text
    assert client.put(
        "/profile",
        headers=player_headers,
        json={"weekly_frequency": 4, "current_goal": "Hypertrophy"},
    ).status_code == 200
    return player_headers, redeemed.json()["assignment"]["assignment_id"]


# --------------------------------------------------------------------------
# AC1: metering by immutable account id and model
# --------------------------------------------------------------------------


def test_chat_streamed_call_is_metered(api, monkeypatch, recording_analytics):
    client, db = api
    token = _register(client, "player1")
    monkeypatch.setattr(assistant_graph, "llm", _fake_model("Qwen/Qwen3.5-9B", finish_reason="stop"))

    resp = _post_chat(client, token)
    assert resp.status_code == 200, resp.text

    rows = _usage_rows(db, _account_id(db, "player1"))
    assert len(rows) == 1
    assert rows[0]["role"] == "player"
    assert rows[0]["model"] == "Qwen/Qwen3.5-9B"
    assert rows[0]["requests"] == 1
    assert rows[0]["input_tokens"] == 120 and rows[0]["output_tokens"] == 30
    assert rows[0]["estimated_calls"] == 0
    _assert_ai_usage_event(recording_analytics, db, _account_id(db, "player1"), "chat", 1)
    ai_event = next(event for event in recording_analytics.events if event["event"] == "ai_request_completed")
    assert ai_event["properties"]["finish_reason"] == "stop"


def test_multicall_chat_turn_emits_one_metered_event(api, monkeypatch, recording_analytics):
    client, db = api
    token = _register(client, "player1")
    account_id = _account_id(db, "player1")
    fake = _fake_model()

    def fake_turn(state, **_kwargs):
        fake.invoke("first")
        fake.invoke("second")
        state["response_content"] = "answer"
        yield "answer"

    monkeypatch.setattr("svc.routers.chat.stream_assistant_turn", fake_turn)
    response = _post_chat(client, token)
    assert response.status_code == 200, response.text

    rows = _usage_rows(db, account_id)
    assert len(rows) == 1
    assert rows[0]["requests"] == 2
    _assert_ai_usage_event(recording_analytics, db, account_id, "chat", 2)


def test_tool_call_chat_turn_uses_one_allowance_and_meters_each_model_call(
    api, monkeypatch, recording_analytics
):
    client, db = api
    token = _register(client, "tool-metered-player")
    account_id = _account_id(db, "tool-metered-player")
    fake = _fake_model()
    fake.reset(
        [
            ToolCallsTurn(
                calls=[
                    {"name": "get_player_profile", "args": {}, "id": "profile-lookup"}
                ]
            ),
            "Your saved profile is not set yet.",
        ]
    )
    monkeypatch.setattr(assistant_graph, "llm", fake)

    response = _post_chat(client, token)
    assert response.status_code == 200, response.text

    rows = _usage_rows(db, account_id)
    assert len(rows) == 1
    assert rows[0]["requests"] == 2
    assert rows[0]["input_tokens"] == 240
    assert rows[0]["output_tokens"] == 60
    _assert_ai_usage_event(recording_analytics, db, account_id, "chat", 2)
    completed = next(
        event
        for event in recording_analytics.events
        if event["event"] == "ai_request_completed"
    )
    assert completed["properties"]["turns_today"] == 1


def _enable_synthetic_lifter_allowance(monkeypatch, *, requests: int = 3, tokens: int = 1000):
    monkeypatch.setenv("AI_LAUNCH_ALLOWANCES_ENABLED", "true")
    monkeypatch.setenv("LIFTER_AI_FREE_DAILY_REQUESTS", str(requests))
    monkeypatch.setenv("LIFTER_AI_PRO_DAILY_REQUESTS", str(requests))
    monkeypatch.setenv("LIFTER_AI_FREE_DAILY_RESOURCE_TOKENS", str(tokens))
    monkeypatch.setenv("LIFTER_AI_PRO_DAILY_RESOURCE_TOKENS", str(tokens))


def _enable_synthetic_coach_allowance(monkeypatch, *, requests: int = 3, tokens: int = 1000):
    _enable_synthetic_lifter_allowance(monkeypatch, requests=requests, tokens=tokens)
    monkeypatch.setenv("COACH_CLOSED_TRIAL_OVERRIDE", "false")
    monkeypatch.setenv("COACH_AI_FREE_DAILY_REQUESTS", str(requests))
    monkeypatch.setenv("COACH_AI_PRO_DAILY_REQUESTS", str(requests))
    monkeypatch.setenv("COACH_AI_FREE_DAILY_RESOURCE_TOKENS", str(tokens))
    monkeypatch.setenv("COACH_AI_PRO_DAILY_RESOURCE_TOKENS", str(tokens))
    monkeypatch.setenv("MODEL_RATE_LIMIT_REQUESTS", "0")
    monkeypatch.setenv("MODEL_DAILY_TOKEN_LIMIT", "200000")


def _post_coach_assistant(client, headers, assignment_id: str):
    return client.post(
        f"/coach/assignments/{assignment_id}/assistant",
        headers=headers,
        json={"question": "How is training progressing?"},
    )


def _coach_done_frame(response):
    return next(
        json.loads(line.removeprefix("data: "))
        for line in response.text.splitlines()
        if line.startswith("data: ") and '"done"' in line
    )


def test_lifter_allowance_is_durable_across_tokens_and_counts_multicall_once(api, monkeypatch):
    client, db = api
    _enable_synthetic_lifter_allowance(monkeypatch, requests=3, tokens=1000)
    monkeypatch.setenv("MODEL_DAILY_TOKEN_LIMIT", "200000")
    token = _register(client, "allowance-player")
    second_token = client.post(
        "/auth/login",
        json={"trainee_id": "allowance-player", "password": "correct-horse-1"},
    ).json()["access_token"]
    account_id = _account_id(db, "allowance-player")
    fake = _fake_model()

    def fake_turn(state, **_kwargs):
        fake.invoke("first model call")
        fake.invoke("second model call")
        state["response_content"] = "One completed answer."
        yield "One completed answer."

    monkeypatch.setattr("svc.routers.chat.stream_assistant_turn", fake_turn)
    first = _post_chat(client, token)
    assert first.status_code == 200, first.text
    done = next(
        json.loads(line.removeprefix("data: "))
        for line in first.text.splitlines()
        if line.startswith("data: ") and '"done"' in line
    )
    assert done["outcome"] == "completed"
    assert done["lifter_allowance"]["requests_used"] == 1
    assert done["lifter_allowance"]["requests_remaining"] == 2
    assert done["lifter_allowance"]["resource_used"] == 300
    assert sum(row["requests"] for row in _usage_rows(db, account_id)) == 2

    second = _post_chat(client, second_token)
    assert second.status_code == 200, second.text
    state = client.get("/auth/me", headers=_authed(second_token)).json()["lifter_ai_allowance"]
    assert state["request_limit"] == 3
    assert state["requests_used"] == 2
    assert state["requests_remaining"] == 1
    assert state["resource_used"] == 600
    changed_language = client.put(
        "/auth/display-language",
        headers=_authed(second_token),
        json={"display_language": "ar"},
    )
    assert changed_language.status_code == 200
    arabic_state = client.get(
        "/auth/me", headers=_authed(second_token)
    ).json()["lifter_ai_allowance"]
    assert arabic_state["request_limit"] == 3
    assert arabic_state["requests_remaining"] == 1


def test_coach_multicall_allowance_is_durable_across_players_and_revocation(
    api, monkeypatch
):
    client, db = api
    _enable_synthetic_coach_allowance(monkeypatch, requests=4, tokens=1000)
    coach_headers, _player_headers, assignment_id = _assigned_player(client, db)
    account_id = _account_id(db, "coach")
    second_token = client.post(
        "/auth/login",
        json={"trainee_id": "coach", "password": "correct-horse-1"},
    ).json()["access_token"]
    second_headers = _authed(second_token)
    monkeypatch.setattr("service.coach_ai.coach_ai_enabled", lambda: True)
    provider = _SequentialCoachProvider(
        _fake_model(input_tokens=100, output_tokens=50),
        _fake_model(input_tokens=100, output_tokens=50),
    )
    monkeypatch.setattr(
        "utils.model_downloader.get_coach_llm",
        lambda *args, **kwargs: provider,
    )
    first = _post_coach_assistant(client, coach_headers, assignment_id)
    assert first.status_code == 200, first.text
    first_done = _coach_done_frame(first)
    assert first_done["outcome"] == "completed"
    assert first_done["coach_allowance"]["requests_used"] == 1
    assert first_done["coach_allowance"]["requests_remaining"] == 3
    state = client.get("/auth/me", headers=second_headers).json()["coach_ai_allowance"]
    assert state["requests_used"] == 1
    assert state["requests_remaining"] == 3
    assert state["resource_used"] == 300

    assert client.put(
        "/auth/display-language",
        headers=second_headers,
        json={"display_language": "ar"},
    ).status_code == 200
    _second_player_headers, second_assignment_id = _assign_player(
        client, coach_headers, "second-player"
    )
    second = _post_coach_assistant(client, second_headers, second_assignment_id)
    assert second.status_code == 200, second.text
    second_state = client.get("/auth/me", headers=coach_headers).json()["coach_ai_allowance"]
    assert second_state["request_limit"] == state["request_limit"] == 4
    assert second_state["requests_used"] == 2
    assert second_state["resource_used"] == 600
    revoked = client.post(
        f"/coach/assignments/{second_assignment_id}/revoke", headers=coach_headers
    )
    assert revoked.status_code == 200, revoked.text
    after_revocation = client.get("/auth/me", headers=coach_headers).json()["coach_ai_allowance"]
    assert after_revocation["requests_used"] == 2
    assert after_revocation["resource_used"] == 600
    other_headers = _make_coach(client, db, "other-coach")
    other_state = client.get("/auth/me", headers=other_headers).json()["coach_ai_allowance"]
    assert other_state["requests_used"] == 0
    assert other_state["resource_used"] == 0
    rows = _usage_rows(db, account_id)
    assert len(rows) == 1
    assert rows[0]["requests"] == 4


def test_coach_truncation_keeps_cost_without_completing_request(api, monkeypatch):
    client, db = api
    _enable_synthetic_coach_allowance(monkeypatch, requests=2, tokens=1000)
    coach_headers, _player_headers, assignment_id = _assigned_player(client, db)
    account_id = _account_id(db, "coach")
    monkeypatch.setattr("service.coach_ai.coach_ai_enabled", lambda: True)
    model = _fake_model(finish_reason="length")
    monkeypatch.setattr("utils.model_downloader.get_coach_llm", lambda *args, **kwargs: model)

    truncated = _post_coach_assistant(client, coach_headers, assignment_id)
    assert truncated.status_code == 200, truncated.text
    assert _coach_done_frame(truncated)["outcome"] == "truncated"
    state = client.get("/auth/me", headers=coach_headers).json()["coach_ai_allowance"]
    assert state["requests_used"] == 0
    assert state["requests_remaining"] == 2
    assert state["resource_used"] == 150

    rows = _usage_rows(db, account_id)
    assert len(rows) == 1
    assert rows[0]["requests"] == 1
    assert rows[0]["cost_usd"] > 0


def test_coach_provider_failure_keeps_cost_without_completing_request(
    api, monkeypatch
):
    client, db = api
    _enable_synthetic_coach_allowance(monkeypatch, requests=2, tokens=1000)
    coach_headers, _player_headers, assignment_id = _assigned_player(client, db)
    account_id = _account_id(db, "coach")
    monkeypatch.setattr("service.coach_ai.coach_ai_enabled", lambda: True)
    broken_provider = _SequentialCoachProvider(
        _fake_model(input_tokens=90, output_tokens=20),
        _FailAfterMeteredCoachProvider(
            _fake_model(input_tokens=90, output_tokens=20)
        ),
    )
    monkeypatch.setattr(
        "utils.model_downloader.get_coach_llm",
        lambda *args, **kwargs: broken_provider,
    )
    failed = _post_coach_assistant(client, coach_headers, assignment_id)
    assert failed.status_code == 200, failed.text
    assert 'event: error' in failed.text
    final_state = client.get("/auth/me", headers=coach_headers).json()["coach_ai_allowance"]
    assert final_state["requests_used"] == 0
    assert final_state["requests_remaining"] == 2
    assert final_state["resource_used"] == 220
    rows = [row for row in _usage_rows(db, account_id) if row["requests"] > 0]
    assert len(rows) == 1
    assert rows[0]["requests"] == 2
    assert all(row["cost_usd"] > 0 for row in rows)


def test_coach_cutoff_refuses_before_provider_and_leaves_lifter_available(
    api, monkeypatch
):
    client, db = api
    _enable_synthetic_coach_allowance(monkeypatch, requests=1, tokens=100)
    _enable_synthetic_lifter_allowance(monkeypatch, requests=1, tokens=100)
    coach_headers, _player_headers, assignment_id = _assigned_player(client, db)
    coach_id = _account_id(db, "coach")
    now = datetime.now(UTC)
    db.record_model_usage(
        account_id=coach_id,
        role="coach",
        model="deepseek-ai/DeepSeek-V4-Flash",
        input_tokens=80,
        output_tokens=20,
        cost_usd=0.0,
        estimated=False,
        purpose="coach_assistant",
        created_at=now.isoformat(),
    )
    monkeypatch.setattr("service.coach_ai.coach_ai_enabled", lambda: True)
    provider = _fake_model()
    monkeypatch.setattr(
        "utils.model_downloader.get_coach_llm", lambda *args, **kwargs: provider
    )
    refused = _post_coach_assistant(client, coach_headers, assignment_id)
    assert refused.status_code == 429
    assert refused.json()["message_code"] == "ai_allowance.resource_cutoff.v1"
    assert refused.json()["message_params"]["remaining_requests"] == 1
    assert provider.calls == []

    monkeypatch.setattr(assistant_graph, "llm", _fake_model())
    lifter = _post_chat(
        client, coach_headers["Authorization"].removeprefix("Bearer ")
    )
    assert lifter.status_code == 200, lifter.text


def test_old_client_receives_english_detail_for_coach_resource_cutoff(api, monkeypatch):
    client, db = api
    _enable_synthetic_coach_allowance(monkeypatch, requests=2, tokens=100)
    coach_headers, _player_headers, assignment_id = _assigned_player(client, db)
    coach_id = _account_id(db, "coach")
    db.record_model_usage(
        account_id=coach_id,
        role="coach",
        model="deepseek-ai/DeepSeek-V4-Flash",
        input_tokens=100,
        output_tokens=0,
        cost_usd=0.0,
        estimated=False,
        purpose="coach_assistant",
        created_at=datetime.now(UTC).isoformat(),
    )
    monkeypatch.setattr("service.coach_ai.coach_ai_enabled", lambda: True)

    response = _post_coach_assistant(client, coach_headers, assignment_id)

    assert response.status_code == 429
    detail = response.json()["detail"]
    assert detail.startswith("The daily Coach resource limit has been reached.")
    assert "2 requests remain." in detail
    assert "00:00 UTC." in detail


def test_coach_allowance_resets_at_utc_midnight(api, monkeypatch):
    client, db = api
    _enable_synthetic_coach_allowance(monkeypatch, requests=1, tokens=100)
    coach_headers, _player_headers, _assignment_id = _assigned_player(client, db)
    coach_id = _account_id(db, "coach")
    now = datetime.now(UTC)
    yesterday = now - timedelta(days=1)
    old_turn = "coach-turn-before-utc-reset"
    db.reserve_ai_allowance_turn(
        AllowanceReservation(
            account_id=coach_id,
            capability="coach",
            purpose="coach_assistant",
            turn_id=old_turn,
            request_limit=1,
            resource_limit=1000,
        ),
        now=yesterday,
    )
    db.finish_ai_allowance_turn(old_turn, "completed", now=yesterday)
    assert client.get("/auth/me", headers=coach_headers).json()["coach_ai_allowance"]["requests_used"] == 0
    old_active = "coach-turn-active-before-utc-reset"
    db.reserve_ai_allowance_turn(
        AllowanceReservation(
            account_id=coach_id,
            capability="coach",
            purpose="coach_assistant",
            turn_id=old_active,
            request_limit=1,
            resource_limit=1000,
        ),
        now=yesterday.replace(hour=23, minute=59),
    )
    new_day = db.reserve_ai_allowance_turn(
        AllowanceReservation(
            account_id=coach_id,
            capability="coach",
            purpose="coach_assistant",
            turn_id="coach-turn-after-utc-reset",
            request_limit=1,
            resource_limit=1000,
        ),
        now=now,
    )
    assert new_day["refusal"] is None


def test_interrupted_coach_answer_releases_the_reserved_request(api, monkeypatch):
    client, db = api
    _enable_synthetic_coach_allowance(monkeypatch, requests=1, tokens=1000)
    _assigned_player(client, db)
    account_id = _account_id(db, "coach")
    from fastapi import BackgroundTasks
    from svc.routers import coach_ai as coach_ai_router

    scope = InferenceScope(
        account_id=account_id,
        role="coach",
        purpose="coach_assistant",
        admit=False,
        store=db,
    )
    class DisconnectedRequest:
        async def is_disconnected(self):
            return True

    stream = coach_ai_router._CoachAssistantStream(
        DisconnectedRequest(), BackgroundTasks(), [], scope
    )
    from service.ai_allowance import admit_coach_turn

    stream.turn.allowance_reserved = admit_coach_turn(
        db, account_id, stream.turn.turn_id, scope.purpose
    )
    db.record_model_usage(
        account_id=account_id,
        role="coach",
        model="deepseek-ai/DeepSeek-V4-Flash",
        input_tokens=100,
        output_tokens=50,
        cost_usd=0.000015,
        estimated=False,
        purpose="coach_assistant",
        created_at=datetime.now(UTC).isoformat(),
    )
    stream.turn.mark_answer_completed("Complete answer already produced.")
    stream.events.put(("done", {"answer": "Complete answer."}))
    stream.worker_done.set()

    async def collect_frames():
        return [frame async for frame in coach_ai_router._event_stream(stream)]

    frames = asyncio.run(collect_frames())

    state = db.ai_allowance_usage(account_id, "coach")
    assert frames == []
    assert state["requests_used"] == 0
    assert state["resource_used"] == 150
    row = db.catalog_conn.execute(
        "SELECT outcome FROM ai_allowance_turns WHERE turn_id = ?",
        (stream.turn.turn_id,),
    ).fetchone()
    assert row[0] == "interrupted"


@pytest.mark.parametrize(
    ("tokens_used", "expected_status", "estimated"),
    [(79, "available", True), (80, "warning", False), (100, "resource_cutoff", False)],
)
def test_coach_warning_threshold_counts_actual_and_estimated_usage(
    api, monkeypatch, tokens_used, expected_status, estimated
):
    client, db = api
    _enable_synthetic_coach_allowance(monkeypatch, requests=3, tokens=100)
    coach_headers, _player_headers, _assignment_id = _assigned_player(client, db)
    account_id = _account_id(db, "coach")
    db.record_model_usage(
        account_id=account_id,
        role="coach",
        model="deepseek-ai/DeepSeek-V4-Flash",
        input_tokens=tokens_used,
        output_tokens=0,
        cost_usd=0.0,
        estimated=estimated,
        purpose="coach_assistant",
        created_at=datetime.now(UTC).isoformat(),
    )

    allowance = client.get("/auth/me", headers=coach_headers).json()["coach_ai_allowance"]
    assert allowance["status"] == expected_status
    assert allowance["requests_remaining"] == 3
    assert allowance["resource_used"] == tokens_used


def test_lifter_resource_cutoff_does_not_block_coach_allowance(api, monkeypatch):
    client, db = api
    _enable_synthetic_coach_allowance(monkeypatch, requests=2, tokens=100)
    _enable_synthetic_lifter_allowance(monkeypatch, requests=2, tokens=100)
    coach_headers, _player_headers, assignment_id = _assigned_player(client, db)
    account_id = _account_id(db, "coach")
    db.record_model_usage(
        account_id=account_id,
        role="player",
        model="Qwen/Qwen3.5-9B",
        input_tokens=80,
        output_tokens=20,
        cost_usd=0.0,
        estimated=True,
        purpose="chat",
        created_at=datetime.now(UTC).isoformat(),
    )
    monkeypatch.setattr("service.coach_ai.coach_ai_enabled", lambda: True)
    provider = _fake_model()
    monkeypatch.setattr(
        "utils.model_downloader.get_coach_llm", lambda *args, **kwargs: provider
    )

    response = _post_coach_assistant(client, coach_headers, assignment_id)

    assert response.status_code == 200, response.text
    allowances = client.get("/auth/me", headers=coach_headers).json()
    assert allowances["lifter_ai_allowance"]["status"] == "resource_cutoff"
    assert allowances["lifter_ai_allowance"]["resource_used"] == 100
    assert allowances["coach_ai_allowance"]["requests_used"] == 1
    assert allowances["coach_ai_allowance"]["resource_used"] == 150


def test_exhausting_one_capability_request_pool_does_not_block_the_other(
    api, monkeypatch
):
    client, db = api
    _enable_synthetic_coach_allowance(monkeypatch, requests=1, tokens=1000)
    _enable_synthetic_lifter_allowance(monkeypatch, requests=1, tokens=1000)
    coach_headers, _player_headers, assignment_id = _assigned_player(client, db)
    coach_id = _account_id(db, "coach")
    old_lifter_turn = "lifter-pool-filled-before-coach-request"
    db.reserve_ai_allowance_turn(
        AllowanceReservation(
            account_id=coach_id,
            capability="lifter",
            purpose="chat",
            turn_id=old_lifter_turn,
            request_limit=1,
            resource_limit=1000,
        )
    )
    db.finish_ai_allowance_turn(old_lifter_turn, "completed")
    monkeypatch.setattr("service.coach_ai.coach_ai_enabled", lambda: True)
    coach_model = _fake_model()
    monkeypatch.setattr(
        "utils.model_downloader.get_coach_llm",
        lambda *args, **kwargs: coach_model,
    )
    coach_answer = _post_coach_assistant(client, coach_headers, assignment_id)
    assert coach_answer.status_code == 200, coach_answer.text

    other_headers = _make_coach(client, db, "other-coach")
    _other_player_headers, other_assignment_id = _assign_player(
        client, other_headers, "other-player"
    )
    assert client.put(
        "/profile",
        headers=other_headers,
        json={"weekly_frequency": 4, "current_goal": "Hypertrophy"},
    ).status_code == 200
    second_coach_answer = _post_coach_assistant(
        client, other_headers, other_assignment_id
    )
    assert second_coach_answer.status_code == 200, second_coach_answer.text
    exhausted_coach = _post_coach_assistant(client, other_headers, other_assignment_id)
    assert exhausted_coach.status_code == 429
    assert exhausted_coach.json()["message_code"] == "ai_allowance.requests_exhausted.v1"

    monkeypatch.setattr(assistant_graph, "llm", _fake_model())
    lifter_answer = _post_chat(
        client, other_headers["Authorization"].removeprefix("Bearer ")
    )
    assert lifter_answer.status_code == 200, lifter_answer.text


def test_lifter_truncation_is_not_a_completed_answer_but_remains_metered(api, monkeypatch):
    client, db = api
    _enable_synthetic_lifter_allowance(monkeypatch, requests=2, tokens=1000)
    monkeypatch.setenv("MODEL_DAILY_TOKEN_LIMIT", "200000")
    token = _register(client, "truncated-allowance")
    account_id = _account_id(db, "truncated-allowance")
    monkeypatch.setattr(
        assistant_graph,
        "llm",
        _fake_model(finish_reason="length"),
    )

    response = _post_chat(client, token)
    assert response.status_code == 200, response.text
    done = next(
        json.loads(line.removeprefix("data: "))
        for line in response.text.splitlines()
        if line.startswith("data: ") and '"done"' in line
    )
    assert done["outcome"] == "truncated"
    assert done["response_content"].startswith("Keep the elbows tucked.")
    state = client.get("/auth/me", headers=_authed(token)).json()["lifter_ai_allowance"]
    assert state["requests_used"] == 0
    assert state["requests_remaining"] == 2
    assert state["resource_used"] == 150
    rows = [row for row in _usage_rows(db, account_id) if row["requests"] > 0]
    assert rows and rows[0]["output_tokens"] > 0 and rows[0]["estimated_calls"] == 0
    assert rows[0]["cost_usd"] > 0
    history = client.get("/chat/history", headers=_authed(token)).json()
    assert [message["role"] for message in history] == ["user", "assistant"]
    assert history[-1]["content"] == done["response_content"]


def test_lifter_turn_uses_free_semantics_when_plan_lookup_is_missing(api, monkeypatch):
    from service import plans

    client, _db = api
    _enable_synthetic_lifter_allowance(monkeypatch, requests=2, tokens=1000)
    monkeypatch.setenv("MODEL_DAILY_TOKEN_LIMIT", "200000")
    token = _register(client, "missing-lifter-plan")

    monkeypatch.setattr(
        plans,
        "plans_for_account",
        lambda _db, _account: {"lifter": None, "coach": None},
    )
    monkeypatch.setattr(assistant_graph, "llm", _fake_model())

    response = _post_chat(client, token)

    assert response.status_code == 200, response.text
    done = next(
        json.loads(line.removeprefix("data: "))
        for line in response.text.splitlines()
        if line.startswith("data: ") and '"done"' in line
    )
    assert done["outcome"] == "completed"
    assert done["lifter_allowance"]["request_limit"] == 2


def test_active_program_generation_is_metered_without_lifter_request_admission(
    api, monkeypatch
):
    from service import programs as programs_service
    from utils.model_metering import record_usage

    client, db = api
    monkeypatch.setenv("AI_LAUNCH_ALLOWANCES_ENABLED", "false")
    monkeypatch.setenv("MODEL_DAILY_TOKEN_LIMIT", "1")
    token = _register(client, "program-generation-outside-allowance")
    account_id = _account_id(db, "program-generation-outside-allowance")
    db.record_model_usage(
        account_id, "player", "test-model", 1, 0, 0.0, False,
        purpose="prior_player_use", created_at=datetime.now(UTC).isoformat(),
    )
    with db.open_ledger("program-generation-outside-allowance") as ledger:
        ledger.upsert_player_profile({"current_goal": "Strength"})

    def synthesize(*_args, ledger, **_kwargs):
        record_usage("test-model", 40, 10, False)
        program = _simple_program()
        ledger.save_training_program(program.model_dump())
        return program, "Synthetic program generation."

    monkeypatch.setattr(programs_service, "generate_program_pipeline", synthesize)

    response = client.get("/programs/active", headers=_authed(token))

    assert response.status_code == 200, response.text
    allowance = db.ai_allowance_usage(account_id, "lifter")
    assert allowance["requests_used"] == 0
    assert allowance["resource_used"] == 51
    purpose = db.catalog_conn.execute(
        "SELECT purpose FROM model_usage WHERE account_id = ? AND purpose = ?",
        (account_id, "program_active"),
    ).fetchone()[0]
    assert purpose == "program_active"


def test_stale_allowance_reservation_is_released_after_bounded_window(api):
    client, db = api
    _register(client, "stale-reservation")
    account_id = _account_id(db, "stale-reservation")
    now = datetime.now(UTC)
    old_turn = "stale-in-progress"
    new_turn = "replacement-in-progress"
    db.reserve_ai_allowance_turn(
        AllowanceReservation(
            account_id=account_id,
            capability="lifter",
            purpose="chat",
            turn_id=old_turn,
            request_limit=1,
            resource_limit=1000,
        ),
        now=now - timedelta(minutes=11),
    )

    result = db.reserve_ai_allowance_turn(
        AllowanceReservation(
            account_id=account_id,
            capability="lifter",
            purpose="chat",
            turn_id=new_turn,
            request_limit=1,
            resource_limit=1000,
        ),
        now=now,
    )

    assert result["refusal"] is None
    outcomes = dict(
        db.catalog_conn.execute(
            "SELECT turn_id, outcome FROM ai_allowance_turns WHERE account_id = ?",
            (account_id,),
        ).fetchall()
    )
    assert outcomes[old_turn] == "interrupted"
    assert outcomes[new_turn] == "in_progress"


def test_lifter_previous_utc_day_reservation_does_not_block_current_day(api):
    _client, db = api
    _register(_client, "lifter-prior-day-active-turn")
    account_id = _account_id(db, "lifter-prior-day-active-turn")
    now = datetime(2026, 10, 18, 0, 5, tzinfo=UTC)
    previous_day = datetime(2026, 10, 17, 23, 59, tzinfo=UTC)
    db.reserve_ai_allowance_turn(
        AllowanceReservation(
            account_id=account_id,
            capability="lifter",
            purpose="chat",
            turn_id="lifter-active-before-utc-reset",
            request_limit=1,
            resource_limit=1000,
        ),
        now=previous_day,
    )

    current_day = db.reserve_ai_allowance_turn(
        AllowanceReservation(
            account_id=account_id,
            capability="lifter",
            purpose="chat",
            turn_id="lifter-active-after-utc-reset",
            request_limit=1,
            resource_limit=1000,
        ),
        now=now,
    )

    assert current_day["refusal"] is None
    old_outcome = db.catalog_conn.execute(
        "SELECT outcome FROM ai_allowance_turns"
        " WHERE turn_id = 'lifter-active-before-utc-reset'"
    ).fetchone()[0]
    assert old_outcome == "in_progress"


def test_allowance_index_covers_updated_at_queries(api):
    _client, db = api
    db.ensure_account_schema()

    columns = [
        row[2]
        for row in db.catalog_conn.execute(
            "PRAGMA index_info(idx_ai_allowance_turns_account_day)"
        ).fetchall()
    ]

    assert columns == ["account_id", "capability", "updated_at", "outcome"]


def test_launch_coach_resource_window_excludes_lifter_usage_but_trial_stays_shared(
    api, monkeypatch
):
    client, db = api
    _register(client, "coach-window-isolation")
    account_id = _account_id(db, "coach-window-isolation")
    now = datetime.now(UTC).isoformat()
    monkeypatch.setenv("MODEL_RATE_LIMIT_REQUESTS", "0")
    monkeypatch.setenv("MODEL_DAILY_TOKEN_LIMIT", "100")
    monkeypatch.setenv("AI_LAUNCH_ALLOWANCES_ENABLED", "true")
    db.record_model_usage(
        account_id, "player", "test-model", 150, 0, 0.0, False,
        purpose="chat", created_at=now,
    )
    db.record_model_usage(
        account_id, "coach", "test-model", 50, 0, 0.0, False,
        purpose="coach_assistant", created_at=now,
    )
    context = ModelAdmissionContext(role="coach", client=UNKNOWN_CLIENT)

    admit_model_request(account_id, guard=False, db=db, context=context)
    assert db.sum_model_tokens_for_account_role(
        account_id, "coach", now[:10] + "T00:00:00+00:00"
    ) == 50

    db.record_model_usage(
        account_id, "coach", "test-model", 50, 0, 0.0, False,
        purpose="coach_assistant", created_at=now,
    )
    with pytest.raises(ModelLimitExceeded):
        admit_model_request(account_id, guard=False, db=db, context=context)

    monkeypatch.setenv("AI_LAUNCH_ALLOWANCES_ENABLED", "false")
    reset_model_limits()
    with pytest.raises(ModelLimitExceeded):
        admit_model_request(account_id, guard=False, db=db, context=context)


@pytest.mark.parametrize(
    ("failure", "outcome"),
    [(RuntimeError("provider failed"), "failed"), (InterruptedError("stream stopped"), "interrupted")],
)
def test_lifter_provider_failure_and_interruption_release_the_request_slot(
    api, monkeypatch, failure, outcome
):
    client, db = api
    _enable_synthetic_lifter_allowance(monkeypatch, requests=2, tokens=1000)
    monkeypatch.setenv("MODEL_DAILY_TOKEN_LIMIT", "200000")
    token = _register(client, f"{outcome}-allowance")
    account_id = _account_id(db, f"{outcome}-allowance")
    fake = _fake_model()

    def failed_turn(_state, **_kwargs):
        fake.invoke("metered before failure")
        raise failure
        yield "unreachable"

    monkeypatch.setattr("svc.routers.chat.stream_assistant_turn", failed_turn)
    response = _post_chat(client, token)
    assert response.status_code == 200
    state = client.get("/auth/me", headers=_authed(token)).json()["lifter_ai_allowance"]
    assert state["requests_used"] == 0
    assert state["requests_remaining"] == 2
    assert state["resource_used"] == 150
    assert _usage_rows(db, account_id)[0]["estimated_calls"] == 0


def test_player_first_token_deadline_failure_returns_error_without_completed_debit(
    api, monkeypatch, recording_analytics
):
    client, db = api
    _enable_synthetic_lifter_allowance(monkeypatch, requests=2, tokens=1000)
    monkeypatch.setenv("MODEL_DAILY_TOKEN_LIMIT", "200000")
    monkeypatch.setenv("LLM_FIRST_TOKEN_TIMEOUT", "0.01")
    monkeypatch.setenv("LLM_FIRST_TOKEN_MAX_ATTEMPTS", "2")
    token = _register(client, "first-token-timeout-player")
    account_id = _account_id(db, "first-token-timeout-player")

    class StalledPlayerModel:
        calls = 0

        def bind_tools(self, _tools, **_kwargs):
            return self

        async def astream(self, _messages, **_kwargs):
            self.calls += 1
            await asyncio.Event().wait()
            yield "unreachable"

    model = StalledPlayerModel()
    monkeypatch.setattr(assistant_graph, "llm", model)

    with client.stream(
        "POST", "/chat/messages", headers=_authed(token), json={"content": CHAT_MESSAGE}
    ) as response:
        raw = response.read().decode()

    assert response.status_code == 200
    assert model.calls == 2
    assert "event: error" in raw
    assert '"message_code": "chat.failed.v1"' in raw
    history = client.get("/chat/history", headers=_authed(token)).json()
    assert [message["role"] for message in history] == ["user"]
    allowance = client.get("/auth/me", headers=_authed(token)).json()["lifter_ai_allowance"]
    assert allowance["requests_used"] == 0
    assert allowance["requests_remaining"] == 2
    outcomes = db.catalog_conn.execute(
        "SELECT outcome FROM ai_allowance_turns WHERE account_id = ?",
        (account_id,),
    ).fetchall()
    assert [row[0] for row in outcomes] == ["failed"]
    completed = next(
        event
        for event in recording_analytics.events
        if event["event"] == "ai_request_completed"
    )
    assert completed["properties"]["outcome"] == "error"


def test_player_successful_first_token_retry_is_metered_and_debits_one_request(
    api, monkeypatch, recording_analytics
):
    client, db = api
    _enable_synthetic_lifter_allowance(monkeypatch, requests=2, tokens=1000)
    monkeypatch.setenv("MODEL_DAILY_TOKEN_LIMIT", "200000")
    monkeypatch.setenv("LLM_FIRST_TOKEN_TIMEOUT", "0.01")
    monkeypatch.setenv("LLM_FIRST_TOKEN_MAX_ATTEMPTS", "2")
    token = _register(client, "first-token-retry-player")
    account_id = _account_id(db, "first-token-retry-player")
    stream_attempts = {"count": 0}

    class RetryOncePlayerModel(ScriptedChatModel):
        async def astream(self, messages, **kwargs):
            stream_attempts["count"] += 1
            if stream_attempts["count"] == 1:
                await asyncio.Event().wait()
                yield AIMessageChunk(content="unreachable")
            async for chunk in super().astream(messages, **kwargs):
                yield chunk

    model_id = "Qwen/Qwen3.5-9B"
    model = RetryOncePlayerModel(
        ["Keep the elbows tucked."],
        model_name=model_id,
        usage_metadata={
            "input_tokens": 120,
            "output_tokens": 30,
            "total_tokens": 150,
        },
        finish_reason="stop",
        callbacks=[MeteringCallback(model_id)],
    )
    monkeypatch.setattr(assistant_graph, "llm", model)

    response = _post_chat(client, token)

    assert response.status_code == 200, response.text
    assert stream_attempts["count"] == 2
    rows = _usage_rows(db, account_id)
    assert len(rows) == 1
    assert rows[0]["requests"] == 1
    assert rows[0]["input_tokens"] == 120 and rows[0]["output_tokens"] == 30
    allowance = client.get("/auth/me", headers=_authed(token)).json()["lifter_ai_allowance"]
    assert allowance["requests_used"] == 1
    assert allowance["requests_remaining"] == 1
    completed = next(
        event
        for event in recording_analytics.events
        if event["event"] == "ai_request_completed"
    )
    assert completed["properties"]["outcome"] == "ok"


def test_cancelled_deadline_attempt_meters_known_usage_and_omits_unknown_usage(
    api, monkeypatch
):
    client, db = api
    _enable_synthetic_lifter_allowance(monkeypatch, requests=2, tokens=1000)
    monkeypatch.setenv("MODEL_DAILY_TOKEN_LIMIT", "200000")
    monkeypatch.setenv("LLM_FIRST_TOKEN_TIMEOUT", "0.01")
    monkeypatch.setenv("LLM_FIRST_TOKEN_MAX_ATTEMPTS", "3")
    token = _register(client, "deadline-partial-usage-player")
    account_id = _account_id(db, "deadline-partial-usage-player")
    attempt_count = {"value": 0}

    class DeadlineUsageModel(ScriptedChatModel):
        async def astream(self, messages, **kwargs):
            attempt_count["value"] += 1
            if attempt_count["value"] == 1:
                yield AIMessageChunk(
                    content="",
                    usage_metadata={
                        "input_tokens": 45,
                        "output_tokens": 7,
                        "total_tokens": 52,
                    },
                )
                await asyncio.Event().wait()
            elif attempt_count["value"] == 2:
                await asyncio.Event().wait()
            else:
                async for chunk in super().astream(messages, **kwargs):
                    yield chunk

    model_id = "Qwen/Qwen3.5-9B"
    model = DeadlineUsageModel(
        ["Keep the elbows tucked."],
        model_name=model_id,
        usage_metadata={
            "input_tokens": 120,
            "output_tokens": 30,
            "total_tokens": 150,
        },
        finish_reason="stop",
        callbacks=[MeteringCallback(model_id)],
    )
    monkeypatch.setattr(assistant_graph, "llm", model)

    response = _post_chat(client, token)

    assert response.status_code == 200, response.text
    assert attempt_count["value"] == 3
    rows = _usage_rows(db, account_id)
    assert len(rows) == 1
    # The known cancelled call and completed call are persisted; the second
    # cancelled attempt had no usage metadata and contributes no zero row.
    assert rows[0]["requests"] == 2
    assert rows[0]["input_tokens"] == 165
    assert rows[0]["output_tokens"] == 37
    allowance = client.get("/auth/me", headers=_authed(token)).json()["lifter_ai_allowance"]
    assert allowance["requests_used"] == 1
    assert allowance["requests_remaining"] == 1


def test_lifter_resource_cutoff_is_pre_stream_and_ignores_coach_usage(api, monkeypatch):
    client, db = api
    _enable_synthetic_lifter_allowance(monkeypatch, requests=3, tokens=100)
    monkeypatch.setenv("MODEL_DAILY_TOKEN_LIMIT", "200000")
    token = _register(client, "resource-isolation")
    account_id = _account_id(db, "resource-isolation")
    now = datetime.now(UTC).isoformat()
    db.record_model_usage(
        account_id=account_id,
        role="coach",
        model="deepseek-ai/DeepSeek-V4-Flash",
        input_tokens=500,
        output_tokens=500,
        cost_usd=0.0,
        estimated=False,
        purpose="coach_assistant",
        created_at=now,
    )
    calls: list[str] = []

    def fake_turn(state, **_kwargs):
        calls.append("stream")
        state["response_content"] = "Completed."
        yield "Completed."

    monkeypatch.setattr("svc.routers.chat.stream_assistant_turn", fake_turn)
    accepted = _post_chat(client, token)
    assert accepted.status_code == 200, accepted.text
    assert calls == ["stream"]

    cutoff = _register(client, "resource-cutoff")
    cutoff_id = _account_id(db, "resource-cutoff")
    db.record_model_usage(
        account_id=cutoff_id,
        role="player",
        model="deepseek-ai/DeepSeek-V4-Flash",
        input_tokens=70,
        output_tokens=30,
        cost_usd=0.0,
        estimated=False,
        purpose="chat",
        created_at=now,
    )
    calls.clear()
    refused = _post_chat(client, cutoff)
    assert refused.status_code == 429
    payload = refused.json()
    assert payload["message_code"] == "ai_allowance.resource_cutoff.v1"
    assert payload["message_params"]["remaining_requests"] == 3
    assert payload["message_params"]["reset_at"].endswith("T00:00:00+00:00")
    assert payload["message_fallback"] == payload["detail"]
    assert calls == []


def test_lifter_completed_request_reservation_is_atomic_and_resets_at_utc_day(api, monkeypatch):
    client, db = api
    _enable_synthetic_lifter_allowance(monkeypatch, requests=1, tokens=1000)
    monkeypatch.setenv("MODEL_RATE_LIMIT_REQUESTS", "0")
    monkeypatch.setenv("MODEL_DAILY_TOKEN_LIMIT", "200000")
    token = _register(client, "concurrent-allowance")
    second_token = client.post(
        "/auth/login",
        json={"trainee_id": "concurrent-allowance", "password": "correct-horse-1"},
    ).json()["access_token"]
    started = threading.Event()
    release = threading.Event()
    stream_calls: list[str] = []

    def slow_turn(state, **_kwargs):
        stream_calls.append("stream")
        started.set()
        assert release.wait(timeout=5)
        state["response_content"] = "One answer."
        yield "One answer."

    monkeypatch.setattr("svc.routers.chat.stream_assistant_turn", slow_turn)
    first_result: list[Any] = []

    def first_request():
        first_result.append(_post_chat(client, token))

    worker = threading.Thread(target=first_request)
    worker.start()
    assert started.wait(timeout=5)
    concurrent = _post_chat(client, second_token)
    assert concurrent.status_code == 429
    assert concurrent.json()["message_code"] == "ai_allowance.request_in_progress.v1"
    release.set()
    worker.join(timeout=5)
    assert first_result and first_result[0].status_code == 200
    exhausted = _post_chat(client, second_token)
    assert exhausted.status_code == 429
    assert exhausted.json()["message_code"] == "ai_allowance.requests_exhausted.v1"
    assert stream_calls == ["stream"]

    current = client.get("/auth/me", headers=_authed(second_token)).json()["lifter_ai_allowance"]
    assert current["requests_used"] == 1
    assert current["requests_remaining"] == 0

    reset_token = _register(client, "reset-allowance")
    reset_account_id = _account_id(db, "reset-allowance")
    yesterday = datetime.now(UTC) - timedelta(days=1)
    old_turn = "yesterday-completed-turn"
    db.reserve_ai_allowance_turn(
        AllowanceReservation(
            account_id=reset_account_id,
            capability="lifter",
            purpose="chat",
            turn_id=old_turn,
            request_limit=1,
            resource_limit=1000,
        ),
        now=yesterday,
    )
    db.finish_ai_allowance_turn(old_turn, "completed", now=yesterday)
    db.record_model_usage(
        account_id=reset_account_id,
        role="player",
        model="deepseek-ai/DeepSeek-V4-Flash",
        input_tokens=800,
        output_tokens=100,
        cost_usd=0.0,
        estimated=False,
        purpose="chat",
        created_at=yesterday.isoformat(),
    )
    reset = client.get("/auth/me", headers=_authed(reset_token)).json()["lifter_ai_allowance"]
    assert reset["requests_used"] == 0
    assert reset["requests_remaining"] == 1
    assert reset["resource_used"] == 0


def test_lifter_warning_threshold_uses_real_usage_and_exempts_checkpoint(api, monkeypatch):
    client, db = api
    _enable_synthetic_lifter_allowance(monkeypatch, requests=3, tokens=100)
    monkeypatch.setenv("MODEL_DAILY_TOKEN_LIMIT", "200000")
    now = datetime.now(UTC).isoformat()
    for username, used, expected in (
        ("resource-79", 79, "available"),
        ("resource-80", 80, "warning"),
        ("resource-81", 81, "warning"),
        ("resource-100", 100, "resource_cutoff"),
    ):
        token = _register(client, username)
        account_id = _account_id(db, username)
        db.record_model_usage(
            account_id=account_id,
            role="player",
            model="deepseek-ai/DeepSeek-V4-Flash",
            input_tokens=used,
            output_tokens=0,
            cost_usd=0.0,
            estimated=False,
            purpose="chat",
            created_at=now,
        )
        state = client.get("/auth/me", headers=_authed(token)).json()["lifter_ai_allowance"]
        assert state["status"] == expected
        assert state["requests_remaining"] == 3

    checkpoint_token = _register(client, "checkpoint-resource")
    checkpoint_id = _account_id(db, "checkpoint-resource")
    db.record_model_usage(
        account_id=checkpoint_id,
        role="player",
        model="deepseek-ai/DeepSeek-V4-Flash",
        input_tokens=1000,
        output_tokens=0,
        cost_usd=0.0,
        estimated=False,
        purpose="checkpoint_review",
        created_at=now,
    )
    checkpoint_state = client.get(
        "/auth/me", headers=_authed(checkpoint_token)
    ).json()["lifter_ai_allowance"]
    assert checkpoint_state["resource_used"] == 0
    assert checkpoint_state["status"] == "available"


def test_resolve_split_meters_only_model_path_through_injected_inference(api, monkeypatch):
    _client, db = api
    _assigned_player(_client, db)
    account_id = _account_id(db, "coach")
    fake = _fake_model("deepseek-ai/DeepSeek-V4-Flash")
    fake.reset([get_default_split(3)])
    monkeypatch.setattr(program_rules, "program_llm", fake)

    scope = InferenceScope(
        account_id=account_id,
        role="coach",
        purpose="coach_generate_draft",
        store=db,
    )

    def injected_inference(function, *args, **kwargs):
        return run_inference_sync(function, *args, scope=scope, **kwargs)

    custom = resolve_split(
        3,
        preference="custom glute emphasis across the week",
        inference_call=injected_inference,
    )
    assert len(custom.days) == 3
    rows = _usage_rows(db, account_id)
    assert len(rows) == 1
    assert rows[0]["role"] == "coach"
    assert rows[0]["requests"] == 1
    assert rows[0]["input_tokens"] == 120
    with db.catalog_locked() as catalog:
        purposes = catalog.execute(
            "SELECT purpose FROM model_usage WHERE account_id = ?",
            (account_id,),
        ).fetchall()
    assert [row[0] for row in purposes] == ["coach_generate_draft"]

    deterministic = resolve_split(3, preference="ppl", inference_call=injected_inference)
    assert len(deterministic.days) == 3
    assert _usage_rows(db, account_id)[0]["requests"] == 1
    assert len(fake.calls) == 1
    assert fake.calls[0]["mode"] == "structured"


def test_program_generation_emits_metered_ai_event(api, monkeypatch, recording_analytics):
    from agent.ProgramState import GeneratedProgramSchema, ProgramDaySchema, ProgramExerciseSchema

    client, db = api
    token = _register(client, "player1")
    account_id = _account_id(db, "player1")
    fake = _fake_model("Qwen/Qwen3.5-9B")
    program = GeneratedProgramSchema(
        program_name="Stub",
        split_type="Full Body",
        weekly_frequency=1,
        days=[
            ProgramDaySchema(
                day_name="Full A",
                day_order=1,
                exercises=[
                    ProgramExerciseSchema(
                        exercise_id="sq", exercise_name="Squat", target_reps_min=5, target_reps_max=8
                    ),
                    ProgramExerciseSchema(
                        exercise_id="bp", exercise_name="Bench Press", target_reps_min=5, target_reps_max=8
                    ),
                    ProgramExerciseSchema(
                        exercise_id="row", exercise_name="Row", target_reps_min=8, target_reps_max=12
                    ),
                ],
            )
        ],
    )

    def generate_program(*, ledger, **_kwargs):
        fake.invoke("program generation")
        ledger.save_training_program(program.model_dump())
        return program, ""

    monkeypatch.setattr("service.programs.generate_program_pipeline", generate_program)
    response = client.post("/programs/generate", headers=_authed(token), json={})
    assert response.status_code == 200, response.text
    _assert_ai_usage_event(recording_analytics, db, account_id, "program_generate", 1)


def test_program_generation_provider_error_emits_after_error_response(api, monkeypatch, recording_analytics):
    from utils.model_metering import record_usage

    client, db = api
    token = _register(client, "player1")
    account_id = _account_id(db, "player1")

    def fail_generation(*_args, **_kwargs):
        record_usage("deepseek-ai/DeepSeek-V4-Flash", 27, 9, False)
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr("service.programs.generate_program_pipeline", fail_generation)
    with TestClient(client.app, raise_server_exceptions=False) as error_client:
        response = error_client.post("/programs/generate", headers=_authed(token), json={})
    assert response.status_code == 502, response.text
    _assert_ai_usage_event(recording_analytics, db, account_id, "program_generate", 1)
    event = next(item for item in recording_analytics.events if item["event"] == "ai_request_completed")
    assert event["properties"]["outcome"] == "error"


def test_program_generation_limit_refusal_emits_limit_without_completion(api, monkeypatch, recording_analytics):
    from service.model_limits import reset_model_limits
    from utils.model_metering import record_usage

    client, db = api
    token = _register(client, "player1")
    program = _simple_program()

    def generate(*_args, ledger, **_kwargs):
        record_usage("deepseek-ai/DeepSeek-V4-Flash", 27, 9, False)
        ledger.save_training_program(program.model_dump())
        return program, ""

    monkeypatch.setattr("service.programs.generate_program_pipeline", generate)
    monkeypatch.setenv("MODEL_RATE_LIMIT_REQUESTS", "1")
    reset_model_limits()
    try:
        first = client.post("/programs/generate", headers=_authed(token), json={})
        refused = client.post("/programs/generate", headers=_authed(token), json={})
    finally:
        reset_model_limits()

    assert first.status_code == 200, first.text
    assert refused.status_code == 429, refused.text
    completed = [event for event in recording_analytics.events if event["event"] == "ai_request_completed"]
    limited = [event for event in recording_analytics.events if event["event"] == "ai_request_limited"]
    assert len(completed) == 1
    assert len(limited) == 1
    assert limited[0]["properties"]["limit"] == "requests_per_minute"


def test_coach_generate_draft_makes_no_model_call(api, monkeypatch, recording_analytics):
    """Coach generation picks a Split id (#413), so it is deterministic and unmetered."""
    from agent.ProgramState import GeneratedProgramSchema, ProgramDaySchema, ProgramExerciseSchema

    client, db = api
    coach_headers, _player_headers, assignment_id = _assigned_player(client, db)
    exercises = [
        ProgramExerciseSchema(exercise_id=item, exercise_name=item, target_reps_min=5, target_reps_max=8)
        for item in ("sq", "bp", "row")
    ]
    program = GeneratedProgramSchema(
        program_name="Stub",
        split_type="Full Body",
        weekly_frequency=1,
        days=[ProgramDaySchema(day_name="Full A", day_order=1, exercises=exercises)],
    )
    monkeypatch.setattr(
        coach_programs_service, "generate_program_draft_pipeline", lambda request, *, ledger: (program, "")
    )

    for body in ({}, {"split_id": "auto"}):
        response = client.post(
            f"/coach/assignments/{assignment_id}/program-draft/generate",
            headers=coach_headers,
            json=body,
            params={"replace": "true"},
        )
        assert response.status_code == 200, response.text

    assert _usage_rows(db, _account_id(db, "coach")) == []
    assert not [event for event in recording_analytics.events if event["event"] == "ai_request_completed"]


def test_profile_rebuild_emits_its_metered_turn_after_api_write(api, monkeypatch, recording_analytics):
    from utils.model_metering import record_usage

    client, db = api
    token = _register(client, "player1")
    account_id = _account_id(db, "player1")
    program = _simple_program()
    with db.open_ledger("player1") as ledger:
        ledger.upsert_player_profile(
            {"weekly_frequency": 2, "equipment_access": "Commercial gym", "rep_preference": "balanced"}
        )
        ledger.save_training_program(program.model_dump())

    def rebuild(_request, *, ledger, **_kwargs):
        record_usage("deepseek-ai/DeepSeek-V4-Flash", 31, 11, False)
        return program, ""

    monkeypatch.setattr("service.profile.generate_program_draft_pipeline", rebuild)
    response = client.put("/profile", headers=_authed(token), json={"weekly_frequency": 3})
    assert response.status_code == 200, response.text
    _assert_ai_usage_event(recording_analytics, db, account_id, "profile_rebuild", 1)


def test_rolled_back_profile_rebuild_keeps_metering_and_emits_completion(api, monkeypatch, recording_analytics):
    from utils.model_metering import record_usage

    client, db = api
    token = _register(client, "player1")
    account_id = _account_id(db, "player1")
    program = _simple_program()
    with db.open_ledger("player1") as ledger:
        ledger.upsert_player_profile(
            {"weekly_frequency": 2, "equipment_access": "Commercial gym", "rep_preference": "balanced"}
        )
        ledger.save_training_program(program.model_dump())
        prior_program = ledger.get_active_program()

    def rebuild(_request, **_kwargs):
        record_usage("deepseek-ai/DeepSeek-V4-Flash", 31, 11, False)
        return program.model_copy(update={"program_name": "Uncommitted"}), ""

    monkeypatch.setattr("service.profile.generate_program_draft_pipeline", rebuild)
    from database.ledger.handle import TrainingLedger

    save_training_program = TrainingLedger.save_training_program

    def fail_after_program_write(self, *args, **kwargs):
        save_training_program(self, *args, **kwargs)
        raise RuntimeError("profile rebuild interrupted")

    monkeypatch.setattr(TrainingLedger, "save_training_program", fail_after_program_write)
    with TestClient(client.app, raise_server_exceptions=False) as error_client:
        response = error_client.put("/profile", headers=_authed(token), json={"weekly_frequency": 3})

    assert response.status_code == 502, response.text
    _assert_ai_usage_event(recording_analytics, db, account_id, "profile_rebuild", 1)
    event = next(item for item in recording_analytics.events if item["event"] == "ai_request_completed")
    assert event["properties"]["outcome"] == "error"
    with db.open_ledger("player1") as ledger:
        assert ledger.get_active_program().version == prior_program.version


def test_later_limit_refusal_keeps_completion_for_earlier_metered_call(api, monkeypatch, recording_analytics):
    from svc.llm import InferenceScope, inference_turn, run_inference_sync

    client, db = api
    _register(client, "player1")
    account_id = _account_id(db, "player1")
    scope = InferenceScope(account_id=account_id, role="player", purpose="chat", store=db)
    fake = _fake_model()
    monkeypatch.setenv("MODEL_DAILY_TOKEN_LIMIT", "100")
    reset_model_limits()
    try:
        with pytest.raises(ModelLimitExceeded):
            with inference_turn(scope):
                run_inference_sync(lambda: fake.invoke("first call"), scope=scope)
                run_inference_sync(lambda: fake.invoke("refused later call"), scope=scope)
    finally:
        reset_model_limits()

    rows = _usage_rows(db, account_id)
    assert len(rows) == 1
    completed = [event for event in recording_analytics.events if event["event"] == "ai_request_completed"]
    limited = [event for event in recording_analytics.events if event["event"] == "ai_request_limited"]
    assert len(completed) == 1
    assert completed[0]["properties"]["outcome"] == "error"
    assert completed[0]["properties"]["tokens"] == 150
    assert len(limited) == 1
    assert limited[0]["properties"]["limit"] == "daily_tokens"


def test_exception_mid_turn_keeps_earlier_call_rows_and_one_completion(api, recording_analytics):
    from svc.llm import InferenceScope, inference_turn, run_inference_sync

    client, db = api
    _register(client, "player1")
    account_id = _account_id(db, "player1")
    scope = InferenceScope(account_id=account_id, role="player", purpose="chat", store=db)
    fake = _fake_model()

    with pytest.raises(RuntimeError, match="simulated worker crash"):
        with inference_turn(scope):
            run_inference_sync(lambda: fake.invoke("first call"), scope=scope)
            run_inference_sync(lambda: fake.invoke("second call"), scope=scope)
            raise RuntimeError("simulated worker crash")

    rows = _usage_rows(db, account_id)
    assert len(rows) == 1
    assert rows[0]["requests"] == 2
    completed = [event for event in recording_analytics.events if event["event"] == "ai_request_completed"]
    assert len(completed) == 1
    assert completed[0]["properties"]["outcome"] == "error"


def test_coach_ai_analysis_emits_metered_turn_after_http_answer(api, monkeypatch, recording_analytics):
    client, db = api
    coach_headers, _player_headers, assignment_id = _assigned_player(client, db)
    coach_account_id = _account_id(db, "coach")
    monkeypatch.setattr("service.coach_ai.coach_ai_enabled", lambda: True)

    model_id = "deepseek-ai/DeepSeek-V4-Flash"
    model = ScriptedChatModel(
        ["Keep the same training load."],
        model_name=model_id,
        usage_metadata={"input_tokens": 29, "output_tokens": 9, "total_tokens": 38},
        callbacks=[MeteringCallback(model_id)],
    )
    monkeypatch.setattr("utils.model_downloader.get_coach_llm", lambda *args, **kwargs: model)
    response = client.post(
        f"/coach/assignments/{assignment_id}/assistant",
        headers=coach_headers,
        json={"question": "How has training changed?"},
    )
    assert response.status_code == 200, response.text
    # The answer streams over SSE (#396); the done frame carries the final answer.
    done = [
        json.loads(line[len("data: "):])
        for line in response.text.splitlines()
        if line.startswith("data: ") and '"done"' in line
    ]
    assert len(done) == 1
    done_frame = done[0]
    assert done_frame["done"] is True
    assert done_frame["answer"] == "Keep the same training load."
    feedback_context = done_frame["feedback_context"]
    assert feedback_context["reply_text"] == done_frame["answer"]
    assert feedback_context["route"] == "coach_assistant"
    _assert_ai_usage_event(recording_analytics, db, coach_account_id, "coach_assistant", 1)


def test_checkpoint_review_ai_emits_metered_turn_after_review_is_stored(api, monkeypatch, recording_analytics):
    import json as json_module

    from utils.model_metering import record_usage

    client, db = api
    token = _register(client, "player1")
    account_id = _account_id(db, "player1")
    now = datetime.now(UTC).isoformat()
    facts = {
        "workouts_in_period": 10,
        "weeks_met": 4,
        "weeks_counted": 5,
        "personal_records": 2,
        "regressed_exercises": 1,
        "volume_first_half": 4200.0,
        "volume_second_half": 4500.0,
    }
    rating = [
        {"part": "Consistency", "label": "Steady"},
        {"part": "Progression", "label": "Strong"},
        {"part": "Volume trend", "label": "Rising"},
    ]
    with db.open_ledger("player1") as ledger:
        ledger.log_workout_session(
            session_id="review-session",
            session_date="2026-09-01",
            split_name="Full body",
            started_at=now,
            completed_at=now,
        )
        ledger.conn.execute(
            "INSERT INTO checkpoint_reviews "
            "(checkpoint, session_id, period_start, period_end, facts_json, rating_json, created_at, opened_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, NULL)",
            (10, "review-session", "2026-08-01", "2026-09-01", json_module.dumps(facts), json_module.dumps(rating), now),
        )
        ledger.commit_ledger()

    monkeypatch.setattr("service.checkpoint_review_ai.checkpoint_review_ai_enabled", lambda: True)

    def invoke(_messages):
        record_usage("deepseek-ai/DeepSeek-V4-Flash", 37, 13, False)
        return "Consistency remained steady."

    monkeypatch.setattr("service.checkpoint_review_ai._invoke_player_model", invoke)
    response = client.get("/checkpoint-reviews/10", headers=_authed(token))
    assert response.status_code == 200, response.text
    assert response.json()["text"] == "Consistency remained steady."
    with db.open_ledger("player1") as ledger:
        assert ledger.get_checkpoint_review_row(10)["text"] == "Consistency remained steady."
    _assert_ai_usage_event(recording_analytics, db, account_id, "checkpoint_review", 1)


def test_coach_program_request_apply_emits_one_metered_turn(api, monkeypatch, recording_analytics):
    from utils.model_metering import record_usage

    client, db = api
    coach_headers, player_headers, assignment_id = _assigned_player(client, db)
    coach_account_id = _account_id(db, "coach")
    player_program = _simple_program()
    with db.open_ledger("player1") as ledger:
        ledger.save_training_program(
            player_program.model_dump(),
            published_by_coach_account_id=coach_account_id,
        )

    created = client.post(
        "/assignments/me/program-requests",
        headers=player_headers,
        json={"kind": "split_change", "desired_weekly_frequency": 3, "reason": "Change the split"},
    )
    assert created.status_code == 200, created.text

    def apply(*_args, ledger, **_kwargs):
        record_usage("deepseek-ai/DeepSeek-V4-Flash", 41, 15, False)
        ledger.save_training_program(player_program.model_copy(update={"weekly_frequency": 3}).model_dump(),
                                     published_by_coach_account_id=coach_account_id)
        return player_program, ""

    monkeypatch.setattr("service.program_requests.generate_program_pipeline", apply)
    applied = client.post(
        f"/coach/assignments/{assignment_id}/program-requests/{created.json()['request_id']}/apply",
        headers=coach_headers,
    )
    assert applied.status_code == 200, applied.text
    _assert_ai_usage_event(recording_analytics, db, coach_account_id, "coach_program_request", 1)


def test_cost_computed_from_pricing_json(api, monkeypatch):
    client, db = api
    _register(client, "player1")
    account_id = _account_id(db, "player1")
    monkeypatch.setenv("MODEL_PRICING_JSON", json.dumps({"test-model": {"input": 1.0, "output": 2.0}}))
    fake = _fake_model("test-model", input_tokens=1_000_000, output_tokens=500_000)

    run_inference_sync(lambda: fake.invoke("x"), scope=InferenceScope(account_id=account_id, role="player", purpose="pricing", store=db))

    rows = _usage_rows(db, account_id)
    assert rows[0]["model"] == "test-model"
    assert rows[0]["cost_usd"] == pytest.approx(2.0)
    assert db.catalog_conn.execute(
        "SELECT turn_id FROM model_usage WHERE account_id = ?", (account_id,)
    ).fetchone()[0] is None


def test_cached_input_tokens_are_persisted_and_use_cached_price(api):
    client, db = api
    _register(client, "cacheplayer")
    account_id = _account_id(db, "cacheplayer")
    model_id = "deepseek-ai/DeepSeek-V4-Flash"
    fake = _fake_model(
        model_id,
        input_tokens=1_000_000,
        output_tokens=0,
        cached_input_tokens=400_000,
    )

    run_inference_sync(
        lambda: fake.invoke("cached prompt"),
        scope=InferenceScope(account_id=account_id, role="player", purpose="cache", store=db),
    )

    rows = _usage_rows(db, account_id)
    assert rows[0]["cached_input_tokens"] == 400_000
    assert rows[0]["cost_usd"] == pytest.approx(0.0612)


def test_scoped_usage_recorder_captures_current_context_and_restores_global_sink():
    global_rows = []
    scoped_rows = []
    utils_metering.set_recorder(lambda **row: global_rows.append(row))

    with utils_metering.scoped_usage_recorder(lambda **row: scoped_rows.append(row)):
        utils_metering.record_usage("player-model", 100, 10, False)

    utils_metering.record_usage("player-model", 200, 20, False)

    assert [row["input_tokens"] for row in scoped_rows] == [100]
    assert [row["input_tokens"] for row in global_rows] == [200]


def test_cached_input_tokens_are_read_from_openai_compatible_prompt_details():
    from types import SimpleNamespace

    response = SimpleNamespace(
        generations=[],
        llm_output={
            "token_usage": {
                "prompt_tokens": 120,
                "completion_tokens": 30,
                "prompt_tokens_details": {"cached_tokens": 48},
            }
        },
    )

    assert utils_metering._extract_usage(response, 0) == (120, 30, 48, False)


def test_cached_input_tokens_are_read_from_langchain_usage_metadata():
    from types import SimpleNamespace

    response = SimpleNamespace(
        generations=[
            [
                SimpleNamespace(
                    message=SimpleNamespace(
                        usage_metadata={
                            "input_tokens": 120,
                            "output_tokens": 30,
                            "input_token_details": {"cache_read": 48},
                        }
                    ),
                    text="reply",
                )
            ]
        ],
        llm_output=None,
    )

    assert utils_metering._extract_usage(response, 0) == (120, 30, 48, False)


def test_absent_cached_usage_defaults_to_zero():
    from types import SimpleNamespace

    response = SimpleNamespace(
        generations=[
            [
                SimpleNamespace(
                    message=SimpleNamespace(usage_metadata={"input_tokens": 12, "output_tokens": 4}),
                    text="reply",
                )
            ]
        ],
        llm_output=None,
    )

    assert utils_metering._extract_usage(response, 0) == (12, 4, 0, False)


def test_cached_input_price_is_used_when_configured_and_falls_back_otherwise():
    from utils.model_pricing import compute_cost

    assert compute_cost(
        "priced",
        1_000_000,
        0,
        {"priced": {"input": 0.09, "output": 0.18, "cached_input": 0.018}},
        cached_input_tokens=400_000,
    ) == pytest.approx(0.0612)
    assert compute_cost(
        "uncached-priced",
        1_000_000,
        0,
        {"uncached-priced": {"input": 0.09, "output": 0.18}},
        cached_input_tokens=400_000,
    ) == pytest.approx(0.09)


def test_unknown_model_cost_is_zero():
    from utils.model_pricing import compute_cost

    assert compute_cost("nobody/unknown-model", 1_000_000, 1_000_000) == 0.0
    assert compute_cost("Qwen/Qwen3.5-9B", 1_000_000, 1_000_000) == pytest.approx(0.25)
    assert compute_cost("Qwen/Qwen3.5-27B", 1_000_000, 1_000_000) == pytest.approx(2.86)
    assert compute_cost("deepseek-ai/DeepSeek-V4-Flash", 1_000_000, 1_000_000) == pytest.approx(0.27)
    assert compute_cost("deepseek-ai/DeepSeek-V4.1-Flash", 1_000_000, 1_000_000) == pytest.approx(0.80)
    assert compute_cost(
        "deepseek-ai/DeepSeek-V4.1-Flash", 1_000_000, 0, cached_input_tokens=500_000
    ) == pytest.approx(0.103)


def test_missing_provider_usage_is_flagged_estimated(api):
    client, db = api
    _register(client, "player1")
    account_id = _account_id(db, "player1")
    fake = _fake_model(emit_usage=False)

    run_inference_sync(
        lambda: fake.invoke("a reasonably long prompt"),
        scope=InferenceScope(account_id=account_id, role="player", purpose="est", store=db),
    )

    rows = _usage_rows(db, account_id)
    assert rows[0]["estimated_calls"] == 1
    assert rows[0]["input_tokens"] > 0 and rows[0]["output_tokens"] > 0


def test_metering_failure_does_not_break_a_turn(api, monkeypatch):
    client, db = api
    token = _register(client, "player1")
    monkeypatch.setattr(assistant_graph, "llm", _fake_model())

    def _boom(**kwargs):
        raise RuntimeError("metering backend down")

    utils_metering.set_recorder(_boom)

    resp = _post_chat(client, token)
    assert resp.status_code == 200
    assert "data:" in resp.text
    assert _usage_rows(db, _account_id(db, "player1")) == []


# --------------------------------------------------------------------------
# AC2: per-account model rate limits (no streaming bypass)
# --------------------------------------------------------------------------


def test_streamed_request_limit_refuses_with_429(api, monkeypatch):
    client, db = api
    token = _register(client, "player1")
    account_id = _account_id(db, "player1")
    monkeypatch.setattr(assistant_graph, "llm", _fake_model())
    monkeypatch.setenv("MODEL_RATE_LIMIT_REQUESTS", "2")
    reset_model_limits()

    assert _post_chat(client, token).status_code == 200
    assert _post_chat(client, token).status_code == 200
    refused = _post_chat(client, token)
    assert refused.status_code == 429
    assert refused.json()["detail"]
    month_start = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    assert db.count_model_limit_hits(account_id, month_start.isoformat())["rate"] == 1


def test_non_streamed_chat_shares_the_account_limit(api, monkeypatch):
    client, _db = api
    token = _register(client, "player1")
    monkeypatch.setattr(assistant_graph, "llm", _fake_model())
    monkeypatch.setenv("MODEL_RATE_LIMIT_REQUESTS", "1")
    reset_model_limits()

    assert _post_chat(client, token).status_code == 200
    assert _post_chat(client, token).status_code == 429


def test_limits_are_per_account(api, monkeypatch):
    client, _db = api
    token_a = _register(client, "player1")
    token_b = _register(client, "player2")
    monkeypatch.setattr(assistant_graph, "llm", _fake_model())
    monkeypatch.setenv("MODEL_RATE_LIMIT_REQUESTS", "1")
    reset_model_limits()

    assert _post_chat(client, token_a).status_code == 200
    assert _post_chat(client, token_a).status_code == 429
    assert _post_chat(client, token_b).status_code == 200


def test_same_account_two_tokens_share_one_limit(api, monkeypatch):
    client, _db = api
    _register(client, "player1")
    token_one = client.post(
        "/auth/login", json={"trainee_id": "player1", "password": "correct-horse-1"}
    ).json()["access_token"]
    token_two = client.post(
        "/auth/login", json={"trainee_id": "player1", "password": "correct-horse-1"}
    ).json()["access_token"]
    assert token_one != token_two
    monkeypatch.setattr(assistant_graph, "llm", _fake_model())
    monkeypatch.setenv("MODEL_RATE_LIMIT_REQUESTS", "1")
    reset_model_limits()

    assert _post_chat(client, token_one).status_code == 200
    assert _post_chat(client, token_two).status_code == 429


def test_daily_token_limit_refuses_the_next_turn(api, monkeypatch):
    client, db = api
    token = _register(client, "player1")
    account_id = _account_id(db, "player1")
    monkeypatch.setattr(assistant_graph, "llm", _fake_model(input_tokens=100, output_tokens=50))
    monkeypatch.setenv("MODEL_DAILY_TOKEN_LIMIT", "100")
    reset_model_limits()

    assert _post_chat(client, token).status_code == 200  # records 150 tokens
    refused = _post_chat(client, token)
    assert refused.status_code == 429
    assert "daily" in refused.json()["detail"].lower()
    month_start = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    assert db.count_model_limit_hits(account_id, month_start.isoformat())["daily_tokens"] == 1


def test_trial_cap_chat_api_seam_uses_utc_reset_and_refuses_before_stream(api, monkeypatch):
    from service import model_limits
    from svc.routers import chat as chat_router

    client, db = api
    now = datetime(2026, 10, 13, 0, 1, tzinfo=UTC)

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now if tz else now.replace(tzinfo=None)

    monkeypatch.setattr(model_limits, "datetime", FrozenDateTime)
    monkeypatch.setenv("MODEL_DAILY_TOKEN_LIMIT", "200")
    monkeypatch.setenv("MODEL_RATE_LIMIT_REQUESTS", "0")
    reset_model_limits()
    stream_calls: list[str] = []

    def deterministic_stream(state, *, ledger, store, status_callback=None):
        stream_calls.append(state["messages"][-1].content)
        state["response_content"] = "Recorded reply."
        yield "Recorded reply."

    monkeypatch.setattr(chat_router, "stream_assistant_turn", deterministic_stream)

    yesterday_token = _register(client, "yesterday-player")
    yesterday_id = _account_id(db, "yesterday-player")
    db.record_model_usage(
        account_id=yesterday_id,
        role="player",
        model="deepseek-ai/DeepSeek-V4-Flash",
        input_tokens=100,
        output_tokens=100,
        cost_usd=0.0,
        estimated=False,
        purpose="chat",
        created_at="2026-10-12T23:59:00+00:00",
    )
    reset_response = client.post(
        "/chat/messages", headers=_authed(yesterday_token), json={"content": "Help me plan."}
    )
    assert reset_response.status_code == 200, reset_response.text

    capped_token = _register(client, "capped-player")
    capped_id = _account_id(db, "capped-player")
    db.record_model_usage(
        account_id=capped_id,
        role="player",
        model="deepseek-ai/DeepSeek-V4-Flash",
        input_tokens=100,
        output_tokens=100,
        cost_usd=0.0,
        estimated=False,
        purpose="chat",
        created_at=now.isoformat(),
    )
    refusal = client.post(
        "/chat/messages", headers=_authed(capped_token), json={"content": "Help me plan."}
    )
    assert refusal.status_code == 429
    assert refusal.json()["message_code"] == "ai_limit.daily_usage.v1"
    assert stream_calls == ["Help me plan."]


def test_limit_hit_recording_failure_keeps_the_refusal_as_429(api, monkeypatch):
    client, db = api
    token = _register(client, "player1")
    monkeypatch.setattr(assistant_graph, "llm", _fake_model())
    monkeypatch.setenv("MODEL_RATE_LIMIT_REQUESTS", "1")
    monkeypatch.setenv("MODEL_DAILY_TOKEN_LIMIT", "0")
    reset_model_limits()
    assert _post_chat(client, token).status_code == 200

    def fail_record(*args, **kwargs):
        raise OSError("catalog unavailable")

    monkeypatch.setattr(db, "record_model_limit_hit", fail_record)
    assert _post_chat(client, token).status_code == 429


def test_model_limit_hits_are_counted_by_kind_and_pruned_after_400_days(api, monkeypatch):
    _client, db = api
    account_id = db.create_account("limitowner")
    assert account_id
    now = datetime.now(UTC)
    old = now - timedelta(days=401)
    db.record_model_limit_hit(account_id, "rate", created_at=old.isoformat())
    db.record_model_limit_hit(account_id, "rate", created_at=(now - timedelta(days=2)).isoformat())
    db.record_model_limit_hit(account_id, "daily_tokens", created_at=(now - timedelta(days=1)).isoformat())

    monkeypatch.setenv("MODEL_RATE_LIMIT_REQUESTS", "1")
    monkeypatch.setenv("MODEL_DAILY_TOKEN_LIMIT", "0")
    reset_model_limits()
    admit_model_request(account_id, guard=False, db=db)
    with pytest.raises(ModelLimitExceeded):
        admit_model_request(account_id, guard=False, db=db)

    assert db.count_model_limit_hits(account_id, "0001-01-01T00:00:00+00:00") == {
        "rate": 2,
        "daily_tokens": 1,
    }


def test_account_usage_totals_sums_only_the_selected_account_and_window(api):
    _client, db = api
    account_id = db.create_account("usageowner")
    other_account_id = db.create_account("otherusage")
    assert account_id and other_account_id
    now = datetime.now(UTC)
    first = now - timedelta(days=2)
    second = now - timedelta(days=1)
    db.record_model_usage(account_id, "player", "model-a", 10, 5, 0.25, False, created_at=first.isoformat())
    db.record_model_usage(account_id, "player", "model-b", 20, 7, 0.50, False, created_at=second.isoformat())
    db.record_model_usage(other_account_id, "player", "model-a", 100, 50, 5.0, False, created_at=second.isoformat())

    totals = metering_service.account_usage_totals(db, account_id)
    recent = metering_service.account_usage_totals(db, account_id, second.isoformat())

    assert totals == {
        "calls": 2,
        "input_tokens": 30,
        "cached_input_tokens": 0,
        "output_tokens": 12,
        "tokens": 42,
        "cost_usd": 0.75,
    }
    assert recent == {
        "calls": 1,
        "input_tokens": 20,
        "cached_input_tokens": 0,
        "output_tokens": 7,
        "tokens": 27,
        "cost_usd": 0.5,
    }


def test_concurrent_admits_are_capped(api, monkeypatch):
    client, db = api
    _register(client, "player1")
    account_id = _account_id(db, "player1")
    monkeypatch.setenv("MODEL_RATE_LIMIT_REQUESTS", "3")
    monkeypatch.setenv("MODEL_DAILY_TOKEN_LIMIT", "0")
    reset_model_limits()

    admitted: list[bool] = []
    barrier = threading.Barrier(12)
    lock = threading.Lock()

    def worker():
        barrier.wait()
        try:
            admit_model_request(account_id, guard=False, db=db)
            outcome = True
        except ModelLimitExceeded:
            outcome = False
        with lock:
            admitted.append(outcome)

    threads = [threading.Thread(target=worker) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)

    assert sum(admitted) == 3  # exactly the limit, never more


def test_admission_guard_resets_when_the_scope_exits(api, monkeypatch):
    client, db = api
    _register(client, "player1")
    account_id = _account_id(db, "player1")
    monkeypatch.setenv("MODEL_RATE_LIMIT_REQUESTS", "1")
    monkeypatch.setenv("MODEL_DAILY_TOKEN_LIMIT", "0")

    def noop():
        return None

    # First scope consumes the one slot and then releases its guard token.
    run_inference_sync(noop, scope=InferenceScope(account_id=account_id, role="player", purpose="one", store=db))
    # Same reusable context, same account: the limit must be enforced again.
    with pytest.raises(ModelLimitExceeded):
        run_inference_sync(noop, scope=InferenceScope(account_id=account_id, role="player", purpose="two", store=db))


def test_attributed_admission_without_a_store_fails_closed():
    """An attributed request with no store must raise, not silently skip the limit."""
    with pytest.raises(RuntimeError, match="no store"):
        admit_model_request("player-1", guard=False, db=None)


def test_attributed_metering_without_a_store_fails_closed():
    """An attributed model call with no store must raise, not drop the usage row."""
    with pytest.raises(RuntimeError, match="no store"):
        metering_service.record_model_usage(
            store=None,
            account_id="player-1",
            role="player",
            purpose="test",
            model="Qwen/Qwen3.5-9B",
            input_tokens=10,
            output_tokens=5,
            estimated=False,
        )


def test_unattributed_calls_still_noop_without_a_store():
    """Startup/eval calls carry no account; they are dropped, never rejected."""
    assert admit_model_request(None, guard=False, db=None) is None
    assert (
        metering_service.record_model_usage(
            store=None,
            account_id=None,
            role="unknown",
            purpose=None,
            model="Qwen/Qwen3.5-9B",
            input_tokens=10,
            output_tokens=5,
            estimated=False,
        )
        is None
    )


# --------------------------------------------------------------------------
# AC3: projected spend alert and owner report
# --------------------------------------------------------------------------


def _seed_usage(db, account_id, role, model, cost, when):
    db.record_model_usage(
        account_id=account_id,
        role=role,
        model=model,
        input_tokens=1000,
        output_tokens=500,
        cost_usd=cost,
        estimated=False,
        purpose="seed",
        created_at=when.isoformat(),
    )


def test_projected_spend_fires_once_per_month(api, monkeypatch):
    _client, db = api
    sent: list[tuple] = []
    monkeypatch.setenv("MODEL_SPEND_ALERT_USD", "50")
    monkeypatch.setenv("OWNER_ALERT_EMAIL", "owner@example.com")
    monkeypatch.setattr(
        metering_service, "send_model_spend_alert_email", lambda *args, **kwargs: sent.append(args) or True
    )
    now = datetime(2026, 9, 15, 12, 0, tzinfo=UTC)
    _seed_usage(db, "acct-a", "player", "Qwen/Qwen3.5-9B", 30.0, datetime(2026, 9, 5, tzinfo=UTC))

    first = metering_service.evaluate_spend_alert(db, now=now)
    assert first["fired"] is True
    assert first["notified"] is True
    assert first["projected_usd"] == pytest.approx(30.0 / (14.5 / 30.0), rel=1e-6)

    second = metering_service.evaluate_spend_alert(db, now=now)
    assert second["fired"] is False
    assert second["deduped"] is True
    assert len(sent) == 1


def test_failed_spend_alert_is_retried_then_not_repeated(api, monkeypatch):
    _client, db = api
    attempts: list[tuple] = []
    monkeypatch.setenv("MODEL_SPEND_ALERT_USD", "50")
    monkeypatch.setenv("OWNER_ALERT_EMAIL", "owner@example.com")

    def _sender(*args, **kwargs):
        attempts.append(args)
        return len(attempts) > 1  # fail on the first attempt, succeed on the second

    monkeypatch.setattr(metering_service, "send_model_spend_alert_email", _sender)
    now = datetime(2026, 9, 15, 12, 0, tzinfo=UTC)
    _seed_usage(db, "acct-a", "player", "Qwen/Qwen3.5-9B", 30.0, datetime(2026, 9, 5, tzinfo=UTC))

    first = metering_service.evaluate_spend_alert(db, now=now)
    assert first["fired"] is True and first["notified"] is False
    assert db.get_model_spend_alert("2026-09")["notified_at"] is None

    second = metering_service.evaluate_spend_alert(db, now=now)
    assert second["retrying"] is True and second["notified"] is True
    assert db.get_model_spend_alert("2026-09")["notified_at"] is not None

    third = metering_service.evaluate_spend_alert(db, now=now)
    assert third["deduped"] is True
    assert len(attempts) == 2


def test_projection_floor_avoids_day_one_blowup(api, monkeypatch):
    _client, db = api
    monkeypatch.setenv("MODEL_SPEND_ALERT_USD", "50")
    monkeypatch.setenv("OWNER_ALERT_EMAIL", "owner@example.com")
    monkeypatch.setattr(metering_service, "send_model_spend_alert_email", lambda *args, **kwargs: True)
    now = datetime(2026, 9, 1, 6, 0, tzinfo=UTC)
    _seed_usage(db, "acct-a", "player", "Qwen/Qwen3.5-9B", 4.0, datetime(2026, 9, 1, 5, 0, tzinfo=UTC))

    result = metering_service.evaluate_spend_alert(db, now=now)
    # 4 / 0.1 (floor) = 40 < 50, whereas the raw fraction would project ~480.
    assert result["projected_usd"] == pytest.approx(40.0)
    assert result["fired"] is False


def test_owner_usage_report_totals(api):
    _client, db = api
    now = datetime(2026, 9, 15, 12, 0, tzinfo=UTC)
    _seed_usage(db, "acct-a", "player", "Qwen/Qwen3.5-9B", 0.5, datetime(2026, 9, 5, tzinfo=UTC))
    _seed_usage(db, "acct-b", "coach", "Qwen/Qwen3.5-27B", 0.9, datetime(2026, 9, 6, tzinfo=UTC))

    report = metering_service.usage_report(db, now=now)
    assert report["total_requests"] == 2
    assert report["total_input_tokens"] == 2000
    assert report["total_output_tokens"] == 1000
    assert report["total_cost_usd"] == pytest.approx(1.4)
    assert report["alert"] is None
    assert {(row["account_id"], row["role"]) for row in report["rows"]} == {
        ("acct-a", "player"),
        ("acct-b", "coach"),
    }


def test_usage_report_includes_alert_status(api):
    _client, db = api
    now = datetime(2026, 9, 15, 12, 0, tzinfo=UTC)
    _seed_usage(db, "acct-a", "player", "Qwen/Qwen3.5-9B", 30.0, datetime(2026, 9, 5, tzinfo=UTC))
    db.claim_model_spend_alert("2026-09", 60.0, 30.0, datetime(2026, 9, 10, tzinfo=UTC).isoformat())
    db.mark_model_spend_alert_notified("2026-09", datetime(2026, 9, 10, tzinfo=UTC).isoformat())

    report = metering_service.usage_report(db, now=now)
    assert report["alert"]["notified_at"] is not None


def test_read_only_report_and_missing_table(api, tmp_path):
    _client, db = api
    now = datetime(2026, 9, 15, 12, 0, tzinfo=UTC)
    _seed_usage(db, "acct-a", "player", "Qwen/Qwen3.5-9B", 0.5, datetime(2026, 9, 5, tzinfo=UTC))

    with metering_service.ReadOnlyModelUsageCatalog(db.catalog_path) as reader:
        assert reader.has_usage_table() is True
        report = metering_service.usage_report(reader, now=now)
        assert report["total_requests"] == 1
        assert report["total_cost_usd"] == pytest.approx(0.5)

    empty_catalog = tmp_path / "empty_catalog.db"
    sqlite3.connect(empty_catalog).close()
    with metering_service.ReadOnlyModelUsageCatalog(empty_catalog) as reader:
        assert reader.has_usage_table() is False
        with pytest.raises(metering_service.UsageNotRecordedError):
            metering_service.usage_report(reader)


def test_read_only_report_supports_catalogs_without_cached_input_column(tmp_path):
    catalog_path = tmp_path / "legacy_catalog.db"
    _create_legacy_model_usage_catalog(catalog_path)

    with metering_service.ReadOnlyModelUsageCatalog(catalog_path) as reader:
        report = metering_service.usage_report(reader, now=datetime(2026, 9, 15, tzinfo=UTC))

    assert report["rows"][0]["cached_input_tokens"] == 0
    assert report["total_cached_input_tokens"] == 0


def test_existing_model_usage_rows_migrate_with_zero_cached_tokens(tmp_path):
    from database.database_manager import DatabaseManager

    catalog_path = tmp_path / "existing_catalog.db"
    _create_legacy_model_usage_catalog(catalog_path)

    db = DatabaseManager(
        catalog_path=catalog_path,
        ledgers_dir=tmp_path / "users",
        backups_dir=tmp_path / "backups",
    )
    try:
        columns = {row[1] for row in db.catalog_conn.execute("PRAGMA table_info(model_usage)")}
        row = db.catalog_conn.execute(
            "SELECT input_tokens, cached_input_tokens, output_tokens FROM model_usage WHERE id = 'legacy-row'"
        ).fetchone()
        assert "cached_input_tokens" in columns
        assert tuple(row) == (120, 0, 30)
    finally:
        db.catalog_conn.close()


def test_owner_report_json_respects_account_filter(api, capsys):
    _client, db = api
    _seed_usage(db, "acct-a", "player", "Qwen/Qwen3.5-9B", 0.5, datetime.now(UTC))
    _seed_usage(db, "acct-b", "coach", "Qwen/Qwen3.5-27B", 0.9, datetime.now(UTC))

    from scripts import model_usage_report

    assert model_usage_report.main(["--catalog", str(db.catalog_path), "--account", "acct-a", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["account"] == "acct-a"
    assert payload["total_requests"] == 1
    assert all(row["account_id"] == "acct-a" for row in payload["rows"])


def test_owner_report_script_formatting(capsys):
    from scripts import model_usage_report

    report = {
        "start": "2026-09-01T00:00:00+00:00",
        "end": None,
        "account": None,
        "rows": [
            {
                "account_id": "acct-a",
                "role": "player",
                "model": "Qwen/Qwen3.5-9B",
                "requests": 3,
                "input_tokens": 1000,
                "cached_input_tokens": 250,
                "output_tokens": 500,
                "cost_usd": 0.25,
                "estimated_calls": 0,
            }
        ],
        "total_requests": 3,
        "total_input_tokens": 1000,
        "total_cached_input_tokens": 250,
        "total_output_tokens": 500,
        "total_cost_usd": 0.25,
        "mtd_actual_usd": 0.25,
        "mtd_projected_usd": 12.5,
        "alert": None,
    }
    model_usage_report._print_report(report)
    out = capsys.readouterr().out
    assert "acct-a" in out
    assert "calls" in out
    assert "cached" in out
    assert "250" in out
    assert "Month-to-date actual" in out
    assert "Month-to-date projected" in out
    assert "Current month alert: not fired" in out
