"""Fixed intake choices and what each one does (#1037).

Every intake question is a closed choice. This module is the single place that
says what a stored choice means for the Program, Nutrition and recovery, so no
rule reads these answers by keyword. Older accounts keep their free-text
answers; the callers fall back to the keyword readers for those.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

GOAL_LOSE_FAT = "lose_fat"
GOAL_BUILD_MUSCLE = "build_muscle"
GOAL_STAY_FIT = "stay_fit"
GOAL_CHOICES = (GOAL_LOSE_FAT, GOAL_BUILD_MUSCLE, GOAL_STAY_FIT)
GOAL_DIRECTIONS: dict[str, Literal["lose", "gain", "maintain"]] = {
    GOAL_LOSE_FAT: "lose",
    GOAL_BUILD_MUSCLE: "gain",
    GOAL_STAY_FIT: "maintain",
}
GOAL_LABELS = {
    GOAL_LOSE_FAT: "Lose fat",
    GOAL_BUILD_MUSCLE: "Build muscle",
    GOAL_STAY_FIT: "Stay fit and healthy",
}

EXPERIENCE_UNDER_2 = "under_2"
EXPERIENCE_2_TO_5 = "2_to_5"
EXPERIENCE_5_PLUS = "5_plus"
EXPERIENCE_CHOICES = (EXPERIENCE_UNDER_2, EXPERIENCE_2_TO_5, EXPERIENCE_5_PLUS)
#: One representative training age per choice, inside the band that
#: ``experience_level_for_training_age`` maps to beginner / intermediate / advanced.
EXPERIENCE_TRAINING_AGE_YEARS = {
    EXPERIENCE_UNDER_2: 1.0,
    EXPERIENCE_2_TO_5: 3.0,
    EXPERIENCE_5_PLUS: 5.0,
}
EXPERIENCE_LABELS = {
    EXPERIENCE_UNDER_2: "under 2 years",
    EXPERIENCE_2_TO_5: "2 to 5 years",
    EXPERIENCE_5_PLUS: "5 years or more",
}

SESSION_MINUTES_CHOICES = ("30", "45", "60", "75_plus")
SESSION_MINUTES_VALUES = {"30": 30, "45": 45, "60": 60, "75_plus": 75}
#: "75 or more" puts no limit on the day: the Program is today's full day.
UNLIMITED_SESSION_MINUTES = 75

STRESS_CHOICES = ("low", "moderate", "high")
SLEEP_UNDER_6 = "under_6"
SLEEP_CHOICES = (SLEEP_UNDER_6, "6_to_7", "8_plus")
STRESS_LABELS = {"low": "low stress", "moderate": "moderate stress", "high": "high stress"}
SLEEP_LABELS = {
    SLEEP_UNDER_6: "under 6 hours sleep",
    "6_to_7": "6 to 7 hours sleep",
    "8_plus": "8 hours or more sleep",
}

INJURY_NONE = "none"
INJURY_AREA_CHOICES = ("back", "knee", "shoulder", "hip", "wrist_or_elbow", "neck", "other")
INJURY_AREA_LABELS = {
    "back": "Back",
    "knee": "Knee",
    "shoulder": "Shoulder",
    "hip": "Hip",
    "wrist_or_elbow": "Wrist or elbow",
    "neck": "Neck",
    "other": "Other",
}
#: The injury record's body area for each intake area (``core.injuries``).
INJURY_AREA_BODY_AREAS: dict[str, str | None] = {
    "back": "lower_back",
    "knee": "knee",
    "shoulder": "shoulder",
    "hip": "hip",
    "wrist_or_elbow": "wrist",
    "neck": "neck",
    "other": None,
}

MIN_AGE = 12
MAX_AGE = 100


def goal_direction(current_goal: object) -> Literal["lose", "gain", "maintain"] | None:
    """The stored goal choice's direction, or None for legacy free text."""
    if isinstance(current_goal, str):
        return GOAL_DIRECTIONS.get(current_goal.strip())
    return None


def training_age_for_experience(choice: str) -> float:
    return EXPERIENCE_TRAINING_AGE_YEARS[choice]


def experience_for_training_age(years: object) -> str | None:
    """The experience choice an older account's training age falls in."""
    try:
        value = float(years)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if value < 2:
        return EXPERIENCE_UNDER_2
    if value < 5:
        return EXPERIENCE_2_TO_5
    return EXPERIENCE_5_PLUS


def session_minutes_value(choice: str) -> int:
    return SESSION_MINUTES_VALUES[choice]


def session_minutes_choice(minutes: object) -> str | None:
    try:
        value = int(minutes)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if value >= UNLIMITED_SESSION_MINUTES:
        return "75_plus"
    return str(value) if str(value) in SESSION_MINUTES_VALUES else None


def fat_loss_cardio_minutes(session_minutes: object) -> int:
    """Fat-loss cardio shrinks to fit a short session: 30 -> 10, 45 -> 15, else 25."""
    try:
        minutes = int(session_minutes)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 25
    if minutes <= 30:
        return 10
    if minutes <= 45:
        return 15
    return 25


def is_poor_recovery_choice(stress_level: object, sleep_hours: object) -> bool:
    """High stress or under 6 hours of sleep means poor recovery."""
    return stress_level == "high" or sleep_hours == SLEEP_UNDER_6


def has_recovery_choice(profile: dict) -> bool:
    return profile.get("stress_level") in STRESS_CHOICES or profile.get("sleep_hours") in SLEEP_CHOICES


def stress_and_sleep_text(stress_level: object, sleep_hours: object) -> str:
    """The legacy free-text column, written from the two choices."""
    parts = [
        STRESS_LABELS.get(str(stress_level), ""),
        SLEEP_LABELS.get(str(sleep_hours), ""),
    ]
    text = ", ".join(part for part in parts if part)
    return text[:1].upper() + text[1:] if text else "normal"


def injury_areas_text(areas: list[str] | tuple[str, ...]) -> str:
    """The legacy injuries column, written from the chosen areas."""
    chosen = [INJURY_AREA_LABELS[area] for area in areas if area in INJURY_AREA_LABELS]
    return ", ".join(chosen) if chosen else "None"


def parse_birthday(value: object) -> date:
    """An ISO date (YYYY-MM-DD); older app builds type it, so DD/MM/YYYY works too."""
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise ValueError("Birthday must be a date (YYYY-MM-DD).")
    text = value.strip()
    try:
        return date.fromisoformat(text)
    except ValueError:
        pass
    for separator in ("/", "-", "."):
        parts = text.split(separator)
        if len(parts) == 3 and all(part.isdigit() for part in parts) and len(parts[2]) == 4:
            try:
                return date(int(parts[2]), int(parts[1]), int(parts[0]))
            except ValueError:
                break
    raise ValueError("Birthday must be a date (YYYY-MM-DD).")


def age_on(birthday: date, today: date) -> int:
    """Whole years from the birthday to today."""
    return today.year - birthday.year - ((today.month, today.day) < (birthday.month, birthday.day))
