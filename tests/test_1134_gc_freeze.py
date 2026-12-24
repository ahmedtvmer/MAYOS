"""Tests for GC freezing of long-lived objects (#1134)."""

from __future__ import annotations

import asyncio
import logging
import threading
from contextlib import suppress

import pytest

import svc.app as app_module
import svc.gc_tuning as gc_tuning
from svc.app import _cancel_loop, _freeze_after_warmup, _periodic_loop
from svc.gc_tuning import freeze_long_lived_objects, is_gc_freeze_enabled


def _patch_gc(monkeypatch, *, frozen_count: int = 12345):
    """Replace gc.collect/freeze/get_freeze_count in svc.gc_tuning with fakes."""
    calls: list[tuple[str, int]] = []

    def fake_collect(*_args, **_kwargs) -> int:
        calls.append(("collect", threading.get_ident()))
        return 0

    def fake_freeze() -> None:
        calls.append(("freeze", threading.get_ident()))

    monkeypatch.setattr(gc_tuning.gc, "collect", fake_collect)
    monkeypatch.setattr(gc_tuning.gc, "freeze", fake_freeze)
    monkeypatch.setattr(gc_tuning.gc, "get_freeze_count", lambda: frozen_count)
    return calls


@pytest.mark.parametrize(
    ("env_value", "expected"),
    [
        (None, True),
        ("", True),
        ("1", True),
        ("true", True),
        ("yes", True),
        ("on", True),
        (" TRUE ", True),
        ("0", False),
        ("false", False),
        ("off", False),
        ("no", False),
        (" FALSE ", False),
        ("  Off  ", False),
        ("\tNo\n", False),
    ],
)
def test_is_gc_freeze_enabled_values(monkeypatch, env_value, expected):
    monkeypatch.delenv("SKIP_LLM_LOAD", raising=False)
    if env_value is None:
        monkeypatch.delenv("MAYOS_GC_FREEZE", raising=False)
    else:
        monkeypatch.setenv("MAYOS_GC_FREEZE", env_value)
    assert is_gc_freeze_enabled() is expected


def test_is_gc_freeze_disabled_when_skip_llm_load_is_true(monkeypatch):
    monkeypatch.setenv("MAYOS_GC_FREEZE", "true")
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    assert is_gc_freeze_enabled() is False

    monkeypatch.setenv("SKIP_LLM_LOAD", "false")
    assert is_gc_freeze_enabled() is True


def test_freeze_long_lived_objects_disabled_is_noop(monkeypatch, caplog):
    monkeypatch.delenv("SKIP_LLM_LOAD", raising=False)
    monkeypatch.setenv("MAYOS_GC_FREEZE", "false")
    calls = _patch_gc(monkeypatch)

    with caplog.at_level(logging.INFO, logger="mayos.svc.gc_tuning"):
        freeze_long_lived_objects(collect=True, stage="startup")

    assert calls == []
    assert caplog.records == []


def test_freeze_long_lived_objects_collect_true_and_false(monkeypatch, caplog):
    monkeypatch.delenv("SKIP_LLM_LOAD", raising=False)
    monkeypatch.delenv("MAYOS_GC_FREEZE", raising=False)
    calls = _patch_gc(monkeypatch, frozen_count=4242)

    with caplog.at_level(logging.INFO, logger="mayos.svc.gc_tuning"):
        freeze_long_lived_objects(collect=True, stage="startup")
        freeze_long_lived_objects(collect=False, stage="warmup")

    assert [name for name, _ in calls] == ["collect", "freeze", "freeze"]
    info_messages = [
        record.getMessage()
        for record in caplog.records
        if record.name == "mayos.svc.gc_tuning" and record.levelno == logging.INFO
    ]
    assert len(info_messages) == 2
    assert "stage=startup" in info_messages[0]
    assert "4242" in info_messages[0]
    assert "elapsed_ms=" in info_messages[0]
    assert "stage=warmup" in info_messages[1]
    assert "4242" in info_messages[1]
    assert "elapsed_ms=" in info_messages[1]


def test_freeze_long_lived_objects_swallows_and_logs_exception(monkeypatch, caplog):
    monkeypatch.delenv("SKIP_LLM_LOAD", raising=False)
    monkeypatch.delenv("MAYOS_GC_FREEZE", raising=False)
    _patch_gc(monkeypatch)

    def broken_freeze() -> None:
        raise RuntimeError("simulated freeze failure")

    monkeypatch.setattr(gc_tuning.gc, "freeze", broken_freeze)

    with caplog.at_level(logging.ERROR, logger="mayos.svc.gc_tuning"):
        freeze_long_lived_objects(collect=True, stage="startup")

    error_records = [
        record
        for record in caplog.records
        if record.name == "mayos.svc.gc_tuning" and record.levelno == logging.ERROR
    ]
    assert len(error_records) == 1
    assert "stage=startup" in error_records[0].getMessage()
    assert error_records[0].exc_info is not None


def test_freeze_info_emitted_at_logger_own_configured_level(monkeypatch):
    monkeypatch.delenv("SKIP_LLM_LOAD", raising=False)
    monkeypatch.delenv("MAYOS_GC_FREEZE", raising=False)
    _patch_gc(monkeypatch, frozen_count=777)

    records: list[logging.LogRecord] = []

    class _CaptureHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    assert gc_tuning.logger.name == "mayos.svc.gc_tuning"
    assert gc_tuning.logger.isEnabledFor(logging.INFO)

    handler = _CaptureHandler()
    gc_tuning.logger.addHandler(handler)
    try:
        freeze_long_lived_objects(collect=False, stage="startup")
    finally:
        gc_tuning.logger.removeHandler(handler)

    info_messages = [
        record.getMessage()
        for record in records
        if record.name == "mayos.svc.gc_tuning" and record.levelno == logging.INFO
    ]
    assert len(info_messages) == 1
    assert "GC freeze complete" in info_messages[0]
    assert "stage=startup" in info_messages[0]
    assert "777" in info_messages[0]


def test_periodic_loop_sets_first_run_done_on_success_and_only_once(monkeypatch):
    monkeypatch.setattr(app_module, "record_run", lambda *_args, **_kwargs: None)
    runs = 0
    three_runs = threading.Event()

    def step(_db):
        nonlocal runs
        runs += 1
        if runs >= 3:
            three_runs.set()

    async def scenario():
        first_done = asyncio.Event()
        task = asyncio.create_task(
            _periodic_loop(object(), 0.005, step, "test-success", first_run_done=first_done)
        )
        try:
            await asyncio.wait_for(first_done.wait(), timeout=2.0)
            assert runs >= 1
            first_done.clear()
            assert await asyncio.to_thread(three_runs.wait, 2.0)
            await asyncio.sleep(0.02)
            assert not first_done.is_set()
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    asyncio.run(scenario())


def test_periodic_loop_sets_first_run_done_on_failure_and_only_once(monkeypatch, caplog):
    monkeypatch.setattr(app_module, "record_run", lambda *_args, **_kwargs: None)
    runs = 0
    three_runs = threading.Event()

    def failing_step(_db):
        nonlocal runs
        runs += 1
        if runs >= 3:
            three_runs.set()
        raise RuntimeError("boom")

    async def scenario():
        first_done = asyncio.Event()
        task = asyncio.create_task(
            _periodic_loop(
                object(), 0.005, failing_step, "test-failure", first_run_done=first_done
            )
        )
        try:
            await asyncio.wait_for(first_done.wait(), timeout=2.0)
            assert runs >= 1
            first_done.clear()
            assert await asyncio.to_thread(three_runs.wait, 2.0)
            await asyncio.sleep(0.02)
            assert not first_done.is_set()
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    with caplog.at_level(logging.ERROR, logger="svc.app"):
        asyncio.run(scenario())


def test_periodic_loop_without_first_run_done_behaves_as_before(monkeypatch):
    monkeypatch.setattr(app_module, "record_run", lambda *_args, **_kwargs: None)
    runs = 0
    two_runs = threading.Event()

    def step(_db):
        nonlocal runs
        runs += 1
        if runs >= 2:
            two_runs.set()

    async def scenario():
        task = asyncio.create_task(_periodic_loop(object(), 0.005, step, "test-legacy"))
        try:
            assert await asyncio.to_thread(two_runs.wait, 2.0)
            assert runs >= 2
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    asyncio.run(scenario())


def test_warmup_freeze_task_waits_for_both_events_and_runs_on_event_loop(monkeypatch):
    monkeypatch.delenv("SKIP_LLM_LOAD", raising=False)
    monkeypatch.delenv("MAYOS_GC_FREEZE", raising=False)
    calls = _patch_gc(monkeypatch)

    async def scenario():
        loop_tid = threading.get_ident()
        first = asyncio.Event()
        second = asyncio.Event()
        task = asyncio.create_task(
            _freeze_after_warmup((first, second), timeout_seconds=5.0)
        )
        try:
            await asyncio.sleep(0.01)
            assert calls == []

            first.set()
            await asyncio.sleep(0.01)
            assert calls == []
            assert not task.done()

            second.set()
            await asyncio.wait_for(task, timeout=2.0)
            assert calls == [("freeze", loop_tid)]
        finally:
            await _cancel_loop(task, "GC warmup freeze")

    asyncio.run(scenario())


def test_warmup_freeze_task_freezes_after_timeout_and_logs(monkeypatch, caplog):
    monkeypatch.delenv("SKIP_LLM_LOAD", raising=False)
    monkeypatch.delenv("MAYOS_GC_FREEZE", raising=False)
    calls = _patch_gc(monkeypatch)

    async def scenario():
        loop_tid = threading.get_ident()
        first = asyncio.Event()
        second = asyncio.Event()
        first.set()
        task = asyncio.create_task(
            _freeze_after_warmup((first, second), timeout_seconds=0.02)
        )
        await asyncio.wait_for(task, timeout=2.0)
        assert calls == [("freeze", loop_tid)]

    with caplog.at_level(logging.WARNING, logger="svc.app"):
        asyncio.run(scenario())

    timeout_logs = [
        record.getMessage()
        for record in caplog.records
        if record.name == "svc.app" and record.levelno == logging.WARNING
    ]
    assert any("timed out" in msg.lower() for msg in timeout_logs)


def test_warmup_freeze_task_ends_cleanly_when_cancelled(monkeypatch):
    monkeypatch.delenv("SKIP_LLM_LOAD", raising=False)
    monkeypatch.delenv("MAYOS_GC_FREEZE", raising=False)
    calls = _patch_gc(monkeypatch)

    async def scenario():
        first = asyncio.Event()
        second = asyncio.Event()
        task = asyncio.create_task(
            _freeze_after_warmup((first, second), timeout_seconds=5.0)
        )
        await asyncio.sleep(0.01)
        await _cancel_loop(task, "GC warmup freeze")
        assert task.cancelled()
        assert calls == []

    asyncio.run(scenario())
