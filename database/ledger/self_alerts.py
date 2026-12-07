"""Ledger state for self-coach slip alerts (#741, ADR 127).

One row per signal kind holds that signal's current episode: how bad it is,
whether the lifter dismissed it, and whether the assistant already raised it.
Rows are never deleted, so a resolved episode keeps its history until the
next one replaces it.
"""

from __future__ import annotations

import json
from typing import Any

SELF_ALERTS_DDL = (
    """
    CREATE TABLE IF NOT EXISTS self_alerts (
        kind TEXT PRIMARY KEY,
        episode_key TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('open', 'dismissed', 'resolved')),
        severity REAL NOT NULL,
        dismissed_severity REAL,
        details_json TEXT NOT NULL DEFAULT '{}',
        opened_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        resolved_at TEXT,
        chat_mentioned_at TEXT
    )
    """,
)


def _row(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    record = dict(row)
    try:
        record["details"] = json.loads(record.pop("details_json") or "{}")
    except ValueError:
        record["details"] = {}
    return record


class LedgerSelfAlertsMixin:
    """Ledger-handle surface for self-coach slip alert episodes (#741)."""

    def get_self_alert(self, kind: str) -> dict[str, Any] | None:
        return _row(self.conn.execute("SELECT * FROM self_alerts WHERE kind=?", (kind,)).fetchone())

    def list_self_alerts(self) -> list[dict[str, Any]]:
        return [_row(row) for row in self.conn.execute("SELECT * FROM self_alerts ORDER BY opened_at, kind")]

    def save_self_alert(self, alert: dict[str, Any]) -> None:
        self.conn.execute(
            "INSERT INTO self_alerts (kind, episode_key, state, severity, dismissed_severity, details_json, "
            "opened_at, updated_at, resolved_at, chat_mentioned_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(kind) DO UPDATE SET episode_key=excluded.episode_key, state=excluded.state, "
            "severity=excluded.severity, dismissed_severity=excluded.dismissed_severity, "
            "details_json=excluded.details_json, opened_at=excluded.opened_at, updated_at=excluded.updated_at, "
            "resolved_at=excluded.resolved_at, chat_mentioned_at=excluded.chat_mentioned_at",
            (
                alert["kind"], alert["episode_key"], alert["state"], float(alert["severity"]),
                alert.get("dismissed_severity"), json.dumps(alert.get("details") or {}, ensure_ascii=False),
                alert["opened_at"], alert["updated_at"], alert.get("resolved_at"), alert.get("chat_mentioned_at"),
            ),
        )


__all__ = ["LedgerSelfAlertsMixin", "SELF_ALERTS_DDL"]
