"""A ledger update runs once, however many connections open the ledger (#1308).

Each connection here calls the update directly, without the per-process lock in
``DatabaseManager.open_ledger``, so the tests cover separate processes too.
"""

import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

import database.migration_manager as migration_manager
from database.migration_manager import (
    MIGRATION_REGISTRY,
    apply_lazy_migrations,
    get_ledger_schema_version,
    set_ledger_schema_version,
)

START, MIDDLE, TARGET = 85, 86, 87


@pytest.fixture
def ledger(tmp_path):
    path = tmp_path / "users" / "player.db"
    path.parent.mkdir()
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("CREATE TABLE notes (body TEXT)")
    conn.execute("INSERT INTO notes VALUES ('before')")
    set_ledger_schema_version(conn, START)
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def one_time_steps(monkeypatch):
    """Two steps that fail, or add a second row, when they run twice."""

    def add_column(conn):
        conn.execute("ALTER TABLE notes ADD COLUMN mood TEXT")
        time.sleep(0.3)  # Hold the lock while the other connections arrive.

    def add_row(conn):
        conn.execute("INSERT INTO notes (body) VALUES ('from the update')")

    monkeypatch.setitem(MIGRATION_REGISTRY, START, add_column)
    monkeypatch.setitem(MIGRATION_REGISTRY, MIDDLE, add_row)


def update(conn, path, target=TARGET):
    apply_lazy_migrations(conn, "player", path.parent, path.parent.parent / "backups", target_version=target)


def notes(path):
    conn = sqlite3.connect(path)
    try:
        return [row[0] for row in conn.execute("SELECT body FROM notes ORDER BY rowid")]
    finally:
        conn.close()


def snapshots(path):
    return sorted((path.parent.parent / "backups").rglob("*_pre_v*.db"))


def test_connections_opening_together_update_the_ledger_once(ledger, one_time_steps):
    openers = 6
    together = threading.Barrier(openers)

    def open_and_update():
        conn = sqlite3.connect(ledger, timeout=20)
        try:
            together.wait(timeout=10)
            update(conn, ledger)
            return get_ledger_schema_version(conn), conn.in_transaction
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=openers) as pool:
        results = [f.result(timeout=60) for f in [pool.submit(open_and_update) for _ in range(openers)]]

    assert results == [(TARGET, False)] * openers
    assert notes(ledger) == ["before", "from the update"]

    [snapshot] = snapshots(ledger)
    saved = sqlite3.connect(snapshot)
    assert get_ledger_schema_version(saved) == START
    assert saved.execute("SELECT * FROM notes").fetchall() == [("before",)]
    saved.close()


def test_update_continues_from_the_version_the_ledger_has_now(ledger, one_time_steps, monkeypatch):
    read_version = migration_manager.get_ledger_schema_version
    moved = []

    def read_then_let_another_connection_move_it(conn):
        version = read_version(conn)
        if not moved:
            moved.append(True)
            other = sqlite3.connect(ledger)
            update(other, ledger, target=MIDDLE)
            other.close()
        return version

    monkeypatch.setattr(migration_manager, "get_ledger_schema_version", read_then_let_another_connection_move_it)
    conn = sqlite3.connect(ledger)
    update(conn, ledger)

    assert read_version(conn) == TARGET
    conn.close()
    assert notes(ledger) == ["before", "from the update"]


def test_a_failed_update_leaves_the_ledger_as_it_was(ledger, one_time_steps, monkeypatch):
    def fail_midway(conn):
        conn.execute("INSERT INTO notes (body) VALUES ('half done')")
        raise ValueError("boom")

    monkeypatch.setitem(MIGRATION_REGISTRY, MIDDLE, fail_midway)
    conn = sqlite3.connect(ledger)
    with pytest.raises(RuntimeError, match="aborted and reverted"):
        update(conn, ledger)

    assert get_ledger_schema_version(conn) == START
    assert conn.execute("SELECT * FROM notes").fetchall() == [("before",)]
    assert not conn.in_transaction
    conn.close()
    assert len(snapshots(ledger)) == 1


def test_a_failed_update_does_not_undo_another_connections_work(ledger, monkeypatch):
    attempts = []

    def fail_the_first_time(conn):
        attempts.append(True)
        if len(attempts) == 1:
            raise ValueError("boom")

    monkeypatch.setitem(MIGRATION_REGISTRY, START, fail_the_first_time)
    monkeypatch.setitem(MIGRATION_REGISTRY, MIDDLE, lambda conn: None)

    class OvertakenAfterRollback(sqlite3.Connection):
        def rollback(self):
            super().rollback()
            other = sqlite3.connect(ledger)
            update(other, ledger)
            other.execute("INSERT INTO notes VALUES ('saved by the Player')")
            other.commit()
            other.close()

    conn = sqlite3.connect(ledger, factory=OvertakenAfterRollback)
    with pytest.raises(RuntimeError, match="aborted and reverted"):
        update(conn, ledger)

    assert get_ledger_schema_version(conn) == TARGET
    conn.close()
    assert notes(ledger) == ["before", "saved by the Player"]


def test_a_busy_ledger_is_left_alone(ledger, one_time_steps):
    writer = sqlite3.connect(ledger)
    writer.execute("BEGIN IMMEDIATE")
    writer.execute("INSERT INTO notes VALUES ('still saving')")
    conn = sqlite3.connect(ledger, timeout=0.1)
    with pytest.raises(sqlite3.OperationalError, match="locked"):
        update(conn, ledger)
    writer.commit()
    writer.close()

    assert notes(ledger) == ["before", "still saving"]
    update(conn, ledger)
    conn.close()
    assert notes(ledger) == ["before", "still saving", "from the update"]
