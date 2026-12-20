"""Merges a pull request only after its fast checks pass (#1081).

    python scripts/merge_pr.py 1094            # squash
    python scripts/merge_pr.py 1094 --merge    # merge commit, for a batch

Waits for the image test, Mobile Tests and Lint on the exact head commit. The
long Python job is not waited for, because the server suite is its agreed gate,
but a red result there stops the merge.
"""

import argparse
import json
import subprocess
import sys
import time
from collections.abc import Callable
from typing import Any

REPOSITORY = "ahmedtvmer/MAYOS"
REQUIRED = ("Production Image Smoke Test", "Mobile Tests", "Lint")
NEVER_RED = ("Unit, Concurrency & Telemetry Tests",)


class MergeRefused(Exception):
    """The pull request must not be merged now."""


def _gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def check_state(runs: list[dict[str, Any]], name: str) -> str:
    """``missing``, ``pending``, ``red`` or ``green`` over every run with this name."""
    named = [run for run in runs if run.get("name") == name]
    if not named:
        return "missing"
    finished = [run for run in named if run.get("status") == "COMPLETED"]
    if any(run.get("conclusion") != "SUCCESS" for run in finished):
        return "red"
    return "green" if len(finished) == len(named) else "pending"


def wait_and_merge(
    number: int,
    *,
    method: str = "squash",
    timeout_seconds: float = 1800,
    poll_seconds: float = 15,
    gh: Callable[..., str] = _gh,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> str:
    deadline = clock() + timeout_seconds
    head = None
    while True:
        pull = json.loads(gh(
            "pr", "view", str(number), "--repo", REPOSITORY,
            "--json", "state,isDraft,baseRefName,headRefOid,statusCheckRollup",
        ))
        if pull["state"] != "OPEN" or pull["isDraft"] or pull["baseRefName"] != "master":
            raise MergeRefused("The pull request must be open, not a draft, and target master.")
        head = head or pull["headRefOid"]
        if pull["headRefOid"] != head:
            raise MergeRefused("The head commit changed while waiting. Review it, then start again.")
        runs = pull["statusCheckRollup"] or []
        states = {name: check_state(runs, name) for name in REQUIRED}
        red = [name for name, state in states.items() if state == "red"]
        red += [name for name in NEVER_RED if check_state(runs, name) == "red"]
        if red:
            raise MergeRefused(f"Red checks: {', '.join(red)}.")
        waiting = [f"{name} ({state})" for name, state in states.items() if state != "green"]
        if not waiting:
            break
        if clock() >= deadline:
            raise MergeRefused(f"Timed out waiting for: {', '.join(waiting)}.")
        sleep(poll_seconds)
    gh("pr", "merge", str(number), "--repo", REPOSITORY, "--admin", f"--{method}",
       "--match-head-commit", head)
    return head


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("number", type=int)
    parser.add_argument("--merge", action="store_true", help="use a merge commit instead of a squash")
    parser.add_argument("--timeout-minutes", type=float, default=30)
    args = parser.parse_args(argv)
    try:
        head = wait_and_merge(
            args.number, method="merge" if args.merge else "squash",
            timeout_seconds=args.timeout_minutes * 60,
        )
    except MergeRefused as refusal:
        print(f"Not merged: {refusal}")
        return 1
    print(f"Merged #{args.number} at {head[:12]}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
