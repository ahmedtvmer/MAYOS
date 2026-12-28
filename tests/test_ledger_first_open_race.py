"""A new account's ledger is set up by one opener at a time.

Registration creates the ledger file before its schema is complete. A background
sweep that opened the same ledger in that gap took the half-built file for a
legacy one and migrated it from v1 while registration was still creating tables.
Either side could then fail with "database schema has changed", which turned the
sign-up into a server error.
"""

import threading
from concurrent.futures import ThreadPoolExecutor, wait

import database.database_manager as database_manager
from database.migration_manager import CURRENT_LEDGER_SCHEMA_VERSION, get_ledger_schema_version
from service.auth import register_player


def test_a_sweep_waits_for_sign_up_to_finish_a_new_ledger(fresh_store, monkeypatch):
    half_built = threading.Event()
    finish_setup = threading.Event()
    original = database_manager.connect_api_sqlite

    def pause_after_the_first_table(statement: str) -> None:
        if "CREATE TABLE IF NOT EXISTS nutrition_plan_versions" in statement and not half_built.is_set():
            half_built.set()
            finish_setup.wait(timeout=10)

    def traced(*args, **kwargs):
        conn = original(*args, **kwargs)
        conn.set_trace_callback(pause_after_the_first_table)
        return conn

    monkeypatch.setattr(database_manager, "connect_api_sqlite", traced)

    def open_like_the_sweep() -> int:
        assert fresh_store.ledger_exists("new-player")
        with fresh_store.open_ledger("new-player") as ledger:
            return get_ledger_schema_version(ledger.conn)

    with ThreadPoolExecutor(max_workers=2) as pool:
        try:
            sign_up = pool.submit(register_player, fresh_store, "new-player", "correct-horse-1")
            assert half_built.wait(timeout=10)
            sweep = pool.submit(open_like_the_sweep)
            # Give the sweep time to reach the half-built ledger.
            wait([sweep], timeout=0.5)
        finally:
            finish_setup.set()
        assert sign_up.result(timeout=10)["ok"] is True
        assert sweep.result(timeout=10) == CURRENT_LEDGER_SCHEMA_VERSION

    # A brand-new ledger has nothing to migrate, so no pre-migration snapshot exists.
    assert list(fresh_store.backups_dir.rglob("*_pre_v*.db")) == []
    with fresh_store.open_ledger("new-player") as ledger:
        assert ledger.get_password_hash() is not None


def test_setting_up_one_ledger_does_not_block_another(fresh_store):
    fresh_store.open_ledger("first-player").close()
    with fresh_store._ledger_open_locks["first-player"], ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(lambda: fresh_store.open_ledger("second-player").close()).result(timeout=10)
