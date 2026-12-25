"""In-memory collector, periodic flush, and retention pruning for daily account activity (ADR 130, #1136)."""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import threading
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

logger = logging.getLogger(__name__)

ACTIVITY_VISIT = "visit"
ACTIVITIES: frozenset[str] = frozenset(
    {
        ACTIVITY_VISIT,
        "chat",
        "workout",
        "meal_plan_opened",
        "shopping_list_opened",
        "meal_ticked",
        "food_logged",
        "water_logged",
        "weight_logged",
        "injury_reported",
        "program_changed",
        "setup_finished",
    }
)
RETENTION_DAYS = 365
FLUSH_INTERVAL_SECONDS = 60.0


def utc_day_of(instant: datetime | None = None) -> str:
    """Returns the UTC calendar day (YYYY-MM-DD) for ``instant`` or now."""
    moment = instant or datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).date().isoformat()


class AccountActivityBuffer:
    """Thread-safe in-memory buffer of per-account daily activity counts.

    Counts are keyed by ``(account_id, utc_day, activity)`` with the UTC day
    fixed when the request happens. Nothing in this class may raise into a
    request.
    """

    def __init__(self, *, clock: Callable[[], datetime] | None = None) -> None:
        self._clock: Callable[[], datetime] = clock or (lambda: datetime.now(UTC))
        self._lock = threading.Lock()
        self._pending: dict[tuple[str, str, str], int] = {}
        self._flushed_visit_day: str | None = None
        self._flushed_visits: set[str] = set()

    def _current_utc_day(self, at: datetime | None = None) -> str:
        return utc_day_of(at if at is not None else self._clock())

    def _sync_flushed_visit_day_locked(self, day: str) -> None:
        if self._flushed_visit_day is None:
            self._flushed_visit_day = day
        elif day > self._flushed_visit_day:
            self._flushed_visits.clear()
            self._flushed_visit_day = day

    def record_visit(self, account_id: str, *, at: datetime | None = None) -> None:
        """Marks one visit for ``account_id`` on the request's UTC day."""
        try:
            aid = str(account_id or "").strip()
            if not aid:
                return
            day = self._current_utc_day(at)
            with self._lock:
                self._sync_flushed_visit_day_locked(day)
                if day == self._flushed_visit_day and aid in self._flushed_visits:
                    return
                self._pending[(aid, day, ACTIVITY_VISIT)] = 1
        except Exception:
            logger.exception("Failed to buffer account visit")

    def record_action(
        self,
        account_id: str,
        activity: str,
        *,
        count: int = 1,
        at: datetime | None = None,
    ) -> None:
        """Increments ``activity`` for ``account_id`` on the request's UTC day."""
        try:
            aid = str(account_id or "").strip()
            if not aid or activity not in ACTIVITIES or count <= 0:
                return
            day = self._current_utc_day(at)
            key = (aid, day, activity)
            with self._lock:
                if activity == ACTIVITY_VISIT:
                    self._sync_flushed_visit_day_locked(day)
                    if day == self._flushed_visit_day and aid in self._flushed_visits:
                        return
                    self._pending[key] = 1
                else:
                    self._pending[key] = self._pending.get(key, 0) + int(count)
        except Exception:
            logger.exception("Failed to buffer account activity")

    def pending_snapshot(self) -> dict[tuple[str, str, str], int]:
        """Returns a shallow copy of pending counts (for diagnostics/tests)."""
        with self._lock:
            return dict(self._pending)

    def _restore(self, failed_batch: dict[tuple[str, str, str], int]) -> None:
        """Merges a failed batch back into pending counts without losing newer ones."""
        with self._lock:
            for key, count in failed_batch.items():
                if key[2] == ACTIVITY_VISIT:
                    self._pending[key] = 1
                else:
                    self._pending[key] = self._pending.get(key, 0) + count

    def flush(self, db: Any) -> int:
        """Writes pending counts to ``db``; restores them on any failure."""
        with self._lock:
            if not self._pending:
                return 0
            batch = self._pending
            self._pending = {}
        rows = [(aid, day, activity, count) for (aid, day, activity), count in batch.items()]
        try:
            written = int(db.record_account_daily_activity_batch(rows))
        except Exception:
            self._restore(batch)
            logger.exception("Account activity flush failed; counts kept for retry")
            return 0
        with self._lock:
            for aid, day, activity in batch:
                if activity == ACTIVITY_VISIT:
                    self._sync_flushed_visit_day_locked(day)
                    if day == self._flushed_visit_day:
                        self._flushed_visits.add(aid)
                        self._pending.pop((aid, day, ACTIVITY_VISIT), None)
        return written


def prune_old_activity(db: Any, now: datetime | None = None) -> int:
    """Removes daily activity rows older than 365 UTC days."""
    today = date.fromisoformat(utc_day_of(now))
    cutoff = (today - timedelta(days=RETENTION_DAYS)).isoformat()
    try:
        return int(db.prune_account_daily_activity(cutoff))
    except sqlite3.Error:
        logger.warning("Could not prune account daily activity rows.", exc_info=True)
        return 0


async def flush_loop(
    buffer: AccountActivityBuffer,
    db_provider: Callable[[], Any],
    interval_seconds: float = FLUSH_INTERVAL_SECONDS,
) -> None:
    """Flushes buffered activity counts off the event loop about once a minute."""
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            db = db_provider()
            if db is not None:
                await asyncio.to_thread(buffer.flush, db)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Account activity flush loop iteration failed")
