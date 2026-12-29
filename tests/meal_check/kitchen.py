"""Builds a made-up Player's meals through the real API, on temporary data (#1259)."""

from __future__ import annotations

import csv
import os
import shutil
from concurrent.futures import Executor, Future
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from tests.meal_check.players import DOCTOR_CONDITIONS, WEEKDAYS, MealPlayer

#: The folder with the food values every production release installs from. Read only.
INPUTS_ENV = "MAYOS_FOOD_INPUTS"
#: The real library has over 13,000 foods and the repository's sample about a hundred.
MIN_REAL_FOODS = 5000
DAY_TYPES = ("training_day", "rest_day")
#: The onboarding answer for each goal; the first eating plan follows it at a moderate pace.
GOAL_ANSWERS = {"lose": "lose_fat", "gain": "build_muscle", "maintain": "stay_fit"}


class FoodValuesMissing(RuntimeError):
    """The real food values can't be read. The sample is never used instead."""


def food_values() -> tuple[Path, Path]:
    """The real food and portion files."""
    folder = os.getenv(INPUTS_ENV, "").strip()
    if not folder:
        raise FoodValuesMissing(f"Set {INPUTS_ENV} to the folder with production's food values.")
    paths = Path(folder, "food_library.csv"), Path(folder, "food_portions.csv")
    for path in paths:
        try:
            with path.open(newline="", encoding="utf-8") as stream:
                rows = sum(1 for _ in csv.reader(stream))
        except OSError as error:
            raise FoodValuesMissing(f"Production's {path.name} can't be read: {error.strerror}.") from None
        if rows < MIN_REAL_FOODS:
            raise FoodValuesMissing(f"{path.name} has only {rows} rows, so it isn't production's file.")
    return paths


def build_catalog(folder: Path) -> None:
    """A catalog with the real food values, and this version's own foods, prices and rules."""
    from database.food_library.seeding import FoodLibraryPaths, seed_food_library
    from tests.catalog import close_catalog_store, create_catalog_store

    foods, portions = food_values()
    store = create_catalog_store(folder)
    try:
        with store.catalog_locked() as connection:
            seed_food_library(connection, FoodLibraryPaths(foods=foods, portions=portions))
        busy = store.catalog_conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]
        if busy:
            raise RuntimeError("The catalog was still in use.")
    finally:
        close_catalog_store(store)


class _SearchHere(Executor):
    """Runs a meal search at once, in this process.

    MAYOS gives each search to a helper process, so that other Players don't wait.
    Here nobody else waits, and copying every request to a helper only takes time.
    """

    def submit(self, function, /, *args, **kwargs) -> Future:
        future: Future = Future()
        try:
            future.set_result(function(*args, **kwargs))
        except Exception as error:  # noqa: BLE001 - handed to the caller, as a helper would
            future.set_exception(error)
        return future


def load_mayos() -> None:
    """Loading the app takes seconds; nothing it does here needs the catalog."""
    os.environ.update(
        SKIP_LLM_LOAD="true", TESTING="1", JWT_SECRET="meal-check-secret-0123456789abcdef",
        OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1",
    )
    import svc.app  # noqa: F401
    from core import meal_execution
    from database import sqlite_connection

    class TemporaryConnection(sqlite_connection.TimedConnection):
        """Doesn't wait for the disk after each request; a power cut may lose this data."""

        def execute(self, sql, *args):
            if sql.startswith("PRAGMA synchronous"):
                sql = "PRAGMA synchronous = OFF;"
            return super().execute(sql, *args)

    sqlite_connection.TimedConnection = TemporaryConnection
    meal_execution._generation_pool = _SearchHere()
    meal_execution._cheapest_pools = dict.fromkeys((True, False), _SearchHere())


def _no_meals_yet():
    """Saves an eating plan without building its meals, for a plan that is replaced at once."""

    def no_meals(ledger, plan, state, today) -> None:
        state.update(meals_enabled=True, meals_targets_changed=False, meals=[])

    return patch.multiple(
        "service.nutrition", _read_plan_meals=no_meals, materialize_plan_meals=lambda ledger, plan, day_type: plan,
    )


class Kitchen:
    """One copy of MAYOS on temporary data. Each process has its own."""

    def __init__(self, catalog: Path, folder: Path) -> None:
        from fastapi.testclient import TestClient

        from database.database_manager import DatabaseManager
        from database.food_library import seeding
        from service import auth, low_budget
        from svc.app import create_app
        from svc.dependencies import get_db

        # The catalog is ready. Start-up must not look for other food files.
        seeding.shipped_food_library_paths = lambda: None
        # The budget screen's lowest costs are searched after the answer has gone. No meal
        # uses them, and here they would take the time of the next Players.
        low_budget._background.ask = lambda name, searches: {"state": "running", "costs": {}}
        # Protecting a password takes 0.4 seconds on purpose, and nobody signs in here again.
        auth.hash_password = lambda password: "nobody-signs-in"
        folder.mkdir(parents=True)
        shutil.copyfile(catalog, folder / "catalog.db")
        self.store = DatabaseManager(
            catalog_path=folder / "catalog.db", ledgers_dir=folder / "users", backups_dir=folder / "backups",
        )
        app = create_app()
        app.dependency_overrides[get_db] = lambda: self.store
        self._client = TestClient(app)
        self._headers: dict[str, str] = {}

    def _call(self, method: str, path: str, expected: int = 200, **json) -> dict:
        response = self._client.request(method, path, headers=self._headers, json=json or None)
        if response.status_code != expected:
            raise RuntimeError(f"{method} {path} answered {response.status_code}: {response.text[:300]}")
        return response.json() if response.content else {}

    def _move_in(self, player: MealPlayer) -> None:
        from svc.rate_limit import limiter

        limiter._storage.reset()
        self._headers = {}
        created = self._call(
            "POST", "/auth/register", 201, accept_privacy_policy=True,
            trainee_id=player.id.replace("_", "-"), password="made-up-horse-1",
        )
        self._headers = {"Authorization": f"Bearer {created['access_token']}"}
        account = self.store.get_active_account_by_username(player.id.replace("_", "-"))
        # What onboarding and the chat save. Everything about food goes through the API.
        with self.store.open_ledger(account["ledger_id"]) as ledger:
            ledger.upsert_player_profile({
                "age": player.age, "height_cm": player.height_cm, "weight_kg": player.weight_kg,
                "gender": player.sex, "weekly_frequency": player.training_days,
                "current_goal": GOAL_ANSWERS[player.goal],
            })
            ledger.append_training_schedule(
                ledger.ledger_id, list(WEEKDAYS[player.training_days]), "UTC",
                "2025-01-01", "2025-01-01T00:00:00+00:00",
            )
            for condition in player.conditions:
                if condition in DOCTOR_CONDITIONS:
                    ledger.upsert_health_condition(
                        condition, status="saved", offer_id=None, step=None, language="en",
                        doctor_protein_g=player.doctor_protein_g,
                    )

    def plans(self, player: MealPlayer) -> dict:
        """The Player's meals as the app receives them: normal, then with Low budget on."""
        self._move_in(player)
        self._call("PUT", "/nutrition/meal-setup", meal_count=player.meals, training_time=player.training_time,
                   restrictions={
                       "allergies": list(player.allergies), "dislikes": [],
                       "vegetarian": player.diet != "everything", "vegan": player.diet == "vegan",
                   })
        screening = {
            "pregnant_or_breastfeeding": False, "medical_condition": False, "eating_disorder": False,
            "conditions": list(player.conditions),
        }
        changes_pace = player.goal != "maintain" and player.pace != "moderate"
        with _no_meals_yet() if changes_pace else nullcontext():
            state = self._call("POST", "/nutrition/setup", sex=player.sex, sex_confirmed=True,
                               daily_activity=player.activity, screening=screening)
        if changes_pace:
            answers = {key: value for key, value in screening.items() if key != "conditions"}
            state = self._call("PUT", "/nutrition/goal", goal=player.goal, intensity=player.pace, screening=answers)
        if state.get("goal") != player.goal:
            raise RuntimeError(f"The eating plan is {state['state']} with the goal {state.get('goal')}.")
        built = {"player": player.id, "state": state["state"]}
        if player.weekly_budget is not None:
            built["budget"] = self._budget("/nutrition/budget", weekly_budget_egp=player.weekly_budget)
        built["normal"] = self._days()
        if player.low_budget:
            built["low_budget_state"] = self._budget("/nutrition/budget/low", enabled=True)
            built["low_budget"] = self._days()
        return built

    def _budget(self, path: str, **body) -> dict:
        response = self._client.put(path, headers=self._headers, json=body)
        if response.status_code not in (200, 409):
            raise RuntimeError(f"PUT {path} answered {response.status_code}: {response.text[:300]}")
        return response.json()

    def _days(self) -> dict:
        today = datetime.now(UTC).date().isoformat()
        days = {}
        for day_type in DAY_TYPES:
            days[day_type] = self._call("PUT", "/nutrition/day-type", date=today, day_type=day_type)
        return days
