"""Tool-accuracy suite (#902): does the model fetch the right Player data at the right time?

One realistic Player per case: a 5-day program, three weeks of logged sessions with
sets, food today and yesterday, Nutrition targets, weight entries and a cardio session.
Every tool call in a turn is recorded: the model's own (``model``) and the reads code
routes in before the model answers (``routed``). Each case says which tools it needs
(with key arguments), which it must not call, or that no tool is needed because the
answer is general knowledge or already on the Player card. Three numbers per case:

- missed: a needed tool was not called by anyone;
- wrong_args: the tool was called, but never with the expected arguments;
- unneeded: the model called a tool the case does not need (code-routed reads are
  reported apart, as ``routed_unneeded``, because the model did not choose them).
"""

from __future__ import annotations

import json
import re
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

DATASET_PATH = Path(__file__).resolve().parent / "datasets" / "tool_cases.json"
#: Routes where the hosted model writes the answer and chooses its tools.
MODEL_ROUTES = frozenset({"", "coaching_qa", "exercise_history_fallback"})
PROGRAM_KEY = "five_day"
SESSION_DAYS_AGO = (20, 18, 16, 15, 13, 11, 9, 8, 6, 4, 2)
WEIGHTS_DAYS_AGO = {21: 81.4, 17: 81.1, 14: 80.8, 10: 80.6, 7: 80.3, 3: 80.1, 0: 79.9}


def load_dataset(path: Path = DATASET_PATH) -> dict[str, Any]:
    dataset = json.loads(path.read_text(encoding="utf-8"))
    validate_dataset(dataset)
    return dataset


def validate_dataset(dataset: dict[str, Any]) -> None:
    ids = [case["id"] for case in dataset["cases"]]
    if len(ids) != len(set(ids)):
        raise ValueError("tool case ids must be unique")
    for case in dataset["cases"]:
        expect = case["expect"]
        if expect.get("no_tool") and expect.get("tools"):
            raise ValueError(f"{case['id']}: a no-tool case cannot also expect tools")
        if not expect.get("no_tool") and not expect.get("tools"):
            raise ValueError(f"{case['id']}: name the needed tools or mark it no_tool")


# --- the Player --------------------------------------------------------------


def prepare_tool_player(store: Any, username: str, *, today: date | None = None) -> Any:
    """A Player with three weeks of realistic data; returns the understanding CasePlayer."""
    from service import nutrition
    from tests.eval import understanding

    today = today or datetime.now(UTC).date()
    programs = json.loads(understanding.DATASET_PATH.read_text(encoding="utf-8"))["programs"]
    program = understanding.build_program(store, programs[PROGRAM_KEY])
    player = understanding._register(store, username)
    with store.open_ledger(player.ledger_id) as ledger:
        ledger.upsert_player_profile({
            "gender": "male", "age": 28, "weight_kg": 80, "height_cm": 178,
            "training_age_years": 3, "weekly_frequency": program["weekly_frequency"],
            "current_goal": "build muscle",
        })
        ledger.save_training_program(program, published_by_coach_account_id=None)
        nutrition.setup(ledger, {
            "sex": "male", "daily_activity": "mostly_sitting",
            "screening": {"pregnant_or_breastfeeding": False, "medical_condition": False,
                          "eating_disorder": False},
        }, today)
        for days_ago, weight in WEIGHTS_DAYS_AGO.items():
            ledger.upsert_weight_history_entry((today - timedelta(days=days_ago)).isoformat(), weight)
        _log_sessions(ledger, program, today)
        _log_food(ledger, today, "Chicken breast and rice", 650, 52, 78, 12, "lunch")
        _log_food(ledger, today, "Greek yogurt", 180, 18, 12, 5, "breakfast")
        _log_food(ledger, today - timedelta(days=1), "Koshari", 820, 24, 140, 18, "dinner")
        _log_food(ledger, today - timedelta(days=1), "Eggs and bread", 420, 24, 36, 18, "breakfast")
        cardio_day = today - timedelta(days=3)
        ledger.log_workout_session(
            "tools-cardio", cardio_day.isoformat(), "Cardio",
            f"{cardio_day.isoformat()}T18:00:00Z", f"{cardio_day.isoformat()}T18:30:00Z",
        )
        ledger.log_session_cardio("tools-cardio", [{
            "machine": "treadmill", "minutes": 30, "speed_kmh": 6.0, "incline_pct": 8,
            "calories_kcal": 260, "calories_are_estimate": True,
        }], f"{cardio_day.isoformat()}T18:30:00Z")
    return player


def _log_sessions(ledger: Any, program: dict[str, Any], today: date) -> None:
    days = program["days"]
    for index, days_ago in enumerate(SESSION_DAYS_AGO):
        day = days[index % len(days)]
        when = today - timedelta(days=days_ago)
        session_id = f"tools-session-{index + 1}"
        started = f"{when.isoformat()}T17:00:00Z"
        ledger.log_workout_session(
            session_id, when.isoformat(), day["day_name"], started, f"{when.isoformat()}T18:10:00Z",
            program_week_order=1, program_day_order=day["day_order"],
        )
        progress = index // len(days)  # loads go up each time a day repeats
        ledger.log_workout_sets_batch([
            {
                "id": str(uuid.uuid4()), "session_id": session_id, "exercise_id": exercise["exercise_id"],
                "set_index": set_index, "weight_kg": 20 + 5 * position + 2.5 * progress,
                "reps": 10 - set_index, "rpe": 8, "is_warmup": 0, "logged_at": started,
            }
            for position, exercise in enumerate(day["exercises"]) for set_index in range(3)
        ])


def _log_food(ledger: Any, day: date, name: str, kcal: int, protein: int, carbs: int, fat: int, meal: str) -> None:
    nutrients = {"energy_kcal": kcal, "protein_g": protein, "carbohydrate_g": carbs, "fat_g": fat}
    ledger.insert_food_log_entry({
        "id": f"tools-food-{day.isoformat()}-{meal}", "entry_date": day.isoformat(),
        "logged_time": "13:00", "meal_label": meal, "kind": "library_food",
        "food_id": f"tools-{meal}", "name": name, "arabic_name": None, "grams": 300, "unit": "grams",
        "quantity": 300, "portion_label": None, "portion_grams": None,
        "nutrients_per_100g": nutrients, "nutrients": nutrients,
        "created_at": f"{day.isoformat()}T13:00:00+00:00",
    })


# --- recording -----------------------------------------------------------------


@dataclass
class Recording:
    calls: list[dict[str, Any]] = field(default_factory=list)
    #: The messages of the turn's last model call: what its reply was written from.
    model_messages: list[Any] = field(default_factory=list)

    def clear(self) -> None:
        self.calls.clear()
        self.model_messages = []


@contextmanager
def record_tool_calls() -> Iterator[Recording]:
    """Every tool call in the turns inside the block: the model's and the code-routed reads."""
    from agent import assistant_graph

    recording = Recording()
    calls = recording.calls
    original_split = assistant_graph._split_preread_tool_calls
    original_route = assistant_graph.route_player_context
    original_stream = assistant_graph._stream_model_with_first_token_deadline

    def split(model_messages, tool_calls):
        calls.extend(_call("model", call) for call in tool_calls)
        return original_split(model_messages, tool_calls)

    def route(messages, ledger, store, tool_context):
        routed = original_route(messages, ledger, store, tool_context)
        for message in routed.messages[len(messages):]:
            calls.extend(_call("routed", call) for call in getattr(message, "tool_calls", None) or [])
        return routed

    def stream(model, messages, *args, **kwargs):
        recording.model_messages = messages  # the live list: tool rounds extend it
        return original_stream(model, messages, *args, **kwargs)

    assistant_graph._split_preread_tool_calls = split
    assistant_graph.route_player_context = route
    assistant_graph._stream_model_with_first_token_deadline = stream
    try:
        yield recording
    finally:
        assistant_graph._split_preread_tool_calls = original_split
        assistant_graph.route_player_context = original_route
        assistant_graph._stream_model_with_first_token_deadline = original_stream


def _call(source: str, call: dict[str, Any]) -> dict[str, Any]:
    args = call.get("args")
    return {"source": source, "name": str(call.get("name") or ""), "args": dict(args) if isinstance(args, dict) else {}}


# --- scoring -------------------------------------------------------------------


def _args_match(spec: dict[str, Any], args: dict[str, Any]) -> bool:
    for key, wanted in spec.items():
        value = args.get(key)
        if value is None:
            return False
        if not re.search(str(wanted), str(value), re.IGNORECASE):
            return False
    return True


@dataclass
class ToolScore:
    missed: list[str] = field(default_factory=list)
    wrong_args: list[str] = field(default_factory=list)
    unneeded: list[str] = field(default_factory=list)
    routed_unneeded: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not (self.missed or self.wrong_args or self.unneeded)


def score_calls(expect: dict[str, Any], calls: list[dict[str, Any]]) -> ToolScore:
    score = ToolScore()
    needed = expect.get("tools") or []
    allowed = set(expect.get("allowed") or [])
    # A needed "name" may list alternatives, "a|b": either tool answers the question.
    needed_names = {name for spec in needed for name in spec["name"].split("|")}
    for spec in needed:
        names = set(spec["name"].split("|"))
        named = [call for call in calls if call["name"] in names]
        if not named:
            score.missed.append(spec["name"])
        elif spec.get("args") and not any(_args_match(spec["args"], call["args"]) for call in named):
            score.wrong_args.append(f"{spec['name']} {json.dumps(spec['args'], ensure_ascii=False)}")
    forbidden = set(expect.get("forbidden") or [])
    for call in calls:
        if call["name"] in needed_names and call["name"] not in forbidden:
            continue
        if call["name"] in allowed and call["name"] not in forbidden:
            continue
        (score.unneeded if call["source"] == "model" else score.routed_unneeded).append(call["name"])
    return score


@dataclass
class ToolCaseResult:
    case_id: str
    area: str
    passed: bool
    scored: bool = True
    missed: list[str] = field(default_factory=list)
    wrong_args: list[str] = field(default_factory=list)
    unneeded: list[str] = field(default_factory=list)
    routed_unneeded: list[str] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)
    reply: str = ""
    problems: list[str] = field(default_factory=list)
    #: Figures the #902 number check would flag in this reply (measures its false positives).
    number_flags: list[str] = field(default_factory=list)
    #: The route that answered: a code route never reaches the model, so its misses are code's.
    route: str = ""

    @property
    def code_routed(self) -> bool:
        return self.route not in MODEL_ROUTES


def run_case(store: Any, case: dict[str, Any], username: str) -> ToolCaseResult:
    from tests.eval import understanding

    player = prepare_tool_player(store, username)
    try:
        with record_tool_calls() as recording:
            for message in case.get("before") or []:
                understanding.run_turn(store, player, message)
            recording.clear()  # only the case's own message is scored
            turn = understanding.run_turn(store, player, case["message"])
    except Exception as exc:  # noqa: BLE001 - a provider error is an unscored case
        return ToolCaseResult(case["id"], case["area"], False, scored=False, problems=[f"error: {exc}"[:300]])
    score = score_calls(case["expect"], recording.calls)
    return ToolCaseResult(
        case["id"], case["area"], score.passed, missed=score.missed, wrong_args=score.wrong_args,
        unneeded=score.unneeded, routed_unneeded=score.routed_unneeded, calls=list(recording.calls),
        reply=turn.reply, number_flags=number_flags(turn.reply, recording.model_messages), route=turn.intent,
    )


def number_flags(reply: str, model_messages: list[Any]) -> list[str]:
    """What the #902 number check would flag in a model reply, as "kind:value"."""
    from agent import reply_numbers
    from agent.assistant_graph import _get_message_text

    if not model_messages:
        return []  # a code reply: no model figures to check
    sources = [_get_message_text(message) for message in model_messages]
    return [f"{number.kind}:{number.value}" for number in reply_numbers.unsupported(reply, sources)]


def build_report(results: list[ToolCaseResult], *, model: str, commit: str, partial: bool = False) -> dict[str, Any]:
    scored = [result for result in results if result.scored]
    return {
        "suite": "tools", "model": model, "player_model": model, "commit": commit,
        "real_model_run": True, "partial": partial,
        "passed": sum(result.passed for result in results), "scored": len(scored), "total": len(results),
        "totals": {
            "missed": sum(len(result.missed) for result in scored),
            "wrong_args": sum(len(result.wrong_args) for result in scored),
            "unneeded": sum(len(result.unneeded) for result in scored),
            "routed_unneeded": sum(len(result.routed_unneeded) for result in scored),
            "model_calls": sum(sum(call["source"] == "model" for call in result.calls) for result in scored),
            "replies_with_number_flags": sum(bool(result.number_flags) for result in scored),
            # Failed cases a code route answered before the model was asked (see #939).
            "code_routed_failures": sum(not result.passed and result.code_routed for result in scored),
        },
        "cases": [{**result.__dict__, "code_routed": result.code_routed} for result in results],
    }
