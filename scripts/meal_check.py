"""Runs the Meal check: builds the meals of about 270 made-up Players (#1258).

    MAYOS_FOOD_INPUTS=<folder> python scripts/meal_check.py

The folder holds production's food_library.csv and food_portions.csv. It is only
read. Exits 0 only when the check passed.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.player_check import read_cases, summarize  # noqa: E402

TEST_FILE = "tests/test_meal_check.py"


def main() -> int:
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "report.xml"
        run = subprocess.run(
            [sys.executable, "-m", "pytest", TEST_FILE, "-q", "--tb=short", f"--junitxml={report}"],
            cwd=ROOT, env={**os.environ, "MEAL_CHECK": "1"},
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        cases = read_cases(report) if report.is_file() else []
    if not cases:
        print(run.stdout[-3000:], run.stderr[-3000:], "FAIL: the Meal check did not run", sep="\n")
        return 1
    text, passed = summarize(cases, whole_run=True, show_all=True)
    print(next((case.transcript for case in cases if case.transcript), ""), *(c.message for c in cases if c.message), text, sep="\n")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
