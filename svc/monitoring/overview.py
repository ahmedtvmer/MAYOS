"""Overview cards (#965): eight graded numbers built from the tiles' own rows."""

from __future__ import annotations

import html
import math
from collections import defaultdict
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from svc.monitoring.health import (
    MIN_API_REQUESTS,
    MIN_CHAT_TURNS,
    STATUS_LABELS,
    THRESHOLDS,
    Card,
    Status,
)
from svc.monitoring.measurements import LATENCY_BUCKETS_MS, percentile_estimate

if TYPE_CHECKING:  # runtime imports this module; avoid the cycle at import time.
    from svc.monitoring.runtime import MonitoringView

FAILED_OUTCOMES = frozenset({"error", "timeout"})
SERVER_METRICS = (("cpu_percent", "CPU"), ("memory_percent", "memory"), ("disk_percent", "disk"))


def _rows(views: dict[str, MonitoringView], key: str) -> list[dict[str, Any]]:
    view = views.get(key)
    return view.rows if view is not None else []


def _count(rows: list[dict[str, Any]]) -> int:
    return sum(row["count"] for row in rows)


def _p95(rows: list[dict[str, Any]]) -> float | None:
    buckets: dict[str, int] = defaultdict(int)
    for row in rows:
        for bound, count in row["buckets"].items():
            buckets[bound] += count
    return percentile_estimate(buckets, 0.95)


def _duration(milliseconds: float | None) -> str:
    if milliseconds is None:
        return "No samples"
    if math.isinf(milliseconds):
        return f"over {LATENCY_BUCKETS_MS[-1] / 1000:g} s"
    if milliseconds >= 1000:
        return f"~{milliseconds / 1000:g} s"
    return f"~{milliseconds:g} ms"


def _grade(key: str, value: float | None) -> Status:
    return "none" if value is None else THRESHOLDS[key].grade(value)


def _requests(views: dict[str, MonitoringView]) -> list[dict[str, Any]]:
    # Player-facing requests: API and streaming chat, never the health probes.
    return [row for row in _rows(views, "api") if row["dimensions"].get("traffic") in ("api", "streaming")]


def _api_errors(views: dict[str, MonitoringView], providers: dict[str, Any]) -> Card:
    rows = _requests(views)
    total = _count(rows)
    errors = _count([row for row in rows if row["dimensions"].get("status_class") == "5xx"])
    share = 100 * errors / total if total >= MIN_API_REQUESTS else None
    return Card("api_errors", "API errors", "api",
                "—" if share is None else f"{share:.2f}%",
                f"5xx in {total:,} requests", _grade("api_errors", share))


def _api_speed(views: dict[str, MonitoringView], providers: dict[str, Any]) -> Card:
    rows = [row for row in _rows(views, "api") if row["dimensions"].get("traffic") == "api"]
    p95 = _p95(rows) if _count(rows) >= MIN_API_REQUESTS else None
    return Card("api_speed", "API speed", "api",
                "—" if p95 is None else _duration(p95),
                "p95, without chat streams", _grade("api_speed", p95))


def _chat_first_word(views: dict[str, MonitoringView], providers: dict[str, Any]) -> Card:
    chat = [row for row in _rows(views, "inference") if row["dimensions"].get("purpose") == "chat"]
    turns = [row for row in chat if row["metric"] == "latency"]
    first_words = [row for row in chat if row["metric"] == "ttft"]
    enough = _count(turns) >= MIN_CHAT_TURNS
    p95 = _p95(first_words) if enough else None
    full = _p95(turns) if enough else None
    detail = f"p95 of {_count(turns):,} replies" + (f"; full reply {_duration(full)}" if full is not None else "")
    return Card("chat_first_word", "Chat first word", "ai",
                "—" if p95 is None else _duration(p95), detail, _grade("chat_first_word", p95))


def _ai_failures(views: dict[str, MonitoringView], providers: dict[str, Any]) -> Card:
    turns = [row for row in _rows(views, "inference") if row["metric"] == "latency"]
    total = _count(turns)
    failed = _count([row for row in turns if row["dimensions"].get("outcome") in FAILED_OUTCOMES])
    timeouts = _count([row for row in turns if row["dimensions"].get("outcome") == "timeout"])
    share = 100 * failed / total if total >= MIN_CHAT_TURNS else None
    detail = f"{total:,} turns" + (f"; timeouts {100 * timeouts / total:.1f}%" if share is not None else "")
    return Card("ai_failures", "AI failures", "ai",
                "—" if share is None else f"{share:.1f}%", detail, _grade("ai_failures", share))


def _connection_failures(views: dict[str, MonitoringView], providers: dict[str, Any]) -> Card:
    failures = _rows(views, "client_connection_failures")
    requests = _count(_requests(views))
    per_thousand = 1000 * _count(failures) / requests if requests >= MIN_API_REQUESTS else None
    by_platform = {platform: _count([row for row in failures if row["dimensions"].get("platform") == platform])
                   for platform in ("web", "android")}
    return Card("connection_failures", "App connection failures", "clients",
                "—" if per_thousand is None else f"{per_thousand:.1f}",
                f"per 1,000 requests; web {by_platform['web']:,} · android {by_platform['android']:,}",
                _grade("connection_failures", per_thousand))


def _server(views: dict[str, MonitoringView], providers: dict[str, Any]) -> Card:
    resources = providers.get("resources")
    current: dict[str, float] = dict(getattr(resources, "current", {}) or {})
    peaks: dict[str, float] = {}
    hourly: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0, 0])
    for row in _rows(views, "resources"):
        hourly[row["metric"], row["hour_utc"]][0] += row["total"]
        hourly[row["metric"], row["hour_utc"]][1] += row["count"]
    for (metric, _), (total, count) in hourly.items():
        if count:
            peaks[metric] = max(peaks.get(metric, 0.0), total / count)
    worst = [(max(current.get(metric, -1.0), peaks.get(metric, -1.0)), label)
             for metric, label in SERVER_METRICS if metric in current or metric in peaks]
    if not worst:
        return Card("server", "Server", "server", "—", "No samples yet", "none")
    value, label = max(worst)
    shown = " · ".join(f"{current[metric]:.0f}%" if metric in current else "—" for metric, _ in SERVER_METRICS)
    return Card("server", "Server", "server", shown,
                f"CPU · memory · disk now; worst {value:.0f}% ({label})", _grade("server", value))


def _uptime(views: dict[str, MonitoringView], providers: dict[str, Any]) -> Card:
    uptime = getattr(providers.get("outside"), "uptime", None)
    if uptime is None or uptime[0] is None:
        return Card("uptime", "Uptime", "outside", "—", "UptimeRobot not available", "none", alerts=False)
    ratio, down = uptime
    status: Status = "bad" if down else _grade("uptime", ratio)
    return Card("uptime", "Uptime", "outside", f"{ratio:.2f}%",
                "a monitor is down now" if down else "7 days, lowest monitor", status, alerts=False)


def _sentry(views: dict[str, MonitoringView], providers: dict[str, Any]) -> Card:
    first_seen = getattr(providers.get("outside"), "sentry_first_seen", None)
    view = views.get("outside")
    if first_seen is None or view is None:
        return Card("sentry", "Sentry", "outside", "—", "Sentry not available", "none", alerts=False)
    new = sum(view.first_hour <= instant <= view.now for instant in first_seen)
    return Card("sentry", "Sentry", "outside", f"{new:,}", "new unresolved issues in this window",
                _grade("sentry", new), alerts=False)


CARD_BUILDERS: tuple[Callable[[dict[str, MonitoringView], dict[str, Any]], Card], ...] = (
    _uptime, _api_errors, _api_speed, _chat_first_word, _ai_failures, _connection_failures, _server, _sentry,
)


def build_cards(views: dict[str, MonitoringView], providers: dict[str, Any]) -> list[Card]:
    return [builder(views, providers) for builder in CARD_BUILDERS]


def render_cards(cards: list[Card]) -> str:
    items = "".join(
        f'<a class="monitoring-card monitoring-status-{card.status}" href="#monitoring-{card.section}" '
        f'data-card="{card.key}">'
        f'<span class="monitoring-card-label"><span class="monitoring-dot" aria-hidden="true"></span>'
        f'{html.escape(card.label)}</span>'
        f'<span class="monitoring-card-value">{html.escape(card.value)}</span>'
        f'<span class="monitoring-card-detail">{html.escape(card.detail)}</span>'
        f'<span class="monitoring-card-status">{STATUS_LABELS[card.status]}</span></a>'
        for card in cards
    )
    return f'<section class="monitoring-overview" id="monitoring-overview" aria-label="Overview">{items}</section>'
