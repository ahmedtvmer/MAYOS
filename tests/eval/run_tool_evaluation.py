"""Run the tool-accuracy cases (#902) against the configured player model.

Live model calls on a throwaway store over the real exercise library: no real
account or Training ledger is touched. Each case gets a fresh, seeded Player
(``tests.eval.tools.prepare_tool_player``). Exit code 0 means the report was
written, whatever the score; ``compare_models.py`` and the reader judge it.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("MODEL_DEVICE", "cpu")
BASE_DIR = Path(__file__).resolve().parents[2]
sys.path.append(str(BASE_DIR))

from tests.eval import tools  # noqa: E402
from tests.eval.run_understanding_evaluation import _library_path  # noqa: E402


def _fail(message: str) -> int:
    print(f"run_tool_evaluation: {message}", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the tool-accuracy cases (live model).")
    parser.add_argument("--report", type=Path, required=True, help="Where to write the JSON report.")
    parser.add_argument("--exercises", type=Path, default=None, help="The real exercise library CSV.")
    parser.add_argument("--case", action="append", default=None, help="Run only this case id (repeatable).")
    args = parser.parse_args(argv)
    if not os.getenv("LLM_API_KEY", "").strip():
        return _fail("LLM_API_KEY is not set; the cases need the live player model.")
    library = _library_path(args.exercises)
    if library is None:
        return _fail("the real exercise library (data/processed_exercises.csv) was not found.")
    cases = [case for case in tools.load_dataset()["cases"] if not args.case or case["id"] in args.case]
    if not cases:
        return _fail("no case matches --case.")
    from tests.eval import understanding
    from tests.eval.compare_models import _base_commit
    from utils.model_downloader import get_llm

    model = os.getenv("LLM_MODEL", "").strip() or str(getattr(get_llm(), "model_name", "") or "")
    results = []
    with understanding.real_library_store(library) as store:
        for case in cases:
            result = tools.run_case(store, case, f"tools-{case['id']}")
            results.append(result)
            mark = "pass" if result.passed else ("error" if not result.scored else "FAIL")
            detail = "; ".join(
                f"{label} {', '.join(items)}"
                for label, items in (("missed", result.missed), ("wrong args", result.wrong_args),
                                     ("unneeded", result.unneeded), ("problems", result.problems))
                if items
            )
            calls = ", ".join(f"{call['source'][0]}:{call['name']}" for call in result.calls)
            print(f"  [{mark}] {result.case_id}: {detail or 'ok'} | calls: {calls or 'none'}", flush=True)
    report = tools.build_report(results, model=model, commit=_base_commit(), partial=bool(args.case))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"passed {report['passed']}/{report['total']} (scored {report['scored']})  totals: {report['totals']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
