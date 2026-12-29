"""Builds every made-up Player's meals, several at a time (#1259)."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import active_children, get_context, util
from pathlib import Path
from tempfile import mkdtemp

from tests.meal_check.players import MealPlayer

_kitchen = None


def _stop_helpers() -> None:
    """MAYOS builds meals in helper processes that wait for more work forever."""
    for helper in active_children():
        helper.terminate()


def _open_kitchen(catalog: Path, folder: Path, catalog_ready) -> None:
    global _kitchen
    from tests.meal_check.kitchen import Kitchen, load_mayos

    # Runs before Python waits for the helpers, which would never end.
    util.Finalize(None, _stop_helpers, exitpriority=100)
    load_mayos()
    catalog_ready.wait()
    _kitchen = Kitchen(catalog, Path(mkdtemp(dir=folder)) / "mayos")


def _cook(player: MealPlayer) -> dict:
    started = time.perf_counter()
    try:
        built = _kitchen.plans(player)
    except Exception as error:  # noqa: BLE001 - one Player's failure must not hide the others
        built = {"player": player.id, "error": f"{type(error).__name__}: {error}"[:500]}
    return {**built, "seconds": round(time.perf_counter() - started, 2)}


def build_all(players: Sequence[MealPlayer], folder: Path, processes: int = 3) -> list[dict]:
    """The meals of ``players``, in the same order. The slow ones start first."""
    from tests.meal_check.kitchen import build_catalog, food_values

    food_values()
    context = get_context("spawn")
    catalog_ready = context.Event()
    pool = ProcessPoolExecutor(
        processes, mp_context=context, initializer=_open_kitchen,
        initargs=(folder / "catalog" / "catalog.db", folder, catalog_ready),
    )
    with pool:
        slow_first = sorted(players, key=lambda player: not player.low_budget)
        cooking = {player.id: pool.submit(_cook, player) for player in slow_first}
        try:
            build_catalog(folder / "catalog")
        finally:
            catalog_ready.set()
        return [cooking[player.id].result() for player in players]


def fingerprint(built: Sequence[dict]) -> str:
    """The same for two runs only when every Player got the same foods and grams."""
    plans = [
        (item["player"], build, day_type, day["status"],
         [(meal["slot"], [(str(food["id"]), food["grams"]) for food in meal["foods"]]) for meal in day["meals"]])
        for item in built for build in ("normal", "low_budget")
        for day_type, day in (item.get(build) or {}).items()
    ]
    return hashlib.sha256(json.dumps(plans).encode()).hexdigest()[:12]
