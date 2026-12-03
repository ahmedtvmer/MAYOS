"""Discord alerts for Monitoring cards (#965): one post when a card turns red, one when it is green again.

Cards are judged over the last two hourly buckets, so one quiet or busy minute
does not flip them. Grey cards ("too few to judge") never alert, and Uptime and
Sentry are skipped because they already alert on their own. State lives in
monitoring.db so a restart does not repeat or lose an open alert.
"""

from __future__ import annotations

import logging
import os
import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from svc.monitoring.health import STATUS_LABELS, Card
from svc.monitoring.tiles.sentry_discord import _post, _webhook_url

if TYPE_CHECKING:
    from svc.monitoring.runtime import Monitoring

logger = logging.getLogger(__name__)
ALERT_WINDOW_HOURS = 2
MIN_GAP = timedelta(minutes=30)
_SCHEMA = """
CREATE TABLE IF NOT EXISTS card_alerts (
    card TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    sent_at TEXT NOT NULL
);
"""


class CardAlerts:
    def __init__(self, path: Callable[[], Path | None], webhook: str | None = None,
                 site: str | None = None, post: Callable[[str, str], tuple[int, float]] = _post) -> None:
        self._path = path
        self._webhook = (os.getenv("DISCORD_ALERT_WEBHOOK_URL", "") if webhook is None else webhook).strip()
        if self._webhook:
            try:
                _webhook_url(self._webhook)
            except ValueError:
                # Never log the URL: its path grants posting access.
                logger.warning("Monitoring card alerts disabled: DISCORD_ALERT_WEBHOOK_URL is not a Discord webhook")
                self._webhook = ""
        self._site = (os.getenv("RESET_LINK_BASE_URL", "") if site is None else site).rstrip("/")
        self._post = post

    def check(self, monitoring: Monitoring, now: datetime | None = None) -> list[str]:
        """Post what changed; return the messages sent."""
        path = self._path()
        if not self._webhook or path is None:
            return []
        now = now or datetime.now(UTC)
        sent = []
        with closing(sqlite3.connect(path, timeout=1)) as connection:
            connection.executescript(_SCHEMA)
            state = {card: (status, datetime.fromisoformat(at)) for card, status, at
                     in connection.execute("SELECT card, status, sent_at FROM card_alerts")}
            for card in monitoring.cards(ALERT_WINDOW_HOURS, now):
                if not card.alerts:
                    continue
                previous, at = state.get(card.key, ("ok", None))
                turned_red = card.status == "bad" and previous != "bad"
                recovered = card.status == "ok" and previous == "bad"
                if not (turned_red or recovered) or (at is not None and now - at < MIN_GAP):
                    continue
                message = self._message(card, recovered)
                status, _ = self._post(self._webhook, message)
                if not 200 <= status < 300:
                    logger.warning("Monitoring alert post failed with HTTP %s", status)
                    continue
                with connection:
                    connection.execute(
                        "INSERT INTO card_alerts(card, status, sent_at) VALUES (?, ?, ?) "
                        "ON CONFLICT(card) DO UPDATE SET status=excluded.status, sent_at=excluded.sent_at",
                        (card.key, card.status, now.isoformat()),
                    )
                sent.append(message)
        return sent

    def _message(self, card: Card, recovered: bool) -> str:
        head = (f"🟢 MAYOS {card.label} is normal again" if recovered
                else f"🔴 MAYOS {card.label}: {STATUS_LABELS[card.status].lower()}")
        link = f"\n{self._site}/admin/monitoring?hours=24#monitoring-{card.section}" if self._site else ""
        return f"{head}\n{card.value} — {card.detail} (last {ALERT_WINDOW_HOURS} hours){link}"


def store_path(monitoring: Monitoring) -> Callable[[], Path | None]:
    return lambda: monitoring.store.path if monitoring.store is not None else None
