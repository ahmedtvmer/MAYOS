"""Chat photo policy: capability, the safety hook, and fixed copy (#901).

Photos themselves are never stored anywhere — not in the ledger, on disk, in
logs, Sentry, analytics or inference metrics. Only the per-message count is.
The safety checker is interface-only for now: no classifier is chosen yet (a
follow-up picks one by measurement), so every hook fails closed and
``photos`` stays false in production until it lands.
"""

import os
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

#: Player model ids that accept images. The player model id is read the same
#: way ``utils/model_downloader.py`` reads it (production role, ``LLM_MODEL``).
IMAGE_CAPABLE_PLAYER_MODELS = frozenset({"deepseek-ai/DeepSeek-V4.1-Flash"})

MAX_CHAT_PHOTOS = 2
MAX_CHAT_PHOTO_BYTES = 2_000_000
#: Photos a lifter may send per local day, across all messages (#901).
MAX_CHAT_PHOTOS_PER_DAY = 10

ALLOWED_CHAT_PHOTO_MEDIA_TYPES = ("image/jpeg", "image/png", "image/webp")

#: Routing-only text for a photo message that carries no text. It is never
#: stored in the ledger and never shown to the Player.
PHOTO_ROUTING_TEXT = "[photo]"

# Fixed copy in English and Egyptian Arabic. The reply language is picked the
# way the other fixed chat errors pick theirs (the account's display language
# as the fallback).
PHOTOS_UNAVAILABLE_EN = "Photos aren't available in chat right now."
PHOTOS_UNAVAILABLE_AR = "الصور مش متاحة في الشات دلوقتي."
PHOTO_INVALID_EN = "That photo can't be sent. Please try a different one."
PHOTO_INVALID_AR = "الصورة دي مش ممكن تتبعت. جرّب صورة تانية."
PHOTO_REFUSAL_EN = "I can't look at that photo. Please send a different one."
PHOTO_REFUSAL_AR = "مش قادر أشوف الصورة دي. ابعت صورة تانية."
PHOTO_DAILY_LIMIT_EN = (
    "You've sent today's 10 photos. Text chat still works, and photos reset tomorrow."
)
PHOTO_DAILY_LIMIT_AR = "بعت الـ10 صور بتوع النهارده. الشات بالكلام شغال، والصور بترجع بكرة."


def image_safety_configured() -> bool:
    """True only once an image-safety checker is chosen.

    No classifier is selected yet; the follow-up picks one by measurement, and
    that implementation replaces this body. While this returns False, photos
    stay off and every turn's images are refused.
    """
    return False


def check_images(images: list[bytes]) -> bool:
    """Runs the configured checker over the decoded photos; fails closed.

    Without a configured checker, or on any exception, the photos are refused:
    an undecidable photo is never allowed to reach the model.
    """
    if not image_safety_configured():
        return False
    try:
        checker = None  # The measured classifier is wired here in the follow-up.
        if checker is None:
            return False
        return bool(checker(images))
    except Exception:
        return False


def photos_env_enabled() -> bool:
    return os.getenv("CHAT_PHOTOS_ENABLED", "").strip().lower() in {"1", "true", "yes"}


def player_model_accepts_images() -> bool:
    from utils.model_downloader import model_identity

    return model_identity("production")[0] in IMAGE_CAPABLE_PLAYER_MODELS


def photos_available() -> bool:
    """True only when the flag, the model and the safety checker all allow photos."""
    return (
        photos_env_enabled()
        and player_model_accepts_images()
        and image_safety_configured()
    )


def chat_photos_capabilities(
    ledger: Any, ledger_id: str, now: datetime | None = None
) -> dict[str, Any]:
    """The ``GET /chat/capabilities`` payload."""
    return {
        "photos": photos_available(),
        "max_photos": MAX_CHAT_PHOTOS,
        "max_photo_bytes": MAX_CHAT_PHOTO_BYTES,
        "photos_left_today": photos_left_today(ledger, ledger_id, now),
    }


def _photos_timezone(ledger: Any, ledger_id: str) -> str:
    """The schedule timezone "today" is derived from (ADR 029); UTC when unreadable."""
    from service.schedule import timezone_for_versions

    try:
        return timezone_for_versions(ledger.list_training_schedules(ledger_id), "UTC")
    except Exception:
        return "UTC"


def chat_photos_sent_today(
    ledger: Any, ledger_id: str, now: datetime | None = None
) -> int:
    """Photos already sent today, summed over the Player's user messages (#901).

    "Today" is the Player's schedule-timezone local day, computed exactly like
    ``player_local_date`` in ``service/weight_history.py`` (ADR 029): the
    current UTC instant mapped into the latest schedule version's timezone.
    Photos refused by the safety check still count — they were sent. The count
    reads ``chat_history.photo_count`` (v69); no photos are ever stored.
    """
    from service.schedule import local_date_in

    moment = now or datetime.now(UTC)
    timezone = _photos_timezone(ledger, ledger_id)
    today = local_date_in(moment, timezone)
    zone = ZoneInfo(timezone)
    sent = 0
    for row in ledger.user_photo_messages():
        try:
            created = datetime.fromisoformat(str(row.get("created_at", "")))
        except ValueError:
            continue
        if created.astimezone(zone).date() == today:
            sent += int(row.get("photo_count") or 0)
    return sent


def photos_left_today(
    ledger: Any, ledger_id: str, now: datetime | None = None
) -> int:
    """Photos the Player may still send today; never below zero (#901)."""
    return max(
        MAX_CHAT_PHOTOS_PER_DAY - chat_photos_sent_today(ledger, ledger_id, now), 0
    )


def photos_unavailable_message(language: object) -> str:
    return PHOTOS_UNAVAILABLE_AR if language == "ar" else PHOTOS_UNAVAILABLE_EN


def photo_invalid_message(language: object) -> str:
    return PHOTO_INVALID_AR if language == "ar" else PHOTO_INVALID_EN


def image_refusal_message(language: object) -> str:
    return PHOTO_REFUSAL_AR if language == "ar" else PHOTO_REFUSAL_EN


def photo_daily_limit_message(language: object) -> str:
    return PHOTO_DAILY_LIMIT_AR if language == "ar" else PHOTO_DAILY_LIMIT_EN
