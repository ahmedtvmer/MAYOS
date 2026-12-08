"""Self-coach slip alerts for a lifter without a Coach (#741, ADR 127).

A Lifter Pro with no active Coach assignment is told when they slip, using the
same deterministic rules that raise Coach alerts for a coached Player:

* missed workouts: two consecutive expected training days (ADR 030);
* strength regression: an e1RM drop on a lift (ADR 032);
* stall: no progress across the stall window (``service.stalling``);
* nutrition: days off target or not logged (``service.nutrition_alerts``);
* bodyweight trending away from the goal (ADR 068).

Each signal keeps one episode in the ledger (``self_alerts``). A new episode
opens the Home card (never a push, #983). Dismissing hides the card until the
slip worsens by that signal's step; recovering resolves it. Repeated sweeps and
commits with the same facts change nothing.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from database import push as push_storage

logger = logging.getLogger(__name__)

MISSED = "missed_days"
REGRESSION = "regression"
STALL = "stall"
NUTRITION = "nutrition"
WEIGHT = "weight_trend"
KINDS = (MISSED, REGRESSION, STALL, NUTRITION, WEIGHT)

#: How much worse a dismissed slip must get before its card shows again, in the
#: signal's own unit: days, e1RM drop percentage points, stalled sessions, days,
#: and kilograms further from target.
WORSEN_STEP = {MISSED: 2, REGRESSION: 5, STALL: 4, NUTRITION: 3, WEIGHT: 1.0}

PUSH_EVENT = "self_coach_slip"
STALL_THRESHOLD = 8


@dataclass(frozen=True)
class Observation:
    """One signal that is active now. ``episode`` stays the same while the
    slip continues; ``None`` keeps whatever episode is already open."""

    severity: float
    details: dict[str, Any] = field(default_factory=dict)
    episode: str | None = None


# --- Who gets slip alerts -------------------------------------------------


def entitled(account: dict[str, Any]) -> bool:
    """Lifter Pro only (#740). During the closed trial every lifter is Pro."""
    return bool(account.get("is_player"))


def enabled(db: Any, account: dict[str, Any]) -> bool:
    """A live, entitled lifter with no Coach, who left slip alerts on."""
    if not db.is_live_account(account) or not entitled(account):
        return False
    if not db.ledger_exists(account["ledger_id"]):
        return False
    if db.get_active_assignment_for_player(account["account_id"]) is not None:
        return False
    return bool(push_storage.preferences(db, account["account_id"])["slip_alerts"])


# --- Episode state ----------------------------------------------------------


def apply(ledger: Any, account_id: str, kind: str, observation: Observation | None, now: datetime,
          *, after_workout: bool = False) -> str:
    """Moves one signal's episode; returns opened, reopened, updated, resolved or unchanged.

    Must run inside the caller's ledger transaction: an opened or reopened
    episode records its push intent in the same write.
    """
    now_iso = now.isoformat()
    current = ledger.get_self_alert(kind)
    live = current is not None and current["state"] in ("open", "dismissed")
    if observation is None:
        if not live:
            return "unchanged"
        ledger.save_self_alert({**current, "state": "resolved", "resolved_at": now_iso, "updated_at": now_iso})
        if after_workout and kind == MISSED:
            # Training again cleared the missed days: say so (one a day).
            from service import progress_pushes

            progress_pushes.encourage(ledger, progress_pushes.SLIP_RECOVERED, now_iso)
        return "resolved"
    episode = observation.episode or (current["episode_key"] if live else now_iso)
    if not live or current["episode_key"] != episode:
        ledger.save_self_alert({
            "kind": kind, "episode_key": episode, "state": "open", "severity": observation.severity,
            "dismissed_severity": None, "details": observation.details, "opened_at": now_iso,
            "updated_at": now_iso, "resolved_at": None, "chat_mentioned_at": None,
        })
        _queue_push(ledger, account_id, kind, episode, now_iso)
        return "opened"
    changed = observation.severity != current["severity"] or observation.details != current["details"]
    if current["state"] == "dismissed" and (
        observation.severity >= float(current["dismissed_severity"] or 0) + WORSEN_STEP[kind]
    ):
        ledger.save_self_alert({
            **current, "state": "open", "severity": observation.severity, "dismissed_severity": None,
            "details": observation.details, "updated_at": now_iso, "chat_mentioned_at": None,
        })
        _queue_push(ledger, account_id, kind, episode, now_iso)
        return "reopened"
    if not changed:
        return "unchanged"
    ledger.save_self_alert({**current, "severity": observation.severity, "details": observation.details,
                            "updated_at": now_iso})
    return "updated"


def _queue_push(ledger: Any, account_id: str, kind: str, episode: str, now_iso: str) -> None:
    """Slips are never pushed (#983): the card on Home and the chat carry them.

    A workout that didn't happen and an empty Food log have their own kind
    nudges (``service.nudges``), with the weekly cap and a way forward.
    """


# --- Signals ----------------------------------------------------------------


def _missed(ledger: Any, now: datetime) -> Observation | None:
    from service.missed_day_alerts import evaluate_ledger_attendance

    evaluation = evaluate_ledger_attendance(ledger, {}, str(ledger.ledger_id), now)
    if evaluation is None or evaluation.trailing_streak_length < 2 or evaluation.trailing_streak_start is None:
        return None
    return Observation(
        severity=evaluation.trailing_streak_length,
        details={"days": evaluation.trailing_streak_length,
                 "since": evaluation.trailing_streak_start.isoformat()},
        episode=evaluation.trailing_streak_start.isoformat(),
    )


def _stall(ledger: Any) -> Observation | None:
    from service.stalling import stall_length_for_ledger

    length, window_start = stall_length_for_ledger(ledger)
    if length < STALL_THRESHOLD:
        return None
    return Observation(severity=length, details={"sessions": length},
                       episode=str(window_start) if window_start else None)


def _regression(exercise_summaries: list[dict[str, Any]], session_id: str, session_date: str) -> Observation | None:
    from service.progression_alerts import REGRESSION_KIND, signals_from_commit

    worst: tuple[float, dict[str, Any]] | None = None
    for signal in signals_from_commit(exercise_summaries, None, session_id=session_id, session_date=session_date):
        if signal.kind != REGRESSION_KIND:
            continue
        details = signal.details
        drop = 0.0
        current, delta = details.get("current_e1rm"), details.get("e1rm_delta")
        if current is not None and delta is not None and float(current) - float(delta) > 0:
            drop = round(abs(float(delta)) / (float(current) - float(delta)) * 100, 1)
        if worst is None or drop > worst[0]:
            worst = (drop, {"exercise_id": details["exercise_id"], "exercise_name": details.get("exercise_name"),
                            "drop_percent": drop})
    if worst is None:
        return None
    # A run of regressing workouts is one episode, so it pushes once.
    return Observation(severity=worst[0], details=worst[1])


def _nutrition(db: Any, ledger_id: str, now: datetime) -> Observation | None:
    from service.nutrition_alerts import OFF_KIND, UNLOGGED_KIND, _qualifying_episodes, _read_adherence

    today, start, completed_through, has_targets, history = _read_adherence(db, ledger_id, now)
    episodes = _qualifying_episodes(today, start, completed_through, history, has_targets)
    # Off target first: logging off-target days is still logging.
    for kind, reason in ((OFF_KIND, "off_target"), (UNLOGGED_KIND, "not_logged")):
        began = episodes.get(kind)
        if began is None:
            continue
        days = (completed_through - began).days + 1
        return Observation(severity=max(days, 1), details={"reason": reason, "days": max(days, 1)},
                           episode=f"{reason}:{began.isoformat()}")
    return None


def _weight(db: Any, ledger: Any, now: datetime) -> Observation | None:
    from service.weight_trend_alerts import trend_away_from_target

    away = trend_away_from_target(db, ledger, now)
    if away is None:
        return None
    return Observation(severity=round(away.distance_change_kg, 1),
                       details={"kg_further": round(away.distance_change_kg, 1)})


# --- Entry points -----------------------------------------------------------


def _apply_all(db: Any, account: dict[str, Any], observations: dict[str, Observation | None], now: datetime,
               *, after_workout: bool = False) -> int:
    with db.open_ledger(account["ledger_id"]) as ledger:
        with ledger.ledger_transaction(immediate=True):
            results = [apply(ledger, account["account_id"], kind, obs, now, after_workout=after_workout)
                       for kind, obs in observations.items()]
    return sum(result in ("opened", "reopened") for result in results)


def evaluate_sweep(db: Any, account: dict[str, Any], now: datetime | None = None) -> int:
    """Hourly: missed days, nutrition and bodyweight. Returns alerts opened."""
    now = now or datetime.now(UTC)
    if not enabled(db, account):
        return 0
    nutrition = _nutrition(db, account["ledger_id"], now)
    with db.open_ledger(account["ledger_id"]) as ledger:
        observations = {MISSED: _missed(ledger, now), NUTRITION: nutrition, WEIGHT: _weight(db, ledger, now)}
    return _apply_all(db, account, observations, now)


def evaluate_commit(db: Any, account_id: str, session_id: str, session_date: str,
                    exercise_summaries: list[dict[str, Any]], now: datetime | None = None) -> int:
    """After a committed workout: missed days, stall and regression."""
    now = now or datetime.now(UTC)
    account = db.get_account(account_id)
    if account is None or not enabled(db, account):
        return 0
    with db.open_ledger(account["ledger_id"]) as ledger:
        observations = {MISSED: _missed(ledger, now), STALL: _stall(ledger),
                        REGRESSION: _regression(exercise_summaries, session_id, session_date)}
    return _apply_all(db, account, observations, now, after_workout=True)


# Notes about the pushes themselves (#983), for every lifter, coached or not:
# nudges went quieter after three were left, or the Strict trial ended.
QUIETER = "quieter"
VOICE_RETURNED = "voice_returned"
NOTES = (QUIETER, VOICE_RETURNED)


def _notes(db: Any, account: dict[str, Any]) -> list[dict[str, Any]]:
    if not account.get("is_player"):
        return []
    prefs = push_storage.preferences(db, account["account_id"])
    notes = []
    if prefs["nudges_quiet"] and not prefs["nudges_quiet_seen"]:
        notes.append({"kind": QUIETER, "details": {}, "opened_at": None})
    if prefs["voice_returned"]:
        notes.append({"kind": VOICE_RETURNED, "details": {}, "opened_at": None})
    return notes


def open_alerts(db: Any, account: dict[str, Any]) -> list[dict[str, Any]]:
    """The cards Home shows now. Slips: empty while a Coach is assigned or alerts are off."""
    notes = _notes(db, account)
    if not enabled(db, account):
        return notes
    with db.open_ledger(account["ledger_id"]) as ledger:
        rows = ledger.list_self_alerts()
    return [{"kind": row["kind"], "details": row["details"], "opened_at": row["opened_at"]}
            for row in rows if row["state"] == "open"] + notes


def dismiss(db: Any, account: dict[str, Any], kind: str, now: datetime | None = None) -> bool:
    """Hides an open card until that slip worsens; a note goes for good."""
    now = now or datetime.now(UTC)
    if kind == QUIETER:
        push_storage.update_preferences(db, account["account_id"], nudges_quiet_seen=True)
        return True
    if kind == VOICE_RETURNED:
        push_storage.update_preferences(db, account["account_id"], voice_returned=False)
        return True
    with db.open_ledger(account["ledger_id"]) as ledger:
        with ledger.ledger_transaction(immediate=True):
            current = ledger.get_self_alert(kind)
            if current is None or current["state"] != "open":
                return False
            ledger.save_self_alert({**current, "state": "dismissed", "dismissed_severity": current["severity"],
                                    "updated_at": now.isoformat()})
    return True


def unmentioned_for_chat(ledger: Any) -> list[dict[str, Any]]:
    """Open alerts the assistant has not raised yet (#741, once per alert)."""
    return [row for row in ledger.list_self_alerts() if row["state"] == "open" and not row["chat_mentioned_at"]]


def mark_mentioned(ledger: Any, kinds: list[str], now: datetime) -> None:
    with ledger.ledger_transaction(immediate=True):
        for kind in kinds:
            current = ledger.get_self_alert(kind)
            if current is not None and current["state"] == "open":
                ledger.save_self_alert({**current, "chat_mentioned_at": now.isoformat()})


__all__ = [
    "KINDS", "Observation", "WORSEN_STEP", "apply", "dismiss", "enabled", "entitled", "evaluate_commit",
    "evaluate_sweep", "mark_mentioned", "open_alerts", "unmentioned_for_chat",
]
