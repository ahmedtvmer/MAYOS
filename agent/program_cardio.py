"""Coach-selected cardio notes for generated Training programs."""

from collections.abc import Mapping
from dataclasses import dataclass
from itertools import combinations
import re
from typing import Any, Literal

from agent.ProgramState import CardioPrescriptionSchema, CustomDayPlan, ProgramDaySchema
from agent.program_blueprints import (
    FAT_LOSS_CARDIO_BODYWEIGHT_NOTE,
    FAT_LOSS_CARDIO_NOTE,
    is_fat_loss_goal,
)
from core.cardio_steps import step_settings
from core.intake_choices import fat_loss_cardio_minutes
from core.training_style import hybrid_cardio_days
from utils.equipment_access import BODYWEIGHT_ONLY, map_equipment_access

CardioType = Literal["none", "steady", "intervals", "custom"]


@dataclass(frozen=True)
class CoachCardioOptions:
    days: int
    minutes: int
    cardio_type: CardioType
    custom_note: str | None = None
    display_language: str = "en"


_LEG_SLOT_KEYS = frozenset(
    {
        "quad_compound",
        "quad_lunge",
        "quad_iso",
        "ham_curl",
        "ham_hinge",
        "glute_thrust",
        "glute_iso",
        "adductors",
    }
)
_LEG_DAY_NAME = re.compile(r"\b(?:legs?|lower|posterior|anterior)\b", re.IGNORECASE)


def select_cardio_day_indices(
    split_days: list[CustomDayPlan], cardio_days: int, *, avoid_leg_days: bool
) -> tuple[int, ...]:
    """Choose evenly spaced training days, off leg days first when asked to."""
    if cardio_days == 0:
        return ()
    day_count = len(split_days)
    targets = [
        int((index + 0.5) * day_count / cardio_days)
        for index in range(cardio_days)
    ]
    leg_days = tuple(is_leg_day(day) for day in split_days)

    def score(indices: tuple[int, ...]) -> tuple[int, int, int, tuple[int, ...]]:
        leg_count = (
            sum(leg_days[index] for index in indices)
            if avoid_leg_days
            else 0
        )
        distance = sum(abs(index - target) for index, target in zip(indices, targets))
        gaps = [right - left for left, right in zip(indices, indices[1:])]
        spread = max(gaps, default=0) - min(gaps, default=0)
        return leg_count, distance, spread, indices

    return min(combinations(range(day_count), cardio_days), key=score)


def build_cardio_note(options: CoachCardioOptions) -> str | None:
    if options.cardio_type == "none":
        return None
    if options.cardio_type == "custom":
        if options.custom_note is None or not options.custom_note.strip():
            raise ValueError("A custom cardio note is required.")
        return options.custom_note
    if options.display_language == "ar":
        if options.cardio_type == "steady":
            return (
                f"تمارين لياقة مستمرة: {options.minutes} دقيقة بوتيرة مريحة تسمح بالمحادثة."
            )
        return (
            f"تمارين متقطعة: {options.minutes} دقيقة؛ 30 ثانية بشدة عالية / 90 ثانية بوتيرة سهلة."
        )
    if options.cardio_type == "steady":
        return f"Steady cardio: {options.minutes} min at an easy, conversational pace."
    return f"Intervals: {options.minutes} min, 30 s hard / 90 s easy."


def apply_coach_cardio(
    program_days: list[ProgramDaySchema],
    split_days: list[CustomDayPlan],
    options: CoachCardioOptions,
) -> None:
    note = build_cardio_note(options)
    selected = set(
        select_cardio_day_indices(
            split_days, options.days, avoid_leg_days=options.cardio_type == "intervals"
        )
    )
    for index, day in enumerate(program_days):
        day.cardio = note if index in selected else None


def apply_program_cardio(
    program_days: list[ProgramDaySchema],
    split_days: list[CustomDayPlan],
    profile: Mapping[str, Any],
    options: CoachCardioOptions | None,
    walk_step: int | None = None,
) -> list[dict[str, str]]:
    adjustments: list[dict[str, str]] = []
    fat_loss = is_fat_loss_goal(profile.get("current_goal"), profile.get("long_term_goal"))
    # A Coach's cardio options replace the Player's own Training style.
    hybrid_days = hybrid_cardio_days(profile) if options is None else None
    if fat_loss or hybrid_days is not None:
        cardio = (
            FAT_LOSS_CARDIO_BODYWEIGHT_NOTE
            if map_equipment_access(profile.get("equipment_access")) == BODYWEIGHT_ONLY
            else FAT_LOSS_CARDIO_NOTE
        )
        if walk_step is not None and cardio is FAT_LOSS_CARDIO_NOTE:
            cardio = {**cardio, **step_settings(walk_step)}
        restrictions = set(profile.get("movement_restrictions") or ()) & {
            "Knee flexion", "Loaded knee extension", "Deep hip flexion"
        }
        if restrictions:
            cardio = FAT_LOSS_CARDIO_BODYWEIGHT_NOTE
            adjustments = [
                {"restriction": restriction, "reason": "incline_modality_removed"}
                for restriction in sorted(restrictions)
            ]
        # Cardio fits a short session: 30 min -> 10, 45 -> 15, else 25 (#1037).
        cardio = {**cardio, "minutes": fat_loss_cardio_minutes(profile.get("session_minutes"))}
        selected = set(range(len(program_days))) if fat_loss else set(
            select_cardio_day_indices(
                split_days, min(hybrid_days, len(split_days)), avoid_leg_days=True
            )
        )
        # Hybrid means exactly these days, so a split's own light cardio notes go.
        for index, day in enumerate(program_days):
            day.cardio = (
                CardioPrescriptionSchema.model_validate(cardio) if index in selected else None
            )
    if options is not None:
        apply_coach_cardio(program_days, split_days, options)
    return adjustments


def is_leg_day(day: CustomDayPlan) -> bool:
    if _LEG_SLOT_KEYS.intersection(day.target_slots):
        return True
    return bool(_LEG_DAY_NAME.search(day.day_name))
