"""Publish the first failing test's name as a GitHub note (#594).

GitHub hides test logs from anyone without a login, so the factory bot reads
this note instead. Only the test's name is published, never its output.
"""

import os

TITLE = "First failing test"


def pytest_terminal_summary(terminalreporter):
    if os.getenv("GITHUB_ACTIONS") != "true":
        return
    stats = terminalreporter.stats
    failed = [*stats.get("failed", []), *stats.get("error", [])]
    if failed:
        # A parameter can hold any text, so the name stops before it.
        name = " ".join(failed[0].nodeid.split("[")[0].split())
        terminalreporter.write_line("")
        terminalreporter.write_line(f"::error title={TITLE}::{name.replace('%', '%25')}")
