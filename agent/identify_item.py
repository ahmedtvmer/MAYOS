"""What is this machine or food? Program first, buttons, corrections (#1064, #1014).

On a photo turn, or when the Player asks what an exercise, machine or food is,
the model calls ``identify_item`` with its best 1-3 candidate names. Code, not
the model, decides what they match:

* an exercise in the Player's active program comes first ("Looks like the Pec
  Deck from your Push day"), with Yes/No buttons;
* exact or reviewed library matches get profile buttons that open the exercise
  or food profile (at most 3); a weak match gets none.

When the Player then says it is already in their program («ماهو عندي اصلا»,
"it's on my push day"), ``correction_reply`` answers from the program in code,
so the assistant never insists that a program exercise is missing.
"""

from __future__ import annotations

import json
import re
import uuid
from difflib import SequenceMatcher
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field

from agent.player_tools import PlayerReadTool
from agent.reply_actions import (
    ACTION_KIND_OPEN_EXERCISE,
    ACTION_KIND_OPEN_FOOD,
    choice_actions,
    open_profile_action,
    yes_no_actions,
)

IDENTIFY_TOOL = "identify_item"
IDENTIFY_OFFER_KIND = "identification"
MAX_CANDIDATES = 3
MAX_PROFILE_BUTTONS = 3
_NAME_MATCH = 0.82

IDENTIFY_DESCRIPTION = (
    "Call this when the Player asks what an exercise, gym machine or food is (from a photo or "
    "in words). Give your best 1-3 candidate names, most likely first. The result says which "
    "one is in the Player's own program; lead with that one (\"Looks like the Pec Deck from "
    "your Push day\"). When candidates differ, say you're not sure and name them; never state "
    "one guess as fact. Buttons to confirm and to open the profile are added for you."
)

_WHAT_IS_THIS = re.compile(
    r"(?:\bwhat(?:'s| is)\s+(?:this|that|the)\b|\bwhich\s+(?:machine|exercise)\b|"
    r"\bwhat\s+(?:machine|exercise)\b|ايه\s*(?:ده|دا|دي|التمرين|الجهاز|الماكينة|الاكلة|الأكلة)|"
    r"إيه\s*(?:ده|دا|دي|التمرين|الجهاز)|\beh\s*(?:da|dah|el\s*tamreen|el\s*gehaz)\b)",
    re.IGNORECASE,
)

# "It's in my program" / "I already have it" / "it's on push day" (EN, AR, Franco).
_IN_PROGRAM = re.compile(
    r"(?:\bin\s+my\s+(?:program|plan|routine)\b|\balready\s+(?:have|got|do)\b|\bi\s+(?:have|do)\s+it\b|"
    r"\bit'?s\s+(?:on|in)\s+(?:my\s+)?\w+\s+day\b|\bon\s+(?:my\s+)?\w+\s+day\b|\bcheck\s+(?:my\s+)?program\b|"
    r"عندي|موجود|في\s*(?:البرنامج|برنامجي)|يوم\s*ال|راجع\s*البرنامج|"
    r"\b3andi|\b3andy|\bmawgood|\bmwgod|\bfel\s*program)",
    re.IGNORECASE,
)


class IdentifyArgs(BaseModel):
    model_config = ConfigDict(extra="ignore")
    kind: str = Field(default="exercise", description="exercise (or machine) or food")
    candidates: list[str] = Field(default_factory=list, description="1-3 names, most likely first")


def asks_what_it_is(query: str) -> bool:
    return bool(_WHAT_IS_THIS.search(str(query or "")))


def says_in_program(query: str) -> bool:
    return bool(_IN_PROGRAM.search(str(query or "")))


def _norm(text: Any) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", str(text or "").casefold()).split())


#: Equipment words: a cable chest press is not the plate-loaded chest press
#: (staging 2026-12-17), so differing equipment never counts as the same machine.
_EQUIPMENT = {
    "cable": "cable", "plate": "plate", "loaded": "plate", "smith": "smith",
    "dumbbell": "dumbbell", "barbell": "barbell", "machine": "machine", "lever": "plate",
    "hammer": "plate", "bodyweight": "bodyweight", "band": "band", "kettlebell": "kettlebell",
}


def _equipment(text: str) -> set[str]:
    return {_EQUIPMENT[word] for word in _norm(text).split() if word in _EQUIPMENT}


def _compatible_exercise(left: str, right: str) -> bool:
    """Rejects differing equipment (cable vs plate-loaded) or opposite direction (reverse)."""
    a, b = _norm(left), _norm(right)
    if not a or not b:
        return False
    left_words, right_words = set(a.split()), set(b.split())
    if ("reverse" in left_words) != ("reverse" in right_words):
        return False
    left_kit, right_kit = _equipment(a), _equipment(b)
    # "machine" is the generic word: a pec deck machine matches "Pec deck".
    left_spec, right_spec = left_kit - {"machine"}, right_kit - {"machine"}
    if left_spec and right_spec and not (left_spec & right_spec):
        return False
    if (left_spec and right_kit == {"machine"}) or (right_spec and left_kit == {"machine"}):
        return False
    return True


def _similar(left: str, right: str) -> bool:
    a, b = _norm(left), _norm(right)
    if not _compatible_exercise(a, b):
        return False
    if a == b or (len(a) >= 5 and a in b) or (len(b) >= 5 and b in a):
        return True
    return SequenceMatcher(None, a, b).ratio() >= _NAME_MATCH


def program_exercises(program: Any) -> list[dict[str, str]]:
    """Every exercise in the active program with its day, first occurrence only."""
    if program is None:
        return []
    from agent.program_weeks import normalize_program_weeks

    seen: set[str] = set()
    rows: list[dict[str, str]] = []
    for week in normalize_program_weeks(program):
        for day in week.get("days") or []:
            day_name = str(day.get("day_name") or day.get("name") or "").strip()
            for exercise in day.get("exercises") or []:
                exercise_id = str(exercise.get("exercise_id") or "").strip()
                name = str(exercise.get("exercise_name") or "").strip()
                if not exercise_id or exercise_id in seen:
                    continue
                seen.add(exercise_id)
                rows.append({"exercise_id": exercise_id, "name": name, "day": day_name})
    return rows


def _library_ids(store: Any, name: str) -> list[str]:
    finder = getattr(store, "find_exercises_by_name", None)
    if not callable(finder):
        return []
    try:
        return [str(row.get("id") or row.get("exercise_id") or "") for row in finder(name, limit=3) or []]
    except Exception:
        return []


def _exact_library_exercise(store: Any, name: str) -> str | None:
    exact = getattr(store, "find_unique_exercise_id_by_exact_name", None)
    if not callable(exact):
        return None
    try:
        return exact(name)
    except Exception:
        return None


def match_exercises(candidates: list[str], program: list[dict[str, str]], store: Any) -> dict[str, Any]:
    """Program matches first, then exact library matches; nothing on weak matches."""
    program_hits: list[dict[str, str]] = []
    library_hits: list[dict[str, str]] = []
    by_id = {row["exercise_id"]: row for row in program}
    for candidate in candidates:
        hit = next((row for row in program if _similar(candidate, row["name"])), None)
        if hit is None:
            hit = next(
                (by_id[i] for i in _library_ids(store, candidate)
                 if i in by_id and _compatible_exercise(candidate, by_id[i]["name"])),
                None,
            )
        if hit is not None and hit not in program_hits:
            program_hits.append(hit)
            continue
        exact = _exact_library_exercise(store, candidate)
        if exact and exact not in by_id and all(row["exercise_id"] != exact for row in library_hits):
            library_hits.append({"exercise_id": exact, "name": candidate})
    return {"program": program_hits, "library": library_hits}


def match_foods(candidates: list[str], store: Any, ledger: Any) -> list[dict[str, str]]:
    from agent.photo_proposals import _match_mayos_food

    hits: list[dict[str, str]] = []
    for candidate in candidates:
        food, source = _match_mayos_food(candidate, store, ledger)
        if food is None or source != "library":
            continue
        food_id = str(food.get("id") or food.get("food_id") or "")
        if food_id and all(hit["food_id"] != food_id for hit in hits):
            hits.append({"food_id": food_id, "name": str(food.get("name") or candidate)})
    return hits


def _clean_candidates(values: list[Any]) -> list[str]:
    out: list[str] = []
    for value in values or []:
        text = " ".join(str(value or "").split())[:80]
        if text and text.casefold() not in {item.casefold() for item in out}:
            out.append(text)
    return out[:MAX_CANDIDATES]


def build_identify_tool(
    ledger: Any, store: Any, found: list[dict[str, Any]],
) -> tuple[list[StructuredTool], dict[str, PlayerReadTool]]:
    """This turn's ``identify_item`` tool; the latest call's matches land in ``found``."""

    def run(**kwargs: Any) -> str:
        args = IdentifyArgs(**kwargs)
        candidates = _clean_candidates(args.candidates)
        if not candidates:
            return json.dumps({"status": "no_candidates"}, separators=(",", ":"))
        if args.kind.strip().casefold() == "food":
            foods = match_foods(candidates, store, ledger)
            found[:] = [{"kind": "food", "candidates": candidates, "foods": foods}]
            return json.dumps({"status": "ok", "mayos_foods": [food["name"] for food in foods]},
                              separators=(",", ":"))
        program = program_exercises(ledger.get_active_program_view() if ledger is not None else None)
        matches = match_exercises(candidates, program, store)
        found[:] = [{"kind": "exercise", "candidates": candidates, **matches}]
        lead = matches["program"][0] if matches["program"] else None
        return json.dumps(
            {
                "status": "ok",
                "in_program": [{"name": row["name"], "day": row["day"]} for row in matches["program"]],
                "instruction": (
                    f"Lead with: it looks like {lead['name']} from the Player's {lead['day']} day."
                    if lead else
                    "None of these is in the Player's program. If unsure, name the candidates."
                ),
            },
            separators=(",", ":"),
        )

    tool = StructuredTool.from_function(
        func=run, name=IDENTIFY_TOOL, description=IDENTIFY_DESCRIPTION, args_schema=IdentifyArgs,
    )
    definition = PlayerReadTool(
        name=IDENTIFY_TOOL,
        description=IDENTIFY_DESCRIPTION,
        args_schema=IdentifyArgs,
        reader=lambda _ledger: {},
        status_en="Checking your program…",
        status_ar="ببص في برنامجك…",
    )
    return [tool], {IDENTIFY_TOOL: definition}


def _open_exercise(row: dict[str, str]) -> dict[str, Any] | None:
    return open_profile_action(
        ACTION_KIND_OPEN_EXERCISE, row["exercise_id"],
        label_en=f"Open {row['name']}", label_ar=f"افتح {row['name']}",
    )


_DENIES_PROGRAM = re.compile(
    r"(?:\bnot\s+in\s+your\s+(?:program|plan|routine)\b|\bisn'?t\s+in\s+your\s+(?:program|plan|routine)\b|"
    r"مش\s*(?:موجود\s*)?في\s*(?:برنامجك|البرنامج)|ليس\s*(?:موجودًا\s*)?في\s*(?:برنامجك|البرنامج))",
    re.IGNORECASE,
)


def _names_in(text: str, name: str) -> bool:
    if _DENIES_PROGRAM.search(text or ""):
        return False
    core = re.sub(r"\s*\([^)]*\)", "", name).strip()
    return bool(core) and _norm(core) in _norm(text)


def identification_actions(found: list[dict[str, Any]], reply: str | None = None) -> list[dict[str, Any]]:
    """Yes/No for a program match plus profile buttons (program first, at most 3).

    Yes/No appears only when the reply leads with that program exercise: a
    reply that says "not in your program" never gets "Yes, that's it".
    """
    if not found:
        return []
    result = found[-1]
    if result["kind"] == "food":
        return [action for food in result["foods"][:MAX_PROFILE_BUTTONS]
                if (action := open_profile_action(
                    ACTION_KIND_OPEN_FOOD, food["food_id"],
                    label_en=f"Open {food['name']}", label_ar=f"افتح {food['name']}"))]
    denied = reply is not None and bool(_DENIES_PROGRAM.search(reply))
    rows = (result["library"] if denied else [*result["program"], *result["library"]])[:MAX_PROFILE_BUTTONS]
    actions: list[dict[str, Any]] = []
    if not denied and result["program"] and (reply is None or _names_in(reply, result["program"][0]["name"])):
        actions += yes_no_actions(uuid.uuid4().hex, offer_kind=IDENTIFY_OFFER_KIND,
                                  yes_en="Yes, that's it", yes_ar="أيوه، هو ده",
                                  no_en="No", no_ar="لأ")
    actions += [action for row in rows if (action := _open_exercise(row))]
    return actions


def _day_named(query: str, program: list[dict[str, str]]) -> str | None:
    text = _norm(query)
    days = sorted({row["day"] for row in program if row["day"]}, key=len, reverse=True)
    return next((day for day in days if _norm(day) and _norm(day) in text), None)


def correction_reply(
    query: str,
    latest_actions: list[dict[str, Any]] | None,
    ledger: Any,
    language: str,
) -> dict[str, Any] | None:
    """Answers "it's already in my program" after an identification, in code."""
    opened = [action for action in latest_actions or [] if action.get("kind") == ACTION_KIND_OPEN_EXERCISE]
    identified = any(action.get("offer_kind") == IDENTIFY_OFFER_KIND for action in latest_actions or [])
    if not (opened or identified) or not says_in_program(query):
        return None
    program = program_exercises(ledger.get_active_program_view())
    if not program:
        return None
    arabic = str(language or "").startswith("ar")
    by_id = {row["exercise_id"]: row for row in program}
    hit = next((by_id[a["exercise_id"]] for a in opened if a.get("exercise_id") in by_id), None)
    if hit is not None:
        text = (f"عندك حق، ده {hit['name']} من يوم {hit['day']} في برنامجك." if arabic
                else f"You're right, it's {hit['name']} from your {hit['day']} day.")
        action = _open_exercise(hit)
        return {"response_content": text, "reply_actions": [action] if action else []}
    day = _day_named(query, program)
    options = [row for row in program if day is None or row["day"] == day][:6]
    text = (f"عندك حق، خليني أتأكد: أنهي تمرين فيهم{(' من يوم ' + day) if day else ''}؟" if arabic
            else f"You're right, let me check: which one is it{(' from your ' + day + ' day') if day else ''}?")
    return {
        "response_content": text,
        "reply_actions": choice_actions(
            uuid.uuid4().hex,
            [(row["name"], row["name"], f"It's {row['name']}") for row in options],
            offer_kind=IDENTIFY_OFFER_KIND,
        ),
    }


def yes_no_reply(query: str, latest_actions: list[dict[str, Any]] | None, language: str) -> dict[str, Any] | None:
    """The Player's Yes/No on an identification, answered in code."""
    from agent.reply_actions import parse_offer_decision

    yes_no = [a for a in latest_actions or [] if a.get("offer_kind") == IDENTIFY_OFFER_KIND
              and str(a.get("answer") or "").split(" ")[0] in {"yes", "no"}]
    if not yes_no:
        return None
    decision, is_button = parse_offer_decision(query, yes_no[0].get("offer_id"))
    if not is_button or decision is None:
        return None
    opened = [a for a in latest_actions or [] if a.get("kind") == ACTION_KIND_OPEN_EXERCISE]
    arabic = str(language or "").startswith("ar")
    if decision == "yes":
        return {"response_content": "تمام 💪" if arabic else "Great 💪", "reply_actions": opened[:1]}
    others = opened[1:]
    if not others:
        text = ("تمام. قولي اسم الجهاز، أو صوّره تاني من قريب ومعاه سؤالك." if arabic
                else "Got it. Tell me the machine's name, or send a closer photo with your question.")
        return {"response_content": text, "reply_actions": []}
    names = [re.sub(r"^(?:Open|افتح)\s+", "", str(a.get("label_en") or "")).strip() for a in others]
    text = ("تمام، يمكن يكون واحد من دول؟ دوس عليه، ولو مش منهم قولي اسمه أو صوّره تاني." if arabic
            else "Got it. Could it be one of these? Tap it, or tell me its name or send another photo.")
    choices = choice_actions(
        uuid.uuid4().hex,
        [(name, name, f"It's the {name}") for name in names if name],
        offer_kind=IDENTIFY_OFFER_KIND,
    )
    return {"response_content": text, "reply_actions": [*choices, *others]}
