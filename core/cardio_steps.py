"""Rules for the fat-loss treadmill walk: where it starts and when it changes (#1337).

The steps, the BMI limit and the timings are MAYOS's own judgement (Thomas,
2026-12-30), not numbers taken from a study.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from utils.env_flags import env_flag

StartFeel = Literal["easy", "ok", "hard", "not_sure"]
CardioFeel = Literal["easy", "right", "too_hard"]

#: Step -> (speed km/h, incline %). The last step is the walk everyone used to get.
CARDIO_STEPS: dict[int, tuple[float, float]] = {
    1: (3.0, 4.0),
    2: (3.0, 8.0),
    3: (4.0, 8.0),
    4: (4.5, 9.0),
    5: (5.0, 10.0),
}
FIRST_STEP = 1
DEFAULT_WALK_STEP = 5
START_STEPS: dict[str, int] = {"hard": 1, "not_sure": 1, "ok": 2, "easy": 3}
HIGH_BMI = 30.0
HIGH_BMI_MAX_START = 2
#: Where a Player on the old walk goes when they say it is too hard.
OLD_WALK_TOO_HARD_STEP = 2
SESSIONS_TO_STEP_UP = 3
MIN_DAYS_ON_STEP = 7
BREAK_DAYS = 14

REASON_START = "start_answer"
REASON_NO_ANSWER = "start_unanswered"
REASON_OLD_WALK_OK = "old_walk_ok"
REASON_OLD_WALK_TOO_HARD = "old_walk_too_hard"
REASON_UP = "ready"
REASON_TOO_HARD = "too_hard"
REASON_BREAK = "break"
REASON_KEPT_OLD = "kept_old"
#: What the Coach did with a suggestion.
REASON_COACH_USED = "coach_used"
REASON_COACH_KEPT = "coach_kept"
#: Changes MAYOS made by itself, which the Player can turn back.
AUTOMATIC_REASONS = frozenset({REASON_OLD_WALK_TOO_HARD, REASON_UP, REASON_TOO_HARD, REASON_BREAK})


def cardio_steps_enabled() -> bool:
    """Off until the app can ask the questions; turning it off stops every change."""
    return env_flag("CARDIO_STEPS_ENABLED")


@dataclass(frozen=True)
class CardioSession:
    minutes: int
    prescribed_minutes: int
    feel: str | None

    @property
    def full(self) -> bool:
        return self.minutes >= self.prescribed_minutes


@dataclass(frozen=True)
class StepChange:
    step: int
    reason: str


def step_settings(step: int) -> dict[str, float]:
    speed, incline = CARDIO_STEPS[step]
    return {"speed_kmh": speed, "incline_pct": incline}


def step_of(cardio: Any) -> int | None:
    """The step a prescription is on, or None when it isn't one of ours."""
    if hasattr(cardio, "model_dump"):
        cardio = cardio.model_dump()
    if not isinstance(cardio, Mapping) or cardio.get("machine") != "treadmill":
        return None
    if any(cardio.get(key) is not None for key in ("minutes_max", "level", "watts", "distance_m")):
        return None
    settings = (cardio.get("speed_kmh"), cardio.get("incline_pct"))
    return next((step for step, values in CARDIO_STEPS.items() if values == settings), None)


def start_step(feel: str, *, height_cm: float | None, weight_kg: float | None) -> int:
    step = START_STEPS[feel]
    if height_cm and weight_kg and weight_kg / (height_cm / 100) ** 2 >= HIGH_BMI:
        return min(step, HIGH_BMI_MAX_START)
    return step


def next_change(
    step: int, sessions: Sequence[CardioSession], *, days_on_step: int, has_pain: bool
) -> StepChange | None:
    """What the sessions on this step, oldest first, say to do. None means hold."""
    if not sessions:
        return None
    latest = sessions[-1]
    if latest.feel == "too_hard":
        twice = len(sessions) > 1 and sessions[-2].feel == "too_hard"
        if (twice or not latest.full) and step > FIRST_STEP:
            return StepChange(step - 1, REASON_TOO_HARD)
        return None
    recent = sessions[-SESSIONS_TO_STEP_UP:]
    ready = len(recent) == SESSIONS_TO_STEP_UP and all(
        session.full and session.feel in ("easy", "right") for session in recent
    )
    if ready and days_on_step >= MIN_DAYS_ON_STEP and not has_pain and step < DEFAULT_WALK_STEP:
        return StepChange(step + 1, REASON_UP)
    return None


def change_after_break(step: int, days_without_cardio: int) -> StepChange | None:
    if days_without_cardio >= BREAK_DAYS and step > FIRST_STEP:
        return StepChange(step - 1, REASON_BREAK)
    return None
