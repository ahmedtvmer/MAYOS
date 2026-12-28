"""GitHub is told the first failing test's name, and nothing else (#594)."""

from types import SimpleNamespace

import pytest

from tests.first_failure import pytest_terminal_summary


def _summary(**stats):
    lines = []
    reports = {
        kind: [SimpleNamespace(nodeid=name, longreprtext="private") for name in names]
        for kind, names in stats.items()
    }
    pytest_terminal_summary(SimpleNamespace(stats=reports, write_line=lines.append))
    return [line for line in lines if line]


@pytest.fixture
def on_github(monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")


def test_first_failure_is_named_without_its_parameters(on_github):
    lines = _summary(failed=["tests/test_a.py::test_x[some words]", "tests/test_b.py::test_y"])
    assert lines == ["::error title=First failing test::tests/test_a.py::test_x"]


def test_an_error_counts_when_no_test_failed(on_github):
    assert _summary(error=["tests/test_a.py"]) == [
        "::error title=First failing test::tests/test_a.py"
    ]


def test_nothing_is_published_when_all_passed(on_github):
    assert _summary(passed=["tests/test_a.py::test_x"]) == []


def test_nothing_is_published_away_from_github(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    assert _summary(failed=["tests/test_a.py::test_x"]) == []


def test_pytest_uses_it(pytestconfig):
    # Importing conftest here would run it a second time and break later tests' models (#1295).
    hooks = pytestconfig.hook.pytest_terminal_summary.get_hookimpls()
    assert any(hook.function is pytest_terminal_summary for hook in hooks)
