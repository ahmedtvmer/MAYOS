"""Enable, regenerate and log meals through HTTP and real migrated ledgers."""

import json
import sqlite3
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from database.food_library.builder import NUTRIENTS
from database.food_library.seeding import FoodLibraryPaths, seed_food_library
from database.ledger.nutrition import NutritionMealGenerationCacheKey, NutritionPlanVersion
from database.ledger.nutrition_meals import generate_variants
from database.migration_manager import apply_lazy_migrations, set_ledger_schema_version
from service import food_log, meals, nutrition
from tests.test_food_log_api import _csv, _make_legacy_default_on_plan
from tests.test_nutrition_api import (  # noqa: F401
    api, _backdate_active_nutrition_plan, _player_today, _seed_pace_weight_history, _seed_profile,
)


@pytest.fixture
def meals_api(api, tmp_path):
    client, db = api
    paths = FoodLibraryPaths(*(tmp_path / name for name in ("meal_foods.csv", "meal_portions.csv", "meal_curation.csv", "meal_recipes.csv", "meal_allergens.csv")))
    sources = [
        # Protein staples include fat so the fixture can meet its daily target
        # without exceeding ADR 107's per-meal oil range.
        {"id": "protein", "name": "Areesh", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128},
        {"id": "alternative", "name": "Alternative protein", "protein_g": 18.5, "fat_g": 6, "energy_kcal": 128},
        {"id": "carb", "name": "Rice", "carbohydrate_g": 50, "energy_kcal": 200},
        {"id": "fat", "name": "Olive oil", "fat_g": 100, "energy_kcal": 900},
    ]
    _csv(paths.foods, ["id", "name", "category", "source", *NUTRIENTS], [
        {**dict.fromkeys(NUTRIENTS, 0), "category": "Food", "source": "SR Legacy", **row} for row in sources])
    curation = [{"id": row["id"], "display_name": row["name"], "reviewed": "true", "hidden": "false",
                 "staple_roles": "protein" if row["id"] in ("protein", "alternative") else "carb" if row["id"] == "carb" else "vegetable_fat"}
                for row in sources]
    curation[-1].update(portion_label="local portion", portion_grams=1)
    _csv(paths.curation, ["id", "display_name", "reviewed", "hidden", "staple_roles", "portion_label", "portion_grams"], curation)
    _csv(paths.portions, ["food_id", "label", "gram_weight"], [])
    _csv(paths.recipes, ["id", "display_name", "ingredient_fdc_id", "grams"], [])
    _csv(paths.allergens, ["id", "allergens", "reviewed"], [])
    with db.catalog_locked() as connection:
        seed_food_library(connection, paths)
    registered = client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "meal-player", "password": "correct-horse-1"}).json()
    headers = {"Authorization": f"Bearer {registered['access_token']}"}
    _seed_profile(db, "meal-player", age=30, target=None)
    setup = client.post("/nutrition/setup", headers=headers, json={
        "sex": "male", "sex_confirmed": True, "daily_activity": "mostly_sitting",
        "screening": {"pregnant_or_breastfeeding": False, "medical_condition": False, "eating_disorder": False}})
    assert setup.status_code == 200, setup.text
    ledger_id = db.get_active_account_by_username("meal-player")["ledger_id"]
    with db.open_ledger(ledger_id) as ledger:
        ledger.set_nutrition_meal_preference(False)
    return client, db, headers, _player_today(db, "meal-player")


def _ledger_id(db):
    return db.get_active_account_by_username("meal-player")["ledger_id"]


def _enable(client, headers):
    response = client.post("/nutrition/meals/enable", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _disable(client, headers):
    response = client.post("/nutrition/meals/disable", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _meal_cache_rows(db, ledger_id, today, plan_version_id):
    with db.open_ledger(ledger_id) as ledger:
        return ledger.conn.execute(
            "SELECT variant, fingerprint, created_at FROM nutrition_meal_generation_cache "
            "WHERE entry_date=? AND plan_version_id=? ORDER BY variant",
            (today.isoformat(), plan_version_id),
        ).fetchall()


def test_repeated_disabled_meal_reads_reuse_persisted_day_variants(meals_api):
    client, db, headers, today = meals_api
    first = client.get("/nutrition/meals", headers=headers).json()
    rows_before = _meal_cache_rows(db, _ledger_id(db), today, first["plan_version_id"])
    assert {row["variant"] for row in rows_before} == {first["day_type"]}

    second = client.get("/nutrition/meals", headers=headers).json()

    rows_after = _meal_cache_rows(db, _ledger_id(db), today, second["plan_version_id"])
    assert second == first
    assert [row["created_at"] for row in rows_after] == [row["created_at"] for row in rows_before]


def test_never_set_meal_switch_defaults_on_for_player(meals_api):
    client, db, headers, _today = meals_api
    with db.open_ledger(_ledger_id(db)) as ledger:
        active = ledger.get_active_nutrition_plan()
        assert json.loads(active["meals_json"])["enabled"] is True
        ledger.conn.execute(
            "INSERT INTO nutrition_plan_versions(author,provenance,goal,goal_reason_data_json,"
            "intensity,daily_activity,targets_json,authority_assignment_id,created_at,meals_json) "
            "SELECT author,provenance,goal,goal_reason_data_json,intensity,daily_activity,targets_json,"
            "authority_assignment_id,created_at,NULL FROM nutrition_plan_versions WHERE id=?",
            (active["id"],),
        )
        ledger.conn.execute("DELETE FROM nutrition_meal_preference WHERE id=1")
        ledger.commit_ledger()

    meals_state = client.get("/nutrition/meals", headers=headers).json()
    nutrition_state = client.get("/nutrition", headers=headers).json()

    assert meals_state["enabled"] is True
    assert meals_state["status"] == "ready"
    assert nutrition_state["meals_enabled"] is True
    assert nutrition_state["meals"]


def test_never_chosen_switch_reports_off_while_meals_are_unavailable(meals_api):
    client, db, headers, _today = meals_api
    with db.catalog_locked() as connection:
        connection.execute("UPDATE foods SET reviewed=0")
        connection.commit()
    with db.open_ledger(_ledger_id(db)) as ledger:
        _make_legacy_default_on_plan(ledger)

    state = client.get("/nutrition/meals", headers=headers).json()

    assert state["status"] == "unavailable"
    assert state["reason"] == "staples"
    assert state["enabled"] is False
    assert state["can_enable"] is True
    with db.open_ledger(_ledger_id(db)) as ledger:
        assert ledger.get_nutrition_meal_preference() is None

    # An explicit saved choice is not erased by an unavailable read (#845).
    with db.open_ledger(_ledger_id(db)) as ledger:
        ledger.set_nutrition_meal_preference(True)
    still_unavailable = client.get("/nutrition/meals", headers=headers).json()
    assert still_unavailable["status"] == "unavailable"
    assert still_unavailable["enabled"] is False
    with db.open_ledger(_ledger_id(db)) as ledger:
        assert ledger.get_nutrition_meal_preference() is True


def test_legacy_default_on_preview_remains_that_days_food_log_history_737(meals_api):
    _client, db, _headers, today = meals_api
    with db.open_ledger(_ledger_id(db)) as ledger:
        _make_legacy_default_on_plan(ledger)
        preview = nutrition.read(ledger, today=today)
        assert preview["meals_enabled"] is True and preview["meals"]
        saved = ledger.get_active_nutrition_plan()
        assert json.loads(saved["meals_json"])["enabled"] is True
        assert ledger.get_nutrition_meal_preference() is None

        ledger.set_nutrition_meal_preference(False)
        meals.read(ledger, today + timedelta(days=31))
        history = food_log.read_day(ledger, today, today + timedelta(days=1))

    assert history["planned_meals"] is not None
    assert history["planned_meals"]["date"] == today.isoformat()
    assert history["planned_meals"]["meals"] == preview["meals"]


@pytest.mark.parametrize("reader", [nutrition.read, meals.read])
def test_cold_legacy_meal_read_saves_only_after_query_only_mode_737(meals_api, reader):
    _client, db, _headers, today = meals_api
    with db.open_ledger(_ledger_id(db)) as ledger:
        _make_legacy_default_on_plan(ledger)
        legacy_id = ledger.get_active_nutrition_plan()["id"]
        cache_before = ledger.conn.execute(
            "SELECT count(*) FROM nutrition_meal_generation_cache"
        ).fetchone()[0]
        changes_before = ledger.conn.total_changes
        ledger.conn.execute("PRAGMA query_only=ON")

        state = reader(ledger, today=today)

        cache_after = ledger.conn.execute(
            "SELECT count(*) FROM nutrition_meal_generation_cache"
        ).fetchone()[0]
        assert ledger.conn.total_changes == changes_before
        assert ledger.get_active_nutrition_plan()["id"] == legacy_id
        ledger.conn.execute("PRAGMA query_only=OFF")
        saved_state = reader(ledger, today=today)
        saved_id = ledger.get_active_nutrition_plan()["id"]
        assert saved_id > legacy_id
        assert saved_state["meals"] == state["meals"]
        reader(ledger, today=today)
        assert ledger.get_active_nutrition_plan()["id"] == saved_id
        assert ledger.get_nutrition_meal_preference() is None

    assert state["meals"]
    assert cache_after == cache_before


def test_pinned_plan_history_survives_generation_cache_cleanup_737(meals_api, monkeypatch):
    _client, db, _headers, today = meals_api
    from database.ledger import nutrition as storage

    class EndOfDay(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.combine(today, datetime.max.time(), tzinfo=UTC).astimezone(tz)

    monkeypatch.setattr(storage, "datetime", EndOfDay)
    with db.open_ledger(_ledger_id(db)) as ledger:
        active = ledger.get_active_nutrition_plan()
        old_day = today - timedelta(days=40)
        targets = json.loads(active["targets_json"])
        with ledger.ledger_transaction():
            pinned_id = ledger.save_nutrition_plan(NutritionPlanVersion(
                "maintain", {"code": "default"}, None, "mostly_sitting", targets,
                created_at=f"{old_day}T00:00:00+00:00", meals=generate_variants(ledger, targets, {}),
            ))
            ledger.conn.execute("DELETE FROM nutrition_meal_preference")
        preview = meals.read(ledger, today)
        assert preview["meals"] and preview["plan_version_id"] > pinned_id

        ledger.save_nutrition_meal_generation_cache(NutritionMealGenerationCacheKey(
            (today + timedelta(days=1)).isoformat(), preview["plan_version_id"], "cleanup", preview["day_type"],
        ), {"status": "unavailable", "meals": []})
        assert ledger.conn.execute(
            "SELECT count(*) FROM nutrition_meal_generation_cache WHERE plan_version_id=?", (pinned_id,),
        ).fetchone()[0] == 0
        ledger.conn.execute("DELETE FROM nutrition_meal_generation_cache")
        ledger.commit_ledger()
        changes_before = ledger.conn.total_changes
        history = food_log.read_day(ledger, today, today + timedelta(days=1))
        assert ledger.conn.total_changes == changes_before

    assert history["planned_meals"]["meals"] == preview["meals"]
    assert history["planned_meals"]["day_totals"] == preview["day_totals"]


def test_disabled_null_plan_preview_never_becomes_enabled_history_737(meals_api):
    client, db, headers, today = meals_api
    _enable(client, headers)
    _disable(client, headers)
    changed = client.put("/nutrition/activity", headers=headers, json={"daily_activity": "on_feet"})
    assert changed.status_code == 200, changed.text
    preview = client.get("/nutrition/meals", headers=headers).json()
    assert preview["enabled"] is False and preview["status"] == "disabled"
    with db.open_ledger(_ledger_id(db)) as ledger:
        assert ledger.get_active_nutrition_plan()["meals_json"] is None
        assert ledger.conn.execute(
            "SELECT count(*) FROM nutrition_meal_generation_cache WHERE plan_version_id=?",
            (preview["plan_version_id"],),
        ).fetchone()[0] > 0
        for current_preference in (False, True):
            ledger.set_nutrition_meal_preference(current_preference)
            changes_before = ledger.conn.total_changes
            history = food_log.read_day(ledger, today, today + timedelta(days=1))
            assert history["planned_meals"] is None
            assert ledger.conn.total_changes == changes_before


@pytest.mark.parametrize("viewed_before_setup", [False, True])
@pytest.mark.parametrize("training_day", [False, True])
def test_implicit_on_meals_regenerate_after_meal_setup_save_737(meals_api, viewed_before_setup, training_day):
    client, db, headers, today = meals_api
    with db.open_ledger(_ledger_id(db)) as ledger:
        _make_legacy_default_on_plan(ledger)
        weekday = today.isoweekday() if training_day else today.isoweekday() % 7 + 1
        ledger.append_training_schedule(ledger.ledger_id, [weekday], "UTC", today.isoformat(),
                                        "2026-01-01T00:00:00Z")
    if viewed_before_setup:
        assert len(client.get("/nutrition/meals", headers=headers).json()["meals"]) == 3
    with db.open_ledger(_ledger_id(db)) as ledger:
        before_id = ledger.get_active_nutrition_plan()["id"]
    changed = client.put("/nutrition/meal-setup", headers=headers, json={
        "meal_count": 5, "training_time": "evening",
        "restrictions": {"allergies": [], "dislikes": [], "vegetarian": False}})
    assert changed.status_code == 200, changed.text
    assert len(changed.json()["slots"]) == 5
    # #737: no meals read after setup save; history must use the saved table alone.
    with db.open_ledger(_ledger_id(db)) as ledger:
        ledger.conn.execute("DELETE FROM nutrition_meal_generation_cache")
        ledger.commit_ledger()
        ledger.conn.execute("PRAGMA query_only=ON")
        history = food_log.read_day(ledger, today, today + timedelta(days=1))
    planned = history["planned_meals"]
    assert len(planned["meals"]) == 5
    assert planned["day_type"] == ("training_day" if training_day else "rest_day")
    refreshed = client.get("/nutrition/meals", headers=headers).json()
    assert refreshed["enabled"] is True and len(refreshed["meals"]) == 5
    assert refreshed["plan_version_id"] > before_id
    assert planned["meals"] == refreshed["meals"]
    with db.open_ledger(_ledger_id(db)) as ledger:
        assert ledger.get_nutrition_meal_preference() is None


def test_uncached_legacy_history_has_no_meals_or_writes_737(meals_api):
    _client, db, _headers, today = meals_api
    yesterday = today - timedelta(days=1)
    with db.open_ledger(_ledger_id(db)) as ledger:
        _make_legacy_default_on_plan(ledger, created_at=f"{yesterday}T00:00:00+00:00")
        changes_before = ledger.conn.total_changes
        history = food_log.read_day(ledger, yesterday, today)
        assert ledger.conn.total_changes == changes_before
    assert history["targets"] is not None
    assert history["planned_meals"] is None


@pytest.mark.parametrize("pending_before_read", [False, True])
def test_meal_materialization_preserves_pace_baseline_and_proposal_737(meals_api, pending_before_read):
    client, db, headers, today = meals_api
    with db.open_ledger(_ledger_id(db)) as ledger:
        _make_legacy_default_on_plan(ledger)
        start = today - timedelta(days=21)
        _backdate_active_nutrition_plan(ledger, start)
        _seed_pace_weight_history(ledger, start, (70, 68.6, 67.2, 65.8))
        baseline = dict(ledger.get_active_nutrition_target_plan())
        previous_version = ledger.get_active_nutrition_plan()["id"]
        pending = nutrition.evaluate_pace_check(ledger, today) if pending_before_read else None
        if pending_before_read:
            assert pending is not None

        state = nutrition.read(ledger, today=today)

        assert state["meals"]
        assert ledger.get_active_nutrition_plan()["id"] > previous_version
        after = ledger.get_active_nutrition_target_plan()
        assert (after["id"], after["created_at"]) == (baseline["id"], baseline["created_at"])
        if pending_before_read:
            assert state["pace_proposal"]["stale"] is False
            assert state["pace_proposal"]["status"] == "pending"
            assert state["pace_proposal"]["plan_version_id"] == pending["plan_version_id"]
        else:
            pending = nutrition.evaluate_pace_check(ledger, today)
            assert pending is not None  # Pre-materialization weigh-ins still qualify.
        assert pending["plan_version_id"] == baseline["id"]

    accepted = client.post(f"/nutrition/pace-proposals/{pending['id']}/decision", headers=headers,
                           json={"decision": "accepted"})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["pace_proposal"]["status"] == "accepted"


@pytest.mark.parametrize("hourly_sweep", [False, True])
def test_pace_checks_with_default_on_meals_never_generate_meals_737(meals_api, hourly_sweep, monkeypatch):
    _client, db, _headers, today = meals_api
    with db.open_ledger(_ledger_id(db)) as ledger:
        _make_legacy_default_on_plan(ledger)
        _backdate_active_nutrition_plan(ledger, today - timedelta(days=21))
        _seed_pace_weight_history(ledger, today - timedelta(days=21), (70, 68.6, 67.2, 65.8))
        ledger.conn.execute(
            "INSERT INTO workout_sessions(id,session_date,split_name,started_at,completed_at) VALUES(?,?,?,?,?)",
            ("pace-cardio", today.isoformat(), "Day 1", "now", "now"),
        )
        ledger.conn.execute(
            "INSERT INTO session_cardio_entries(session_id,machine,minutes,calories_kcal,calories_are_estimate,logged_at) "
            "VALUES(?,?,?,?,?,?)", ("pace-cardio", "bike", 30, 301, 0, "now"),
        )
        ledger.conn.execute("DELETE FROM nutrition_meal_generation_cache")
        ledger.commit_ledger()
        before = dict(ledger.get_active_nutrition_plan())

    from core import meal_execution

    # Observe the worker-process boundary, including when a sweep catches its error.
    meal_execution._completed.clear()

    def reject_generation(*args, **kwargs):
        raise AssertionError("Pace checks must not start a meal-generation worker")

    monkeypatch.setattr(meal_execution._generation_pool, "submit", reject_generation)
    if hourly_sweep:
        from service.alert_sweep import run_sweep

        result = run_sweep(db)
        assert result["errors"] == 0
    else:
        with db.open_ledger(_ledger_id(db)) as ledger:
            assert nutrition.evaluate_pace_check(ledger, today) is not None

    with db.open_ledger(_ledger_id(db)) as ledger:
        changes = ledger.conn.total_changes
        assert nutrition.cardio_adjustment_for_day(ledger, today) == 150
        assert ledger.conn.total_changes == changes
        assert dict(ledger.get_active_nutrition_plan()) == before
        assert ledger.conn.execute("SELECT count(*) FROM nutrition_meal_generation_cache").fetchone()[0] == 0
        pending = ledger.get_nutrition_pace_proposal()
        assert pending is not None and pending["status"] == "pending"
        assert pending["plan_version_id"] == ledger.get_active_nutrition_target_plan()["id"]


def test_saved_coach_history_ignores_player_switch_without_writes_737(meals_api):
    client, db, headers, today = meals_api
    enabled = _enable(client, headers)
    with db.open_ledger(_ledger_id(db)) as ledger:
        active = ledger.get_active_nutrition_plan()
        with ledger.ledger_transaction():
            ledger.save_nutrition_plan(NutritionPlanVersion(
                "maintain", {"code": "coach"}, None, "mostly_sitting",
                json.loads(active["targets_json"]), author="Coach", provenance="coach",
                meals=json.loads(active["meals_json"]),
            ))
            ledger.conn.execute("DELETE FROM nutrition_meal_generation_cache")
            ledger.set_nutrition_meal_preference(False)
        changes_before = ledger.conn.total_changes
        ledger.conn.execute("PRAGMA query_only=ON")
        current = meals.read(ledger, today)
        history = food_log.read_day(ledger, today, today + timedelta(days=1))
        assert ledger.conn.total_changes == changes_before
    assert current["enabled"] is True and current["meals"] == enabled["meals"]
    assert history["planned_meals"]["author"] == "Coach"
    assert history["planned_meals"]["meals"] == enabled["meals"]



def _coach_takes_over_targets(ledger):
    active = ledger.get_active_nutrition_plan()
    with ledger.ledger_transaction():
        return ledger.save_nutrition_plan(NutritionPlanVersion(
            "maintain", {"code": "coach"}, None, "mostly_sitting",
            json.loads(active["targets_json"]), author="Coach", provenance="coach",
            authority_assignment_id="assignment",
        ))


def test_coach_takeover_copies_the_players_meals_into_history_839(meals_api, monkeypatch):
    client, db, headers, today = meals_api
    _enable(client, headers)
    with db.open_ledger(_ledger_id(db)) as ledger:
        coach_id = _coach_takes_over_targets(ledger)
        saved = json.loads(ledger.get_active_nutrition_plan()["meals_json"])
        # Both day types are saved at takeover; no read has to materialize them.
        assert {day: saved["variants"][day]["status"] for day in ("training_day", "rest_day")} \
            == {"training_day": "ready", "rest_day": "ready"}
        ledger.conn.execute("DELETE FROM nutrition_meal_generation_cache")
        ledger.commit_ledger()
        current = meals.read(ledger, today)
        changes_before = ledger.conn.total_changes
        history = food_log.read_day(ledger, today, today + timedelta(days=1))
        assert ledger.conn.total_changes == changes_before

        # A second takeover carries the saved meals instead of solving them again.
        import database.ledger.nutrition_meals as nutrition_meals

        def no_generation(*_args, **_kwargs):
            raise AssertionError("a second takeover must not generate meals")

        monkeypatch.setattr(nutrition_meals, "generate_meals_bounded", no_generation)
        second_id = _coach_takes_over_targets(ledger)
        second = json.loads(ledger.get_active_nutrition_plan()["meals_json"])

    assert current["plan_version_id"] == coach_id and current["meals"]
    assert history["planned_meals"]["author"] == "Coach"
    assert history["planned_meals"]["meals"] == current["meals"]
    assert second_id > coach_id and second["variants"] == saved["variants"]


def test_coach_takeover_copies_meals_a_pinned_coach_version_showed_839(meals_api):
    client, db, headers, today = meals_api
    enabled = _enable(client, headers)
    with db.open_ledger(_ledger_id(db)) as ledger:
        active = ledger.get_active_nutrition_plan()
        targets = json.loads(active["targets_json"])
        with ledger.ledger_transaction():
            # A Coach version saved before #839 kept its meals pinned but unsolved.
            ledger.save_nutrition_plan(NutritionPlanVersion(
                "maintain", {"code": "coach"}, None, "mostly_sitting", targets,
                author="Coach", provenance="coach", authority_assignment_id="assignment",
                meals=generate_variants(ledger, targets, {}),
            ))
        shown = meals.read(ledger, today)
        assert json.loads(ledger.get_active_nutrition_plan()["meals_json"])["variants"] == {}
        _coach_takes_over_targets(ledger)
        history = food_log.read_day(ledger, today, today + timedelta(days=1))

    assert shown["meals"] and enabled["meals"]
    assert history["planned_meals"]["meals"] == shown["meals"]

def test_other_day_type_is_generated_on_demand_from_pinned_foods(meals_api):
    client, db, headers, today = meals_api
    first = _enable(client, headers)
    ledger_id = _ledger_id(db)
    other = "rest_day" if first["day_type"] == "training_day" else "training_day"
    with db.open_ledger(ledger_id) as ledger:
        active = ledger.get_active_nutrition_plan()
        pinned = active["meals_json"]
        anchor = date.fromisoformat(active["created_at"][:10])
        assert set(json.loads(pinned)["variants"]) == {first["day_type"]}
        assert not _meal_cache_rows(db, ledger_id, anchor, active["id"])
        weekday = today.isoweekday() if other == "training_day" else today.isoweekday() % 7 + 1
        ledger.append_training_schedule(ledger_id, [weekday], "UTC", today.isoformat(),
                                        "2026-01-01T00:00:00Z")
    with db.catalog_locked() as connection:
        changed = {**dict.fromkeys(NUTRIENTS, 0), "energy_kcal": 999, "protein_g": 90}
        connection.execute("UPDATE foods SET nutrients_json=? WHERE id IN ('protein','alternative')",
                           (json.dumps(changed),))
        connection.commit()

    with db.open_ledger(ledger_id) as ledger:
        changes = ledger.conn.total_changes
        ledger.conn.execute("PRAGMA query_only=ON")
        read_only = meals.read(ledger, today)
        assert ledger.conn.total_changes == changes
    assert not _meal_cache_rows(db, ledger_id, anchor, first["plan_version_id"])
    demanded = client.get("/nutrition/meals", headers=headers).json()

    api_permissions = {"can_enable", "can_request_swap"}
    assert {key: value for key, value in demanded.items() if key not in api_permissions | {"plan_version_id"}} == {
        key: value for key, value in read_only.items() if key != "plan_version_id"}
    assert demanded["can_enable"] is True
    assert demanded["can_request_swap"] is False
    assert demanded["status"] == "ready" and demanded["day_type"] == other
    assert demanded["plan_version_id"] > first["plan_version_id"]
    assert all(meal["foods"][0]["nutrients_per_100g"]["energy_kcal"] == 128 for meal in demanded["meals"])
    rows = _meal_cache_rows(db, ledger_id, anchor, first["plan_version_id"])
    assert {row["variant"] for row in rows} == {other}
    assert client.get("/nutrition/meals", headers=headers).json() == demanded
    with db.open_ledger(ledger_id) as ledger:
        original = ledger.conn.execute(
            "SELECT meals_json FROM nutrition_plan_versions WHERE id=?", (first["plan_version_id"],),
        ).fetchone()[0]
        assert original == pinned
        assert set(json.loads(ledger.get_active_nutrition_plan()["meals_json"])["variants"]) == {
            "training_day", "rest_day"}


def test_meal_cache_fingerprint_changes_with_setup_foods_and_targets(meals_api):
    client, db, headers, today = meals_api
    initial = client.get("/nutrition/meals", headers=headers).json()
    ledger_id = _ledger_id(db)
    initial_fingerprints = {row["variant"]: row["fingerprint"] for row in
                            _meal_cache_rows(db, ledger_id, today, initial["plan_version_id"])}

    changed_setup = client.put("/nutrition/meal-setup", headers=headers, json={
        "meal_count": 4, "training_time": "evening",
        "restrictions": {"allergies": [], "dislikes": [], "vegetarian": False}})
    assert changed_setup.status_code == 200, changed_setup.text
    setup_state = client.get("/nutrition/meals", headers=headers).json()
    setup_fingerprints = {row["variant"]: row["fingerprint"] for row in
                          _meal_cache_rows(db, ledger_id, today, setup_state["plan_version_id"])}
    assert setup_fingerprints.keys() == initial_fingerprints.keys()
    assert setup_fingerprints != initial_fingerprints

    with db.catalog_locked() as connection:
        connection.execute(
            "UPDATE foods SET allergens_json='[\"milk\"]', allergens_reviewed=1 WHERE id='alternative'",
        )
        connection.commit()
    food_state = client.get("/nutrition/meals", headers=headers).json()
    food_fingerprints = {row["variant"]: row["fingerprint"] for row in
                         _meal_cache_rows(db, ledger_id, today, food_state["plan_version_id"])}
    assert food_fingerprints != setup_fingerprints

    target_change = client.put("/nutrition/activity", headers=headers, json={"daily_activity": "on_feet"})
    assert target_change.status_code == 200, target_change.text
    target_state = client.get("/nutrition/meals", headers=headers).json()
    target_fingerprints = {row["variant"]: row["fingerprint"] for row in
                           _meal_cache_rows(db, ledger_id, today, target_state["plan_version_id"])}
    assert target_state["plan_version_id"] > food_state["plan_version_id"]
    assert target_fingerprints != food_fingerprints


def test_disable_versions_the_plan_keeps_logged_food_and_regenerates_when_enabled(meals_api, recording_analytics):
    client, db, headers, today = meals_api
    enabled = _enable(client, headers)
    logged = client.post("/nutrition/meals/log", headers=headers, json={
        "slot": "breakfast", "entry_date": today.isoformat(), "plan_version_id": enabled["plan_version_id"]})
    assert logged.status_code == 201, logged.text
    entries = client.get("/nutrition/food-log", headers=headers).json()["entries"]
    targets = client.get("/nutrition", headers=headers).json()["targets"]

    disabled = _disable(client, headers)
    assert disabled["status"] == "disabled" and disabled["enabled"] is False
    assert disabled["meals"] == [] and disabled["plan_version_id"] > enabled["plan_version_id"]
    assert client.get("/nutrition/meals", headers=headers).json() == disabled
    nutrition_state = client.get("/nutrition", headers=headers).json()
    assert nutrition_state["meals"] == []
    assert nutrition_state["targets"] == targets and nutrition_state["authority"] == "player"
    assert client.get("/nutrition/food-log", headers=headers).json()["entries"] == entries
    with db.open_ledger(_ledger_id(db)) as ledger:
        active = ledger.get_active_nutrition_plan()
        assert active["author"] == "Player" and json.loads(active["meals_json"])["enabled"] is False
        assert ledger.get_nutrition_meal_preference() is False

    # Saving setup while off must not silently turn meals on (#676).
    changed = client.put("/nutrition/meal-setup", headers=headers, json={
        "meal_count": 4, "training_time": "evening",
        "restrictions": {"allergies": [], "dislikes": [], "vegetarian": False}})
    assert changed.status_code == 200, changed.text
    assert client.get("/nutrition/meals", headers=headers).json()["status"] == "disabled"
    regenerated = _enable(client, headers)
    assert regenerated["plan_version_id"] > disabled["plan_version_id"]
    assert regenerated["enabled"] and len(regenerated["meals"]) == 4
    assert client.get("/nutrition/food-log", headers=headers).json()["entries"] == entries
    assert len([event for event in recording_analytics.events if event["event"] == "nutrition_meals_turned_off"]) == 1


@pytest.mark.parametrize("previously_enabled", [False, True])
def test_disable_when_already_off_creates_no_version_or_event(meals_api, recording_analytics, previously_enabled):
    client, db, headers, _today = meals_api
    if previously_enabled:
        _enable(client, headers)
        _disable(client, headers)
    before = client.get("/nutrition/meals", headers=headers).json()
    off_events = [event for event in recording_analytics.events if event["event"] == "nutrition_meals_turned_off"]
    with db.open_ledger(_ledger_id(db)) as ledger:
        versions_before = ledger.conn.execute("SELECT count(*) FROM nutrition_plan_versions").fetchone()[0]
    assert _disable(client, headers) == before
    with db.open_ledger(_ledger_id(db)) as ledger:
        assert ledger.conn.execute("SELECT count(*) FROM nutrition_plan_versions").fetchone()[0] == versions_before
    assert [event for event in recording_analytics.events if event["event"] == "nutrition_meals_turned_off"] == off_events


def test_coach_authored_meals_cannot_be_disabled_without_an_active_assignment(meals_api):
    client, db, headers, _today = meals_api
    _enable(client, headers)
    with db.open_ledger(_ledger_id(db)) as ledger, ledger.ledger_transaction():
        active = ledger.get_active_nutrition_plan()
        ledger.save_nutrition_plan(NutritionPlanVersion(
            goal="maintain", reason={"code": "coach"}, intensity=None, daily_activity="mostly_sitting",
            targets=json.loads(active["targets_json"]), author="Coach", provenance="coach",
            meals=json.loads(active["meals_json"])))
    before = client.get("/nutrition/meals", headers=headers).json()
    refused = client.post("/nutrition/meals/disable", headers=headers)
    assert refused.status_code == 400
    assert client.get("/nutrition/meals", headers=headers).json() == before


def test_enable_versions_the_plan_once_and_emits_allowlisted_analytics(meals_api, recording_analytics):
    client, db, headers, _today = meals_api
    before = client.get("/nutrition", headers=headers).json()
    assert client.get("/nutrition/meals", headers=headers).json()["status"] == "disabled"
    with db.open_ledger(_ledger_id(db)) as ledger:
        versions_before = ledger.conn.execute("SELECT count(*) FROM nutrition_plan_versions").fetchone()[0]
    enabled = _enable(client, headers)
    assert enabled["enabled"] and enabled["status"] == "ready"
    assert enabled["meals"][0]["foods"][0]["id"] == "protein"  # Curation order, not id order.
    assert _enable(client, headers)["plan_version_id"] == enabled["plan_version_id"]
    after = client.get("/nutrition", headers=headers).json()
    assert after["targets"] == before["targets"] and after["authority"] == before["authority"]
    assert after["meals"] == enabled["meals"]
    food = enabled["meals"][0]["foods"][0]
    assert food["macros"] == {
        "calories": pytest.approx(food["nutrients_per_100g"]["energy_kcal"] * food["grams"] / 100),
        "protein_g": pytest.approx(food["nutrients_per_100g"]["protein_g"] * food["grams"] / 100),
        "carbs_g": pytest.approx(food["nutrients_per_100g"]["carbohydrate_g"] * food["grams"] / 100),
        "fat_g": pytest.approx(food["nutrients_per_100g"]["fat_g"] * food["grams"] / 100),
    }
    assert enabled["day_totals"] == enabled["totals"]
    with db.open_ledger(_ledger_id(db)) as ledger:
        rows = ledger.conn.execute("SELECT meals_json FROM nutrition_plan_versions ORDER BY id").fetchall()
        assert len(rows) == versions_before + 1 and json.loads(rows[0][0])["enabled"] is True
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            ledger.conn.execute("UPDATE nutrition_plan_versions SET meals_json='{}'")
    events = [event for event in recording_analytics.events if event["event"] == "nutrition_meals_turned_on"]
    assert len(events) == 1


def test_no_reviewed_staples_means_no_enable_or_new_version(meals_api):
    client, db, headers, _today = meals_api
    with db.catalog_locked() as connection:
        connection.execute("UPDATE foods SET reviewed=0")
        connection.commit()
    state = client.get("/nutrition/meals", headers=headers).json()
    assert state["status"] == "unavailable" and state["reason"] == "staples" and not state["meals"]
    refused = client.post("/nutrition/meals/enable", headers=headers)
    assert refused.status_code == 400 and "aren't available yet" in refused.json()["detail"]
    with db.open_ledger(_ledger_id(db)) as ledger:
        assert ledger.get_active_nutrition_plan()["id"] == state["plan_version_id"]


def test_enabled_meals_report_off_while_staples_are_unavailable_and_recover_after_review(meals_api):
    client, db, headers, _today = meals_api
    enabled = _enable(client, headers)
    assert enabled["enabled"] is True
    with db.catalog_locked() as connection:
        connection.execute("UPDATE foods SET reviewed=0")
        connection.commit()

    unavailable = client.get("/nutrition/meals", headers=headers).json()
    assert unavailable["status"] == "unavailable"
    assert unavailable["enabled"] is False
    # The saved choice survives the unavailable read (#845).
    with db.open_ledger(_ledger_id(db)) as ledger:
        assert ledger.get_nutrition_meal_preference() is True

    with db.catalog_locked() as connection:
        connection.execute("UPDATE foods SET reviewed=1")
        connection.commit()
    recovered = client.get("/nutrition/meals", headers=headers).json()
    assert recovered["status"] != "unavailable"
    assert recovered["enabled"] is True


def test_meal_read_returns_authoritative_cardio_adjusted_targets(meals_api):
    client, db, headers, today = meals_api
    account = db.get_active_account_by_username("meal-player")
    with db.open_ledger(account["ledger_id"]) as ledger, ledger.ledger_transaction():
        ledger.conn.execute(
            "INSERT INTO workout_sessions(id,session_date,split_name,started_at,completed_at) VALUES(?,?,?,?,?)",
            ("meal-cardio", today.isoformat(), "Day 1", "now", "now"),
        )
        ledger.conn.execute(
            "INSERT INTO session_cardio_entries(session_id,machine,minutes,calories_kcal,calories_are_estimate,logged_at) "
            "VALUES(?,?,?,?,?,?)", ("meal-cardio", "bike", 30, 301, 0, "now"),
        )

    nutrition_state = client.get("/nutrition", headers=headers).json()
    meal_targets = client.get("/nutrition/meals", headers=headers).json()["targets"]
    assert nutrition_state["cardio_burned_kcal"] == 301
    assert nutrition_state["cardio_adjustment_kcal"] == 150
    assert meal_targets == nutrition_state["targets"]


def test_training_schedule_selects_the_stored_day_variant_and_snacks_log_to_their_slot(meals_api):
    client, db, headers, today = meals_api
    saved = client.put("/nutrition/meal-setup", headers=headers, json={
        "meal_count": 5, "training_time": "evening",
        "restrictions": {"allergies": [], "dislikes": [], "vegetarian": False}})
    assert saved.status_code == 200, saved.text
    with db.open_ledger(_ledger_id(db)) as ledger:
        ledger.append_training_schedule(ledger.ledger_id, [today.isoweekday()], "UTC", today.isoformat(),
                                        "2026-01-01T00:00:00Z")
    plan = _enable(client, headers)
    assert plan["day_type"] == "training_day"
    near = [meal["targets"]["carbs_g"] for meal in plan["meals"] if meal["slot"] in ("afternoon_snack", "dinner")]
    far = [meal["targets"]["carbs_g"] for meal in plan["meals"] if meal["slot"] not in ("afternoon_snack", "dinner")]
    assert min(near) > max(far)
    logged = client.post("/nutrition/meals/log", headers=headers, json={
        "slot": "morning_snack", "entry_date": today.isoformat(), "plan_version_id": plan["plan_version_id"]})
    assert logged.status_code == 201, logged.text
    day = client.get("/nutrition/food-log", headers=headers).json()
    assert {entry["meal_slot"] for entry in day["entries"]} == {"morning_snack"}


def test_revoked_review_blocks_logging_saved_meals(meals_api):
    client, db, headers, today = meals_api
    plan = _enable(client, headers)
    with db.catalog_locked() as connection:
        connection.execute("UPDATE foods SET reviewed=0 WHERE id='protein'")
        connection.commit()
    state = client.get("/nutrition/meals", headers=headers).json()
    assert state["status"] == "unavailable" and state["meals"] == []
    assert client.get("/nutrition", headers=headers).json()["meals"] == []
    refused = client.post("/nutrition/meals/log", headers=headers, json={
        "slot": "breakfast", "entry_date": today.isoformat(), "plan_version_id": plan["plan_version_id"]})
    assert refused.status_code == 409
    assert client.get("/nutrition/food-log", headers=headers).json()["entries"] == []


def test_player_assistant_receives_meals_within_the_tool_result_cap(meals_api):
    from agent.player_tools import MAX_TOOL_RESULT_BYTES

    client, db, headers, today = meals_api
    plan = _enable(client, headers)
    with db.open_ledger(_ledger_id(db)) as ledger:
        projection = nutrition.assistant_projection(ledger, today)
    assert projection["meals"][0] == {"slot": "breakfast", "foods": [
        {"name": food["name"], "grams": food["grams"],
         **({"arabic_name": food["arabic_name"]} if food["arabic_name"] else {}),
         **({"part": food["part"]} if food.get("part") else {})}
        for food in plan["meals"][0]["foods"]]}
    assert len(json.dumps(projection, ensure_ascii=False).encode("utf8")) < MAX_TOOL_RESULT_BYTES


def test_logging_copies_food_snapshots_without_changing_the_plan(meals_api):
    client, _db, headers, today = meals_api
    plan = _enable(client, headers)
    planned = plan["meals"][0]
    response = client.post("/nutrition/meals/log", headers=headers, json={
        "slot": planned["slot"], "entry_date": today.isoformat(), "plan_version_id": plan["plan_version_id"]})
    assert response.status_code == 201, response.text
    copied = response.json()["entries"]
    assert [(food["food_id"], food["grams"], food["nutrients_per_100g"]) for food in copied] == [
        (food["id"], food["grams"], food["nutrients_per_100g"]) for food in planned["foods"]]
    day = client.get("/nutrition/food-log", headers=headers).json()
    assert len(day["entries"]) == 3
    assert day["totals"]["energy_kcal"] == pytest.approx(planned["totals"]["calories"], abs=.02)
    entry = copied[0]
    edited = client.put(f"/nutrition/food-log/{entry['id']}", headers=headers, json={
        "quantity": entry["grams"] + 10, "unit": "grams", "meal_label": "breakfast", "logged_time": "08:00"})
    assert edited.status_code == 200, edited.text
    assert client.get("/nutrition/meals", headers=headers).json() == plan


@pytest.mark.parametrize("stale", ["day", "version"])
def test_logging_rejects_stale_day_or_plan_without_partial_entries(meals_api, stale):
    client, _db, headers, today = meals_api
    plan = _enable(client, headers)
    response = client.post("/nutrition/meals/log", headers=headers, json={
        "slot": "breakfast", "entry_date": (today - timedelta(days=1) if stale == "day" else today).isoformat(),
        "plan_version_id": plan["plan_version_id"] - (stale == "version")})
    assert response.status_code == 409
    assert client.get("/nutrition/food-log", headers=headers).json()["entries"] == []


@pytest.mark.parametrize("change", ["goal", "activity", "proposal"])
def test_every_target_write_regenerates_enabled_player_meals(meals_api, change):
    client, db, headers, today = meals_api
    before = _enable(client, headers)
    if change == "goal":
        response = client.put("/nutrition/goal", headers=headers, json={
            "goal": "lose", "intensity": "light", "screening": {
                "pregnant_or_breastfeeding": False, "medical_condition": False, "eating_disorder": False}})
    elif change == "activity":
        response = client.put("/nutrition/activity", headers=headers, json={"daily_activity": "on_feet"})
    else:
        with db.open_ledger(_ledger_id(db)) as ledger:
            active = ledger.get_active_nutrition_plan()
            targets = json.loads(active["targets_json"])
            with ledger.ledger_transaction():
                proposal_id = ledger.create_nutrition_pace_proposal(active["id"], {
                    "goal": "maintain", "intensity": None, "targets": {**targets, "calories": targets["calories"] + 100},
                }, today.isoformat())
        response = client.post(f"/nutrition/pace-proposals/{proposal_id}/decision", headers=headers, json={"decision": "accepted"})
    assert response.status_code == 200, response.text
    after = client.get("/nutrition/meals", headers=headers).json()
    assert after["plan_version_id"] > before["plan_version_id"] and after["status"] == "ready"
    assert after["meals"][0]["targets"] != before["meals"][0]["targets"]


def test_swaps_survive_target_changes_until_strictly_restricted(meals_api):
    client, db, headers, _today = meals_api
    _enable(client, headers)
    with db.open_ledger(_ledger_id(db)) as ledger:
        active = ledger.get_active_nutrition_plan()
        payload = json.loads(active["meals_json"])
        for variant in payload["variants"].values():
            variant["meals"][0]["foods"][0].update(id="alternative", swapped=True)
        with ledger.ledger_transaction():
            meals._save_player_meals(ledger, active, payload)
    changed = client.put("/nutrition/activity", headers=headers, json={"daily_activity": "on_feet"})
    assert changed.status_code == 200, changed.text
    assert client.get("/nutrition/meals", headers=headers).json()["meals"][0]["foods"][0]["id"] == "alternative"
    with db.catalog_locked() as connection:
        connection.execute("UPDATE foods SET allergens_json='[\"milk\"]', allergens_reviewed=1 WHERE id='alternative'")
        connection.commit()
    saved = client.put("/nutrition/meal-setup", headers=headers, json={"meal_count": 3, "training_time": "evening",
        "restrictions": {"allergies": ["milk"], "dislikes": [], "vegetarian": False}})
    assert saved.status_code == 200, saved.text
    assert client.get("/nutrition/meals", headers=headers).json()["meals"][0]["foods"][0]["id"] == "protein"


def test_coach_target_edits_preserve_coach_meals_with_notice_and_gate_enable(meals_api, monkeypatch):
    client, db, headers, today = meals_api
    _enable(client, headers)
    with db.open_ledger(_ledger_id(db)) as ledger:
        active = ledger.get_active_nutrition_plan()
        plan = NutritionPlanVersion(goal="maintain", reason={"code": "coach"}, intensity=None,
            daily_activity="mostly_sitting", targets=json.loads(active["targets_json"]),
            author="Coach", provenance="coach", authority_assignment_id="assignment")
        with ledger.ledger_transaction():
            ledger.save_nutrition_plan(plan)
        before = json.loads(ledger.get_active_nutrition_plan()["meals_json"])
        with ledger.ledger_transaction():
            ledger.save_nutrition_plan(replace(plan, targets={**plan.targets, "calories": plan.targets["calories"] + 100}))
        after = json.loads(ledger.get_active_nutrition_plan()["meals_json"])
        assert after["variants"] == before["variants"] and after["targets_changed"]
        assert nutrition.coach_read(ledger, today, "assignment")["meals_targets_changed"]
    monkeypatch.setattr(db, "get_active_assignment_for_player", lambda _account: {"assignment_id": "assignment"})
    assert client.post("/nutrition/meals/enable", headers=headers).status_code == 403
    assert client.post("/nutrition/meals/disable", headers=headers).status_code == 403
    meal_state = client.get("/nutrition/meals", headers=headers).json()
    assert meal_state["targets_changed"]
    assert meal_state["targets"]["calories"] == plan.targets["calories"] + 100


def test_lazy_v60_adds_meals_without_rewriting_existing_versions(tmp_path):
    with sqlite3.connect(":memory:") as connection:
        connection.execute("CREATE TABLE nutrition_plan_versions(id INTEGER PRIMARY KEY, targets_json TEXT)")
        connection.execute("INSERT INTO nutrition_plan_versions VALUES(1,'{\"calories\":2000}')")
        set_ledger_schema_version(connection, 59)
        connection.commit()
        apply_lazy_migrations(
            connection, "meal-player", tmp_path / "users", tmp_path / "backups", target_version=60
        )
        assert connection.execute("SELECT targets_json, meals_json FROM nutrition_plan_versions").fetchone() == ('{"calories":2000}', None)


def test_day_gap_note_and_limits_survive_enable_and_http_read(meals_api):
    client, db, headers, _today = meals_api
    # A fixed, deliberately undersized day has no feasible alternative.
    with db.catalog_locked() as connection:
        connection.execute("UPDATE foods SET min_grams=100, max_grams=100 WHERE id IN ('protein','alternative','carb')")
        connection.execute("UPDATE foods SET min_grams=5, max_grams=5 WHERE id='fat'")
        connection.commit()
    plan = _enable(client, headers)
    assert set(plan["gap_note"]) == {"en", "ar"}
    assert "under" in plan["gap_note"]["en"]
    assert "أضف وجبة خفيفة أو حصة أكبر" in plan["gap_note"]["ar"]
    assert client.get("/nutrition/meals", headers=headers).json()["gap_note"] == plan["gap_note"]
    assert all([food["grams"] for food in meal["foods"]] == [100, 100, 5] for meal in plan["meals"])
