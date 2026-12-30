"""Discover independent tile modules and isolate all monitoring failures."""

from __future__ import annotations

import asyncio
import importlib
import logging
import pkgutil
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Lock
from typing import Any, Protocol
from uuid import uuid4

from svc.monitoring.measurements import HourlyMeasurements
from svc.monitoring.store import MetricsStore

logger = logging.getLogger(__name__)
FLUSH_INTERVAL_SECONDS = 60
WINDOWS = {1: "1 hour", 24: "24 hours", 168: "7 days"}
DEFAULT_WINDOW_HOURS = 24
# Page order. A provider names its section with a ``section`` attribute;
# a tile without one lands in "Other" after these.
SECTIONS = {
    "api": "API",
    "ai": "Chat and AI",
    "clients": "App connections",
    "home_cards": "Home cards",
    "server": "Server",
    "outside": "Uptime and Sentry",
}


@dataclass(frozen=True)
class MonitoringView:
    hours: int
    now: datetime
    rows: list[dict[str, Any]]

    @property
    def first_hour(self) -> datetime:
        return self.now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=self.hours - 1)


class MonitoringProvider(Protocol):
    """A tile module exports create_provider(app), returning this interface.

    Add the file under svc.monitoring.tiles; discovery needs no registry edit.
    recorders can use measurements.observe() from their existing timing seam.
    sample() runs once a minute in a worker thread for periodic resources or
    cached read-only outside-service reads. render() receives only its own rows.
    An optional ``section`` attribute places the tile on the page (SECTIONS);
    an optional raw(view) returns bulky tables for the closed Raw data block.
    Keep all dimension vocabularies bounded and free of personal data.
    """

    key: str
    measurements: HourlyMeasurements

    def sample(self) -> None: ...
    def render(self, view: MonitoringView) -> str: ...


class Monitoring:
    def __init__(self, app: Any) -> None:
        self.process_id = uuid4().hex
        self.store: MetricsStore | None = None
        self.providers: list[MonitoringProvider] = []
        self._io_lock = Lock()
        self._discover(app)

    def _discover(self, app: Any) -> None:
        from svc.monitoring import tiles

        for module in pkgutil.iter_modules(tiles.__path__, tiles.__name__ + "."):
            if module.name.rsplit(".", 1)[-1].startswith("_"):
                continue
            try:
                provider = importlib.import_module(module.name).create_provider(app)
                if any(existing.key == provider.key for existing in self.providers):
                    raise ValueError("duplicate monitoring provider")
                self.providers.append(provider)
            except Exception:
                logger.exception("Monitoring provider could not load: %s", module.name)

    def flush(self) -> None:
        with self._io_lock:
            for provider in self.providers:
                self._flush_provider(provider)

    def _flush_provider(self, provider: MonitoringProvider) -> None:
        pending = []
        try:
            provider.sample()
        except Exception:
            logger.exception("Monitoring measurement failed: %s", provider.key)
        if self.store is None:
            return
        try:
            pending = provider.measurements.pending()
            self.store.write(self.process_id, provider.key, pending, datetime.now(UTC))
        except Exception:
            provider.measurements.retry(pending)
            logger.exception("Monitoring write failed: %s", provider.key)

    def views(self, hours: int, now: datetime | None = None) -> dict[str, MonitoringView]:
        """Each provider's own rows for the window: history plus this process."""
        now = now or datetime.now(UTC)
        views, _ = self._views(hours, now)
        return views

    def _views(self, hours: int, now: datetime) -> tuple[dict[str, MonitoringView], str]:
        cutoff = MonitoringView(hours, now, []).first_hour
        with self._io_lock:
            rows, notice = self._history(cutoff)
            views = {}
            for provider in self.providers:
                own = [row for row in rows if row["provider"] == provider.key]
                try:
                    own += provider.measurements.snapshot()
                except Exception:
                    logger.exception("Monitoring snapshot failed: %s", provider.key)
                own = [row for row in own if cutoff.isoformat() <= row["hour_utc"] <= now.isoformat()]
                views[provider.key] = MonitoringView(hours, now, own)
        return views, notice

    def cards(self, hours: int, now: datetime | None = None) -> list[Any]:
        from svc.monitoring.overview import build_cards

        return build_cards(self.views(hours, now), {provider.key: provider for provider in self.providers})

    def render(self, hours: int) -> str:
        from svc.monitoring.overview import build_cards, render_cards

        views, notice = self._views(hours, datetime.now(UTC))
        sections: dict[str, list[str]] = {key: [] for key in SECTIONS}
        raw: list[str] = []
        for provider in self.providers:
            view = views[provider.key]
            section = getattr(provider, "section", "other")
            try:
                sections.setdefault(section, []).append(provider.render(view))
                if hasattr(provider, "raw"):
                    raw.append(provider.raw(view))
            except Exception:
                logger.exception("Monitoring tile failed: %s", provider.key)
                sections.setdefault(section, []).append(
                    '<section class="health-panel"><h2>Measurement unavailable</h2></section>')
        try:
            overview = render_cards(build_cards(views, {provider.key: provider for provider in self.providers}))
        except Exception:
            logger.exception("Monitoring overview failed")
            overview = '<section class="health-panel"><h2>Overview unavailable</h2></section>'
        shown = [(key, SECTIONS.get(key, "Other"), "".join(parts)) for key, parts in sections.items()
                 if "".join(parts)]
        jump = "".join(f'<a href="#monitoring-{key}">{label}</a>' for key, label, _ in shown)
        if raw:
            jump += '<a href="#monitoring-raw">Raw data</a>'
        body = "".join(
            f'<h2 class="monitoring-section" id="monitoring-{key}">{label}</h2>'
            f'<div class="monitoring-section-body">{markup}</div>'
            for key, label, markup in shown
        )
        return (notice + overview
                + f'<nav class="monitoring-jump" aria-label="Monitoring sections">{jump}</nav>'
                + body + "".join(raw))

    def _history(self, cutoff: datetime) -> tuple[list[dict[str, Any]], str]:
        if self.store is None:
            return [], '<p>History storage unavailable; showing current process measurements.</p>'
        try:
            return self.store.history(self.process_id, cutoff), ""
        except Exception:
            logger.exception("Monitoring history read failed")
            return [], '<p>History unavailable; showing current process measurements.</p>'


async def flush_loop(monitoring: Monitoring, alerts: Any = None) -> None:
    """Flush each minute, then let card alerts (#965) judge the stored hours."""
    while True:
        await asyncio.to_thread(monitoring.flush)
        if alerts is not None:
            try:
                await asyncio.to_thread(alerts.check, monitoring)
            except Exception:
                logger.exception("Monitoring alerts failed")
        await asyncio.sleep(FLUSH_INTERVAL_SECONDS)
