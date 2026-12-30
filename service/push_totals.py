"""Push totals for the Owner dashboard: sent, shown and tapped per type (#1205)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from service.activity_report import normalize_period
from service.web_push import delivery_totals

TYPE_LABELS: dict[str, str] = {
    "workout_reminders": "Workout reminders",
    "water_reminders": "Water reminders",
    "supplement_reminders": "Supplement reminders",
    "nudges": "Nudges",
    "progress_updates": "Good news and progress",
    "coach_updates": "Coach updates",
    "alerts": "Coach alerts",
    "voice": "Strict voice question",
    "test": "Test notifications",
}
_COUNTS = ("sent", "shown", "tapped", "unknown")


def totals_by_type(db: Any, period: str | None = None, now: datetime | None = None) -> list[dict[str, Any]]:
    """One row per push type over the Activity page's period; no account or device ids."""
    chosen = normalize_period(period)
    since = None
    if chosen != "all":
        today = (now or datetime.now(UTC)).astimezone(UTC).date()
        since = today - timedelta(days=int(chosen) - 1)
    sums: dict[str, dict[str, int]] = {}
    for row in delivery_totals(db, since=since):
        counts = sums.setdefault(row["notification_type"], dict.fromkeys(_COUNTS, 0))
        for name in _COUNTS:
            counts[name] += row[name]
    order = list(TYPE_LABELS)
    return [
        {"label": TYPE_LABELS.get(kind, kind), **sums[kind]}
        for kind in sorted(sums, key=lambda kind: (order.index(kind) if kind in TYPE_LABELS else len(order), kind))
    ]
