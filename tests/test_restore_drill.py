import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from database.backup import CATALOG_SNAPSHOT_NAME, LEDGERS_SUBDIR
from scripts.restore_drill import main, run_drill


def _database(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE sample (value TEXT)")
        connection.execute("INSERT INTO sample VALUES (?)", (value,))


def test_daily_restore_drill_checks_fixture_catalog_and_each_ledger(tmp_path):
    snapshot = tmp_path / "backups" / "daily" / "20261101"
    _database(snapshot / CATALOG_SNAPSHOT_NAME, "catalog")
    _database(snapshot / LEDGERS_SUBDIR / "alice.db", "alice")
    _database(snapshot / LEDGERS_SUBDIR / "bob-123abc.db", "bob")

    report = run_drill(
        tmp_path / "scratch",
        source="daily",
        backups_dir=tmp_path / "backups",
        live_data_dir=tmp_path / "live",
    )

    assert report["count"] == 3
    assert [result for _, result, _ in report["results"]] == ["ok", "ok", "ok"]
    assert all(size > 0 for _, _, size in report["results"])
    assert report["duration"] >= 0


@pytest.mark.parametrize("target_kind", ["live", "contains-db"])
def test_restore_drill_refuses_live_or_mayos_data_directory(tmp_path, target_kind):
    live = tmp_path / "live"
    live.mkdir()
    target = live if target_kind == "live" else tmp_path / "has-data"
    if target_kind == "contains-db":
        _database(target / "users" / "alice.db", "live")

    with pytest.raises(ValueError, match="Refusing restore target"):
        run_drill(
            target,
            source="daily",
            backups_dir=tmp_path / "backups",
            live_data_dir=live,
        )


def _players_fixture(tmp_path):
    """A daily snapshot and the live directory it came from, with one active and one idle Player."""
    snapshot = tmp_path / "backups" / "daily" / "20261101"
    live = tmp_path / "live"
    _database(snapshot / CATALOG_SNAPSHOT_NAME, "catalog")
    with sqlite3.connect(snapshot / CATALOG_SNAPSHOT_NAME) as connection:
        connection.execute("CREATE TABLE accounts (ledger_id TEXT, last_seen_at TEXT, status TEXT, deleted_at TEXT)")
        connection.executemany(
            "INSERT INTO accounts VALUES (?, ?, 'active', NULL)",
            [("active", datetime.now(UTC).date().isoformat()), ("idle", "2026-01-01")],
        )
    for name in ("active", "idle"):
        _database(snapshot / LEDGERS_SUBDIR / f"{name}.db", name)
        _database(live / "users" / f"{name}.db", name)
    arguments = [
        str(tmp_path / "scratch"), "--source", "daily", "--check-players",
        "--backups-dir", str(tmp_path / "backups"), "--live-data-dir", str(live),
    ]
    return snapshot, live, arguments


def _add_row(path: Path) -> None:
    with sqlite3.connect(path) as connection:
        connection.execute("INSERT INTO sample VALUES ('newer')")


def test_player_check_passes_when_only_the_active_ledger_is_ahead(tmp_path, capsys):
    _, live, arguments = _players_fixture(tmp_path)
    _add_row(live / "users" / "active.db")

    assert main(arguments) == 0

    output = capsys.readouterr().out
    assert "Active Player ledgers: 1 restored, 0 missing, 1 differ" in output
    assert "Idle Player ledgers: 1 restored, 0 missing, 0 differ" in output


def test_player_check_fails_when_an_idle_ledger_differs(tmp_path):
    _, live, arguments = _players_fixture(tmp_path)
    _add_row(live / "users" / "idle.db")
    assert main(arguments) == 1


@pytest.mark.parametrize("name", ["active", "idle"])
def test_player_check_fails_when_a_ledger_was_not_restored(tmp_path, name):
    snapshot, _, arguments = _players_fixture(tmp_path)
    (snapshot / LEDGERS_SUBDIR / f"{name}.db").unlink()
    assert main(arguments) == 1


def test_player_check_needs_an_active_and_an_idle_player(tmp_path):
    _, live, arguments = _players_fixture(tmp_path)
    (live / "users" / "idle.db").unlink()
    with pytest.raises(SystemExit):
        main(arguments)
