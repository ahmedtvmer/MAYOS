"""Stable structured messages for API errors, coach alerts, and intake copy."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Callable

_REGRESSION_BADGES = {
    "BASELINE",
    "CONSOLIDATING",
    "GRADUATED",
    "LOAD INCREASE",
    "OVERSHOOT",
    "REP OVERLOAD",
    "regression",
}
_DELOAD_REASONS = {
    "rolling_readiness_crash",
    "acute_readiness_floor",
    "high_exertion_density",
}
_PROFILE_FIELDS = ("injuries_or_limitations", "equipment_access")
ASSIGNMENT_NOTICE_MESSAGE_PARAM_ALLOWLISTS = {
    "assignment_notice.assignment_redeemed.v1": frozenset({"player_name"}),
    "assignment_notice.training_pause_scheduled.v1": frozenset(
        {"player_name", "start_date", "end_date"}
    ),
    "assignment_notice.missed_expected_days.v1": frozenset(
        {"player_name", "count", "start_date", "end_date"}
    ),
    "assignment_notice.follow_up_due.v1": frozenset({"player_name", "due_on"}),
    "assignment_notice.stall.v1": frozenset({"player_name"}),
    "assignment_notice.deload_recommended.v1": frozenset({"player_name"}),
    "assignment_notice.performance_regression.v1": frozenset(
        {"player_name", "exercise_name"}
    ),
    "assignment_notice.profile_change.v1": frozenset({"player_name"}),
    "assignment_notice.program_published.v1": frozenset({"version"}),
    "assignment_notice.program_request_received.v1": frozenset({"player_name"}),
    "assignment_notice.program_request_applied.v1": frozenset(
        {"version", "in_published_program"}
    ),
    "assignment_notice.program_request_declined.v1": frozenset({"reason"}),
}
COACH_ALERT_MESSAGE_PARAM_ALLOWLISTS = {
    "coach_alert.missed_expected_days.v1": frozenset(
        {"count", "start_date", "end_date"}
    ),
    "coach_alert.follow_up_due.v1": frozenset({"due_on"}),
    "coach_alert.stall.v1": frozenset({"count", "window_start_date"}),
    "coach_alert.deload_recommended.v1": frozenset(
        {"reason_code", "recent_readiness_avg", "choice"}
    ),
    "coach_alert.performance_regression.v1": frozenset(
        {"exercise_name", "e1rm_delta", "status_badge"}
    ),
    "coach_alert.profile_change.v1": frozenset({"changed_fields"}),
    "coach_alert.weight_off_target_trend.v1": frozenset(
        {"distance_change_kg", "target_weight_kg", "window_days", "threshold_kg"}
    ),
    "coach_alert.program_final_week_started.v1": frozenset(),
    "coach_alert.program_final_week_completed.v1": frozenset(),
    "coach_alert.volume_review.v1": frozenset(),
    "coach_alert.nutrition_off_streak.v1": frozenset(),
    "coach_alert.nutrition_unlogged.v1": frozenset(),
}
_AI_ALLOWANCE_REQUEST_MESSAGE_PARAMS = frozenset({"remaining_requests", "reset_at"})
ERROR_MESSAGE_PARAM_ALLOWLISTS = {
    "app.update_required.v1": frozenset({"min_build"}),
    "http.bad_request.v1": frozenset(),
    "http.unauthorized.v1": frozenset(),
    "http.forbidden.v1": frozenset(),
    "http.not_found.v1": frozenset(),
    "http.conflict.v1": frozenset(),
    "http.validation_failed.v1": frozenset(),
    "http.input_too_long.v1": frozenset({"limit"}),
    "http.rate_limited.v1": frozenset(),
    "http.server_error.v1": frozenset(),
    "http.request_failed.v1": frozenset(),
    "ai_limit.request_rate.v1": frozenset(),
    "ai_limit.daily_usage.v1": frozenset(),
    "ai_allowance.resource_cutoff.v1": _AI_ALLOWANCE_REQUEST_MESSAGE_PARAMS,
    "ai_allowance.requests_exhausted.v1": _AI_ALLOWANCE_REQUEST_MESSAGE_PARAMS,
    "ai_allowance.request_in_progress.v1": _AI_ALLOWANCE_REQUEST_MESSAGE_PARAMS,
    "ai_allowance.answer_truncated.v1": frozenset(),
    "chat.failed.v1": frozenset(),
    "google.account_already_linked.v1": frozenset(),
    "google.invalid_token.v1": frozenset(),
    "apple.invalid_token.v1": frozenset(),
    "google.linked_elsewhere.v1": frozenset(),
    "google.different_account.v1": frozenset(),
    "google.unlink_password_required.v1": frozenset(),
    "workout.program_version_mismatch.v1": frozenset(),
    "program.movement_restricted.v1": frozenset(),
    "auth.invalid_credentials.v1": frozenset(),
    "auth.username_taken.v1": frozenset(),
    "auth.privacy_policy_required.v1": frozenset(),
    "auth.invalid_or_expired_token.v1": frozenset(),
    "auth.invalid_signup_ticket.v1": frozenset(),
    "auth.signup_ticket_missing.v1": frozenset(),
    "recovery.invalid_or_expired_code.v1": frozenset(),
    "recovery.code_send_limit.v1": frozenset(),
    "recovery.invalid_or_expired_token.v1": frozenset(),
    "coach_invite.invalid_code.v1": frozenset(),
    "assignment.none_active.v1": frozenset(),
    "assignment.invite_invalid.v1": frozenset(),
    "assignment.self_assignment.v1": frozenset(),
    "assignment.already_assigned.v1": frozenset(),
    "assignment.consent_required.v1": frozenset(),
    "assignment.roster_full.v1": frozenset(),
    "assignment.request_invalid.v1": frozenset(),
    "assignment.coach_roster_full.v1": frozenset(),
    "assignment.coach_capability_required.v1": frozenset(),
    "assignment.coach_profile_required.v1": frozenset(),
    "assignment.invite_lifetime_invalid.v1": frozenset(),
    "assignment.not_participant.v1": frozenset(),
    "assignment.already_ended.v1": frozenset(),
    "assignment.program_draft_exists.v1": frozenset(),
    "assignment.split_override_unrecognized.v1": frozenset({"accepted_values"}),
    "assignment.program_draft_changed.v1": frozenset(),
    "assignment.program_draft_invalid.v1": frozenset(),
    "assignment.check_in_invalid.v1": frozenset(),
    "assignment.not_found.v1": frozenset(),
    "assignment.program_draft_not_found.v1": frozenset(),
    "program_import.file_too_large.v1": frozenset(),
    "program_import.file_type.v1": frozenset(),
    "program_import.file_invalid.v1": frozenset(),
    "program_import.too_many_tabs.v1": frozenset(),
    "program_import.sheet_empty.v1": frozenset(),
    "program_import.tab_invalid.v1": frozenset(),
    "program_import.too_many_rows.v1": frozenset(),
    "program_import.too_many_columns.v1": frozenset(),
    "program_import.template_columns.v1": frozenset(),
    "program_import.group_invalid.v1": frozenset({"row", "column"}),
    "program_import.freeform_disabled.v1": frozenset(),
    "program_import.text_disabled.v1": frozenset(),
    "program_import.input_required.v1": frozenset(),
    "program_import.text_encoding.v1": frozenset(),
    "program_import.text_empty.v1": frozenset(),
    "program_import.text_too_large.v1": frozenset(),
    "program_import.interpretation_failed.v1": frozenset(),
    "program_import.model_busy.v1": frozenset(),
    "program_import.too_many_cells.v1": frozenset({"max_cells"}),
    "program_import.week_invalid.v1": frozenset(),
    "program_import.unsupported_preserved_as_note.v1": frozenset(),
    "program_import.suggestions_unavailable.v1": frozenset(),
    "program_import.no_rows.v1": frozenset(),
    "program_import.exercise_invalid.v1": frozenset(),
    "program_import.too_many_exercises.v1": frozenset(),
    "program_import.invalid_day.v1": frozenset(),
    "program_import.invalid_order.v1": frozenset(),
    "program_import.invalid_sets.v1": frozenset(),
    "program_import.invalid_reps.v1": frozenset(),
    "program_import.reps_required.v1": frozenset(),
    "program_import.reps_as_date.v1": frozenset(),
    "program_import.reps_approximated.v1": frozenset(),
    "program_import.invalid_effort.v1": frozenset(),
    "program_import.rpe_converted.v1": frozenset(),
    "program_import.effort_approximated.v1": frozenset(),
    "program_import.conflicting_effort.v1": frozenset(),
    "program_import.invalid_rest.v1": frozenset(),
    "program_import.exercise_required.v1": frozenset(),
    "program_import.exercise_name_too_long.v1": frozenset(),
    "program_import.day_name_too_long.v1": frozenset(),
    "program_import.tempo_too_long.v1": frozenset(),
    "program_import.notes_too_long.v1": frozenset(),
    "program_import.conflicting_day_name.v1": frozenset(),
    "program_import.load_preserved_as_note.v1": frozenset(),
    "program_import.exercise_unresolved.v1": frozenset(),
    "program_import.exercise_ambiguous.v1": frozenset(),
    "assignment.notice_not_found.v1": frozenset(),
    "program.no_active.v1": frozenset(),
    "program.template_not_found.v1": frozenset(),
    "program.template_invalid.v1": frozenset(),
    "program.source_changed.v1": frozenset(),
    "program.coach_controls.v1": frozenset(),
    "program.substitution.day_not_found.v1": frozenset(),
    "program.substitution.source_not_on_day.v1": frozenset(),
    "program.substitution.replacement_is_source.v1": frozenset(),
    "program.substitution.replacement_not_found.v1": frozenset(),
    "program.substitution.replacement_already_on_day.v1": frozenset(),
    "program.substitution.restore_version_not_found.v1": frozenset(),
    "program.substitution.changed.v1": frozenset(),
    "program.edit.day_not_found.v1": frozenset(),
    "program.edit.exercise_not_on_day.v1": frozenset(),
    "program.edit.duplicate_exercise.v1": frozenset(),
    "program.edit.empty_day.v1": frozenset(),
    "program.edit.invalid_set_count.v1": frozenset(),
    "program.edit.exercise_not_available.v1": frozenset(),
    "program.edit.day_limit.v1": frozenset(),
    "program.edit.changed.v1": frozenset(),
    "program_request.invalid_kind.v1": frozenset(),
    "program_request.reason_required.v1": frozenset(),
    "program_request.reason_too_long.v1": frozenset({"limit"}),
    "program_request.direct_change.v1": frozenset(),
    "program_request.no_active_program.v1": frozenset(),
    "program_request.target_incomplete.v1": frozenset(),
    "program_request.same_replacement.v1": frozenset(),
    "program_request.day_not_in_program.v1": frozenset(),
    "program_request.exercise_not_in_day.v1": frozenset(),
    "program_request.replacement_not_found.v1": frozenset(),
    "program_request.frequency_invalid.v1": frozenset(),
    "program_request.split_too_long.v1": frozenset({"limit"}),
    "program_request.not_found.v1": frozenset(),
    "program_request.not_pending.v1": frozenset(),
    "program_request.stale.v1": frozenset(),
    "program_request.response_required.v1": frozenset(),
    "program_request.response_too_long.v1": frozenset({"limit"}),
    "program_request.selection_invalid.v1": frozenset(),
    "intake.structured_active.v1": frozenset(),
    "intake.in_progress.v1": frozenset(),
    "intake.program_generation_unavailable.v1": frozenset(),
    "coach.ai_unavailable.v1": frozenset(),
    "coach.roster_ai_unavailable.v1": frozenset(),
    "coach.roster_ai_pro_required.v1": frozenset(),
    "media.unavailable.v1": frozenset(),
    "media.not_found.v1": frozenset(),
    "food_swap.breakfast_needs_eggs.v1": frozenset(),
    "food_swap.breakfast_needs_dairy.v1": frozenset(),
    "food_swap.main_meal_needs_animal_protein.v1": frozenset(),
    "food_swap.last_animal_meal.v1": frozenset(),
    "food_swap.breakfast_no_meat.v1": frozenset(),
    "food_swap.not_for_breakfast.v1": frozenset(),
    "food_swap.doctor_protein_limit.v1": frozenset(),
    "food_swap.plan_changed.v1": frozenset(),
    "food_swap.day_type_changed.v1": frozenset(),
    "food_swap.restrictions_or_library_changed.v1": frozenset(),
    "food_swap.food_not_allowed.v1": frozenset(),
    "food_swap.wrong_meal_part.v1": frozenset(),
    "food_swap.same_food.v1": frozenset(),
    "food_swap.only_for_today.v1": frozenset(),
    "food_swap.not_own_plan.v1": frozenset(),
    "food_swap.meals_unavailable.v1": frozenset(),
    "meal_edit.pro_required.v1": frozenset(),
    "nutrition_budget.pro_required.v1": frozenset(),
    "nutrition_budget.coach_plan.v1": frozenset(),
    "nutrition_budget.no_plan.v1": frozenset(),
    "nutrition_budget.plan_on_hold.v1": frozenset(),
    "nutrition_budget.meals_off.v1": frozenset(),
    "nutrition_budget.no_prices.v1": frozenset(),
    "nutrition_budget.meals_unavailable.v1": frozenset(),
    "nutrition_budget.not_available.v1": frozenset(),
    "meal_offer.changed.v1": frozenset(),
    "meal_offer.unavailable.v1": frozenset(),
}
INTAKE_COPY_MESSAGE_PARAM_ALLOWLISTS: dict[str, frozenset[str]] = {}
MESSAGE_PARAM_ALLOWLISTS = {
    **ASSIGNMENT_NOTICE_MESSAGE_PARAM_ALLOWLISTS,
    **COACH_ALERT_MESSAGE_PARAM_ALLOWLISTS,
    **ERROR_MESSAGE_PARAM_ALLOWLISTS,
}


def register_intake_copy_message_allowlists(
    allowlists: Mapping[str, frozenset[str]],
) -> None:
    """Adds intake codes after spec loading without importing intake here."""
    INTAKE_COPY_MESSAGE_PARAM_ALLOWLISTS.update(allowlists)
    MESSAGE_PARAM_ALLOWLISTS.update(allowlists)

_HTTP_STATUS_CODES = {
    400: "http.bad_request.v1",
    401: "http.unauthorized.v1",
    403: "http.forbidden.v1",
    404: "http.not_found.v1",
    409: "http.conflict.v1",
    422: "http.validation_failed.v1",
    429: "http.rate_limited.v1",
}
_HTTP_FALLBACKS = {
    400: "The request could not be completed.",
    401: "The request was not authorized.",
    403: "You do not have permission to do that.",
    404: "The requested item was not found.",
    409: "The request conflicts with the current state.",
    422: "The request contains invalid fields.",
    429: "Too many requests. Please try again later.",
}
PROGRAM_VERSION_MISMATCH_DETAIL = (
    "This workout was logged against an older program version."
)
_POSITIVE_LIMIT_CODES = frozenset(
    {
        "http.input_too_long.v1",
        "program_request.reason_too_long.v1",
        "program_request.split_too_long.v1",
        "program_request.response_too_long.v1",
        "program_import.too_many_cells.v1",
    }
)


@dataclass(frozen=True)
class MessageMetadata:
    """Source-selected code, allowlisted values, and preserved business code."""

    code: str | None = None
    params: Mapping[str, Any] = field(default_factory=dict)
    business_code: str | None = None


def structured_message(
    code: str | None, params: Mapping[str, Any], fallback: str
) -> dict[str, Any]:
    """Builds one safe additive message after checking its per-code values."""
    allowlist = MESSAGE_PARAM_ALLOWLISTS.get(code) if code is not None else None
    if (
        code is None
        or allowlist is None
        or params.keys() != allowlist
        or not _valid_message_params(code, params, allowlist)
    ):
        return {"message_code": None, "message_params": {}, "message_fallback": fallback}
    return {
        "message_code": code,
        "message_params": dict(params),
        "message_fallback": fallback,
    }


def _valid_message_params(
    code: str, params: Mapping[str, Any], allowlist: frozenset[str]
) -> bool:
    if code in ASSIGNMENT_NOTICE_MESSAGE_PARAM_ALLOWLISTS:
        return _valid_assignment_notice_params(code, params)
    if allowlist == _AI_ALLOWANCE_REQUEST_MESSAGE_PARAMS:
        remaining = params.get("remaining_requests")
        reset_at = params.get("reset_at")
        if type(remaining) is not int or remaining < 0 or not isinstance(reset_at, str):
            return False
        try:
            parsed = datetime.fromisoformat(reset_at)
        except ValueError:
            return False
        return parsed.tzinfo is not None and parsed.utcoffset() == timedelta(0)
    if code in _POSITIVE_LIMIT_CODES:
        key = "max_cells" if code == "program_import.too_many_cells.v1" else "limit"
        limit = params.get(key)
        maximum = 10000 if key == "limit" else 100_000
        return type(limit) is int and 0 < limit <= maximum
    return True


def _valid_assignment_notice_params(code: str, params: Mapping[str, Any]) -> bool:
    return all(
        _valid_assignment_notice_param(code, key, param_value)
        for key, param_value in params.items()
    )


def _valid_assignment_notice_param(code: str, key: str, param_value: Any) -> bool:
    if key in {"player_name", "exercise_name"}:
        optional_exercise = key == "exercise_name" and code == (
            "assignment_notice.performance_regression.v1"
        )
        return (optional_exercise and param_value is None) or _valid_notice_text(param_value, 128)
    if key in {"start_date", "end_date", "due_on"}:
        return _alert_date(param_value) is not None
    if key == "count":
        return type(param_value) is int and param_value >= 0
    if key == "version":
        optional_version = code == "assignment_notice.program_request_applied.v1"
        return (optional_version and param_value is None) or (
            type(param_value) is int and param_value > 0
        )
    if key == "in_published_program":
        return type(param_value) is bool
    if key == "reason":
        return _valid_notice_text(param_value, 500)
    return False


def _valid_notice_text(notice_text: Any, maximum_length: int) -> bool:
    return (
        isinstance(notice_text, str)
        and bool(notice_text.strip())
        and len(notice_text) <= maximum_length
    )


def http_error_message(
    status_code: int,
    fallback: Any = None,
    *,
    validation_errors: Any = None,
    message_metadata: MessageMetadata | None = None,
) -> dict[str, Any]:
    """Returns generic HTTP metadata, plus a safe chat-input size when known."""
    safe_fallback = fallback if isinstance(fallback, str) and fallback else None
    code, params = _http_message_template(status_code, validation_errors)
    if message_metadata is not None and message_metadata.code is not None:
        code = message_metadata.code
        params = dict(message_metadata.params)
    english = safe_fallback or _HTTP_FALLBACKS.get(
        status_code, "The request failed. Please try again."
    )
    error_metadata = structured_message(code, params, english)
    if message_metadata is not None and message_metadata.business_code is not None:
        error_metadata["code"] = message_metadata.business_code
    return error_metadata


def _http_message_template(
    status_code: int,
    validation_errors: Any,
) -> tuple[str, dict[str, Any]]:
    if status_code == 422:
        limit = _max_length_constraint(validation_errors)
        if limit is not None:
            return "http.input_too_long.v1", {"limit": limit}
    if status_code >= 500:
        return "http.server_error.v1", {}
    return _HTTP_STATUS_CODES.get(status_code, "http.request_failed.v1"), {}


def ai_limit_message(kind: str, fallback: str) -> dict[str, Any]:
    """Returns metadata for one of the stable per-account AI refusal classes."""
    code = (
        "ai_limit.daily_usage.v1"
        if kind == "daily_tokens"
        else "ai_limit.request_rate.v1"
    )
    return structured_message(code, {}, fallback)


def chat_error_message(fallback: str) -> dict[str, Any]:
    return structured_message("chat.failed.v1", {}, fallback)


def program_version_mismatch_message(
    fallback: str = PROGRAM_VERSION_MISMATCH_DETAIL,
) -> dict[str, Any]:
    return structured_message("workout.program_version_mismatch.v1", {}, fallback)


def _max_length_constraint(errors: Any) -> int | None:
    if not isinstance(errors, (list, tuple)):
        return None
    for error in errors:
        if not isinstance(error, Mapping):
            continue
        context = error.get("ctx")
        if not isinstance(context, Mapping):
            continue
        limit = context.get("max_length")
        if type(limit) is int and limit > 0:
            return limit
    return None


def coach_alert_message(kind: Any, evidence: Mapping[str, Any]) -> dict[str, Any]:
    """Build allowlisted metadata and a safe English fallback for one alert."""
    builder = _COACH_ALERT_BUILDERS.get(kind) if isinstance(kind, str) else None
    if builder is None:
        return structured_message(None, {}, "Alert details are unavailable.")
    return builder(evidence)


def _alert_date(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return value if parsed.isoformat() == value else None


def _alert_count(value: Any) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _alert_number(value: Any) -> float | None:
    if type(value) not in (int, float):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _missed_days(evidence: Mapping[str, Any]) -> dict[str, Any]:
    count = _alert_count(evidence.get("missed_count"))
    start = _alert_date(evidence.get("streak_start_date"))
    end = _alert_date(evidence.get("last_missed_date"))
    fallback = (
        f"Missed {count if count is not None else 0} expected training "
        f"{'day' if count == 1 else 'days'} ({start or '?'} to {end or '?'})"
    )
    if count is None or start is None or end is None:
        return structured_message(None, {}, fallback)
    return structured_message(
        "coach_alert.missed_expected_days.v1",
        {"count": count, "start_date": start, "end_date": end},
        fallback,
    )


def _follow_up(evidence: Mapping[str, Any]) -> dict[str, Any]:
    due_on = _alert_date(evidence.get("due_on"))
    fallback = f"Follow-up due since {due_on or 'an earlier date'}"
    if due_on is None:
        return structured_message(None, {}, fallback)
    return structured_message("coach_alert.follow_up_due.v1", {"due_on": due_on}, fallback)


def _stall(evidence: Mapping[str, Any]) -> dict[str, Any]:
    count = _alert_count(evidence.get("stall_length"))
    started = _alert_date(evidence.get("window_start_date"))
    fallback = (
        f"Stalling — {count if count is not None else 0} sessions without a "
        f"personal record (since {started or 'an earlier date'})"
    )
    if count is None:
        return structured_message(None, {}, fallback)
    return structured_message(
        "coach_alert.stall.v1",
        {"count": count, "window_start_date": started},
        fallback,
    )


def _deload(evidence: Mapping[str, Any]) -> dict[str, Any]:
    reason_code = evidence.get("reason_code")
    details = evidence.get("player_deload_choice")
    choice = details.get("choice") if isinstance(details, Mapping) else None
    reason = evidence.get("reason")
    safe_reason = reason if isinstance(reason, str) and reason else "Systemic fatigue"
    fallback = f"Deload recommended — {safe_reason}"
    valid_choice = isinstance(choice, str) and choice in {"undo", "apply"}
    if valid_choice:
        fallback += f" · Player chose to {choice} it for the next workout only"
    readiness = _alert_number(evidence.get("recent_readiness_avg"))
    if (
        not isinstance(reason_code, str)
        or reason_code not in _DELOAD_REASONS
        or readiness is None
    ):
        return structured_message(None, {}, fallback)
    if choice is not None and not valid_choice:
        return structured_message(None, {}, fallback)
    return structured_message(
        "coach_alert.deload_recommended.v1",
        {
            "reason_code": reason_code,
            "recent_readiness_avg": readiness,
            "choice": choice,
        },
        fallback,
    )


def _regression(evidence: Mapping[str, Any]) -> dict[str, Any]:
    name = evidence.get("exercise_name")
    valid_name = isinstance(name, str) and bool(name)
    safe_name = name if valid_name else "Exercise"
    delta = _alert_number(evidence.get("e1rm_delta"))
    badge = evidence.get("status_badge")
    valid_badge = isinstance(badge, str) and badge in _REGRESSION_BADGES
    safe_badge = badge if valid_badge else "regression"
    fallback_delta = "?" if delta is None else f"{'−' if delta < 0 else '+'}{abs(delta):.1f}"
    fallback = f"Performance regression — {safe_name}: e1RM {fallback_delta} kg ({safe_badge})"
    if not valid_name or delta is None or not valid_badge:
        return structured_message(None, {}, fallback)
    return structured_message(
        "coach_alert.performance_regression.v1",
        {"exercise_name": safe_name, "e1rm_delta": delta, "status_badge": safe_badge},
        fallback,
    )


def _profile_change(evidence: Mapping[str, Any]) -> dict[str, Any]:
    changes = evidence.get("profile_changes")
    fields = [field for field in _PROFILE_FIELDS if isinstance(changes, Mapping) and field in changes]
    if evidence.get("injury_changes") and "injuries_or_limitations" not in fields:
        fields.append("injuries_or_limitations")
    if evidence.get("clearance_changes") and "injuries_or_limitations" not in fields:
        fields.append("injuries_or_limitations")
    if not fields:
        return structured_message(None, {}, "Training profile changed.")
    return structured_message(
        "coach_alert.profile_change.v1",
        {"changed_fields": fields},
        "Training profile changed.",
    )


def _weight_off_target_trend(evidence: Mapping[str, Any]) -> dict[str, Any]:
    change = _alert_number(evidence.get("distance_change_kg"))
    target = _alert_number(evidence.get("target_weight_kg"))
    days = evidence.get("window_days")
    threshold = _alert_number(evidence.get("threshold_kg"))
    if (
        change is None
        or target is None
        or threshold is None
        or isinstance(days, bool)
        or not isinstance(days, int)
    ):
        return structured_message(None, {}, "Weight is moving away from its target.")
    fallback = (
        f"Weight moved away from the target by {change:.1f} kg over {days} days "
        f"(alert threshold {threshold:g} kg; target {target:g} kg)."
    )
    return structured_message(
        "coach_alert.weight_off_target_trend.v1",
        {
            "distance_change_kg": change,
            "target_weight_kg": target,
            "window_days": days,
            "threshold_kg": threshold,
        },
        fallback,
    )


def _program_final_week_started(evidence: Mapping[str, Any]) -> dict[str, Any]:
    return structured_message(
        "coach_alert.program_final_week_started.v1",
        {},
        "Program ends after this week.",
    )


def _program_final_week_completed(evidence: Mapping[str, Any]) -> dict[str, Any]:
    return structured_message(
        "coach_alert.program_final_week_completed.v1",
        {},
        "The program block is complete.",
    )


def _volume_review(evidence: Mapping[str, Any]) -> dict[str, Any]:
    return structured_message(
        "coach_alert.volume_review.v1",
        {},
        "A new Volume review is ready for this player.",
    )


def _nutrition_off_streak(evidence: Mapping[str, Any]) -> dict[str, Any]:
    return structured_message(
        "coach_alert.nutrition_off_streak.v1", {},
        "Player recorded Off for three days in a row.",
    )


def _nutrition_unlogged(evidence: Mapping[str, Any]) -> dict[str, Any]:
    return structured_message(
        "coach_alert.nutrition_unlogged.v1", {},
        "Player has not logged Nutrition adherence for three days.",
    )


_COACH_ALERT_BUILDERS: dict[str, Callable[[Mapping[str, Any]], dict[str, Any]]] = {
    "missed_expected_days": _missed_days,
    "follow_up_due": _follow_up,
    "stall": _stall,
    "deload_recommended": _deload,
    "performance_regression": _regression,
    "profile_change": _profile_change,
    "weight_off_target_trend": _weight_off_target_trend,
    "program_final_week_started": _program_final_week_started,
    "program_final_week_completed": _program_final_week_completed,
    "volume_review": _volume_review,
    "nutrition_off_streak": _nutrition_off_streak,
    "nutrition_unlogged": _nutrition_unlogged,
}
