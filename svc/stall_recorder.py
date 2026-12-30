"""In-process stall and slow-request recorder (#1134).

Standard-library only. Observes event-loop stalls, whole-process pauses, and
slow HTTP requests before response headers are sent, logging privacy-safe
thread stacks (file, line, function only) as WARNING records.
"""

from __future__ import annotations

import asyncio
import gc
import itertools
import logging
import os
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, NamedTuple

try:
    import resource
except ImportError:  # Windows
    resource = None

logger = logging.getLogger(__name__)

_DISABLED_VALUES = frozenset({"0", "false", "off", "no"})
_HTTP_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})
_APP_ROOT = str(Path(__file__).resolve().parents[1]).replace("\\", "/").rstrip("/") + "/"
_APP_ROOT_LOWER = _APP_ROOT.lower()
_IS_WINDOWS = os.name == "nt"
_PROC_TASK_ROOT = "/proc/self/task"
_THREAD_CPU_THRESHOLD_SECONDS = 0.05
_ENDED_THREADS_CPU_THRESHOLD_SECONDS = 0.20
_MAX_CPU_THREADS = 5
_GC_THRESHOLD_SECONDS = 0.05


def _get_clk_tck() -> float:
    try:
        tck = os.sysconf("SC_CLK_TCK")
        if tck > 0:
            return float(tck)
    except (AttributeError, ValueError, OSError):
        pass
    return 100.0


_CLK_TCK = _get_clk_tck()


def is_stall_recorder_enabled() -> bool:
    """Return True unless disabled by SKIP_LLM_LOAD or MAYOS_STALL_RECORDER."""
    if os.getenv("SKIP_LLM_LOAD") == "true":
        return False
    raw = os.getenv("MAYOS_STALL_RECORDER")
    if raw is None:
        return True
    return raw.strip().lower() not in _DISABLED_VALUES


def _shorten_path(filename: str) -> str:
    """Shorten a frame filename to start at the app folder or package name."""
    norm = filename.replace("\\", "/")
    if _IS_WINDOWS:
        if norm.lower().startswith(_APP_ROOT_LOWER):
            return norm[len(_APP_ROOT):]
    elif norm.startswith(_APP_ROOT):
        return norm[len(_APP_ROOT):]

    for marker in ("/site-packages/", "/dist-packages/"):
        idx = norm.rfind(marker)
        if idx != -1:
            return norm[idx + len(marker):]

    lower = norm.lower()
    lib_py = lower.rfind("/lib/python")
    if lib_py != -1:
        after = norm[lib_py + len("/lib/python"):]
        slash = after.find("/")
        if slash != -1:
            return after[slash + 1:]

    win_lib = lower.rfind("/lib/")
    if win_lib != -1:
        return norm[win_lib + len("/lib/"):]

    parts = [p for p in norm.split("/") if p]
    if len(parts) > 3:
        return "/".join(parts[-3:])
    return norm


def _route_template(scope: dict[str, Any]) -> str:
    """Return the matched FastAPI route template, or '<unmatched>'."""
    route_obj = scope.get("route")
    route = getattr(route_obj, "path", None)
    if isinstance(route, str) and route.startswith("/"):
        return route
    return "<unmatched>"


def _safe_method(scope: dict[str, Any]) -> str:
    method = scope.get("method")
    if isinstance(method, str) and method in _HTTP_METHODS:
        return method
    return "OTHER"


@dataclass(frozen=True)
class _ProcStatSample:
    total: int
    iowait: int
    steal: int
    idle: int


def _read_proc_stat() -> _ProcStatSample | None:
    """Read aggregate CPU jiffies from Linux /proc/stat; None if unreadable."""
    try:
        with open("/proc/stat", "r", encoding="ascii") as handle:
            line = handle.readline()
    except OSError:
        return None
    parts = line.split()
    if len(parts) < 6 or parts[0] != "cpu":
        return None
    try:
        values = [int(item) for item in parts[1:]]
    except ValueError:
        return None
    # guest (index 8) and guest_nice (index 9) are already counted in user/nice.
    total = sum(values[:8])
    iowait = values[4]
    steal = values[7] if len(values) > 7 else 0
    return _ProcStatSample(total=total, iowait=iowait, steal=steal, idle=values[3])


def _proc_stat_shares(
    prev: _ProcStatSample | None,
    curr: _ProcStatSample | None,
) -> tuple[float, float, float] | None:
    """Return the host's (steal, iowait, busy) percentages between two samples."""
    if prev is None or curr is None:
        return None
    delta_total = curr.total - prev.total
    if delta_total <= 0:
        return None
    steal_pct = max(0.0, 100.0 * (curr.steal - prev.steal) / delta_total)
    iowait_pct = max(0.0, 100.0 * (curr.iowait - prev.iowait) / delta_total)
    unused = (curr.idle - prev.idle) + (curr.iowait - prev.iowait) + (curr.steal - prev.steal)
    busy_pct = min(100.0, max(0.0, 100.0 * (delta_total - unused) / delta_total))
    return steal_pct, iowait_pct, busy_pct


class _ProcessUsage(NamedTuple):
    """Kernel counters for this process; numbers only."""

    user_seconds: float
    system_seconds: float
    minor_faults: int
    major_faults: int
    voluntary_switches: int
    forced_switches: int


def _read_process_usage() -> _ProcessUsage | None:
    if resource is None:
        return None
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return _ProcessUsage(
        usage.ru_utime,
        usage.ru_stime,
        usage.ru_minflt,
        usage.ru_majflt,
        usage.ru_nvcsw,
        usage.ru_nivcsw,
    )


def _read_thread_cpu_times(
    task_root: str | os.PathLike[str] | None = None,
    clk_tck: float = _CLK_TCK,
) -> dict[int, float] | None:
    """Read per-thread CPU seconds from Linux /proc/self/task; None if unreadable."""
    root = _PROC_TASK_ROOT if task_root is None else os.fspath(task_root)
    try:
        entries = os.listdir(root)
    except OSError:
        return None
    result: dict[int, float] = {}
    for entry in entries:
        try:
            tid = int(entry)
        except ValueError:
            continue
        try:
            with open(os.path.join(root, entry, "stat"), "rb") as handle:
                data = handle.read()
        except OSError:
            continue
        rparen = data.rfind(b")")
        if rparen == -1:
            continue
        parts = data[rparen + 1 :].split()
        if len(parts) < 13:
            continue
        try:
            utime = int(parts[11])
            stime = int(parts[12])
        except ValueError:
            continue
        result[tid] = (utime + stime) / clk_tck
    return result


def _thread_cpu_breakdown(
    prev: dict[int, float] | None,
    curr: dict[int, float] | None,
    process_cpu_delta: float,
) -> tuple[dict[int, float], float | None]:
    """Return (deltas >= threshold, unaccounted ended-threads CPU >= 0.20s or None)."""
    if prev is None or curr is None:
        return {}, None
    deltas: dict[int, float] = {}
    living_total = 0.0
    for tid, curr_sec in curr.items():
        delta = max(0.0, curr_sec - prev.get(tid, 0.0))
        living_total += delta
        if delta >= _THREAD_CPU_THRESHOLD_SECONDS:
            deltas[tid] = delta
    ended_cpu = process_cpu_delta - living_total
    if ended_cpu >= _ENDED_THREADS_CPU_THRESHOLD_SECONDS:
        return deltas, ended_cpu
    return deltas, None


def _is_idle_worker(frames: list[tuple[str, str, int]]) -> bool:
    """Return True if a thread is only waiting for work in concurrent.futures."""
    for idx in range(len(frames) - 1, -1, -1):
        path, func, _lineno = frames[idx]
        if path.endswith("concurrent/futures/thread.py"):
            if func != "_worker":
                return False
            for inner_path, _inner_func, _ in frames[idx + 1:]:
                if not (
                    inner_path.endswith("queue.py")
                    or inner_path.endswith("threading.py")
                ):
                    return False
            return True
    return False


class _SharedBudget:
    """Rate limit for loop stalls and whole-process pauses."""

    def __init__(
        self,
        cooldown_seconds: float,
        max_per_window: int,
        window_seconds: float,
    ) -> None:
        self._cooldown = cooldown_seconds
        self._max_per_window = max_per_window
        self._window = window_seconds
        self._recent: deque[float] = deque()
        self._skipped = 0

    def allow(self, now: float) -> tuple[bool, int]:
        cutoff = now - self._window
        while self._recent and self._recent[0] <= cutoff:
            self._recent.popleft()
        if self._recent and (
            (now - self._recent[-1]) < self._cooldown
            or len(self._recent) >= self._max_per_window
        ):
            self._skipped += 1
            return False, 0
        self._recent.append(now)
        skipped = self._skipped
        self._skipped = 0
        return True, skipped


class _SlowRequestBudget:
    """Per-route and hourly rate limit for slow HTTP requests."""

    def __init__(
        self,
        route_cooldown_seconds: float,
        max_per_window: int,
        window_seconds: float,
    ) -> None:
        self._route_cooldown = route_cooldown_seconds
        self._max_per_window = max_per_window
        self._window = window_seconds
        self._recent: deque[float] = deque()
        self._route_last: dict[str, float] = {}
        self._skipped = 0

    def _prune(self, now: float) -> None:
        cutoff = now - self._window
        while self._recent and self._recent[0] <= cutoff:
            self._recent.popleft()
        stale_cutoff = now - max(self._route_cooldown, self._window)
        for key in [k for k, ts in self._route_last.items() if ts <= stale_cutoff]:
            del self._route_last[key]

    def can_allow(self, now: float, route: str) -> bool:
        self._prune(now)
        last_route = self._route_last.get(route)
        if last_route is not None and (now - last_route) < self._route_cooldown:
            return False
        if len(self._recent) >= self._max_per_window:
            return False
        return True

    def consume(self, now: float, route: str) -> int:
        self._prune(now)
        self._recent.append(now)
        self._route_last[route] = now
        skipped = self._skipped
        self._skipped = 0
        return skipped

    def record_skip(self) -> None:
        self._skipped += 1


@dataclass
class _InFlightRequest:
    req_id: int
    method: str
    scope: dict[str, Any]
    started_at: float
    started_cpu: float
    reported: bool = False


class StallRecorder:
    """Watches the event loop, watcher cadence, and in-flight HTTP requests."""

    def __init__(
        self,
        *,
        enabled: bool | None = None,
        tick_seconds: float = 0.25,
        stall_threshold_seconds: float = 1.0,
        pause_threshold_seconds: float = 1.0,
        slow_request_threshold_seconds: float = 3.0,
        stall_cooldown_seconds: float = 60.0,
        stall_max_per_hour: int = 20,
        slow_request_cooldown_seconds: float = 600.0,
        slow_request_max_per_hour: int = 20,
        budget_window_seconds: float = 3600.0,
        max_frames: int = 30,
        max_threads: int = 40,
        max_in_flight_listed: int = 10,
        stop_timeout_seconds: float = 2.0,
        clock: Callable[[], float] = time.monotonic,
        process_clock: Callable[[], float] = time.process_time,
        proc_task_root: str | os.PathLike[str] | None = None,
        logger_instance: logging.Logger | None = None,
    ) -> None:
        self._enabled_override = enabled
        self._enabled = is_stall_recorder_enabled() if enabled is None else enabled
        self._tick_seconds = tick_seconds
        self._stall_threshold = stall_threshold_seconds
        self._pause_threshold = pause_threshold_seconds
        self._slow_request_threshold = slow_request_threshold_seconds
        self._max_frames = max_frames
        self._max_threads = max_threads
        self._max_in_flight_listed = max_in_flight_listed
        self._stop_timeout = stop_timeout_seconds
        self._clock = clock
        self._process_clock = process_clock
        self._proc_task_root = proc_task_root
        self._logger = logger_instance or logger

        self._stall_budget = _SharedBudget(
            cooldown_seconds=stall_cooldown_seconds,
            max_per_window=stall_max_per_hour,
            window_seconds=budget_window_seconds,
        )
        self._slow_budget = _SlowRequestBudget(
            route_cooldown_seconds=slow_request_cooldown_seconds,
            max_per_window=slow_request_max_per_hour,
            window_seconds=budget_window_seconds,
        )

        self._lock = threading.Lock()
        self._id_counter = itertools.count(1)
        self._in_flight: dict[int, _InFlightRequest] = {}

        self._gc_total_seconds = 0.0
        self._gc_total_runs = 0
        self._gc_longest_seconds = 0.0
        self._gc_longest_gen = 0
        self._gc_start: float | None = None
        self._gc_cb = self._gc_callback

        now = self._clock()
        self._last_heartbeat = now
        self._last_wake = now
        self._last_healthy_cpu = self._process_clock()
        self._last_healthy_thread_cpu = self._safe_read_thread_cpu()
        self._last_healthy_stat = self._safe_read_proc_stat()
        self._last_healthy_usage = self._safe_read_process_usage()
        self._longest_loop_gap = 0.0
        self._last_check_seconds = 0.0
        self._last_healthy_gc_seconds = self._gc_total_seconds
        self._last_healthy_gc_runs = self._gc_total_runs
        self._stall_started_at: float | None = None
        self._stall_logged = False

        self._loop_thread_id: int | None = None
        self._watcher_thread_id: int | None = None
        self._heartbeat_task: asyncio.Task[None] | None = None
        self._watcher_thread: threading.Thread | None = None
        self._stop_event = threading.Event()

    @property
    def enabled(self) -> bool:
        return self._enabled

    def begin_request(self, scope: dict[str, Any]) -> int:
        req_id = next(self._id_counter)
        entry = _InFlightRequest(
            req_id=req_id,
            method=_safe_method(scope),
            scope=scope,
            started_at=self._clock(),
            started_cpu=self._process_clock(),
        )
        with self._lock:
            self._in_flight[req_id] = entry
        return req_id

    def end_request(self, req_id: int) -> None:
        with self._lock:
            self._in_flight.pop(req_id, None)

    async def start(self) -> None:
        if self._enabled_override is None:
            self._enabled = is_stall_recorder_enabled()
        if not self._enabled:
            return
        if self._watcher_thread is not None and self._watcher_thread.is_alive():
            return

        now = self._clock()
        self._loop_thread_id = threading.get_ident()
        self._last_heartbeat = now
        self._last_wake = now
        self._gc_start = None
        self._refresh_healthy_baseline()
        self._stall_started_at = None
        self._stall_logged = False
        self._stop_event.clear()

        if self._gc_cb not in gc.callbacks:
            gc.callbacks.append(self._gc_cb)

        self._heartbeat_task = asyncio.create_task(
            self._heartbeat_loop(),
            name="mayos-stall-heartbeat",
        )
        self._watcher_thread = threading.Thread(
            target=self._watcher_loop,
            name="mayos-stall-recorder",
            daemon=True,
        )
        self._watcher_thread.start()

    async def stop(self) -> None:
        try:
            gc.callbacks.remove(self._gc_cb)
        except ValueError:
            pass
        self._gc_start = None

        task = self._heartbeat_task
        self._heartbeat_task = None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

        self._stop_event.set()
        thread = self._watcher_thread
        self._watcher_thread = None
        if thread is not None and thread.is_alive():
            thread.join(timeout=self._stop_timeout)
        self._watcher_thread_id = None

    async def _heartbeat_loop(self) -> None:
        while True:
            self._beat()
            await asyncio.sleep(self._tick_seconds)

    def _beat(self) -> None:
        now = self._clock()
        self._longest_loop_gap = max(self._longest_loop_gap, now - self._last_heartbeat)
        self._last_heartbeat = now

    def _watcher_loop(self) -> None:
        self._watcher_thread_id = threading.get_ident()
        while not self._stop_event.wait(self._tick_seconds):
            try:
                self.check_once()
            except Exception:
                try:
                    self._logger.debug("Stall recorder tick failed", exc_info=True)
                except Exception:
                    pass

    def check_once(self) -> None:
        """Run one watcher inspection cycle (called by the watcher thread)."""
        now = self._clock()
        wake_elapsed = now - self._last_wake
        self._last_wake = now
        lateness = wake_elapsed - self._tick_seconds

        if lateness > self._pause_threshold:
            allowed, skipped = self._stall_budget.allow(now)
            if allowed:
                self._safe_report(
                    kind="process pause",
                    duration_label="lateness",
                    duration=lateness,
                    now=now,
                    skipped=skipped,
                )
            if self._stall_started_at is None:
                self._refresh_healthy_baseline()
        else:
            last_hb = self._last_heartbeat
            hb_age = now - last_hb
            if hb_age > self._stall_threshold:
                if self._stall_started_at is None:
                    self._stall_started_at = last_hb
                    allowed, skipped = self._stall_budget.allow(now)
                    if allowed:
                        if self._safe_report(
                            kind="loop_stall",
                            duration_label="elapsed",
                            duration=hb_age,
                            now=now,
                            skipped=skipped,
                        ):
                            self._stall_logged = True
            else:
                if self._stall_started_at is not None:
                    if self._stall_logged:
                        total = max(0.0, last_hb - self._stall_started_at)
                        if total <= 0.0:
                            total = max(0.0, now - self._stall_started_at)
                        self._safe_emit(
                            f"[STALL_RECORDER] kind=loop_stall_end total_duration={total:.2f}s"
                        )
                    self._stall_started_at = None
                    self._stall_logged = False
                self._refresh_healthy_baseline()

        self._check_slow_requests(now)
        self._last_check_seconds = max(0.0, self._clock() - now)

    def _gc_callback(self, phase: str, info: dict[str, Any]) -> None:
        try:
            if phase == "start":
                self._gc_start = self._clock()
            elif phase == "stop":
                start = self._gc_start
                if start is None:
                    return
                self._gc_start = None
                elapsed = self._clock() - start
                if elapsed < 0.0:
                    elapsed = 0.0
                self._gc_total_seconds += elapsed
                self._gc_total_runs += 1
                if elapsed > self._gc_longest_seconds:
                    self._gc_longest_seconds = elapsed
                    gen = info.get("generation")
                    self._gc_longest_gen = gen if isinstance(gen, int) else -1
        except Exception:
            pass

    def _safe_read_proc_stat(self) -> _ProcStatSample | None:
        try:
            return _read_proc_stat()
        except Exception:
            return None

    def _safe_read_process_usage(self) -> _ProcessUsage | None:
        try:
            return _read_process_usage()
        except Exception:
            return None

    def _safe_read_thread_cpu(self) -> dict[int, float] | None:
        try:
            return _read_thread_cpu_times(self._proc_task_root)
        except Exception:
            return None

    def _snapshot_gc(self) -> tuple[float, int, float, int] | None:
        try:
            gc_seconds = max(0.0, self._gc_total_seconds - self._last_healthy_gc_seconds)
            if gc_seconds < _GC_THRESHOLD_SECONDS:
                return None
            gc_runs = max(0, self._gc_total_runs - self._last_healthy_gc_runs)
            gc_longest = max(0.0, self._gc_longest_seconds)
            gc_longest_gen = self._gc_longest_gen
            return gc_seconds, gc_runs, gc_longest, gc_longest_gen
        except Exception:
            return None

    def _refresh_healthy_baseline(self) -> None:
        self._last_healthy_cpu = self._process_clock()
        self._last_healthy_thread_cpu = self._safe_read_thread_cpu()
        self._last_healthy_stat = self._safe_read_proc_stat()
        self._last_healthy_usage = self._safe_read_process_usage()
        self._longest_loop_gap = 0.0
        self._last_healthy_gc_seconds = self._gc_total_seconds
        self._last_healthy_gc_runs = self._gc_total_runs
        self._gc_longest_seconds = 0.0
        self._gc_longest_gen = 0

    def _check_slow_requests(self, now: float) -> None:
        due: list[tuple[float, str, str, float]] = []
        with self._lock:
            for req in self._in_flight.values():
                if not req.reported:
                    age = now - req.started_at
                    if age > self._slow_request_threshold:
                        req.reported = True
                        due.append(
                            (age, req.method, _route_template(req.scope), req.started_cpu)
                        )

        if not due:
            return

        due.sort(key=lambda item: item[0], reverse=True)
        chosen: tuple[float, str, str, float] | None = None
        for item in due:
            _age, _method, route, _started_cpu = item
            if self._slow_budget.can_allow(now, route):
                chosen = item
                break

        if chosen is None:
            self._slow_budget.record_skip()
            return

        age, method, route, started_cpu = chosen
        skipped = self._slow_budget.consume(now, route)
        also_slow = len(due) - 1
        self._safe_report(
            kind="slow_request",
            duration_label="age",
            duration=age,
            now=now,
            skipped=skipped,
            request_label=f"{method} {route}",
            also_slow=also_slow,
            request_started_cpu=started_cpu,
        )

    def _safe_report(
        self,
        *,
        kind: str,
        duration_label: str,
        duration: float,
        now: float,
        skipped: int,
        request_label: str | None = None,
        also_slow: int = 0,
        request_started_cpu: float | None = None,
    ) -> bool:
        try:
            message = self._format_entry(
                kind=kind,
                duration_label=duration_label,
                duration=duration,
                now=now,
                skipped=skipped,
                request_label=request_label,
                also_slow=also_slow,
                request_started_cpu=request_started_cpu,
            )
            self._logger.warning("%s", message)
            return True
        except Exception:
            try:
                self._logger.debug("Stall recorder report failed", exc_info=True)
            except Exception:
                pass
            return False

    def _safe_emit(self, message: str) -> None:
        try:
            self._logger.warning("%s", message)
        except Exception:
            try:
                self._logger.debug("Stall recorder emit failed", exc_info=True)
            except Exception:
                pass

    def _snapshot_in_flight(self, now: float) -> tuple[int, list[str]]:
        with self._lock:
            items = [
                (now - req.started_at, req.method, _route_template(req.scope))
                for req in self._in_flight.values()
            ]
        total = len(items)
        items.sort(key=lambda row: row[0], reverse=True)
        listed = [
            f"{method} {route} {max(0.0, age):.2f}s"
            for age, method, route in items[: self._max_in_flight_listed]
        ]
        return total, listed

    def _capture_stacks(self) -> tuple[list[tuple[int, str, bool, list[str]]], int, int]:
        raw_frames = sys._current_frames()
        thread_names = {
            t.ident: t.name for t in threading.enumerate() if t.ident is not None
        }
        watcher_tid = self._watcher_thread_id
        loop_tid = self._loop_thread_id

        active: list[tuple[int, str, bool, list[str]]] = []
        idle_count = 0

        for tid, top_frame in raw_frames.items():
            if tid == watcher_tid:
                idle_count += 1
                continue

            collected: list[tuple[str, str, int]] = []
            frame: Any = top_frame
            while frame is not None:
                code = frame.f_code
                collected.append((_shorten_path(code.co_filename), code.co_name, frame.f_lineno))
                frame = frame.f_back
            collected.reverse()

            if _is_idle_worker(collected):
                idle_count += 1
                continue

            trimmed = collected[-self._max_frames :]
            frame_lines = [f"{path}:{lineno}:{func}" for path, func, lineno in trimmed]
            name = thread_names.get(tid, f"Thread-{tid}")
            active.append((tid, name, tid == loop_tid, frame_lines))

        active.sort(key=lambda item: (not item[2], item[1], item[0]))
        truncated = max(0, len(active) - self._max_threads)
        kept = active[: self._max_threads]
        return kept, idle_count, truncated

    def _pause_evidence(
        self, kind: str, now: float, usage: _ProcessUsage | None
    ) -> list[str]:
        """Header fields that tell a frozen machine from work in this process."""
        fields: list[str] = []
        if kind == "process pause":
            loop_gap = max(self._longest_loop_gap, now - self._last_heartbeat)
            fields.append(f"loop_gap={loop_gap:.2f}s")
            fields.append(f"last_check={self._last_check_seconds:.2f}s")
        before = self._last_healthy_usage
        if usage is not None and before is not None:
            delta = _ProcessUsage(*(max(0, new - old) for new, old in zip(usage, before)))
            fields.append(f"cpu_user={delta.user_seconds:.2f}s")
            fields.append(f"cpu_system={delta.system_seconds:.2f}s")
            fields.append(f"page_faults={delta.minor_faults}/{delta.major_faults}")
            fields.append(f"switches={delta.voluntary_switches}/{delta.forced_switches}")
        return fields

    def _format_entry(
        self,
        *,
        kind: str,
        duration_label: str,
        duration: float,
        now: float,
        skipped: int,
        request_label: str | None = None,
        also_slow: int = 0,
        request_started_cpu: float | None = None,
    ) -> str:
        cpu_now = self._process_clock()
        cpu_delta = max(0.0, cpu_now - self._last_healthy_cpu)
        usage = self._safe_read_process_usage()
        curr_thread_cpu = self._safe_read_thread_cpu()
        shares = _proc_stat_shares(self._last_healthy_stat, self._safe_read_proc_stat())
        try:
            thread_cpu_deltas, ended_threads_cpu = _thread_cpu_breakdown(
                self._last_healthy_thread_cpu,
                curr_thread_cpu,
                cpu_delta,
            )
        except Exception:
            thread_cpu_deltas, ended_threads_cpu = {}, None
        gc_summary = self._snapshot_gc()

        native_names: dict[int, str] = {}
        ident_to_native: dict[int, int] = {}
        if thread_cpu_deltas:
            for t in threading.enumerate():
                if t.native_id is not None:
                    native_names[t.native_id] = t.name
                    if t.ident is not None:
                        ident_to_native[t.ident] = t.native_id

        in_flight_count, in_flight_list = self._snapshot_in_flight(now)
        threads, idle_count, truncated_threads = self._capture_stacks()

        parts = [f"[STALL_RECORDER] kind={kind}"]
        if request_label is not None:
            parts.append(f'request="{request_label}"')
        if also_slow > 0:
            parts.append(f"also_slow={also_slow}")
        parts.append(f"{duration_label}={max(0.0, duration):.2f}s")
        parts.append(f"process_cpu={cpu_delta:.2f}s")
        if request_started_cpu is not None:
            request_cpu = max(0.0, cpu_now - request_started_cpu)
            parts.append(f"cpu_since_request_start={request_cpu:.2f}s")
        parts.extend(self._pause_evidence(kind, now, usage))
        if shares is not None:
            steal_pct, iowait_pct, busy_pct = shares
            parts.append(f"host_steal={steal_pct:.1f}%")
            parts.append(f"host_iowait={iowait_pct:.1f}%")
            parts.append(f"host_busy={busy_pct:.1f}%")
        if thread_cpu_deltas:
            ranked = sorted(
                (
                    (delta, native_names.get(native_tid, "native"), native_tid)
                    for native_tid, delta in thread_cpu_deltas.items()
                ),
                key=lambda item: (-item[0], item[1], item[2]),
            )
            top_threads = [
                f"{name} {delta:.2f}s"
                for delta, name, _ in ranked[:_MAX_CPU_THREADS]
            ]
            parts.append("cpu_by_thread=[" + ", ".join(top_threads) + "]")
        if ended_threads_cpu is not None:
            parts.append(f"cpu_ended_threads={ended_threads_cpu:.2f}s")
        if gc_summary is not None:
            gc_seconds, gc_runs, gc_longest, gc_longest_gen = gc_summary
            parts.append(f"gc={gc_seconds:.2f}s")
            parts.append(f"gc_runs={gc_runs}")
            parts.append(f"gc_longest={gc_longest:.2f}s/gen{gc_longest_gen}")
        parts.append(f"in_flight={in_flight_count}")
        if in_flight_list:
            parts.append("[" + ", ".join(in_flight_list) + "]")
        parts.append(f"idle_threads={idle_count}")
        if truncated_threads > 0:
            parts.append(f"truncated_threads={truncated_threads}")
        if skipped > 0:
            parts.append(f"skipped={skipped}")

        lines = [" ".join(parts)]
        for tid, name, is_loop, frame_lines in threads:
            role = " (event_loop)" if is_loop else ""
            native_tid = ident_to_native.get(tid)
            thread_cpu = (
                thread_cpu_deltas.get(native_tid) if native_tid is not None else None
            )
            cpu_part = f" cpu={thread_cpu:.2f}s" if thread_cpu is not None else ""
            lines.append(f'  thread="{name}"{role}{cpu_part}:')
            for frame_line in frame_lines:
                lines.append(f"    {frame_line}")
        return "\n".join(lines)


class StallRecorderMiddleware:
    """Pure ASGI middleware tracking in-flight HTTP requests until response start."""

    def __init__(self, app: Any, recorder: StallRecorder) -> None:
        self.app = app
        self.recorder = recorder

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http" or not self.recorder.enabled:
            await self.app(scope, receive, send)
            return

        req_id: int | None = None
        try:
            req_id = self.recorder.begin_request(scope)
        except Exception:
            logger.debug("Stall recorder begin_request failed", exc_info=True)

        if req_id is None:
            await self.app(scope, receive, send)
            return

        removed = False

        def finish() -> None:
            nonlocal removed
            if not removed:
                removed = True
                try:
                    self.recorder.end_request(req_id)
                except Exception:
                    logger.debug("Stall recorder end_request failed", exc_info=True)

        async def tracked_send(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                finish()
            await send(message)

        try:
            await self.app(scope, receive, tracked_send)
        finally:
            finish()
