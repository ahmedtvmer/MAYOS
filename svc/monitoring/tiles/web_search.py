"""Web-search volume, cache hits and provider cost (#976).

Independent of product analytics consent: queries are recorded as counts and
USD only, never as text.
"""

from collections import defaultdict
from typing import Any

from service.web_search_metrics import WEB_SEARCH_OUTCOMES, set_recorder
from svc.monitoring.measurements import HourlyMeasurements
from svc.monitoring.runtime import MonitoringView
from svc.monitoring.tiles.api import _percentile_cells

CACHE_OUTCOMES = frozenset({"cache_hit"})
SOFT_OUTCOMES = frozenset({"no_results", "refused"})
FAILED_OUTCOMES = frozenset({"error", "timeout"})


def _rate(part: int, total: int) -> str:
    return f"{part / total:.2%}" if total else "—"


class WebSearchProvider:
    key = "web_search"
    section = "ai"

    def __init__(self) -> None:
        self.measurements = HourlyMeasurements()

    def record(self, provider: str, outcome: str, latency_ms: float, cost_usd: float) -> None:
        if outcome not in WEB_SEARCH_OUTCOMES:
            outcome = "error"
        dimensions = {"provider": provider, "outcome": outcome}
        self.measurements.observe("latency", latency_ms, dimensions)
        if cost_usd:
            self.measurements.observe("cost", cost_usd, dimensions)

    def sample(self) -> None:
        pass  # Searches record their completion; no periodic sampling is needed.

    def render(self, view: MonitoringView) -> str:
        by_provider: dict[str, list] = defaultdict(list)
        for row in view.rows:
            dimensions = row["dimensions"]
            if dimensions.get("provider"):
                by_provider[dimensions["provider"]].append(row)

        body = []
        for provider, rows in sorted(by_provider.items()):
            turns = [row for row in rows if row["metric"] == "latency"]
            costs = [row for row in rows if row["metric"] == "cost"]
            count = sum(row["count"] for row in turns)
            if not count:
                continue

            def outcome_count(name: str) -> int:
                return sum(row["count"] for row in turns if row["dimensions"]["outcome"] == name)

            hits = sum(outcome_count(name) for name in CACHE_OUTCOMES)
            failed = sum(outcome_count(name) for name in FAILED_OUTCOMES)
            cost_usd = sum(row["count"] * row["value"] for row in costs)
            body.append(
                f'<tr><th scope="row">{provider}</th><td>{count:,}</td>'
                f"<td>{_rate(hits, count)}</td><td>{_rate(failed, count)}</td>"
                + _percentile_cells(turns)
                + f"<td>${cost_usd:,.3f}</td></tr>"
            )
        return (
            '<section class="health-panel monitoring-tile" id="web-search"><h2>Web search</h2>'
            '<details class="monitoring-about"><summary>About these numbers</summary>'
            "<p>Counts every web_search tool run: machine identification and food prices. "
            "Cache hit rate is measured against all runs; failures include provider errors and timeouts. "
            "Cost is the provider list price per query; cache hits cost nothing. "
            "Queries are never recorded, only counts and dollars.</p></details>"
            '<div class="table-scroll"><table><thead><tr><th>Provider</th><th>Searches</th>'
            "<th>Cache hit rate</th><th>Failure rate</th>"
            "<th>Latency p50</th><th>Latency p95</th><th>Latency p99</th><th>Provider cost</th>"
            "</tr></thead><tbody>"
            + ("".join(body) or '<tr><td colspan="8">No web searches recorded yet.</td></tr>')
            + "</tbody></table></div></section>"
        )


def create_provider(app: Any) -> WebSearchProvider:
    provider = WebSearchProvider()
    set_recorder(provider.record)
    return provider
