"""Monitoring overview cards, CSV download and Discord card alerts (#965)."""

from datetime import UTC, datetime, timedelta

from svc.monitoring.alerts import CardAlerts
from svc.monitoring.health import Card
from svc.monitoring.overview import build_cards
from svc.monitoring.runtime import MonitoringView
from svc.routers.admin_monitoring import requests_csv
from tests.test_admin_dashboard import _login, admin_api  # noqa: F401

NOW = datetime(2026, 12, 3, 10, 30, tzinfo=UTC)
HOUR = NOW.replace(minute=0).isoformat()


def _api_row(status_class, count, bucket="100", route="/profile", traffic="api"):
    return {"hour_utc": HOUR, "metric": "latency", "count": count, "total": 0.0, "buckets": {bucket: count},
            "dimensions": {"traffic": traffic, "method": "GET", "route": route, "status_class": status_class}}


def _card(rows, key):
    views = {"api": MonitoringView(24, NOW, rows)}
    return next(card for card in build_cards(views, {}) if card.key == key)


def test_api_error_card_is_red_above_one_percent_and_grey_below_the_minimum_sample():
    red = _card([_api_row("2xx", 980), _api_row("5xx", 20)], "api_errors")
    grey = _card([_api_row("2xx", 49), _api_row("5xx", 20)], "api_errors")
    green = _card([_api_row("2xx", 1000)], "api_errors")

    assert (red.status, red.value) == ("bad", "2.00%")
    assert (grey.status, grey.value) == ("none", "—")
    assert green.status == "ok"


def test_api_speed_ignores_probes_and_grades_the_p95():
    slow = [_api_row("2xx", 200, bucket="2500"), _api_row("2xx", 5000, bucket="5", traffic="probe")]

    assert _card(slow, "api_speed").status == "bad"


def test_page_shows_cards_section_links_and_about_and_the_csv_is_owner_only(admin_api):  # noqa: F811
    client, _, now, _ = admin_api
    assert client.get("/admin/monitoring.csv").status_code == 404
    assert _login(client, now[0]).status_code == 303

    page = client.get("/admin/monitoring").text
    for key in ("uptime", "api_errors", "api_speed", "chat_first_word", "ai_failures",
                "connection_failures", "server", "sentry"):
        assert f'data-card="{key}"' in page
    assert '<nav class="monitoring-jump"' in page and 'href="#monitoring-api"' in page
    assert "About this page" in page
    csv = client.get("/admin/monitoring.csv?hours=168")
    assert csv.status_code == 200
    assert csv.headers["content-type"].startswith("text/csv")
    assert csv.text.splitlines()[0].startswith("hour_utc,traffic,method,route,status_class,requests,le_5_ms")
    assert "/admin/monitoring.csv" not in str(client.get("/openapi.json").json().get("paths", {}))


def test_csv_cells_cannot_start_a_spreadsheet_formula():
    rows = requests_csv([_api_row("2xx", 3, route="=HYPERLINK(1)")]).splitlines()

    assert rows[1].split(",")[3] == "'=HYPERLINK(1)"
    assert rows[1].split(",")[5] == "3"


class _Cards:
    def __init__(self):
        self.status = "ok"

    def cards(self, hours, now):
        assert hours == 2
        return [Card("api_errors", "API errors", "api", "2.00%", "5xx in 1,000 requests", self.status),
                Card("sentry", "Sentry", "outside", "5", "new issues", "bad", alerts=False)]


def _alerts(tmp_path, posts, status=204):
    def post(webhook, content):
        posts.append(content)
        return status, 0.0
    return CardAlerts(lambda: tmp_path / "monitoring.db", webhook="https://discord.com/api/webhooks/1/token",
                      site="https://api.example", post=post)


def test_a_red_card_alerts_once_then_once_more_when_green_and_never_for_self_alerting_cards(tmp_path):
    posts, monitoring = [], _Cards()
    alerts = _alerts(tmp_path, posts)

    assert alerts.check(monitoring, NOW) == []
    monitoring.status = "bad"
    assert len(alerts.check(monitoring, NOW)) == 1
    assert "API errors" in posts[0] and "#monitoring-api" in posts[0]
    assert alerts.check(monitoring, NOW + timedelta(minutes=1)) == []
    # Restart: the open alert is remembered.
    assert _alerts(tmp_path, posts).check(monitoring, NOW + timedelta(hours=1)) == []
    monitoring.status = "none"  # too few to judge: neither red nor recovered
    assert alerts.check(monitoring, NOW + timedelta(hours=1)) == []
    monitoring.status = "ok"
    assert "normal again" in alerts.check(monitoring, NOW + timedelta(hours=2))[0]
    assert all("Sentry" not in post for post in posts)


def test_alerts_wait_thirty_minutes_between_posts_for_a_card(tmp_path):
    posts, monitoring = [], _Cards()
    alerts = _alerts(tmp_path, posts)
    monitoring.status = "bad"
    alerts.check(monitoring, NOW)
    monitoring.status = "ok"

    assert alerts.check(monitoring, NOW + timedelta(minutes=10)) == []
    assert len(alerts.check(monitoring, NOW + timedelta(minutes=31))) == 1


def test_a_failed_post_is_retried_and_no_webhook_means_no_alerts(tmp_path):
    posts, monitoring = [], _Cards()
    monitoring.status = "bad"

    assert _alerts(tmp_path, posts, status=500).check(monitoring, NOW) == []
    assert len(_alerts(tmp_path, posts).check(monitoring, NOW + timedelta(minutes=1))) == 1
    for webhook in ("", "https://example.com/api/webhooks/1/token"):
        silent = CardAlerts(lambda: tmp_path / "other.db", webhook=webhook, post=lambda *_: (204, 0.0))
        assert silent.check(monitoring, NOW) == []
