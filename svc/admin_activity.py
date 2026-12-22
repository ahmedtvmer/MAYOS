"""HTML and inline SVG presentation for the Owner dashboard Activity page (#1137)."""

from __future__ import annotations

import html
from typing import Any

_PERIOD_LINKS: tuple[tuple[str, str], ...] = (
    ("7", "7 days"),
    ("30", "30 days"),
    ("all", "All (up to a year)"),
)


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
        f"<dt>Active accounts (30 days)</dt><dd>{visitors['active_30_days']}</dd>"
        "</dl>"
        '<p class="activity-caption">Active accounts logged a workout or recorded a coaching '
        "action in the last 30 days; a visit alone does not make an account active.</p>"
        "</section>"
    )


def _visitors_chart_svg(chart: dict[str, Any]) -> str:
    bars = chart["bars"]
    max_val = max(int(chart["max_visitors"]), 1)
    width = 600
    height = 180
    pad_left = 34
    pad_right = 8
    pad_top = 14
    pad_bottom = 26
    plot_width = width - pad_left - pad_right
    plot_height = height - pad_top - pad_bottom
    count = len(bars)
    slot = plot_width / max(1, count)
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
        x = pad_left + index * slot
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

    axis_labels = [
        f'<text class="activity-axis-label" x="{pad_left - 4}" y="{pad_top + 4}" text-anchor="end">{chart["max_visitors"]}</text>',
        f'<text class="activity-axis-label" x="{pad_left - 4}" y="{baseline_y}" text-anchor="end">0</text>',
        f'<text class="activity-axis-label" x="{pad_left}" y="{height - 6}" text-anchor="start">{html.escape(bars[0]["short_label"])}</text>',
    ]
    if count > 2:
        mid = bars[count // 2]["short_label"]
        axis_labels.append(
            f'<text class="activity-axis-label" x="{pad_left + plot_width / 2:.1f}" y="{height - 6}" text-anchor="middle">{html.escape(mid)}</text>'
        )
    if count > 1:
        axis_labels.append(
            f'<text class="activity-axis-label" x="{width - pad_right}" y="{height - 6}" text-anchor="end">{html.escape(bars[-1]["short_label"])}</text>'
        )

    return (
        f'<svg class="activity-chart" viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="{escaped_label}"><title>{escaped_label}</title>'
        f'<line class="activity-axis" x1="{pad_left}" y1="{baseline_y}" x2="{width - pad_right}" y2="{baseline_y}" />'
        + "".join(rects)
        + "".join(axis_labels)
        + "</svg>"
    )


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
        f"<td>{bar['visitors']}</td>"
        "</tr>"
        for bar in chart["bars"]
    )
    details = (
        '<details class="activity-numbers"><summary>Show the numbers</summary>'
        '<div class="table-scroll"><table class="activity-table">'
        f"<thead><tr><th>{col_label}</th><th>Visitors</th></tr></thead>"
        f"<tbody>{table_rows}</tbody></table></div></details>"
    )
    return (
        f'<section class="health-panel"><h2>{heading}</h2>'
        + _visitors_chart_svg(chart)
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
            f"<td>{bucket['count']}</td>"
            f"<td>{_fmt_pct(bucket['share'])}</td>"
            "</tr>"
            for bucket in visit_days["buckets"]
        )
        buckets_html = (
            '<div class="table-scroll"><table class="activity-table">'
            "<thead><tr><th>Visit days</th><th>Players</th><th>Share</th></tr></thead>"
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
            f"<td>{row['players']}</td>"
            f"<td>{_fmt_pct(row['share'])}</td>"
            f"<td>{_fmt_num(row['mean_days'])}</td>"
            f"<td>{row['total_times']}</td>"
            "</tr>"
            for row in features
        )
        body = (
            '<div class="table-scroll"><table class="activity-table">'
            "<thead><tr><th>Activity</th><th>Players</th><th>Share</th>"
            "<th>Days / Player</th><th>Total</th></tr></thead>"
            f"<tbody>{rows}</tbody></table></div>"
        )
    return (
        '<section class="health-panel"><h2>What Players do</h2>'
        + body
        + '<p class="activity-caption">Weight logs and program changes are counted only '
        "since this record started.</p></section>"
    )


def _funnel_section(funnel: dict[str, Any]) -> str:
    if funnel["finished_setup"] == 0:
        body = "<p>No Players have finished setup in the stored record yet.</p>"
    else:
        rows = "".join(
            "<tr>"
            f"<td>{html.escape(step['label'])}</td>"
            f"<td>{step['count']}</td>"
            f"<td>{_fmt_pct(step['share'])}</td>"
            "</tr>"
            for step in funnel["steps"]
        )
        body = (
            '<div class="table-scroll"><table class="activity-table">'
            "<thead><tr><th>Step</th><th>Players</th><th>Share of setup</th></tr></thead>"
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
            f"<td>{html.escape(metric['label'])}</td>"
            f"<td>{_fmt_num(metric['median_all'])}</td>"
            f"<td>{_fmt_num(metric['median_users'])}</td>"
            f"<td>{metric['user_count']}</td>"
            "</tr>"
            for metric in typical["metrics"]
        )
        body = (
            f"<p>Median days used: <strong>{_fmt_num(typical['median_days_used'])}</strong> "
            f"(across {typical['visiting_players']} visiting "
            f"{'Player' if typical['visiting_players'] == 1 else 'Players'}).</p>"
            '<div class="table-scroll"><table class="activity-table">'
            "<thead><tr><th>Weekly pace</th><th>Median (all)</th>"
            "<th>Median (among users)</th><th>Players who used it</th></tr></thead>"
            f"<tbody>{rows}</tbody></table></div>"
        )
    return '<section class="health-panel"><h2>The typical Player</h2>' + body + "</section>"


def activity_page(report: dict[str, Any]) -> str:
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
        + "</main>"
    )
