"""Match a Player's words to an Exercise on a Training program (#1088).

This module answers "which Exercise on a Training program do these words mean?"
without calling a language model. Step 1 moves the existing program-matching
helpers and Arabic exercise-term table out of ``agent/assistant_graph.py`` with
no behaviour change; library/history matching and rule unification follow.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

from agent.fitness_abbreviations import expand_fitness_abbreviations
from agent.telemetry_reconciler import clean_movement_stem
from core.arabic import normalize_arabic_text

SUBSTITUTION_SOURCE_SIMILARITY_THRESHOLD = 0.70

_SOURCE_ARTICLE_WORDS = frozenset({"a", "an", "the", "ال"})
_SUBSTITUTION_WORD_FIT_SCORE = 0.95
_SUBSTITUTION_LOOSE_FIT_SCORE = 0.90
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


def resolve_program_exercise(
    days: Sequence[Any], source_name: str
) -> ProgramExerciseMatch:
    """Resolve a swap source across `days` (#1087).

    Exact name (ignoring case, order, punctuation, including equipment) wins at
    1.0; full word fit scores 0.95; loose fit (dropping equipment/filler words)
    scores 0.90; typo tolerance falls back to fuzzy similarity (<= 0.89,
    threshold 0.70) without crossing distinguishing-word conflicts. Several
    distinct exercises tying at the top score return `ambiguous` instead of
    silently picking one.
    """
    if not source_name or not source_name.strip():
        return ProgramExerciseMatch()
    source_stem = clean_movement_stem(source_name.lower())
    scored = [
        (day, exercise, program_exercise_similarity(source_name, source_stem, exercise))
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
        ambiguous=tuple(_rank_ambiguous_sources(source_name, distinct)),
        more_than_three=len(distinct) > 3,
    )


def match_program_exercise(days: list[Any], source_name: str) -> tuple[Any, Any, float]:
    resolved = resolve_program_exercise(days, source_name)
    if resolved.ambiguous:
        return None, None, 0.0
    return resolved.exercise, resolved.day, resolved.similarity


def program_exercise_similarity(source_name: str, source_stem: str, exercise: Any) -> float:
    exercise_name = exercise.exercise_name.lower()
    if is_exact_exercise_match(source_name, exercise_name):
        return 1.0
    if _is_word_fit_source_match(source_name, exercise_name):
        return _SUBSTITUTION_WORD_FIT_SCORE
    if _is_loose_fit_source_match(source_name, exercise_name):
        return _SUBSTITUTION_LOOSE_FIT_SCORE
    source_lower = source_name.lower()
    source_words = _source_match_words(source_name)
    exercise_words = _source_match_words(exercise_name)
    source_sorted = " ".join(source_words)
    exercise_sorted = " ".join(exercise_words)
    fuzzy = max(
        SequenceMatcher(None, source_lower, exercise_name).ratio(),
        SequenceMatcher(None, source_sorted, exercise_sorted).ratio(),
    )
    if _has_distinguishing_word_conflict(source_name, exercise_name):
        return min(fuzzy * 0.5, SUBSTITUTION_SOURCE_SIMILARITY_THRESHOLD - 0.05)
    source_core = " ".join(w for w in source_words if w not in _LOOSE_FIT_DROPPED_WORDS)
    exercise_core = " ".join(w for w in exercise_words if w not in _LOOSE_FIT_DROPPED_WORDS)
    if source_core and exercise_core:
        fuzzy = max(fuzzy, SequenceMatcher(None, source_core, exercise_core).ratio())
    return min(fuzzy, _SUBSTITUTION_FUZZY_CAP)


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


def closest_program_exercise_names(
    program: Any, source_name: str, limit: int = 3, preferred: Sequence[Any] = ()
) -> list[str]:
    """Up to `limit` program exercise names ranked by the source similarity,
    with the `preferred` (top-score tied) exercises first, distinct by id."""
    source_stem = clean_movement_stem(source_name.lower())
    ranked: dict[str, tuple[float, str]] = {}
    for day in program.days:
        for exercise in day.exercises:
            similarity = program_exercise_similarity(
                source_name, source_stem, exercise
            )
            ranked.setdefault(
                str(exercise.exercise_id), (similarity, exercise.exercise_name)
            )
    names: list[str] = []
    for exercise in preferred:
        entry = ranked.pop(str(exercise.exercise_id), None)
        if entry is not None:
            names.append(entry[1])
    names.extend(
        name
        for _, name in sorted(ranked.values(), key=lambda item: item[0], reverse=True)
    )
    return names[:limit]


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
    text = _substitute_arabic_exercise_terms(text)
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
