"""The Meal check (#1258): meal plans for about 300 made-up Players.

Only ``scripts/meal_check.py`` and release-runner run it: it needs production's
food values, which are not in this repository.
"""

from __future__ import annotations

import os
import time

import pytest

from tests.meal_check.players import PLAYERS
from tests.meal_check.run import build_all

pytestmark = pytest.mark.skipif(
    os.getenv("MEAL_CHECK") != "1", reason="run it with scripts/meal_check.py",
)


def test_result(tmp_path, record_property):
    every = int(os.getenv("MEAL_CHECK_EVERY", "9"))
    players = PLAYERS[::every]
    started = time.perf_counter()
    wall = time.time()
    built = build_all(players, tmp_path)
    minutes = (time.perf_counter() - started) / 60
    record_property("rr_note", f"Meal check: {len(built)} Players in {minutes:.1f} minutes")
    record_property("rr_note", "first after %.0f s; %s" % (
        min(i["began"] for i in built) - wall,
        " ".join(f"{i['player']}:{i.get('normal_seconds')}/{i['seconds']}" for i in built))[:490])
    record_property("rr_note", "normal %.0f all %.0f" % (
        sum(i.get("normal_seconds", 0) for i in built), sum(i["seconds"] for i in built)))
    errors = [f"{item['player']}: {item['error']}" for item in built if "error" in item]
    slowest = sorted(built, key=lambda item: -item["seconds"])[:5]
    states: dict[str, int] = {}
    for item in built:
        for build in ("normal", "low_budget"):
            for day_type, day in (item.get(build) or {}).items():
                key = f"{build} {day_type} {day['status']}"
                states[key] = states.get(key, 0) + 1
    print("alone", [(i["player"], i.get("normal_seconds"), i["seconds"]) for i in built])
    print(f"\n{len(built)} Players in {minutes:.1f} minutes; {sum(i['seconds'] for i in built) / len(built):.1f} s each")
    print("slowest:", [(item["player"], item["seconds"]) for item in slowest])
    print(states, "normal seconds", sum(item.get("normal_seconds", 0) for item in built),
          "all seconds", sum(item["seconds"] for item in built))
    print("\n".join(errors[:10]))
    record_property("rr_transcript", f"{states}; slowest {[(i['player'], i['seconds']) for i in slowest]}")
    assert not errors, f"{len(errors)} Players got no answer: {errors[0]}"
