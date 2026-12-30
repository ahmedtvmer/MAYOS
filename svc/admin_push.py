"""The Notifications section of the Owner dashboard Activity page (#1205)."""

from __future__ import annotations

import html
from typing import Any


def push_section(rows: list[dict[str, Any]]) -> str:
    """Sent, shown and tapped per push type; totals only."""
    if not rows:
        body = "<p>No notifications sent in this period.</p>"
    else:
        cells = "".join(
            "<tr>"
            f"<td>{html.escape(row['label'])}</td>"
            f'<td class="num">{row["sent"]}</td>'
            f'<td class="num">{row["shown"]}</td>'
            f'<td class="num">{row["tapped"]}</td>'
            f'<td class="num">{row["unknown"]}</td>'
            "</tr>"
            for row in rows
        )
        body = (
            '<div class="table-scroll"><table class="activity-table">'
            '<thead><tr><th>Type</th><th class="num">Sent</th><th class="num">Shown</th>'
            '<th class="num">Tapped</th><th class="num">Not known</th></tr></thead>'
            f"<tbody>{cells}</tbody></table></div>"
        )
    return (
        '<section class="health-panel"><h2>Notifications</h2>'
        + body
        + '<p class="activity-caption">Counted once per device, for every account, over the last 90 days at most. '
        "Not known: sent to an app version that can't report back. Reminders the Android app schedules on the "
        "phone itself are not counted.</p></section>"
    )
