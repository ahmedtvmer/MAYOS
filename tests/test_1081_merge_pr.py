"""The merge script waits for the fast checks and never merges past a red one (#1081)."""

import json

import pytest

from scripts.merge_pr import REQUIRED, MergeRefused, wait_and_merge

from scripts.merge_pr import FULL_RUN


def _run(name, conclusion="SUCCESS"):
    return {"name": name, "status": "COMPLETED" if conclusion else "IN_PROGRESS", "conclusion": conclusion or ""}


def _pull(runs, head="a" * 40, **extra):
    return {"state": "OPEN", "isDraft": False, "baseRefName": "master", "headRefOid": head,
            "statusCheckRollup": runs, **extra}


GREEN = [_run(name) for name in REQUIRED]


class _GitHub:
    def __init__(self, *pulls):
        self.pulls = list(pulls)
        self.merges = []
        self.now = 0.0

    def __call__(self, *args):
        if args[:2] == ("pr", "merge"):
            self.merges.append(args)
            return ""
        return json.dumps(self.pulls.pop(0) if len(self.pulls) > 1 else self.pulls[0])

    def sleep(self, seconds):
        self.now += seconds

    def merge(self, **options):
        return wait_and_merge(1, gh=self, sleep=self.sleep, clock=lambda: self.now, **options)


def test_merges_the_reviewed_commit_once_the_fast_checks_are_green():
    github = _GitHub(_pull([]), _pull([*GREEN[:2], _run("Lint", None)]), _pull([*GREEN[:3], _run(FULL_RUN, None)]), _pull(GREEN))
    assert github.merge() == "a" * 40
    assert github.merges[0][-2:] == ("--match-head-commit", "a" * 40)
    assert "--squash" in github.merges[0]


def test_a_batch_uses_a_merge_commit():
    github = _GitHub(_pull(GREEN))
    github.merge(method="merge")
    assert "--merge" in github.merges[0]


@pytest.mark.parametrize("name", REQUIRED)
@pytest.mark.parametrize("conclusion", ["FAILURE", "CANCELLED", "TIMED_OUT"])
def test_refuses_a_red_check(name, conclusion):
    runs = [run for run in GREEN if run["name"] != name] + [_run(name, conclusion)]
    github = _GitHub(_pull(runs))
    with pytest.raises(MergeRefused, match="Red checks"):
        github.merge()
    assert github.merges == []


def test_one_red_run_of_a_repeated_check_is_red():
    github = _GitHub(_pull([*GREEN, _run("Mobile Tests", "FAILURE")]))
    with pytest.raises(MergeRefused, match="Mobile Tests"):
        github.merge()


@pytest.mark.parametrize(("runs", "word"), [
    (GREEN[1:], "missing"),
    ([*GREEN[:2], _run("Lint", None), GREEN[3]], "pending"),
    ([*GREEN[:3], _run(FULL_RUN, None)], "pending"),
])
def test_times_out_on_a_missing_or_unfinished_check(runs, word):
    github = _GitHub(_pull(runs))
    with pytest.raises(MergeRefused, match=word):
        github.merge(timeout_seconds=60)
    assert github.merges == []


def test_refuses_when_the_head_commit_changes():
    github = _GitHub(_pull([]), _pull(GREEN, head="b" * 40))
    with pytest.raises(MergeRefused, match="head commit changed"):
        github.merge()


@pytest.mark.parametrize("extra", [{"isDraft": True}, {"state": "CLOSED"}, {"baseRefName": "other"}])
def test_refuses_a_pull_request_that_is_not_ready(extra):
    github = _GitHub(_pull(GREEN, **extra))
    with pytest.raises(MergeRefused):
        github.merge()
