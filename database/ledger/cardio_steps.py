"""The Player's walk step over time, and how each cardio session felt (#1337)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

#: Ledger schema v89 (#1337).
CARDIO_STEPS_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS cardio_step_changes ("
    " id INTEGER PRIMARY KEY AUTOINCREMENT,"
    " from_step INTEGER NOT NULL CHECK (from_step BETWEEN 1 AND 5),"
    " to_step INTEGER NOT NULL CHECK (to_step BETWEEN 1 AND 5),"
    " reason TEXT NOT NULL,"
    " program_version INTEGER,"
    " after_entry_id INTEGER NOT NULL DEFAULT 0,"
    " started_on TEXT NOT NULL,"
    " created_at TEXT NOT NULL"
    ")",
    "CREATE TABLE IF NOT EXISTS session_cardio_feel ("
    " session_id TEXT PRIMARY KEY,"
    " feel TEXT NOT NULL CHECK (feel IN ('easy','right','too_hard')),"
    " logged_at TEXT NOT NULL,"
    " FOREIGN KEY(session_id) REFERENCES workout_sessions(id) ON DELETE CASCADE"
    ")",
)


class LedgerCardioStepsMixin:
    def get_latest_cardio_step_change(self) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT id, from_step, to_step, reason, program_version, after_entry_id, started_on"
            " FROM cardio_step_changes ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return dict(row) if row is not None else None

    def add_cardio_step_change(
        self, *, from_step: int, to_step: int, reason: str, program_version: int | None,
        after_entry_id: int, started_on: str,
    ) -> int:
        cursor = self.conn.execute(
            "INSERT INTO cardio_step_changes"
            " (from_step, to_step, reason, program_version, after_entry_id, started_on, created_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (from_step, to_step, reason, program_version, after_entry_id, started_on,
             datetime.now(UTC).isoformat(timespec="microseconds")),
        )
        self._commit_ledger()
        return int(cursor.lastrowid)

    def log_session_cardio_feel(self, session_id: str, feel: str | None, logged_at: str) -> None:
        if feel is None:
            return
        self.conn.execute(
            "INSERT INTO session_cardio_feel (session_id, feel, logged_at) VALUES (?,?,?)",
            (session_id, feel, logged_at),
        )
        self._commit_ledger()

    def last_cardio_entry_id(self) -> int:
        return int(self.conn.execute(
            "SELECT COALESCE(MAX(id), 0) FROM session_cardio_entries"
        ).fetchone()[0])

    def last_cardio_date(self) -> str | None:
        return self.conn.execute(
            "SELECT MAX(s.session_date) FROM workout_sessions s"
            " JOIN session_cardio_entries c ON c.session_id = s.id"
        ).fetchone()[0]

    def list_treadmill_sessions(
        self, *, after_entry_id: int, from_version: int | None
    ) -> list[dict[str, Any]]:
        """Sessions with treadmill cardio logged after an entry, oldest first.

        ``from_version`` leaves out a late upload trained on an older Program version.
        """
        rows = self.conn.execute(
            "SELECT s.id AS session_id, s.session_date, s.program_version,"
            " MIN(c.id) AS first_entry_id, SUM(c.minutes) AS minutes, f.feel AS feel"
            " FROM session_cardio_entries c"
            " JOIN workout_sessions s ON s.id = c.session_id"
            " LEFT JOIN session_cardio_feel f ON f.session_id = s.id"
            " WHERE c.machine = 'treadmill' AND c.id > ? AND COALESCE(s.program_version, 0) >= ?"
            " GROUP BY s.id ORDER BY s.session_date, MIN(c.id)",
            (after_entry_id, from_version or 0),
        ).fetchall()
        return [dict(row) for row in rows]
