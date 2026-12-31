"""Program generation, retrieval, and editing."""

from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel

from agent.program_blueprints import is_fat_loss_goal
from agent.program_generator import PROGRAM_DESIGN_VERSION, generate_program_pipeline
from agent.program_weeks import (
    final_week_is_complete,
    flatten_program_days,
    normalize_program_weeks,
)
from core.training_style import GYM, hybrid_enabled, program_matches_profile
from service._base import ledger_scope
from service import analytics, cardio_steps
from service.exercise_alternatives import ExerciseAlternatives
from service.focus_extras import label_focus_extras
from service.program_analytics import ProgramAnalyticsActor, capture_program_exercise_swapped, capture_program_generated
from service.stretches import add_stretches

COACH_CONTROLLED_ERROR = "Your assigned coach controls your program. Ask your coach for changes."
COACH_CONTROLLED_REQUEST_ERROR = (
    "Your assigned coach controls your program. "
    "You can review and send a request to your coach."
)
_PROGRAM_NOT_LOADED = object()
#: Covers one Saturday-to-Friday week in every timezone.
TRAINED_DAYS_LOOKBACK = 8
TRAINING_STYLE_CHANGED = "training_style_changed"
#: Profile edits that offer a rebuild even when the Program has the current design.
PROFILE_OFFER_REASONS = (
    "focus_muscles_changed", "training_experience_changed", "easier_start_finished",
    TRAINING_STYLE_CHANGED,
)


class ProgramRepeatError(Exception):
    """The player cannot restart this program block from Week 1."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


def player_controls_program(
    db: Any, ledger: Any, player_account_id: str | None, active_program: Any = _PROGRAM_NOT_LOADED
) -> bool:
    """True unless the active assignment's coach published the active program.

    Matches the CONTEXT.md glossary: program authority stays with the player
    until an assigned coach publishes, returns on unassignment, and a fresh
    assignment before any publication leaves self-service intact. Registry state
    comes from the app store; the active program from the explicit ledger handle.
    """
    if not player_account_id:
        return True
    assignment = db.get_active_assignment_for_player(player_account_id)
    if assignment is None:
        return True
    if active_program is _PROGRAM_NOT_LOADED:
        active_program = ledger.get_active_program_view()
    return not coach_controls_program(assignment, active_program)


def coach_controls_program(assignment: dict[str, Any] | None, program: Any) -> bool:
    """True when the assignment's coach published this program during the assignment."""
    if assignment is None or program is None:
        return False
    if program.published_by_coach_account_id != assignment["coach_account_id"]:
        return False
    return program.created_at is not None and program.created_at >= assignment["started_at"]


def label_suggested_substitutes(exercise: dict[str, Any], db: Any) -> None:
    """Add the muscle, equipment and picture the Alternatives tab shows (#803)."""
    for substitute in exercise.get("suggested_substitutes") or []:
        entry = db.get_exercise_library_entry(str(substitute.get("exercise_id", "")))
        if entry is None:
            continue
        substitute["primary_muscle"] = entry.get("primary_muscle") or entry.get("target_muscle")
        substitute["equipment"] = entry.get("equipment")
        substitute["image_path"] = entry.get("image_path")


def _fill_alternatives(day: dict[str, Any], alternatives: ExerciseAlternatives) -> None:
    exercises = day.get("exercises", [])
    day_ids = [str(exercise.get("exercise_id", "")) for exercise in exercises]
    for exercise in exercises:
        exercise["suggested_substitutes"] = alternatives.top_up(
            str(exercise.get("exercise_id", "")),
            exercise.get("suggested_substitutes") or [],
            day_ids,
        )


def with_library_equipment(program: Any, db: Any, ledger: Any = None) -> dict[str, Any]:
    """Return a program payload whose exercises carry library equipment.

    Older saved programs predate the equipment field. Resolve it when serving
    the program so an Active workout created from a cached program has the same
    equipment facts as a newly generated one. With the Player's ledger, exercises
    short of saved suggestions also get alternatives from the library (#1093).
    """
    alternatives = ExerciseAlternatives(db, ledger) if ledger is not None else None
    payload = program.model_dump() if isinstance(program, BaseModel) else dict(program)
    weeks = normalize_program_weeks(payload)
    for week in weeks:
        for day in week["days"]:
            if alternatives is not None:
                _fill_alternatives(day, alternatives)
            program_movements = [
                *day.get("exercises", []),
                *day.get("warmup_exercises", []),
            ]
            for exercise in program_movements:
                entry = db.get_exercise_library_entry(
                    str(exercise.get("exercise_id", ""))
                )
                if entry is not None:
                    exercise["equipment"] = entry.get("equipment")
                # Keep legacy notes intact: only the logger hides copied technique.
                notes = exercise.get("notes") or ""
                technique = (entry or {}).get("instructions") or ""
                exercise["notes_are_technique"] = bool(
                    technique.strip() and notes.strip() == technique.strip()
                )
                label_suggested_substitutes(exercise, db)
    label_focus_extras(weeks, payload.get("program_rationale"))
    if ledger is not None:
        add_stretches(payload, weeks, db, ledger)
    payload["weeks"] = weeks
    payload["days"] = flatten_program_days(weeks)
    source_template_id = payload.get("source_template_id")
    payload["source_template_name"] = (
        db.get_program_template_name_for_provenance(source_template_id)
        if source_template_id
        else None
    )
    return payload


def trained_program_days(
    ledger: Any, program: Any, completed_days: set[tuple[int, int]]
) -> list[dict[str, Any]]:
    """The program days the Player trained, so the Program tab can mark them Done (#1360).

    A multi-week program lists every day committed against this version. A
    one-week program repeats, so it lists recent workouts with their dates and
    the app keeps those of its current week. A day edit makes a new version, so
    those are matched by day order and name instead of version.
    """
    weeks = normalize_program_weeks(program)
    if len(weeks) != 1:
        return [
            {"week_order": week_order, "day_order": day_order, "performed_date": None}
            for week_order, day_order in sorted(completed_days)
        ]
    names = {int(day["day_order"]): str(day["day_name"]) for day in weeks[0]["days"]}
    since = (datetime.now(UTC).date() - timedelta(days=TRAINED_DAYS_LOOKBACK)).isoformat()
    return [
        {
            "week_order": weeks[0]["week_order"],
            "day_order": day_order,
            "performed_date": performed_date,
        }
        for day_order, day_name, performed_date in ledger.program_day_sessions_since(since)
        if names.get(day_order) == day_name
    ]


def program_position_fields(
    ledger: Any, program: Any, *, player_controls: bool
) -> dict[str, Any]:
    """The Player's place in a program: week, next day, trained days and walk step.

    `program` is the stored Program, or the payload of the edit or swap just made.
    """
    version = getattr(program, "version", None)
    if version is None and isinstance(program, dict):
        version = program.get("version")
    completed_days = ledger.completed_program_days(int(version)) if version is not None else set()
    position = ledger.get_program_position(program)
    final_week_completed = final_week_is_complete(program, completed_days)
    stored = ledger.get_active_program() if isinstance(program, dict) else program
    return {
        "current_week": position.current_week,
        "week_count": position.week_count,
        "next_day_order": position.next_day_order,
        "final_week_completed": final_week_completed,
        "trained_days": trained_program_days(ledger, program, completed_days),
        # The walk can't change until the Player decides what follows a finished block.
        "cardio_step": None if final_week_completed else cardio_steps.state(
            ledger, stored, player_controls=player_controls
        ),
    }


def active_program_response(
    db: Any, ledger: Any, player_account_id: str, program: Any
) -> dict[str, Any]:
    """Build the Player API payload with authority, cursor, and block state."""
    payload = with_library_equipment(program, db, ledger)
    player_controls = player_controls_program(db, ledger, player_account_id, program)
    payload["offer_design_regeneration"] = should_offer_design_regeneration(
        db, ledger, player_account_id, program
    )
    reason = _offer_reason(ledger, program)
    if reason == TRAINING_STYLE_CHANGED:
        # The app names the new style in the offer (#1339).
        reason = f"training_style_{(ledger.get_player_profile() or {}).get('training_style') or GYM}"
    payload["regeneration_offer_reason"] = (
        reason
        or ("design_version" if program.design_version != PROGRAM_DESIGN_VERSION else None)
    )
    return {
        **payload,
        "player_controls_program": player_controls,
        **program_position_fields(ledger, program, player_controls=player_controls),
    }


def should_offer_design_regeneration(
    db: Any, ledger: Any, player_account_id: str, program: Any
) -> bool:
    return (
        player_controls_program(db, ledger, player_account_id, program)
        and program.published_by_coach_account_id is None
        and program.source_template_id is None
        and (
            ledger.program_design_offer_decision() is None
            or ledger.program_design_offer_version() != PROGRAM_DESIGN_VERSION
        )
        and (
            program.design_version != PROGRAM_DESIGN_VERSION
            or (
                _offer_reason(ledger, program) in PROFILE_OFFER_REASONS
                and ledger.program_design_offer_decision() is None
            )
        )
    )


def program_fits_training_style(ledger: Any, program: Any) -> bool:
    """Whether the Program already has the Training style and cardio days in the profile."""
    profile = ledger.get_player_profile() or {}
    return program_matches_profile(
        program, profile,
        fat_loss=is_fat_loss_goal(profile.get("current_goal"), profile.get("long_term_goal")),
    )


def _offer_reason(ledger: Any, program: Any) -> str | None:
    """The saved offer reason; a Training style offer ends once the Program fits (#1339)."""
    reason = ledger.program_design_offer_reason()
    if reason == TRAINING_STYLE_CHANGED and (
        not hybrid_enabled() or program_fits_training_style(ledger, program)
    ):
        return None
    return reason


def offer_program_rebuild(db: Any, ledger: Any, player_account_id: str | None, reason: str) -> bool:
    """Offers one rebuild of a Program the Player controls; never rebuilds by itself.

    A Program from a Coach or from a template gets no offer. The single offer row
    keeps the latest reason.
    """
    if not player_account_id or not player_controls_program(db, ledger, player_account_id):
        return False
    active = ledger.get_active_program()
    if (
        active is None
        or active.published_by_coach_account_id is not None
        or active.source_template_id is not None
    ):
        return False
    ledger.record_program_regeneration_offer(reason)
    return True


def dismiss_design_regeneration_offer(db: Any, ledger: Any, player_account_id: str) -> bool:
    active = ledger.get_active_program()
    if active is None or not should_offer_design_regeneration(db, ledger, player_account_id, active):
        return False
    ledger.record_program_design_offer_decision(
        "dismissed",
        PROGRAM_DESIGN_VERSION,
        ledger.program_design_offer_reason() or "design_version",
    )
    return True


def accept_design_regeneration_offer(
    db: Any,
    ledger: Any,
    actor: ProgramAnalyticsActor,
    client: analytics.ClientContext,
    background_tasks: Any,
    weak_points: list[dict[str, str]] | None = None,
) -> Any:
    if not player_controls_program(db, ledger, actor.account_id):
        raise PermissionError(COACH_CONTROLLED_ERROR)
    active = ledger.get_active_program()
    if active is None or not should_offer_design_regeneration(db, ledger, actor.account_id, active):
        raise ValueError("This program no longer has a regeneration offer.")
    if not ledger.try_claim_program_design_offer(PROGRAM_DESIGN_VERSION):
        raise ValueError("This program no longer has a regeneration offer.")
    try:
        if weak_points is not None:
            profile = ledger.get_player_profile() or {}
            if any(point.get("source") == "default" for point in weak_points) and profile.get("gender") != "female":
                raise ValueError("The default glutes Weak point is only available for female profiles.")
            profile["weak_points"] = weak_points
            ledger.upsert_player_profile(profile)
        return generate_program_version(
            db,
            ledger,
            actor,
            "player_request",
            purpose="program_generate",
            client=client,
            background_tasks=background_tasks,
        )
    except Exception:
        ledger.release_program_design_offer_claim()
        raise


def repeat_program_from_week_one(
    db: Any,
    ledger: Any,
    player_account_id: str,
    expected_active_version: int,
) -> Any:
    """Create a fresh version of the same program starting at Week 1, Day 1."""
    with ledger.ledger_transaction():
        active = _repeatable_program(
            db, ledger, player_account_id, expected_active_version
        )
        ledger.save_training_program(
            program_copy_for_new_version(active),
            published_by_coach_account_id=None,
            continues_block=True,
        )
        return ledger.get_active_program()


def _repeatable_program(
    db: Any, ledger: Any, player_account_id: str, expected_version: int
) -> Any:
    if not player_controls_program(db, ledger, player_account_id):
        raise ProgramRepeatError("coach_controlled", COACH_CONTROLLED_ERROR)
    active = ledger.get_active_program()
    if active is None:
        raise ProgramRepeatError("no_active_program", "There is no active program to repeat.")
    if active.version != expected_version or active.version is None:
        raise ProgramRepeatError("program_changed", "The active program changed. Refresh and try again.")
    completed_days = ledger.completed_program_days(int(active.version))
    if not final_week_is_complete(active, completed_days):
        raise ProgramRepeatError(
            "final_week_incomplete", "The final Program week is not complete."
        )
    return active


def program_copy_for_new_version(active: Any) -> dict[str, Any]:
    program_copy = active.model_dump()
    for field in ("id", "version", "created_at", "published_by_coach_account_id"):
        program_copy.pop(field, None)
    weeks = normalize_program_weeks(program_copy)
    for week in weeks:
        week.pop("id", None)
        for day in week["days"]:
            day.pop("id", None)
            for movement in [*day.get("exercises", []), *day.get("warmup_exercises", [])]:
                movement.pop("id", None)
    program_copy["weeks"] = weeks
    program_copy["days"] = flatten_program_days(weeks)
    return program_copy


def ensure_active_program(
    db: Any,
    ledger_id: str,
    player_account_id: str | None = None,
    ledger: Any | None = None,
    *,
    actor_role: str = "player",
    trigger: str = "synthesized",
    emit_analytics: bool = True,
    client: analytics.ClientContext = analytics.UNKNOWN_CLIENT,
    initial_program: Any = _PROGRAM_NOT_LOADED,
) -> Any:
    """Returns the saved routine, synthesizing one when the profile exists but none is saved.

    Synthesis is a player write path, so it obeys the single authority decision:
    while an assigned coach owns the active program, nothing is synthesized and
    ``None`` is returned with the saved program left untouched.
    """
    with ledger_scope(db, ledger, ledger_id) as ledger:
        saved = (
            ledger.get_active_program()
            if initial_program is _PROGRAM_NOT_LOADED
            else initial_program
        )
        if saved is not None:
            return saved
        if not player_controls_program(db, ledger, player_account_id, saved):
            return None
        profile = ledger.get_player_profile()
        if not profile:
            return None
        program, _ = generate_program_pipeline(
            rep_preference_override=profile.get("rep_preference", "balanced"), ledger=ledger
        )
        if program is None:
            return None
        persisted = ledger.get_active_program()
        if persisted is None:
            raise RuntimeError("Generated program is missing from the player ledger after save.")
        if emit_analytics and player_account_id:
            capture_program_generated(
                ProgramAnalyticsActor(player_account_id, actor_role), trigger, persisted, client=client
            )
        return persisted


def generate_program_version(
    db: Any,
    ledger: Any,
    actor: ProgramAnalyticsActor,
    trigger: str,
    *,
    user_split_override: str | None = None,
    rep_preference_override: str | None = None,
    frequency_override: int | None = None,
    purpose: str = "program_generate",
    client: analytics.ClientContext = analytics.UNKNOWN_CLIENT,
    background_tasks: Any = None,
) -> Any:
    """Generates a new persisted version and reports it after the save commits."""
    from svc.llm import InferenceScope, inference_turn, run_inference_sync

    inference_scope = InferenceScope(
        account_id=actor.account_id,
        role=actor.role,
        purpose=purpose,
        store=db,
        client=client,
    )
    with inference_turn(inference_scope, background_tasks=background_tasks):
        program, _ = run_inference_sync(
            generate_program_pipeline,
            user_split_override=user_split_override,
            rep_preference_override=rep_preference_override,
            frequency_override=frequency_override,
            ledger=ledger,
            scope=inference_scope,
        )
        persisted = ledger.get_active_program()
        if persisted is None:
            raise RuntimeError("Generated program is missing from the player ledger after save.")
        capture_program_generated(actor, trigger, persisted, client=client)
        return persisted


def record_program_change(
    actor: ProgramAnalyticsActor,
    change: str,
    program: Any,
    *,
    client: analytics.ClientContext = analytics.UNKNOWN_CLIENT,
) -> None:
    """Reports one successful assistant program mutation from its committed version."""
    if change == "regenerated":
        capture_program_generated(actor, "player_request", program, client=client)
    elif change == "swapped":
        capture_program_exercise_swapped(actor, program, client=client)
