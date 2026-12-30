"""Tests for the Owner dashboard Activity page and activity-counting switch (#1137)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import sqlite3
import struct
from datetime import UTC, datetime
from pathlib import Path

import bcrypt
import pytest
from fastapi.testclient import TestClient

from database.database_manager import DatabaseManager
from service import activity_report as activity_report_service
from svc.app import create_app
from svc.dependencies import get_db
from svc.rate_limit import limiter

ADMIN_PASSWORD = "owner-password-activity"
ADMIN_USERNAME = "owner"
TOTP_SECRET = b"12345678901234567890"
TOTP_SECRET_BASE32 = base64.b32encode(TOTP_SECRET).decode("ascii").rstrip("=")
ADMIN_PASSWORD_HASH = bcrypt.hashpw(ADMIN_PASSWORD.encode(), bcrypt.gensalt()).decode()
TEST_JWT_SECRET = "test-secret-key-0123456789abcdef"


def _totp(secret: bytes, timestamp: float) -> str:
    step = int(timestamp // 30)
    digest = hmac.new(secret, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{number % 1_000_000:06d}"


def _csrf(page: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', page)
    assert match, page
    return match.group(1)


def _login(client: TestClient, timestamp: float) -> None:
    page = client.get("/admin/login")
    response = client.post(
        "/admin/login",
        data={
            "csrf_token": _csrf(page.text),
            "username": ADMIN_USERNAME,
            "password": ADMIN_PASSWORD,
            "totp_code": _totp(TOTP_SECRET, timestamp),
        },
        headers={"CF-Connecting-IP": "203.0.113.9", "User-Agent": "MAYOS activity test/1.0"},
        follow_redirects=False,
    )
    assert response.status_code == 303


def _make_account(
    db: DatabaseManager,
    username: str,
    *,
    created_at: str,
    is_player: bool = True,
    is_coach: bool = False,
    last_seen_at: str | None = None,
) -> str:
    account_id = db.create_account(username)
    assert account_id is not None
    with db.catalog_locked() as conn:
        conn.execute(
            "UPDATE accounts SET created_at = ?, is_player = ?, is_coach = ?, last_seen_at = ?"
            " WHERE account_id = ?",
            (created_at, int(is_player), int(is_coach), last_seen_at, account_id),
        )
        conn.commit()
    return account_id


@pytest.fixture
def admin_activity_api(tmp_path: Path, monkeypatch):
    limiter.reset()
    monkeypatch.setenv("SKIP_LLM_LOAD", "true")
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    monkeypatch.setenv("MAYOS_CLIENT_IP_HEADER", "cf-connecting-ip")
    monkeypatch.setenv("ADMIN_USERNAME", ADMIN_USERNAME)
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", ADMIN_PASSWORD_HASH)
    monkeypatch.setenv("ADMIN_TOTP_SECRET", TOTP_SECRET_BASE32)
    monkeypatch.setenv("OWNER_ALERT_EMAIL", "owner@example.com")
    from service import email_sender

    monkeypatch.setattr(email_sender, "_deliver", lambda *fields, delivery: True)

    catalog_path = tmp_path / "catalog.db"
    sqlite3.connect(catalog_path).close()
    db = DatabaseManager(
        catalog_path=catalog_path,
        ledgers_dir=tmp_path / "users",
        backups_dir=tmp_path / "backups",
        default_ledger_id="bootstrap",
    )
    app = create_app()
    app.state.db = db
    app.dependency_overrides[get_db] = lambda: db
    current_time = [1_797_940_800.0]  # 2026-12-22T12:00:00Z
    app.state.admin_security.clock = lambda: current_time[0]
    fixed_now = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
    monkeypatch.setattr("svc.routers.admin._utc_now", lambda: fixed_now)

    client = TestClient(app, base_url="https://testserver")
    try:
        yield client, db, current_time, fixed_now
    finally:
        client.close()
        if db.ledger_conn is not None:
            db.ledger_conn.close()
        db.catalog_conn.close()


def test_activity_page_requires_admin_session(admin_activity_api):
    client, _db, _now, _fixed_now = admin_activity_api
    assert client.get("/admin/activity").status_code == 404
    assert client.get("/admin/activity?period=7").status_code == 404


def test_empty_database_and_invalid_period_fallback(admin_activity_api):
    client, db, now, fixed_now = admin_activity_api
    _login(client, now[0])

    report = activity_report_service.activity_report(db, "bogus", fixed_now)
    assert report["period"] == "30"
    assert report["visitors"] == {
        "today": 0,
        "last_7_days": 0,
        "last_30_days": 0,
        "all_time": 0,
        "active_30_days": 0,
    }
    assert report["visit_days"]["total_players"] == 0
    assert report["came_back"]["eligible"] == 0
    assert report["funnel"]["finished_setup"] == 0
    assert report["typical"]["visiting_players"] == 0

    response = client.get("/admin/activity?period=invalid-value")
    assert response.status_code == 200
    assert 'href="/admin/activity?period=30" aria-current="page"' in response.text
    assert "No Players visited in this period." in response.text
    assert "No Players joined at least 7 days ago yet." in response.text
    assert "No Players have finished setup in the stored record yet." in response.text
    assert "<script" not in response.text.lower()
    assert "style=" not in response.text.lower()

    all_response = client.get("/admin/activity?period=all")
    assert all_response.status_code == 200
    assert "All (up to a year)" in all_response.text
    assert "No visits recorded in this period." in all_response.text


def test_activity_report_numbers_hand_verified(admin_activity_api):
    client, db, now, fixed_now = admin_activity_api

    p1 = _make_account(db, "secret_player_one", created_at="2026-11-01T10:00:00+00:00")
    p2 = _make_account(db, "secret_player_two", created_at="2026-12-09T08:00:00+00:00")
    p3 = _make_account(db, "secret_player_three", created_at="2026-12-10T12:00:00+00:00")
    p4 = _make_account(db, "secret_player_four", created_at="2026-12-16T09:00:00+00:00")
    c1 = _make_account(
        db, "secret_coach_one", created_at="2026-11-01T00:00:00+00:00", is_player=True, is_coach=True
    )

    db.record_account_daily_activity_batch(
        [
            # p1: 5 visit days (4 in 30d, 2 in 7d, 1 before 2026-11-23)
            (p1, "2026-11-20", "visit", 1),
            (p1, "2026-11-20", "setup_finished", 1),
            (p1, "2026-12-01", "visit", 1),
            (p1, "2026-12-01", "workout", 1),
            (p1, "2026-12-10", "visit", 1),
            (p1, "2026-12-10", "chat", 4),
            (p1, "2026-12-18", "visit", 1),
            (p1, "2026-12-18", "workout", 2),
            (p1, "2026-12-18", "food_logged", 3),
            (p1, "2026-12-22", "visit", 1),
            (p1, "2026-12-22", "chat", 2),
            (p1, "2026-12-22", "meal_ticked", 1),
            # p2: joined mid-period (2026-12-09 -> 14 days = 2.0 weeks), 2 visit days in 30d
            (p2, "2026-12-10", "visit", 1),
            (p2, "2026-12-10", "setup_finished", 1),
            (p2, "2026-12-10", "chat", 2),
            (p2, "2026-12-15", "visit", 1),
            (p2, "2026-12-15", "workout", 2),
            # p3: joined >= 7d ago, visited only 1 day (did not come back)
            (p3, "2026-12-10", "visit", 1),
            (p3, "2026-12-10", "setup_finished", 1),
            (p3, "2026-12-10", "chat", 1),
            # p4: joined 6 days ago (2026-12-16) -> excluded from came_back despite 2 visit days
            (p4, "2026-12-16", "visit", 1),
            (p4, "2026-12-20", "visit", 1),
            (p4, "2026-12-20", "water_logged", 5),
            # c1: coach, counts in Visitors & Active accounts, excluded from Player totals
            (c1, "2026-11-10", "visit", 1),
            (c1, "2026-12-22", "visit", 1),
            (c1, "2026-12-22", "chat", 10),
            (c1, "2026-12-22", "workout", 1),
        ]
    )

    report = activity_report_service.activity_report(db, "30", fixed_now)

    # Visitors (includes coach c1)
    assert report["visitors"] == {
        "today": 2,
        "last_7_days": 3,
        "last_30_days": 5,
        "all_time": 5,
        "active_30_days": 3,
    }
    # Peak day in the 30d window is 2026-12-10 with 3 visitors (p1, p2, p3).
    assert report["chart"]["max_visitors"] == 3

    # Visit-day buckets (Players only: p1=4, p2=2, p3=1, p4=2)
    buckets = {b["label"]: (b["count"], b["share"]) for b in report["visit_days"]["buckets"]}
    assert buckets == {
        "1": (1, pytest.approx(0.25)),
        "2-3": (2, pytest.approx(0.50)),
        "4-7": (1, pytest.approx(0.25)),
        "8-14": (0, pytest.approx(0.0)),
        "15 or more": (0, pytest.approx(0.0)),
    }
    assert report["visit_days"]["mean"] == pytest.approx(2.25)
    assert report["visit_days"]["median"] == pytest.approx(2.0)

    # Came back (all stored days, Players joined <= 2026-12-15: p1, p2 returned; p3 did not; p4 joined 6d ago)
    assert report["came_back"]["returned"] == 2
    assert report["came_back"]["eligible"] == 3
    assert report["came_back"]["share"] == pytest.approx(2 / 3)

    # Features order & shares (Players in 30d; coach c1's 10 chats are excluded)
    features = report["features"]
    assert [row["activity"] for row in features[:6]] == [
        "chat",
        "workout",
        "setup_finished",
        "water_logged",
        "food_logged",
        "meal_ticked",
    ]
    by_act = {row["activity"]: row for row in features}
    assert by_act["chat"]["players"] == 3
    assert by_act["chat"]["share"] == pytest.approx(3 / 4)
    assert by_act["chat"]["mean_days"] == pytest.approx(4 / 3)
    assert by_act["chat"]["total_times"] == 9
    assert by_act["workout"]["players"] == 2
    assert by_act["workout"]["mean_days"] == pytest.approx(1.5)
    assert by_act["workout"]["total_times"] == 5

    # Setup funnel (all stored days, Players only)
    funnel_steps = [(s["label"], s["count"], s["share"]) for s in report["funnel"]["steps"]]
    assert funnel_steps == [
        ("Finished setup", 3, pytest.approx(1.0)),
        ("Logged a first workout", 2, pytest.approx(2 / 3)),
        ("Logged a workout on a second day", 1, pytest.approx(1 / 3)),
    ]

    # Typical Player medians (all visiting Players vs among users)
    assert report["typical"]["visiting_players"] == 4
    assert report["typical"]["median_days_used"] == pytest.approx(2.0)
    typical_metrics = {m["label"]: m for m in report["typical"]["metrics"]}
    assert typical_metrics["Chat messages per week"]["median_all"] == pytest.approx(10 / 13)
    assert typical_metrics["Chat messages per week"]["median_users"] == pytest.approx(1.0)
    assert typical_metrics["Chat messages per week"]["user_count"] == 3
    assert typical_metrics["Workouts per week"]["median_all"] == pytest.approx(0.35)
    assert typical_metrics["Workouts per week"]["median_users"] == pytest.approx(0.85)
    assert typical_metrics["Workouts per week"]["user_count"] == 2
    assert typical_metrics["Meals logged or ticked per week"]["median_all"] == pytest.approx(0.0)
    assert typical_metrics["Meals logged or ticked per week"]["median_users"] == pytest.approx(14 / 15)
    assert typical_metrics["Meals logged or ticked per week"]["user_count"] == 1

    # Render page: privacy (no usernames or account ids), security (no script/style), incomplete days
    _login(client, now[0])
    page_30 = client.get("/admin/activity?period=30")
    assert page_30.status_code == 200
    for forbidden in (
        "secret_player_one",
        "secret_player_two",
        "secret_player_three",
        "secret_player_four",
        "secret_coach_one",
        p1,
        p2,
        p3,
        p4,
        c1,
        "/admin/accounts/",
    ):
        assert forbidden not in page_30.text
    assert "<script" not in page_30.text.lower()
    assert "style=" not in page_30.text.lower()
    assert "2 of 3 (67%)" in page_30.text
    assert "Show the numbers" in page_30.text
    assert "since this record started" in page_30.text
    # 2026-12-10 has 3 visitors (p1, p2, p3).
    assert "Highest: 3" in page_30.text
    assert 'preserveAspectRatio="none"' in page_30.text
    assert "<text" not in page_30.text
    assert "23 Nov" in page_30.text
    assert "22 Dec" in page_30.text
    assert "Days each" in page_30.text
    assert "Times" in page_30.text
    assert "Middle value per week." in page_30.text
    assert "Everyone" in page_30.text
    assert "Those who use it" in page_30.text
    assert "Players using it" in page_30.text
    assert "<td>Chat messages</td>" in page_30.text
    assert "<td>Workouts</td>" in page_30.text
    assert "<td>Meals</td>" in page_30.text
    assert 'class="activity-active-accounts"' in page_30.text

    # Period=all includes days before 2026-11-23 and marks them incomplete
    page_all = client.get("/admin/activity?period=all")
    assert page_all.status_code == 200
    assert "activity-bar-incomplete" in page_all.text
    assert "Days before 23 November 2026 are incomplete." in page_all.text


def test_window_edges_at_utc_midnight(admin_activity_api):
    _client, db, _now, _fixed_now = admin_activity_api
    # 2026-12-22 00:00:00Z -> today is 2026-12-22; 7d starts 2026-12-16; 30d starts 2026-11-23
    midnight = datetime(2026, 12, 22, 0, 0, 0, tzinfo=UTC)

    a_today = _make_account(db, "edge_today", created_at="2026-11-01T00:00:00+00:00")
    a_7d_in = _make_account(db, "edge_7d_in", created_at="2026-11-01T00:00:00+00:00")
    a_7d_out = _make_account(db, "edge_7d_out", created_at="2026-11-01T00:00:00+00:00")
    a_30d_in = _make_account(db, "edge_30d_in", created_at="2026-11-01T00:00:00+00:00")
    a_30d_out = _make_account(db, "edge_30d_out", created_at="2026-11-01T00:00:00+00:00")

    db.record_account_daily_activity_batch(
        [
            (a_today, "2026-12-22", "visit", 1),
            (a_7d_in, "2026-12-16", "visit", 1),
            (a_7d_out, "2026-12-15", "visit", 1),
            (a_30d_in, "2026-11-23", "visit", 1),
            (a_30d_out, "2026-11-22", "visit", 1),
        ]
    )

    report = activity_report_service.activity_report(db, "30", midnight)
    assert report["visitors"]["today"] == 1
    assert report["visitors"]["last_7_days"] == 2
    assert report["visitors"]["last_30_days"] == 4
    assert report["visitors"]["all_time"] == 5
    # 2026-11-23 is the first complete day; 30d period starts on 2026-11-23 so no incomplete days
    assert report["chart"]["has_incomplete_days"] is False
    # All period includes 2026-11-22 -> incomplete
    report_all = activity_report_service.activity_report(db, "all", midnight)
    assert report_all["chart"]["has_incomplete_days"] is True


def test_active_accounts_by_workout_and_each_coaching_action(admin_activity_api):
    _client, db, _now, fixed_now = admin_activity_api
    # 30d window: 2026-11-23 .. 2026-12-22
    p_visit_only = _make_account(db, "visit_only", created_at="2026-11-01T00:00:00+00:00")
    p_workout = _make_account(db, "workout_player", created_at="2026-11-01T00:00:00+00:00")
    c_checkin = _make_account(
        db, "coach_checkin", created_at="2026-11-01T00:00:00+00:00", is_player=False, is_coach=True
    )
    c_request = _make_account(
        db, "coach_request", created_at="2026-11-01T00:00:00+00:00", is_player=False, is_coach=True
    )
    c_alert_ack = _make_account(
        db, "coach_alert_ack", created_at="2026-11-01T00:00:00+00:00", is_player=False, is_coach=True
    )
    c_alert_res = _make_account(
        db, "coach_alert_res", created_at="2026-11-01T00:00:00+00:00", is_player=False, is_coach=True
    )
    c_alert_sys = _make_account(
        db, "coach_alert_sys", created_at="2026-11-01T00:00:00+00:00", is_player=False, is_coach=True
    )
    c_publish = _make_account(
        db, "coach_publish", created_at="2026-11-01T00:00:00+00:00", is_player=False, is_coach=True
    )
    c_old = _make_account(
        db, "coach_old", created_at="2026-11-01T00:00:00+00:00", is_player=False, is_coach=True
    )

    db.record_account_daily_activity_batch(
        [
            (p_visit_only, "2026-12-22", "visit", 1),
            (p_workout, "2026-12-20", "visit", 1),
            (p_workout, "2026-12-20", "workout", 1),
        ]
    )

    with db.catalog_locked() as conn:
        # 1. Check-in within 30d
        conn.execute(
            "INSERT INTO check_ins (check_in_id, assignment_id, coach_account_id, player_account_id,"
            " checked_in_on, channel, note, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("ci1", "asgn1", c_checkin, p_visit_only, "2026-12-10", "chat", None, "2026-12-10T10:00:00+00:00"),
        )
        # Old check-in outside 30d (2026-11-22) -> must NOT count
        conn.execute(
            "INSERT INTO check_ins (check_in_id, assignment_id, coach_account_id, player_account_id,"
            " checked_in_on, channel, note, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("ci_old", "asgn_old", c_old, p_visit_only, "2026-11-22", "chat", None, "2026-11-22T23:59:59+00:00"),
        )
        # 2. Program request resolved by coach within 30d
        conn.execute(
            "INSERT INTO program_requests (request_id, assignment_id, coach_account_id, player_account_id,"
            " kind, program_version, reason, status, created_at, resolved_at, resolved_by)"
            " VALUES (?, ?, ?, ?, 'exercise_substitution', 1, 'shoulder', 'applied', ?, ?, ?)",
            ("pr1", "asgn2", c_request, p_visit_only, "2026-12-01T00:00:00+00:00", "2026-12-05T12:00:00+00:00", c_request),
        )
        # 3a. Coach alert acknowledged within 30d
        conn.execute(
            "INSERT INTO coach_alerts (alert_id, assignment_id, coach_account_id, player_account_id,"
            " kind, dedupe_key, details, state, created_at, acknowledged_at)"
            " VALUES (?, ?, ?, ?, 'missed_days', 'k1', '{}', 'acknowledged', ?, ?)",
            ("al1", "asgn3", c_alert_ack, p_visit_only, "2026-12-01T00:00:00+00:00", "2026-12-02T00:00:00+00:00"),
        )
        # 3b. Coach alert resolved by coach within 30d
        conn.execute(
            "INSERT INTO coach_alerts (alert_id, assignment_id, coach_account_id, player_account_id,"
            " kind, dedupe_key, details, state, created_at, resolved_at, resolved_by)"
            " VALUES (?, ?, ?, ?, 'missed_days', 'k2', '{}', 'resolved', ?, ?, 'coach')",
            ("al2", "asgn4", c_alert_res, p_visit_only, "2026-12-01T00:00:00+00:00", "2026-12-03T00:00:00+00:00"),
        )
        # 3c. System-resolved alert -> must NOT count as a coaching action
        conn.execute(
            "INSERT INTO coach_alerts (alert_id, assignment_id, coach_account_id, player_account_id,"
            " kind, dedupe_key, details, state, created_at, resolved_at, resolved_by)"
            " VALUES (?, ?, ?, ?, 'missed_days', 'k3', '{}', 'resolved', ?, ?, 'system')",
            ("al3", "asgn5", c_alert_sys, p_visit_only, "2026-12-01T00:00:00+00:00", "2026-12-03T00:00:00+00:00"),
        )
        # 4. Program published notice linked to assignment
        conn.execute(
            "INSERT INTO assignments (assignment_id, coach_account_id, player_account_id, status, started_at)"
            " VALUES (?, ?, ?, 'active', ?)",
            ("asgn_pub", c_publish, p_visit_only, "2026-11-01T00:00:00+00:00"),
        )
        conn.execute(
            "INSERT INTO assignment_notices (notice_id, account_id, assignment_id, kind, message, created_at)"
            " VALUES (?, ?, ?, 'program_published', 'Published', ?)",
            ("n1", p_visit_only, "asgn_pub", "2026-12-12T08:00:00+00:00"),
        )
        conn.commit()

    report = activity_report_service.activity_report(db, "30", fixed_now)
    # Active = p_workout + c_checkin + c_request + c_alert_ack + c_alert_res + c_publish = 6
    # Excluded: p_visit_only (visit only), c_alert_sys (system resolved), c_old (outside 30d)
    assert report["visitors"]["active_30_days"] == 6


def test_excluded_and_deleted_accounts_and_re_including(admin_activity_api):
    _client, db, _now, fixed_now = admin_activity_api
    p_keep = _make_account(db, "keep_player", created_at="2026-11-01T00:00:00+00:00")
    p_toggle = _make_account(db, "toggle_player", created_at="2026-11-01T00:00:00+00:00")
    p_delete = _make_account(db, "delete_player", created_at="2026-11-01T00:00:00+00:00")

    db.record_account_daily_activity_batch(
        [
            (p_keep, "2026-12-20", "visit", 1),
            (p_keep, "2026-12-22", "visit", 1),
            (p_keep, "2026-12-22", "workout", 1),
            (p_toggle, "2026-12-20", "visit", 1),
            (p_toggle, "2026-12-22", "visit", 1),
            (p_toggle, "2026-12-22", "workout", 1),
            (p_toggle, "2026-12-20", "setup_finished", 1),
            (p_delete, "2026-12-22", "visit", 1),
            (p_delete, "2026-12-22", "workout", 1),
            (p_delete, "2026-12-22", "setup_finished", 1),
        ]
    )

    before = activity_report_service.activity_report(db, "30", fixed_now)
    assert before["visitors"]["today"] == 3
    assert before["visitors"]["active_30_days"] == 3
    assert before["funnel"]["finished_setup"] == 2

    # Exclude p_toggle and delete p_delete
    assert db.set_account_activity_excluded(p_toggle, True) is True
    assert db.delete_account(p_delete)["ok"] is True

    after_exclude = activity_report_service.activity_report(db, "30", fixed_now)
    assert after_exclude["visitors"]["today"] == 1
    assert after_exclude["visitors"]["active_30_days"] == 1
    assert after_exclude["visit_days"]["total_players"] == 1
    assert after_exclude["funnel"]["finished_setup"] == 0

    # Re-include p_toggle -> totals restore (except deleted p_delete)
    assert db.set_account_activity_excluded(p_toggle, False) is True
    after_reinclude = activity_report_service.activity_report(db, "30", fixed_now)
    assert after_reinclude["visitors"]["today"] == 2
    assert after_reinclude["visitors"]["active_30_days"] == 2
    assert after_reinclude["visit_days"]["total_players"] == 2
    assert after_reinclude["funnel"]["finished_setup"] == 1


def test_account_page_shows_days_used_last_visit_and_no_features(admin_activity_api):
    client, db, now, _fixed_now = admin_activity_api
    account_id = _make_account(
        db,
        "account_page_player",
        created_at="2026-11-01T00:00:00+00:00",
        last_seen_at="2026-12-10",
    )
    fallback_id = _make_account(
        db,
        "fallback_player",
        created_at="2026-11-01T00:00:00+00:00",
        last_seen_at="2026-12-05",
    )
    db.record_account_daily_activity_batch(
        [
            (account_id, "2026-12-18", "visit", 1),
            (account_id, "2026-12-21", "visit", 1),
            (account_id, "2026-12-21", "workout", 2),
            (account_id, "2026-12-21", "meal_plan_opened", 3),
            (account_id, "2026-12-21", "injury_reported", 1),
        ]
    )

    _login(client, now[0])
    page = client.get(f"/admin/accounts/{account_id}")
    assert page.status_code == 200
    assert "<dt>Days used</dt><dd>2</dd>" in page.text
    assert "<dt>Last visit</dt><dd>2026-12-21</dd>" in page.text
    assert "Last active day" not in page.text
    for feature_text in (
        "meal_plan_opened",
        "injury_reported",
        "Opened a meal plan",
        "Reported an injury",
        "Logged a workout",
        "Ticked a meal",
    ):
        assert feature_text not in page.text

    # Account with no stored visit falls back to last_seen_at
    fallback_page = client.get(f"/admin/accounts/{fallback_id}")
    assert fallback_page.status_code == 200
    assert "<dt>Days used</dt><dd>0</dd>" in fallback_page.text
    assert "<dt>Last visit</dt><dd>2026-12-05</dd>" in fallback_page.text


def test_activity_counting_switch_security_audit_and_deletion_cleanup(admin_activity_api):
    client, db, now, _fixed_now = admin_activity_api
    account_id = _make_account(db, "switch_player", created_at="2026-11-01T00:00:00+00:00")
    action_url = f"/admin/accounts/{account_id}/activity-counting"
    detail_url = f"/admin/accounts/{account_id}"

    # 404 without session
    assert client.post(action_url, data={"excluded": "1"}).status_code == 404

    _login(client, now[0])

    # Missing or bad CSRF -> 403
    assert client.post(action_url, data={"excluded": "1"}).status_code == 403
    assert client.post(action_url, data={"csrf_token": "wrong", "excluded": "1"}).status_code == 403

    detail = client.get(detail_url)
    assert detail.status_code == 200
    assert "Don&#x27;t count this account" in detail.text
    csrf = _csrf(detail.text)

    # Invalid value -> 400
    assert client.post(action_url, data={"csrf_token": csrf, "excluded": "maybe"}).status_code == 400

    # Exclude -> 303 + audit entry
    res = client.post(
        action_url,
        data={"csrf_token": csrf, "excluded": "1"},
        headers={"CF-Connecting-IP": "203.0.113.9"},
        follow_redirects=False,
    )
    assert res.status_code == 303
    assert res.headers["location"] == detail_url
    assert db.is_account_activity_excluded(account_id) is True

    after_exclude = client.get(detail_url)
    assert "Count this account again" in after_exclude.text

    # Repeating the same state writes no second audit entry
    res_repeat = client.post(
        action_url,
        data={"csrf_token": csrf, "excluded": "1"},
        headers={"CF-Connecting-IP": "203.0.113.9"},
        follow_redirects=False,
    )
    assert res_repeat.status_code == 303
    with db.catalog_locked() as conn:
        excluded_audits = conn.execute(
            "SELECT action FROM audit_log WHERE target_account_id = ? AND action = 'account_activity_excluded'",
            (account_id,),
        ).fetchall()
    assert len(excluded_audits) == 1

    # Re-include -> 303 + audit entry
    res_include = client.post(
        action_url,
        data={"csrf_token": csrf, "excluded": "0"},
        headers={"CF-Connecting-IP": "203.0.113.9"},
        follow_redirects=False,
    )
    assert res_include.status_code == 303
    assert db.is_account_activity_excluded(account_id) is False
    with db.catalog_locked() as conn:
        included_audits = conn.execute(
            "SELECT action FROM audit_log WHERE target_account_id = ? AND action = 'account_activity_included'",
            (account_id,),
        ).fetchall()
    assert len(included_audits) == 1

    # Exclude again, then delete account -> exclusion row is removed with the account
    assert db.set_account_activity_excluded(account_id, True) is True
    assert db.is_account_activity_excluded(account_id) is True
    assert db.delete_account(account_id)["ok"] is True
    with db.catalog_locked() as conn:
        leftover = conn.execute(
            "SELECT 1 FROM account_activity_exclusions WHERE account_id = ?",
            (account_id,),
        ).fetchone()
    assert leftover is None


def test_all_period_groups_by_week_beyond_60_days(admin_activity_api):
    client, db, now, fixed_now = admin_activity_api
    p1 = _make_account(db, "long_span_player", created_at="2026-09-01T00:00:00+00:00")
    db.record_account_daily_activity_batch(
        [
            (p1, "2026-09-15", "visit", 1),
            (p1, "2026-12-22", "visit", 1),
        ]
    )
    report = activity_report_service.activity_report(db, "all", fixed_now)
    assert report["chart"]["grouped_by_week"] is True
    assert report["chart"]["has_incomplete_days"] is True

    _login(client, now[0])
    page = client.get("/admin/activity?period=all")
    assert page.status_code == 200
    assert "Grouped by week" in page.text
    assert "Days before 23 November 2026 are incomplete." in page.text


def test_activity_page_shows_push_totals_without_accounts(admin_activity_api, monkeypatch):
    client, db, now, fixed_now = admin_activity_api
    _login(client, now[0])
    assert "No notifications sent in this period." in client.get("/admin/activity").text

    from database import push as storage
    from service import web_push

    monkeypatch.setattr(web_push, "configured_channels", lambda: (storage.FCM,))
    account_id = _make_account(db, "push-totals-player", created_at="2026-12-01T00:00:00+00:00")
    storage.subscribe(db, account_id, "android-1", "token-1", {}, fixed_now.isoformat(), storage.FCM, True)
    assert web_push.send_test(db, account_id, "android-1", fixed_now, None, lambda *_: None)

    page = client.get("/admin/activity?period=7").text
    assert "<td>Test notifications</td>" in page
    assert "push-totals-player" not in page and account_id not in page
