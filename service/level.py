"""The Player's level: the check in Profile, an easier level, and the easier start (#1289).

``core.level_exam`` holds the rules. This module reads and saves the answers.
Lift numbers stay in the Training ledger: never log them, never send them to
analytics or to an assistant.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from agent.program_blueprints import experience_level_for_profile, prescription_level_for_profile
from core import level_exam as exam
from service import programs

logger = logging.getLogger(__name__)

FEATURES_HEADER = "X-MAYOS-Features"
LEVEL_EXAM_FEATURE = "level-exam"
#: Set when the Player picked an easier level instead of taking the check.
CHOSEN_LEVEL_ANSWER = "level_choice"
EASIER_START_DAYS = 28


class LevelCheckOff(Exception):
    """The level check is switched off."""


class ProfileMissing(Exception):
    """There is no Training profile to check a level for."""


class LevelNotLower(ValueError):
    """The Player can only pick a level below their own; a higher one needs the check."""


def level_exam_enabled() -> bool:
    """On by default; ``LEVEL_EXAM_ENABLED=0`` brings back the training years question."""
    return os.getenv("LEVEL_EXAM_ENABLED", "1").strip().lower() not in {"0", "false", "off", "no"}


def app_has_level_exam(features_header: str | None) -> bool:
    """Whether this app can show the exam and the server has it on."""
    features = {part.strip().lower() for part in (features_header or "").split(",")}
    return LEVEL_EXAM_FEATURE in features and level_exam_enabled()


def result_view(result: exam.LevelResult) -> dict[str, Any]:
    """The result as codes. The app owns the words."""
    return {
        "level": result.level,
        "reason": result.reason,
        "reason_lifts": list(result.reason_lifts),
        "easier_start": result.easier_start,
        "lifts_could_raise": result.lifts_could_raise,
    }


def level_columns(
    answers: Mapping[str, Any],
    result: exam.LevelResult,
    *,
    now: datetime,
    running_easier_start: str | None = None,
) -> dict[str, Any]:
    """The profile columns a finished check writes, the older years columns in step."""
    started = None
    if result.easier_start:
        # A second check during the easier start doesn't begin the 4 weeks again.
        started = running_easier_start or now.replace(microsecond=0).isoformat()
    return {
        "experience_level": result.level,
        "level_return_started_at": started,
        "training_experience": exam.YEARS_CHOICE[answers[exam.TRAINING_TIME]],
        "training_age_years": exam.TRAINING_AGE_YEARS[answers[exam.TRAINING_TIME]],
    }


def columns_for_years_edit(profile: Mapping[str, Any], payload: Mapping[str, Any]) -> dict[str, Any]:
    """What a training years edit does to a saved level (older apps still send one).

    With the check on, years may lower the level and never raise it. With it off,
    the years decide again.
    """
    if not profile.get("experience_level") or "training_age_years" not in payload:
        return {}
    years = float(payload["training_age_years"])
    if "training_experience" in payload:
        # Compare the choice: the check keeps finer years inside the same choice.
        unchanged = payload["training_experience"] == profile.get("training_experience")
    else:
        unchanged = years == float(profile.get("training_age_years") or 0)
    if unchanged:
        return {}
    if not level_exam_enabled():
        return {"experience_level": None, "level_return_started_at": None}
    years_level = experience_level_for_profile({"training_age_years": years})
    if not exam.is_lower(years_level, experience_level_for_profile(profile)):
        return {}
    return _lower_level_columns(years_level)


def _lower_level_columns(level: str) -> dict[str, Any]:
    columns: dict[str, Any] = {"experience_level": level}
    if level == "beginner":
        # Beginner already has the easier start's effort and order.
        columns["level_return_started_at"] = None
    return columns


def level_changed(before: Mapping[str, Any], after: Mapping[str, Any]) -> bool:
    return (
        experience_level_for_profile(before) != experience_level_for_profile(after)
        or prescription_level_for_profile(before) != prescription_level_for_profile(after)
    )


def saved_level_answers(ledger: Any) -> dict[str, Any]:
    """The Player's saved answers that still fit their question."""
    answers = {}
    for name, entry in ledger.load_intake_answers().items():
        if name not in exam.LEVEL_QUESTIONS:
            continue
        try:
            answers[name] = exam.validate_level_answer(name, entry["value"])
        except exam.LevelAnswerError:
            continue
    return answers


def read_level(ledger: Any) -> dict[str, Any]:
    """The level in force, where it came from and the answers behind it."""
    profile = ledger.get_player_profile()
    if not profile:
        raise ProfileMissing
    level = experience_level_for_profile(profile)
    player = exam.ExamPlayer.from_profile(profile)
    answers = saved_level_answers(ledger) if profile.get("experience_level") else {}
    if not profile.get("experience_level"):
        source = "training_years"
    elif CHOSEN_LEVEL_ANSWER in ledger.load_intake_answers():
        source = "chosen"
    else:
        source = "check"
    could_raise = (
        source == "check"
        and level == "intermediate"
        and exam.TRAINING_TIME in answers
        and exam.decide_level(answers, player).lifts_could_raise
    )
    return {
        "check_enabled": level_exam_enabled(),
        "level": level,
        "source": source,
        "training_experience": profile.get("training_experience"),
        "answers": answers,
        "lifts_could_raise": could_raise,
        "easier_levels": [name for name in reversed(exam.LEVELS) if exam.is_lower(name, level)],
        "easier_start_active": bool(profile.get("level_return_started_at")),
    }


def check_level(
    db: Any,
    ledger: Any,
    player_account_id: str | None,
    raw_answers: Mapping[str, Any],
    confirmed_lifts: tuple[str, ...] = (),
) -> dict[str, Any]:
    """One step of the check from Profile. Nothing is saved until every question is answered.

    Returns the next question, the lifts to confirm, or the saved result. A lifts
    answer of ``None`` skips the lifts.
    """
    if not level_exam_enabled():
        raise LevelCheckOff
    given = {name: exam.validate_level_answer(name, value) for name, value in raw_answers.items()}
    with ledger.ledger_transaction():
        profile = ledger.get_player_profile()
        if not profile:
            raise ProfileMissing
        player = exam.ExamPlayer.from_profile(profile)
        questions = exam.questions_for(given, player)
        view = {"questions": list(questions), "next_question": None, "confirm_lifts": [], "result": None}
        missing = next((name for name in questions if name not in given), None)
        if missing is not None:
            return {**view, "status": "question", "next_question": missing}
        answers = exam.applicable_answers(given, player)
        unlikely = [name for name in exam.unlikely_lifts(answers.get(exam.LIFTS), player) if name not in confirmed_lifts]
        if unlikely:
            return {**view, "status": "confirm_lifts", "confirm_lifts": unlikely}
        result = exam.decide_level(answers, player, experience_level_for_profile(profile))
        columns = level_columns(
            answers, result, now=datetime.now(UTC),
            running_easier_start=profile.get("level_return_started_at"),
        )
        ledger.delete_intake_answers((*exam.LEVEL_QUESTIONS, CHOSEN_LEVEL_ANSWER))
        for name, value in {**answers, "training_experience": columns["training_experience"]}.items():
            ledger.save_intake_answer(name, value, prefilled=False)
        offered = _save_level(db, ledger, player_account_id, profile, columns)
    return {
        **view,
        "status": "saved",
        "result": result_view(result),
        "regeneration_offer_created": offered,
        "player_controls_program": programs.player_controls_program(db, ledger, player_account_id),
    }


def choose_easier_level(
    db: Any, ledger: Any, player_account_id: str | None, level: str
) -> dict[str, Any]:
    """Saves a level below the Player's own, whenever they ask."""
    if not level_exam_enabled():
        raise LevelCheckOff
    with ledger.ledger_transaction():
        profile = ledger.get_player_profile()
        if not profile:
            raise ProfileMissing
        if level not in exam.LEVELS or not exam.is_lower(level, experience_level_for_profile(profile)):
            raise LevelNotLower
        ledger.save_intake_answer(CHOSEN_LEVEL_ANSWER, level, prefilled=False)
        offered = _save_level(db, ledger, player_account_id, profile, _lower_level_columns(level))
        view = read_level(ledger)
    return {**view, "regeneration_offer_created": offered}


def _save_level(
    db: Any, ledger: Any, player_account_id: str | None, profile: dict[str, Any], columns: dict[str, Any]
) -> bool:
    """Writes the columns; a new level offers one rebuild and leaves the Program alone."""
    updated = {**profile, **columns}
    ledger.upsert_player_profile(updated)
    return level_changed(profile, updated) and programs.offer_program_rebuild(
        db, ledger, player_account_id, "training_experience_changed"
    )


def finish_easier_start(
    db: Any, ledger: Any, player_account_id: str | None, now: datetime | None = None
) -> bool:
    """Ends the easier start at the first saved workout after 4 weeks, with one rebuild offer.

    Best effort: a failure here never fails the workout, and the next one tries again.
    """
    try:
        started_at = (ledger.get_player_profile() or {}).get("level_return_started_at")
        if not started_at:
            return False
        started = _utc(started_at)
        if (now or datetime.now(UTC)) - started < timedelta(days=EASIER_START_DAYS):
            return False
        with ledger.ledger_transaction():
            if not ledger.clear_level_return(started_at):
                return False
            active = ledger.get_active_program()
            if active is None or not active.created_at or _utc(active.created_at) < started:
                # The Program was never rebuilt for the easier start: nothing to go back from.
                return False
            return programs.offer_program_rebuild(db, ledger, player_account_id, "easier_start_finished")
    except Exception:
        logger.exception("Could not finish the easier start after a workout")
        return False


def _utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(str(value))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
