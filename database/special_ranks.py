"""A special rank for one player, set by the owner (#special-rank).

It replaces the XP rank wherever the rank shows. XP keeps counting underneath,
so clearing it returns the player to their normal XP rank with nothing lost.
Set, shown and cleared with ``scripts/special_rank.py``.
"""

from __future__ import annotations

from typing import Any

DDL = (
    "CREATE TABLE IF NOT EXISTS special_ranks ("
    " account_id TEXT PRIMARY KEY,"
    " name_en TEXT NOT NULL,"
    " name_ar TEXT NOT NULL,"
    " set_at TEXT NOT NULL"
    ")"
)


def ensure_schema(conn: Any) -> None:
    conn.execute(DDL)


def get(db: Any, account_id: str | None) -> dict[str, str] | None:
    """The player's special rank, or None for the normal XP rank."""
    if not account_id:
        return None
    with db.catalog_locked() as conn:
        row = conn.execute(
            "SELECT name_en, name_ar FROM special_ranks WHERE account_id=?", (account_id,)
        ).fetchone()
    return None if row is None else {"name_en": str(row[0]), "name_ar": str(row[1])}


def set_rank(db: Any, account_id: str, name_en: str, name_ar: str, now_iso: str) -> None:
    name_en, name_ar = " ".join(name_en.split()), " ".join(name_ar.split())
    if not name_en or not name_ar or len(name_en) > 40 or len(name_ar) > 40:
        raise ValueError("Both names are required, 40 characters at most.")
    with db.catalog_transaction(immediate=True):
        db.catalog_conn.execute(
            "INSERT INTO special_ranks(account_id, name_en, name_ar, set_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(account_id) DO UPDATE SET name_en=excluded.name_en, "
            "name_ar=excluded.name_ar, set_at=excluded.set_at",
            (account_id, name_en, name_ar, now_iso),
        )


def clear(db: Any, account_id: str) -> bool:
    """Back to the normal XP rank. True when a special rank was removed."""
    with db.catalog_transaction(immediate=True):
        cursor = db.catalog_conn.execute("DELETE FROM special_ranks WHERE account_id=?", (account_id,))
    return cursor.rowcount == 1
