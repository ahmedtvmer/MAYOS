"""Health conditions the Player told the assistant about and agreed to save (#1061).

One row per condition key (blood_pressure, diabetes, kidney, liver, anemia,
heart, asthma). ``status`` is ``offered`` while the Yes/No consent question is
open, ``saved`` after Yes; a No deletes the row, so nothing is kept.
``step`` drives the one follow-up for kidney and liver (the doctor's protein
limit), and ``doctor_protein_g`` holds the number the Player gave, if any.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

HEALTH_CONDITIONS_DDL = (
    """
    CREATE TABLE IF NOT EXISTS health_conditions (
        condition TEXT PRIMARY KEY,
        status TEXT NOT NULL CHECK (status IN ('offered', 'saved')),
        step TEXT,
        offer_id TEXT,
        language TEXT NOT NULL DEFAULT 'en',
        doctor_protein_g INTEGER,
        updated_at TEXT NOT NULL
    )
    """,
)


class LedgerHealthConditionsMixin:
    """Reads and writes the saved health conditions."""

    def _health_conditions_table_exists(self) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='health_conditions'"
        ).fetchone() is not None

    def list_health_conditions(self, *, saved_only: bool = True) -> list[dict[str, Any]]:
        if not self._health_conditions_table_exists():
            return []
        query = "SELECT * FROM health_conditions"
        if saved_only:
            query += " WHERE status = 'saved'"
        return [dict(row) for row in self.conn.execute(query + " ORDER BY condition").fetchall()]

    def get_health_condition(self, condition: str) -> dict[str, Any] | None:
        if not self._health_conditions_table_exists():
            return None
        row = self.conn.execute(
            "SELECT * FROM health_conditions WHERE condition = ?", (condition,)
        ).fetchone()
        return dict(row) if row else None

    def upsert_health_condition(self, condition: str, **fields: Any) -> None:
        now = datetime.now(UTC).isoformat()
        current = self.get_health_condition(condition) or {}
        row = {
            "status": current.get("status", "offered"),
            "step": current.get("step"),
            "offer_id": current.get("offer_id"),
            "language": current.get("language", "en"),
            "doctor_protein_g": current.get("doctor_protein_g"),
            **fields,
        }
        with self.ledger_transaction():
            self.conn.execute(
                "INSERT OR REPLACE INTO health_conditions "
                "(condition, status, step, offer_id, language, doctor_protein_g, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (condition, row["status"], row["step"], row["offer_id"], row["language"],
                 row["doctor_protein_g"], now),
            )

    def delete_health_condition(self, condition: str) -> bool:
        if not self._health_conditions_table_exists():
            return False
        with self.ledger_transaction():
            cursor = self.conn.execute("DELETE FROM health_conditions WHERE condition = ?", (condition,))
        return cursor.rowcount > 0


__all__ = ["HEALTH_CONDITIONS_DDL", "LedgerHealthConditionsMixin"]
