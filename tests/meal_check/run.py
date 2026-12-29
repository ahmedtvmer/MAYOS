"""Builds every made-up Player's meals, several at a time (#1259)."""

from __future__ import annotations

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


def _open_kitchen(catalog: Path, folder: Path) -> None:
    global _kitchen
    from tests.meal_check.kitchen import Kitchen

    # Runs before Python waits for the helpers, which would never end.
    util.Finalize(None, _stop_helpers, exitpriority=100)
    _kitchen = Kitchen(catalog, Path(mkdtemp(dir=folder)) / "mayos")


def _cook(player: MealPlayer) -> dict:
    started = time.perf_counter()
    try:
        built = _kitchen.plans(player)
    except Exception as error:  # noqa: BLE001 - one Player's failure must not hide the others
        built = {"player": player.id, "error": f"{type(error).__name__}: {error}"[:500]}
    return {**built, "seconds": round(time.perf_counter() - started, 2), "began": time.time() - (time.perf_counter() - started)}


def build_all(players: Sequence[MealPlayer], folder: Path, processes: int = 3) -> list[dict]:
    """The meals of ``players``, in the same order."""
    from tests.meal_check.kitchen import build_catalog

    catalog = build_catalog(folder / "catalog")
    pool = ProcessPoolExecutor(
        processes, mp_context=get_context("spawn"), initializer=_open_kitchen, initargs=(catalog, folder),
    )
    with pool:
        return list(pool.map(_cook, players))
