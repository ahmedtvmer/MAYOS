"""Pydantic request/response contracts for the FastAPI service."""

from datetime import UTC, date, datetime
from math import isfinite
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StrictBool, computed_field, field_validator, model_validator
from core.weak_points import validate_weak_points
from core.movement_restrictions import validate_movement_restrictions
from service import plans as plans_service
from service.analytics import PROPERTY_TYPES, WORKOUT_SYNC_FAILURE_REASONS
from service.display_language import DisplayLanguage
from service.intake import (
    IntakeValidationError,
    normalize_goal_answer,
    validate_answer,
    validate_skipped_exercises,
)
from service.program_import_constants import (
    MAX_PROGRAM_IMPORT_ROWS,
)
from utils.preferred_name import validate_preferred_name

from agent.ProgramState import (
    CardioPrescriptionSchema,
    GeneratedProgramSchema,
    PersistedCardioPrescriptionSchema,
    PersistedProgramDaySchema,
    PersistedProgramExerciseSchema,
    PersistedProgramSchema,
    PersistedProgramWeekSchema,
    ProgramExerciseSchema,
    ProgramLoadSchema,
    ProgramSetGroupSchema,
    SuggestedSubstitute,
    validate_set_group_loads,
)
from agent.program_cardio import CardioType
from core.cardio_steps import CardioFeel, StartFeel
from agent.program_weeks import default_week_name
from agent.program_prescription import (
    DEFAULT_TARGET_REPS_MAX,
    DEFAULT_TARGET_REPS_MIN,
    DEFAULT_TARGET_RIR,
    DEFAULT_TARGET_SETS,
    MAX_REPS,
    MAX_TARGET_RIR,
    MAX_EXERCISES_PER_DAY,
    DEFAULT_EXERCISE_REST_SECONDS,
    DEFAULT_WARMUP_MOVEMENT_REPS,
    DEFAULT_WARMUP_MOVEMENT_REST_SECONDS,
    DEFAULT_WARMUP_MOVEMENT_SETS,
    MAX_PROGRAM_DAYS,
    MAX_PROGRAM_WEEKS,
    MAX_PROGRAM_NOTES_LENGTH,
    MAX_RAMPED_WARMUP_SETS,
    MAX_TEMPO_LENGTH,
    MAX_WARMUP_MOVEMENT_REPS,
    MAX_WARMUP_MOVEMENT_SETS,
    MIN_RAMPED_WARMUP_SETS,
    MIN_WARMUP_MOVEMENT_REPS,
    MIN_WARMUP_MOVEMENT_SETS,
    MIN_REPS,
    MIN_TARGET_RIR,
)
from agent.prompts import ASSISTANT_STYLE_KEYS, MAX_ASSISTANT_STYLE_INSTRUCTIONS
AssistantStyleKey = Literal[*ASSISTANT_STYLE_KEYS]
WorkoutSyncFailureReason = Literal[*WORKOUT_SYNC_FAILURE_REASONS]

__all__ = [
    "ActiveProgramOut",
    "AccountCapabilitiesOut",
    "AccountOut",
    "AccountPlansOut",
    "AnalyticsPreferenceIn",
    "AssignmentAccessOut",
    "AssignmentEndOut",
    "AssignmentInviteIssueOut",
    "AssignmentInvitePreviewOut",
    "AssignmentInviteTokenIn",
    "AssignmentNoticeOut",
    "AssignmentOut",
    "AssignmentRedeemIn",
    "AssignmentRedeemOut",
    "ChatMessageIn",
    "ChatImageIn",
    "ChatFoodItemIn",
    "ChatFoodItemsIn",
    "BodyCompositionTestIn",
    "ChatMessageOut",
    "AssistantFeedbackContextIn",
    "AssistantFeedbackVoteIn",
    "AssistantFeedbackReportIn",
    "CardioIn",
    "CardioOut",
    "CheckInIn",
    "CheckInOut",
    "CoachAlertListOut",
    "CoachAlertOut",
    "CoachAssistantIn",
    "CoachAssistantTurn",
    "CoachRosterAssistantOut",
    "CoachActiveProgramDetailsOut",
    "CoachActiveProgramDayOut",
    "CoachActiveProgramExerciseOut",
    "CoachActiveProgramOut",
    "CoachAssignmentsOut",
    "CoachCapabilityDisableOut",
    "CoachCheckInCreateOut",
    "CheckpointRatingPartOut",
    "CheckpointReviewListItemOut",
    "CheckpointReviewOut",
    "CoachCheckInListOut",
    "CoachCrossRosterProgramRequestListOut",
    "CoachCrossRosterProgramRequestOut",
    "CoachExerciseHistoryOut",
    "CoachExerciseHistoryPointOut",
    "CoachExerciseRecordOut",
    "CoachIdentityOut",
    "CoachInviteRedeemIn",
    "CoachNoticeListOut",
    "CoachPersonalRecordOut",
    "CoachPlayerDivergenceOut",
    "CoachPlayerExerciseOut",
    "CoachPlayerExercisesOut",
    "CoachPlayerLatestSessionOut",
    "CoachPlayerPauseOut",
    "CoachPlayerRecentSessionOut",
    "CoachPlayerScheduleOut",
    "CoachPlayerSessionExerciseOut",
    "CoachPlayerSummaryOut",
    "CoachProfileOut",
    "ClientConnectionFailureBatchIn",
    "ClientConnectionFailureIn",
    "CoachProfileUpdate",
    "CoachSettingsOut",
    "CoachSettingsUpdate",
    "CoachRosterUrgencyInputsOut",
    "CoachRosterSignalOut",
    "CoachRosterSignalSnapshotOut",
    "CoachRosterClientMappingOut",
    "CoachRosterSnapshotResponseOut",
    "CoachProgramRequestListOut",
    "CoachProgramApproveIn",
    "CoachProgramDraftIn",
    "CoachProgramDraftOut",
    "CoachProgramGenerateIn",
    "CoachProgramSplitCatalogOut",
    "ProgramImportCreateIn",
    "ProgramImportDraftRowIn",
    "ProgramTemplateDuplicateIn",
    "ProgramTemplateIn",
    "ProgramTemplateListOut",
    "ProgramTemplateOut",
    "ProgramTemplateAssignIn",
    "ProgramTemplateAssignOut",
    "ProgramTemplateAssignResultOut",
    "ProgramTemplateAssignTargetIn",
    "ProgramTemplatePublishAllIn",
    "ProgramTemplatePublishAllOut",
    "ProgramTemplatePublishAllResultOut",
    "CoachExerciseCreateIn",
    "CoachExerciseOut",
    "ProgramDraftDayIn",
    "ProgramDraftExerciseIn",
    "CoachRosterEntryOut",
    "EmailUpdateIn",
    "ExerciseSetsIn",
    "ForgotPasswordIn",
    "GeneratedProgramSchema",
    "GoogleCompleteIn",
    "GoogleLinkIn",
    "GoogleSignInIn",
    "GoogleSignUpOut",
    "IntakeAnswerIn",
    "IntakeConfirmOut",
    "IntakeFieldOut",
    "IntakeOut",
    "IntakeProgressOut",
    "InjuryRecordOut",
    "InjuryRecordCreateIn",
    "InjuryRecordUpdateIn",
    "ExerciseClearanceOut",
    "ExerciseClearanceIn",
    "IntakeProgramOut",
    "MessageOut",
    "PasswordChangeIn",
    "PersonaUpdate",
    "PlanStateOut",
    "PlayerCheckInListOut",
    "PlayerLatestSessionOut",
    "PlayerNoticeListOut",
    "PlayerProgramRequestIn",
    "PlayerProgramRequestListOut",
    "ProfileUpdate",
    "ProgramExerciseSchema",
    "ProgramEditIn",
    "ProgramEditOut",
    "ProgramEditExerciseIn",
    "ProgramGenerateIn",
    "ProgramGenerationOptionsIn",
    "ProgramSubstitutionIn",
    "ProgramSubstitutionUndoIn",
    "ProgramSubstitutionOut",
    "ProgramRequestDeclineIn",
    "ProgramRequestOut",
    "RecoveryEmailOut",
    "ResetPasswordIn",
    "ScheduledPauseOut",
    "SessionCommitIn",
    "SetPasswordIn",
    "ShoppingListTickIn",
    "TraineeIn",
    "TrainingPauseCreateOut",
    "TrainingPauseIn",
    "TrainingPauseListOut",
    "TrainingStatusOut",
    "TrainingScheduleOut",
    "TrainingScheduleSetOut",
    "TrainingScheduleUpdateIn",
    "TrainingScheduleVersionOut",
    "TokenOut",
    "UsernameAvailableOut",
    "WarmupMovementOut",
    "WarmupMovementSetOut",
    "WorkoutSetIn",
    "WorkoutSyncFailureIn",
]


class FirstTouchIn(BaseModel):
    """Untrusted acquisition input; the service keeps only normalized fields."""

    model_config = ConfigDict(extra="forbid")

    utm_source: str | None = Field(default=None, max_length=2048)
    utm_medium: str | None = Field(default=None, max_length=2048)
    utm_campaign: str | None = Field(default=None, max_length=2048)
    referrer_host: str | None = Field(default=None, max_length=2048)


class TraineeIn(BaseModel):
    trainee_id: str = Field(min_length=1, max_length=60)
    password: str = Field(min_length=8, max_length=128)
    remember_me: bool = False
    coach_invite_code: str | None = None
    display_language: DisplayLanguage = "en"
    first_touch: FirstTouchIn | None = None
    # Required true on /auth/register; ignored on /auth/login (#880).
    accept_privacy_policy: bool = False


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    trainee_id: str
    display_language: DisplayLanguage = "en"


class DisplayLanguageIn(BaseModel):
    display_language: DisplayLanguage


# Legacy app compatibility; remove with the route after MIN_ANDROID_BUILD reaches 2 (#445).
class AnalyticsPreferenceIn(BaseModel):
    analytics_allowed: bool


class ClientConnectionFailureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    occurred_at: datetime
    failure_type: Literal[
        "dns", "connect_timeout", "receive_timeout", "connection_reset", "other"
    ]
    offline_reported: bool
    platform: Literal["web", "android"]
    app_build: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9._+-]+$",
    )
    route_template: str = Field(min_length=1, max_length=256)

    @field_validator("occurred_at")
    @classmethod
    def require_aware_time(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("occurred_at must include a timezone")
        return value.astimezone(UTC)

    @field_validator("route_template")
    @classmethod
    def require_route_path(cls, value: str) -> str:
        if not value.startswith("/"):
            raise ValueError("route_template must start with '/'")
        return value


class ClientConnectionFailureBatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    failures: list[ClientConnectionFailureIn] = Field(min_length=1, max_length=200)


class TourSeenVersionIn(BaseModel):
    version: int = Field(ge=0)


class GuideSeenIn(BaseModel):
    guide: Literal["home", "program", "nutrition_setup", "nutrition_meals", "progress"]


class WhatsNewSeenReleaseIn(BaseModel):
    release: int = Field(ge=0)


class GoogleSignInIn(BaseModel):
    """Google ID token from the client. Verified server-side; never trusted as-is."""

    id_token: str


class GoogleSignUpOut(BaseModel):
    """First Google sign-in: a ticket, a guess, and a non-identifying nudge.

    The ticket is the 15-minute proof that this ``sub`` was just verified; the
    suggestion is derived from the token's given name, checked for
    availability, and stored only if the person keeps it. The hint is true
    only when Google's verified email matches a live recovery email; no email
    or matched account identity is included.
    """

    signup_ticket: str
    suggested_username: str
    existing_account_hint: bool = False


class GoogleCompleteIn(BaseModel):
    """Completes a first Google sign-in with its short-lived verified ID token."""

    signup_ticket: str
    username: str
    display_language: DisplayLanguage = "en"
    id_token: str | None = None
    first_touch: FirstTouchIn | None = None
    accept_privacy_policy: bool = False


class AppleSignInIn(BaseModel):
    """Apple identity token, the raw nonce the app hashed into the request, and
    the name Apple shares only on the first authorization (#919)."""

    id_token: str = Field(min_length=1, max_length=8192)
    nonce: str = Field(min_length=16, max_length=256)
    given_name: str | None = Field(default=None, max_length=80)


class AppleCompleteIn(BaseModel):
    """Completes a first Sign in with Apple with the token from that sign-in."""

    signup_ticket: str
    username: str
    display_language: DisplayLanguage = "en"
    id_token: str | None = Field(default=None, max_length=8192)
    nonce: str | None = Field(default=None, max_length=256)
    first_touch: FirstTouchIn | None = None
    accept_privacy_policy: bool = False


class GoogleLinkIn(BaseModel):
    """Connects a Google identity to the signed-in caller (issue #114)."""

    id_token: str


class SetPasswordIn(BaseModel):
    """First password for an account that has none, e.g. a Google-only one (#114)."""

    new_password: str = Field(min_length=8, max_length=128)


class UsernameAvailableOut(BaseModel):
    """Picker answer: ``reason`` is present only when the username is taken."""

    available: bool
    reason: str | None = None


class MessageOut(BaseModel):
    message: str


class AccountCapabilitiesOut(BaseModel):
    player: bool
    coach: bool


class PlanStateOut(BaseModel):
    """One capability's server-owned plan. A status field leaves room for later lifecycle states."""

    plan: Literal["free", "pro"]
    status: str


class AccountPlansOut(BaseModel):
    """Independent Lifter and Coach plans. ``None`` means the account lacks that capability."""

    lifter: PlanStateOut | None = None
    coach: PlanStateOut | None = None


class AiAllowanceOut(BaseModel):
    """Durable capability request/resource state; trial mode preserves the shared cap."""

    mode: Literal["trial", "launch"]
    status: Literal["trial", "available", "warning", "resource_cutoff", "requests_exhausted"]
    request_limit: int | None = None
    requests_used: int | None = None
    requests_remaining: int | None = None
    resource_limit: int
    resource_used: int
    reset_at: str


class AccountOut(BaseModel):
    """Current account identity, capabilities, and plan states, read from the durable registry.

    ``has_password`` and ``linked_sign_ins`` report how the account can sign in
    (issue #114): providers only, never a subject, so a client can render
    "Connected: Google" without ever seeing Google's ``sub``.

    ``coach_ai_enabled`` and ``coach_roster_ai_enabled`` are each the server's
    effective feature state (flag plus its recorded eval/privacy report), so
    the client can hide the corresponding assistant entry point until enabled.
    ``coach_roster_ai_available`` is derived from the effective Coach plan,
    including the closed-trial override.
    """

    account_id: str
    anonymous_account_id: str | None = None
    trainee_id: str
    capabilities: AccountCapabilitiesOut
    plans: AccountPlansOut
    lifter_ai_allowance: AiAllowanceOut | None = None
    coach_ai_allowance: AiAllowanceOut | None = None
    has_password: bool
    linked_sign_ins: list[str]
    display_language: DisplayLanguage
    analytics_allowed: bool = True
    tour_seen_version: int = 0
    whats_new_seen_release: int = 0
    tour_created_version: int = 0
    guides_seen: list[str] = []
    recovery_email_verified: bool = False
    google_email: str | None = None
    product_emails_opted_in: bool = False
    coach_ai_enabled: bool = False
    coach_roster_ai_enabled: bool = False

    @computed_field
    @property
    def coach_roster_ai_available(self) -> bool:
        effective_plan = self.plans.coach.plan if self.plans.coach is not None else None
        return plans_service.coach_roster_ai_available(effective_plan)


class CoachInviteRedeemIn(BaseModel):
    """Body for authenticated coach-invite redemption. The identity is the JWT, never the body."""

    token: str = Field(min_length=10, max_length=128)


class CoachProfileOut(BaseModel):
    """Coach-authored profile fields, keyed by the immutable account id."""

    account_id: str
    display_name: str
    bio: str
    specialization: str
    capacity: int


class CoachProfileUpdate(BaseModel):
    display_name: str = Field(min_length=1, max_length=60)
    bio: str = Field(default="", max_length=1000)
    specialization: str = Field(default="", max_length=200)
    capacity: int = Field(ge=1, le=200)


class CoachSettingsOut(BaseModel):
    stall_threshold_weeks: int = Field(ge=1, le=12)


class CoachSettingsUpdate(BaseModel):
    stall_threshold_weeks: int = Field(ge=1, le=12)


class CoachRosterUrgencyInputsOut(BaseModel):
    new_lapsing_alerts: int
    other_new_coach_alerts: int
    pending_program_requests: int
    missed_day_streak: int
    follow_up_overdue_days: int
    days_since_last_workout: int | None
    stall_length_sessions: int


class CoachRosterSignalOut(BaseModel):
    player_id: str
    urgency_rank: int
    urgency_inputs: CoachRosterUrgencyInputsOut
    missed_expected_days_7d: int | None
    missed_expected_days_14d: int | None
    adherence_pct_28d: float | None
    weeks_without_personal_record: int | None
    stall_threshold_met: bool
    effort_rising_same_load_main_lift: bool
    days_since_last_check_in: int | None
    bodyweight_trend: None = None
    nutrition_adherence_7d: dict[str, int] | None = None
    cardio_minutes_7d: int | None = None
    cardio_calories_kcal_7d: int | None = None
    coaching_subscription_end: None = None


class CoachRosterSignalSnapshotOut(BaseModel):
    as_of: str
    stall_threshold_weeks: int
    players: list[CoachRosterSignalOut]


class CoachRosterClientMappingOut(BaseModel):
    player_id: str
    assignment_id: str
    player_display_name: str


class CoachRosterSnapshotResponseOut(BaseModel):
    snapshot: CoachRosterSignalSnapshotOut
    client_mapping: list[CoachRosterClientMappingOut]
    excluded_for_missing_disclosure: int = 0


class CoachRosterAssistantOut(BaseModel):
    answer: str
    coverage_summary: str
    client_mapping: list[CoachRosterClientMappingOut]
    left_out_for_budget: int = 0
    excluded_for_missing_disclosure: int = 0
    coach_ai_allowance: AiAllowanceOut | None = None


FeedbackReason = Literal[
    "wrong_information", "not_helpful", "didnt_understand", "unsafe_advice", "offensive"
]


class AssistantFeedbackContextIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message_id: str = Field(min_length=1, max_length=80)
    question_text: str = Field(min_length=1, max_length=10000)
    reply_text: str = Field(min_length=1, max_length=20000)
    language: Literal["en", "ar"]
    route: str = Field(min_length=1, max_length=120)
    model: str | None = Field(default=None, max_length=120)
    prompt_version: str | None = Field(default=None, max_length=160)
    redact_terms: list[str] = Field(default_factory=list, max_length=30)
    signature: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")


class AssistantFeedbackVoteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    context: AssistantFeedbackContextIn | None = None
    # A reply restored from server history carries its stored id without the
    # signed context; the server re-derives the context from the ledger.
    message_id: str | None = Field(default=None, max_length=80)
    vote: Literal["up", "down"] | None
    reasons: list[FeedbackReason] = Field(default_factory=list, max_length=5)
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def reasons_and_note_belong_to_down(self) -> "AssistantFeedbackVoteIn":
        if self.vote != "down" and (self.reasons or self.note):
            raise ValueError("Reasons and a note belong to a down vote.")
        return self


class AssistantFeedbackReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    context: AssistantFeedbackContextIn | None = None
    message_id: str | None = Field(default=None, max_length=80)
    reasons: list[FeedbackReason] = Field(min_length=1, max_length=5)
    note: str | None = Field(default=None, max_length=500)


#: Bounds for the coach assistant request (issue #45). The client holds the
#: transcript in memory and sends it with every call; the server keeps nothing.
COACH_QUESTION_MAX_CHARS = 1000
COACH_HISTORY_MAX_TURNS = 12
COACH_HISTORY_TURN_MAX_CHARS = 2000


class CoachAssistantTurn(BaseModel):
    """One client-held transcript turn; roles are the coach's and the assistant's."""

    role: Literal["coach", "assistant"]
    content: str = Field(min_length=1, max_length=COACH_HISTORY_TURN_MAX_CHARS)


class CoachAssistantIn(BaseModel):
    """A coach question with the in-memory transcript for one selected player.

    Nothing here is persisted server-side beyond ADR 038 model-usage metering.
    """

    question: str = Field(min_length=1, max_length=COACH_QUESTION_MAX_CHARS)
    history: list[CoachAssistantTurn] = Field(default_factory=list, max_length=COACH_HISTORY_MAX_TURNS)


class CoachIdentityOut(BaseModel):
    """The coach's current, product-facing identity shown to a prospective player."""

    display_name: str
    bio: str
    specialization: str


class AssignmentAccessOut(BaseModel):
    """The exact training-data access an active assignment grants (ADR 014)."""

    scope: str
    includes_current_history: bool
    includes_historical_history: bool
    active_while_assigned: bool
    description: str


class AssignmentInvitePreviewOut(BaseModel):
    """Preview returned before consent. Reading it never consumes the code."""

    coach: CoachIdentityOut
    access: AssignmentAccessOut
    expires_at: str


class AssignmentOut(BaseModel):
    assignment_id: str
    coach: CoachIdentityOut
    started_at: str
    status: str
    coach_preparing_program: bool
    roster_ai_disclosure_version: str | None = None
    roster_ai_disclosed_at: str | None = None


class AssignmentInviteIssueOut(BaseModel):
    """The one-time code and remaining capacity for the issuing coach."""

    token: str
    expires_at: str
    active_assignments: int
    capacity: int


class AssignmentInviteTokenIn(BaseModel):
    """Secret invite code carried in the body so it never lands in access logs."""

    token: str = Field(min_length=10, max_length=128)


class AssignmentRedeemIn(BaseModel):
    """Consent is explicit; the player identity is the JWT, never the body."""

    token: str = Field(min_length=10, max_length=128)
    consent: bool


class AssignmentRedeemOut(BaseModel):
    assignment: AssignmentOut
    notices_created: int
    email_sent: bool


class RosterAiDisclosureOut(BaseModel):
    roster_ai_disclosure_version: str
    roster_ai_disclosed_at: str


class AssignmentEndOut(BaseModel):
    assignment_id: str
    status: str
    ended_at: str


class RankOut(BaseModel):
    """One rank of the fixed ladder (#743)."""

    id: str
    name_en: str
    name_ar: str
    threshold: int


class CoachRosterEntryOut(BaseModel):
    """One roster row: assignment identity plus the catalog-side urgency basis (ticket #118).

    ``last_workout_on`` is a date only, never session detail, and every field is
    read from catalog tables so listing the roster mounts no player ledger.
    ``program_name`` is the active program's display name, cached catalog-side
    by the evaluation or the coach's publication (#120).
    """

    assignment_id: str
    player_username: str
    started_at: str
    status: str
    alerts_new: int = 0
    alerts_new_lapsing: int = 0
    alerts_acknowledged: int = 0
    current_missed_streak: int = 0
    stall_length: int = 0
    next_follow_up_on: str | None = None
    pending_requests: int = 0
    last_workout_on: str | None = None
    program_name: str | None = None
    rank: RankOut | None = None
    weekly_streak: int | None = None
    week_paused: bool | None = None


class CoachAssignmentsOut(BaseModel):
    assignments: list[CoachRosterEntryOut]


class WeightTrendPointOut(BaseModel):
    date: str
    weight_kg: float


class CoachAlertOut(BaseModel):
    """One catalog-side alert for the coach alert centre (ADR 030/031/032).

    ``kind`` distinguishes attendance, follow-up, progression, profile, and
    final-Program-week alerts. The kind-specific fields
    are flattened beside the common ones, so a client can read
    ``streak_start_date``/``missed_count``, ``due_on``, progression evidence,
    ``stall_length``/``window_start_date``, or the ``profile_changes`` before/after values directly.
    """

    alert_id: str
    assignment_id: str
    player_username: str
    kind: str
    state: str
    created_at: str
    acknowledged_at: str | None = None
    resolved_at: str | None = None
    resolved_by: str | None = None
    streak_start_date: str | None = None
    last_missed_date: str | None = None
    missed_count: int = 0
    stall_length: int = 0
    window_start_date: str | None = None
    due_on: str | None = None
    last_check_in_on: str | None = None
    severity: str | None = None
    reason: str | None = None
    recent_readiness_avg: float | None = None
    volume_multiplier: float | None = None
    intensity_cap_rpe: float | None = None
    exercise_id: str | None = None
    exercise_name: str | None = None
    status_badge: str | None = None
    e1rm_delta: float | None = None
    current_e1rm: float | None = None
    top_load: float | None = None
    top_reps: int | None = None
    top_rpe: float | None = None
    session_id: str | None = None
    session_date: str | None = None
    latest_session_id: str | None = None
    latest_session_date: str | None = None
    player_deload_choice: dict[str, Any] | None = None
    profile_changes: dict[str, dict[str, Any]] | None = None
    movement_restriction_conflicts: list[dict[str, Any]] | None = None
    injury_changes: dict[str, dict[str, Any]] | None = None
    clearance_changes: list[dict[str, Any]] | None = None
    weight_points: list[WeightTrendPointOut] | None = None
    target_weight_kg: float | None = None
    distance_change_kg: float | None = None
    window_days: int | None = None
    threshold_kg: float | None = None
    message_code: str | None = None
    message_params: dict[str, Any] = Field(default_factory=dict)
    message_fallback: str | None = None


class CoachAlertListOut(BaseModel):
    alerts: list[CoachAlertOut]


class CheckInIn(BaseModel):
    """A coach-recorded check-in: date, contact channel, and an optional note."""

    checked_in_on: str
    channel: str
    note: str | None = None


class CheckInOut(BaseModel):
    """One immutable check-in fact, visible to the coach (while assigned) and the player."""

    check_in_id: str
    assignment_id: str
    checked_in_on: str
    channel: str
    note: str | None = None
    created_at: str
    coach_username: str | None = None
    assignment_status: str | None = None


class CoachCheckInListOut(BaseModel):
    check_ins: list[CheckInOut]


class CoachCheckInCreateOut(BaseModel):
    check_in: CheckInOut
    next_follow_up_on: str | None = None


class PlayerCheckInListOut(BaseModel):
    check_ins: list[CheckInOut]


class CoachPlayerSessionExerciseOut(BaseModel):
    """One exercise's working-set totals within a session."""

    name: str
    sets: int
    reps: int
    volume_kg: float
    exercise_id: str | None = None
    image_path: str | None = None
    primary_muscle: str | None = None
    primary_action: str | None = None


class WarmupMovementSetOut(BaseModel):
    weight_kg: float | None
    reps: int


class WarmupMovementOut(BaseModel):
    exercise_id: str | None = None
    exercise_name: str
    sets: list[WarmupMovementSetOut]


class CardioOut(BaseModel):
    """One machine and its settings recorded during a workout."""

    machine: str
    minutes: int
    speed_kmh: float | None = None
    incline_pct: float | None = None
    level: float | None = None
    watts: float | None = None
    distance_m: float | None = None
    calories_kcal: int | None = None
    calories_are_estimate: bool = False


class PlayerLatestSessionOut(BaseModel):
    """The player's latest session identity and separately recorded warm-ups/cardio."""

    session_id: str
    session_date: str
    split_name: str
    day_order: int | None = None
    week_order: int | None = Field(default=None, ge=1, le=MAX_PROGRAM_WEEKS)
    program_version: int | None = None
    warmup_movements: list[WarmupMovementOut] = []
    cardio: list[CardioOut] | None = None
    duration_seconds: int | None = None
    working_sets: int = 0
    volume_kg: float = 0
    cardio_minutes: int = 0
    pr_count: int = 0


class CoachPlayerDivergenceOut(BaseModel):
    """A factual skipped or unplanned exercise in the player's workout history."""

    kind: str
    exercise_id: str
    exercise_name: str


class PerformedDateCorrectionOut(BaseModel):
    """One immutable performed-date correction on a committed session (ADR 035)."""

    previous_date: str
    corrected_date: str
    corrected_at: str


class CoachPlayerLatestSessionOut(BaseModel):
    """The assigned player's most recent committed session."""

    session_id: str | None = None
    session_date: str
    split_name: str
    readiness_score: int | None = None
    sets_count: int
    total_volume_kg: float
    program_version: int | None = None
    active_program_version_at_sync: int | None = None
    is_historical_program: bool = False
    uploaded_at: str | None = None
    edited_at: str | None = None
    corrections: list[PerformedDateCorrectionOut] = []
    exercises: list[CoachPlayerSessionExerciseOut] = []
    divergences: list[CoachPlayerDivergenceOut] = []
    warmup_movements: list[WarmupMovementOut] = []
    cardio: list[CardioOut] | None = None


class CoachPlayerRecentSessionOut(BaseModel):
    """A compact session entry for the assigned player's recent history."""

    session_id: str
    session_date: str
    split_name: str
    readiness_score: int | None = None
    sets_count: int
    total_volume_kg: float
    program_version: int | None = None
    active_program_version_at_sync: int | None = None
    is_historical_program: bool = False
    uploaded_at: str | None = None
    edited_at: str | None = None
    corrections: list[PerformedDateCorrectionOut] = []
    exercises: list[CoachPlayerSessionExerciseOut] = []
    divergences: list[CoachPlayerDivergenceOut] = []
    warmup_movements: list[WarmupMovementOut] = []
    cardio: list[CardioOut] | None = None


class CoachPlayerScheduleOut(BaseModel):
    """The assigned player's current expected training weekdays and timezone."""

    weekdays: list[int]
    timezone: str


class CoachPlayerPauseOut(BaseModel):
    """An upcoming or active training pause the assigned player scheduled."""

    starts_on: str
    ends_on: str


class InjuryRecordOut(BaseModel):
    id: str
    body_area: str | None = None
    catalog_body_parts: list[str] = []
    description: str
    reported_at: str
    status: Literal["reported", "physician_seen", "resolved"]
    clarification_pending: bool = False
    clearances: list["ExerciseClearanceOut"] = []


class ExerciseClearanceOut(BaseModel):
    id: str
    injury_id: str
    exercise_id: str | None = None
    exercise_name: str
    original_wording: str
    verdict: Literal["cleared", "not_cleared", "cleared_with_limits"]
    note: str | None = None
    recorded_at: str
    source: str = "player-reported physician advice"


class ExerciseClearanceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exercise_name: str = Field(min_length=1, max_length=200)
    original_wording: str = Field(min_length=1, max_length=2000)
    verdict: Literal["cleared", "not_cleared", "cleared_with_limits"]
    note: str | None = Field(default=None, max_length=1000)


class InjuryRecordCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body_area: str | None = None
    description: str = Field(min_length=1, max_length=2000)


class InjuryRecordUpdateIn(InjuryRecordCreateIn):
    status: Literal["reported", "physician_seen", "resolved"]


class CoachPlayerSummaryOut(BaseModel):
    """Roster identity plus the assigned player's volume and session activity."""

    player_username: str
    started_at: str
    status: str
    volume: dict[str, float]
    latest_session: CoachPlayerLatestSessionOut | None = None
    recent_sessions: list[CoachPlayerRecentSessionOut] = []
    schedule: CoachPlayerScheduleOut | None = None
    pauses: list[CoachPlayerPauseOut] = []
    injuries: list[InjuryRecordOut] = []
    health_conditions: list[str] = []


class CoachPlayerExerciseOut(BaseModel):
    id: str
    name: str
    image_path: str | None = None
    primary_muscle: str | None = None


class CoachPlayerExercisesOut(BaseModel):
    exercises: list[CoachPlayerExerciseOut]


class CoachPersonalRecordOut(BaseModel):
    exercise_id: str
    name: str
    image_path: str | None = None
    primary_muscle: str | None = None
    record_type: str
    reps: int
    value: float
    prev_value: float | None = None
    achieved_at: str
    session_id: str | None = None


class CheckpointRatingPartOut(BaseModel):
    part: str
    label: str
    part_code: str
    label_code: str


class CheckpointReviewListItemOut(BaseModel):
    checkpoint: int
    period_start: str
    period_end: str
    rating: list[CheckpointRatingPartOut]
    opened: bool


class CheckpointReviewOut(BaseModel):
    checkpoint: int
    period_start: str
    period_end: str
    facts: dict[str, Any]
    rating: list[CheckpointRatingPartOut]
    text: str
    text_is_template: bool
    text_language: DisplayLanguage | None = None


class CoachExerciseHistoryPointOut(BaseModel):
    """One progression point for the assigned player's exercise."""

    date: str
    weight_kg: float
    reps: int
    rpe: float | None = None
    e1rm: float


class CoachExerciseRecordOut(BaseModel):
    """One recorded personal record for the assigned player's exercise."""

    record_type: str
    reps: int
    value: float
    prev_value: float | None = None
    achieved_at: str
    session_id: str | None = None


class CoachExerciseHistoryOut(BaseModel):
    """Progression history, latest-record caption, and records for one exercise."""

    history: list[CoachExerciseHistoryPointOut]
    caption: str | None = None
    records: list[CoachExerciseRecordOut]
    equipment: str | None = None


class AssignmentNoticeOut(BaseModel):
    notice_id: str
    kind: str
    message: str
    message_code: str | None = None
    message_params: dict[str, Any] = Field(default_factory=dict)
    message_fallback: str | None = None
    created_at: str
    read_at: str | None = None
    program_change_summary: dict[str, Any] | None = None
    summary_dismissed_at: str | None = None


class CoachNoticeListOut(BaseModel):
    notices: list[AssignmentNoticeOut]


class PlayerNoticeListOut(BaseModel):
    notices: list[AssignmentNoticeOut]


class CoachCapabilityDisableOut(BaseModel):
    coach: bool
    ended_assignments: int


class PasswordChangeIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class AccountDeleteIn(BaseModel):
    """Confirmation for an in-app, irreversible account deletion (ADR 015/039).

    Exactly one proof is accepted (#114): the account's password, a fresh
    Google ID token, or a fresh Apple identity token (#919) whose subject is
    linked to the caller. The Apple proof also carries its raw nonce and an
    authorization code, used once to revoke the Apple token after deletion.
    """

    password: str | None = Field(default=None, min_length=1, max_length=128)
    google_id_token: str | None = Field(default=None, min_length=1, max_length=8192)
    apple_id_token: str | None = Field(default=None, min_length=1, max_length=8192)
    apple_nonce: str | None = Field(default=None, min_length=16, max_length=256)
    apple_authorization_code: str | None = Field(default=None, min_length=1, max_length=1024)

    @model_validator(mode="after")
    def _exactly_one_proof(self) -> "AccountDeleteIn":
        proofs = [self.password, self.google_id_token, self.apple_id_token]
        if sum(proof is not None for proof in proofs) != 1:
            raise ValueError("Provide exactly one of password, google_id_token or apple_id_token.")
        if self.apple_id_token is not None and self.apple_nonce is None:
            raise ValueError("An Apple proof needs its nonce.")
        return self


class EmailUpdateIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class ProductEmailConsentIn(BaseModel):
    opted_in: bool


class RecoveryEmailOut(BaseModel):
    email: str | None = None
    verified: bool = False
    pending_email: str | None = None


class ForgotPasswordIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    display_language: Literal["en", "ar"] = "en"

    @field_validator("display_language", mode="before")
    @classmethod
    def default_unsupported_display_language(cls, value: Any) -> str:
        return "ar" if value == "ar" else "en"


class ResetPasswordIn(BaseModel):
    token: str = Field(min_length=10, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rep_preference: str | None = None
    current_goal: str | None = None
    weekly_frequency: int | None = None
    equipment_access: str | None = None
    injuries_or_limitations: str | None = None
    weight_kg: float | None = None
    target_weight_kg: float | None = None
    preferred_name: str | None = None
    #: Intake choices (#1037), editable in Profile.
    birthday: str | None = None
    training_experience: str | None = None
    session_minutes: str | None = None
    stress_level: str | None = None
    sleep_hours: str | None = None
    #: Exercises the Player asked to skip (#1039).
    skipped_exercises: list[dict[str, str]] | None = None
    #: Lifting only, or lifting with cardio days and a finishing stretch (#1339).
    training_style: Literal["gym", "hybrid"] | None = None
    hybrid_cardio_days: Literal[2, 3] | None = None
    weak_points: list[dict[str, str]] | None = None
    movement_restrictions: list[str] | None = None

    @field_validator("preferred_name")
    @classmethod
    def preferred_name_must_be_printable(cls, value: str | None) -> str | None:
        return None if value is None else validate_preferred_name(value)

    @model_validator(mode="before")
    @classmethod
    def validate_training_profile_against_intake(cls, value: Any) -> Any:
        """Use the onboarding catalog for every editable intake field."""
        if not isinstance(value, dict):
            return value
        normalized = dict(value)
        if "weak_points" in normalized and normalized["weak_points"] is not None:
            try:
                normalized["weak_points"] = validate_weak_points(normalized["weak_points"])
            except ValueError as exc:
                raise ValueError(str(exc)) from None
        if "movement_restrictions" in normalized and normalized["movement_restrictions"] is not None:
            try:
                normalized["movement_restrictions"] = validate_movement_restrictions(normalized["movement_restrictions"])
            except ValueError as exc:
                raise ValueError(str(exc)) from None
        if normalized.get("skipped_exercises") is not None:
            try:
                normalized["skipped_exercises"] = validate_skipped_exercises(
                    normalized["skipped_exercises"]
                )
            except IntakeValidationError as exc:
                raise ValueError(str(exc)) from None
        if normalized.get("current_goal") is not None:
            try:
                normalized["current_goal"] = normalize_goal_answer(normalized["current_goal"])
            except IntakeValidationError as exc:
                raise ValueError(str(exc)) from None
        if isinstance(normalized.get("session_minutes"), int) and not isinstance(
            normalized.get("session_minutes"), bool
        ):
            normalized["session_minutes"] = str(normalized["session_minutes"])
        for field_name in (
            "equipment_access",
            "injuries_or_limitations",
            "weight_kg",
            "target_weight_kg",
            "weekly_frequency",
            "rep_preference",
            "birthday",
            "training_experience",
            "session_minutes",
            "stress_level",
            "sleep_hours",
        ):
            if field_name in normalized and normalized[field_name] is not None:
                try:
                    normalized[field_name] = validate_answer(field_name, normalized[field_name])
                except IntakeValidationError as exc:
                    raise ValueError(str(exc)) from None
        return normalized


class BodyCompositionTestIn(BaseModel):
    """One body composition test the Player confirmed (#901).

    The ranges match the ledger's CHECK constraints; only the date and the
    weight are required, because sheets differ in what they print.
    """

    model_config = ConfigDict(extra="forbid")
    test_date: date
    weight_kg: float = Field(gt=0, le=400, allow_inf_nan=False)
    skeletal_muscle_kg: float | None = Field(default=None, gt=0, le=200, allow_inf_nan=False)
    body_fat_kg: float | None = Field(default=None, ge=0, le=300, allow_inf_nan=False)
    body_fat_pct: float | None = Field(default=None, ge=1, le=75, allow_inf_nan=False)
    fat_free_mass_kg: float | None = Field(default=None, gt=0, le=300, allow_inf_nan=False)
    bmr_kcal: int | None = Field(default=None, ge=500, le=6000)
    visceral_fat_level: float | None = Field(default=None, ge=1, le=60, allow_inf_nan=False)
    card_tap: bool = False


class WeightEntryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weight_kg: float

    @model_validator(mode="before")
    @classmethod
    def validate_weight_against_intake(cls, value: Any) -> Any:
        if not isinstance(value, dict) or "weight_kg" not in value:
            return value
        normalized = dict(value)
        try:
            normalized["weight_kg"] = validate_answer("weight_kg", normalized["weight_kg"])
        except IntakeValidationError as exc:
            raise ValueError(str(exc)) from None
        return normalized


class NutritionScreeningIn(BaseModel):
    pregnant_or_breastfeeding: bool
    # True only for a condition outside the pick list (#1061): that still blocks targets.
    medical_condition: bool
    eating_disorder: bool
    # Conditions the cautious plan follows (#1061, #1161); saved like a chat condition.
    conditions: list[Literal[
        "blood_pressure", "diabetes", "kidney", "liver",
        "kidney_failure", "liver_failure", "anemia",
    ]] = []


class NutritionSetupIn(BaseModel):
    sex: Literal["male", "female"]
    sex_confirmed: bool
    daily_activity: Literal["mostly_sitting", "on_feet", "physical_job"]
    screening: NutritionScreeningIn

    @model_validator(mode="after")
    def require_sex_confirmation(self) -> "NutritionSetupIn":
        if not self.sex_confirmed:
            raise ValueError("Confirm your sex before setting Nutrition targets.")
        return self


class NutritionActivityIn(BaseModel):
    daily_activity: Literal["mostly_sitting", "on_feet", "physical_job"]


class FoodPriceIn(BaseModel):
    """The lifter's own price for one food; it overrides the MAYOS list (#978, #1157)."""
    model_config = ConfigDict(extra="forbid")
    price_egp: float = Field(gt=0, le=100_000)
    unit: Literal["kg", "unit"] | None = None
    basis: Literal["plan", "bought"] = "plan"


class WeeklyBudgetIn(BaseModel):
    """The Player's weekly food budget in EGP; null removes it (#1192)."""
    model_config = ConfigDict(extra="forbid")
    weekly_budget_egp: float | None = Field(ge=50, le=20_000, allow_inf_nan=False)


class MealOfferAnswerIn(BaseModel):
    """Yes or No to the better meals offer (#1159)."""
    model_config = ConfigDict(extra="forbid")
    accept: StrictBool
    plan_version_id: int


class LowBudgetIn(BaseModel):
    """Turn the Low budget button on or off (#1192)."""
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool


class ShoppingListTickIn(BaseModel):
    """Tick or untick one shopping-list item (#1157)."""
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=200)
    ticked: bool


class NutritionAdherenceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: Literal["on_target", "roughly", "off"]
    entry_date: date | None = None


class NutritionDayTypeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    date: date
    day_type: Literal["training_day", "rest_day"]

    @field_validator("date", mode="before")
    @classmethod
    def require_iso_date_string(cls, value: Any) -> Any:
        if isinstance(value, date) and not isinstance(value, datetime):
            return value
        if isinstance(value, str) and len(value) == 10:
            return date.fromisoformat(value)
        raise ValueError("date must be YYYY-MM-DD")


class FoodRestrictionsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    allergies: list[Literal["milk", "eggs", "wheat_gluten", "peanuts", "tree_nuts",
                            "fish", "shellfish", "sesame", "soy"]] = Field(default_factory=list, max_length=9)
    dislikes: list[str] = Field(default_factory=list, max_length=200)
    vegetarian: bool = False
    #: Missing from older apps, which keep the saved choice (#1177).
    vegan: bool | None = None

    @model_validator(mode="after")
    def normalize_restrictions(self):
        if any(not food_id or len(food_id) > 100 for food_id in self.dislikes):
            raise ValueError("Each disliked food must have a Food library or Personal food id.")
        self.allergies = list(dict.fromkeys(self.allergies))
        self.dislikes = list(dict.fromkeys(self.dislikes))
        return self


class MealSetupIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    meal_count: Literal[3, 4, 5]
    training_time: Literal["morning", "afternoon", "evening"]
    restrictions: FoodRestrictionsIn


class FoodLogAmountIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quantity: float = Field(gt=0, le=10000, allow_inf_nan=False)
    unit: Literal["grams", "portion"] = "grams"
    meal_label: Literal["breakfast", "lunch", "dinner", "snack"]
    logged_time: str | None = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")


class FoodLogEntryIn(FoodLogAmountIn):
    entry_date: date
    food_id: str = Field(min_length=1, max_length=100)


class QuickAddIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    energy_kcal: float = Field(ge=0, le=100000, allow_inf_nan=False)
    protein_g: float | None = Field(default=None, ge=0, le=10000, allow_inf_nan=False)
    carbohydrate_g: float | None = Field(default=None, ge=0, le=10000, allow_inf_nan=False)
    fat_g: float | None = Field(default=None, ge=0, le=10000, allow_inf_nan=False)
    meal_label: Literal["breakfast", "lunch", "dinner", "snack"]
    logged_time: str | None = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")


class QuickAddEntryIn(QuickAddIn):
    entry_date: date


class ChatFoodItemIn(BaseModel):
    """One food a chat photo proposal listed, as the Player confirmed it (#901)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=120)
    energy_kcal: float = Field(ge=0, le=10000, allow_inf_nan=False)
    protein_g: float | None = Field(default=None, ge=0, le=1000, allow_inf_nan=False)
    carbohydrate_g: float | None = Field(default=None, ge=0, le=1000, allow_inf_nan=False)
    fat_g: float | None = Field(default=None, ge=0, le=1000, allow_inf_nan=False)


class ChatFoodItemsIn(BaseModel):
    """Confirmed foods from a chat photo, saved together as Quick adds (#901)."""

    model_config = ConfigDict(extra="forbid")
    entry_date: date
    meal_label: Literal["breakfast", "lunch", "dinner", "snack"]
    items: list[ChatFoodItemIn] = Field(min_length=1, max_length=20)
    card_tap: bool = False


class PersonalFoodIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=200)
    basis: Literal["100g", "portion"] = "100g"
    energy_kcal: float = Field(ge=0, le=100000, allow_inf_nan=False)
    protein_g: float = Field(ge=0, le=10000, allow_inf_nan=False)
    carbohydrate_g: float = Field(ge=0, le=10000, allow_inf_nan=False)
    fat_g: float = Field(ge=0, le=10000, allow_inf_nan=False)
    portion_label: str | None = Field(default=None, min_length=1, max_length=100)
    portion_grams: float | None = Field(default=None, gt=0, le=10000, allow_inf_nan=False)

    @model_validator(mode="after")
    def require_portion(self):
        if (self.portion_label is None) != (self.portion_grams is None):
            raise ValueError("Provide both the portion name and its grams.")
        if self.basis == "portion" and self.portion_grams is None:
            raise ValueError("Nutrients per portion need a portion name and its grams.")
        if self.basis == "portion":
            for key, maximum in (("energy_kcal", 100000), ("protein_g", 10000),
                                 ("carbohydrate_g", 10000), ("fat_g", 10000)):
                density = getattr(self, key) / self.portion_grams * 100
                if not isfinite(density) or density > maximum:
                    raise ValueError("Nutrients per 100 g exceed the supported range.")
        return self


class CopyMealIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    meal_label: Literal["breakfast", "lunch", "dinner", "snack"]
    entry_date: date


class LogPlannedMealIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slot: str = Field(min_length=1, max_length=80)
    entry_date: date
    plan_version_id: int = Field(ge=1)


class NutritionPaceIn(BaseModel):
    goal: Literal["lose", "maintain", "gain"]
    intensity: Literal["light", "moderate", "aggressive"]


class NutritionGoalSaveIn(NutritionPaceIn):
    screening: NutritionScreeningIn | None = None


class NutritionPaceProposalDecisionIn(BaseModel):
    decision: Literal["accepted", "kept"]

class CoachNutritionTargetsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    goal: Literal["lose", "maintain", "gain"]
    daily_activity: Literal["mostly_sitting", "on_feet", "physical_job"] | None = None
    confirm_takeover: bool = False
    targets: dict[str, Any] | None = None
    training_day_targets: dict[str, Any] | None = None
    rest_day_targets: dict[str, Any] | None = None

class WeightEntryOut(BaseModel):
    entry_date: str
    weight_kg: float


class WeightTrendOut(BaseModel):
    points: list[WeightTrendPointOut]
    change_kg: float | None
    target_weight_kg: float | None


class PersonaUpdate(BaseModel):
    coach_tone: AssistantStyleKey
    custom_instructions: str = Field(default="")

    @field_validator("custom_instructions", mode="before")
    @classmethod
    def trim_assistant_style_instructions(cls, instructions: Any) -> Any:
        if not isinstance(instructions, str):
            return instructions
        trimmed = instructions.strip()
        if len(trimmed) > MAX_ASSISTANT_STYLE_INSTRUCTIONS:
            raise ValueError(
                f"Instructions must be at most {MAX_ASSISTANT_STYLE_INSTRUCTIONS} characters"
            )
        return trimmed


class TrainingScheduleVersionOut(BaseModel):
    """One effective-dated version of the player's expected training weekdays."""

    schedule_id: str
    weekdays: list[int]
    timezone: str
    effective_from: str
    created_at: str


class ScheduledPauseOut(BaseModel):
    """A prospective pause; no reason is stored or returned."""

    pause_id: str
    starts_on: str
    ends_on: str
    created_at: str
    moved_to: str | None = None


class TrainingScheduleOut(BaseModel):
    """The current schedule, every version, and today's active pauses."""

    current: TrainingScheduleVersionOut | None = None
    versions: list[TrainingScheduleVersionOut] = []
    pauses: list[ScheduledPauseOut] = []


class TrainingStatusOut(BaseModel):
    """The player's Weekly streak, XP and rank, and Checkpoint progress."""

    weekly_streak: int
    week_start: str
    week_done: int
    week_target: int
    mayos_workouts: int
    next_checkpoint: int
    workouts_to_next: int
    longest_streak: int = 0
    this_week_done: bool = False
    week_paused: bool = False
    xp_total: int = 0
    rank: RankOut
    next_rank: RankOut | None = None
    xp_into_rank: int = 0
    xp_for_next_rank: int | None = None


class TrainingScheduleUpdateIn(BaseModel):
    """A player sets expected weekdays and timezone separately from program order."""

    weekdays: list[int]
    timezone: str = Field(min_length=1, max_length=64)
    effective_from: str | None = None


class TrainingScheduleSetOut(BaseModel):
    """The appended version and the schedule now current."""

    version: TrainingScheduleVersionOut
    current: TrainingScheduleVersionOut | None = None


class TrainingPauseIn(BaseModel):
    """A prospective pause body; only the bounds, never a reason."""

    starts_on: str = Field(min_length=1, max_length=10)
    ends_on: str = Field(min_length=1, max_length=10)


class TrainingPauseListOut(BaseModel):
    pauses: list[ScheduledPauseOut]


class TrainingPauseCreateOut(BaseModel):
    """The created pause and whether the assigned coach was notified."""

    pause: ScheduledPauseOut
    notice_sent: bool


class ProgramGenerateIn(BaseModel):
    rep_preference_override: str | None = None
    frequency_override: int | None = Field(default=None, ge=1, le=5)
    user_split_override: str | None = None


class ProgramDesignOfferAcceptIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weak_points: list[dict[str, str]] | None = None

    @field_validator("weak_points")
    @classmethod
    def validate_weak_point_answer(cls, value: list[dict[str, str]] | None):
        if value is None:
            return None
        return validate_weak_points(value)


class CoachProgramGenerateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    split_id: str = Field(default="auto", min_length=1, max_length=50)
    rep_preference_override: Literal["low", "balanced", "high"] = "balanced"
    frequency_override: int | None = Field(default=None, ge=1, le=5)
    cardio_days: int = Field(default=0, ge=0, le=5)
    cardio_minutes: int = Field(default=20, ge=1, le=600)
    cardio_type: CardioType = "none"
    cardio_custom_note: str | None = Field(default=None, max_length=MAX_PROGRAM_NOTES_LENGTH)

    @model_validator(mode="after")
    def validate_cardio(self) -> "CoachProgramGenerateIn":
        _validate_generation_cardio(self.cardio_days, self.cardio_type, self.cardio_custom_note)
        return self


class ProgramGenerationOptionsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: int = Field(ge=1, le=5)
    split_id: str = Field(min_length=1, max_length=50)
    rep_preference: Literal["low", "balanced", "high"]
    cardio_days: int = Field(default=0, ge=0, le=5)
    cardio_minutes: int = Field(default=20, ge=1, le=600)
    cardio_type: CardioType = "none"
    cardio_custom_note: str | None = Field(default=None, max_length=MAX_PROGRAM_NOTES_LENGTH)

    @model_validator(mode="after")
    def validate_cardio(self) -> "ProgramGenerationOptionsIn":
        _validate_generation_cardio(self.cardio_days, self.cardio_type, self.cardio_custom_note)
        if self.cardio_days > self.days:
            raise ValueError("Cardio days cannot exceed training days.")
        return self


def _validate_generation_cardio(
    cardio_days: int, cardio_type: str, custom_note: str | None
) -> None:
    if (cardio_type == "none") != (cardio_days == 0):
        raise ValueError("Choose cardio days for a cardio type, or select None.")
    if cardio_type == "custom" and (custom_note is None or not custom_note.strip()):
        raise ValueError("A custom cardio note is required.")
    if cardio_type != "custom" and custom_note is not None:
        raise ValueError("A custom cardio note requires the custom cardio type.")


class CoachProgramSplitOptionOut(BaseModel):
    split_id: str
    display_name: str


class CoachProgramSplitCatalogOut(BaseModel):
    options_by_days: dict[int, list[CoachProgramSplitOptionOut]]


class ProgramDraftInput(BaseModel):
    """Strict draft input that rejects all unknown fields."""

    model_config = ConfigDict(extra="forbid")


class ProgramDraftExerciseIn(ProgramDraftInput):
    exercise_id: str = Field(min_length=1, max_length=200)
    exercise_name: str = ""
    rationale: dict[str, Any] | None = None
    body_part: str | None = None
    equipment: str | None = None
    note: str | None = None
    video_url: str | None = None
    is_coach_exercise: bool = False
    slot_key: str | None = None
    warmup_sets: int = Field(default=MIN_RAMPED_WARMUP_SETS, ge=MIN_RAMPED_WARMUP_SETS, le=MAX_RAMPED_WARMUP_SETS)
    target_sets: int = DEFAULT_TARGET_SETS
    target_reps_min: int = Field(
        default=DEFAULT_TARGET_REPS_MIN,
        description=f"Lower rep bound, from {MIN_REPS} to {MAX_REPS}.",
    )
    target_reps_max: int = Field(
        default=DEFAULT_TARGET_REPS_MAX,
        description=f"Upper rep bound, from {MIN_REPS} to {MAX_REPS}.",
    )
    target_rir: float = Field(
        default=DEFAULT_TARGET_RIR,
        description=f"Target RIR, from {MIN_TARGET_RIR:g} to {MAX_TARGET_RIR:g}.",
    )
    rest_seconds: int = DEFAULT_EXERCISE_REST_SECONDS
    tempo: str | None = Field(default=None, max_length=MAX_TEMPO_LENGTH)
    notes: str | None = Field(default=None, max_length=MAX_PROGRAM_NOTES_LENGTH)
    load: ProgramLoadSchema | None = None
    set_groups: list[ProgramSetGroupSchema] = Field(default_factory=list)
    image_path: str | None = None
    gif_path: str | None = None
    suggested_substitutes: list[SuggestedSubstitute] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_group_loads(self) -> "ProgramDraftExerciseIn":
        validate_set_group_loads(self.set_groups)
        return self

    @model_validator(mode="before")
    @classmethod
    def normalize_legacy_target_rpe(cls, fields: Any) -> Any:
        if not isinstance(fields, dict):
            return fields
        normalized = dict(fields)
        if "target_rir" not in normalized and "target_rpe" in normalized:
            try:
                normalized["target_rir"] = 10 - float(normalized["target_rpe"])
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError("target_rpe must be numeric") from exc
        normalized.pop("target_rpe", None)
        return normalized


class ProgramDraftWarmupExerciseIn(ProgramDraftInput):
    exercise_id: str | None = None
    equipment: str | None = None
    exercise_name: str
    sets: int = Field(default=DEFAULT_WARMUP_MOVEMENT_SETS, ge=MIN_WARMUP_MOVEMENT_SETS, le=MAX_WARMUP_MOVEMENT_SETS)
    reps: int = Field(default=DEFAULT_WARMUP_MOVEMENT_REPS, ge=MIN_WARMUP_MOVEMENT_REPS, le=MAX_WARMUP_MOVEMENT_REPS)
    rest_seconds: int = DEFAULT_WARMUP_MOVEMENT_REST_SECONDS
    notes: str | None = Field(default=None, max_length=MAX_PROGRAM_NOTES_LENGTH)
    image_path: str | None = None
    gif_path: str | None = None


class ProgramDraftDayIn(ProgramDraftInput):

    day_name: str = Field(default="Day 1", min_length=1, max_length=100)
    day_order: int = Field(default=1, ge=1, le=MAX_PROGRAM_DAYS)
    week_order: int = Field(default=1, ge=1, le=MAX_PROGRAM_WEEKS)
    warmup_exercises: list[ProgramDraftWarmupExerciseIn] = Field(default_factory=list)
    exercises: list[ProgramDraftExerciseIn] = Field(default_factory=list)
    cardio: CardioPrescriptionSchema | str | None = None


class ProgramDraftWeekIn(ProgramDraftInput):
    week_name: str = Field(default=default_week_name(1), min_length=1, max_length=100)
    week_order: int = Field(default=1, ge=1, le=MAX_PROGRAM_WEEKS)
    days: list[ProgramDraftDayIn] = Field(
        default_factory=list,
        max_length=MAX_PROGRAM_DAYS,
    )


class CoachProgramDraftIn(ProgramDraftInput):
    program_name: str = Field(default="Custom program", min_length=1, max_length=120)
    split_type: str = "custom"
    weekly_frequency: int = Field(default=1, ge=1, le=MAX_PROGRAM_DAYS)
    instructions: str = ""
    program_rationale: dict[str, Any] | None = None
    days: list[ProgramDraftDayIn] = Field(
        default_factory=list,
        max_length=MAX_PROGRAM_DAYS * MAX_PROGRAM_WEEKS,
    )
    generation_options: ProgramGenerationOptionsIn | None = None
    weeks: list[ProgramDraftWeekIn] = Field(default_factory=list, max_length=MAX_PROGRAM_WEEKS)

    @model_validator(mode="before")
    @classmethod
    def strip_server_metadata(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        normalized = dict(value)
        for field_name in ("version", "published_by_coach_account_id"):
            normalized.pop(field_name, None)
        return normalized

    @model_validator(mode="after")
    def validate_implicit_week_days(self) -> "CoachProgramDraftIn":
        if not self.weeks and len(self.days) > MAX_PROGRAM_DAYS:
            raise ValueError(
                f"A program can have at most {MAX_PROGRAM_DAYS} training days per week."
            )
        return self


class CoachProgramApproveIn(BaseModel):
    expected_active_version: int = Field(ge=1)
    resolve_request_ids: list[str] = Field(default_factory=list)


class CoachProgramPublishIn(BaseModel):
    resolve_request_ids: list[str] = Field(default_factory=list)


class CoachProgramPublicationOut(PersistedProgramSchema):
    resolved_request_ids: list[str] = Field(default_factory=list)


class StoredProgramDraftDayOut(ProgramDraftDayIn):
    cardio: PersistedCardioPrescriptionSchema | str | None = None


class StoredProgramDraftWeekOut(ProgramDraftWeekIn):
    days: list[StoredProgramDraftDayOut] = Field(default_factory=list, max_length=MAX_PROGRAM_DAYS)


class StoredProgramDraftOut(CoachProgramDraftIn):
    """Read saved drafts and templates without applying new-write Cardio limits."""

    days: list[StoredProgramDraftDayOut] = Field(
        default_factory=list, max_length=MAX_PROGRAM_DAYS * MAX_PROGRAM_WEEKS,
    )
    weeks: list[StoredProgramDraftWeekOut] = Field(default_factory=list, max_length=MAX_PROGRAM_WEEKS)


class CoachProgramDraftOut(BaseModel):
    assignment_id: str
    draft: StoredProgramDraftOut
    source_template_id: str | None = None
    source_template_name: str | None = None
    created_at: str
    updated_at: str


MAX_PROGRAM_TEMPLATE_NAME_LENGTH = 120


def _trim_program_template_name(value: str) -> str:
    """Trims a template name and enforces the shared non-blank, length bound."""
    trimmed = value.strip()
    if not trimmed:
        raise ValueError("Enter a template name.")
    if len(trimmed) > MAX_PROGRAM_TEMPLATE_NAME_LENGTH:
        raise ValueError(
            f"A template name is at most {MAX_PROGRAM_TEMPLATE_NAME_LENGTH} characters."
        )
    return trimmed


class ProgramTemplateIn(ProgramDraftInput):
    """Create/replace payload for a Coach-owned Program template (ticket #305)."""

    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=MAX_PROGRAM_NOTES_LENGTH)
    program: CoachProgramDraftIn

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        return _trim_program_template_name(value)


class ProgramTemplateDuplicateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str | None) -> str | None:
        return None if value is None else _trim_program_template_name(value)


class ProgramTemplateOut(BaseModel):
    template_id: str
    name: str
    description: str | None = None
    program: StoredProgramDraftOut
    archived_at: str | None = None
    created_at: str
    updated_at: str


class ProgramTemplateListOut(BaseModel):
    templates: list[ProgramTemplateOut]


class ProgramTemplateAssignTargetIn(BaseModel):
    """One assignment to copy a template into, with its existing-draft decision."""

    model_config = ConfigDict(extra="forbid")

    assignment_id: str = Field(min_length=1, max_length=200)
    existing_draft: Literal["replace", "skip"] = "skip"


class ProgramTemplateAssignIn(BaseModel):
    """Bulk assignment payload: one independent Program draft per target."""

    model_config = ConfigDict(extra="forbid")

    targets: list[ProgramTemplateAssignTargetIn] = Field(min_length=1, max_length=200)


class ProgramTemplateAssignResultOut(BaseModel):
    """Per-player outcome of a bulk template assignment (partial failures allowed)."""

    assignment_id: str
    status: Literal["assigned", "replaced", "skipped", "rejected"]
    source_template_id: str | None = None
    source_template_name: str | None = None
    draft: CoachProgramDraftOut | None = None
    message_code: str | None = None
    message_fallback: str | None = None


class ProgramTemplateAssignOut(BaseModel):
    results: list[ProgramTemplateAssignResultOut]


class ProgramTemplatePublishAllIn(BaseModel):
    """Assignment ids whose Program drafts a 'Publish all' publishes."""

    model_config = ConfigDict(extra="forbid")

    assignment_ids: list[str] = Field(min_length=1, max_length=200)


class ProgramTemplatePublishAllResultOut(BaseModel):
    """Per-player outcome of a 'Publish all' (success, validation, or rejection)."""

    assignment_id: str
    status: Literal["published", "invalid", "no_draft", "rejected"]
    version: int | None = None
    resolved_request_ids: list[str] = Field(default_factory=list)
    resolved_request_count: int = 0
    errors: list[dict[str, Any]] = Field(default_factory=list)
    message_code: str | None = None
    message_fallback: str | None = None


class ProgramTemplatePublishAllOut(BaseModel):
    results: list[ProgramTemplatePublishAllResultOut]

class ProgramTemplateNoteIn(ProgramDraftInput):
    """One reviewed free-text item copied from a player's program (#307).

    The location is identified by the source's stable week/day order and the
    item's position when needed, so the server can rebuild the exact copy
    without trusting any client-supplied program shape. Instructions are global;
    cardio is identified by week/day; exercise and warm-up notes also use an
    item index.
    """

    week_order: int | None = Field(default=None, ge=1, le=MAX_PROGRAM_WEEKS)
    day_order: int | None = Field(default=None, ge=1, le=MAX_PROGRAM_DAYS)
    field: Literal[
        "program_instructions", "day_cardio", "exercise_notes", "warmup_note"
    ]
    item_index: int | None = Field(default=None, ge=0)
    value: str | None = Field(default=None, max_length=MAX_PROGRAM_NOTES_LENGTH)

    @model_validator(mode="after")
    def _validate_review_location(self) -> "ProgramTemplateNoteIn":
        has_week_day = self.week_order is not None and self.day_order is not None
        has_item = self.item_index is not None
        if self.field == "program_instructions":
            valid_location = (
                self.week_order is None and self.day_order is None and not has_item
            )
        elif self.field == "day_cardio":
            valid_location = has_week_day and not has_item
        else:
            valid_location = has_week_day and has_item
        if not valid_location:
            raise ValueError("Reviewed text item has an invalid source location.")
        return self


class ProgramSaveAsTemplateIn(ProgramDraftInput):
    """Save-as-template payload: the coach's name plus reviewed note decisions.

    Only the program structure and these explicit note decisions are copied; a
    note absent from ``notes`` is dropped, so nothing identifying is ever
    silently carried over.
    """

    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=MAX_PROGRAM_NOTES_LENGTH)
    notes: list[ProgramTemplateNoteIn] = Field(default_factory=list)
    expected_source_revision: str | None = Field(default=None, max_length=100)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        return _trim_program_template_name(value)


class ProgramImportDraftRowIn(BaseModel):
    """One Coach-confirmed canonical row sent back without its file or raw cells."""

    model_config = ConfigDict(extra="forbid")

    source_row: int = Field(ge=1)
    week_order: int = Field(default=1, ge=1, le=MAX_PROGRAM_WEEKS)
    day: Any
    day_name: Any = None
    order: Any
    exercise_name: str
    exercise_id: str = Field(min_length=1, max_length=200)
    sets: Any
    reps_min: Any
    reps_max: Any
    target_rir: Any
    rest_seconds: Any
    tempo: Any = None
    notes: Any = None
    load: ProgramLoadSchema | None = None
    group: Any = None
    cardio: CardioPrescriptionSchema | None = None


class ProgramImportCreateIn(BaseModel):
    """Coach-confirmed import rows; the uploaded file is not retained between steps."""

    model_config = ConfigDict(extra="forbid")

    program_name: str | None = Field(default=None, max_length=120)
    rows: list[ProgramImportDraftRowIn] = Field(min_length=1, max_length=MAX_PROGRAM_IMPORT_ROWS)


class CoachActiveProgramExerciseOut(PersistedProgramExerciseSchema):
    """Coach-only Exercise library labels resolved when the response is built."""

    primary_muscle: str | None = None
    primary_action: str | None = None
    equipment_category: str | None = None
    load_type: str | None = None
    coach_equipment: str | None = None


class CoachActiveProgramDayOut(PersistedProgramDaySchema):
    exercises: list[CoachActiveProgramExerciseOut] = Field(
        min_length=1,
        max_length=MAX_EXERCISES_PER_DAY,
    )


class CoachActiveProgramWeekOut(PersistedProgramWeekSchema):
    days: list[CoachActiveProgramDayOut]


class CoachActiveProgramDetailsOut(BaseModel):
    """Active Training program content without account identity fields."""

    program_name: str
    split_type: str
    weekly_frequency: int
    instructions: str
    days: list[CoachActiveProgramDayOut]
    weeks: list[CoachActiveProgramWeekOut] = Field(default_factory=list)
    current_week: int = 1
    week_count: int = 1
    version: int | None = None
    provenance: Literal["automatic", "coach"]
    source_template_id: str | None = None
    source_template_name: str | None = None
    active_since: str | None = None


class CardioWalkOut(BaseModel):
    speed_kmh: float
    incline_pct: float


class CoachCardioSuggestionOut(BaseModel):
    """A different fat-loss walk for the Coach to use or put off (#1337)."""

    program_version: int
    from_step: int
    to_step: int
    reason: str
    before: CardioWalkOut
    now: CardioWalkOut


class CoachCardioSuggestionIn(BaseModel):
    """The Coach's answer, with what they saw so an old answer can't apply."""

    use: bool
    program_version: int = Field(ge=1)
    to_step: int = Field(ge=1, le=5)


class CoachActiveProgramOut(BaseModel):
    """The active program and pending Program draft state for one assignment."""

    program: CoachActiveProgramDetailsOut | None = None
    has_draft: bool
    cardio_suggestion: CoachCardioSuggestionOut | None = None
    weak_points: list[dict[str, str]] | None = None
    focus_muscles: list[dict[str, Any]] = Field(default_factory=list)


class CoachExerciseCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    body_part: str | None = Field(default=None, max_length=80)
    equipment: str | None = Field(default=None, max_length=80)
    note: str | None = Field(default=None, max_length=1000)
    video_url: str | None = Field(default=None, max_length=2048)

    @field_validator("name", "body_part", "equipment", "note", "video_url", mode="before")
    @classmethod
    def trim_text(cls, value: Any) -> Any:
        if isinstance(value, str):
            clean = value.strip()
            return clean or None
        return value

    @field_validator("video_url")
    @classmethod
    def require_https_video_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            parsed = urlsplit(value)
            valid = parsed.scheme == "https" and bool(parsed.hostname)
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("Video link must use https.")
        return value


class CoachExerciseOut(BaseModel):
    id: str
    name: str
    primary_muscle: str | None = None
    primary_action: str | None = None
    secondary_actions: list[str] = Field(default_factory=list)
    body_part: str | None = None
    equipment: str | None = None
    equipment_category: str = "Other"
    load_type: str | None = None
    note: str | None = None
    video_url: str | None = None
    image_path: str | None = None
    gif_path: str | None = None
    is_coach_exercise: bool = True


class CoachExerciseSearchOut(BaseModel):
    exercises: list[CoachExerciseOut]


class ProgramSubstitutionIn(BaseModel):
    """One permanent slot swap in the player's active program."""

    day_name: str = Field(min_length=1, max_length=100)
    week_order: int | None = Field(default=None, ge=1, le=MAX_PROGRAM_WEEKS)
    day_order: int | None = Field(default=None, ge=1, le=MAX_PROGRAM_DAYS)
    exercise_id: str = Field(min_length=1, max_length=200)
    replacement_exercise_id: str = Field(min_length=1, max_length=200)
    all_occurrences: bool = False
    expected_active_version: int | None = Field(default=None, ge=1)


class ProgramSubstitutionUndoIn(BaseModel):
    restore_version: int = Field(ge=1)
    expected_active_version: int = Field(ge=1)


class ProgramEditExerciseIn(BaseModel):
    source_index: int
    exercise_id: str = Field(min_length=1, max_length=200)
    target_sets: int
    show_all_equipment: bool = False


class ProgramEditIn(BaseModel):
    """One complete ordered working-set list for a player-owned day."""

    model_config = ConfigDict(extra="forbid")

    day_name: str = Field(min_length=1, max_length=100)
    week_order: int | None = Field(default=None, ge=1, le=MAX_PROGRAM_WEEKS)
    day_order: int | None = Field(default=None, ge=1, le=MAX_PROGRAM_DAYS)
    expected_active_version: int = Field(ge=1)
    preview: bool = False
    exercises: list[ProgramEditExerciseIn] = Field(max_length=MAX_EXERCISES_PER_DAY + 1)


class SuggestedSubstituteOut(SuggestedSubstitute):
    """A suggested substitute plus read-time library labels; never stored (#803)."""

    primary_muscle: str | None = None
    equipment: str | None = None
    image_path: str | None = None


class FocusExtraReasonOut(BaseModel):
    en: str
    ar: str


class FocusExtraOut(BaseModel):
    """Why a Focus extra is on its day; derived at read time, never stored (#550)."""

    muscle: str
    kind: Literal["weekly_session", "sets"]
    reason: FocusExtraReasonOut


class SwapProgramExerciseOut(PersistedProgramExerciseSchema):
    """A Player prescription whose alternatives keep their labels (#1093)."""

    suggested_substitutes: list[SuggestedSubstituteOut] = Field(default_factory=list)
    focus_extra: FocusExtraOut | None = Field(
        default=None, exclude_if=lambda value: value is None,
        description="Present only on a Focus extra",
    )


class StretchOut(BaseModel):
    """A finishing stretch; the app holds its name and steps."""

    muscle: str
    image_path: str | None = None
    seconds: int
    per_side: bool


class SwapProgramDayOut(PersistedProgramDaySchema):
    #: Finish a Hybrid workout (#1339); left out for Gym or when none is safe today.
    stretches: list[StretchOut] = Field(default_factory=list, exclude_if=lambda value: not value)
    exercises: list[SwapProgramExerciseOut] = Field(
        min_length=1,
        max_length=MAX_EXERCISES_PER_DAY,
    )


class SwapProgramWeekOut(PersistedProgramWeekSchema):
    days: list[SwapProgramDayOut]


class ActiveProgramExerciseOut(SwapProgramExerciseOut):
    """A Player prescription plus read-time labels; never stored (#534)."""

    notes_are_technique: bool = Field(
        default=False, description="Notes equal the catalog technique; the logger card hides them"
    )


class ActiveProgramDayOut(PersistedProgramDaySchema):
    stretches: list[StretchOut] = Field(default_factory=list, exclude_if=lambda value: not value)
    exercises: list[ActiveProgramExerciseOut] = Field(
        min_length=1,
        max_length=MAX_EXERCISES_PER_DAY,
    )


class ActiveProgramWeekOut(PersistedProgramWeekSchema):
    days: list[ActiveProgramDayOut]


class CardioStepChangeOut(BaseModel):
    """The last change MAYOS made to the walk, until the Player does it once."""

    id: int
    from_step: int
    to_step: int
    reason: str
    before: CardioWalkOut
    now: CardioWalkOut


class CardioStepOut(BaseModel):
    step: int
    ask_start: bool
    change: CardioStepChangeOut | None = None


class CardioStartIn(BaseModel):
    feel: StartFeel


class CardioKeepOldIn(BaseModel):
    change_id: int = Field(ge=1)


class TrainedProgramDayOut(BaseModel):
    """One program day the Player trained; undated for a multi-week program (#1360)."""

    week_order: int
    day_order: int
    performed_date: str | None = None


class ProgramPositionOut(BaseModel):
    """The Player's place in a program, sent with every program the app shows."""

    current_week: int = 1
    week_count: int = 1
    next_day_order: int = 1
    final_week_completed: bool = False
    trained_days: list[TrainedProgramDayOut] = Field(default_factory=list)
    #: The fat-loss walk's step (#1337); null when this Program has no such walk.
    cardio_step: CardioStepOut | None = None
    #: "hybrid" for a Program built as Hybrid (#1380); left out for Gym and while Hybrid is off.
    training_style: str | None = Field(default=None, exclude_if=lambda value: value is None)


class ActiveProgramOut(ProgramPositionOut, PersistedProgramSchema):
    """An active program plus the server's current Program-authority decision."""

    days: list[ActiveProgramDayOut]
    weeks: list[ActiveProgramWeekOut] = Field(default_factory=list, max_length=MAX_PROGRAM_WEEKS)
    player_controls_program: bool
    offer_design_regeneration: bool = False
    regeneration_offer_reason: str | None = None
    #: Sent once, by the rebuild that first adds a Focus extra on an opposite day (#550).
    focus_cross_day_explanation: dict[str, str] | None = None


class ProgramRepeatIn(BaseModel):
    expected_active_version: int = Field(ge=1)


class ProgramSubstitutionOut(ProgramPositionOut, PersistedProgramSchema):
    days: list[SwapProgramDayOut]
    weeks: list[SwapProgramWeekOut] = Field(default_factory=list, max_length=MAX_PROGRAM_WEEKS)
    previous_version: int
    player_controls_program: bool


class ProgramEditOut(ProgramPositionOut, PersistedProgramSchema):
    days: list[SwapProgramDayOut]
    weeks: list[SwapProgramWeekOut] = Field(default_factory=list, max_length=MAX_PROGRAM_WEEKS)
    previous_version: int
    player_controls_program: bool
    volume_warnings: list[dict[str, Any]] = Field(default_factory=list)


class PlayerProgramRequestIn(BaseModel):
    """A player's request against their coach-controlled program; the identity is the JWT."""

    kind: Literal["exercise_substitution", "split_change"]
    day_name: str | None = Field(default=None, max_length=80)
    week_order: int | None = Field(default=None, ge=1, le=MAX_PROGRAM_WEEKS)
    day_order: int | None = Field(default=None, ge=1, le=MAX_PROGRAM_DAYS)
    exercise_id: str | None = Field(default=None, max_length=120)
    replacement_exercise_id: str | None = Field(default=None, max_length=120)
    desired_weekly_frequency: int | None = Field(default=None, ge=1, le=5)
    desired_split_preference: str | None = Field(default=None, max_length=200)
    reason: str = Field(min_length=1, max_length=500)


class ProgramRequestOut(BaseModel):
    """An Assignment request; Food swaps pin their Nutrition target in food_swap."""

    request_id: str
    assignment_id: str
    kind: str
    program_version: int | None = None
    food_swap: dict[str, Any] | None = None
    day_name: str | None = None
    week_order: int | None = Field(default=None, ge=1, le=MAX_PROGRAM_WEEKS)
    day_order: int | None = None
    exercise_id: str | None = None
    exercise_name: str | None = None
    replacement_exercise_id: str | None = None
    replacement_exercise_name: str | None = None
    desired_weekly_frequency: int | None = None
    desired_split_preference: str | None = None
    reason: str
    status: str
    response: str | None = None
    created_at: str
    resolved_at: str | None = None
    resolved_by: str | None = None


class PlayerProgramRequestListOut(BaseModel):
    requests: list[ProgramRequestOut]


class CoachProgramRequestListOut(BaseModel):
    requests: list[ProgramRequestOut]


class CoachCrossRosterProgramRequestOut(ProgramRequestOut):
    """One request across the coach's roster: the per-assignment fields plus the player.

    ``assignment_id`` is already part of ``ProgramRequestOut``, so the client can
    apply or decline through the existing per-assignment endpoints directly.
    """

    player_username: str


class CoachCrossRosterProgramRequestListOut(BaseModel):
    requests: list[CoachCrossRosterProgramRequestOut]


class ProgramRequestDeclineIn(BaseModel):
    response: str = Field(min_length=1, max_length=500)


class WorkoutSetIn(BaseModel):
    weight_kg: float = Field(ge=0.0, le=500.0)
    reps: int = Field(ge=0, le=50)
    #: Optional effort (#111): absent means "not rated". RPE 5.0-10.0 is RIR 5-0.
    rpe: float | None = Field(default=None, ge=5.0, le=10.0)
    is_warmup: bool = False


class ExerciseSetsIn(BaseModel):
    exercise: ProgramExerciseSchema
    sets: list[WorkoutSetIn] = Field(min_length=1)


class WarmupMovementSetIn(BaseModel):
    weight_kg: float | None = Field(
        default=None, ge=0.0, le=500.0, allow_inf_nan=False
    )
    reps: int = Field(ge=1, le=50)


class WarmupMovementIn(BaseModel):
    exercise_id: str | None = Field(default=None, min_length=1, max_length=64)
    equipment: str | None = Field(default=None, max_length=80)
    exercise_name: str = Field(min_length=1, max_length=120)
    sets: list[WarmupMovementSetIn] = Field(min_length=1, max_length=10)


class CardioIn(BaseModel):
    machine: str = Field(pattern="^(treadmill|stairmaster|bike|elliptical|rower|outdoor_walk_run|other)$")
    minutes: int = Field(ge=1, le=600)
    speed_kmh: float | None = Field(default=None, ge=0.1, le=40, allow_inf_nan=False)
    incline_pct: float | None = Field(default=None, ge=-10, le=40, allow_inf_nan=False)
    level: float | None = Field(default=None, ge=1, le=100, allow_inf_nan=False)
    watts: float | None = Field(default=None, ge=1, le=2500, allow_inf_nan=False)
    distance_m: float | None = Field(default=None, ge=1, le=100000, allow_inf_nan=False)


class SessionCommitIn(BaseModel):
    duration_seconds: int | None = None
    started_at: str | None = Field(default=None, max_length=64)
    day_order: int = Field(ge=1, le=5)
    week_order: int = Field(default=1, ge=1, le=MAX_PROGRAM_WEEKS)
    readiness: int = Field(ge=1, le=5)
    session_notes: str = Field(default="", max_length=2000)
    sets: list[ExerciseSetsIn] = Field(min_length=1)
    warmup_movements: list[WarmupMovementIn] = Field(default_factory=list)
    cardio: list[CardioIn] | None = Field(default=None, max_length=20)
    #: How the cardio felt (#1337). Older apps don't send it.
    cardio_feel: CardioFeel | None = None

    @field_validator("duration_seconds", mode="before")
    @classmethod
    def _normalize_duration(cls, value: Any) -> Any:
        if value is None:
            return None
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not 1 <= value <= 86400
        ):
            return None
        return value

    @field_validator("cardio", mode="before")
    @classmethod
    def _normalize_legacy_cardio(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        text = str(value.get("prescription") or "").lower()
        machine = "treadmill" if "treadmill" in text or "incline" in text else "other"
        return [{"machine": machine, **value}]

    # Offline-sync contract (ADR 020/033). When ``client_session_id`` is absent
    # the request keeps the legacy online-only behaviour; when present the
    # performed date/timezone, captured program version, and capture instant are
    # required and validated by the service.
    client_session_id: str | None = Field(default=None, max_length=64)
    performed_date: str | None = Field(default=None, max_length=10)
    performed_timezone: str | None = Field(default=None, max_length=64)
    program_version: int | None = Field(default=None, ge=0)
    captured_at: str | None = Field(default=None, max_length=64)
    captured_offline: bool = False

    @model_validator(mode="after")
    def _sync_fields_require_client_session_id(self) -> "SessionCommitIn":
        if self.client_session_id is None and (
            self.started_at is not None
            or self.performed_date is not None
            or self.performed_timezone is not None
            or self.program_version is not None
            or self.captured_at is not None
            or self.captured_offline
        ):
            raise ValueError(
                "workout timing and sync fields require client_session_id."
            )
        return self


class SessionPerformedDateCorrectIn(BaseModel):
    """A requested performed-date correction for one committed session (ADR 035)."""

    performed_date: str = Field(max_length=10)


class WorkoutSyncFailureIn(BaseModel):
    reason_code: WorkoutSyncFailureReason
    attempt: int = Field(ge=1, le=PROPERTY_TYPES["attempt"].maximum)


class SessionPerformedDateCorrectOut(BaseModel):
    """The result of a performed-date correction; ``changed`` is false for a no-op."""

    session_id: str
    session_date: str
    previous_date: str | None = None
    edited_at: str | None = None
    changed: bool
    corrections: list[PerformedDateCorrectionOut] = []


class BaselineSetOut(BaseModel):
    """One previous-performance set, in logged order (#122).

    Effort is RIR at the display boundary (``10 - RPE``); null when the set is
    unrated (#111).
    """

    weight_kg: float
    reps: int
    rir: float | None = None


class BaselineLastSessionOut(BaseModel):
    """The latest previous-performance session for one exercise (#122)."""

    performed_date: str
    sets: list[BaselineSetOut]


class BaselineOut(BaseModel):
    """One exercise's baseline: the aggregates a device freezes for live record checks."""

    exercise_id: str
    sessions_logged: int = Field(ge=0)
    performance_sessions_logged: int = Field(default=0, ge=0)
    max_weight_kg: float | None = None
    best_e1rm_kg: float | None = None
    best_zero_load_reps: int | None = Field(default=None, ge=1)
    last_session: BaselineLastSessionOut


class BaselinesOut(BaseModel):
    """``GET /workouts/baselines``: previous performance and strict record aggregates."""

    baselines: list[BaselineOut]


CHAT_MESSAGE_MAX_CHARS = 400


class ChatImageIn(BaseModel):
    """One in-memory chat photo (#901). The bytes are never stored anywhere."""

    media_type: str = Field(max_length=40)
    # A hard parse-time bound (base64 of ~2 MB is ~2.7 MB); the route checks the
    # exact limits and answers with the fixed messages.
    data: str = Field(max_length=3_000_000)


class ChatMessageIn(BaseModel):
    content: str = Field(default="", max_length=CHAT_MESSAGE_MAX_CHARS)
    # The format (count, media type, base64, size, magic bytes) is validated on
    # the route so every rejection carries one fixed message (#901).
    images: list[ChatImageIn] = Field(default_factory=list, max_length=10)
    # Sent by apps that can show "Saved · Undo" (#1341). Without it a fact is
    # only ever saved after a yes, so nothing is saved unseen.
    fact_updates: bool = False

    @model_validator(mode="after")
    def _content_is_required_without_images(self) -> "ChatMessageIn":
        if not self.content and not self.images:
            raise ValueError("Message content is required.")
        return self


class ChatProgramEditDecisionIn(BaseModel):
    preview_id: str = Field(min_length=1, max_length=64)
    confirm: bool
    include_optional: list[str] = Field(default_factory=list, max_length=10)


class AssistantPreferenceUpdateIn(BaseModel):
    text: str = Field(min_length=1, max_length=200)


class AssistantPreferenceOut(BaseModel):
    id: str
    text: str
    created_at: str
    updated_at: str


class PlayerFactUpdateIn(BaseModel):
    text: str = Field(min_length=1, max_length=200)


class FactUpdateDecisionIn(BaseModel):
    decision: Literal["yes", "no", "undo"]


class FactMealNoteOut(BaseModel):
    """What a yes to a food allergy does, or did, to the meals (#1377)."""

    en: str
    ar: str
    tone: Literal["info", "done", "warn"]
    link: Literal["see", "open"] | None = None


class FactUpdateOut(BaseModel):
    """One line under a reply: a fact chat saved, or asks about (#1341)."""

    id: str
    text: str
    previous_text: str | None = None
    state: Literal["asked", "saved", "undone", "declined"]
    meals: FactMealNoteOut | None = None


class FactSettingsIn(BaseModel):
    auto_save: bool


class FactSettingsOut(BaseModel):
    #: False while the server has automatic saving switched off for everyone.
    available: bool
    auto_save: bool


class PlayerFactOut(BaseModel):
    id: str
    text: str
    created_at: str
    updated_at: str


class PhysiqueNoteOut(BaseModel):
    """A text note from a physique photo rating (#1025); the photo is never kept."""
    id: str
    created_at: str
    body_parts: str
    good: str
    next_focus: str
    rating: str | None = None
    body_fat_range: str | None = None


class PlayerToneIn(BaseModel):
    """How the Player wants the assistant to talk (#899); None leaves that part to chat."""

    dialect: Literal["egyptian", "msa", "franco", "english"] | None = None
    register: Literal["street", "friendly", "formal"] | None = None


class PlayerToneOut(PlayerToneIn):
    pass


class ChatMessageOut(BaseModel):
    response_content: str
    program_updated: bool


LiftName = Literal["bench_press", "squat", "deadlift"]
LevelName = Literal["beginner", "intermediate", "advanced"]


class LevelResultOut(BaseModel):
    """A level and why, as codes (#1289). No cut-offs and nothing about how far away one is."""

    level: LevelName
    reason: str
    reason_lifts: list[LiftName] = []
    easier_start: bool = False
    lifts_could_raise: bool = False


class LevelOut(BaseModel):
    """`GET /profile/level`, and what an assigned Coach sees."""

    check_enabled: bool
    level: LevelName
    source: Literal["check", "chosen", "training_years"]
    training_experience: str | None = None
    answers: dict[str, Any] = {}
    lifts_could_raise: bool = False
    easier_levels: list[LevelName] = []
    easier_start_active: bool = False


class LevelChoiceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: LevelName


class LevelChoiceOut(LevelOut):
    regeneration_offer_created: bool = False


class LevelCheckIn(BaseModel):
    """Every answer given so far; the server says what to ask next."""

    model_config = ConfigDict(extra="forbid")

    level_training_time: str | None = None
    level_training_now: str | None = None
    level_progress: str | None = None
    #: Send ``null`` to skip the lifts; leave it out while they are unanswered.
    level_lifts: dict[str, Any] | None = None
    confirmed_lifts: list[LiftName] = []


class LevelCheckOut(BaseModel):
    status: Literal["question", "confirm_lifts", "saved"]
    questions: list[str] = []
    next_question: str | None = None
    confirm_lifts: list[LiftName] = []
    result: LevelResultOut | None = None
    regeneration_offer_created: bool = False
    player_controls_program: bool | None = None


class IntakeAnswerIn(BaseModel):
    """One named onboarding answer; validation is the service's (field-specific)."""

    value: Any
    #: Level lifts the Player said are right after "Is this right?" (#1289).
    confirmed_lifts: list[LiftName] = []


class StructuredMessageOut(BaseModel):
    """Stable client-rendered copy plus its unchanged English fallback."""

    message_code: str | None = None
    message_params: dict[str, Any] = Field(default_factory=dict)
    message_fallback: str | None = None


class IntakeFieldOut(BaseModel):
    """One named onboarding decision: contract, current answer, and prefill marker."""

    name: str
    type: str
    required: bool
    allowed_values: list[str] = []
    minimum: float | None = None
    maximum: float | None = None
    minimum_length: int | None = None
    maximum_length: int | None = None
    profile_field: str
    explanation: str | None = None
    explanation_message: StructuredMessageOut | None = None
    hint: str | None = None
    hint_message: StructuredMessageOut | None = None
    examples: list[str] = []
    example_messages: list[StructuredMessageOut | None] = []
    option_descriptions: dict[str, str] = {}
    option_description_messages: dict[str, StructuredMessageOut | None] = {}
    answer: Any | None = None
    prefilled: bool = False
    answered: bool = False
    updated_at: str | None = None


class IntakeProgressOut(BaseModel):
    """Resume progress over the required decisions."""

    answered_required: int
    required_total: int
    answered: int
    total_fields: int
    next_unanswered: str | None = None


class IntakeProgramOut(BaseModel):
    """The stored first-program result, returned once the intake is confirmed."""

    program_name: str | None = None
    weekly_frequency: int | None = None
    program_message: str | None = None
    program_message_metadata: StructuredMessageOut | None = None


class IntakeOut(BaseModel):
    """`GET /onboarding/intake` and the answer endpoints' updated read-back."""

    status: str
    disclosure_acknowledged: bool
    fields: list[IntakeFieldOut]
    suggested_weak_points: list[str] = []
    suggested_movement_restrictions: list[str] = []
    movement_restrictions: list[str] = []
    profile_rebuild_fields: list[str] = []
    progress: IntakeProgressOut
    program: IntakeProgramOut | None = None
    #: The level exam's result once its questions are answered (#1289).
    level_result: LevelResultOut | None = None


class IntakeConfirmIn(BaseModel):
    movement_restrictions: list[str] = []
    #: The app's display language; the injury follow-up in chat uses it (#1038).
    language: Literal["en", "ar"] | None = None

    @field_validator("movement_restrictions")
    @classmethod
    def _validate_movement_restrictions(cls, value: list[str]) -> list[str]:
        return validate_movement_restrictions(value)


class IntakeConfirmOut(BaseModel):
    """`POST /onboarding/intake/confirm`: the confirmed first-program result."""

    status: str
    program_name: str | None = None
    weekly_frequency: int | None = None
    program_message: str | None = None
    program_message_metadata: StructuredMessageOut | None = None
    fields: list[IntakeFieldOut] = []
    #: True when chat holds the first injury follow-up question: the app opens chat (#1038).
    injury_followup: bool = False
    #: The one-time XP for finishing setup (#1359); 0 when no program was made.
    xp_awarded: int = 0


class TrainingPauseStatusOut(BaseModel):
    """`GET /injury-followup/status`: training paused on doctor's orders (#1038)."""

    training_paused: bool = False
    area: str | None = None


class HealthOut(BaseModel):
    status: str
    commit: str = "unknown"
    details: dict[str, Any] = {}
