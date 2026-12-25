"""Ticket #1090: injury exercise matching on shared ``agent.exercise_match``.

Covers:
- Exact name wins over similar variants.
- One fit is used directly.
- Two or three fits ask without choosing.
- More than three fits ask for a fuller name and return top three candidates.
- No fit returns empty.
- Arabic exercise names (single and ambiguous).
- An ambiguous name leaves every injury record, clearance, and restriction unchanged.
- Careful safety guard: when the new rule returns a single exercise while the
  old rule gave several or a different exercise, the old careful result is kept
  and logged for the owner.
- ``scripts/compare_injury_exercise_matches.py`` runs read-only on a small test
  catalog and reports a planted difference.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import HumanMessage

from agent.ProgramState import (
    GeneratedProgramSchema,
    ProgramDaySchema,
    ProgramExerciseSchema,
)
from agent.assistant_graph import stream_assistant_turn
from agent.exercise_match import resolve_library_exercise
from database.database_manager import DatabaseManager
from scripts import compare_injury_exercise_matches
from database.shared import _normalize_exercise_name
from service import injuries as injuries_service
from tests.fakes.chat_model import ScriptedChatModel


def _build_small_catalog(
    tmp_path: Path,
    exercises: list[tuple[str, str, str, str, str, list[str]]],
) -> DatabaseManager:
    """Create a minimal catalog DatabaseManager with controlled exercises.

    Each tuple is ``(id, display_name, source_name, body_part, equipment, aliases)``.
    """
    db = DatabaseManager(
        catalog_path=tmp_path / "catalog.db",
        ledgers_dir=tmp_path / "users",
        backups_dir=tmp_path / "backups",
        default_ledger_id="test_1090",
    )
    with db.catalog_locked() as conn:
        for table in (
            "exercise_aliases",
            "exercise_display_names",
            "exercise_curated_fields",
            "exercises",
        ):
            conn.execute(f"DELETE FROM {table}")
        for ex_id, display_name, source_name, body_part, equipment, aliases in exercises:
            conn.execute(
                "INSERT INTO exercises (id, name, body_part, target_muscle, equipment) "
                "VALUES (?, ?, ?, ?, ?)",
                (ex_id, source_name, body_part, body_part, equipment),
            )
            conn.execute(
                "INSERT INTO exercise_display_names (exercise_id, display_name, is_reviewed) "
                "VALUES (?, ?, 1)",
                (ex_id, display_name),
            )
            for alias in aliases:
                conn.execute(
                    "INSERT INTO exercise_aliases (exercise_id, alias, normalized_alias) "
                    "VALUES (?, ?, ?)",
                    (ex_id, alias, _normalize_exercise_name(alias)),
                )
        conn.commit()
    return db


@pytest.fixture
def small_store(tmp_path: Path):
    db = _build_small_catalog(
        tmp_path,
        [
            ("bb-bench", "Bench Press (Barbell)", "barbell bench press", "chest", "barbell", ["bench press"]),
            ("inc-bench", "Incline Bench Press (Barbell)", "barbell incline bench press", "chest", "barbell", []),
            ("dec-bench", "Decline Bench Press (Barbell)", "barbell decline bench press", "chest", "barbell", []),
            ("leg-press", "45° Leg Press (Plate-Loaded)", "sled 45 leg press", "upper legs", "sled machine", ["leg press"]),
            ("hack-squat", "Hack Squat (Plate-Loaded)", "sled hack squat", "upper legs", "sled machine", ["hack squat"]),
            ("back-squat", "Back Squat (Barbell)", "barbell full squat", "upper legs", "barbell", ["back squat"]),
            ("front-squat", "Front Squat (Barbell)", "barbell front squat", "upper legs", "barbell", []),
            ("goblet-squat", "Goblet Squat (Dumbbell)", "dumbbell goblet squat", "upper legs", "dumbbell", []),
            ("split-squat", "Bulgarian Split Squat (Dumbbell)", "dumbbell bulgarian split squat", "upper legs", "dumbbell", []),
            ("biceps-curl", "Biceps Curl (Dumbbell)", "dumbbell biceps curl", "upper arms", "dumbbell", []),
            ("hammer-curl", "Hammer Curl (Dumbbell)", "dumbbell hammer curl", "upper arms", "dumbbell", []),
            ("preacher-curl", "Preacher Curl (Dumbbell)", "dumbbell preacher curl", "upper arms", "dumbbell", []),
        ],
    )
    try:
        yield db
    finally:
        if db.ledger_conn is not None:
            db.ledger_conn.close()
        db.catalog_conn.close()


def test_exact_name_wins_over_variants(small_store):
    exact_display = resolve_library_exercise(small_store, "Bench Press (Barbell)")
    assert exact_display.exercise is not None
    assert exact_display.exercise["id"] == "bb-bench"
    assert exact_display.candidates == ()
    assert exact_display.more_than_three is False

    reordered = resolve_library_exercise(small_store, "Barbell Bench Press")
    assert reordered.exercise is not None
    assert reordered.exercise["id"] == "bb-bench"

    exact_alias = resolve_library_exercise(small_store, "bench press")
    assert exact_alias.exercise is not None
    assert exact_alias.exercise["id"] == "bb-bench"


def test_one_fit_is_used_directly(small_store):
    resolved = resolve_library_exercise(small_store, "goblet")
    assert resolved.exercise is not None
    assert resolved.exercise["id"] == "goblet-squat"
    assert resolved.candidates == ()
    assert resolved.more_than_three is False

    matches = injuries_service.resolve_exercise_matches(small_store, "goblet")
    assert [m["id"] for m in matches] == ["goblet-squat"]


def test_two_or_three_fits_ask_without_choosing(small_store):
    three_curls = resolve_library_exercise(small_store, "curl")
    assert three_curls.exercise is None
    assert three_curls.more_than_three is False
    assert {c["id"] for c in three_curls.candidates} == {
        "biceps-curl",
        "hammer-curl",
        "preacher-curl",
    }

    two_curls = resolve_library_exercise(small_store, "dumbbell squat")
    assert two_curls.exercise is None
    assert two_curls.more_than_three is False
    assert {c["id"] for c in two_curls.candidates} == {"goblet-squat", "split-squat"}


def test_many_fits_asks_for_fuller_name_with_closest_three(small_store):
    many = resolve_library_exercise(small_store, "squat")
    assert many.exercise is None
    assert many.more_than_three is True
    assert len(many.candidates) == 3
    assert len(many.all_matches) == 5

    plural_many = resolve_library_exercise(small_store, "squats")
    assert plural_many.exercise is None
    assert plural_many.more_than_three is True
    assert len(plural_many.candidates) == 3
    assert len(plural_many.all_matches) == 5


def test_no_fit_returns_empty(small_store):
    empty = resolve_library_exercise(small_store, "unicorn jump")
    assert empty.exercise is None
    assert empty.candidates == ()
    assert empty.more_than_three is False
    assert injuries_service.resolve_exercise_matches(small_store, "unicorn jump") == []
    assert injuries_service.resolve_exercise_matches(small_store, "") == []


def test_arabic_names_resolve_single_and_ambiguous(small_store):
    single = resolve_library_exercise(small_store, "ليج بريس")
    assert single.exercise is not None
    assert single.exercise["id"] == "leg-press"
    assert [m["id"] for m in injuries_service.resolve_exercise_matches(small_store, "ليج بريس")] == [
        "leg-press"
    ]

    hack = resolve_library_exercise(small_store, "هاك سكوات")
    assert hack.exercise is not None
    assert hack.exercise["id"] == "hack-squat"

    ambiguous = resolve_library_exercise(small_store, "سكوات")
    assert ambiguous.exercise is None
    assert ambiguous.more_than_three is True
    assert len(ambiguous.candidates) == 3
    assert len(injuries_service.resolve_exercise_matches(small_store, "سكوات")) == 5


@pytest.mark.parametrize(
    "message",
    [
        "my doctor said no squats",
        "الدكتور قالي بلاش سكوات",
    ],
)
def test_ambiguous_name_leaves_injury_clearances_and_restrictions_unchanged(
    fresh_store, monkeypatch, message
):
    ledger = fresh_store.ledger
    ledger.upsert_player_profile(
        {"weekly_frequency": 2, "equipment_access": "Commercial gym"}
    )
    back_squat = fresh_store.get_exercise_library_entry("43")
    hack_squat = fresh_store.get_exercise_library_entry("743")
    leg_ext = fresh_store.get_exercise_library_entry("585")
    assert back_squat and hack_squat and leg_ext
    program = GeneratedProgramSchema(
        program_name="Ambiguity Safety Program",
        split_type="Upper/Lower",
        weekly_frequency=2,
        days=[
            ProgramDaySchema(
                day_name="Lower A",
                day_order=1,
                exercises=[
                    ProgramExerciseSchema(
                        exercise_id=str(back_squat["id"]),
                        exercise_name=str(back_squat["name"]),
                        target_reps_min=8,
                        target_reps_max=12,
                    ),
                    ProgramExerciseSchema(
                        exercise_id=str(hack_squat["id"]),
                        exercise_name=str(hack_squat["name"]),
                        target_reps_min=8,
                        target_reps_max=12,
                    ),
                    ProgramExerciseSchema(
                        exercise_id=str(leg_ext["id"]),
                        exercise_name=str(leg_ext["name"]),
                        target_reps_min=10,
                        target_reps_max=15,
                    ),
                ],
            ),
        ],
    )
    ledger.save_training_program(program.model_dump())
    injury, _ = ledger.create_injury_record("knee", "Pain during squats")
    restrictions_before = (
        ledger.list_movement_restrictions()
        if hasattr(ledger, "list_movement_restrictions")
        else []
    )

    monkeypatch.setattr("agent.assistant_graph.llm", ScriptedChatModel([]))
    state = {
        "messages": [HumanMessage(content=message)],
        "trainee_id": "test-1090-ambiguous",
        "player_account_id": None,
        "coach_tone": "Direct",
        "custom_instructions": "",
        "telemetry_context": "",
        "intent": None,
        "intent_metadata": {},
        "program_updated": False,
        "response_content": None,
    }
    reply = "".join(
        stream_assistant_turn(state, ledger=ledger, store=fresh_store)
    )

    assert state["intent"] == "exercise_clearance_update"
    assert state.get("reply_actions"), "ambiguous name must ask with choice buttons"
    assert reply.strip()
    assert ledger.get_pending_exercise_clearance(injury["id"]) is not None
    # Nothing was cleared, restricted, or moved to physician_seen.
    assert ledger.get_injury_record(injury["id"])["status"] == "reported"
    assert ledger.list_exercise_clearances(injury["id"]) == []
    if hasattr(ledger, "list_movement_restrictions"):
        assert ledger.list_movement_restrictions() == restrictions_before


def test_old_careful_result_is_kept_when_old_gave_several(tmp_path: Path, caplog):
    # "Bench Press (Barbell)" has source "flat barbell press" and no "barbell bench press"
    # alias, so old find_exercises_by_name("Barbell Bench Press") falls through to token-AND
    # and returns BOTH exercises, while the new rule recognizes "Barbell Bench Press" as an
    # exact word-order match for "Bench Press (Barbell)".
    db = _build_small_catalog(
        tmp_path,
        [
            ("bb-bench", "Bench Press (Barbell)", "flat barbell press", "chest", "barbell", []),
            ("inc-bench", "Incline Bench Press (Barbell)", "incline barbell press", "chest", "barbell", []),
        ],
    )
    try:
        new_only = resolve_library_exercise(db, "Barbell Bench Press")
        assert new_only.exercise is not None
        assert new_only.exercise["id"] == "bb-bench"

        old_only = db.find_exercises_by_name("Barbell Bench Press", limit=None)
        assert {item["id"] for item in old_only} == {"bb-bench", "inc-bench"}

        with caplog.at_level(logging.INFO):
            kept = injuries_service.resolve_exercise_matches(db, "Barbell Bench Press")

        assert {item["id"] for item in kept} == {"bb-bench", "inc-bench"}
        assert any(
            "kept the careful old result" in record.getMessage()
            for record in caplog.records
        )
    finally:
        if db.ledger_conn is not None:
            db.ledger_conn.close()
        db.catalog_conn.close()


def test_old_careful_result_is_kept_when_old_gave_different_single(caplog):
    class _DivergentStore:
        def _find_exercises_by_name_with_exact_matches(
            self, query: str, limit: int | None = 3
        ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
            del query, limit
            match = {"id": "new-ex", "name": "New Exercise", "source_name": "new exercise"}
            return [match], [match]

        def find_exercises_by_name(
            self, query: str, limit: int | None = 5
        ) -> list[dict[str, Any]]:
            del query, limit
            return [{"id": "old-ex", "name": "Old Exercise", "source_name": "old exercise"}]

    store = _DivergentStore()
    with caplog.at_level(logging.INFO):
        kept = injuries_service.resolve_exercise_matches(store, "New Exercise")

    assert [item["id"] for item in kept] == ["old-ex"]
    assert any(
        "kept the careful old result" in record.getMessage()
        for record in caplog.records
    )


class _MeaningStore:
    """The new rule finds one exercise; the old name search finds nothing."""

    def __init__(self, similar):
        self._similar = similar

    def _find_exercises_by_name_with_exact_matches(self, query, limit=3):
        match = {"id": "new-ex", "name": "New Exercise", "source_name": "new exercise"}
        return [match], [match]

    def find_exercises_by_name(self, query, limit=5):
        return []

    def search_similar_exercises(self, query_vector, limit=5):
        if isinstance(self._similar, Exception):
            raise self._similar
        return self._similar


def _near(exercise_id, distance=0.1):
    return {"id": exercise_id, "name": exercise_id, "distance": distance}


@pytest.mark.parametrize(("similar", "expected"), [
    ([_near("a"), _near("b")], ["a", "b"]),
    ([_near("other")], ["other"]),
    ([_near("new-ex")], ["new-ex"]),
    ([_near("far", 0.5)], ["new-ex"]),
    ([], ["new-ex"]),
    # Can't be confirmed: name nothing, so the Player is asked.
    (RuntimeError("search is down"), []),
])
def test_old_meaning_search_also_keeps_the_careful_result(monkeypatch, similar, expected):
    monkeypatch.setattr(
        "core.embeddings.get_embedding_model",
        lambda: SimpleNamespace(embed_query=lambda _words: [0.0]),
    )
    matches = injuries_service.resolve_exercise_matches(_MeaningStore(similar), "New Exercise")
    assert [item["id"] for item in matches] == expected


def test_embedding_is_not_loaded_when_the_name_search_answered(small_store, monkeypatch):
    def not_needed():
        raise AssertionError("the name search already answered")

    monkeypatch.setattr("core.embeddings.get_embedding_model", not_needed)
    matches = injuries_service.resolve_exercise_matches(small_store, "Bench Press (Barbell)")
    assert "bb-bench" in {item["id"] for item in matches}


def test_player_words_never_reach_the_logs(caplog):
    class _Two(_MeaningStore):
        def find_exercises_by_name(self, query, limit=5):
            return [_near("a"), _near("b")]

    with caplog.at_level(logging.DEBUG):
        injuries_service.resolve_exercise_matches(_Two([]), "New Exercise")
        injuries_service.resolve_exercise_matches(
            _MeaningStore(RuntimeError("New Exercise")), "New Exercise"
        )
    assert "kept the careful old result" in caplog.text
    assert "new exercise" not in caplog.text.casefold()


def test_compare_script_runs_read_only_and_reports_planted_difference(
    tmp_path: Path, capsys
):
    # Plant differences:
    # 1) "plank": old rule matches both "Side Plank" and alias-only "Shoulder Tap"
    #    ("plank shoulder tap"); new rule drops alias-only hits and returns single "Side Plank".
    # 2) "ليج بريس": old rule does not translate Arabic (none); new rule returns
    #    single "45° Leg Press (Plate-Loaded)".
    db = _build_small_catalog(
        tmp_path,
        [
            ("side-plank", "Side Plank", "side plank", "waist", "body weight", []),
            ("shoulder-tap", "Shoulder Tap", "shoulder tap", "waist", "body weight", ["plank shoulder tap"]),
            ("leg-press", "45° Leg Press (Plate-Loaded)", "sled 45 leg press", "upper legs", "sled machine", ["leg press"]),
        ],
    )
    catalog_path = db.catalog_path
    if db.ledger_conn is not None:
        db.ledger_conn.close()
    db.catalog_conn.close()

    digest_before = hashlib.sha256(catalog_path.read_bytes()).hexdigest()

    exit_code = compare_injury_exercise_matches.main([str(catalog_path)])
    captured = capsys.readouterr().out

    assert exit_code == 0
    assert "| Words | Old result | New result | Result used |" in captured
    assert "Total differences:" in captured
    assert "| plank | ambiguous (2):" in captured
    assert "single: Side Plank (side-plank)" in captured
    assert "| ليج بريس | none | single: 45° Leg Press (Plate-Loaded) (leg-press) |" in captured
    assert hashlib.sha256(catalog_path.read_bytes()).hexdigest() == digest_before
