"""A Player's own program, written in chat, saved after a one-word yes (#934).

Code reads the days, exercise names and set counts from the assistant's reply,
maps every name to the Exercise library and builds the program the Player
confirms. The model never saves it: an unknown name, a restricted movement or a
Coach-controlled program stops the change before anything is offered.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from agent.ProgramState import MAX_EXERCISES_PER_DAY, MAX_PROGRAM_DAYS, PersistedProgramSchema
from service.program_edit import player_set_prescription
from service.programs import player_controls_program

_ORDINALS = {"الأول": 1, "الاول": 1, "التاني": 2, "الثاني": 2, "التالت": 3, "الثالث": 3,
             "الرابع": 4, "الخامس": 5}
#: "اليوم 1 - Push:" / "يوم 2: Pull" / "Day 3 – Legs + Abs:" / "Day 1 (Push):" / "اليوم الأول - Push:"
_DAY_HEADER_RE = re.compile(
    r"(?:اليوم|يوم|day)\s*(?:(?P<order>\d{1,2})|(?P<word>" + "|".join(_ORDINALS) + r"))"
    r"\s*(?:[-–—:]|\()\s*(?P<name>[^:\n«»()]{1,40}?)\s*\)?\s*:",
    re.IGNORECASE,
)
#: "Leg presses 3", "Leg presses x3", "Leg presses: 3 sets", "Leg press 3x10", "Leg press 3 sets of 8-12"
_ITEM_RE = re.compile(
    r"^(?P<name>[A-Za-z][A-Za-z0-9 '’\-+/().&]*?[A-Za-z)])\s*(?:[x×:-]\s*)?(?P<sets>\d{1,2})"
    r"\s*(?:sets?|سيتات|سيت)?(?:\s*(?:[x×*]|of)\s*\d{1,2}(?:\s*[-–]\s*\d{1,2})?\s*(?:reps?|عدات|عدة)?)?$",
    re.IGNORECASE,
)
_NOISE_RE = re.compile(r"\*\*|__|«|»|“|”|الجزء\s*\d+\s*:?|part\s*\d+\s*:?", re.IGNORECASE)
_SPLIT_RE = re.compile(r"[,،؛;\n]+")
MIN_DAYS = 2
MAX_SETS = 10


@dataclass(frozen=True)
class OwnProgramDay:
    name: str
    exercises: tuple[tuple[str, int], ...]  # (name as written, working sets)


def parse_own_program(text: str) -> list[OwnProgramDay] | None:
    """The days in a reply that writes out a whole program; None when it doesn't."""
    cleaned = _NOISE_RE.sub(" ", text or "")
    headers = list(_DAY_HEADER_RE.finditer(cleaned))
    if len(headers) < MIN_DAYS or len(headers) > MAX_PROGRAM_DAYS:
        return None
    days: list[OwnProgramDay] = []
    for index, header in enumerate(headers):
        end = headers[index + 1].start() if index + 1 < len(headers) else len(cleaned)
        items = []
        for chunk in _SPLIT_RE.split(cleaned[header.end():end]):
            match = _ITEM_RE.match(" ".join(chunk.split()))
            if match is None:
                continue
            items.append((match.group("name").strip(), int(match.group("sets"))))
        if not items or len(items) > MAX_EXERCISES_PER_DAY:
            return None
        days.append(OwnProgramDay(" ".join(header.group("name").split()), tuple(items)))
    orders = [int(h.group("order")) if h.group("order") else _ORDINALS[h.group("word")] for h in headers]
    if orders != list(range(1, len(headers) + 1)):
        return None
    return days


def resolve_exercise_id(store: Any, name: str) -> str | None:
    """The one Exercise library entry a written name means, or None."""
    exact = getattr(store, "find_unique_exercise_id_by_exact_name", None)
    if callable(exact):
        for candidate in dict.fromkeys((name, _singular(name))):
            found = exact(candidate)
            if found:
                return str(found)
    search = getattr(store, "find_exercises_by_name", None)
    if not callable(search):
        return None
    wanted = _words(_singular(name))
    if not wanted:
        return None
    matches = {
        str(row["id"]) for row in search(_singular(name), limit=5)
        if _words(row.get("name") or "") == wanted
    }
    return matches.pop() if len(matches) == 1 else None


def _singular(name: str) -> str:
    words = name.split()
    if words and len(words[-1]) > 3 and words[-1].casefold().endswith("es") and words[-1][-3:-2].casefold() in "sxh":
        words[-1] = words[-1][:-2]
    elif words and len(words[-1]) > 3 and words[-1].casefold().endswith("s") and not words[-1].casefold().endswith("ss"):
        words[-1] = words[-1][:-1]
    return " ".join(words)


def _words(name: str) -> frozenset[str]:
    return frozenset(_singular(word) for word in re.findall(r"[a-z0-9]+", name.casefold()))


@dataclass(frozen=True)
class OwnProgramPlan:
    days: list[dict[str, Any]]          # [{"name", "exercises": [{"exercise_id", "sets"}]}]
    unknown: list[str]
    blocked: str | None                 # "coach_controlled" | "no_program" | "restricted" | None


def plan_own_program(store: Any, ledger: Any, player_account_id: Any, parsed: list[OwnProgramDay]) -> OwnProgramPlan:
    if not player_controls_program(store, ledger, player_account_id):
        return OwnProgramPlan([], [], "coach_controlled")
    unknown: list[str] = []
    days: list[dict[str, Any]] = []
    for day in parsed:
        exercises = []
        for name, sets in day.exercises:
            exercise_id = resolve_exercise_id(store, name)
            if exercise_id is None:
                unknown.append(name)
                continue
            exercises.append({"exercise_id": exercise_id, "sets": max(1, min(int(sets), MAX_SETS))})
        days.append({"name": day.name, "exercises": exercises})
    if unknown:
        return OwnProgramPlan([], list(dict.fromkeys(unknown)), None)
    if _restricted(store, ledger, days):
        return OwnProgramPlan([], [], "restricted")
    return OwnProgramPlan(days, [], None)


def _restricted(store: Any, ledger: Any, days: list[dict[str, Any]]) -> bool:
    from core.movement_restrictions import is_movement_restricted

    restrictions = (ledger.get_player_profile() or {}).get("movement_restrictions", ())
    if not restrictions:
        return False
    return any(
        is_movement_restricted(store.get_exercise_library_entry(item["exercise_id"]) or {}, "", restrictions)
        for day in days for item in day["exercises"]
    )


def build_program(store: Any, ledger: Any, days: list[dict[str, Any]]) -> dict[str, Any]:
    """The program payload for the confirmed days; validated, not saved."""
    built_days = []
    for order, day in enumerate(days, start=1):
        exercises = []
        for item in day["exercises"]:
            exercises.append({
                "exercise_id": item["exercise_id"], "target_sets": item["sets"],
                **player_set_prescription(store, ledger, item["exercise_id"], item["sets"]),
            })
        built_days.append({"day_name": day["name"], "day_order": order, "week_order": 1, "exercises": exercises})
    program = {
        "program_name": f"My {len(days)}-day program",
        "split_type": "custom",
        "weekly_frequency": len(days),
        "instructions": "",
        "days": built_days,
        "weeks": [],
    }
    return PersistedProgramSchema.model_validate(program).model_dump(exclude_none=True)


def save_own_program(store: Any, ledger: Any, player_account_id: Any, days: list[dict[str, Any]], expected_version: Any) -> str | None:
    """Saves the confirmed program as one new version; an error code when it can't."""
    active = ledger.get_active_program()
    if getattr(active, "version", None) != expected_version:
        return "program_changed"
    if not player_controls_program(store, ledger, player_account_id):
        return "coach_controlled"
    ledger.save_training_program(build_program(store, ledger, days), published_by_coach_account_id=None)
    return None
