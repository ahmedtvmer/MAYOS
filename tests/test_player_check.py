"""The Player check (#1154): made-up Players talk to MAYOS and use the app.

Run it with ``python scripts/player_check.py``. release-runner reads two pytest
properties: ``rr_note`` (the result in one sentence, from the last test) and
``rr_transcript`` (the whole conversation).
"""

from __future__ import annotations

import pytest

from tests.player_check.conversations import CONVERSATIONS
from tests.player_check.journeys import JOURNEYS, App
from tests.player_check.runner import Outcome, play
from tests.test_808_routing_swaps import program_store  # noqa: F401 - fixture used by name

_passed: set[str] = set()
_skipped: set[str] = set()


def _judge(name: str, outcome: Outcome, record_property) -> None:
    record_property("rr_transcript", outcome.transcript)
    if outcome.problems:
        pytest.fail(f"{name}: {'; '.join(outcome.problems)}"[:300], pytrace=False)
    _passed.add(name)


@pytest.mark.parametrize("conversation", CONVERSATIONS, ids=lambda conversation: conversation.id)
def test_conversation(conversation, program_store, tmp_path, monkeypatch, record_property):  # noqa: F811
    if conversation.needs_paid_model:
        _skipped.add(conversation.id)
        pytest.skip("needs the paid model")
    _judge(conversation.id, play(conversation, program_store, tmp_path, monkeypatch), record_property)


@pytest.fixture
def app_client(program_store, monkeypatch):  # noqa: F811
    from fastapi.testclient import TestClient

    from svc.app import create_app
    from svc.dependencies import get_db
    from svc.rate_limit import limiter

    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("JWT_SECRET", "test-secret-key-0123456789abcdef")
    limiter._storage.reset()
    app = create_app()
    app.dependency_overrides[get_db] = lambda: program_store
    with TestClient(app) as client:
        yield client


@pytest.mark.parametrize("name", JOURNEYS)
def test_journey(name, app_client, program_store, tmp_path, record_property):  # noqa: F811
    app = App(app_client, program_store, tmp_path, name)
    JOURNEYS[name](app)
    _judge(name, app.outcome, record_property)


def test_result(record_property):
    """Last on purpose: says how much ran, and fails when something was left out."""
    everything = {conversation.id for conversation in CONVERSATIONS} | set(JOURNEYS)
    missing = sorted(everything - _passed - _skipped)
    if missing:
        pytest.fail(f"Did not pass: {', '.join(missing)}"[:300], pytrace=False)
    conversations = len(_passed - set(JOURNEYS))
    record_property("rr_note", (
        f"Player check: {conversations} conversations and {len(JOURNEYS)} app journeys passed, "
        f"{len(_skipped)} skipped (paid model)"
    ))
