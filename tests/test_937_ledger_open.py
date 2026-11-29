"""#937: opening an already set-up ledger runs no schema DDL.

Production ran about 100 database writes per request, reads included, because
every ledger open re-ran the migrations, the full CREATE ... IF NOT EXISTS
schema and the backup prune. They now run once per ledger per process, and again
whenever the ledger's user_version is not the current one.
"""

import sqlite3

import database.database_manager as database_manager
from database.migration_manager import CURRENT_LEDGER_SCHEMA_VERSION


def _traced_opens(monkeypatch):
    statements: list[str] = []
    original = database_manager.connect_api_sqlite

    def traced(*args, **kwargs):
        conn = original(*args, **kwargs)
        conn.set_trace_callback(statements.append)
        return conn

    monkeypatch.setattr(database_manager, "connect_api_sqlite", traced)
    return statements


def _schema_ddl(statements):
    return [s for s in statements if "CREATE TABLE" in s.upper() or "CREATE INDEX" in s.upper()]


def test_a_second_open_runs_no_schema_ddl(fresh_store, monkeypatch):
    statements = _traced_opens(monkeypatch)
    with fresh_store.open_ledger("perf-937") as ledger:
        ledger.upsert_player_profile({"age": 30})
    assert _schema_ddl(statements)  # the first open sets the ledger up

    statements.clear()
    with fresh_store.open_ledger("perf-937") as ledger:
        assert ledger.get_player_profile()["age"] == 30

    assert _schema_ddl(statements) == []


def test_a_ledger_behind_the_current_version_still_migrates(fresh_store, monkeypatch):
    with fresh_store.open_ledger("perf-937") as ledger:
        ledger.upsert_player_profile({"age": 30})
    path = fresh_store.ledgers_dir / "perf-937.db"
    with sqlite3.connect(path) as conn:
        conn.execute(f"PRAGMA user_version = {CURRENT_LEDGER_SCHEMA_VERSION - 1}")
    statements = _traced_opens(monkeypatch)

    with fresh_store.open_ledger("perf-937") as ledger:
        assert ledger.get_player_profile()["age"] == 30

    assert _schema_ddl(statements)
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == CURRENT_LEDGER_SCHEMA_VERSION


def test_a_missing_table_at_the_current_version_is_recreated(fresh_store):
    with fresh_store.open_ledger("perf-937") as ledger:
        ledger.set_assistant_memory("preferred_name", "Omar")
    path = fresh_store.ledgers_dir / "perf-937.db"
    with sqlite3.connect(path) as conn:
        conn.execute("DROP TABLE assistant_memory")

    with fresh_store.open_ledger("perf-937") as ledger:
        assert ledger.get_assistant_memory() == {}  # the table is back, empty


def test_a_recreated_ledger_is_set_up_again(fresh_store):
    with fresh_store.open_ledger("perf-937") as ledger:
        ledger.upsert_player_profile({"age": 30})
    path = fresh_store.ledgers_dir / "perf-937.db"
    for suffix in ("", "-wal", "-shm"):
        candidate = path.with_name(path.name + suffix)
        if candidate.exists():
            candidate.unlink()

    with fresh_store.open_ledger("perf-937") as ledger:
        assert ledger.get_player_profile() is None  # fresh, empty, and every table exists
        ledger.upsert_player_profile({"age": 31})
        assert ledger.get_player_profile()["age"] == 31
