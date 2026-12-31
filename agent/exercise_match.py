"""Match a Player's words to an Exercise across program, library and history (#1088).

This module answers "which Exercise do these words mean?" against a Training
program, the Exercise library, and workout history without calling a language
model. Its helpers and the Arabic exercise-term table moved here verbatim from
``agent/assistant_graph.py``; rule unification follows in #1089.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

from agent.fitness_abbreviations import expand_fitness_abbreviations
from agent.telemetry_reconciler import clean_movement_stem
from core.arabic import normalize_arabic_text
from database.exercise_library.lookup import FUZZY_NAME_MATCH_THRESHOLD
from database.exercise_library.names import near_miss_exercise_ids
from database.shared import _normalize_exercise_name
from utils.logger import MayosLogger

logger = MayosLogger().get_logger(__name__)

SUBSTITUTION_SOURCE_SIMILARITY_THRESHOLD = 0.70
SUBSTITUTION_LOOSE_FIT_SCORE = 0.90

_SOURCE_ARTICLE_WORDS = frozenset({"a", "an", "the", "el", "al", "ال"})
_SUBSTITUTION_WORD_FIT_SCORE = 0.95
_SUBSTITUTION_FUZZY_CAP = 0.89
_LOOSE_FIT_DROPPED_WORDS = frozenset({
    "barbell", "dumbbell", "db", "bb", "cable", "machine", "smith",
    "band", "kettlebell", "ez", "bar", "plate", "loaded", "weighted",
    "on", "with", "using",
})
_BENCH_PRESS_EXCLUDED_WORDS = frozenset({
    "leg", "shoulder", "overhead", "military", "calf",
})
_DISTINGUISHING_WORDS = frozenset({
    "incline", "decline", "flat", "seated", "lying", "standing",
    "kneeling", "preacher", "hammer", "reverse", "front", "lateral",
    "leg", "calf", "hip", "chest", "shoulder", "overhead",
    "romanian", "hack", "sumo", "goblet",
})


def _singularize_match_word(word: str) -> str:
    if len(word) > 3 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("ches", "shes", "xes")):
        return word[:-2]
    if len(word) > 2 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _source_match_words(name: str) -> tuple[str, ...]:
    """Normalized words of an exercise name (case/punctuation/article-insensitive,
    including equipment words), sorted so word order does not matter."""
    words: list[str] = []
    for raw in re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", name).casefold()):
        if raw in _SOURCE_ARTICLE_WORDS:
            continue
        if raw.startswith("ال") and len(raw) > 2:
            raw = raw[2:]
        if raw:
            words.append(_singularize_match_word(raw))
    return tuple(sorted(words))


def is_exact_exercise_match(source_name: str, exercise_name: str) -> bool:
    source_words = _source_match_words(source_name)
    return bool(source_words) and source_words == _source_match_words(exercise_name)


def _is_word_fit_source_match(source_name: str, exercise_name: str) -> bool:
    """True when the exercise name contains every word requested (#1087 Rule 5)."""
    source_words = _source_match_words(source_name)
    if not source_words:
        return False
    exercise_words = set(_source_match_words(exercise_name))
    return all(word in exercise_words for word in source_words)


def _is_loose_fit_source_match(source_name: str, exercise_name: str) -> bool:
    """True when every non-equipment/filler request word appears in the exercise
    name, or 'bench' is dropped leaving only 'press' on a non-excluded press (#1087)."""
    source_words = _source_match_words(source_name)
    if not source_words:
        return False
    core = tuple(word for word in source_words if word not in _LOOSE_FIT_DROPPED_WORDS)
    if not core:
        return False
    exercise_words = set(_source_match_words(exercise_name))
    if all(word in exercise_words for word in core):
        return True
    if core == ("bench", "press") and "press" in exercise_words:
        return not (exercise_words & _BENCH_PRESS_EXCLUDED_WORDS)
    return False


def _matched_distinguishing_word(word: str) -> str | None:
    if word in _DISTINGUISHING_WORDS:
        return word
    if len(word) < 4:
        return None
    best_word, best_ratio = None, 0.0
    for candidate in _DISTINGUISHING_WORDS:
        ratio = SequenceMatcher(None, word, candidate).ratio()
        if ratio > best_ratio:
            best_word, best_ratio = candidate, ratio
    return best_word if best_ratio >= 0.80 else None


def _has_distinguishing_word_conflict(source_name: str, exercise_name: str) -> bool:
    """True when the request names a distinguishing word the exercise lacks,
    or asks for a bench press against a leg/shoulder/overhead/military/calf press."""
    source_words = _source_match_words(source_name)
    exercise_words = set(_source_match_words(exercise_name))
    if "bench" in source_words and (exercise_words & _BENCH_PRESS_EXCLUDED_WORDS):
        return True
    for word in source_words:
        distinguishing = _matched_distinguishing_word(word)
        if distinguishing is not None and distinguishing not in exercise_words:
            return True
    return False


@dataclass(frozen=True)
class ProgramExerciseMatch:
    exercise: Any = None
    day: Any = None
    similarity: float = 0.0
    ambiguous: tuple[dict[str, Any], ...] = ()
    more_than_three: bool = False


def _rank_ambiguous_sources(
    source_name: str, exercises: Sequence[Any]
) -> list[dict[str, Any]]:
    source_lower = source_name.lower()
    source_sorted = " ".join(_source_match_words(source_name))

    def _rank_key(item: tuple[int, Any]) -> tuple[float, int]:
        index, exercise = item
        name = exercise.exercise_name.lower()
        name_sorted = " ".join(_source_match_words(name))
        ratio = max(
            SequenceMatcher(None, source_lower, name).ratio(),
            SequenceMatcher(None, source_sorted, name_sorted).ratio(),
        )
        return (-ratio, index)

    ordered = (
        [exercise for _, exercise in sorted(enumerate(exercises), key=_rank_key)]
        if len(exercises) > 3
        else list(exercises)
    )
    return [
        {"id": str(exercise.exercise_id), "name": exercise.exercise_name}
        for exercise in ordered[:3]
    ]


def _query_variants(raw_name: str) -> tuple[str, ...]:
    """Arabic-translated and abbreviation-expanded forms of a Player's words."""
    text = str(raw_name or "").strip()
    if not text:
        return ()
    translated = translate_arabic_exercise_name(text) if _ARABIC_SCRIPT_RE.search(text) else text
    if not translated:
        translated = text
    expanded = expand_fitness_abbreviations(translated)
    variants: list[str] = [translated]
    if expanded and expanded.casefold() != translated.casefold():
        variants.append(expanded)
    return tuple(variants)


def _best_program_exercise_similarity(variants: Sequence[str], exercise: Any) -> float:
    return max(
        (
            program_exercise_similarity(variant, clean_movement_stem(variant.lower()), exercise)
            for variant in variants
        ),
        default=0.0,
    )


def resolve_program_exercise(
    days: Sequence[Any], source_name: str
) -> ProgramExerciseMatch:
    """Resolve a swap source across `days` (#1087, #1089).

    Exact name (ignoring case, order, punctuation, including equipment) wins at
    1.0; full word fit scores 0.95; loose fit (dropping equipment/filler words)
    scores 0.90; typo tolerance falls back to fuzzy similarity (<= 0.89,
    threshold 0.70) without crossing distinguishing-word conflicts. Several
    distinct exercises tying at the top score return `ambiguous` instead of
    silently picking one.
    """
    variants = _query_variants(source_name)
    if not variants:
        return ProgramExerciseMatch()
    scored = [
        (day, exercise, _best_program_exercise_similarity(variants, exercise))
        for day in days
        for exercise in day.exercises
    ]
    if not scored:
        return ProgramExerciseMatch()
    best_similarity = max(score for _, _, score in scored)
    best_pairs = [
        (day, exercise)
        for day, exercise, score in scored
        if score == best_similarity
    ]
    if best_similarity < SUBSTITUTION_SOURCE_SIMILARITY_THRESHOLD:
        day, exercise = best_pairs[0]
        return ProgramExerciseMatch(
            exercise=exercise, day=day, similarity=best_similarity
        )
    distinct: list[Any] = []
    for _, exercise in best_pairs:
        if all(
            str(exercise.exercise_id) != str(known.exercise_id)
            for known in distinct
        ):
            distinct.append(exercise)
    if len(distinct) == 1:
        day, exercise = best_pairs[0]
        return ProgramExerciseMatch(
            exercise=exercise, day=day, similarity=best_similarity
        )
    return ProgramExerciseMatch(
        similarity=best_similarity,
        ambiguous=tuple(_rank_ambiguous_sources(variants[0], distinct)),
        more_than_three=len(distinct) > 3,
    )


def match_program_exercise(days: list[Any], source_name: str) -> tuple[Any, Any, float]:
    resolved = resolve_program_exercise(days, source_name)
    if resolved.ambiguous:
        return None, None, 0.0
    return resolved.exercise, resolved.day, resolved.similarity


def _exercise_tier_similarity(source_name: str, exercise_name: str) -> float | None:
    if is_exact_exercise_match(source_name, exercise_name):
        return 1.0
    if _is_word_fit_source_match(source_name, exercise_name):
        return _SUBSTITUTION_WORD_FIT_SCORE
    if _is_loose_fit_source_match(source_name, exercise_name):
        return SUBSTITUTION_LOOSE_FIT_SCORE
    return None


def _plain_exercise_similarity(source_name: str, exercise_name: str) -> float:
    source_lower = source_name.lower()
    source_words = _source_match_words(source_name)
    exercise_words = _source_match_words(exercise_name)
    fuzzy = max(
        SequenceMatcher(None, source_lower, exercise_name).ratio(),
        SequenceMatcher(None, " ".join(source_words), " ".join(exercise_words)).ratio(),
    )
    source_core = " ".join(w for w in source_words if w not in _LOOSE_FIT_DROPPED_WORDS)
    exercise_core = " ".join(w for w in exercise_words if w not in _LOOSE_FIT_DROPPED_WORDS)
    if source_core and exercise_core:
        fuzzy = max(fuzzy, SequenceMatcher(None, source_core, exercise_core).ratio())
    return fuzzy


def program_exercise_similarity(source_name: str, source_stem: str, exercise: Any) -> float:
    exercise_name = exercise.exercise_name.lower()
    tier = _exercise_tier_similarity(source_name, exercise_name)
    if tier is not None:
        return tier
    fuzzy = _plain_exercise_similarity(source_name, exercise_name)
    if _has_distinguishing_word_conflict(source_name, exercise_name):
        return min(fuzzy * 0.5, SUBSTITUTION_SOURCE_SIMILARITY_THRESHOLD - 0.05)
    return min(fuzzy, _SUBSTITUTION_FUZZY_CAP)


def _suggestion_exercise_similarity(source_name: str, exercise: Any) -> float:
    exercise_name = exercise.exercise_name.lower()
    tier = _exercise_tier_similarity(source_name, exercise_name)
    if tier is not None:
        return tier
    return min(_plain_exercise_similarity(source_name, exercise_name), _SUBSTITUTION_FUZZY_CAP)


def _arabic_source_candidates(
    program: Any, source_name: str, requested_day: str | None
) -> list[tuple[Any, Any, float]]:
    source_stem = clean_movement_stem(source_name.lower())
    return [
        (day, exercise, program_exercise_similarity(source_name, source_stem, exercise))
        for day in program.days
        if requested_day is None or day.day_name == requested_day
        for exercise in day.exercises
    ]


def resolve_arabic_program_exercise(
    program: Any, requested_name: str, requested_day: str | None = None
) -> tuple[Any, Any] | None:
    source_name = expand_fitness_abbreviations(requested_name.strip())
    candidates = _arabic_source_candidates(program, source_name, requested_day)
    if not candidates:
        return None
    best_similarity = max(similarity for _, _, similarity in candidates)
    best_matches = [(day, exercise) for day, exercise, score in candidates if score == best_similarity]
    best_ids = {str(exercise.exercise_id) for _, exercise in best_matches}
    # The same exercise on several days is one source, not an ambiguity; like the
    # English resolver, the first day in program order holds the swap.
    if best_similarity < SUBSTITUTION_SOURCE_SIMILARITY_THRESHOLD or len(best_ids) != 1:
        return None
    return best_matches[0]


def tied_program_exercises(program: Any, source_name: str) -> tuple[float, list[Any]]:
    """Top source similarity and the distinct exercises sharing it (#808)."""
    source_stem = clean_movement_stem(source_name.lower())
    scored: dict[str, tuple[float, Any]] = {}
    for day in program.days:
        for exercise in day.exercises:
            similarity = program_exercise_similarity(
                source_name, source_stem, exercise
            )
            scored.setdefault(str(exercise.exercise_id), (similarity, exercise))
    if not scored:
        return 0.0, []
    best_similarity = max(similarity for similarity, _ in scored.values())
    tied = [
        exercise
        for similarity, exercise in scored.values()
        if similarity == best_similarity
    ]
    return best_similarity, tied


# --- Partial-name source resolution (#808) ----------------------------------
# When the similarity rule finds no source, a named exercise can still be
# placed by whole words: «ال crunch» names Kneeling Crunch. Shared by the
# Arabic resolver and the English substitution node.


def requested_exercise_words(requested_name: str) -> list[str]:
    """Requested words: lowercased, bare articles dropped and a attached Arabic
    article «ال» stripped, so «ال crunch» and "the crunch" mean "crunch"."""
    words: list[str] = []
    for word in re.findall(r"\w+", requested_name.lower(), re.UNICODE):
        if word in _SOURCE_ARTICLE_WORDS:
            continue
        if word.startswith("ال") and len(word) > 2:
            word = word[2:]
        if word and word not in words:
            words.append(word)
    return words


def name_contains_whole_words(name: str, words: Sequence[str]) -> bool:
    lowered = name.lower()
    return all(
        re.search(rf"(?<!\w){re.escape(word)}(?!\w)", lowered) for word in words
    )


def whole_word_program_matches(
    days: Sequence[Any], requested_name: str
) -> list[tuple[Any, Any]]:
    """Program (day, exercise) pairs whose name contains every requested word
    as a whole word."""
    words = requested_exercise_words(requested_name)
    if not words:
        return []
    return [
        (day, exercise)
        for day in days
        for exercise in day.exercises
        if name_contains_whole_words(exercise.exercise_name, words)
    ]


def _distinct_program_exercises(matches: list[tuple[Any, Any]]) -> list[Any]:
    distinct: list[Any] = []
    for _, exercise in matches:
        if all(
            str(exercise.exercise_id) != str(known.exercise_id)
            for known in distinct
        ):
            distinct.append(exercise)
    return distinct


@dataclass(frozen=True)
class WholeWordExerciseMatch:
    """Outcome of the #808 whole-word rule for an unresolved swap source."""

    source: tuple[Any, Any] | None = None
    candidates: tuple[dict[str, Any], ...] = ()


def resolve_program_exercise_by_whole_words(
    days: Sequence[Any], requested_name: str
) -> WholeWordExerciseMatch:
    """One program exercise containing every requested word is the source; two
    or three distinct matches ask with the list; more or none keep the generic
    reply (#808)."""
    matches = whole_word_program_matches(days, requested_name)
    distinct = _distinct_program_exercises(matches)
    if len(distinct) == 1:
        day = next(
            day
            for day, exercise in matches
            if str(exercise.exercise_id) == str(distinct[0].exercise_id)
        )
        return WholeWordExerciseMatch(source=(day, distinct[0]))
    if 2 <= len(distinct) <= 3:
        return WholeWordExerciseMatch(candidates=tuple(
            {"id": str(exercise.exercise_id), "name": exercise.exercise_name}
            for exercise in distinct
        ))
    return WholeWordExerciseMatch()


def closest_program_exercises(
    program: Any, source_name: str, limit: int = 3, preferred: Sequence[Any] = ()
) -> list[dict[str, str]]:
    """Up to `limit` program exercises (``{id, name}``) ranked by tier
    (1.00 / 0.95 / 0.90) then plain spelling similarity without conflict
    penalties, with `preferred` (top-score tied) exercises first, distinct by id."""
    variants = _query_variants(source_name)
    query_for_score = variants[0] if variants else source_name
    ranked: dict[str, tuple[float, str]] = {}
    for day in program.days:
        for exercise in day.exercises:
            similarity = max(
                (_suggestion_exercise_similarity(v, exercise) for v in variants),
                default=_suggestion_exercise_similarity(query_for_score, exercise),
            )
            ranked.setdefault(
                str(exercise.exercise_id), (similarity, exercise.exercise_name)
            )
    ordered: list[dict[str, str]] = []
    for exercise in preferred:
        ex_id = str(exercise.exercise_id)
        entry = ranked.pop(ex_id, None)
        if entry is not None:
            ordered.append({"id": ex_id, "name": entry[1]})
    ordered.extend(
        {"id": ex_id, "name": name}
        for ex_id, (_score, name) in sorted(
            ranked.items(), key=lambda item: item[1][0], reverse=True
        )
    )
    return ordered[:limit]


def closest_program_exercise_names(
    program: Any, source_name: str, limit: int = 3, preferred: Sequence[Any] = ()
) -> list[str]:
    """Up to `limit` program exercise names ranked by tier (1.00 / 0.95 / 0.90)
    then plain spelling similarity without conflict penalties, with `preferred`
    (top-score tied) exercises first, distinct by id."""
    return [
        item["name"]
        for item in closest_program_exercises(
            program, source_name, limit=limit, preferred=preferred
        )
    ]


def program_has_exercise_named(program: Any, source_name: str) -> bool:
    """True when a program exercise's name equals the requested source (#808)."""
    requested = source_name.strip().casefold()
    return any(
        exercise.exercise_name.strip().casefold() == requested
        for day in program.days
        for exercise in day.exercises
    )


def singular_exercise_words(name: str) -> str:
    """"crunches" → "crunch", "planks" → "plank": plural words of a swap name (#900)."""
    def singular(word: str) -> str:
        lowered = word.casefold()
        if len(lowered) > 4 and lowered.endswith(("ches", "shes", "sses", "xes")):
            return word[:-2]
        if len(lowered) > 3 and lowered.endswith("s") and not lowered.endswith(("ss", "us", "is")):
            return word[:-1]
        return word

    return re.sub(r"[A-Za-z]+", lambda match: singular(match.group(0)), name)


ARABIC_EXERCISE_TERM_TRANSLATIONS = {
    "بنش": "bench press",
    "بنش برس": "bench press",
    "بنش بريس": "bench press",
    "ضغط صدر": "bench press",
    "ضغط بنش": "bench press",
    "ضغط مائل": "incline bench press",
    "سكوات": "squat",
    "قرفصاء": "squat",
    "ديدليفت": "deadlift",
    "ديد ليف": "deadlift",
    "رفعه ميت": "deadlift",
    "عقله": "pull up",
    "سحب ظهر": "row",
    "سحب ضهر": "row",
    "سحب": "row",
    "ليج برس": "leg press",
    "ليج بريس": "leg press",
    "ضغط رجل": "leg press",
    "رفرفة": "fly",
    "دامبل": "dumbbell",
    "دامبيل": "dumbbell",
    "بار": "barbell",
    "لانجز": "lunge",
    "ديبس": "dip",
    "كرنش": "crunch",
    "هاك": "hack",
    "باك": "back",
    "فرونت": "front",
    "جوبلت": "goblet",
    "سميث": "smith",
    "بولجاريان": "bulgarian",
    "سومو": "sumo",
    "كيرل": "curl",
    "ليج": "leg",
    "اكستنشن": "extension",
    "اكستنشين": "extension",
    "برس": "press",
    "بريس": "press",
    "شولدر": "shoulder",
    "انكلاين": "incline",
    "انكلين": "incline",
    "رومانيان": "romanian",
    "بول داون": "pulldown",
    # Seated-row / lat-pulldown spellings Players write in Arabic (#900).
    "سيتد": "seated",
    "رو": "row",
    "لات": "lat",
    # Common gym terms shared across swaps, set changes, and history (#1089).
    "دمبل": "dumbbell",
    "دنبل": "dumbbell",
    "بلانك": "plank",
    "ديكلاين": "decline",
    "فلات": "flat",
    "كيبل": "cable",
    "كابل": "cable",
    "ماشين": "machine",
    "هامر": "hammer",
    "فلاي": "fly",
    "لاترال": "lateral",
    "ريز": "raise",
    "تشست": "chest",
    "بايسبس": "biceps",
    "ترايسبس": "triceps",
    "بوش داون": "pushdown",
    "هيب ثرست": "hip thrust",
    "سمانة": "calf",
    "كاف": "calf",
}


def normalize_arabic_match_text(query: str) -> str:
    """Fold hamza forms (incl. ٱ), ة/ه, ى/ي, diacritics, tatweel and NFKC forms;
    collapse elongated ا/ي runs («ازااااي»→ازاي)."""
    text = unicodedata.normalize("NFKC", query.casefold())
    text = normalize_arabic_text(text).translate(str.maketrans({"ٱ": "ا"}))
    text = re.sub(r"([اي])\1+", r"\1", text)
    return " ".join(text.split())


def _substitute_arabic_exercise_terms(text: str) -> str:
    for arabic, english in sorted(
        ARABIC_EXERCISE_TERM_TRANSLATIONS.items(),
        key=lambda entry: len(entry[0].split()),
        reverse=True,
    ):
        text = re.sub(
            rf"(?<![\u0600-\u06ff]){re.escape(arabic)}(?![\u0600-\u06ff])",
            f" {english} ", text,
        )
    return re.sub(r"\s+", " ", text).strip()


def translate_arabic_exercise_name(name: str) -> str:
    """Map Arabic gym terms onto the English names the exercise resolver expects."""
    text = normalize_arabic_match_text(name)
    # Attached article/particle prefixes: «البنش», «بالبار», «للبنش».
    text = re.sub(r"(?<![\u0600-\u06ff])(?:وال|بال|لل|ال)(?=[\u0600-\u06ff])", " ", text)
    # A stripped article leaves two spaces, which hid two-word terms («سحب الظهر»).
    text = _substitute_arabic_exercise_terms(" ".join(text.split()))
    words = []
    for word in text.split():
        if word in ARABIC_EXERCISE_TERM_TRANSLATIONS:
            words.append(ARABIC_EXERCISE_TERM_TRANSLATIONS[word])
            continue
        # An attached prefix the word-initial strip missed — e.g. the capture
        # «لقرفصاء» keeps the ل of «للقرفصاء» — strips only when the remainder
        # is a known gym term, so «ليج برس» survives.
        replacement = next(
            (
                ARABIC_EXERCISE_TERM_TRANSLATIONS[word[len(prefix) :]]
                for prefix in ("وال", "بال", "لل", "ال", "ل", "ب", "و", "ف")
                if word.startswith(prefix)
                and len(word) > len(prefix) + 1
                and word[len(prefix) :] in ARABIC_EXERCISE_TERM_TRANSLATIONS
            ),
            None,
        )
        words.append(replacement or word)
    return " ".join(words).strip()


# --- Reviewed swap target shortcuts (#1089) ---------------------------------
# Owner-reviewed table (2026-12-20): short gym phrases used as the NEW exercise
# in a swap resolve to the owner's chosen Exercise library display name.
# Applies ONLY to the swap target, never to swap sources, set changes, history
# questions, or injuries.

SWAP_TARGET_SHORTCUTS: dict[str, str] = {
    "leg press": "45° Leg Press (Plate-Loaded)",
    "bench press": "Bench Press (Barbell)",
    "squat": "Back Squat (Barbell)",
    "back squat": "Back Squat (Barbell)",
    "front squat": "Front Squat (Barbell)",
    "hack squat": "Hack Squat (Plate-Loaded)",
    "goblet squat": "Goblet Squat (Dumbbell)",
    "deadlift": "Deadlift (Barbell)",
    "romanian deadlift": "Romanian Deadlift (Barbell)",
    "rdl": "Romanian Deadlift (Barbell)",
    "leg extension": "Leg Extension (Machine)",
    "hip adduction": "Hip Adduction (Machine)",
    "hip abduction": "Hip Abduction (Machine)",
    "lat pulldown": "Lat Pulldown (Cable)",
    "barbell row": "Barbell Bent Over Row",
    "t-bar row": "T-Bar Row (Plate-Loaded)",
    "pec deck": "Pec Deck (Machine)",
    "barbell curl": "Curl (Barbell)",
    "dumbbell curl": "Biceps Curl (Dumbbell)",
    "hammer curl": "Hammer Curl (Dumbbell)",
    "triceps pushdown": "Triceps Pushdown (Cable)",
    "cable crunch": "Kneeling Crunch (Cable)",
    "ab wheel": "Ab Wheel Rollout",
    "back extension": "Back Extension (45°)",
    "incline bench press": "Incline Bench Press (Dumbbell)",
    "chest press": "Chest Press (Machine)",
    "shoulder press": "Iso-Lateral Shoulder Press (Plate-Loaded)",
    "overhead press": "Standing Overhead Press (Smith Machine)",
    "military press": "Standing Overhead Press (Smith Machine)",
    "ohp": "Standing Overhead Press (Smith Machine)",
    "lateral raise": "Lateral Raise (Dumbbell)",
    "side raise": "Lateral Raise (Dumbbell)",
    "leg curl": "Seated Leg Curl (Machine)",
    "hamstring curl": "Seated Leg Curl (Machine)",
    "hip thrust": "Hip Thrust (Barbell)",
    "bulgarian split squat": "Bulgarian Split Squat (Dumbbell)",
    "bss": "Bulgarian Split Squat (Dumbbell)",
    "lunge": "Lunge (Dumbbell)",
    "seated row": "Seated Row (Machine)",
    "cable row": "Seated Row (Machine)",
    "dumbbell row": "Single-Arm Row (Dumbbell)",
    "pullover": "Pullover (Machine)",
    "reverse curl": "Reverse Curl (Barbell)",
    "calf raise": "Standing Calf Raise (Machine)",
    "seated calf raise": "Seated Calf Raise (Plate-Loaded)",
    "dumbbell fly": "Incline Fly (Dumbbell)",
    "pull ups": "Pull-Up",
    "preacher curl": "Preacher Curl (Dumbbell)",
    "dips": "Chest Dip",
    "skull crusher": "Barbell Lying Triceps Extension Skull Crusher",
    "face pull": "Kneeling Face Pull (Cable)",
    "row": "Seated Row (Machine)",
    "curl": "Biceps Curl (Dumbbell)",
    "fly": "Pec Deck (Machine)",
    "press": "Bench Press (Barbell)",
    "pulldown": "Lat Pulldown (Cable)",
    "triceps extension": "Overhead Rope Triceps Extension (Cable)",
    "plank": "Front Plank (Weighted)",
}

_ARABIC_SCRIPT_RE = re.compile(r"[\u0600-\u06ff]")
_WARNED_UNRESOLVED_SHORTCUTS: set[str] = set()


def _singularize_shortcut_word(word: str) -> str:
    if len(word) > 3 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("ches", "shes", "sses", "xes", "zes")):
        return word[:-2]
    if len(word) > 2 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def _normalize_shortcut_phrase(phrase: str) -> str:
    text = phrase.strip()
    if not text:
        return ""
    if _ARABIC_SCRIPT_RE.search(text):
        text = translate_arabic_exercise_name(text)
    words: list[str] = []
    for raw in re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()):
        if raw in _SOURCE_ARTICLE_WORDS:
            continue
        if raw.startswith("ال") and len(raw) > 2:
            raw = raw[2:]
        if raw:
            words.append(_singularize_shortcut_word(raw))
    return " ".join(words)


_NORMALIZED_SWAP_TARGET_SHORTCUTS: dict[str, str] = {
    _normalize_shortcut_phrase(phrase): display_name
    for phrase, display_name in SWAP_TARGET_SHORTCUTS.items()
}


def _warn_unresolved_shortcut_once(display_name: str, count: int) -> None:
    if display_name in _WARNED_UNRESOLVED_SHORTCUTS:
        return
    _WARNED_UNRESOLVED_SHORTCUTS.add(display_name)
    logger.warning(
        "Swap target shortcut %r resolved to %d visible library exercises; skipping shortcut.",
        display_name,
        count,
    )


def _extract_exact_matches(exact_finder: Any, query: str) -> list[dict[str, Any]] | None:
    try:
        result = exact_finder(query, limit=None)
    except (sqlite3.Error, TypeError, ValueError):
        return None
    if not isinstance(result, tuple) or len(result) != 2:
        return None
    _, exact_matches = result
    if not isinstance(exact_matches, (list, tuple)):
        return None
    return [match for match in exact_matches if isinstance(match, dict) and match.get("id") is not None]


def _has_exact_visible_display_name(phrase: str, store: Any) -> bool:
    """True when the store holds a visible exercise whose own display name
    matches `phrase` case-insensitively (Rule 2: exact display name wins)."""
    exact_finder = getattr(store, "_find_exercises_by_name_with_exact_matches", None)
    if not callable(exact_finder):
        return False
    cleaned = phrase.strip().casefold()
    if not cleaned:
        return False
    exact_matches = _extract_exact_matches(exact_finder, phrase)
    if exact_matches is None:
        return False
    visible_check = getattr(store, "is_exercise_library_exercise_visible", None)
    return any(
        str(match.get("name") or "").strip().casefold() == cleaned
        and (not callable(visible_check) or visible_check(str(match["id"])))
        for match in exact_matches
    )


def _resolve_shortcut_display_name(display_name: str, store: Any) -> dict[str, Any] | None:
    """Resolve a shortcut's exact display name to one visible library entry."""
    visible_check = getattr(store, "is_exercise_library_exercise_visible", None)
    exact_finder = getattr(store, "_find_exercises_by_name_with_exact_matches", None)
    matching_ids: list[str] = []
    exact_matches = _extract_exact_matches(exact_finder, display_name) if callable(exact_finder) else None
    if exact_matches is not None:
        visible_matches = [
            match
            for match in exact_matches
            if not callable(visible_check) or visible_check(str(match["id"]))
        ]
        target_cf = display_name.strip().casefold()
        by_display = [
            match
            for match in visible_matches
            if str(match.get("name") or "").strip().casefold() == target_cf
        ]
        chosen = by_display if by_display else visible_matches
        matching_ids = list(dict.fromkeys(str(match["id"]) for match in chosen))
    else:
        exercise_id = unique_library_exercise_id(display_name, store)
        if exercise_id is not None and (
            not callable(visible_check) or visible_check(exercise_id)
        ):
            matching_ids = [exercise_id]

    if len(matching_ids) != 1:
        _warn_unresolved_shortcut_once(display_name, len(matching_ids))
        return None
    getter = getattr(store, "get_exercise_library_entry", None)
    if not callable(getter):
        return None
    try:
        entry = getter(matching_ids[0])
    except sqlite3.Error:
        return None
    if entry is None:
        _warn_unresolved_shortcut_once(display_name, 0)
        return None
    return entry


def resolve_swap_target_shortcut(phrase: str, store: Any) -> dict[str, Any] | None:
    """Return the reviewed Exercise library entry for a swap target phrase, or None (#1089).

    Matches the whole normalized phrase only (English, Arabic, or mixed after
    ``translate_arabic_exercise_name``). An exact visible library display name
    always wins over a shortcut. Logs a warning once and returns None if the
    configured display name does not resolve to exactly one visible exercise.
    """
    if store is None or not phrase or not phrase.strip():
        return None
    normalized = _normalize_shortcut_phrase(phrase)
    if not normalized:
        return None
    display_name = _NORMALIZED_SWAP_TARGET_SHORTCUTS.get(normalized)
    if display_name is None:
        return None
    if (
        phrase.strip().casefold() != display_name.casefold()
        and _has_exact_visible_display_name(phrase, store)
    ):
        return None
    return _resolve_shortcut_display_name(display_name, store)


# --- Exercise library matching ----------------------------------------------

_GENERIC_EXERCISE_TARGET_WORDS = frozenset(
    {"a", "an", "the", "one", "two", "three", "first", "second", "third"}
)


def _meaningful_exercise_words(name: str) -> set[str]:
    return {
        word
        for word in re.findall(r"[a-z0-9]+", name.casefold())
        if len(word) > 2 and word not in _GENERIC_EXERCISE_TARGET_WORDS
    }


def _library_candidate_matches_target_words(
    target_words: set[str], candidate: dict[str, Any]
) -> bool:
    candidate_words = set().union(*(
        _meaningful_exercise_words(candidate.get(field) or "")
        for field in ("name", "source_name")
    ))
    matched_words = target_words & candidate_words
    return len(matched_words) >= 2 and len(matched_words) / len(target_words) >= 0.6


def unique_library_exercise_id(name: str, store: Any) -> str | None:
    resolver = getattr(store, "find_unique_exercise_id_by_exact_name", None)
    if not name or not callable(resolver):
        return None
    try:
        exercise_id = resolver(name)
    except sqlite3.Error:
        return None
    return str(exercise_id) if exercise_id else None


def target_words_match_library(target_name: str, store: Any) -> bool:
    searcher = getattr(store, "find_exercises_by_name", None)
    if not callable(searcher):
        return False
    expanded_target = expand_fitness_abbreviations(target_name)
    target_words = _meaningful_exercise_words(expanded_target)
    # A single movement word can match many exercises without naming a target.
    if len(target_words) < 2:
        return False
    try:
        return any(
            _library_candidate_matches_target_words(target_words, candidate)
            for search_name in dict.fromkeys((target_name, expanded_target))
            for candidate in searcher(search_name, limit=3)
        )
    except sqlite3.Error:
        return False


def whole_word_name_matches(
    name: str, matches: Sequence[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Catalog matches whose name or source name contains every requested word
    as a whole word. Empty when none does, so alias-only requests ("db bench")
    keep every match while an alias-only plank ("Shoulder Tap") drops out."""
    words = requested_exercise_words(name)
    if not words:
        return []
    return [
        match
        for match in matches
        if any(
            name_contains_whole_words(match.get(field) or "", words)
            for field in ("name", "source_name")
        )
    ]


def whole_word_library_hits(target_name: str, store: Any) -> list[dict[str, Any]]:
    """Visible catalog hits whose name or source name contains every requested
    word as a whole word («Plank» → Side Plank, #808). Alias-only hits
    ("Shoulder Tap" matched through its "plank shoulder tap" alias) stay out."""
    searcher = getattr(store, "find_exercises_by_name", None)
    if not callable(searcher) or not target_name.strip():
        return []
    try:
        hits = searcher(target_name, limit=10)
    except sqlite3.Error:
        return []
    visible_check = getattr(store, "is_exercise_library_exercise_visible", None)
    return [
        hit
        for hit in whole_word_name_matches(target_name, hits)
        if not callable(visible_check) or visible_check(str(hit["id"]))
    ]


def library_name_similarity(name: str, match: dict[str, Any]) -> float:
    normalized_name = _normalize_exercise_name(name)
    return max(
        (
            SequenceMatcher(
                None,
                normalized_name,
                _normalize_exercise_name(str(candidate_name)),
            ).ratio()
            for candidate_name in (match.get("name"), match.get("source_name"))
            if candidate_name
        ),
        default=0.0,
    )


def library_name_matches(
    store: Any, name: str
) -> tuple[list[dict[str, Any]], frozenset[str], frozenset[str]]:
    near_miss_ids = near_miss_exercise_ids(name)
    matches, exact_matches = store._find_exercises_by_name_with_exact_matches(
        name, limit=3
    )
    exact_ids = frozenset(str(match["id"]) for match in exact_matches)
    candidates = {str(match["id"]): match for match in (*exact_matches, *matches)}
    # A single fuzzy hit must be close to the request before an Arabic swap can write;
    # whole-word hits containing every requested word always count (#1089).
    matches = [
        match for exercise_id, match in candidates.items()
        if exercise_id not in near_miss_ids
        and (
            exercise_id in exact_ids
            or bool(whole_word_name_matches(name, [match]))
            or library_name_similarity(name, match) >= FUZZY_NAME_MATCH_THRESHOLD
        )
    ]
    return matches, near_miss_ids, exact_ids


@dataclass(frozen=True)
class LibraryExerciseMatch:
    """Outcome of matching a Player's words against the Exercise library under
    the four #1089 rules (#1090).

    - Rule 1 (exact name wins): ``exercise`` is set, ``candidates`` is empty.
    - Rule 2 (one fit): ``exercise`` is set, ``candidates`` is empty.
    - Rule 3 (two or three fits): ``exercise`` is None, ``candidates`` holds
      the 2-3 fits, ``more_than_three`` is False.
    - Rule 4 (more than three fits): ``exercise`` is None, ``candidates`` holds
      the closest 3 fits, ``more_than_three`` is True.
    - No fit: ``exercise`` is None, ``candidates`` is empty,
      ``more_than_three`` is False.
    """

    exercise: dict[str, Any] | None = None
    candidates: tuple[dict[str, Any], ...] = ()
    more_than_three: bool = False
    all_matches: tuple[dict[str, Any], ...] = ()


def _library_query_variants(raw_name: str) -> tuple[str, ...]:
    """Arabic-translated, singularized, and abbreviation-expanded query forms."""
    text = str(raw_name or "").strip()
    if not text:
        return ()
    has_arabic = bool(_ARABIC_SCRIPT_RE.search(text))
    translated = translate_arabic_exercise_name(text) if has_arabic else text
    if not translated:
        translated = text
    singular = singular_exercise_words(translated)
    expanded = expand_fitness_abbreviations(translated)
    expanded_singular = singular_exercise_words(expanded)
    raw_candidates = [translated, singular, expanded, expanded_singular]
    if has_arabic and text.casefold() != translated.casefold():
        raw_candidates.append(text)
    variants: list[str] = []
    seen: set[str] = set()
    for candidate in raw_candidates:
        cleaned = str(candidate or "").strip()
        key = cleaned.casefold()
        if cleaned and key not in seen:
            seen.add(key)
            variants.append(cleaned)
    return tuple(variants)


def _rank_library_candidates(
    query: str, candidates: Sequence[dict[str, Any]]
) -> list[dict[str, Any]]:
    if len(candidates) <= 3:
        return list(candidates)
    return [
        candidate
        for _, candidate in sorted(
            enumerate(candidates),
            key=lambda item: (-library_name_similarity(query, item[1]), item[0]),
        )
    ]


def _is_exact_library_candidate(query: str, candidate: dict[str, Any]) -> bool:
    return is_exact_exercise_match(query, str(candidate.get("name") or "")) or (
        is_exact_exercise_match(query, str(candidate.get("source_name") or ""))
    )


def resolve_library_exercise(store: Any, exercise_name: str) -> LibraryExerciseMatch:
    """Resolve a Player's words against the Exercise library under the four rules (#1090).

    1. Exact name wins (including normalized display/source/alias matches and
       word-order/case/punctuation-insensitive exact matches).
    2. One fit is used directly.
    3. Two or three fits ask with those candidates.
    4. More than three fits ask for a fuller name and return the closest three.
    """
    if store is None:
        return LibraryExerciseMatch()
    variants = _library_query_variants(exercise_name)
    if not variants:
        return LibraryExerciseMatch()

    visible_check = getattr(store, "is_exercise_library_exercise_visible", None)
    has_exact_finder = callable(
        getattr(store, "_find_exercises_by_name_with_exact_matches", None)
    )
    name_searcher = getattr(store, "find_exercises_by_name", None)

    def _is_visible(candidate: dict[str, Any]) -> bool:
        ex_id = str(candidate.get("id") or "")
        return bool(ex_id) and (not callable(visible_check) or visible_check(ex_id))

    def _dedupe(items: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        unique: dict[str, dict[str, Any]] = {}
        for item in items:
            if _is_visible(item):
                unique.setdefault(str(item["id"]), item)
        return list(unique.values())

    def _to_match(query: str, fits: Sequence[dict[str, Any]]) -> LibraryExerciseMatch:
        unique = _dedupe(fits)
        if not unique:
            return LibraryExerciseMatch()
        if len(unique) == 1:
            return LibraryExerciseMatch(exercise=unique[0], all_matches=(unique[0],))
        if len(unique) <= 3:
            return LibraryExerciseMatch(
                candidates=tuple(unique),
                more_than_three=False,
                all_matches=tuple(unique),
            )
        ranked = _rank_library_candidates(query, unique)
        return LibraryExerciseMatch(
            candidates=tuple(ranked[:3]),
            more_than_three=True,
            all_matches=tuple(ranked),
        )

    cached_name_matches: dict[str, list[dict[str, Any]]] = {}
    cached_whole_word: dict[str, list[dict[str, Any]]] = {}

    # Rule 1: exact name wins across translated/singular/expanded variants.
    for variant in variants:
        near_miss_ids = near_miss_exercise_ids(variant)
        ww_hits = [
            hit
            for hit in whole_word_library_hits(variant, store)
            if str(hit.get("id") or "") not in near_miss_ids and _is_visible(hit)
        ]
        cached_whole_word[variant] = ww_hits
        exact_hits: list[dict[str, Any]] = []
        if has_exact_finder:
            matches, _, exact_ids = library_name_matches(store, variant)
            visible_matches = [m for m in matches if _is_visible(m)]
            cached_name_matches[variant] = visible_matches
            exact_hits.extend(
                m
                for m in visible_matches
                if str(m["id"]) in exact_ids or _is_exact_library_candidate(variant, m)
            )
        elif callable(name_searcher):
            try:
                raw_hits = name_searcher(variant, limit=None)
            except sqlite3.Error:
                raw_hits = []
            filtered_hits = [
                m
                for m in raw_hits
                if str(m.get("id") or "") not in near_miss_ids
                and _is_visible(m)
                and (
                    _is_exact_library_candidate(variant, m)
                    or bool(whole_word_name_matches(variant, [m]))
                    or library_name_similarity(variant, m) >= FUZZY_NAME_MATCH_THRESHOLD
                )
            ]
            cached_name_matches[variant] = filtered_hits
            exact_hits.extend(
                m for m in filtered_hits if _is_exact_library_candidate(variant, m)
            )
        exact_hits.extend(
            m for m in ww_hits if _is_exact_library_candidate(variant, m)
        )
        deduped_exact = _dedupe(exact_hits)
        if deduped_exact:
            return _to_match(variant, deduped_exact)

    # Rules 2-4: prefer whole-word hits (keeps alias-only false hits out);
    # fall back to library_name_matches for typos or alias-only queries.
    combined_ww: list[dict[str, Any]] = []
    for variant in variants:
        combined_ww.extend(cached_whole_word.get(variant, ()))
    if combined_ww:
        return _to_match(variants[0], combined_ww)

    combined_name: list[dict[str, Any]] = []
    for variant in variants:
        combined_name.extend(cached_name_matches.get(variant, ()))
    if combined_name:
        return _to_match(variants[0], combined_name)

    return LibraryExerciseMatch()


def target_has_latin_words(name: str) -> bool:
    """True when the requested target contains a Latin word. Library names and
    source names are English, so an Arabic-script target can only match through
    an Arabic alias, which the equivalent-name tier already resolves; the
    whole-word fallback and the missing-target reply stay Latin-only (#808)."""
    return bool(re.search(r"[a-zA-Z]", name))


def target_is_name_like(target_desc: str, candidates: list[dict[str, Any]]) -> bool:
    """True when the target reads like a specific exercise name that failed to resolve by name.

    Guards the semantic fallback: a named near miss with one shared movement term
    must refuse instead of installing its nearest lexical sibling.
    """
    target_tokens = {t for t in re.findall(r"[a-z0-9]+", target_desc.lower()) if len(t) > 2}
    if len(target_tokens) < 2:
        return False
    for candidate in candidates[:5]:
        # Players may name an exercise by its display name or its source name.
        for name in (candidate.get("name"), candidate.get("source_name")):
            candidate_tokens = set(re.findall(r"[a-z0-9]+", (name or "").lower()))
            if len(target_tokens & candidate_tokens) / len(target_tokens) >= 0.6:
                return True
    return False


# --- Workout history matching -----------------------------------------------


@dataclass(frozen=True)
class HistoryExerciseMatch:
    """Outcome of matching a history exercise name under the four #1089 rules."""

    exercise_id: str | None = None
    exercise_name: str | None = None
    ambiguous: tuple[dict[str, str], ...] = ()
    more_than_three: bool = False
    source_tier: str | None = None


@dataclass(frozen=True)
class _EntryAdapter:
    exercise_id: str
    exercise_name: str


def _entry_name_similarity(variants: Sequence[str], entry: dict[str, Any]) -> float:
    names = [str(entry.get("name") or "").strip()]
    source_name = str(entry.get("source_name") or "").strip()
    if source_name and source_name.casefold() != names[0].casefold():
        names.append(source_name)
    best = 0.0
    for candidate_name in names:
        if not candidate_name:
            continue
        adapter = _EntryAdapter(
            exercise_id=str(entry.get("exercise_id") or entry.get("id") or ""),
            exercise_name=candidate_name,
        )
        score = _best_program_exercise_similarity(variants, adapter)
        if score > best:
            best = score
    return best


def _resolve_history_entries(
    entries: Sequence[dict[str, Any]], query_name: str, *, source_tier: str | None = None
) -> HistoryExerciseMatch:
    """Apply the four #1089 matching rules to a list of ``{exercise_id, name}`` entries."""
    cleaned = str(query_name or "").strip()
    if not cleaned or not entries:
        return HistoryExerciseMatch()
    # Direct id lookup (e.g. internal or legacy callers passing an exercise_id).
    direct_id_hits = [
        entry for entry in entries
        if str(entry.get("exercise_id") or entry.get("id") or "").casefold() == cleaned.casefold()
    ]
    if len(direct_id_hits) == 1:
        hit = direct_id_hits[0]
        return HistoryExerciseMatch(
            exercise_id=str(hit.get("exercise_id") or hit.get("id")),
            exercise_name=str(hit.get("name") or ""),
            source_tier=source_tier,
        )
    variants = _query_variants(cleaned)
    if not variants:
        return HistoryExerciseMatch()
    scored_by_id: dict[str, tuple[float, dict[str, Any]]] = {}
    for entry in entries:
        ex_id = str(entry.get("exercise_id") or entry.get("id") or "")
        if not ex_id:
            continue
        score = _entry_name_similarity(variants, entry)
        existing = scored_by_id.get(ex_id)
        if existing is None or score > existing[0]:
            scored_by_id[ex_id] = (score, entry)
    if not scored_by_id:
        return HistoryExerciseMatch()
    best_score = max(score for score, _ in scored_by_id.values())
    if best_score < SUBSTITUTION_SOURCE_SIMILARITY_THRESHOLD:
        return HistoryExerciseMatch()
    tied_entries = [
        entry for score, entry in scored_by_id.values() if score == best_score
    ]
    if len(tied_entries) == 1:
        hit = tied_entries[0]
        return HistoryExerciseMatch(
            exercise_id=str(hit.get("exercise_id") or hit.get("id")),
            exercise_name=str(hit.get("name") or ""),
            source_tier=source_tier,
        )
    adapters = [
        _EntryAdapter(
            exercise_id=str(entry.get("exercise_id") or entry.get("id")),
            exercise_name=str(entry.get("name") or ""),
        )
        for entry in tied_entries
    ]
    ranked = _rank_ambiguous_sources(variants[0], adapters)
    return HistoryExerciseMatch(
        ambiguous=tuple(ranked),
        more_than_three=len(tied_entries) > 3,
        source_tier=source_tier,
    )


def _visible_library_history_entries(store: Any) -> list[dict[str, str]]:
    locker = getattr(store, "catalog_locked", None)
    if not callable(locker):
        return []
    visible_check = getattr(store, "is_exercise_library_exercise_visible", None)
    entries: list[dict[str, str]] = []
    try:
        with locker() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    "SELECT e.id, COALESCE(d.display_name, e.name), e.name "
                    "FROM exercises e "
                    "LEFT JOIN exercise_display_names d ON d.exercise_id = e.id "
                    "ORDER BY COALESCE(d.display_name, e.name) COLLATE NOCASE, e.id"
                )
                rows = cursor.fetchall()
            except sqlite3.Error:
                cursor.execute("SELECT id, name FROM exercises ORDER BY name COLLATE NOCASE, id")
                rows = cursor.fetchall()
    except sqlite3.Error:
        return []
    for row in rows:
        if not row or len(row) < 2:
            continue
        ex_id = str(row[0])
        if callable(visible_check) and not visible_check(ex_id):
            continue
        display_name = str(row[1])
        entry: dict[str, str] = {"exercise_id": ex_id, "name": display_name}
        if len(row) >= 3 and row[2] and str(row[2]) != display_name:
            entry["source_name"] = str(row[2])
        entries.append(entry)
    return entries


def resolve_history_exercise(
    query_name: str,
    *,
    logged_entries: Sequence[dict[str, Any]] = (),
    program: Any = None,
    store: Any = None,
) -> HistoryExerciseMatch:
    """Resolve a history exercise in order: logged -> program -> library (#1089)."""
    if not query_name or not str(query_name).strip():
        return HistoryExerciseMatch()
    if logged_entries:
        logged_hit = _resolve_history_entries(logged_entries, query_name, source_tier="logged")
        if logged_hit.exercise_id is not None or logged_hit.ambiguous:
            return logged_hit
    if program is not None:
        program_entries = [
            {"exercise_id": str(exercise.exercise_id), "name": exercise.exercise_name}
            for day in program.days
            for exercise in day.exercises
        ]
        if program_entries:
            program_hit = _resolve_history_entries(
                program_entries, query_name, source_tier="program"
            )
            if program_hit.exercise_id is not None or program_hit.ambiguous:
                return program_hit
    if store is not None:
        library_entries = _visible_library_history_entries(store)
        if library_entries:
            library_hit = _resolve_history_entries(
                library_entries, query_name, source_tier="library"
            )
            if library_hit.exercise_id is not None or library_hit.ambiguous:
                return library_hit
        # Fallback for stores that only expose exact/name search without a SQLite catalog.
        variants = _query_variants(query_name)
        for variant in variants:
            exact_id = unique_library_exercise_id(variant, store)
            if exact_id is not None:
                entry = (
                    store.get_exercise_library_entry(exact_id)
                    if callable(getattr(store, "get_exercise_library_entry", None))
                    else None
                )
                return HistoryExerciseMatch(
                    exercise_id=exact_id,
                    exercise_name=str((entry or {}).get("name") or variant),
                    source_tier="library",
                )
    return HistoryExerciseMatch()


def history_exercise_matches(target: str, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Match ``target`` against ``entries`` using the unified #1089 rules."""
    resolved = _resolve_history_entries(entries, target)
    if resolved.exercise_id is not None:
        return [
            entry for entry in entries
            if str(entry.get("exercise_id") or entry.get("id")) == resolved.exercise_id
        ][:1]
    if resolved.ambiguous:
        by_id = {
            str(entry.get("exercise_id") or entry.get("id")): entry
            for entry in entries
        }
        return [by_id[item["id"]] for item in resolved.ambiguous if item["id"] in by_id]
    return []


def history_library_matches(store: Any, target: str) -> list[dict[str, Any]]:
    entries = _visible_library_history_entries(store)
    return history_exercise_matches(target, entries)


def resolve_arabic_history_exercise(
    program: Any,
    store: Any,
    requested_name: str,
    *,
    logged_entries: Sequence[dict[str, Any]] = (),
) -> tuple[str, str] | None:
    resolved = resolve_history_exercise(
        requested_name,
        logged_entries=logged_entries,
        program=program,
        store=store,
    )
    if resolved.exercise_id is not None and resolved.exercise_name is not None:
        return resolved.exercise_id, resolved.exercise_name
    return None
