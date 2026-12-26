"""Android app build policy configuration and request-header parsing."""

import os
import re

DEFAULT_ANDROID_STORE_URL = (
    "https://play.google.com/store/apps/details?id=com.mayos.mayos_mobile"
)
ANDROID_BUILD_HEADER = "X-MAYOS-Build"
_INTEGER_HEADER = re.compile(r"^[0-9]+$")
_NONNEGATIVE_SETTING = re.compile(r"^\+?[0-9]+$")
_CLIENT_HEADER = re.compile(r"^(android|web)/([0-9][0-9A-Za-z.+_-]{0,31})$")


#: Builds this many releases behind the latest are forced to update (#1020).
FORCED_RELEASES_BEHIND = 3


def released_android_builds() -> tuple[int, ...]:
    """The Android builds live on Play for everyone, oldest first (#1020).

    ``ANDROID_RELEASED_BUILDS`` lists version codes, e.g. ``3,4,5,7,8,9,11``.
    The owner adds a build only once Play has published it to everyone.
    A malformed list counts as empty, so the banner and the force stay off.
    """
    raw = os.getenv("ANDROID_RELEASED_BUILDS", "").strip()
    if not raw:
        return ()
    parts = [part.strip() for part in raw.split(",")]
    if not all(_NONNEGATIVE_SETTING.fullmatch(part) for part in parts):
        return ()
    return tuple(sorted({int(part) for part in parts}))


def latest_android_build() -> int:
    """The newest released build; 0 means no banner."""
    released = released_android_builds()
    return released[-1] if released else 0


def minimum_android_build() -> int:
    """The oldest build still allowed; older builds must update.

    ``MIN_ANDROID_BUILD``, when set, is a manual override. Otherwise builds
    three or more releases behind the latest are forced (the entry two places
    before the latest is the minimum). Bad values disable the force.
    """
    raw = os.getenv("MIN_ANDROID_BUILD", "").strip()
    if raw:
        if not _NONNEGATIVE_SETTING.fullmatch(raw):
            return 0
        if int(raw) > 0:
            return int(raw)
    released = released_android_builds()
    if len(released) < FORCED_RELEASES_BEHIND:
        return 0
    return released[-FORCED_RELEASES_BEHIND]


def android_store_url() -> str:
    """Returns the Play Store URL shown to clients that need an update."""
    return os.getenv("ANDROID_STORE_URL", DEFAULT_ANDROID_STORE_URL).strip() or DEFAULT_ANDROID_STORE_URL


def festive_look_enabled() -> bool:
    """Whether the apps may show the Christmas and New Year look (#1273).

    On by default; the apps end it by date. ``FESTIVE_LOOK_ENABLED=0`` turns it
    off for everyone.
    """
    return os.getenv("FESTIVE_LOOK_ENABLED", "1").strip().lower() not in {"0", "false", "off", "no"}


def parse_android_build(header_value: str | None) -> int | None:
    """Parses a decimal Android versionCode; malformed headers act as absent."""
    if header_value is None:
        return None
    raw = header_value.strip()
    if not _INTEGER_HEADER.fullmatch(raw):
        return None
    return int(raw)


def parse_client_header(client_header: str | None) -> tuple[str, str] | None:
    """Parses the canonical platform/version value sent by the apps."""
    if not client_header:
        return None
    match = _CLIENT_HEADER.fullmatch(client_header.strip())
    return match.groups() if match is not None else None


def is_web_client(client_header: str | None) -> bool:
    """Recognizes a valid web platform/version value from ``X-MAYOS-Client``."""
    parsed = parse_client_header(client_header)
    return parsed is not None and parsed[0] == "web"
