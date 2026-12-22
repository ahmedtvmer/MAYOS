"""Regressions for startup warmup and periodic refresh of onboarding skip choices (#1144)."""

import asyncio
import logging
import sqlite3
import threading
from contextlib import suppress

import pytest

from database.database_manager import DatabaseManager
from service import intake as intake_service
from svc.app import _periodic_loop, create_app, lifespan, readiness_snapshot
from tests.test_food_search_warmup import _wait_until
from tests.test_structured_intake import _seed_common_skipped_exercises, api  # noqa: F401

EXPECTED_CHOICES = [
    {"exercise_id": "skip_burpee", "exercise_name": "burpee"},
    {"exercise_id": "skip_push_up", "exercise_name": "push up"},
]
# Real lifespan reopens the catalog after seeding and fills in display names.
EXPECTED_LIFESPAN_CHOICES = [
    {"exercise_id": "skip_burpee", "exercise_name": "Burpee"},
    {"exercise_id": "skip_push_up", "exercise_name": "Push Up"},
]


@pytest.fixture
def warm_app(api, monkeypatch):  # noqa: F811
    _client, db, _tmp_path = api
    _seed_common_skipped_exercises(db)
    monkeypatch.delenv("SKIP_LLM_LOAD", raising=False)
    monkeypatch.delenv("MAYOS_REQUIRE_PERSISTENT_DATA", raising=False)
    monkeypatch.setenv("MAYOS_DATA_DIR", str(db.catalog_path.parent))
    monkeypatch.setenv("MAYOS_ALERT_SWEEP_INTERVAL_SECONDS", "0")
    monkeypatch.setenv("MAYOS_DAILY_BACKUP_INTERVAL_SECONDS", "0")
    monkeypatch.setenv("MAYOS_PUSH_SWEEP_INTERVAL_SECONDS", "0")
    monkeypatch.setenv("MAYOS_FEEDBACK_INTERVAL_SECONDS", "0")
    monkeypatch.setattr("database.database_manager.DEFAULT_CURATION_CSV_PATH", db.curation_path)

    async def skip_hosted_model_warmup():
        return None

    monkeypatch.setattr("svc.llm.warmup_llm", skip_hosted_model_warmup)
    return create_app()


def test_startup_warms_onboarding_choices_before_first_request(warm_app, monkeypatch):
    async def scenario():
        async with lifespan(warm_app):
            db = warm_app.state.db
            await _wait_until(lambda: db._common_skipped_exercises_cache is not None)
            cached = db._common_skipped_exercises_cache
            assert cached[1] == EXPECTED_LIFESPAN_CHOICES
            assert readiness_snapshot()[0] == "ready"

            calls = 0

            def fail_if_searched(*args, **kwargs):
                nonlocal calls
                calls += 1
                raise AssertionError("find_exercises_by_name should not run after warmup")

            monkeypatch.setattr(db, "find_exercises_by_name", fail_if_searched)
            view = await asyncio.to_thread(intake_service.build_view, db, "warm-player")
            assert calls == 0
            assert view["common_skipped_exercises"] == EXPECTED_LIFESPAN_CHOICES
            assert db._common_skipped_exercises_cache is cached

    asyncio.run(scenario())


def test_startup_stays_ready_and_early_view_shares_the_build(warm_app, monkeypatch):
    started = threading.Event()
    release = threading.Event()
    request_waiting = threading.Event()
    calls_lock = threading.Lock()
    search_calls = 0
    builder_calls = 0

    real_find = DatabaseManager.find_exercises_by_name
    real_common_skipped = intake_service._common_skipped_exercises

    def held_first_find(self, *args, **kwargs):
        nonlocal search_calls
        with calls_lock:
            search_calls += 1
            is_first = search_calls == 1
        if is_first:
            started.set()
            release.wait(timeout=5)
        return real_find(self, *args, **kwargs)

    def tracked_common_skipped(db):
        nonlocal builder_calls
        with calls_lock:
            builder_calls += 1
            is_request = builder_calls > 1
        if is_request:
            request_waiting.set()
        return real_common_skipped(db)

    monkeypatch.setattr(DatabaseManager, "find_exercises_by_name", held_first_find)
    monkeypatch.setattr(intake_service, "_common_skipped_exercises", tracked_common_skipped)

    async def scenario():
        async with lifespan(warm_app):
            db = warm_app.state.db
            request_task = None
            try:
                assert await asyncio.to_thread(started.wait, 5)
                assert db._common_skipped_exercises_cache is None
                assert readiness_snapshot()[0] == "ready"
                request_task = asyncio.create_task(
                    asyncio.to_thread(intake_service.build_view, db, "early-player")
                )
                assert await asyncio.to_thread(request_waiting.wait, 5)
                assert not request_task.done()
                assert readiness_snapshot()[0] == "ready"
                release.set()
                view = await asyncio.wait_for(request_task, timeout=5)
                assert view["common_skipped_exercises"] == EXPECTED_LIFESPAN_CHOICES
                assert search_calls == len(intake_service.COMMON_SKIPPED_EXERCISE_NAMES)
            finally:
                release.set()
                if request_task is not None:
                    await request_task
                await _wait_until(lambda: db._common_skipped_exercises_cache is not None)

    asyncio.run(scenario())


def test_periodic_refresh_picks_up_external_display_name_change(api):  # noqa: F811
    _client, db, _tmp_path = api
    _seed_common_skipped_exercises(db)

    async def scenario():
        task = asyncio.create_task(
            _periodic_loop(
                db, 0.01, intake_service.warm_common_skipped_exercises, "Onboarding choices"
            )
        )
        try:
            await _wait_until(lambda: db._common_skipped_exercises_cache is not None)
            previous_revision, previous_items = db._common_skipped_exercises_cache
            assert previous_items == EXPECTED_CHOICES

            writer = sqlite3.connect(db.catalog_path)
            try:
                with writer:
                    writer.execute(
                        "INSERT INTO exercise_display_names (exercise_id, display_name, is_reviewed)"
                        " VALUES ('skip_burpee', 'Full Body Burpee', 1)"
                        " ON CONFLICT(exercise_id) DO UPDATE SET display_name = excluded.display_name"
                    )
            finally:
                writer.close()

            await _wait_until(
                lambda: db._common_skipped_exercises_cache[0] != previous_revision
            )
            cached = db._common_skipped_exercises_cache
            expected_after = [
                {"exercise_id": "skip_burpee", "exercise_name": "Full Body Burpee"},
                {"exercise_id": "skip_push_up", "exercise_name": "push up"},
            ]
            assert cached[1] == expected_after
            view = await asyncio.to_thread(intake_service.build_view, db, "refreshed-player")
            assert view["common_skipped_exercises"] == expected_after
            assert db._common_skipped_exercises_cache is cached
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    asyncio.run(scenario())


def test_periodic_loop_skips_searches_when_catalog_unchanged(api, monkeypatch):  # noqa: F811
    _client, db, _tmp_path = api
    _seed_common_skipped_exercises(db)
    search_calls = 0
    iterations = 0
    enough_runs = threading.Event()
    real_find = db.find_exercises_by_name

    def counting_find(*args, **kwargs):
        nonlocal search_calls
        search_calls += 1
        return real_find(*args, **kwargs)

    def counted_step(store):
        nonlocal iterations
        intake_service.warm_common_skipped_exercises(store)
        iterations += 1
        if iterations >= 3:
            enough_runs.set()

    monkeypatch.setattr(db, "find_exercises_by_name", counting_find)

    async def scenario():
        task = asyncio.create_task(
            _periodic_loop(db, 0.01, counted_step, "Onboarding choices")
        )
        try:
            assert await asyncio.to_thread(enough_runs.wait, 5)
            assert iterations >= 3
            assert search_calls == len(intake_service.COMMON_SKIPPED_EXERCISE_NAMES)
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    asyncio.run(scenario())


def test_warmup_failure_is_logged_without_changing_readiness(warm_app, monkeypatch, caplog):
    def failing_step(_db):
        raise RuntimeError("boom")

    monkeypatch.setattr("service.intake.warm_common_skipped_exercises", failing_step)

    async def scenario():
        async with lifespan(warm_app):
            await _wait_until(lambda: any(
                record.name == "svc.app"
                and "Onboarding choices iteration failed" in record.getMessage()
                for record in caplog.records
            ))
            assert readiness_snapshot()[0] == "ready"

    with caplog.at_level(logging.ERROR, logger="svc.app"):
        asyncio.run(scenario())
