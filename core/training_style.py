"""The Player's Training style: Gym (lifting only) or Hybrid (#1339)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from utils.env_flags import env_flag

GYM = "gym"
HYBRID = "hybrid"
TRAINING_STYLES = (GYM, HYBRID)
HYBRID_CARDIO_DAYS = (2, 3)
DEFAULT_HYBRID_CARDIO_DAYS = 2
#: Profile fields the setting is saved in; an empty style means "never asked".
PROFILE_FIELDS = ("training_style", "hybrid_cardio_days")


def hybrid_enabled() -> bool:
    """Off until the app shows the setting; off, new Programs are Gym Programs."""
    return env_flag("HYBRID_STYLE_ENABLED")


def hybrid_cardio_days(profile: Mapping[str, Any]) -> int | None:
    """Cardio days a week for a Hybrid Player; None for Gym."""
    if not hybrid_enabled() or profile.get("training_style") != HYBRID:
        return None
    days = profile.get("hybrid_cardio_days")
    return days if days in HYBRID_CARDIO_DAYS else DEFAULT_HYBRID_CARDIO_DAYS


def program_style(program: Any) -> str:
    """The style a saved Program was built for."""
    rationale = (
        program.get("program_rationale") if isinstance(program, dict)
        else getattr(program, "program_rationale", None)
    )
    return ((rationale or {}).get("training_style") or {}).get("style", GYM)


def program_matches_profile(program: Any, profile: Mapping[str, Any], *, fat_loss: bool) -> bool:
    """Whether a new Program would have the same style and cardio days."""
    days = hybrid_cardio_days(profile)
    if days is None or program_style(program) != HYBRID:
        return days is None and program_style(program) == GYM
    # Fat loss keeps cardio on every day, so the number of days changes nothing.
    return fat_loss or program.program_rationale["training_style"].get("cardio_days") == days
