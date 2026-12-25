"""Signed, non-expiring unsubscribe tokens and URLs for MAYOS product emails (#1206).

Tokens are bound only to the immutable ``account_id`` (never an email address or
username), signed with an HMAC key derived for this single purpose, and compared
in constant time. Tampered or foreign tokens fail closed without revealing state.
"""

import base64
import hashlib
import hmac
import ipaddress
import os
from typing import Any
from urllib.parse import urlsplit

from service.email_hash_keys import derive_email_hash_key

UNSUBSCRIBE_KEY_PURPOSE = "product-email-unsubscribe"
UNSUBSCRIBE_PATH = "/email/unsubscribe"
ONE_CLICK_HEADER_VALUE = "List-Unsubscribe=One-Click"

_TOKEN_VERSION = "v1"
_MAX_TOKEN_LENGTH = 512
_DEV_DEFAULT_BASE_URL = "http://localhost:8000"


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes | None:
    if not encoded or not encoded.isascii():
        return None
    padding = "=" * (-len(encoded) % 4)
    try:
        decoded = base64.urlsafe_b64decode(encoded + padding)
    except (ValueError, TypeError):
        return None
    if _b64url_encode(decoded) != encoded:
        return None
    return decoded


def _sign_message(message: str) -> str:
    key = derive_email_hash_key(UNSUBSCRIBE_KEY_PURPOSE)
    digest = hmac.new(key, message.encode("ascii"), hashlib.sha256).digest()
    return _b64url_encode(digest)


def create_unsubscribe_token(account_id: str) -> str:
    """Builds a non-expiring HMAC-signed unsubscribe token bound to ``account_id``."""
    if not isinstance(account_id, str) or not account_id or account_id != account_id.strip():
        raise ValueError("account_id must be a non-empty string")
    payload = _b64url_encode(account_id.encode("utf-8"))
    signing_input = f"{_TOKEN_VERSION}.{payload}"
    signature = _sign_message(signing_input)
    return f"{signing_input}.{signature}"


def verify_unsubscribe_token(token: str | None) -> str | None:
    """Verifies a token in constant time and returns its ``account_id``, or ``None``."""
    if not isinstance(token, str) or not token or len(token) > _MAX_TOKEN_LENGTH:
        return None
    parts = token.split(".")
    if len(parts) != 3:
        return None
    version, payload, provided_sig = parts
    if version != _TOKEN_VERSION or not payload or not provided_sig:
        return None
    expected_sig = _sign_message(f"{version}.{payload}")
    if not hmac.compare_digest(expected_sig, provided_sig):
        return None
    raw_account_id = _b64url_decode(payload)
    if raw_account_id is None:
        return None
    try:
        account_id = raw_account_id.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if not account_id or account_id != account_id.strip():
        return None
    return account_id


def _is_development_env() -> bool:
    """Matches the codebase's environment check: unset or 'development' is dev."""
    mayos_env = os.getenv("MAYOS_ENV", "").strip().lower()
    if mayos_env:
        return mayos_env == "development"
    sentry_env = os.getenv("SENTRY_ENVIRONMENT", "").strip().lower()
    if sentry_env:
        return sentry_env == "development"
    return True


def _is_localhost(hostname: str) -> bool:
    lowered = hostname.lower()
    if lowered == "localhost":
        return True
    try:
        return ipaddress.ip_address(lowered).is_loopback
    except ValueError:
        return False


def unsubscribe_base_url() -> str | None:
    """Returns a validated base URL for unsubscribe links, or ``None`` if unsafe.

    Requires a public ``https://`` URL outside development. Localhost (and the
    unset localhost default) is allowed only when the environment is development.
    """
    raw = os.getenv("RESET_LINK_BASE_URL", "").strip().rstrip("/")
    is_dev = _is_development_env()
    if not raw:
        return _DEV_DEFAULT_BASE_URL if is_dev else None
    parsed = urlsplit(raw)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.query
        or parsed.fragment
        or parsed.username is not None
        or parsed.password is not None
    ):
        return None
    if _is_localhost(parsed.hostname):
        return raw if is_dev else None
    if parsed.scheme != "https":
        return None
    return raw


def build_unsubscribe_url(
    account_id: str,
    *,
    display_language: str | None = None,
) -> str | None:
    """Builds the full unsubscribe URL for an account, or ``None`` if unconfigured."""
    base = unsubscribe_base_url()
    if base is None:
        return None
    token = create_unsubscribe_token(account_id)
    url = f"{base}{UNSUBSCRIBE_PATH}?token={token}"
    if display_language == "ar":
        url += "&display_language=ar"
    return url


def unsubscribe_account_by_token(db: Any, token: str | None) -> bool:
    """Switches product emails off for the token's account. Idempotent and silent."""
    account_id = verify_unsubscribe_token(token)
    if account_id is None:
        return False
    return bool(db.set_product_email_consent(account_id, False))
