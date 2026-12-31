"""Totals for the Home notifications and product-email cards (#1199).

The app reports the cards to PostHog only, so their totals are read back with a
read-only key. Each number is a count of people: no Account ids are requested,
stored or shown.
"""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

from service.analytics import POSTHOG_EU_API_HOST
from svc.monitoring.measurements import HourlyMeasurements
from svc.monitoring.runtime import MonitoringView
from svc.monitoring.tiles.outside import _CachedSource, _https_url, _integer

logger = logging.getLogger(__name__)

# PostHog stops a query after 10 seconds; the refresh runs on its own thread.
QUERY_TIMEOUT_SECONDS = 15.0
# The cards were merged on 2026-12-24, so no earlier event exists to scan.
FIRST_EVENT_DAY = "2026-12-24"
# One row label and HogQL condition per number, in page order.
TOTALS = (
    ("Saw the notifications card", "event = 'notifications_card_shown'"),
    ("Turned notifications on from it", "event = 'notifications_card_turned_on'"),
    ("Saw the product-email card", "event = 'product_email_card_shown'"),
    ("Said yes to product emails on it",
     "event = 'product_email_card_answered' AND properties.answer = 'yes'"),
)
# Release apps always send env=production, whichever server they talk to.
QUERY = (
    "SELECT " + ", ".join(f"uniqExactIf(distinct_id, {condition})" for _, condition in TOTALS)
    + " FROM events WHERE event IN ('notifications_card_shown', 'notifications_card_turned_on', "
    "'product_email_card_shown', 'product_email_card_answered') "
    f"AND properties.env = 'production' AND timestamp >= toDateTime('{FIRST_EVENT_DAY} 00:00:00')"
)


def _totals_markup(payload: Any) -> str:
    [row] = payload["results"]
    if len(row) != len(TOTALS):
        raise ValueError("Expected one number per total")
    return ('<dl class="usage-totals">'
            + "".join(f"<dt>{label}</dt><dd>{_integer(count):,}</dd>"
                      for (label, _), count in zip(TOTALS, row))
            + "</dl>")


class HomeCardsProvider:
    key = "home_cards"
    section = "home_cards"

    def __init__(self, app: Any) -> None:
        self.measurements = HourlyMeasurements()
        self._app = app
        self._read_key = os.getenv("POSTHOG_READ_KEY", "").strip()
        self._project_id = os.getenv("POSTHOG_PROJECT_ID", "").strip()
        self._host = os.getenv("POSTHOG_API_HOST", "").strip() or POSTHOG_EU_API_HOST
        configured = bool(self._read_key and self._project_id)
        self._cards = _CachedSource(
            self._load_totals if configured else None,
            "Waiting for first refresh." if configured
            else "Not configured: set POSTHOG_READ_KEY and POSTHOG_PROJECT_ID on the server.",
        )

    def _load_totals(self) -> str:
        host = _https_url(self._host).rstrip("/")
        with httpx.Client(timeout=QUERY_TIMEOUT_SECONDS, follow_redirects=False) as client:
            response = client.post(
                f"{host}/api/projects/{_integer(self._project_id)}/query/",
                headers={"Authorization": f"Bearer {self._read_key}"},
                json={"query": {"kind": "HogQLQuery", "query": QUERY}, "name": "owner dashboard home cards"},
            )
            response.raise_for_status()
            return _totals_markup(response.json())

    def sample(self) -> None:
        self._cards.sample()

    def _opted_in_now(self) -> str:
        db = getattr(self._app.state, "db", None)
        if db is None:
            return "Not available"
        try:
            return f"{db.count_product_email_opt_ins():,}"
        except Exception:
            logger.exception("Product-email total could not be read")
            return "Not available"

    def render(self, view: MonitoringView) -> str:
        return (
            '<div class="monitoring-grid">'
            + self._cards.render("Home cards")
            + '<section class="health-panel monitoring-tile"><h2>Product emails</h2>'
            f'<dl class="usage-totals"><dt>Accounts opted in now</dt><dd>{self._opted_in_now()}</dd></dl>'
            '<p>From MAYOS records: every account with product emails on, from the card or Settings, '
            'including accounts with analytics turned off.</p></section></div>'
            '<details class="monitoring-about"><summary>About these numbers</summary>'
            f'<p>Home cards count people, each once, since {FIRST_EVENT_DAY}; the window chosen above does not '
            'change them. They come from PostHog, so Players who turned analytics off are missing, and deleted '
            'accounts drop out. Test accounts are included. Turning notifications on in Settings is not '
            'counted.</p></details>'
        )


def create_provider(app: Any) -> HomeCardsProvider:
    return HomeCardsProvider(app)
