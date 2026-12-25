"""Catalog storage for lazy Arabic exercise technique translations (ADR 136, #535).

Shared across every account in the catalog database (no ledger migration).
Keyed by ``(exercise_id, source_hash)`` so a changed English source text
produces a fresh translation without overwriting older rows.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


class RegistryTechniqueTranslationsMixin:
    _TECHNIQUE_TRANSLATION_COLUMNS = (
        "exercise_id, source_hash, arabic_text, reviewed, created_at, updated_at"
    )

    @staticmethod
    def _technique_translation_from_row(row: Any) -> dict[str, Any]:
        return {
            "exercise_id": str(row[0]),
            "source_hash": str(row[1]),
            "arabic_text": str(row[2]),
            "reviewed": bool(row[3]),
            "created_at": str(row[4]),
            "updated_at": str(row[5]),
        }

    def get_exercise_technique_translation(
        self, exercise_id: str, source_hash: str
    ) -> dict[str, Any] | None:
        """Returns the stored Arabic technique translation for one exercise and source hash."""
        clean_id = str(exercise_id or "").strip()
        clean_hash = str(source_hash or "").strip()
        if not clean_id or not clean_hash:
            return None
        self.ensure_account_schema()
        with self._catalog_lock:
            row = self.catalog_conn.execute(
                f"SELECT {self._TECHNIQUE_TRANSLATION_COLUMNS}"
                " FROM exercise_technique_translations"
                " WHERE exercise_id = ? AND source_hash = ?",
                (clean_id, clean_hash),
            ).fetchone()
        return self._technique_translation_from_row(row) if row is not None else None

    def save_exercise_technique_translation(
        self,
        exercise_id: str,
        source_hash: str,
        arabic_text: str,
        *,
        reviewed: bool = False,
        now_iso: str | None = None,
    ) -> dict[str, Any]:
        """Stores one Arabic technique translation for ``(exercise_id, source_hash)``.

        Uses ``ON CONFLICT DO NOTHING`` so a racing writer never overwrites an
        already stored (or reviewed) translation for the same English source.
        """
        clean_id = str(exercise_id or "").strip()
        clean_hash = str(source_hash or "").strip()
        clean_text = str(arabic_text or "").strip()
        if not clean_id or not clean_hash or not clean_text:
            raise ValueError("exercise_id, source_hash, and arabic_text are required.")
        timestamp = now_iso or datetime.now(UTC).isoformat()
        self.ensure_account_schema()
        with self._catalog_lock:
            self.catalog_conn.execute(
                "INSERT INTO exercise_technique_translations"
                " (exercise_id, source_hash, arabic_text, reviewed, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(exercise_id, source_hash) DO NOTHING",
                (clean_id, clean_hash, clean_text, 1 if reviewed else 0, timestamp, timestamp),
            )
            self._commit_catalog()
            row = self.catalog_conn.execute(
                f"SELECT {self._TECHNIQUE_TRANSLATION_COLUMNS}"
                " FROM exercise_technique_translations"
                " WHERE exercise_id = ? AND source_hash = ?",
                (clean_id, clean_hash),
            ).fetchone()
        return self._technique_translation_from_row(row)
