"""Separate owner credentials, TOTP checks, lockouts, and browser sessions."""

import base64
import hashlib
import hmac
import os
import re
import secrets
import struct
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
from typing import Any, Callable

import bcrypt

from service.auth import verify_password

SESSION_IDLE_SECONDS = 2 * 60 * 60
SESSION_ABSOLUTE_SECONDS = 12 * 60 * 60
TRUSTED_SESSION_IDLE_SECONDS = 7 * 24 * 60 * 60
TRUSTED_SESSION_ABSOLUTE_SECONDS = 30 * 24 * 60 * 60
TRUSTED_DEVICE_SECONDS = 30 * 24 * 60 * 60
MAX_DEVICE_LABEL_LENGTH = 80
LOGIN_CSRF_SECONDS = 10 * 60
IP_LOCKOUT_FAILURES = 5
IDENTITY_LOCKOUT_FAILURES = 20
LOCKOUT_WINDOW_SECONDS = 15 * 60
LOCKOUT_SECONDS = 15 * 60
TOTP_PERIOD_SECONDS = 30
TOTP_DIGITS = 6
MAX_TOKEN_LENGTH = 128
_ADMIN_SECRETS = ("ADMIN_USERNAME", "ADMIN_PASSWORD_HASH", "ADMIN_TOTP_SECRET")
_USERNAME = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_BCRYPT_HASH = re.compile(r"^\$2[aby]\$(?:0[4-9]|1[0-6])\$[./A-Za-z0-9]{53}$")
_BASE32_SECRET = re.compile(r"^[A-Z2-7]+={0,6}$", re.IGNORECASE)
_BROWSER_PATTERNS = (
    ("Edge", re.compile(r"\b(?:Edg|EdgA|EdgiOS|Edge)/", re.IGNORECASE)),
    ("Opera", re.compile(r"\b(?:OPR|Opera)/", re.IGNORECASE)),
    ("Samsung Internet", re.compile(r"\bSamsungBrowser/", re.IGNORECASE)),
    ("Firefox", re.compile(r"\b(?:Firefox|FxiOS)/", re.IGNORECASE)),
    ("Chrome", re.compile(r"\b(?:CriOS|Chrome|Chromium)/", re.IGNORECASE)),
    ("Safari", re.compile(r"\bSafari/", re.IGNORECASE)),
)
_PLATFORM_PATTERNS = (
    ("iPhone", re.compile(r"\biPhone\b", re.IGNORECASE)),
    ("iPad", re.compile(r"\biPad\b", re.IGNORECASE)),
    ("Android", re.compile(r"\bAndroid\b", re.IGNORECASE)),
    ("Windows", re.compile(r"\bWindows\b", re.IGNORECASE)),
    ("ChromeOS", re.compile(r"\bCrOS\b", re.IGNORECASE)),
    ("macOS", re.compile(r"\b(?:Macintosh|Mac OS X)\b", re.IGNORECASE)),
    ("Linux", re.compile(r"\bLinux\b", re.IGNORECASE)),
)


@dataclass(frozen=True)
class AdminConfig:
    username: str | None
    password_hash: str | None
    totp_secret: bytes | None

    @property
    def enabled(self) -> bool:
        return bool(self.username and self.password_hash and self.totp_secret)

    @property
    def secret_fingerprint(self) -> str:
        """SHA-256 fingerprint of the configured password hash and TOTP secret."""
        if not self.enabled or self.password_hash is None or self.totp_secret is None:
            return ""
        hasher = hashlib.sha256()
        hasher.update(b"mayos-admin-trust-v1:")
        hasher.update(self.password_hash.encode("utf-8"))
        hasher.update(b"\x00")
        hasher.update(self.totp_secret)
        return hasher.hexdigest()

    @classmethod
    def from_environment(cls) -> "AdminConfig":
        raw = [os.getenv(name, "") for name in _ADMIN_SECRETS]
        if not all(raw) or not _valid_username(raw[0]) or not _valid_password_hash(raw[1]):
            return cls(None, None, None)
        try:
            secret = decode_totp_secret(raw[2])
        except ValueError:
            return cls(None, None, None)
        return cls(raw[0], raw[1], secret)


@dataclass(frozen=True)
class AdminSessionTokens:
    session_token: str
    csrf_token: str
    max_age: int = SESSION_ABSOLUTE_SECONDS


@dataclass(frozen=True)
class AdminLoginAttempt:
    username: str
    password: str
    code: str
    client_ip: str


class AdminLoginResult(str, Enum):
    SUCCESS = "success"
    REJECTED = "rejected"
    LOCKED_OUT = "locked_out"
    LOCKOUT_STARTED = "lockout_started"


class TrustVerifyStatus(str, Enum):
    VALID = "valid"
    REJECTED = "rejected"
    LOCKED_OUT = "locked_out"
    LOCKOUT_STARTED = "lockout_started"


@dataclass
class AdminSession:
    csrf_token: str
    created_at: float
    last_activity: float
    trusted_device_id: str | None = None


@dataclass(frozen=True)
class AdminTrustedDevice:
    id: str
    label: str
    created_at: float
    last_used_at: float
    expires_at: float


@dataclass(frozen=True)
class TrustVerifyOutcome:
    status: TrustVerifyStatus
    device: AdminTrustedDevice | None = None


@dataclass
class _FailureState:
    failures: int
    window_started: float
    locked_until: float = 0.0


def partial_secret_configuration() -> bool:
    """True when some, but not all, owner secrets are present."""
    present = sum(bool(os.getenv(name, "").strip()) for name in _ADMIN_SECRETS)
    return 0 < present < len(_ADMIN_SECRETS)


def decode_totp_secret(value: str) -> bytes:
    """Decodes an unpadded or padded Base32 TOTP secret of at least 128 bits."""
    clean = value.strip()
    if not clean or not _BASE32_SECRET.fullmatch(clean):
        raise ValueError("TOTP secret must be Base32.")
    unpadded = clean.rstrip("=")
    secret = base64.b32decode(unpadded.upper() + "=" * (-len(unpadded) % 8))
    if len(secret) < 16:
        raise ValueError("TOTP secret must contain at least 128 bits.")
    return secret


def verify_totp_code(
    secret: bytes,
    code: str,
    timestamp: float,
    last_accepted_step: int | None = None,
) -> int | None:
    """Returns the matching fresh 30-second step, accepting one adjacent step."""
    if len(code) != TOTP_DIGITS or not code.isascii() or not code.isdigit():
        return None
    current_step = int(timestamp // TOTP_PERIOD_SECONDS)
    matches = [
        step
        for step in range(max(0, current_step - 1), current_step + 2)
        if _code_for_step(secret, step) == code and (last_accepted_step is None or step > last_accepted_step)
    ]
    return max(matches) if matches else None


def device_label_from_user_agent(user_agent: str | None) -> str:
    """Extracts a short browser-and-platform label (at most 80 characters)."""
    text = " ".join(str(user_agent or "").split())
    browser = next((name for name, pattern in _BROWSER_PATTERNS if pattern.search(text)), None)
    platform = next((name for name, pattern in _PLATFORM_PATTERNS if pattern.search(text)), None)
    if browser and platform:
        label = f"{browser} on {platform}"
    elif browser:
        label = browser
    elif platform:
        label = f"Browser on {platform}"
    else:
        label = "Unknown device"
    return label[:MAX_DEVICE_LABEL_LENGTH]


class AdminSecurity:
    """Owner auth state: catalog-backed sessions and trusted devices, in-memory short-lived guards."""

    def __init__(
        self,
        config: AdminConfig | None = None,
        clock: Callable[[], float] = time.time,
        db: Any = None,
        db_provider: Callable[[], Any] | None = None,
    ):
        self.config = config or AdminConfig.from_environment()
        self.clock = clock
        self._db = db
        self._db_provider = db_provider
        self._lock = threading.RLock()
        self._failures: dict[str, _FailureState] = {}
        self._login_csrf: dict[str, float] = {}
        self._last_accepted_totp_step: int | None = None
        self._login_alert_failed = False
        self._next_alert_sequence = 0
        self._latest_alert_sequence = 0

    def _get_db(self) -> Any:
        db = self._db if self._db is not None else (self._db_provider() if self._db_provider is not None else None)
        if db is not None:
            db.ensure_account_schema()
        return db

    @property
    def login_alert_failed(self) -> bool:
        with self._lock:
            return self._login_alert_failed

    def next_login_alert_sequence(self) -> int:
        with self._lock:
            self._next_alert_sequence += 1
            return self._next_alert_sequence

    def record_login_alert(self, sequence: int, failed: bool) -> None:
        with self._lock:
            if sequence >= self._latest_alert_sequence:
                self._latest_alert_sequence = sequence
                self._login_alert_failed = failed

    def issue_login_csrf(self) -> str:
        token = secrets.token_urlsafe(32)
        now = self.clock()
        digest = _token_digest(token)
        with self._lock:
            self._login_csrf = {key: expiry for key, expiry in self._login_csrf.items() if expiry > now}
            self._login_csrf[digest] = now + LOGIN_CSRF_SECONDS
        return token

    def consume_login_csrf(self, form_token: str, cookie_token: str) -> bool:
        if len(form_token) > MAX_TOKEN_LENGTH or len(cookie_token) > MAX_TOKEN_LENGTH:
            return False
        if not form_token or not cookie_token or not hmac.compare_digest(form_token, cookie_token):
            return False
        now = self.clock()
        with self._lock:
            expires_at = self._login_csrf.pop(_token_digest(cookie_token), None)
        return expires_at is not None and expires_at > now

    def verify_login(self, attempt: AdminLoginAttempt) -> AdminLoginResult:
        """Checks credentials outside the state lock, then atomically records the outcome."""
        if not self.config.enabled:
            return AdminLoginResult.REJECTED
        now = self.clock()
        ip_key = f"ip:{attempt.client_ip[:MAX_TOKEN_LENGTH]}"
        with self._lock:
            if self._is_locked(ip_key, now) or self._is_locked("identity", now):
                return AdminLoginResult.LOCKED_OUT
        matching_step = self._matching_totp_step(attempt, now)
        return self._complete_totp_attempt(ip_key, matching_step)

    def verify_step_up_totp(self, code: str, client_ip: str) -> AdminLoginResult:
        """Accepts one fresh TOTP step and counts failures toward owner lockout."""
        if not self.config.enabled:
            return AdminLoginResult.REJECTED
        now = self.clock()
        ip_key = f"ip:{client_ip[:MAX_TOKEN_LENGTH]}"
        with self._lock:
            if self._is_locked(ip_key, now) or self._is_locked("identity", now):
                return AdminLoginResult.LOCKED_OUT
            last_accepted_step = self._last_accepted_totp_step
        matching_step = verify_totp_code(
            self.config.totp_secret or b"", code, now, last_accepted_step
        )
        return self._complete_totp_attempt(ip_key, matching_step)

    def _complete_totp_attempt(self, ip_key: str, matching_step: int | None) -> AdminLoginResult:
        now = self.clock()
        with self._lock:
            if self._is_locked(ip_key, now) or self._is_locked("identity", now):
                return AdminLoginResult.LOCKED_OUT
            if matching_step is not None and (
                self._last_accepted_totp_step is None
                or matching_step > self._last_accepted_totp_step
            ):
                self._last_accepted_totp_step = matching_step
                self._failures.pop(ip_key, None)
                self._failures.pop("identity", None)
                return AdminLoginResult.SUCCESS
            ip_lock_started = self._record_failure(ip_key, now)
            identity_lock_started = self._record_failure("identity", now)
            if ip_lock_started or identity_lock_started:
                return AdminLoginResult.LOCKOUT_STARTED
            return AdminLoginResult.REJECTED

    def create_trusted_device(self, user_agent: str | None) -> tuple[AdminTrustedDevice, str]:
        """Stores a new 30-day trusted device and returns the device metadata and raw token."""
        if not self.config.enabled:
            raise RuntimeError("Admin authentication is not configured.")
        db = self._get_db()
        if db is None:
            raise RuntimeError("Admin session storage requires a catalog database.")
        device_id = uuid.uuid4().hex
        trust_token = secrets.token_urlsafe(32)
        label = device_label_from_user_agent(user_agent)
        now = self.clock()
        expires_at = now + TRUSTED_DEVICE_SECONDS
        now_iso = _to_iso(now)
        expires_iso = _to_iso(expires_at)
        fingerprint = self.config.secret_fingerprint
        with db.catalog_transaction():
            with db.catalog_locked() as conn:
                conn.execute(
                    "INSERT INTO admin_trusted_devices"
                    " (id, token_sha256, label, secret_fingerprint, created_at, last_used_at, expires_at, revoked_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, NULL)",
                    (device_id, _token_digest(trust_token), label, fingerprint, now_iso, now_iso, expires_iso),
                )
        return AdminTrustedDevice(device_id, label, now, now, expires_at), trust_token

    def verify_trusted_device(self, trust_token: str | None, client_ip: str) -> TrustVerifyOutcome:
        """Validates a trust cookie and counts failures toward the source-IP lockout."""
        if not self.config.enabled:
            return TrustVerifyOutcome(TrustVerifyStatus.REJECTED)
        now = self.clock()
        ip_key = f"ip:{client_ip[:MAX_TOKEN_LENGTH]}"
        with self._lock:
            if self._is_locked(ip_key, now) or self._is_locked("identity", now):
                return TrustVerifyOutcome(TrustVerifyStatus.LOCKED_OUT)
        db = self._get_db()
        device = self._match_and_touch_trusted_device(db, trust_token, now) if db is not None else None
        if device is not None:
            with self._lock:
                if self._is_locked(ip_key, now) or self._is_locked("identity", now):
                    return TrustVerifyOutcome(TrustVerifyStatus.LOCKED_OUT)
                self._failures.pop(ip_key, None)
            return TrustVerifyOutcome(TrustVerifyStatus.VALID, device)
        with self._lock:
            if self._is_locked(ip_key, now) or self._is_locked("identity", now):
                return TrustVerifyOutcome(TrustVerifyStatus.LOCKED_OUT)
            if self._record_failure(ip_key, now):
                return TrustVerifyOutcome(TrustVerifyStatus.LOCKOUT_STARTED)
            return TrustVerifyOutcome(TrustVerifyStatus.REJECTED)

    def list_trusted_devices(self) -> list[AdminTrustedDevice]:
        """Returns active trusted devices for the current secret configuration."""
        if not self.config.enabled:
            return []
        db = self._get_db()
        if db is None:
            return []
        now = self.clock()
        fingerprint = self.config.secret_fingerprint
        with db.catalog_locked() as conn:
            rows = conn.execute(
                "SELECT id, label, secret_fingerprint, created_at, last_used_at, expires_at"
                " FROM admin_trusted_devices"
                " WHERE revoked_at IS NULL AND expires_at > ?"
                " ORDER BY last_used_at DESC, created_at DESC",
                (_to_iso(now),),
            ).fetchall()
        devices = []
        for row in rows:
            device_id, label, stored_fp, created_at, last_used_at, expires_at = row
            if not hmac.compare_digest(stored_fp, fingerprint):
                continue
            expires_ts = _from_iso(expires_at)
            if now >= expires_ts:
                continue
            devices.append(
                AdminTrustedDevice(
                    device_id,
                    label,
                    _from_iso(created_at),
                    _from_iso(last_used_at),
                    expires_ts,
                )
            )
        return devices

    def trusted_device_id_for_token(self, trust_token: str | None) -> str | None:
        """Returns the active trusted device id matching a cookie without touching lockout or timestamps."""
        if not self.config.enabled or not trust_token or len(trust_token) > MAX_TOKEN_LENGTH:
            return None
        db = self._get_db()
        if db is None:
            return None
        now = self.clock()
        fingerprint = self.config.secret_fingerprint
        with db.catalog_locked() as conn:
            row = conn.execute(
                "SELECT id, secret_fingerprint, expires_at, revoked_at"
                " FROM admin_trusted_devices WHERE token_sha256 = ?",
                (_token_digest(trust_token),),
            ).fetchone()
        if row is None:
            return None
        device_id, stored_fp, expires_at, revoked_at = row
        if revoked_at is not None or now >= _from_iso(expires_at):
            return None
        if not hmac.compare_digest(stored_fp, fingerprint):
            return None
        return device_id

    def revoke_trusted_device(self, device_id: str) -> bool:
        """Revokes one trusted device and any sessions tied to it."""
        db = self._get_db()
        if db is None or not device_id:
            return False
        now_iso = _to_iso(self.clock())
        with db.catalog_transaction():
            with db.catalog_locked() as conn:
                cursor = conn.execute(
                    "UPDATE admin_trusted_devices SET revoked_at = ?"
                    " WHERE id = ? AND revoked_at IS NULL",
                    (now_iso, device_id),
                )
                conn.execute(
                    "UPDATE admin_sessions SET revoked_at = ?"
                    " WHERE trusted_device_id = ? AND revoked_at IS NULL",
                    (now_iso, device_id),
                )
                return cursor.rowcount > 0

    def revoke_trusted_device_by_token(self, trust_token: str | None) -> bool:
        """Revokes the trusted device identified by a raw trust cookie, if any."""
        if not trust_token or len(trust_token) > MAX_TOKEN_LENGTH:
            return False
        db = self._get_db()
        if db is None:
            return False
        with db.catalog_locked() as conn:
            row = conn.execute(
                "SELECT id FROM admin_trusted_devices WHERE token_sha256 = ?",
                (_token_digest(trust_token),),
            ).fetchone()
        if row is None:
            return False
        return self.revoke_trusted_device(row[0])

    def revoke_all_sessions_and_devices(self) -> None:
        """Revokes every active owner session and every active trusted device."""
        db = self._get_db()
        if db is None:
            return
        now_iso = _to_iso(self.clock())
        with db.catalog_transaction():
            with db.catalog_locked() as conn:
                conn.execute(
                    "UPDATE admin_sessions SET revoked_at = ? WHERE revoked_at IS NULL",
                    (now_iso,),
                )
                conn.execute(
                    "UPDATE admin_trusted_devices SET revoked_at = ? WHERE revoked_at IS NULL",
                    (now_iso,),
                )

    def create_session(self, *, trusted_device_id: str | None = None) -> AdminSessionTokens:
        if not self.config.enabled:
            raise RuntimeError("Admin authentication is not configured.")
        db = self._get_db()
        if db is None:
            raise RuntimeError("Admin session storage requires a catalog database.")
        session_token = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(32)
        now = self.clock()
        now_iso = _to_iso(now)
        fingerprint = self.config.secret_fingerprint
        max_age = SESSION_ABSOLUTE_SECONDS
        with db.catalog_transaction():
            with db.catalog_locked() as conn:
                self._prune_expired_and_revoked(conn, now)
                if trusted_device_id is not None:
                    row = conn.execute(
                        "SELECT secret_fingerprint, expires_at, revoked_at"
                        " FROM admin_trusted_devices WHERE id = ?",
                        (trusted_device_id,),
                    ).fetchone()
                    if row is None:
                        raise ValueError("Trusted device is not active.")
                    stored_fp, expires_at, revoked_at = row
                    expires_ts = _from_iso(expires_at)
                    if (
                        revoked_at is not None
                        or now >= expires_ts
                        or not hmac.compare_digest(stored_fp, fingerprint)
                    ):
                        raise ValueError("Trusted device is not active.")
                    remaining = max(1, int(expires_ts - now))
                    max_age = min(TRUSTED_SESSION_ABSOLUTE_SECONDS, remaining)
                conn.execute(
                    "INSERT INTO admin_sessions"
                    " (token_sha256, csrf_token, secret_fingerprint, created_at, last_activity_at,"
                    "  trusted_device_id, revoked_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, NULL)",
                    (_token_digest(session_token), csrf_token, fingerprint, now_iso, now_iso, trusted_device_id),
                )
        return AdminSessionTokens(session_token, csrf_token, max_age)

    def has_valid_session(self, session_token: str | None) -> bool:
        if not self.config.enabled or not session_token or len(session_token) > MAX_TOKEN_LENGTH:
            return False
        db = self._get_db()
        if db is None:
            return False
        return self._load_active_session(db, session_token, self.clock(), touch=False) is not None

    def get_session(self, session_token: str | None) -> AdminSession | None:
        if not self.config.enabled or not session_token or len(session_token) > MAX_TOKEN_LENGTH:
            return None
        db = self._get_db()
        if db is None:
            return None
        return self._load_active_session(db, session_token, self.clock(), touch=True)

    def validate_session_csrf(self, session_token: str | None, submitted_token: str) -> bool:
        if (
            not self.config.enabled
            or not session_token
            or len(session_token) > MAX_TOKEN_LENGTH
            or not submitted_token
            or len(submitted_token) > MAX_TOKEN_LENGTH
        ):
            return False
        db = self._get_db()
        if db is None:
            return False
        now = self.clock()
        session = self._load_active_session(db, session_token, now, touch=False)
        if session is None or not hmac.compare_digest(session.csrf_token, submitted_token):
            return False
        self._touch_session(db, _token_digest(session_token), now)
        return True

    def logout(self, session_token: str | None) -> None:
        if not session_token or len(session_token) > MAX_TOKEN_LENGTH:
            return
        db = self._get_db()
        if db is None:
            return
        now_iso = _to_iso(self.clock())
        with db.catalog_transaction():
            with db.catalog_locked() as conn:
                conn.execute(
                    "UPDATE admin_sessions SET revoked_at = ?"
                    " WHERE token_sha256 = ? AND revoked_at IS NULL",
                    (now_iso, _token_digest(session_token)),
                )

    def _match_and_touch_trusted_device(
        self, db: Any, trust_token: str | None, now: float
    ) -> AdminTrustedDevice | None:
        if not trust_token or len(trust_token) > MAX_TOKEN_LENGTH:
            return None
        digest = _token_digest(trust_token)
        fingerprint = self.config.secret_fingerprint
        now_iso = _to_iso(now)
        with db.catalog_transaction():
            with db.catalog_locked() as conn:
                row = conn.execute(
                    "SELECT id, label, secret_fingerprint, created_at, expires_at, revoked_at"
                    " FROM admin_trusted_devices WHERE token_sha256 = ?",
                    (digest,),
                ).fetchone()
                if row is None:
                    return None
                device_id, label, stored_fp, created_at, expires_at, revoked_at = row
                expires_ts = _from_iso(expires_at)
                if revoked_at is not None or now >= expires_ts:
                    return None
                if not hmac.compare_digest(stored_fp, fingerprint):
                    return None
                conn.execute(
                    "UPDATE admin_trusted_devices SET last_used_at = ? WHERE id = ?",
                    (now_iso, device_id),
                )
        return AdminTrustedDevice(device_id, label, _from_iso(created_at), now, expires_ts)

    def _load_active_session(
        self, db: Any, session_token: str, now: float, *, touch: bool
    ) -> AdminSession | None:
        digest = _token_digest(session_token)
        fingerprint = self.config.secret_fingerprint
        with db.catalog_locked() as conn:
            row = conn.execute(
                "SELECT s.csrf_token, s.secret_fingerprint, s.created_at, s.last_activity_at,"
                " s.trusted_device_id, s.revoked_at, d.secret_fingerprint, d.expires_at, d.revoked_at"
                " FROM admin_sessions s"
                " LEFT JOIN admin_trusted_devices d ON d.id = s.trusted_device_id"
                " WHERE s.token_sha256 = ?",
                (digest,),
            ).fetchone()
        if row is None:
            return None
        (
            csrf_token,
            session_fp,
            created_at_iso,
            last_activity_iso,
            trusted_device_id,
            session_revoked_at,
            device_fp,
            device_expires_iso,
            device_revoked_at,
        ) = row
        if session_revoked_at is not None or not hmac.compare_digest(session_fp, fingerprint):
            return None
        created_at = _from_iso(created_at_iso)
        last_activity = _from_iso(last_activity_iso)
        if trusted_device_id is not None:
            if (
                device_fp is None
                or device_expires_iso is None
                or device_revoked_at is not None
                or now >= _from_iso(device_expires_iso)
                or not hmac.compare_digest(device_fp, fingerprint)
            ):
                return None
            idle_limit = TRUSTED_SESSION_IDLE_SECONDS
            absolute_limit = TRUSTED_SESSION_ABSOLUTE_SECONDS
        else:
            idle_limit = SESSION_IDLE_SECONDS
            absolute_limit = SESSION_ABSOLUTE_SECONDS
        if now - last_activity >= idle_limit or now - created_at >= absolute_limit:
            return None
        if touch:
            self._touch_session(db, digest, now)
            last_activity = now
        return AdminSession(csrf_token, created_at, last_activity, trusted_device_id)

    @staticmethod
    def _touch_session(db: Any, digest: str, now: float) -> None:
        with db.catalog_transaction():
            with db.catalog_locked() as conn:
                conn.execute(
                    "UPDATE admin_sessions SET last_activity_at = ?"
                    " WHERE token_sha256 = ? AND revoked_at IS NULL",
                    (_to_iso(now), digest),
                )

    @staticmethod
    def _prune_expired_and_revoked(conn: Any, now: float) -> None:
        now_iso = _to_iso(now)
        normal_idle_cutoff = _to_iso(now - SESSION_IDLE_SECONDS)
        normal_abs_cutoff = _to_iso(now - SESSION_ABSOLUTE_SECONDS)
        trusted_idle_cutoff = _to_iso(now - TRUSTED_SESSION_IDLE_SECONDS)
        trusted_abs_cutoff = _to_iso(now - TRUSTED_SESSION_ABSOLUTE_SECONDS)
        conn.execute(
            "DELETE FROM admin_sessions WHERE revoked_at IS NOT NULL"
            " OR (trusted_device_id IS NULL AND (last_activity_at <= ? OR created_at <= ?))"
            " OR (trusted_device_id IS NOT NULL AND ("
            "     last_activity_at <= ? OR created_at <= ?"
            "     OR trusted_device_id IN ("
            "         SELECT id FROM admin_trusted_devices WHERE revoked_at IS NOT NULL OR expires_at <= ?"
            "     )"
            " ))",
            (normal_idle_cutoff, normal_abs_cutoff, trusted_idle_cutoff, trusted_abs_cutoff, now_iso),
        )
        conn.execute(
            "DELETE FROM admin_trusted_devices WHERE revoked_at IS NOT NULL OR expires_at <= ?",
            (now_iso,),
        )

    def _matching_totp_step(self, attempt: AdminLoginAttempt, now: float) -> int | None:
        configured_username = self.config.username or ""
        configured_hash = self.config.password_hash or ""
        identity_matches = len(attempt.username) <= 64 and hmac.compare_digest(attempt.username, configured_username)
        password_matches = self._password_matches(attempt.password, configured_hash)
        step = verify_totp_code(self.config.totp_secret or b"", attempt.code, now)
        return step if identity_matches and password_matches else None

    @staticmethod
    def _password_matches(password: str, password_hash: str) -> bool:
        if len(password) > 72 or len(password.encode("utf-8")) > 72:
            verify_password("", password_hash)
            return False
        return verify_password(password, password_hash)

    def _is_locked(self, key: str, now: float) -> bool:
        state = self._failures.get(key)
        if state is None:
            return False
        if state.locked_until > now:
            return True
        if state.locked_until and now >= state.locked_until:
            self._failures.pop(key, None)
            return False
        if now - state.window_started >= LOCKOUT_WINDOW_SECONDS:
            self._failures.pop(key, None)
            return False
        return False

    def _record_failure(self, key: str, now: float) -> bool:
        state = self._failures.get(key)
        if state is None or now - state.window_started >= LOCKOUT_WINDOW_SECONDS:
            state = _FailureState(0, now)
            self._failures[key] = state
        state.failures += 1
        threshold = IP_LOCKOUT_FAILURES if key.startswith("ip:") else IDENTITY_LOCKOUT_FAILURES
        if state.failures == threshold:
            state.locked_until = now + LOCKOUT_SECONDS
            return True
        return False


def _valid_username(value: str) -> bool:
    return bool(_USERNAME.fullmatch(value))


def _valid_password_hash(value: str) -> bool:
    if not _BCRYPT_HASH.fullmatch(value):
        return False
    try:
        bcrypt.checkpw(b"admin-config-validation", value.encode("ascii"))
    except (UnicodeEncodeError, ValueError):
        return False
    return True


def _code_for_step(secret: bytes, step: int) -> str:
    digest = hmac.new(secret, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{number % (10**TOTP_DIGITS):0{TOTP_DIGITS}d}"


def _token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _to_iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, UTC).isoformat(timespec="microseconds")


def _from_iso(value: str) -> float:
    return datetime.fromisoformat(value).timestamp()
