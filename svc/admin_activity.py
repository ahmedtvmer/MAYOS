"""HTML and inline SVG presentation for the Owner dashboard Activity page (#1137)."""

from __future__ import annotations

import html
from datetime import date
from typing import Any

_PERIOD_LINKS: tuple[tuple[str, str], ...] = (
    ("7", "7 days"),
    ("30", "30 days"),
    ("all", "All (up to a year)"),
)

_MONTH_ABBR: tuple[str, ...] = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)

_TYPICAL_ROW_LABELS: dict[str, str] = {
    "Chat messages per week": "Chat messages",
    "Workouts per week": "Workouts",
    "Meals logged or ticked per week": "Meals",
}


def _fmt_pct(share: float | None) -> str:
    if share is None:
        return "—"
    return f"{round(share * 100)}%"


def _fmt_num(value: float | None) -> str:
    if value is None:
        return "—"
    rounded = round(value, 1)
    if rounded == int(rounded):
        return str(int(rounded))
    return f"{rounded:.1f}"


def _fmt_short_date(iso_day: str, include_year: bool) -> str:
    parsed = date.fromisoformat(iso_day)
    month = _MONTH_ABBR[parsed.month - 1]
    if include_year:
        return f"{parsed.day} {month} {parsed.year}"
    return f"{parsed.day} {month}"


def _period_switcher(active_period: str) -> str:
    links = []
    for key, label in _PERIOD_LINKS:
        current = ' aria-current="page"' if key == active_period else ""
        links.append(
            f'<a class="nav-link" href="/admin/activity?period={key}"{current}>'
            f"{html.escape(label)}</a>"
        )
    return (
        '<nav class="monitoring-windows activity-periods" aria-label="Activity period">'
        + "".join(links)
        + "</nav>"
    )


def _visitors_section(visitors: dict[str, int]) -> str:
    return (
        '<section class="health-panel"><h2>Visitors</h2>'
        '<dl class="usage-totals">'
        f"<dt>Today</dt><dd>{visitors['today']}</dd>"
        f"<dt>Last 7 days</dt><dd>{visitors['last_7_days']}</dd>"
        f"<dt>Last 30 days</dt><dd>{visitors['last_30_days']}</dd>"
        f"<dt>All (up to a year)</dt><dd>{visitors['all_time']}</dd>"
        "</dl>"
        '<div class="activity-active-accounts">'
        '<dl class="usage-totals">'
        f"<dt>Active accounts (30 days)</dt><dd>{visitors['active_30_days']}</dd>"
        "</dl>"
        '<p class="activity-caption">Active accounts logged a workout or recorded a coaching '
        "action in the last 30 days; a visit alone does not make an account active.</p>"
        "</div>"
        "</section>"
    )


def _visitors_chart_svg(chart: dict[str, Any]) -> str:
    bars = chart["bars"]
    max_val = max(int(chart["max_visitors"]), 1)
    width = 600
    height = 140
    pad_top = 4
    pad_bottom = 2
    plot_height = height - pad_top - pad_bottom
    count = len(bars)
    slot = width / max(1, count)
    gap = 2.0 if count <= 45 else 1.0
    bar_width = max(2.0, slot - gap)
    baseline_y = pad_top + plot_height

    unit = "week" if chart["grouped_by_week"] else "day"
    aria_label = (
        f"Visitors per {unit} from {bars[0]['short_label']} to {bars[-1]['short_label']}; "
        f"peak {chart['max_visitors']}."
    )
    escaped_label = html.escape(aria_label, quote=True)

    rects: list[str] = []
    for index, bar in enumerate(bars):
        visitors = int(bar["visitors"])
        x = index * slot
        if visitors > 0:
            bar_h = max(2.0, (visitors / max_val) * plot_height)
            y = baseline_y - bar_h
            css_class = "activity-bar activity-bar-incomplete" if bar["incomplete"] else "activity-bar"
        else:
            bar_h = 2.0
            y = baseline_y - bar_h
            css_class = (
                "activity-bar activity-bar-zero activity-bar-incomplete"
                if bar["incomplete"]
                else "activity-bar activity-bar-zero"
            )
        bar_title = html.escape(
            f"{bar['label']}: {visitors} {'visitor' if visitors == 1 else 'visitors'}"
            + (" (incomplete)" if bar["incomplete"] else "")
        )
        rects.append(
            f'<rect class="{css_class}" x="{x:.1f}" y="{y:.1f}" '
            f'width="{bar_width:.1f}" height="{bar_h:.1f}">'
            f"<title>{bar_title}</title></rect>"
        )

    return (
        f'<svg class="activity-chart" viewBox="0 0 {width} {height}" '
        f'preserveAspectRatio="none" role="img" aria-label="{escaped_label}">'
        f"<title>{escaped_label}</title>"
        f'<line class="activity-axis" x1="0" y1="{baseline_y}" x2="{width}" y2="{baseline_y}" />'
        + "".join(rects)
        + "</svg>"
    )


def _visitors_chart_dates(bars: list[dict[str, Any]]) -> str:
    first_iso = bars[0]["short_label"]
    last_iso = bars[-1]["short_label"]
    include_year = date.fromisoformat(first_iso).year != date.fromisoformat(last_iso).year
    spans = [f"<span>{html.escape(_fmt_short_date(first_iso, include_year))}</span>"]
    if len(bars) > 2:
        mid_iso = bars[len(bars) // 2]["short_label"]
        spans.append(f"<span>{html.escape(_fmt_short_date(mid_iso, include_year))}</span>")
    if len(bars) > 1:
        spans.append(f"<span>{html.escape(_fmt_short_date(last_iso, include_year))}</span>")
    return '<div class="activity-chart-dates" aria-hidden="true">' + "".join(spans) + "</div>"


def _visitors_per_day_section(chart: dict[str, Any]) -> str:
    heading = "Visitors per week" if chart["grouped_by_week"] else "Visitors per day"
    if not chart["bars"]:
        return (
            f'<section class="health-panel"><h2>{heading}</h2>'
            "<p>No visits recorded in this period.</p></section>"
        )
    notes = ""
    if chart["grouped_by_week"]:
        notes += '<p class="activity-caption">Grouped by week (unique visitors per week).</p>'
    if chart["has_incomplete_days"]:
        notes += '<p class="note">Days before 23 November 2026 are incomplete.</p>'

    col_label = "Week" if chart["grouped_by_week"] else "UTC day"
    table_rows = "".join(
        "<tr>"
        f"<td>{html.escape(bar['label'])}{' (incomplete)' if bar['incomplete'] else ''}</td>"
        f'<td class="num">{bar["visitors"]}</td>'
        "</tr>"
        for bar in chart["bars"]
    )
    details = (
        '<details class="activity-numbers"><summary>Show the numbers</summary>'
        '<div class="table-scroll"><table class="activity-table">'
        f'<thead><tr><th>{col_label}</th><th class="num">Visitors</th></tr></thead>'
        f"<tbody>{table_rows}</tbody></table></div></details>"
    )
    return (
        f'<section class="health-panel"><h2>{heading}</h2>'
        f'<p class="activity-chart-meta">Highest: {chart["max_visitors"]}</p>'
        + _visitors_chart_svg(chart)
        + _visitors_chart_dates(chart["bars"])
        + notes
        + details
        + "</section>"
    )


def _visit_days_section(visit_days: dict[str, Any], came_back: dict[str, Any]) -> str:
    if visit_days["total_players"] == 0:
        buckets_html = "<p>No Players visited in this period.</p>"
    else:
        rows = "".join(
            "<tr>"
            f"<td>{html.escape(bucket['label'])}</td>"
            f'<td class="num">{bucket["count"]}</td>'
            f'<td class="num">{_fmt_pct(bucket["share"])}</td>'
            "</tr>"
            for bucket in visit_days["buckets"]
        )
        buckets_html = (
            '<div class="table-scroll"><table class="activity-table">'
            '<thead><tr><th>Visit days</th><th class="num">Players</th><th class="num">Share</th></tr></thead>'
            f"<tbody>{rows}</tbody></table></div>"
            '<p class="activity-caption">'
            f"Mean: {_fmt_num(visit_days['mean'])} days · "
            f"Median: {_fmt_num(visit_days['median'])} days"
            "</p>"
        )

    if came_back["eligible"] == 0:
        came_back_html = (
            "<h3>Came back</h3>"
            "<p>No Players joined at least 7 days ago yet.</p>"
        )
    else:
        came_back_html = (
            "<h3>Came back</h3>"
            f"<p><strong>{came_back['returned']} of {came_back['eligible']} "
            f"({_fmt_pct(came_back['share'])})</strong> Players who joined at least "
            "7 days ago visited on a second day (over all stored days).</p>"
        )

    return (
        '<section class="health-panel"><h2>How many days people used MAYOS</h2>'
        + buckets_html
        + came_back_html
        + "</section>"
    )


def _features_section(features: list[dict[str, Any]], has_activity: bool) -> str:
    if not has_activity:
        body = "<p>No Player activity recorded in this period.</p>"
    else:
        rows = "".join(
            "<tr>"
            f"<td>{html.escape(row['label'])}</td>"
            f'<td class="num">{row["players"]}</td>'
            f'<td class="num">{_fmt_pct(row["share"])}</td>'
            f'<td class="num">{_fmt_num(row["mean_days"])}</td>'
            f'<td class="num">{row["total_times"]}</td>'
            "</tr>"
            for row in features
        )
        body = (
            '<div class="table-scroll"><table class="activity-table">'
            '<thead><tr><th>Activity</th><th class="num">Players</th><th class="num">Share</th>'
            '<th class="num">Days each</th><th class="num">Times</th></tr></thead>'
            f"<tbody>{rows}</tbody></table></div>"
        )
    return (
        '<section class="health-panel"><h2>What Players do</h2>'
        + body
        + '<p class="activity-caption">Days each is the average days per Player who used it. '
        "Weight logs and program changes are counted only since this record started.</p></section>"
    )


def _funnel_section(funnel: dict[str, Any]) -> str:
    if funnel["finished_setup"] == 0:
        body = "<p>No Players have finished setup in the stored record yet.</p>"
    else:
        rows = "".join(
            "<tr>"
            f"<td>{html.escape(step['label'])}</td>"
            f'<td class="num">{step["count"]}</td>'
            f'<td class="num">{_fmt_pct(step["share"])}</td>'
            "</tr>"
            for step in funnel["steps"]
        )
        body = (
            '<div class="table-scroll"><table class="activity-table">'
            '<thead><tr><th>Step</th><th class="num">Players</th><th class="num">Share of setup</th></tr></thead>'
            f"<tbody>{rows}</tbody></table></div>"
            '<p class="activity-caption">Over all stored days.</p>'
        )
    return '<section class="health-panel"><h2>From setup to habit</h2>' + body + "</section>"


def _typical_player_section(typical: dict[str, Any]) -> str:
    if typical["visiting_players"] == 0:
        body = "<p>No Players visited in this period.</p>"
    else:
        rows = "".join(
            "<tr>"
            f"<td>{html.escape(_TYPICAL_ROW_LABELS.get(metric['label'], metric['label']))}</td>"
            f'<td class="num">{_fmt_num(metric["median_all"])}</td>'
            f'<td class="num">{_fmt_num(metric["median_users"])}</td>'
            f'<td class="num">{metric["user_count"]}</td>'
            "</tr>"
            for metric in typical["metrics"]
        )
        body = (
            f"<p>Median days used: <strong>{_fmt_num(typical['median_days_used'])}</strong> "
            f"(across {typical['visiting_players']} visiting "
            f"{'Player' if typical['visiting_players'] == 1 else 'Players'}).</p>"
            '<div class="table-scroll"><table class="activity-table">'
            '<caption class="activity-table-caption">Middle value per week.</caption>'
            '<thead><tr><th>Activity</th><th class="num">Everyone</th>'
            '<th class="num">Those who use it</th><th class="num">Players using it</th></tr></thead>'
            f"<tbody>{rows}</tbody></table></div>"
        )
    return '<section class="health-panel"><h2>The typical Player</h2>' + body + "</section>"


def activity_page(report: dict[str, Any], push_section: str = "") -> str:
    """Renders the full Activity page main element (totals only, no names or scripts)."""
    return (
        '<main class="activity-page"><h1>Activity</h1>'
        + _period_switcher(report["period"])
        + _visitors_section(report["visitors"])
        + _visitors_per_day_section(report["chart"])
        + _visit_days_section(report["visit_days"], report["came_back"])
        + _features_section(report["features"], report["has_feature_activity"])
        + _funnel_section(report["funnel"])
        + _typical_player_section(report["typical"])
        + push_section
        + "</main>"
    )
