"""The backup watcher stops only idle, fully replicated ledgers and starts them again (ADR 099)."""

import http.client
import json
import shutil
import socket
import socketserver
import sqlite3
import tempfile
import threading
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest
import yaml

from deploy.backup_watcher import (
    STALE_AFTER_SECONDS,
    START_BATCH_SECONDS,
    STOP_RETRY_SECONDS,
    BackupWatcher,
    LitestreamControl,
    LitestreamError,
    ledger_fingerprint,
    status_server,
)

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 12, 30)
LONG_AGO = "2026-11-01"


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class FakeLitestream:
    """Litestream as its control socket shows it: names, statuses and answers."""

    def __init__(self):
        self.statuses = {}
        self.running_version = "0.5.21"
        self.calls = []
        self.failing = set()
        self.sync_answer = {"status": "no_change", "txid": 7, "replicated_txid": 7}
        self.while_stopping = lambda path: None

    def restart(self):
        self.statuses = dict.fromkeys(self.statuses, "replicating")

    def version(self):
        return self.running_version

    def databases(self):
        self._call("list")
        return dict(self.statuses)

    def sync(self, path):
        self._call("sync", path)
        return self.sync_answer

    def stop(self, path):
        self.statuses[path] = "stopped"
        self.while_stopping(path)
        self._call("stop", path)

    def start(self, path):
        self._call("start", path)
        self.statuses[path] = "replicating"

    def _call(self, name, path=None):
        self.calls.append((name, path))
        if name in self.failing:
            raise LitestreamError(f"/{name}: HTTP 500")

    def count(self, name):
        return sum(call == name for call, _ in self.calls)


class Server:
    """A data directory, its Litestream and the watcher beside them."""

    def __init__(self, root):
        self.root = root
        (root / "users").mkdir()
        self.clock = FakeClock()
        self.litestream = FakeLitestream()
        with self.catalog() as connection:
            connection.execute(
                "CREATE TABLE accounts (ledger_id TEXT, last_seen_at TEXT, status TEXT, deleted_at TEXT)"
            )
        self.litestream.statuses[str(root / "catalog.db")] = "replicating"
        self.start_watcher()

    def catalog(self):
        return sqlite3.connect(self.root / "catalog.db")

    def start_watcher(self, enabled=True):
        self.watcher = BackupWatcher(
            self.litestream, self.root, enabled=enabled, clock=self.clock, today=lambda: TODAY
        )

    def add_player(self, name, last_seen, *, in_catalog=True):
        path = str(self.root / "users" / f"{name}.db")
        with sqlite3.connect(path) as connection:
            connection.execute("CREATE TABLE program (day TEXT, sets INTEGER)")
            connection.execute("INSERT INTO program VALUES ('push', 3)")
        if in_catalog:
            with self.catalog() as connection:
                connection.execute("INSERT INTO accounts VALUES (?, ?, 'active', NULL)", (name, last_seen))
        self.litestream.statuses[path] = "replicating"
        return path

    def see_player(self, name, day):
        with self.catalog() as connection:
            connection.execute("UPDATE accounts SET last_seen_at = ? WHERE ledger_id = ?", (day, name))

    def scan(self, after=30):
        self.clock.now += after
        return self.watcher.run_scan()

    def status(self, path):
        return self.litestream.statuses[path]


@pytest.fixture
def server(tmp_path):
    return Server(tmp_path)


def edit_program(path):
    """A small edit that leaves no WAL and does not grow the file."""
    before = Path(path).stat().st_size
    connection = sqlite3.connect(path)
    connection.execute("UPDATE program SET sets = sets + 1")
    connection.commit()
    connection.close()
    assert Path(path).stat().st_size == before


def test_idle_ledger_is_stopped_only_after_a_confirmed_sync(server):
    idle = server.add_player("idle", LONG_AGO)
    active = server.add_player("active", TODAY.isoformat())

    assert server.scan()

    assert server.status(idle) == "stopped"
    assert server.status(active) == "replicating"
    assert server.status(str(server.root / "catalog.db")) == "replicating"
    assert server.litestream.calls == [("list", None), ("sync", idle), ("stop", idle)]


@pytest.mark.parametrize(("days_ago", "expected"), [(14, "replicating"), (15, "stopped")])
def test_a_player_is_active_for_fourteen_days(server, days_ago, expected):
    path = server.add_player("player", (TODAY - timedelta(days=days_ago)).isoformat())
    server.scan()
    assert server.status(path) == expected


@pytest.mark.parametrize("last_seen", [None, "", "not a day"])
def test_a_player_with_no_readable_last_visit_keeps_replicating(server, last_seen):
    path = server.add_player("unknown", last_seen)
    assert server.scan()
    assert server.status(path) == "replicating"


@pytest.mark.parametrize(
    "answer",
    [
        {"status": "no_change", "txid": 0, "replicated_txid": 0},
        {"status": "synced", "txid": 7, "replicated_txid": 0},
        {"status": "synced", "txid": 7, "replicated_txid": 6},
        {"status": "synced"},
    ],
)
def test_ledger_without_a_complete_replica_is_never_stopped(server, answer):
    path = server.add_player("idle", LONG_AGO)
    server.litestream.sync_answer = answer

    assert server.scan()

    assert server.status(path) == "replicating"
    assert server.litestream.count("stop") == 0


def test_failed_sync_keeps_the_ledger_and_is_retried_later(server):
    path = server.add_player("idle", LONG_AGO)
    server.litestream.failing = {"sync"}
    assert server.scan()
    assert server.scan()
    assert server.status(path) == "replicating"
    assert server.litestream.count("sync") == 1

    server.litestream.failing = set()
    server.scan(after=STOP_RETRY_SECONDS)
    assert server.status(path) == "stopped"


def test_failed_stop_starts_the_ledger_again(server):
    # Litestream closes the ledger even when its final upload fails.
    path = server.add_player("idle", LONG_AGO)
    server.litestream.failing = {"stop"}
    server.scan()
    assert server.status(path) == "replicating"


def test_ledger_written_while_stopping_is_started_again(server):
    path = server.add_player("idle", LONG_AGO)
    server.litestream.while_stopping = edit_program
    server.scan()
    assert server.status(path) == "replicating"


def test_returning_player_is_replicated_again(server):
    path = server.add_player("player", LONG_AGO)
    server.scan()
    server.see_player("player", TODAY.isoformat())
    server.scan()
    assert server.status(path) == "replicating"


def test_coach_edit_that_does_not_grow_the_file_is_replicated(server):
    path = server.add_player("player", LONG_AGO)
    server.scan()
    edit_program(path)
    server.scan()
    assert server.status(path) == "replicating"

    server.scan()
    assert server.status(path) == "replicating"
    server.scan(after=STOP_RETRY_SECONDS)
    assert server.status(path) == "stopped"


def test_edit_still_in_the_wal_is_replicated(server):
    path = server.add_player("player", LONG_AGO)
    server.scan()
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA wal_autocheckpoint = 0")
        connection.execute("INSERT INTO program VALUES ('pull', 4)")
        connection.commit()
        server.scan()
        assert server.status(path) == "replicating"
    finally:
        connection.close()


def test_opening_a_ledger_without_changing_it_leaves_it_stopped(server):
    # The hourly alert sweep opens every ledger and updates its file date.
    path = server.add_player("player", LONG_AGO)
    server.scan()
    Path(path).touch()
    server.scan()
    server.scan()
    assert server.status(path) == "stopped"
    assert server.litestream.count("start") == 0


def test_starts_are_batched_once_a_minute(server):
    first = server.add_player("first", LONG_AGO)
    second = server.add_player("second", LONG_AGO)
    server.scan()
    server.see_player("first", TODAY.isoformat())
    server.scan()
    server.see_player("second", TODAY.isoformat())
    server.scan(after=START_BATCH_SECONDS / 2)
    assert (server.status(first), server.status(second)) == ("replicating", "stopped")
    server.scan(after=START_BATCH_SECONDS / 2)
    assert server.status(second) == "replicating"


def test_new_player_without_a_catalog_row_is_left_alone(server):
    path = server.add_player("new", None, in_catalog=False)
    assert server.scan()
    assert server.status(path) == "replicating"
    assert server.litestream.calls == [("list", None)]


def test_deleted_account_is_never_started_again(server):
    path = server.add_player("gone", LONG_AGO)
    server.scan()
    with server.catalog() as connection:
        connection.execute("UPDATE accounts SET status = 'deleted', deleted_at = '2026-12-30T10:00:00Z'")
    edit_program(path)
    assert server.scan()
    Path(path).unlink()
    assert server.scan()
    assert server.status(path) == "stopped"
    assert server.litestream.count("start") == 0


def test_ledger_reused_by_a_live_account_follows_the_live_account(server):
    path = server.add_player("reused", TODAY.isoformat())
    with server.catalog() as connection:
        connection.execute("INSERT INTO accounts VALUES ('reused', ?, 'deleted', '2026-11-02')", (LONG_AGO,))
    server.scan()
    assert server.status(path) == "replicating"


def test_restarted_watcher_starts_ledgers_it_does_not_know(server):
    path = server.add_player("idle", LONG_AGO)
    server.scan()
    edit_program(path)
    server.start_watcher()
    server.scan()
    assert server.status(path) == "replicating"


def test_restarted_litestream_is_noticed(server):
    path = server.add_player("idle", LONG_AGO)
    server.scan()
    server.litestream.restart()
    server.scan()
    assert server.status(path) == "stopped"
    assert server.litestream.count("stop") == 2


@pytest.mark.parametrize("version", ["0.5.18", "v0.5.19", "latest", ""])
def test_nothing_is_stopped_on_a_litestream_that_can_lose_changes(server, version):
    path = server.add_player("idle", LONG_AGO)
    server.litestream.running_version = version
    assert server.scan()
    assert server.status(path) == "replicating"
    assert server.litestream.count("stop") == 0


def test_off_starts_every_stopped_ledger_and_stops_none(server):
    paths = [server.add_player(name, LONG_AGO) for name in ("one", "two")]
    server.scan()
    assert [server.status(path) for path in paths] == ["stopped", "stopped"]

    server.start_watcher(enabled=False)
    assert server.scan()
    assert server.scan()
    assert [server.status(path) for path in paths] == ["replicating", "replicating"]
    assert server.litestream.count("stop") == 2


@pytest.mark.parametrize("problem", ["litestream", "catalog", "start"])
def test_a_scan_that_cannot_protect_ledgers_goes_stale(server, problem):
    path = server.add_player("player", LONG_AGO)
    server.scan()
    assert server.watcher.is_fresh()
    if problem == "litestream":
        server.litestream.failing = {"list"}
    elif problem == "catalog":
        (server.root / "catalog.db").write_bytes(b"not a database")
    else:
        server.see_player("player", TODAY.isoformat())
        server.litestream.failing = {"start"}

    assert not server.scan(after=STALE_AFTER_SECONDS + 1)
    assert not server.watcher.is_fresh()
    assert server.status(path) == "stopped"


def test_fingerprint_ignores_litestream_tables(server):
    path = Path(server.add_player("player", LONG_AGO))
    before = ledger_fingerprint(path)
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE _litestream_seq (id INTEGER PRIMARY KEY, seq INTEGER)")
        connection.execute("INSERT INTO _litestream_seq VALUES (1, 1)")
    connection.close()
    assert ledger_fingerprint(path) == before


@pytest.mark.parametrize("method", ["GET", "HEAD"])
def test_status_page_says_only_ok_or_stale(server, method):
    page = status_server(server.watcher, ("127.0.0.1", 0))
    threading.Thread(target=page.serve_forever, daemon=True).start()

    def ask():
        connection = http.client.HTTPConnection("127.0.0.1", page.server_address[1], timeout=5)
        try:
            connection.request(method, "/anything")
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    try:
        assert ask() == (503, b"stale" if method == "GET" else b"")
        server.scan()
        assert ask() == (200, b"ok" if method == "GET" else b"")
        server.clock.now += STALE_AFTER_SECONDS + 1
        assert ask() == (503, b"stale" if method == "GET" else b"")
    finally:
        page.shutdown()
        page.server_close()


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="needs Unix sockets")
def test_control_speaks_litestreams_http_api():
    """Endpoints, bodies and fields as in Litestream's server.go (0.5.18 and 0.5.21)."""
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def _answer(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            requests.append((self.command, self.path, json.loads(body) if body else None))
            status, answer = {
                "/info": (200, {"version": "0.5.21"}),
                "/list": (200, {"databases": [{"path": "/data/users/a.db", "status": "replicating"}]}),
                "/sync": (200, {"status": "synced", "txid": 3, "replicated_txid": 3}),
                "/stop": (500, {"error": "close database: /data/users/a.db"}),
                "/start": (200, {"status": "started", "txid": 3}),
            }[self.path]
            raw = json.dumps(answer).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        do_GET = do_POST = _answer

        def address_string(self):
            return "unix"

        def log_message(self, format, *args):
            pass

    # Unix socket paths are limited to about 100 characters, so not under tmp_path.
    folder = tempfile.mkdtemp(prefix="ls-")
    path = f"{folder}/s.sock"
    fake = socketserver.UnixStreamServer(path, Handler)
    threading.Thread(target=fake.serve_forever, daemon=True).start()
    try:
        control = LitestreamControl(path)
        assert control.version() == "0.5.21"
        assert control.databases() == {"/data/users/a.db": "replicating"}
        assert control.sync("/data/users/a.db")["replicated_txid"] == 3
        control.start("/data/users/a.db")
        with pytest.raises(LitestreamError) as error:
            control.stop("/data/users/a.db")
        assert "users" not in str(error.value)
    finally:
        fake.shutdown()
        fake.server_close()
        shutil.rmtree(folder)

    assert [(method, endpoint) for method, endpoint, _ in requests] == [
        ("GET", "/info"), ("GET", "/list"), ("POST", "/sync"), ("POST", "/start"), ("POST", "/stop"),
    ]
    assert requests[2][2] == {"path": "/data/users/a.db", "wait": True, "timeout": 15}
    with pytest.raises(LitestreamError):
        LitestreamControl(path).databases()


def test_compose_keeps_the_watcher_off_capped_and_read_only():
    compose = yaml.safe_load((ROOT / "deploy" / "compose.server.yaml").read_text(encoding="utf-8"))
    services = compose["services"]
    watcher = services["backup-watcher"]
    assert watcher["environment"]["MAYOS_BACKUP_WATCHER"] == "${MAYOS_BACKUP_WATCHER:-off}"
    assert watcher["mem_limit"] == "192m"
    data_mounts = [mount for mount in watcher["volumes"] if isinstance(mount, dict)]
    assert [(mount["target"], mount["read_only"]) for mount in data_mounts] == [("/data", True)]

    config = yaml.safe_load((ROOT / "deploy" / "litestream.yml").read_text(encoding="utf-8"))
    assert config["socket"] == {"enabled": True, "path": watcher["environment"]["LITESTREAM_SOCKET"]}
    sharing = {
        name for name, service in services.items()
        if any(str(mount).startswith("litestream-control:") for mount in service.get("volumes", []))
    }
    assert sharing == {"litestream", "backup-watcher"}
