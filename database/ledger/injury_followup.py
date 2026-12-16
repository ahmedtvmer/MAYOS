"""Ledger state for the sign-up injury follow-up in chat (#1038).

One row per injury area the Player picked at sign-up. ``step`` says which
fixed question the assistant asked last for that area; the lowest ``position``
still open is the one the Player is answering. ``selected_json`` holds the
movements picked so far, and ``offer_id`` binds the current buttons.

``pause_id`` is set on the row whose doctor said stop training completely: it
names the ``training_pauses`` row that keeps reminders and nudges off until the
Player taps "My doctor cleared me".
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

INJURY_FOLLOWUP_STEPS = ("diagnosed", "stop", "movements", "confirm", "paused", "done")
OPEN_STEPS = ("diagnosed", "stop", "movements", "confirm")

INJURY_FOLLOWUP_DDL = (
    """
    CREATE TABLE IF NOT EXISTS injury_followups (
        area TEXT PRIMARY KEY,
        injury_id TEXT,
        position INTEGER NOT NULL,
        step TEXT NOT NULL CHECK (step IN
            ('diagnosed', 'stop', 'movements', 'confirm', 'paused', 'done')),
        show_all INTEGER NOT NULL DEFAULT 0,
        selected_json TEXT NOT NULL DEFAULT '[]',
        offer_id TEXT,
        language TEXT NOT NULL DEFAULT 'en',
        pause_id TEXT,
        updated_at TEXT NOT NULL
    )
    """,
)


def _row(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    record = dict(row)
    try:
        selected = json.loads(record.pop("selected_json") or "[]")
    except ValueError:
        selected = []
    record["selected"] = selected if isinstance(selected, list) else []
    record["show_all"] = bool(record.get("show_all"))
    return record


class LedgerInjuryFollowupMixin:
    """Reads and writes the injury follow-up rows."""

    def _injury_followup_table_exists(self) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='injury_followups'"
        ).fetchone() is not None

    def start_injury_followups(
        self, areas: list[tuple[str, str | None]], language: str
    ) -> None:
        """Queues one row per ``(area, injury_id)``; areas already queued keep their row."""
        now = datetime.now(UTC).isoformat()
        with self.ledger_transaction():
            for position, (area, injury_id) in enumerate(areas):
                self.conn.execute(
                    "INSERT OR IGNORE INTO injury_followups "
                    "(area, injury_id, position, step, language, updated_at) "
                    "VALUES (?, ?, ?, 'diagnosed', ?, ?)",
                    (area, injury_id, position, language, now),
                )

    def list_injury_followups(self) -> list[dict[str, Any]]:
        if not self._injury_followup_table_exists():
            return []
        rows = self.conn.execute(
            "SELECT * FROM injury_followups ORDER BY position, area"
        ).fetchall()
        return [record for row in rows if (record := _row(row)) is not None]

    def update_injury_followup(self, area: str, **values: Any) -> None:
        allowed = {"step", "show_all", "selected", "offer_id", "language", "pause_id"}
        unknown = set(values) - allowed
        if unknown:
            raise ValueError(f"Unknown injury follow-up fields: {sorted(unknown)}")
        columns: list[str] = []
        params: list[Any] = []
        for name, value in values.items():
            if name == "selected":
                columns.append("selected_json = ?")
                params.append(json.dumps(list(value), ensure_ascii=False))
            elif name == "show_all":
                columns.append("show_all = ?")
                params.append(1 if value else 0)
            else:
                columns.append(f"{name} = ?")
                params.append(value)
        columns.append("updated_at = ?")
        params.append(datetime.now(UTC).isoformat())
        params.append(area)
        self.conn.execute(
            f"UPDATE injury_followups SET {', '.join(columns)} WHERE area = ?", params
        )
        self._commit_ledger()

    def injury_followup_injury_ids(self) -> set[str]:
        """Injuries the follow-up owns: the old physician question never asks about them."""
        return {
            str(record["injury_id"])
            for record in self.list_injury_followups()
            if record.get("injury_id")
        }


__all__ = ["INJURY_FOLLOWUP_DDL", "LedgerInjuryFollowupMixin", "OPEN_STEPS"]
