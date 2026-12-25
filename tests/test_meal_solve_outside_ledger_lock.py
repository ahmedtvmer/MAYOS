"""A slow meal solve must not hold the Player's ledger write lock (MAYOS-API-STAGING-4 and -5)."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import date
from pathlib import Path

import pytest

from core.meal_generator import MealGenerationInput
from database.database_manager import DatabaseManager
from database.ledger import nutrition_meals
from database.ledger.nutrition import NutritionPlanVersion
from service import nutrition

LEDGER_ID = "meal-lock-player"
TARGETS = {"calories": 2000, "protein_g": 120, "carbs_g": 220, "fat_g": 60}
SETUP = {
    "meal_count": 3, "training_time": "evening",
    "restrictions": {"allergies": [], "dislikes": [], "vegetarian": False},
}
WAIT_SECONDS = 5


class _SlowSolver:
    """Stands in for the meal builder: reports that it started, then waits to be released."""

    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()

    def __call__(self, request, _key):
        self.started.set()
        assert self.release.wait(timeout=WAIT_SECONDS)
        return {
            "status": "ready", "meals": [], "totals": {}, "gap_note": None,
            "solved_for": request.targets["calories"],
        }


@pytest.fixture
def store(tmp_path: Path):
    db = DatabaseManager(
        catalog_path=tmp_path / "catalog.db",
        ledgers_dir=tmp_path / "users",
        backups_dir=tmp_path / "backups",
    )
    try:
        yield db
    finally:
        db.catalog_conn.close()


@pytest.fixture
def solver(monkeypatch):
    slow = _SlowSolver()
    monkeypatch.setattr(nutrition_meals, "generate_meals_bounded", slow)
    yield slow
    slow.release.set()


@pytest.fixture
def solving(store, solver):
    """Start a Nutrition read's meal save on its own handle and wait until it is solving."""
    pool = ThreadPoolExecutor(max_workers=1)

    def materialize():
        with store.open_ledger(LEDGER_ID) as ledger:
            plan = nutrition_meals.materialize_plan_meals(
                ledger, ledger.get_active_nutrition_plan(), "training_day",
            )
            return dict(plan)

    def start():
        future = pool.submit(materialize)
        assert solver.started.wait(timeout=WAIT_SECONDS)
        return future

    yield start
    solver.release.set()
    pool.shutdown()


def _pinned_meals(targets):
    return {
        "enabled": True, "variants": {}, "swaps": {}, "targets_changed": False,
        "generation_requests": {
            day_type: asdict(MealGenerationInput(
                targets=targets, setup=SETUP, training_day=day_type == "training_day", staples=[],
            ))
            for day_type in ("training_day", "rest_day")
        },
    }


def _save_plan(ledger, targets=TARGETS, *, pinned=True):
    with ledger.ledger_transaction():
        return ledger.save_nutrition_plan(NutritionPlanVersion(
            "maintain", {"code": "test"}, None, "mostly_sitting", targets,
            meals=_pinned_meals(targets) if pinned else {},
        ))


def _second_request(store):
    ledger = store.open_ledger(LEDGER_ID)
    ledger.conn.execute("PRAGMA busy_timeout = 200")
    return ledger


def _saved_variants(plan):
    return json.loads(plan["meals_json"]).get("variants", {})


def _plan_count(ledger):
    return ledger.conn.execute("SELECT COUNT(*) FROM nutrition_plan_versions").fetchone()[0]


def test_another_request_can_write_while_meals_are_being_solved(store, solver, solving):
    with _second_request(store) as other:
        original_id = _save_plan(other)
        read = solving()

        # What the training status read does first (service/xp.py ensure_xp_current).
        with other.ledger_transaction():
            pass
        solver.release.set()

        saved = read.result(timeout=WAIT_SECONDS)
        assert saved["id"] > original_id
        assert _saved_variants(saved)["training_day"]["solved_for"] == TARGETS["calories"]


def test_a_plan_saved_during_the_solve_is_not_overwritten(store, solver, solving):
    new_targets = {**TARGETS, "calories": 1700}
    with _second_request(store) as other:
        _save_plan(other)
        read = solving()
        new_id = _save_plan(other, new_targets)
        solver.release.set()

        returned = read.result(timeout=WAIT_SECONDS)
        active = other.get_active_nutrition_plan()
        assert returned["id"] == active["id"] == new_id
        assert json.loads(active["targets_json"]) == new_targets
        assert _saved_variants(active) == {}


@pytest.mark.parametrize("change", ["meal_setup", "low_budget"])
def test_unpinned_meals_are_not_saved_when_their_inputs_change_during_the_solve(store, solver, solving, change):
    """A plan without pinned inputs reads them live, so the plan id alone does not show a change."""
    with _second_request(store) as other:
        plan_id = _save_plan(other, pinned=False)
        read = solving()
        with other.ledger_transaction():
            if change == "meal_setup":
                other.save_meal_setup({**SETUP, "meal_count": 5})
            else:
                other.save_nutrition_budget(weekly_budget_egp=500, low_budget=True)
        solver.release.set()

        assert read.result(timeout=WAIT_SECONDS)["id"] == plan_id
        assert other.get_active_nutrition_plan()["id"] == plan_id


def test_unpinned_meals_are_saved_when_nothing_changes_during_the_solve(store, solver, solving):
    with _second_request(store) as other:
        plan_id = _save_plan(other, pinned=False)
        read = solving()
        solver.release.set()

        saved = read.result(timeout=WAIT_SECONDS)
        assert saved["id"] > plan_id
        assert set(_saved_variants(saved)) == {"training_day"}


def test_meals_are_not_saved_when_a_health_condition_blocks_targets_during_the_solve(store, solver, solving):
    with _second_request(store) as other:
        plan_id = _save_plan(other)
        read = solving()
        other.upsert_health_condition("kidney_failure", status="saved")  # no doctor's number yet
        solver.release.set()

        assert read.result(timeout=WAIT_SECONDS)["id"] == plan_id
        assert _plan_count(other) == 1


@pytest.mark.parametrize("change", ["no_doctor_number", "plan_above_doctor_number", "new_plan_within_doctor_number"])
def test_a_health_answer_during_the_solve_is_followed_by_that_same_read(store, solver, change):
    """The response itself must not show targets that were blocked while its meals were being built."""

    def read():
        with store.open_ledger(LEDGER_ID) as ledger:
            return nutrition.read(ledger, today=date.today())

    with _second_request(store) as other, ThreadPoolExecutor(max_workers=1) as pool:
        _save_plan(other)
        response = pool.submit(read)
        try:
            assert solver.started.wait(timeout=WAIT_SECONDS)
            doctor_protein_g = None if change == "no_doctor_number" else 60
            other.upsert_health_condition("kidney_failure", status="saved", doctor_protein_g=doctor_protein_g)
            if change == "new_plan_within_doctor_number":
                _save_plan(other, {**TARGETS, "protein_g": 60})
        finally:
            solver.release.set()
        state = response.result(timeout=WAIT_SECONDS)

    if change == "new_plan_within_doctor_number":
        assert state["state"] == "ready"
        assert state["targets"]["protein_g"] == 60
    else:
        assert state["state"] == "blocked"
        assert state["targets"] is None
        assert not state.get("meals")


def test_two_reads_at_once_save_the_solved_meals_once(store, solver, solving):
    with _second_request(store) as other:
        _save_plan(other)
        read = solving()
        solver.release.set()
        second = nutrition_meals.materialize_plan_meals(
            other, other.get_active_nutrition_plan(), "training_day",
        )

        assert read.result(timeout=WAIT_SECONDS)["id"] == second["id"]
        assert _plan_count(other) == 2
