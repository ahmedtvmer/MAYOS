# database/migration_manager.py
import json
import sqlite3
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from core.injuries import body_area_in_text, is_none_answer
from core.legacy_muscle_labels import replace_legacy_back_muscle
from agent.prompts import DEFAULT_ASSISTANT_STYLE
from agent.program_weeks import default_week_name
from utils.logger import MayosLogger
from utils.equipment_access import (
    EQUIPMENT_ACCESS_VALUES,
    map_equipment_access,
)

logger = MayosLogger().get_logger(__name__)

# Current target schema version for all user ledgers
CURRENT_LEDGER_SCHEMA_VERSION: int = 93

MEAL_SETUP_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS meal_setup ("
    " id INTEGER PRIMARY KEY CHECK(id=1),"
    " meal_count INTEGER NOT NULL CHECK(meal_count IN (3,4,5)),"
    " training_time TEXT NOT NULL CHECK(training_time IN ('morning','afternoon','evening')),"
    " restrictions_json TEXT NOT NULL)",
)
CHAT_HISTORY_FTS_DDL: tuple[str, ...] = (
    "CREATE VIRTUAL TABLE IF NOT EXISTS chat_history_fts USING fts5("
    "message_id UNINDEXED, search_text, tokenize='unicode61 remove_diacritics 2')",
)
#: Full current shape of ``chat_history`` (issue #748). Migrations that touch
#: the table must not assume it exists: ledgers provisioned before chat search
#: create it lazily with the baseline schema.
CHAT_HISTORY_DDL: str = (
    "CREATE TABLE IF NOT EXISTS chat_history ("
    " id TEXT PRIMARY KEY,"
    " role TEXT CHECK(role IN ('user', 'assistant', 'system')) NOT NULL,"
    " content TEXT NOT NULL,"
    " created_at TEXT NOT NULL,"
    " reply_language TEXT,"
    " assistant_route TEXT,"
    " assistant_model TEXT,"
    " assistant_prompt_version TEXT,"
    # Photos are never stored (#901); only how many a user message carried.
    " photo_count INTEGER NOT NULL DEFAULT 0,"
    # Code-attached reply actions (#1013); NULL on pre-v73 rows, JSON array on new assistant rows.
    " actions_json TEXT)"
)
CHAT_HISTORY_LEDGER_DDL: tuple[str, ...] = (
    CHAT_HISTORY_DDL,
    "CREATE INDEX IF NOT EXISTS idx_chat_created ON chat_history(created_at)",
)

PERSONAL_FOODS_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS personal_foods ("
    " id TEXT PRIMARY KEY CHECK(id LIKE 'personal:%'), name TEXT NOT NULL,"
    " nutrients_json TEXT NOT NULL, portion_label TEXT,"
    " portion_grams REAL CHECK(portion_grams > 0 AND portion_grams <= 10000),"
    " created_at TEXT NOT NULL,"
    " CHECK((portion_label IS NULL) = (portion_grams IS NULL))"
    ")",
)

FOOD_LOG_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS food_log_entries ("
    " id TEXT PRIMARY KEY, entry_date TEXT NOT NULL, logged_time TEXT NOT NULL,"
    " meal_label TEXT NOT NULL CHECK(meal_label IN ('breakfast','lunch','dinner','snack')),"
    " kind TEXT NOT NULL CHECK(kind IN ('library_food','personal_food','quick_add')), food_id TEXT,"
    " name TEXT NOT NULL, arabic_name TEXT, grams REAL CHECK(grams > 0),"
    " unit TEXT CHECK(unit IN ('grams','portion')),"
    " quantity REAL CHECK(quantity > 0), portion_label TEXT,"
    " portion_grams REAL, nutrients_per_100g_json TEXT,"
    " nutrients_json TEXT NOT NULL, created_at TEXT NOT NULL,"
    " CHECK(kind='quick_add' OR (food_id IS NOT NULL AND grams IS NOT NULL "
    "AND unit IS NOT NULL AND quantity IS NOT NULL AND nutrients_per_100g_json IS NOT NULL))"
    ")",
    "CREATE INDEX IF NOT EXISTS idx_food_log_day ON food_log_entries(entry_date, logged_time, id)",
)

VOLUME_REVIEWS_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS volume_reviews ("
    " id TEXT PRIMARY KEY, program_version INTEGER NOT NULL, review_date TEXT NOT NULL,"
    " next_eligible_date TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',"
    " payload_json TEXT NOT NULL, created_at TEXT NOT NULL, decided_at TEXT,"
    " UNIQUE(program_version, review_date),"
    " CHECK(status IN ('pending', 'accepted', 'dismissed', 'deferred', 'informational'))"
    ")",
    "CREATE INDEX IF NOT EXISTS idx_volume_reviews_pending"
    " ON volume_reviews(status, review_date)",
)

PROGRAM_DESIGN_OFFER_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS program_design_offer ("
    " id INTEGER PRIMARY KEY CHECK (id = 1),"
    " decision TEXT CHECK (decision IN ('accepted', 'dismissed'))"
    ", reason TEXT, offered_design_version INTEGER"
    ")",
)

PROGRAM_EXERCISE_LOAD_COLUMN = "load_json TEXT"
PROGRAM_EXERCISE_SET_GROUPS_COLUMN = "set_groups_json TEXT"

DELETED_INJURY_SOURCE_EVENTS_DDL = (
    "CREATE TABLE IF NOT EXISTS deleted_injury_source_events ("
    " source_event_key TEXT PRIMARY KEY, description TEXT NOT NULL, deleted_at TEXT NOT NULL"
    ")"
)

ASSISTANT_PREFERENCES_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS assistant_preferences ("
    " id TEXT PRIMARY KEY,"
    " text TEXT NOT NULL CHECK (length(text) BETWEEN 1 AND 200),"
    " created_at TEXT NOT NULL,"
    " updated_at TEXT NOT NULL"
    ")",
    "CREATE INDEX IF NOT EXISTS idx_assistant_preferences_created"
    " ON assistant_preferences(created_at, id)",
    "CREATE TABLE IF NOT EXISTS assistant_preference_pending ("
    " id TEXT PRIMARY KEY CHECK (id = 'forget'),"
    " preference_id TEXT NOT NULL,"
    " created_at TEXT NOT NULL"
    ")",
)

# Supplements the Player takes and the doses ticked each day (#975). MAYOS
# records them; it never suggests a dose. Archived rows keep old ticks readable.
SUPPLEMENTS_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS supplements ("
    " id TEXT PRIMARY KEY,"
    " name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 60),"
    " amount REAL NOT NULL CHECK (amount > 0),"
    " unit TEXT NOT NULL CHECK (unit IN ('capsule', 'tablet', 'g', 'scoop', 'ml')),"
    " times_json TEXT NOT NULL DEFAULT '[]',"
    " cue TEXT CHECK (cue IS NULL OR cue IN ('after_training', 'with_meal')),"
    " days TEXT NOT NULL DEFAULT 'every_day' CHECK (days IN ('every_day', 'training_days')),"
    " remind INTEGER NOT NULL DEFAULT 1 CHECK (remind IN (0, 1)),"
    " food_json TEXT,"
    " created_at TEXT NOT NULL,"
    " archived_at TEXT"
    ")",
    "CREATE TABLE IF NOT EXISTS supplement_doses ("
    " supplement_id TEXT NOT NULL REFERENCES supplements(id),"
    " entry_date TEXT NOT NULL,"
    " dose INTEGER NOT NULL CHECK (dose >= 0),"
    " taken_at TEXT NOT NULL,"
    " food_entry_id TEXT,"
    " PRIMARY KEY (supplement_id, entry_date, dose)"
    ")",
)

# Body composition tests (InBody and similar) the Player confirmed, from a chat
# photo or typed in (#901). Every value but the date and weight is optional,
# because sheets differ in what they print.
BODY_COMPOSITION_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS body_composition_tests ("
    " id TEXT PRIMARY KEY,"
    " test_date TEXT NOT NULL,"
    " weight_kg REAL NOT NULL CHECK (weight_kg > 0 AND weight_kg <= 400),"
    " skeletal_muscle_kg REAL CHECK (skeletal_muscle_kg IS NULL OR (skeletal_muscle_kg > 0 AND skeletal_muscle_kg <= 200)),"
    " body_fat_kg REAL CHECK (body_fat_kg IS NULL OR (body_fat_kg >= 0 AND body_fat_kg <= 300)),"
    " body_fat_pct REAL CHECK (body_fat_pct IS NULL OR (body_fat_pct >= 1 AND body_fat_pct <= 75)),"
    " fat_free_mass_kg REAL CHECK (fat_free_mass_kg IS NULL OR (fat_free_mass_kg > 0 AND fat_free_mass_kg <= 300)),"
    " bmr_kcal INTEGER CHECK (bmr_kcal IS NULL OR (bmr_kcal >= 500 AND bmr_kcal <= 6000)),"
    " visceral_fat_level REAL CHECK (visceral_fat_level IS NULL OR (visceral_fat_level >= 1 AND visceral_fat_level <= 60)),"
    " created_at TEXT NOT NULL"
    ")",
    "CREATE INDEX IF NOT EXISTS idx_body_composition_tests_date"
    " ON body_composition_tests(test_date, created_at)",
)

# Lasting facts the Player confirmed in chat; shown in the Player card (#899).
PLAYER_FACTS_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS player_facts ("
    " id TEXT PRIMARY KEY,"
    " text TEXT NOT NULL CHECK (length(text) BETWEEN 1 AND 200),"
    " created_at TEXT NOT NULL,"
    " updated_at TEXT NOT NULL"
    ")",
    "CREATE INDEX IF NOT EXISTS idx_player_facts_created ON player_facts(created_at, id)",
    "CREATE TABLE IF NOT EXISTS player_fact_pending ("
    " id INTEGER PRIMARY KEY CHECK (id = 1),"
    " offer_id TEXT NOT NULL,"
    " text TEXT NOT NULL CHECK (length(text) BETWEEN 1 AND 200),"
    " shown INTEGER NOT NULL DEFAULT 0 CHECK (shown IN (0, 1)),"
    " created_at TEXT NOT NULL"
    ")",
    # How the Player talks (fixed choices only), learned from chat or set in Settings.
    "CREATE TABLE IF NOT EXISTS player_tone ("
    " id INTEGER PRIMARY KEY CHECK (id = 1),"
    " dialect TEXT CHECK (dialect IN ('egyptian', 'msa', 'franco', 'english')),"
    " register TEXT CHECK (register IN ('street', 'friendly', 'formal')),"
    " dialect_candidate TEXT, dialect_count INTEGER NOT NULL DEFAULT 0,"
    " register_candidate TEXT, register_count INTEGER NOT NULL DEFAULT 0,"
    " quiet_count INTEGER NOT NULL DEFAULT 0,"
    " updated_at TEXT NOT NULL"
    ")",
)

ASSISTANT_GOAL_WEAK_POINT_PENDING_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS assistant_goal_weak_point_pending ("
    " id INTEGER PRIMARY KEY CHECK (id = 1),"
    " muscles_json TEXT NOT NULL, offer_id TEXT NOT NULL, kind TEXT NOT NULL, "
    "offer_text TEXT NOT NULL, created_at TEXT NOT NULL"
    ")",
)

PROGRAM_DRAFTS_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS program_drafts ("
    " assignment_id TEXT PRIMARY KEY,"
    " draft_json TEXT NOT NULL,"
    " source_template_id TEXT,"
    " created_at TEXT NOT NULL,"
    " updated_at TEXT NOT NULL"
    ")",
)

PROGRAM_WEEKS_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS program_weeks ("
    " id TEXT PRIMARY KEY,"
    " program_id TEXT NOT NULL,"
    " week_name TEXT NOT NULL,"
    " week_order INTEGER NOT NULL,"
    " UNIQUE(program_id, week_order),"
    " FOREIGN KEY(program_id) REFERENCES training_programs(id) ON DELETE CASCADE"
    ")",
    "CREATE INDEX IF NOT EXISTS idx_program_weeks_program"
    " ON program_weeks(program_id, week_order)",
)

PROGRAM_VERSION_POSITIONS_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS program_version_positions ("
    " program_id TEXT PRIMARY KEY,"
    " start_week_order INTEGER NOT NULL DEFAULT 1,"
    " start_day_order INTEGER NOT NULL DEFAULT 1,"
    " FOREIGN KEY(program_id) REFERENCES training_programs(id) ON DELETE CASCADE"
    ")",
)

WEIGHT_HISTORY_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS weight_history ("
    " entry_date TEXT PRIMARY KEY,"
    " weight_kg REAL NOT NULL"
    ")",
)

_EQUIPMENT_ACCESS_NOT_IN = "NEW.equipment_access NOT IN (" + ", ".join(
    "'" + value.replace("'", "''") + "'" for value in EQUIPMENT_ACCESS_VALUES
) + ")"

EQUIPMENT_ACCESS_DDL: tuple[str, ...] = (
    "CREATE TRIGGER IF NOT EXISTS user_profile_equipment_access_insert"
    " BEFORE INSERT ON user_profile"
    f" WHEN {_EQUIPMENT_ACCESS_NOT_IN}"
    " BEGIN SELECT RAISE(ABORT, 'Invalid Equipment access'); END",
    "CREATE TRIGGER IF NOT EXISTS user_profile_equipment_access_update"
    " BEFORE UPDATE OF equipment_access ON user_profile"
    f" WHEN {_EQUIPMENT_ACCESS_NOT_IN}"
    " BEGIN SELECT RAISE(ABORT, 'Invalid Equipment access'); END",
)

#: Performed-date correction DDL (ADR 035). Kept in one place so the
#: fresh-create path (``DatabaseManager.create_ledger_schema``) and the v10->v11
#: migration cannot drift apart.
PERFORMED_DATE_CORRECTIONS_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS performed_date_corrections ("
    " id TEXT PRIMARY KEY,"
    " session_id TEXT NOT NULL,"
    " previous_date TEXT NOT NULL,"
    " corrected_date TEXT NOT NULL,"
    " corrected_at TEXT NOT NULL,"
    " FOREIGN KEY(session_id) REFERENCES workout_sessions(id) ON DELETE CASCADE"
    ")",
    "CREATE INDEX IF NOT EXISTS idx_performed_date_corrections_session"
    " ON performed_date_corrections(session_id)",
)

#: Structured onboarding intake DDL (ADR 021). ``intake_answers`` stores one
#: named, validated decision per row (the value as JSON) with the timestamp it
#: was last written and whether a legacy three-step intake prefilled it.
#: ``intake_state`` is the single-row status row: in_progress vs confirmed, the
#: onboarding privacy-notice acknowledgement, and the replayed confirmation
#: result so a re-confirm never generates a second program. Kept in one place so
#: the fresh-create path and the v11->v12 migration cannot drift apart.
INTAKE_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS intake_answers ("
    " field TEXT PRIMARY KEY,"
    " value TEXT NOT NULL,"
    " prefilled INTEGER NOT NULL DEFAULT 0,"
    " updated_at TEXT NOT NULL"
    ")",
    "CREATE TABLE IF NOT EXISTS intake_state ("
    " id INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1),"
    " status TEXT NOT NULL DEFAULT 'in_progress',"
    " disclosure_acknowledged INTEGER NOT NULL DEFAULT 0,"
    " confirmed_at TEXT,"
    " program_name TEXT,"
    " weekly_frequency INTEGER,"
    " program_message TEXT,"
    " updated_at TEXT NOT NULL"
    ")",
)

ONBOARDING_ANALYTICS_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS onboarding_analytics ("
    " id INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1),"
    " started_at TEXT NOT NULL,"
    " completed_at TEXT"
    ")",
)

#: Warm-up movements live outside working-set history and progression queries.
SESSION_WARMUP_SETS_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS session_warmup_sets ("
    " session_id TEXT NOT NULL,"
    " movement_index INTEGER NOT NULL CHECK (movement_index >= 0),"
    " exercise_id TEXT,"
    " exercise_name TEXT NOT NULL,"
    " set_index INTEGER NOT NULL CHECK (set_index BETWEEN 1 AND 10),"
    " weight_kg REAL CHECK (weight_kg IS NULL OR weight_kg BETWEEN 0 AND 500),"
    " reps INTEGER NOT NULL CHECK (reps BETWEEN 1 AND 50),"
    " logged_at TEXT NOT NULL,"
    " PRIMARY KEY (session_id, movement_index, set_index),"
    " FOREIGN KEY(session_id) REFERENCES workout_sessions(id) ON DELETE CASCADE"
    ")",
    "CREATE INDEX IF NOT EXISTS idx_session_warmup_sets_session"
    " ON session_warmup_sets(session_id, movement_index, set_index)",
)

#: Cardio is a session fact outside working-set history and progression.
SESSION_CARDIO_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS session_cardio ("
    " session_id TEXT PRIMARY KEY,"
    " prescription TEXT NOT NULL CHECK (length(prescription) BETWEEN 1 AND 500),"
    " minutes INTEGER NOT NULL CHECK (minutes BETWEEN 1 AND 600),"
    " logged_at TEXT NOT NULL,"
    " FOREIGN KEY(session_id) REFERENCES workout_sessions(id) ON DELETE CASCADE"
    ")",
)

SESSION_CARDIO_ENTRIES_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS session_cardio_entries ("
    " id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL,"
    " machine TEXT NOT NULL CHECK (machine IN"
    " ('treadmill','stairmaster','bike','elliptical','rower','outdoor_walk_run','other')) ,"
    " minutes INTEGER NOT NULL CHECK (minutes BETWEEN 1 AND 600),"
    " speed_kmh REAL CHECK (speed_kmh IS NULL OR speed_kmh BETWEEN 0.1 AND 40),"
    " incline_pct REAL CHECK (incline_pct IS NULL OR incline_pct BETWEEN -10 AND 40),"
    " level REAL CHECK (level IS NULL OR level BETWEEN 1 AND 100),"
    " watts REAL CHECK (watts IS NULL OR watts BETWEEN 1 AND 2500),"
    " distance_m REAL CHECK (distance_m IS NULL OR distance_m BETWEEN 1 AND 100000),"
    " calories_kcal INTEGER, calories_are_estimate INTEGER NOT NULL DEFAULT 1,"
    " logged_at TEXT NOT NULL, FOREIGN KEY(session_id) REFERENCES workout_sessions(id) ON DELETE CASCADE"
    ")",
)

SESSION_CARDIO_ENTRIES_V49_DDL: tuple[str, ...] = (
    tuple(statement.replace(
        " calories_kcal INTEGER, calories_are_estimate INTEGER NOT NULL DEFAULT 1,", ""
    )
    for statement in SESSION_CARDIO_ENTRIES_DDL
    )
)

CHECKPOINT_REVIEWS_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS checkpoint_reviews ("
    " checkpoint INTEGER PRIMARY KEY CHECK (checkpoint > 0),"
    " session_id TEXT NOT NULL UNIQUE,"
    " period_start TEXT NOT NULL,"
    " period_end TEXT NOT NULL,"
    " facts_json TEXT NOT NULL,"
    " rating_json TEXT NOT NULL,"
    " text TEXT,"
    " text_language TEXT,"
    " last_attempt_at TEXT,"
    " created_at TEXT NOT NULL,"
    " opened_at TEXT,"
    " FOREIGN KEY(session_id) REFERENCES workout_sessions(id) ON DELETE CASCADE"
    ")",
)

DELOAD_CHOICES_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS deload_choices ("
    " id INTEGER PRIMARY KEY CHECK (id = 1),"
    " choice TEXT NOT NULL CHECK (choice IN ('undo', 'apply'))"
    ")",
)

INJURY_RECORDS_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS injury_records ("
    " id TEXT PRIMARY KEY,"
    " body_area TEXT CHECK (body_area IS NULL OR body_area IN "
    "('knee', 'hip', 'lower_back', 'shoulder', 'elbow', 'wrist', 'ankle', 'neck')) ,"
    " description TEXT NOT NULL CHECK (length(description) BETWEEN 1 AND 2000),"
    " reported_at TEXT NOT NULL,"
    " status TEXT NOT NULL CHECK (status IN ('reported', 'physician_seen', 'resolved')) ,"
    " source_event_key TEXT UNIQUE,"
    " clarification_pending INTEGER NOT NULL DEFAULT 0 CHECK (clarification_pending IN (0, 1))"
    ", physician_followup_asked_at TEXT"
    ", physician_followup_pending INTEGER NOT NULL DEFAULT 0 CHECK (physician_followup_pending IN (0, 1))"
    ", resolution_pending INTEGER NOT NULL DEFAULT 0 CHECK (resolution_pending IN (0, 1))"
    ", pending_exercise_id TEXT"
    ", pending_exercise_name TEXT"
    ", exercise_followup_asked_count INTEGER NOT NULL DEFAULT 0 CHECK (exercise_followup_asked_count >= 0)"
    ")",
    "CREATE INDEX IF NOT EXISTS idx_injury_records_reported_at "
    "ON injury_records(reported_at DESC, id)",
)

EXERCISE_CLEARANCES_DDL: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS exercise_clearances ("
    " id TEXT PRIMARY KEY,"
    " injury_id TEXT NOT NULL REFERENCES injury_records(id) ON DELETE CASCADE,"
    " exercise_id TEXT,"
    " exercise_name TEXT NOT NULL CHECK (length(exercise_name) BETWEEN 1 AND 200),"
    " original_wording TEXT NOT NULL CHECK (length(original_wording) BETWEEN 1 AND 2000),"
    " verdict TEXT NOT NULL CHECK (verdict IN ('cleared', 'not_cleared', 'cleared_with_limits')) ,"
    " note TEXT,"
    " recorded_at TEXT NOT NULL,"
    " source TEXT NOT NULL DEFAULT 'player-reported physician advice',"
    " source_event_key TEXT UNIQUE"
    ")",
    "CREATE INDEX IF NOT EXISTS idx_exercise_clearances_injury_recorded "
    "ON exercise_clearances(injury_id, recorded_at DESC, id)",
    "CREATE TABLE IF NOT EXISTS pending_exercise_clearances ("
    " injury_id TEXT PRIMARY KEY REFERENCES injury_records(id) ON DELETE CASCADE,"
    " original_wording TEXT NOT NULL,"
    " verdict TEXT NOT NULL CHECK (verdict IN ('cleared', 'not_cleared', 'cleared_with_limits')) ,"
    " note TEXT,"
    " candidates_json TEXT NOT NULL,"
    " updated_at TEXT NOT NULL"
    ")",
    DELETED_INJURY_SOURCE_EVENTS_DDL,
)


def _migrate_v1_to_v2(conn: sqlite3.Connection) -> None:
    """Adds auth_credentials for password hashes (legacy ledgers stay unclaimed)."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS auth_credentials (
            id INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1),
            password_hash TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)


def _migrate_v2_to_v3(conn: sqlite3.Connection) -> None:
    """Adds per-ledger token_version so password changes/resets revoke all sessions."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(auth_credentials)").fetchall()}
    if "token_version" not in columns:
        conn.execute("ALTER TABLE auth_credentials ADD COLUMN token_version INTEGER NOT NULL DEFAULT 1")


def _legacy_e1rm(weight_kg: float, reps: int, rpe: float | None) -> float:
    """Mirrors ``agent.progression_engine.set_e1rm`` (importing it here would be circular).

    An unrated legacy row scores plain Epley — RPE 10 / RIR 0 — never a
    default effort (#111).
    """
    effective_rpe = rpe if rpe is not None else 10.0
    effective_reps = reps + (10.0 - min(max(effective_rpe, 6.0), 10.0))
    return weight_kg * (1.0 + (effective_reps / 30.0))


def _migrate_v3_to_v4(conn: sqlite3.Connection) -> None:
    """Adds personal_records and backfills historical PRs from workout_sets.

    Backfill keeps first-achievement semantics: rows are walked chronologically and
    a record is only written when it strictly beats the running max, so ``achieved_at``
    points at the earliest set that reached the final value.
    """
    conn.execute("""
        CREATE TABLE IF NOT EXISTS personal_records (
            id TEXT PRIMARY KEY,
            exercise_id TEXT NOT NULL,
            record_type TEXT NOT NULL CHECK (record_type IN ('max_weight', 'max_e1rm')),
            reps INTEGER,
            value REAL NOT NULL,
            prev_value REAL,
            achieved_at TEXT NOT NULL,
            session_id TEXT,
            FOREIGN KEY(session_id) REFERENCES workout_sessions(id) ON DELETE CASCADE
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pr_exercise ON personal_records(exercise_id, record_type)")

    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if not {"workout_sets", "workout_sessions"}.issubset(tables):
        return

    rows = conn.execute("""
        SELECT ws.exercise_id, ws.weight_kg, ws.reps, ws.rpe, ws.set_index, ws.logged_at,
               s.id AS session_id, s.started_at, s.session_date
        FROM workout_sets ws
        JOIN workout_sessions s ON ws.session_id = s.id
        WHERE ws.is_warmup = 0 AND ws.weight_kg > 0 AND ws.reps > 0
        ORDER BY COALESCE(s.started_at, s.session_date) ASC, ws.rowid ASC
    """).fetchall()

    best_weight: dict[tuple[str, int], float] = {}
    best_e1rm: dict[str, float] = {}
    payload: list[tuple] = []

    for exercise_id, weight, reps, rpe, _set_index, logged_at, session_id, started_at, session_date in rows:
        achieved_at = logged_at or started_at or session_date
        weight_key = (exercise_id, int(reps))
        if weight > best_weight.get(weight_key, 0.0):
            best_weight[weight_key] = weight
            payload.append(
                (str(uuid.uuid4()), exercise_id, "max_weight", int(reps), weight, None, achieved_at, session_id)
            )

        e1rm = _legacy_e1rm(float(weight), int(reps), rpe)
        if e1rm > best_e1rm.get(exercise_id, 0.0):
            best_e1rm[exercise_id] = e1rm
            payload.append(
                (str(uuid.uuid4()), exercise_id, "max_e1rm", int(reps), round(e1rm, 2), None, achieved_at, session_id)
            )

    if payload:
        conn.executemany(
            """
            INSERT INTO personal_records (
                id, exercise_id, record_type, reps, value, prev_value, achieved_at, session_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
            payload,
        )
        logger.info(f"Backfilled {len(payload)} personal records from historical sets.")


def _migrate_v4_to_v5(conn: sqlite3.Connection) -> None:
    """Adds Belghamdi-style program columns: warm-up blocks, cues and slot metadata.

    Ledgers created before the program tables existed (auth-only fixtures, very old
    profiles) are tolerated: each table is upgraded only when present.
    """
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}

    def _columns(table: str) -> set[str]:
        return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}

    if "training_programs" in tables:
        program_cols = _columns("training_programs")
        if "instructions" not in program_cols:
            conn.execute("ALTER TABLE training_programs ADD COLUMN instructions TEXT DEFAULT ''")

    if "program_days" in tables:
        day_cols = _columns("program_days")
        if "warmup_json" not in day_cols:
            conn.execute("ALTER TABLE program_days ADD COLUMN warmup_json TEXT")
        if "cardio" not in day_cols:
            conn.execute("ALTER TABLE program_days ADD COLUMN cardio TEXT")

    if "program_exercises" in tables:
        exercise_cols = _columns("program_exercises")
        if "slot_key" not in exercise_cols:
            conn.execute("ALTER TABLE program_exercises ADD COLUMN slot_key TEXT")
        if "warmup_sets" not in exercise_cols:
            conn.execute("ALTER TABLE program_exercises ADD COLUMN warmup_sets INTEGER DEFAULT 0")


def _migrate_v5_to_v6(conn: sqlite3.Connection) -> None:
    """Records coach provenance and a stable version on every training program.

    Existing rows are numbered sequentially by ``created_at`` (oldest first) and
    keep NULL provenance (self-service). The assignment is immutable afterwards:
    it identifies the exact program a player trained against (ADR 020/026).
    """
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "training_programs" not in tables:
        return

    columns = {row[1] for row in conn.execute("PRAGMA table_info(training_programs)").fetchall()}
    if "version" not in columns:
        conn.execute("ALTER TABLE training_programs ADD COLUMN version INTEGER NOT NULL DEFAULT 0")
    if "published_by_coach_account_id" not in columns:
        conn.execute("ALTER TABLE training_programs ADD COLUMN published_by_coach_account_id TEXT")

    rows = conn.execute(
        "SELECT id FROM training_programs ORDER BY created_at ASC, rowid ASC"
    ).fetchall()
    for version, (program_id,) in enumerate(rows, start=1):
        conn.execute("UPDATE training_programs SET version = ? WHERE id = ?", (version, program_id))


def _migrate_v6_to_v7(conn: sqlite3.Connection) -> None:
    """Adds session_divergences: factual skipped/unplanned rows on workout history.

    Divergences are ledger history, never program state (ADR 018/028). The table
    cascades with its session so deleting a workout drops its divergences too.
    """
    conn.execute("""
        CREATE TABLE IF NOT EXISTS session_divergences (
            session_id TEXT NOT NULL,
            exercise_id TEXT NOT NULL,
            exercise_name TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('skipped', 'unplanned')),
            created_at TEXT NOT NULL,
            PRIMARY KEY (session_id, exercise_id, kind),
            FOREIGN KEY(session_id) REFERENCES workout_sessions(id) ON DELETE CASCADE
        )
    """)


def _migrate_v7_to_v8(conn: sqlite3.Connection) -> None:
    """Adds the player's expected training schedule and prospective pauses (ADR 029).

    Schedule versions are effective-dated ledger facts: a new expected weekday set
    is appended, never rewritten, so attendance for a past date resolves against
    the schedule effective then. Pauses are prospective, bounded ledger rows shown
    to the assigned coach. Both are separate from the program's weekly frequency.
    """
    conn.execute("""
        CREATE TABLE IF NOT EXISTS training_schedules (
            id TEXT PRIMARY KEY,
            trainee_id TEXT NOT NULL,
            weekdays TEXT NOT NULL,
            timezone TEXT NOT NULL,
            effective_from TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_training_schedules_trainee"
        " ON training_schedules(trainee_id, effective_from)"
    )
    conn.execute("""
        CREATE TABLE IF NOT EXISTS training_pauses (
            id TEXT PRIMARY KEY,
            trainee_id TEXT NOT NULL,
            starts_on TEXT NOT NULL,
            ends_on TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_training_pauses_trainee ON training_pauses(trainee_id)"
    )


def _migrate_v8_to_v9(conn: sqlite3.Connection) -> None:
    """Adds the offline-sync contract to committed workouts (ADR 020/033, #34).

    ``workout_sessions`` gains the client-generated session identity, the
    performed timezone, the captured program version, and capture/upload audit
    timestamps. ``session_commits`` stores the exact response returned for a
    client session id so a retry (or a lost response reconciled through the
    status lookup) never commits a second workout. The unique index is partial
    so already-committed legacy sessions keep a NULL client session id.
    """
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "workout_sessions" in tables:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(workout_sessions)").fetchall()}
        if "client_session_id" not in columns:
            conn.execute("ALTER TABLE workout_sessions ADD COLUMN client_session_id TEXT")
        if "performed_timezone" not in columns:
            conn.execute("ALTER TABLE workout_sessions ADD COLUMN performed_timezone TEXT")
        if "program_version" not in columns:
            conn.execute("ALTER TABLE workout_sessions ADD COLUMN program_version INTEGER")
        if "captured_at" not in columns:
            conn.execute("ALTER TABLE workout_sessions ADD COLUMN captured_at TEXT")
        if "uploaded_at" not in columns:
            conn.execute("ALTER TABLE workout_sessions ADD COLUMN uploaded_at TEXT")
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_workout_sessions_client"
            " ON workout_sessions(client_session_id) WHERE client_session_id IS NOT NULL"
        )

    # Independent of whether a workout_sessions table exists yet; a fresh
    # ``create_ledger_schema`` create is idempotent with this.
    conn.execute("""
        CREATE TABLE IF NOT EXISTS session_commits (
            client_session_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            response_json TEXT NOT NULL,
            committed_at TEXT NOT NULL
        )
    """)


def _migrate_v9_to_v10(conn: sqlite3.Connection) -> None:
    """Records the active program version a workout synced against (ADR 020/034).

    A draft captured against an older program may be accepted later as history
    (#35). Storing the version that was active when it synced lets every reader
    show the version difference without replaying program history. Legacy and
    online-only sessions keep NULL.
    """
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "workout_sessions" not in tables:
        return
    columns = {row[1] for row in conn.execute("PRAGMA table_info(workout_sessions)").fetchall()}
    if "active_program_version_at_sync" not in columns:
        conn.execute("ALTER TABLE workout_sessions ADD COLUMN active_program_version_at_sync INTEGER")


def _migrate_v10_to_v11(conn: sqlite3.Connection) -> None:
    """Adds performed-date corrections to committed workouts (ADR 020/035).

    ``workout_sessions`` gains ``edited_at`` so a correction is auditable while
    the original capture/upload timestamps stay untouched. Every correction is
    an immutable ``performed_date_corrections`` row (previous date, corrected
    date, and time); the rows cascade with their session so deleting a workout
    drops its correction history too.
    """
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "workout_sessions" in tables:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(workout_sessions)").fetchall()}
        if "edited_at" not in columns:
            conn.execute("ALTER TABLE workout_sessions ADD COLUMN edited_at TEXT")

    for statement in PERFORMED_DATE_CORRECTIONS_DDL:
        conn.execute(statement)


def _migrate_v11_to_v12(conn: sqlite3.Connection) -> None:
    """Adds structured, resumable onboarding intake tables (ADR 021).

    ``intake_answers`` keeps one named decision per row (with per-field
    ``updated_at`` and a legacy-prefill marker); ``intake_state`` is the single
    status row (in_progress/confirmed, disclosure acknowledgement, and the
    stored confirmation result). Existing accounts keep their profile and
    onboarding state untouched: the intake read synthesizes their current values.
    """
    for statement in INTAKE_DDL:
        conn.execute(statement)


def _migrate_v12_to_v13(conn: sqlite3.Connection) -> None:
    """Adds separate history storage for Warm-up movements (#218)."""
    for statement in SESSION_WARMUP_SETS_DDL:
        conn.execute(statement)


def _migrate_v13_to_v14(conn: sqlite3.Connection) -> None:
    """Adds separate history storage for Cardio (#219)."""
    for statement in SESSION_CARDIO_DDL:
        conn.execute(statement)


def _migrate_v14_to_v15(conn: sqlite3.Connection) -> None:
    """Adds one durable, computed review for each reached Checkpoint (#221)."""
    for statement in CHECKPOINT_REVIEWS_DDL:
        conn.execute(statement)


def _migrate_v15_to_v16(conn: sqlite3.Connection) -> None:
    """Adds retry throttling for lazy Checkpoint review text generation (#222)."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(checkpoint_reviews)").fetchall()}
    if "last_attempt_at" not in columns:
        conn.execute("ALTER TABLE checkpoint_reviews ADD COLUMN last_attempt_at TEXT")


def _ledger_table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone() is not None


def _user_profile_has_equipment_access(conn: sqlite3.Connection) -> bool:
    if not _ledger_table_exists(conn, "user_profile"):
        return False
    return any(
        column[1] == "equipment_access"
        for column in conn.execute("PRAGMA table_info(user_profile)")
    )


def _migrate_profile_equipment_access(conn: sqlite3.Connection) -> None:
    if not _user_profile_has_equipment_access(conn):
        return
    profile_rows = conn.execute("SELECT id, equipment_access FROM user_profile").fetchall()
    conn.executemany(
        "UPDATE user_profile SET equipment_access = ? WHERE id = ?",
        [(map_equipment_access(access_text), profile_id) for profile_id, access_text in profile_rows],
    )


def _migrate_intake_equipment_access(conn: sqlite3.Connection) -> None:
    if not _ledger_table_exists(conn, "intake_answers"):
        return
    for (encoded_answer,) in conn.execute(
        "SELECT value FROM intake_answers WHERE field = 'equipment_access'"
    ).fetchall():
        try:
            intake_answer = json.loads(encoded_answer)
        except (TypeError, json.JSONDecodeError):
            intake_answer = encoded_answer
        conn.execute(
            "UPDATE intake_answers SET value = ? WHERE field = 'equipment_access'",
            (json.dumps(map_equipment_access(intake_answer)),),
        )


def _migrate_v16_to_v17(conn: sqlite3.Connection) -> None:
    """Apply #228 so old profiles and new writes share one Equipment access contract."""
    _migrate_profile_equipment_access(conn)
    _migrate_intake_equipment_access(conn)
    if _user_profile_has_equipment_access(conn):
        for statement in EQUIPMENT_ACCESS_DDL:
            conn.execute(statement)


def _migrate_v17_to_v18(conn: sqlite3.Connection) -> None:
    """Reset pre-release Assistant style data to the v18 preset contract (#237)."""
    if not _ledger_table_exists(conn, "user_profile"):
        return
    columns = {column[1] for column in conn.execute("PRAGMA table_info(user_profile)")}
    if not {"coach_tone", "custom_instructions"} <= columns:
        return
    conn.execute(
        "UPDATE user_profile SET coach_tone = ?, custom_instructions = ''",
        (DEFAULT_ASSISTANT_STYLE,),
    )


def _migrate_v18_to_v19(conn: sqlite3.Connection) -> None:
    """Adds the per-ledger one-workout Deload choice (#241, ADR 055)."""
    for statement in DELOAD_CHOICES_DDL:
        conn.execute(statement)


def _migrate_v19_to_v20(conn: sqlite3.Connection) -> None:
    """Stores ordered Staple substitutes alongside generated program slots (#230)."""
    if not _ledger_table_exists(conn, "program_exercises"):
        return
    columns = {column[1] for column in conn.execute("PRAGMA table_info(program_exercises)")}
    if "suggested_substitutes_json" not in columns:
        conn.execute(
            "ALTER TABLE program_exercises ADD COLUMN suggested_substitutes_json TEXT NOT NULL DEFAULT '[]'"
        )


def _migrate_v20_to_v21(conn: sqlite3.Connection) -> None:
    """Allows most-reps Personal record history without backfilling old sessions."""
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "personal_records" not in tables:
        return

    session_foreign_key = (
        ", FOREIGN KEY(session_id) REFERENCES workout_sessions(id) ON DELETE CASCADE"
        if "workout_sessions" in tables
        else ""
    )
    conn.execute("DROP INDEX IF EXISTS idx_pr_exercise")
    conn.execute("ALTER TABLE personal_records RENAME TO personal_records_v20")
    conn.execute(f"""
        CREATE TABLE personal_records (
            id TEXT PRIMARY KEY,
            exercise_id TEXT NOT NULL,
            record_type TEXT NOT NULL CHECK (record_type IN ('max_weight', 'max_e1rm', 'most_reps')),
            reps INTEGER,
            value REAL NOT NULL,
            prev_value REAL,
            achieved_at TEXT NOT NULL,
            session_id TEXT
            {session_foreign_key}
        )
    """)
    conn.execute("""
        INSERT INTO personal_records (id, exercise_id, record_type, reps, value, prev_value, achieved_at, session_id)
        SELECT id, exercise_id, record_type, reps, value, prev_value, achieved_at, session_id
        FROM personal_records_v20
    """)
    conn.execute("DROP TABLE personal_records_v20")
    conn.execute("CREATE INDEX idx_pr_exercise ON personal_records(exercise_id, record_type)")


def _migrate_v21_to_v22(conn: sqlite3.Connection) -> None:
    """Keeps first onboarding start and completion times for analytics (ADR 040)."""
    for statement in ONBOARDING_ANALYTICS_DDL:
        conn.execute(statement)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(onboarding_analytics)")}
    if "completed_at" not in columns:
        conn.execute("ALTER TABLE onboarding_analytics ADD COLUMN completed_at TEXT")


def _migrate_v22_to_v23(conn: sqlite3.Connection) -> None:
    """Adds the assignment-keyed Program draft table (ADR 062)."""
    for statement in PROGRAM_DRAFTS_DDL:
        conn.execute(statement)


def _migrate_v23_to_v24(conn: sqlite3.Connection) -> None:
    """Persists the optional coach-authored exercise tempo cue."""
    if not _ledger_table_exists(conn, "program_exercises"):
        return
    columns = {column[1] for column in conn.execute("PRAGMA table_info(program_exercises)")}
    if "tempo" not in columns:
        conn.execute("ALTER TABLE program_exercises ADD COLUMN tempo TEXT")


def _migrate_v24_to_v25(conn: sqlite3.Connection) -> None:
    """Stores daily Player weight entries and seeds the current profile weight."""
    for statement in WEIGHT_HISTORY_DDL:
        conn.execute(statement)

    if not _ledger_table_exists(conn, "user_profile"):
        return
    columns = {column[1] for column in conn.execute("PRAGMA table_info(user_profile)")}
    if "weight_kg" not in columns:
        return
    profile = conn.execute("SELECT weight_kg FROM user_profile WHERE id = 1").fetchone()
    if profile is None or profile[0] is None:
        return

    conn.execute(
        "INSERT OR IGNORE INTO weight_history (entry_date, weight_kg) VALUES (?, ?)",
        (datetime.now(UTC).date().isoformat(), float(profile[0])),
    )


def _migrate_v25_to_v26(conn: sqlite3.Connection) -> None:
    """Adds the optional Player target weight to the Training profile."""
    if not _ledger_table_exists(conn, "user_profile"):
        return
    columns = {column[1] for column in conn.execute("PRAGMA table_info(user_profile)")}
    if "target_weight_kg" not in columns:
        conn.execute("ALTER TABLE user_profile ADD COLUMN target_weight_kg REAL")


def _migrate_v26_to_v27(conn: sqlite3.Connection) -> None:
    """Adds Program weeks, workout positions, and version-start cursors."""
    for statement in PROGRAM_WEEKS_DDL:
        conn.execute(statement)
    for statement in PROGRAM_VERSION_POSITIONS_DDL:
        conn.execute(statement)
    _migrate_program_days_to_week_one(conn)
    if _ledger_table_exists(conn, "training_programs"):
        conn.execute(
            "INSERT OR IGNORE INTO program_version_positions (program_id) "
            "SELECT id FROM training_programs"
        )
    _add_program_position_to_workouts(conn)


def _migrate_program_days_to_week_one(conn: sqlite3.Connection) -> None:
    if not _ledger_table_exists(conn, "program_days"):
        return
    columns = {column[1] for column in conn.execute("PRAGMA table_info(program_days)")}
    if "week_id" not in columns:
        # SQLite cannot add a required, foreign-key column in place. Existing
        # days are backfilled below, and ledger writes always provide week_id.
        conn.execute("ALTER TABLE program_days ADD COLUMN week_id TEXT")
    if not _ledger_table_exists(conn, "training_programs"):
        return
    programs = conn.execute("SELECT id FROM training_programs ORDER BY rowid").fetchall()
    for (program_id,) in programs:
        _assign_program_days_to_week_one(conn, program_id)


def _assign_program_days_to_week_one(conn: sqlite3.Connection, program_id: str) -> None:
    week = conn.execute(
        "SELECT id FROM program_weeks WHERE program_id = ? AND week_order = 1",
        (program_id,),
    ).fetchone()
    week_id = week[0] if week else str(uuid.uuid4())
    if week is None:
        conn.execute(
            "INSERT INTO program_weeks (id, program_id, week_name, week_order)"
            " VALUES (?, ?, ?, 1)",
            (week_id, program_id, default_week_name(1)),
        )
    conn.execute(
        "UPDATE program_days SET week_id = ? WHERE program_id = ? AND week_id IS NULL",
        (week_id, program_id),
    )


def _add_program_position_to_workouts(conn: sqlite3.Connection) -> None:
    if _ledger_table_exists(conn, "workout_sessions"):
        columns = {column[1] for column in conn.execute("PRAGMA table_info(workout_sessions)")}
        if "program_week_order" not in columns:
            conn.execute("ALTER TABLE workout_sessions ADD COLUMN program_week_order INTEGER")
        if "program_day_order" not in columns:
            conn.execute("ALTER TABLE workout_sessions ADD COLUMN program_day_order INTEGER")




def _migrate_v27_to_v28(conn: sqlite3.Connection) -> None:
    """Adds structured injury records and imports a legacy profile answer once."""
    for statement in INJURY_RECORDS_DDL:
        conn.execute(statement)

    if not _ledger_table_exists(conn, "user_profile"):
        return
    columns = {column[1] for column in conn.execute("PRAGMA table_info(user_profile)")}
    if "injuries_or_limitations" not in columns:
        return

    candidates: list[tuple[str, str]] = []
    profile = conn.execute(
        "SELECT injuries_or_limitations, updated_at FROM user_profile WHERE id = 1"
    ).fetchone()
    if profile is not None and profile[0] is not None:
        candidates.append((str(profile[1] or ""), str(profile[0]).strip()))

    if _ledger_table_exists(conn, "intake_answers"):
        answer = conn.execute(
            "SELECT value, updated_at FROM intake_answers "
            "WHERE field = 'injuries_or_limitations'"
        ).fetchone()
        if answer is not None:
            try:
                value = json.loads(answer[0])
            except (TypeError, ValueError):
                value = answer[0]
            if value is not None:
                candidates.append((str(answer[1] or ""), str(value).strip()))

    reported_candidates = [candidate for candidate in candidates if not is_none_answer(candidate[1])]
    if not reported_candidates:
        return
    reported_at, description = max(reported_candidates)
    if conn.execute("SELECT 1 FROM injury_records LIMIT 1").fetchone() is not None:
        return

    reported_at = reported_at or datetime.now(UTC).isoformat()
    record_id = uuid.uuid5(uuid.NAMESPACE_URL, f"mayos:legacy-injury:{description.casefold()}").hex
    conn.execute(
        "INSERT OR IGNORE INTO injury_records "
        "(id, body_area, description, reported_at, status, source_event_key) "
        "VALUES (?, ?, ?, ?, 'reported', 'migration:v28:legacy-profile')",
        (record_id, body_area_in_text(description), description[:2000], reported_at),
    )


def _migrate_v28_to_v29(conn: sqlite3.Connection) -> None:
    """Adds deterministic physician follow-up and exercise-clearance records (#274)."""
    if _ledger_table_exists(conn, "injury_records"):
        columns = {column[1] for column in conn.execute("PRAGMA table_info(injury_records)")}
        if "physician_followup_asked_at" not in columns:
            conn.execute("ALTER TABLE injury_records ADD COLUMN physician_followup_asked_at TEXT")
        if "physician_followup_pending" not in columns:
            conn.execute(
                "ALTER TABLE injury_records ADD COLUMN physician_followup_pending INTEGER NOT NULL DEFAULT 0"
            )
        if "resolution_pending" not in columns:
            conn.execute(
                "ALTER TABLE injury_records ADD COLUMN resolution_pending INTEGER NOT NULL DEFAULT 0"
            )
        if "pending_exercise_id" not in columns:
            conn.execute("ALTER TABLE injury_records ADD COLUMN pending_exercise_id TEXT")
        if "pending_exercise_name" not in columns:
            conn.execute("ALTER TABLE injury_records ADD COLUMN pending_exercise_name TEXT")
        if "exercise_followup_asked_count" not in columns:
            conn.execute(
                "ALTER TABLE injury_records ADD COLUMN exercise_followup_asked_count "
                "INTEGER NOT NULL DEFAULT 0 CHECK (exercise_followup_asked_count >= 0)"
            )
    for statement in EXERCISE_CLEARANCES_DDL:
        conn.execute(statement)


def _migrate_v29_to_v30(conn: sqlite3.Connection) -> None:
    """Records the Coach Program template a draft or program was copied from (#306).

    ``source_template_id`` is catalog-side identity only: it names the Coach-owned
    template an independent copy came from and never carries player data. Legacy
    drafts and programs keep NULL (no template origin).
    """
    if _ledger_table_exists(conn, "training_programs"):
        columns = {column[1] for column in conn.execute("PRAGMA table_info(training_programs)")}
        if "source_template_id" not in columns:
            conn.execute("ALTER TABLE training_programs ADD COLUMN source_template_id TEXT")
    if _ledger_table_exists(conn, "program_drafts"):
        columns = {column[1] for column in conn.execute("PRAGMA table_info(program_drafts)")}
        if "source_template_id" not in columns:
            conn.execute("ALTER TABLE program_drafts ADD COLUMN source_template_id TEXT")


def _migrate_v30_to_v31(conn: sqlite3.Connection) -> None:
    """Adds player-controlled assistant preferences (#272)."""
    for statement in ASSISTANT_PREFERENCES_DDL:
        conn.execute(statement)


def _migrate_v31_to_v32(conn: sqlite3.Connection) -> None:
    """Persists deterministic per-program Volume reviews (#234)."""
    for statement in VOLUME_REVIEWS_DDL:
        conn.execute(statement)


def _migrate_v32_to_v33(conn: sqlite3.Connection) -> None:
    """Stores program design provenance and the player's one-time decision."""
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if "training_programs" in tables:
        program_columns = {row[1] for row in conn.execute("PRAGMA table_info(training_programs)")}
        if "design_version" not in program_columns:
            conn.execute("ALTER TABLE training_programs ADD COLUMN design_version INTEGER")
    for statement in PROGRAM_DESIGN_OFFER_DDL:
        conn.execute(statement)


def _migrate_v33_to_v34(conn: sqlite3.Connection) -> None:
    """Stores optional coach-authored load prescriptions (#297)."""
    if not _ledger_table_exists(conn, "program_exercises"):
        return
    columns = {column[1] for column in conn.execute("PRAGMA table_info(program_exercises)")}
    if "load_json" not in columns:
        conn.execute(
            f"ALTER TABLE program_exercises ADD COLUMN {PROGRAM_EXERCISE_LOAD_COLUMN}"
        )


def _migrate_v34_to_v35(conn: sqlite3.Connection) -> None:
    """Stores ordered set groups; legacy rows are interpreted from flat columns."""
    if not _ledger_table_exists(conn, "program_exercises"):
        return
    columns = {column[1] for column in conn.execute("PRAGMA table_info(program_exercises)")}
    if "set_groups_json" not in columns:
        conn.execute(
            f"ALTER TABLE program_exercises ADD COLUMN {PROGRAM_EXERCISE_SET_GROUPS_COLUMN}"
        )


def _migrate_v43_to_v44(conn: sqlite3.Connection) -> None:
    """Adds the nullable Player Weak point list (#490)."""
    if not _ledger_table_exists(conn, "user_profile"):
        return
    columns = {column[1] for column in conn.execute("PRAGMA table_info(user_profile)")}
    if "weak_points_json" not in columns:
        conn.execute("ALTER TABLE user_profile ADD COLUMN weak_points_json TEXT")


def _migrate_v45_to_v46(conn: sqlite3.Connection) -> None:
    """Stores the reason for the single pending regenerate offer (#497)."""
    if not _ledger_table_exists(conn, "program_design_offer"):
        for statement in PROGRAM_DESIGN_OFFER_DDL:
            conn.execute(statement)
        return
    conn.execute("ALTER TABLE program_design_offer RENAME TO program_design_offer_v38")
    conn.execute(PROGRAM_DESIGN_OFFER_DDL[0])
    old_columns = {row[1] for row in conn.execute("PRAGMA table_info(program_design_offer_v38)")}
    reason_expr = "reason" if "reason" in old_columns else "NULL"
    conn.execute(
        "INSERT INTO program_design_offer (id, decision, reason) "
        f"SELECT id, decision, {reason_expr} FROM program_design_offer_v38"
    )
    conn.execute("DROP TABLE program_design_offer_v38")


def _migrate_v46_to_v47(conn: sqlite3.Connection) -> None:
    """Pins regenerate-offer decisions to the design version offered (#487)."""
    if not _ledger_table_exists(conn, "program_design_offer"):
        for statement in PROGRAM_DESIGN_OFFER_DDL:
            conn.execute(statement)
        return
    columns = {row[1] for row in conn.execute("PRAGMA table_info(program_design_offer)")}
    if "offered_design_version" not in columns:
        conn.execute("ALTER TABLE program_design_offer ADD COLUMN offered_design_version INTEGER")
    conn.execute(
        "UPDATE program_design_offer SET offered_design_version = 2 "
        "WHERE decision IS NOT NULL AND offered_design_version IS NULL"
    )


def _migrate_v47_to_v48(conn: sqlite3.Connection) -> None:
    """Stores a pending goal-based Weak point confirmation between chat turns (#509)."""
    for statement in ASSISTANT_GOAL_WEAK_POINT_PENDING_DDL:
        conn.execute(statement)


def _migrate_v35_to_v36(conn: sqlite3.Connection) -> None:
    """Adds immutable Nutrition plan versions and Player-only screening (#461)."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS nutrition_plan_versions ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, author TEXT NOT NULL, provenance TEXT NOT NULL,"
        "goal TEXT NOT NULL, goal_reason_data_json TEXT NOT NULL, intensity TEXT, daily_activity TEXT NOT NULL, targets_json TEXT NOT NULL,"
        "created_at TEXT NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS nutrition_screening ("
        "id INTEGER PRIMARY KEY CHECK(id=1), answers_json TEXT NOT NULL, answered_at TEXT NOT NULL)"
    )
    conn.execute(
        "CREATE TRIGGER IF NOT EXISTS nutrition_plan_versions_no_update "
        "BEFORE UPDATE ON nutrition_plan_versions BEGIN "
        "SELECT RAISE(ABORT, 'Nutrition plan versions are immutable'); END"
    )
    conn.execute(
        "CREATE TRIGGER IF NOT EXISTS nutrition_plan_versions_no_delete "
        "BEFORE DELETE ON nutrition_plan_versions BEGIN "
        "SELECT RAISE(ABORT, 'Nutrition plan versions are immutable'); END"
    )
    if _ledger_table_exists(conn, "user_profile"):
        columns = {column[1] for column in conn.execute("PRAGMA table_info(user_profile)")}
        if "sex_confirmed" not in columns:
            conn.execute("ALTER TABLE user_profile ADD COLUMN sex_confirmed INTEGER NOT NULL DEFAULT 0")
        if "daily_activity" not in columns:
            conn.execute("ALTER TABLE user_profile ADD COLUMN daily_activity TEXT")


def _migrate_v44_to_v45(conn: sqlite3.Connection) -> None:
    """Adds nullable, version-pinned Program rationale (#491)."""
    if _ledger_table_exists(conn, "training_programs"):
        columns = {column[1] for column in conn.execute("PRAGMA table_info(training_programs)")}
        if "program_rationale_json" not in columns:
            conn.execute("ALTER TABLE training_programs ADD COLUMN program_rationale_json TEXT")


def _migrate_v36_to_v37(conn: sqlite3.Connection) -> None:
    """Stores one replaceable Player answer per local day (#463)."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS nutrition_adherence ("
        "entry_date TEXT PRIMARY KEY, value TEXT NOT NULL "
        "CHECK(value IN ('on_target', 'roughly', 'off')), "
        "source TEXT NOT NULL DEFAULT 'answered' CHECK(source IN ('answered', 'computed')), "
        "created_at TEXT NOT NULL)"
    )

def _migrate_v37_to_v38(conn: sqlite3.Connection) -> None:
    """Stores Nutrition goal offer decisions and the profile resolved per plan."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS nutrition_goal_offer_dismissals ("
        "id INTEGER PRIMARY KEY CHECK(id=1), offer_key TEXT NOT NULL, dismissed_at TEXT NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS nutrition_goal_offer_snapshots ("
        "plan_version_id INTEGER PRIMARY KEY, profile_json TEXT NOT NULL,"
        "FOREIGN KEY(plan_version_id) REFERENCES nutrition_plan_versions(id))"
    )
    if _ledger_table_exists(conn, "user_profile") and _ledger_table_exists(conn, "nutrition_plan_versions"):
        profile_columns = {column[1] for column in conn.execute("PRAGMA table_info(user_profile)")}
        current_goal = "profile.current_goal" if "current_goal" in profile_columns else "NULL"
        long_term_goal = "profile.long_term_goal" if "long_term_goal" in profile_columns else "NULL"
        target_weight = "profile.target_weight_kg" if "target_weight_kg" in profile_columns else "NULL"
        conn.execute(
            "INSERT OR IGNORE INTO nutrition_goal_offer_snapshots(plan_version_id, profile_json) "
            f"SELECT plan.id, json_object('current_goal', {current_goal}, "
            f"'long_term_goal', {long_term_goal}, 'target_weight_kg', {target_weight}) "
            "FROM nutrition_plan_versions AS plan CROSS JOIN user_profile AS profile "
            "WHERE plan.id=(SELECT MAX(id) FROM nutrition_plan_versions) AND profile.id=1"
        )



def _migrate_v38_to_v39(conn: sqlite3.Connection) -> None:
    """Binds Coach Nutrition authority to the Assignment that granted it (#464)."""
    if not _ledger_table_exists(conn, "nutrition_plan_versions"):
        return
    columns = {column[1] for column in conn.execute("PRAGMA table_info(nutrition_plan_versions)")}
    if "authority_assignment_id" not in columns:
        conn.execute("ALTER TABLE nutrition_plan_versions ADD COLUMN authority_assignment_id TEXT")


def _migrate_v39_to_v40(conn: sqlite3.Connection) -> None:
    """Stores version-pinned Nutrition pace proposals and weekly evaluation state (#467)."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS nutrition_pace_proposals ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, plan_version_id INTEGER NOT NULL, "
        "payload_json TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending' "
        "CHECK(status IN ('pending','accepted','kept')), created_at TEXT NOT NULL, "
        "decided_at TEXT, decided_by TEXT, FOREIGN KEY(plan_version_id) "
        "REFERENCES nutrition_plan_versions(id))"
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_nutrition_pace_pending "
        "ON nutrition_pace_proposals(status) WHERE status='pending'"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS nutrition_pace_check_state ("
        "id INTEGER PRIMARY KEY CHECK(id=1), last_evaluated_on TEXT NOT NULL)"
    )


def _migrate_v40_to_v41(conn: sqlite3.Connection) -> None:
    """Allow one pending Nutrition pace proposal per plan version (#467)."""
    conn.execute("DROP INDEX IF EXISTS idx_nutrition_pace_pending")
    conn.execute(
        "CREATE UNIQUE INDEX idx_nutrition_pace_pending "
        "ON nutrition_pace_proposals(plan_version_id) WHERE status='pending'"
    )


def _migrate_v41_to_v42(conn: sqlite3.Connection) -> None:
    """Allow a pending pace proposal to be marked stale when its plan is superseded."""
    conn.execute("DROP INDEX IF EXISTS idx_nutrition_pace_pending")
    conn.execute("ALTER TABLE nutrition_pace_proposals RENAME TO nutrition_pace_proposals_v41")
    conn.execute(
        "CREATE TABLE nutrition_pace_proposals ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, plan_version_id INTEGER NOT NULL, "
        "payload_json TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending' "
        "CHECK(status IN ('pending','accepted','kept','stale')), created_at TEXT NOT NULL, "
        "decided_at TEXT, decided_by TEXT, FOREIGN KEY(plan_version_id) "
        "REFERENCES nutrition_plan_versions(id))"
    )
    conn.execute("INSERT INTO nutrition_pace_proposals SELECT * FROM nutrition_pace_proposals_v41")
    conn.execute("DROP TABLE nutrition_pace_proposals_v41")
    conn.execute("CREATE UNIQUE INDEX idx_nutrition_pace_pending "
                 "ON nutrition_pace_proposals(plan_version_id) WHERE status='pending'")


def _migrate_v42_to_v43(conn: sqlite3.Connection) -> None:
    """Stores one bounded water glass count per Player-local day (#503)."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS water_log ("
        "entry_date TEXT PRIMARY KEY, "
        "glass_count INTEGER NOT NULL CHECK(glass_count BETWEEN 0 AND 30), "
        "updated_at TEXT NOT NULL)"
    )


def _migrate_v48_to_v49(conn: sqlite3.Connection) -> None:
    """Stores Cardio entries and converts legacy minutes-only records."""
    for statement in SESSION_CARDIO_DDL:
        conn.execute(statement)
    for statement in SESSION_CARDIO_ENTRIES_V49_DDL:
        conn.execute(statement)
    for row in conn.execute(
        "SELECT session_id, prescription, minutes, logged_at FROM session_cardio"
    ).fetchall():
        text = (row[1] or "").lower()
        machine = "treadmill" if "treadmill" in text or "incline" in text else "other"
        conn.execute(
            "INSERT INTO session_cardio_entries (session_id,machine,minutes,logged_at)"
            " VALUES (?,?,?,?)", (row[0], machine, row[2], row[3])
        )


def _migrate_v49_to_v50(conn: sqlite3.Connection) -> None:
    """Stores immutable estimated Cardio calories per committed entry (#507)."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(session_cardio_entries)")}
    if "calories_kcal" not in columns:
        conn.execute("ALTER TABLE session_cardio_entries ADD COLUMN calories_kcal INTEGER")
    if "calories_are_estimate" not in columns:
        conn.execute(
            "ALTER TABLE session_cardio_entries ADD COLUMN calories_are_estimate INTEGER NOT NULL DEFAULT 1"
        )


def _migrate_v50_to_v51(conn: sqlite3.Connection) -> None:
    """Adds Player-confirmed Movement restrictions to the Training profile (#522)."""
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='user_profile'"
    ).fetchone():
        return
    columns = {row[1] for row in conn.execute("PRAGMA table_info(user_profile)")}
    if "movement_restrictions_json" not in columns:
        conn.execute("ALTER TABLE user_profile ADD COLUMN movement_restrictions_json TEXT NOT NULL DEFAULT '[]'")


def _migrate_v51_to_v52(conn: sqlite3.Connection) -> None:
    """Keeps deleted chat injury source keys consumed (#551)."""
    conn.execute(DELETED_INJURY_SOURCE_EVENTS_DDL)


def _migrate_v52_to_v53(conn: sqlite3.Connection) -> None:
    """Persists the elapsed duration captured when a workout is finished (#561)."""
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "workout_sessions" not in tables:
        return
    columns = {row[1] for row in conn.execute("PRAGMA table_info(workout_sessions)")}
    if "duration_seconds" not in columns:
        conn.execute(
            "ALTER TABLE workout_sessions ADD COLUMN duration_seconds INTEGER "
            "CHECK (duration_seconds IS NULL OR duration_seconds BETWEEN 1 AND 86400)"
        )


def _migrate_v53_to_v54(conn: sqlite3.Connection) -> None:
    for statement in FOOD_LOG_DDL:
        conn.execute(statement)


def _migrate_v54_to_v55(conn: sqlite3.Connection) -> None:
    for statement in PERSONAL_FOODS_DDL:
        conn.execute(statement)


def _migrate_v55_to_v56(conn: sqlite3.Connection) -> None:
    """An empty slot: the meal setup change it was reserved for landed after chat search, as v59."""


def _migrate_v56_to_v57(conn: sqlite3.Connection) -> None:
    from database.ledger.chat import _chat_search_text

    for statement in CHAT_HISTORY_FTS_DDL:
        conn.execute(statement)
    conn.execute("DELETE FROM chat_history_fts")
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "chat_history" not in tables:
        return
    rows = conn.execute("SELECT id, role, content FROM chat_history").fetchall()
    conn.executemany(
        "INSERT INTO chat_history_fts (message_id, search_text) VALUES (?, ?)",
        [
            (row[0], search_text)
            for row in rows
            if (search_text := _chat_search_text(row[1], row[2])) is not None
        ],
    )


@dataclass(frozen=True)
class _JsonMigrationTarget:
    table: str
    column: str
    where: str = ""
    params: tuple = ()
    string_list: bool = False


def _migrate_legacy_muscle_json(
    conn: sqlite3.Connection, target: _JsonMigrationTarget
) -> None:
    if not _ledger_table_exists(conn, target.table):
        return
    columns = {row[1] for row in conn.execute(f"PRAGMA table_info({target.table})")}
    if target.column not in columns:
        return
    suffix = f" WHERE {target.where}" if target.where else ""
    rows = conn.execute(
        f"SELECT rowid, {target.column} FROM {target.table}{suffix}", target.params
    ).fetchall()
    for rowid, raw_json in rows:
        if raw_json is None:
            continue
        stored_value = json.loads(raw_json)
        migrated_value, has_changes = replace_legacy_back_muscle(
            stored_value, string_list=target.string_list
        )
        if has_changes:
            conn.execute(
                f"UPDATE {target.table} SET {target.column} = ? WHERE rowid = ?",
                (json.dumps(migrated_value, ensure_ascii=False, separators=(",", ":")), rowid),
            )


def _migrate_v57_to_v58(conn: sqlite3.Connection) -> None:
    """Splits the old combined region; ambiguous saved values move to lats."""
    for target in (
        _JsonMigrationTarget("user_profile", "weak_points_json"),
        _JsonMigrationTarget("volume_reviews", "payload_json"),
        _JsonMigrationTarget("training_programs", "program_rationale_json"),
        _JsonMigrationTarget("program_drafts", "draft_json"),
        _JsonMigrationTarget(
            "assistant_goal_weak_point_pending", "muscles_json",
            "kind != 'movement_restriction'", string_list=True,
        ),
        _JsonMigrationTarget(
            "intake_answers", "value", "field = ?", ("weak_points",)
        ),
    ):
        _migrate_legacy_muscle_json(conn, target)
    if _ledger_table_exists(conn, "program_days"):
        conn.execute(
            "UPDATE program_days SET day_name = 'Chest, Lats & Traps' "
            "WHERE lower(trim(day_name)) IN ('chest & back', 'chest and back')"
        )


def _migrate_v58_to_v59(conn: sqlite3.Connection) -> None:
    for statement in MEAL_SETUP_DDL:
        conn.execute(statement)


def _migrate_v59_to_v60(conn: sqlite3.Connection) -> None:
    if _ledger_table_exists(conn, "nutrition_plan_versions"):
        columns = {column[1] for column in conn.execute("PRAGMA table_info(nutrition_plan_versions)")}
        if "meals_json" not in columns:
            conn.execute("ALTER TABLE nutrition_plan_versions ADD COLUMN meals_json TEXT")


def _migrate_v60_to_v61(conn: sqlite3.Connection) -> None:
    from database.ledger.nutrition_drafts import NUTRITION_DRAFTS_DDL

    conn.execute(NUTRITION_DRAFTS_DDL)


def _migrate_v61_to_v62(conn: sqlite3.Connection) -> None:
    from database.ledger.nutrition import NUTRITION_MEAL_GENERATION_CACHE_DDL

    conn.execute(NUTRITION_MEAL_GENERATION_CACHE_DDL)


def _migrate_v62_to_v63(conn: sqlite3.Connection) -> None:
    """Adds assistant reply feedback storage (issue #748).

    Ledgers may predate ``chat_history`` entirely (it is provisioned with the
    baseline schema), so the table is created when missing and only altered
    when it already exists — the same absent-table tolerance as v56's FTS
    migration.
    """
    from database.ledger.assistant_feedback import ASSISTANT_FEEDBACK_DDL

    for statement in CHAT_HISTORY_LEDGER_DDL:
        conn.execute(statement)
    columns = {
        str(row[1]) for row in conn.execute("PRAGMA table_info(chat_history)").fetchall()
    }
    for column, declaration in (
        ("reply_language", "TEXT"),
        ("assistant_route", "TEXT"),
        ("assistant_model", "TEXT"),
        ("assistant_prompt_version", "TEXT"),
    ):
        if column not in columns:
            conn.execute(f"ALTER TABLE chat_history ADD COLUMN {column} {declaration}")
    for statement in ASSISTANT_FEEDBACK_DDL:
        conn.execute(statement)


def _migrate_v63_to_v64(conn: sqlite3.Connection) -> None:
    """Stores the Player's planned-meal switch (issue #737)."""
    from database.ledger.nutrition import NUTRITION_MEAL_PREFERENCE_DDL

    conn.execute(NUTRITION_MEAL_PREFERENCE_DDL)
    if not _ledger_table_exists(conn, "nutrition_plan_versions"):
        return
    for row in conn.execute(
        "SELECT meals_json FROM nutrition_plan_versions "
        "WHERE author='Player' AND meals_json IS NOT NULL ORDER BY id DESC"
    ):
        payload = json.loads(row[0])
        enabled = payload.get("enabled")
        if isinstance(enabled, bool):
            conn.execute(
                "INSERT OR IGNORE INTO nutrition_meal_preference(id,enabled,updated_at) VALUES(1,?,?)",
                (int(enabled), datetime.now(UTC).isoformat(timespec="microseconds")),
            )
            break


def _migrate_v64_to_v65(conn: sqlite3.Connection) -> None:
    """Adds Discord delivery state for 👎 feedback rows (issue #764).

    The v64 ledger is guaranteed to have the feedback table (v62→v63 created
    it), but the columns are added only when missing, mirroring the tolerant
    pattern above.
    """
    from database.ledger.assistant_feedback import ASSISTANT_FEEDBACK_DDL

    for statement in ASSISTANT_FEEDBACK_DDL:
        conn.execute(statement)
    columns = {
        str(row[1]) for row in conn.execute("PRAGMA table_info(assistant_reply_feedback)")
    }
    for column, declaration in (
        ("vote_notified_at", "TEXT"),
        ("vote_redact_terms_json", "TEXT"),
        ("delivery_claimed_at", "TEXT"),
    ):
        if column not in columns:
            conn.execute(f"ALTER TABLE assistant_reply_feedback ADD COLUMN {column} {declaration}")
    # Pre-existing 👎 feedback was given under a policy that shared only
    # reports with the owner (policy 1.13), so it must never be sent
    # retroactively once the upgrade makes 👎 sends possible: stamp every old
    # row as already notified. Rows created after the migration behave as
    # designed (issue #764).
    conn.execute(
        "UPDATE assistant_reply_feedback SET vote_notified_at = ? "
        "WHERE vote_notified_at IS NULL",
        (datetime.now(UTC).isoformat(),),
    )


def _migrate_v65_to_v66(conn: sqlite3.Connection) -> None:
    """Adds XP awards and processed-session marks (issues #743, #795).

    The tables start empty: existing workouts are awarded lazily on the next
    read or commit, because excluding imported history needs the catalog's
    import record, which a ledger migration cannot read.
    """
    from database.ledger.xp import XP_DDL

    for statement in XP_DDL:
        conn.execute(statement)


def _migrate_v66_to_v67(conn: sqlite3.Connection) -> None:
    """Adds past preferred names for report redaction (issue #838).

    Starts empty: names replaced before this version were never recorded.
    """
    from database.ledger.assistant_feedback import PREFERRED_NAME_HISTORY_DDL

    for statement in PREFERRED_NAME_HISTORY_DDL:
        conn.execute(statement)


def _migrate_v67_to_v68(conn: sqlite3.Connection) -> None:
    """Adds confirmed Player facts and the one pending fact offer (#899). Starts empty."""
    for statement in PLAYER_FACTS_DDL:
        conn.execute(statement)


def _migrate_v68_to_v69(conn: sqlite3.Connection) -> None:
    """Adds supplements and their daily doses (#975). Starts empty."""
    for statement in SUPPLEMENTS_DDL:
        conn.execute(statement)


def _migrate_v69_to_v70(conn: sqlite3.Connection) -> None:
    """Adds the chat photo count and body composition tests (issue #901).

    ``body_composition_tests`` starts empty. The photo count starts at zero for every row.

    Photos themselves are never stored — not in the ledger, on disk, in logs,
    Sentry, analytics or inference metrics; only how many a user message
    carried. Ledgers at v69 already have ``chat_history`` (v62→v63 created it),
    but the column is added only when missing, mirroring the tolerant pattern
    above.
    """
    columns = {
        str(row[1]) for row in conn.execute("PRAGMA table_info(chat_history)").fetchall()
    }
    if columns and "photo_count" not in columns:
        # No columns means no chat_history yet; its later creation includes the column.
        conn.execute("ALTER TABLE chat_history ADD COLUMN photo_count INTEGER NOT NULL DEFAULT 0")
    for statement in BODY_COMPOSITION_DDL:
        conn.execute(statement)


def _migrate_v70_to_v71(conn: sqlite3.Connection) -> None:
    """Adds the Player's own food prices, overriding the MAYOS list (#978). Starts empty."""
    from database.ledger.food_prices import FOOD_PRICE_OVERRIDES_DDL

    for statement in FOOD_PRICE_OVERRIDES_DDL:
        conn.execute(statement)


def _migrate_v71_to_v72(conn: sqlite3.Connection) -> None:
    """Adds self-coach slip alert episodes (issue #741, ADR 127).

    Starts empty: alerts open from the next evaluation after the upgrade.
    """
    from database.ledger.self_alerts import SELF_ALERTS_DDL

    for statement in SELF_ALERTS_DDL:
        conn.execute(statement)


def _migrate_v72_to_v73(conn: sqlite3.Connection) -> None:
    """Adds structured reply actions on stored assistant messages (issue #1013).

    Ledgers at v72 already have ``chat_history`` (v62→v63 created it),
    but the column is added only when missing, mirroring v69→v70.
    Pre-existing rows keep ``NULL`` so history reads can synthesize actions from
    legacy hidden markers; new assistant turns store JSON (``[]`` when empty).
    """
    columns = {
        str(row[1]) for row in conn.execute("PRAGMA table_info(chat_history)").fetchall()
    }
    if columns and "actions_json" not in columns:
        # No columns means no chat_history yet; its later creation includes the column.
        conn.execute("ALTER TABLE chat_history ADD COLUMN actions_json TEXT")


#: Intake choice columns (#1037). Older accounts keep NULL: their free-text
#: answers stay the source, and no new question is asked of them.
INTAKE_CHOICE_COLUMNS = (
    ("birthday", "TEXT"),
    ("training_experience", "TEXT"),
    ("session_minutes", "INTEGER"),
    ("stress_level", "TEXT"),
    ("sleep_hours", "TEXT"),
    ("injury_areas_json", "TEXT"),
)


def _migrate_v73_to_v74(conn: sqlite3.Connection) -> None:
    """Adds the intake choice answers to the Training profile (#1037)."""
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='user_profile'"
    ).fetchone():
        return
    columns = {row[1] for row in conn.execute("PRAGMA table_info(user_profile)")}
    for name, kind in INTAKE_CHOICE_COLUMNS:
        if name not in columns:
            conn.execute(f"ALTER TABLE user_profile ADD COLUMN {name} {kind}")



def _migrate_v74_to_v75(conn: sqlite3.Connection) -> None:
    """Adds the Player's exercises to skip to the Training profile (#1039). Starts empty."""
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='user_profile'"
    ).fetchone():
        return
    columns = {row[1] for row in conn.execute("PRAGMA table_info(user_profile)")}
    if "skipped_exercises_json" not in columns:
        conn.execute("ALTER TABLE user_profile ADD COLUMN skipped_exercises_json TEXT")


def _migrate_v75_to_v76(conn: sqlite3.Connection) -> None:
    """Adds the sign-up injury follow-up rows (#1038). Starts empty."""
    from database.ledger.injury_followup import INJURY_FOLLOWUP_DDL

    for statement in INJURY_FOLLOWUP_DDL:
        conn.execute(statement)


def _migrate_v76_to_v77(conn: sqlite3.Connection) -> None:
    """Adds the physique photo notes (#1025). Starts empty."""
    from database.ledger.physique_notes import PHYSIQUE_NOTES_DDL

    for statement in PHYSIQUE_NOTES_DDL:
        conn.execute(statement)


def _migrate_v77_to_v78(conn: sqlite3.Connection) -> None:
    """Adds the saved health conditions (#1061). Starts empty."""
    from database.ledger.health_conditions import HEALTH_CONDITIONS_DDL

    for statement in HEALTH_CONDITIONS_DDL:
        conn.execute(statement)


def _migrate_v78_to_v79(conn: sqlite3.Connection) -> None:
    """Adds the one-time hosted chat consent row. Starts empty."""
    from database.ledger.chat_consent import CHAT_CONSENT_DDL

    for statement in CHAT_CONSENT_DDL:
        conn.execute(statement)


def _migrate_v79_to_v80(conn: sqlite3.Connection) -> None:
    """Adds Nutrition day-type overrides and the training-days prompt flag (#1155)."""
    from database.ledger.nutrition_day_type import NUTRITION_DAY_TYPE_DDL

    for statement in NUTRITION_DAY_TYPE_DDL:
        conn.execute(statement)


def _migrate_v80_to_v81(conn: sqlite3.Connection) -> None:
    """Adds Nutrition today-only Food swap overlays (#1156)."""
    from database.ledger.nutrition_today_swaps import NUTRITION_TODAY_SWAPS_DDL

    for statement in NUTRITION_TODAY_SWAPS_DDL:
        conn.execute(statement)


def _migrate_v81_to_v82(conn: sqlite3.Connection) -> None:
    """Adds Shopping list tables and price basis column on food_price_overrides (#1157)."""
    from database.ledger.food_prices import FOOD_PRICE_OVERRIDES_DDL
    from database.ledger.shopping_list import SHOPPING_LIST_DDL

    for statement in SHOPPING_LIST_DDL:
        conn.execute(statement)

    columns = {
        str(row[1])
        for row in conn.execute("PRAGMA table_info(food_price_overrides)").fetchall()
    }
    if not columns:
        for statement in FOOD_PRICE_OVERRIDES_DDL:
            conn.execute(statement)
    elif "basis" not in columns:
        conn.execute(
            "ALTER TABLE food_price_overrides ADD COLUMN basis TEXT NOT NULL DEFAULT 'plan' "
            "CHECK (basis IN ('plan', 'bought'))"
        )


def _migrate_v82_to_v83(conn: sqlite3.Connection) -> None:
    """Adds moved_to date column on training_pauses for moved workouts (#1196)."""
    columns = {
        str(row[1])
        for row in conn.execute("PRAGMA table_info(training_pauses)").fetchall()
    }
    if columns and "moved_to" not in columns:
        conn.execute("ALTER TABLE training_pauses ADD COLUMN moved_to TEXT")


def _migrate_v83_to_v84(conn: sqlite3.Connection) -> None:
    """Adds the weekly food budget, the Low budget button and their cached minimums (#1192)."""
    from database.ledger.nutrition_budget import NUTRITION_BUDGET_DDL

    for statement in NUTRITION_BUDGET_DDL:
        conn.execute(statement)


def _migrate_v84_to_v85(conn: sqlite3.Connection) -> None:
    """Adds the Player's "No" to the better meals offer (#1159)."""
    from database.ledger.nutrition_meal_offer import NUTRITION_MEAL_OFFER_DDL

    for statement in NUTRITION_MEAL_OFFER_DDL:
        conn.execute(statement)


def _migrate_v85_to_v86(conn: sqlite3.Connection) -> None:
    """Adds planned meals a Player changed for one day (#1271)."""
    from database.ledger.nutrition_today_meals import NUTRITION_TODAY_MEALS_DDL

    for statement in NUTRITION_TODAY_MEALS_DDL:
        conn.execute(statement)


def _migrate_v86_to_v87(conn: sqlite3.Connection) -> None:
    """Records which Program versions continue the same Training block (#1287).

    Versions saved before this start their own block, as they did until now.
    """
    columns = {row[1] for row in conn.execute("PRAGMA table_info(training_programs)")}
    if columns and "continues_block" not in columns:
        conn.execute(
            "ALTER TABLE training_programs ADD COLUMN continues_block INTEGER NOT NULL DEFAULT 0"
        )


def _migrate_v87_to_v88(conn: sqlite3.Connection) -> None:
    """Adds the level from the level check and the start of an easier start (#1289).

    Both start empty: an empty level means the training years decide it, so every
    Player keeps the level they had.
    """
    columns = {row[1] for row in conn.execute("PRAGMA table_info(user_profile)")}
    for name in ("experience_level", "level_return_started_at"):
        if columns and name not in columns:
            conn.execute(f"ALTER TABLE user_profile ADD COLUMN {name} TEXT")


def _migrate_v88_to_v89(conn: sqlite3.Connection) -> None:
    """Adds the walk steps and how each cardio session felt (#1337)."""
    from database.ledger.cardio_steps import CARDIO_STEPS_DDL

    for statement in CARDIO_STEPS_DDL:
        conn.execute(statement)


def _migrate_v89_to_v90(conn: sqlite3.Connection) -> None:
    """Lets the XP awards hold comeback XP and gives the awards missed so far (#1372).

    The kind list refused ``comeback`` without an error from 2026-12-05 on. The
    values are written out here so a later rule change cannot alter this step.
    """
    from database.ledger.xp import XP_DDL

    had_awards = conn.execute(
        "SELECT 1 FROM main.sqlite_master WHERE type='table' AND name='xp_awards'"
    ).fetchone()
    if had_awards:
        conn.execute("DROP INDEX IF EXISTS idx_xp_awards_session_kind")
        conn.execute("DROP INDEX IF EXISTS idx_xp_awards_week_kind")
        conn.execute("DROP INDEX IF EXISTS idx_xp_awards_once_kind")
        conn.execute("ALTER TABLE xp_awards RENAME TO xp_awards_v89")
    for statement in XP_DDL:
        conn.execute(statement)
    if had_awards:
        conn.execute(
            "INSERT INTO xp_awards(id, kind, xp, session_id, week_start, created_at)"
            " SELECT id, kind, xp, session_id, week_start, created_at FROM xp_awards_v89 ORDER BY id"
        )
        conn.execute("DROP TABLE xp_awards_v89")

    # The live rule: only workouts processed before this one count as earlier.
    counted: list[date] = []
    for session_id, session_date, processed_at in conn.execute(
        "SELECT session_id, session_date, processed_at FROM xp_sessions WHERE counted = 1 ORDER BY rowid"
    ).fetchall():
        day = date.fromisoformat(str(session_date)[:10])
        earlier = [value for value in counted if value < day]
        if day >= date(2026, 12, 5) and earlier and (day - max(earlier)).days >= 7:
            conn.execute(
                "INSERT INTO xp_awards(kind, xp, session_id, created_at)"
                " VALUES ('comeback', 50, ?, ?) ON CONFLICT DO NOTHING",
                (session_id, processed_at),
            )
        counted.append(day)


def _migrate_v90_to_v91(conn: sqlite3.Connection) -> None:
    """Adds the Training style and Hybrid cardio days (#1339); empty means never asked."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(user_profile)")}
    for name, kind in (("training_style", "TEXT"), ("hybrid_cardio_days", "INTEGER")):
        if columns and name not in columns:
            conn.execute(f"ALTER TABLE user_profile ADD COLUMN {name} {kind}")


def get_ledger_schema_version(conn: sqlite3.Connection) -> int:
    """Reads the current user_version PRAGMA from the SQLite connection."""
    cursor = conn.cursor()
    cursor.execute("PRAGMA user_version;")
    row = cursor.fetchone()
    return int(row[0]) if row else 0


def set_ledger_schema_version(conn: sqlite3.Connection, version: int) -> None:
    """Sets the user_version PRAGMA integer."""
    conn.execute(f"PRAGMA user_version = {int(version)};")


def create_atomic_backup(
    conn: sqlite3.Connection,
    backup_path: Path,
) -> Path:
    """Creates a consistent, online point-in-time snapshot using the SQLite backup API.

    Safely drains WAL pages into the target file without taking the database offline.
    """
    backup_path.parent.mkdir(parents=True, exist_ok=True)

    dest_conn = sqlite3.connect(str(backup_path))
    try:
        conn.backup(dest_conn)
    finally:
        dest_conn.close()

    logger.info(f"Atomic snapshot created: {backup_path.name}")
    return backup_path


def restore_atomic_backup(
    backup_path: Path,
    target_conn: sqlite3.Connection,
) -> None:
    """Restores database state from a backup snapshot into an active SQLite connection."""
    if not backup_path.is_file():
        raise FileNotFoundError(f"Backup snapshot not found: {backup_path}")

    src_conn = sqlite3.connect(str(backup_path))
    try:
        src_conn.backup(target_conn)
    finally:
        src_conn.close()

    # Restored counters can collide with process-cache entries for different
    # content. Give this restored database a fresh revision generation.
    has_revision = target_conn.execute(
        "SELECT 1 FROM main.sqlite_master WHERE type='table' AND name='program_revision'"
    ).fetchone()
    if has_revision:
        from database.program_cache import rotate_revision

        rotate_revision(target_conn, "main")
        target_conn.commit()

    logger.warning(f"Database successfully restored from snapshot: {backup_path.name}")


def prune_ledger_backups(ledger_backup_dir: Path, max_rolling: int = 3) -> None:
    """Enforces the 3+1 retention policy:

    - Keeps all immutable pre-migration snapshots (*_pre_v*).
    - Retains only the most recent `max_rolling` (default: 3) automated snapshots.
    """
    if not ledger_backup_dir.is_dir():
        return

    rolling_snapshots = []
    for f in ledger_backup_dir.glob("*.db"):
        if "_pre_v" not in f.name:
            rolling_snapshots.append(f)

    # Sort ascending by modification time (oldest first)
    rolling_snapshots.sort(key=lambda p: p.stat().st_mtime)

    # Prune oldest if exceeding retention
    while len(rolling_snapshots) > max_rolling:
        oldest = rolling_snapshots.pop(0)
        try:
            oldest.unlink()
            logger.info(f"Pruned expired rolling snapshot: {oldest.name}")
        except OSError as e:
            logger.warning(f"Failed to prune snapshot {oldest}: {e}")


def _migrate_v91_to_v92(conn: sqlite3.Connection) -> None:
    """Adds the facts chat saved by itself, with Undo, and the Player's switch (#1341). Starts empty."""
    from database.ledger.fact_updates import FACT_UPDATES_DDL

    for statement in FACT_UPDATES_DDL:
        conn.execute(statement)


def _migrate_v92_to_v93(conn: sqlite3.Connection) -> None:
    """Adds what a yes to a food allergy in chat does to the meals (#1377). Empty for earlier lines."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(player_fact_updates)")}
    if "meal_change_json" not in columns:
        conn.execute("ALTER TABLE player_fact_updates ADD COLUMN meal_change_json TEXT")


# ---------------------------------------------------------------------------
# Migration Registry & Upgrade Handlers
# ---------------------------------------------------------------------------

MigrationCallable = Callable[[sqlite3.Connection], None]

# Migration map: from_version -> migration function to reach (from_version + 1)
# Example: 1: migrate_v1_to_v2
MIGRATION_REGISTRY: dict[int, MigrationCallable] = {
    1: _migrate_v1_to_v2,
    2: _migrate_v2_to_v3,
    3: _migrate_v3_to_v4,
    4: _migrate_v4_to_v5,
    5: _migrate_v5_to_v6,
    6: _migrate_v6_to_v7,
    7: _migrate_v7_to_v8,
    8: _migrate_v8_to_v9,
    9: _migrate_v9_to_v10,
    10: _migrate_v10_to_v11,
    11: _migrate_v11_to_v12,
    12: _migrate_v12_to_v13,
    13: _migrate_v13_to_v14,
    14: _migrate_v14_to_v15,
    15: _migrate_v15_to_v16,
    16: _migrate_v16_to_v17,
    17: _migrate_v17_to_v18,
    18: _migrate_v18_to_v19,
    19: _migrate_v19_to_v20,
    20: _migrate_v20_to_v21,
    21: _migrate_v21_to_v22,
    22: _migrate_v22_to_v23,
    23: _migrate_v23_to_v24,
    24: _migrate_v24_to_v25,
    25: _migrate_v25_to_v26,
    26: _migrate_v26_to_v27,
    27: _migrate_v27_to_v28,
    28: _migrate_v28_to_v29,
    29: _migrate_v29_to_v30,
    30: _migrate_v30_to_v31,
    31: _migrate_v31_to_v32,
    32: _migrate_v32_to_v33,
    33: _migrate_v33_to_v34,
    34: _migrate_v34_to_v35,
    35: _migrate_v35_to_v36,
    36: _migrate_v36_to_v37,
    37: _migrate_v37_to_v38,
    38: _migrate_v38_to_v39,
    39: _migrate_v39_to_v40,
    40: _migrate_v40_to_v41,
    41: _migrate_v41_to_v42,
    42: _migrate_v42_to_v43,
    43: _migrate_v43_to_v44,
    44: _migrate_v44_to_v45,
    45: _migrate_v45_to_v46,
    46: _migrate_v46_to_v47,
    47: _migrate_v47_to_v48,
    48: _migrate_v48_to_v49,
    49: _migrate_v49_to_v50,
    50: _migrate_v50_to_v51,
    51: _migrate_v51_to_v52,
    52: _migrate_v52_to_v53,
    53: _migrate_v53_to_v54,
    54: _migrate_v54_to_v55,
    55: _migrate_v55_to_v56,
    56: _migrate_v56_to_v57,
    57: _migrate_v57_to_v58,
    58: _migrate_v58_to_v59,
    59: _migrate_v59_to_v60,
    60: _migrate_v60_to_v61,
    61: _migrate_v61_to_v62,
    62: _migrate_v62_to_v63,
    63: _migrate_v63_to_v64,
    64: _migrate_v64_to_v65,
    65: _migrate_v65_to_v66,
    66: _migrate_v66_to_v67,
    67: _migrate_v67_to_v68,
    68: _migrate_v68_to_v69,
    69: _migrate_v69_to_v70,
    70: _migrate_v70_to_v71,
    71: _migrate_v71_to_v72,
    72: _migrate_v72_to_v73,
    73: _migrate_v73_to_v74,
    74: _migrate_v74_to_v75,
    75: _migrate_v75_to_v76,
    76: _migrate_v76_to_v77,
    77: _migrate_v77_to_v78,
    78: _migrate_v78_to_v79,
    79: _migrate_v79_to_v80,
    80: _migrate_v80_to_v81,
    81: _migrate_v81_to_v82,
    82: _migrate_v82_to_v83,
    83: _migrate_v83_to_v84,
    84: _migrate_v84_to_v85,
    85: _migrate_v85_to_v86,
    86: _migrate_v86_to_v87,
    87: _migrate_v87_to_v88,
    88: _migrate_v88_to_v89,
    89: _migrate_v89_to_v90,
    90: _migrate_v90_to_v91,
    91: _migrate_v91_to_v92,
    92: _migrate_v92_to_v93,
}


def _snapshot_before_update(conn: sqlite3.Connection, snapshot_path: Path) -> None:
    """Saves the ledger as it was before the update ``conn`` has locked.

    SQLite can't back up through a connection that holds a write transaction, so
    a second connection reads the last committed state. The write lock keeps every
    other writer out, so that state is the one the update starts from.
    """
    ledger_path = next(row[2] for row in conn.execute("PRAGMA database_list") if row[1] == "main")
    reader = sqlite3.connect(ledger_path)
    try:
        create_atomic_backup(reader, snapshot_path)
    finally:
        reader.close()


def _is_in_memory(conn: sqlite3.Connection) -> bool:
    return not next(row[2] for row in conn.execute("PRAGMA database_list") if row[1] == "main")


def _refuse_newer_ledger(username: str, version: int, target_version: int) -> None:
    if version > target_version:
        raise RuntimeError(
            f"User ledger '{username}' has schema version {version}, which is "
            f"newer than the engine's target version {target_version}. Please update Mayos."
        )


def apply_lazy_migrations(
    conn: sqlite3.Connection,
    username: str,
    ledgers_dir: Path,
    backups_dir: Path,
    target_version: int = CURRENT_LEDGER_SCHEMA_VERSION,
) -> None:
    """Evaluates and executes lazy migrations on the mounted ledger.

    Execution Flow:
    1. Check PRAGMA user_version without a lock; a current ledger stops here.
    2. If version == 0 and empty, the caller initializes baseline schema.
    3. Otherwise take the ledger's write lock and read the version again: another
       connection or process may have updated the ledger in between (#1308).
    4. If version == 0 and tables exist (pre-migration legacy DB), treat it as v1.
    5. If version < target_version, snapshot the DB, run sequential migrations and
       update user_version, all in the locked transaction.
    6. If an error occurs, roll the transaction back. The snapshot is never copied
       over the ledger: another connection may have changed it since.
    """
    current_version = get_ledger_schema_version(conn)
    if current_version == target_version:
        return
    _refuse_newer_ledger(username, current_version, target_version)
    if current_version == 0 and not conn.execute(
        "SELECT 1 FROM main.sqlite_master WHERE type='table' AND name='user_profile'"
    ).fetchone():
        # Fresh database: caller will provision the baseline schema
        return

    def snapshot_path(version: int) -> Path:
        timestamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        return backups_dir / username / f"{username}_pre_v{version}_to_v{target_version}_{timestamp}.db"

    in_memory = _is_in_memory(conn)
    if in_memory:
        # Only this connection can see it, so nothing can change before the lock.
        create_atomic_backup(conn, snapshot_path(current_version or 1))

    conn.execute("BEGIN IMMEDIATE;")
    try:
        locked_version = get_ledger_schema_version(conn)
        if locked_version == target_version:
            conn.rollback()
            return
        _refuse_newer_ledger(username, locked_version, target_version)
        step_version = locked_version or 1
        if not in_memory:
            _snapshot_before_update(conn, snapshot_path(step_version))
    except Exception:
        conn.rollback()
        raise

    try:
        while step_version < target_version:
            if step_version not in MIGRATION_REGISTRY:
                raise NotImplementedError(
                    f"Missing migration step from schema version {step_version} to {step_version + 1}."
                )
            logger.info(f"Applying migration v{step_version} -> v{step_version + 1} for '{username}'...")
            MIGRATION_REGISTRY[step_version](conn)
            step_version += 1

        set_ledger_schema_version(conn, target_version)
        conn.commit()
        logger.info(f"Successfully migrated '{username}' ledger to schema v{target_version}.")
    except Exception as exc:
        conn.rollback()
        logger.error(f"Migration failed for '{username}': {exc}. The update was rolled back.")
        raise RuntimeError(f"Database migration aborted and reverted for '{username}': {exc}") from exc
