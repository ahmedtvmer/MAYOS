"""Catalog-side off-topic chat counts per Player local day (#950)."""

import random
from datetime import UTC, datetime, timedelta
from typing import Any

from database.registry.model_usage import OFF_TOPIC_PURPOSE

#: Rows older than this are pruned when a new off-topic message is recorded.
OFF_TOPIC_RETENTION_DAYS = 14


class RegistryOffTopicMixin:
    def record_off_topic(self, account_id: str, local_day: str, variants: int) -> tuple[int, int]:
        """Counts one off-topic message and picks a reply variant unlike the last one.

        Returns ``(count for the local day, variant index)``.
        """
        self.ensure_account_schema()
        now = datetime.now(UTC)
        with self.catalog_transaction(immediate=True):
            cursor = self.catalog_conn.cursor()
            row = cursor.execute(
                "SELECT count, last_variant FROM off_topic_days WHERE account_id = ? AND local_day = ?",
                (str(account_id), local_day),
            ).fetchone()
            count = (int(row[0]) if row else 0) + 1
            last = int(row[1]) if row else self._latest_off_topic_variant(cursor, account_id)
            choices = [index for index in range(variants) if index != last] or [0]
            variant = random.choice(choices)
            cursor.execute(
                "INSERT INTO off_topic_days (account_id, local_day, count, last_variant, updated_at)"
                " VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT(account_id, local_day) DO UPDATE SET"
                " count = excluded.count, last_variant = excluded.last_variant,"
                " updated_at = excluded.updated_at",
                (str(account_id), local_day, count, variant, now.isoformat()),
            )
            cutoff = (now - timedelta(days=OFF_TOPIC_RETENTION_DAYS)).isoformat()
            cursor.execute("DELETE FROM off_topic_days WHERE updated_at < ?", (cutoff,))
        return count, variant

    @staticmethod
    def _latest_off_topic_variant(cursor: Any, account_id: str) -> int:
        row = cursor.execute(
            "SELECT last_variant FROM off_topic_days WHERE account_id = ?"
            " ORDER BY updated_at DESC LIMIT 1",
            (str(account_id),),
        ).fetchone()
        return int(row[0]) if row else -1

    def off_topic_count(self, account_id: str, local_day: str) -> int:
        """The Player's off-topic messages on ``local_day`` (0 when none)."""
        self.ensure_account_schema()
        with self._catalog_lock:
            row = self.catalog_conn.execute(
                "SELECT count FROM off_topic_days WHERE account_id = ? AND local_day = ?",
                (str(account_id), local_day),
            ).fetchone()
        return int(row[0]) if row else 0

    def off_topic_summary(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """Per account: the latest day's count (if within 24 h) and the 7-day total."""
        self.ensure_account_schema()
        moment = now or datetime.now(UTC)
        week = (moment - timedelta(days=7)).isoformat()
        recent = (moment - timedelta(hours=24)).isoformat()
        with self._catalog_lock:
            rows = self.catalog_conn.execute(
                "SELECT account_id, SUM(count),"
                " MAX(CASE WHEN updated_at >= ? THEN count ELSE 0 END)"
                " FROM off_topic_days WHERE updated_at >= ?"
                " GROUP BY account_id ORDER BY 3 DESC, 2 DESC",
                (recent, week),
            ).fetchall()
        return [
            {"account_id": str(row[0]), "week": int(row[1] or 0), "recent_day": int(row[2] or 0)}
            for row in rows
        ]

    def exempt_turn_model_usage(self, turn_id: str, account_id: str) -> None:
        """Re-tags one off-topic turn's model calls so the allowance ignores them."""
        if not turn_id or not account_id:
            return
        self.ensure_account_schema()
        with self.catalog_transaction(immediate=True):
            self.catalog_conn.execute(
                "UPDATE model_usage SET purpose = ? WHERE turn_id = ? AND account_id = ?",
                (OFF_TOPIC_PURPOSE, str(turn_id), str(account_id)),
            )
