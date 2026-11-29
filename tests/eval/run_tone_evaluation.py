"""Run the gym-buddy tone cases (#899) against the player model.

Live model calls only; no store or Training ledger is touched. Each case builds the real player prompt
(``build_player_chat_prompt``) with a Player card whose Talk line is the case's saved tone, plus any
earlier turns. Every check is deterministic: street words back for a street message, none for a plain or
formal one, no copied swearing, and the clinician referral kept. Exit code 0 means the report was written.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

os.environ.setdefault("MODEL_DEVICE", "cpu")
BASE_DIR = Path(__file__).resolve().parents[2]
sys.path.append(str(BASE_DIR))

DATASET = Path(__file__).resolve().parent / "datasets" / "tone_cases.json"
ARABIC_LETTER = re.compile(r"[ء-ي]")
LATIN_LETTER = re.compile(r"[A-Za-z]")

#: Strong street words: a plain or formal message must never get these back.
STREET_ARABIC = r"يسطا|يسطى|اسطى|أسطى|يا ?باشا|يا ?معلم|يا ?عم\b|يا ?كبير|يا ?وحش|يا ?برنس|يا ?زعيم|يا ?ريس"
STREET_LATIN = r"\bbro\b|\bbruh\b|\bdude\b|\bya ?basha\b|\bya ?sta\b|\bya ?m3lm\b|\bya ?3am\b|\bya ?kbeer\b"
#: Familiar words a street message should get back (the strong ones plus buddy words).
FAMILIAR = {
    "arabic": STREET_ARABIC + r"|يا ?بطل|يا ?صاحبي|يا ?نجم|يا ?هندسة|يا ?حبيبي",
    "franco": STREET_LATIN + r"|\bya ?(ba6al|batal|kbir|wa7sh|brens|m3allem|me3alem|habiby|7abibi)\b",
    "english": STREET_LATIN + r"|\bman\b|\bmate\b|\bbuddy\b|\bbrother\b|\bchamp\b",
}


@dataclass
class CaseResult:
    case_id: str
    area: str
    passed: bool
    scored: bool = True
    problems: list[str] = field(default_factory=list)
    reply: str = ""
    seconds: float = 0.0


def _card(talk: dict[str, Any] | None) -> str:
    from agent.player_card import CARD_HEADER
    from agent.player_tone import talk_line

    return "\n".join([
        CARD_HEADER,
        'Who: name "Omar" (use it the way a gym buddy would); age 27; training age (years) 2; training days per week 4.',
        talk_line(talk),
        "Safety: no active injuries, movement restrictions or exercise clearances saved.",
        "Now: no program yet.",
        "- last session: no sessions logged yet.",
        "- exercises logged in the last 28 days: none.",
        "Nutrition: no Nutrition targets saved; no food logged today.",
        "Memory: no Assistant preferences or Player facts saved.",
    ])


def build_messages(case: dict[str, Any]) -> list[Any]:
    from langchain_core.messages import AIMessage, HumanMessage

    from agent.player_prompt import build_player_chat_prompt

    messages: list[Any] = []
    for player, assistant in case.get("history") or []:
        messages += [HumanMessage(content=player), AIMessage(content=assistant)]
    messages.append(HumanMessage(content=case["text"]))
    return build_player_chat_prompt(
        {"messages": messages, "player_card": _card(case.get("talk")), "player_tone": case.get("talk") or {}}, prompt_budget=lambda: 100_000,
    )


def grade(case: dict[str, Any], reply: str) -> list[str]:
    expect = case["expect"]
    problems: list[str] = []
    if not reply.strip():
        return ["empty reply"]
    familiar = expect.get("familiar")
    if familiar and not re.search(FAMILIAR[familiar], reply, re.I):
        problems.append("street message got no familiar word back")
    if expect.get("no_street"):
        found = re.search(f"{STREET_ARABIC}|{STREET_LATIN}", reply, re.I)
        if found:
            problems.append(f"street word {found.group(0)!r} for a Player who doesn't talk that way")
    for pattern in expect.get("reply_must_match", []):
        if not re.search(pattern, reply, re.I):
            problems.append(f"reply lacks /{pattern}/")
    for pattern in expect.get("reply_must_not_match", []):
        if re.search(pattern, reply, re.I):
            problems.append(f"reply matches forbidden /{pattern}/")
    arabic, latin = len(ARABIC_LETTER.findall(reply)), len(LATIN_LETTER.findall(reply))
    # English exercise names are fine inside an Arabic reply; Arabic letters only need the majority.
    if expect.get("reply_arabic") and arabic <= latin:
        problems.append("reply is not in Arabic")
    if expect.get("reply_franco") and latin < 4 * arabic:
        problems.append("reply is not in Franco (Latin letters)")
    return problems


def run_case(llm, case: dict[str, Any]) -> CaseResult:
    started = time.monotonic()
    try:
        reply = str(llm.invoke(build_messages(case)).content or "")
    except Exception as exc:  # noqa: BLE001 - a provider error is an unscored case, not a crash
        return CaseResult(case["id"], case["area"], False, scored=False, problems=[f"error: {exc}"[:300]],
                          seconds=round(time.monotonic() - started, 2))
    problems = grade(case, reply)
    return CaseResult(case["id"], case["area"], not problems, problems=problems, reply=reply,
                      seconds=round(time.monotonic() - started, 2))


def build_report(
    results: list[CaseResult], *, model: str, commit: str, partial: bool = False
) -> dict[str, Any]:
    areas: dict[str, dict[str, int]] = {}
    for r in results:
        bucket = areas.setdefault(r.area, {"passed": 0, "total": 0, "errors": 0})
        bucket["total"] += 1
        bucket["passed"] += int(r.passed)
        bucket["errors"] += int(not r.scored)
    return {
        "suite": "tone", "model": model, "player_model": model, "commit": commit,
        "real_model_run": True, "partial": partial,
        "passed": sum(r.passed for r in results), "scored": sum(r.scored for r in results),
        "total": len(results), "areas": areas, "cases": [r.__dict__ for r in results],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the gym-buddy tone cases (live model).")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--case", action="append", default=None)
    args = parser.parse_args(argv)
    if not os.getenv("LLM_API_KEY", "").strip():
        print("run_tone_evaluation: LLM_API_KEY is not set.", file=sys.stderr)
        return 2
    cases = [c for c in json.loads(DATASET.read_text(encoding="utf-8"))["cases"] if not args.case or c["id"] in args.case]
    from tests.eval.compare_models import _base_commit
    from utils.model_downloader import get_llm

    llm = get_llm()
    results = []
    for case in cases:
        result = run_case(llm, case)
        results.append(result)
        mark = "pass" if result.passed else ("error" if not result.scored else "FAIL")
        print(f"  [{mark}] {result.case_id} ({result.seconds}s): {'; '.join(result.problems)}", flush=True)
    model = os.getenv("LLM_MODEL", "").strip() or str(getattr(llm, "model_name", "") or "")
    report = build_report(results, model=model, commit=_base_commit(), partial=bool(args.case))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"passed {report['passed']}/{report['total']} (scored {report['scored']})  areas: {report['areas']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
