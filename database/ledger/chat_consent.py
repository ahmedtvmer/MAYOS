"""The Player's one-time agreement to hosted AI chat (account-wide, #chat consent).

Saved once, on the server, after sign-up (the intake "before we begin" step)
or the first time chat asks; never asked again on any device (Thomas,
2026-12-17). One row; deleted with the ledger.
"""

from __future__ import annotations

from datetime import UTC, datetime

CHAT_CONSENT_DDL = (
    """
    CREATE TABLE IF NOT EXISTS chat_consent (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        acknowledged_at TEXT NOT NULL
    )
    """,
)


class LedgerChatConsentMixin:
    def _chat_consent_table_exists(self) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='chat_consent'"
        ).fetchone() is not None

    def chat_consent_at(self) -> str | None:
        if not self._chat_consent_table_exists():
            return None
        row = self.conn.execute("SELECT acknowledged_at FROM chat_consent WHERE id = 1").fetchone()
        return str(row[0]) if row else None

    def record_chat_consent(self) -> str:
        """Keeps the first time; a repeat changes nothing."""
        existing = self.chat_consent_at()
        if existing:
            return existing
        now = datetime.now(UTC).isoformat()
        with self.ledger_transaction():
            self.conn.execute(
                "INSERT OR IGNORE INTO chat_consent (id, acknowledged_at) VALUES (1, ?)", (now,)
            )
        return now


__all__ = ["CHAT_CONSENT_DDL", "LedgerChatConsentMixin"]
