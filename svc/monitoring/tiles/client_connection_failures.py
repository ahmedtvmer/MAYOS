"""Client connection-failure counts by hour, type, platform, and window."""

import html
from collections import defaultdict
from datetime import timedelta
from typing import Any

from svc.connection_failures import ConnectionFailureMetrics
from svc.monitoring.presentation import trend
from svc.monitoring.runtime import MonitoringView

_FAILURE_TYPES = (
    ("dns", "DNS"),
    ("connect_timeout", "Connect timeout"),
    ("receive_timeout", "Receive timeout"),
    ("connection_reset", "Connection reset"),
    ("other", "Other"),
)
_PLATFORMS = (("web", "Web"), ("android", "Android"))


def _hourly_details(hours: list[str], counts: list[int]) -> str:
    entries = "".join(
        f'<li><time datetime="{hour}">{hour[:10]} {hour[11:16]} UTC</time>: {count:,}</li>'
        for hour, count in zip(hours, counts) if count
    )
    if not entries:
        return '<p>No failures in this window.</p>'
    return '<details><summary>Hourly totals</summary><ul>' + entries + '</ul></details>'


class ClientConnectionFailureProvider:
    key = "client_connection_failures"
    section = "clients"

    def __init__(self, metrics: ConnectionFailureMetrics) -> None:
        self.measurements = metrics.measurements

    def sample(self) -> None:
        pass

    def render(self, view: MonitoringView) -> str:
        counts: dict[tuple[str, str, str], int] = defaultdict(int)
        for row in view.rows:
            dimensions = row["dimensions"]
            counts[
                row["hour_utc"],
                dimensions["failure_type"],
                dimensions["platform"],
            ] += row["count"]
        hours = [(view.first_hour + timedelta(hours=index)).isoformat() for index in range(view.hours)]
        totals = [sum(count for (hour_utc, _, _), count in counts.items() if hour_utc == hour) for hour in hours]
        # Only the type and platform pairs that happened; an empty table row says nothing.
        rows = [row for failure in _FAILURE_TYPES for platform in _PLATFORMS
                if (row := self._table_row(hours, counts, failure, platform))]
        table = (
            '<div class="table-scroll"><table><thead><tr><th>Type</th><th>Platform</th>'
            '<th>Failures</th><th>Last seen</th><th>Hourly counts</th></tr></thead><tbody>'
            + "".join(rows) + "</tbody></table></div>"
            if rows else '<p>No failures in this window.</p>'
        )
        return (
            '<section class="health-panel monitoring-tile" id="client-connection-failures">'
            '<h2>Client connection failures</h2>'
            + (trend(totals, "All connection failures, hourly; empty hours shown as zero") if rows else "")
            + table
            + '<details class="monitoring-about"><summary>About these numbers</summary>'
            '<p>Failures without an HTTP response, counted by UTC hour, type, and platform. '
            'Route templates are retained; account ids, request bodies, and query strings are not.</p>'
            '</details></section>'
        )

    @staticmethod
    def _table_row(
        hours: list[str],
        counts: dict[tuple[str, str, str], int],
        failure: tuple[str, str],
        platform: tuple[str, str],
    ) -> str:
        failure_key, failure_label = failure
        platform_key, platform_label = platform
        hourly = [counts.get((hour, failure_key, platform_key), 0) for hour in hours]
        total = sum(hourly)
        if not total:
            return ""
        last = max(hour for hour, count in zip(hours, hourly) if count)
        return (
            f"<tr><td>{html.escape(failure_label)}</td>"
            f"<td>{html.escape(platform_label)}</td><td>{total:,}</td>"
            f'<td><time datetime="{last}">{last[:10]} {last[11:16]} UTC</time></td>'
            f"<td>{_hourly_details(hours, hourly)}</td></tr>"
        )


def create_provider(app: Any) -> ClientConnectionFailureProvider:
    return ClientConnectionFailureProvider(app.state.connection_failure_metrics)
