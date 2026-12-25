"""Confirm-before-save proposals from chat (#901 §3, #1010).

``propose_food_log`` is available on every Player chat turn so text food
requests, follow-ups after a photo and food photos all show the same
confirm/edit card, using MAYOS Food library / Personal food data first.
On a photo turn the player model also gets the three photo-only ``propose_*``
tools (sets, cardio, body composition). A call saves nothing: it records a
proposal that rides this turn's done frame, and the app shows it as a card the
Player can edit, confirm or decline. Only a confirm writes, through the same
endpoints the Food log, the workout logger and the body composition view use.

The tool names and arguments match ``tests/eval/run_image_evaluation.py``
``TOOLS``, the shape the image evaluation measured; the values are normalized
here into the app's field names and ranges. A value outside its range is
dropped (shown empty for the Player to fill), never clamped into a new number.
"""

from __future__ import annotations

import json
import math
import re
import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from difflib import SequenceMatcher
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field

from agent.player_tools import PlayerReadTool
from core.food_search import food_match_rank, normalize_food_query

MAX_PROPOSAL_FOOD_ITEMS = 20
MAX_PROPOSAL_EXERCISES = 10
MAX_PROPOSAL_SETS_PER_EXERCISE = 20
MAX_PROPOSAL_NAME_CHARS = 120
DEFAULT_LIBRARY_PORTION_GRAMS = 100.0
_FOOD_FUZZY_THRESHOLD = 0.82
_ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06ff]")
_LEADING_EN_ARTICLE_RE = re.compile(r"^(?:a|an|the)\s+", re.IGNORECASE)
_ARABIC_DEFINITE_WORD_RE = re.compile(r"(?<![\u0600-\u06ff])ال(?=[\u0600-\u06ff]{2,})")

CARDIO_MACHINES = ("treadmill", "stairmaster", "bike", "elliptical", "rower", "outdoor_walk_run", "other")

_MACHINE_WORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("stairmaster", ("stair", "step mill", "stepmill", "climber", "سلم")),
    ("elliptical", ("elliptical", "cross trainer", "crosstrainer", "اليبتكال", "إليبتيكال")),
    ("rower", ("row", "erg", "تجديف")),
    ("bike", ("bike", "cycle", "cycling", "spin", "عجلة", "عجلة ثابتة", "بسكلتة")),
    ("treadmill", ("treadmill", "تريدميل", "مشاية", "سير")),
    ("outdoor_walk_run", ("outdoor", "walk outside", "run outside")),
)

TOOL_RESULT = json.dumps(
    {
        "status": "shown_to_player",
        "note": "The Player sees these values on a card to edit and confirm. Nothing is saved yet.",
    },
    separators=(",", ":"),
)


#: A number as the model writes it; a string such as "0.7 g" is parsed in code.
Num = float | str | None


class _Loose(BaseModel):
    # The model may add fields the eval schema doesn't list; they are ignored.
    model_config = ConfigDict(extra="ignore")


class FoodItemArg(_Loose):
    name: str = ""
    grams: Num = None
    count: Num = None
    calories: Num = None
    protein_g: Num = None
    carbs_g: Num = None
    fat_g: Num = None


class ProposeFoodLogArgs(_Loose):
    items: list[FoodItemArg] = Field(default_factory=list)
    eaten_again: bool = False


class SetArg(_Loose):
    weight_kg: Num = None
    reps: Num = None


class ExerciseArg(_Loose):
    exercise_name: str = ""
    sets: list[SetArg] = Field(default_factory=list)


class ProposeSetLogArgs(_Loose):
    exercises: list[ExerciseArg] = Field(default_factory=list)


class ProposeCardioLogArgs(_Loose):
    machine: str = ""
    minutes: Num = None
    distance_km: Num = None
    speed_kmh: Num = None
    incline_pct: Num = None
    level: Num = None
    watts: Num = None
    calories_kcal: Num = None


class ProposeBodyCompositionArgs(_Loose):
    test_date: str | None = None
    weight_kg: Num = None
    skeletal_muscle_kg: Num = None
    body_fat_kg: Num = None
    body_fat_pct: Num = None
    fat_free_mass_kg: Num = None
    bmr_kcal: Num = None
    visceral_fat_level: Num = None


def _number(value: Any, low: float, high: float, *, low_open: bool = False) -> float | None:
    """A finite number inside [low, high] (or (low, high]), else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        match = re.search(r"-?\d+(?:[.,]\d+)?", value)
        if match is None:
            return None
        value = match.group(0).replace(",", ".")
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    if number < low or number > high or (low_open and number == low):
        return None
    return round(number, 2)


def _whole(value: Any, low: int, high: int) -> int | None:
    number = _number(value, low, high)
    return None if number is None else int(round(number))


def _name(value: Any) -> str:
    return " ".join(str(value or "").split())[:MAX_PROPOSAL_NAME_CHARS]


def _strip_food_articles(name: str) -> str:
    """Drop leading EN/AR articles («الكشري» -> «كشري», "the koshary" -> "koshary")."""
    stripped = _LEADING_EN_ARTICLE_RE.sub("", name.strip())
    return _ARABIC_DEFINITE_WORD_RE.sub("", stripped).strip()


def _candidate_food_queries(name: str) -> tuple[str, ...]:
    raw = name.strip()
    stripped = _strip_food_articles(raw)
    return tuple(dict.fromkeys(query for query in (raw, stripped) if query))


def _personal_food_match(ledger: Any, queries: tuple[str, ...]) -> dict[str, Any] | None:
    lister = getattr(ledger, "list_personal_foods", None)
    if not callable(lister):
        return None
    try:
        foods = lister() or []
    except Exception:
        return None
    for candidate in queries:
        normalized = normalize_food_query(candidate)
        if len(normalized) < 2:
            continue
        ranked = []
        for food in foods:
            food_name = normalize_food_query(food.get("name"))
            rank = food_match_rank((food_name,), (), normalized)
            if rank == 0 or (rank == 1 and len(normalized) >= 3):
                ranked.append((rank, len(food_name), str(food.get("id") or ""), food))
        if ranked:
            return min(ranked, key=lambda row: row[:3])[-1]
    return None


def _library_food_sort_key(food: dict[str, Any], normalized_query: str) -> tuple[Any, ...]:
    names = [normalize_food_query(food.get("name"))]
    if food.get("arabic_name"):
        names.append(normalize_food_query(food.get("arabic_name")))
    aliases = [
        normalize_food_query(alias)
        for alias in (*(food.get("aliases_en") or ()), *(food.get("aliases_ar") or ()))
        if alias
    ]
    rank = food_match_rank(names, aliases, normalized_query)
    exact_match = rank == 0 or normalized_query in aliases
    return (
        0 if exact_match else 1,
        not bool(food.get("staple_roles")),
        not bool(food.get("reviewed")),
        rank if rank is not None else 9,
        len(str(food.get("name") or "")),
        str(food.get("id") or ""),
    )


def _fuzzy_library_food_match(store: Any, queries: tuple[str, ...]) -> dict[str, Any] | None:
    """Strict typo fallback against reviewed Food library entries («koshry», «كوشري»)."""
    index_getter = getattr(store, "_get_food_search_index", None)
    food_getter = getattr(store, "get_food_library_food", None)
    if not callable(index_getter) or not callable(food_getter):
        return None
    try:
        _revision, index = index_getter()
    except Exception:
        return None
    best: tuple[float, int, int, str] | None = None
    for candidate in queries:
        normalized = normalize_food_query(candidate)
        if len(normalized) < 4:
            continue
        query_arabic = bool(_ARABIC_CHAR_RE.search(normalized))
        for food_id, indexed in index.items():
            if not indexed.reviewed:
                continue
            for term in (*indexed.names, *indexed.aliases):
                if len(term) < 4 or bool(_ARABIC_CHAR_RE.search(term)) != query_arabic:
                    continue
                if abs(len(normalized) - len(term)) > 2:
                    continue
                ratio = SequenceMatcher(None, normalized, term).ratio()
                if ratio < _FOOD_FUZZY_THRESHOLD:
                    continue
                score = (ratio, 1 if indexed.staple else 0, -len(term), str(food_id))
                if best is None or score > best:
                    best = score
    if best is None:
        return None
    try:
        return food_getter(best[-1])
    except Exception:
        return None


def _match_mayos_food(
    name: str, store: Any, ledger: Any
) -> tuple[dict[str, Any], str] | tuple[None, None]:
    queries = _candidate_food_queries(name)
    if not queries:
        return None, None
    personal = _personal_food_match(ledger, queries)
    if personal is not None:
        return personal, "personal"
    searcher = getattr(store, "search_food_library", None)
    if not callable(searcher):
        return None, None
    for candidate in queries:
        normalized = normalize_food_query(candidate)
        if len(normalized) < 2:
            continue
        try:
            matches = searcher(candidate, limit=10) or []
        except Exception:
            return None, None
        if matches:
            best = min(matches, key=lambda food: _library_food_sort_key(food, normalized))
            # #1053: a loose hit on an unchecked entry («toast» -> "Toaster pastries")
            # is a wrong food; the model's estimate is better than that.
            if _library_food_sort_key(best, normalized)[0] == 0 or best.get("reviewed"):
                return best, "library"
    fuzzy = _fuzzy_library_food_match(store, queries)
    if fuzzy is not None:
        return fuzzy, "library"
    return None, None


#: USDA's own "usual amount" label; the list's first portion can be a
#: "1 cubic inch" sliver of bread (2.8 g, #1053).
_USDA_DEFAULT_PORTION_LABEL = "quantity not specified"


def _usual_portion(food: dict[str, Any]) -> tuple[float, str | None]:
    """Usual portion grams and label for a MAYOS food when the Player gave no grams."""
    portion_grams = _number(food.get("portion_grams"), 0, 5000, low_open=True)
    if portion_grams is not None:
        return portion_grams, _name(food.get("portion_label")) or None
    portions = [
        (grams, _name(portion.get("label")) or None)
        for portion in food.get("portions") or ()
        if isinstance(portion, dict)
        and (grams := _number(portion.get("grams"), 0, 5000, low_open=True)) is not None
    ]
    for grams, label in portions:
        if (label or "").casefold() == _USDA_DEFAULT_PORTION_LABEL:
            # The amount is the usual one, but its label says nothing to a Player.
            return grams, None
    if portions:
        return portions[0]
    return DEFAULT_LIBRARY_PORTION_GRAMS, None


def _library_food_item(
    food: dict[str, Any],
    source: str,
    stated_grams: float | None,
    fallback_name: str,
    language: str,
    count: float | None = None,
) -> dict[str, Any] | None:
    nutrients = food.get("nutrients") or {}
    kcal_100 = _number(nutrients.get("energy_kcal"), 0, 10000)
    if kcal_100 is None:
        return None
    if stated_grams is not None:
        grams, portion_label = stated_grams, None
    else:
        grams, portion_label = _usual_portion(food)
        if count is not None:
            # "2 eggs" is two usual portions (#1053).
            grams = round(grams * count, 2)
            if portion_label:
                portion_label = f"{count:g} × {portion_label}"
    per_100 = {
        "energy_kcal": kcal_100,
        "protein_g": _number(nutrients.get("protein_g"), 0, 1000),
        "carbohydrate_g": _number(nutrients.get("carbohydrate_g"), 0, 1000),
        "fat_g": _number(nutrients.get("fat_g"), 0, 1000),
    }

    def scaled(value: float | None) -> float | None:
        return None if value is None else round(value * grams / 100.0, 2)

    display_name = (
        _name(food.get("arabic_name"))
        if language == "ar"
        and food.get("arabic_name")
        and _ARABIC_CHAR_RE.search(fallback_name)
        else _name(food.get("name"))
    ) or fallback_name
    item: dict[str, Any] = {
        "name": display_name,
        "grams": grams,
        "energy_kcal": scaled(per_100["energy_kcal"]),
        "protein_g": scaled(per_100["protein_g"]),
        "carbohydrate_g": scaled(per_100["carbohydrate_g"]),
        "fat_g": scaled(per_100["fat_g"]),
        "source": source,
        "food_id": str(food["id"]),
        "nutrients_per_100g": per_100,
    }
    if portion_label:
        item["portion_label"] = portion_label
    return item


def normalize_food(
    args: ProposeFoodLogArgs,
    store: Any = None,
    ledger: Any = None,
    *,
    language: str = "en",
) -> dict[str, Any] | None:
    items = []
    for item in args.items[:MAX_PROPOSAL_FOOD_ITEMS]:
        name = _name(item.name)
        if not name:
            continue
        stated_grams = _number(item.grams, 0, 5000, low_open=True)
        count = _number(item.count, 0, 50, low_open=True)
        matched, source = _match_mayos_food(name, store, ledger)
        if matched is not None and source is not None:
            resolved = _library_food_item(matched, source, stated_grams, name, language, count)
            if resolved is not None:
                items.append(resolved)
                continue
        calories = _number(item.calories, 0, 10000)
        if calories is None:
            continue
        items.append({
            "name": name,
            "grams": stated_grams,
            "energy_kcal": calories,
            "protein_g": _number(item.protein_g, 0, 1000),
            "carbohydrate_g": _number(item.carbs_g, 0, 1000),
            "fat_g": _number(item.fat_g, 0, 1000),
            "source": "estimate",
        })
    return {"kind": "food", "items": items} if items else None


def normalize_sets(args: ProposeSetLogArgs, store: Any) -> dict[str, Any] | None:
    from service.chat_own_program import resolve_exercise_id

    exercises = []
    for exercise in args.exercises[:MAX_PROPOSAL_EXERCISES]:
        name = _name(exercise.exercise_name)
        sets = []
        for item in exercise.sets[:MAX_PROPOSAL_SETS_PER_EXERCISE]:
            reps = _whole(item.reps, 1, 200)
            if reps is None:
                continue
            sets.append({"weight_kg": _number(item.weight_kg, 0, 1000) or 0.0, "reps": reps})
        if not name or not sets:
            continue
        exercise_id = None
        library_name = None
        try:
            exercise_id = resolve_exercise_id(store, name) if store is not None else None
            entry = store.get_exercise_library_entry(exercise_id) if exercise_id else None
            library_name = entry.get("name") if entry else None
            if library_name is None:
                exercise_id = None
        except Exception:
            exercise_id, library_name = None, None
        exercises.append({
            "read_name": name,
            "exercise_id": exercise_id,
            "exercise_name": library_name,
            "sets": sets,
        })
    return {"kind": "sets", "exercises": exercises} if exercises else None


def cardio_machine(text: str) -> str:
    folded = text.casefold()
    for machine, words in _MACHINE_WORDS:
        if any(word in folded for word in words):
            return machine
    return "other"


def normalize_cardio(args: ProposeCardioLogArgs) -> dict[str, Any] | None:
    minutes = _whole(args.minutes, 1, 600)
    if minutes is None:
        return None
    distance_km = _number(args.distance_km, 0.001, 100)
    return {
        "kind": "cardio",
        "machine": cardio_machine(_name(args.machine)),
        "minutes": minutes,
        "distance_m": round(distance_km * 1000) if distance_km is not None else None,
        "speed_kmh": _number(args.speed_kmh, 0.1, 40),
        "incline_pct": _number(args.incline_pct, -10, 40),
        "level": _number(args.level, 1, 100),
        "watts": _number(args.watts, 1, 2500),
        "calories_kcal": _whole(args.calories_kcal, 1, 5000),
    }


def normalize_body_composition(args: ProposeBodyCompositionArgs) -> dict[str, Any] | None:
    weight = _number(args.weight_kg, 0, 400, low_open=True)
    if weight is None:
        return None
    test_date = None
    try:
        test_date = date.fromisoformat(str(args.test_date or "").strip()[:10]).isoformat()
    except ValueError:
        test_date = None
    return {
        "kind": "body_composition",
        "test_date": test_date,
        "weight_kg": weight,
        "skeletal_muscle_kg": _number(args.skeletal_muscle_kg, 0, 200, low_open=True),
        "body_fat_kg": _number(args.body_fat_kg, 0, 300),
        "body_fat_pct": _number(args.body_fat_pct, 1, 75),
        "fat_free_mass_kg": _number(args.fat_free_mass_kg, 0, 300, low_open=True),
        "bmr_kcal": _whole(args.bmr_kcal, 500, 6000),
        "visceral_fat_level": _number(args.visceral_fat_level, 1, 60),
    }


_TOOLS: tuple[tuple[str, str, type[BaseModel]], ...] = (
    ("propose_food_log",
     "Show food items on a confirm/edit card before they are added to today's Food log. "
     "Saves nothing until the Player taps Save. Pass each item's name and grams if stated "
     "(omit grams when the Player gave none so MAYOS uses the usual portion). "
     "Pass count for pieces the Player named without grams (\"2 eggs\" -> name egg, count 2). "
     "MAYOS fills macros from the Food library when the food is found; also provide estimated "
     "calories, protein_g, carbs_g, fat_g as fallback for foods not in the library. "
     "Set eaten_again only when the Player says they ate the same food again.",
     ProposeFoodLogArgs),
    ("propose_set_log",
     "Show performed sets to the Player to confirm before they are logged. "
     "Each exercise: exercise_name and its sets, each with weight_kg and reps.",
     ProposeSetLogArgs),
    ("propose_cardio_log",
     "Show a cardio session to the Player to confirm before it is logged: machine, minutes, "
     "distance_km, speed_kmh, incline_pct, level, watts, calories_kcal as shown.",
     ProposeCardioLogArgs),
    ("propose_body_composition",
     "Show body composition test results to the Player to confirm before they are saved: "
     "test_date (YYYY-MM-DD), weight_kg, skeletal_muscle_kg, body_fat_kg, body_fat_pct, "
     "fat_free_mass_kg, bmr_kcal, visceral_fat_level.",
     ProposeBodyCompositionArgs),
)

PROPOSAL_TOOL_NAMES = frozenset(name for name, _description, _schema in _TOOLS)
PHOTO_ONLY_PROPOSAL_TOOL_NAMES = PROPOSAL_TOOL_NAMES - {"propose_food_log"}


#: A meal saved this recently is the one a repeated "log it" points at (#1053).
RECENT_FOOD_LOG_WINDOW = timedelta(hours=3)


def _recently_logged_items(ledger: Any, proposal: dict[str, Any]) -> list[str] | None:
    """Names of a card whose every item was already saved in the recent window.

    A second «سجله» after Save must not offer the same meal again: the Player
    would log it twice. None when any item is new.
    """
    lister = getattr(ledger, "list_food_log_entries_created_since", None)
    if not callable(lister):
        return None
    since = (datetime.now(UTC) - RECENT_FOOD_LOG_WINDOW).isoformat()
    try:
        entries = lister(since) or []
    except Exception:
        return None
    saved = [
        (normalize_food_query(entry.get("name")), _number((entry.get("nutrients") or {}).get("energy_kcal"), 0, 100000))
        for entry in entries
    ]
    names = []
    for item in proposal["items"]:
        name = normalize_food_query(item.get("name"))
        kcal = item.get("energy_kcal")
        if not any(
            saved_name == name
            and (kcal is None or saved_kcal is None or abs(saved_kcal - kcal) <= max(15.0, 0.1 * kcal))
            for saved_name, saved_kcal in saved
        ):
            return None
        names.append(str(item.get("name")))
    return names or None


#: A typed "yes" under a food card: the app saved the card just before sending (#1053).
FOOD_CARD_CONFIRMATION_WORDS = frozenset({
    "yes", "yeah", "yep", "yup", "ok", "okay", "sure", "confirm", "confirmed", "i", "save",
    "it", "log", "done", "please", "pls", "aywa", "aiwa", "ah", "tamam", "tmam", "mashy",
    "mashi", "sagelo", "sagel", "ايوه", "ايوة", "أيوه", "أيوة", "اه", "آه", "تمام", "ماشي",
    "اكيد", "أكيد", "اوكي", "أوكي", "سجل", "سجله", "سجلها", "احفظ", "احفظه", "احفظها", "اكد",
    "أكد", "موافق",
})
_FILLER_ONLY = frozenset({"i", "it", "please", "pls"})
#: How recent the card save behind a typed "yes" is.
CARD_SAVE_WINDOW = timedelta(seconds=90)


def is_food_card_confirmation(text: str) -> bool:
    words = re.sub(r"[^\w\s]", " ", (text or "").casefold()).split()
    return (
        0 < len(words) <= 4
        and all(word in FOOD_CARD_CONFIRMATION_WORDS for word in words)
        and not all(word in _FILLER_ONLY for word in words)
    )


def chat_card_reply_language(ledger: Any, fallback_texts: Sequence[str] = ()) -> str:
    """Language for a chat-card outcome line from the latest assistant message (#1107)."""
    history = ledger.get_chat_history(limit=10) or []
    latest_assistant = next(
        (
            str(item.get("content") or "")
            for item in reversed(history)
            if item.get("role") == "assistant"
        ),
        "",
    )
    if latest_assistant:
        return "ar" if _ARABIC_CHAR_RE.search(latest_assistant) else "en"
    if any(_ARABIC_CHAR_RE.search(str(text or "")) for text in fallback_texts):
        return "ar"
    return "en"


def format_saved_body_composition_reply(language: str) -> str:
    """Fixed assistant chat line for a body composition test saved from a chat card (#1107)."""
    if language == "ar":
        return "اتسجّل ✓ نتيجة قياس الجسم بتاعتك بقت في التقدّم."
    return "Saved ✓ your body composition test is in Progress."


def _entry_date(entry: dict[str, Any]) -> date | None:
    raw = entry.get("entry_date")
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            return date.fromisoformat(raw.strip()[:10])
        except ValueError:
            return None
    return None


def format_saved_food_reply(
    entries: Sequence[dict[str, Any]], language: str, *, today: date | None = None
) -> str:
    """Fixed assistant chat line for foods saved from a chat card (#1053, #1107)."""
    names = "، ".join if language == "ar" else ", ".join
    listed = names(str(entry["name"]) for entry in entries)
    kcal = round(sum(
        _number((entry.get("nutrients") or {}).get("energy_kcal"), 0, 100000) or 0 for entry in entries
    ))
    entry_dates = {parsed for entry in entries if (parsed := _entry_date(entry)) is not None}
    is_yesterday = today is not None and entry_dates == {today - timedelta(days=1)}
    if language == "ar":
        day_label = "إمبارح" if is_yesterday else "النهارده"
        return f"اتسجّل ✓ {listed} في سجل أكل {day_label} (≈ {kcal} kcal)."
    day_label = "yesterday's" if is_yesterday else "today's"
    return f"Saved ✓ {listed} {'is' if len(entries) == 1 else 'are'} in {day_label} Food log (≈ {kcal} kcal)."


def just_saved_food_reply(
    ledger: Any, query: str, language: str, *, today: date | None = None
) -> str | None:
    """The code-made reply after a typed "yes" saved a food card (#1053).

    None when nothing was saved from chat in the last moments, so the turn
    routes as usual (an edited card is not saved by a typed "yes").
    """
    lister = getattr(ledger, "list_food_log_entries_created_since", None)
    if not callable(lister) or not is_food_card_confirmation(query):
        return None
    since = (datetime.now(UTC) - CARD_SAVE_WINDOW).isoformat()
    try:
        entries = [
            entry for entry in lister(since) or []
            # Chat saves are named Quick adds; a food logged in the Nutrition tab is not.
            if entry.get("kind") == "quick_add"
            and str(entry.get("name") or "").strip() not in ("", "quick_add", "Quick add")
        ]
    except Exception:
        return None
    if not entries:
        return None
    resolved_today = today
    if resolved_today is None:
        from service.weight_history import player_local_date

        resolved_today = player_local_date(ledger, str(ledger.ledger_id))
    return format_saved_food_reply(entries, language, today=resolved_today)


def _already_logged_result(names: list[str]) -> str:
    return json.dumps(
        {
            "status": "already_logged",
            "items": names,
            "note": "These were already saved to today's Food log, so no card was shown. "
                    "Say they're already logged; if the Player ate them again, call "
                    "propose_food_log again with eaten_again true.",
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _food_tool_result(proposal: dict[str, Any]) -> str:
    """Return resolved card values to the model so its reply matches MAYOS data."""
    summary = [
        {
            key: item[key]
            for key in (
                "name", "grams", "portion_label", "energy_kcal",
                "protein_g", "carbohydrate_g", "fat_g", "source",
            )
            if key in item and item[key] is not None
        }
        for item in proposal["items"]
    ]
    return json.dumps(
        {
            "status": "shown_to_player",
            "items": summary,
            "note": "The Player sees these values on a card to edit and confirm. Nothing is saved yet.",
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


def build_photo_proposal_tools(
    proposals: list[dict[str, Any]],
    store: Any,
    *,
    ledger: Any = None,
    language: str = "en",
    include_photo_only: bool = True,
) -> tuple[list[StructuredTool], dict[str, PlayerReadTool]]:
    """This turn's propose_* tools; each call appends to ``proposals``.

    ``propose_food_log`` is always included (#1010); the photo-only tools
    (sets, cardio, body composition) are included when ``include_photo_only``
    is True. One proposal per kind per turn: a later call of the same kind
    replaces the earlier one, so the Player never sees two cards for the same
    thing.
    """

    def record(kind_tool: str, args: BaseModel) -> str:
        if kind_tool == "propose_food_log":
            proposal = normalize_food(args, store, ledger, language=language)
        elif kind_tool == "propose_set_log":
            proposal = normalize_sets(args, store)
        elif kind_tool == "propose_cardio_log":
            proposal = normalize_cardio(args)
        else:
            proposal = normalize_body_composition(args)
        if proposal is None:
            return json.dumps(
                {"status": "not_shown", "note": "No usable values; ask the Player for them."},
                separators=(",", ":"),
            )
        if kind_tool == "propose_food_log" and not getattr(args, "eaten_again", False):
            logged = _recently_logged_items(ledger, proposal)
            if logged:
                return _already_logged_result(logged)
        proposal = {"id": str(uuid.uuid4()), **proposal}
        proposals[:] = [item for item in proposals if item["kind"] != proposal["kind"]]
        proposals.append(proposal)
        if kind_tool == "propose_food_log":
            return _food_tool_result(proposal)
        return TOOL_RESULT

    tools: list[StructuredTool] = []
    definitions: dict[str, PlayerReadTool] = {}
    selected = _TOOLS if include_photo_only else tuple(
        entry for entry in _TOOLS if entry[0] == "propose_food_log"
    )
    for name, description, schema in selected:
        def run(_name: str = name, _schema: type[BaseModel] = schema, **kwargs: Any) -> str:
            return record(_name, _schema(**kwargs))

        tools.append(StructuredTool.from_function(
            func=run, name=name, description=description, args_schema=schema,
        ))
        definitions[name] = PlayerReadTool(
            name=name,
            description=description,
            args_schema=schema,
            reader=lambda _ledger: {},
            status_en="Preparing a card for you to confirm…",
            status_ar="بجهزلك كارت تأكده…",
        )
    return tools, definitions
