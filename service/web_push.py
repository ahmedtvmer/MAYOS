"""Push outbox delivery and minute sweep; no network work runs in domain transactions.

Browsers receive Web Push (VAPID); the Android app receives FCM (#749).
"""

import base64
import hashlib
import hmac
import json
import logging
import os
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from database import push as storage
from service import daily_reminders
from service.daily_reminders import WORKOUT_REMINDER_GAP
from service import fcm_push
from service import kind_push
from service import push_gender
from service.email_hash_keys import derive_email_hash_key
from service.progress_pushes import EVENTS as PROGRESS_EVENTS
from service.push_messages import EVENT_COPY, EVENT_TITLE, ROUTES
from service.schedule import timezone_for_versions
from service.attendance import is_expected_day
from service.training_status import TrainingStatusFacts, compute_training_status

logger = logging.getLogger(__name__)
SELF_COACH_SLIP = "self_coach_slip"
MAX_DELIVERY_ATTEMPTS = 5
DELIVERY_COLUMN_MAPPING = {
    "event_id": "d.event_id",
    "subscription_id": "d.subscription_id",
    "attempts": "d.attempts",
    "next_attempt": "d.next_attempt",
    "account_id": "e.account_id",
    "notification_type": "e.notification_type",
    "payload_json": "e.payload_json",
    "created_at": "e.created_at",
    "endpoint": "s.endpoint",
    "keys_json": "s.keys_json",
    "state": "d.state",
    "channel": "s.channel",
    "template_id": "e.template_id",
    "reports_receipts": "s.reports_receipts",
}


@dataclass(frozen=True)
class DeliveryClaim:
    row: dict
    attempts: int
    lease_token: str


def configured():
    """True when browser Web Push (VAPID) can send."""
    return all(os.getenv(name, "").strip() for name in
               ("VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT"))


def configured_channels():
    """The subscription channels this server can deliver to right now."""
    channels = []
    if configured():
        channels.append(storage.WEBPUSH)
    if fcm_push.configured():
        channels.append(storage.FCM)
    return tuple(channels)


def queue_event(conn, account_id, event, key, now=None):
    """Called with the catalog lock/transaction held; contains no training details."""
    account = conn.execute("SELECT 1 FROM accounts WHERE account_id=? AND status='active'",
                           (account_id,)).fetchone()
    if account is None:
        return False
    stored = conn.execute("SELECT notification_language FROM push_preferences WHERE account_id=?",
                          (account_id,)).fetchone()
    language = storage.notification_language({"notification_language": stored[0] if stored else None})
    if event == SELF_COACH_SLIP:
        # Slips stay on Home's card; only the kind nudges push (#983).
        return False
    copy_key = "swap_reply" if event == "food_swap_reply" else event
    titled = kind_push.EVENT_TITLES.get(copy_key)
    if titled is not None:
        title, body = titled[1 if language.startswith("ar") else 0]
    else:
        index = 1 if language == "ar" else 0
        title, body = EVENT_TITLE[copy_key][index], EVENT_COPY[copy_key][index]
    if event in ("coach_alert", "program_request", "food_swap_request"):
        category = "alerts"
    elif event in PROGRESS_EVENTS:
        category = "progress_updates"
    else:
        category = "coach_updates"
    payload = dict(title=title, body=body, url=ROUTES[event], tag=key)
    # Good news is counted for the nudge rules (#983), so it keeps its name.
    template = event if event in kind_push.GOOD_NEWS else None
    return storage.enqueue(conn, account_id, key, category, payload, now, template)


def queue_message(conn, account_id, key, category, message, now, template=None):
    """A kind-push message with its own title, body and buttons (#983)."""
    payload = dict(title=message["title"], body=message["body"], url=message["url"], tag=key)
    if message.get("actions"):
        payload["actions"] = message["actions"]
    return storage.enqueue(conn, account_id, key, category, payload, now, template)


def send_notification(db, account_id, event, dedupe_key):
    """Best-effort durable send seam; #741 owns its Pro eligibility decision.

    A notification failure never rolls back the already committed domain fact.
    """
    try:
        with db.catalog_transaction(immediate=True):
            return queue_event(db.catalog_conn, account_id, event, dedupe_key)
    except Exception:
        logger.warning("Could not enqueue Web Push notification", exc_info=False)
        return False


def in_quiet_hours(now, prefs):
    clock = now.astimezone(ZoneInfo(prefs["timezone"])).strftime("%H:%M")
    start, end = prefs["quiet_start"], prefs["quiet_end"]
    if start == end:
        return False
    return start <= clock < end if start < end else clock >= start or clock < end


def _quiet_end(now, prefs):
    local = now.astimezone(ZoneInfo(prefs["timezone"]))
    hour, minute = map(int, prefs["quiet_end"].split(":"))
    end = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if end <= local:
        end += timedelta(days=1)
    return end.astimezone(UTC)


def _reminder_context(program, facts, performed):
    streak = compute_training_status(facts).weekly_streak
    latest = max((date.fromisoformat(str(day)[:10]) for day in performed), default=None)
    return dict(session_ready=program is not None, streak=streak,
                returning=latest is not None and (facts.local_today - latest).days >= 7)


def _prepare_reminder(db, account, prefs, now):
    with db.open_ledger(account["ledger_id"]) as ledger:
        versions = ledger.list_training_schedules(account["ledger_id"])
        prefs["timezone"] = timezone_for_versions(versions, prefs["timezone"])
        local = now.astimezone(ZoneInfo(prefs["timezone"]))
        today = local.date()
        pauses = ledger.list_training_pauses(account["ledger_id"])
        if not is_expected_day(versions, pauses, today):
            return None
        # Late sweeps never send yesterday's reminder. Quiet hours defer within today.
        if local.strftime("%H:%M") < prefs["reminder_time"] or in_quiet_hours(now, prefs):
            return None
        performed = ledger.list_performed_dates()
        if today.isoformat() in [str(day)[:10] for day in performed]:
            return None
        program = ledger.get_active_program_view()
        facts = TrainingStatusFacts(versions=versions, pauses=pauses, performed_dates=performed,
                                    weekly_frequency=int(program.weekly_frequency) if program else 0,
                                    local_today=today, mayos_workouts=len(performed))
        from service.nudges import (
            first_planned_day_of_week,
            lift_prs,
            ordered_session_days,
            reminder_pr,
        )

        days = ordered_session_days(ledger, program)
        names = [str(day.get("day_name") or day.get("name") or "") for day in days]
        context = _reminder_context(program, facts, performed)
        context["session_name"] = names[0] if names else None
        # Once a week, on the week's first planned day, a PR lift in today's session (#1022).
        if days and first_planned_day_of_week(versions, pauses, today):
            context["pr"] = reminder_pr(lift_prs(db, ledger), days[0])
        return today, context


def schedule_reminder(db, account, now):
    prefs = storage.preferences(db, account["account_id"])
    if not prefs["workout_reminders"]:
        return False
    prepared = _prepare_reminder(db, account, prefs, now)
    if prepared is None:
        return False
    today, context = prepared
    key = f"workout-reminder:{today.isoformat()}"
    # The day and its session, in the lifter's voice (#983).
    language, voice = storage.notification_language(prefs), kind_push.voice_of(prefs)
    if context.get("pr"):
        title, body = kind_push.pr_reminder(language, voice, session_name=context.get("session_name"),
                                            pr=context["pr"])
    else:
        title, body = kind_push.workout_reminder(
            language, voice, day=today,
            session_name=context.get("session_name"), streak=context.get("streak", 0))
    with db.catalog_transaction(immediate=True):
        payload = dict(title=title, body=body, url=ROUTES["workout_reminder"], tag=key)
        return storage.enqueue(db.catalog_conn, account["account_id"], key, "workout_reminders", payload,
                               now.isoformat())


# A water or supplement reminder older than this is dropped, not sent late (#975).
DAILY_REMINDER_WINDOW = timedelta(minutes=45)
# Notification type -> the preference that turns it on.
PREFERENCE_FOR_TYPE = {"water_reminders": "water_interval_minutes", "nudges": "slip_alerts", "voice": None}
# A nudge that could not go out soon after its moment is dropped, never sent late (#983).
NUDGE_WINDOW = timedelta(hours=2)
# One-off messages expire after one day if undelivered; their push-service TTL
# waits until Sleep hours start (#1205).
ONE_OFF_TTL = timedelta(days=1)
# How long a delivery's receipt token stays valid after send (#1205).
RECEIPT_TOKEN_TTL = timedelta(days=7)
RECEIPT_KEY_PURPOSE = "push-delivery-receipt"


def _recent_workout_reminder(conn, account_id: str, now: datetime) -> bool:
    """True when a workout reminder for ``account_id`` was queued less than WORKOUT_REMINDER_GAP ago."""
    row = conn.execute(
        "SELECT created_at FROM push_events "
        "WHERE account_id=? AND notification_type='workout_reminders' "
        "ORDER BY created_at DESC LIMIT 1",
        (account_id,),
    ).fetchone()
    if row is None:
        return False
    queued_at = datetime.fromisoformat(row[0])
    return timedelta(0) <= (now - queued_at) < WORKOUT_REMINDER_GAP


def _upcoming_workout_reminder_at(ledger, ledger_id: str, versions, prefs: dict, zone: ZoneInfo, today: date) -> datetime | None:
    """When today's workout reminder is due to fire, or None if none is expected today."""
    if not prefs["workout_reminders"]:
        return None
    pauses = ledger.list_training_pauses(ledger_id)
    if not is_expected_day(versions, pauses, today):
        return None
    performed = {str(day)[:10] for day in ledger.list_performed_dates()}
    if today.isoformat() in performed:
        return None
    from service.local_reminders import workout_fire_time

    return workout_fire_time(today, prefs, zone)


def _hold_for_workout(reminder: dict, workout_due: datetime | None, now: datetime) -> bool:
    """Hold a daily reminder when a workout reminder is due within WORKOUT_REMINDER_GAP,
    unless waiting until WORKOUT_REMINDER_GAP after the workout would pass DAILY_REMINDER_WINDOW."""
    if workout_due is None:
        return False
    if not (timedelta(0) < (workout_due - now) < WORKOUT_REMINDER_GAP):
        return False
    return (workout_due + WORKOUT_REMINDER_GAP) - reminder["at"] < DAILY_REMINDER_WINDOW


def schedule_daily_reminders(db, account, now):
    """Queue water and supplement reminders whose time arrived in the last window (#975)."""
    prefs = storage.preferences(db, account["account_id"])
    if not prefs["water_interval_minutes"] and not prefs["supplement_reminders"]:
        return 0
    with db.open_ledger(account["ledger_id"]) as ledger:
        versions = ledger.list_training_schedules(account["ledger_id"])
        prefs["timezone"] = timezone_for_versions(versions, prefs["timezone"])
        zone = ZoneInfo(prefs["timezone"])
        today = now.astimezone(zone).date()
        facts = daily_reminders.ledger_facts(ledger, account, today, 1)
        workout_due = _upcoming_workout_reminder_at(
            ledger, account["ledger_id"], versions, prefs, zone, today
        )
    due = [
        reminder
        for reminder in daily_reminders.plan(
            facts, prefs, zone, storage.notification_language(prefs), today,
            now - DAILY_REMINDER_WINDOW, 1, group=True,
        )
        if reminder["at"] <= now and not _hold_for_workout(reminder, workout_due, now)
    ]
    if not due:
        return 0
    queued = 0
    with db.catalog_transaction(immediate=True):
        conn = db.catalog_conn
        if _recent_workout_reminder(conn, account["account_id"], now):
            return 0
        for reminder in due:
            kind = "water_reminders" if reminder["kind"] == "water" else "supplement_reminders"
            if reminder["kind"] == "group" and not reminder["doses"]:
                kind = "water_reminders"
            payload = dict(title=reminder["title"], body=reminder["body"], url=reminder["url"], tag=reminder["key"])
            queued += int(bool(storage.enqueue(conn, account["account_id"], reminder["key"], kind, payload,
                                               now.isoformat())))
    return queued


# A test notification answers "does it work now?", so it is never sent late (#1205).
TEST_TTL = timedelta(minutes=1)
# How long the app waits for "shown" before it says the phone didn't show it.
TEST_WAIT_SECONDS = 20
TEST_COPY = {
    "en": ("Test notification", "Notifications work on this device."),
    "ar": ("إشعار تجربة", "الإشعارات شغالة على الجهاز ده."),
}


def send_test(db, account_id, device_id, now=None, sender=None, fcm_sender=None):
    """Send a test to one of the account's own devices at once (#1205).

    Returns its event id, or None when the device isn't registered. The Player
    asked for it now, so Sleep hours and the per-kind switches don't hold it.
    """
    now = now or datetime.now(UTC)
    language = storage.notification_language(storage.preferences(db, account_id))
    title, body = TEST_COPY[language]
    payload = dict(title=title, body=body, url="/player-notifications?push=player")
    event_id = storage.enqueue_test(db, account_id, device_id, payload, now.isoformat())
    if event_id is not None:
        _deliver_due(db, now, _senders(sender, fcm_sender), event_id=event_id)
    return event_id


def test_result(db, account_id, event_id):
    """What is known about a test: sending, sent, shown, failed or device_gone; None if not theirs."""
    row = storage.test_delivery(db, account_id, event_id)
    if row is None:
        return None
    if row["shown_at"]:
        state = "shown"
    elif row["state"] is None:
        state = "device_gone"
    elif row["state"] == "sent":
        state = "sent"
    elif row["state"] == "pending" and (row["lease_token"] or not row["attempts"]):
        state = "sending"
    else:
        state = "failed"
    return {"event_id": event_id, "state": state, "tapped": bool(row["tapped_at"]),
            # False: this device can't report, so "sent" is all MAYOS can know.
            "can_report": bool(row["receipt_token_hash"]), "wait_seconds": TEST_WAIT_SECONDS}


def _webpush(subscription, payload):
    from pywebpush import webpush

    webpush(subscription_info=subscription, data=json.dumps(payload, ensure_ascii=False),
            vapid_private_key=os.environ["VAPID_PRIVATE_KEY"],
            vapid_claims={"sub": os.environ["VAPID_SUBJECT"]}, ttl=payload.get("ttl", 3600), timeout=10)


def _delivery_from_row(row):
    return dict(zip(DELIVERY_COLUMN_MAPPING, row))


def account_preferences(db, account_id):
    prefs = storage.preferences(db, account_id)
    account = db.get_account(account_id)
    if account and account["is_player"] and db.ledger_exists(account["ledger_id"]):
        with db.open_ledger(account["ledger_id"]) as ledger:
            prefs["timezone"] = timezone_for_versions(
                ledger.list_training_schedules(account["ledger_id"]), prefs["timezone"])
    return prefs


def deliver_pending(db, now=None, sender=None, fcm_sender=None):
    """Send due deliveries; ``sender`` is Web Push and ``fcm_sender`` is FCM.

    A delivery for a channel without credentials stays pending, so it is sent
    once that channel is configured instead of being consumed.
    """
    return _deliver_due(db, now, _senders(sender, fcm_sender))


def _senders(sender, fcm_sender):
    return {storage.WEBPUSH: sender or _webpush, storage.FCM: fcm_sender or fcm_push.send}


def _deliver_due(db, now, senders, event_id=None):
    """Send every due delivery, or only those of ``event_id``."""
    channels = configured_channels()
    if not channels:
        return 0
    fixed_now = now
    now = now or datetime.now(UTC)
    only_event = "" if event_id is None else "AND d.event_id=? "
    event_params = () if event_id is None else (event_id,)
    with db.catalog_locked() as conn:
        columns = ", ".join(DELIVERY_COLUMN_MAPPING.values())
        placeholders = ", ".join("?" for _ in channels)
        rows = [_delivery_from_row(row) for row in conn.execute(
            f"SELECT {columns} FROM push_deliveries d "
            "JOIN push_events e USING(event_id) JOIN push_subscriptions s USING(subscription_id) "
            "JOIN accounts a ON a.account_id=e.account_id "
            f"WHERE a.status='active' AND d.state='pending' AND d.next_attempt<=? AND s.channel IN ({placeholders}) "
            f"{only_event}LIMIT 100", (now.isoformat(), *channels, *event_params))]
    return sum(_deliver_one(db, row, fixed_now or datetime.now(UTC), senders[row["channel"]]) for row in rows)


def _delivery_preferences(db, claim, now):
    row = claim.row
    prefs = account_preferences(db, row["account_id"])
    if row["notification_type"] == storage.TEST_TYPE:
        if now - datetime.fromisoformat(row["created_at"]) > TEST_TTL:
            _finish(db, claim, "skipped", now)
            return None
        return prefs
    expired = now - datetime.fromisoformat(row["created_at"]) > timedelta(days=1)
    if row["notification_type"] == "workout_reminders" and not expired:
        expired = not _reminder_still_due(db, row, now, prefs)
    if row["notification_type"] in ("water_reminders", "supplement_reminders"):
        expired = now - datetime.fromisoformat(row["created_at"]) > DAILY_REMINDER_WINDOW
    if row["notification_type"] == "nudges":
        expired = now - datetime.fromisoformat(row["created_at"]) > NUDGE_WINDOW or (
            row.get("template_id") == kind_push.NUDGE_WORKOUT and _trained_today(db, row, prefs, now))
    preference = PREFERENCE_FOR_TYPE.get(row["notification_type"], row["notification_type"])
    if (preference is not None and not prefs[preference]) or expired:
        _finish(db, claim, "skipped", now)
        return None
    if in_quiet_hours(now, prefs):
        _finish(db, claim, "deferred", _quiet_end(now, prefs))
        return None
    return prefs


def _trained_today(db, row, prefs, now):
    today = now.astimezone(ZoneInfo(prefs["timezone"])).date().isoformat()
    account = db.get_account(row["account_id"])
    with db.open_ledger(account["ledger_id"]) as ledger:
        return today in [str(day)[:10] for day in ledger.list_performed_dates()]


def _reminder_still_due(db, row, now, prefs):
    zone = ZoneInfo(prefs["timezone"])
    today = now.astimezone(zone).date()
    if datetime.fromisoformat(row["created_at"]).astimezone(zone).date() != today:
        return False
    account = db.get_account(row["account_id"])
    with db.open_ledger(account["ledger_id"]) as ledger:
        return is_expected_day(ledger.list_training_schedules(account["ledger_id"]),
                               ledger.list_training_pauses(account["ledger_id"]), today) and (
            today.isoformat() not in ledger.list_performed_dates())


def _claim_delivery(db, row, now):
    # Reserve across workers. A crash is retried after the lease; IndexedDB in
    # the worker suppresses repeat presentation after an ambiguous timeout.
    with db.catalog_transaction(immediate=True):
        exhausted = db.catalog_conn.execute(
            "UPDATE push_deliveries SET state='failed', lease_token=NULL "
            "WHERE event_id=? AND subscription_id=? AND state='pending' "
            "AND attempts>=? AND next_attempt<=?",
            (row["event_id"], row["subscription_id"], MAX_DELIVERY_ATTEMPTS, now.isoformat()),
        )
        if exhausted.rowcount == 1:
            return None
        lease_token = uuid.uuid4().hex
        claimed = db.catalog_conn.execute(
            "UPDATE push_deliveries SET next_attempt=?, attempts=attempts+1, lease_token=? "
            "WHERE event_id=? AND subscription_id=? AND state='pending' AND next_attempt<=? "
            "AND attempts<?",
            ((now + timedelta(minutes=5)).isoformat(), lease_token, row["event_id"],
             row["subscription_id"], now.isoformat(), MAX_DELIVERY_ATTEMPTS))
        if claimed.rowcount != 1:
            return None
        attempts = db.catalog_conn.execute(
            "SELECT attempts FROM push_deliveries WHERE event_id=? AND subscription_id=? AND lease_token=?",
            (row["event_id"], row["subscription_id"], lease_token),
        ).fetchone()[0]
        return DeliveryClaim(row, attempts, lease_token)


def _receipt_url():
    """Public POST /push/receipts URL for the web push worker (#1205), or None."""
    raw = os.getenv("RESET_LINK_BASE_URL", "").strip().rstrip("/")
    if not raw:
        return None
    parsed = urlsplit(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    return f"{raw}/push/receipts"


def _receipt_token(event_id, subscription_id):
    """The unguessable receipt token of one delivery (#1205).

    Derived, not random, so a retry after a timeout carries the same token and
    a report from the first attempt still counts. Only its hash is stored.
    """
    key = derive_email_hash_key(RECEIPT_KEY_PURPOSE)
    digest = hmac.new(key, f"{event_id}.{subscription_id}".encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _store_receipt_token(db, claim, token_hash, expires_at):
    row = claim.row
    with db.catalog_transaction(immediate=True):
        updated = db.catalog_conn.execute(
            "UPDATE push_deliveries SET receipt_token_hash=?, receipt_expires_at=? "
            "WHERE event_id=? AND subscription_id=? AND state='pending' AND lease_token=?",
            (token_hash, expires_at.isoformat(), row["event_id"], row["subscription_id"], claim.lease_token),
        )
        return updated.rowcount == 1


def _deliver_one(db, row, now, sender):
    claim = _claim_delivery(db, row, now)
    if claim is None:
        return 0
    try:
        row = claim.row
        prefs = _delivery_preferences(db, claim, now)
        if prefs is None:
            return 0
        payload = json.loads(row["payload_json"])
        if _female_arabic(db, row, payload):
            payload = push_gender.for_player(payload, True)
        payload["ttl"] = _delivery_ttl(
            now, prefs, row["notification_type"],
            created_at=row["created_at"], template_id=row.get("template_id"),
        )
        # A browser needs the address to report to; the Android app knows its own
        # server. An app build that can't report keeps empty receipt columns, so
        # the totals call it unknown and not "not shown".
        receipt_url = _receipt_url() if row["channel"] == storage.WEBPUSH else None
        if receipt_url or (row["channel"] == storage.FCM and row["reports_receipts"]):
            receipt_token = _receipt_token(row["event_id"], row["subscription_id"])
            if not _store_receipt_token(
                db, claim, storage.hash_receipt_token(receipt_token), now + RECEIPT_TOKEN_TTL
            ):
                return 0
            payload["receipt_token"] = receipt_token
            if receipt_url:
                payload["receipt_url"] = receipt_url
        sender(dict(endpoint=row["endpoint"], keys=json.loads(row["keys_json"])), payload)
    except Exception as error:
        # WebPushException/FcmSendError/transport failures may include
        # credentials in their text. Keep the boundary broad, persist retry
        # state and log only status.
        _delivery_failed(db, claim, now, getattr(getattr(error, "response", None), "status_code", None))
        return 0
    return int(_finish(db, claim, "sent", now))


def _female_arabic(db, row, payload):
    """An Arabic push to a Player whose sign-up gender is female (#1059)."""
    text = f"{payload.get('title', '')}{payload.get('body', '')}"
    if not any("\u0600" <= char <= "\u06ff" for char in text):
        return False
    account = db.get_account(row["account_id"])
    if not account or not account.get("ledger_id"):
        return False
    with db.open_ledger(account["ledger_id"]) as ledger:
        return push_gender.is_female(ledger)


def _seconds_until_quiet_start(now, prefs):
    """Seconds until Sleep hours start, 0 if inside them, or None when Sleep hours are off."""
    if prefs["quiet_start"] == prefs["quiet_end"]:
        return None
    if in_quiet_hours(now, prefs):
        return 0
    local = now.astimezone(ZoneInfo(prefs["timezone"]))
    hour, minute = map(int, prefs["quiet_start"].split(":"))
    start = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if start <= local:
        start += timedelta(days=1)
    return max(0, int((start.astimezone(UTC) - now).total_seconds()))


def _delivery_ttl(now, prefs, notification_type=None, created_at=None, template_id=None):
    """Push-service TTL by notification type, never extending into Sleep hours (#1205)."""
    created = datetime.fromisoformat(created_at) if created_at else now
    if created.tzinfo is None:
        created = created.replace(tzinfo=UTC)
    if notification_type == storage.TEST_TYPE:
        return max(0, int(((created + TEST_TTL) - now).total_seconds()))
    until_sleep = _seconds_until_quiet_start(now, prefs)
    if until_sleep == 0:
        return 0
    if notification_type in ("water_reminders", "supplement_reminders"):
        type_limit = min(3600, max(0, int(((created + DAILY_REMINDER_WINDOW) - now).total_seconds())))
    elif notification_type == "workout_reminders":
        zone = ZoneInfo(prefs["timezone"])
        created_day = created.astimezone(zone).date()
        day_end = datetime.combine(created_day + timedelta(days=1), time(), tzinfo=zone)
        type_limit = max(0, int((day_end.astimezone(UTC) - now).total_seconds()))
    elif notification_type == "nudges":
        type_limit = max(0, int(((created + NUDGE_WINDOW) - now).total_seconds()))
        if template_id == kind_push.NUDGE_WORKOUT:
            zone = ZoneInfo(prefs["timezone"])
            created_day = created.astimezone(zone).date()
            day_end = datetime.combine(created_day + timedelta(days=1), time(), tzinfo=zone)
            type_limit = min(type_limit, max(0, int((day_end.astimezone(UTC) - now).total_seconds())))
    else:
        type_limit = max(0, int(((created + ONE_OFF_TTL) - now).total_seconds()))
    if until_sleep is not None:
        return max(0, min(type_limit, until_sleep))
    return max(0, type_limit)


def delivery_totals(db, *, since=None, until=None):
    """Per-day, per-type push delivery totals with no account ids (#1205).

    Old sent rows without a receipt token are counted as ``unknown`` rather than
    "not shown".
    """
    clauses = ["d.state = 'sent'"]
    params = []
    if since is not None:
        since_day = since.isoformat()[:10] if hasattr(since, "isoformat") else str(since)[:10]
        clauses.append("substr(d.next_attempt, 1, 10) >= ?")
        params.append(since_day)
    if until is not None:
        until_day = until.isoformat()[:10] if hasattr(until, "isoformat") else str(until)[:10]
        clauses.append("substr(d.next_attempt, 1, 10) <= ?")
        params.append(until_day)
    where = " AND ".join(clauses)
    with db.catalog_locked() as conn:
        rows = conn.execute(
            "SELECT substr(d.next_attempt, 1, 10) AS day, e.notification_type, "
            "COUNT(*) AS sent, "
            "SUM(CASE WHEN d.shown_at IS NOT NULL THEN 1 ELSE 0 END) AS shown, "
            "SUM(CASE WHEN d.tapped_at IS NOT NULL THEN 1 ELSE 0 END) AS tapped, "
            "SUM(CASE WHEN d.receipt_token_hash IS NULL AND d.shown_at IS NULL THEN 1 ELSE 0 END) AS unknown "
            "FROM push_deliveries d JOIN push_events e USING(event_id) "
            f"WHERE {where} "
            "GROUP BY day, e.notification_type "
            "ORDER BY day, e.notification_type",
            params,
        ).fetchall()
    return [
        {
            "day": row[0],
            "notification_type": row[1],
            "sent": int(row[2] or 0),
            "shown": int(row[3] or 0),
            "tapped": int(row[4] or 0),
            "unknown": int(row[5] or 0),
        }
        for row in rows
    ]


def _delivery_failed(db, claim, now, status):
    row = claim.row
    if status in (404, 410):
        with db.catalog_transaction(immediate=True):
            db.catalog_conn.execute(
                "DELETE FROM push_subscriptions WHERE subscription_id=? AND endpoint=? "
                "AND EXISTS (SELECT 1 FROM push_deliveries WHERE event_id=? "
                "AND subscription_id=? AND lease_token=?)",
                (row["subscription_id"], row["endpoint"], row["event_id"],
                 row["subscription_id"], claim.lease_token),
            )
    elif claim.attempts >= MAX_DELIVERY_ATTEMPTS or (
        status is not None and 400 <= status < 500 and status != 429
    ):
        _finish(db, claim, "failed", now)
    else:
        _finish(db, claim, "pending", now + timedelta(minutes=2 ** claim.attempts))
    logger.warning("Push delivery failed (%s, HTTP %s)", row.get("channel", storage.WEBPUSH),
                   status or "unavailable")


def drain_push_intents(db, ledger, owner_account_id=None):
    """Transfer committed ledger intents into the catalog outbox idempotently.

    An intent without an account (progress pushes, #741) goes to the ledger's
    owner, ``owner_account_id``; a caller that does not know the owner leaves
    it for the minute sweep, which does.
    """
    intents = ledger.pending_push_intents()
    for intent in intents:
        recipient = intent["account_id"] or owner_account_id
        if not recipient:
            continue
        with db.catalog_transaction(immediate=True):
            queue_event(db.catalog_conn, recipient, intent["event"],
                        intent["dedupe_key"], intent["created_at"])
        with ledger.ledger_transaction(immediate=True):
            ledger.delete_push_intent(intent["intent_id"])


def _finish(db, claim, state, next_attempt):
    row = claim.row
    stored_state = "pending" if state == "deferred" else state
    attempt_adjustment = "attempts=attempts-1, " if state in ("skipped", "deferred") else ""
    with db.catalog_transaction(immediate=True):
        updated = db.catalog_conn.execute(
            f"UPDATE push_deliveries SET {attempt_adjustment}state=?, next_attempt=?, lease_token=NULL "
            "WHERE event_id=? AND subscription_id=? AND state='pending' AND lease_token=?",
            (stored_state, next_attempt.isoformat(), row["event_id"], row["subscription_id"], claim.lease_token),
        )
        return updated.rowcount == 1


def _sweep_player(db, account_id, now):
    account = db.get_account(account_id)
    if not db.is_live_account(account) or not account["is_player"] or not db.ledger_exists(account["ledger_id"]):
        return 0
    try:
        with db.open_ledger(account["ledger_id"]) as ledger:
            drain_push_intents(db, ledger, account_id)
    except Exception:
        logger.warning("Push intent reconciliation failed", exc_info=False)
    queued = 0
    try:
        queued += int(schedule_reminder(db, account, now))
    except Exception:
        logger.warning("Push reminder evaluation failed", exc_info=False)
    try:
        queued += schedule_daily_reminders(db, account, now)
    except Exception:
        logger.warning("Push daily reminder evaluation failed", exc_info=False)
    from service import nudges

    queued += nudges.run(db, account, now)
    return queued


def run_sweep(db, now=None):
    delivery_now = now
    now = now or datetime.now(UTC)
    if not configured_channels():
        return {"reminders": 0, "sent": 0}
    with db.catalog_locked() as conn:
        ids = [row[0] for row in conn.execute("SELECT DISTINCT account_id FROM push_subscriptions")]
    reminders = sum(_sweep_player(db, account_id, now) for account_id in ids)
    sent = deliver_pending(db, delivery_now)
    with db.catalog_transaction(immediate=True):
        db.catalog_conn.execute("DELETE FROM push_events WHERE created_at<?", ((now - timedelta(days=90)).isoformat(),))
    return {"reminders": reminders, "sent": sent}
