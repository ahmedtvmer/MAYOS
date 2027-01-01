# tests/test_migration_manager.py
import json
import sqlite3
from datetime import date as calendar_date
from datetime import datetime
from pathlib import Path

import pytest

from agent.progression_engine import set_e1rm
from database.database_manager import DatabaseManager
from database.migration_manager import (
    CURRENT_LEDGER_SCHEMA_VERSION,
    MIGRATION_REGISTRY,
    apply_lazy_migrations,
    create_atomic_backup,
    get_ledger_schema_version,
    prune_ledger_backups,
    restore_atomic_backup,
    set_ledger_schema_version,
)


def test_v44_adds_nullable_weak_points_to_player_profile():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE user_profile (id INTEGER PRIMARY KEY)")

    MIGRATION_REGISTRY[43](conn)
    MIGRATION_REGISTRY[43](conn)

    columns = {column[1] for column in conn.execute("PRAGMA table_info(user_profile)")}
    assert "weak_points_json" in columns


def test_v45_adds_nullable_program_rationale_to_training_programs():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE training_programs (id INTEGER PRIMARY KEY)")

    MIGRATION_REGISTRY[44](conn)
    MIGRATION_REGISTRY[44](conn)

    columns = {column[1] for column in conn.execute("PRAGMA table_info(training_programs)")}
    assert "program_rationale_json" in columns


def test_v53_adds_nullable_duration_without_changing_existing_sessions(tmp_path):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE workout_sessions (id TEXT PRIMARY KEY, started_at TEXT NOT NULL)")
    conn.execute("INSERT INTO workout_sessions VALUES ('old-session', '2026-10-01T10:00:00')")
    set_ledger_schema_version(conn, 52)
    conn.commit()
    apply_lazy_migrations(
        conn, "duration-test", tmp_path / "ledgers", tmp_path / "backups",
    )
    row = conn.execute("SELECT id, duration_seconds FROM workout_sessions").fetchone()
    assert row == ("old-session", None)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE workout_sessions SET duration_seconds = 0 WHERE id = 'old-session'")


def test_fresh_ledger_schema_has_nullable_duration(temp_db_env):
    db, _, _ = temp_db_env
    columns = {row[1] for row in db.conn.execute("PRAGMA table_info(workout_sessions)")}
    assert "duration_seconds" in columns
    db.conn.execute(
        "INSERT INTO workout_sessions (id, session_date, split_name, started_at) "
        "VALUES ('unknown-duration', '2026-10-01', 'Upper', '2026-10-01T10:00:00')"
    )
    assert db.conn.execute(
        "SELECT duration_seconds FROM workout_sessions WHERE id = 'unknown-duration'"
    ).fetchone()[0] is None


def test_v54_lazy_migration_adds_empty_food_log_and_preserves_existing_sessions(tmp_path):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE workout_sessions (id TEXT PRIMARY KEY)")
    conn.execute("INSERT INTO workout_sessions VALUES ('existing')")
    set_ledger_schema_version(conn, 53)
    conn.commit()
    apply_lazy_migrations(conn, "food-log", tmp_path / "users", tmp_path / "backups")
    apply_lazy_migrations(conn, "food-log", tmp_path / "users", tmp_path / "backups")
    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION
    assert conn.execute("SELECT * FROM food_log_entries").fetchall() == []
    assert conn.execute("SELECT id FROM workout_sessions").fetchall() == [("existing",)]
    conn.execute(
        "INSERT INTO food_log_entries(id,entry_date,logged_time,meal_label,kind,name,nutrients_json,created_at) "
        "VALUES('quick','2026-11-05','12:00','lunch','quick_add','Quick add','{\"energy_kcal\":300}','now')"
    )
    assert conn.execute(
        "SELECT name,food_id,grams,unit,quantity,nutrients_per_100g_json FROM food_log_entries WHERE id='quick'"
    ).fetchone() == ("Quick add", None, None, None, None, None)


@pytest.mark.parametrize("kind", ["library_food", "personal_food"])
@pytest.mark.parametrize("missing", [None, "food_id", "grams", "unit", "quantity", "nutrients_per_100g_json"])
def test_v54_food_backed_rows_require_the_food_reference_and_amount_snapshot(kind, missing):
    conn = sqlite3.connect(":memory:")
    MIGRATION_REGISTRY[53](conn)
    row = {"id": "food", "entry_date": "2026-11-05", "logged_time": "12:00", "meal_label": "lunch",
           "kind": kind, "name": "Food label", "food_id": "food-id", "grams": 100, "unit": "grams",
           "quantity": 100, "nutrients_per_100g_json": "{}", "nutrients_json": "{}", "created_at": "now"}
    if missing is not None:
        row[missing] = None
    statement = f"INSERT INTO food_log_entries({','.join(row)}) VALUES({','.join('?' for _ in row)})"
    if missing is None:
        conn.execute(statement, tuple(row.values()))
        assert conn.execute("SELECT kind,name FROM food_log_entries").fetchone() == (kind, "Food label")
    else:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(statement, tuple(row.values()))


def test_fresh_ledger_has_food_log_snapshot_columns(temp_db_env):
    db, _, _ = temp_db_env
    columns = {row[1] for row in db.conn.execute("PRAGMA table_info(food_log_entries)")}
    assert {"entry_date", "meal_label", "logged_time", "food_id", "grams", "unit",
            "nutrients_json", "nutrients_per_100g_json", "name", "arabic_name"} <= columns


def test_v55_lazy_migration_keeps_food_snapshots_and_is_idempotent(tmp_path):
    conn = sqlite3.connect(":memory:")
    MIGRATION_REGISTRY[53](conn)
    conn.execute(
        "INSERT INTO food_log_entries(id,entry_date,logged_time,meal_label,kind,name,nutrients_json,created_at) "
        "VALUES('old','2026-11-05','12:00','lunch','quick_add','quick_add','{\"energy_kcal\":300}','now')"
    )
    set_ledger_schema_version(conn, 54)
    conn.commit()
    apply_lazy_migrations(conn, "personal-food", tmp_path / "users", tmp_path / "backups")
    conn.execute("INSERT INTO personal_foods VALUES('personal:test','Bowl','{}','bowl',200,'now')")
    conn.commit()
    apply_lazy_migrations(conn, "personal-food", tmp_path / "users", tmp_path / "backups")
    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION
    assert conn.execute("SELECT id,name FROM personal_foods").fetchall() == [("personal:test", "Bowl")]
    assert conn.execute("SELECT id,nutrients_json FROM food_log_entries").fetchall() == [
        ("old", '{"energy_kcal":300}')]


def test_fresh_ledger_has_private_personal_food_storage(temp_db_env):
    db, _, _ = temp_db_env
    assert {row[1] for row in db.conn.execute("PRAGMA table_info(personal_foods)")} == {
        "id", "name", "nutrients_json", "portion_label", "portion_grams", "created_at"}
    assert db.catalog_conn.execute(
        "SELECT name FROM sqlite_master WHERE name='personal_foods'"
    ).fetchone() is None


def test_v55_meal_stack_upgrades_to_the_fresh_schema_without_changing_plan_versions(temp_db_env):
    db, ledgers_dir, backups_dir = temp_db_env
    conn = db.conn
    fresh_tables = {name: conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()[0] for name in (
        "meal_setup", "nutrition_plan_drafts", "nutrition_meal_generation_cache",
        "nutrition_meal_preference",
    )}
    conn.execute("DROP TABLE nutrition_meal_generation_cache")
    conn.execute("DROP TABLE nutrition_meal_preference")
    conn.execute("DROP TABLE nutrition_plan_drafts")
    conn.execute("DROP TABLE meal_setup")
    conn.execute("ALTER TABLE nutrition_plan_versions DROP COLUMN meals_json")
    conn.execute(
        "INSERT INTO nutrition_plan_versions(author,provenance,goal,goal_reason_data_json,"
        "daily_activity,targets_json,created_at) VALUES('Player','player_consented','maintain',"
        "'{}','mostly_sitting','{\"calories\":2000}','2026-11-08')"
    )
    before = [tuple(row) for row in conn.execute("SELECT * FROM nutrition_plan_versions")]
    set_ledger_schema_version(conn, 55)
    conn.commit()

    apply_lazy_migrations(conn, "meal-stack-v55", ledgers_dir, backups_dir)
    apply_lazy_migrations(conn, "meal-stack-v55", ledgers_dir, backups_dir)

    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION
    assert set(range(55, CURRENT_LEDGER_SCHEMA_VERSION)) <= MIGRATION_REGISTRY.keys()
    assert [tuple(row) for row in conn.execute("SELECT * FROM nutrition_plan_versions")] == [
        row + (None,) for row in before]
    for name, ddl in fresh_tables.items():
        assert conn.execute("SELECT sql FROM sqlite_master WHERE name=?", (name,)).fetchone()[0] == ddl
    assert "meals_json" in {row[1] for row in conn.execute("PRAGMA table_info(nutrition_plan_versions)")}
    catalog_tables = {row[0] for row in db.catalog_conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"food_swap_requests", "nutrition_templates"} <= catalog_tables
    assert not {"meal_setup", "nutrition_plan_drafts"} & catalog_tables


@pytest.mark.parametrize(
    ("player_payloads", "expected"),
    [([], None), ([None], None), ([{"enabled": True}], 1),
     ([{"enabled": True}, {"enabled": False}], 0),
     ([{"enabled": False}, {"enabled": True}], 1)],
)
@pytest.mark.parametrize("schema_version", range(57, 64))
def test_v64_migrates_the_latest_player_meal_switch_choice(tmp_path, player_payloads, expected, schema_version):
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE nutrition_plan_versions ("
        "id INTEGER PRIMARY KEY, author TEXT NOT NULL, meals_json TEXT)"
    )
    for payload in player_payloads:
        conn.execute(
            "INSERT INTO nutrition_plan_versions(author,meals_json) VALUES('Player',?)",
            (json.dumps(payload) if payload is not None else None,),
        )
    conn.execute(
        "INSERT INTO nutrition_plan_versions(author,meals_json) VALUES('Coach',?)",
        (json.dumps({"enabled": True}),),
    )
    conn.execute("INSERT INTO nutrition_plan_versions(author,meals_json) VALUES('Player',NULL)")
    set_ledger_schema_version(conn, schema_version)
    conn.commit()

    apply_lazy_migrations(conn, "meal-switch", tmp_path / "ledgers", tmp_path / "backups")
    first = conn.execute("SELECT enabled,updated_at FROM nutrition_meal_preference").fetchall()
    MIGRATION_REGISTRY[63](conn)

    rows = conn.execute(
        "SELECT enabled FROM nutrition_meal_preference WHERE id=1"
    ).fetchall()
    assert rows == ([] if expected is None else [(expected,)])
    assert conn.execute("SELECT enabled,updated_at FROM nutrition_meal_preference").fetchall() == first
    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION == 92


def test_v71_food_price_overrides_round_trip_and_idempotence(temp_db_env):
    db, ledgers_dir, backups_dir = temp_db_env
    conn = db.conn
    fresh_ddl = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='food_price_overrides'"
    ).fetchone()[0]
    conn.execute("DROP TABLE food_price_overrides")
    set_ledger_schema_version(conn, 70)
    conn.commit()

    apply_lazy_migrations(conn, "food-prices-v71", ledgers_dir, backups_dir)
    apply_lazy_migrations(conn, "food-prices-v71", ledgers_dir, backups_dir)

    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION == 92
    assert conn.execute(
        "SELECT sql FROM sqlite_master WHERE name='food_price_overrides'"
    ).fetchone()[0] == fresh_ddl
    # Starts empty; existing ledger rows are untouched.
    assert conn.execute("SELECT COUNT(*) FROM food_price_overrides").fetchone()[0] == 0



def test_v72_self_alerts_table_is_added_once_and_starts_empty(temp_db_env):
    db, ledgers_dir, backups_dir = temp_db_env
    conn = db.conn
    fresh_ddl = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='self_alerts'"
    ).fetchone()[0]
    conn.execute("DROP TABLE self_alerts")
    set_ledger_schema_version(conn, 71)
    conn.commit()

    apply_lazy_migrations(conn, "self-alerts-v72", ledgers_dir, backups_dir)
    apply_lazy_migrations(conn, "self-alerts-v72", ledgers_dir, backups_dir)

    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION == 92
    assert conn.execute(
        "SELECT sql FROM sqlite_master WHERE name='self_alerts'"
    ).fetchone()[0] == fresh_ddl
    assert conn.execute("SELECT COUNT(*) FROM self_alerts").fetchone()[0] == 0


def test_v73_chat_history_actions_column_added_once_and_preserves_existing_rows(temp_db_env):
    db, ledgers_dir, backups_dir = temp_db_env
    conn = db.conn
    # Recreate a v72 chat_history table without actions_json and seed an older message.
    conn.execute("DROP TABLE IF EXISTS chat_history")
    conn.execute(
        "CREATE TABLE chat_history ("
        " id TEXT PRIMARY KEY,"
        " role TEXT CHECK(role IN ('user', 'assistant', 'system')) NOT NULL,"
        " content TEXT NOT NULL,"
        " created_at TEXT NOT NULL,"
        " reply_language TEXT,"
        " assistant_route TEXT,"
        " assistant_model TEXT,"
        " assistant_prompt_version TEXT,"
        " photo_count INTEGER NOT NULL DEFAULT 0)"
    )
    conn.execute(
        "INSERT INTO chat_history (id, role, content, created_at) "
        "VALUES ('old-1', 'assistant', 'Hi', '2026-12-01T00:00:00+00:00')"
    )
    set_ledger_schema_version(conn, 72)
    conn.commit()

    apply_lazy_migrations(conn, "chat-actions-v73", ledgers_dir, backups_dir)
    apply_lazy_migrations(conn, "chat-actions-v73", ledgers_dir, backups_dir)

    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION == 92
    columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(chat_history)").fetchall()}
    assert "actions_json" in columns
    row = conn.execute("SELECT content, actions_json FROM chat_history WHERE id = 'old-1'").fetchone()
    assert tuple(row) == ("Hi", None)

    # Tolerant on ledgers where chat_history was never created yet.
    conn.execute("DROP TABLE chat_history")
    set_ledger_schema_version(conn, 72)
    conn.commit()
    apply_lazy_migrations(conn, "chat-actions-v73-lazy", ledgers_dir, backups_dir)
    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION == 92


def test_v74_adds_intake_choice_columns_once_and_keeps_older_profiles(temp_db_env):
    # #1037: older profiles keep their answers; the new choice columns start empty.
    import sqlite3 as _sqlite3

    conn = _sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE user_profile (id INTEGER PRIMARY KEY, age INTEGER, current_goal TEXT)"
    )
    conn.execute("INSERT INTO user_profile VALUES (1, 34, 'get stronger')")

    MIGRATION_REGISTRY[73](conn)
    MIGRATION_REGISTRY[73](conn)

    columns = {row[1] for row in conn.execute("PRAGMA table_info(user_profile)")}
    assert {"birthday", "training_experience", "session_minutes", "stress_level",
            "sleep_hours", "injury_areas_json"} <= columns
    row = conn.execute(
        "SELECT age, current_goal, birthday, session_minutes FROM user_profile"
    ).fetchone()
    assert row == (34, "get stronger", None, None)


def test_v47_scopes_existing_regeneration_decisions_to_design_v2():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE program_design_offer (id INTEGER PRIMARY KEY, decision TEXT, reason TEXT)")
    conn.execute("INSERT INTO program_design_offer VALUES (1, 'dismissed', 'design_version')")

    MIGRATION_REGISTRY[46](conn)

    row = conn.execute(
        "SELECT decision, reason, offered_design_version FROM program_design_offer WHERE id = 1"
    ).fetchone()
    assert row == ("dismissed", "design_version", 2)


def test_v48_adds_persistent_goal_weak_point_pending_intent():
    conn = sqlite3.connect(":memory:")
    MIGRATION_REGISTRY[47](conn)
    MIGRATION_REGISTRY[47](conn)
    columns = {column[1] for column in conn.execute(
        "PRAGMA table_info(assistant_goal_weak_point_pending)"
    )}
    assert {"id", "muscles_json", "offer_id", "kind", "offer_text", "created_at"} <= columns


@pytest.fixture
def temp_db_env(tmp_path: Path, monkeypatch):
    catalog_path = tmp_path / "catalog.db"
    ledgers_dir = tmp_path / "users"
    backups_dir = tmp_path / "backups"

    db = DatabaseManager(
        catalog_path=catalog_path,
        ledgers_dir=ledgers_dir,
        backups_dir=backups_dir,
        default_ledger_id="alice",
    )
    try:
        assert db.catalog_path == catalog_path
        assert db.ledgers_dir == ledgers_dir
        assert db.backups_dir == backups_dir
        yield db, ledgers_dir, backups_dir
    finally:
        if db.ledger_conn is not None:
            db.ledger_conn.close()
        db.catalog_conn.close()


def test_schema_version_stamping(temp_db_env):
    db, ledgers_dir, _ = temp_db_env
    version = get_ledger_schema_version(db.conn)
    assert version == CURRENT_LEDGER_SCHEMA_VERSION


def test_v30_upgrade_adds_assistant_preference_storage(temp_db_env):
    db, _, backups_dir = temp_db_env
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA user_version = 30")

    apply_lazy_migrations(conn, "assistant-preferences", db.ledgers_dir, backups_dir)

    tables = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert {"assistant_preferences", "assistant_preference_pending"} <= tables
    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION


def test_v32_upgrade_adds_program_design_storage(temp_db_env):
    db, _, backups_dir = temp_db_env
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        "CREATE TABLE training_programs (version INTEGER PRIMARY KEY, program_json TEXT NOT NULL);"
        "PRAGMA user_version = 32;"
    )

    apply_lazy_migrations(conn, "v32-program-design", db.ledgers_dir, backups_dir)

    columns = {row[1] for row in conn.execute("PRAGMA table_info(training_programs)")}
    tables = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert "design_version" in columns
    assert "program_design_offer" in tables
    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION


@pytest.mark.parametrize(
    ("legacy_value", "intake_value", "expected"),
    [
        ("Left shoulder impingement", None, ("shoulder", "Left shoulder impingement", 1)),
        ("None", "Left knee pain", ("knee", "Left knee pain", 1)),
        ("None", "None", (None, None, 0)),
    ],
)
def test_v27_upgrade_imports_a_non_none_injury_once(
    temp_db_env, legacy_value: str, intake_value: str | None, expected: tuple
):
    db, _, backups_dir = temp_db_env
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        "CREATE TABLE user_profile (id INTEGER PRIMARY KEY, injuries_or_limitations TEXT, updated_at TEXT);"
        "CREATE TABLE intake_answers (field TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL);"
        "PRAGMA user_version = 27;"
    )
    conn.execute(
        "INSERT INTO user_profile VALUES (1, ?, '2026-10-01T12:00:00+00:00')",
        (legacy_value,),
    )
    if intake_value is not None:
        conn.execute(
            "INSERT INTO intake_answers VALUES ('injuries_or_limitations', ?, '2026-10-02T12:00:00+00:00')",
            (json.dumps(intake_value),),
        )
    conn.commit()
    apply_lazy_migrations(conn, "injury-migration", db.ledgers_dir, backups_dir)
    first_count = conn.execute("SELECT COUNT(*) FROM injury_records").fetchone()[0]
    migrated_version = get_ledger_schema_version(conn)
    apply_lazy_migrations(conn, "injury-migration", db.ledgers_dir, backups_dir)
    body_area, description, expected_count = expected
    assert first_count == expected_count
    assert conn.execute("SELECT COUNT(*) FROM injury_records").fetchone()[0] == expected_count
    assert migrated_version == get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION
    if expected_count:
        record = conn.execute(
            "SELECT body_area, description, status, reported_at FROM injury_records"
        ).fetchone()
        assert tuple(record) == (
            body_area,
            description,
            "reported",
            "2026-10-02T12:00:00+00:00" if intake_value else "2026-10-01T12:00:00+00:00",
        )


def test_v28_upgrade_adds_physician_followup_and_exercise_clearance_schema(temp_db_env):
    db, _, backups_dir = temp_db_env
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        "CREATE TABLE injury_records (id TEXT PRIMARY KEY, body_area TEXT, description TEXT NOT NULL, "
        "reported_at TEXT NOT NULL, status TEXT NOT NULL, source_event_key TEXT, clarification_pending INTEGER NOT NULL DEFAULT 0);"
        "PRAGMA user_version = 28;"
    )

    apply_lazy_migrations(conn, "clearance-migration", db.ledgers_dir, backups_dir)

    injury_columns = {row[1] for row in conn.execute("PRAGMA table_info(injury_records)")}
    assert {
        "physician_followup_asked_at", "physician_followup_pending", "resolution_pending",
        "pending_exercise_id", "pending_exercise_name", "exercise_followup_asked_count",
    } <= injury_columns
    assert {row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    )} >= {"exercise_clearances", "pending_exercise_clearances"}
    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION


def test_v18_upgrade_adds_deload_choice(temp_db_env):
    db, ledgers_dir, _ = temp_db_env
    legacy_path = ledgers_dir / "v18lifter.db"
    conn = sqlite3.connect(legacy_path)
    conn.executescript(
        "CREATE TABLE user_profile (id INTEGER PRIMARY KEY, current_goal TEXT NOT NULL, updated_at TEXT NOT NULL);"
        "INSERT INTO user_profile VALUES (1, 'Strength', '2026-01-01T00:00:00+00:00');"
        "PRAGMA user_version = 18;"
    )
    conn.close()

    migrated = DatabaseManager(
        catalog_path=db.catalog_path,
        ledgers_dir=ledgers_dir,
        backups_dir=db.backups_dir,
        default_ledger_id="v18lifter",
    )
    try:
        assert get_ledger_schema_version(migrated.conn) == CURRENT_LEDGER_SCHEMA_VERSION
        assert migrated.ledger.conn.execute(
            "SELECT started_at FROM onboarding_analytics WHERE id = 1"
        ).fetchone() is None
        analytics_columns = {
            row[1] for row in migrated.ledger.conn.execute("PRAGMA table_info(onboarding_analytics)")
        }
        assert {"started_at", "completed_at"} <= analytics_columns
        assert migrated.ledger.get_deload_choice() is None
        migrated.ledger.set_deload_choice("undo")
        assert migrated.ledger.get_deload_choice() == "undo"
        assert migrated.ledger.consume_deload_choice() == "undo"
        assert migrated.ledger.get_deload_choice() is None
    finally:
        if migrated.ledger_conn is not None:
            migrated.ledger_conn.close()
        migrated.catalog_conn.close()


def test_v19_upgrade_adds_staple_substitute_storage_and_backfills_empty_list(temp_db_env):
    db, _, backups_dir = temp_db_env
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        "CREATE TABLE program_exercises (id TEXT PRIMARY KEY, day_id TEXT NOT NULL, exercise_id TEXT NOT NULL);"
        "INSERT INTO program_exercises VALUES ('program-exercise-1', 'day-1', '150');"
        "PRAGMA user_version = 19;"
    )
    apply_lazy_migrations(conn, "v19lifter", db.ledgers_dir, backups_dir)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(program_exercises)")}
    assert "suggested_substitutes_json" in columns
    assert conn.execute(
        "SELECT suggested_substitutes_json FROM program_exercises WHERE id = 'program-exercise-1'"
    ).fetchone()[0] == "[]"
    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION
    conn.close()


def test_v20_upgrade_allows_most_reps_records_without_backfilling(temp_db_env):
    db, _, backups_dir = temp_db_env
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE personal_records (
            id TEXT PRIMARY KEY,
            exercise_id TEXT NOT NULL,
            record_type TEXT NOT NULL CHECK (record_type IN ('max_weight', 'max_e1rm')),
            reps INTEGER,
            value REAL NOT NULL,
            prev_value REAL,
            achieved_at TEXT NOT NULL,
            session_id TEXT
        );
        INSERT INTO personal_records VALUES
            ('old', 'bench', 'max_weight', 5, 100, NULL, '2026-01-01', NULL);
        PRAGMA user_version = 20;
    """)

    apply_lazy_migrations(conn, "v20player", db.ledgers_dir, backups_dir)

    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION
    assert conn.execute(
        "SELECT id, record_type, value FROM personal_records"
    ).fetchall() == [("old", "max_weight", 100.0)]
    conn.execute(
        "INSERT INTO personal_records (id, exercise_id, record_type, reps, value, achieved_at)"
        " VALUES ('new', 'push_up', 'most_reps', 12, 12, '2026-01-02')"
    )
    assert conn.execute(
        "SELECT record_type, value FROM personal_records WHERE id = 'new'"
    ).fetchone() == ("most_reps", 12.0)
    conn.close()


def test_v22_upgrade_adds_program_drafts(temp_db_env):
    db, _, backups_dir = temp_db_env
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA user_version = 22")

    apply_lazy_migrations(conn, "v22player", db.ledgers_dir, backups_dir)

    columns = {row[1] for row in conn.execute("PRAGMA table_info(program_drafts)")}
    assert columns == {
        "assignment_id",
        "draft_json",
        "source_template_id",
        "created_at",
        "updated_at",
    }
    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION
    conn.close()


def test_v29_upgrade_preserves_legacy_program_and_draft_with_null_origin(temp_db_env):
    db, _, backups_dir = temp_db_env
    legacy_path = db.ledgers_dir / "v29player.db"
    conn = sqlite3.connect(legacy_path)
    conn.execute(
        "CREATE TABLE training_programs ("
        " id TEXT PRIMARY KEY, program_name TEXT, is_active INTEGER, created_at TEXT)"
    )
    conn.execute(
        "INSERT INTO training_programs (id, program_name, is_active, created_at)"
        " VALUES ('legacy-prog', 'Legacy Block', 1, '2026-01-01T00:00:00+00:00')"
    )
    conn.execute(
        "CREATE TABLE program_drafts ("
        " assignment_id TEXT PRIMARY KEY, draft_json TEXT, created_at TEXT, updated_at TEXT)"
    )
    legacy_draft = json.dumps({"program_name": "Legacy Draft", "days": []})
    conn.execute(
        "INSERT INTO program_drafts (assignment_id, draft_json, created_at, updated_at)"
        " VALUES ('asg:legacy', ?, '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')",
        (legacy_draft,),
    )
    conn.execute("PRAGMA user_version = 29")
    conn.commit()

    apply_lazy_migrations(conn, "v29player", db.ledgers_dir, backups_dir)
    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION
    program_columns = {
        row[1] for row in conn.execute("PRAGMA table_info(training_programs)")
    }
    draft_columns = {row[1] for row in conn.execute("PRAGMA table_info(program_drafts)")}
    assert "source_template_id" in program_columns
    assert "source_template_id" in draft_columns
    assert conn.execute(
        "SELECT program_name, source_template_id FROM training_programs WHERE id = 'legacy-prog'"
    ).fetchone() == ("Legacy Block", None)
    assert conn.execute(
        "SELECT draft_json, source_template_id FROM program_drafts WHERE assignment_id = 'asg:legacy'"
    ).fetchone() == (legacy_draft, None)

    # Reopen the file and reapply the public lazy-migration entry point twice.
    conn.close()
    conn = sqlite3.connect(legacy_path)
    apply_lazy_migrations(conn, "v29player", db.ledgers_dir, backups_dir)
    conn.close()
    conn = sqlite3.connect(legacy_path)
    apply_lazy_migrations(conn, "v29player", db.ledgers_dir, backups_dir)
    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION
    assert conn.execute(
        "SELECT draft_json, source_template_id FROM program_drafts WHERE assignment_id = 'asg:legacy'"
    ).fetchone() == (legacy_draft, None)
    conn.close()


@pytest.mark.parametrize(
    ("profile_weight", "expected_history"),
    [
        (73.4, [("2026-09-12", 73.4)]),
        (None, []),
    ],
)
def test_v24_upgrade_seeds_profile_weight_only_when_present(
    temp_db_env, monkeypatch, profile_weight, expected_history
):
    from database import migration_manager

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 9, 12, tzinfo=tz)

    monkeypatch.setattr(migration_manager, "datetime", FrozenDateTime)
    db, _, backups_dir = temp_db_env
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE user_profile (id INTEGER PRIMARY KEY, weight_kg REAL)")
    conn.execute("INSERT INTO user_profile VALUES (1, ?)", (profile_weight,))
    conn.execute("PRAGMA user_version = 24")
    conn.commit()

    apply_lazy_migrations(conn, "v24player", db.ledgers_dir, backups_dir)

    assert conn.execute("SELECT entry_date, weight_kg FROM weight_history").fetchall() == expected_history
    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION
    conn.close()


def test_weight_trend_filters_window_and_reports_endpoint_change(temp_db_env, monkeypatch):
    from datetime import datetime

    from service import weight_history
    from service.weight_history import WeightTrendQuery, get_weight_trend

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 1, 29, tzinfo=tz)

    monkeypatch.setattr(weight_history, "datetime", FrozenDateTime)

    db, _, _ = temp_db_env
    with db.open_ledger("alice") as ledger:
        ledger.upsert_weight_history_entry("2025-12-31", 82.0)
        ledger.upsert_weight_history_entry("2026-01-01", 80.0)
        ledger.upsert_weight_history_entry("2026-01-10", 78.5)
        ledger.upsert_weight_history_entry("2026-01-29", 77.0)

    trend = get_weight_trend(db, WeightTrendQuery("alice", 4))

    assert [(point.date.isoformat(), point.weight_kg) for point in trend.points] == [
        ("2026-01-01", 80.0),
        ("2026-01-10", 78.5),
        ("2026-01-29", 77.0),
    ]
    assert trend.change_kg == -3.0


def test_v25_upgrade_adds_nullable_target_weight(temp_db_env):
    db, _, backups_dir = temp_db_env
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE user_profile (id INTEGER PRIMARY KEY, weight_kg REAL)")
    conn.execute("INSERT INTO user_profile VALUES (1, 73.0)")
    conn.execute("PRAGMA user_version = 25")
    conn.commit()

    apply_lazy_migrations(conn, "v25player", db.ledgers_dir, backups_dir)

    columns = {row[1] for row in conn.execute("PRAGMA table_info(user_profile)")}
    assert "target_weight_kg" in columns
    assert conn.execute("SELECT target_weight_kg FROM user_profile").fetchone() == (None,)
    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION
    conn.close()


def test_weight_trend_empty_and_one_point_have_no_change(temp_db_env, monkeypatch):
    from datetime import datetime

    from service import weight_history
    from service.weight_history import WeightTrendQuery, get_weight_trend

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 2, 1, tzinfo=tz)

    monkeypatch.setattr(weight_history, "datetime", FrozenDateTime)

    db, _, _ = temp_db_env
    day = calendar_date(2026, 2, 1)
    query = WeightTrendQuery("alice", 4)
    empty = get_weight_trend(db, query)
    assert empty.points == ()
    assert empty.change_kg is None

    with db.open_ledger("alice") as ledger:
        ledger.upsert_weight_history_entry(day.isoformat(), 75.0)

    one = get_weight_trend(db, query)
    assert [(point.date, point.weight_kg) for point in one.points] == [(day, 75.0)]
    assert one.change_kg is None


def test_v23_upgrade_adds_tempo_to_program_exercises(temp_db_env):
    db, _, backups_dir = temp_db_env
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        "CREATE TABLE program_exercises (id TEXT PRIMARY KEY, notes TEXT);"
        "INSERT INTO program_exercises VALUES ('exercise-1', 'Keep control');"
        "PRAGMA user_version = 23;"
    )

    apply_lazy_migrations(conn, "v23player", db.ledgers_dir, backups_dir)

    columns = {row[1] for row in conn.execute("PRAGMA table_info(program_exercises)")}
    assert "tempo" in columns
    assert conn.execute(
        "SELECT notes, tempo FROM program_exercises WHERE id = 'exercise-1'"
    ).fetchone() == ("Keep control", None)
    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION
    conn.close()


def test_atomic_backup_and_restore(temp_db_env):
    db, ledgers_dir, backups_dir = temp_db_env
    db.ledger.add_chat_message("user", "Hello backup test")

    snapshot_path = backups_dir / "alice" / "test_snap.db"
    create_atomic_backup(db.conn, snapshot_path)
    assert snapshot_path.is_file()

    # Clear chat in active DB
    db.ledger.clear_chat_history()
    assert len(db.ledger.get_chat_history()) == 0

    # Restore from snapshot
    restore_atomic_backup(snapshot_path, db.conn)
    history = db.ledger.get_chat_history()
    assert len(history) == 1
    assert history[0]["content"] == "Hello backup test"


def test_rolling_backup_pruning(tmp_path: Path):
    ledger_backup_dir = tmp_path / "backups" / "bob"
    ledger_backup_dir.mkdir(parents=True)

    # Create 5 rolling backups and 1 immutable pre-migration backup
    for i in range(5):
        f = ledger_backup_dir / f"bob_auto_20260901_0{i}.db"
        f.write_text("test")
    pre_mig = ledger_backup_dir / "bob_pre_v1_to_v2_20260901_00.db"
    pre_mig.write_text("pre-migration")

    prune_ledger_backups(ledger_backup_dir, max_rolling=3)

    remaining = list(ledger_backup_dir.glob("*.db"))
    assert pre_mig in remaining  # Immutable backup preserved
    rolling = [f for f in remaining if "_pre_v" not in f.name]
    assert len(rolling) == 3


def test_lazy_migration_execution_and_rollback(temp_db_env, monkeypatch):
    db, ledgers_dir, backups_dir = temp_db_env

    # Simulate an upgrade from v1 to v2
    def mock_migrate_v1_to_v2(conn: sqlite3.Connection):
        conn.execute("ALTER TABLE user_profile ADD COLUMN test_column TEXT DEFAULT 'migrated';")

    saved_entry = MIGRATION_REGISTRY.get(1)
    saved_v2_entry = MIGRATION_REGISTRY.get(2)
    MIGRATION_REGISTRY[1] = mock_migrate_v1_to_v2
    try:
        # Reset version to 1 to simulate pending migration to v2
        set_ledger_schema_version(db.conn, 1)
        db.conn.commit()

        apply_lazy_migrations(
            conn=db.conn,
            username="alice",
            ledgers_dir=ledgers_dir,
            backups_dir=backups_dir,
            target_version=2,
        )

        assert get_ledger_schema_version(db.conn) == 2
        cursor = db.conn.cursor()
        cursor.execute("SELECT test_column FROM user_profile LIMIT 1;")
        # Should succeed without error

        # Test failure rollback: migration raises exception
        def failing_v2_to_v3(conn: sqlite3.Connection):
            conn.execute("INVALID SQL SYNTAX HERE;")

        MIGRATION_REGISTRY[2] = failing_v2_to_v3
        with pytest.raises(RuntimeError, match="Database migration aborted and reverted"):
            apply_lazy_migrations(
                conn=db.conn,
                username="alice",
                ledgers_dir=ledgers_dir,
                backups_dir=backups_dir,
                target_version=3,
            )

        # Version must have rolled back to 2
        assert get_ledger_schema_version(db.conn) == 2
    finally:
        if saved_entry is None:
            MIGRATION_REGISTRY.pop(1, None)
        else:
            MIGRATION_REGISTRY[1] = saved_entry
        if saved_v2_entry is None:
            MIGRATION_REGISTRY.pop(2, None)
        else:
            MIGRATION_REGISTRY[2] = saved_v2_entry


def test_assistant_memory_persistence_and_user_separation(temp_db_env):
    db, ledgers_dir, _ = temp_db_env
    db.ledger.upsert_player_profile({})
    profile = db.ledger.get_player_profile()
    assert db.ledger.get_assistant_memory() == {}
    db.ledger.set_assistant_memory("preferred_name", "Alice")
    db.ledger.set_assistant_memory("preferred_name", "O'Connor")
    assert db.ledger.get_assistant_memory() == {"preferred_name": "O'Connor"}
    assert db._test_ledger_id == "alice"
    assert db.ledger.get_player_profile() == profile
    assert sorted(path.name for path in ledgers_dir.glob("*.db")) == ["alice.db"]
    db.ledger.clear_chat_history()
    db.create_ledger_schema()
    assert db.ledger.get_assistant_memory() == {"preferred_name": "O'Connor"}
    db.switch_user("bob")
    assert db.ledger.get_assistant_memory() == {}
    db.ledger.set_assistant_memory("preferred_name", "Bob")
    db.switch_user("alice")
    assert db.ledger.get_assistant_memory() == {"preferred_name": "O'Connor"}
    db.switch_user("bob")
    assert db.ledger.get_assistant_memory() == {"preferred_name": "Bob"}


@pytest.mark.parametrize("key", ["name", "username", "custom_instructions", "", "preferred_name'; --"])
def test_assistant_memory_rejects_unsupported_keys(temp_db_env, key):
    db, _, _ = temp_db_env
    with pytest.raises(ValueError, match="Unsupported"):
        db.ledger.set_assistant_memory(key, "Alice")
    assert db.ledger.get_assistant_memory() == {}


@pytest.mark.parametrize("value", [None, 12, True, {}, [], "", "   ", "A" * 61, "Alice\nBob", "A\x00B"])
def test_assistant_memory_rejects_invalid_values(temp_db_env, value):
    db, _, _ = temp_db_env
    db.ledger.set_assistant_memory("preferred_name", "Alice")
    with pytest.raises(ValueError, match="Preferred name"):
        db.ledger.set_assistant_memory("preferred_name", value)
    assert db.ledger.get_assistant_memory() == {"preferred_name": "Alice"}


@pytest.mark.parametrize("value", ["A", "A" * 60, "Élodie", "Anne-Marie", "O'Connor"])
def test_assistant_memory_accepts_bounded_names(temp_db_env, value):
    db, _, _ = temp_db_env
    db.ledger.set_assistant_memory("preferred_name", value)
    assert db.ledger.get_assistant_memory() == {"preferred_name": value}


@pytest.mark.parametrize("version", [0, CURRENT_LEDGER_SCHEMA_VERSION])
def test_existing_ledger_gets_assistant_memory_idempotently(temp_db_env, version):
    db, _, _ = temp_db_env
    db.ledger.upsert_player_profile({})
    profile = db.ledger.get_player_profile()
    db.ledger.add_chat_message("user", "Preserve history")
    db.ledger.log_workout_session("old", "2026-09-16", "Upper", "2026-09-16T10:00:00", None)
    db.ledger.log_workout_set("old-set", "old", "missing", 1, 10.0, 8, 8.0)
    db.conn.execute("DROP TABLE assistant_memory")
    set_ledger_schema_version(db.conn, version)
    db.conn.commit()
    db.switch_user("bob")
    db.switch_user("alice")
    assert db.ledger.get_assistant_memory() == {}
    db.ledger.set_assistant_memory("preferred_name", "Alice")
    db.create_ledger_schema()
    db.create_ledger_schema()
    assert db.ledger.get_assistant_memory() == {"preferred_name": "Alice"}
    assert db.ledger.get_player_profile() == profile
    assert db.ledger.get_chat_history()[0]["content"] == "Preserve history"
    assert db.ledger.get_latest_session_summary()["sets_count"] == 1
    assert get_ledger_schema_version(db.conn) == CURRENT_LEDGER_SCHEMA_VERSION


def test_v38_lazy_migration_adds_nutrition_authority_assignment_id(temp_db_env):
    db, ledgers_dir, backups_dir = temp_db_env
    conn = db.conn
    conn.execute("ALTER TABLE nutrition_plan_versions DROP COLUMN authority_assignment_id")
    set_ledger_schema_version(conn, 38)
    conn.commit()
    apply_lazy_migrations(conn, "nutrition-v38", ledgers_dir, backups_dir)
    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION
    assert conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='nutrition_pace_proposals'"
    ).fetchone() is not None
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "nutrition_adherence" in tables
    assert "authority_assignment_id" in {
        row[1] for row in conn.execute("PRAGMA table_info(nutrition_plan_versions)")
    }
    assert [row[2] for row in conn.execute(
        "PRAGMA index_info(idx_nutrition_pace_pending)")
    ] == ["plan_version_id"]
    db.ledger.upsert_nutrition_adherence("2026-10-24", "roughly")
    assert db.ledger.list_nutrition_adherence("2026-10-24", "2026-10-24") == [
        {"date": "2026-10-24", "value": "roughly", "source": "answered"}
    ]
    conn.execute("INSERT INTO nutrition_adherence(entry_date, value, source, created_at) "
                 "VALUES('2026-10-25', 'off', 'computed', 'now')")
    assert conn.execute("SELECT source FROM nutrition_adherence WHERE entry_date='2026-10-25'").fetchone()[0] == "computed"
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO nutrition_adherence(entry_date, value, source, created_at) "
                     "VALUES('2026-10-25', 'unknown', 'answered', 'now')")


def test_v37_to_v38_lazy_migration_adds_nutrition_goal_offer_dismissals(temp_db_env):
    db, ledgers_dir, backups_dir = temp_db_env
    conn = db.conn
    conn.execute("DROP TABLE nutrition_goal_offer_dismissals")
    conn.execute("DROP TABLE nutrition_goal_offer_snapshots")
    set_ledger_schema_version(conn, 37)
    conn.commit()
    apply_lazy_migrations(conn, "nutrition-offer-v36", ledgers_dir, backups_dir, target_version=38)
    assert get_ledger_schema_version(conn) == 38
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"nutrition_goal_offer_dismissals", "nutrition_goal_offer_snapshots"} <= tables


def test_latest_session_summary_uses_real_working_sets(temp_db_env):
    db, _, _ = temp_db_env
    db.catalog_conn.executemany(
        "INSERT INTO exercises (id, name, body_part, target_muscle, equipment) "
        "VALUES (?, ?, 'Test', 'Test', 'Test')",
        [("bench", "Bench press"), ("row", "Row"), ("warmup", "Warmup only")],
    )
    db.catalog_conn.commit()
    db.ledger.log_workout_session("old", "2026-09-15", "Old", "2026-09-15T12:00:00", None)
    db.ledger.log_workout_set("old-set", "old", "bench", 1, 200, 20, 8)
    db.ledger.log_workout_session("latest'; --", "2026-09-16", "Upper", "2026-09-16T12:00:00", None, 3)
    for set_id, exercise_id, index, weight, reps, warmup in [
        ("b1", "bench", 1, 100, 8, 0),
        ("b2", "bench", 2, 90, 10, 0),
        ("r1", "row", 1, 50, 12, 0),
        ("bw", "bench", 0, 20, 15, 1),
        ("w1", "warmup", 1, 30, 10, 1),
        ("m1", "missing", 1, 0, 10, 0),
    ]:
        db.ledger.log_workout_set(set_id, "latest'; --", exercise_id, index, weight, reps, 8, warmup)
    expected = {
        "session_id": "latest'; --",
        "session_date": "2026-09-16",
        "split_name": "Upper",
        "readiness_score": 3,
        "program_version": None,
        "active_program_version_at_sync": None,
        "uploaded_at": None,
        "edited_at": None,
        "corrections": [],
        "sets_count": 4,
        "total_volume_kg": 2300.0,
        "exercises": [
            {"name": "Bench press", "sets": 2, "reps": 18, "volume_kg": 1700.0},
            {"name": "missing", "sets": 1, "reps": 10, "volume_kg": 0.0},
            {"name": "Row", "sets": 1, "reps": 12, "volume_kg": 600.0},
        ],
        "divergences": [],
        "warmup_movements": [],
        "cardio": None,
    }
    assert db.ledger.get_latest_session_summary() == expected
    db.switch_user("bob")
    assert db.ledger.get_latest_session_summary() is None
    db.ledger.log_workout_session("bob", "2026-09-17", "Lower", "2026-09-17T12:00:00", None)
    assert db.ledger.get_latest_session_summary()["split_name"] == "Lower"
    db.switch_user("alice")
    assert db.ledger.get_latest_session_summary() == expected


def test_latest_session_summary_empty_and_warmup_only(temp_db_env):
    db, _, _ = temp_db_env
    assert db.ledger.get_latest_session_summary() is None
    db.ledger.log_workout_session("old", "2026-09-15", "Old", "2026-09-15T12:00:00", None)
    db.ledger.log_workout_set("old-set", "old", "bench", 1, 100, 8, 8)
    db.ledger.log_workout_session("empty", "2026-09-16", "Empty", "2026-09-16T12:00:00", None, None)
    expected = {
        "session_id": "empty",
        "session_date": "2026-09-16",
        "split_name": "Empty",
        "readiness_score": None,
        "program_version": None,
        "active_program_version_at_sync": None,
        "uploaded_at": None,
        "edited_at": None,
        "corrections": [],
        "sets_count": 0,
        "total_volume_kg": 0.0,
        "exercises": [],
        "divergences": [],
        "warmup_movements": [],
        "cardio": None,
    }
    assert db.ledger.get_latest_session_summary() == expected
    db.ledger.log_workout_set("warmup", "empty", "bench", 1, 20, 10, 5, 1)
    assert db.ledger.get_latest_session_summary() == expected


def test_latest_session_summary_deterministic_ordering(temp_db_env):
    db, _, _ = temp_db_env
    for session_id, date, started_at in [
        ("latest-date", "2026-09-16", "2026-09-16T08:00:00"),
        ("backdated", "2026-09-15", "2026-09-17T12:00:00"),
    ]:
        db.ledger.log_workout_session(session_id, date, session_id, started_at, None)
    assert db.ledger.get_latest_session_summary()["split_name"] == "latest-date"
    db.ledger.log_workout_session("later-start", "2026-09-16", "Later start", "2026-09-16T10:00:00", None)
    db.ledger.log_workout_session("early-start", "2026-09-16", "Early start", "2026-09-16T07:00:00", None)
    assert db.ledger.get_latest_session_summary()["split_name"] == "Later start"
    db.ledger.log_workout_session("tie", "2026-09-16", "Tie", "2026-09-16T10:00:00", None)
    assert db.ledger.get_latest_session_summary()["split_name"] == "Tie"
    assert db.ledger.get_latest_session_summary()["split_name"] == "Tie"


def test_session_comparison_empty_and_user_isolation(temp_db_env):
    db, _, _ = temp_db_env
    assert db.ledger.get_session_comparison_context() is None
    db.ledger.log_workout_session("empty", "2026-09-16", "Upper", "2026-09-16T08:00:00", None, None, "Rested")
    expected = {
        "best_set_convention": "heaviest weight, then most reps, then earliest set_index",
        "session": {
            "id": "empty",
            "session_date": "2026-09-16",
            "started_at": "2026-09-16T08:00:00",
            "split_name": "Upper",
            "readiness_score": None,
            "session_notes": "Rested",
        },
        "previous_session": None,
        "exercises": [],
    }
    assert db.ledger.get_session_comparison_context() == expected
    db.ledger.log_workout_set("warmup", "empty", "bench", 0, 20, 10, 5, 1)
    assert db.ledger.get_session_comparison_context() == expected
    db.switch_user("bob")
    assert db.ledger.get_session_comparison_context() is None
    db.switch_user("alice")
    assert db.ledger.get_session_comparison_context() == expected


def test_session_comparison_exact_baselines_and_bounded_queries(temp_db_env):
    db, _, _ = temp_db_env
    db.catalog_conn.executemany(
        "INSERT INTO exercises (id, name, body_part, target_muscle, equipment) "
        "VALUES (?, ?, 'Test', 'Test', 'Test')",
        [("bench", "Press"), ("variant", "Press"), ("row", "Row")],
    )
    db.catalog_conn.commit()
    for session_id, date, start in [
        ("older", "2026-09-14", "2026-09-14T10:00:00"),
        ("baseline", "2026-09-16", "2026-09-16T08:00:00"),
        ("global-previous", "2026-09-16", "2026-09-16T09:00:00"),
        ("current'; --", "2026-09-16", "2026-09-16T10:00:00"),
        ("backdated", "2026-09-15", "2026-09-17T12:00:00"),
    ]:
        db.ledger.log_workout_session(session_id, date, session_id, start, None, 3, session_id + " notes")
    for set_id, session_id, exercise_id, index, weight, reps, rpe, warmup in [
        ("older", "older", "bench", 1, 150, 20, 8, 0),
        ("b2", "baseline", "bench", 2, 90, 8, 8, 0),
        ("b1", "baseline", "bench", 1, 90, 8, 9, 0),
        ("bw", "baseline", "bench", 0, 300, 30, 8, 1),
        ("variant", "global-previous", "variant", 1, 200, 20, 8, 0),
        ("warm-bench", "global-previous", "bench", 0, 200, 20, 8, 1),
        ("row", "global-previous", "row", 1, 50, 10, 8, 0),
        ("c3", "current'; --", "bench", 3, 100, 10, 7, 0),
        ("c2", "current'; --", "bench", 2, 100, 10, 8, 0),
        ("c1", "current'; --", "bench", 1, 100, 8, 8, 0),
        ("c4", "current'; --", "bench", 4, 80, 30, 8, 0),
        ("cw", "current'; --", "bench", 0, 400, 40, 8, 1),
        ("warm-only", "current'; --", "warm-only", 0, 20, 10, 8, 1),
        ("new", "current'; --", "missing'; --", 1, 0, 10, None, 0),
        ("current-row", "current'; --", "row", 1, 50, 10, 8, 0),
        ("backdated-set", "backdated", "bench", 1, 500, 50, 8, 0),
    ]:
        db.ledger.log_workout_set(set_id, session_id, exercise_id, index, weight, reps, rpe, warmup)
    summary = db.ledger.get_latest_session_summary()
    queries = []
    db.conn.set_trace_callback(queries.append)
    try:
        context = db.ledger.get_session_comparison_context()
    finally:
        db.conn.set_trace_callback(None)
    assert db.ledger.get_latest_session_summary() == summary
    assert context["session"]["id"] == "current'; --"
    assert context["session"]["session_notes"] == "current'; -- notes"
    assert context["previous_session"]["id"] == "global-previous"
    assert [e["exercise_id"] for e in context["exercises"]] == ["missing'; --", "bench", "row"]
    missing, bench, row = context["exercises"]
    assert missing["name"] == "missing'; --"
    assert missing["previous"] is None
    assert missing["status"] == "insufficient_data"
    assert missing["deltas"] == dict.fromkeys(["load_kg", "reps", "sets", "volume_kg", "e1rm"])
    assert bench["previous"]["session"]["id"] == "baseline"
    assert bench["previous"]["session"]["session_notes"] == "baseline notes"
    assert bench["previous"]["best_set"] == {"set_index": 1, "weight_kg": 90, "reps": 8, "rpe": 9}
    assert bench["current"] == {
        "sets": [
            {"set_index": 1, "weight_kg": 100, "reps": 8, "rpe": 8},
            {"set_index": 2, "weight_kg": 100, "reps": 10, "rpe": 8},
            {"set_index": 3, "weight_kg": 100, "reps": 10, "rpe": 7},
            {"set_index": 4, "weight_kg": 80, "reps": 30, "rpe": 8},
        ],
        "sets_count": 4,
        "total_reps": 58,
        "volume_kg": 5200,
        "best_set": {"set_index": 2, "weight_kg": 100, "reps": 10, "rpe": 8},
        "e1rm": pytest.approx(140),
    }
    assert bench["deltas"] == {
        "load_kg": 10, "reps": 2, "sets": 2, "volume_kg": 3760, "e1rm": pytest.approx(23),
    }
    assert bench["status"] == "improvement"
    assert row["previous"]["session"] == context["previous_session"]
    assert row["status"] == "unchanged"
    assert set(bench) == {"exercise_id", "name", "current", "previous", "deltas", "status"}
    assert set(bench["previous"]) == set(bench["current"]) | {"session"}
    normalized = [" ".join(query.lower().split()) for query in queries]
    assert normalized[0].endswith("limit 2")
    baseline_queries = [query for query in normalized if "and exists" in query]
    assert len(baseline_queries) == 3
    assert all("(s.session_date, s.started_at, s.rowid) <" in query and query.endswith("limit 1") for query in baseline_queries)
    set_queries = [query for query in normalized if query.startswith("select ws.set_index")]
    assert len(set_queries) == 5
    assert all("ws.session_id =" in query and "ws.exercise_id =" in query for query in set_queries)


def test_session_comparison_same_day_rowid_ties(temp_db_env):
    db, _, _ = temp_db_env
    for session_id, start in [("first", "10:00:00"), ("earlier", "07:00:00"), ("tie", "10:00:00")]:
        db.ledger.log_workout_session(session_id, "2026-09-16", "Upper", "2026-09-16T" + start, None)
        db.ledger.log_workout_set(session_id, session_id, "bench", 1, 100, 8, 8)
    context = db.ledger.get_session_comparison_context()
    assert context["session"]["id"] == "tie"
    assert context["previous_session"]["id"] == "first"
    assert context["exercises"][0]["previous"]["session"]["id"] == "first"
    assert db.ledger.get_session_comparison_context() == context


@pytest.mark.parametrize(
    "previous,current,status",
    [
        ((100, 8, 8), (110, 9, 8), "improvement"),
        ((100, 8, 8), (90, 7, 8), "decline"),
        ((100, 8, 8), (100, 8, 8), "unchanged"),
        ((100, 8, 8), (110, 7, 8), "mixed"),
        ((100, 8, 8), (100, 8, 7), "improvement"),
        ((100, 8, 8), (100, 8, 9), "decline"),
        ((100, 8, 6), (100, 9, 10), "mixed"),
        # An unrated best set is scored with set_e1rm (plain Epley), so the
        # comparison reports its real status instead of refusing (#111).
        ((100, 8, None), (110, 9, 8), "improvement"),
        ((100, 8, 8), (110, 9, None), "improvement"),
        ((100, 8, None), (110, 9, None), "improvement"),
        ((0, 8, 8), (0, 9, 8), "improvement"),
        ((0, 8, None), (0, 9, None), "improvement"),
    ],
)
def test_session_comparison_strength_scores_unrated_best_sets_too(temp_db_env, previous, current, status):
    db, _, _ = temp_db_env
    for session_id, date, values in [("previous", "2026-09-15", previous), ("current", "2026-09-16", current)]:
        db.ledger.log_workout_session(session_id, date, "Upper", date + "T10:00:00", None)
        db.ledger.log_workout_set(session_id, session_id, "bench", 1, *values)
        db.ledger.log_workout_set(session_id + "-backoff", session_id, "bench", 2, 0, 1, 8)
    exercise = db.ledger.get_session_comparison_context()["exercises"][0]
    assert exercise["status"] == status
    assert exercise["deltas"]["load_kg"] == current[0] - previous[0]
    assert exercise["deltas"]["reps"] == current[1] - previous[1]
    assert exercise["deltas"]["volume_kg"] == current[0] * current[1] - previous[0] * previous[1]
    for key, values in [("previous", previous), ("current", current)]:
        if values[0] <= 0:
            # No load, no e1RM.
            assert exercise[key]["e1rm"] is None
        else:
            # Rated or not, a set with a load is scored through set_e1rm; an
            # unrated one is plain Epley (#111).
            assert exercise[key]["e1rm"] == pytest.approx(
                set_e1rm(values[0], values[1], values[2]), abs=0.01
            )
    if exercise["previous"]["e1rm"] is None or exercise["current"]["e1rm"] is None:
        assert exercise["deltas"]["e1rm"] is None


@pytest.mark.parametrize("extra_session", ["previous", "current"])
def test_session_comparison_volume_and_sets_do_not_decide_strength(temp_db_env, extra_session):
    db, _, _ = temp_db_env
    for session_id, date in [("previous", "2026-09-15"), ("current", "2026-09-16")]:
        db.ledger.log_workout_session(session_id, date, "Upper", date + "T10:00:00", None)
        db.ledger.log_workout_set(session_id, session_id, "bench", 1, 100, 8, 8)
    db.ledger.log_workout_set("extra", extra_session, "bench", 2, 80, 10, 8)
    exercise = db.ledger.get_session_comparison_context()["exercises"][0]
    sign = 1 if extra_session == "current" else -1
    assert exercise["deltas"] == {"load_kg": 0, "reps": 0, "sets": sign, "volume_kg": sign * 800, "e1rm": 0}
    assert exercise["status"] == "unchanged"


def test_v1_to_v2_adds_password_hash_preserving_data(temp_db_env):

    from database.migration_manager import CURRENT_LEDGER_SCHEMA_VERSION, get_ledger_schema_version

    db, ledgers_dir, _ = temp_db_env
    # Craft a legacy v1 ledger: no password_hash column, stamped v1.
    legacy_path = ledgers_dir / "legacy.db"
    conn = sqlite3.connect(legacy_path)
    conn.execute(
        "CREATE TABLE user_profile (id INTEGER PRIMARY KEY, current_goal TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )
    conn.execute("INSERT INTO user_profile VALUES (1, 'Strength', '2026-01-01T00:00:00+00:00')")
    conn.execute("PRAGMA user_version = 1")
    conn.commit()
    conn.close()
    # Fresh manager so the legacy file migrates on mount.
    migrated = DatabaseManager(
        catalog_path=db.catalog_path, ledgers_dir=ledgers_dir, backups_dir=db.backups_dir, default_ledger_id="legacy"
    )
    try:
        assert get_ledger_schema_version(migrated.conn) == CURRENT_LEDGER_SCHEMA_VERSION
        tables = {row[0] for row in migrated.conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert "auth_credentials" in tables
        assert migrated.ledger.get_player_profile()["current_goal"] == "Strength"
        assert migrated.ledger.get_password_hash() is None
        assert migrated.ledger.get_token_version() == 1
    finally:
        if migrated.ledger_conn is not None:
            migrated.ledger_conn.close()
        migrated.catalog_conn.close()


def test_v2_to_v3_adds_token_version_preserving_hash(temp_db_env):

    from database.migration_manager import CURRENT_LEDGER_SCHEMA_VERSION, get_ledger_schema_version

    db, ledgers_dir, _ = temp_db_env
    # Craft a v2 ledger: auth_credentials without token_version, stamped v2.
    legacy_path = ledgers_dir / "v2user.db"
    conn = sqlite3.connect(legacy_path)
    conn.execute(
        "CREATE TABLE user_profile (id INTEGER PRIMARY KEY, current_goal TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )
    conn.execute("INSERT INTO user_profile VALUES (1, 'Strength', '2026-01-01T00:00:00+00:00')")
    conn.execute(
        "CREATE TABLE auth_credentials (id INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1),"
        " password_hash TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )
    conn.execute("INSERT INTO auth_credentials VALUES (1, '$2b$12$fakehash', '2026-01-01T00:00:00+00:00')")
    conn.execute("PRAGMA user_version = 2")
    conn.commit()
    conn.close()
    migrated = DatabaseManager(
        catalog_path=db.catalog_path, ledgers_dir=ledgers_dir, backups_dir=db.backups_dir, default_ledger_id="v2user"
    )
    try:
        assert get_ledger_schema_version(migrated.conn) == CURRENT_LEDGER_SCHEMA_VERSION
        assert migrated.ledger.get_password_hash() == "$2b$12$fakehash"
        assert migrated.ledger.get_token_version() == 1
        assert migrated.ledger.bump_token_version() == 2
        assert migrated.ledger.get_token_version() == 2
        assert migrated.ledger.get_password_hash() == "$2b$12$fakehash"
    finally:
        if migrated.ledger_conn is not None:
            migrated.ledger_conn.close()
        migrated.catalog_conn.close()


def test_v3_to_v4_backfills_personal_records(temp_db_env):

    from database.migration_manager import CURRENT_LEDGER_SCHEMA_VERSION, get_ledger_schema_version

    db, ledgers_dir, _ = temp_db_env
    legacy_path = ledgers_dir / "v3lifter.db"
    conn = sqlite3.connect(legacy_path)
    conn.executescript("""
        CREATE TABLE user_profile (id INTEGER PRIMARY KEY, current_goal TEXT NOT NULL, updated_at TEXT NOT NULL);
        INSERT INTO user_profile VALUES (1, 'Strength', '2026-01-01T00:00:00+00:00');
        CREATE TABLE auth_credentials (
            id INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1), password_hash TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        INSERT INTO auth_credentials VALUES (1, '$2b$12$fakehash', '2026-01-01T00:00:00+00:00');
        CREATE TABLE workout_sessions (id TEXT PRIMARY KEY, session_date TEXT, started_at TEXT);
        INSERT INTO workout_sessions VALUES ('s1', '2026-01-01', '2026-01-01T10:00:00+00:00');
        INSERT INTO workout_sessions VALUES ('s2', '2026-02-01', '2026-02-01T10:00:00+00:00');
        CREATE TABLE workout_sets (
            id TEXT PRIMARY KEY, session_id TEXT, exercise_id TEXT, set_index INTEGER,
            weight_kg REAL, reps INTEGER, rpe REAL, is_warmup INTEGER, logged_at TEXT
        );
        INSERT INTO workout_sets VALUES ('w1', 's1', 'squat', 1, 100, 5, 8.0, 0, '2026-01-01T10:05:00+00:00');
        INSERT INTO workout_sets VALUES ('w2', 's2', 'squat', 1, 100, 5, 8.0, 0, '2026-02-01T10:05:00+00:00');
        INSERT INTO workout_sets VALUES ('w3', 's2', 'squat', 2, 105, 3, 9.0, 0, '2026-02-01T10:10:00+00:00');
        INSERT INTO workout_sets VALUES ('w4', 's1', 'squat', 0, 60, 5, 8.0, 1, '2026-01-01T10:00:00+00:00');
    """)
    conn.execute("PRAGMA user_version = 3")
    conn.commit()
    conn.close()

    migrated = DatabaseManager(
        catalog_path=db.catalog_path, ledgers_dir=ledgers_dir, backups_dir=db.backups_dir, default_ledger_id="v3lifter"
    )
    try:
        assert get_ledger_schema_version(migrated.conn) == CURRENT_LEDGER_SCHEMA_VERSION
        rows = migrated.conn.execute("""
            SELECT record_type, reps, value, prev_value, achieved_at, session_id
            FROM personal_records
            ORDER BY record_type, reps
        """).fetchall()
        assert [(r["record_type"], r["reps"]) for r in rows] == [
            ("max_e1rm", 5),
            ("max_weight", 3),
            ("max_weight", 5),
        ]
        # Oldest e1RM/5-rep exposure wins the tie: first-achievement semantics at s1.
        e1rm_row = rows[0]
        assert e1rm_row["value"] == pytest.approx(100 * (1 + 7.0 / 30), abs=0.01)
        assert e1rm_row["session_id"] == "s1"
        assert e1rm_row["achieved_at"] == "2026-01-01T10:05:00+00:00"
        three_rep = rows[1]
        assert three_rep["value"] == 105
        assert three_rep["session_id"] == "s2"
        # Warmups never seed records.
        assert all(r["prev_value"] is None for r in rows)
        assert len(rows) == 3
    finally:
        if migrated.ledger_conn is not None:
            migrated.ledger_conn.close()
        migrated.catalog_conn.close()


def test_v4_to_v5_adds_program_slot_and_warmup_columns(temp_db_env):

    db, ledgers_dir, _ = temp_db_env
    legacy_path = ledgers_dir / "v4lifter.db"
    conn = sqlite3.connect(legacy_path)
    conn.executescript("""
        CREATE TABLE user_profile (id INTEGER PRIMARY KEY, current_goal TEXT NOT NULL, updated_at TEXT NOT NULL);
        INSERT INTO user_profile VALUES (1, 'Strength', '2026-01-01T00:00:00+00:00');
        CREATE TABLE training_programs (
            id TEXT PRIMARY KEY, program_name TEXT NOT NULL, name TEXT NOT NULL,
            split_type TEXT NOT NULL, weekly_frequency INTEGER NOT NULL,
            is_active INTEGER DEFAULT 1, created_at TEXT NOT NULL
        );
        INSERT INTO training_programs VALUES ('p1', 'Legacy', 'Legacy', 'Upper/Lower', 4, 1, '2026-01-01T00:00:00+00:00');
        CREATE TABLE program_days (
            id TEXT PRIMARY KEY, program_id TEXT NOT NULL, day_name TEXT NOT NULL, day_order INTEGER NOT NULL
        );
        INSERT INTO program_days VALUES ('d1', 'p1', 'Upper', 1);
        CREATE TABLE program_exercises (
            id TEXT PRIMARY KEY, day_id TEXT NOT NULL, exercise_id TEXT NOT NULL, order_in_day INTEGER NOT NULL,
            target_sets INTEGER NOT NULL, target_reps_min INTEGER NOT NULL, target_reps_max INTEGER NOT NULL,
            target_rpe REAL, rest_seconds INTEGER DEFAULT 120, notes TEXT
        );
        INSERT INTO program_exercises VALUES ('e1', 'd1', 'bench', 1, 3, 6, 10, 8.5, 120, 'cue');
    """)
    conn.execute("PRAGMA user_version = 4")
    conn.commit()
    conn.close()

    migrated = DatabaseManager(
        catalog_path=db.catalog_path, ledgers_dir=ledgers_dir, backups_dir=db.backups_dir, default_ledger_id="v4lifter"
    )
    try:
        assert get_ledger_schema_version(migrated.conn) == CURRENT_LEDGER_SCHEMA_VERSION
        program_cols = {r[1] for r in migrated.conn.execute("PRAGMA table_info(training_programs)")}
        assert "instructions" in program_cols
        day_cols = {r[1] for r in migrated.conn.execute("PRAGMA table_info(program_days)")}
        assert {"warmup_json", "cardio"}.issubset(day_cols)
        exercise_cols = {r[1] for r in migrated.conn.execute("PRAGMA table_info(program_exercises)")}
        assert {"slot_key", "warmup_sets"}.issubset(exercise_cols)
        legacy = migrated.conn.execute("SELECT exercise_id, target_sets FROM program_exercises").fetchall()
        assert legacy[0]["exercise_id"] == "bench"
    finally:
        if migrated.ledger_conn is not None:
            migrated.ledger_conn.close()
        migrated.catalog_conn.close()


def test_v5_to_v6_backfills_stable_program_versions(temp_db_env):

    from database.migration_manager import CURRENT_LEDGER_SCHEMA_VERSION, get_ledger_schema_version

    db, ledgers_dir, _ = temp_db_env
    legacy_path = ledgers_dir / "v5lifter.db"
    conn = sqlite3.connect(legacy_path)
    conn.executescript("""
        CREATE TABLE user_profile (id INTEGER PRIMARY KEY, current_goal TEXT NOT NULL, updated_at TEXT NOT NULL);
        INSERT INTO user_profile VALUES (1, 'Strength', '2026-01-01T00:00:00+00:00');
        CREATE TABLE training_programs (
            id TEXT PRIMARY KEY, program_name TEXT NOT NULL, name TEXT NOT NULL,
            split_type TEXT NOT NULL, weekly_frequency INTEGER NOT NULL,
            instructions TEXT DEFAULT '', is_active INTEGER DEFAULT 1, created_at TEXT NOT NULL
        );
        INSERT INTO training_programs VALUES ('p2', 'Second', 'Second', 'Upper/Lower', 4, '', 1, '2026-02-01T00:00:00+00:00');
        INSERT INTO training_programs VALUES ('p1', 'First', 'First', 'Full Body', 3, '', 0, '2026-01-01T00:00:00+00:00');
        INSERT INTO training_programs VALUES ('p3', 'Third', 'Third', 'PPL', 5, '', 0, '2026-03-01T00:00:00+00:00');
    """)
    conn.execute("PRAGMA user_version = 5")
    conn.commit()
    conn.close()

    migrated = DatabaseManager(
        catalog_path=db.catalog_path, ledgers_dir=ledgers_dir, backups_dir=db.backups_dir, default_ledger_id="v5lifter"
    )
    try:
        assert get_ledger_schema_version(migrated.conn) == CURRENT_LEDGER_SCHEMA_VERSION
        program_cols = {r[1] for r in migrated.conn.execute("PRAGMA table_info(training_programs)")}
        assert {"version", "published_by_coach_account_id"}.issubset(program_cols)
        rows = migrated.conn.execute(
            "SELECT id, version, published_by_coach_account_id FROM training_programs ORDER BY version ASC"
        ).fetchall()
        # Sequential by created_at, stable, and self-service provenance stays NULL.
        assert [(r[0], int(r[1])) for r in rows] == [("p1", 1), ("p2", 2), ("p3", 3)]
        assert all(r[2] is None for r in rows)
    finally:
        if migrated.ledger_conn is not None:
            migrated.ledger_conn.close()
        migrated.catalog_conn.close()


def test_v6_to_v7_adds_session_divergences(temp_db_env):

    from database.migration_manager import CURRENT_LEDGER_SCHEMA_VERSION, get_ledger_schema_version

    db, ledgers_dir, _ = temp_db_env
    legacy_path = ledgers_dir / "v6lifter.db"
    conn = sqlite3.connect(legacy_path)
    conn.executescript("""
        CREATE TABLE user_profile (id INTEGER PRIMARY KEY, current_goal TEXT NOT NULL, updated_at TEXT NOT NULL);
        INSERT INTO user_profile VALUES (1, 'Strength', '2026-01-01T00:00:00+00:00');
        CREATE TABLE workout_sessions (id TEXT PRIMARY KEY, session_date TEXT, started_at TEXT);
        INSERT INTO workout_sessions VALUES ('s1', '2026-01-01', '2026-01-01T10:00:00+00:00');
        CREATE TABLE workout_sets (
            id TEXT PRIMARY KEY, session_id TEXT, exercise_id TEXT, set_index INTEGER,
            weight_kg REAL, reps INTEGER, rpe REAL, is_warmup INTEGER, logged_at TEXT
        );
        INSERT INTO workout_sets VALUES ('w1', 's1', 'squat', 1, 100, 5, 8.0, 0, '2026-01-01T10:05:00+00:00');
    """)
    conn.execute("PRAGMA user_version = 6")
    conn.commit()
    conn.close()

    migrated = DatabaseManager(
        catalog_path=db.catalog_path, ledgers_dir=ledgers_dir, backups_dir=db.backups_dir, default_ledger_id="v6lifter"
    )
    try:
        assert get_ledger_schema_version(migrated.conn) == CURRENT_LEDGER_SCHEMA_VERSION
        tables = {row[0] for row in migrated.conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert "session_divergences" in tables
        migrated.ledger.record_session_divergences(
            "s1",
            [{"kind": "skipped", "exercise_id": "bench", "exercise_name": "Bench Press"}],
            "2026-01-01T10:06:00+00:00",
        )
        rows = migrated.ledger.list_session_divergences("s1")
        assert [(r["kind"], r["exercise_id"], r["exercise_name"]) for r in rows] == [
            ("skipped", "bench", "Bench Press")
        ]
        # Divergences are session history: deleting the session cascades them away.
        migrated.conn.execute("DELETE FROM workout_sessions WHERE id = 's1'")
        migrated.conn.commit()
        assert migrated.ledger.list_session_divergences("s1") == []
    finally:
        if migrated.ledger_conn is not None:
            migrated.ledger_conn.close()
        migrated.catalog_conn.close()


def test_v7_to_v8_adds_training_schedules_and_pauses(temp_db_env):

    from database.migration_manager import CURRENT_LEDGER_SCHEMA_VERSION, get_ledger_schema_version

    db, ledgers_dir, _ = temp_db_env
    legacy_path = ledgers_dir / "v7lifter.db"
    conn = sqlite3.connect(legacy_path)
    conn.executescript("""
        CREATE TABLE user_profile (id INTEGER PRIMARY KEY, current_goal TEXT NOT NULL, updated_at TEXT NOT NULL);
        INSERT INTO user_profile VALUES (1, 'Strength', '2026-01-01T00:00:00+00:00');
        CREATE TABLE workout_sessions (id TEXT PRIMARY KEY, session_date TEXT, started_at TEXT);
        INSERT INTO workout_sessions VALUES ('s1', '2026-01-01', '2026-01-01T10:00:00+00:00');
        CREATE TABLE session_divergences (
            session_id TEXT NOT NULL, exercise_id TEXT NOT NULL, exercise_name TEXT NOT NULL,
            kind TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY (session_id, exercise_id, kind)
        );
    """)
    conn.execute("PRAGMA user_version = 7")
    conn.commit()
    conn.close()

    migrated = DatabaseManager(
        catalog_path=db.catalog_path, ledgers_dir=ledgers_dir, backups_dir=db.backups_dir, default_ledger_id="v7lifter"
    )
    try:
        assert get_ledger_schema_version(migrated.conn) == CURRENT_LEDGER_SCHEMA_VERSION
        tables = {row[0] for row in migrated.conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert {"training_schedules", "training_pauses"} <= tables
        migrated.ledger.append_training_schedule("v7lifter", [1, 3], "UTC", "2026-01-01", "2026-01-01T00:00:00+00:00")
        assert migrated.ledger.get_schedule_effective_on("v7lifter", "2026-02-01")["weekdays"] == [1, 3]
        migrated.ledger.schedule_training_pause("v7lifter", "2026-02-01", "2026-02-03", "2026-01-31T00:00:00+00:00")
        active = migrated.ledger.list_active_or_upcoming_training_pauses("v7lifter", "2026-02-02")
        assert [(p["starts_on"], p["ends_on"]) for p in active] == [("2026-02-01", "2026-02-03")]
    finally:
        if migrated.ledger_conn is not None:
            migrated.ledger_conn.close()
        migrated.catalog_conn.close()


def test_v8_to_v9_adds_offline_sync_columns_and_session_commits(temp_db_env):

    from database.migration_manager import CURRENT_LEDGER_SCHEMA_VERSION, get_ledger_schema_version

    db, ledgers_dir, _ = temp_db_env
    legacy_path = ledgers_dir / "v8lifter.db"
    conn = sqlite3.connect(legacy_path)
    conn.executescript("""
        CREATE TABLE user_profile (id INTEGER PRIMARY KEY, current_goal TEXT NOT NULL, updated_at TEXT NOT NULL);
        INSERT INTO user_profile VALUES (1, 'Strength', '2026-01-01T00:00:00+00:00');
        CREATE TABLE workout_sessions (
            id TEXT PRIMARY KEY, session_date TEXT NOT NULL, split_name TEXT NOT NULL,
            started_at TEXT NOT NULL, completed_at TEXT, session_notes TEXT,
            readiness_score INTEGER, coach_debrief TEXT
        );
        INSERT INTO workout_sessions VALUES ('legacy', '2026-01-01', 'Full A', '2026-01-01T10:00:00+00:00', NULL, NULL, 4, NULL);
        CREATE TABLE training_schedules (
            id TEXT PRIMARY KEY, trainee_id TEXT NOT NULL, weekdays TEXT NOT NULL,
            timezone TEXT NOT NULL, effective_from TEXT NOT NULL, created_at TEXT NOT NULL
        );
    """)
    conn.execute("PRAGMA user_version = 8")
    conn.commit()
    conn.close()

    migrated = DatabaseManager(
        catalog_path=db.catalog_path, ledgers_dir=ledgers_dir, backups_dir=db.backups_dir, default_ledger_id="v8lifter"
    )
    try:
        assert get_ledger_schema_version(migrated.conn) == CURRENT_LEDGER_SCHEMA_VERSION
        columns = {r[1] for r in migrated.conn.execute("PRAGMA table_info(workout_sessions)")}
        assert {"client_session_id", "performed_timezone", "program_version", "captured_at", "uploaded_at"} <= columns
        tables = {row[0] for row in migrated.conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert "session_commits" in tables
        # Legacy rows keep NULL sync fields, so the partial unique index allows them.
        assert migrated.conn.execute(
            "SELECT client_session_id FROM workout_sessions WHERE id = 'legacy'"
        ).fetchone()[0] is None
        migrated.ledger.record_session_commit("client-1", "legacy", '{"session_id": "legacy"}', "2026-01-01T10:01:00+00:00")
        assert migrated.ledger.get_session_commit("client-1")["response_json"] == '{"session_id": "legacy"}'
        assert migrated.ledger.get_session_commit("nope") is None
        # Re-initialising the schema is idempotent.
        migrated.create_ledger_schema()
        assert migrated.ledger.get_session_commit("client-1")["session_id"] == "legacy"
    finally:
        if migrated.ledger_conn is not None:
            migrated.ledger_conn.close()
        migrated.catalog_conn.close()


def test_v9_to_v10_adds_active_program_version_at_sync(temp_db_env):

    from database.migration_manager import CURRENT_LEDGER_SCHEMA_VERSION, get_ledger_schema_version

    db, ledgers_dir, _ = temp_db_env
    legacy_path = ledgers_dir / "v9lifter.db"
    conn = sqlite3.connect(legacy_path)
    conn.executescript("""
        CREATE TABLE user_profile (id INTEGER PRIMARY KEY, current_goal TEXT NOT NULL, updated_at TEXT NOT NULL);
        INSERT INTO user_profile VALUES (1, 'Strength', '2026-01-01T00:00:00+00:00');
        CREATE TABLE workout_sessions (
            id TEXT PRIMARY KEY, session_date TEXT NOT NULL, split_name TEXT NOT NULL,
            started_at TEXT NOT NULL, completed_at TEXT, session_notes TEXT,
            readiness_score INTEGER, coach_debrief TEXT, client_session_id TEXT,
            performed_timezone TEXT, program_version INTEGER, captured_at TEXT, uploaded_at TEXT
        );
        INSERT INTO workout_sessions (id, session_date, split_name, started_at, program_version)
            VALUES ('legacy', '2026-01-01', 'Full A', '2026-01-01T10:00:00+00:00', 2);
    """)
    conn.execute("PRAGMA user_version = 9")
    conn.commit()
    conn.close()

    migrated = DatabaseManager(
        catalog_path=db.catalog_path, ledgers_dir=ledgers_dir, backups_dir=db.backups_dir, default_ledger_id="v9lifter"
    )
    try:
        assert get_ledger_schema_version(migrated.conn) == CURRENT_LEDGER_SCHEMA_VERSION
        columns = {r[1] for r in migrated.conn.execute("PRAGMA table_info(workout_sessions)")}
        assert "active_program_version_at_sync" in columns
        # Existing rows keep a NULL active version, so they are never read as historical.
        row = migrated.conn.execute(
            "SELECT program_version, active_program_version_at_sync FROM workout_sessions WHERE id = 'legacy'"
        ).fetchone()
        assert row["program_version"] == 2
        assert row["active_program_version_at_sync"] is None
        # Re-initialising the schema is idempotent.
        migrated.create_ledger_schema()
        assert "active_program_version_at_sync" in {
            r[1] for r in migrated.conn.execute("PRAGMA table_info(workout_sessions)")
        }
    finally:
        if migrated.ledger_conn is not None:
            migrated.ledger_conn.close()
        migrated.catalog_conn.close()


def test_v10_to_v11_adds_edited_at_and_performed_date_corrections(temp_db_env):

    from database.migration_manager import CURRENT_LEDGER_SCHEMA_VERSION, get_ledger_schema_version

    db, ledgers_dir, _ = temp_db_env
    legacy_path = ledgers_dir / "v10lifter.db"
    conn = sqlite3.connect(legacy_path)
    conn.executescript("""
        CREATE TABLE user_profile (id INTEGER PRIMARY KEY, current_goal TEXT NOT NULL, updated_at TEXT NOT NULL);
        INSERT INTO user_profile VALUES (1, 'Strength', '2026-01-01T00:00:00+00:00');
        CREATE TABLE workout_sessions (
            id TEXT PRIMARY KEY, session_date TEXT NOT NULL, split_name TEXT NOT NULL,
            started_at TEXT NOT NULL, completed_at TEXT, session_notes TEXT,
            readiness_score INTEGER, coach_debrief TEXT, client_session_id TEXT,
            performed_timezone TEXT, program_version INTEGER, active_program_version_at_sync INTEGER,
            captured_at TEXT, uploaded_at TEXT
        );
        INSERT INTO workout_sessions (id, session_date, split_name, started_at, captured_at, uploaded_at)
            VALUES ('legacy', '2026-01-01', 'Full A', '2026-01-01T10:00:00+00:00',
                    '2026-01-01T10:00:00+00:00', '2026-01-01T10:05:00+00:00');
    """)
    conn.execute("PRAGMA user_version = 10")
    conn.commit()
    conn.close()

    migrated = DatabaseManager(
        catalog_path=db.catalog_path, ledgers_dir=ledgers_dir, backups_dir=db.backups_dir, default_ledger_id="v10lifter"
    )
    try:
        assert get_ledger_schema_version(migrated.conn) == CURRENT_LEDGER_SCHEMA_VERSION
        columns = {r[1] for r in migrated.conn.execute("PRAGMA table_info(workout_sessions)")}
        assert "edited_at" in columns
        tables = {row[0] for row in migrated.conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert "performed_date_corrections" in tables
        # Legacy rows have no edit; the capture/upload timestamps stay intact.
        row = migrated.conn.execute(
            "SELECT uploaded_at, edited_at FROM workout_sessions WHERE id = 'legacy'"
        ).fetchone()
        assert row["uploaded_at"] == "2026-01-01T10:05:00+00:00"
        assert row["edited_at"] is None
        # A correction records previous/corrected dates and cascades with its session.
        migrated.ledger.update_session_performed_date("legacy", "2026-01-02", "2026-01-02T09:00:00+00:00")
        migrated.ledger.record_performed_date_correction(
            "legacy", "2026-01-01", "2026-01-02", "2026-01-02T09:00:00+00:00"
        )
        corrections = migrated.ledger.list_performed_date_corrections("legacy")
        assert [(c["previous_date"], c["corrected_date"]) for c in corrections] == [
            ("2026-01-01", "2026-01-02")
        ]
        migrated.conn.execute("DELETE FROM workout_sessions WHERE id = 'legacy'")
        migrated.conn.commit()
        assert migrated.ledger.list_performed_date_corrections("legacy") == []
        # Re-initialising the schema is idempotent.
        migrated.create_ledger_schema()
        assert "performed_date_corrections" in {
            row[0] for row in migrated.conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    finally:
        if migrated.ledger_conn is not None:
            migrated.ledger_conn.close()
        migrated.catalog_conn.close()


def test_v11_to_v12_adds_structured_intake_tables(temp_db_env):
    from database.migration_manager import CURRENT_LEDGER_SCHEMA_VERSION, get_ledger_schema_version

    db, ledgers_dir, _ = temp_db_env
    legacy_path = ledgers_dir / "v11lifter.db"
    conn = sqlite3.connect(legacy_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE user_profile (id INTEGER PRIMARY KEY, gender TEXT, updated_at TEXT NOT NULL);
        INSERT INTO user_profile VALUES (1, 'male', '2026-01-01T00:00:00+00:00');
    """
    )
    conn.execute("PRAGMA user_version = 11")
    conn.commit()
    conn.close()

    migrated = DatabaseManager(
        catalog_path=db.catalog_path, ledgers_dir=ledgers_dir, backups_dir=db.backups_dir, default_ledger_id="v11lifter"
    )
    try:
        assert get_ledger_schema_version(migrated.conn) == CURRENT_LEDGER_SCHEMA_VERSION
        tables = {row[0] for row in migrated.conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert {"intake_answers", "intake_state"} <= tables
        # The new ledger helpers round-trip through the migrated tables.
        migrated.ledger.save_intake_answer("gender", "female", prefilled=True)
        answers = migrated.ledger.load_intake_answers()
        assert answers["gender"]["value"] == "female"
        assert answers["gender"]["prefilled"] is True
        migrated.ledger.save_intake_state(disclosure_acknowledged=1)
        assert migrated.ledger.get_intake_state()["disclosure_acknowledged"] is True
        # Re-initialising the schema is idempotent.
        migrated.create_ledger_schema()
        assert "intake_answers" in {
            row[0] for row in migrated.conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    finally:
        if migrated.ledger_conn is not None:
            migrated.ledger_conn.close()
        migrated.catalog_conn.close()


def test_v12_to_v13_adds_session_warmup_sets(temp_db_env):
    from database.migration_manager import CURRENT_LEDGER_SCHEMA_VERSION, get_ledger_schema_version

    db, ledgers_dir, _ = temp_db_env
    legacy_path = ledgers_dir / "v12lifter.db"
    conn = sqlite3.connect(legacy_path)
    conn.executescript(
        """
        CREATE TABLE user_profile (id INTEGER PRIMARY KEY, gender TEXT, updated_at TEXT NOT NULL);
        INSERT INTO user_profile VALUES (1, 'male', '2026-01-01T00:00:00+00:00');
        CREATE TABLE workout_sessions (
            id TEXT PRIMARY KEY, session_date TEXT NOT NULL, split_name TEXT NOT NULL,
            started_at TEXT NOT NULL, client_session_id TEXT
        );
        INSERT INTO workout_sessions VALUES (
            'session-1', '2026-01-01', 'Upper', '2026-01-01T10:00:00+00:00', NULL
        );
        """
    )
    conn.execute("PRAGMA user_version = 12")
    conn.commit()
    conn.close()

    migrated = DatabaseManager(
        catalog_path=db.catalog_path,
        ledgers_dir=ledgers_dir,
        backups_dir=db.backups_dir,
        default_ledger_id="v12lifter",
    )
    try:
        assert get_ledger_schema_version(migrated.conn) == CURRENT_LEDGER_SCHEMA_VERSION
        migrated.ledger.log_session_warmup_movements(
            "session-1",
            [
                {
                    "exercise_id": None,
                    "exercise_name": "Cat-Cow",
                    "sets": [{"weight_kg": None, "reps": 10}],
                }
            ],
            "2026-01-02T00:00:00+00:00",
        )
        assert migrated.ledger.list_session_warmup_movements("session-1") == [
            {
                "exercise_id": None,
                "exercise_name": "Cat-Cow",
                "sets": [{"weight_kg": None, "reps": 10}],
            }
        ]
        migrated.conn.execute("DELETE FROM workout_sessions WHERE id = 'session-1'")
        migrated.conn.commit()
        assert migrated.ledger.list_session_warmup_movements("session-1") == []
    finally:
        if migrated.ledger_conn is not None:
            migrated.ledger_conn.close()
        migrated.catalog_conn.close()


def test_v13_to_v14_adds_session_cardio(temp_db_env):
    from database.migration_manager import CURRENT_LEDGER_SCHEMA_VERSION, get_ledger_schema_version

    db, ledgers_dir, _ = temp_db_env
    legacy_path = ledgers_dir / "v13lifter.db"
    conn = sqlite3.connect(legacy_path)
    conn.executescript(
        """
        CREATE TABLE user_profile (id INTEGER PRIMARY KEY, gender TEXT, updated_at TEXT NOT NULL);
        INSERT INTO user_profile VALUES (1, 'male', '2026-01-01T00:00:00+00:00');
        CREATE TABLE workout_sessions (
            id TEXT PRIMARY KEY, session_date TEXT NOT NULL, split_name TEXT NOT NULL,
            started_at TEXT NOT NULL, client_session_id TEXT
        );
        INSERT INTO workout_sessions VALUES (
            'session-1', '2026-01-01', 'Upper', '2026-01-01T10:00:00+00:00', NULL
        );
        """
    )
    conn.execute("PRAGMA user_version = 13")
    conn.commit()
    apply_lazy_migrations(conn, "v13lifter", ledgers_dir, db.backups_dir, target_version=43)
    conn.execute(
        "INSERT INTO workout_sessions (id,session_date,split_name,started_at,client_session_id) VALUES ('session-2','2026-01-02','Lower','2026-01-02T10:00:00+00:00',NULL)"
    )
    conn.execute("INSERT INTO session_cardio VALUES ('session-1', 'Treadmill, 25 min, 5 km/h, 10% incline', 25, '2026-01-01T10:30:00+00:00')")
    conn.execute("INSERT INTO session_cardio VALUES ('session-2', 'Steady cardio', 20, '2026-01-02T10:30:00+00:00')")
    conn.commit()
    conn.close()

    migrated = DatabaseManager(
        catalog_path=db.catalog_path,
        ledgers_dir=ledgers_dir,
        backups_dir=db.backups_dir,
        default_ledger_id="v13lifter",
    )
    try:
        assert get_ledger_schema_version(migrated.conn) == CURRENT_LEDGER_SCHEMA_VERSION
        assert migrated.ledger.get_session_cardio("session-1")[0]["machine"] == "treadmill"
        assert migrated.ledger.get_session_cardio("session-2")[0]["machine"] == "other"
        for column, value in (
            ("speed_kmh", -1), ("incline_pct", 99), ("level", -5),
            ("watts", -10), ("distance_m", -20),
        ):
            with pytest.raises(sqlite3.IntegrityError):
                migrated.conn.execute(
                    f"INSERT INTO session_cardio_entries (session_id,machine,minutes,{column},logged_at) VALUES ('session-1','treadmill',25,?,'2026-01-01T11:00:00+00:00')",
                    (value,),
                )
        cardio = [{"machine": "bike", "minutes": 25}]
        migrated.ledger.log_session_cardio(
            "session-1", cardio, "2026-01-02T00:00:00+00:00"
        )
        assert [row["machine"] for row in migrated.ledger.get_session_cardio("session-1")] == [
            "treadmill", "bike"
        ]
        migrated.conn.execute("DELETE FROM workout_sessions WHERE id = 'session-1'")
        migrated.conn.commit()
        assert migrated.ledger.get_session_cardio("session-1") is None
    finally:
        if migrated.ledger_conn is not None:
            migrated.ledger_conn.close()
        migrated.catalog_conn.close()


def test_v14_to_v15_adds_checkpoint_reviews_without_backfill(temp_db_env):
    db, ledgers_dir, _ = temp_db_env
    legacy_path = ledgers_dir / "v14lifter.db"
    conn = sqlite3.connect(legacy_path)
    conn.executescript(
        """
        CREATE TABLE user_profile (id INTEGER PRIMARY KEY, gender TEXT, updated_at TEXT NOT NULL);
        INSERT INTO user_profile VALUES (1, 'male', '2026-01-01T00:00:00+00:00');
        CREATE TABLE workout_sessions (
            id TEXT PRIMARY KEY, session_date TEXT NOT NULL, split_name TEXT NOT NULL,
            started_at TEXT NOT NULL
        );
        INSERT INTO workout_sessions VALUES (
            'session-1', '2026-01-01', 'Upper', '2026-01-01T10:00:00+00:00'
        );
        """
    )
    conn.execute("PRAGMA user_version = 14")
    conn.commit()
    conn.close()

    migrated = sqlite3.connect(legacy_path)
    migrated.row_factory = sqlite3.Row
    migrated.execute("PRAGMA foreign_keys = ON")
    try:
        apply_lazy_migrations(
            migrated, "v14lifter", ledgers_dir, db.backups_dir
        )
        assert get_ledger_schema_version(migrated) == CURRENT_LEDGER_SCHEMA_VERSION
        review_columns = {
            row[1] for row in migrated.execute("PRAGMA table_info(checkpoint_reviews)").fetchall()
        }
        assert "last_attempt_at" in review_columns
        assert migrated.execute("SELECT COUNT(*) FROM checkpoint_reviews").fetchone()[0] == 0
        migrated.execute(
            "INSERT INTO checkpoint_reviews "
            "(checkpoint, session_id, period_start, period_end, facts_json, rating_json, created_at) "
            "VALUES (10, 'session-1', '2026-01-01', '2026-01-01', '{}', '[]', '2026-01-01')"
        )
        migrated.execute("DELETE FROM workout_sessions WHERE id = 'session-1'")
        migrated.commit()
        assert migrated.execute("SELECT COUNT(*) FROM checkpoint_reviews").fetchone()[0] == 0
    finally:
        migrated.close()


def test_v15_to_v16_adds_checkpoint_review_retry_timestamp(temp_db_env):
    db, ledgers_dir, _ = temp_db_env
    legacy_path = ledgers_dir / "v15lifter.db"
    conn = sqlite3.connect(legacy_path)
    conn.execute(
        "CREATE TABLE checkpoint_reviews (checkpoint INTEGER PRIMARY KEY, text TEXT)"
    )
    conn.execute("PRAGMA user_version = 15")
    conn.commit()
    conn.close()

    migrated = sqlite3.connect(legacy_path)
    migrated.row_factory = sqlite3.Row
    try:
        apply_lazy_migrations(migrated, "v15lifter", ledgers_dir, db.backups_dir)
        columns = {row[1] for row in migrated.execute("PRAGMA table_info(checkpoint_reviews)")}
        assert "last_attempt_at" in columns
        assert get_ledger_schema_version(migrated) == CURRENT_LEDGER_SCHEMA_VERSION
    finally:
        migrated.close()


def test_v17_to_v18_resets_assistant_style_and_instructions(tmp_path: Path):
    ledger_path = tmp_path / "v17-player.db"
    conn = sqlite3.connect(ledger_path)
    conn.execute(
        "CREATE TABLE user_profile (id INTEGER PRIMARY KEY, coach_tone TEXT, custom_instructions TEXT)"
    )
    conn.executemany(
        "INSERT INTO user_profile (id, coach_tone, custom_instructions) VALUES (?, ?, ?)",
        [(1, "Tough, candid", "Keep it short"), (2, "legacy tone", "old text")],
    )
    conn.execute("PRAGMA user_version = 17")
    conn.commit()
    try:
        apply_lazy_migrations(conn, "v17-player", tmp_path, tmp_path / "backups")
        assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION
        assert conn.execute(
            "SELECT coach_tone, custom_instructions FROM user_profile ORDER BY id"
        ).fetchall() == [("direct", ""), ("direct", "")]
    finally:
        conn.close()


def test_new_player_profile_defaults_to_direct_style_with_no_instructions(temp_db_env):
    db, _, _ = temp_db_env
    db.ledger.upsert_player_profile({"current_goal": "Strength"})
    profile = db.ledger.get_player_profile()
    assert profile["coach_tone"] == "direct"
    assert profile["custom_instructions"] == ""


def test_onboarding_state_roundtrip_and_clear(temp_db_env):
    db, _, _ = temp_db_env
    assert db.ledger.load_onboarding_state() is None
    db.ledger.save_onboarding_state({"intake_step": 2, "is_complete": False, "profile_data": {"age": 30}, "messages": [{"role": "assistant", "content": "Q?"}]})
    loaded = db.ledger.load_onboarding_state()
    assert loaded == {"intake_step": 2, "is_complete": False, "profile_data": {"age": 30}, "messages": [{"role": "assistant", "content": "Q?"}]}
    db.ledger.save_onboarding_state({"intake_step": 3, "is_complete": True, "profile_data": None, "messages": []})
    assert db.ledger.load_onboarding_state()["intake_step"] == 3
    db.ledger.clear_onboarding_state()
    assert db.ledger.load_onboarding_state() is None


def test_v26_to_v27_creates_one_implicit_week_and_is_idempotent(tmp_path: Path):
    conn = sqlite3.connect(tmp_path / "v26-player.db")
    conn.executescript(
        "CREATE TABLE training_programs (id TEXT PRIMARY KEY);"
        "CREATE TABLE program_days (id TEXT PRIMARY KEY, program_id TEXT, day_name TEXT, day_order INTEGER);"
        "CREATE TABLE workout_sessions (id TEXT PRIMARY KEY);"
        "INSERT INTO training_programs VALUES ('program-1');"
        "INSERT INTO program_days VALUES ('day-1', 'program-1', 'Upper', 1);"
        "INSERT INTO program_days VALUES ('day-2', 'program-1', 'Lower', 2);"
    )
    try:
        MIGRATION_REGISTRY[26](conn)
        MIGRATION_REGISTRY[26](conn)

        weeks = conn.execute(
            "SELECT id, program_id, week_name, week_order FROM program_weeks"
        ).fetchall()
        assert len(weeks) == 1
        assert weeks[0][1:] == ("program-1", "Week 1", 1)
        assert conn.execute(
            "SELECT COUNT(DISTINCT week_id) FROM program_days"
        ).fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM program_version_positions").fetchone()[0] == 1
        assert conn.execute(
            "SELECT start_week_order, start_day_order FROM program_version_positions"
        ).fetchone() == (1, 1)
        assert conn.execute(
            "SELECT COUNT(*) FROM program_days WHERE week_id IS NULL"
        ).fetchone()[0] == 0
        columns = {row[1] for row in conn.execute("PRAGMA table_info(workout_sessions)")}
        assert {"program_week_order", "program_day_order"} <= columns
    finally:
        conn.close()


def test_ledger_upgrade_from_v33_adds_optional_program_load(tmp_path: Path):
    from database.migration_manager import (
        CURRENT_LEDGER_SCHEMA_VERSION,
        get_ledger_schema_version,
    )

    conn = sqlite3.connect(tmp_path / "v33-player.db")
    conn.executescript(
        "CREATE TABLE program_exercises (id TEXT PRIMARY KEY, exercise_id TEXT NOT NULL);"
        "INSERT INTO program_exercises VALUES ('exercise-1', 'sq');"
        "PRAGMA user_version = 33;"
    )
    try:
        apply_lazy_migrations(conn, "v33-player", tmp_path, tmp_path / "backups")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(program_exercises)")}
        assert "load_json" in columns
        assert conn.execute(
            "SELECT exercise_id, load_json FROM program_exercises WHERE id = 'exercise-1'"
        ).fetchone() == ("sq", None)
        assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION
    finally:
        conn.close()


def test_v42_lazy_migration_creates_water_log_from_real_v42_schema(temp_db_env):
    from database.migration_manager import get_ledger_schema_version

    db, ledgers_dir, backups_dir = temp_db_env
    conn = db.conn
    conn.execute("DROP TABLE water_log")
    set_ledger_schema_version(conn, 42)
    conn.commit()
    assert get_ledger_schema_version(conn) == 42
    assert conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='water_log'").fetchone() is None

    apply_lazy_migrations(conn, "water-v42", ledgers_dir, backups_dir, target_version=43)

    assert get_ledger_schema_version(conn) == 43
    assert conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='water_log'").fetchone() is not None


def test_v48_to_v49_creates_cardio_entries_from_real_v48_schema(temp_db_env):
    db, ledgers_dir, backups_dir = temp_db_env
    conn = db.conn
    conn.execute("DROP TABLE session_cardio_entries")
    conn.execute(
        "INSERT INTO workout_sessions (id, session_date, split_name, started_at) "
        "VALUES ('cardio-v47', '2026-10-26', 'Cardio', '2026-10-26T12:00:00')"
    )
    conn.execute(
        "INSERT INTO session_cardio (session_id, prescription, minutes, logged_at) "
        "VALUES ('cardio-v47', 'Treadmill incline walk', 20, '2026-10-26T12:00:00')"
    )
    # #509 owns 47→48; apply it before testing the cardio migration.
    set_ledger_schema_version(conn, 47)
    conn.commit()
    apply_lazy_migrations(
        conn, "cardio-v47", ledgers_dir, backups_dir, target_version=48
    )
    assert get_ledger_schema_version(conn) == 48

    apply_lazy_migrations(
        conn, "cardio-v48", ledgers_dir, backups_dir, target_version=49
    )

    row = conn.execute(
        "SELECT machine, minutes FROM session_cardio_entries WHERE session_id='cardio-v47'"
    ).fetchone()
    columns = {row[1] for row in conn.execute("PRAGMA table_info(session_cardio_entries)")}
    assert row is not None
    assert tuple(row) == ("treadmill", 20)
    assert "calories_kcal" not in columns
    assert get_ledger_schema_version(conn) == 49


def test_v49_to_v50_lazy_migration_adds_cardio_calorie_snapshot_columns(temp_db_env):
    db, ledgers_dir, backups_dir = temp_db_env
    conn = db.conn
    conn.execute("DROP TABLE session_cardio_entries")
    from database.migration_manager import SESSION_CARDIO_ENTRIES_V49_DDL

    for statement in SESSION_CARDIO_ENTRIES_V49_DDL:
        conn.execute(statement)
    conn.execute(
        "INSERT INTO workout_sessions (id, session_date, split_name, started_at) "
        "VALUES ('cardio-v48', '2026-10-26', 'Cardio', '2026-10-26T12:00:00')"
    )
    conn.execute(
        "INSERT INTO session_cardio (session_id, prescription, minutes, logged_at) "
        "VALUES ('cardio-v48', 'Treadmill incline walk', 20, '2026-10-26T12:00:00')"
    )
    set_ledger_schema_version(conn, 49)
    conn.commit()

    apply_lazy_migrations(
        conn, "cardio-v49", ledgers_dir, backups_dir, target_version=49
    )
    v49_columns = {
        row[1] for row in conn.execute("PRAGMA table_info(session_cardio_entries)")
    }
    assert "calories_kcal" not in v49_columns

    apply_lazy_migrations(conn, "cardio-v49", ledgers_dir, backups_dir)

    columns = {row[1] for row in conn.execute("PRAGMA table_info(session_cardio_entries)")}
    assert {"calories_kcal", "calories_are_estimate"} <= columns
    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION


def test_v57_to_v58_migrates_persisted_group_and_focus_values_to_lats():
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        "CREATE TABLE user_profile (id INTEGER PRIMARY KEY, weak_points_json TEXT);"
        "CREATE TABLE volume_reviews (id INTEGER PRIMARY KEY, payload_json TEXT);"
        "CREATE TABLE training_programs (id INTEGER PRIMARY KEY, program_rationale_json TEXT);"
        "CREATE TABLE program_drafts (id INTEGER PRIMARY KEY, draft_json TEXT);"
        "CREATE TABLE assistant_goal_weak_point_pending ("
        "id INTEGER PRIMARY KEY, muscles_json TEXT, kind TEXT);"
        "CREATE TABLE intake_answers (field TEXT PRIMARY KEY, value TEXT);"
        "CREATE TABLE program_days (id TEXT PRIMARY KEY, day_name TEXT NOT NULL);"
    )
    conn.execute(
        "INSERT INTO user_profile VALUES (1, ?)",
        (json.dumps([{"muscle": "back", "source": "named"}]),),
    )
    conn.execute(
        "INSERT INTO volume_reviews VALUES (1, ?)",
        (json.dumps([{"muscle": "back", "weekly_sets": 12}]),),
    )
    conn.execute(
        "INSERT INTO training_programs VALUES (1, ?)",
        (json.dumps({
            "focus_muscles": [{"muscle": "back"}, {"muscle": "traps"}],
            "focus_muscle": "back",
            "days": [{"day_name": "Chest & Back"}],
        }),),
    )
    conn.execute(
        "INSERT INTO program_drafts VALUES (1, ?)",
        (json.dumps({
            "days": [{"day_name": "Chest and Back"}],
            "program_rationale": {"focus_muscles": [{"muscle": "back"}]},
            "exercise": {"primary_muscle": "back", "secondary_muscles": ["back"]},
        }),),
    )
    conn.execute(
        "INSERT INTO assistant_goal_weak_point_pending VALUES (1, ?, 'offer')",
        (json.dumps(["back"]),),
    )
    conn.execute(
        "INSERT INTO intake_answers VALUES ('weak_points', ?)",
        (json.dumps([{"muscle": "back", "source": "named"}]),),
    )
    conn.execute("INSERT INTO program_days VALUES ('day-1', 'Chest & Back')")

    MIGRATION_REGISTRY[57](conn)

    assert json.loads(conn.execute(
        "SELECT weak_points_json FROM user_profile WHERE id=1"
    ).fetchone()[0]) == [{"muscle": "lats", "source": "named"}]
    assert json.loads(conn.execute(
        "SELECT payload_json FROM volume_reviews WHERE id=1"
    ).fetchone()[0]) == [{"muscle": "lats", "weekly_sets": 12}]
    assert json.loads(conn.execute(
        "SELECT program_rationale_json FROM training_programs WHERE id=1"
    ).fetchone()[0]) == {
        "focus_muscles": [{"muscle": "lats"}, {"muscle": "traps"}],
        "focus_muscle": "lats",
        "days": [{"day_name": "Chest, Lats & Traps"}],
    }
    migrated_draft = json.loads(conn.execute(
        "SELECT draft_json FROM program_drafts WHERE id=1"
    ).fetchone()[0])
    assert migrated_draft["program_rationale"]["focus_muscles"] == [{"muscle": "lats"}]
    assert migrated_draft["days"] == [{"day_name": "Chest, Lats & Traps"}]
    assert migrated_draft["exercise"] == {
        "primary_muscle": "back", "secondary_muscles": ["back"],
    }
    assert json.loads(conn.execute(
        "SELECT muscles_json FROM assistant_goal_weak_point_pending WHERE id=1"
    ).fetchone()[0]) == ["lats"]
    conn.execute(
        "UPDATE assistant_goal_weak_point_pending SET muscles_json=?, kind='movement_restriction' WHERE id=1",
        (json.dumps(["back"]),),
    )
    MIGRATION_REGISTRY[57](conn)
    assert json.loads(conn.execute(
        "SELECT muscles_json FROM assistant_goal_weak_point_pending WHERE id=1"
    ).fetchone()[0]) == ["back"]
    assert json.loads(conn.execute(
        "SELECT value FROM intake_answers WHERE field='weak_points'"
    ).fetchone()[0]) == [{"muscle": "lats", "source": "named"}]
    assert conn.execute("SELECT day_name FROM program_days WHERE id='day-1'").fetchone()[0] == "Chest, Lats & Traps"
    before_retry = conn.total_changes
    MIGRATION_REGISTRY[57](conn)
    assert conn.total_changes == before_retry


def test_v51_upgrade_adds_deleted_injury_source_event_storage(temp_db_env):
    db, ledgers_dir, backups_dir = temp_db_env
    conn = db.conn
    conn.execute("DROP TABLE deleted_injury_source_events")
    set_ledger_schema_version(conn, 51)
    conn.commit()

    apply_lazy_migrations(conn, "injury-delete-v51", ledgers_dir, backups_dir)

    columns = {
        row[1] for row in conn.execute("PRAGMA table_info(deleted_injury_source_events)")
    }
    assert columns == {"source_event_key", "description", "deleted_at"}
    assert "movement_restrictions_json" in {
        row[1] for row in conn.execute("PRAGMA table_info(user_profile)")
    }


def test_v87_existing_program_versions_start_their_own_block(temp_db_env):
    db, ledgers_dir, backups_dir = temp_db_env
    conn = db.conn
    conn.execute("ALTER TABLE training_programs DROP COLUMN continues_block")
    conn.execute(
        "INSERT INTO training_programs (id, program_name, name, split_type, weekly_frequency, created_at, version) "
        "VALUES ('old', 'Old', 'Old', 'full_body', 3, '2026-12-01', 1)"
    )
    set_ledger_schema_version(conn, 86)
    conn.commit()

    apply_lazy_migrations(conn, "review-clock-v87", ledgers_dir, backups_dir)
    MIGRATION_REGISTRY[86](conn)

    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION
    assert conn.execute("SELECT continues_block FROM training_programs WHERE id = 'old'").fetchone()[0] == 0


def test_v89_adds_the_walk_steps(temp_db_env):
    db, ledgers_dir, backups_dir = temp_db_env
    conn = db.conn
    conn.execute("DROP TABLE cardio_step_changes")
    conn.execute("DROP TABLE session_cardio_feel")
    set_ledger_schema_version(conn, 88)
    conn.commit()

    apply_lazy_migrations(conn, "walk-steps-v89", ledgers_dir, backups_dir)
    MIGRATION_REGISTRY[88](conn)

    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION
    for table in ("cardio_step_changes", "session_cardio_feel"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def _xp_tables_before_v90(conn):
    """The XP awards table as it was from v66 to v89, without ``comeback``."""
    conn.execute("DROP TABLE xp_awards")
    conn.execute(
        "CREATE TABLE xp_awards (id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " kind TEXT NOT NULL CHECK(kind IN ('planned_workout','all_sets','effort_in_range',"
        "'personal_record','cardio','weekly_streak')),"
        " xp INTEGER NOT NULL CHECK(xp >= 0), session_id TEXT, week_start TEXT, created_at TEXT NOT NULL,"
        " CHECK((session_id IS NULL) <> (week_start IS NULL)))"
    )
    conn.execute(
        "CREATE UNIQUE INDEX idx_xp_awards_session_kind ON xp_awards(session_id, kind)"
        " WHERE session_id IS NOT NULL"
    )
    conn.execute(
        "CREATE UNIQUE INDEX idx_xp_awards_week_kind ON xp_awards(week_start, kind)"
        " WHERE week_start IS NOT NULL"
    )


def test_v90_keeps_every_award_and_gives_the_missed_comeback_xp_once(temp_db_env):
    db, ledgers_dir, backups_dir = temp_db_env
    conn = db.conn
    _xp_tables_before_v90(conn)
    # (session, date, counted): only s3 and s6 come a week or more after the last
    # counted workout since 5 December 2026.
    for session_id, day, counted in (
        ("s1", "2026-11-10", 1),
        ("s2", "2026-11-25", 1),  # a long break, but before the rule started
        ("s3", "2026-12-06", 1),
        ("s4", "2026-12-12", 1),  # six days
        ("s5", "2026-12-20", 0),  # not counted, so it neither earns nor ends a break
        ("s6", "2026-12-21", 1),
        ("s7", "2026-12-01", 1),  # an older workout synced late
    ):
        conn.execute(
            "INSERT INTO xp_sessions(session_id, counted, session_date, processed_at) VALUES (?, ?, ?, ?)",
            (session_id, counted, day, day + "T10:00:00+00:00"),
        )
    conn.execute(
        "INSERT INTO xp_awards(kind, xp, session_id, created_at) VALUES ('planned_workout', 5, 's1', 'then')"
    )
    conn.execute(
        "INSERT INTO xp_awards(kind, xp, week_start, created_at) VALUES ('weekly_streak', 10, '2026-11-07', 'then')"
    )
    before = [tuple(row) for row in conn.execute("SELECT * FROM xp_awards ORDER BY id")]
    set_ledger_schema_version(conn, 89)
    conn.commit()

    apply_lazy_migrations(conn, "comeback-v90", ledgers_dir, backups_dir)
    MIGRATION_REGISTRY[89](conn)

    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION
    rows = [tuple(row) for row in conn.execute("SELECT * FROM xp_awards ORDER BY id")]
    assert rows[:2] == before
    assert [(row[1], row[2], row[3]) for row in rows[2:]] == [("comeback", 50, "s3"), ("comeback", 50, "s6")]
    assert conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'xp_awards_v89'").fetchone() is None


def test_v90_with_no_workouts_adds_no_award(temp_db_env):
    db, ledgers_dir, backups_dir = temp_db_env
    conn = db.conn
    _xp_tables_before_v90(conn)
    set_ledger_schema_version(conn, 89)
    conn.commit()

    apply_lazy_migrations(conn, "comeback-empty-v90", ledgers_dir, backups_dir)

    assert conn.execute("SELECT COUNT(*) FROM xp_awards").fetchone()[0] == 0


def test_v91_adds_the_training_style_and_leaves_it_empty(temp_db_env):
    db, ledgers_dir, backups_dir = temp_db_env
    conn = db.conn
    db.ledger.upsert_player_profile({"weekly_frequency": 4})
    for column in ("training_style", "hybrid_cardio_days"):
        conn.execute(f"ALTER TABLE user_profile DROP COLUMN {column}")
    set_ledger_schema_version(conn, 90)
    conn.commit()

    apply_lazy_migrations(conn, "training-style-v91", ledgers_dir, backups_dir)
    MIGRATION_REGISTRY[90](conn)

    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION
    row = conn.execute("SELECT training_style, hybrid_cardio_days, weekly_frequency FROM user_profile").fetchone()
    assert tuple(row) == (None, None, 4)


def test_a_v89_ledger_gets_comeback_xp_and_the_training_style(temp_db_env):
    db, ledgers_dir, backups_dir = temp_db_env
    conn = db.conn
    db.ledger.upsert_player_profile({"weekly_frequency": 4})
    _xp_tables_before_v90(conn)
    for column in ("training_style", "hybrid_cardio_days"):
        conn.execute(f"ALTER TABLE user_profile DROP COLUMN {column}")
    for session_id, day in (("s1", "2026-12-06"), ("s2", "2026-12-20")):
        conn.execute(
            "INSERT INTO xp_sessions(session_id, counted, session_date, processed_at) VALUES (?, 1, ?, ?)",
            (session_id, day, day + "T10:00:00+00:00"),
        )
    set_ledger_schema_version(conn, 89)
    conn.commit()

    apply_lazy_migrations(conn, "v89-to-v91", ledgers_dir, backups_dir)

    assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION
    assert [tuple(row) for row in conn.execute("SELECT kind, session_id FROM xp_awards")] == [("comeback", "s2")]
    assert tuple(conn.execute("SELECT training_style, weekly_frequency FROM user_profile").fetchone()) == (None, 4)
