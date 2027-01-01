"""Facts the chat saved by itself, each with its own Undo (#1341).

One row is one line under an assistant reply. ``asked`` waits for the Player's
yes (health details); ``saved`` can be undone; ``undone`` and ``declined`` stay
so the chat can say the fact was not saved.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from core.food_allergy import meal_note

FactDecision = Literal["yes", "no", "undo"]

#: Ledger schema v92 (#1341).
FACT_UPDATES_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS player_fact_updates ("
    " id TEXT PRIMARY KEY,"
    " user_message_id TEXT NOT NULL,"
    " reply_message_id TEXT NOT NULL,"
    " fact_id TEXT,"
    " text TEXT NOT NULL CHECK (length(text) BETWEEN 1 AND 200),"
    " previous_text TEXT CHECK (previous_text IS NULL OR length(previous_text) BETWEEN 1 AND 200),"
    " state TEXT NOT NULL CHECK (state IN ('asked','saved','undone','declined')),"
    " created_at TEXT NOT NULL,"
    " meal_change_json TEXT"  # schema v93 (#1377): what a yes to a food allergy does to the meals
    ")",
    "CREATE INDEX IF NOT EXISTS idx_player_fact_updates_reply ON player_fact_updates(reply_message_id)",
    "CREATE INDEX IF NOT EXISTS idx_player_fact_updates_message ON player_fact_updates(user_message_id)",
    "CREATE TABLE IF NOT EXISTS player_fact_settings ("
    " id INTEGER PRIMARY KEY CHECK (id = 1),"
    " auto_save INTEGER NOT NULL CHECK (auto_save IN (0, 1)),"
    " updated_at TEXT NOT NULL"
    ")",
)


class FactUpdateConflict(Exception):
    """The fact changed since this line was shown, or the list is full."""

    def __init__(self, reason: Literal["changed", "full"]) -> None:
        super().__init__(reason)
        self.reason = reason


def _item(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"], "text": row["text"],
        "previous_text": row["previous_text"], "state": row["state"],
        "meals": meal_note(_meal_change(row), row["state"]),
    }


def _meal_change(row: Any) -> dict[str, Any] | None:
    return json.loads(row["meal_change_json"]) if row["meal_change_json"] else None


class LedgerFactUpdatesMixin:
    def auto_save_facts(self) -> bool:
        """On until the Player turns it off."""
        row = self.conn.execute("SELECT auto_save FROM player_fact_settings WHERE id = 1").fetchone()
        return row is None or bool(row["auto_save"])

    def set_auto_save_facts(self, enabled: bool) -> bool:
        self.conn.execute(
            "INSERT INTO player_fact_settings (id, auto_save, updated_at) VALUES (1, ?, ?)"
            " ON CONFLICT(id) DO UPDATE SET auto_save = excluded.auto_save, updated_at = excluded.updated_at",
            (int(enabled), datetime.now(UTC).isoformat()),
        )
        self._commit_ledger()
        return enabled

    def latest_user_message_id(self) -> str | None:
        row = self.conn.execute(
            "SELECT id FROM chat_history WHERE role = 'user' ORDER BY created_at DESC, rowid DESC LIMIT 1"
        ).fetchone()
        return str(row["id"]) if row is not None else None

    def has_fact_updates_for(self, user_message_id: str) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM player_fact_updates WHERE user_message_id = ? LIMIT 1", (user_message_id,)
        ).fetchone() is not None

    def add_fact_update(
        self, *, user_message_id: str, reply_message_id: str, text: str, ask: bool,
        replaces_fact_id: str | None = None, meal_change: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Saves the fact (or asks first) and records its line; None when the list is full."""
        from database.ledger.chat import _clean_player_fact

        cleaned = _clean_player_fact(text)
        update_id = str(uuid.uuid4())
        with self.ledger_transaction():
            # Clearing the chat while the check ran takes the reply, and this line, away.
            if self.conn.execute(
                "SELECT 1 FROM chat_history WHERE id = ?", (reply_message_id,)
            ).fetchone() is None:
                return None
            previous = self._fact_text(replaces_fact_id)
            fact_id = replaces_fact_id if previous is not None else None
            if not ask:
                try:
                    fact_id = self._write_fact(fact_id, cleaned)
                except FactUpdateConflict:
                    return None
            self.conn.execute(
                "INSERT INTO player_fact_updates (id, user_message_id, reply_message_id, fact_id, text,"
                " previous_text, state, created_at, meal_change_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (update_id, user_message_id, reply_message_id, fact_id, cleaned, previous,
                 "asked" if ask else "saved", datetime.now(UTC).isoformat(),
                 json.dumps(meal_change) if meal_change is not None else None),
            )
            return _item(self._fact_update(update_id))

    def decide_fact_update(self, update_id: str, decision: FactDecision) -> dict[str, Any] | None:
        """Applies the Player's tap; the same tap twice gives the same answer. None when unknown."""
        with self.ledger_transaction():
            row = self._fact_update(update_id)
            if row is None:
                return None
            state = row["state"]
            fact_id = row["fact_id"]
            if decision == "yes" and state == "asked":
                current = self._fact_text(fact_id)
                if current is not None and current != row["previous_text"]:
                    raise FactUpdateConflict("changed")
                if current is None:
                    # The old fact was deleted meanwhile, so Undo has nothing to bring back.
                    self.conn.execute(
                        "UPDATE player_fact_updates SET previous_text = NULL WHERE id = ?", (update_id,)
                    )
                fact_id = self._write_fact(fact_id, row["text"])
                state = "saved"
            elif decision == "no" and state == "asked":
                state = "declined"
            elif decision == "undo" and state == "saved":
                self._undo_fact(row)
                state = "undone"
            elif (decision, state) not in {
                ("yes", "saved"), ("no", "declined"), ("no", "undone"), ("undo", "undone"), ("undo", "declined"),
            }:
                raise FactUpdateConflict("changed")
            self.conn.execute(
                "UPDATE player_fact_updates SET state = ?, fact_id = ? WHERE id = ?",
                (state, fact_id, update_id),
            )
            return _item(self._fact_update(update_id))

    def fact_update_line(self, update_id: str) -> dict[str, Any] | None:
        row = self._fact_update(update_id)
        return _item(row) if row is not None else None

    def fact_meal_change(self, update_id: str) -> tuple[str, dict[str, Any]] | None:
        """The line's state and what it does to the meals; None when it does nothing (#1377)."""
        row = self._fact_update(update_id)
        change = _meal_change(row) if row is not None else None
        return (row["state"], change) if change is not None else None

    def set_fact_meal_change(self, update_id: str, change: dict[str, Any] | None) -> None:
        self.conn.execute(
            "UPDATE player_fact_updates SET meal_change_json = ? WHERE id = ?",
            (json.dumps(change) if change is not None else None, update_id),
        )
        self._commit_ledger()

    def saved_fact_meal_changes(self, *, except_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT meal_change_json FROM player_fact_updates"
            " WHERE state = 'saved' AND meal_change_json IS NOT NULL AND id != ?", (except_id,)
        ).fetchall()
        return [_meal_change(row) for row in rows]

    def drop_saved_fact_lines(self, fact_id: str) -> None:
        """The Player edited or deleted the fact in its own screen; the chat line no longer holds."""
        self.conn.execute(
            "DELETE FROM player_fact_updates WHERE fact_id = ? AND state = 'saved'", (fact_id,)
        )

    def fact_updates_by_reply(self) -> dict[str, list[dict[str, Any]]]:
        """The lines to show in the chat; a line a later change made outdated is left out."""
        rows = self.conn.execute(
            "SELECT u.id, u.reply_message_id, u.text, u.previous_text, u.state, u.meal_change_json"
            " FROM player_fact_updates u LEFT JOIN player_facts f ON f.id = u.fact_id"
            " WHERE u.state != 'saved' OR f.text = u.text ORDER BY u.created_at, u.rowid"
        ).fetchall()
        lines: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            lines.setdefault(str(row["reply_message_id"]), []).append(_item(row))
        return lines

    def open_fact_question(self) -> dict[str, Any] | None:
        """The one unanswered health question under the newest reply, so a typed yes can answer it."""
        rows = self.conn.execute(
            "SELECT id, text, previous_text, state, meal_change_json FROM player_fact_updates WHERE state = 'asked'"
            " AND reply_message_id = (SELECT id FROM chat_history WHERE role = 'assistant'"
            " ORDER BY created_at DESC, rowid DESC LIMIT 1)"
        ).fetchall()
        return _item(rows[0]) if len(rows) == 1 else None

    def _fact_update(self, update_id: str) -> Any:
        return self.conn.execute(
            "SELECT * FROM player_fact_updates WHERE id = ?", (update_id,)
        ).fetchone()

    def _fact_text(self, fact_id: str | None) -> str | None:
        if fact_id is None:
            return None
        row = self.conn.execute("SELECT text FROM player_facts WHERE id = ?", (fact_id,)).fetchone()
        return str(row["text"]) if row is not None else None

    def _write_fact(self, fact_id: str | None, text: str) -> str:
        """Replaces the fact when it still exists, else adds one."""
        from database.ledger.chat import MAX_PLAYER_FACTS

        now = datetime.now(UTC).isoformat()
        if self._fact_text(fact_id) is not None:
            self.conn.execute(
                "UPDATE player_facts SET text = ?, updated_at = ? WHERE id = ?", (text, now, fact_id)
            )
            return str(fact_id)
        if self.conn.execute("SELECT COUNT(*) FROM player_facts").fetchone()[0] >= MAX_PLAYER_FACTS:
            raise FactUpdateConflict("full")
        new_id = str(uuid.uuid4())
        self.conn.execute(
            "INSERT INTO player_facts (id, text, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (new_id, text, now, now),
        )
        return new_id

    def _undo_fact(self, row: Any) -> None:
        current = self._fact_text(row["fact_id"])
        if current is None:
            return
        if current != row["text"]:
            raise FactUpdateConflict("changed")
        if row["previous_text"] is None:
            self.conn.execute("DELETE FROM player_facts WHERE id = ?", (row["fact_id"],))
        else:
            self._write_fact(row["fact_id"], row["previous_text"])
