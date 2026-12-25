"""Runs the Player check: made-up Players talk to MAYOS and use the app (#1154).

    python scripts/player_check.py                       # everything
    python scripts/player_check.py --show all            # also print the conversations that passed
    python scripts/player_check.py --only cheapest-claim # one conversation or journey while fixing it

Exits 0 only when every conversation and journey passed. ``--only`` never
counts as a passed check: release-runner needs the whole run.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEST_FILE = "tests/test_player_check.py"


@dataclass(frozen=True)
class Case:
    name: str
    result: str  # "passed", "failed" or "skipped"
    message: str = ""
    transcript: str = ""
    note: str = ""


def read_cases(report: Path) -> list[Case]:
    cases = []
    for node in ET.parse(report).getroot().iter("testcase"):
        properties = {item.get("name"): item.get("value") or "" for item in node.iter("property")}
        failure = next((child for child in node if child.tag in ("failure", "error")), None)
        skipped = node.find("skipped") is not None
        named = re.search(r"\[(.+)\]$", node.get("name") or "")
        cases.append(Case(
            name=named[1] if named else node.get("name") or "",
            result="failed" if failure is not None else "skipped" if skipped else "passed",
            message=(failure.get("message") or failure.text or "").strip() if failure is not None else "",
            transcript=properties.get("rr_transcript", ""),
            note=properties.get("rr_note", ""),
        ))
    return cases


def summarize(cases: list[Case], *, whole_run: bool, show_all: bool) -> tuple[str, bool]:
    """The readable result, and whether the check passed."""
    lines = []
    for case in cases:
        if case.name == "test_result":
            continue
        if case.transcript and (show_all or case.result == "failed"):
            lines += [case.transcript, ""]
        lines.append(f"{case.result.upper():7} {case.name}")
        if case.result == "failed":
            lines += [f"        {case.message}", ""]
    note = next((case.note for case in cases if case.note), "")
    failed = [case for case in cases if case.result == "failed"]
    ran = [case for case in cases if case.result == "passed"]
    skipped = sum(case.result == "skipped" for case in cases)
    if whole_run:
        passed = bool(note) and not failed
        ending = note if passed else f"{len([c for c in failed if c.name != 'test_result'])} failed, {skipped} skipped"
    else:
        passed = bool(ran) and not failed
        ending = f"{len(ran)} passed, {len(failed)} failed, {skipped} skipped. Only part of the check ran."
    lines += ["", f"{'PASS' if passed else 'FAIL'}: {ending}"]
    return "\n".join(lines), passed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the Player check on this copy of MAYOS.")
    parser.add_argument("--only", metavar="NAME", help="one conversation or journey")
    parser.add_argument("--show", choices=("failed", "all"), default="failed", help="which conversations to print")
    parser.add_argument("--out", type=Path, help="also write the result to this file")
    options = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "report.xml"
        command = [sys.executable, "-m", "pytest", TEST_FILE, "-q", "--tb=short", f"--junitxml={report}"]
        if options.only:
            command += ["-k", f"[{options.only}]"]
        run = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        cases = read_cases(report) if report.is_file() else []
    if not cases:
        print(run.stdout[-3000:], run.stderr[-3000:], "FAIL: the Player check did not run", sep="\n")
        return 1
    text, passed = summarize(cases, whole_run=not options.only, show_all=options.show == "all")
    print(text)
    if options.out:
        options.out.write_text(text + "\n", encoding="utf-8")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
