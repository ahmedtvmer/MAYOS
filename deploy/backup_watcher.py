"""Keep only active Player ledgers in continuous Litestream replication (ADR 099).

Runs as the ``backup-watcher`` service of ``deploy/compose.server.yaml``. It reads
the data directory without writing to it and controls Litestream only through its
control socket. Every doubt is settled the same way: the ledger keeps replicating.

``MAYOS_BACKUP_WATCHER`` turns it on. Off (the default) starts every stopped ledger
again and stops none.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import logging
import os
import re
import shutil
import socket
import sqlite3
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from enum import IntEnum
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, NamedTuple

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.append(str(BASE_DIR))

from utils.env_flags import env_flag

logger = logging.getLogger("backup_watcher")

IDLE_AFTER_DAYS = 14
SCAN_INTERVAL_SECONDS = 30
START_BATCH_SECONDS = 60
STALE_AFTER_SECONDS = 120
# Each kind of work in a scan gets this long, so a long queue cannot make the page stale.
WORK_SECONDS = 10
# A ledger that was just started again, or could not be stopped, is left alone this long.
STOP_RETRY_SECONDS = 3600
LITESTREAM_TIMEOUT_SECONDS = 15
STATUS_PORT = 8080
# Before 0.5.20 a ledger that changed while stopped could restart without a new
# snapshot, leaving that change out of its replica (Litestream #1616).
MIN_LITESTREAM_VERSION = (0, 5, 20)


class LitestreamError(RuntimeError):
    """Litestream refused a request, could not be reached, or confirmed nothing."""


class Activity(IntEnum):
    """What the catalog says about a ledger; the highest value of its accounts wins."""

    DELETED = 0
    IDLE = 1
    ACTIVE = 2


class StoppedLedger(NamedTuple):
    signature: tuple
    fingerprint: str


class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, socket_path: str, timeout: float):
        super().__init__("localhost", timeout=timeout)
        self._socket_path = socket_path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self._socket_path)


class LitestreamControl:
    """The JSON-over-HTTP API behind ``litestream list|info|sync|stop|start``."""

    def __init__(self, socket_path: str):
        self._socket_path = socket_path

    def version(self) -> str:
        return str(self._request("GET", "/info").get("version", ""))

    def databases(self) -> dict[str, str]:
        """Every database Litestream knows, as path -> ``replicating|open|stopped``."""
        listed = self._request("GET", "/list")["databases"]
        return {str(entry["path"]): str(entry["status"]) for entry in listed}

    def sync(self, path: str) -> dict[str, Any]:
        return self._request("POST", "/sync", {"path": path, "wait": True, "timeout": LITESTREAM_TIMEOUT_SECONDS})

    def stop(self, path: str) -> None:
        self._request("POST", "/stop", {"path": path, "timeout": LITESTREAM_TIMEOUT_SECONDS})

    def start(self, path: str) -> None:
        self._request("POST", "/start", {"path": path, "timeout": LITESTREAM_TIMEOUT_SECONDS})

    def _request(self, method: str, endpoint: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = None if body is None else json.dumps(body)
        # Litestream gives up first, so its answer is not lost to our own timeout.
        connection = _UnixHTTPConnection(self._socket_path, LITESTREAM_TIMEOUT_SECONDS + 5)
        with closing(connection):
            try:
                connection.request(method, endpoint, payload, {"Content-Type": "application/json"})
                response = connection.getresponse()
                raw = response.read()
            except (OSError, http.client.HTTPException) as exc:
                raise LitestreamError(f"{endpoint}: {type(exc).__name__}") from exc
        # Error bodies name the ledger, so only the status code is kept.
        if response.status != http.client.OK:
            raise LitestreamError(f"{endpoint}: HTTP {response.status}")
        try:
            answer = json.loads(raw)
        except ValueError as exc:
            raise LitestreamError(f"{endpoint}: invalid JSON") from exc
        if not isinstance(answer, dict):
            raise LitestreamError(f"{endpoint}: unexpected answer")
        return answer


def read_activity(catalog: Path, today: date) -> dict[str, Activity]:
    """Classify each ledger from ``accounts.last_seen_at``; a missing day counts as active."""
    cutoff = today - timedelta(days=IDLE_AFTER_DAYS)
    with closing(sqlite3.connect(f"{catalog.resolve().as_uri()}?mode=ro", uri=True, timeout=5)) as connection:
        rows = connection.execute("SELECT ledger_id, last_seen_at, status, deleted_at FROM accounts").fetchall()
    ledgers: dict[str, Activity] = {}
    for ledger_id, last_seen_at, status, deleted_at in rows:
        if status == "deleted" or deleted_at is not None:
            activity = Activity.DELETED
        else:
            activity = Activity.IDLE if _is_before(last_seen_at, cutoff) else Activity.ACTIVE
        ledgers[str(ledger_id)] = max(activity, ledgers.get(str(ledger_id), Activity.DELETED))
    return ledgers


def _is_before(last_seen_at: Any, cutoff: date) -> bool:
    try:
        return date.fromisoformat(str(last_seen_at)[:10]) < cutoff
    except ValueError:
        return False


def ledger_fingerprint(path: Path) -> str:
    """Hash a ledger's schema and rows, without Litestream's own ``_litestream_*`` tables.

    File size and the WAL are not enough: SQLite can fold a small edit into the
    ledger without growing it, and removes the WAL when the API closes the file.
    SQLite reads a private copy, because the data directory is read-only here.
    """
    digest = hashlib.sha256()
    with tempfile.TemporaryDirectory(prefix="ledger-") as scratch:
        copy = Path(scratch) / "ledger.db"
        shutil.copyfile(path, copy)
        try:
            shutil.copyfile(f"{path}-wal", f"{copy}-wal")
        except FileNotFoundError:
            pass
        with closing(sqlite3.connect(copy)) as connection:
            connection.text_factory = bytes
            digest.update(repr(connection.execute("PRAGMA user_version").fetchone()).encode())
            schema = connection.execute(
                "SELECT type, name, sql FROM sqlite_master"
                r" WHERE name NOT LIKE '\_litestream\_%' ESCAPE '\' ORDER BY type, name"
            ).fetchall()
            for kind, name, sql in schema:
                digest.update(repr((kind, name, sql)).encode())
                if kind == b"table":
                    quoted = name.decode().replace('"', '""')
                    for row in connection.execute(f'SELECT * FROM "{quoted}"'):
                        digest.update(repr(row).encode())
    return digest.hexdigest()


def _signature(path: Path) -> tuple:
    """Cheap file facts; while they stay equal, the ledger was not written."""
    facts: list[tuple[int, int, int] | None] = []
    for name in (path, Path(f"{path}-wal")):
        try:
            stat = name.stat()
        except FileNotFoundError:
            facts.append(None)
        else:
            facts.append((stat.st_ino, stat.st_size, stat.st_mtime_ns))
    return tuple(facts)


class BackupWatcher:
    """Moves ledgers out of and back into replication, one scan at a time.

    Nothing is kept on disk. After a restart of the watcher, ledgers it finds
    stopped are started, because it can no longer tell whether they changed.
    """

    def __init__(
        self,
        control: Any,
        data_dir: Path,
        *,
        enabled: bool,
        clock: Callable[[], float] = time.monotonic,
        today: Callable[[], date] = lambda: datetime.now(UTC).date(),
    ):
        self._control = control
        self._catalog = data_dir / "catalog.db"
        self._ledgers_dir = data_dir / "users"
        self._enabled = enabled
        self._clock = clock
        self._today = today
        self._stopped: dict[str, StoppedLedger] = {}
        self._keep_until: dict[str, float] = {}
        self._last_start_batch: float | None = None
        self._last_completed_scan: float | None = None

    def is_fresh(self) -> bool:
        completed = self._last_completed_scan
        return completed is not None and self._clock() - completed <= STALE_AFTER_SECONDS

    def run_scan(self) -> bool:
        """Run one scan; a failed one is logged and leaves the status page to go stale."""
        try:
            self._scan()
        except Exception as exc:
            # Only our own messages are known to hold no ledger id.
            detail = str(exc) if isinstance(exc, LitestreamError) else type(exc).__name__
            logger.warning("Scan failed: %s", detail)
            return False
        self._last_completed_scan = self._clock()
        return True

    def _scan(self) -> None:
        ledgers = {
            path: status
            for path, status in self._control.databases().items()
            if Path(path).parent == self._ledgers_dir
        }
        stopped = sorted(path for path, status in ledgers.items() if status == "stopped")
        # A restarted Litestream replicates every ledger again.
        self._stopped = {path: known for path, known in self._stopped.items() if ledgers.get(path) == "stopped"}
        self._keep_until = {path: until for path, until in self._keep_until.items() if path in ledgers}

        if not self._enabled:
            self._start(stopped)
            return

        activity = read_activity(self._catalog, self._today())
        check_deadline = self._clock() + WORK_SECONDS
        self._start_batch([path for path in stopped if self._must_start(path, activity, check_deadline)])
        if self._litestream_can_restart_safely():
            running = sorted(path for path, status in ledgers.items() if status != "stopped")
            self._stop_idle([path for path in running if _activity_of(path, activity) == Activity.IDLE])

    def _must_start(self, path: str, activity: dict[str, Activity], deadline: float) -> bool:
        state = _activity_of(path, activity)
        if state == Activity.DELETED or not Path(path).exists():
            return False
        known = self._stopped.get(path)
        if state == Activity.ACTIVE or known is None:
            return True
        try:
            signature = _signature(Path(path))
            if signature == known.signature:
                return False
            if self._clock() > deadline:
                return False  # The signature still differs, so the next scan looks again.
            if ledger_fingerprint(Path(path)) != known.fingerprint:
                return True
        except (OSError, sqlite3.Error, UnicodeError):
            return True
        # The alert sweep opens ledgers without changing them.
        self._stopped[path] = known._replace(signature=signature)
        return False

    def _start_batch(self, paths: list[str]) -> None:
        now = self._clock()
        waiting = self._last_start_batch is not None and now - self._last_start_batch < START_BATCH_SECONDS
        if not paths or waiting:
            return
        self._last_start_batch = now
        self._start(paths)

    def _start(self, paths: list[str]) -> None:
        deadline = self._clock() + WORK_SECONDS
        started = failed = 0
        for path in paths:
            if self._clock() > deadline:
                break
            try:
                self._control.start(path)
            except LitestreamError:
                # A deleted account's ledger can vanish between the list and here.
                failed += Path(path).exists()
                continue
            started += 1
            self._stopped.pop(path, None)
            self._keep_until[path] = self._clock() + STOP_RETRY_SECONDS
        if started:
            logger.info("Started %d ledger(s) again", started)
        if failed:
            raise LitestreamError(f"{failed} stopped ledger(s) could not be started")

    def _litestream_can_restart_safely(self) -> bool:
        version = self._control.version()
        numbers = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version)
        if numbers and tuple(map(int, numbers.groups())) >= MIN_LITESTREAM_VERSION:
            return True
        logger.warning(
            "Stopping no ledgers: Litestream %s is not known to be %s or newer",
            version or "(no version)",
            ".".join(map(str, MIN_LITESTREAM_VERSION)),
        )
        return False

    def _stop_idle(self, paths: list[str]) -> None:
        deadline = self._clock() + WORK_SECONDS
        stopped = kept = 0
        for path in paths:
            if self._clock() > deadline:
                break
            if self._clock() < self._keep_until.get(path, float("-inf")):
                continue
            try:
                self._stop(path)
                stopped += 1
            except (LitestreamError, OSError, sqlite3.Error, UnicodeError):
                kept += 1
                self._keep_until[path] = self._clock() + STOP_RETRY_SECONDS
        if stopped or kept:
            logger.info("Stopped %d idle ledger(s); %d could not be confirmed and stay on", stopped, kept)

    def _stop(self, path: str) -> None:
        """Stop one ledger, and start it again unless its replica is known to be complete."""
        synced = self._control.sync(path)
        if not 0 < int(synced.get("txid") or 0) <= int(synced.get("replicated_txid") or 0):
            raise LitestreamError("sync confirmed no replica")
        before = ledger_fingerprint(Path(path))
        try:
            # Litestream uploads once more while stopping. A write after that upload
            # shows up as a different fingerprint.
            self._control.stop(path)
            signature = _signature(Path(path))
            after = ledger_fingerprint(Path(path))
            if after != before:
                raise LitestreamError("ledger changed while stopping")
        except Exception:
            # If this fails too, the next scan finds a stopped ledger it does not know.
            self._start([path])
            raise
        self._stopped[path] = StoppedLedger(signature, after)


def _activity_of(path: str, activity: dict[str, Activity]) -> Activity:
    # A ledger without a catalog row, such as a brand-new one, is not known to be idle.
    return activity.get(Path(path).stem, Activity.ACTIVE)


def status_server(watcher: BackupWatcher, address: tuple[str, int]) -> ThreadingHTTPServer:
    """Serve ``ok`` (200) or ``stale`` (503), and nothing else, on every path."""

    class StatusHandler(BaseHTTPRequestHandler):
        timeout = 10

        def do_GET(self) -> None:
            self._answer(with_body=True)

        def do_HEAD(self) -> None:
            self._answer(with_body=False)

        def _answer(self, *, with_body: bool) -> None:
            status, body = (200, b"ok") if watcher.is_fresh() else (503, b"stale")
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if with_body:
                self.wfile.write(body)

        def version_string(self) -> str:
            return "mayos"

        def log_message(self, format: str, *args: Any) -> None:
            """Health checks are not worth a log line each."""

    server = ThreadingHTTPServer(address, StatusHandler)
    server.daemon_threads = True
    return server


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    enabled = env_flag("MAYOS_BACKUP_WATCHER")
    watcher = BackupWatcher(
        LitestreamControl(os.environ["LITESTREAM_SOCKET"]),
        Path(os.environ["MAYOS_DATA_DIR"]),
        enabled=enabled,
    )
    server = status_server(watcher, ("0.0.0.0", STATUS_PORT))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    logger.info("Backup watcher is %s", "on" if enabled else "off: every ledger replicates")
    while True:
        watcher.run_scan()
        time.sleep(SCAN_INTERVAL_SECONDS)


if __name__ == "__main__":
    main()
