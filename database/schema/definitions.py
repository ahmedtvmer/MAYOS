"""SchemaMixin (database split, #78).

Extracted from DatabaseManager; behaviour is unchanged.
"""

import json
from typing import Any

from agent.prompts import DEFAULT_ASSISTANT_STYLE
from database.exercise_library.curation import apply_exercise_curation
from database.food_library import seeding as food_library_seeding
from database.food_library.seeding import ensure_food_meal_limits_schema, ensure_food_search_schema
from database.migration_manager import CURRENT_LEDGER_SCHEMA_VERSION
from database.migration_manager import CHAT_HISTORY_FTS_DDL, CHAT_HISTORY_LEDGER_DDL, FOOD_LOG_DDL, MEAL_SETUP_DDL, PERSONAL_FOODS_DDL
from database.migration_manager import (
    ASSISTANT_GOAL_WEAK_POINT_PENDING_DDL,
    ASSISTANT_PREFERENCES_DDL,
    BODY_COMPOSITION_DDL,
    PLAYER_FACTS_DDL,
    PROGRAM_DESIGN_OFFER_DDL,
    SUPPLEMENTS_DDL,
)
from database.migration_manager import PROGRAM_EXERCISE_LOAD_COLUMN, PROGRAM_EXERCISE_SET_GROUPS_COLUMN
from database.migration_manager import VOLUME_REVIEWS_DDL
from database.migration_manager import EQUIPMENT_ACCESS_DDL
from database.migration_manager import CHECKPOINT_REVIEWS_DDL
from database.ledger.nutrition_drafts import NUTRITION_DRAFTS_DDL
from database.ledger.food_prices import FOOD_PRICE_OVERRIDES_DDL
from database.ledger.nutrition_budget import NUTRITION_BUDGET_DDL
from database.ledger.cardio_steps import CARDIO_STEPS_DDL
from database.ledger.fact_updates import FACT_UPDATES_DDL
from database.ledger.nutrition_meal_offer import NUTRITION_MEAL_OFFER_DDL
from database.ledger.nutrition import (
    NUTRITION_MEAL_GENERATION_CACHE_DDL,
    NUTRITION_MEAL_PREFERENCE_DDL,
)
from database.ledger.assistant_feedback import ASSISTANT_FEEDBACK_DDL, PREFERRED_NAME_HISTORY_DDL
from database.ledger.self_alerts import SELF_ALERTS_DDL
from database.ledger.injury_followup import INJURY_FOLLOWUP_DDL
from database.ledger.physique_notes import PHYSIQUE_NOTES_DDL
from database.ledger.health_conditions import HEALTH_CONDITIONS_DDL
from database.ledger.chat_consent import CHAT_CONSENT_DDL
from database.ledger.nutrition_day_type import NUTRITION_DAY_TYPE_DDL
from database.ledger.nutrition_today_meals import NUTRITION_TODAY_MEALS_DDL
from database.ledger.nutrition_today_swaps import NUTRITION_TODAY_SWAPS_DDL
from database.ledger.shopping_list import SHOPPING_LIST_DDL
from database.ledger.xp import XP_DDL
from database.ledger.push import PUSH_INTENTS_DDL
from database.migration_manager import DELOAD_CHOICES_DDL
from database.migration_manager import INTAKE_DDL
from database.migration_manager import INJURY_RECORDS_DDL
from database.migration_manager import EXERCISE_CLEARANCES_DDL
from database.migration_manager import ONBOARDING_ANALYTICS_DDL
from database.migration_manager import PERFORMED_DATE_CORRECTIONS_DDL
from database.migration_manager import PROGRAM_DRAFTS_DDL
from database.migration_manager import PROGRAM_WEEKS_DDL
from database.migration_manager import PROGRAM_VERSION_POSITIONS_DDL
from database.migration_manager import SESSION_CARDIO_DDL, SESSION_CARDIO_ENTRIES_DDL
from database.migration_manager import SESSION_WARMUP_SETS_DDL
from database.migration_manager import WEIGHT_HISTORY_DDL
from database.migration_manager import get_ledger_schema_version
from database.migration_manager import set_ledger_schema_version
from database.program_cache import ensure_revision_schema
from database.food_swap_requests import ensure_schema as ensure_food_swap_request_schema
from database.registry.nutrition_templates import NUTRITION_TEMPLATES_DDL

EMBEDDING_DIM = 384


class SchemaMixin:
    def _ensure_exercise_name_schema(self, curation_path=None) -> None:
        with self._catalog_lock, self.catalog_conn:
            self.catalog_conn.execute("""
                CREATE TABLE IF NOT EXISTS exercise_display_names (
                    exercise_id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    is_reviewed INTEGER NOT NULL DEFAULT 0 CHECK (is_reviewed IN (0, 1)),
                    FOREIGN KEY(exercise_id) REFERENCES exercises(id) ON DELETE CASCADE
                )
            """)
            display_name_columns = self._table_columns(
                self.catalog_conn.cursor(), "exercise_display_names"
            )
            if "is_reviewed" not in display_name_columns:
                self.catalog_conn.execute(
                    "ALTER TABLE exercise_display_names ADD COLUMN "
                    "is_reviewed INTEGER NOT NULL DEFAULT 0 CHECK (is_reviewed IN (0, 1))"
                )
            self.catalog_conn.execute("""
                CREATE TABLE IF NOT EXISTS exercise_aliases (
                    exercise_id TEXT NOT NULL,
                    alias TEXT NOT NULL,
                    normalized_alias TEXT NOT NULL,
                    PRIMARY KEY(exercise_id, normalized_alias),
                    FOREIGN KEY(exercise_id) REFERENCES exercises(id) ON DELETE CASCADE
                )
            """)
            self.catalog_conn.execute("""
                CREATE TABLE IF NOT EXISTS exercise_curated_fields (
                    exercise_id TEXT PRIMARY KEY,
                    primary_muscle TEXT,
                    primary_action TEXT,
                    secondary_actions TEXT NOT NULL DEFAULT '',
                    load_type TEXT,
                    hidden INTEGER NOT NULL DEFAULT 0 CHECK (hidden IN (0, 1)),
                    duplicate_of TEXT,
                    FOREIGN KEY(exercise_id) REFERENCES exercises(id) ON DELETE CASCADE
                )
            """)
            self.catalog_conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_exercise_alias_normalized
                ON exercise_aliases(normalized_alias)
            """)
            exercise_table_exists = self.catalog_conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'exercises'"
            ).fetchone()
            if exercise_table_exists is not None:
                apply_exercise_curation(
                    self.catalog_conn.cursor(),
                    self.curation_path if curation_path is None else curation_path,
                )
                # Same guard as the curation re-apply: only a real, initialized
                # catalog refreshes its Food library from the shipped inputs
                # (#844). Unchanged inputs do no work; missing inputs are a
                # logged warning, never a startup failure.
                food_library_seeding.refresh_catalog_food_library(self.catalog_conn)

    def create_catalog_schema(self, curation_path=None) -> None:
        with self._catalog_lock:
            cursor = self.catalog_conn.cursor()
            cursor.executescript(f"""
                PRAGMA foreign_keys = ON;
                CREATE TABLE IF NOT EXISTS exercises (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    body_part TEXT NOT NULL,
                    target_muscle TEXT NOT NULL,
                    equipment TEXT NOT NULL,
                    image_path TEXT,
                    gif_path TEXT,
                    instructions TEXT
                );
                CREATE TABLE IF NOT EXISTS exercise_secondary_muscles (
                    exercise_id TEXT NOT NULL,
                    muscle TEXT NOT NULL,
                    FOREIGN KEY(exercise_id) REFERENCES exercises(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS exercise_muscle_credits (
                    exercise_id TEXT NOT NULL,
                    muscle TEXT NOT NULL,
                    credit REAL NOT NULL CHECK (credit >= 0 AND credit <= 1),
                    is_primary INTEGER NOT NULL CHECK (is_primary IN (0, 1)),
                    source TEXT NOT NULL CHECK (source IN ('default', 'reviewed')),
                    PRIMARY KEY(exercise_id, muscle),
                    FOREIGN KEY(exercise_id) REFERENCES exercises(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS exercise_provenance (
                    exercise_id TEXT PRIMARY KEY,
                    provenance TEXT NOT NULL,
                    FOREIGN KEY(exercise_id) REFERENCES exercises(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS exercise_embedding_sources (
                    exercise_id TEXT PRIMARY KEY,
                    semantic_text TEXT NOT NULL,
                    FOREIGN KEY(exercise_id) REFERENCES exercises(id) ON DELETE CASCADE
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS vec_exercises USING vec0(
                    exercise_id INTEGER PRIMARY KEY,
                    embedding float[{EMBEDDING_DIM}] distance_metric=cosine
                );
                CREATE INDEX IF NOT EXISTS idx_secondary_muscles_ex ON exercise_secondary_muscles(exercise_id);
                CREATE INDEX IF NOT EXISTS idx_exercise_muscle_credits_ex ON exercise_muscle_credits(exercise_id);
            """)
            if self.catalog_conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='foods'"
            ).fetchone():
                ensure_food_meal_limits_schema(self.catalog_conn)
                ensure_food_search_schema(self.catalog_conn)
            self.catalog_conn.commit()
        self._ensure_exercise_name_schema(curation_path)
        # Outside the lock block: ensure_account_schema acquires _catalog_lock itself.
        self.ensure_account_schema()
        ensure_revision_schema(
            self.catalog_conn, "", ("exercises", "exercise_display_names", "coach_exercises")
        )
        self.catalog_conn.commit()

    def _create_ledger_schema_on(self, conn) -> None:
        cursor = conn.cursor()
        cursor.executescript("""
            PRAGMA foreign_keys = ON;
            CREATE TABLE IF NOT EXISTS user_profile (
                id INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1),
                gender TEXT DEFAULT 'male',
                sex_confirmed INTEGER NOT NULL DEFAULT 0,
                daily_activity TEXT,
                proportions TEXT NOT NULL,
                age INTEGER NOT NULL,
                weight_kg REAL NOT NULL,
                target_weight_kg REAL,
                height_cm REAL NOT NULL,
                rep_preference TEXT DEFAULT 'balanced',
                current_goal TEXT NOT NULL,
                long_term_goal TEXT NOT NULL,
                weekly_frequency INTEGER NOT NULL,
                training_age_years REAL NOT NULL,
                equipment_access TEXT NOT NULL,
                injuries_or_limitations TEXT DEFAULT 'None',
                stress_and_sleep TEXT NOT NULL,
                coach_tone TEXT DEFAULT '__DEFAULT_ASSISTANT_STYLE__',
                custom_instructions TEXT DEFAULT '',
                weak_points_json TEXT,
                movement_restrictions_json TEXT NOT NULL DEFAULT '[]',
                birthday TEXT,
                training_experience TEXT,
                session_minutes INTEGER,
                stress_level TEXT,
                sleep_hours TEXT,
                injury_areas_json TEXT,
                skipped_exercises_json TEXT,
                experience_level TEXT,
                level_return_started_at TEXT,
                training_style TEXT,
                hybrid_cardio_days INTEGER,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS nutrition_plan_versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                author TEXT NOT NULL,
                provenance TEXT NOT NULL,
                goal TEXT NOT NULL,
                goal_reason_data_json TEXT NOT NULL,
                intensity TEXT,
                daily_activity TEXT NOT NULL,
                targets_json TEXT NOT NULL,
                authority_assignment_id TEXT,
                meals_json TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS nutrition_screening (
                id INTEGER PRIMARY KEY CHECK(id=1),
                answers_json TEXT NOT NULL,
                answered_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS nutrition_adherence (
                entry_date TEXT PRIMARY KEY,
                value TEXT NOT NULL CHECK(value IN ('on_target', 'roughly', 'off')),
                source TEXT NOT NULL DEFAULT 'answered' CHECK(source IN ('answered', 'computed')),
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS water_log (
                entry_date TEXT PRIMARY KEY,
                glass_count INTEGER NOT NULL CHECK(glass_count BETWEEN 0 AND 30),
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS nutrition_goal_offer_dismissals (
                id INTEGER PRIMARY KEY CHECK(id=1),
                offer_key TEXT NOT NULL,
                dismissed_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS nutrition_goal_offer_snapshots (
                plan_version_id INTEGER PRIMARY KEY,
                profile_json TEXT NOT NULL,
                FOREIGN KEY(plan_version_id) REFERENCES nutrition_plan_versions(id)
            );
            CREATE TABLE IF NOT EXISTS nutrition_pace_proposals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                plan_version_id INTEGER NOT NULL,
                payload_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','accepted','kept','stale')),
                created_at TEXT NOT NULL,
                decided_at TEXT,
                decided_by TEXT,
                FOREIGN KEY(plan_version_id) REFERENCES nutrition_plan_versions(id)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_nutrition_pace_pending
                ON nutrition_pace_proposals(plan_version_id) WHERE status='pending';
            CREATE TABLE IF NOT EXISTS nutrition_pace_check_state (
                id INTEGER PRIMARY KEY CHECK(id=1),
                last_evaluated_on TEXT NOT NULL
            );
            CREATE TRIGGER IF NOT EXISTS nutrition_plan_versions_no_update
                BEFORE UPDATE ON nutrition_plan_versions BEGIN
                SELECT RAISE(ABORT, 'Nutrition plan versions are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS nutrition_plan_versions_no_delete
                BEFORE DELETE ON nutrition_plan_versions BEGIN
                SELECT RAISE(ABORT, 'Nutrition plan versions are immutable'); END;
            CREATE TABLE IF NOT EXISTS auth_credentials (
                id INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1),
                password_hash TEXT NOT NULL,
                token_version INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS training_programs (
                id TEXT PRIMARY KEY,
                program_name TEXT NOT NULL,
                name TEXT NOT NULL,
                split_type TEXT NOT NULL,
                weekly_frequency INTEGER NOT NULL,
                instructions TEXT DEFAULT '',
                is_active INTEGER DEFAULT 1,
                created_at TEXT NOT NULL,
                version INTEGER NOT NULL DEFAULT 0,
                published_by_coach_account_id TEXT,
                source_template_id TEXT,
                design_version INTEGER,
                program_rationale_json TEXT,
                continues_block INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS program_days (
                id TEXT PRIMARY KEY,
                program_id TEXT NOT NULL,
                week_id TEXT NOT NULL,
                day_name TEXT NOT NULL,
                day_order INTEGER NOT NULL,
                warmup_json TEXT,
                cardio TEXT,
                FOREIGN KEY(week_id) REFERENCES program_weeks(id) ON DELETE CASCADE,
                FOREIGN KEY(program_id) REFERENCES training_programs(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS program_exercises (
                id TEXT PRIMARY KEY,
                day_id TEXT NOT NULL,
                exercise_id TEXT NOT NULL,
                order_in_day INTEGER NOT NULL,
                slot_key TEXT,
                warmup_sets INTEGER DEFAULT 0,
                suggested_substitutes_json TEXT NOT NULL DEFAULT '[]',
                target_sets INTEGER NOT NULL,
                target_reps_min INTEGER NOT NULL,
                target_reps_max INTEGER NOT NULL,
                target_rpe REAL,
                rest_seconds INTEGER DEFAULT 120,
                tempo TEXT,
                __PROGRAM_EXERCISE_LOAD_COLUMN__,
                __PROGRAM_EXERCISE_SET_GROUPS_COLUMN__,
                notes TEXT,
                FOREIGN KEY(day_id) REFERENCES program_days(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_program_days_prog ON program_days(program_id);
            CREATE INDEX IF NOT EXISTS idx_program_ex_day ON program_exercises(day_id);

            CREATE TABLE IF NOT EXISTS workout_sessions (
                id TEXT PRIMARY KEY,
                session_date TEXT NOT NULL,
                split_name TEXT NOT NULL,
                started_at TEXT NOT NULL,
                completed_at TEXT,
                session_notes TEXT,
                readiness_score INTEGER CHECK(readiness_score BETWEEN 1 AND 5),
                coach_debrief TEXT,
                client_session_id TEXT,
                performed_timezone TEXT,
                program_version INTEGER,
                active_program_version_at_sync INTEGER,
                program_week_order INTEGER,
                program_day_order INTEGER,
                captured_at TEXT,
                uploaded_at TEXT,
                edited_at TEXT,
                duration_seconds INTEGER CHECK (duration_seconds IS NULL OR duration_seconds BETWEEN 1 AND 86400)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_workout_sessions_client
                ON workout_sessions(client_session_id) WHERE client_session_id IS NOT NULL;
            CREATE TABLE IF NOT EXISTS session_commits (
                client_session_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                response_json TEXT NOT NULL,
                committed_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS workout_sets (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                exercise_id TEXT NOT NULL,
                set_index INTEGER NOT NULL,
                weight_kg REAL NOT NULL,
                reps INTEGER NOT NULL,
                rpe REAL CHECK(rpe BETWEEN 1 AND 10),
                is_warmup INTEGER DEFAULT 0,
                logged_at TEXT NOT NULL,
                FOREIGN KEY(session_id) REFERENCES workout_sessions(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS session_divergences (
                session_id TEXT NOT NULL,
                exercise_id TEXT NOT NULL,
                exercise_name TEXT NOT NULL,
                kind TEXT NOT NULL CHECK (kind IN ('skipped', 'unplanned')),
                created_at TEXT NOT NULL,
                PRIMARY KEY (session_id, exercise_id, kind),
                FOREIGN KEY(session_id) REFERENCES workout_sessions(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS personal_records (
                id TEXT PRIMARY KEY,
                exercise_id TEXT NOT NULL,
                record_type TEXT NOT NULL CHECK (record_type IN ('max_weight', 'max_e1rm', 'most_reps')),
                reps INTEGER,
                value REAL NOT NULL,
                prev_value REAL,
                achieved_at TEXT NOT NULL,
                session_id TEXT,
                FOREIGN KEY(session_id) REFERENCES workout_sessions(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_pr_exercise ON personal_records(exercise_id, record_type);

            CREATE TABLE IF NOT EXISTS assistant_memory (
                key TEXT PRIMARY KEY CHECK (key = 'preferred_name'),
                value TEXT NOT NULL CHECK (length(value) BETWEEN 1 AND 60 AND length(trim(value)) > 0)
            );
            CREATE INDEX IF NOT EXISTS idx_sets_session ON workout_sets(session_id);
            CREATE INDEX IF NOT EXISTS idx_sets_exercise ON workout_sets(exercise_id);
            CREATE INDEX IF NOT EXISTS idx_sessions_date ON workout_sessions(session_date);

            CREATE TABLE IF NOT EXISTS training_schedules (
                id TEXT PRIMARY KEY,
                trainee_id TEXT NOT NULL,
                weekdays TEXT NOT NULL,
                timezone TEXT NOT NULL,
                effective_from TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_training_schedules_trainee
                ON training_schedules(trainee_id, effective_from);
            CREATE TABLE IF NOT EXISTS training_pauses (
                id TEXT PRIMARY KEY,
                trainee_id TEXT NOT NULL,
                starts_on TEXT NOT NULL,
                ends_on TEXT NOT NULL,
                created_at TEXT NOT NULL,
                moved_to TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_training_pauses_trainee ON training_pauses(trainee_id);

            CREATE TABLE IF NOT EXISTS engine_telemetry (
                id TEXT PRIMARY KEY,
                timestamp TEXT NOT NULL,
                route_intent TEXT NOT NULL,
                fast_path_latency_ms REAL,
                ttft_ms REAL,
                generation_ms REAL,
                token_count INTEGER,
                tps REAL,
                memory_rss_mb REAL
            );
            CREATE INDEX IF NOT EXISTS idx_telemetry_ts ON engine_telemetry(timestamp);

            CREATE TABLE IF NOT EXISTS onboarding_state (
                id INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1),
                intake_step INTEGER NOT NULL,
                is_complete INTEGER NOT NULL DEFAULT 0,
                profile_data TEXT,
                messages TEXT NOT NULL DEFAULT '[]',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS revoked_tokens (
                jti TEXT PRIMARY KEY,
                expires_at TEXT NOT NULL,
                revoked_at TEXT NOT NULL
            );
        """.replace("__DEFAULT_ASSISTANT_STYLE__", DEFAULT_ASSISTANT_STYLE)
        .replace("__PROGRAM_EXERCISE_LOAD_COLUMN__", PROGRAM_EXERCISE_LOAD_COLUMN)
        .replace("__PROGRAM_EXERCISE_SET_GROUPS_COLUMN__", PROGRAM_EXERCISE_SET_GROUPS_COLUMN) + "\n".join(
            f"{statement};"
            for statement in (
                *PERFORMED_DATE_CORRECTIONS_DDL,
                *INTAKE_DDL,
                *ONBOARDING_ANALYTICS_DDL,
                *SESSION_WARMUP_SETS_DDL,
                *SESSION_CARDIO_DDL,
                *SESSION_CARDIO_ENTRIES_DDL,
                *CARDIO_STEPS_DDL,
                *CHECKPOINT_REVIEWS_DDL,
                *DELOAD_CHOICES_DDL,
                *INJURY_RECORDS_DDL,
                *EXERCISE_CLEARANCES_DDL,
                *PROGRAM_DRAFTS_DDL,
                *PROGRAM_WEEKS_DDL,
                *PROGRAM_VERSION_POSITIONS_DDL,
                *WEIGHT_HISTORY_DDL,
                *FOOD_LOG_DDL,
                *PERSONAL_FOODS_DDL,
                *CHAT_HISTORY_LEDGER_DDL,
                *CHAT_HISTORY_FTS_DDL,
                *MEAL_SETUP_DDL,
                NUTRITION_DRAFTS_DDL,
                NUTRITION_MEAL_GENERATION_CACHE_DDL,
                PUSH_INTENTS_DDL,
                NUTRITION_MEAL_PREFERENCE_DDL,
                *EQUIPMENT_ACCESS_DDL,
                *ASSISTANT_PREFERENCES_DDL,
                *ASSISTANT_GOAL_WEAK_POINT_PENDING_DDL,
                *VOLUME_REVIEWS_DDL,
                *PROGRAM_DESIGN_OFFER_DDL,
                *ASSISTANT_FEEDBACK_DDL,
                *XP_DDL,
                *PREFERRED_NAME_HISTORY_DDL,
                *PLAYER_FACTS_DDL,
                *FACT_UPDATES_DDL,
                *SUPPLEMENTS_DDL,
                *BODY_COMPOSITION_DDL,
                *FOOD_PRICE_OVERRIDES_DDL,
                *SELF_ALERTS_DDL,
                *INJURY_FOLLOWUP_DDL,
                *PHYSIQUE_NOTES_DDL,
                *HEALTH_CONDITIONS_DDL,
                *CHAT_CONSENT_DDL,
                *NUTRITION_DAY_TYPE_DDL,
                *NUTRITION_TODAY_SWAPS_DDL,
                *SHOPPING_LIST_DDL,
                *NUTRITION_BUDGET_DDL,
                *NUTRITION_MEAL_OFFER_DDL,
                *NUTRITION_TODAY_MEALS_DDL,
            )
        ))
        ensure_revision_schema(
            conn,
            "main",
            ("training_programs", "program_weeks", "program_days", "program_exercises", "program_version_positions"),
        )
        if get_ledger_schema_version(conn) < CURRENT_LEDGER_SCHEMA_VERSION:
            set_ledger_schema_version(conn, CURRENT_LEDGER_SCHEMA_VERSION)
        conn.commit()

    def create_ledger_schema_on(self, conn) -> None:
        """Public form of :meth:`_create_ledger_schema_on` for off-store callers.

        The opt-in import materialises the current ledger schema on a migrated
        snapshot connection; it goes through this method rather than the private
        one so the store's schema rule stays owned here.
        """
        self._create_ledger_schema_on(conn)

    def ensure_account_schema(self) -> None:
        # Provisioned once at boot; guarded so the auth hot path never re-runs DDL.
        if getattr(self, "_account_schema_ready", False):
            return
        with self._catalog_lock:
            if getattr(self, "_account_schema_ready", False):
                return
            self._migrate_coach_alerts_shape()
            self.catalog_conn.executescript("""
                CREATE TABLE IF NOT EXISTS trainee_emails (
                    trainee_id TEXT PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE,
                    updated_at TEXT NOT NULL,
                    verified INTEGER NOT NULL DEFAULT 0 CHECK (verified IN (0, 1))
                );
                CREATE TABLE IF NOT EXISTS pending_recovery_emails (
                    account_id TEXT PRIMARY KEY,
                    email TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS password_reset_tokens (
                    token_hash TEXT PRIMARY KEY,
                    trainee_id TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    used_at TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_reset_tokens_trainee ON password_reset_tokens(trainee_id);
                CREATE TABLE IF NOT EXISTS email_verification_codes (
                    code_id TEXT PRIMARY KEY,
                    code_hash TEXT NOT NULL,
                    account_id TEXT NOT NULL,
                    address_hash TEXT NOT NULL,
                    purpose TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    used_at TEXT,
                    failed_attempts INTEGER NOT NULL DEFAULT 0 CHECK (failed_attempts BETWEEN 0 AND 5),
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_email_verification_account
                    ON email_verification_codes(account_id, purpose, created_at);
                CREATE INDEX IF NOT EXISTS idx_email_verification_hash
                    ON email_verification_codes(code_hash, account_id, purpose);
                CREATE TABLE IF NOT EXISTS password_reset_notice_limits (
                    email_hash TEXT PRIMARY KEY,
                    claimed_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS assistant_feedback_summary_weeks (
                    week_start TEXT PRIMARY KEY,
                    sent_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS account_login_failures (
                    account_id TEXT PRIMARY KEY,
                    failed_at TEXT NOT NULL,
                    failure_count INTEGER NOT NULL DEFAULT 0,
                    locked_until TEXT,
                    FOREIGN KEY(account_id) REFERENCES accounts(account_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS accounts (
                    account_id TEXT PRIMARY KEY,
                    username TEXT NOT NULL,
                    ledger_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    is_player INTEGER NOT NULL DEFAULT 1,
                    is_coach INTEGER NOT NULL DEFAULT 0,
                    session_epoch INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    deleted_at TEXT,
                    last_seen_at TEXT,
                    last_seen_build INTEGER,
                    display_language TEXT NOT NULL DEFAULT 'en' CHECK (display_language IN ('en', 'ar')),
                    tour_seen_version INTEGER NOT NULL DEFAULT 0,
                    tour_created_version INTEGER NOT NULL DEFAULT 0,
                    whats_new_seen_release INTEGER NOT NULL DEFAULT 0,
                    guides_seen INTEGER NOT NULL DEFAULT 0,
                    privacy_policy_version TEXT,
                    privacy_policy_accepted_at TEXT
                );
                -- One row per Account and one-off announcement, so a rerun skips
                -- Accounts that were already sent it (#880).
                CREATE TABLE IF NOT EXISTS announcement_deliveries (
                    account_id TEXT NOT NULL,
                    template TEXT NOT NULL,
                    sent_at TEXT NOT NULL,
                    PRIMARY KEY (account_id, template)
                );
                CREATE TABLE IF NOT EXISTS account_analytics_preferences (
                    account_id TEXT PRIMARY KEY,
                    analytics_allowed INTEGER NOT NULL DEFAULT 1
                        CHECK (analytics_allowed IN (0, 1))
                );
                -- Partial unique index: a username is unique among live accounts, so a
                -- deleted username can later be registered under a new immutable id.
                CREATE UNIQUE INDEX IF NOT EXISTS idx_accounts_active_username
                    ON accounts(username) WHERE deleted_at IS NULL;
                CREATE INDEX IF NOT EXISTS idx_accounts_ledger ON accounts(ledger_id);

                -- One immutable, privacy-safe acquisition snapshot per registered account.
                CREATE TABLE IF NOT EXISTS first_touch_acquisition (
                    account_id TEXT PRIMARY KEY,
                    utm_source TEXT,
                    utm_medium TEXT,
                    utm_campaign TEXT,
                    referrer_host TEXT,
                    referring_coach_id TEXT,
                    referred_at TEXT
                );

                -- No account foreign key: deletion events outlive the account they target.
                CREATE TABLE IF NOT EXISTS audit_log (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    action TEXT NOT NULL,
                    target_account_id TEXT,
                    source_ip TEXT,
                    reason TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_audit_log_created
                    ON audit_log(created_at DESC, id DESC);
                CREATE INDEX IF NOT EXISTS idx_audit_log_action_created
                    ON audit_log(action, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_audit_log_target_created
                    ON audit_log(target_account_id, created_at DESC);
                CREATE TRIGGER IF NOT EXISTS audit_log_no_update
                    BEFORE UPDATE ON audit_log
                    BEGIN SELECT RAISE(ABORT, 'audit log entries are immutable'); END;
                CREATE TRIGGER IF NOT EXISTS audit_log_no_recent_delete
                    BEFORE DELETE ON audit_log
                    WHEN julianday(OLD.created_at) >= julianday('now', '-365 days')
                    BEGIN SELECT RAISE(ABORT, 'audit log entries are retained for one year'); END;

                -- Persistent owner dashboard sessions and 30-day trusted devices (#1122).
                CREATE TABLE IF NOT EXISTS admin_trusted_devices (
                    id TEXT PRIMARY KEY,
                    token_sha256 TEXT NOT NULL UNIQUE,
                    label TEXT NOT NULL,
                    secret_fingerprint TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    last_used_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    revoked_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_admin_trusted_devices_active
                    ON admin_trusted_devices(revoked_at, expires_at);

                CREATE TABLE IF NOT EXISTS admin_sessions (
                    token_sha256 TEXT PRIMARY KEY,
                    csrf_token TEXT NOT NULL,
                    secret_fingerprint TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    last_activity_at TEXT NOT NULL,
                    trusted_device_id TEXT,
                    revoked_at TEXT,
                    FOREIGN KEY(trusted_device_id) REFERENCES admin_trusted_devices(id) ON DELETE SET NULL
                );
                CREATE INDEX IF NOT EXISTS idx_admin_sessions_device
                    ON admin_sessions(trusted_device_id);

                -- Server-owned Lifter/Coach plan state, keyed by the immutable account
                -- id and one row per capability. A missing row means the ongoing Free
                -- plan; eligibility is decided from the account's live capabilities,
                -- never from client-supplied role or username (issue #56).
                CREATE TABLE IF NOT EXISTS account_plans (
                    account_id TEXT NOT NULL,
                    capability TEXT NOT NULL CHECK (capability IN ('lifter', 'coach')),
                    plan TEXT NOT NULL DEFAULT 'free' CHECK (plan IN ('free', 'pro')),
                    status TEXT NOT NULL DEFAULT 'active',
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (account_id, capability)
                );

                -- Owner-issued, account-bound coach invitations (ADR 013). Only the
                -- SHA-256 of the token is stored; the raw code is shown once to the
                -- operator. Redemption is a single atomic catalog transaction.
                CREATE TABLE IF NOT EXISTS coach_invites (
                    token_hash TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    used_at TEXT,
                    revoked_at TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_coach_invites_account ON coach_invites(account_id);

                -- Owner-issued Coach invites may hold a username before its
                -- Account exists. Keep these separate from account-bound invites
                -- so the existing dashboard and redemption flow stay unchanged.
                CREATE TABLE IF NOT EXISTS new_account_coach_invites (
                    token_hash TEXT PRIMARY KEY,
                    username TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    used_at TEXT,
                    revoked_at TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_new_account_coach_invites_username
                    ON new_account_coach_invites(username, expires_at);

                -- Coach-authored profile, keyed by the immutable account id and kept
                -- catalog-side so coach reads never open a player ledger (ADR-007).
                CREATE TABLE IF NOT EXISTS coach_profiles (
                    account_id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    bio TEXT NOT NULL DEFAULT '',
                    specialization TEXT NOT NULL DEFAULT '',
                    capacity INTEGER NOT NULL,
                    stall_threshold_weeks INTEGER NOT NULL DEFAULT 3
                        CHECK (stall_threshold_weeks BETWEEN 1 AND 12),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS coach_exercises (
                    id TEXT PRIMARY KEY,
                    coach_account_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    body_part TEXT,
                    equipment TEXT,
                    note TEXT,
                    video_url TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_coach_exercises_owner_name
                    ON coach_exercises(coach_account_id, name COLLATE NOCASE);

                -- Coach-owned Program templates (ticket #305). Catalog-side and
                -- player-free: the program is stored as normalized JSON in the
                -- same shape as a Program draft, with no Assignment or player id.
                CREATE TABLE IF NOT EXISTS program_templates (
                    template_id TEXT PRIMARY KEY,
                    coach_account_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    description TEXT,
                    program_json TEXT NOT NULL,
                    archived_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_program_templates_owner
                    ON program_templates(coach_account_id, archived_at, created_at);

                -- Coach-issued player assignment invites (ADR 014, ticket #24). The code
                -- is a bearer code, not recipient bound: only the SHA-256 hash is stored,
                -- it is single-use, expiring, and bounded by roster capacity. Redemption
                -- claims the code and creates the assignment in one catalog transaction.
                CREATE TABLE IF NOT EXISTS assignment_invites (
                    token_hash TEXT PRIMARY KEY,
                    coach_account_id TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    used_at TEXT,
                    redeemed_by_account_id TEXT,
                    assignment_id TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_assignment_invites_coach ON assignment_invites(coach_account_id);

                -- Mutually consented coaching assignment. Catalog-side so access checks
                -- and list views never open a player ledger. The partial unique index
                -- enforces at most one active assignment per player (context glossary).
                CREATE TABLE IF NOT EXISTS assignments (
                    assignment_id TEXT PRIMARY KEY,
                    coach_account_id TEXT NOT NULL,
                    player_account_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    started_at TEXT NOT NULL,
                    ended_at TEXT,
                    ended_by TEXT,
                    roster_ai_disclosure_version TEXT,
                    roster_ai_disclosed_at TEXT
                );
                CREATE UNIQUE INDEX IF NOT EXISTS idx_assignments_active_player
                    ON assignments(player_account_id) WHERE status = 'active';
                CREATE INDEX IF NOT EXISTS idx_assignments_coach ON assignments(coach_account_id);
                CREATE INDEX IF NOT EXISTS idx_assignments_player ON assignments(player_account_id);

                -- In-app notices for assignment events (redemption today; coach-facing).
                CREATE TABLE IF NOT EXISTS assignment_notices (
                    notice_id TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL,
                    assignment_id TEXT,
                    kind TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    read_at TEXT,
                    message_code TEXT,
                    message_params_json TEXT,
                    message_fallback TEXT,
                    program_change_summary_json TEXT,
                    summary_dismissed_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_assignment_notices_account ON assignment_notices(account_id);

                -- Player-requested program changes (ADR 018/027, ticket #28). Catalog-side,
                -- keyed by assignment. A request pins the exact program version/day/slot it
                -- targets and never mutates the program; resolution is an atomic claim that
                -- only flips a pending row, so double-apply and racing cancels fail cleanly.
                CREATE TABLE IF NOT EXISTS program_requests (
                    request_id TEXT PRIMARY KEY,
                    assignment_id TEXT NOT NULL,
                    coach_account_id TEXT NOT NULL,
                    player_account_id TEXT NOT NULL,
                    kind TEXT NOT NULL CHECK (kind IN ('exercise_substitution', 'split_change')),
                    program_version INTEGER NOT NULL,
                    day_name TEXT,
                    week_order INTEGER,
                    day_order INTEGER,
                    exercise_id TEXT,
                    replacement_exercise_id TEXT,
                    desired_weekly_frequency INTEGER,
                    desired_split_preference TEXT,
                    reason TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'applied', 'declined', 'cancelled')),
                    response TEXT,
                    created_at TEXT NOT NULL,
                    resolved_at TEXT,
                    resolved_by TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_program_requests_assignment ON program_requests(assignment_id);
                CREATE INDEX IF NOT EXISTS idx_program_requests_player ON program_requests(player_account_id);

                -- Catalog-side per-assignment attendance summary, updated by evaluation so a
                -- roster read never opens the player's ledger (ADR 025/030). The cached
                -- ``timezone`` is the player's local timezone as of the last evaluation;
                -- absence falls back to UTC (ADR 031). ``last_workout_on`` mirrors the
                -- newest committed session date (NULL while the player has never trained)
                -- so the roster urgency order can rank it catalog-side (ticket #118).
                -- ``program_name`` mirrors the active program's display name (NULL while
                -- the player has no program) so the roster row can label it without
                -- mounting the ledger (ticket #120).
                CREATE TABLE IF NOT EXISTS roster_attendance (
                    assignment_id TEXT PRIMARY KEY,
                    current_missed_streak INTEGER NOT NULL DEFAULT 0,
                    last_evaluated_at TEXT,
                    timezone TEXT,
                    last_workout_on TEXT,
                    program_name TEXT,
                    stall_length INTEGER NOT NULL DEFAULT 0,
                    rank_id TEXT,
                    weekly_streak INTEGER,
                    week_paused INTEGER
                );

                -- Coach-recorded check-ins (ADR 031, ticket #32). Catalog-side immutable
                -- facts: the coach records the date, contact channel, and an optional note.
                -- The row survives unassignment so the player keeps their history.
                CREATE TABLE IF NOT EXISTS check_ins (
                    check_in_id TEXT PRIMARY KEY,
                    assignment_id TEXT NOT NULL,
                    coach_account_id TEXT NOT NULL,
                    player_account_id TEXT NOT NULL,
                    checked_in_on TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    note TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_check_ins_assignment ON check_ins(assignment_id);
                CREATE INDEX IF NOT EXISTS idx_check_ins_player ON check_ins(player_account_id);

                -- Short-lived deduplication keys for coach analytics reads (ADR 040).
                -- The assignment id is used only inside the registry key and is never
                -- copied into an analytics event property.
                CREATE TABLE IF NOT EXISTS coach_analytics_daily_markers (
                    coach_account_id TEXT NOT NULL,
                    assignment_id TEXT NOT NULL DEFAULT '',
                    event_kind TEXT NOT NULL CHECK (event_kind IN ('coach_alerts_viewed', 'player_history_viewed')),
                    utc_day TEXT NOT NULL,
                    CHECK (
                        (event_kind = 'coach_alerts_viewed' AND assignment_id = '') OR
                        (event_kind = 'player_history_viewed' AND assignment_id <> '')
                    ),
                    PRIMARY KEY (coach_account_id, assignment_id, event_kind, utc_day)
                );
                CREATE INDEX IF NOT EXISTS idx_coach_analytics_daily_markers_day
                    ON coach_analytics_daily_markers(utc_day);

                -- Daily per-account activity counts (ADR 130, #1136). Counts only
                -- (no message text, weights, meals or exercise names); retained for
                -- 365 days and removed with the account.
                CREATE TABLE IF NOT EXISTS account_daily_activity (
                    account_id TEXT NOT NULL,
                    utc_day TEXT NOT NULL,
                    activity TEXT NOT NULL,
                    count INTEGER NOT NULL,
                    PRIMARY KEY (account_id, utc_day, activity)
                );
                CREATE INDEX IF NOT EXISTS idx_account_daily_activity_day
                    ON account_daily_activity(utc_day);

                -- Accounts excluded from Owner dashboard Activity page totals (#1137).
                -- Removed with the account on deletion.
                CREATE TABLE IF NOT EXISTS account_activity_exclusions (
                    account_id TEXT PRIMARY KEY
                );

                -- Crowdsourced Player shop prices per food (ADR 132, #1158).
                -- Mirrors eligible bought-basis overrides from live ledgers so
                -- computing the Players' median price never opens other ledgers.
                -- Removed with the account on deletion.
                CREATE TABLE IF NOT EXISTS player_food_prices (
                    account_id TEXT NOT NULL,
                    food_id TEXT NOT NULL,
                    price_egp REAL NOT NULL CHECK (price_egp > 0),
                    unit TEXT NOT NULL CHECK (unit IN ('kg', 'unit')),
                    set_at TEXT NOT NULL,
                    is_cairo INTEGER NOT NULL DEFAULT 0 CHECK (is_cairo IN (0, 1)),
                    PRIMARY KEY (account_id, food_id)
                );
                CREATE INDEX IF NOT EXISTS idx_player_food_prices_food
                    ON player_food_prices(food_id, set_at);

                -- Daily sweep watermark for player_food_prices repair (#1158).
                CREATE TABLE IF NOT EXISTS player_food_prices_sync_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    last_synced_day TEXT NOT NULL
                );

                -- Catalog-side episode state for the progression alerts (ADR 032,
                -- ticket #33). ``subject`` is '' for the systemic deload signal and
                -- the exercise id for performance regression, so a commit that does
                -- not include an exercise leaves its episode untouched.
                CREATE TABLE IF NOT EXISTS alert_signal_state (
                    assignment_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 0,
                    episode_key TEXT,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (assignment_id, kind, subject)
                );

                -- Catalog-side marker of committed sessions whose progression
                -- signals have been evaluated (ADR 032, ticket #33). Written in the
                -- same transaction as the alert transitions, so re-processing an
                -- older session (even after later ones) is a no-op.
                CREATE TABLE IF NOT EXISTS progression_alert_sessions (
                    assignment_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    processed_at TEXT NOT NULL,
                    PRIMARY KEY (assignment_id, session_id)
                );

                -- Catalog-side idempotency marker for stall-alert evaluation.
                CREATE TABLE IF NOT EXISTS stall_alert_sessions (
                    assignment_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    processed_at TEXT NOT NULL,
                    PRIMARY KEY (assignment_id, session_id)
                );

                -- Catalog-side model usage metering (ADR 038, ticket #39). One row per
                -- model call, keyed by the immutable account id and model. ``account_id``
                -- is NULL only for an unattributed call (startup/eval), never a live
                -- request. ``estimated`` marks a row whose tokens fell back to the
                -- documented chars/4 heuristic because the provider returned no usage.
                CREATE TABLE IF NOT EXISTS model_usage (
                    id TEXT PRIMARY KEY,
                    account_id TEXT,
                    turn_id TEXT,
                    role TEXT NOT NULL,
                    model TEXT NOT NULL,
                    purpose TEXT,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    cached_input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    estimated INTEGER NOT NULL DEFAULT 0,
                    cost_usd REAL NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_model_usage_account_created
                    ON model_usage(account_id, created_at);
                CREATE INDEX IF NOT EXISTS idx_model_usage_created ON model_usage(created_at);

                -- Public web-search results keyed by normalized query (#976). A row
                -- is a public fact (machine names, food prices), never personal
                -- data: the query reaching the cache has already passed the
                -- privacy guard, and rows expire after 7 days.
                CREATE TABLE IF NOT EXISTS web_search_cache (
                    cache_key TEXT PRIMARY KEY,
                    provider TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_web_search_cache_created
                    ON web_search_cache(created_at);

                -- One durable outcome per admitted assistant turn. Usage rows stay
                -- per provider call; this table counts only completed answers and
                -- holds in-flight request reservations per capability (#66/#67).
                CREATE TABLE IF NOT EXISTS ai_allowance_turns (
                    turn_id TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL,
                    capability TEXT NOT NULL CHECK (capability IN ('lifter', 'coach')),
                    purpose TEXT,
                    outcome TEXT NOT NULL CHECK (outcome IN ('in_progress', 'completed', 'failed', 'interrupted', 'truncated')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                DROP INDEX IF EXISTS idx_ai_allowance_turns_account_day;
                CREATE INDEX IF NOT EXISTS idx_ai_allowance_turns_account_day
                    ON ai_allowance_turns(account_id, capability, updated_at, outcome);

                -- Off-topic chat messages per Player local day (#950): the count drives
                -- the warning (3rd) and the pause (5th); last_variant keeps the rotating
                -- reply from repeating. Counts only, never message text.
                CREATE TABLE IF NOT EXISTS off_topic_days (
                    account_id TEXT NOT NULL,
                    local_day TEXT NOT NULL,
                    count INTEGER NOT NULL DEFAULT 0,
                    last_variant INTEGER NOT NULL DEFAULT -1,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (account_id, local_day)
                );
                CREATE INDEX IF NOT EXISTS idx_off_topic_days_updated
                    ON off_topic_days(updated_at);

                -- Model-limit refusals are operational metadata, retained for 400 days.
                CREATE TABLE IF NOT EXISTS model_limit_hits (
                    id TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL,
                    kind TEXT NOT NULL CHECK (kind IN ('rate', 'daily_tokens')),
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_model_limit_hits_account_created
                    ON model_limit_hits(account_id, created_at);
                CREATE INDEX IF NOT EXISTS idx_model_limit_hits_created
                    ON model_limit_hits(created_at);

                -- Spend-alert state: one row per UTC calendar month. ``fired_at`` is the
                -- claim time and ``notified_at`` is set only after the owner email is
                -- delivered, so a failed/absent send leaves the row claimable for retry
                -- and a delivered one is never repeated (ADR 038, AC3).
                CREATE TABLE IF NOT EXISTS model_spend_alerts (
                    period TEXT PRIMARY KEY,
                    projected_usd REAL NOT NULL,
                    actual_usd REAL NOT NULL,
                    fired_at TEXT NOT NULL,
                    notified_at TEXT
                );

                -- Opt-in import audit (ADR 019, ticket #42). One row per imported
                -- source ledger, keyed to the new immutable account id. Only the
                -- snapshot fingerprint, the source file name, per-table counts,
                -- the operator's opt-in reference, and the import instant are
                -- stored: no training data and no contact details. The unique
                -- fingerprint makes re-running the import a refusal. The row is
                -- deleted with the account (ADR 015/039), so nothing identifying
                -- survives deletion; re-importing a deleted account's source is a
                -- genuinely new account, matching username reuse.
                CREATE TABLE IF NOT EXISTS account_imports (
                    import_id TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL,
                    source_fingerprint TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    counts_json TEXT NOT NULL,
                    opt_in_reference TEXT NOT NULL,
                    imported_at TEXT NOT NULL
                );
                CREATE UNIQUE INDEX IF NOT EXISTS idx_account_imports_fingerprint
                    ON account_imports(source_fingerprint);
                CREATE INDEX IF NOT EXISTS idx_account_imports_account
                    ON account_imports(account_id);

                -- Linked sign-in (CONTEXT.md): an external identity attached to
                -- exactly one account, keyed on (provider, subject) where the
                -- subject is the provider's immutable subject (Google's ``sub``).
                -- Never matched by email. Only normalized Google email and its
                -- verification claim are stored as data. ``provider`` is data, so another provider
                -- needs no schema change (issue #113). An account holds at most
                -- one link per provider: UNIQUE(account_id, provider) (#114).
                CREATE TABLE IF NOT EXISTS linked_sign_ins (
                    provider TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    account_id TEXT NOT NULL,
                    linked_at TEXT NOT NULL,
                    UNIQUE(provider, subject),
                    UNIQUE(account_id, provider)
                );
                CREATE INDEX IF NOT EXISTS idx_linked_sign_ins_account
                    ON linked_sign_ins(account_id);
            """)
            self.catalog_conn.executescript(NUTRITION_TEMPLATES_DDL)
            # ADR 056 removes claim-code credential material with the claim flow.
            self.catalog_conn.execute("DROP TABLE IF EXISTS account_claim_codes")
            self._create_coach_alerts_schema()
            self._ensure_first_touch_referred_at_column()
            self._ensure_recovery_email_verified_column()
            self._ensure_email_verification_attempts_column()
            self._ensure_pending_recovery_email_address_is_not_unique()
            self._ensure_accounts_last_seen_at()
            self._ensure_accounts_last_seen_build()
            self._ensure_accounts_display_language()
            self._ensure_accounts_tour_versions()
            self._ensure_accounts_privacy_policy()
            self._ensure_assignment_notice_summary_column()
            self._ensure_assignment_notice_summary_dismissed_at_column()
            self._ensure_assignment_notice_message_metadata_columns()
            self._ensure_assignment_roster_ai_disclosure_columns()
            self._ensure_roster_attendance_timezone()
            self._ensure_roster_attendance_last_workout_on()
            self._ensure_roster_attendance_program_name()
            self._ensure_roster_attendance_stall_length()
            self._ensure_roster_attendance_rank_columns()
            self._ensure_coach_profiles_stall_threshold()
            self._ensure_model_spend_alert_columns()
            self._ensure_model_usage_turn_id_column()
            self._ensure_model_usage_cached_input_tokens_column()
            self._ensure_linked_sign_in_account_provider()
            self._ensure_google_email_and_product_contact()
            self._ensure_exercise_technique_translations_schema()
            self._ensure_program_request_week_columns()
            ensure_food_swap_request_schema(self.catalog_conn)
            self._ensure_coach_invites_revoked_at()
            self.catalog_conn.execute("DROP TRIGGER IF EXISTS first_touch_acquisition_no_update")
            self.catalog_conn.execute(
                "CREATE TRIGGER IF NOT EXISTS first_touch_acquisition_no_update "
                "BEFORE UPDATE ON first_touch_acquisition "
                "WHEN NOT ("
                " OLD.referring_coach_id IS NULL"
                " AND NEW.referring_coach_id IS NOT NULL"
                " AND OLD.referred_at IS NULL"
                " AND NEW.referred_at IS NOT NULL"
                " AND OLD.account_id IS NEW.account_id"
                " AND OLD.utm_source IS NEW.utm_source"
                " AND OLD.utm_medium IS NEW.utm_medium"
                " AND OLD.utm_campaign IS NEW.utm_campaign"
                " AND OLD.referrer_host IS NEW.referrer_host"
                ") BEGIN SELECT RAISE(ABORT, 'first-touch acquisition records are immutable'); END"
            )
            self._commit_catalog()
            from database.push import ensure_schema as ensure_push_schema

            ensure_push_schema(self.catalog_conn)
            from database.special_ranks import ensure_schema as ensure_special_rank_schema

            ensure_special_rank_schema(self.catalog_conn)
            self._commit_catalog()
            self._account_schema_ready = True

    def _ensure_program_request_week_columns(self) -> None:
        columns = {
            row[1] for row in self.catalog_conn.execute("PRAGMA table_info(program_requests)")
        }
        if "week_order" not in columns:
            self.catalog_conn.execute("ALTER TABLE program_requests ADD COLUMN week_order INTEGER")
        if "day_order" not in columns:
            self.catalog_conn.execute("ALTER TABLE program_requests ADD COLUMN day_order INTEGER")

    def _ensure_assignment_notice_summary_column(self) -> None:
        columns = self._table_columns(self.catalog_conn.cursor(), "assignment_notices")
        if "program_change_summary_json" not in columns:
            self.catalog_conn.execute(
                "ALTER TABLE assignment_notices ADD COLUMN program_change_summary_json TEXT"
            )

    def _ensure_assignment_roster_ai_disclosure_columns(self) -> None:
        """Adds roster-AI consent records to existing catalog assignments (#326)."""
        cursor = self.catalog_conn.cursor()
        columns = self._table_columns(cursor, "assignments")
        if "roster_ai_disclosure_version" not in columns:
            cursor.execute("ALTER TABLE assignments ADD COLUMN roster_ai_disclosure_version TEXT")
        if "roster_ai_disclosed_at" not in columns:
            cursor.execute("ALTER TABLE assignments ADD COLUMN roster_ai_disclosed_at TEXT")

    def _ensure_assignment_notice_summary_dismissed_at_column(self) -> None:
        columns = self._table_columns(self.catalog_conn.cursor(), "assignment_notices")
        if "summary_dismissed_at" not in columns:
            self.catalog_conn.execute("ALTER TABLE assignment_notices ADD COLUMN summary_dismissed_at TEXT")

    def _ensure_assignment_notice_message_metadata_columns(self) -> None:
        """Adds structured copy fields without rewriting legacy notice messages (#252)."""
        columns = self._table_columns(self.catalog_conn.cursor(), "assignment_notices")
        if "message_code" not in columns:
            self.catalog_conn.execute("ALTER TABLE assignment_notices ADD COLUMN message_code TEXT")
        if "message_params_json" not in columns:
            self.catalog_conn.execute(
                "ALTER TABLE assignment_notices ADD COLUMN message_params_json TEXT"
            )
        if "message_fallback" not in columns:
            self.catalog_conn.execute(
                "ALTER TABLE assignment_notices ADD COLUMN message_fallback TEXT"
            )

    def _ensure_model_usage_turn_id_column(self) -> None:
        columns = self._table_columns(self.catalog_conn.cursor(), "model_usage")
        if "turn_id" not in columns:
            self.catalog_conn.execute("ALTER TABLE model_usage ADD COLUMN turn_id TEXT")
        self.catalog_conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_model_usage_turn_account_created "
            "ON model_usage(turn_id, account_id, created_at)"
        )

    def _ensure_model_usage_cached_input_tokens_column(self) -> None:
        columns = self._table_columns(self.catalog_conn.cursor(), "model_usage")
        if "cached_input_tokens" not in columns:
            self.catalog_conn.execute(
                "ALTER TABLE model_usage ADD COLUMN cached_input_tokens INTEGER NOT NULL DEFAULT 0"
            )

    def _ensure_first_touch_referred_at_column(self) -> None:
        columns = self._table_columns(self.catalog_conn.cursor(), "first_touch_acquisition")
        if "referred_at" not in columns:
            self.catalog_conn.execute(
                "ALTER TABLE first_touch_acquisition ADD COLUMN referred_at TEXT"
            )

    def _ensure_pending_recovery_email_address_is_not_unique(self) -> None:
        cursor = self.catalog_conn.cursor()
        indexes = cursor.execute("PRAGMA index_list(pending_recovery_emails)").fetchall()
        for index in indexes:
            if not index[2]:
                continue
            indexed_columns = [
                str(column[2])
                for column in cursor.execute(f"PRAGMA index_info({index[1]})").fetchall()
            ]
            if indexed_columns == ["email"]:
                self._rebuild_pending_recovery_emails_without_email_unique()
                return

    def _rebuild_pending_recovery_emails_without_email_unique(self) -> None:
        with self.catalog_transaction(immediate=True):
            cursor = self.catalog_conn.cursor()
            cursor.execute("DROP TABLE IF EXISTS pending_recovery_emails_new")
            cursor.execute(
                "CREATE TABLE pending_recovery_emails_new ("
                "account_id TEXT PRIMARY KEY, email TEXT NOT NULL, updated_at TEXT NOT NULL)"
            )
            cursor.execute(
                "INSERT INTO pending_recovery_emails_new (account_id, email, updated_at) "
                "SELECT account_id, email, updated_at FROM pending_recovery_emails"
            )
            cursor.execute("DROP TABLE pending_recovery_emails")
            cursor.execute(
                "ALTER TABLE pending_recovery_emails_new RENAME TO pending_recovery_emails"
            )

    def _ensure_recovery_email_verified_column(self) -> None:
        """Adds verification state to legacy recovery addresses, which start unverified."""
        columns = self._table_columns(self.catalog_conn.cursor(), "trainee_emails")
        if "verified" not in columns:
            self.catalog_conn.execute(
                "ALTER TABLE trainee_emails ADD COLUMN verified INTEGER NOT NULL DEFAULT 0"
                " CHECK (verified IN (0, 1))"
            )
            self.catalog_conn.execute("UPDATE trainee_emails SET verified = 0")

    def _ensure_email_verification_attempts_column(self) -> None:
        columns = self._table_columns(self.catalog_conn.cursor(), "email_verification_codes")
        if "failed_attempts" not in columns:
            self.catalog_conn.execute(
                "ALTER TABLE email_verification_codes ADD COLUMN failed_attempts "
                "INTEGER NOT NULL DEFAULT 0 CHECK (failed_attempts BETWEEN 0 AND 5)"
            )

    _COACH_ALERTS_TABLE_SQL = (
        "alert_id TEXT PRIMARY KEY,"
        " assignment_id TEXT NOT NULL,"
        " coach_account_id TEXT NOT NULL,"
        " player_account_id TEXT NOT NULL,"
        " kind TEXT NOT NULL,"
        " dedupe_key TEXT NOT NULL,"
        " details TEXT NOT NULL,"
        " state TEXT NOT NULL DEFAULT 'new'"
        " CHECK (state IN ('new', 'acknowledged', 'resolved')),"
        " created_at TEXT NOT NULL,"
        " acknowledged_at TEXT,"
        " resolved_at TEXT,"
        " resolved_by TEXT"
    )

    _COACH_ALERTS_INDEX_SQL = (
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_coach_alerts_dedupe"
        " ON coach_alerts(assignment_id, kind, dedupe_key)",
        "CREATE INDEX IF NOT EXISTS idx_coach_alerts_coach"
        " ON coach_alerts(coach_account_id, state)",
        "CREATE INDEX IF NOT EXISTS idx_coach_alerts_assignment ON coach_alerts(assignment_id)",
    )

    _LEGACY_COACH_ALERT_COLUMNS = (
        "alert_id, assignment_id, coach_account_id, player_account_id, kind,"
        " streak_start_date, last_missed_date, missed_count, state, created_at,"
        " acknowledged_at, resolved_at, resolved_by"
    )

    @classmethod
    def _coach_alerts_create_sql(cls, table: str) -> str:
        return f"CREATE TABLE IF NOT EXISTS {table} ({cls._COACH_ALERTS_TABLE_SQL})"

    def _create_coach_alerts_schema(self) -> None:
        """Fresh-create (or complete) the generalised ``coach_alerts`` and its indexes."""
        statements = [self._coach_alerts_create_sql("coach_alerts"), *self._COACH_ALERTS_INDEX_SQL]
        self.catalog_conn.executescript(";\n".join(statements) + ";")

    @staticmethod
    def _table_columns(cursor: Any, table: str) -> set[str]:
        """Column names present on ``table``; empty when the table does not exist."""
        cursor.execute(f"PRAGMA table_info({table})")
        return {str(row[1]) for row in cursor.fetchall()}

    def _copy_legacy_coach_alert_rows(self, cursor: Any) -> None:
        """Copy legacy missed-day rows into ``coach_alerts_new``, mapping to details.

        A separate method so a failure mid-rebuild is injectable in tests.
        """
        rows = cursor.execute(
            f"SELECT {self._LEGACY_COACH_ALERT_COLUMNS} FROM coach_alerts"
        ).fetchall()
        for row in rows:
            details = {
                "streak_start_date": str(row[5]),
                "last_missed_date": str(row[6]),
                "missed_count": int(row[7]),
            }
            cursor.execute(
                "INSERT INTO coach_alerts_new"
                " (alert_id, assignment_id, coach_account_id, player_account_id, kind,"
                " dedupe_key, details, state, created_at, acknowledged_at, resolved_at, resolved_by)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    str(row[0]),
                    str(row[1]),
                    str(row[2]),
                    str(row[3]),
                    str(row[4]),
                    str(row[5]),
                    json.dumps(details),
                    str(row[8]),
                    str(row[9]),
                    row[10],
                    row[11],
                    row[12],
                ),
            )

    def _migrate_coach_alerts_shape(self) -> None:
        """Rebuild the legacy missed-day-shaped ``coach_alerts`` in place (ADR 031).

        Idempotent and crash-safe. The caller already holds ``_catalog_lock`` for
        the whole rebuild (``catalog_transaction`` is re-entrant). Shape detection
        handles every crash point:

        * old shape + no leftover: the normal rebuild;
        * old shape + leftover ``coach_alerts_new``: drop the orphan and rebuild;
        * no old table but leftover ``coach_alerts_new``: the crash happened after
          the old table was dropped, so the leftover is complete and is renamed;
        * already migrated: any orphan is dropped and nothing else happens.

        The rebuild runs inside one ``catalog_transaction`` ``BEGIN``/``COMMIT``
        and rolls back on any exception, so a failure leaves the old table and its
        rows intact.
        """
        cursor = self.catalog_conn.cursor()
        old_columns = self._table_columns(cursor, "coach_alerts")
        new_columns = self._table_columns(cursor, "coach_alerts_new")

        if old_columns and "dedupe_key" in old_columns:
            # Already migrated; clear any orphan left by an interrupted run.
            if new_columns:
                with self.catalog_transaction():
                    self.catalog_conn.execute("DROP TABLE IF EXISTS coach_alerts_new")
            return
        if not old_columns and not new_columns:
            return

        with self.catalog_transaction():
            cursor = self.catalog_conn.cursor()
            if not old_columns and new_columns:
                # The old table was already dropped before the crash: finish.
                cursor.execute("ALTER TABLE coach_alerts_new RENAME TO coach_alerts")
            else:
                cursor.execute("DROP TABLE IF EXISTS coach_alerts_new")
                cursor.execute(self._coach_alerts_create_sql("coach_alerts_new"))
                self._copy_legacy_coach_alert_rows(cursor)
                cursor.execute("DROP TABLE coach_alerts")
                cursor.execute("ALTER TABLE coach_alerts_new RENAME TO coach_alerts")
            for statement in self._COACH_ALERTS_INDEX_SQL:
                cursor.execute(statement)

    def _ensure_roster_attendance_timezone(self) -> None:
        """Additive ``timezone`` column on an existing ``roster_attendance`` (ADR 031)."""
        cursor = self.catalog_conn.cursor()
        columns = self._table_columns(cursor, "roster_attendance")
        if columns and "timezone" not in columns:
            cursor.execute("ALTER TABLE roster_attendance ADD COLUMN timezone TEXT")

    def _ensure_roster_attendance_rank_columns(self) -> None:
        """Additive rank and Weekly streak cache on ``roster_attendance`` (#795)."""
        cursor = self.catalog_conn.cursor()
        columns = self._table_columns(cursor, "roster_attendance")
        for column, declaration in (
            ("rank_id", "TEXT"),
            ("weekly_streak", "INTEGER"),
            ("week_paused", "INTEGER"),
        ):
            if columns and column not in columns:
                cursor.execute(f"ALTER TABLE roster_attendance ADD COLUMN {column} {declaration}")

    def _ensure_roster_attendance_last_workout_on(self) -> None:
        """Additive ``last_workout_on`` column on an existing ``roster_attendance`` (#118)."""
        cursor = self.catalog_conn.cursor()
        columns = self._table_columns(cursor, "roster_attendance")
        if columns and "last_workout_on" not in columns:
            cursor.execute("ALTER TABLE roster_attendance ADD COLUMN last_workout_on TEXT")

    def _ensure_roster_attendance_program_name(self) -> None:
        """Additive ``program_name`` column on an existing ``roster_attendance`` (#120)."""
        cursor = self.catalog_conn.cursor()
        columns = self._table_columns(cursor, "roster_attendance")
        if columns and "program_name" not in columns:
            cursor.execute("ALTER TABLE roster_attendance ADD COLUMN program_name TEXT")

    def _ensure_roster_attendance_stall_length(self) -> None:
        """Additive ``stall_length`` column on the catalog-side roster summary (#203)."""
        cursor = self.catalog_conn.cursor()
        columns = self._table_columns(cursor, "roster_attendance")
        if columns and "stall_length" not in columns:
            cursor.execute("ALTER TABLE roster_attendance ADD COLUMN stall_length INTEGER NOT NULL DEFAULT 0")

    def _ensure_coach_profiles_stall_threshold(self) -> None:
        """Adds the coach's calendar-week Stalling threshold with its default (#310)."""
        cursor = self.catalog_conn.cursor()
        columns = self._table_columns(cursor, "coach_profiles")
        if columns and "stall_threshold_weeks" not in columns:
            cursor.execute(
                "ALTER TABLE coach_profiles ADD COLUMN stall_threshold_weeks "
                "INTEGER NOT NULL DEFAULT 3 CHECK (stall_threshold_weeks BETWEEN 1 AND 12)"
            )

    def _ensure_model_spend_alert_columns(self) -> None:
        """Additive ``fired_at``/``notified_at`` on an existing ``model_spend_alerts`` (ADR 038)."""
        cursor = self.catalog_conn.cursor()
        columns = self._table_columns(cursor, "model_spend_alerts")
        if columns and "fired_at" not in columns:
            cursor.execute("ALTER TABLE model_spend_alerts ADD COLUMN fired_at TEXT")
        if columns and "notified_at" not in columns:
            cursor.execute("ALTER TABLE model_spend_alerts ADD COLUMN notified_at TEXT")

    def _ensure_accounts_last_seen_at(self) -> None:
        """Add the day-granularity activity marker to existing account catalogs (#208)."""
        cursor = self.catalog_conn.cursor()
        columns = self._table_columns(cursor, "accounts")
        if columns and "last_seen_at" not in columns:
            cursor.execute("ALTER TABLE accounts ADD COLUMN last_seen_at TEXT")

    def _ensure_accounts_last_seen_build(self) -> None:
        """Add the last Android app build to existing account catalogs (#371)."""
        cursor = self.catalog_conn.cursor()
        columns = self._table_columns(cursor, "accounts")
        if columns and "last_seen_build" not in columns:
            cursor.execute("ALTER TABLE accounts ADD COLUMN last_seen_build INTEGER")

    def _ensure_accounts_display_language(self) -> None:
        """Add account-owned Display language; legacy accounts retain English (#250)."""
        cursor = self.catalog_conn.cursor()
        columns = self._table_columns(cursor, "accounts")
        if columns and "display_language" not in columns:
            cursor.execute(
                "ALTER TABLE accounts ADD COLUMN display_language TEXT NOT NULL DEFAULT 'en' "
                "CHECK (display_language IN ('en', 'ar'))"
            )

    def _ensure_accounts_tour_versions(self) -> None:
        """Account-owned Tour state; legacy accounts begin unseen (#539)."""
        columns = self._table_columns(self.catalog_conn.cursor(), "accounts")
        if columns and "tour_seen_version" not in columns:
            self.catalog_conn.execute(
                "ALTER TABLE accounts ADD COLUMN tour_seen_version INTEGER NOT NULL DEFAULT 0"
            )
        if columns and "tour_created_version" not in columns:
            self.catalog_conn.execute(
                "ALTER TABLE accounts ADD COLUMN tour_created_version INTEGER NOT NULL DEFAULT 0"
            )
        if columns and "whats_new_seen_release" not in columns:
            self.catalog_conn.execute(
                "ALTER TABLE accounts ADD COLUMN whats_new_seen_release INTEGER NOT NULL DEFAULT 0"
            )
        if columns and "guides_seen" not in columns:
            self.catalog_conn.execute(
                "ALTER TABLE accounts ADD COLUMN guides_seen INTEGER NOT NULL DEFAULT 0"
            )

    def _ensure_accounts_privacy_policy(self) -> None:
        """The Privacy Policy version accepted at sign-up; older accounts stay NULL (#880)."""
        columns = self._table_columns(self.catalog_conn.cursor(), "accounts")
        if columns and "privacy_policy_version" not in columns:
            self.catalog_conn.execute("ALTER TABLE accounts ADD COLUMN privacy_policy_version TEXT")
        if columns and "privacy_policy_accepted_at" not in columns:
            self.catalog_conn.execute("ALTER TABLE accounts ADD COLUMN privacy_policy_accepted_at TEXT")

    def _ensure_coach_invites_revoked_at(self) -> None:
        """Add revocation state to existing coach invite catalogs (#210)."""
        cursor = self.catalog_conn.cursor()
        columns = self._table_columns(cursor, "coach_invites")
        if columns and "revoked_at" not in columns:
            cursor.execute("ALTER TABLE coach_invites ADD COLUMN revoked_at TEXT")

    def _ensure_linked_sign_in_account_provider(self) -> None:
        """``UNIQUE(account_id, provider)``: an account holds one link per provider (#114).

        Additive migration for catalogs created before the constraint existed
        (when only ``(provider, subject)`` was unique, two concurrent connects
        could leave an account with two identities for one provider). Such a
        duplicate keeps its earliest row and loses the rest, so the migration
        never fails on legacy data; a catalog that already enforces the rule —
        fresh ones through the table constraint — does no work here.
        """
        cursor = self.catalog_conn.cursor()
        indexes = cursor.execute("PRAGMA index_list(linked_sign_ins)").fetchall()
        for index in indexes:
            name, is_unique = str(index[1]), bool(index[2])
            if not is_unique:
                continue
            columns = [str(row[2]) for row in cursor.execute(f"PRAGMA index_info({name})").fetchall()]
            if len(columns) == 2 and set(columns) == {"account_id", "provider"}:
                return
        cursor.execute(
            "DELETE FROM linked_sign_ins WHERE rowid NOT IN ("
            " SELECT MIN(rowid) FROM linked_sign_ins GROUP BY account_id, provider)"
        )
        cursor.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_linked_sign_in_account_provider"
            " ON linked_sign_ins(account_id, provider)"
        )

    def _ensure_google_email_and_product_contact(self) -> None:
        """Catalog migration for linked Google email and explicit product contact consent (#514)."""
        with self._catalog_lock, self.catalog_conn:
            columns = self._table_columns(self.catalog_conn.cursor(), "linked_sign_ins")
            if "email" not in columns:
                self.catalog_conn.execute("ALTER TABLE linked_sign_ins ADD COLUMN email TEXT")
            if "email_verified" not in columns:
                self.catalog_conn.execute(
                    "ALTER TABLE linked_sign_ins ADD COLUMN email_verified INTEGER NOT NULL DEFAULT 0"
                )
            self.catalog_conn.execute(
                "CREATE TABLE IF NOT EXISTS product_email_consent ("
                "account_id TEXT PRIMARY KEY, consented_at TEXT NOT NULL)"
            )

    def _ensure_exercise_technique_translations_schema(self) -> None:
        """Shared catalog cache for lazy Egyptian Arabic exercise techniques (ADR 136, #535)."""
        with self._catalog_lock, self.catalog_conn:
            self.catalog_conn.execute(
                "CREATE TABLE IF NOT EXISTS exercise_technique_translations ("
                "exercise_id TEXT NOT NULL, "
                "source_hash TEXT NOT NULL, "
                "arabic_text TEXT NOT NULL, "
                "reviewed INTEGER NOT NULL DEFAULT 0 CHECK (reviewed IN (0, 1)), "
                "created_at TEXT NOT NULL, "
                "updated_at TEXT NOT NULL, "
                "PRIMARY KEY (exercise_id, source_hash))"
            )
