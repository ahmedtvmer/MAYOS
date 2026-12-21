"""Owner Monitoring page using the existing admin session and document shell."""

import asyncio
import csv
import io

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response

from svc.monitoring.measurements import LATENCY_BUCKETS_MS
from svc.monitoring.runtime import DEFAULT_WINDOW_HOURS, WINDOWS
from svc.routers.admin import _admin_nav, _document, not_found_response, session_token_for_request

router = APIRouter(prefix="/admin", tags=["admin"])
CSV_COLUMNS = ("hour_utc", "traffic", "method", "route", "status_class", "requests")
# Spreadsheet apps run a cell starting with one of these as a formula.
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

ABOUT = (
    '<details class="health-panel monitoring-about"><summary>About this page</summary>'
    '<p>UTC hourly totals, including the current partial hour. The 1 hour window is the current UTC hour; '
    'longer windows include the preceding 23 or 167 hours. Trends run oldest to newest. '
    'History is retained for 30 days.</p>'
    '<p>Each card is green (good), amber (watch) or red (act). A card stays grey until the window has enough '
    'traffic to judge: 100 API requests, or 20 chat replies. A red card posts one Discord alert, and one more '
    'when it is green again; Uptime and Sentry send their own alerts.</p></details>'
)


def _hours(request: Request) -> int:
    selected = request.query_params.get("hours", str(DEFAULT_WINDOW_HOURS))
    return next((hours for hours in WINDOWS if str(hours) == selected), DEFAULT_WINDOW_HOURS)


def _cell(value: object) -> str:
    text = str(value)
    return "'" + text if text.startswith(FORMULA_PREFIXES) else text


def requests_csv(rows: list[dict]) -> str:
    """API request rows by hour, route and status, one latency bucket per column."""
    buckets = [str(bound) for bound in LATENCY_BUCKETS_MS] + ["+Inf"]
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow([*CSV_COLUMNS, *(f"le_{bound}_ms" if bound != "+Inf" else "over_max" for bound in buckets)])
    for row in sorted(rows, key=lambda row: (row["hour_utc"], row["dimensions"].get("route", ""))):
        dimensions = row["dimensions"]
        writer.writerow([_cell(value) for value in (
            row["hour_utc"], dimensions.get("traffic", ""), dimensions.get("method", ""),
            dimensions.get("route", ""), dimensions.get("status_class", ""), row["count"],
            *(row["buckets"].get(bound, 0) for bound in buckets),
        )])
    return output.getvalue()


@router.get("/monitoring", response_class=HTMLResponse, include_in_schema=False)
async def admin_monitoring_page(request: Request):
    security = request.app.state.admin_security
    session = security.get_session(session_token_for_request(request))
    if session is None:
        return not_found_response()
    hours = _hours(request)
    links = "".join(
        f'<a class="nav-link" href="/admin/monitoring?hours={window}"'
        + (' aria-current="page"' if window == hours else '') + f'>{label}</a>'
        for window, label in WINDOWS.items()
    )
    panels = await asyncio.to_thread(request.app.state.monitoring.render, hours)
    body = (
        _admin_nav(session.csrf_token, security.login_alert_failed, "monitoring")
        + '<main><h1>Monitoring</h1><nav class="monitoring-windows" aria-label="Measurement window">'
        + links + '</nav>' + panels + ABOUT + '</main>'
    )
    return _document("Monitoring", body)


@router.get("/monitoring.csv", include_in_schema=False)
async def admin_monitoring_csv(request: Request):
    security = request.app.state.admin_security
    if security.get_session(session_token_for_request(request)) is None:
        return not_found_response()
    hours = _hours(request)
    views = await asyncio.to_thread(request.app.state.monitoring.views, hours)
    view = views.get("api")
    return Response(
        requests_csv(view.rows if view is not None else []),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="mayos-requests-{hours}h.csv"',
                 "Cache-Control": "no-store"},
    )
