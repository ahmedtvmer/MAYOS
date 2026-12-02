"""Sign in with Apple (#919, App Review guideline 4.8).

The iOS app sends Apple's identity token, the raw nonce it hashed into the
request, and on the first sign-in only the name Apple shared. The server
verifies the token against Apple's published keys and resolves it through the
same Linked sign-in path as Google (``service.google_sign_in``, provider
``apple``), so signup tickets, the username picker and self-heal are shared.

Configuration (server ``.env``):

* ``APPLE_BUNDLE_ID``: the token audience, ``com.mayos.mayosMobile``. Unset
  means Sign in with Apple answers 503 and nothing else changes.
* ``APPLE_TEAM_ID``, ``APPLE_KEY_ID``, ``APPLE_PRIVATE_KEY_FILE``: the Sign in
  with Apple key, used only to revoke the Apple token when an account is
  deleted (App Review guideline 5.1.1(v)). Unset means revocation is skipped
  and logged; deletion itself never waits on Apple.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import time
from typing import Any

import httpx
import jwt

from service.google_sign_in import GoogleIdentity

logger = logging.getLogger(__name__)

PROVIDER = "apple"
ISSUER = "https://appleid.apple.com"
KEYS_URL = "https://appleid.apple.com/auth/keys"
TOKEN_URL = "https://appleid.apple.com/auth/token"
REVOKE_URL = "https://appleid.apple.com/auth/revoke"
CLOCK_SKEW_SECONDS = 60

_jwks_client: jwt.PyJWKClient | None = None


class AppleIdentityError(Exception):
    """Any rejected Apple identity token; callers show one generic failure."""


def bundle_id() -> str:
    return os.getenv("APPLE_BUNDLE_ID", "").strip()


def configured() -> bool:
    return bool(bundle_id())


def _keys() -> jwt.PyJWKClient:
    global _jwks_client
    if _jwks_client is None:
        _jwks_client = jwt.PyJWKClient(KEYS_URL, cache_keys=True, lifespan=3600)
    return _jwks_client


def _signing_key(token: str) -> Any:
    try:
        return _keys().get_signing_key_from_jwt(token).key
    except (jwt.PyJWTError, OSError) as error:
        raise AppleIdentityError("Apple keys unavailable or key not found.") from error


def nonce_digest(raw_nonce: str) -> str:
    """Apple puts the SHA-256 of the app's raw nonce in the token."""
    return hashlib.sha256(raw_nonce.encode("utf-8")).hexdigest()


def verify(raw_token: str, raw_nonce: str, given_name: str | None = None,
           signing_key: Any | None = None) -> GoogleIdentity:
    """Verifies an Apple identity token and returns the claims MAYOS needs.

    Checks the signature (Apple's JWKS), issuer, audience (the bundle id),
    expiry and the nonce. ``given_name`` comes from the app: Apple shares the
    name only on the first authorization and never inside the token.
    """
    audience = bundle_id()
    if not audience:
        raise AppleIdentityError("Sign in with Apple is not configured.")
    if not isinstance(raw_token, str) or not raw_token or not isinstance(raw_nonce, str) or not raw_nonce:
        raise AppleIdentityError("Missing Apple token or nonce.")
    key = signing_key if signing_key is not None else _signing_key(raw_token)
    try:
        claims = jwt.decode(
            raw_token,
            key,
            algorithms=["RS256"],
            audience=audience,
            issuer=ISSUER,
            leeway=CLOCK_SKEW_SECONDS,
            options={"require": ["exp", "iat", "sub", "aud", "iss"]},
        )
    except jwt.PyJWTError as error:
        raise AppleIdentityError("Apple identity token rejected.") from error
    nonce = claims.get("nonce")
    if not isinstance(nonce, str) or not hmac.compare_digest(nonce, nonce_digest(raw_nonce)):
        raise AppleIdentityError("Apple identity token nonce does not match.")
    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject:
        raise AppleIdentityError("Apple identity token has no subject.")
    email = claims.get("email")
    verified = claims.get("email_verified") in (True, "true")
    return GoogleIdentity(
        sub=subject,
        iat=int(claims["iat"]),
        given_name=(given_name or "").strip()[:40] or None,
        email=email if isinstance(email, str) and email else None,
        email_verified=verified,
    )


def _client_secret() -> str | None:
    team, key_id, key_file = (os.getenv(name, "").strip() for name in
                              ("APPLE_TEAM_ID", "APPLE_KEY_ID", "APPLE_PRIVATE_KEY_FILE"))
    if not (team and key_id and key_file and bundle_id()):
        return None
    try:
        with open(key_file, encoding="utf-8") as handle:
            private_key = handle.read()
    except OSError:
        return None
    now = int(time.time())
    return jwt.encode(
        {"iss": team, "iat": now, "exp": now + 300, "aud": ISSUER, "sub": bundle_id()},
        private_key, algorithm="ES256", headers={"kid": key_id},
    )


def revoke(authorization_code: str | None, client: Any | None = None) -> bool:
    """Revokes the lifter's Apple authorization when their account is deleted.

    The app passes a fresh authorization code from the deletion re-check; the
    server exchanges it for a refresh token and revokes that. Best effort: any
    failure is logged without the code and never blocks deletion.
    """
    secret = _client_secret()
    if not authorization_code or secret is None:
        logger.warning("Apple token revocation skipped (%s)",
                       "no code" if not authorization_code else "not configured")
        return False
    http = client or httpx
    base = {"client_id": bundle_id(), "client_secret": secret}
    try:
        exchanged = http.post(TOKEN_URL, data={**base, "code": authorization_code,
                                               "grant_type": "authorization_code"}, timeout=10)
        token = exchanged.json().get("refresh_token") if exchanged.status_code == 200 else None
        if not token:
            logger.warning("Apple token exchange failed (HTTP %s)", exchanged.status_code)
            return False
        revoked = http.post(REVOKE_URL, data={**base, "token": token, "token_type_hint": "refresh_token"},
                            timeout=10)
        return revoked.status_code == 200
    except (httpx.HTTPError, ValueError):
        logger.warning("Apple token revocation failed", exc_info=False)
        return False


__all__ = ["AppleIdentityError", "PROVIDER", "configured", "nonce_digest", "revoke", "verify"]
