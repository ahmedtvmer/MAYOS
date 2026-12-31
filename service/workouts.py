"""Workout prescription and session-commit logic (moved verbatim from the UI layer)."""

import json
import logging
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from agent.chat_markers import SessionPointerFacts, format_session_pointer
from agent.program_blueprints import SLOT_SPECS
from agent.program_order import shares_main_muscle
from agent.ProgramState import program_exercise_working_sets
from agent.debrief import generate_session_debrief
from agent.progression_engine import (
    SessionExerciseRecord,
    WorkingSetAggregates,
    best_zero_load_reps as _best_zero_load_reps,
    evaluate_session_most_reps,
    evaluate_session_prs,
    evaluate_systemic_fatigue,
    is_body_weight_or_band_equipment,
    project_next_load,
    set_e1rm,
)
from core.effort import min_rir_label, rir_from_rpe
from core.cardio_calories import estimate_cardio_calories
from database import special_ranks
from database.exercise_resolution import resolve_exercise_display_row
from core.deload_choices import DELOAD_CHOICE_APPLY, DELOAD_CHOICE_UNDO
from core.warmup import calculate_warmup_sets
from service._base import ledger_scope
from service import analytics, cardio_steps
from service import workout_analytics
from service import stall_alerts, stalling
from service import training_status as training_status_service
from service import progress_pushes
from service import xp as xp_service
from service import checkpoint_reviews as checkpoint_reviews_service
from service import programs
from service.schedule import latest_schedule_timezone, local_date_in, local_today, parse_iso_date
from utils.plate_calculator import calculate_barbell_plates

logger = logging.getLogger(__name__)

#: Performed dates may be entered or corrected up to three days back (ADR 020).
MAX_BACKDATE_DAYS = 3

#: Device clocks drift; a capture timestamp within this window of "now" is fine.
CLOCK_SKEW = timedelta(minutes=10)
WORKOUT_CLOCK_SKEW = timedelta(minutes=5)
MAX_WORKOUT_DURATION_SECONDS = 6 * 60 * 60

DELOAD_STATE_APPLIED = "applied"
DELOAD_STATE_SUGGESTED = "suggested"
DELOAD_STATE_NONE = "none"


class SessionSyncValidationError(ValueError):
    """Raised for an invalid commit request (mapped to HTTP 400 by the router)."""


class SessionCorrectionNotAllowedError(Exception):
    """The session is older than the three-day correction window (mapped to HTTP 409, ADR 035)."""


class ProgramVersionMismatchError(Exception):
    """The captured program version no longer matches the player's active program."""

    def __init__(self, active_version: int | None):
        self.active_version = active_version
        super().__init__("program_version_mismatch")


class DayPlanNotFoundError(Exception):
    """No training day with the requested order exists on the active program."""

    def __init__(self, day_order: int):
        self.day_order = day_order
        super().__init__(f"No day with order {day_order}.")


@dataclass(frozen=True)
class CommitOutcome:
    """A session commit's response body and whether this call performed the commit."""

    body: dict[str, Any]
    created: bool


@dataclass(frozen=True)
class SyncMetadata:
    """Offline-sync identity for one commit (ADR 020/033); all-``None`` for the legacy path."""

    client_session_id: str | None = None
    performed_date: str | None = None
    performed_timezone: str | None = None
    program_version: int | None = None
    captured_at: str | None = None
    captured_offline: bool = False
    duration_seconds: int | None = None
    started_at: str | None = None


def _session_times(sync: SyncMetadata, uploaded_at: str) -> tuple[str, str, int | None]:
    """Resolve client workout times, retaining upload-time behavior for legacy/bad input."""
    if sync.started_at is None:
        if sync.duration_seconds is None:
            return uploaded_at, uploaded_at, None
        try:
            legacy_duration = int(sync.duration_seconds)
        except (TypeError, ValueError, OverflowError):
            legacy_duration = -1
        if 1 <= legacy_duration <= 86400:
            # Pre-start-time clients (including v53 clients) historically sent
            # duration independently; keep that contract while timestamps stay
            # at upload time.
            return uploaded_at, uploaded_at, legacy_duration
        return uploaded_at, uploaded_at, None
    rule: str | None = None
    started: datetime | None = None
    if sync.duration_seconds is None:
        rule = "incomplete_workout_timing"
    else:
        try:
            started = datetime.fromisoformat(sync.started_at.replace("Z", "+00:00"))
            if started.tzinfo is None:
                rule = "start_missing_timezone"
        except (TypeError, ValueError):
            rule = "invalid_start"
        try:
            duration = int(sync.duration_seconds)
        except (TypeError, ValueError, OverflowError):
            duration = -1
        if rule is None and (duration < 1 or duration > MAX_WORKOUT_DURATION_SECONDS):
            rule = "duration_out_of_bounds"
        if rule is None and started is not None:
            now = datetime.fromisoformat(uploaded_at.replace("Z", "+00:00"))
            if started.astimezone(UTC) > now.astimezone(UTC) + WORKOUT_CLOCK_SKEW:
                rule = "start_in_future"
            else:
                try:
                    timezone = ZoneInfo(sync.performed_timezone or "UTC")
                    performed = parse_iso_date(sync.performed_date or "", "performed_date")
                    started_date = started.astimezone(timezone).date()
                    if (
                        started_date < performed - timedelta(days=MAX_BACKDATE_DAYS)
                        or started_date > performed
                    ):
                        rule = "start_outside_correction_window"
                except (ValueError, ZoneInfoNotFoundError):
                    rule = "start_outside_correction_window"
    if rule is not None:
        logger.warning("Workout client timing fell back to upload time: rule=%s", rule)
        return uploaded_at, uploaded_at, None
    assert started is not None
    normalized_start = started.astimezone(UTC).isoformat()
    completed = (started.astimezone(UTC) + timedelta(seconds=duration)).isoformat()
    return normalized_start, completed, duration


def day_plan_from(program: Any, day_order: int, week_order: int = 1) -> Any:
    """The requested training day, or ``DayPlanNotFoundError`` (shared by service and router)."""
    for day in program.days:
        if day.day_order == day_order and day.week_order == week_order:
            return day
    raise DayPlanNotFoundError(day_order)


def is_historical_program(
    program_version: int | None, active_program_version_at_sync: int | None
) -> bool:
    """True when a session was captured against a program older than the one active at sync (ADR 034).

    Single source of truth for the derived flag. The database layer returns only
    the raw stored versions; callers in the service layer derive the flag.
    """
    return (
        program_version is not None
        and active_program_version_at_sync is not None
        and int(program_version) < int(active_program_version_at_sync)
    )


def resolve_sync_program(db: Any, ledger: Any, active_program: Any, captured_version: int | None) -> Any:
    """The program to commit a draft against, or raise ``ProgramVersionMismatchError`` (ADR 034).

    The captured version must exist in the player's ledger and be no newer than
    the active version. An equal version resolves to the active program; an
    older version resolves to the historical (inactive) program row, which is
    never reactivated or rewritten. An unknown, newer, or missing version is
    refused.
    """
    active_version = active_program.version
    if captured_version is None or active_version is None:
        raise ProgramVersionMismatchError(active_version)
    if captured_version == active_version:
        return active_program
    if captured_version < active_version:
        historical = ledger.get_program_by_version(captured_version)
        if historical is not None:
            return historical
    raise ProgramVersionMismatchError(active_version)


def _now() -> datetime:
    """The single clock seam for sync validation; tests monkeypatch this."""
    return datetime.now(UTC)


def _parse_captured_at(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise SessionSyncValidationError("captured_at must be an ISO instant.")
    raw = value.strip()
    try:
        parsed = datetime.fromisoformat(raw[:-1] + "+00:00" if raw.endswith("Z") else raw)
    except ValueError:
        raise SessionSyncValidationError("captured_at must be an ISO instant.") from None
    if parsed.tzinfo is None:
        raise SessionSyncValidationError("captured_at must include a timezone offset.")
    return parsed


def _performed_date_window(*, timezone: str, capture: datetime, current: datetime) -> tuple[date, date]:
    """The inclusive performed-date window for one capture instant (ADR 020/035).

    A performed date may be up to ``MAX_BACKDATE_DAYS`` before the capture's
    local date and never after it, nor after the player's local today. Both the
    entry path (ADR 033) and the correction path derive their bounds here, and
    the local dates come from the ADR 029 ``local_date_in`` helper, so there is
    one definition of the window.
    """
    capture_local = local_date_in(capture, timezone)
    local_today = local_date_in(current, timezone)
    earliest = capture_local - timedelta(days=MAX_BACKDATE_DAYS)
    latest = min(capture_local, local_today)
    return earliest, latest


def _validate_performed_within_window(performed: date, *, earliest: date, latest: date) -> None:
    """Refuses a performed date outside ``[earliest, latest]`` with the shared messages."""
    if performed > latest:
        raise SessionSyncValidationError(
            "performed_date cannot be after the workout was captured or in the future."
        )
    if performed < earliest:
        raise SessionSyncValidationError(
            f"performed_date cannot be more than {MAX_BACKDATE_DAYS} days before the workout was captured."
        )


def validate_sync_fields(
    performed_date: Any,
    performed_timezone: Any,
    captured_at: Any,
    *,
    now: datetime | None = None,
) -> tuple[date, str, datetime]:
    """Validates the offline-sync fields (ADR 020/033).

    ``performed_date`` must be a strict ``YYYY-MM-DD`` within the capture-anchored
    window: no more than three days before the local date of ``captured_at`` and
    never after it, nor after the player's local today. ``captured_at`` must be a
    timezone-aware ISO instant that is not in the future beyond a small clock
    skew. An unknown timezone is refused rather than guessed.
    """
    if not isinstance(performed_timezone, str) or not performed_timezone.strip():
        raise SessionSyncValidationError("A performed timezone is required.")
    try:
        ZoneInfo(performed_timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise SessionSyncValidationError(f"Unknown timezone: {performed_timezone}.") from None

    try:
        performed = parse_iso_date(performed_date, "performed_date")
    except ValueError as exc:
        raise SessionSyncValidationError(str(exc)) from None
    captured = _parse_captured_at(captured_at)
    current = now or _now()
    if captured > current + CLOCK_SKEW:
        raise SessionSyncValidationError("captured_at cannot be in the future.")

    earliest, latest = _performed_date_window(
        timezone=performed_timezone, capture=captured, current=current
    )
    _validate_performed_within_window(performed, earliest=earliest, latest=latest)
    return performed, performed_timezone, captured


def _correction_timezone(performed_timezone: Any, schedule_timezone: str | None) -> str:
    """The session's performed timezone, else the player's schedule timezone, else UTC (ADR 029/035)."""
    if isinstance(performed_timezone, str) and performed_timezone.strip():
        return performed_timezone.strip()
    return schedule_timezone or "UTC"


def validate_performed_date_correction(
    performed_date: Any,
    *,
    session_date: Any,
    performed_timezone: Any,
    schedule_timezone: str | None,
    capture_instant: Any,
    now: datetime | None = None,
) -> tuple[date, date, str]:
    """Validates a performed-date correction against the same window as entry (ADR 020/035).

    The new date must be a strict ``YYYY-MM-DD`` within the shared capture-anchored
    window: no more than ``MAX_BACKDATE_DAYS`` before the capture's local date and
    never after it, nor after the player's local today (the session's performed
    timezone, else the player's schedule timezone, else UTC). The session itself
    is correctable only while its capture local date is within that window of the
    player's local today; otherwise it is history that can no longer be rewritten.

    Returns ``(new_date, previous_date, timezone)``.
    """
    try:
        performed = parse_iso_date(performed_date, "performed_date")
    except ValueError as exc:
        raise SessionSyncValidationError(str(exc)) from None
    try:
        previous = parse_iso_date(session_date, "session_date")
    except ValueError as exc:
        raise SessionSyncValidationError(str(exc)) from None

    timezone = _correction_timezone(performed_timezone, schedule_timezone)
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise SessionSyncValidationError(f"Unknown timezone: {timezone}.") from None

    captured = _parse_captured_at(capture_instant)
    current = now or _now()
    capture_local = local_date_in(captured, timezone)
    if (local_date_in(current, timezone) - capture_local).days > MAX_BACKDATE_DAYS:
        raise SessionCorrectionNotAllowedError(
            f"A performed date can be corrected only within {MAX_BACKDATE_DAYS} days of the workout."
        )

    earliest, latest = _performed_date_window(
        timezone=timezone, capture=captured, current=current
    )
    _validate_performed_within_window(performed, earliest=earliest, latest=latest)
    return performed, previous, timezone


def _evaluate_missed_days(db: Any, account_id: str) -> None:
    """Best-effort attendance refresh after a commit; never fails the workout commit (ADR 030)."""
    try:
        from service import missed_day_alerts

        missed_day_alerts.evaluate_for_ledger(db, account_id)
    except Exception:
        logger.exception("Missed-day alert evaluation raised unexpectedly after session commit")


def _evaluate_stalling(db: Any, account_id: str, session_id: str) -> None:
    """Refresh stall length and its Coach alert after a commit, best-effort."""
    try:
        assignment = db.get_active_assignment_for_player(account_id) if account_id else None
        if assignment is None:
            return
        length, window_start = stalling.recount_assignment(db, assignment)
        stall_alerts.evaluate_commit(db, assignment, session_id, length, window_start)
    except FileNotFoundError:
        logger.warning("Stall-length evaluation skipped after session commit; player ledger is missing.")
    except Exception:
        logger.exception("Stall-length evaluation raised unexpectedly after session commit")


def _evaluate_progression_alerts(
    db: Any,
    account_id: str,
    session_id: str,
    session_date: str,
    exercise_summaries: list[dict[str, Any]],
    fatigue_post: dict[str, Any],
) -> None:
    """Best-effort deload/regression alert evaluation after a commit (ADR 032).

    Catalog-only, so it is safe to run after the missed-day hook has unmounted the
    player's ledger; a failure never fails the workout commit.
    """
    try:
        from service import progression_alerts

        progression_alerts.evaluate_commit(
            db, account_id, session_id, session_date, exercise_summaries, fatigue_post
        )
    except Exception:
        logger.exception("Progression alert evaluation raised unexpectedly after session commit")


def _evaluate_self_alerts(
    db: Any,
    account_id: str,
    session_id: str,
    session_date: str,
    exercise_summaries: list[dict[str, Any]],
) -> None:
    """Best-effort self-coach slip alerts after a commit (#741); never fails the commit."""
    try:
        from service import self_alerts

        self_alerts.evaluate_commit(db, account_id, session_id, session_date, exercise_summaries)
    except Exception:
        logger.exception("Self-coach slip alert evaluation raised unexpectedly after session commit")


def _evaluate_program_end_alerts(db: Any, account_id: str) -> None:
    """Best-effort final-week alerts after a committed workout (#332)."""
    try:
        from service import program_end_alerts

        program_end_alerts.evaluate_for_player(db, account_id)
    except Exception:
        logger.exception("Final Program week alert evaluation raised after session commit")


def _run_post_commit_hooks(
    db: Any,
    account_id: str | None,
    session_id: str,
    session_date: str,
    exercise_summaries: list[dict[str, Any]],
    fatigue_post: dict[str, Any],
) -> None:
    """Catalog hooks that run after the ledger transaction commits (ADR 030/032)."""
    if not account_id:
        return
    _evaluate_missed_days(db, account_id)
    _evaluate_stalling(db, account_id, session_id)
    _evaluate_progression_alerts(db, account_id, session_id, session_date, exercise_summaries, fatigue_post)
    _evaluate_self_alerts(db, account_id, session_id, session_date, exercise_summaries)
    _evaluate_program_end_alerts(db, account_id)


def _is_barbell(exercise: Any) -> bool:
    return "barbell" in exercise.exercise_name.lower() or "barbell" in str(getattr(exercise, "equipment", "")).lower()


def _exercise_equipment(db: Any, exercise: Any) -> str:
    """The exercise's equipment; older saved programs lack it, so ask the library."""
    equipment = getattr(exercise, "equipment", None)
    if not equipment:
        row = resolve_exercise_display_row(db, str(exercise.exercise_id)) or {}
        equipment = row.get("equipment")
    return equipment or ("barbell" if _is_barbell(exercise) else "other")


def evaluate_fatigue(db: Any, ledger_id: str, ledger: Any | None = None) -> dict[str, Any]:
    with ledger_scope(db, ledger, ledger_id) as ledger:
        return evaluate_systemic_fatigue(ledger)


def build_prescription(
    db: Any,
    ledger_id: str,
    day_plan: Any,
    ledger: Any | None = None,
    *,
    player_account_id: str,
) -> dict[str, Any]:
    """Build targets using the ledger plus the player's registry identity."""
    assignment = db.get_active_assignment_for_player(player_account_id)
    with ledger_scope(db, ledger, ledger_id) as ledger:
        return _build_prescription(db, ledger, day_plan, assignment)


def _build_prescription(db: Any, ledger: Any, day_plan: Any, assignment: dict[str, Any] | None) -> dict[str, Any]:
    fatigue_info = evaluate_systemic_fatigue(ledger)
    deload_state = _prescription_deload_state(fatigue_info, assignment)
    choice = ledger.get_deload_choice()
    if deload_state["state"] == DELOAD_STATE_APPLIED and choice == DELOAD_CHOICE_UNDO:
        deload_state = _prescription_deload_state(
            {**fatigue_info, "deload_recommended": False}, assignment
        )
    elif deload_state["state"] == DELOAD_STATE_SUGGESTED and choice == DELOAD_CHOICE_APPLY:
        deload_state = {**deload_state, "state": DELOAD_STATE_APPLIED}
    targets = []
    restrictions = (ledger.get_player_profile() or {}).get("movement_restrictions", [])
    for ex_idx, ex in enumerate(day_plan.exercises, start=1):
        is_barbell = _is_barbell(ex)
        groups = ex.set_groups or []
        effective_sets = program_exercise_working_sets(ex)
        target_rpe_cap = ex.target_rpe or 8.5
        if deload_state["state"] == DELOAD_STATE_APPLIED:
            effective_sets = max(1, round(effective_sets * fatigue_info["volume_multiplier"]))
            target_rpe_cap = fatigue_info["intensity_cap_rpe"] or target_rpe_cap
            groups = [
                group.model_copy(update={"target_rir": 10 - target_rpe_cap})
                for group in groups
            ]
        last_perf = ledger.get_last_performance(ex.exercise_id)
        entry: dict[str, Any] = {
            "exercise_id": str(ex.exercise_id),
            "exercise_name": ex.exercise_name,
            "is_barbell": is_barbell,
            "effective_sets": effective_sets,
            "set_groups": [group.model_dump() for group in groups],
            "target_rpe_cap": target_rpe_cap,
            "last_perf": last_perf,
            "projected_weight": None,
        }
        if restrictions:
            from core.movement_restrictions import restriction_for_candidate

            catalog_entry = db.get_exercise_library_entry(str(ex.exercise_id)) or {}
            restriction = restriction_for_candidate(
                catalog_entry, str(getattr(ex, "slot_key", "") or ""), restrictions
            )
            if restriction:
                entry["movement_restriction"] = {
                    "label": restriction,
                    "message_code": "program.movement_restricted.v1",
                }
        if last_perf:
            top_prev = max(last_perf, key=lambda s: s["weight_kg"])
            proj = project_next_load(
                last_weight=top_prev["weight_kg"],
                last_reps=top_prev["reps"],
                last_rpe=top_prev.get("rpe"),
                target_reps_min=ex.target_reps_min,
                target_reps_max=ex.target_reps_max,
                target_rpe=target_rpe_cap,
                equipment=_exercise_equipment(db, ex),
            )
            entry["projected_weight"] = proj["projected_weight"]
            entry["projection"] = proj
            delta = proj["delta_kg"]
            entry["large_jump"] = bool(
                delta >= 5.0 or (top_prev["weight_kg"] > 0 and (delta / top_prev["weight_kg"]) >= 0.10)
            )
        projected_weight = entry["projected_weight"]
        if projected_weight:
            if is_barbell:
                entry["plates"] = calculate_barbell_plates(projected_weight)
            if ex_idx == 1 or ex.target_reps_min <= 8:
                entry["warmups"] = calculate_warmup_sets(projected_weight)
        targets.append(entry)
    return {"fatigue_info": fatigue_info, "deload": deload_state, "targets": targets}


def _prescription_deload_state(
    fatigue_info: dict[str, Any], assignment: dict[str, Any] | None
) -> dict[str, Any]:
    if not fatigue_info["deload_recommended"]:
        return {
            "state": DELOAD_STATE_NONE,
            "reason": None,
            "volume_multiplier": 1.0,
            "intensity_cap_rpe": None,
        }
    return {
        "state": (
            DELOAD_STATE_SUGGESTED if assignment is not None else DELOAD_STATE_APPLIED
        ),
        "reason": fatigue_info["reason"],
        "volume_multiplier": fatigue_info["volume_multiplier"],
        "intensity_cap_rpe": fatigue_info["intensity_cap_rpe"],
    }


def _to_rir(rpe: Any) -> float | None:
    """The one RIR conversion for this service, delegated to core.effort (#111)."""
    return rir_from_rpe(rpe)


def _baseline_rows(ledger: Any, db: Any) -> list[dict[str, Any]]:
    """One row per exercise with previous performance or weighted records (#122).

    Three ledger-wide queries provide weighted working sets, all working sets
    with reps, and the latest previous-performance session. Exercise library
    rows are fetched in batches; equipment determines which zero-load reps are
    eligible for the record. Weighted record aggregates keep their strict
    definition.
    """
    working_by_exercise: dict[str, list[dict[str, Any]]] = {}
    for row in ledger.working_set_rows():
        working_by_exercise.setdefault(str(row["exercise_id"]), []).append(row)

    performance_by_exercise: dict[str, list[dict[str, Any]]] = {}
    for row in ledger.rep_working_set_rows():
        performance_by_exercise.setdefault(str(row["exercise_id"]), []).append(row)

    sets_by_exercise: dict[str, list[dict[str, Any]]] = {}
    performed_date: dict[str, str] = {}
    for row in ledger.baseline_last_sessions():
        exercise_id = str(row["exercise_id"])
        sets_by_exercise.setdefault(exercise_id, []).append(row)
        performed_date.setdefault(exercise_id, str(row["session_date"]))

    rows: list[dict[str, Any]] = []
    exercise_ids = working_by_exercise.keys() | performance_by_exercise.keys() | sets_by_exercise.keys()
    library_entries = db.get_exercise_library_entries(sorted(exercise_ids))
    for exercise_id in sorted(exercise_ids):
        working = working_by_exercise.get(exercise_id, [])
        performance = performance_by_exercise.get(exercise_id, [])
        aggregates = WorkingSetAggregates.from_sets(working)
        exercise = resolve_exercise_display_row(
            db, exercise_id, library_entries=library_entries
        )
        equipment = exercise.get("equipment") if exercise else None
        best_zero_load_reps = (
            _best_zero_load_reps(performance)
            if is_body_weight_or_band_equipment(equipment)
            else None
        )
        rows.append(
            {
                "exercise_id": exercise_id,
                "sessions_logged": len({str(row["session_id"]) for row in working}),
                "performance_sessions_logged": len({str(row["session_id"]) for row in performance}),
                "best_zero_load_reps": best_zero_load_reps,
                "max_weight_kg": aggregates.max_weight_kg,
                "best_e1rm_kg": aggregates.best_e1rm_kg,
                "last_session": {
                    "performed_date": performed_date[exercise_id],
                    "sets": [
                        {
                            "weight_kg": float(row["weight_kg"]),
                            "reps": int(row["reps"]),
                            "rir": _to_rir(row["rpe"]),
                        }
                        for row in sets_by_exercise.get(exercise_id, [])
                    ],
                },
            }
        )
    return rows


def baselines(db: Any, ledger_id: str, ledger: Any | None = None) -> dict[str, Any]:
    """The player's exercise baselines for the device's frozen Active workout (#122).

    Rows include exercises with previous performance, even when they have only
    zero-load sets. ``max_weight_kg``, ``best_e1rm_kg``, and ``sessions_logged``
    use only strict weighted working sets (ADR 042); ``last_session`` carries
    the latest non-warm-up sets with reps at any load for display and autofill.
    The most-reps fields use all prior non-warm-up working sessions and only
    0 kg sets for body-weight/band equipment. Reads only the caller's own ledger.
    """
    with ledger_scope(db, ledger, ledger_id) as open_ledger:
        return {"baselines": _baseline_rows(open_ledger, db)}


def _progression_group_index(set_groups: list[Any], progression_set_index: int) -> int:
    for group_index, group in enumerate(set_groups):
        if progression_set_index < group.sets:
            return group_index
        progression_set_index -= group.sets
    return len(set_groups) - 1


def _test_set_group_index(
    program: Any, week_order: int, day_order: int, exercise_id: str
) -> int | None:
    if program is None:
        return None
    rationale_days = (program.program_rationale or {}).get("days", [])
    selected_day = next(
        (
            day for day in rationale_days
            if day.get("week_order", 1) == week_order and day.get("day_order") == day_order
        ),
        {},
    )
    exercise_rationale = next(
        (
            exercise.get("rationale") or {}
            for exercise in selected_day.get("exercises", [])
            if str(exercise.get("exercise_id")) == exercise_id
        ),
        {},
    )
    rir_rule = (exercise_rationale.get("prescription") or {}).get("rir") or {}
    has_test_set = (
        rir_rule.get("code") == "rir.test_set_rule"
        and (rir_rule.get("params") or {}).get("test_set_count", 0) > 0
    )
    return 0 if has_test_set else None


def _logged_progression_sets(
    logged_sets: list[dict[str, Any]],
    set_groups: list[Any],
    excluded_group_index: int | None,
) -> list[tuple[dict[str, Any], Any]]:
    progression_sets = []
    progression_set_index = 0
    for logged_set in logged_sets:
        if logged_set.get("is_warmup", False):
            continue
        group_index = _progression_group_index(set_groups, progression_set_index)
        if group_index != excluded_group_index:
            progression_sets.append((logged_set, set_groups[group_index]))
        progression_set_index += 1
    return progression_sets


def _previous_progression_sets(
    previous_sets: list[dict[str, Any]],
    set_groups: list[Any],
    excluded_group_index: int | None,
) -> list[dict[str, Any]]:
    if excluded_group_index is None:
        return previous_sets
    return [
        previous_set
        for set_order, previous_set in enumerate(previous_sets)
        if _progression_group_index(set_groups, set_order) != excluded_group_index
    ]


def _program_position_rationale(
    program: Any, day_order: int, exercise_id: str
) -> dict[str, Any] | None:
    rationale = getattr(program, "program_rationale", None) or {}
    for day in rationale.get("days", []):
        if int(day.get("day_order", 0)) != int(day_order):
            continue
        for entry in day.get("exercises", []):
            if str(entry.get("exercise_id")) == exercise_id:
                return (entry.get("rationale") or {}).get("position")
    return None


def _program_has_pre_exhaust_order(program: Any, day_order: int, exercise_id: str) -> bool:
    if program is None:
        return False
    day = _program_day(program, day_order)
    if day is None:
        return False
    compound_index = _exercise_position(day.exercises, exercise_id)
    if compound_index is None:
        return False
    compound = day.exercises[compound_index]
    return any(
        _is_pre_exhaust_isolation(isolation, compound)
        for isolation in day.exercises[:compound_index]
    )


def _program_day(program: Any, day_order: int) -> Any | None:
    return next(
        (day for day in program.days if int(day.day_order) == int(day_order)), None
    )


def _exercise_position(exercises: list[Any], exercise_id: str) -> int | None:
    return next(
        (index for index, exercise in enumerate(exercises)
         if str(exercise.exercise_id) == exercise_id),
        None,
    )


def _is_pre_exhaust_isolation(isolation: Any, compound: Any) -> bool:
    spec = SLOT_SPECS.get(isolation.slot_key or "")
    return bool(
        spec
        and spec.archetype == "isolation"
        and shares_main_muscle(isolation.slot_key, compound.slot_key)
    )


def _pre_exhaust_position_transition(
    program: Any, ledger: Any, day_order: int, exercise_id: str
) -> dict[str, Any] | None:
    from agent.program_rationale import POSITION_FOLLOWS_PRE_EXHAUST

    current_version = getattr(program, "version", None)
    current_position = _program_position_rationale(program, day_order, exercise_id) or {}
    if current_version is None or current_position.get("code") != POSITION_FOLLOWS_PRE_EXHAUST:
        return None
    previous_version = ledger.get_last_performance_program_version(exercise_id)
    if previous_version == current_version or _previous_version_has_pre_exhaust_order(
        ledger, previous_version, day_order, exercise_id
    ):
        return None

    return _position_transition_details(
        current_position, POSITION_FOLLOWS_PRE_EXHAUST, previous_version, current_version
    )


def _previous_version_has_pre_exhaust_order(
    ledger: Any, version: int | None, day_order: int, exercise_id: str
) -> bool:
    if version is None:
        return False
    previous_program = ledger.get_program_by_version(version)
    return _program_has_pre_exhaust_order(previous_program, day_order, exercise_id)


def _position_transition_details(
    position: dict[str, Any], reason_code: str, previous_version: int | None, current_version: int
) -> dict[str, Any]:
    transition = {
        "reason_code": reason_code,
        "from_program_version": previous_version,
        "to_program_version": current_version,
    }
    reason_params = position.get("params", {})
    transition.update({
        key: reason_params[key]
        for key in ("reason_en", "reason_ar")
        if reason_params.get(key)
    })
    return transition


def _persist_session(
    db: Any,
    ledger_id: str,
    day_plan: Any,
    readiness: int,
    session_notes: str,
    sets_by_exercise: list[dict[str, Any]],
    *,
    session_id: str,
    now_iso: str,
    today_date: str,
    sync: SyncMetadata,
    ledger: Any,
    progression_program: Any | None = None,
    warmup_movements: list[dict[str, Any]] | None = None,
    cardio: list[dict[str, Any]] | None = None,
    cardio_feel: str | None = None,
    active_program_version_at_sync: int | None = None,
    display_language: str = "en",
) -> dict[str, Any]:
    """Writes one session and its derived records; the caller owns the transaction.

    No ledger commit happens here, so the whole commit (session, sets, cardio,
    divergences, PRs, debrief, chat pointer) is atomic.
    ``active_program_version_at_sync`` is the version active when the commit
    landed, which may be newer than the captured ``sync.program_version`` for a
    historical-sync session (ADR 034).
    """
    profile = ledger.get_player_profile() or {}

    started_at, completed_at, duration_seconds = _session_times(sync, now_iso)
    ledger.log_workout_session(
        session_id=session_id,
        session_date=today_date,
        split_name=day_plan.day_name,
        started_at=started_at,
        completed_at=completed_at,
        readiness_score=readiness,
        notes=session_notes,
        client_session_id=sync.client_session_id,
        performed_timezone=sync.performed_timezone,
        program_version=sync.program_version,
        active_program_version_at_sync=active_program_version_at_sync,
        program_week_order=int(getattr(day_plan, "week_order", 1)),
        program_day_order=int(day_plan.day_order),
        captured_at=sync.captured_at,
        uploaded_at=now_iso,
        duration_seconds=duration_seconds,
    )
    # Trained on the day after all: the move to the next day is off (#1320).
    ledger.cancel_moved_workout(ledger_id, today_date)

    total_tonnage_kg = 0.0
    total_working_sets = 0
    exercise_summaries: list[dict[str, Any]] = []
    all_sets_to_batch: list[dict[str, Any]] = []
    performed: list[dict[str, str]] = []
    performed_ids: set[str] = set()
    prescribed_exercises = {
        str(exercise.exercise_id): exercise for exercise in day_plan.exercises
    }
    if progression_program is None:
        progression_program = (
            ledger.get_program_by_version(sync.program_version)
            if sync.program_version is not None
            else ledger.get_active_program()
        )

    for item in sets_by_exercise:
        ex_obj = item["exercise"]
        sets_data = item["sets"]
        prev_perf = item.get("previous_perf") or []
        working_sets = [s for s in sets_data if not s.get("is_warmup", False)]
        exercise_id = str(ex_obj.exercise_id)
        if working_sets and exercise_id not in performed_ids:
            performed_ids.add(exercise_id)
            performed.append({"exercise_id": exercise_id, "exercise_name": ex_obj.exercise_name})

        total_working_sets += len(working_sets)
        ex_volume = sum(s["weight_kg"] * s["reps"] for s in working_sets)
        total_tonnage_kg += ex_volume

        for idx, s in enumerate(sets_data, start=1):
            all_sets_to_batch.append(
                {
                    "id": str(uuid.uuid4()),
                    "session_id": session_id,
                    "exercise_id": str(ex_obj.exercise_id),
                    "set_index": idx,
                    "weight_kg": float(s["weight_kg"]),
                    "reps": int(s["reps"]),
                    "rpe": None if s.get("rpe") is None else float(s["rpe"]),
                    "is_warmup": 1 if s.get("is_warmup") else 0,
                    "logged_at": now_iso,
                }
            )

        if not working_sets:
            continue
        progression_exercise = prescribed_exercises.get(exercise_id, ex_obj)
        set_groups = progression_exercise.set_groups or ex_obj.set_groups or []
        excluded_group_index = _test_set_group_index(
            progression_program,
            getattr(day_plan, "week_order", 1),
            day_plan.day_order,
            exercise_id,
        )
        progression_sets = _logged_progression_sets(
            sets_data, set_groups, excluded_group_index
        )
        previous_progression_sets = _previous_progression_sets(
            prev_perf, set_groups, excluded_group_index
        )
        position_transition = (
            _pre_exhaust_position_transition(
                progression_program, ledger, day_plan.day_order, exercise_id
            )
            if previous_progression_sets
            else None
        )
        top_set, target_group = max(
            progression_sets or [(logged_set, set_groups[0]) for logged_set in working_sets],
            key=lambda entry: entry[0]["weight_kg"],
        )
        target_rpe = 10 - target_group.target_rir
        top_rpe: float | None = top_set.get("rpe")
        curr_e1rm = round(set_e1rm(top_set["weight_kg"], top_set["reps"], top_rpe), 2)

        next_proj = (
            project_next_load(
                last_weight=top_set["weight_kg"],
                last_reps=top_set["reps"],
                last_rpe=top_rpe,
                target_reps_min=target_group.reps_min,
                target_reps_max=target_group.reps_max,
                target_rpe=target_rpe,
                equipment=_exercise_equipment(db, ex_obj),
            )
            if progression_sets
            else {
                "projected_weight": top_set["weight_kg"],
                "delta_kg": 0.0,
                "status": "LOAD_MAINTAINED",
            }
        )

        if not progression_sets:
            e1rm_delta = load_delta = reps_delta = None
            status_badge, action = "CONSOLIDATING", "hold"
        elif previous_progression_sets:
            prev_top = max(previous_progression_sets, key=lambda x: x["weight_kg"])
            prev_e1rm = round(
                set_e1rm(prev_top["weight_kg"], prev_top["reps"], prev_top.get("rpe")), 2
            )
            e1rm_delta: float | None = round(curr_e1rm - prev_e1rm, 2)
            load_delta: float | None = round(top_set["weight_kg"] - prev_top["weight_kg"], 2)
            reps_delta: int | None = top_set["reps"] - prev_top["reps"]

            # Effort-dependent badges (#111) need a rating on the set; an
            # unrated top set never reads as 0 and never reads as a default, so
            # it can only earn the load/rep badges, which ignore effort.
            # The group's target is prescribed; only this set's rating can be missing.
            rated = top_rpe is not None
            if top_set["weight_kg"] > prev_top["weight_kg"]:
                status_badge, action = "LOAD INCREASE", "increase"
            elif top_set["reps"] > prev_top["reps"] and top_set["weight_kg"] >= prev_top["weight_kg"]:
                status_badge, action = "REP OVERLOAD", "increase"
            elif rated and top_set["reps"] >= target_group.reps_max and top_rpe <= target_rpe:
                status_badge, action = "GRADUATED", "increase"
            elif rated and top_rpe >= 10.0 and target_rpe <= 8.5:
                status_badge, action = "OVERSHOOT", "deload"
            else:
                status_badge, action = "CONSOLIDATING", "hold"
        else:
            e1rm_delta = load_delta = reps_delta = None
            status_badge, action = "BASELINE", "hold"

        if not progression_sets:
            target_text = ""
        elif next_proj["status"] == "PROGRESSION_UP":
            target_text = f"Bracket ceiling reached. Advance load to {next_proj['projected_weight']} kg for {target_group.reps_min}–{target_group.reps_max} reps."
        elif next_proj["status"] == "DYNAMIC_UPSCALE":
            target_text = f"Velocity surplus detected. Step load up to {next_proj['projected_weight']} kg (+{next_proj['delta_kg']} kg)."
        elif next_proj["status"] == "RPE_OVERSHOOT_DELOAD":
            target_text = f"Exertion threshold exceeded. Deload to {next_proj['projected_weight']} kg to re-establish reserve."
        elif previous_progression_sets:
            target_text = (
                f"Consolidate at {top_set['weight_kg']} kg. Push for "
                f"{min(top_set['reps'] + 1, target_group.reps_max)} reps @ RIR {min_rir_label(target_rpe)}."
            )
        else:
            target_text = f"Baseline logged at {top_set['weight_kg']} kg. Target {target_group.reps_min}–{target_group.reps_max} reps next session."

        exercise_summaries.append(
            {
                "exercise_id": exercise_id,
                "name": ex_obj.exercise_name,
                "top_load": top_set["weight_kg"],
                "top_reps": top_set["reps"],
                "top_rpe": top_rpe,
                "sets_completed": len(working_sets),
                "volume_load": ex_volume,
                "current_e1rm": curr_e1rm,
                "e1rm_delta": e1rm_delta,
                "load_delta": load_delta,
                "reps_delta": reps_delta,
                "action": action,
                "status_badge": status_badge,
                "projection_status": next_proj["status"],
                "target_text": target_text,
                **({"position_transition": position_transition} if position_transition else {}),
            }
        )

    ledger.log_workout_sets_batch(all_sets_to_batch)
    warmup_movements = warmup_movements or []
    ledger.log_session_warmup_movements(session_id, warmup_movements, now_iso)
    if cardio is not None:
        cardio = _estimate_session_cardio(ledger, cardio, today_date, profile)
    ledger.log_session_cardio(session_id, cardio, now_iso)
    if cardio:
        ledger.log_session_cardio_feel(session_id, cardio_feel, now_iso)

    prescribed_ids = {str(ex.exercise_id) for ex in day_plan.exercises}
    divergences: list[dict[str, str]] = [
        {
            "kind": "skipped",
            "exercise_id": str(ex.exercise_id),
            "exercise_name": ex.exercise_name,
        }
        for ex in day_plan.exercises
        if str(ex.exercise_id) not in performed_ids
    ]
    for entry in performed:
        if entry["exercise_id"] in prescribed_ids:
            continue
        exercise = resolve_exercise_display_row(db, entry["exercise_id"])
        divergences.append(
            {
                "kind": "unplanned",
                "exercise_id": entry["exercise_id"],
                "exercise_name": (exercise or {}).get("name") or entry["exercise_name"],
            }
        )
    seen_divergences: set[tuple[str, str]] = set()
    deduped_divergences: list[dict[str, str]] = []
    for divergence in divergences:
        key = (divergence["kind"], divergence["exercise_id"])
        if key not in seen_divergences:
            seen_divergences.add(key)
            deduped_divergences.append(divergence)
    divergences = deduped_divergences
    ledger.record_session_divergences(session_id, divergences, now_iso)

    pr_events: list[dict[str, Any]] = []
    most_reps_records_by_exercise: dict[str, SessionExerciseRecord] = {}
    for item in sets_by_exercise:
        ex_obj = item["exercise"]
        record = SessionExerciseRecord(
            session_id=session_id,
            exercise_id=str(ex_obj.exercise_id),
            sets=item["sets"],
            exercise_name=ex_obj.exercise_name,
            equipment=(resolve_exercise_display_row(db, ex_obj.exercise_id) or {}).get("equipment"),
            achieved_at=now_iso,
        )
        pr_events.extend(evaluate_session_prs(ledger, record, include_most_reps=False))
        existing = most_reps_records_by_exercise.get(record.exercise_id)
        if existing is None:
            most_reps_records_by_exercise[record.exercise_id] = record
        else:
            most_reps_records_by_exercise[record.exercise_id] = SessionExerciseRecord(
                session_id=record.session_id,
                exercise_id=record.exercise_id,
                sets=[*existing.sets, *record.sets],
                exercise_name=existing.exercise_name or record.exercise_name,
                equipment=existing.equipment or record.equipment,
                achieved_at=record.achieved_at or existing.achieved_at,
            )
    for record in most_reps_records_by_exercise.values():
        pr_events.extend(evaluate_session_most_reps(ledger, record))

    fatigue_post = evaluate_systemic_fatigue(ledger)
    debrief_content = generate_session_debrief(
        split_name=day_plan.day_name,
        readiness=readiness,
        session_notes=session_notes,
        exercise_summaries=exercise_summaries,
        profile=profile,
        total_tonnage=total_tonnage_kg,
        total_sets=total_working_sets,
        fatigue_info=fatigue_post,
        pr_events=pr_events,
        display_language=display_language,
    )
    ledger.save_session_debrief(session_id, debrief_content)
    compact_pointer = format_session_pointer(
        SessionPointerFacts(
            display_language=display_language,
            day_name=day_plan.day_name,
            performed_date=str(today_date),
            total_working_sets=total_working_sets,
            total_tonnage_kg=total_tonnage_kg,
            readiness=readiness,
        )
    )
    ledger.add_chat_message("assistant", compact_pointer)

    body = {
        "session_id": session_id,
        "total_tonnage_kg": total_tonnage_kg,
        "total_working_sets": total_working_sets,
        "exercise_summaries": exercise_summaries,
        "debrief": debrief_content,
        "pointer": compact_pointer,
        "fatigue_post": fatigue_post,
        "new_prs": pr_events,
        "divergences": divergences,
        **({"warmup_movements": warmup_movements} if warmup_movements else {}),
        **({"cardio": cardio} if cardio is not None else {}),
        **({"cardio_calories_kcal": sum(entry["calories_kcal"] for entry in cardio)}
           if cardio is not None else {}),
        # Version visibility (ADR 034): what the draft was logged against vs.
        # the program active when the commit landed. ``is_historical_program``
        # is the explicit flag both the player and assigned coach render.
        "program_version": sync.program_version,
        "active_program_version_at_sync": active_program_version_at_sync,
        "is_historical_program": is_historical_program(
            sync.program_version, active_program_version_at_sync
        ),
    }
    return body


def _commit_outcome_from_row(row: dict[str, Any]) -> CommitOutcome:
    """Turns a stored ``session_commits`` row into the response it recorded."""
    return CommitOutcome(json.loads(row["response_json"]), created=False)


def committed_session(ledger: Any, client_session_id: str | None) -> CommitOutcome | None:
    """The exact stored outcome for a client session id, if one exists (ADR 020/033).

    Callers must use this to replay *before* any mutable catalog, day, or
    program validation: the stored response is the truth for a committed
    client session id, and a catalog or program change must never turn a retry
    into a 400/404/409.
    """
    if not client_session_id:
        return None
    existing = ledger.get_session_commit(client_session_id)
    return _commit_outcome_from_row(existing) if existing is not None else None


def _record_checkpoint_review_for_commit(
    ledger: Any,
    body: dict[str, Any],
    imported_workouts: int,
    now_iso: str,
) -> None:
    checkpoint = body["training_status"]["mayos_workouts"]
    if checkpoint_reviews_service.create_checkpoint_review(
        ledger, checkpoint, imported_workouts, now_iso
    ):
        body["checkpoint"] = {"number": checkpoint, "reached": True}


def session_state(db: Any, ledger_id: str, session_id: Any, body: dict[str, Any], ledger: Any | None = None) -> dict[str, Any]:
    """The stored commit body overlaid with the live session's corrected state (ADR 035).

    The idempotency record is immutable, so the reconciliation read overlays the
    session's current Cardio calories, ``session_date``, ``edited_at``, and ``corrections``
    history (the same key the coach responses use). A body whose session is
    absent from this ledger is returned unchanged.
    """
    with ledger_scope(db, ledger, ledger_id) as ledger:
        session = ledger.get_workout_session(session_id) if isinstance(session_id, str) else None
        if session is None:
            return body
        cardio = ledger.get_session_cardio(session_id)
        return {
            **body,
            "session_date": session["session_date"],
            "edited_at": session["edited_at"],
            "corrections": ledger.list_performed_date_corrections(session["session_id"]),
            **({"cardio": cardio,
                "cardio_calories_kcal": sum(entry["calories_kcal"] or 0 for entry in cardio)}
               if cardio is not None else {}),
        }


def commit_session(
    db: Any,
    ledger_id: str,
    day_plan: Any,
    readiness: int,
    session_notes: str,
    sets_by_exercise: list[dict[str, Any]],
    session_id: str | None = None,
    now_iso: str | None = None,
    today_date: str | None = None,
    account_id: str | None = None,
    sync: SyncMetadata | None = None,
    ledger: Any | None = None,
    warmup_movements: list[dict[str, Any]] | None = None,
    cardio: list[dict[str, Any]] | None = None,
    cardio_feel: str | None = None,
    *,
    active_program: Any = None,
    client: analytics.ClientContext = analytics.UNKNOWN_CLIENT,
) -> CommitOutcome:
    """Persists a logged session and returns totals, per-movement analytics, debrief, and pointer.

    When the caller does not pin ``today_date``, the performed date is the
    player's local today from their schedule timezone (ADR 029/030), not the
    server clock, so attendance matches what the player experienced.

    All ledger writes happen in one transaction; post-commit catalog hooks run
    afterwards and are best-effort (ADR 030/032/033). This is the legacy,
    always-creates path (no idempotency record); ``created`` is always ``True``.
    """
    with ledger_scope(db, ledger, ledger_id) as ledger:
        sync = sync or SyncMetadata()
        session_id = session_id or str(uuid.uuid4())
        now_iso = now_iso or _now().isoformat()
        today_date = today_date or local_today(db, ledger_id, ledger=ledger).isoformat()
        imported_workouts = training_status_service.imported_workout_count(
            db, account_id
        )
        display_language = checkpoint_reviews_service.resolve_display_language(
            db, account_id
        )
        # Read before the ledger write lock; a special rank never ranks up.
        special_rank = special_ranks.get(db, account_id)
        # Warm the cache before BEGIN; resolve again under the write lock.
        ledger.get_active_program_view()
        xp_today = local_today(db, ledger_id, ledger=ledger)
        with ledger.ledger_transaction():
            active_program = ledger.get_active_program_view()
            # Award any history first, so this commit's response reports only
            # its own XP and a rank-up it caused (#795).
            xp_service.ensure_xp_current(
                ledger, imported_workouts, xp_today, now_iso, active_program=active_program
            )
            xp_before = ledger.xp_total()
            body = _persist_session(
                db,
                ledger_id,
                day_plan,
                readiness,
                session_notes,
                sets_by_exercise,
                session_id=session_id,
                now_iso=now_iso,
                today_date=today_date,
                sync=sync,
                ledger=ledger,
                warmup_movements=warmup_movements,
                cardio=cardio,
                cardio_feel=cardio_feel,
                display_language=display_language,
            )
            body["training_status"] = (
                training_status_service.get_training_status(
                    db,
                    ledger_id,
                    account_id=account_id,
                    ledger=ledger,
                    imported_workouts=imported_workouts,
                    active_program=active_program,
                ).as_dict()
            )
            _record_checkpoint_review_for_commit(
                ledger, body, imported_workouts, now_iso
            )
            body["xp"] = xp_service.commit_xp_summary(
                    ledger, session_id, xp_before, special_rank)
            progress_pushes.after_commit(
                ledger, body, now_iso, captured_offline=bool(sync and sync.captured_offline)
            )
            ledger.consume_deload_choice()

        if account_id:
            workout_analytics.capture_workout_completed(
                db,
                ledger,
                workout_analytics.WorkoutCommitAnalyticsInput(
                    account_id=account_id,
                    session_id=session_id,
                    sync=sync,
                    sets_by_exercise=sets_by_exercise,
                    body=body,
                    uploaded_at=now_iso,
                    client=client,
                ),
            )
        _evaluate_volume_review(db, ledger, today_date, account_id, active_program)
        _finish_easier_start(db, ledger, account_id)
        cardio_steps.after_session(db, ledger, account_id, session_id, today_date)

    _run_post_commit_hooks(
        db,
        account_id,
        session_id,
        today_date,
        body["exercise_summaries"],
        body["fatigue_post"],
    )
    return CommitOutcome(body, created=True)


def commit_logged_session(
    db: Any,
    ledger_id: str,
    day_order: int,
    readiness: int,
    session_notes: str,
    sets_by_exercise: list[dict[str, Any]],
    *,
    sync: SyncMetadata,
    week_order: int = 1,
    account_id: str | None = None,
    now_iso: str | None = None,
    ledger: Any | None = None,
    warmup_movements: list[dict[str, Any]] | None = None,
    cardio: list[dict[str, Any]] | None = None,
    cardio_feel: str | None = None,
    client: analytics.ClientContext = analytics.UNKNOWN_CLIENT,
) -> CommitOutcome:
    """Idempotently commits one offline-captured workout (ADR 020/033/034).

    If ``client_session_id`` was already committed, the exact stored response is
    replayed and nothing is written. The active program is re-resolved inside
    the same ledger transaction (after ``BEGIN IMMEDIATE``), so a concurrent
    program change is caught rather than racing an earlier, outside-the-
    transaction check. A draft captured against the active version, or against
    an older version that still exists in the ledger, commits against the exact
    day plan it trained against; the active program is never rewritten. A
    captured version that is newer than the active one or absent from the
    ledger is refused with ``ProgramVersionMismatchError``. Concurrent
    duplicates are serialised by the unique index plus one transaction: the
    loser replays the winner's response. Post-commit hooks run only when this
    call performed the commit, for historical sessions too (ADR 034).
    """
    with ledger_scope(db, ledger, ledger_id) as ledger:
        client_session_id = sync.client_session_id
        replayed = committed_session(ledger, client_session_id)
        if replayed is not None:
            return replayed

        now_iso = now_iso or _now().isoformat()
        session_id = str(uuid.uuid4())
        imported_workouts = training_status_service.imported_workout_count(
            db, account_id
        )
        display_language = checkpoint_reviews_service.resolve_display_language(
            db, account_id
        )
        # Read before the ledger write lock; a special rank never ranks up.
        special_rank = special_ranks.get(db, account_id)
        # Warm outside the write transaction so a cache miss can be stored.
        ledger.get_active_program_view()
        xp_today = local_today(db, ledger_id, ledger=ledger)
        committed_program = None
        try:
            with ledger.ledger_transaction():
                replayed = committed_session(ledger, client_session_id)
                if replayed is not None:
                    return replayed

                # The prefetch warms a miss. Re-read after BEGIN so a publish
                # committed in between is the version recorded for this sync.
                program = ledger.get_active_program_view()
                if program is None:
                    raise DayPlanNotFoundError(day_order)
                xp_service.ensure_xp_current(
                    ledger, imported_workouts, xp_today, now_iso, active_program=program
                )
                xp_before = ledger.xp_total()
                active_version = program.version
                resolved = resolve_sync_program(db, ledger, program, sync.program_version)
                committed_program = resolved
                day_plan = day_plan_from(resolved, day_order, week_order)

                body = _persist_session(
                    db,
                    ledger_id,
                    day_plan,
                    readiness,
                    session_notes,
                    sets_by_exercise,
                    session_id=session_id,
                    now_iso=now_iso,
                    today_date=sync.performed_date,
                    sync=sync,
                    ledger=ledger,
                    progression_program=committed_program,
                    warmup_movements=warmup_movements,
                    cardio=cardio,
                    cardio_feel=cardio_feel,
                    active_program_version_at_sync=active_version,
                    display_language=display_language,
                )
                body["training_status"] = (
                    training_status_service.get_training_status(
                        db,
                        ledger_id,
                        account_id=account_id,
                        ledger=ledger,
                        imported_workouts=imported_workouts,
                        active_program=program,
                    ).as_dict()
                )
                _record_checkpoint_review_for_commit(
                    ledger, body, imported_workouts, now_iso
                )
                body["xp"] = xp_service.commit_xp_summary(
                    ledger, session_id, xp_before, special_rank)
                progress_pushes.after_commit(
                    ledger, body, now_iso, captured_offline=sync.captured_offline
                )
                ledger.record_session_commit(client_session_id, session_id, json.dumps(body), now_iso)
                ledger.consume_deload_choice()
                outcome = CommitOutcome(body, created=True)
        except sqlite3.IntegrityError:
            # A concurrent duplicate won the unique index; replay its response.
            existing = ledger.get_session_commit(client_session_id)
            if existing is None:
                raise
            return _commit_outcome_from_row(existing)

        if account_id and outcome.created:
            workout_analytics.capture_workout_completed(
                db,
                ledger,
                workout_analytics.WorkoutCommitAnalyticsInput(
                    account_id=account_id,
                    session_id=session_id,
                    sync=sync,
                    sets_by_exercise=sets_by_exercise,
                    body=outcome.body,
                    uploaded_at=now_iso,
                    client=client,
                    program=committed_program,
                ),
            )
        if outcome.created:
            _evaluate_volume_review(db, ledger, sync.performed_date, account_id, program)
            _finish_easier_start(db, ledger, account_id)
            cardio_steps.after_session(db, ledger, account_id, session_id, sync.performed_date)

    _run_post_commit_hooks(
        db,
        account_id,
        session_id,
        sync.performed_date,
        outcome.body["exercise_summaries"],
        outcome.body["fatigue_post"],
    )
    return outcome


def _finish_easier_start(db: Any, ledger: Any, account_id: str | None) -> None:
    """After a long break: 4 weeks on, offers the Program for the Player's own level (#1289)."""
    from service.level import finish_easier_start

    finish_easier_start(db, ledger, account_id)


def _evaluate_volume_review(
    db: Any, ledger: Any, performed_date: str, account_id: str | None, program: Any = None
) -> None:
    """Best-effort, idempotent post-commit volume review trigger (#234)."""
    try:
        from service.volume_review import evaluate_review

        program = program if program is not None else ledger.get_active_program_view()
        profile = ledger.get_player_profile() or {}
        if program is not None:
            review_date = date.fromisoformat(performed_date[:10])
            review = evaluate_review(ledger, program, profile, review_date)
            from service import volume_review_alerts

            assignment = (
                db.get_active_assignment_for_player(account_id) if account_id else None
            )
            if programs.coach_controls_program(assignment, program):
                volume_review_alerts.evaluate_review(db, assignment, review)
    except Exception:
        logger.exception("Volume review evaluation failed after workout commit")


def _cardio_weight_at(
    ledger: Any, performed_date: str,
    profile: dict[str, Any],
) -> tuple[float | None, bool]:
    weight_rows = ledger.list_weight_history("0001-01-01", performed_date)
    if weight_rows:
        return float(weight_rows[-1]["weight_kg"]), False
    later_weights = ledger.list_weight_history(performed_date, "9999-12-31")
    if later_weights:
        return float(later_weights[0]["weight_kg"]), True
    weight = profile.get("weight_kg")
    return None if weight is None else float(weight), False


def _estimate_session_cardio(
    ledger: Any, cardio: list[dict[str, Any]], performed_date: str,
    profile: dict[str, Any],
) -> list[dict[str, Any]]:
    weight, weight_estimate = _cardio_weight_at(ledger, performed_date, profile)
    estimated = []
    for entry in cardio:
        estimate = estimate_cardio_calories(entry, weight)
        estimated.append({
            **entry,
            "calories_kcal": estimate["kcal"],
            "calories_are_estimate": estimate["estimate"] or weight_estimate,
        })
    return estimated


def correct_performed_date(
    db: Any,
    ledger_id: str,
    session_id: str,
    performed_date: Any,
    *,
    account_id: str,
    now_iso: str | None = None,
    ledger: Any | None = None,
    client: analytics.ClientContext = analytics.UNKNOWN_CLIENT,
) -> dict[str, Any] | None:
    """Corrects one committed session's performed date (ADR 020/035).

    Returns the correction result, or ``None`` when the session is not in this
    player's ledger (the router maps that to 404). The session read and every
    validation run inside the same ``BEGIN IMMEDIATE`` ledger transaction that
    performs the write (mirroring ADR 034's resolve-inside-the-transaction
    rationale), so the date cannot be corrected against a session that changed
    under a concurrent commit. Correcting to the session's current date is an
    idempotent no-op checked before the recency/window validation, so an old
    session corrected to its own date returns unchanged. Otherwise the session's
    ``session_date`` is rewritten and ``edited_at`` is stamped, with an immutable
    correction row appended and Cardio calories recomputed at the corrected
    date's bodyweight; ``uploaded_at`` and ``captured_at`` stay untouched.
    The stored idempotent commit response is never rewritten — the by-client-id
    read reflects the live session — and only the missed-day attendance hook
    re-runs, after the transaction exits, so a correction can resolve or open a
    missed-day alert. Progression alerts and PRs are intentionally not recomputed.
    """
    with ledger_scope(db, ledger, ledger_id) as ledger:
        now_iso = now_iso or _now().isoformat()

        with ledger.ledger_transaction():
            session = ledger.get_workout_session(session_id)
            if session is None:
                return None

            try:
                performed = parse_iso_date(performed_date, "performed_date")
            except ValueError as exc:
                raise SessionSyncValidationError(str(exc)) from None
            previous_date = session["session_date"]
            if performed.isoformat() == previous_date:
                return {
                    "session_id": session_id,
                    "session_date": previous_date,
                    "previous_date": previous_date,
                    "edited_at": session.get("edited_at"),
                    "changed": False,
                    "corrections": ledger.list_performed_date_corrections(session_id),
                }

            capture_instant = (
                session.get("captured_at") or session.get("uploaded_at") or session.get("started_at")
            )
            performed, previous, _timezone = validate_performed_date_correction(
                performed_date,
                session_date=previous_date,
                performed_timezone=session.get("performed_timezone"),
                schedule_timezone=latest_schedule_timezone(db, ledger_id, ledger=ledger),
                capture_instant=capture_instant,
            )

            corrected_date = performed.isoformat()
            ledger.update_session_performed_date(session_id, corrected_date, now_iso)
            ledger.cancel_moved_workout(ledger_id, corrected_date)
            cardio = ledger.get_session_cardio(session_id)
            if cardio:
                estimated = _estimate_session_cardio(
                    ledger, cardio, corrected_date, ledger.get_player_profile() or {}
                )
                ledger.update_session_cardio_calories(session_id, estimated)
            ledger.record_performed_date_correction(
                session_id, previous.isoformat(), corrected_date, now_iso
            )
            corrections = ledger.list_performed_date_corrections(session_id)

    _evaluate_missed_days(db, account_id)
    analytics.capture(
        analytics.AnalyticsEvent(
            account_id=account_id,
            event="performed_date_corrected",
            domain_key=f"{session_id}:{corrected_date}:{now_iso}",
            role="player",
        ),
        client,
    )
    return {
        "session_id": session_id,
        "session_date": corrected_date,
        "previous_date": previous.isoformat(),
        "edited_at": now_iso,
        "changed": True,
        "corrections": corrections,
    }
