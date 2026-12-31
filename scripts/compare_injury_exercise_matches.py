"""Compare legacy vs. shared Exercise match lookup for injuries (#1090).

Reads an Exercise library SQLite catalog read-only, runs both the injury
lookup rule from before #1090 and the shared
``agent.exercise_match.resolve_library_exercise`` rule over:
- every visible exercise name in the catalog (display and source names),
- its singular and plural forms,
- the names without equipment in parentheses (and their singular/plural),
- every Arabic exercise term and shortcut phrase in ``agent/exercise_match.py``.

Prints a Markdown table of every difference (words, old result, new result,
and the result the app uses) and a total count. Loads the embedding model at most once and writes nothing.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import re
import sqlite3
import sys
import threading
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import sqlite_vec  # noqa: E402

from agent.exercise_match import (  # noqa: E402
    ARABIC_EXERCISE_TERM_TRANSLATIONS,
    LibraryExerciseMatch,
    SWAP_TARGET_SHORTCUTS,
    resolve_library_exercise,
    singular_exercise_words,
)
from database.exercise_library.lookup import ExerciseLookupMixin  # noqa: E402
from database.exercise_library.schema import (  # noqa: E402
    effective_exercise_name_sql,
    exercise_library_visible_sql,
)
from database.exercise_library.seeding import ExerciseSeedingMixin  # noqa: E402
from database.exercise_library.similarity import ExerciseSimilarityMixin  # noqa: E402
from service.injuries import careful_exercise_matches, old_rule_exercise_matches  # noqa: E402

_PARENS_RE = re.compile(r"\s*\([^)]*\)\s*")


class ReadOnlyCatalogStore(ExerciseLookupMixin, ExerciseSimilarityMixin):
    """Read-only wrapper over a catalog SQLite file for comparison runs."""

    EXCLUDED_BIOMECHANICAL_PATTERNS = ExerciseSeedingMixin.EXCLUDED_BIOMECHANICAL_PATTERNS

    def __init__(self, catalog_path: Path) -> None:
        self.catalog_path = Path(catalog_path).resolve()
        self._catalog_lock = threading.RLock()
        uri = f"{self.catalog_path.as_uri()}?mode=ro"
        self.catalog_conn = sqlite3.connect(uri, uri=True)
        try:
            self.catalog_conn.enable_load_extension(True)
            sqlite_vec.load(self.catalog_conn)
            self.catalog_conn.enable_load_extension(False)
        except sqlite3.Error:
            pass
        self.has_vec_exercises = self._has_vec_rows()

    def _table_exists(self, name: str) -> bool:
        row = self.catalog_conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name = ? LIMIT 1",
            (name,),
        ).fetchone()
        return row is not None

    def _has_vec_rows(self) -> bool:
        if not self._table_exists("vec_exercises"):
            return False
        try:
            row = self.catalog_conn.execute(
                "SELECT 1 FROM vec_exercises LIMIT 1"
            ).fetchone()
            return row is not None
        except sqlite3.Error:
            return False

    @contextmanager
    def catalog_locked(self):
        with self._catalog_lock:
            yield self.catalog_conn

    def search_similar_exercises(self, query_vector: list[float], limit: int = 5) -> list[dict[str, Any]]:
        if not self.has_vec_exercises:
            return []
        return super().search_similar_exercises(query_vector, limit)

    def list_visible_exercise_names(self) -> list[str]:
        name_expression, display_name_join = effective_exercise_name_sql()
        visible_sql = exercise_library_visible_sql("e.id")
        with self._catalog_lock:
            rows = self.catalog_conn.execute(
                f"SELECT {name_expression} AS display_name, e.name AS source_name "
                f"FROM exercises e {display_name_join} "
                f"WHERE {visible_sql} "
                f"ORDER BY LOWER({name_expression}), e.id"
            ).fetchall()
        names: list[str] = []
        seen: set[str] = set()
        for display_name, source_name in rows:
            for candidate in (display_name, source_name):
                cleaned = str(candidate or "").strip()
                key = cleaned.casefold()
                if cleaned and key not in seen:
                    seen.add(key)
                    names.append(cleaned)
        return names

    def close(self) -> None:
        self.catalog_conn.close()


def _pluralize_word(word: str) -> str:
    lowered = word.casefold()
    if len(lowered) < 3 or lowered.endswith("s"):
        return word
    if lowered.endswith(("ch", "sh", "x", "z")):
        return word + "es"
    if len(lowered) > 3 and lowered.endswith("y") and lowered[-2] not in "aeiou":
        return word[:-1] + "ies"
    return word + "s"


def pluralize_exercise_name(name: str) -> str:
    """Simple plural form of an exercise name, preserving any trailing ``(...)``."""
    stripped = str(name or "").strip()
    if not stripped:
        return ""
    match = re.match(r"^(.*?)(\s*\([^)]*\))$", stripped)
    base, suffix = (match.group(1).strip(), match.group(2)) if match else (stripped, "")
    tokens = base.split()
    if not tokens:
        return stripped
    last = tokens[-1]
    if re.fullmatch(r"[A-Za-z]+", last):
        tokens[-1] = _pluralize_word(last)
    return " ".join(tokens) + suffix


def strip_parenthesized_equipment(name: str) -> str:
    return " ".join(_PARENS_RE.sub(" ", str(name or "")).split())


def build_comparison_queries(store: ReadOnlyCatalogStore) -> list[str]:
    """Build the ordered, deduplicated query set required by #1090."""
    queries: list[str] = []
    seen: set[str] = set()

    def _add(value: str) -> None:
        cleaned = " ".join(str(value or "").split())
        key = cleaned.casefold()
        if cleaned and key not in seen:
            seen.add(key)
            queries.append(cleaned)

    for name in store.list_visible_exercise_names():
        _add(name)
        _add(singular_exercise_words(name))
        _add(pluralize_exercise_name(name))
        no_parens = strip_parenthesized_equipment(name)
        if no_parens:
            _add(no_parens)
            _add(singular_exercise_words(no_parens))
            _add(pluralize_exercise_name(no_parens))

    for arabic_word in ARABIC_EXERCISE_TERM_TRANSLATIONS:
        _add(arabic_word)
    for shortcut in SWAP_TARGET_SHORTCUTS:
        _add(shortcut)

    return queries


@dataclass(frozen=True)
class MatchDifference:
    words: str
    old_result: str
    new_result: str
    used_result: str


def _format_old_result(matches: Sequence[dict[str, Any]]) -> str:
    if not matches:
        return "none"
    if len(matches) == 1:
        item = matches[0]
        return f"single: {item.get('name')} ({item.get('id')})"
    preview = ", ".join(str(item.get("name")) for item in matches[:3])
    suffix = ", ..." if len(matches) > 3 else ""
    return f"ambiguous ({len(matches)}): {preview}{suffix}"


def _format_new_result(resolved: LibraryExerciseMatch) -> str:
    if resolved.exercise is not None:
        return f"single: {resolved.exercise.get('name')} ({resolved.exercise.get('id')})"
    if resolved.candidates:
        total = len(resolved.all_matches) if resolved.all_matches else len(resolved.candidates)
        preview = ", ".join(str(item.get("name")) for item in resolved.candidates[:3])
        if resolved.more_than_three:
            return f"many ({total}): {preview}, ..."
        return f"ambiguous ({total}): {preview}"
    return "none"


def _results_differ(
    old_matches: Sequence[dict[str, Any]], resolved: LibraryExerciseMatch
) -> bool:
    old_ids = [str(item.get("id")) for item in old_matches]
    if resolved.exercise is not None:
        new_ids = [str(resolved.exercise.get("id"))]
    elif resolved.all_matches:
        new_ids = [str(item.get("id")) for item in resolved.all_matches]
    else:
        new_ids = [str(item.get("id")) for item in resolved.candidates]
    if (len(old_ids) == 1) != (resolved.exercise is not None):
        return True
    return set(old_ids) != set(new_ids)


def _escape_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def format_markdown_table(
    differences: Sequence[MatchDifference], *, total_queries: int
) -> str:
    lines = [
        "| Words | Old result | New result | Result used |",
        "| --- | --- | --- | --- |",
    ]
    for diff in differences:
        lines.append(
            f"| {_escape_cell(diff.words)} "
            f"| {_escape_cell(diff.old_result)} "
            f"| {_escape_cell(diff.new_result)} "
            f"| {_escape_cell(diff.used_result)} |"
        )
    lines.append("")
    lines.append(f"Total differences: {len(differences)} (checked {total_queries} queries)")
    return "\n".join(lines)


def compare_catalog(
    catalog_path: Path,
    *,
    embed_query: Callable[[str], list[float]] | None = None,
) -> tuple[list[MatchDifference], int]:
    """Compare old vs. new injury lookup across ``catalog_path`` read-only."""
    store = ReadOnlyCatalogStore(catalog_path)
    try:
        queries = build_comparison_queries(store)
        active_embed = embed_query
        if active_embed is None and not store.has_vec_exercises:
            active_embed = lambda _words: []  # noqa: E731 - nothing to compare with
        elif active_embed is None:
            from core.embeddings import get_embedding_model

            # Load the embedding model once for the whole run.
            model = get_embedding_model()
            active_embed = model.embed_query

        differences: list[MatchDifference] = []
        for query in queries:
            old_matches = old_rule_exercise_matches(store, query, active_embed)
            new_match = resolve_library_exercise(store, query)
            if _results_differ(old_matches, new_match):
                differences.append(
                    MatchDifference(
                        words=query,
                        old_result=_format_old_result(old_matches),
                        new_result=_format_new_result(new_match),
                        used_result=_format_old_result(
                            careful_exercise_matches(new_match, old_matches)
                        ),
                    )
                )
        return differences, len(queries)
    finally:
        store.close()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Compare legacy and shared Exercise match rules for injuries "
            "against a read-only SQLite catalog."
        )
    )
    parser.add_argument(
        "catalog_path",
        type=Path,
        help="Path to the SQLite exercise catalog database (opened read-only).",
    )
    args = parser.parse_args(argv)
    differences, total_queries = compare_catalog(args.catalog_path)
    print(format_markdown_table(differences, total_queries=total_queries))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
