"""The factory's workflow files only hand over to mayos-factory (#609)."""

import re
from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"
PINNED = re.compile(r"ahmedtvmer/mayos-factory/\.github/workflows/[a-z]+\.yml@[0-9a-f]{40}")
FILES = sorted(WORKFLOWS.glob("factory-*.yml"))


def test_the_factory_files_are_found():
    assert FILES


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.name)
def test_it_starts_only_by_request_and_has_no_steps_of_its_own(path):
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    # YAML reads the key `on` as true. No pull request or fork can start it.
    assert list(workflow[True]) == ["workflow_dispatch"]
    for job in workflow["jobs"].values():
        assert PINNED.fullmatch(job["uses"])
        # Named one by one: `inherit` would hand over every secret.
        assert "steps" not in job and isinstance(job["secrets"], dict)
