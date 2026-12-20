"""Unit tests for scripts/ci_test_parts.py (#1110)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import ci_test_parts


def _make_test_tree(root: Path, rel_paths: list[str]) -> Path:
    tests_dir = root / "tests"
    for rel in rel_paths:
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    return tests_dir


def test_every_repo_test_file_in_exactly_one_part():
    files = ci_test_parts.discover_test_files(Path("tests"))
    assert files, "Expected test files under tests/"
    timings = ci_test_parts.load_timings(Path("tests/ci_timings.json"))
    buckets = ci_test_parts.partition_files(files, 8, timings)

    assert len(buckets) == 8
    assert ci_test_parts.verify_partition(files, buckets) == []

    flat = [path for bucket in buckets for path in bucket]
    assert len(flat) == len(files)
    assert set(flat) == set(files)


def test_discover_handles_test_prefixes_suffixes_subfolders_and_ignored_dirs(tmp_path):
    tests_dir = _make_test_tree(
        tmp_path,
        [
            "tests/test_alpha.py",
            "tests/beta_test.py",
            "tests/nested/test_gamma.py",
            "tests/nested/delta_test.py",
            "tests/helper.py",
            "tests/conftest.py",
            "tests/__pycache__/test_cached.py",
            "tests/.hidden/test_hidden.py",
        ],
    )

    discovered = ci_test_parts.discover_test_files(tests_dir)
    assert discovered == [
        "tests/beta_test.py",
        "tests/nested/delta_test.py",
        "tests/nested/test_gamma.py",
        "tests/test_alpha.py",
    ]


def test_same_input_produces_same_partition_twice():
    files = [f"tests/test_{idx:02d}.py" for idx in range(20)]
    timings = {path: float((idx * 7) % 13 + 1) for idx, path in enumerate(files)}

    first = ci_test_parts.partition_files(files, 4, timings)
    second = ci_test_parts.partition_files(files, 4, timings)
    assert first == second


def test_balancing_with_given_weights():
    files = [
        "tests/test_a.py",
        "tests/test_b.py",
        "tests/test_c.py",
        "tests/test_d.py",
        "tests/test_e.py",
        "tests/test_f.py",
    ]
    timings = {
        "tests/test_a.py": 100.0,
        "tests/test_b.py": 90.0,
        "tests/test_c.py": 80.0,
        "tests/test_d.py": 70.0,
        "tests/test_e.py": 60.0,
        "tests/test_f.py": 50.0,
    }

    buckets = ci_test_parts.partition_files(files, 3, timings)
    assert buckets == [
        ["tests/test_a.py", "tests/test_f.py"],
        ["tests/test_b.py", "tests/test_e.py"],
        ["tests/test_c.py", "tests/test_d.py"],
    ]
    totals = [sum(timings[path] for path in bucket) for bucket in buckets]
    assert totals == [150.0, 150.0, 150.0]


def test_new_file_without_timing_uses_median_weight():
    timings = {
        "tests/test_heavy.py": 100.0,
        "tests/test_mid.py": 10.0,
        "tests/test_light.py": 2.0,
    }
    assert ci_test_parts.default_weight(timings) == 10.0

    # With 2 parts: heavy (100) -> part 1; mid (10) -> part 2;
    # new (median=10) -> part 2 (total 20); light (2) -> part 2 (total 22).
    files = [
        "tests/test_heavy.py",
        "tests/test_mid.py",
        "tests/test_new.py",
        "tests/test_light.py",
    ]
    buckets = ci_test_parts.partition_files(files, 2, timings)
    assert buckets == [
        ["tests/test_heavy.py"],
        ["tests/test_light.py", "tests/test_mid.py", "tests/test_new.py"],
    ]


def test_more_parts_than_files(tmp_path, capsys):
    tests_dir = _make_test_tree(tmp_path, ["tests/test_one.py", "tests/test_two.py"])
    timings_path = tmp_path / "timings.json"
    timings_path.write_text(
        json.dumps({"tests/test_one.py": 20.0, "tests/test_two.py": 5.0}),
        encoding="utf-8",
    )

    rc = ci_test_parts.main(
        [
            "--check",
            "--parts",
            "5",
            "--tests-dir",
            str(tests_dir),
            "--timings",
            str(timings_path),
        ]
    )
    assert rc == 0

    outputs = []
    for part in range(1, 6):
        rc = ci_test_parts.main(
            [
                "--part",
                str(part),
                "--parts",
                "5",
                "--tests-dir",
                str(tests_dir),
                "--timings",
                str(timings_path),
            ]
        )
        assert rc == 0
        outputs.append(capsys.readouterr().out.splitlines())

    assert outputs == [
        ["tests/test_one.py"],
        ["tests/test_two.py"],
        [],
        [],
        [],
    ]


def test_check_fails_on_missing_file(tmp_path, monkeypatch, capsys):
    tests_dir = _make_test_tree(
        tmp_path,
        ["tests/test_a.py", "tests/test_b.py", "tests/test_c.py"],
    )
    timings_path = tmp_path / "timings.json"
    timings_path.write_text("{}", encoding="utf-8")

    monkeypatch.setattr(
        ci_test_parts,
        "partition_files",
        lambda files, parts, timings=None: [["tests/test_a.py"], ["tests/test_b.py"]],
    )

    rc = ci_test_parts.main(
        [
            "--check",
            "--parts",
            "2",
            "--tests-dir",
            str(tests_dir),
            "--timings",
            str(timings_path),
        ]
    )
    assert rc != 0
    err = capsys.readouterr().err
    assert "Missing test files" in err
    assert "tests/test_c.py" in err


def test_check_fails_on_repeated_file(tmp_path, monkeypatch, capsys):
    tests_dir = _make_test_tree(
        tmp_path,
        ["tests/test_a.py", "tests/test_b.py"],
    )
    timings_path = tmp_path / "timings.json"
    timings_path.write_text("{}", encoding="utf-8")

    monkeypatch.setattr(
        ci_test_parts,
        "partition_files",
        lambda files, parts, timings=None: [
            ["tests/test_a.py"],
            ["tests/test_a.py", "tests/test_b.py"],
        ],
    )

    rc = ci_test_parts.main(
        [
            "--check",
            "--parts",
            "2",
            "--tests-dir",
            str(tests_dir),
            "--timings",
            str(timings_path),
        ]
    )
    assert rc != 0
    err = capsys.readouterr().err
    assert "Repeated test files" in err
    assert "tests/test_a.py" in err


def test_update_timings_from_sample_xml(tmp_path):
    tests_dir = _make_test_tree(
        tmp_path,
        [
            "tests/test_alpha.py",
            "tests/eval/test_nested.py",
            "tests/fast_test.py",
        ],
    )
    xml_dir = tmp_path / "junit"
    xml_dir.mkdir()

    (xml_dir / "part-1.xml").write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="3">
    <testcase classname="tests.test_alpha" name="test_one" time="1.20" />
    <testcase classname="tests.test_alpha.TestGroup" name="test_two" time="2.40" />
    <testcase classname="tests.fast_test" name="test_quick" time="0.01" />
  </testsuite>
</testsuites>
""",
        encoding="utf-8",
    )
    (xml_dir / "part-2.xml").write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="2">
    <testcase classname="tests.eval.test_nested" name="test_a" time="4.04" />
    <testcase file="tests/eval/test_nested.py" classname="tests.eval.test_nested" name="test_b" time="1.00" />
  </testsuite>
</testsuites>
""",
        encoding="utf-8",
    )

    timings_path = tmp_path / "ci_timings.json"
    rc = ci_test_parts.main(
        [
            "--update-timings",
            str(xml_dir),
            "--tests-dir",
            str(tests_dir),
            "--timings",
            str(timings_path),
        ]
    )
    assert rc == 0

    rebuilt = json.loads(timings_path.read_text(encoding="utf-8"))
    assert rebuilt == {
        "tests/eval/test_nested.py": 5.0,
        "tests/fast_test.py": 0.1,
        "tests/test_alpha.py": 3.6,
    }


@pytest.mark.parametrize(
    ("sample", "expected"),
    [
        ("tests/test_a.py::test_1\n\n1 test collected in 0.12s\n", 1),
        ("tests/test_a.py::test_1\n\n8985 tests collected in 4.21s\n", 8985),
        ("8985 tests collected, 2 warnings in 4.21s\n", 8985),
        ("no tests collected in 0.05s\n", 0),
    ],
)
def test_parse_collect_count(sample, expected):
    assert ci_test_parts.parse_collect_count(sample) == expected
