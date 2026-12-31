"""Run CPU-heavy meal search outside the request process's GIL."""

import multiprocessing
import os
from collections import OrderedDict
from concurrent.futures import Future, ProcessPoolExecutor
from copy import deepcopy
from threading import Lock

from core.meal_generator import MealGenerationInput, generate_meals, list_budget_days

_CACHE_LIMIT = 128
_generation_pool = ProcessPoolExecutor(
    max_workers=1, mp_context=multiprocessing.get_context("spawn"),
)


def _give_way():
    """Let requests and normal meals have the CPU first (#1240)."""
    if hasattr(os, "nice"):
        os.nice(10)


# The cheapest-plan search (#1192) takes several times longer than the normal
# one, so it never holds up another Player's meals. Training days and rest days
# each have a process, which remembers its searches for the next budget (#1245).
_cheapest_pools = {
    training_day: ProcessPoolExecutor(
        max_workers=1, mp_context=multiprocessing.get_context("spawn"), initializer=_give_way,
    )
    for training_day in (True, False)
}
_generation_lock = Lock()
_in_flight: dict[str, Future] = {}
_completed: OrderedDict[str, dict] = OrderedDict()


def _generation_finished(key, future):
    with _generation_lock:
        if _in_flight.get(key) is future:
            del _in_flight[key]
        if future.cancelled() or future.exception() is not None:
            return
        _completed[key] = deepcopy(future.result())
        _completed.move_to_end(key)
        while len(_completed) > _CACHE_LIMIT:
            _completed.popitem(last=False)


def generate_meals_bounded(request: MealGenerationInput, key: str):
    return _answer(_start(generate_meals, request, key))


def generate_days_bounded(solves: dict[str, tuple[MealGenerationInput, str]]) -> dict[str, dict]:
    """The meals of several days, searched side by side."""
    return _side_by_side(generate_meals, solves)


def list_budget_days_bounded(solves: dict[str, tuple[MealGenerationInput, str]]) -> dict[str, list]:
    """The days a weekly budget can choose from (#1245); each search runs once per key."""
    return _side_by_side(
        list_budget_days, {name: (request, f"budget-days:{key}") for name, (request, key) in solves.items()},
    )


def generate_choices_bounded(solves: list[tuple[MealGenerationInput, str]]) -> None:
    """Search Low budget choices for one day on both processes, so each is found ready (#1264)."""
    pools = list(_cheapest_pools.values())
    started = [
        _start(generate_meals, request, key, pool=pools[index % len(pools)])
        for index, (request, key) in enumerate(solves)
    ]
    for future in started:
        _answer(future)


def _side_by_side(function, solves):
    started = {name: _start(function, request, key) for name, (request, key) in solves.items()}
    return {name: _answer(future) for name, future in started.items()}


def _answer(future: Future):
    return deepcopy(future.result())


def _start(function, request: MealGenerationInput, key: str, *, pool=None) -> Future:
    """The running or finished search for ``key``, started when there is none."""
    with _generation_lock:
        if key in _completed:
            _completed.move_to_end(key)
            known: Future = Future()
            known.set_result(_completed[key])
            return known
        future = _in_flight.get(key)
        if future is not None:
            return future
        if pool is None:
            pool = _generation_pool if request.food_prices is None else _cheapest_pools[bool(request.training_day)]
        future = pool.submit(function, request)
        _in_flight[key] = future
    future.add_done_callback(lambda completed: _generation_finished(key, completed))
    return future
