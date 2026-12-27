"""Deterministic per-muscle working-set reviews (#234)."""

import json
import math
import uuid
from datetime import date, datetime, timedelta
from typing import Any

from agent.program_rationale import CHANGE_VOLUME_REVIEW
from agent.progression_engine import set_e1rm
from agent.ProgramState import program_exercise_working_sets
from agent.program_blueprints import SLOT_STAPLES, classify_goal, experience_level_for_training_age
from core.muscle_volume import normalize_main_muscle
from service.training_block import TrainingBlock, current_block
from agent.focus_muscles import (
    FOCUS_MULTIPLIER,
    FOCUS_REVIEW_MUSCLES,
    FOCUS_REVIEW_PRIMARY_TARGETS,
)
from agent.program_weeks import flatten_program_days, normalize_program_weeks
from utils.equipment_access import equipment_access_allows

BASE_CEILINGS = {"beginner": 8, "intermediate": 10, "advanced": 13}
REMOVAL_FLOOR = 4
REVIEW_WEEKS = timedelta(weeks=4)
HOLDING_REASON = "{muscle} is holding its strength while losing fat; keep the current set count."


def _review_focus_muscles(
    program: Any, primary_muscles: dict[str, str | None]
) -> set[str]:
    """Map version-pinned Weak points to matching credited muscle groups."""
    rationale = getattr(program, "program_rationale", None) or {}
    primary_labels = {
        str(primary).strip().casefold().replace("_", " ").replace("-", " ")
        for primary in primary_muscles.values()
        if primary
    }
    focused_groups = set()
    for item in rationale.get("focus_muscles", []):
        if not isinstance(item, dict) or not item.get("muscle"):
            continue
        focus_key = str(item["muscle"]).strip().lower()
        exact_primary = FOCUS_REVIEW_PRIMARY_TARGETS.get(focus_key)
        if exact_primary and exact_primary not in primary_labels:
            continue
        focused_groups.update(FOCUS_REVIEW_MUSCLES.get(focus_key, set()))
    return focused_groups


def review_facts(ledger: Any, program: Any, profile: dict[str, Any], as_of: date) -> dict[str, Any]:
    """Return a deterministic review payload without writing the ledger."""
    block = current_block(ledger, program, as_of)
    next_date = as_of + timedelta(weeks=1)
    if as_of < block.started + REVIEW_WEEKS:
        return {"eligible": False, "next_eligible_date": next_date.isoformat(), "muscles": [], "waiting": []}

    current_week = ledger.get_program_position(program).current_week
    program_weeks = normalize_program_weeks(program)
    current_days = _current_week_days(program_weeks, current_week)
    history_rows = ledger.volume_review_workout_rows(
        block.versions, block.started.isoformat(), as_of.isoformat()
    )
    current_exercise_ids = sorted(
        {
            str(exercise["exercise_id"])
            for day in current_days
            for exercise in day["exercises"]
        }
    )
    credits = _exercise_credits(
        ledger, current_days, [str(row["exercise_id"]) for row in history_rows]
    )
    primary_muscles = ledger.volume_review_exercise_targets(current_exercise_ids)
    sets_by_muscle: dict[str, float] = {}
    exercises_by_muscle: dict[str, list[tuple[Any, Any, str, float]]] = {}
    for day in current_days:
        for ex in day["exercises"]:
            exercise_id = str(ex["exercise_id"])
            working_sets = program_exercise_working_sets(ex)
            for muscle, attribution in credits.get(exercise_id, {}).items():
                credit = float(attribution["credit"])
                if credit <= 0:
                    continue
                sets_by_muscle[muscle] = sets_by_muscle.get(muscle, 0.0) + working_sets * credit
                exercises_by_muscle.setdefault(muscle, []).append((day, ex, exercise_id, credit))
    by_muscle, sessions = _history_by_muscle(history_rows, credits)
    adherence = _adherence(ledger, block, as_of, program.weekly_frequency)
    experience = float(profile.get("training_age_years") or 0)
    level = experience_level_for_training_age(experience)
    focus_muscles = _review_focus_muscles(program, primary_muscles)
    results = []
    waiting = []
    for muscle in sorted(sets_by_muscle):
        window = block.window(muscle)
        if as_of < window.started + REVIEW_WEEKS:
            waiting.append({
                "muscle": muscle, "changed_on": window.started.isoformat(),
                "check_on": (window.started + REVIEW_WEEKS).isoformat(),
            })
            continue
        muscle_rows = [
            row for row in by_muscle.get(muscle, [])
            if int(row["program_version"]) in window.versions
        ]
        exposure_ids = {str(row["session_id"]) for row in muscle_rows}
        if len(exposure_ids) < 4:
            continue
        dated = sorted(muscle_rows, key=lambda row: (row["session_date"], row["logged_at"]))
        midpoint = window.started + timedelta(days=(as_of - window.started).days // 2)
        trend = _trend_for_muscle(dated, midpoint)
        if trend is None:
            continue
        muscle_sessions = [sessions[sid] for sid in exposure_ids if sid in sessions]
        low_readiness = sum(int(s.get("readiness_score") or 4) <= 2 for s in muscle_sessions) >= max(1, len(muscle_sessions) // 2)
        overshoot_sessions = {
            str(row["session_id"])
            for row in muscle_rows
            if float(row.get("rpe") or 0) >= 9.5
        }
        verdict, delta, reason = _verdict(
            muscle, trend, adherence, low_readiness, len(overshoot_sessions),
            sets_by_muscle[muscle], level, muscle.strip().lower() in focus_muscles,
            losing_fat=_losing_fat(profile),
        )
        placements = exercises_by_muscle[muscle]
        edits = _place_delta(placements, delta)
        placed_credit = _credited_placed_delta(placements, edits)
        if delta > placed_credit:
            extra = _second_staple(
                ledger,
                program,
                placements,
                credits,
                muscle,
                delta - placed_credit,
                profile.get("equipment_access"), current_week,
            )
            if extra:
                edits.append(extra)
        review_muscle = {
            "muscle": muscle, "verdict": verdict, "reason": reason,
            "set_delta": delta, "edits": edits, "weekly_sets": sets_by_muscle[muscle],
        }
        focus_reason = _covered_focus_reason(program, muscle)
        if focus_reason:
            review_muscle["focus_reason"] = focus_reason
        results.append(review_muscle)
    results = _reconcile_review(ledger, program, profile, results)
    eligible = bool(results)
    return {
        "eligible": eligible, "next_eligible_date": next_date.isoformat(),
        "muscles": results, "waiting": waiting,
    }


def _covered_focus_reason(program: Any, muscle: str) -> dict[str, Any] | None:
    rationale = getattr(program, "program_rationale", None) or {}
    for focus in rationale.get("focus_muscles", []):
        if not isinstance(focus, dict):
            continue
        if focus.get("status") != "covered":
            continue
        if muscle in FOCUS_REVIEW_MUSCLES.get(str(focus.get("muscle", "")), set()):
            return focus.get("reason")
    return None


def _current_week_days(program_weeks: list[dict[str, Any]], current_week: int) -> list[dict[str, Any]]:
    return next(
        (week["days"] for week in program_weeks if int(week["week_order"]) == current_week),
        program_weeks[0]["days"] if program_weeks else [],
    )


def _exercise_credits(
    ledger: Any, days: list[dict[str, Any]], extra_ids: list[str] | None = None
) -> dict[str, dict[str, dict[str, Any]]]:
    exercise_ids = {str(ex["exercise_id"]) for day in days for ex in day["exercises"]}
    exercise_ids.update(str(item) for values in SLOT_STAPLES.values() for item in values)
    exercise_ids.update(str(item) for item in (extra_ids or ()) if item)
    if not exercise_ids:
        return {}
    return ledger.volume_review_exercise_credits(sorted(exercise_ids))


def _history_by_muscle(
    rows: list[dict[str, Any]],
    credits: dict[str, dict[str, dict[str, Any]]],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, dict[str, Any]]]:
    by_muscle: dict[str, list[dict[str, Any]]] = {}
    sessions: dict[str, dict[str, Any]] = {}
    for row in rows:
        exercise_credits = credits.get(str(row["exercise_id"]), {})
        session_id = str(row["session_id"])
        sessions[session_id] = row
        for muscle, attribution in exercise_credits.items():
            if attribution["is_primary"] and float(attribution["credit"]) > 0:
                by_muscle.setdefault(muscle, []).append(row)
    return by_muscle, sessions


def _adherence(ledger: Any, block: TrainingBlock, end: date, frequency: int) -> float:
    weeks = max(0, (end - block.started).days // 7)
    planned = max(1, weeks * int(frequency))
    done = ledger.volume_review_workout_count(block.versions, block.started.isoformat(), end.isoformat())
    return float(done) / planned


def _verdict(
    muscle: str,
    trend: str,
    adherence: float,
    low_readiness: bool,
    overshoot_sessions: int,
    weekly_sets: float,
    level: str,
    focus: bool = False,
    *,
    losing_fat: bool = False,
) -> tuple[str, float, str]:
    ceiling = round(BASE_CEILINGS[level] * FOCUS_MULTIPLIER) if focus else BASE_CEILINGS[level]
    floor = math.ceil(REMOVAL_FLOOR * FOCUS_MULTIPLIER) if focus else REMOVAL_FLOOR
    if adherence < .75:
        return "low_adherence", 0, "Consistency comes first; complete at least 75% of planned sessions before changing volume."
    if trend == "progressing":
        return "progressing", 0, f"{muscle} is progressing on its working sets; keep volume steady."
    if trend == "regressing" or (trend == "flat" and (low_readiness or overshoot_sessions >= 2)):
        delta = -min(2, max(0, weekly_sets - floor))
        if delta == 0:
            return "at_floor", 0, f"{muscle} is already at the {floor}-set weekly floor; keep volume steady."
        return "under_recovered", delta, f"{muscle} performance is {trend} with recovery strain; reduce weekly work."
    if losing_fat:
        return "holding", 0, HOLDING_REASON.format(muscle=muscle)
    delta = max(0, min(2, ceiling - weekly_sets))
    if delta == 0:
        return "at_ceiling", 0, f"{muscle} is already at its weekly set ceiling; keep volume steady."
    return "stalled", delta, f"{muscle} has stalled despite good recovery; add weekly working sets."


def _losing_fat(profile: dict[str, Any]) -> bool:
    """The Player's goal, read the way Nutrition reads it."""
    return classify_goal(profile.get("current_goal"), profile.get("long_term_goal")) == "lose"


def _trend_for_muscle(rows: list[dict[str, Any]], midpoint: date) -> str | None:
    """Compare each exercise with itself across the two review windows."""
    halves: dict[str, tuple[list[float], list[float]]] = {}
    for row in rows:
        weight = float(row["weight_kg"] or 0)
        load_kind = "bodyweight_reps" if weight == 0 else "weighted_e1rm"
        key = f"{row['exercise_id']}:{load_kind}"
        earlier, later = halves.setdefault(key, ([], []))
        is_earlier = str(row["session_date"])[:10] <= midpoint.isoformat()
        score = set_e1rm(weight, int(row["reps"]), row.get("rpe")) if weight > 0 else float(row["reps"])
        (earlier if is_earlier else later).append(score)
    changes = []
    for earlier, later in halves.values():
        old, new = max(earlier, default=0), max(later, default=0)
        if old and new:
            changes.append((new - old) / old)
    if not changes:
        return None
    change = sum(changes) / len(changes)
    return "progressing" if change > .015 else "regressing" if change < -.015 else "flat"


def _credited_placed_delta(
    placements: list[tuple[Any, Any, str, float]], edits: list[dict[str, Any]]
) -> float:
    original = {
        (int(day["week_order"]), int(day["day_order"]), exercise_id): (
            program_exercise_working_sets(exercise), credit
        )
        for day, exercise, exercise_id, credit in placements
    }
    return sum(
        abs(int(edit["target_sets"]) - original[(edit["week_order"], edit["day_order"], edit["exercise_id"])][0])
        * original[(edit["week_order"], edit["day_order"], edit["exercise_id"])][1]
        for edit in edits if "exercise_id" in edit
    )


def _place_delta(exercises: list[tuple[Any, Any, str, float]], delta: float) -> list[dict[str, Any]]:
    edits = []
    ordered = list(exercises if delta >= 0 else reversed(exercises))
    remaining = abs(delta)
    for day, exercise, exercise_id, credit in ordered:
        current = program_exercise_working_sets(exercise)
        minimum = _minimum_exercise_working_sets(exercise)
        capacity = max(0, 3 - current) if delta > 0 else max(0, current - minimum)
        change = min(math.floor(remaining / credit), capacity) if credit > 0 else 0
        if change:
            edits.append({"week_order": int(day["week_order"]), "day_order": int(day["day_order"]), "day_name": day["day_name"], "exercise_id": exercise_id, "target_sets": current + change if delta > 0 else current - change})
            remaining -= change * credit
        if not remaining:
            break
    return edits


def _minimum_exercise_working_sets(exercise: dict[str, Any]) -> int:
    groups = exercise.get("set_groups") or []
    return 1 + sum(int(group["sets"]) for group in groups[1:]) if groups else 1


def _second_staple(
    ledger: Any,
    program: Any,
    placements: list[tuple[Any, Any, str, float]],
    credits: dict[str, dict[str, dict[str, Any]]],
    muscle: str,
    remaining: float,
    equipment_access: str | None,
    current_week: int,
) -> dict[str, Any] | None:
    """Put remaining added work on the next curated Staple on another day."""
    days = flatten_program_days(normalize_program_weeks(program))
    present = {str(ex["exercise_id"]) for day in days for ex in day["exercises"]}
    for source_day, source, source_id, _source_credit in placements:
        source_slot = str(source.get("slot_key") or "")
        staple_lists = (
            [SLOT_STAPLES[source_slot]]
            if source_slot in SLOT_STAPLES
            else [staples for staples in SLOT_STAPLES.values() if source_id in staples]
        )
        if not staple_lists:
            staple_lists = list(SLOT_STAPLES.values())
        next_ids = []
        for staples in staple_lists:
            try:
                next_ids.extend(staples[staples.index(source_id) + 1 :])
            except ValueError:
                next_ids.extend(staples)
        for staple_id in next_ids:
            staple_credit = float(credits.get(staple_id, {}).get(muscle, {}).get("credit", 0))
            added_sets = min(math.floor(remaining / staple_credit), 3) if staple_credit > 0 else 0
            if staple_id in present or not added_sets:
                continue
            row = ledger.volume_review_staple(staple_id)
            if row is None or not equipment_access_allows(equipment_access, row["equipment"]):
                continue
            target_day = next(
                (
                    day for day in flatten_program_days(normalize_program_weeks(program))
                    if int(day["week_order"]) == current_week
                    and int(day["day_order"]) != int(source_day["day_order"])
                    and int(day["week_order"]) == int(source_day["week_order"])
                ),
                None,
            )
            if target_day is None:
                continue
            return {
                "week_order": int(target_day["week_order"]),
                "day_order": int(target_day["day_order"]),
                "day_name": target_day["day_name"],
                "add_exercise": {
                    "exercise_id": staple_id,
                    "exercise_name": str(row["name"]),
                    "target_sets": added_sets,
                    "target_reps_min": int(source["target_reps_min"]),
                    "target_reps_max": int(source["target_reps_max"]),
                    "target_rpe": float(source["target_rpe"]),
                    "rest_seconds": int(source["rest_seconds"]),
                    "notes": "",
                    "slot_key": source.get("slot_key"),
                    "warmup_sets": 0,
                },
            }
    return None


def _edit_key(edit: dict[str, Any]) -> tuple[int, int, str]:
    exercise = edit.get("add_exercise", edit)
    return int(edit["week_order"]), int(edit["day_order"]), str(exercise["exercise_id"])


def _review_inventory(days: list[dict[str, Any]]) -> dict[tuple[int, int, str], dict[str, Any]]:
    return {
        (int(day["week_order"]), int(day["day_order"]), str(ex["exercise_id"])): ex
        for day in days for ex in day["exercises"]
    }


def _merged_review_edits(inventory: dict, muscles: list[dict[str, Any]]) -> dict:
    merged = {}
    additions = {}
    present_ids = {key[2] for key in inventory}
    for muscle in muscles:
        for edit in muscle["edits"]:
            key = _edit_key(edit)
            if "add_exercise" in edit:
                if key[2] in present_ids:
                    continue
                key = additions.setdefault(key[2], key)
                delta = int(edit["add_exercise"]["target_sets"])
            else:
                delta = int(edit["target_sets"]) - program_exercise_working_sets(inventory[key])
            previous = merged.get(key)
            merged[key] = (previous[0] if previous else edit, delta + (previous[1] if previous else 0))
    return merged


def _inventory_volumes(inventory: dict, credits: dict) -> dict[str, float]:
    volumes = {}
    for key, exercise in inventory.items():
        for muscle, attribution in credits.get(key[2], {}).items():
            volumes[muscle] = volumes.get(muscle, 0.0) + (
                program_exercise_working_sets(exercise) * float(attribution["credit"])
            )
    return volumes


def _review_bounds(volumes: dict[str, float], level: str, focused_groups: set[str]) -> dict:
    bounds = {}
    for muscle, volume in volumes.items():
        focused = muscle in focused_groups
        ceiling = round(BASE_CEILINGS[level] * FOCUS_MULTIPLIER) if focused else BASE_CEILINGS[level]
        floor = math.ceil(REMOVAL_FLOOR * FOCUS_MULTIPLIER) if focused else REMOVAL_FLOOR
        bounds[muscle] = (
            max(0, volume - 2, floor if volume >= floor else 0),
            min(volume + 2, max(volume, ceiling)),
        )
    return bounds


def _bounded_set_delta(delta: int, attributions: dict, volumes: dict, bounds: dict) -> int:
    direction = 1 if delta > 0 else -1
    accepted = 0
    for _ in range(abs(delta)):
        candidate = accepted + direction
        if any(
            not bounds.get(muscle, (0, 2))[0]
            <= volumes.get(muscle, 0) + candidate * float(attribution["credit"])
            <= bounds.get(muscle, (0, 2))[1]
            for muscle, attribution in attributions.items()
        ):
            break
        accepted = candidate
    return accepted


def _review_edit_with_sets(edit: dict[str, Any], target_sets: int) -> dict[str, Any]:
    if "add_exercise" not in edit:
        return {**edit, "target_sets": target_sets}
    exercise = {**edit["add_exercise"], "target_sets": target_sets}
    groups = exercise.get("set_groups") or []
    if groups:
        backoff_sets = sum(int(group["sets"]) for group in groups[1:])
        exercise["set_groups"] = [{**groups[0], "sets": target_sets - backoff_sets}, *groups[1:]]
        exercise["target_sets"] = target_sets - backoff_sets
    return {**edit, "add_exercise": exercise}


def _review_muscle_key(muscle: Any) -> str:
    return normalize_main_muscle(muscle) or str(muscle).strip().casefold()


def _bounded_review_edits(inventory: dict, proposals: dict, credits: dict, bounds: dict) -> tuple[list, dict]:
    volumes = _inventory_volumes(inventory, credits)
    accepted = []
    for key, (edit, proposed_delta) in proposals.items():
        original = inventory.get(key)
        current = program_exercise_working_sets(original) if original else 0
        minimum = _minimum_exercise_working_sets(original) if original else 0
        delta = max(minimum - current, min(proposed_delta, max(0, 3 - current)))
        attributions = credits.get(key[2], {})
        delta = _bounded_set_delta(delta, attributions, volumes, bounds)
        if not delta or not attributions:
            continue
        if original is None and delta < _minimum_exercise_working_sets(edit["add_exercise"]):
            continue
        edit = _review_edit_with_sets(edit, current + delta)
        accepted.append(edit)
        for muscle, attribution in attributions.items():
            volumes[muscle] = volumes.get(muscle, 0) + delta * float(attribution["credit"])
    return accepted, volumes


def _reconcile_review(
    ledger: Any, program: Any, profile: dict[str, Any], muscles: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Merge shared prescriptions and bound their combined credited weekly changes."""
    proposed_week = next((int(edit["week_order"]) for muscle in muscles for edit in muscle["edits"]), None)
    week = proposed_week or ledger.get_program_position(program).current_week
    days = _current_week_days(normalize_program_weeks(program), week)
    inventory = _review_inventory(days)
    proposals = _merged_review_edits(inventory, muscles)
    credits = _exercise_credits(ledger, days, [key[2] for key in proposals])
    before = _inventory_volumes(inventory, credits)
    primaries = ledger.volume_review_exercise_targets([key[2] for key in inventory])
    level = experience_level_for_training_age(float(profile.get("training_age_years") or 0))
    bounds = _review_bounds(before, level, _review_focus_muscles(program, primaries))
    edits, after = _bounded_review_edits(inventory, proposals, credits, bounds)
    reconciled = [
        {
            **muscle,
            "edits": [],
            "set_delta": after.get(_review_muscle_key(muscle["muscle"]), 0)
            - before.get(_review_muscle_key(muscle["muscle"]), 0),
        }
        for muscle in muscles
    ]
    for edit in edits:
        affected = [
            muscle for muscle in reconciled
            if _review_muscle_key(muscle["muscle"]) in credits[_edit_key(edit)[2]]
        ]
        if not affected:
            raise ValueError("program_changed")
        owner = next((muscle for muscle in affected if muscle["set_delta"]), affected[0])
        owner["edits"].append(edit)
    return reconciled


def evaluate_review(ledger: Any, program: Any, profile: dict[str, Any], as_of: date) -> dict[str, Any] | None:
    """Persist at most one review per active version/date; safe on commit retries."""
    existing = ledger.get_volume_review(int(program.version), as_of.isoformat())
    if existing:
        return None if existing["status"] == "deferred" else _review_dict(existing)
    prior = ledger.latest_volume_review(int(program.version))
    if prior and (
        prior["status"] == "pending"
        or str(prior["next_eligible_date"]) > as_of.isoformat()
    ):
        return None
    # A "No" holds after an edit too, so the same suggestion doesn't come straight back.
    dismissed_until = ledger.dismissed_volume_review_until(current_block(ledger, program, as_of).versions)
    if dismissed_until and str(dismissed_until) > as_of.isoformat():
        return None
    facts = review_facts(ledger, program, profile, as_of)
    if not facts["eligible"]:
        review_id = str(uuid.uuid4())
        ledger.save_volume_review({
            "id": review_id, "program_version": int(program.version), "review_date": as_of.isoformat(),
            "next_eligible_date": facts["next_eligible_date"], "status": "deferred",
            "payload_json": "[]", "created_at": datetime.now().isoformat(),
        })
        return None
    has_changes = any(item["set_delta"] and item["edits"] for item in facts["muscles"])
    status = "pending" if has_changes else "informational"
    review_id = str(uuid.uuid4())
    stored = facts["muscles"] + [{**item, "waiting": True} for item in facts["waiting"]]
    ledger.save_volume_review({
        "id": review_id, "program_version": int(program.version), "review_date": as_of.isoformat(),
        "next_eligible_date": facts["next_eligible_date"], "status": status,
        "payload_json": json.dumps(stored, ensure_ascii=False), "created_at": datetime.now().isoformat(),
    })
    return {"review_id": review_id, "program_version": int(program.version), "review_date": as_of.isoformat(), "next_eligible_date": facts["next_eligible_date"], "status": status, "muscles": facts["muscles"], "waiting": facts["waiting"]}


def review_payload(row: Any) -> dict[str, list[dict[str, Any]]]:
    """A stored review's judged muscles, and those waiting after an edit (#1287).

    They are separate because older apps show any verdict they don't know as
    progress.
    """
    items = json.loads(row["payload_json"])
    return {
        "muscles": [item for item in items if not item.get("waiting")],
        "waiting": [
            {key: value for key, value in item.items() if key != "waiting"}
            for item in items if item.get("waiting")
        ],
    }


def _review_dict(row: Any) -> dict[str, Any]:
    return {
        "review_id": str(row["id"]),
        "program_version": int(row["program_version"]),
        "review_date": row["review_date"],
        "next_eligible_date": row["next_eligible_date"],
        "status": row["status"],
        **review_payload(row),
    }


def current_review(ledger: Any, program: Any, row: Any) -> dict[str, Any]:
    """A stored review of the active Program as it stands for the Player's goal today.

    Added sets are withdrawn when the Player has since switched to losing fat (#1288).
    """
    review = _review_dict(row)
    profile = ledger.get_player_profile() or {}
    if review["status"] != "pending" or not _losing_fat(profile):
        return review
    if not any(item["verdict"] == "stalled" for item in review["muscles"]):
        return review
    inventory = _review_inventory(flatten_program_days(normalize_program_weeks(program)))
    held = []
    for item in review["muscles"]:
        kept = {**item, "edits": [edit for edit in item["edits"] if not _adds_sets(edit, inventory)]}
        if item["verdict"] == "stalled":
            kept.update(verdict="holding", reason=HOLDING_REASON.format(muscle=item["muscle"]))
        held.append(kept)
    review["muscles"] = _reconcile_review(ledger, program, profile, held)
    if not any(item["edits"] for item in review["muscles"]):
        review["status"] = "informational"
    return review


def _adds_sets(edit: dict[str, Any], inventory: dict) -> bool:
    return "add_exercise" in edit or (
        int(edit["target_sets"]) > program_exercise_working_sets(inventory[_edit_key(edit)])
    )


def list_pending(ledger: Any, active_version: int) -> list[dict[str, Any]]:
    rows = ledger.list_volume_reviews(active_version)
    program = ledger.get_active_program_view()
    return [current_review(ledger, program, row) for row in rows]


def accept_review(db: Any, ledger: Any, account_id: str, review_id: str) -> dict[str, Any]:
    return _decide_review(db, ledger, account_id, review_id, "accepted")


def dismiss_review(db: Any, ledger: Any, account_id: str, review_id: str) -> dict[str, Any]:
    return _decide_review(db, ledger, account_id, review_id, "dismissed")


def _decide_review(db: Any, ledger: Any, account_id: str, review_id: str, status: str) -> dict[str, Any]:
    from service.programs import player_controls_program
    if not player_controls_program(db, ledger, account_id):
        raise ValueError("coach_controlled")
    with ledger.ledger_transaction():
        row = ledger.get_volume_review_by_id(review_id)
        allowed_statuses = {"pending"} if status == "accepted" else {"pending", "informational"}
        if row is None or row["status"] not in allowed_statuses:
            raise ValueError("review_not_pending")
        current = ledger.get_active_program()
        if current is None or int(current.version) != int(row["program_version"]):
            raise ValueError("program_changed")
        if status == "accepted":
            payload = current_review(ledger, current, row)["muscles"]
            payload = _reconcile_review(ledger, current, ledger.get_player_profile() or {}, payload)
            if not any(muscle["edits"] for muscle in payload):
                raise ValueError("review_not_pending")
            program_data = current.model_dump()
            weeks = normalize_program_weeks(program_data)
            program_data["weeks"] = weeks
            program_data["days"] = flatten_program_days(weeks)
            _apply_edits(program_data, payload)
            program_data["days"] = flatten_program_days(program_data["weeks"])
            from service.program_rationale_changes import (
                carry_program_rationale,
                occurrence_mappings_for_days,
            )
            changes_by_target: dict[tuple[int, int, int], list[dict[str, Any]]] = {}
            for muscle in payload:
                for edit in muscle["edits"]:
                    day = _find_program_day(program_data, edit)
                    week_order = int(day.get("week_order", edit.get("week_order", 1)))
                    day_order = int(day.get("day_order", edit.get("day_order", 1)))
                    if "add_exercise" in edit:
                        added = edit["add_exercise"]
                        position = next(
                            index for index, exercise in enumerate(day["exercises"], 1)
                            if exercise is added
                        )
                        changes_by_target[(week_order, day_order, position)] = [{"code": CHANGE_VOLUME_REVIEW, "params": {
                            "from_sets": 0, "to_sets": int(added.get("target_sets", 0)), "review_id": review_id,
                        }}]
                        continue
                    if "exercise_id" not in edit:
                        continue
                    exercise_id = str(edit["exercise_id"])
                    old_week = next((item for item in normalize_program_weeks(current)
                                     if int(item["week_order"]) == week_order), None)
                    old_day = next((item for item in old_week["days"]
                                    if int(item["day_order"]) == day_order), None) if old_week else None
                    old_ex = next((ex for ex in (old_day or {}).get("exercises", [])
                                   if str(ex["exercise_id"]) == exercise_id), None)
                    if old_ex is not None:
                        before = int(old_ex.get("target_sets", 0))
                        after = int(edit["target_sets"])
                        position = next(index for index, ex in enumerate(day["exercises"], 1)
                                        if str(ex["exercise_id"]) == exercise_id)
                        changes_by_target[(week_order, day_order, position)] = [{"code": CHANGE_VOLUME_REVIEW, "params": {
                            "from_sets": before, "to_sets": after, "review_id": review_id,
                        }}]
            old_days = flatten_program_days(normalize_program_weeks(current))
            new_days = flatten_program_days(normalize_program_weeks(program_data))
            mappings = occurrence_mappings_for_days(
                old_days, new_days, changes_by_target=changes_by_target
            )
            carry_program_rationale(current, program_data, occurrence_mappings=mappings)
            program_data.pop("created_at", None)
            ledger.save_training_program(program_data, published_by_coach_account_id=None, starting_position=ledger.get_program_position(current), continues_block=False)
        ledger.set_volume_review_status(review_id, status, datetime.now().isoformat())
    return {"review_id": review_id, "status": status}


def _apply_edits(program_data: dict[str, Any], payload: list[dict[str, Any]]) -> None:
    for muscle in payload:
        for edit in muscle["edits"]:
            day = _find_program_day(program_data, edit)
            if "add_exercise" in edit:
                day["exercises"].append(edit["add_exercise"])
                continue
            for exercise in day["exercises"]:
                if str(exercise["exercise_id"]) == edit["exercise_id"]:
                    exercise["target_sets"] = edit["target_sets"]
                    if exercise.get("set_groups"):
                        others = sum(
                            int(group["sets"]) for group in exercise["set_groups"][1:]
                        )
                        exercise["set_groups"][0]["sets"] = max(
                            1, int(edit["target_sets"]) - others
                        )
                        exercise["target_sets"] = exercise["set_groups"][0]["sets"]
                    break


def _find_program_day(program_data: dict[str, Any], edit: dict[str, Any]) -> dict[str, Any]:
    if program_data.get("weeks"):
        return next(
            day for week in program_data["weeks"]
            if int(week["week_order"]) == edit["week_order"]
            for day in week["days"] if int(day["day_order"]) == edit["day_order"]
        )
    return next(
        day for day in program_data["days"]
        if int(day.get("week_order", 1)) == edit["week_order"]
        and int(day["day_order"]) == edit["day_order"]
    )
