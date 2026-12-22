"""Tests for the in-process stall and slow-request recorder (#1134)."""

from __future__ import annotations

import asyncio
import logging
import threading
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
