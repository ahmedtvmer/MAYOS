"""Aggregate activity report for the Owner dashboard Activity page (#1137)."""

from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any

VALID_PERIODS: tuple[str, ...] = ("7", "30", "all")
DEFAULT_PERIOD = "30"
MAX_ALL_DAYS = 365
WEEKLY_GROUPING_THRESHOLD_DAYS = 60
INCOMPLETE_BEFORE_DAY = date(2026, 11, 23)

FEATURE_LABELS: tuple[tuple[str, str], ...] = (
    ("chat", "Chatted"),
    ("workout", "Logged a workout"),
    ("meal_plan_opened", "Opened a meal plan"),
    ("shopping_list_opened", "Opened the shopping list"),
    ("meal_ticked", "Ticked a meal"),
    ("food_logged", "Logged food"),
    ("water_logged", "Logged water"),
    ("weight_logged", "Logged weight"),
    ("injury_reported", "Reported an injury"),
    ("program_changed", "Changed the program"),
    ("setup_finished", "Finished setup"),
)

VISIT_BUCKETS: tuple[tuple[str, int, int | None], ...] = (
    ("1", 1, 1),
    ("2-3", 2, 3),
    ("4-7", 4, 7),
    ("8-14", 8, 14),
    ("15 or more", 15, None),
)


def normalize_period(period: str | None) -> str:
    """Returns '7', '30', or 'all', falling back to '30' for any other value."""
    value = (period or "").strip().lower()
    return value if value in VALID_PERIODS else DEFAULT_PERIOD


def _utc_today(now: datetime | None) -> date:
    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).date()


def _parse_utc_date(raw: str | None) -> date | None:
    if not raw:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).date()


def _share(numerator: int, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    return numerator / denominator


def _load_catalog_snapshot(
    db: Any,
    all_start_str: str,
    today_str: str,
    active_sql_floor: str,
) -> dict[str, Any]:
    """Reads all inputs for the report while holding the catalog lock once."""
    db.ensure_account_schema()
    with db.catalog_locked() as conn:
        accounts_rows = conn.execute(
            "SELECT a.account_id, a.is_player, a.is_coach, a.created_at"
            " FROM accounts a"
            " LEFT JOIN account_activity_exclusions e ON e.account_id = a.account_id"
            " WHERE a.status = 'active' AND a.deleted_at IS NULL AND e.account_id IS NULL"
        ).fetchall()
        activity_rows = conn.execute(
            "SELECT d.account_id, d.utc_day, d.activity, d.count"
            " FROM account_daily_activity d"
            " JOIN accounts a ON a.account_id = d.account_id"
            " LEFT JOIN account_activity_exclusions e ON e.account_id = d.account_id"
            " WHERE a.status = 'active' AND a.deleted_at IS NULL AND e.account_id IS NULL"
            "   AND d.utc_day >= ? AND d.utc_day <= ?"
            " ORDER BY d.utc_day ASC",
            (all_start_str, today_str),
        ).fetchall()
        check_in_rows = conn.execute(
            "SELECT coach_account_id, created_at FROM check_ins WHERE created_at >= ?",
            (active_sql_floor,),
        ).fetchall()
        request_rows = conn.execute(
            "SELECT coach_account_id, resolved_at FROM program_requests"
            " WHERE status IN ('applied', 'declined')"
            "   AND resolved_at IS NOT NULL"
            "   AND resolved_by IS NOT NULL"
            "   AND resolved_by NOT IN ('player', 'system')"
            "   AND resolved_at >= ?",
            (active_sql_floor,),
        ).fetchall()
        alert_rows = conn.execute(
            "SELECT coach_account_id, acknowledged_at, resolved_at, resolved_by"
            " FROM coach_alerts"
            " WHERE (acknowledged_at IS NOT NULL AND acknowledged_at >= ?)"
            "    OR (resolved_at IS NOT NULL AND resolved_by IS NOT NULL"
            "        AND resolved_by != 'system' AND resolved_at >= ?)",
            (active_sql_floor, active_sql_floor),
        ).fetchall()
        published_rows = conn.execute(
            "SELECT a.coach_account_id, n.created_at"
            " FROM assignment_notices n"
            " JOIN assignments a ON a.assignment_id = n.assignment_id"
            " WHERE n.kind = 'program_published' AND n.created_at >= ?",
            (active_sql_floor,),
        ).fetchall()
    return {
        "accounts": accounts_rows,
        "activity": activity_rows,
        "check_ins": check_in_rows,
        "program_requests": request_rows,
        "coach_alerts": alert_rows,
        "published_programs": published_rows,
    }


def _active_accounts_30d(
    snapshot: dict[str, Any],
    counted_ids: set[str],
    start_30: date,
    today: date,
) -> int:
    start_30_str = start_30.isoformat()
    today_str = today.isoformat()
    active_ids: set[str] = set()

    for account_id, utc_day, activity, _count in snapshot["activity"]:
        if activity == "workout" and start_30_str <= str(utc_day) <= today_str:
            aid = str(account_id)
            if aid in counted_ids:
                active_ids.add(aid)

    for coach_id, created_at in snapshot["check_ins"]:
        day = _parse_utc_date(created_at)
        if day is not None and start_30 <= day <= today:
            aid = str(coach_id)
            if aid in counted_ids:
                active_ids.add(aid)

    for coach_id, resolved_at in snapshot["program_requests"]:
        day = _parse_utc_date(resolved_at)
        if day is not None and start_30 <= day <= today:
            aid = str(coach_id)
            if aid in counted_ids:
                active_ids.add(aid)

    for coach_id, acknowledged_at, resolved_at, resolved_by in snapshot["coach_alerts"]:
        aid = str(coach_id)
        if aid not in counted_ids:
            continue
        ack_day = _parse_utc_date(acknowledged_at)
        if ack_day is not None and start_30 <= ack_day <= today:
            active_ids.add(aid)
            continue
        if resolved_by and str(resolved_by) != "system":
            res_day = _parse_utc_date(resolved_at)
            if res_day is not None and start_30 <= res_day <= today:
                active_ids.add(aid)

    for coach_id, created_at in snapshot["published_programs"]:
        day = _parse_utc_date(created_at)
        if day is not None and start_30 <= day <= today:
            aid = str(coach_id)
            if aid in counted_ids:
                active_ids.add(aid)

    return len(active_ids)


def _build_chart_series(
    period: str,
    period_start: date | None,
    today: date,
    visitors_by_day: dict[date, set[str]],
) -> dict[str, Any]:
    if period_start is None:
        return {
            "bars": [],
            "grouped_by_week": False,
            "has_incomplete_days": False,
            "max_visitors": 0,
        }

    total_days = (today - period_start).days + 1
    grouped_by_week = period == "all" and total_days > WEEKLY_GROUPING_THRESHOLD_DAYS
    bars: list[dict[str, Any]] = []

    if grouped_by_week:
        cursor = period_start
        while cursor <= today:
            bucket_end = min(today, cursor + timedelta(days=6))
            unique_visitors: set[str] = set()
            day_iter = cursor
            while day_iter <= bucket_end:
                unique_visitors.update(visitors_by_day.get(day_iter, ()))
                day_iter += timedelta(days=1)
            label = (
                cursor.isoformat()
                if cursor == bucket_end
                else f"{cursor.isoformat()} to {bucket_end.isoformat()}"
            )
            bars.append(
                {
                    "label": label,
                    "short_label": cursor.isoformat(),
                    "visitors": len(unique_visitors),
                    "incomplete": cursor < INCOMPLETE_BEFORE_DAY,
                }
            )
            cursor = bucket_end + timedelta(days=1)
    else:
        cursor = period_start
        while cursor <= today:
            bars.append(
                {
                    "label": cursor.isoformat(),
                    "short_label": cursor.isoformat(),
                    "visitors": len(visitors_by_day.get(cursor, ())),
                    "incomplete": cursor < INCOMPLETE_BEFORE_DAY,
                }
            )
            cursor += timedelta(days=1)

    return {
        "bars": bars,
        "grouped_by_week": grouped_by_week,
        "has_incomplete_days": any(bar["incomplete"] for bar in bars),
        "max_visitors": max((bar["visitors"] for bar in bars), default=0),
    }


def _build_visit_day_buckets(
    player_visit_days_period: dict[str, set[date]],
) -> dict[str, Any]:
    counts = [len(days) for days in player_visit_days_period.values() if days]
    total_players = len(counts)
    buckets: list[dict[str, Any]] = []
    for label, low, high in VISIT_BUCKETS:
        bucket_count = sum(
            1
            for value in counts
            if value >= low and (high is None or value <= high)
        )
        buckets.append(
            {
                "label": label,
                "count": bucket_count,
                "share": _share(bucket_count, total_players),
            }
        )
    return {
        "total_players": total_players,
        "buckets": buckets,
        "mean": (sum(counts) / total_players) if total_players else None,
        "median": float(statistics.median(counts)) if total_players else None,
    }


def _build_came_back(
    player_created_days: dict[str, date | None],
    player_visit_days_all: dict[str, set[date]],
    today: date,
) -> dict[str, Any]:
    cutoff = today - timedelta(days=7)
    eligible = [
        pid
        for pid, created_day in player_created_days.items()
        if created_day is not None and created_day <= cutoff
    ]
    returned = sum(1 for pid in eligible if len(player_visit_days_all.get(pid, ())) >= 2)
    return {
        "returned": returned,
        "eligible": len(eligible),
        "share": _share(returned, len(eligible)),
    }


def _build_features(
    player_activity_period: dict[str, dict[str, dict[date, int]]],
    visiting_player_count: int,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for activity_key, label in FEATURE_LABELS:
        by_player = player_activity_period.get(activity_key, {})
        player_count = len(by_player)
        total_days = sum(len(days) for days in by_player.values())
        total_times = sum(sum(days.values()) for days in by_player.values())
        rows.append(
            {
                "activity": activity_key,
                "label": label,
                "players": player_count,
                "share": _share(player_count, visiting_player_count),
                "mean_days": (total_days / player_count) if player_count else 0.0,
                "total_times": total_times,
            }
        )
    rows.sort(key=lambda row: (-row["players"], -row["total_times"], row["label"]))
    return rows


def _build_setup_funnel(
    player_activity_all: dict[str, dict[str, dict[date, int]]],
) -> dict[str, Any]:
    setup_players = set(player_activity_all.get("setup_finished", {}).keys())
    workout_by_player = player_activity_all.get("workout", {})
    first_workout = {pid for pid in setup_players if pid in workout_by_player}
    second_workout_day = {
        pid for pid in first_workout if len(workout_by_player.get(pid, ())) >= 2
    }
    base = len(setup_players)
    return {
        "finished_setup": base,
        "steps": [
            {
                "label": "Finished setup",
                "count": base,
                "share": _share(base, base),
            },
            {
                "label": "Logged a first workout",
                "count": len(first_workout),
                "share": _share(len(first_workout), base),
            },
            {
                "label": "Logged a workout on a second day",
                "count": len(second_workout_day),
                "share": _share(len(second_workout_day), base),
            },
        ],
    }


def _build_typical_player(
    visiting_players: set[str],
    player_visit_days_period: dict[str, set[date]],
    player_activity_period: dict[str, dict[str, dict[date, int]]],
    player_created_days: dict[str, date | None],
    period_start: date | None,
    today: date,
) -> dict[str, Any]:
    if not visiting_players:
        return {
            "visiting_players": 0,
            "median_days_used": None,
            "metrics": [],
        }

    days_used = [len(player_visit_days_period[pid]) for pid in visiting_players]
    weeks_by_player: dict[str, float] = {}
    for pid in visiting_players:
        created_day = player_created_days.get(pid)
        if period_start is not None and created_day is not None:
            effective_start = max(period_start, created_day)
        else:
            effective_start = period_start or created_day or today
        days_possible = max(1, (today - effective_start).days + 1)
        weeks_by_player[pid] = max(1.0, days_possible / 7.0)

    def _player_total(activity_keys: tuple[str, ...], pid: str) -> int:
        total = 0
        for key in activity_keys:
            total += sum(player_activity_period.get(key, {}).get(pid, {}).values())
        return total

    metric_specs = (
        ("Chat messages per week", ("chat",)),
        ("Workouts per week", ("workout",)),
        ("Meals logged or ticked per week", ("food_logged", "meal_ticked")),
    )
    metrics: list[dict[str, Any]] = []
    for label, keys in metric_specs:
        all_rates: list[float] = []
        user_rates: list[float] = []
        for pid in visiting_players:
            count = _player_total(keys, pid)
            rate = count / weeks_by_player[pid]
            all_rates.append(rate)
            if count > 0:
                user_rates.append(rate)
        metrics.append(
            {
                "label": label,
                "median_all": float(statistics.median(all_rates)),
                "median_users": float(statistics.median(user_rates)) if user_rates else None,
                "user_count": len(user_rates),
            }
        )

    return {
        "visiting_players": len(visiting_players),
        "median_days_used": float(statistics.median(days_used)),
        "metrics": metrics,
    }


def activity_report(
    db: Any,
    period: str | None = DEFAULT_PERIOD,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Computes the Owner dashboard Activity page totals from catalog tables only."""
    chosen_period = normalize_period(period)
    today = _utc_today(now)
    today_str = today.isoformat()
    start_7 = today - timedelta(days=6)
    start_30 = today - timedelta(days=29)
    all_start = today - timedelta(days=MAX_ALL_DAYS - 1)
    active_sql_floor = (start_30 - timedelta(days=1)).isoformat()

    snapshot = _load_catalog_snapshot(db, all_start.isoformat(), today_str, active_sql_floor)

    counted_ids: set[str] = set()
    player_ids: set[str] = set()
    player_created_days: dict[str, date | None] = {}
    for account_id, is_player, is_coach, created_at in snapshot["accounts"]:
        aid = str(account_id)
        counted_ids.add(aid)
        if bool(is_player) and not bool(is_coach):
            player_ids.add(aid)
            player_created_days[aid] = _parse_utc_date(created_at)

    visitors_today: set[str] = set()
    visitors_7d: set[str] = set()
    visitors_30d: set[str] = set()
    visitors_all: set[str] = set()
    visitors_by_day: dict[date, set[str]] = defaultdict(set)
    player_visit_days_all: dict[str, set[date]] = defaultdict(set)
    player_activity_all: dict[str, dict[str, dict[date, int]]] = defaultdict(
        lambda: defaultdict(dict)
    )

    earliest_visit_day: date | None = None
    parsed_rows: list[tuple[str, date, str, int]] = []
    for account_id, utc_day_raw, activity_raw, count_raw in snapshot["activity"]:
        aid = str(account_id)
        if aid not in counted_ids:
            continue
        day = _parse_utc_date(utc_day_raw)
        if day is None or day < all_start or day > today:
            continue
        activity = str(activity_raw)
        count = int(count_raw or 0)
        if count <= 0:
            continue
        parsed_rows.append((aid, day, activity, count))
        if activity == "visit":
            visitors_all.add(aid)
            visitors_by_day[day].add(aid)
            if earliest_visit_day is None or day < earliest_visit_day:
                earliest_visit_day = day
            if day == today:
                visitors_today.add(aid)
            if day >= start_7:
                visitors_7d.add(aid)
            if day >= start_30:
                visitors_30d.add(aid)
            if aid in player_ids:
                player_visit_days_all[aid].add(day)
        elif aid in player_ids:
            player_activity_all[activity][aid][day] = (
                player_activity_all[activity][aid].get(day, 0) + count
            )

    if chosen_period == "7":
        period_start: date | None = start_7
    elif chosen_period == "30":
        period_start = start_30
    else:
        period_start = earliest_visit_day

    player_visit_days_period: dict[str, set[date]] = defaultdict(set)
    player_activity_period: dict[str, dict[str, dict[date, int]]] = defaultdict(
        lambda: defaultdict(dict)
    )
    if period_start is not None:
        for aid, day, activity, count in parsed_rows:
            if day < period_start or aid not in player_ids:
                continue
            if activity == "visit":
                player_visit_days_period[aid].add(day)
            else:
                player_activity_period[activity][aid][day] = (
                    player_activity_period[activity][aid].get(day, 0) + count
                )

    visiting_players_period = set(player_visit_days_period.keys())
    active_30d = _active_accounts_30d(snapshot, counted_ids, start_30, today)
    chart = _build_chart_series(chosen_period, period_start, today, visitors_by_day)
    visit_days = _build_visit_day_buckets(player_visit_days_period)
    came_back = _build_came_back(player_created_days, player_visit_days_all, today)
    features = _build_features(player_activity_period, len(visiting_players_period))
    funnel = _build_setup_funnel(player_activity_all)
    typical = _build_typical_player(
        visiting_players_period,
        player_visit_days_period,
        player_activity_period,
        player_created_days,
        period_start,
        today,
    )

    return {
        "period": chosen_period,
        "today": today_str,
        "period_start": period_start.isoformat() if period_start is not None else None,
        "visitors": {
            "today": len(visitors_today),
            "last_7_days": len(visitors_7d),
            "last_30_days": len(visitors_30d),
            "all_time": len(visitors_all),
            "active_30_days": active_30d,
        },
        "chart": chart,
        "visit_days": visit_days,
        "came_back": came_back,
        "features": features,
        "has_feature_activity": bool(visiting_players_period) or any(
            row["players"] > 0 for row in features
        ),
        "funnel": funnel,
        "typical": typical,
    }
