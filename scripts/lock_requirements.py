"""Writes or checks requirements-lock.txt, the exact versions production installs (#1082).

    python scripts/lock_requirements.py            # keep versions, follow requirements-fly.txt
    python scripts/lock_requirements.py --upgrade  # newest versions the ranges allow
    python scripts/lock_requirements.py --check    # CI: fail when the lock is out of date
"""

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RANGES = "requirements-fly.txt"
LOCK = "requirements-lock.txt"


def requirement_lines(text: str) -> list[str]:
    lines = (line.split("#", 1)[0].strip().replace(" ", "") for line in text.splitlines())
    return sorted(line for line in lines if line)


def compile_lock(existing: str, *, upgrade: bool) -> str:
    command = [
        "uv", "pip", "compile", RANGES, "--python-version", "3.12",
        "--python-platform", "x86_64-manylinux_2_28", "--no-header", "--no-annotate", "--quiet",
    ]
    if not upgrade:
        command += ["--constraint", "-"]
    result = subprocess.run(
        command, cwd=ROOT, input=existing, text=True, capture_output=True, check=False
    )
    if result.returncode:
        raise SystemExit(f"The lock does not fit {RANGES}:\n{result.stderr}")
    return result.stdout


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--upgrade", action="store_true")
    args = parser.parse_args(argv)
    ranges = requirement_lines((ROOT / RANGES).read_text(encoding="utf-8"))
    if ranges != requirement_lines((ROOT / "requirements.txt").read_text(encoding="utf-8")):
        print(f"requirements.txt and {RANGES} list different packages.")
        return 1
    current = (ROOT / LOCK).read_text(encoding="utf-8")
    header = "".join(line for line in current.splitlines(keepends=True) if line.startswith("#"))
    compiled = compile_lock(current, upgrade=args.upgrade)
    if args.check:
        if requirement_lines(compiled) != requirement_lines(current):
            print(f"{LOCK} is out of date. Run: python scripts/lock_requirements.py")
            return 1
        print(f"{LOCK} is up to date.")
        return 0
    (ROOT / LOCK).write_text(header + compiled, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
