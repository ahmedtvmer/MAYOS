"""Short text notes from physique photo ratings (#1025).

After the assistant rates a physique or progress photo, it saves what it said
as text: the body parts, what looked good, the next focus, its rough rating
if it gave one, and a body-fat range only when the Player asked for one. The
photo itself is never stored (ADR 125). The last ``MAX_PHYSIQUE_NOTES`` stay;
older ones are deleted. The Player sees and deletes them under "What I know
about you"; they go with the ledger when the account is deleted.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

MAX_PHYSIQUE_NOTES = 5
MAX_NOTE_FIELD_CHARS = 300

PHYSIQUE_NOTES_DDL = (
    """
    CREATE TABLE IF NOT EXISTS physique_notes (
        id TEXT PRIMARY KEY,
        created_at TEXT NOT NULL,
        body_parts TEXT NOT NULL DEFAULT '',
        good TEXT NOT NULL DEFAULT '',
        next_focus TEXT NOT NULL DEFAULT '',
        rating TEXT,
        body_fat_range TEXT
    )
    """,
)

_FIELDS = ("body_parts", "good", "next_focus", "rating", "body_fat_range")


def _clean(value: Any) -> str:
    return " ".join(str(value or "").split())[:MAX_NOTE_FIELD_CHARS]


class LedgerPhysiqueNotesMixin:
    """Reads and writes the physique notes."""

    def _physique_notes_table_exists(self) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='physique_notes'"
        ).fetchone() is not None

    def add_physique_note(self, note: dict[str, Any], *, now: datetime | None = None) -> str | None:
        """Saves one note and keeps only the newest five; None without content."""
        values = {field: _clean(note.get(field)) for field in _FIELDS}
        if not (values["good"] or values["next_focus"] or values["rating"]):
            return None
        note_id = uuid.uuid4().hex
        created = (now or datetime.now(UTC)).isoformat()
        with self.ledger_transaction():
            self.conn.execute(
                "INSERT INTO physique_notes "
                "(id, created_at, body_parts, good, next_focus, rating, body_fat_range) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (note_id, created, values["body_parts"], values["good"], values["next_focus"],
                 values["rating"] or None, values["body_fat_range"] or None),
            )
            self.conn.execute(
                "DELETE FROM physique_notes WHERE id NOT IN ("
                "SELECT id FROM physique_notes ORDER BY created_at DESC, rowid DESC LIMIT ?)",
                (MAX_PHYSIQUE_NOTES,),
            )
        return note_id

    def list_physique_notes(self) -> list[dict[str, Any]]:
        """Newest first."""
        if not self._physique_notes_table_exists():
            return []
        rows = self.conn.execute(
            "SELECT id, created_at, body_parts, good, next_focus, rating, body_fat_range "
            "FROM physique_notes ORDER BY created_at DESC, rowid DESC"
        ).fetchall()
        return [dict(row) for row in rows]

    def delete_physique_note(self, note_id: str) -> bool:
        if not self._physique_notes_table_exists():
            return False
        with self.ledger_transaction():
            cursor = self.conn.execute("DELETE FROM physique_notes WHERE id = ?", (str(note_id),))
        return cursor.rowcount > 0


__all__ = ["MAX_PHYSIQUE_NOTES", "PHYSIQUE_NOTES_DDL", "LedgerPhysiqueNotesMixin"]
