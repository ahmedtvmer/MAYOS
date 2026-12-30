"""The Meal check (#1258): meal plans for about 270 made-up Players.

Only ``scripts/meal_check.py`` and release-runner run it: it needs production's
food values, which are not in this repository.
"""

from __future__ import annotations

import os
import time
from collections import Counter

import pytest

from tests.meal_check.players import PLAYERS
from tests.meal_check.run import build_all, fingerprint

pytestmark = pytest.mark.skipif(
    os.getenv("MEAL_CHECK") != "1", reason="run it with scripts/meal_check.py",
)


def test_result(tmp_path, record_property):
    started = time.perf_counter()
    built = build_all(PLAYERS, tmp_path)
    minutes = (time.perf_counter() - started) / 60
    errors = [f"{item['player']}: {item['error']}" for item in built if "error" in item]
    days = Counter(
        day["status"] for item in built for build in ("normal", "low_budget")
        for day in (item.get(build) or {}).values()
    )
    record_property("rr_note", (
        f"{len(built)} Players in {minutes:.1f} minutes. Days: "
        + ", ".join(f"{count} {status}" for status, count in sorted(days.items()))
        + f". Plans {fingerprint(built)}."
    ))
    refused = sorted({
        f"{item['player']} ({build}, {day_type}): {day['status']}, {day.get('reason')}"
        for item in built for build in ("normal", "low_budget")
        for day_type, day in (item.get(build) or {}).items() if day["status"] != "ready"
    })
    record_property("rr_transcript", "\n".join(["Days without meals:", *refused]))
    assert not errors, f"{len(errors)} Players got no answer: " + "; ".join(errors[:5])
