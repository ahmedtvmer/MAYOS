"""Catalog storage for device subscriptions and the durable push outbox.

A subscription is a browser Web Push endpoint (channel ``webpush``) or an
Android FCM registration token (channel ``fcm``, #749). Android schedules
workout reminders on the device, so they are never queued for FCM devices.
"""

import hashlib
import json
import uuid
from datetime import UTC, datetime


def ensure_schema(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS push_preferences (
            account_id TEXT PRIMARY KEY REFERENCES accounts(account_id) ON DELETE CASCADE,
            workout_reminders INTEGER NOT NULL DEFAULT 0,
            alerts INTEGER NOT NULL DEFAULT 1,
            coach_updates INTEGER NOT NULL DEFAULT 1,
            reminder_time TEXT NOT NULL DEFAULT '18:00',
            quiet_start TEXT NOT NULL DEFAULT '22:00',
            quiet_end TEXT NOT NULL DEFAULT '08:00',
            timezone TEXT NOT NULL DEFAULT 'UTC',
            water_interval_minutes INTEGER NOT NULL DEFAULT 0,
            supplement_reminders INTEGER NOT NULL DEFAULT 1,
            slip_alerts INTEGER NOT NULL DEFAULT 1,
            progress_updates INTEGER NOT NULL DEFAULT 1,
            voice TEXT NOT NULL DEFAULT 'gentle',
            voice_trial_started TEXT,
            voice_trial_asked TEXT,
            nudges_quiet INTEGER NOT NULL DEFAULT 0,
            nudges_quiet_seen INTEGER NOT NULL DEFAULT 0,
            voice_returned INTEGER NOT NULL DEFAULT 0,
            notification_language TEXT NOT NULL DEFAULT 'ar'
        );
        CREATE TABLE IF NOT EXISTS push_subscriptions (
            subscription_id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL REFERENCES accounts(account_id) ON DELETE CASCADE,
            device_id TEXT NOT NULL,
            endpoint TEXT NOT NULL UNIQUE,
            keys_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(account_id, device_id)
        );
        CREATE TABLE IF NOT EXISTS push_events (
            event_id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL REFERENCES accounts(account_id) ON DELETE CASCADE,
            dedupe_key TEXT NOT NULL,
            notification_type TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            template_id TEXT,
            created_at TEXT NOT NULL,
            UNIQUE(account_id, dedupe_key)
        );
        CREATE TABLE IF NOT EXISTS push_deliveries (
            event_id TEXT NOT NULL REFERENCES push_events(event_id) ON DELETE CASCADE,
            subscription_id TEXT NOT NULL REFERENCES push_subscriptions(subscription_id) ON DELETE CASCADE,
            state TEXT NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            next_attempt TEXT NOT NULL,
            lease_token TEXT,
            receipt_token_hash TEXT,
            receipt_expires_at TEXT,
            shown_at TEXT,
            tapped_at TEXT,
            PRIMARY KEY(event_id, subscription_id)
        );
        CREATE INDEX IF NOT EXISTS push_due ON push_deliveries(state, next_attempt);
        CREATE TRIGGER IF NOT EXISTS clear_deleted_account_push
        AFTER UPDATE OF status ON accounts WHEN NEW.status = 'deleted' BEGIN
            DELETE FROM push_deliveries WHERE event_id IN
                (SELECT event_id FROM push_events WHERE account_id=NEW.account_id);
            DELETE FROM push_events WHERE account_id=NEW.account_id;
            DELETE FROM push_subscriptions WHERE account_id=NEW.account_id;
            DELETE FROM push_preferences WHERE account_id=NEW.account_id;
        END;
    """)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(push_deliveries)")}
    for column, ddl in (
        ("lease_token", "TEXT"),
        # Delivery receipts (#1205): old rows stay NULL (unknown, not "not shown").
        ("receipt_token_hash", "TEXT"),
        ("receipt_expires_at", "TEXT"),
        ("shown_at", "TEXT"),
        ("tapped_at", "TEXT"),
    ):
        if column not in columns:
            conn.execute(f"ALTER TABLE push_deliveries ADD COLUMN {column} {ddl}")
    conn.execute("CREATE INDEX IF NOT EXISTS push_receipt_token ON push_deliveries(receipt_token_hash)")
    # Water and supplement reminders (#975); quiet hours are shown as Sleep hours.
    preference_columns = {row[1] for row in conn.execute("PRAGMA table_info(push_preferences)")}
    if "water_interval_minutes" not in preference_columns:
        conn.execute("ALTER TABLE push_preferences ADD COLUMN water_interval_minutes INTEGER NOT NULL DEFAULT 0")
    if "supplement_reminders" not in preference_columns:
        conn.execute("ALTER TABLE push_preferences ADD COLUMN supplement_reminders INTEGER NOT NULL DEFAULT 1")
    columns = {row[1] for row in conn.execute("PRAGMA table_info(push_subscriptions)")}
    if "channel" not in columns:
        conn.execute("ALTER TABLE push_subscriptions ADD COLUMN channel TEXT NOT NULL DEFAULT 'webpush'")
    if "reports_receipts" not in columns:
        # 1 when this Android app build reports shown and tapped (#1205).
        conn.execute("ALTER TABLE push_subscriptions ADD COLUMN reports_receipts INTEGER NOT NULL DEFAULT 0")
    columns = {row[1] for row in conn.execute("PRAGMA table_info(push_preferences)")}
    if "slip_alerts" not in columns:
        # Self-coach slip alerts (#741): the Home card and its push, on by default.
        conn.execute("ALTER TABLE push_preferences ADD COLUMN slip_alerts INTEGER NOT NULL DEFAULT 1")
    if "progress_updates" not in columns:
        # Checkpoint reviews, ranks, program ending and new Nutrition targets.
        conn.execute("ALTER TABLE push_preferences ADD COLUMN progress_updates INTEGER NOT NULL DEFAULT 1")
    # Kind push (#983): coach voice with the Strict trial, and quieter nudges.
    for column, ddl in (("voice", "TEXT NOT NULL DEFAULT 'gentle'"), ("voice_trial_started", "TEXT"),
                        ("voice_trial_asked", "TEXT"), ("nudges_quiet", "INTEGER NOT NULL DEFAULT 0"),
                        ("nudges_quiet_seen", "INTEGER NOT NULL DEFAULT 0"),
                        ("voice_returned", "INTEGER NOT NULL DEFAULT 0"),
                        # Notifications speak Egyptian Arabic unless the account
                        # picks English (#1052); existing rows get 'ar'.
                        ("notification_language", "TEXT NOT NULL DEFAULT 'ar'")):
        if column not in columns:
            conn.execute(f"ALTER TABLE push_preferences ADD COLUMN {column} {ddl}")


WEBPUSH = "webpush"
FCM = "fcm"
# Android schedules these on the device (#840, #975), so FCM never delivers
# them: a second copy from the server would arrive twice.
DEVICE_SCHEDULED_TYPES = ("workout_reminders", "water_reminders", "supplement_reminders")
# The Player's own "Send me a test notification" (#1205).
TEST_TYPE = "test"


DEFAULTS = dict(workout_reminders=False, alerts=True, coach_updates=True,
                reminder_time="18:00", quiet_start="22:00", quiet_end="08:00", timezone="UTC",
                water_interval_minutes=0, supplement_reminders=True,
                slip_alerts=True, progress_updates=True,
                voice="gentle", voice_trial_started=None, voice_trial_asked=None,
                nudges_quiet=False, nudges_quiet_seen=False, voice_returned=False,
                notification_language="ar")
NOTIFICATION_LANGUAGES = ("ar", "en")


def notification_language(prefs):
    """The language every push and phone reminder uses (#1052), never the app's."""
    language = prefs.get("notification_language")
    return language if language in NOTIFICATION_LANGUAGES else "ar"
BOOLEAN_PREFERENCES = ("workout_reminders", "alerts", "coach_updates", "supplement_reminders",
                       "slip_alerts", "progress_updates", "nudges_quiet", "nudges_quiet_seen",
                       "voice_returned")


def preferences(db, account_id):
    with db.catalog_locked() as conn:
        columns = ", ".join(DEFAULTS)
        row = conn.execute(f"SELECT {columns} FROM push_preferences WHERE account_id=?", (account_id,)).fetchone()
    if row is None:
        return dict(DEFAULTS)
    result = {key: row[index] for index, key in enumerate(DEFAULTS)}
    for key in BOOLEAN_PREFERENCES:
        result[key] = bool(result[key])
    return result


def save_preferences(db, account_id, values):
    with db.catalog_transaction(immediate=True):
        conn = db.catalog_conn
        columns = ", ".join(DEFAULTS)
        updates = ", ".join(f"{key}=excluded.{key}" for key in DEFAULTS)
        placeholders = ", ".join("?" for _ in range(len(DEFAULTS) + 1))
        conn.execute(f"INSERT INTO push_preferences (account_id, {columns}) VALUES ({placeholders}) "
                     f"ON CONFLICT(account_id) DO UPDATE SET {updates}",
                     (account_id, *(values.get(key, DEFAULTS[key]) for key in DEFAULTS)))
    return preferences(db, account_id)


def update_preferences(db, account_id, **changes):
    """Changes some stored preferences and keeps the rest (#983)."""
    with db.catalog_transaction(immediate=True):
        conn = db.catalog_conn
        columns = ", ".join(DEFAULTS)
        row = conn.execute(f"SELECT {columns} FROM push_preferences WHERE account_id=?",
                           (account_id,)).fetchone()
        values = dict(DEFAULTS) if row is None else {key: row[index] for index, key in enumerate(DEFAULTS)}
        values.update(changes)
        updates = ", ".join(f"{key}=excluded.{key}" for key in DEFAULTS)
        placeholders = ", ".join("?" for _ in range(len(DEFAULTS) + 1))
        conn.execute(f"INSERT INTO push_preferences (account_id, {columns}) VALUES ({placeholders}) "
                     f"ON CONFLICT(account_id) DO UPDATE SET {updates}",
                     (account_id, *(values[key] for key in DEFAULTS)))
    return preferences(db, account_id)


def counted_events(conn, account_id, since):
    """Nudges and good news since ``since`` (ISO), oldest first, for the kind-push rules."""
    return [{"template_id": row[0], "created_at": row[1], "dedupe_key": row[2]} for row in conn.execute(
        "SELECT template_id, created_at, dedupe_key FROM push_events "
        "WHERE account_id=? AND template_id IS NOT NULL AND created_at>=? ORDER BY created_at, rowid",
        (account_id, since))]


def subscribe(db, account_id, device_id, endpoint, keys, now, channel=WEBPUSH, reports_receipts=False):
    with db.catalog_transaction(immediate=True):
        conn = db.catalog_conn
        # An endpoint belongs to the account currently signed in on that browser.
        conn.execute("DELETE FROM push_subscriptions WHERE endpoint=? AND (account_id!=? OR device_id!=?)",
                     (endpoint, account_id, device_id))
        existing = conn.execute("SELECT subscription_id FROM push_subscriptions WHERE account_id=? AND device_id=?",
                                (account_id, device_id)).fetchone()
        if existing is None and conn.execute("SELECT COUNT(*) FROM push_subscriptions WHERE account_id=?",
                                             (account_id,)).fetchone()[0] >= 20:
            raise ValueError("Too many push devices. Remove an old device first.")
        conn.execute("INSERT INTO push_subscriptions "
                     "(subscription_id, account_id, device_id, endpoint, keys_json, created_at, updated_at, channel, "
                     "reports_receipts) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                     "ON CONFLICT(account_id, device_id) DO UPDATE SET endpoint=excluded.endpoint, "
                     "keys_json=excluded.keys_json, updated_at=excluded.updated_at, channel=excluded.channel, "
                     "reports_receipts=excluded.reports_receipts",
                     (uuid.uuid4().hex, account_id, device_id, endpoint, json.dumps(keys), now, now, channel,
                      int(reports_receipts)))


def unsubscribe(db, account_id, device_id):
    with db.catalog_transaction(immediate=True):
        conn = db.catalog_conn
        conn.execute("DELETE FROM push_subscriptions WHERE account_id=? AND device_id=?", (account_id, device_id))


def enqueue(conn, account_id, key, notification_type, payload, now=None, template_id=None):
    """Enqueue inside the caller's transaction; replay never adds new deliveries."""
    now = now or datetime.now(UTC).isoformat()
    event_id = uuid.uuid4().hex
    payload = {**payload, "tag": event_id}
    cursor = conn.execute("INSERT OR IGNORE INTO push_events VALUES (?, ?, ?, ?, ?, ?, ?)",
                          (event_id, account_id, key, notification_type,
                           json.dumps(payload, ensure_ascii=False), template_id, now))
    if cursor.rowcount != 1:
        return False
    device_scheduled = notification_type in DEVICE_SCHEDULED_TYPES
    conn.execute("INSERT INTO push_deliveries (event_id, subscription_id, next_attempt) "
                 "SELECT ?, subscription_id, ? FROM push_subscriptions WHERE account_id=? "
                 "AND (? = 0 OR channel != ?)",
                 (event_id, now, account_id, int(device_scheduled), FCM))
    return True


def subscription_channel(db, account_id, device_id):
    """The channel of this account's device, or None when it can't get pushes."""
    with db.catalog_locked() as conn:
        row = conn.execute("SELECT channel FROM push_subscriptions WHERE account_id=? AND device_id=?",
                           (account_id, device_id)).fetchone()
    return row[0] if row else None


def enqueue_test(db, account_id, device_id, payload, now):
    """Queue a test notification for one device only (#1205); None without that device.

    It has no template id, so the nudge limits never count it.
    """
    event_id = uuid.uuid4().hex
    payload = {**payload, "tag": event_id}
    with db.catalog_transaction(immediate=True):
        conn = db.catalog_conn
        row = conn.execute("SELECT subscription_id FROM push_subscriptions WHERE account_id=? AND device_id=?",
                           (account_id, device_id)).fetchone()
        if row is None:
            return None
        conn.execute("INSERT INTO push_events VALUES (?, ?, ?, ?, ?, ?, ?)",
                     (event_id, account_id, f"test:{event_id}", TEST_TYPE,
                      json.dumps(payload, ensure_ascii=False), None, now))
        conn.execute("INSERT INTO push_deliveries (event_id, subscription_id, next_attempt) VALUES (?, ?, ?)",
                     (event_id, row[0], now))
    return event_id


def test_delivery(db, account_id, event_id):
    """This account's test notification, or None; ``state`` is None once its device is gone."""
    with db.catalog_locked() as conn:
        row = conn.execute(
            "SELECT d.state, d.attempts, d.lease_token, d.receipt_token_hash, d.shown_at, d.tapped_at "
            "FROM push_events e LEFT JOIN push_deliveries d USING(event_id) "
            "WHERE e.event_id=? AND e.account_id=? AND e.notification_type=?",
            (event_id, account_id, TEST_TYPE)).fetchone()
    if row is None:
        return None
    keys = ("state", "attempts", "lease_token", "receipt_token_hash", "shown_at", "tapped_at")
    return dict(zip(keys, row))


RECEIPT_KINDS = ("shown", "tapped")


def hash_receipt_token(token):
    """One-way SHA-256 hash of a one-delivery receipt token (#1205)."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def record_receipt(db, token, kind, now=None):
    """Record the first shown/tapped time for one delivery (#1205).

    Wrong, expired and repeated tokens change nothing. A tap also counts as shown.
    """
    if not isinstance(token, str) or not token or kind not in RECEIPT_KINDS:
        return False
    now = now or datetime.now(UTC)
    token_hash = hash_receipt_token(token)
    with db.catalog_transaction(immediate=True):
        conn = db.catalog_conn
        row = conn.execute(
            "SELECT event_id, subscription_id, receipt_expires_at, shown_at, tapped_at "
            "FROM push_deliveries WHERE receipt_token_hash=?",
            (token_hash,),
        ).fetchone()
        if row is None:
            return False
        event_id, subscription_id, expires_at, shown_at, tapped_at = row
        if expires_at is not None:
            expiry = datetime.fromisoformat(expires_at)
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=UTC)
            if now > expiry:
                return False
        now_iso = now.isoformat()
        if kind == "shown":
            if shown_at is not None:
                return False
            conn.execute(
                "UPDATE push_deliveries SET shown_at=? "
                "WHERE event_id=? AND subscription_id=? AND shown_at IS NULL",
                (now_iso, event_id, subscription_id),
            )
            return True
        if shown_at is not None and tapped_at is not None:
            return False
        conn.execute(
            "UPDATE push_deliveries SET shown_at=COALESCE(shown_at, ?), tapped_at=COALESCE(tapped_at, ?) "
            "WHERE event_id=? AND subscription_id=?",
            (now_iso, now_iso, event_id, subscription_id),
        )
        return True
