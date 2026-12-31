"""Authenticated, account-scoped push lifecycle and preferences (Web Push and FCM)."""

import asyncio
import base64
import os
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from database import push as storage
from service import fcm_push, web_push
from svc.dependencies import VerifiedAccount, get_verified_account, get_db
from svc.rate_limit import (
    _ip_key,
    ASSIGNMENT_MUTATE_LIMIT,
    PUSH_RECEIPT_LIMIT,
    PUSH_TEST_LIMIT,
    PUSH_TEST_RESULT_LIMIT,
    limiter,
)

router = APIRouter(prefix="/push", tags=["push"])
Account = Annotated[VerifiedAccount, Depends(get_verified_account)]
Store = Annotated[Any, Depends(get_db)]


class PushPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workout_reminders: StrictBool = False
    alerts: StrictBool = True
    coach_updates: StrictBool = True
    reminder_time: str = Field(default="18:00", pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    quiet_start: str = Field(default="22:00", pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    quiet_end: str = Field(default="08:00", pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    timezone: str = Field(default="UTC", max_length=100)
    # 0 = off; otherwise a water reminder every interval between Sleep hours (#975).
    water_interval_minutes: Literal[0, 60, 90, 120, 180] = 0
    supplement_reminders: StrictBool = True
    # Self-coach slip alerts (#741). Clients that omit it keep the stored value.
    slip_alerts: StrictBool | None = None
    progress_updates: StrictBool | None = None
    # Kind push (#983). Omitted keeps the stored value, so older apps never
    # reset it.
    nudges_quiet: StrictBool | None = None
    nudges_quiet_seen: StrictBool | None = None
    voice_returned: StrictBool | None = None
    # Notifications in Egyptian Arabic or English, apart from the app's
    # language (#1052). Omitted keeps the stored value.
    notification_language: Literal["ar", "en"] | None = None
    # Apps send back the whole map GET /push returned, so these are accepted
    # and ignored: the voice changes only through POST /push/voice.
    voice: str | None = Field(default=None, max_length=20)
    voice_trial_started: str | None = Field(default=None, max_length=40)
    voice_trial_asked: str | None = Field(default=None, max_length=40)

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value):
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("Choose an IANA timezone.") from None
        return value


class PushSubscription(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    endpoint: str = Field(max_length=4096)
    keys: dict[str, str]

    @field_validator("endpoint")
    @classmethod
    def valid_endpoint(cls, value):
        url = urlsplit(value)
        host = url.hostname or ""
        # Browser push services only: an arbitrary HTTPS endpoint would allow SSRF.
        allowed = host in ("fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com")
        allowed = allowed or host.endswith(".push.services.mozilla.com") or host.endswith(".notify.windows.com")
        if not allowed or url.scheme != "https" or url.port not in (None, 443) or url.username or url.password or url.fragment:
            raise ValueError("Unsupported browser push endpoint.")
        return value

    @field_validator("keys")
    @classmethod
    def valid_keys(cls, value):
        if set(value) != {"p256dh", "auth"}:
            raise ValueError("A subscription needs p256dh and auth keys.")
        for key, length in (("p256dh", 65), ("auth", 16)):
            if len(value[key]) > 100:
                raise ValueError("Invalid subscription key.")
            try:
                decoded = base64.b64decode(value[key] + "=" * (-len(value[key]) % 4), altchars=b"-_", validate=True)
            except (ValueError, TypeError):
                raise ValueError("Invalid subscription key.") from None
            if len(decoded) != length or (key == "p256dh" and decoded[0] != 4):
                raise ValueError("Invalid subscription key.")
        return value


class FcmToken(BaseModel):
    """An Android FCM registration token for one installation (#749)."""

    model_config = ConfigDict(extra="forbid")
    device_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    token: str = Field(min_length=20, max_length=4096, pattern=r"^[A-Za-z0-9_:\-]+$")


class PushTest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")


class PushReceipt(BaseModel):
    """A one-delivery shown/tapped receipt sent without sign-in (#1205)."""

    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=1, max_length=256)
    kind: Literal["shown", "tapped"]


@router.get("")
async def status(account: Account, db: Store, device_id: str = ""):
    prefs = await asyncio.to_thread(web_push.account_preferences, db, account.account_id)
    with db.catalog_locked() as conn:
        subscribed = conn.execute("SELECT 1 FROM push_subscriptions WHERE account_id=? AND device_id=?",
                                  (account.account_id, device_id)).fetchone() is not None
    return {"enabled": web_push.configured(),
            "fcm_enabled": fcm_push.configured(),
            "subscribed": subscribed,
            "public_key": os.getenv("VAPID_PUBLIC_KEY", "") if web_push.configured() else None,
            "preferences": prefs}


@router.get("/local-reminders")
async def local_reminders(request: Request, account: Account, db: Store):
    """The next 14 days of workout reminders for a device that schedules them offline (#840)."""
    from service import local_reminders as plan
    from service.app_version import ANDROID_BUILD_HEADER, parse_android_build

    record = await asyncio.to_thread(db.get_account, account.account_id)
    if not record or not record.get("is_player") or not db.ledger_exists(record["ledger_id"]):
        return {"timezone": "UTC", "reminders": []}
    build = parse_android_build(request.headers.get(ANDROID_BUILD_HEADER))
    return await asyncio.to_thread(lambda: plan.reminder_plan(db, record, datetime.now(UTC), build=build))


@router.put("/preferences")
@limiter.limit(ASSIGNMENT_MUTATE_LIMIT)
async def preferences(request: Request, body: PushPreferences, account: Account, db: Store):
    values = body.model_dump()
    stored = await asyncio.to_thread(storage.preferences, db, account.account_id)
    for key in ("slip_alerts", "progress_updates", "nudges_quiet", "nudges_quiet_seen", "voice_returned",
                "notification_language"):
        if values[key] is None:
            values[key] = stored[key]
    for key in ("voice", "voice_trial_started", "voice_trial_asked"):
        values[key] = stored[key]
    return await asyncio.to_thread(storage.save_preferences, db, account.account_id, values)


class VoiceChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    voice: Literal["gentle", "buddy", "strict"]


@router.post("/voice")
@limiter.limit(ASSIGNMENT_MUTATE_LIMIT)
async def choose_voice(request: Request, body: VoiceChoice, account: Account, db: Store):
    """Settings and the trial question's buttons (Keep Strict / Gentle)."""
    stored = await asyncio.to_thread(storage.preferences, db, account.account_id)
    changes = {"voice": body.voice, "voice_returned": False,
               **_voice_trial(stored, body.voice, datetime.now(UTC))}
    return await asyncio.to_thread(storage.update_preferences, db, account.account_id, **changes)


def _voice_trial(stored, voice, now):
    """Strict starts a 2-week trial; choosing again (Keep Strict) or leaving ends it (#983)."""
    if voice == "strict" and stored["voice"] != "strict":
        return {"voice_trial_started": now.isoformat(), "voice_trial_asked": None}
    if voice == "strict" and not stored.get("voice_trial_asked"):
        return {"voice_trial_started": stored.get("voice_trial_started"), "voice_trial_asked": None}
    return {"voice_trial_started": None, "voice_trial_asked": None}


@router.put("/subscriptions")
@limiter.limit(ASSIGNMENT_MUTATE_LIMIT)
async def subscribe(request: Request, body: PushSubscription, account: Account, db: Store):
    if not web_push.configured():
        raise HTTPException(503, "Push notifications are unavailable.")
    try:
        await asyncio.to_thread(storage.subscribe, db, account.account_id, body.device_id,
                                body.endpoint, body.keys, datetime.now(UTC).isoformat())
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    return {"ok": True}


@router.put("/fcm-tokens")
@limiter.limit(ASSIGNMENT_MUTATE_LIMIT)
async def register_fcm_token(
    request: Request,
    body: FcmToken,
    account: Account,
    db: Store,
    reports_receipts: Annotated[str | None, Header(alias="X-MAYOS-Push-Receipts")] = None,
):
    """Register or refresh this Android installation's FCM token.

    App builds that report shown and tapped say so in the header (#1205).
    """
    if not fcm_push.configured():
        raise HTTPException(503, "Push notifications are unavailable.")
    try:
        await asyncio.to_thread(storage.subscribe, db, account.account_id, body.device_id,
                                body.token, {}, datetime.now(UTC).isoformat(), storage.FCM,
                                reports_receipts == "1")
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    return {"ok": True}


@router.delete("/subscriptions/{device_id}")
@limiter.limit(ASSIGNMENT_MUTATE_LIMIT)
async def unsubscribe(request: Request, device_id: str, account: Account, db: Store):
    await asyncio.to_thread(storage.unsubscribe, db, account.account_id, device_id)
    return {"ok": True}


@router.post("/receipts")
@limiter.limit(PUSH_RECEIPT_LIMIT, key_func=_ip_key)
async def record_receipt(request: Request, body: PushReceipt, db: Store):
    """Record a delivery receipt without sign-in; always returns the same answer (#1205)."""
    await asyncio.to_thread(storage.record_receipt, db, body.token, body.kind)
    return {"ok": True}


@router.post("/test")
@limiter.limit(PUSH_TEST_LIMIT)
async def send_test(request: Request, body: PushTest, account: Account, db: Store):
    """Send a test notification to the Player's own device (#1205)."""
    channel = await asyncio.to_thread(storage.subscription_channel, db, account.account_id, body.device_id)
    if channel is None:
        raise HTTPException(409, "Notifications are off on this device.")
    if channel not in web_push.configured_channels():
        raise HTTPException(503, "Push notifications are unavailable.")
    event_id = await asyncio.to_thread(web_push.send_test, db, account.account_id, body.device_id)
    if event_id is None:
        raise HTTPException(409, "Notifications are off on this device.")
    return await _test_result(db, account.account_id, event_id)


@router.get("/test/{event_id}")
@limiter.limit(PUSH_TEST_RESULT_LIMIT)
async def test_result(request: Request, event_id: str, account: Account, db: Store):
    """Whether the Player's own test notification was sent and shown (#1205)."""
    return await _test_result(db, account.account_id, event_id)


async def _test_result(db, account_id, event_id):
    result = await asyncio.to_thread(web_push.test_result, db, account_id, event_id)
    if result is None:
        raise HTTPException(404, "Test notification not found.")
    return result
