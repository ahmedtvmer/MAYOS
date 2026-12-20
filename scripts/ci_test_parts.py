"""Split pytest test files into balanced CI parts using measured timings.

Standard library only so CI can run this before installing project dependencies
or in minimal verification jobs.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import statistics
import sys
import xml.etree.ElementTree as ET

DEFAULT_TESTS_DIR = Path("tests")
DEFAULT_TIMINGS_PATH = Path("tests/ci_timings.json")

# Mirrors pytest's default norecursedirs so discovery matches `pytest tests/`.
_IGNORED_DIR_NAMES = frozenset(
    {
        "__pycache__",
        "_darcs",
        "build",
        "CVS",
        "dist",
        "node_modules",
        "venv",
        "{arch}",
    }
)

_COLLECTED_RE = re.compile(r"\b(\d+)\s+tests?\s+collected\b")
_NO_TESTS_RE = re.compile(r"\bno\s+tests?\s+collected\b")


def _is_ignored_dir(name: str) -> bool:
    return name.startswith(".") or name in _IGNORED_DIR_NAMES or name.endswith(".egg")


def _is_test_file_name(name: str) -> bool:
    return name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))


def discover_test_files(tests_dir: Path = DEFAULT_TESTS_DIR) -> list[str]:
    """Return sorted POSIX paths of test files pytest collects under ``tests_dir``."""
    if not tests_dir.is_dir():
        return []

    base = tests_dir.parent
    discovered: list[str] = []

    def _walk(directory: Path) -> None:
        for entry in sorted(directory.iterdir(), key=lambda p: p.name):
            if entry.is_dir():
                if not _is_ignored_dir(entry.name):
                    _walk(entry)
            elif entry.is_file() and _is_test_file_name(entry.name):
                discovered.append(entry.relative_to(base).as_posix())

    _walk(tests_dir)
    discovered.sort()
    return discovered


def load_timings(timings_path: Path = DEFAULT_TIMINGS_PATH) -> dict[str, float]:
    """Load per-file durations (seconds) from ``timings_path``."""
    if not timings_path.is_file():
        return {}
    raw = json.loads(timings_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Expected JSON object in {timings_path}")
    timings: dict[str, float] = {}
    for key, value in raw.items():
        if isinstance(value, (int, float)) and value >= 0:
            timings[str(key).replace("\\", "/")] = float(value)
    return timings


def default_weight(timings: dict[str, float]) -> float:
    """Return the median known timing, or 1.0 when no timings are available."""
    if not timings:
        return 1.0
    return float(statistics.median(timings.values()))


def partition_files(
    files: list[str],
    parts: int,
    timings: dict[str, float] | None = None,
) -> list[list[str]]:
    """Split whole files into ``parts`` balanced buckets (heaviest first)."""
    if parts < 1:
        raise ValueError(f"parts must be >= 1, got {parts}")

    known = timings or {}
    fallback = default_weight(known)
    weighted = sorted(
        ((known.get(path, fallback), path) for path in files),
        key=lambda item: (-item[0], item[1]),
    )

    buckets: list[list[str]] = [[] for _ in range(parts)]
    totals: list[float] = [0.0] * parts

    for weight, path in weighted:
        target = min(range(parts), key=lambda idx: (totals[idx], idx))
        buckets[target].append(path)
        totals[target] += weight

    for bucket in buckets:
        bucket.sort()
    return buckets


def verify_partition(expected_files: list[str], buckets: list[list[str]]) -> list[str]:
    """Return error messages unless every expected file appears in exactly one bucket."""
    errors: list[str] = []
    assigned = [path for bucket in buckets for path in bucket]
    counts = Counter(assigned)

    duplicates = sorted(path for path, count in counts.items() if count > 1)
    if duplicates:
        errors.append("Repeated test files: " + ", ".join(duplicates))

    expected_set = set(expected_files)
    assigned_set = set(counts)

    missing = sorted(expected_set - assigned_set)
    if missing:
        errors.append("Missing test files: " + ", ".join(missing))

    extra = sorted(assigned_set - expected_set)
    if extra:
        errors.append("Unexpected test files: " + ", ".join(extra))

    return errors


def _resolve_testcase_file(
    testcase: ET.Element,
    known_files: set[str] | None = None,
) -> str | None:
    file_attr = testcase.get("file")
    if file_attr:
        normalized = file_attr.replace("\\", "/")
        if normalized.endswith(".py"):
            return normalized

    classname = (testcase.get("classname") or "").strip()
    if not classname:
        return None

    segments = classname.split(".")
    if known_files:
        for end in range(len(segments), 0, -1):
            candidate = "/".join(segments[:end]) + ".py"
            if candidate in known_files:
                return candidate

    for idx in range(len(segments) - 1, -1, -1):
        seg = segments[idx]
        if seg.startswith("test_") or seg.endswith("_test"):
            return "/".join(segments[: idx + 1]) + ".py"

    return "/".join(segments) + ".py"


def update_timings_from_junit(
    xml_dir: Path,
    timings_path: Path = DEFAULT_TIMINGS_PATH,
    tests_dir: Path | None = DEFAULT_TESTS_DIR,
) -> dict[str, float]:
    """Rebuild ``timings_path`` from all JUnit XML files under ``xml_dir``."""
    xml_files = sorted(xml_dir.rglob("*.xml"))
    if not xml_files:
        raise ValueError(f"No JUnit XML files found under {xml_dir}")

    known_files = set(discover_test_files(tests_dir)) if tests_dir and tests_dir.is_dir() else None
    totals: dict[str, float] = {}

    for xml_file in xml_files:
        root = ET.parse(xml_file).getroot()
        for testcase in root.iter("testcase"):
            rel_path = _resolve_testcase_file(testcase, known_files)
            if rel_path is None:
                continue
            try:
                duration = float(testcase.get("time") or 0.0)
            except ValueError:
                duration = 0.0
            totals[rel_path] = totals.get(rel_path, 0.0) + max(0.0, duration)

    rebuilt = {path: round(max(0.1, seconds), 1) for path, seconds in sorted(totals.items())}
    timings_path.parent.mkdir(parents=True, exist_ok=True)
    timings_path.write_text(json.dumps(rebuilt, indent=1) + "\n", encoding="utf-8")
    return rebuilt


def parse_collect_count(output: str) -> int:
    """Extract the collected test count from ``pytest --collect-only -q`` output."""
    for line in reversed(output.splitlines()):
        match = _COLLECTED_RE.search(line)
        if match:
            return int(match.group(1))
        if _NO_TESTS_RE.search(line):
            return 0
    tail = "\n".join(output.splitlines()[-5:])
    raise ValueError(f"Could not parse collected test count from pytest output:\n{tail}")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Split pytest test files into balanced CI parts."
    )
    parser.add_argument("--part", type=int, help="1-indexed part number to print.")
    parser.add_argument("--parts", type=int, help="Total number of parts.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify every discovered test file is assigned to exactly one part.",
    )
    parser.add_argument(
        "--update-timings",
        type=Path,
        metavar="DIR",
        help="Rebuild timings JSON from JUnit XML files under DIR.",
    )
    parser.add_argument(
        "--parse-collect-count",
        action="store_true",
        help="Read `pytest --collect-only -q` output from stdin and print the count.",
    )
    parser.add_argument(
        "--tests-dir",
        type=Path,
        default=DEFAULT_TESTS_DIR,
        help="Root directory of pytest tests (default: tests).",
    )
    parser.add_argument(
        "--timings",
        type=Path,
        default=DEFAULT_TIMINGS_PATH,
        help="Path to timings JSON file (default: tests/ci_timings.json).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.parse_collect_count:
        try:
            count = parse_collect_count(sys.stdin.read())
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print(count)
        return 0

    if args.update_timings is not None:
        try:
            rebuilt = update_timings_from_junit(
                args.update_timings,
                timings_path=args.timings,
                tests_dir=args.tests_dir,
            )
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print(f"Updated {args.timings} with {len(rebuilt)} test files.")
        return 0

    if args.parts is None or args.parts < 1:
        parser.error("--parts must be a positive integer when using --part or --check.")

    files = discover_test_files(args.tests_dir)
    timings = load_timings(args.timings)
    buckets = partition_files(files, args.parts, timings)

    if args.check:
        errors = verify_partition(files, buckets)
        if errors:
            for err in errors:
                print(f"error: {err}", file=sys.stderr)
            return 1
        return 0

    if args.part is not None:
        if not 1 <= args.part <= args.parts:
            parser.error(f"--part must be between 1 and {args.parts}, got {args.part}.")
        for path in buckets[args.part - 1]:
            print(path)
        return 0

    parser.error("Specify one of --part, --check, --update-timings, or --parse-collect-count.")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
