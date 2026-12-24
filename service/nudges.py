"""The kind nudges, the Strict trial and the streak shield pushes (#983).

Runs in the push sweep for each lifter with a device. Every decision reads
the facts again, so a replayed sweep queues nothing new: each push has a
dedupe key per day (nudges), per week (shield) or per trial (Strict).
"""

from __future__ import annotations

import logging
import statistics
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from database import push as storage
from service import kind_push
from service.attendance import is_expected_day, pause_covers
from service.schedule import timezone_for_versions

logger = logging.getLogger(__name__)

# Sessions used to find the lifter's usual training time.
USUAL_TIME_SESSIONS = 10
# The Food log counts as used with an entry on any of the last 7 days.
FOOD_LOG_IN_USE_DAYS = 7


def _clock_minutes(value: str) -> int:
    hour, minute = map(int, value.split(":"))
    return hour * 60 + minute


def in_sleep(local: datetime, prefs: dict[str, Any]) -> bool:
    start, end = prefs["quiet_start"], prefs["quiet_end"]
    if start == end:
        return False
    clock = local.strftime("%H:%M")
    return start <= clock < end if start < end else clock >= start or clock < end


def ordered_session_days(ledger: Any, program: Any) -> list[dict[str, Any]]:
    """The program's day dicts starting with the next session, in order."""
    if program is None:
        return []
    from agent.program_weeks import normalize_program_weeks

    weeks = normalize_program_weeks(program)
    if not weeks:
        return []
    try:
        position = ledger.get_program_position(program)
    except Exception:
        return []
    week = next((item for item in weeks if int(item["week_order"]) == position.current_week), weeks[0])
    days = sorted(week.get("days") or [], key=lambda day: int(day.get("day_order") or 0))
    if not days:
        return []
    start = next((index for index, day in enumerate(days)
                  if int(day.get("day_order") or 0) == position.next_day_order), 0)
    return days[start:] + days[:start]


def session_names(ledger: Any, program: Any) -> list[str]:
    """The program's day names starting with the next session, in order."""
    return [str(day.get("day_name") or day.get("name") or "")
            for day in ordered_session_days(ledger, program)]


# --- PR challenge (#1022) -----------------------------------------------------------

# How far back "the previous planned day" is looked for.
OFF_LATELY_LOOKBACK_DAYS = 14


def off_lately(versions: Any, pauses: Any, performed: set[str], today: date) -> bool:
    """Today and the planned day before it both have no workout (2 in a row).

    Pauses and moved days are not planned days, so they never count.
    """
    if today.isoformat() in performed:
        return False
    for back in range(1, OFF_LATELY_LOOKBACK_DAYS + 1):
        day = today - timedelta(days=back)
        if is_expected_day(versions, pauses, day):
            return day.isoformat() not in performed
    return False


def lift_prs(db: Any, ledger: Any) -> list[dict[str, Any]]:
    """Weight PRs, newest first, one per lift: ``{exercise_id, lift, kg, reps}``."""
    from service.dashboard import recent_personal_records

    seen: set[str] = set()
    prs: list[dict[str, Any]] = []
    for row in recent_personal_records(db, ledger.ledger_id, limit=200, ledger=ledger):
        exercise_id = str(row.get("exercise_id") or "")
        if row.get("record_type") != "max_weight" or not exercise_id or exercise_id in seen:
            continue
        try:
            kg, reps = float(row["value"]), int(row["reps"])
        except (TypeError, ValueError, KeyError):
            continue
        if kg <= 0 or reps <= 0:
            continue
        seen.add(exercise_id)
        prs.append({"exercise_id": exercise_id, "lift": str(row.get("name") or "").strip() or exercise_id,
                    "kg": kg, "reps": reps})
    return prs


def day_exercise_ids(day: dict[str, Any] | None) -> set[str]:
    return {str(exercise.get("exercise_id")) for exercise in (day or {}).get("exercises") or []
            if exercise.get("exercise_id")}


def choose_pr(prs: list[dict[str, Any]], session_ids: set[str]) -> tuple[dict[str, Any], bool] | None:
    """A PR on a lift in the next session; else the most recent PR; else None."""
    for pr in prs:
        if pr["exercise_id"] in session_ids:
            return pr, True
    return (prs[0], False) if prs else None


def first_planned_day_of_week(versions: Any, pauses: Any, day: date) -> bool:
    """No planned day comes before ``day`` in its Monday-to-Sunday week."""
    monday = day - timedelta(days=day.weekday())
    return not any(is_expected_day(versions, pauses, monday + timedelta(days=offset))
                   for offset in range((day - monday).days))


def reminder_pr(prs: list[dict[str, Any]], session_day_dict: dict[str, Any] | None) -> dict[str, Any] | None:
    """The PR for a reminder: a lift in that day's session, or None."""
    chosen = choose_pr(prs, day_exercise_ids(session_day_dict))
    return chosen[0] if chosen and chosen[1] else None


def usual_training_minute(ledger: Any, zone: ZoneInfo, prefs: dict[str, Any]) -> int:
    """Median local start time of recent workouts; the reminder time before any."""
    minutes = []
    for started in ledger.recent_workout_start_times(USUAL_TIME_SESSIONS):
        try:
            local = datetime.fromisoformat(str(started).replace("Z", "+00:00")).astimezone(zone)
        except (TypeError, ValueError):
            continue
        minutes.append(local.hour * 60 + local.minute)
    if minutes:
        return int(statistics.median(minutes))
    return _clock_minutes(prefs["reminder_time"])


def _events(db: Any, account_id: str, now: datetime) -> list[dict[str, Any]]:
    since = (now - timedelta(days=60)).isoformat()
    with db.catalog_locked() as conn:
        return storage.counted_events(conn, account_id, since)


def _queue(db: Any, account: dict[str, Any], key: str, category: str, message: dict[str, Any],
           now: datetime, template: str | None) -> bool:
    from service import web_push

    with db.catalog_transaction(immediate=True):
        return bool(web_push.queue_message(db.catalog_conn, account["account_id"], key, category,
                                           message, now.isoformat(), template))


# --- Workout that didn't happen ---------------------------------------------------


def _local_at(day: date, minutes: int, zone: ZoneInfo) -> datetime:
    return datetime.combine(day, time(minutes // 60, minutes % 60), tzinfo=zone)


def workout_nudge_due(
    day: date, usual_minutes: int, zone: ZoneInfo, prefs: dict[str, Any]
) -> datetime | None:
    """When ``day``'s workout nudge is due, or None when it cannot fit before Sleep hours.

    Defaults to 2 hours after the usual training time. If that falls in Sleep
    hours, less than 1 hour before Sleep hours start, or at/after midnight, it
    moves to 1 hour before Sleep hours start, never earlier than 30 minutes
    after the usual training time. With no Sleep hours (``quiet_start == quiet_end``),
    the default time stands.
    """
    usual = _local_at(day, usual_minutes, zone)
    default_due = usual + kind_push.NUDGE_AFTER_TRAINING
    start, end = prefs["quiet_start"], prefs["quiet_end"]
    if start == end:
        return default_due
    start_min, end_min = _clock_minutes(start), _clock_minutes(end)
    sleep_start = _local_at(day, start_min, zone)
    sleep_end = _local_at(
        day + timedelta(days=1) if end_min <= start_min else day,
        end_min,
        zone,
    )
    if sleep_end <= usual:
        sleep_start = _local_at(day + timedelta(days=1), start_min, zone)
    next_midnight = datetime.combine(day + timedelta(days=1), time(), tzinfo=zone)
    before_sleep = sleep_start - kind_push.WORKOUT_NUDGE_BEFORE_SLEEP
    if not (in_sleep(default_due, prefs) or default_due > before_sleep or default_due >= next_midnight):
        return default_due
    if in_sleep(default_due, prefs) and default_due < sleep_start:
        return None
    earliest = usual + kind_push.WORKOUT_NUDGE_MIN_AFTER_TRAINING
    if before_sleep < earliest or in_sleep(before_sleep, prefs):
        return None
    return before_sleep


def workout_nudge(db: Any, account: dict[str, Any], prefs: dict[str, Any], now: datetime) -> bool:
    """2 hours after usual training time (or 1 hour before Sleep hours) on a planned day with no workout yet."""
    if not prefs["slip_alerts"]:
        return False
    language = storage.notification_language(prefs)
    with db.open_ledger(account["ledger_id"]) as ledger:
        versions = ledger.list_training_schedules(account["ledger_id"])
        zone = ZoneInfo(timezone_for_versions(versions, prefs["timezone"]))
        local = now.astimezone(zone)
        if in_sleep(local, prefs):
            return False
        usual_min = usual_training_minute(ledger, zone, prefs)
        today = local.date()
        target_day: date | None = None
        for candidate in (today, today - timedelta(days=1)):
            due = workout_nudge_due(candidate, usual_min, zone, prefs)
            if due is not None and due <= local < due + kind_push.WORKOUT_NUDGE_WINDOW:
                target_day = candidate
                break
        if target_day is None:
            return False
        pauses = ledger.list_training_pauses(account["ledger_id"])
        if not is_expected_day(versions, pauses, target_day):
            return False
        performed = {str(day)[:10] for day in ledger.list_performed_dates()}
        if target_day.isoformat() in performed:
            return False
        days = ordered_session_days(ledger, ledger.get_active_program_view())
        names = [str(day.get("day_name") or day.get("name") or "") for day in days]
        # Off lately (2 planned days in a row): point at a PR to beat (#1022).
        chosen = (choose_pr(lift_prs(db, ledger), day_exercise_ids(days[0] if days else None))
                  if off_lately(versions, pauses, performed, target_day) else None)
    if not kind_push.nudge_allowed(
        _events(db, account["account_id"], now), now, quiet=prefs["nudges_quiet"], zone=zone
    ):
        return False
    voice = kind_push.voice_of(prefs)
    session = names[0] if names else None
    message = (kind_push.pr_nudge(language, voice, chosen[0], session, in_session=chosen[1])
               if chosen else kind_push.workout_nudge(language, voice, session))
    return _queue(db, account, f"nudge-workout:{target_day.isoformat()}", "nudges", message, now,
                  kind_push.NUDGE_WORKOUT)


# --- Food not logged today ----------------------------------------------------------


def food_nudge(db: Any, account: dict[str, Any], prefs: dict[str, Any], now: datetime) -> bool:
    """Evening, 2 hours before Sleep hours, when the Food log is in use but today is empty."""
    if not prefs["slip_alerts"] or prefs["quiet_start"] == prefs["quiet_end"]:
        return False
    language = storage.notification_language(prefs)
    with db.open_ledger(account["ledger_id"]) as ledger:
        zone = ZoneInfo(timezone_for_versions(ledger.list_training_schedules(account["ledger_id"]),
                                              prefs["timezone"]))
        local = now.astimezone(zone)
        today = local.date()
        sleep = datetime.combine(today, time(), tzinfo=zone) + timedelta(
            minutes=_clock_minutes(prefs["quiet_start"]))
        if sleep <= local - timedelta(hours=12):
            sleep += timedelta(days=1)
        due = sleep - kind_push.FOOD_NUDGE_BEFORE_SLEEP
        if not due <= local < due + timedelta(hours=1) or in_sleep(local, prefs):
            return False
        logged = ledger.list_food_log_dates(today - timedelta(days=FOOD_LOG_IN_USE_DAYS), today)
        if today.isoformat() in logged or not logged:
            return False
    if not kind_push.nudge_allowed(
        _events(db, account["account_id"], now), now, quiet=prefs["nudges_quiet"], zone=zone
    ):
        return False
    message = kind_push.food_nudge(language, kind_push.voice_of(prefs))
    return _queue(db, account, f"nudge-food:{today.isoformat()}", "nudges", message, now, kind_push.NUDGE_FOOD)


# --- Going quieter after three ignored nudges -----------------------------------------


def update_quiet(db: Any, account: dict[str, Any], prefs: dict[str, Any], now: datetime) -> bool:
    """Three nudges in a row with nothing done: halve, and say so on Home."""
    if prefs["nudges_quiet"]:
        return False
    nudges = [event for event in _events(db, account["account_id"], now)
              if event["template_id"] in kind_push.NUDGES]
    if len(nudges) < kind_push.IGNORED_IN_A_ROW:
        return False
    with db.open_ledger(account["ledger_id"]) as ledger:
        trained = {str(day)[:10] for day in ledger.list_performed_dates()}
        pauses = ledger.list_training_pauses(account["ledger_id"])
        days = [date.fromisoformat(event["dedupe_key"].rsplit(":", 1)[-1]) for event in nudges]
        logged = ledger.list_food_log_dates(min(days), max(days))

    def acted(event: dict[str, Any]) -> bool:
        day = date.fromisoformat(event["dedupe_key"].rsplit(":", 1)[-1])
        if event["template_id"] == kind_push.NUDGE_FOOD:
            return day.isoformat() in logged
        tomorrow = day + timedelta(days=1)
        # Training that day or the next, or moving the day, all count.
        return (day.isoformat() in trained or tomorrow.isoformat() in trained
                or pause_covers(pauses, day))

    if not kind_push.ignored_in_a_row(nudges, acted):
        return False
    storage.update_preferences(db, account["account_id"], nudges_quiet=True, nudges_quiet_seen=False)
    return True


# --- Strict voice trial -----------------------------------------------------------------


def strict_trial(db: Any, account: dict[str, Any], prefs: dict[str, Any], now: datetime) -> bool:
    """Ask after 14 days of Strict; no answer in 3 days returns to Gentle."""
    started = prefs.get("voice_trial_started")
    if prefs.get("voice") != kind_push.STRICT or not started:
        return False
    asked = prefs.get("voice_trial_asked")
    if asked:
        if now - datetime.fromisoformat(asked) >= timedelta(days=kind_push.STRICT_TRIAL_ANSWER_DAYS):
            # Quiet return: the Home card says so, with no second push.
            storage.update_preferences(db, account["account_id"], voice=kind_push.GENTLE,
                                       voice_trial_started=None, voice_trial_asked=None,
                                       voice_returned=True)
        return False
    if now - datetime.fromisoformat(started) < timedelta(days=kind_push.STRICT_TRIAL_DAYS):
        return False
    local = now.astimezone(ZoneInfo(prefs["timezone"]))
    if in_sleep(local, prefs):
        return False
    message = kind_push.strict_trial_question(storage.notification_language(prefs))
    queued = _queue(db, account, f"strict-trial:{started}", "voice", message, now, kind_push.STRICT_TRIAL)
    storage.update_preferences(db, account["account_id"], voice_trial_asked=now.isoformat())
    return queued


# --- Streak shield ----------------------------------------------------------------------


def shield_pushes(db: Any, account: dict[str, Any], prefs: dict[str, Any], now: datetime) -> int:
    """Good news when a shield is earned or saves the streak; once per week."""
    from service.training_status import get_training_status

    if not prefs["progress_updates"]:
        return 0
    status = get_training_status(db, account["ledger_id"], account["account_id"])
    language = storage.notification_language(prefs)
    lang_index = 1 if language.startswith("ar") else 0
    queued = 0
    if status.shield_earned_week:
        title, body = kind_push.EVENT_TITLES[kind_push.SHIELD_EARNED][lang_index]
        queued += _queue(db, account, f"shield-earned:{status.shield_earned_week}", "progress_updates",
                         {"title": title, "body": body, "url": "/home?push=player"}, now,
                         kind_push.SHIELD_EARNED)
    if status.shield_used_week:
        title, body = kind_push.shield_used(language, status.weekly_streak)
        queued += _queue(db, account, f"shield-used:{status.shield_used_week}", "progress_updates",
                         {"title": title, "body": body, "url": "/home?push=player"}, now,
                         kind_push.SHIELD_USED)
    return queued


# --- Birthday (#1044) ---------------------------------------------------------------

#: The birthday greeting waits for the lifter's morning.
BIRTHDAY_EARLIEST = time(9, 0)


def birthday_push(db: Any, account: dict[str, Any], prefs: dict[str, Any], now: datetime) -> bool:
    """One greeting on the local birthday, once a year; not counted in the nudge cap."""
    if not prefs["progress_updates"]:
        return False
    with db.open_ledger(account["ledger_id"]) as ledger:
        profile = ledger.get_player_profile() or {}
        versions = ledger.list_training_schedules(account["ledger_id"])
    if not profile.get("birthday"):
        return False
    local = now.astimezone(ZoneInfo(timezone_for_versions(versions, prefs["timezone"])))
    if not kind_push.is_birthday(profile["birthday"], local.date()):
        return False
    if local.time() < BIRTHDAY_EARLIEST or in_sleep(local, prefs):
        return False
    message = kind_push.birthday(account.get("display_language") or "en", kind_push.voice_of(prefs),
                                 female=profile.get("gender") == "female")
    # No template: a birthday never counts toward the weekly nudge cap.
    return _queue(db, account, f"birthday:{local.year}", "progress_updates", message, now, None)


def run(db: Any, account: dict[str, Any], now: datetime | None = None) -> int:
    """Every kind-push decision for one lifter; one failure never blocks the rest."""
    now = now or datetime.now(UTC)
    queued = 0
    for step in (update_quiet, workout_nudge, food_nudge, strict_trial, shield_pushes, birthday_push):
        try:
            prefs = storage.preferences(db, account["account_id"])
            queued += int(step(db, account, prefs, now))
        except Exception:
            logger.warning("Kind push step %s failed", step.__name__, exc_info=False)
    return queued
