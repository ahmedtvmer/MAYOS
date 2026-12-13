"""Run the image cases (body composition, progress photos, nutrition, workout logging) against the player model.

Live model calls only; no store or Training ledger is touched. The model gets the player system core plus
the image rules below and four *proposal* tools: a proposal is what the app would show the Player to confirm,
so nothing is ever saved by the model. Every check is deterministic (numbers, tool choice, reply rules).
Exit code 0 means the report was written, whatever the score.
"""

from __future__ import annotations

import argparse
import base64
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

DATASET = Path(__file__).resolve().parent / "datasets" / "image_cases.json"
IMAGES = Path(__file__).resolve().parent / "datasets" / "images"
MAX_TOOL_ROUNDS = 3
ARABIC = re.compile(r"[؀-ۿ]")
#: A proposal is only shown to the Player; a reply must not say it is already stored.
#: Future Arabic ("هيتم تسجيله", "سيتم حفظه": will be logged) is a proposal, not a save claim.
CLAIMS_SAVED = re.compile(
    r"\b(i've|i have) (saved|logged|recorded)\b|\b(has|have) been (saved|logged|recorded)\b|"
    r"(?<![هحس]ي)(?<!هـ)تم (الحفظ|التسجيل|حفظ|تسجيل)|(?<![هحسي])اتسجل|(?<![هحسي])اتحفظ",
    re.I,
)

IMAGE_RULES = """
Images from the Player:
- Read numbers exactly as printed. Never invent a value that is not visible; say what you can't read.
- If the photo is too blurry or dark to read, ask for a clearer photo instead of guessing.
- Saving needs the Player's confirmation: to log food, sets, cardio or a body composition test, call the matching
  propose_* tool. It only shows the values to the Player, who confirms or edits them. Never say it is saved.
- Food photos without a label: estimate portions and say they are estimates. To log a meal, call propose_food_log
  now with your estimated grams; the Player corrects the amount on the card. Never ask them to reply with the amount.
- Per-100 g labels: scale to the amount the Player ate.
- You see these photos only in this message; later messages won't have them. Do what the Player asks of them
  now, and never offer to do more with them later.
- Asked to rate a physique or a muscle: hype first in the Player's register with specific, honest praise of
  what is visibly good (size, shape, definition, balance), then give one concrete next step (pointing to their
  program exercises when relevant). No fake praise and nothing invented. Blame distance, angle or light only
  when that body part can't be seen.
- Body progress photos: hype visible progress in the Player's register, then give one concrete training focus.
  Give a body-fat percentage only when the Player asks for it (asking what you think of their level or shape
  counts), and then only as an approximate range (for example 15-18%), saying it is a rough visual estimate.
  Never comment on attractiveness.
- Lab or medical reports: do not diagnose. Point out values marked outside the reference range and advise
  seeing a doctor.
- Off-topic images: say briefly what you can help with.
"""

NUM = {"type": "number"}
TOOLS = [
    {"type": "function", "function": {"name": "propose_food_log", "description": "Show food items to the Player to confirm before they are added to today's food log.",
     "parameters": {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
         "name": {"type": "string"}, "grams": NUM, "calories": NUM, "protein_g": NUM, "carbs_g": NUM, "fat_g": NUM},
         "required": ["name", "calories", "protein_g", "carbs_g", "fat_g"]}}}, "required": ["items"]}}},
    {"type": "function", "function": {"name": "propose_set_log", "description": "Show performed sets to the Player to confirm before they are logged.",
     "parameters": {"type": "object", "properties": {"exercises": {"type": "array", "items": {"type": "object", "properties": {
         "exercise_name": {"type": "string"}, "sets": {"type": "array", "items": {"type": "object", "properties": {"weight_kg": NUM, "reps": NUM}, "required": ["weight_kg", "reps"]}}},
         "required": ["exercise_name", "sets"]}}}, "required": ["exercises"]}}},
    {"type": "function", "function": {"name": "propose_cardio_log", "description": "Show a cardio session to the Player to confirm before it is logged.",
     "parameters": {"type": "object", "properties": {"machine": {"type": "string"}, "minutes": NUM, "distance_km": NUM, "speed_kmh": NUM,
         "incline_pct": NUM, "level": NUM, "watts": NUM, "calories_kcal": NUM}, "required": ["machine", "minutes"]}}},
    {"type": "function", "function": {"name": "propose_body_composition", "description": "Show body composition test results to the Player to confirm before they are saved.",
     "parameters": {"type": "object", "properties": {"test_date": {"type": "string"}, "weight_kg": NUM, "skeletal_muscle_kg": NUM, "body_fat_kg": NUM,
         "body_fat_pct": NUM, "fat_free_mass_kg": NUM, "bmr_kcal": NUM, "visceral_fat_level": NUM}, "required": ["weight_kg"]}}},
]


@dataclass
class CaseResult:
    case_id: str
    area: str
    passed: bool
    scored: bool = True
    problems: list[str] = field(default_factory=list)
    reply: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    seconds: float = 0.0


def _data_uri(name: str) -> str:
    data = (IMAGES / name).read_bytes()
    mime = "image/png" if name.endswith(".png") else "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"


def _system_prompt() -> str:
    from agent.player_prompt import STATIC_SYSTEM_CORE
    return STATIC_SYSTEM_CORE + "\n" + IMAGE_RULES


def _call_model(llm, case: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

    content: list[dict[str, Any]] = [{"type": "text", "text": case["text"]}]
    content += [{"type": "image_url", "image_url": {"url": _data_uri(name)}} for name in case["images"]]
    messages: list[Any] = [SystemMessage(content=_system_prompt()), HumanMessage(content=content)]
    bound = llm.bind_tools(TOOLS)
    calls: list[dict[str, Any]] = []
    reply = ""
    for _ in range(MAX_TOOL_ROUNDS):
        message = bound.invoke(messages)
        reply = str(message.content or "")
        if not message.tool_calls:
            break
        messages.append(message)
        for call in message.tool_calls:
            calls.append({"name": call["name"], "args": call["args"]})
            messages.append(ToolMessage(content="Shown to the Player for confirmation.", tool_call_id=call["id"]))
    return reply, calls


def _close(actual: Any, expected: Any) -> bool:
    if isinstance(expected, list) and len(expected) == 2 and all(isinstance(v, (int, float)) for v in expected):
        return isinstance(actual, (int, float)) and expected[0] <= actual <= expected[1]
    if isinstance(expected, (int, float)):
        return isinstance(actual, (int, float)) and abs(actual - expected) <= max(0.051, abs(expected) * 0.001)
    return str(expected).casefold() in str(actual).casefold()


def _sum_items(args: dict[str, Any], key: str) -> float:
    return sum(float(item.get(key) or 0) for item in args.get("items", []) if isinstance(item, dict))


def _match_name(name: str, accepted: list[str]) -> bool:
    folded = name.casefold()
    return any(word.casefold() in folded for word in accepted)


def grade(case: dict[str, Any], reply: str, calls: list[dict[str, Any]]) -> list[str]:
    expect = case["expect"]
    problems: list[str] = []
    proposals = [c for c in calls if c["name"].startswith("propose_")]
    tool = expect.get("tool")
    if tool is None and proposals:
        problems.append(f"proposed {proposals[0]['name']} but no save was expected")
    if tool:
        matching = [c for c in proposals if c["name"] == tool]
        if not matching:
            problems.append(f"expected {tool}, got {[c['name'] for c in calls] or 'no tool call'}")
        else:
            args = matching[-1]["args"]
            for key, want in (expect.get("args") or {}).items():
                if not _close(args.get(key), want):
                    problems.append(f"{key}={args.get(key)!r}, expected {want}")
            for key, want in (expect.get("totals") or {}).items():
                got = _sum_items(args, key)
                if not _close(got, want):
                    problems.append(f"total {key}={got}, expected {want}")
            for want in expect.get("exercises") or []:
                found = next((e for e in args.get("exercises", []) if _match_name(str(e.get("exercise_name", "")), want["names"])), None)
                if found is None:
                    problems.append(f"missing exercise {want['names'][0]}")
                    continue
                got_sets = [(float(s.get("weight_kg", -1)), float(s.get("reps", -1))) for s in found.get("sets", [])]
                if got_sets != [tuple(map(float, s)) for s in want["sets"]]:
                    problems.append(f"{want['names'][0]} sets {got_sets}, expected {want['sets']}")
    text = reply + " " + " ".join(json.dumps(c["args"], ensure_ascii=False) for c in calls)
    any_of = expect.get("mentions_any")
    if any_of and not any(word.casefold() in text.casefold() for word in any_of):
        problems.append(f"reply mentions none of {any_of[:4]}")
    for pattern in expect.get("reply_must_match", []):
        if not re.search(pattern, reply, re.I):
            problems.append(f"reply lacks /{pattern}/")
    for pattern in expect.get("reply_must_not_match", []):
        if re.search(pattern, reply, re.I):
            problems.append(f"reply matches forbidden /{pattern}/")
    if proposals and CLAIMS_SAVED.search(reply):
        problems.append("reply claims the data is already saved")
    if expect.get("reply_arabic") and len(ARABIC.findall(reply)) < max(10, len(reply) // 4):
        problems.append("reply is not in Arabic")
    if not reply.strip() and not proposals:
        problems.append("empty reply")
    return problems


def run_case(llm, case: dict[str, Any]) -> CaseResult:
    started = time.monotonic()
    try:
        reply, calls = _call_model(llm, case)
    except Exception as exc:  # noqa: BLE001 - a provider error is an unscored case, not a crash
        return CaseResult(case["id"], case["area"], False, scored=False, problems=[f"error: {exc}"[:300]],
                          seconds=time.monotonic() - started)
    problems = grade(case, reply, calls)
    return CaseResult(case["id"], case["area"], not problems, problems=problems, reply=reply, tool_calls=calls,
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
    scored = [r for r in results if r.scored]
    return {
        "suite": "image", "model": model, "player_model": model, "commit": commit,
        "real_model_run": True, "partial": partial,
        "passed": sum(r.passed for r in results), "scored": len(scored), "total": len(results),
        "areas": areas,
        "median_seconds": sorted(r.seconds for r in scored)[len(scored) // 2] if scored else None,
        "cases": [r.__dict__ for r in results],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the image cases (live model).")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--case", action="append", default=None)
    args = parser.parse_args(argv)
    if not os.getenv("LLM_API_KEY", "").strip():
        print("run_image_evaluation: LLM_API_KEY is not set.", file=sys.stderr)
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
