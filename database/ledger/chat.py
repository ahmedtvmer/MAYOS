"""Player chat history, keyword search, and assistant preference persistence."""

import json
import re
import sqlite3
import uuid
from datetime import UTC, date, datetime, timedelta
from difflib import SequenceMatcher
from typing import Any

from database.ledger.assistant_feedback import (
    ASSISTANT_FEEDBACK_ROW_DISPOSABLE_PREDICATE,
)

from agent.chat_markers import is_session_pointer_text
from agent.reply_actions import sanitize_reply_actions

MAX_PLAYER_FACTS = 50
MAX_PLAYER_FACT_CHARS = 200
PLAYER_FACT_OFFER_SECONDS = 1800


def _clean_player_fact(text: str) -> str:
    cleaned = " ".join(str(text or "").split())
    if not cleaned or len(cleaned) > MAX_PLAYER_FACT_CHARS:
        raise ValueError("A Player fact must be between 1 and 200 characters.")
    return cleaned
from core.arabic import normalize_arabic_text

MAX_CHAT_HISTORY_SEARCH_RESULTS = 10


def _chat_search_text(role: str, content: str) -> str | None:
    if role not in {"user", "assistant"}:
        return None
    if role == "assistant" and is_session_pointer_text(content):
        return None
    normalized = normalize_arabic_text(content.casefold()).strip()
    return normalized or None


def _chat_search_expression(query: str) -> str | None:
    normalized = normalize_arabic_text(query.casefold())
    tokens = re.findall(r"[^\W_]+", normalized, flags=re.UNICODE)
    return " AND ".join(f'"{token}"' for token in tokens) or None


def _recent_chat_search_exclusions(
    conn: sqlite3.Connection, window_size: int | None = None
) -> list[str]:
    from agent.player_prompt import recent_history_messages

    rows = conn.execute(
        "SELECT id, role, content FROM chat_history ORDER BY created_at ASC"
    ).fetchall()
    recent_messages = recent_history_messages(
        [dict(row) for row in rows], window_size=window_size
    )
    return [message["id"] for message in recent_messages]


def _chat_search_clauses(
    conn: sqlite3.Connection,
    expression: str,
    start_date: date | None,
    end_date: date | None,
    recent_window_size: int | None,
) -> tuple[list[str], list[Any]]:
    clauses = ["chat_history_fts MATCH ?", "chat_history.role IN ('user', 'assistant')"]
    params: list[Any] = [expression]
    recent_ids = _recent_chat_search_exclusions(conn, recent_window_size)
    if recent_ids:
        placeholders = ", ".join("?" for _ in recent_ids)
        clauses.append(f"chat_history.id NOT IN ({placeholders})")
        params.extend(recent_ids)
    if start_date is not None:
        clauses.append("chat_history.created_at >= ?")
        params.append(f"{start_date.isoformat()}T00:00:00")
    if end_date is not None and end_date < date.max:
        clauses.append("chat_history.created_at < ?")
        params.append(f"{(end_date + timedelta(days=1)).isoformat()}T00:00:00")
    return clauses, params


def _search_chat_rows(
    conn: sqlite3.Connection, clauses: list[str], params: list[Any], limit: int
) -> list[dict[str, Any]]:
    params.append(min(max(limit, 1), MAX_CHAT_HISTORY_SEARCH_RESULTS))
    rows = conn.execute(
        "SELECT chat_history.role, chat_history.content, chat_history.created_at "
        "FROM chat_history_fts JOIN chat_history "
        "ON chat_history.id = chat_history_fts.message_id WHERE "
        + " AND ".join(clauses)
        + " ORDER BY chat_history.created_at DESC, chat_history.rowid DESC LIMIT ?",
        params,
    ).fetchall()
    return [dict(row) for row in rows]


class LedgerChatMixin:
    def set_pending_chat_program_edit(self, proposal: dict[str, Any], offer_text: str) -> str:
        offer_id = str(uuid.uuid4())
        now = datetime.now(UTC).isoformat()
        self.conn.execute(
            "INSERT INTO assistant_goal_weak_point_pending "
            "(id, muscles_json, offer_id, kind, offer_text, created_at) VALUES (1, ?, ?, 'program_edit', ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET muscles_json = excluded.muscles_json, "
            "offer_id = excluded.offer_id, kind = excluded.kind, offer_text = excluded.offer_text, "
            "created_at = excluded.created_at",
            (json.dumps(proposal), offer_id, offer_text, now),
        )
        self._commit_ledger()
        return offer_id

    def get_pending_chat_program_edit(self) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT muscles_json, offer_id, offer_text, created_at "
            "FROM assistant_goal_weak_point_pending WHERE id = 1 AND kind = 'program_edit'"
        ).fetchone()
        if row is None:
            return None
        try:
            created = datetime.fromisoformat(row["created_at"])
            proposal = json.loads(row["muscles_json"])
        except (TypeError, ValueError, json.JSONDecodeError):
            self.clear_pending_chat_program_edit()
            return None
        if (datetime.now(UTC) - created).total_seconds() > 1800 or not isinstance(proposal, dict):
            self.clear_pending_chat_program_edit()
            return None
        return {"proposal": proposal, "offer_id": row["offer_id"], "offer_text": row["offer_text"]}

    def clear_pending_chat_program_edit(self) -> None:
        self.conn.execute(
            "DELETE FROM assistant_goal_weak_point_pending WHERE id = 1 AND kind = 'program_edit'"
        )
        self._commit_ledger()

    def update_pending_chat_program_edit_offer(self, offer_id: str, offer_text: str) -> bool:
        cursor = self.conn.execute(
            "UPDATE assistant_goal_weak_point_pending SET offer_text = ?, created_at = ? "
            "WHERE id = 1 AND kind = 'program_edit' AND offer_id = ?",
            (offer_text, datetime.now(UTC).isoformat(), offer_id),
        )
        self._commit_ledger()
        return cursor.rowcount == 1

    def set_pending_goal_weak_point_suggestion(
        self, muscles: list[str], kind: str, offer_text: str
    ) -> str:
        now = datetime.now(UTC).isoformat()
        offer_id = str(uuid.uuid4())
        self.conn.execute(
            "INSERT INTO assistant_goal_weak_point_pending "
            "(id, muscles_json, offer_id, kind, offer_text, created_at) VALUES (1, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET muscles_json = excluded.muscles_json, "
            "offer_id = excluded.offer_id, kind = excluded.kind, offer_text = excluded.offer_text, "
            "created_at = excluded.created_at",
            (json.dumps(muscles), offer_id, kind, offer_text, now),
        )
        self._commit_ledger()
        return offer_id

    def set_pending_swap_question(self, question: dict[str, Any], question_text: str) -> str:
        """Chat asked which exercise a swap means (#858). One pending question
        at a time: any newer chat question replaces it."""
        offer_id = str(uuid.uuid4())
        self.conn.execute(
            "INSERT INTO assistant_goal_weak_point_pending "
            "(id, muscles_json, offer_id, kind, offer_text, created_at) VALUES (1, ?, ?, 'swap_question', ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET muscles_json = excluded.muscles_json, "
            "offer_id = excluded.offer_id, kind = excluded.kind, offer_text = excluded.offer_text, "
            "created_at = excluded.created_at",
            (json.dumps(question, ensure_ascii=False), offer_id, question_text,
             datetime.now(UTC).isoformat()),
        )
        self._commit_ledger()
        return offer_id

    def get_pending_swap_question(self) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT muscles_json, offer_id, offer_text, created_at FROM assistant_goal_weak_point_pending "
            "WHERE id = 1 AND kind = 'swap_question'"
        ).fetchone()
        if row is None:
            return None
        try:
            created = datetime.fromisoformat(row["created_at"])
            question = json.loads(row["muscles_json"])
        except (TypeError, ValueError, json.JSONDecodeError):
            self.clear_pending_swap_question()
            return None
        if (datetime.now(UTC) - created).total_seconds() > 1800 or not isinstance(question, dict):
            self.clear_pending_swap_question()
            return None
        return {**question, "offer_id": row["offer_id"], "question_text": row["offer_text"]}

    def clear_pending_swap_question(self) -> None:
        self.conn.execute(
            "DELETE FROM assistant_goal_weak_point_pending WHERE id = 1 AND kind = 'swap_question'"
        )
        self._commit_ledger()

    def _set_pending_rebuild(
        self,
        kind: str,
        rebuild: dict[str, Any],
        offer_text: str,
        *,
        offer_id: str | None = None,
    ) -> str:
        """Chat showed a rebuild and waits for yes or no (#867, #861).
        One pending question at a time: any newer chat question replaces it."""
        resolved_id = str(offer_id or "").strip() or str(uuid.uuid4())
        self.conn.execute(
            "INSERT INTO assistant_goal_weak_point_pending "
            "(id, muscles_json, offer_id, kind, offer_text, created_at) VALUES (1, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET muscles_json = excluded.muscles_json, "
            "offer_id = excluded.offer_id, kind = excluded.kind, offer_text = excluded.offer_text, "
            "created_at = excluded.created_at",
            (json.dumps(rebuild, ensure_ascii=False), resolved_id, kind, offer_text,
             datetime.now(UTC).isoformat()),
        )
        self._commit_ledger()
        return resolved_id

    def _get_pending_rebuild(self, kind: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT muscles_json, offer_id, offer_text, created_at FROM assistant_goal_weak_point_pending "
            "WHERE id = 1 AND kind = ?",
            (kind,),
        ).fetchone()
        if row is None:
            return None
        try:
            created = datetime.fromisoformat(row["created_at"])
            rebuild = json.loads(row["muscles_json"])
        except (TypeError, ValueError, json.JSONDecodeError):
            self._clear_pending_rebuild(kind)
            return None
        if (datetime.now(UTC) - created).total_seconds() > 1800 or not isinstance(rebuild, dict):
            self._clear_pending_rebuild(kind)
            return None
        return {**rebuild, "offer_id": row["offer_id"], "offer_text": row["offer_text"]}

    def _clear_pending_rebuild(self, kind: str) -> None:
        self.conn.execute(
            "DELETE FROM assistant_goal_weak_point_pending WHERE id = 1 AND kind = ?", (kind,)
        )
        self._commit_ledger()

    def set_pending_program_rebuild(self, rebuild: dict[str, Any], offer_text: str) -> str:
        return self._set_pending_rebuild("program_rebuild", rebuild, offer_text)

    def get_pending_program_rebuild(self) -> dict[str, Any] | None:
        return self._get_pending_rebuild("program_rebuild")

    def update_pending_program_rebuild(self, offer_text: str, program_version: Any) -> None:
        """A combined reply carries the rebuild offer; keep its text and the
        program version the offer was shown against (#867)."""
        row = self.conn.execute(
            "SELECT muscles_json FROM assistant_goal_weak_point_pending "
            "WHERE id = 1 AND kind = 'program_rebuild'"
        ).fetchone()
        if row is None:
            return
        rebuild = {**json.loads(row["muscles_json"]), "program_version": program_version}
        self.conn.execute(
            "UPDATE assistant_goal_weak_point_pending SET muscles_json = ?, offer_text = ? "
            "WHERE id = 1 AND kind = 'program_rebuild'",
            (json.dumps(rebuild, ensure_ascii=False), offer_text),
        )
        self._commit_ledger()

    def clear_pending_program_rebuild(self) -> None:
        self._clear_pending_rebuild("program_rebuild")

    def set_pending_nutrition_rebuild(self, rebuild: dict[str, Any], offer_text: str) -> str:
        """Chat showed a Nutrition plan rebuild and waits for yes or no (#861)."""
        return self._set_pending_rebuild("nutrition_rebuild", rebuild, offer_text)

    def get_pending_nutrition_rebuild(self) -> dict[str, Any] | None:
        return self._get_pending_rebuild("nutrition_rebuild")

    def clear_pending_nutrition_rebuild(self) -> None:
        self._clear_pending_rebuild("nutrition_rebuild")

    def set_pending_nutrition_budget(self, budget: dict[str, Any], offer_text: str) -> str:
        """Chat showed the cheaper-plan offer and waits for yes or no (#978)."""
        return self._set_pending_rebuild("nutrition_budget", budget, offer_text)

    def get_pending_nutrition_budget(self) -> dict[str, Any] | None:
        return self._get_pending_rebuild("nutrition_budget")

    def clear_pending_nutrition_budget(self) -> None:
        self._clear_pending_rebuild("nutrition_budget")

    def set_pending_food_swap(self, swap: dict[str, Any], offer_text: str) -> str:
        """Chat showed a food swap preview and waits for yes or no (#1151)."""
        return self._set_pending_rebuild("food_swap", swap, offer_text)

    def get_pending_food_swap(self) -> dict[str, Any] | None:
        return self._get_pending_rebuild("food_swap")

    def clear_pending_food_swap(self) -> None:
        self._clear_pending_rebuild("food_swap")

    def set_pending_food_swap_question(self, question: dict[str, Any], question_text: str) -> str:
        """Chat asked a food swap choice question and waits for a reply (#1151)."""
        return self._set_pending_rebuild("food_swap_question", question, question_text)

    def get_pending_food_swap_question(self) -> dict[str, Any] | None:
        return self._get_pending_rebuild("food_swap_question")

    def clear_pending_food_swap_question(self) -> None:
        self._clear_pending_rebuild("food_swap_question")

    def set_pending_chat_change(self, change: dict[str, Any], offer_text: str) -> str:
        """Chat offered a Program change and waits for a one-word yes or no (#933)."""
        return self._set_pending_rebuild(
            "chat_change", change, offer_text, offer_id=change.get("offer_id")
        )

    def get_pending_chat_change(self) -> dict[str, Any] | None:
        return self._get_pending_rebuild("chat_change")

    def clear_pending_chat_change(self) -> None:
        self._clear_pending_rebuild("chat_change")

    def get_pending_goal_weak_point_suggestion(self) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT muscles_json, offer_id, kind, offer_text, created_at "
            "FROM assistant_goal_weak_point_pending WHERE id = 1 AND kind NOT IN "
            "('swap_question', 'program_rebuild', 'nutrition_rebuild', 'nutrition_budget', "
            "'food_swap', 'food_swap_question')"
        ).fetchone()
        if row is None:
            return None
        try:
            created = datetime.fromisoformat(row["created_at"])
        except (TypeError, ValueError):
            created = datetime.min.replace(tzinfo=UTC)
        if (datetime.now(UTC) - created).total_seconds() > 1800:
            self.clear_pending_goal_weak_point_suggestion()
            return None
        muscles = json.loads(row["muscles_json"])
        return {
            "muscles": muscles, "offer_id": row["offer_id"], "kind": row["kind"],
            "offer_text": row["offer_text"],
        } if isinstance(muscles, list) else None

    def clear_pending_goal_weak_point_suggestion(self) -> None:
        self.conn.execute("DELETE FROM assistant_goal_weak_point_pending WHERE id = 1")
        self._commit_ledger()

    def set_pending_movement_restriction_offer(self, restrictions: list[str], offer_text: str) -> str:
        now = datetime.now(UTC).isoformat()
        offer_id = str(uuid.uuid4())
        self.conn.execute(
            "INSERT INTO assistant_goal_weak_point_pending "
            "(id, muscles_json, offer_id, kind, offer_text, created_at) VALUES (1, ?, ?, 'movement_restriction', ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET muscles_json=excluded.muscles_json, offer_id=excluded.offer_id, "
            "kind=excluded.kind, offer_text=excluded.offer_text, created_at=excluded.created_at",
            (json.dumps(restrictions), offer_id, offer_text, now),
        )
        self._commit_ledger()
        return offer_id

    def get_pending_movement_restriction_offer(self) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT muscles_json, offer_id, offer_text, created_at FROM assistant_goal_weak_point_pending "
            "WHERE id=1 AND kind='movement_restriction'"
        ).fetchone()
        if row is None:
            return None
        try:
            created = datetime.fromisoformat(row["created_at"])
            restrictions = json.loads(row["muscles_json"])
        except (TypeError, ValueError, json.JSONDecodeError):
            self.clear_pending_goal_weak_point_suggestion()
            return None
        if (datetime.now(UTC) - created).total_seconds() > 1800 or not isinstance(restrictions, list):
            self.clear_pending_goal_weak_point_suggestion()
            return None
        return {"restrictions": restrictions, "offer_id": row["offer_id"], "offer_text": row["offer_text"]}

    def list_assistant_preferences(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT id, text, created_at, updated_at FROM assistant_preferences "
            "ORDER BY created_at, id"
        ).fetchall()
        return [dict(row) for row in rows]

    def add_assistant_preference(self, text: str) -> dict[str, Any] | None:
        cleaned = text.strip()
        if not cleaned or len(cleaned) > 200:
            raise ValueError("Preference must be between 1 and 200 characters.")
        now = datetime.now(UTC).isoformat()
        with self.ledger_transaction():
            count = self.conn.execute(
                "SELECT COUNT(*) FROM assistant_preferences"
            ).fetchone()[0]
            if count >= 50:
                return None
            preference_id = str(uuid.uuid4())
            self.conn.execute(
                "INSERT INTO assistant_preferences (id, text, created_at, updated_at) "
                "VALUES (?, ?, ?, ?)",
                (preference_id, cleaned, now, now),
            )
        return {"id": preference_id, "text": cleaned, "created_at": now, "updated_at": now}

    def update_assistant_preference(self, preference_id: str, text: str) -> dict[str, Any] | None:
        cleaned = text.strip()
        if not cleaned or len(cleaned) > 200:
            raise ValueError("Preference must be between 1 and 200 characters.")
        now = datetime.now(UTC).isoformat()
        cursor = self.conn.execute(
            "UPDATE assistant_preferences SET text = ?, updated_at = ? WHERE id = ?",
            (cleaned, now, preference_id),
        )
        if cursor.rowcount != 1:
            return None
        self.conn.execute(
            "DELETE FROM assistant_preference_pending WHERE preference_id = ?",
            (preference_id,),
        )
        row = self.conn.execute(
            "SELECT id, text, created_at, updated_at FROM assistant_preferences WHERE id = ?",
            (preference_id,),
        ).fetchone()
        self._commit_ledger()
        return dict(row)

    def delete_assistant_preference(self, preference_id: str) -> bool:
        cursor = self.conn.execute(
            "DELETE FROM assistant_preferences WHERE id = ?", (preference_id,)
        )
        if cursor.rowcount == 1:
            self.conn.execute(
                "DELETE FROM assistant_preference_pending WHERE preference_id = ?",
                (preference_id,),
            )
            self._commit_ledger()
            return True
        return False

    def list_player_facts(self) -> list[dict[str, Any]]:
        """Facts from chat, confirmed (#899) or saved with Undo (#1341), oldest first."""
        rows = self.conn.execute(
            "SELECT id, text, created_at, updated_at FROM player_facts ORDER BY created_at, id"
        ).fetchall()
        return [dict(row) for row in rows]

    def add_player_fact(self, text: str) -> dict[str, Any] | None:
        """Saves one confirmed fact; None at the limit of MAX_PLAYER_FACTS."""
        cleaned = _clean_player_fact(text)
        now = datetime.now(UTC).isoformat()
        with self.ledger_transaction():
            if self.conn.execute("SELECT COUNT(*) FROM player_facts").fetchone()[0] >= MAX_PLAYER_FACTS:
                return None
            fact_id = str(uuid.uuid4())
            self.conn.execute(
                "INSERT INTO player_facts (id, text, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (fact_id, cleaned, now, now),
            )
        return {"id": fact_id, "text": cleaned, "created_at": now, "updated_at": now}

    def update_player_fact(self, fact_id: str, text: str) -> dict[str, Any] | None:
        cleaned = _clean_player_fact(text)
        now = datetime.now(UTC).isoformat()
        cursor = self.conn.execute(
            "UPDATE player_facts SET text = ?, updated_at = ? WHERE id = ?", (cleaned, now, fact_id)
        )
        if cursor.rowcount != 1:
            return None
        self.drop_saved_fact_lines(fact_id)
        row = self.conn.execute(
            "SELECT id, text, created_at, updated_at FROM player_facts WHERE id = ?", (fact_id,)
        ).fetchone()
        self._commit_ledger()
        return dict(row)

    def delete_player_fact(self, fact_id: str) -> bool:
        cursor = self.conn.execute("DELETE FROM player_facts WHERE id = ?", (fact_id,))
        if cursor.rowcount == 1:
            self.drop_saved_fact_lines(fact_id)
            self._commit_ledger()
            return True
        return False

    def set_pending_player_fact(self, text: str) -> str:
        """Holds one fact offer until the Player answers it; replaces any older offer."""
        cleaned = _clean_player_fact(text)
        offer_id = str(uuid.uuid4())
        self.conn.execute(
            "INSERT INTO player_fact_pending (id, offer_id, text, shown, created_at) VALUES (1, ?, ?, 0, ?)"
            " ON CONFLICT(id) DO UPDATE SET offer_id = excluded.offer_id, text = excluded.text,"
            " shown = 0, created_at = excluded.created_at",
            (offer_id, cleaned, datetime.now(UTC).isoformat()),
        )
        self._commit_ledger()
        return offer_id

    def mark_pending_player_fact_shown(self, offer_id: str) -> None:
        self.conn.execute(
            "UPDATE player_fact_pending SET shown = 1 WHERE id = 1 AND offer_id = ?", (offer_id,)
        )
        self._commit_ledger()

    def get_pending_player_fact(self) -> dict[str, Any] | None:
        """The open fact offer, or None once it is older than PLAYER_FACT_OFFER_SECONDS."""
        row = self.conn.execute(
            "SELECT offer_id, text, shown, created_at FROM player_fact_pending WHERE id = 1"
        ).fetchone()
        if row is None:
            return None
        try:
            created = datetime.fromisoformat(row["created_at"])
        except (TypeError, ValueError):
            created = None
        if created is None or (datetime.now(UTC) - created).total_seconds() > PLAYER_FACT_OFFER_SECONDS:
            self.clear_pending_player_fact()
            return None
        return {"offer_id": row["offer_id"], "text": row["text"], "shown": bool(row["shown"])}

    def clear_pending_player_fact(self) -> None:
        self.conn.execute("DELETE FROM player_fact_pending WHERE id = 1")
        self._commit_ledger()

    _TONE_STATE_COLUMNS = (
        "dialect", "dialect_candidate", "dialect_count",
        "register", "register_candidate", "register_count", "quiet_count",
    )

    def get_player_tone_state(self) -> dict[str, Any]:
        """The saved tone plus the streak counters (#899); empty when nothing is learned."""
        row = self.conn.execute(
            f"SELECT {', '.join(self._TONE_STATE_COLUMNS)} FROM player_tone WHERE id = 1"
        ).fetchone()
        if row is None:
            return {column: (0 if column.endswith("_count") else None) for column in self._TONE_STATE_COLUMNS}
        return dict(zip(self._TONE_STATE_COLUMNS, tuple(row)))

    def save_player_tone_state(self, state: dict[str, Any]) -> None:
        values = [
            int(state.get(column) or 0) if column.endswith("_count") else state.get(column)
            for column in self._TONE_STATE_COLUMNS
        ]
        self.conn.execute(
            f"INSERT INTO player_tone (id, {', '.join(self._TONE_STATE_COLUMNS)}, updated_at)"
            f" VALUES (1, {', '.join('?' for _ in self._TONE_STATE_COLUMNS)}, ?)"
            " ON CONFLICT(id) DO UPDATE SET "
            + ", ".join(f"{column} = excluded.{column}" for column in self._TONE_STATE_COLUMNS)
            + ", updated_at = excluded.updated_at",
            (*values, datetime.now(UTC).isoformat()),
        )
        self._commit_ledger()

    def get_player_tone(self) -> dict[str, Any]:
        state = self.get_player_tone_state()
        return {"dialect": state["dialect"], "register": state["register"]}

    def set_player_tone(self, dialect: str | None, register: str | None) -> dict[str, Any]:
        """The Player's own choice in Settings; it resets the streaks."""
        from agent.player_tone import DIALECTS, REGISTERS

        if dialect not in (None, *DIALECTS) or register not in (None, *REGISTERS):
            raise ValueError("Unsupported tone")
        self.save_player_tone_state({"dialect": dialect, "register": register})
        return self.get_player_tone()

    def clear_player_tone(self) -> None:
        self.conn.execute("DELETE FROM player_tone WHERE id = 1")
        self._commit_ledger()

    def closest_assistant_preference(self, query: str) -> dict[str, Any] | None:
        preferences = self.list_assistant_preferences()
        if not preferences:
            return None
        normalized_query = " ".join(query.casefold().split())
        return max(
            preferences,
            key=lambda preference: SequenceMatcher(
                None,
                normalized_query,
                " ".join(preference["text"].casefold().split()),
            ).ratio(),
        )

    def set_pending_assistant_preference_deletion(self, preference_id: str) -> None:
        self.conn.execute(
            "INSERT INTO assistant_preference_pending (id, preference_id, created_at) "
            "VALUES ('forget', ?, ?) ON CONFLICT(id) DO UPDATE SET "
            "preference_id = excluded.preference_id, created_at = excluded.created_at",
            (preference_id, datetime.now(UTC).isoformat()),
        )
        self._commit_ledger()

    def get_pending_assistant_preference_deletion(self) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT p.id, p.text FROM assistant_preference_pending AS pending "
            "JOIN assistant_preferences AS p ON p.id = pending.preference_id "
            "WHERE pending.id = 'forget'"
        ).fetchone()
        return dict(row) if row else None

    def clear_pending_assistant_preference_deletion(self) -> None:
        self.conn.execute("DELETE FROM assistant_preference_pending WHERE id = 'forget'")
        self._commit_ledger()

    def add_chat_message(
        self,
        role: str,
        content: str,
        *,
        feedback_metadata: dict[str, Any] | None = None,
        photo_count: int = 0,
        actions: list[dict[str, Any]] | None = None,
    ) -> str:
        msg_id = str(uuid.uuid4())
        created_at = datetime.now(UTC).isoformat()
        actions_json = (
            json.dumps(sanitize_reply_actions(actions), ensure_ascii=False)
            if role == "assistant" and actions is not None
            else None
        )
        with self.ledger_transaction():
            self.conn.execute(
                "INSERT INTO chat_history "
                "(id, role, content, created_at, reply_language, assistant_route, assistant_model, "
                "assistant_prompt_version, photo_count, actions_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    msg_id, role, content, created_at,
                    (feedback_metadata or {}).get("language"),
                    (feedback_metadata or {}).get("route"),
                    (feedback_metadata or {}).get("model"),
                    (feedback_metadata or {}).get("prompt_version"),
                    max(int(photo_count or 0), 0),
                    actions_json,
                ),
            )
            search_text = _chat_search_text(role, content)
            if search_text is not None:
                self.conn.execute(
                    "INSERT INTO chat_history_fts (message_id, search_text) VALUES (?, ?)",
                    (msg_id, search_text),
                )
            self._commit_ledger()
        return msg_id

    def get_chat_history(self, limit: int | None = None) -> list[dict[str, Any]]:
        cursor = self.conn.cursor()
        if limit:
            cursor.execute(
                "SELECT id, role, content, created_at, reply_language, assistant_route, assistant_model, "
                "assistant_prompt_version, photo_count, actions_json FROM chat_history ORDER BY created_at DESC LIMIT ?",
                (limit,),
            )
            return [dict(r) for r in reversed(cursor.fetchall())]
        cursor.execute(
            "SELECT id, role, content, created_at, reply_language, assistant_route, assistant_model, "
            "assistant_prompt_version, photo_count, actions_json FROM chat_history ORDER BY created_at ASC"
        )
        return [dict(r) for r in cursor.fetchall()]

    def user_photo_messages(self) -> list[dict[str, Any]]:
        """User messages that carried photos: created_at plus the count only (#901).

        Feeds the daily photo cap; the photos themselves were never stored.
        """
        rows = self.conn.execute(
            "SELECT created_at, photo_count FROM chat_history "
            "WHERE role = 'user' AND photo_count > 0 ORDER BY created_at ASC"
        ).fetchall()
        return [
            {"created_at": str(row[0]), "photo_count": int(row[1] or 0)} for row in rows
        ]

    def search_chat_history(
        self,
        query: str,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
        limit: int = 10,
        recent_window_size: int | None = None,
    ) -> list[dict[str, Any]]:
        if start_date is not None and end_date is not None and start_date > end_date:
            return []
        expression = _chat_search_expression(query)
        if expression is None:
            return []
        clauses, params = _chat_search_clauses(
            self.conn, expression, start_date, end_date, recent_window_size
        )
        return _search_chat_rows(self.conn, clauses, params, limit)

    def clear_chat_history(self) -> None:
        with self.ledger_transaction():
            self.conn.execute("DELETE FROM chat_history")
            self.conn.execute("DELETE FROM chat_history_fts")
            self.conn.execute("DELETE FROM assistant_preference_pending")
            self.conn.execute("DELETE FROM assistant_goal_weak_point_pending")
            self.conn.execute("DELETE FROM player_fact_updates")
            # A row may go only when nothing on it is still owed — no report
            # pending AND no 👎 send pending — so Clear chat cascades the
            # replies while undelivered reports and undelivered 👎 feedback
            # survive for the owner (#748, #764). The predicate is shared with
            # the retry cleanup so the two can never drift.
            self.conn.execute(
                "DELETE FROM assistant_reply_feedback "
                f"WHERE {ASSISTANT_FEEDBACK_ROW_DISPOSABLE_PREDICATE}"
            )
            self._commit_ledger()
