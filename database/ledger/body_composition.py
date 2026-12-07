"""Body composition tests the Player confirmed (#901): one row per test."""

import uuid
from datetime import UTC, datetime
from typing import Any

BODY_COMPOSITION_FIELDS: tuple[str, ...] = (
    "weight_kg",
    "skeletal_muscle_kg",
    "body_fat_kg",
    "body_fat_pct",
    "fat_free_mass_kg",
    "bmr_kcal",
    "visceral_fat_level",
)

#: The newest tests the Progress view and the chat read; older ones stay stored.
MAX_BODY_COMPOSITION_TESTS_READ = 60


class LedgerBodyCompositionMixin:
    def add_body_composition_test(self, test: dict[str, Any]) -> dict[str, Any]:
        """Stores one confirmed test; the caller has already validated it."""
        row = {
            "id": str(uuid.uuid4()),
            "test_date": str(test["test_date"]),
            **{field: test.get(field) for field in BODY_COMPOSITION_FIELDS},
            "created_at": datetime.now(UTC).isoformat(timespec="microseconds"),
        }
        columns = ("id", "test_date", *BODY_COMPOSITION_FIELDS, "created_at")
        self.conn.execute(
            f"INSERT INTO body_composition_tests ({', '.join(columns)}) "
            f"VALUES ({', '.join('?' for _ in columns)})",
            tuple(row[column] for column in columns),
        )
        self._commit_ledger()
        return row

    def list_body_composition_tests(self) -> list[dict[str, Any]]:
        """The newest tests, oldest first, so a trend reads left to right."""
        rows = self.conn.execute(
            "SELECT * FROM body_composition_tests "
            "ORDER BY test_date DESC, created_at DESC LIMIT ?",
            (MAX_BODY_COMPOSITION_TESTS_READ,),
        ).fetchall()
        return [dict(row) for row in reversed(rows)]

    def delete_body_composition_test(self, test_id: str) -> bool:
        cursor = self.conn.execute(
            "DELETE FROM body_composition_tests WHERE id = ?", (str(test_id),)
        )
        self._commit_ledger()
        return cursor.rowcount == 1
