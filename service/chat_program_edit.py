"""Planning and resolving confirmed Player chat Program edits."""

import re
import unicodedata
import hashlib
import json
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

from agent.fitness_abbreviations import expand_fitness_abbreviations
from core.arabic import normalize_arabic_text

from agent.ProgramState import program_exercise_working_sets
from agent.focus_muscles import FOCUS_EXTRA_TABLE
from agent.program_generator import (
    DayGenerationContext,
    _eligible_focus_candidate,
)
from agent.program_blueprints import prescription_level_for_profile
from service.focus_extras import cross_day_explanation, with_explanation
from service.program_analytics import ProgramAnalyticsActor
from service.program_edit import (
    ProgramEdit,
    ProgramEditExercise,
    edit_active_program_days,
)
from service.programs import player_controls_program
from utils.equipment_access import COMMERCIAL_GYM, map_equipment_access


MUSCLE_TERMS = {
    "biceps": r"\b(?:bi|biceps?)\b",
    "triceps": r"\b(?:tri|triceps?)\b",
    "side_delts": r"\b(?:side\s*delt(?:s)?|lateral\s*raise(?:s)?)\b",
    "forearms": r"\bforearms?\b",
    "abs": r"\babs?\b",
}
LOWER_TERMS = r"\b(?:leg|legs|lower|lower body)\b|أيام الرجل|يوم الرجل|الجزء السفلي"


# --- #900: set-count changes on one exercise ---------------------------------
# «خلي السيتد رو ٤ مجموعات», "make lat pulldown 4 sets", "add a set to X".
# Detected and parsed in code before any model classifier (routing lives in
# ``agent.assistant_graph._classify_single_clause``); planning reuses the
# program edit preview and confirm path below.

ARABIC_INDIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")

#: Egyptian Arabic written number words for set counts, on the normalized form
#: ``core.arabic.normalize_arabic_text`` produces (ة→ه, hamza forms folded).
ARABIC_SET_NUMBER_WORDS = {
    "واحده": 1, "واحد": 1, "اتنين": 2, "اثنين": 2,
    "تلاته": 3, "تلات": 3, "اربعه": 4, "اربع": 4,
    "خمسه": 5, "خمس": 5, "سته": 6, "ست": 6,
}
_ARABIC_SET_NUMBER = "|".join(sorted(ARABIC_SET_NUMBER_WORDS, key=len, reverse=True))
_SET_WORD = r"(?:مجموعات|مجموعه|سيتات|سيتين|سيت|sets?)"
MAX_PROGRAM_SETS = 10

_ARABIC_SCRIPT = re.compile(r"[\u0600-\u06ff]")
_ARABIC_COUNT_QUESTION = re.compile(r"(?<![\u0600-\u06ff])(?:كام|كم)(?![\u0600-\u06ff])")
_ARABIC_PAST_PERFORMANCE = re.compile(r"(?:عملت|سجلت|لعبت|عدت)")
_ARABIC_QUESTION_GUARD = re.compile(r"(?:^|\s)هل(?:\s|$)")
_ENGLISH_QUESTION_GUARD = re.compile(
    r"\b(?:how\s+(?:many|much|long)|should\s+i|did\s+i|do\s+i|can\s+i|could\s+i|would\s+i)\b"
    r"|\b(?:did|done|completed)\b",
    re.IGNORECASE,
)

_ENGLISH_DAY_PHRASE = re.compile(
    r"\b(?:on|in)\s+(?:my\s+|the\s+)?([a-z][a-z\s-]{0,30}?)\s+days?\b(?!\w)", re.IGNORECASE,
)
_ARABIC_DAY_PHRASE = re.compile(
    r"(?:^|\s)يوم\s+((?:ال)?[\u0600-\u06ff]+(?:\s+(?:ال)?[\u0600-\u06ff]+)*)"
)
#: Day words Players use in Arabic, mapped onto the English day-name words.
_ARABIC_DAY_WORDS = {
    "بول": "pull", "بوش": "push", "دفع": "push", "سحب": "pull", "باك": "back",
    "ظهر": "back", "ضهر": "back", "رجل": "leg", "رجلين": "leg", "ارجل": "legs",
    "صدر": "chest", "كتف": "shoulder", "اكتاف": "shoulder",
    "سفلي": "lower", "علوي": "upper", "دراع": "arm", "ذراع": "arm",
}

_RE_ABSOLUTE_ENGLISH = re.compile(
    r"\b(?:make|set|change|put)\s+(.+?)\s+(?:to\s+)?(\d+)\s+sets?\b", re.IGNORECASE,
)
_RE_COUNT_OF_ENGLISH = re.compile(r"\b(\d+)\s+sets?\s+of\s+(.+)$", re.IGNORECASE)
_RE_PUT_ON_ENGLISH = re.compile(r"\bput\s+(\d+)\s+sets?\s+on\s+(.+)$", re.IGNORECASE)
_RE_BARE_ENGLISH = re.compile(r"^(.+?)\s+(\d+)\s+sets?\s*$", re.IGNORECASE)
_RE_ADD_SET_ENGLISH = re.compile(
    r"\badd\s+(?:an?\s+|one\s+|\d+\s+)sets?\s+to\s+(.+)$", re.IGNORECASE,
)
_RE_MORE_SET_ENGLISH = re.compile(
    r"\b(?:an?\s+|one\s+|\d+\s+)more\s+sets?\s+of\s+(.+)$", re.IGNORECASE,
)
_RE_REMOVE_SET_ENGLISH = re.compile(
    r"\bremove\s+(?:an?\s+|one\s+|\d+\s+)sets?\s+from\s+(.+)$", re.IGNORECASE,
)
_RE_LESS_SET_ENGLISH = re.compile(
    r"\b(?:an?\s+|one\s+|\d+\s+)less\s+sets?\s+of\s+(.+)$", re.IGNORECASE,
)
_RE_ABSOLUTE_ARABIC = re.compile(
    rf"(?:^|\s)(?:خلي|خليه)\s+(.+?)\s+(?:ل\s*)?(\d+|{_ARABIC_SET_NUMBER})\s+{_SET_WORD}"
)
_RE_DOWN_TO_ARABIC = re.compile(
    rf"(?:^|\s)نزل\s+(.+?)\s+(?:ل\s*)?(\d+|{_ARABIC_SET_NUMBER})\s+{_SET_WORD}"
)
_RE_MORE_ARABIC = re.compile(rf"(?:^|\s)زود\s+{_SET_WORD}\s+(?:في|علي|على|ب)\s+(.+)$")
_RE_LESS_ARABIC = re.compile(rf"(?:^|\s)(?:قلل|نقص)\s+{_SET_WORD}\s+من\s+(.+)$")

_NO_SET_CHANGE_OPERATION = {
    "mentioned_muscles": [], "muscles": [], "optional_muscles": [], "required": [],
    "named_request": None, "named_remove": None, "named_change": None,
    "is_remove": False, "is_change": False,
}


def plan_chat_program_edit(
    db: Any, ledger: Any, player_account_id: str, query: str,
    *, base_program: Any | None = None,
    resolved_set_change: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not player_controls_program(db, ledger, player_account_id):
        return {"error": "coach_controls"}
    if resolved_set_change is not None:
        context = _active_program_edit_context(ledger, base_program)
        if context is None:
            return {"error": "no_program"}
        return _plan_set_change(
            db, ledger, player_account_id, query, context,
            {
                "requested_name": str(resolved_set_change.get("exercise_name") or ""),
                "resolved_name": str(resolved_set_change.get("exercise_name") or ""),
                "target_sets": resolved_set_change.get("target_sets"),
                "delta": resolved_set_change.get("delta"),
                "day_phrase": resolved_set_change.get("day_phrase"),
                "arabic": resolved_set_change.get("language") == "ar",
                "resolved_exercise_id": str(resolved_set_change.get("exercise_id") or ""),
                "resolved_exercise_name": str(resolved_set_change.get("exercise_name") or ""),
            },
        )
    set_change = parse_set_change_request(query)
    if set_change is not None:
        context = _active_program_edit_context(ledger, base_program)
        if context is None:
            return {"error": "no_program"}
        return _plan_set_change(db, ledger, player_account_id, query, context, set_change)
    arabic_delete = parse_arabic_delete_request(query)
    if arabic_delete is not None:
        context = _active_program_edit_context(ledger, base_program)
        if context is None:
            return {"error": "no_program"}
        return _plan_arabic_delete(db, ledger, player_account_id, query, context, arabic_delete)
    context = _active_program_edit_context(ledger, base_program)
    if context is None:
        return {"error": "no_program"}
    _active_program, program, planning_ledger, week_order, days = context
    target_days = _resolve_edit_days(db, days, query)
    if not target_days:
        return {"error": "day_not_found"}
    operation = _parse_edit_operation(query)
    if not operation["muscles"] and operation["named_request"] is None and operation["named_remove"] is None and operation["named_change"] is None:
        return {"error": "exercise_not_found"}
    planning = _EditPlanningContext(
        db, ledger, planning_ledger, program, player_account_id, week_order,
        days, target_days, query, operation,
    )
    requests = _build_requested_day_edits(planning)
    if "error" in requests:
        return requests
    return _build_preview_proposal(planning, requests, base_program)


@dataclass
class _EditPlanningContext:
    db: Any
    player_ledger: Any
    planning_ledger: Any
    program: Any
    player_account_id: str
    week_order: int
    days: list[dict[str, Any]]
    target_days: list[dict[str, Any]]
    query: str
    operation: dict[str, Any]


def _build_requested_day_edits(context: _EditPlanningContext) -> dict[str, Any]:
    db, ledger, operation = context.db, context.player_ledger, context.operation
    move_sources = _move_side_delt_sources(
        db, context.days, context.target_days, context.query, operation["required"]
    )
    if move_sources.get("_error"):
        return {"error": "ambiguous_source", "message": "Name one source day for that move."}
    moved_ids = [entry["exercise_id"] for entry in move_sources.values()]
    edit_days = sorted(
        context.target_days + [day for day in context.days if int(day["day_order"]) in move_sources],
        key=lambda day: int(day["day_order"]),
    )
    profile = ledger.get_player_profile() or {}
    generation_context = DayGenerationContext(
        equipment_access=map_equipment_access(profile.get("equipment_access", COMMERCIAL_GYM)),
        limitations=profile.get("injuries_or_limitations", "None"),
        rep_preference=profile.get("rep_preference", "balanced"), recovery_cut=False,
        experience_level=prescription_level_for_profile(profile),
    )
    return _collect_requested_day_edits(context, edit_days, move_sources, moved_ids, generation_context)


def _collect_requested_day_edits(context, edit_days, move_sources, moved_ids, generation_context):
    db, ledger = context.db, context.player_ledger
    context.operation["target_days"] = context.target_days
    operation = context.operation
    name = operation["named_request"]
    candidates = _named_exercise_candidates(db, ledger, name, generation_context)
    if name and not candidates:
        return {"error": "exercise_unavailable", "message": "That exercise is not available with your Equipment access."}
    mentioned = operation["mentioned_muscles"]
    muscle_ids = _exercise_ids_for_muscles(db, mentioned) if mentioned else set()
    removed_ids = _scoped_exercise_ids(db, operation["named_remove"], operation["named_change"],
                                       mentioned, muscle_ids, operation)
    if "error" in removed_ids:
        return removed_ids
    used_ids = {str(item.get("exercise_id")) for day in context.days for item in day.get("exercises", [])}
    used_ids.difference_update(moved_ids)
    requested_days, optional_rows, request_error = _assemble_day_edits(
        context, edit_days, move_sources, candidates, used_ids, removed_ids, generation_context
    )
    if request_error:
        return request_error
    error = _validate_selected_regions(context, requested_days)
    if error:
        return error
    if operation["named_change"] and not any(
        item.exercise_id in removed_ids["changed"] for _day, items in requested_days for item in items
    ):
        return {"error": "exercise_not_on_day"}
    return {"base_requests": requested_days, "optional_rows": optional_rows,
            "move_sources": move_sources}


def _scoped_exercise_ids(db, named_remove, named_change, mentioned, muscle_ids, operation):
    removed = (_operation_scope_ids(db, named_remove, mentioned, muscle_ids)
               if named_remove else (muscle_ids if operation["is_remove"] else set()))
    changed = (_operation_scope_ids(db, named_change[0], mentioned, muscle_ids)
               if named_change else (muscle_ids if operation["is_change"] else set()))
    if (named_remove and not removed) or (named_change and not changed) or (
        (operation["is_remove"] or operation["is_change"]) and mentioned and not muscle_ids
    ):
        return {"error": "exercise_not_found"}
    if operation["is_remove"] and not any(
        str(item.get("exercise_id")) in removed
        for day in operation.get("target_days", []) for item in day.get("exercises", [])
    ):
        return {"error": "exercise_not_on_day"}
    return {"removed": removed, "changed": changed}


def _operation_scope_ids(db, name, mentioned, muscle_ids):
    normalized = re.sub(r"[^a-z0-9]+", " ", name.casefold()).strip()
    if normalized in mentioned or normalized in {"bi", "tri", "side delt", "forearm", "abs"}:
        return set(muscle_ids)
    rows = db.find_exercises_by_name(name, limit=10) or []
    from agent.exercise_match import is_exact_exercise_match

    exact_ids = {
        str(row["id"])
        for row in rows
        if is_exact_exercise_match(name, str(row.get("name") or ""))
        or is_exact_exercise_match(name, str(row.get("source_name") or ""))
    }
    if exact_ids:
        return exact_ids
    return {str(row["id"]) for row in rows}


def _assemble_day_edits(context, edit_days, move_sources, candidates, used_ids, scoped_ids, generation_context):
    operation = context.operation
    moved_target = False
    moved_source = next(iter(move_sources.values()), None)
    requested_days, optional_rows = [], []
    for day in edit_days:
        requested = _retained_exercises(day, move_sources, scoped_ids["removed"],
                                        scoped_ids["changed"], operation)
        if day in context.target_days:
            error = _append_requested_exercises(
                context, day, requested, candidates, used_ids, move_sources,
                moved_source, moved_target, generation_context, optional_rows,
            )
            if error:
                return [], [], error
            if operation["required"] and "side_delts" in operation["required"] and move_sources:
                moved_target = True
        requested_days.append((day, requested))
    if operation["is_remove"] and not scoped_ids["removed"]:
        return [], [], {"error": "exercise_not_on_day"}
    return requested_days, optional_rows, None


def _retained_exercises(day, move_sources, removed_ids, changed_ids, operation):
    source = move_sources.get(int(day["day_order"]))
    return [ProgramEditExercise(index, str(row["exercise_id"]),
        operation["named_change"][1] if operation["named_change"] and str(row["exercise_id"]) in changed_ids
        else program_exercise_working_sets(row)) for index, row in enumerate(day.get("exercises", []))
        if (source is None or index != source["source_index"])
        and not (day in operation.get("target_days", []) and str(row["exercise_id"]) in removed_ids)]


def _append_requested_exercises(context, day, requested, candidates, used_ids, move_sources,
                                moved_source, moved_target, generation_context, optional_rows):
    name = context.operation["named_request"]
    if name:
        candidate = next((row for row in candidates if str(row["id"]) not in used_ids), None)
        if candidate is None:
            return {"error": "exercise_unavailable", "message": "No unused available variation was found."}
        requested.append(ProgramEditExercise(-1, str(candidate["id"]), 2))
        used_ids.add(str(candidate["id"]))
    for muscle in context.operation["required"]:
        candidate, _slot = _select_focus_candidate(muscle, used_ids, generation_context, context.player_ledger)
        exercise_id = moved_source["exercise_id"] if muscle == "side_delts" and move_sources and not moved_target else (str(candidate["id"]) if candidate else None)
        if exercise_id is None:
            return {"error": "exercise_unavailable", "muscle": muscle}
        requested.append(ProgramEditExercise(-1, exercise_id,
            moved_source["target_sets"]
            if moved_source is not None and exercise_id == moved_source["exercise_id"]
            else 2))
        used_ids.add(exercise_id)
    for muscle in context.operation["optional_muscles"]:
        candidate, slot = _select_focus_candidate(muscle, used_ids, generation_context, context.player_ledger)
        if candidate is not None:
            used_ids.add(str(candidate["id"]))
            optional_rows.append({"day_order": int(day["day_order"]), "week_order": context.week_order,
                "muscle": muscle, "exercise_id": str(candidate["id"]),
                "name": candidate.get("display_name") or candidate.get("name"), "sets": 2, "slot": slot})
    return None


def _validate_selected_regions(context, requested_days):
    from agent.program_rules import exercise_mechanic
    lower_muscles = {"quads", "hamstrings", "glutes", "calves", "adductors"}
    for day, requested in requested_days:
        day_region = "lower" if _is_lower_day(context.db, day) else "upper"
        for item in requested:
            if item.source_index >= 0:
                continue
            candidate = context.db.get_exercise_library_entry(item.exercise_id) or {}
            muscle = str(candidate.get("primary_muscle") or candidate.get("target_muscle") or "").casefold()
            exercise_region = "lower" if muscle in lower_muscles else "upper"
            if exercise_mechanic(candidate) == "compound" and exercise_region != day_region:
                name = candidate.get("display_name") or candidate.get("name") or "That exercise"
                return {"error": "opposite_region_compound",
                        "message": f"{name} is a compound lift; place it on a {exercise_region} day."}
    return None


def _build_preview_proposal(context, requests, base_program):
    program, days = context.program, requests["base_requests"]
    edits = [_build_edit(day, items, program.version, context.player_account_id, context.week_order)
             for day, items in days]
    preview = edit_active_program_days(context.db, context.planning_ledger, edits)
    if "code" in preview:
        return {"error": preview["code"], "message": preview.get("message")}
    changed_ids = set()
    removed_by_day: dict[tuple[int, int], list[str]] = {}
    for day, items in days:
        original = day.get("exercises", [])
        kept_indices = {item.source_index for item in items if item.source_index >= 0}
        removed_names = [
            str(row.get("exercise_name") or "")
            for index, row in enumerate(original)
            if index not in kept_indices and row.get("exercise_name")
        ]
        if removed_names:
            removed_by_day[(context.week_order, int(day["day_order"]))] = removed_names
        for item in items:
            if item.source_index < 0 or item.target_sets != program_exercise_working_sets(original[item.source_index]):
                changed_ids.add((context.week_order, int(day["day_order"]), item.exercise_id))
    selected_preview_days = preview.get("days", []) if base_program is not None else [day for day, _ in days]
    preview_days = _preview_days(
        preview, selected_preview_days, requested_ids=changed_ids, removed_by_day=removed_by_day
    )
    optional_rows = requests["optional_rows"]
    if optional_rows:
        preview, preview_days, optional_rows = _preview_optional_edits(
            context, days, optional_rows, preview, preview_days
        )
        if base_program is not None:
            preview_days = _preview_days(preview, preview.get("days", []),
                {option["exercise_id"] for option in optional_rows}, requested_ids=changed_ids)
    proposal = {"expected_version": program.version,
        "original_query": context.query,
        **({"rebuild_base_program": base_program.model_dump() if hasattr(base_program, "model_dump") else base_program} if base_program is not None else {}),
        "rebuild_label": base_program is not None,
        **({"rebuild_frequency": program.weekly_frequency} if base_program is not None else {}),
        "week_order": context.week_order,
        "days": [{"day_name": day["day_name"], "day_order": int(day["day_order"]),
            "week_order": context.week_order, "exercises": [_exercise_payload(item) for item in items]}
            for day, items in days],
        "optional": optional_rows, "preview_days": preview_days,
        "profile_fingerprint": _profile_fingerprint(context.player_ledger.get_player_profile() or {}),
        "warnings": preview.get("volume_warnings", [])}
    prescriptions = {(int(day.get("week_order", 1)), int(day["day_order"]), str(row.get("exercise_id"))): row
        for day in preview.get("days", []) for row in day.get("exercises", [])}
    for day in proposal["days"]:
        for exercise in day["exercises"]:
            if exercise["source_index"] < 0:
                row = prescriptions.get((int(day["week_order"]), int(day["day_order"]), exercise["exercise_id"]))
                if row:
                    exercise["prescription"] = _stored_prescription(row)
    return {"proposal": proposal, "version": program.version}


def _preview_optional_edits(context, days, optional_rows, preview, preview_days):
    by_order = {int(day["day_order"]): list(items) for day, items in days}
    for option in optional_rows:
        by_order[option["day_order"]].append(ProgramEditExercise(-1, option["exercise_id"], 2))
    optional_edits = [_build_edit(day, by_order[int(day["day_order"])], context.program.version,
        context.player_account_id, context.week_order) for day, _ in days]
    optional_preview = edit_active_program_days(context.db, context.planning_ledger, optional_edits)
    if "code" in optional_preview:
        return preview, preview_days, []
    selected = {row["exercise_id"] for row in optional_rows}
    preview_days = _preview_days(optional_preview, [day for day, _ in days], selected)
    prescriptions = {(int(day["day_order"]), str(exercise.get("exercise_id"))): exercise
        for day in optional_preview.get("days", []) for exercise in day.get("exercises", [])}
    for option in optional_rows:
        row = prescriptions.get((option["day_order"], option["exercise_id"]), {})
        option.update({"reps_min": row.get("target_reps_min"), "reps_max": row.get("target_reps_max"),
            "rir": 10 - float(row.get("target_rpe", 8.5)), "rest_seconds": row.get("rest_seconds"),
            "prescription": _stored_prescription(row) if row else None})
    preview["volume_warnings"] = optional_preview.get("volume_warnings", preview.get("volume_warnings", []))
    return preview, preview_days, optional_rows


class _PlanningLedger:
    def __init__(self, ledger: Any, current: Any):
        self._ledger = ledger
        self.current = current

    def get_active_program(self):
        return self.current

    def save_training_program(self, *args, **kwargs):
        saved = self._ledger.save_training_program(*args, **kwargs)
        self.current = self._ledger.get_active_program()
        return saved

    def __getattr__(self, name):
        return getattr(self._ledger, name)


def _active_program_edit_context(ledger, base_program):
    active = ledger.get_active_program()
    if active is None:
        return None
    program = active
    if base_program is not None:
        from agent.ProgramState import PersistedProgramSchema
        payload = base_program.model_dump() if hasattr(base_program, "model_dump") else dict(base_program)
        payload["version"] = active.version
        program = PersistedProgramSchema.model_validate(payload)
    position = ledger.get_program_position(active)
    week = 1 if base_program is not None else int(position.current_week)
    days = [day for day in program.model_dump().get("days", [])
            if int(day.get("week_order", 1)) == week]
    return active, program, _PlanningLedger(ledger, program), week, days


def _resolve_edit_days(db, days, query):
    lower_requested = bool(re.search(LOWER_TERMS, query, re.IGNORECASE))
    upper_requested = bool(re.search(r"\b(?:upper|upper body)\b|أيام الجزء العلوي", query, re.IGNORECASE))
    region = "lower" if lower_requested else "upper" if upper_requested else None
    targets = ([day for day in days if (_is_lower_day(db, day) if region == "lower"
                else _is_upper_day(db, day))] if region else [
        day for day in days if str(day.get("day_name", "")).casefold() in query.casefold()
    ])
    return targets


def _parse_edit_operation(query):
    mentioned = [muscle for muscle, pattern in MUSCLE_TERMS.items()
                 if re.search(pattern, query, re.IGNORECASE)]
    arabic = {"biceps": r"باي|بايسبس", "triceps": r"تراي|ترايسبس",
              "side_delts": r"كتف\s*جانبي|الكتف\s*الجانبي",
              "forearms": r"سواعد|الساعد"}
    mentioned.extend(muscle for muscle, pattern in arabic.items()
                      if re.search(pattern, query) and muscle not in mentioned)
    named_remove = _named_remove_request(query)
    named_change = _named_set_change(query)
    removing = named_remove is not None or bool(
        re.search(r"\b(?:remove|take|delete)\b|شيل|احذف|امسح|الغي|ألغي|الغى|ألغى|ألغ", query, re.I)
    )
    changing = named_change is not None or bool(re.search(r"\b(?:change|set)\b", query, re.I))
    muscles = mentioned if not removing and not changing else []
    optional = [muscle for muscle in muscles
                if re.search(rf"\bmaybe\s+{re.escape(muscle.replace('_', ' '))}\b", query, re.I)
                or (muscle == "forearms" and re.search(r"\bmaybe\s+(?:forearms?|forearm)\b", query, re.I))]
    return {"mentioned_muscles": mentioned, "muscles": muscles,
            "optional_muscles": optional,
            "required": [muscle for muscle in muscles if muscle not in optional],
            "named_request": _named_add_request(query) if not muscles and not removing and not changing else None,
            "named_remove": named_remove, "named_change": named_change,
            "is_remove": removing, "is_change": changing}


def _select_focus_candidate(muscle: str, used_ids: set[str], context: Any, ledger: Any):
    policy = FOCUS_EXTRA_TABLE[muscle]
    for slot in policy["candidate_slots"]:
        candidate = _eligible_focus_candidate(policy, slot, used_ids, context, ledger)
        if candidate:
            return candidate, slot
    return None, None


def _move_side_delt_sources(db, days, target_days, query, muscles):
    if "side_delts" not in muscles or not re.search(r"\bmove\b|انقل", query, re.IGNORECASE):
        return {}
    target_orders = {int(day["day_order"]) for day in target_days}
    explicit = re.search(r"\bfrom\s+(?:my\s+)?(.+?)(?:\s+to\s+|$)", query, re.IGNORECASE)
    source_name = explicit.group(1).strip(" .,!?" ) if explicit else None
    matches = []
    for day in days:
        if int(day["day_order"]) in target_orders:
            continue
        if source_name and str(day.get("day_name", "")).casefold() != source_name.casefold():
            continue
        for index, item in enumerate(day.get("exercises", [])):
            entry = db.get_exercise_library_entry(str(item.get("exercise_id"))) or {}
            name = str(entry.get("display_name") or entry.get("name") or item.get("exercise_name") or "")
            if re.search(r"lateral\s*raises?", name, re.IGNORECASE):
                matches.append({int(day["day_order"]): {
                    "source_index": index,
                    "exercise_id": str(item["exercise_id"]),
                    "target_sets": program_exercise_working_sets(item),
                }})
    if len(matches) > 1:
        return {"_error": True}
    return matches[0] if matches else {}


def _named_add_request(query):
    match = re.search(
        r"\b(?:add|put)\s+(.+?)\s+(?:to|on|onto)\s+(?:my\s+)?(?:leg|legs|lower|upper)\s+days?\b",
        query, re.IGNORECASE,
    )
    return match.group(1).strip(" .,!?") if match else None


def _named_remove_request(query):
    match = re.search(
        r"\b(?:remove|take)\s+(.+?)\s+(?:from|off)\s+(?:my\s+)?(?:leg|legs|lower|upper)\s+days?\b",
        query, re.IGNORECASE,
    )
    return match.group(1).strip(" .,!?") if match else None


def _named_set_change(query):
    match = re.search(
        r"\b(?:change|set)\s+(.+?)\s+to\s+(\d+)\s+sets?\s+(?:on|in)\s+(?:my\s+)?(?:leg|legs|lower|upper)\s+days?\b",
        query, re.IGNORECASE,
    )
    return (match.group(1).strip(" .,!?"), int(match.group(2))) if match else None


def _normalize_set_change_text(query: str) -> str:
    text = unicodedata.normalize("NFKC", str(query or ""))
    text = normalize_arabic_text(text.translate(ARABIC_INDIC_DIGITS).casefold())
    text = re.sub(r"([اي])\1+", r"\1", text)
    return re.sub(r"[ \t]+", " ", text).strip()


def _set_change_excluded(text: str) -> bool:
    """Questions and past-tense history never count as a set change (#900)."""
    if _ENGLISH_QUESTION_GUARD.search(text):
        return True
    if _ARABIC_SCRIPT.search(text) and (
        _ARABIC_COUNT_QUESTION.search(text)
        or _ARABIC_PAST_PERFORMANCE.search(text)
        or _ARABIC_QUESTION_GUARD.search(text)
    ):
        return True
    return False


def _clean_set_change_name(name: str) -> str:
    name = re.sub(
        r"\s+(?:on|in)\s+(?:my\s+|the\s+)?[a-z][a-z\s-]*?\s+days?\s*$",
        "", name, flags=re.IGNORECASE,
    )
    name = re.sub(r"\s+(?:في|على)\s+يوم\s+.*$", "", name)
    name = name.strip(" .,!?؟،:;«»\"'-")
    name = re.sub(r"^(?:the|my|a|an)\s+", "", name, flags=re.IGNORECASE)
    name = re.sub(r"^(?:في|من|علي|على|ل)\s+", "", name)
    return re.sub(r"\s+", " ", name).strip()


def _set_change_day_phrase(text: str) -> str | None:
    match = _ENGLISH_DAY_PHRASE.search(text)
    if match:
        return match.group(1).strip()
    match = _ARABIC_DAY_PHRASE.search(text)
    if not match:
        return None
    translated = []
    for word in match.group(1).split():
        stem = word[2:] if word.startswith("ال") and len(word) > 2 else word
        english = _ARABIC_DAY_WORDS.get(stem)
        if english is None:
            return None
        translated.append(english)
    return " ".join(translated)


def _resolve_set_change_name(name: str) -> str:
    expanded = name
    if _ARABIC_SCRIPT.search(name):
        from agent.exercise_match import translate_arabic_exercise_name

        expanded = translate_arabic_exercise_name(name)
    return expand_fitness_abbreviations(expanded)


def parse_set_change_request(query: str) -> Any | None:
    """A set-count change on one exercise, parsed in code (#900), or None.

    The legacy "change X to N sets on leg days" form keeps its existing
    planning flow, and questions or past-tense history stay excluded.
    """
    text = _normalize_set_change_text(query)
    if not text or _set_change_excluded(text) or _named_set_change(query) is not None:
        return None
    if _named_add_request(text) or _named_remove_request(text):
        return None
    arabic = bool(_ARABIC_SCRIPT.search(text))
    target_sets: int | None = None
    delta: int | None = None
    name: str | None = None
    match = _RE_ABSOLUTE_ENGLISH.search(text)
    if match:
        name, target_sets = match.group(1), int(match.group(2))
    elif not arabic:
        match = _RE_COUNT_OF_ENGLISH.search(text)
        if match:
            target_sets, name = int(match.group(1)), match.group(2)
        else:
            match = _RE_PUT_ON_ENGLISH.search(text)
            if match:
                target_sets, name = int(match.group(1)), match.group(2)
            else:
                match = _RE_BARE_ENGLISH.search(text)
                if match:
                    name, target_sets = match.group(1), int(match.group(2))
    if name is None:
        match = _RE_ABSOLUTE_ARABIC.search(text) or _RE_DOWN_TO_ARABIC.search(text)
        if match:
            name, number = match.group(1), match.group(2)
            target_sets = int(number) if number.isdigit() else ARABIC_SET_NUMBER_WORDS[number]
    if name is None:
        for pattern, delta_value in (
            (_RE_ADD_SET_ENGLISH, 1), (_RE_MORE_SET_ENGLISH, 1),
            (_RE_REMOVE_SET_ENGLISH, -1), (_RE_LESS_SET_ENGLISH, -1),
            (_RE_MORE_ARABIC, 1), (_RE_LESS_ARABIC, -1),
        ):
            match = pattern.search(text)
            if match:
                delta, name = delta_value, match.group(1)
                break
    if name is None or not re.search(r"[a-z\u0600-\u06ff]", name):
        return None
    name = _clean_set_change_name(name)
    if not name:
        return None
    return {
        "requested_name": name, "resolved_name": _resolve_set_change_name(name),
        "target_sets": target_sets, "delta": delta,
        "day_phrase": _set_change_day_phrase(text), "arabic": arabic,
    }


def _set_change_reply_language(query: str) -> str:
    from core.reply_language import resolve_reply_language

    return resolve_reply_language(query, "en")


def _as_written(query: str, name: str) -> str:
    """The Player's own spelling of a parsed name; parsing lowercases it (#900)."""
    words = [re.escape(word) for word in name.split()]
    match = re.search(r"\s+".join(words), str(query or ""), re.IGNORECASE) if words else None
    return match.group(0) if match else name


def _set_change_fixed_reply(query: str, resolution: dict[str, Any], change: dict[str, Any]) -> dict[str, Any]:
    change = {**change, "resolved_name": _as_written(query, change["requested_name"])}
    language = _set_change_reply_language(query)
    if resolution["kind"] == "ambiguous":
        names = "، ".join(resolution["names"]) if language == "ar" else ", ".join(resolution["names"])
        more_than_three = bool(resolution.get("more_than_three"))
        if language == "ar":
            if more_than_three:
                message = (
                    f"في أكتر من تمرين مطابق لـ{change['resolved_name']}، الأقرب: {names}. "
                    "تقصد أنهي واحد؟ اكتب اسم التمرين كامل."
                )
            else:
                message = f"في أكتر من تمرين مطابق لـ{change['resolved_name']}: {names}. تقصد أنهي واحد؟"
        else:
            if more_than_three:
                message = (
                    f"Several program exercises match {change['resolved_name']} — closest are {names}. "
                    "Which one did you mean? Please share a fuller name."
                )
            else:
                message = (
                    f"Several program exercises match {change['resolved_name']}: "
                    f"{names}. Which one did you mean?"
                )
        return {
            "error": "set_change_ambiguous",
            "message": message,
            "candidates": list(resolution.get("candidates") or ()),
            "more_than_three": more_than_three,
            "set_change": change,
        }
    closest = resolution.get("closest") or []
    if language == "ar":
        near = f" الأقرب: {'، '.join(closest)}." if closest else ""
        message = f"{change['resolved_name']} مش موجود في برنامجك.{near} تقصد أنهي واحد؟"
    else:
        near = f" Closest: {', '.join(closest)}." if closest else ""
        message = f"{change['resolved_name']} isn't in your program.{near} Which one did you mean?"
    return {
        "error": "set_change_not_in_program",
        "message": message,
        "candidates": list(resolution.get("candidates") or ()),
        "set_change": change,
    }


def _set_change_already_reply(query: str, name: str, count: int) -> dict[str, Any]:
    if _set_change_reply_language(query) == "ar":
        count_text = "مجموعة واحدة" if count == 1 else f"{count} مجموعات"
        return {"error": "set_change_already",
                "message": f"{name} بالفعل عنده {count_text}. مفيش حاجة تتغير."}
    return {"error": "set_change_already",
            "message": f"{name} is already at {count} set{'s' if count != 1 else ''}. Nothing to change."}


def _set_change_range_reply(query: str) -> dict[str, Any]:
    if _set_change_reply_language(query) == "ar":
        return {"error": "set_change_out_of_range",
                "message": f"عدد المجموعات من 1 لـ {MAX_PROGRAM_SETS}. مفيش حاجة اتغيرت."}
    return {"error": "set_change_out_of_range",
            "message": f"Set counts stay between 1 and {MAX_PROGRAM_SETS}. Nothing changed."}


def _resolve_set_change_exercise(days: Any, resolved_name: str) -> dict[str, Any]:
    """Place the named exercise on the given program days (#900, #1089).

    Uses the unified #1089 rules: exact name wins, one fit uses it, two or
    three fits return candidates for buttons, more than three fits ask for a
    fuller name with the closest three, and no fit returns the closest three.
    """
    from agent.exercise_match import (
        SUBSTITUTION_SOURCE_SIMILARITY_THRESHOLD,
        closest_program_exercises,
        resolve_program_exercise,
        resolve_program_exercise_by_whole_words,
    )

    view = days if hasattr(days, "days") else SimpleNamespace(days=list(days))
    resolved = resolve_program_exercise(list(view.days), resolved_name)
    if resolved.ambiguous:
        candidates = list(resolved.ambiguous)
        return {
            "kind": "ambiguous",
            "names": [item["name"] for item in candidates],
            "candidates": candidates,
            "more_than_three": resolved.more_than_three,
        }
    if (
        resolved.exercise is not None
        and resolved.similarity >= SUBSTITUTION_SOURCE_SIMILARITY_THRESHOLD
    ):
        return _set_change_resolved(
            view, str(resolved.exercise.exercise_id), resolved.exercise.exercise_name
        )
    whole = resolve_program_exercise_by_whole_words(list(view.days), resolved_name)
    if whole.source is not None:
        exercise = whole.source[1]
        return _set_change_resolved(view, str(exercise.exercise_id), exercise.exercise_name)
    if whole.candidates:
        candidates = list(whole.candidates)
        return {
            "kind": "ambiguous",
            "names": [item["name"] for item in candidates],
            "candidates": candidates,
            "more_than_three": False,
        }
    closest = closest_program_exercises(view, resolved_name, limit=3)
    return {
        "kind": "missing",
        "closest": [item["name"] for item in closest],
        "candidates": closest,
    }


def _set_change_resolved(view: Any, exercise_id: str, exercise_name: str) -> dict[str, Any]:
    day_orders = sorted({
        int(day.day_order) for day in view.days
        if any(str(exercise.exercise_id) == exercise_id for exercise in day.exercises)
    })
    return {"kind": "resolved", "exercise_id": exercise_id,
            "exercise_name": exercise_name, "day_orders": day_orders}


def _plan_set_change(
    db: Any, ledger: Any, player_account_id: str, query: str,
    context: Any, change: dict[str, Any],
) -> dict[str, Any]:
    _active, program, planning_ledger, week_order, days = context
    week_days = [
        day for day in program.days
        if int(getattr(day, "week_order", 1) or 1) == int(week_order)
    ]
    requested_day = None
    if change["day_phrase"]:
        from agent.assistant_graph import _resolve_arabic_day

        requested_day = _resolve_arabic_day(SimpleNamespace(days=week_days), change["day_phrase"])
        if requested_day is None:
            return {"error": "day_not_found",
                    "message": _set_change_day_not_found_reply(query)}
        scope = [requested_day]
    else:
        scope = week_days
    if change.get("resolved_exercise_id"):
        resolved = _set_change_resolved(
            SimpleNamespace(days=scope),
            str(change["resolved_exercise_id"]),
            str(change.get("resolved_exercise_name") or change["resolved_name"]),
        )
        if not resolved["day_orders"] and requested_day is not None:
            scope = week_days
            resolved = _set_change_resolved(
                SimpleNamespace(days=scope),
                str(change["resolved_exercise_id"]),
                str(change.get("resolved_exercise_name") or change["resolved_name"]),
            )
        if not resolved["day_orders"]:
            closest = _resolve_set_change_exercise(scope, change["resolved_name"])
            return _set_change_fixed_reply(query, closest, change)
    else:
        resolved = _resolve_set_change_exercise(scope, change["resolved_name"])
        if resolved["kind"] != "resolved" and requested_day is not None:
            # Swap precedent (#808, owner decision 2026-11-24): when the named day
            # lacks the exercise, change it on every day that holds it.
            scope = week_days
            resolved = _resolve_set_change_exercise(scope, change["resolved_name"])
        if resolved["kind"] != "resolved":
            return _set_change_fixed_reply(query, resolved, change)
    if change["target_sets"] is not None and not 1 <= change["target_sets"] <= MAX_PROGRAM_SETS:
        return _set_change_range_reply(query)
    holding = [
        day for day in scope
        if int(day.day_order) in set(resolved["day_orders"])
    ]
    dict_by_order = {int(day["day_order"]): day for day in days}
    requested_days, target_dict_days = [], []
    exercise_name = resolved["exercise_name"]
    new_counts: dict[int, int] = {}
    changed = False
    for day in holding:
        dict_day = dict_by_order.get(int(day.day_order))
        if dict_day is None:
            continue
        items = []
        for index, row in enumerate(dict_day.get("exercises", [])):
            exercise_id = str(row["exercise_id"])
            if exercise_id != resolved["exercise_id"]:
                items.append(ProgramEditExercise(index, exercise_id, program_exercise_working_sets(row)))
                continue
            current = program_exercise_working_sets(row)
            new_sets = (change["target_sets"] if change["target_sets"] is not None
                        else max(1, min(MAX_PROGRAM_SETS, current + (change["delta"] or 0))))
            items.append(ProgramEditExercise(index, exercise_id, new_sets))
            exercise_name = str(row.get("exercise_name") or exercise_name)
            new_counts[int(day.day_order)] = new_sets
            changed = changed or new_sets != current
        requested_days.append((dict_day, items))
        target_dict_days.append(dict_day)
    if not requested_days or not changed:
        return _set_change_already_reply(query, exercise_name,
                                         next(iter(new_counts.values()), change["target_sets"] or 0))
    operation = {**_NO_SET_CHANGE_OPERATION, "target_days": target_dict_days}
    planning = _EditPlanningContext(
        db, ledger, planning_ledger, program, player_account_id, week_order,
        days, target_dict_days, query, operation,
    )
    return _build_preview_proposal(planning, {
        "base_requests": requested_days, "optional_rows": [], "move_sources": {},
    }, None)


def _set_change_day_not_found_reply(query: str) -> str:
    if _set_change_reply_language(query) == "ar":
        return "مقدرتش ألاقي اليوم ده في برنامجك. مفيش حاجة اتغيرت."
    return "I couldn't find that day in your program. Nothing changed."


# --- #1235: Arabic delete-exercise requests (with or without a day) ----------

_RE_ARABIC_DELETE_COMMAND = re.compile(
    r"^(?:(?:لو\s+سمحت|من\s+فضلك)\s+)?"
    r"(?:(?:عايز|عاوز)\s+(?:اشيل|احذف|امسح|الغي)\s+|(?:احذف|امسح|شيل|الغي|الغ)\s+)"
    r"(.+?)\s*[.!]*$"
)
_RE_ARABIC_DELETE_TIME_OR_WEEKDAY = re.compile(
    r"(?<![\u0600-\u06ff])(?:"
    r"النهارده|النهاردا|اليوم|بكره|بكرا|غدا|بعد\s+بكره|بعد\s+بكرا"
    r"|الاسبوع\s+(?:ده|الجاي|القادم)|هذا\s+الاسبوع"
    r"|(?:ال)?(?:سبت|احد|حد|اتنين|اثنين|تلات|ثلاثاء|اربع|اربعاء|خميس|جمعه)"
    r")(?![\u0600-\u06ff])"
)
_RE_ARABIC_REPLACE_CLAUSE = re.compile(
    r"(?:^|\s)و\s*(?:احط|حط|اضيف|ضيف|خلي)(?:لي)?(?:\s|$)"
    r"|(?<![\u0600-\u06ff])(?:مكانه|مكانها|بداله|بدالها|بدله|بدلها)(?![\u0600-\u06ff])"
)
_RE_ARABIC_DELETE_EXCLUDED = re.compile(
    r"^(?:هل|ينفع|ازاي|كيف|ليه|متي|امتي|فين|مش|ما|لا)(?=\s|$)"
    r"|(?<![\u0600-\u06ff])(?:"
    r"فطار|فطور|غدا|غداء|عشا|عشاء|سناك|وجبه|وجبات|اكل|طعام|دايت|سعرات|بروتين|سجل\s+الاكل|سجل\s+الطعام|السجل"
    r"|تمرينه|التمرينه|جلسه|الجلسه|حصه|الحصه|امبارح|البارح|الماضي|السابق|سجلته|سجلتها|عملته|عملتها|لعبته|لعبتها|اللي\s+فات"
    r"|تفضيل|التفضيل|تفضيلات|التفضيلات|تفضيلي|معلومه|المعلومه|ذاكره|الذاكره|ذاكرتك|المحفوظ|المحفوظه"
    r"|(?:ال)?(?:ديلود|تخفيف)"
    r")(?![\u0600-\u06ff])"
)
_RE_ARABIC_DELETE_SET_WORD = re.compile(rf"(?<![\u0600-\u06ff]){_SET_WORD}(?![\u0600-\u06ff])")
#: Short gym words for a muscle that WEAK_POINT_ALIASES does not carry.
_ARABIC_GYM_MUSCLE_WORDS = {
    "باي": "biceps", "تراي": "triceps", "سواعد": "forearms", "ساعد": "forearms",
    "كتف جانبي": "side_delts", "الكتف الجانبي": "side_delts",
}
_RE_ARABIC_DELETE_DAY_SCOPE = re.compile(
    r"(?:^|\s)(?:من|في)\s+(?:يوم|ايام)\s+(.+)$"
)
_RE_ARABIC_DELETE_REGION_SCOPE = re.compile(
    r"(?:^|\s)(?:من|في)\s+(?:الجزء\s+(السفلي|العلوي))(?:\s|$)"
)
_RE_ARABIC_DELETE_PROGRAM_SCOPE = re.compile(
    r"(?:^|\s)(?:من|في)\s+(?:البرنامج|برنامجي|الجدول|جدولي)(?:\s|$)"
)
_RE_ARABIC_MULTI_SPLIT = re.compile(
    r"\s+(?:و\s+|وكمان\s+|و(?=ال|تمرين|تمارين))|\s*،\s*"
)


def is_arabic_workout_cancel(query: str) -> bool:
    """True for cancelling/skipping a dated workout (e.g. 'الغي تمرين النهارده', 'الغي تمرين يوم الخميس')."""
    text = _normalize_set_change_text(query)
    if not text or not _ARABIC_SCRIPT.search(text):
        return False
    return bool(_RE_ARABIC_DELETE_COMMAND.match(text) and _RE_ARABIC_DELETE_TIME_OR_WEEKDAY.search(text))


def _muscle_alias_lookup() -> dict[str, str]:
    from core.weak_point_suggestions import WEAK_POINT_ALIASES

    table: dict[str, str] = dict(_ARABIC_GYM_MUSCLE_WORDS)
    for muscle, words in WEAK_POINT_ALIASES:
        for word in words:
            norm = _normalize_set_change_text(word)
            if norm and norm not in table:
                table[norm] = muscle
    return table


_MUSCLE_ALIAS_MAP: dict[str, str] | None = None


def _match_muscle_only(name: str) -> str | None:
    """Exact match against the repo's WEAK_POINT_ALIASES vocabulary (#1235).

    Returns a muscle key only when the whole target names a muscle/body part
    (e.g. 'الصدر', 'البطن', 'الكتف'), never when it is part of an exercise name
    like 'ضغط الصدر' or 'سحب الظهر'.
    """
    global _MUSCLE_ALIAS_MAP
    if _MUSCLE_ALIAS_MAP is None:
        _MUSCLE_ALIAS_MAP = _muscle_alias_lookup()
    norm = _normalize_set_change_text(name)
    if not norm:
        return None
    if norm in _MUSCLE_ALIAS_MAP:
        return _MUSCLE_ALIAS_MAP[norm]
    if " " not in norm and norm.startswith("ال") and len(norm) > 3:
        return _MUSCLE_ALIAS_MAP.get(norm[2:])
    return None


def _split_arabic_delete_targets(body: str) -> list[str]:
    parts = [
        re.sub(r"^(?:تمرين|تمارين)\s+", "", part).strip()
        for part in _RE_ARABIC_MULTI_SPLIT.split(body)
    ]
    parts = [re.sub(r"^ال\s+", "", part).strip(" .,!?؟،:;«»\"'-") for part in parts]
    return [part for part in parts if part and re.search(r"[a-z\u0600-\u06ff]", part)]


def _translate_arabic_day_phrase(raw_day: str) -> str:
    cleaned = raw_day.strip(" .,!?؟،:;\"'-")
    if not cleaned:
        return ""
    if not _ARABIC_SCRIPT.search(cleaned):
        return cleaned
    translated = []
    for word in cleaned.split():
        stem = word[2:] if word.startswith("ال") and len(word) > 2 else word
        english = _ARABIC_DAY_WORDS.get(stem)
        if english is None:
            if not _ARABIC_SCRIPT.search(word):
                translated.append(word)
            else:
                return cleaned
        else:
            translated.append(english)
    return " ".join(translated)


def parse_arabic_delete_request(query: str) -> dict[str, Any] | None:
    """Parse an Arabic delete-exercise request, with or without a day (#1235)."""
    raw = str(query or "").strip()
    if not raw or raw.endswith(("?", "؟")):
        return None
    text = _normalize_set_change_text(raw)
    if (
        not text
        or not _ARABIC_SCRIPT.search(text)
        or _RE_ARABIC_DELETE_TIME_OR_WEEKDAY.search(text)
        or _RE_ARABIC_REPLACE_CLAUSE.search(text)
        or _RE_ARABIC_DELETE_EXCLUDED.search(text)
        or _RE_ARABIC_DELETE_SET_WORD.search(text)
    ):
        return None
    match = _RE_ARABIC_DELETE_COMMAND.match(text)
    if not match:
        return None
    body = re.sub(r"\s+(?:لو\s+سمحت|من\s+فضلك)$", "", match.group(1).strip()).strip()
    if not body:
        return None

    day_phrase: str | None = None
    has_program_scope = False

    day_match = _RE_ARABIC_DELETE_DAY_SCOPE.search(body)
    if day_match:
        has_program_scope = True
        day_phrase = _translate_arabic_day_phrase(day_match.group(1))
        body = body[:day_match.start()].strip()
    else:
        region_match = _RE_ARABIC_DELETE_REGION_SCOPE.search(body)
        if region_match:
            has_program_scope = True
            day_phrase = "lower" if region_match.group(1) == "السفلي" else "upper"
            body = (body[:region_match.start()] + " " + body[region_match.end():]).strip()

    program_match = _RE_ARABIC_DELETE_PROGRAM_SCOPE.search(body)
    if program_match:
        has_program_scope = True
        body = (body[:program_match.start()] + " " + body[program_match.end():]).strip()

    explicit_exercise_word = bool(re.match(r"^(?:تمرين|تمارين)\s+", body))
    body = re.sub(r"^(?:تمرين|تمارين)\s+", "", body).strip()
    body = re.sub(r"^ال\s+", "", body).strip(" .,!?؟،:;«»\"'-")
    if not body or not re.search(r"[a-z\u0600-\u06ff]", body):
        return None
    # Bare day reference with no exercise name (e.g. "شيل تمرين يوم الرجل").
    if re.match(r"^(?:يوم|ايام)\s+", body):
        return None

    muscle_key = _match_muscle_only(body)
    if muscle_key is not None:
        return {
            "requested_name": body,
            "resolved_name": body,
            "targets": [(body, body)],
            "muscle_key": muscle_key,
            "day_phrase": day_phrase,
            "has_program_scope": has_program_scope,
            "explicit_exercise_word": explicit_exercise_word,
        }

    parts = _split_arabic_delete_targets(body)
    if not parts:
        return None
    targets = [(part, _resolve_set_change_name(part)) for part in parts]
    return {
        "requested_name": parts[0],
        "resolved_name": targets[0][1],
        "targets": targets,
        "muscle_key": None,
        "day_phrase": day_phrase,
        "has_program_scope": has_program_scope,
        "explicit_exercise_word": explicit_exercise_word,
    }


def is_known_arabic_delete_target(
    parsed: dict[str, Any], *, program: Any | None = None, store: Any | None = None
) -> bool:
    """True when a day-less Arabic delete request names a recognizable exercise (#1235)."""
    if parsed.get("muscle_key"):
        return True
    targets = parsed.get("targets") or [(parsed.get("requested_name") or "", parsed.get("resolved_name") or "")]
    for raw_part, resolved_part in targets:
        requested_name = str(raw_part or "").strip()
        resolved_name = str(resolved_part or "").strip()
        if not resolved_name:
            continue
        if resolved_name.casefold() != requested_name.casefold() and not _ARABIC_SCRIPT.search(resolved_name):
            return True
        if program is not None and getattr(program, "days", None):
            resolution = _resolve_set_change_exercise(program.days, resolved_name)
            if resolution["kind"] in {"resolved", "ambiguous"}:
                return True
        if store is not None and hasattr(store, "find_exercises_by_name") and not _ARABIC_SCRIPT.search(resolved_name):
            if store.find_exercises_by_name(resolved_name, limit=1):
                return True
    return False


def _resolve_arabic_delete_days(db, week_days, dict_by_order, day_phrase: str):
    from agent.assistant_graph import _resolve_arabic_day

    requested = _resolve_arabic_day(SimpleNamespace(days=week_days), day_phrase)
    if requested is not None:
        return [requested]
    lowered = day_phrase.strip().casefold()
    if lowered in {"leg", "legs", "lower"}:
        return [d for d in week_days if _is_lower_day(db, dict_by_order[int(d.day_order)])]
    if lowered == "upper":
        return [d for d in week_days if _is_upper_day(db, dict_by_order[int(d.day_order)])]
    words = set(re.findall(r"[a-z0-9]+", lowered))
    if words:
        matches = [
            day for day in week_days
            if words <= set(re.findall(r"[a-z0-9]+", str(day.day_name).casefold()))
        ]
        if matches:
            return matches
    return []


def _plan_arabic_delete(
    db: Any, ledger: Any, player_account_id: str, query: str,
    context: Any, delete_req: dict[str, Any],
) -> dict[str, Any]:
    _active, program, planning_ledger, week_order, days = context
    week_days = [
        day for day in program.days
        if int(getattr(day, "week_order", 1) or 1) == int(week_order)
    ]
    dict_by_order = {int(day["day_order"]): day for day in days}
    if delete_req["day_phrase"]:
        scope = _resolve_arabic_delete_days(db, week_days, dict_by_order, delete_req["day_phrase"])
        if not scope:
            return {"error": "day_not_found", "message": _set_change_day_not_found_reply(query)}
    else:
        scope = week_days

    muscle_key = delete_req.get("muscle_key")
    if muscle_key:
        muscle_ids = _exercise_ids_for_muscles(db, [muscle_key])
        matching_names: list[str] = []
        seen_ids: set[str] = set()
        for day in scope:
            for exercise in day.exercises:
                ex_id = str(exercise.exercise_id)
                if ex_id in muscle_ids and ex_id not in seen_ids:
                    seen_ids.add(ex_id)
                    matching_names.append(str(exercise.exercise_name))
        written = _as_written(query, delete_req["requested_name"])
        if matching_names:
            listed = "، ".join(matching_names)
            return {
                "error": "muscle_delete_clarification",
                "message": f"تقصد تحذف أنهي تمرين؟ التمارين الموجودة: {listed}. مفيش حاجة اتغيرت.",
            }
        if delete_req["day_phrase"]:
            day_names = "، ".join(str(d.day_name) for d in scope)
            return {
                "error": "muscle_not_on_day",
                "message": f"مفيش تمارين {written} في {day_names}. مفيش حاجة اتغيرت.",
            }
        return {
            "error": "muscle_not_in_program",
            "message": f"مفيش تمارين {written} في برنامجك. مفيش حاجة اتغيرت.",
        }

    targets = delete_req.get("targets") or [(delete_req["requested_name"], delete_req["resolved_name"])]
    removed_ids_by_day: dict[int, set[str]] = {}
    for raw_part, resolved_part in targets:
        resolved = _resolve_set_change_exercise(scope, resolved_part)
        written = _as_written(query, raw_part)
        if resolved["kind"] == "ambiguous":
            names = "، ".join(resolved["names"])
            return {
                "error": "exercise_ambiguous",
                "message": f"في أكتر من تمرين مطابق لـ{written}: {names}. تقصد أنهي واحد؟",
            }
        if resolved["kind"] != "resolved":
            if delete_req["day_phrase"]:
                other = _resolve_set_change_exercise(week_days, resolved_part)
                if other["kind"] == "resolved":
                    day_names = "، ".join(str(d.day_name) for d in scope)
                    return {
                        "error": "exercise_not_on_day",
                        "message": f"{written} مش موجود في {day_names}. مفيش حاجة اتغيرت.",
                    }
            return {
                "error": "exercise_not_in_program",
                "message": f"{written} مش موجود في برنامجك. مفيش حاجة اتغيرت.",
            }
        for day_order in resolved["day_orders"]:
            removed_ids_by_day.setdefault(int(day_order), set()).add(str(resolved["exercise_id"]))

    holding = [day for day in scope if int(day.day_order) in removed_ids_by_day]
    requested_days, target_dict_days = [], []
    for day in holding:
        dict_day = dict_by_order.get(int(day.day_order))
        if dict_day is None:
            continue
        to_remove = removed_ids_by_day[int(day.day_order)]
        items = [
            ProgramEditExercise(index, str(row["exercise_id"]), program_exercise_working_sets(row))
            for index, row in enumerate(dict_day.get("exercises", []))
            if str(row["exercise_id"]) not in to_remove
        ]
        if not items:
            return {
                "error": "empty_day",
                "message": f"ما ينفعش نحذف آخر تمرين في {dict_day['day_name']}، لازم اليوم يفضل فيه تمرين واحد على الأقل. مفيش حاجة اتغيرت.",
            }
        requested_days.append((dict_day, items))
        target_dict_days.append(dict_day)
    if not requested_days:
        written = _as_written(query, delete_req["requested_name"])
        return {
            "error": "exercise_not_in_program",
            "message": f"{written} مش موجود في برنامجك. مفيش حاجة اتغيرت.",
        }
    operation = {**_NO_SET_CHANGE_OPERATION, "target_days": target_dict_days, "is_remove": True}
    planning = _EditPlanningContext(
        db, ledger, planning_ledger, program, player_account_id, week_order,
        days, target_dict_days, query, operation,
    )
    return _build_preview_proposal(planning, {
        "base_requests": requested_days, "optional_rows": [], "move_sources": {},
    }, None)


def _named_exercise_candidates(db, ledger, name, context):
    if not name:
        return []
    from utils.equipment_access import equipment_access_allows

    return [
        candidate for candidate in db.find_exercises_by_name(name, limit=10) or []
        if db.is_exercise_library_exercise_visible(str(candidate["id"]))
        and equipment_access_allows(
            context.equipment_access, candidate.get("equipment")
        )
    ]


def _exercise_ids_for_muscles(db, muscles):
    from core.muscle_volume import main_group_for_focus, normalize_main_muscle

    selected = {
        normalize_main_muscle(muscle) or main_group_for_focus(muscle) or str(muscle).casefold()
        for muscle in muscles
    }
    credits_by_exercise: dict[str, set[str]] = {}
    for exercise_id, muscle in db.catalog_conn.execute(
        "SELECT exercise_id, muscle FROM exercise_muscle_credits WHERE credit > 0"
    ):
        credits_by_exercise.setdefault(str(exercise_id), set()).add(str(muscle))
    rows = db.catalog_conn.execute("SELECT id FROM exercises").fetchall()
    found = set()
    for row in rows:
        exercise_id = str(row[0])
        entry = db.get_exercise_library_entry(exercise_id) or {}
        labels = [entry.get(key) for key in ("primary_muscle", "target_muscle", "secondary_muscle")]
        labels.extend(entry.get("secondary_muscles") or ())
        values = {
            normalize_main_muscle(value) or str(value or "").casefold()
            for value in labels if value
        }
        values.update(credits_by_exercise.get(exercise_id, ()))
        if selected.intersection(values):
            found.add(exercise_id)
    return found


def _build_edit(day, requested, version, player_account_id, week_order):
    return ProgramEdit(
        day_name=day["day_name"], expected_active_version=version,
        exercises=requested, player_account_id=player_account_id,
        actor=ProgramAnalyticsActor(player_account_id, "player"),
        week_order=week_order, day_order=int(day["day_order"]),
        preview=True, via="chat",
    )


def _exercise_payload(item):
    return {"source_index": item.source_index, "exercise_id": item.exercise_id,
            "target_sets": item.target_sets}


def _preview_days(program, selected_days, optional_ids=None, requested_ids=None, removed_by_day=None):
    by_order = {(int(day.get("week_order", 1)), int(day["day_order"])): day
                for day in program.get("days", [])}
    optional_ids = optional_ids or set()
    result = []
    requested_ids = requested_ids or set()
    removed_by_day = removed_by_day or {}
    for original in selected_days:
        week_order = int(original.get("week_order", 1))
        day = by_order[(week_order, int(original["day_order"]))]
        entry = {"day_name": day["day_name"], "day_order": day["day_order"],
            "week_order": week_order,
            "exercises": [{"name": item.get("exercise_name"), "sets": program_exercise_working_sets(item),
                "reps_min": item.get("target_reps_min"), "reps_max": item.get("target_reps_max"),
                "rir": 10 - float(item.get("target_rpe", 8.5)),
                "rest_seconds": item.get("rest_seconds"),
                "set_groups": [{"sets": int(group.get("sets", 0)),
                    "reps_min": group.get("reps_min"), "reps_max": group.get("reps_max"),
                    "rir": group.get("target_rir"), "load": group.get("load"),
                    "amrap_last_set": group.get("amrap_last_set", False)}
                    for group in item.get("set_groups", [])],
                "optional": str(item.get("exercise_id")) in optional_ids,
                "requested_edit": (week_order, int(original["day_order"]),
                    str(item.get("exercise_id"))) in requested_ids} for item in day.get("exercises", [])]}
        removed = removed_by_day.get((week_order, int(original["day_order"])))
        if removed:
            entry["removed"] = list(removed)
        result.append(entry)
    return result


def _stored_prescription(row):
    return {key: row[key] for key in ("exercise_name", "target_sets", "target_reps_min", "target_reps_max",
        "target_rpe", "rest_seconds", "warmup_sets", "set_groups", "program_edit_prescription_rationale")
        if key in row}


def _profile_fingerprint(profile):
    inputs = ("weekly_frequency", "equipment_access", "injuries_or_limitations", "rep_preference",
        "training_age_years", "weak_points", "stress_and_sleep", "gender",
        "session_minutes", "stress_level", "sleep_hours")
    values = {key: profile.get(key) for key in inputs}
    # Added only when set, so previews saved before the level check stay valid (#1289).
    values.update({key: profile[key] for key in ("experience_level", "level_return_started_at") if profile.get(key)})
    payload = json.dumps(values, sort_keys=True,
        separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def _is_lower_day(db, day):
    if re.search(LOWER_TERMS, str(day.get("day_name", "")), re.IGNORECASE):
        return True
    lower = {"quads", "hamstrings", "glutes", "calves", "adductors"}
    return any(
        str((db.get_exercise_library_entry(str(item.get("exercise_id"))) or {}).get("primary_muscle") or "").casefold() in lower
        for item in day.get("exercises", [])
    )


def _is_upper_day(db, day):
    return re.search(r"\b(?:upper|push|pull|chest|lats|traps|arms?)\b", str(day.get("day_name", "")), re.IGNORECASE) is not None


def preview_language(pending: dict[str, Any] | None) -> str:
    """Language of a stored Program edit preview from its shown text (#1107)."""
    offer_text = str((pending or {}).get("offer_text") or "")
    return "ar" if _ARABIC_SCRIPT.search(offer_text) else "en"


def program_edit_outcome_message(result: dict[str, Any], language: str) -> str | None:
    """Fixed assistant chat line for a resolved chat Program edit (#1107).

    Shared between the card-button endpoint and the typed confirmation path.
    """
    if result.get("error") or result.get("code"):
        return None
    is_ar = language == "ar"
    if result.get("cancelled"):
        return "تمام، ألغيت تعديل البرنامج." if is_ar else "Okay, I cancelled the Program edit."
    if result.get("changed", True):
        return with_explanation(
            "حفظت تعديل البرنامج في إصدار جديد واحد."
            if is_ar
            else "I saved the Program edit as one new version.",
            result.get("focus_cross_day_explanation"), language,
        )
    return (
        "برنامجك مطابق بالفعل. لا يوجد شيء لتغييره."
        if is_ar
        else "Your Program already matches this. There is nothing to change."
    )


def resolve_chat_program_edit(
    db: Any, ledger: Any, player_account_id: str, preview_id: str,
    *, confirm: bool, include_optional: list[str] | None = None,
    record_chat_message: bool = False,
) -> dict[str, Any]:
    with ledger.ledger_transaction(immediate=True):
        return _resolve_chat_program_edit_in_transaction(
            db, ledger, player_account_id, preview_id,
            confirm=confirm, include_optional=include_optional,
            record_chat_message=record_chat_message,
        )


def _record_program_edit_outcome_chat_message(
    ledger: Any, pending: dict[str, Any], result: dict[str, Any]
) -> str | None:
    language = preview_language(pending)
    chat_message = program_edit_outcome_message(result, language)
    if not chat_message:
        return None
    ledger.add_chat_message(
        "assistant",
        chat_message,
        feedback_metadata={"language": language, "route": "program_edit_card"},
        actions=[],
    )
    return chat_message


def _resolve_chat_program_edit_in_transaction(
    db: Any, ledger: Any, player_account_id: str, preview_id: str,
    *, confirm: bool, include_optional: list[str] | None,
    record_chat_message: bool = False,
) -> dict[str, Any]:
    pending = ledger.get_pending_chat_program_edit()
    if pending is None or pending["offer_id"] != preview_id:
        return {"error": "preview_expired"}
    proposal = pending["proposal"]
    if not confirm:
        ledger.clear_pending_chat_program_edit()
        active = ledger.get_active_program()
        outcome: dict[str, Any] = {
            "cancelled": True,
            "version": active.version if active is not None else None,
        }
        if record_chat_message:
            chat_message = _record_program_edit_outcome_chat_message(ledger, pending, outcome)
            if chat_message:
                outcome["chat_message"] = chat_message
        return outcome
    active = ledger.get_active_program()
    if active is None or active.version != proposal.get("expected_version"):
        ledger.clear_pending_chat_program_edit()
        return {"error": "program_changed", "original_query": proposal.get("original_query")}
    if (proposal.get("profile_fingerprint") is not None
            and proposal["profile_fingerprint"] != _profile_fingerprint(ledger.get_player_profile() or {})):
        ledger.clear_pending_chat_program_edit()
        return {"error": "profile_changed", "original_query": proposal.get("original_query")}
    if not player_controls_program(db, ledger, player_account_id):
        ledger.clear_pending_chat_program_edit()
        return {"error": "coach_controls"}
    selected = set(include_optional or [])
    edit_ledger = ledger
    if proposal.get("rebuild_base_program") is not None:
        from agent.ProgramState import PersistedProgramSchema
        base_payload = dict(proposal["rebuild_base_program"])
        base_payload["version"] = active.version
        rebuilt = PersistedProgramSchema.model_validate(base_payload)
        edit_ledger = _PlanningLedger(ledger, rebuilt)
    edits = []
    for day in proposal["days"]:
        items = [ProgramEditExercise(**item) for item in day["exercises"]]
        for option in proposal.get("optional", []):
            if (int(option.get("week_order", day.get("week_order", 1))) == int(day["week_order"])
                    and int(option["day_order"]) == int(day["day_order"])
                    and option["exercise_id"] in selected):
                items.append(ProgramEditExercise(-1, option["exercise_id"], int(option["sets"]),
                    prescription=option.get("prescription")))
        edits.append(ProgramEdit(
            day_name=day["day_name"], expected_active_version=active.version,
            exercises=items, player_account_id=player_account_id,
            actor=ProgramAnalyticsActor(player_account_id, "player"),
            week_order=int(day["week_order"]), day_order=int(day["day_order"]),
            via="chat",
        ))
    result = edit_active_program_days(db, edit_ledger, edits,
        baseline_program=active if proposal.get("rebuild_base_program") is not None else None)
    if "code" in result:
        ledger.clear_pending_chat_program_edit()
        return {"error": result["code"], "message": result.get("message")}
    if proposal.get("rebuild_base_program") is not None and result.get("version") != active.version:
        ledger.update_player_frequency(int(proposal["rebuild_frequency"]))
    ledger.clear_pending_chat_program_edit()
    result["changed"] = result.get("version") != active.version
    if proposal.get("rebuild_base_program") is not None and result["changed"]:
        result["focus_cross_day_explanation"] = cross_day_explanation(ledger)
    if record_chat_message:
        chat_message = _record_program_edit_outcome_chat_message(ledger, pending, result)
        if chat_message:
            result["chat_message"] = chat_message
    return result
