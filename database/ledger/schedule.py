"""LedgerScheduleMixin (database split, #78).

Extracted from DatabaseManager; behaviour is unchanged.
"""

import json
import uuid
from typing import Any


class LedgerScheduleMixin:
    @staticmethod
    def _training_schedule_from_row(row: Any) -> dict[str, Any] | None:
        if row is None:
            return None
        return {
            "schedule_id": str(row["id"]),
            "trainee_id": str(row["trainee_id"]),
            "weekdays": json.loads(row["weekdays"]),
            "timezone": str(row["timezone"]),
            "effective_from": str(row["effective_from"]),
            "created_at": str(row["created_at"]),
        }

    def append_training_schedule(
        self,
        ledger_id: str,
        weekdays: list[int],
        timezone: str,
        effective_from: str,
        now_iso: str,
    ) -> dict[str, Any]:
        """Appends a new effective-dated schedule version; earlier versions are never rewritten."""
        schedule_id = uuid.uuid4().hex
        self.conn.execute(
            "INSERT INTO training_schedules"
            " (id, trainee_id, weekdays, timezone, effective_from, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                schedule_id,
                str(ledger_id),
                json.dumps([int(day) for day in weekdays]),
                str(timezone),
                str(effective_from),
                now_iso,
            ),
        )
        self.conn.commit()
        cursor = self.conn.cursor()
        cursor.execute("SELECT * FROM training_schedules WHERE id = ?", (schedule_id,))
        return self._training_schedule_from_row(cursor.fetchone())

    def _schedule_effective_on(self, ledger_id: str, on_date: str) -> dict[str, Any] | None:
        cursor = self.conn.cursor()
        cursor.execute(
            """
            SELECT * FROM training_schedules
            WHERE trainee_id = ? AND effective_from <= ?
            ORDER BY effective_from DESC, created_at DESC, rowid DESC
            LIMIT 1
        """,
            (str(ledger_id), str(on_date)),
        )
        return self._training_schedule_from_row(cursor.fetchone())

    def get_schedule_effective_on(self, ledger_id: str, on_date: str) -> dict[str, Any] | None:
        """Latest schedule effective on ``on_date`` — attendance for a past date uses it."""
        return self._schedule_effective_on(ledger_id, on_date)

    def list_training_schedules(self, ledger_id: str) -> list[dict[str, Any]]:
        cursor = self.conn.cursor()
        cursor.execute(
            "SELECT * FROM training_schedules WHERE trainee_id = ?"
            " ORDER BY effective_from ASC, created_at ASC, rowid ASC",
            (str(ledger_id),),
        )
        return [self._training_schedule_from_row(row) for row in cursor.fetchall()]

    @staticmethod
    def _training_pause_from_row(row: Any) -> dict[str, Any]:
        moved_to = row["moved_to"] if "moved_to" in row.keys() else None
        return {
            "pause_id": str(row["id"]),
            "trainee_id": str(row["trainee_id"]),
            "starts_on": str(row["starts_on"]),
            "ends_on": str(row["ends_on"]),
            "created_at": str(row["created_at"]),
            "moved_to": str(moved_to) if moved_to is not None else None,
        }

    def schedule_training_pause(
        self,
        ledger_id: str,
        starts_on: str,
        ends_on: str,
        now_iso: str,
        moved_to: str | None = None,
    ) -> dict[str, Any]:
        """Persists one prospective pause; overlap between pauses is allowed."""
        pause_id = uuid.uuid4().hex
        self.conn.execute(
            "INSERT INTO training_pauses (id, trainee_id, starts_on, ends_on, created_at, moved_to)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                pause_id,
                str(ledger_id),
                str(starts_on),
                str(ends_on),
                now_iso,
                str(moved_to) if moved_to is not None else None,
            ),
        )
        self.conn.commit()
        cursor = self.conn.cursor()
        cursor.execute("SELECT * FROM training_pauses WHERE id = ?", (pause_id,))
        return self._training_pause_from_row(cursor.fetchone())

    def end_training_pause(self, pause_id: str, last_day: str) -> None:
        """Ends a pause after ``last_day``; a pause that would end before it starts is removed."""
        self.conn.execute(
            "DELETE FROM training_pauses WHERE id = ? AND starts_on > ?",
            (str(pause_id), str(last_day)),
        )
        self.conn.execute(
            "UPDATE training_pauses SET ends_on = ? WHERE id = ? AND ends_on > ?",
            (str(last_day), str(pause_id), str(last_day)),
        )
        self.conn.commit()

    def cancel_moved_workout(self, ledger_id: str, moved_from: str) -> bool:
        """Removes the move Tomorrow made on ``moved_from`` (#1320); True when there was one.

        Any other pause covering that day stays. The caller owns the transaction.
        """
        cursor = self.conn.execute(
            "DELETE FROM training_pauses WHERE trainee_id = ? AND moved_to IS NOT NULL"
            " AND starts_on = ? AND ends_on = ?",
            (str(ledger_id), str(moved_from), str(moved_from)),
        )
        return cursor.rowcount > 0

    def list_training_pauses(self, ledger_id: str) -> list[dict[str, Any]]:
        cursor = self.conn.cursor()
        cursor.execute(
            "SELECT * FROM training_pauses WHERE trainee_id = ?"
            " ORDER BY starts_on DESC, created_at DESC, rowid DESC",
            (str(ledger_id),),
        )
        return [self._training_pause_from_row(row) for row in cursor.fetchall()]

    def list_active_or_upcoming_training_pauses(
        self, ledger_id: str, on_date: str
    ) -> list[dict[str, Any]]:
        """Pauses still covering or yet to cover ``on_date``, or moved to ``on_date`` or later."""
        from service.attendance import moved_workouts_enabled

        cursor = self.conn.cursor()
        if moved_workouts_enabled():
            cursor.execute(
                "SELECT * FROM training_pauses WHERE trainee_id = ?"
                " AND (ends_on >= ? OR (moved_to IS NOT NULL AND moved_to >= ?))"
                " ORDER BY starts_on ASC, created_at ASC, rowid ASC",
                (str(ledger_id), str(on_date), str(on_date)),
            )
        else:
            cursor.execute(
                "SELECT * FROM training_pauses WHERE trainee_id = ? AND ends_on >= ?"
                " ORDER BY starts_on ASC, created_at ASC, rowid ASC",
                (str(ledger_id), str(on_date)),
            )
        return [self._training_pause_from_row(row) for row in cursor.fetchall()]
