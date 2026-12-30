"""Tests for the in-process stall and slow-request recorder (#1134)."""

from __future__ import annotations

import asyncio
import gc
import logging
import sys
import threading
import time
import types
from contextlib import asynccontextmanager
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

import svc.stall_recorder as stall_recorder_module
from svc.stall_recorder import (
    StallRecorder,
    StallRecorderMiddleware,
    is_stall_recorder_enabled,
)


class _CapturingHandler(logging.Handler):
    """Thread-safe log handler that notifies waiters when WARNING records arrive."""

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self._cond = threading.Condition()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        with self._cond:
            self.records.append(record)
            self._cond.notify_all()

    def messages(self) -> list[str]:
        with self._cond:
            return [r.getMessage() for r in self.records]

    def wait_for(self, predicate: Any, timeout: float = 2.0) -> bool:
        with self._cond:
            return self._cond.wait_for(
                lambda: predicate([r.getMessage() for r in self.records]),
                timeout=timeout,
            )


@pytest.fixture
def capture_stall_logs():
    handler = _CapturingHandler()
    mod_logger = stall_recorder_module.logger
    prev_level = mod_logger.level
    mod_logger.setLevel(logging.WARNING)
    mod_logger.addHandler(handler)
    try:
        yield handler
    finally:
        mod_logger.removeHandler(handler)
        mod_logger.setLevel(prev_level)


def _make_app(recorder: StallRecorder) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await recorder.start()
        try:
            yield
        finally:
            await recorder.stop()

    app = FastAPI(lifespan=lifespan)
    app.add_middleware(StallRecorderMiddleware, recorder=recorder)

    @app.get("/fast")
    async def fast():
        return {"ok": True}

    return app


def test_loop_stall_logs_blocking_function_then_total_duration(capture_stall_logs):
    recorder = StallRecorder(
        enabled=True,
        tick_seconds=0.01,
        stall_threshold_seconds=0.3,
        pause_threshold_seconds=1.0,
        slow_request_threshold_seconds=5.0,
        stall_cooldown_seconds=60.0,
    )
    release = threading.Event()

    def freeze_event_loop_for_test() -> None:
        release.wait(timeout=2.0)

    app = _make_app(recorder)

    @app.get("/block-loop")
    async def block_loop():
        freeze_event_loop_for_test()
        return {"unblocked": True}

    with TestClient(app) as client:
        response_holder: list[Any] = []

        def run_request() -> None:
            response_holder.append(client.get("/block-loop"))

        req_thread = threading.Thread(target=run_request, daemon=True)
        req_thread.start()

        assert capture_stall_logs.wait_for(
            lambda msgs: any("kind=loop_stall " in m for m in msgs),
            timeout=2.0,
        )
        release.set()
        req_thread.join(timeout=2.0)
        assert len(response_holder) == 1
        assert response_holder[0].status_code == 200

        assert capture_stall_logs.wait_for(
            lambda msgs: any("kind=loop_stall_end " in m for m in msgs),
            timeout=2.0,
        )

    messages = capture_stall_logs.messages()
    stall_entries = [m for m in messages if "kind=loop_stall " in m]
    end_entries = [m for m in messages if "kind=loop_stall_end " in m]
    assert len(stall_entries) == 1
    assert len(end_entries) == 1
    assert "freeze_event_loop_for_test" in stall_entries[0]
    assert "(event_loop)" in stall_entries[0]
    assert "process_cpu=" in stall_entries[0]
    assert "in_flight=" in stall_entries[0]
    assert "total_duration=" in end_entries[0]


def test_normal_quick_requests_log_nothing(capture_stall_logs):
    recorder = StallRecorder(
        enabled=True,
        tick_seconds=0.01,
        stall_threshold_seconds=1.0,
        pause_threshold_seconds=1.0,
        slow_request_threshold_seconds=1.0,
    )
    app = _make_app(recorder)

    with TestClient(app) as client:
        for _ in range(5):
            resp = client.get("/fast")
            assert resp.status_code == 200
        # Let a few watcher ticks run while idle.
        threading.Event().wait(0.05)

    assert capture_stall_logs.messages() == []


def test_slow_worker_request_logs_method_route_and_function_without_loop_stall(
    capture_stall_logs,
):
    recorder = StallRecorder(
        enabled=True,
        tick_seconds=0.01,
        stall_threshold_seconds=0.5,
        pause_threshold_seconds=1.0,
        slow_request_threshold_seconds=0.04,
        slow_request_cooldown_seconds=60.0,
    )
    release = threading.Event()

    def stuck_worker_for_test() -> None:
        release.wait(timeout=2.0)

    app = _make_app(recorder)

    @app.get("/work/{item_id}")
    async def work(item_id: str):
        await asyncio.to_thread(stuck_worker_for_test)
        return {"item_id": item_id}

    with TestClient(app) as client:
        response_holder: list[Any] = []
        req_thread = threading.Thread(
            target=lambda: response_holder.append(client.get("/work/42")),
            daemon=True,
        )
        req_thread.start()

        assert capture_stall_logs.wait_for(
            lambda msgs: any("kind=slow_request " in m for m in msgs),
            timeout=2.0,
        )
        # Stay stuck a few more ticks to confirm at most one entry per request.
        threading.Event().wait(0.05)
        release.set()
        req_thread.join(timeout=2.0)
        assert len(response_holder) == 1
        assert response_holder[0].status_code == 200

    messages = capture_stall_logs.messages()
    assert len(messages) == 1
    entry = messages[0]
    assert "kind=slow_request " in entry
    assert "GET /work/{item_id}" in entry
    assert "stuck_worker_for_test" in entry
    assert "kind=loop_stall" not in entry
    assert "process pause" not in entry
    assert "/work/42" not in entry


def test_streaming_response_already_started_is_not_reported(capture_stall_logs):
    recorder = StallRecorder(
        enabled=True,
        tick_seconds=0.01,
        stall_threshold_seconds=0.5,
        pause_threshold_seconds=1.0,
        slow_request_threshold_seconds=0.4,
    )
    app = _make_app(recorder)

    @app.get("/stream")
    async def stream():
        async def generate():
            yield "data: first\n\n"
            await asyncio.sleep(0.8)
            yield "data: second\n\n"

        return StreamingResponse(generate(), media_type="text/event-stream")

    with TestClient(app) as client:
        resp = client.get("/stream")
        assert resp.status_code == 200
        assert "first" in resp.text
        assert "second" in resp.text

    assert capture_stall_logs.messages() == []


def test_privacy_omits_path_ids_query_headers_locals_and_source(capture_stall_logs):
    recorder = StallRecorder(
        enabled=True,
        tick_seconds=0.01,
        stall_threshold_seconds=0.5,
        pause_threshold_seconds=1.0,
        slow_request_threshold_seconds=0.04,
    )
    release = threading.Event()

    def privacy_worker_for_test(_account_id: str, _item_id: str) -> int:
        secret_local_token = "SUPER_SECRET_LOCAL_VAR_999"
        sql_query = "SELECT password_hash FROM accounts WHERE id = 'acct-secret-777'"
        release.wait(timeout=2.0)
        return len(secret_local_token) + len(sql_query)

    app = _make_app(recorder)

    @app.get("/accounts/{account_id}/items/{item_id}")
    async def account_item(account_id: str, item_id: str):
        count = await asyncio.to_thread(privacy_worker_for_test, account_id, item_id)
        return {"count": count}

    with TestClient(app) as client:
        response_holder: list[Any] = []

        def run_request() -> None:
            response_holder.append(
                client.get(
                    "/accounts/acct-secret-777/items/item-secret-888"
                    "?token=query-secret-111&email=player@example.com",
                    headers={"Authorization": "Bearer auth-secret-222"},
                )
            )

        req_thread = threading.Thread(target=run_request, daemon=True)
        req_thread.start()

        assert capture_stall_logs.wait_for(
            lambda msgs: any("kind=slow_request " in m for m in msgs),
            timeout=2.0,
        )
        release.set()
        req_thread.join(timeout=2.0)
        assert len(response_holder) == 1
        assert response_holder[0].status_code == 200

    messages = capture_stall_logs.messages()
    assert len(messages) == 1
    combined = "\n".join(messages)
    assert "GET /accounts/{account_id}/items/{item_id}" in combined
    assert "privacy_worker_for_test" in combined
    for forbidden in (
        "acct-secret-777",
        "item-secret-888",
        "query-secret-111",
        "player@example.com",
        "auth-secret-222",
        "Bearer",
        "SUPER_SECRET_LOCAL_VAR_999",
        "secret_local_token",
        "SELECT password_hash",
    ):
        assert forbidden not in combined


def test_rate_limits_and_skipped_counts_with_injected_clock(capture_stall_logs):
    now = [1000.0]

    def clock() -> float:
        return now[0]

    recorder = StallRecorder(
        enabled=True,
        tick_seconds=0.25,
        stall_threshold_seconds=1.0,
        pause_threshold_seconds=1.0,
        slow_request_threshold_seconds=3.0,
        stall_cooldown_seconds=60.0,
        stall_max_per_hour=2,
        slow_request_cooldown_seconds=600.0,
        slow_request_max_per_hour=2,
        budget_window_seconds=3600.0,
        clock=clock,
    )

    def trigger_loop_stall() -> None:
        recorder._last_heartbeat = now[0]
        recorder._last_wake = now[0]
        for _ in range(5):
            now[0] += 0.25
            recorder.check_once()

    def recover_loop() -> None:
        recorder._last_heartbeat = now[0]
        now[0] += 0.25
        recorder.check_once()

    # 1. First loop stall logs normally.
    trigger_loop_stall()
    recover_loop()
    assert len([m for m in capture_stall_logs.messages() if "kind=loop_stall " in m]) == 1
    assert len([m for m in capture_stall_logs.messages() if "kind=loop_stall_end " in m]) == 1
    assert "skipped=" not in capture_stall_logs.messages()[0]

    # 2. Second loop stall within 60s cooldown is skipped (no end line either).
    now[0] += 10.0
    trigger_loop_stall()
    recover_loop()
    assert len([m for m in capture_stall_logs.messages() if "kind=loop_stall " in m]) == 1
    assert len([m for m in capture_stall_logs.messages() if "kind=loop_stall_end " in m]) == 1

    # 3. Process pause within the same shared 60s cooldown is also skipped.
    now[0] += 2.0
    recorder.check_once()
    assert not any("process pause" in m for m in capture_stall_logs.messages())

    # 4. After 60s cooldown, next stall logs and reports skipped=2.
    now[0] += 65.0
    trigger_loop_stall()
    recover_loop()
    stall_entries = [m for m in capture_stall_logs.messages() if "kind=loop_stall " in m]
    assert len(stall_entries) == 2
    assert "skipped=2" in stall_entries[1]

    # 5. Hourly cap (2/hour) blocks another stall even after 60s cooldown.
    now[0] += 65.0
    trigger_loop_stall()
    recover_loop()
    assert len([m for m in capture_stall_logs.messages() if "kind=loop_stall " in m]) == 2

    # 6. After the 1-hour window rolls over, next stall logs with skipped=1.
    now[0] += 3601.0
    trigger_loop_stall()
    recover_loop()
    stall_entries = [m for m in capture_stall_logs.messages() if "kind=loop_stall " in m]
    assert len(stall_entries) == 3
    assert "skipped=1" in stall_entries[2]

    # 7. Separate slow-request budget: 1 per route per 10 min, 2 per hour.
    class _Route:
        def __init__(self, path: str) -> None:
            self.path = path

    def trigger_slow(path: str) -> None:
        req_id = recorder.begin_request({"method": "GET", "route": _Route(path)})
        now[0] += 3.5
        recorder._last_heartbeat = now[0]
        recorder._last_wake = now[0]
        recorder.check_once()
        recorder.end_request(req_id)

    trigger_slow("/alpha")
    # Same route within 10 minutes -> skipped.
    now[0] += 60.0
    trigger_slow("/alpha")
    # Different route -> allowed and reports skipped=1.
    now[0] += 10.0
    trigger_slow("/beta")
    # Third slow request within the hour -> blocked by hourly cap of 2.
    now[0] += 10.0
    trigger_slow("/gamma")
    # After 1 hour -> allowed and reports skipped=1.
    now[0] += 3601.0
    trigger_slow("/alpha")

    slow_entries = [m for m in capture_stall_logs.messages() if "kind=slow_request " in m]
    assert len(slow_entries) == 3
    assert "GET /alpha" in slow_entries[0]
    assert "skipped=" not in slow_entries[0]
    assert "GET /beta" in slow_entries[1]
    assert "skipped=1" in slow_entries[1]
    assert "GET /alpha" in slow_entries[2]
    assert "skipped=1" in slow_entries[2]


def test_simultaneous_slow_requests_emit_one_entry_with_also_slow(capture_stall_logs):
    now = [2000.0]

    recorder = StallRecorder(
        enabled=True,
        tick_seconds=0.25,
        stall_threshold_seconds=1.0,
        pause_threshold_seconds=1.0,
        slow_request_threshold_seconds=3.0,
        slow_request_cooldown_seconds=600.0,
        slow_request_max_per_hour=20,
        budget_window_seconds=3600.0,
        clock=lambda: now[0],
    )

    class _Route:
        def __init__(self, path: str) -> None:
            self.path = path

    # Five requests on different routes start slightly staggered so /r1 is oldest.
    req_ids = []
    for idx, path in enumerate(("/r1", "/r2", "/r3", "/r4", "/r5")):
        now[0] = 2000.0 + idx * 0.1
        req_ids.append(recorder.begin_request({"method": "GET", "route": _Route(path)}))

    # All five cross the 3s threshold together in one check.
    now[0] = 2004.0
    recorder._last_heartbeat = now[0]
    recorder._last_wake = now[0]
    recorder.check_once()

    entries = [m for m in capture_stall_logs.messages() if "kind=slow_request " in m]
    assert len(entries) == 1
    header = entries[0].splitlines()[0]
    assert 'request="GET /r1"' in header
    assert "also_slow=4" in header
    assert "skipped=" not in header

    for req_id in req_ids:
        recorder.end_request(req_id)

    # Later (within the 10-minute cooldown), one of the other four routes can still be reported.
    now[0] = 2010.0
    later_id = recorder.begin_request({"method": "GET", "route": _Route("/r2")})
    now[0] = 2013.5
    recorder._last_heartbeat = now[0]
    recorder._last_wake = now[0]
    recorder.check_once()
    recorder.end_request(later_id)

    entries = [m for m in capture_stall_logs.messages() if "kind=slow_request " in m]
    assert len(entries) == 2
    header2 = entries[1].splitlines()[0]
    assert 'request="GET /r2"' in header2
    assert "also_slow=" not in header2
    assert "skipped=" not in header2

    # When multiple due routes are all blocked by cooldown, count only one skipped entry.
    now[0] = 2020.0
    b1 = recorder.begin_request({"method": "GET", "route": _Route("/r1")})
    b2 = recorder.begin_request({"method": "GET", "route": _Route("/r2")})
    now[0] = 2023.5
    recorder._last_heartbeat = now[0]
    recorder._last_wake = now[0]
    recorder.check_once()
    recorder.end_request(b1)
    recorder.end_request(b2)
    assert len([m for m in capture_stall_logs.messages() if "kind=slow_request " in m]) == 2

    # Trying a cooled-down route (/r1) before an allowed route (/r3) does not add a skip.
    now[0] = 2030.0
    c1 = recorder.begin_request({"method": "GET", "route": _Route("/r1")})
    now[0] = 2030.1
    c2 = recorder.begin_request({"method": "GET", "route": _Route("/r3")})
    now[0] = 2033.5
    recorder._last_heartbeat = now[0]
    recorder._last_wake = now[0]
    recorder.check_once()
    recorder.end_request(c1)
    recorder.end_request(c2)

    entries = [m for m in capture_stall_logs.messages() if "kind=slow_request " in m]
    assert len(entries) == 3
    header3 = entries[2].splitlines()[0]
    assert 'request="GET /r3"' in header3
    assert "also_slow=1" in header3
    assert "skipped=1" in header3


@pytest.mark.parametrize("off_value", ["0", "false", "off", "no", "FALSE"])
def test_disabled_by_setting_starts_no_thread_or_task(monkeypatch, off_value):
    monkeypatch.delenv("SKIP_LLM_LOAD", raising=False)
    monkeypatch.setenv("MAYOS_STALL_RECORDER", off_value)
    assert is_stall_recorder_enabled() is False

    recorder = StallRecorder()
    app = _make_app(recorder)

    with TestClient(app) as client:
        assert recorder.enabled is False
        assert recorder._heartbeat_task is None
        assert recorder._watcher_thread is None
        assert not any(
            t.name == "mayos-stall-recorder" and t.is_alive()
            for t in threading.enumerate()
        )
        resp = client.get("/fast")
        assert resp.status_code == 200


def test_disabled_when_skip_llm_load_is_true(monkeypatch):
    monkeypatch.setenv("MAYOS_STALL_RECORDER", "true")
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    assert is_stall_recorder_enabled() is False

    recorder = StallRecorder()
    app = _make_app(recorder)

    with TestClient(app) as client:
        assert recorder.enabled is False
        assert recorder._heartbeat_task is None
        assert recorder._watcher_thread is None
        assert client.get("/fast").status_code == 200


def test_shutdown_leaves_no_recorder_thread_running():
    recorder = StallRecorder(enabled=True, tick_seconds=0.01)
    app = _make_app(recorder)

    with TestClient(app) as client:
        assert recorder._watcher_thread is not None
        assert recorder._watcher_thread.is_alive()
        assert recorder._heartbeat_task is not None
        assert client.get("/fast").status_code == 200

    assert recorder._watcher_thread is None
    assert recorder._heartbeat_task is None
    assert not any(
        t.name == "mayos-stall-recorder" and t.is_alive()
        for t in threading.enumerate()
    )


def test_reporting_error_does_not_reach_request_or_stop_watcher(
    capture_stall_logs, monkeypatch
):
    recorder = StallRecorder(
        enabled=True,
        tick_seconds=0.01,
        stall_threshold_seconds=0.5,
        pause_threshold_seconds=1.0,
        slow_request_threshold_seconds=0.04,
        slow_request_cooldown_seconds=0.0,
    )
    real_capture = recorder._capture_stacks
    error_triggered = threading.Event()
    calls = {"count": 0}

    def flaky_capture():
        calls["count"] += 1
        if calls["count"] == 1:
            error_triggered.set()
            raise RuntimeError("simulated stack capture failure")
        return real_capture()

    monkeypatch.setattr(recorder, "_capture_stacks", flaky_capture)

    release_first = threading.Event()
    release_second = threading.Event()

    def first_worker() -> None:
        release_first.wait(timeout=2.0)

    def second_worker() -> None:
        release_second.wait(timeout=2.0)

    app = _make_app(recorder)

    @app.get("/slow-one")
    async def slow_one():
        await asyncio.to_thread(first_worker)
        return {"step": 1}

    @app.get("/slow-two")
    async def slow_two():
        await asyncio.to_thread(second_worker)
        return {"step": 2}

    with TestClient(app) as client:
        # 1. Error inside watcher reporting does not fail the request or stop the watcher.
        first_holder: list[Any] = []
        t1 = threading.Thread(
            target=lambda: first_holder.append(client.get("/slow-one")),
            daemon=True,
        )
        t1.start()
        assert error_triggered.wait(timeout=2.0)
        release_first.set()
        t1.join(timeout=2.0)
        assert len(first_holder) == 1
        assert first_holder[0].status_code == 200
        assert recorder._watcher_thread is not None
        assert recorder._watcher_thread.is_alive()

        # 2. Watcher continues working and reports the next slow request.
        second_holder: list[Any] = []
        t2 = threading.Thread(
            target=lambda: second_holder.append(client.get("/slow-two")),
            daemon=True,
        )
        t2.start()
        assert capture_stall_logs.wait_for(
            lambda msgs: any("GET /slow-two" in m for m in msgs),
            timeout=2.0,
        )
        release_second.set()
        t2.join(timeout=2.0)
        assert len(second_holder) == 1
        assert second_holder[0].status_code == 200

        # 3. Error inside middleware begin_request never reaches the request.
        def broken_begin(_scope: dict[str, Any]) -> int:
            raise RuntimeError("simulated begin_request failure")

        monkeypatch.setattr(recorder, "begin_request", broken_begin)
        assert client.get("/fast").status_code == 200


def _write_fake_task_stat(
    task_root: Any,
    tid: int,
    comm: str,
    utime: int,
    stime: int,
) -> None:
    tid_dir = task_root / str(tid)
    tid_dir.mkdir(parents=True, exist_ok=True)
    # Fields: pid (comm) state ppid..cmajflt(10 fields) utime stime ...
    content = (
        f"{tid} ({comm}) R 1 2 3 4 5 6 7 8 9 10 {utime} {stime} 0 0 20 0 1 0 100\n"
    )
    (tid_dir / "stat").write_text(content, encoding="utf-8")


def test_read_thread_cpu_times_parses_stat_and_handles_edge_cases(tmp_path):
    task_dir = tmp_path / "task"
    _write_fake_task_stat(task_dir, 101, "worker-1", utime=120, stime=30)
    _write_fake_task_stat(task_dir, 102, "pool ) worker (2)", utime=200, stime=50)
    # Thread directory exists during listdir, but stat vanishes before open().
    (task_dir / "103").mkdir(parents=True)
    # Non-numeric entry is ignored.
    (task_dir / "not-a-tid").mkdir(parents=True)

    result = stall_recorder_module._read_thread_cpu_times(task_dir, clk_tck=100.0)
    assert result == {
        101: pytest.approx(1.50),
        102: pytest.approx(2.50),
    }

    assert (
        stall_recorder_module._read_thread_cpu_times(tmp_path / "unreadable-root")
        is None
    )


def test_entry_formats_cpu_by_thread_and_stack_cpu_annotations(monkeypatch):
    recorder = StallRecorder(
        enabled=True,
        clock=lambda: 100.0,
        process_clock=lambda: 5.0,
    )
    recorder._loop_thread_id = 1001
    recorder._last_healthy_cpu = 2.0
    recorder._last_healthy_thread_cpu = {
        2001: 1.00,
        2002: 0.50,
        # 2003 intentionally absent from baseline (new thread counts from 0).
        2004: 2.00,
        2005: 0.00,
        2006: 0.00,
        2007: 1.00,
        9999: 0.10,  # Unknown native thread (not in threading.enumerate()).
    }

    fake_current = {
        2001: 2.43,  # delta 1.43s (uvloop_1, event_loop)
        2002: 1.10,  # delta 0.60s (worker_high)
        2003: 0.80,  # delta 0.80s (new_thread)
        2004: 2.30,  # delta 0.30s (worker_mid)
        2005: 0.12,  # delta 0.12s (worker_low, 6th -> excluded from top 5)
        2006: 0.06,  # delta 0.06s (worker_sixth, 7th -> excluded from top 5, kept on stack)
        2007: 1.04,  # delta 0.04s (worker_below, below 0.05s threshold)
        9999: 1.00,  # delta 0.90s (native)
    }
    monkeypatch.setattr(recorder, "_safe_read_thread_cpu", lambda: fake_current)

    fake_threads = [
        types.SimpleNamespace(ident=1001, native_id=2001, name="uvloop_1"),
        types.SimpleNamespace(ident=1002, native_id=2002, name="worker_high"),
        types.SimpleNamespace(ident=1003, native_id=2003, name="new_thread"),
        types.SimpleNamespace(ident=1004, native_id=2004, name="worker_mid"),
        types.SimpleNamespace(ident=1005, native_id=2005, name="worker_low"),
        types.SimpleNamespace(ident=1006, native_id=2006, name="worker_sixth"),
        types.SimpleNamespace(ident=1007, native_id=2007, name="worker_below"),
    ]
    monkeypatch.setattr(stall_recorder_module.threading, "enumerate", lambda: fake_threads)
    monkeypatch.setattr(
        recorder,
        "_capture_stacks",
        lambda: (
            [
                (1001, "uvloop_1", True, ["svc/app.py:10:handler"]),
                (1002, "worker_high", False, ["svc/work.py:20:run"]),
                (1006, "worker_sixth", False, ["svc/work.py:30:run"]),
                (1007, "worker_below", False, ["svc/work.py:40:idle"]),
            ],
            0,
            0,
        ),
    )

    entry = recorder._format_entry(
        kind="process pause",
        duration_label="lateness",
        duration=1.52,
        now=100.0,
        skipped=0,
    )
    lines = entry.splitlines()
    header = lines[0]

    expected_cpu_field = (
        "cpu_by_thread=["
        "uvloop_1 1.43s, "
        "native 0.90s, "
        "new_thread 0.80s, "
        "worker_high 0.60s, "
        "worker_mid 0.30s"
        "]"
    )
    assert expected_cpu_field in header
    assert header.index("cpu_by_thread=") < header.index("in_flight=")
    assert "worker_low" not in header
    assert "worker_sixth" not in header
    assert "worker_below" not in header

    assert '  thread="uvloop_1" (event_loop) cpu=1.43s:' in lines
    assert '  thread="worker_high" cpu=0.60s:' in lines
    assert '  thread="worker_sixth" cpu=0.06s:' in lines
    assert '  thread="worker_below":' in lines


@pytest.mark.skipif(sys.platform != "linux", reason="Linux /proc/self/task only")
def test_linux_cpu_burning_thread_is_first_in_cpu_by_thread(capture_stall_logs):
    recorder = StallRecorder(
        enabled=True,
        tick_seconds=0.05,
        stall_threshold_seconds=1.0,
        pause_threshold_seconds=1.0,
        slow_request_threshold_seconds=10.0,
        stall_cooldown_seconds=60.0,
    )
    stop_burning = threading.Event()

    def burn_cpu() -> None:
        deadline = time.monotonic() + 10.0
        acc = 1
        while not stop_burning.is_set() and time.monotonic() < deadline:
            for _ in range(1000):
                acc = (acc * 1664525 + 1013904223) & 0xFFFFFFFF

    app = _make_app(recorder)

    @app.get("/burn-cpu")
    async def burn_cpu_route():
        burner = threading.Thread(target=burn_cpu, name="cpu-burner-test", daemon=True)
        burner.start()
        burner.join(timeout=12.0)
        return {"ok": True}

    with TestClient(app) as client:
        response_holder: list[Any] = []
        req_thread = threading.Thread(
            target=lambda: response_holder.append(client.get("/burn-cpu")),
            daemon=True,
        )
        req_thread.start()
        try:
            assert capture_stall_logs.wait_for(
                lambda msgs: any("cpu_by_thread=" in m for m in msgs),
                timeout=8.0,
            )
        finally:
            stop_burning.set()
            req_thread.join(timeout=12.0)
        assert len(response_holder) == 1
        assert response_holder[0].status_code == 200

    matching = [m for m in capture_stall_logs.messages() if "cpu_by_thread=" in m]
    assert matching
    header = matching[0].splitlines()[0]
    assert "cpu_by_thread=[cpu-burner-test " in header


def test_entry_reports_cpu_ended_threads_for_unaccounted_cpu(monkeypatch):
    proc_cpu = [11.50]
    recorder = StallRecorder(
        enabled=True,
        clock=lambda: 200.0,
        process_clock=lambda: proc_cpu[0],
    )
    recorder._last_healthy_cpu = 10.00
    recorder._last_healthy_thread_cpu = {
        3001: 0.20,  # Exited before the current sample.
        3002: 1.00,
        3003: 0.50,
    }
    fake_current: dict[int, float] | None = {
        3002: 1.26,  # delta 0.26s (>= 0.05s)
        3003: 0.54,  # delta 0.04s (< 0.05s, still counted in living total = 0.30s)
    }
    monkeypatch.setattr(recorder, "_safe_read_thread_cpu", lambda: fake_current)
    monkeypatch.setattr(
        stall_recorder_module.threading,
        "enumerate",
        lambda: [
            types.SimpleNamespace(ident=4002, native_id=3002, name="worker_live"),
            types.SimpleNamespace(ident=4003, native_id=3003, name="worker_quiet"),
        ],
    )
    monkeypatch.setattr(recorder, "_capture_stacks", lambda: ([], 0, 0))

    # Process CPU 1.50s, living threads 0.30s -> remainder 1.20s printed after cpu_by_thread.
    header = recorder._format_entry(
        kind="loop_stall",
        duration_label="elapsed",
        duration=1.33,
        now=200.0,
        skipped=0,
    ).splitlines()[0]
    assert "cpu_by_thread=[worker_live 0.26s]" in header
    assert "cpu_ended_threads=1.20s" in header
    assert (
        header.index("cpu_by_thread=")
        < header.index("cpu_ended_threads=")
        < header.index("in_flight=")
    )

    # Remainder of 0.10s (below 0.20s threshold) prints nothing.
    proc_cpu[0] = 10.40
    header_small_rest = recorder._format_entry(
        kind="loop_stall",
        duration_label="elapsed",
        duration=1.33,
        now=200.0,
        skipped=0,
    ).splitlines()[0]
    assert "cpu_by_thread=[worker_live 0.26s]" in header_small_rest
    assert "cpu_ended_threads=" not in header_small_rest

    # Without current sample, nothing is printed.
    proc_cpu[0] = 11.50
    fake_current = None
    header_no_curr = recorder._format_entry(
        kind="loop_stall",
        duration_label="elapsed",
        duration=1.33,
        now=200.0,
        skipped=0,
    ).splitlines()[0]
    assert "cpu_by_thread=" not in header_no_curr
    assert "cpu_ended_threads=" not in header_no_curr

    # Without baseline sample, nothing is printed.
    fake_current = {3002: 1.26, 3003: 0.54}
    recorder._last_healthy_thread_cpu = None
    header_no_prev = recorder._format_entry(
        kind="loop_stall",
        duration_label="elapsed",
        duration=1.33,
        now=200.0,
        skipped=0,
    ).splitlines()[0]
    assert "cpu_by_thread=" not in header_no_prev
    assert "cpu_ended_threads=" not in header_no_prev


def test_gc_callback_header_fields_threshold_baseline_and_lifecycle():
    now = [500.0]
    recorder = StallRecorder(
        enabled=True,
        clock=lambda: now[0],
        process_clock=lambda: 1.0,
    )

    # Below 0.05s threshold: nothing printed.
    recorder._gc_callback("start", {"generation": 0})
    now[0] += 0.03
    recorder._gc_callback("stop", {"generation": 0})
    header_below = recorder._format_entry(
        kind="process pause",
        duration_label="lateness",
        duration=1.2,
        now=now[0],
        skipped=0,
    ).splitlines()[0]
    assert "gc=" not in header_below
    assert "gc_runs=" not in header_below
    assert "gc_longest=" not in header_below

    # Cross threshold with total 0.24s, 3 runs, longest 0.20s in gen2.
    recorder._gc_callback("start", {"generation": 2})
    now[0] += 0.20
    recorder._gc_callback("stop", {"generation": 2})
    recorder._gc_callback("start", {"generation": 1})
    now[0] += 0.01
    recorder._gc_callback("stop", {"generation": 1})

    header_above = recorder._format_entry(
        kind="process pause",
        duration_label="lateness",
        duration=1.2,
        now=now[0],
        skipped=0,
    ).splitlines()[0]
    assert "gc=0.24s gc_runs=3 gc_longest=0.20s/gen2" in header_above
    assert header_above.index("gc=") < header_above.index("in_flight=")

    # Next healthy baseline clears the GC counters.
    recorder._refresh_healthy_baseline()
    header_cleared = recorder._format_entry(
        kind="process pause",
        duration_label="lateness",
        duration=1.2,
        now=now[0],
        skipped=0,
    ).splitlines()[0]
    assert "gc=" not in header_cleared
    assert "gc_runs=" not in header_cleared
    assert "gc_longest=" not in header_cleared

    # Callback lifecycle: present once after two start() calls, gone after stop(),
    # never registered when disabled.
    async def check_lifecycle() -> None:
        live = StallRecorder(enabled=True, tick_seconds=0.05)
        assert live._gc_cb not in gc.callbacks
        try:
            await live.start()
            assert gc.callbacks.count(live._gc_cb) == 1
            await live.start()
            assert gc.callbacks.count(live._gc_cb) == 1
        finally:
            await live.stop()
        assert live._gc_cb not in gc.callbacks

        disabled = StallRecorder(enabled=False, tick_seconds=0.05)
        try:
            await disabled.start()
            assert disabled._gc_cb not in gc.callbacks
        finally:
            await disabled.stop()
        assert disabled._gc_cb not in gc.callbacks

    asyncio.run(check_lifecycle())


def test_sampling_error_still_produces_entry(capture_stall_logs, monkeypatch):
    now = [3000.0]
    recorder = StallRecorder(
        enabled=True,
        tick_seconds=0.25,
        stall_threshold_seconds=1.0,
        pause_threshold_seconds=1.0,
        clock=lambda: now[0],
    )

    def broken_thread_cpu(_task_root: Any = None, _clk_tck: float = 100.0) -> dict[int, float]:
        raise RuntimeError("simulated /proc/self/task read failure")

    def broken_proc_stat() -> Any:
        raise RuntimeError("simulated /proc/stat read failure")

    monkeypatch.setattr(stall_recorder_module, "_read_thread_cpu_times", broken_thread_cpu)
    monkeypatch.setattr(stall_recorder_module, "_read_proc_stat", broken_proc_stat)

    now[0] += 2.0
    recorder.check_once()

    entries = [m for m in capture_stall_logs.messages() if "kind=process pause " in m]
    assert len(entries) == 1
    header = entries[0].splitlines()[0]
    assert "process_cpu=" in header
    assert "in_flight=" in header
    assert "cpu_by_thread=" not in header
    assert "host_steal=" not in header


def _header(capture: _CapturingHandler, kind: str) -> str:
    entries = [m for m in capture.messages() if f"kind={kind} " in m]
    assert len(entries) == 1
    return entries[0].splitlines()[0]


def test_process_pause_reports_counters_and_host_busy(capture_stall_logs, monkeypatch):
    now = [100.0]
    usage = [stall_recorder_module._ProcessUsage(1.0, 2.0, 100, 3, 50, 7)]
    stat = [stall_recorder_module._ProcStatSample(total=1000, iowait=10, steal=0, idle=800)]
    monkeypatch.setattr(stall_recorder_module, "_read_process_usage", lambda: usage[0])
    monkeypatch.setattr(stall_recorder_module, "_read_proc_stat", lambda: stat[0])
    recorder = StallRecorder(enabled=True, tick_seconds=0.25, clock=lambda: now[0])

    usage[0] = stall_recorder_module._ProcessUsage(1.2, 3.1, 900, 5, 60, 47)
    # 100 ticks pass: 60 idle, 10 waiting for the disk, 30 in use.
    stat[0] = stall_recorder_module._ProcStatSample(total=1100, iowait=20, steal=0, idle=860)
    now[0] += 2.0
    recorder.check_once()

    header = _header(capture_stall_logs, "process pause")
    assert "cpu_user=0.20s cpu_system=1.10s page_faults=800/2 switches=10/40" in header
    assert "host_steal=0.0% host_iowait=10.0% host_busy=30.0%" in header


def test_process_pause_tells_a_late_recorder_from_a_stopped_event_loop(capture_stall_logs):
    now = [100.0]
    recorder = StallRecorder(
        enabled=True, tick_seconds=0.25, stall_cooldown_seconds=0.0, clock=lambda: now[0]
    )

    # The event loop kept beating; only the recorder's thread woke late.
    for _ in range(8):
        now[0] += 0.25
        recorder._beat()
    recorder.check_once()
    assert "loop_gap=0.25s" in _header(capture_stall_logs, "process pause")

    # Both stopped, and the event loop ran again just before the recorder.
    capture_stall_logs.records.clear()
    now[0] += 2.0
    recorder._beat()
    recorder.check_once()
    assert "loop_gap=2.00s" in _header(capture_stall_logs, "process pause")


def test_process_pause_reports_a_slow_previous_check(capture_stall_logs, monkeypatch):
    now = [100.0]
    recorder = StallRecorder(enabled=True, tick_seconds=0.25, clock=lambda: now[0])

    def slow_read() -> None:
        now[0] += 1.5

    now[0] += 0.25
    with monkeypatch.context() as patch:
        patch.setattr(recorder, "_safe_read_thread_cpu", slow_read)
        recorder.check_once()
    now[0] += 0.25
    recorder.check_once()

    header = _header(capture_stall_logs, "process pause")
    assert "lateness=1.50s" in header
    assert "last_check=1.50s" in header


def test_slow_request_reports_cpu_since_the_request_started(capture_stall_logs):
    now = [100.0]
    cpu = [10.0]
    recorder = StallRecorder(
        enabled=True,
        tick_seconds=0.25,
        clock=lambda: now[0],
        process_clock=lambda: cpu[0],
    )
    recorder.begin_request({"type": "http", "method": "GET"})

    # Healthy checks keep moving the baseline while the request runs.
    for _ in range(13):
        now[0] += 0.25
        cpu[0] += 0.125
        recorder._beat()
        recorder.check_once()

    header = _header(capture_stall_logs, "slow_request")
    assert "process_cpu=0.00s cpu_since_request_start=1.62s" in header


def test_unreadable_process_counters_still_produce_an_entry(capture_stall_logs, monkeypatch):
    def broken_usage() -> Any:
        raise RuntimeError("simulated counter read failure")

    monkeypatch.setattr(stall_recorder_module, "_read_process_usage", broken_usage)
    now = [100.0]
    recorder = StallRecorder(enabled=True, tick_seconds=0.25, clock=lambda: now[0])
    now[0] += 2.0
    recorder.check_once()

    header = _header(capture_stall_logs, "process pause")
    assert "cpu_user=" not in header
    assert "in_flight=" in header
