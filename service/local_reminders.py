"""The next days' workout reminders for a device that schedules them itself (#840).

Android schedules these as local notifications, so reminders fire offline.
They follow the Web Push reminder rules (#742): only on expected training
days, at the reminder time, deferred past quiet hours within the same day, and
never on a day already trained. Copy comes from the same supportive pool, with
no message repeated within five reminders.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from service import daily_reminders
from service.daily_reminders import WORKOUT_REMINDER_GAP
from service.attendance import is_expected_day
from service import kind_push
from service import push_gender
from service.nudges import (
    first_planned_day_of_week,
    lift_prs,
    ordered_session_days,
    reminder_pr,
)
from service.push_messages import ROUTES
from service.schedule import timezone_for_versions
from service.training_status import TrainingStatusFacts, compute_training_status
from database import push as storage

PLAN_DAYS = 14
# Water and supplement reminders: a few days ahead, refreshed whenever the app syncs.
DAILY_PLAN_DAYS = 3


def _clock(value: str) -> time:
    hour, minute = map(int, value.split(":"))
    return time(hour, minute)


def _fire_time(day: date, prefs: dict[str, Any], zone: ZoneInfo) -> datetime | None:
    """The reminder time on ``day``, or the end of quiet hours that same day."""
    reminder = _clock(prefs["reminder_time"])
    start, end = _clock(prefs["quiet_start"]), _clock(prefs["quiet_end"])
    quiet = start != end and (start <= reminder < end if start < end else reminder >= start or reminder < end)
    if not quiet:
        return datetime.combine(day, reminder, tzinfo=zone)
    # Deferred within the day only, as the server sweep does; never to tomorrow.
    if end > reminder:
        return datetime.combine(day, end, tzinfo=zone)
    return None


workout_fire_time = _fire_time


def _space_daily_from_workouts(
    daily_raw: list[dict[str, Any]],
    workout_at_by_date: dict[str, datetime],
) -> list[dict[str, Any]]:
    """Moves daily reminders within WORKOUT_REMINDER_GAP of that day's workout reminder."""
    spaced = []
    for reminder in daily_raw:
        workout_at = workout_at_by_date.get(reminder["date"])
        if workout_at is not None and abs(reminder["at"] - workout_at) < WORKOUT_REMINDER_GAP:
            shifted = workout_at + WORKOUT_REMINDER_GAP
            if shifted < reminder["sleep_at"]:
                reminder = {**reminder, "at": shifted}
        spaced.append(reminder)
    return spaced


# Grouped water and supplement reminders need an app that knows "group" (#983).
GROUPED_FROM_BUILD = 13


def reminder_plan(db: Any, account: dict[str, Any], now: datetime, days: int = PLAN_DAYS,
                  *, build: int | None = None) -> dict[str, Any]:
    prefs = storage.preferences(db, account["account_id"])
    language = storage.notification_language(prefs)
    with db.open_ledger(account["ledger_id"]) as ledger:
        versions = ledger.list_training_schedules(account["ledger_id"])
        timezone = timezone_for_versions(versions, prefs["timezone"])
        zone = ZoneInfo(timezone)
        today = now.astimezone(zone).date()
        # Water and supplements (#975) sit under their own key, so an older app
        # keeps scheduling only workout reminders. The app re-syncs after each
        # glass or tick, which drops today's water at target and taken doses.
        facts = daily_reminders.ledger_facts(ledger, account, today, DAILY_PLAN_DAYS)
        # Arabic wording for women (#1059); English and men are unchanged.
        female = push_gender.is_female(ledger)
        grouped = build is not None and build >= GROUPED_FROM_BUILD
        if not prefs["workout_reminders"]:
            daily_raw = daily_reminders.plan(
                facts, prefs, zone, language, today, now, DAILY_PLAN_DAYS, group=grouped,
            )
            daily = [push_gender.for_player(
                         {**reminder, "at": reminder["at"].isoformat(), "sleep_at": reminder["sleep_at"].isoformat()},
                         female)
                     for reminder in daily_raw]
            return {"timezone": timezone, "reminders": [], "daily": daily}
        # Fetch reminders from before now so ones shifted past now survive a mid-gap sync (#1196).
        daily_raw = daily_reminders.plan(
            facts, prefs, zone, language, today, now - 2 * WORKOUT_REMINDER_GAP,
            DAILY_PLAN_DAYS, group=grouped,
        )
        pauses = ledger.list_training_pauses(account["ledger_id"])
        performed = ledger.list_performed_dates()
        trained = {str(day)[:10] for day in performed}
        program = ledger.get_active_program_view()
        facts = TrainingStatusFacts(
            versions=versions, pauses=pauses, performed_dates=performed,
            weekly_frequency=int(program.weekly_frequency) if program else 0,
            local_today=today, mayos_workouts=len(performed),
        )
        streak = compute_training_status(facts).weekly_streak
        # The day and its session, in the lifter's voice (#983); the k-th
        # planned day ahead gets the k-th session after the next one.
        days_ahead = ordered_session_days(ledger, program)
        names = [str(day.get("day_name") or day.get("name") or "") for day in days_ahead]
        prs = lift_prs(db, ledger) if days_ahead else []
        voice = kind_push.voice_of(prefs)
        workout_at_by_date: dict[str, datetime] = {}
        reminders = []
        upcoming = 0
        for offset in range(days):
            day = today + timedelta(days=offset)
            if not is_expected_day(versions, pauses, day) or day.isoformat() in trained:
                continue
            session = names[upcoming % len(names)] if names else None
            session_dict = days_ahead[upcoming % len(days_ahead)] if days_ahead else None
            upcoming += 1
            fire_at = _fire_time(day, prefs, zone)
            if fire_at is not None:
                workout_at_by_date[day.isoformat()] = fire_at
            if fire_at is None or fire_at <= now:
                continue
            # Once a week, on the week's first planned day, a PR lift in that session (#1022).
            pr = (reminder_pr(prs, session_dict)
                  if prs and first_planned_day_of_week(versions, pauses, day) else None)
            if pr:
                title, body = kind_push.pr_reminder(language, voice, session_name=session, pr=pr)
            else:
                title, body = kind_push.workout_reminder(language, voice, day=day, session_name=session,
                                                         streak=streak)
            reminders.append(push_gender.for_player({
                "date": day.isoformat(), "at": fire_at.isoformat(), "template": voice,
                "title": title, "body": body, "url": ROUTES["workout_reminder"],
            }, female))
        for offset in range(days, DAILY_PLAN_DAYS):
            day = today + timedelta(days=offset)
            if is_expected_day(versions, pauses, day) and day.isoformat() not in trained:
                fire_at = _fire_time(day, prefs, zone)
                if fire_at is not None:
                    workout_at_by_date[day.isoformat()] = fire_at
        daily = [
            push_gender.for_player(
                {**reminder, "at": reminder["at"].isoformat(), "sleep_at": reminder["sleep_at"].isoformat()},
                female,
            )
            for reminder in _space_daily_from_workouts(daily_raw, workout_at_by_date)
            if reminder["at"] > now
        ]
    return {"timezone": timezone, "reminders": reminders, "daily": daily}
