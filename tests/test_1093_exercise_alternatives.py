"""Alternatives come from the Exercise library when a program saved none (#1093)."""

from types import SimpleNamespace

from service.exercise_alternatives import ExerciseAlternatives
from service.programs import with_library_equipment
from tests.test_program_substitution_api import _make_player_with_program, api  # noqa: F401

PRESS = "Shoulder Horizontal Adduction"


def _row(exercise_id, action=PRESS, muscle="Chest", equipment="leverage machine", target="pectorals"):
    return {
        "id": exercise_id, "name": exercise_id.title(), "primary_action": action,
        "primary_muscle": muscle, "equipment": equipment, "target_muscle": target,
        "secondary_actions": [], "body_part": "chest",
    }


class _Library:
    def __init__(self, *rows):
        self.rows = list(rows)
        self.reads = 0
        self.equipment_access = None

    def get_exercise_library_entry(self, exercise_id):
        return next((row for row in self.rows if row["id"] == exercise_id), None)

    def find_exercises_by_name(self, query, *, limit, equipment_access, filter_browse):
        assert (query, limit, filter_browse) == ("", None, True)
        self.reads += 1
        self.equipment_access = equipment_access
        return list(self.rows)


def _alternatives(library, **profile):
    return ExerciseAlternatives(library, SimpleNamespace(get_player_profile=lambda: profile))


def _ids(items):
    return [item["exercise_id"] for item in items]


def test_ranks_action_and_muscle_then_action_then_muscle_and_same_equipment_first():
    library = _Library(
        _row("inner press"), _row("pec muscle", action="Other"), _row("pec action", muscle="Shoulders"),
        _row("cable press", equipment="cable"), _row("machine press"), _row("row", action="Pull", muscle="Back"),
    )
    assert _ids(_alternatives(library).top_up("inner press")) == ["machine press", "cable press", "pec action"]
    library.rows = [row for row in library.rows if row["id"] not in {"machine press", "cable press"}]
    assert _ids(_alternatives(library).top_up("inner press")) == ["pec action", "pec muscle"]


def test_saved_suggestions_stay_first_and_two_are_enough():
    library = _Library(_row("inner press"), _row("a"), _row("b"), _row("c"))
    one = [{"exercise_id": "c", "exercise_name": "C"}]
    assert _ids(_alternatives(library).top_up("inner press", one)) == ["c", "a", "b"]
    library.reads = 0
    two = [*one, {"exercise_id": "a", "exercise_name": "A"}]
    assert _alternatives(library).top_up("inner press", two) == two
    assert library.reads == 0


def test_leaves_out_same_day_skipped_and_restricted_exercises():
    library = _Library(
        _row("inner press"), _row("same day"), _row("skipped"), _row("fine"),
        _row("overhead", action="Shoulder Flexion"),
    )
    found = _alternatives(
        library, skipped_exercises=[{"exercise_id": "skipped", "exercise_name": "Skipped"}]
    ).top_up("inner press", exclude_ids=["same day"])
    assert _ids(found) == ["fine", "overhead"]


def test_movement_restrictions_and_equipment_access_apply(monkeypatch):
    monkeypatch.setattr(
        "service.exercise_alternatives.is_movement_restricted",
        lambda row, slot, restrictions: restrictions == ["No pressing"] and row["id"] == "blocked",
    )
    library = _Library(_row("inner press"), _row("blocked"), _row("fine"))
    found = _alternatives(
        library, movement_restrictions=["No pressing"], equipment_access="Bodyweight only"
    ).top_up("inner press")
    assert _ids(found) == ["fine"]
    from utils.equipment_access import map_equipment_access

    assert library.equipment_access == map_equipment_access("Bodyweight only")


def test_uncurated_exercise_uses_the_source_muscle_and_unknown_gets_none():
    library = _Library(
        _row("raw", action=None, muscle=None), _row("same target"), _row("other", target="lats"),
    )
    assert _ids(_alternatives(library).top_up("raw")) == ["same target"]
    assert _alternatives(library).top_up("unknown") == []


def test_one_library_read_per_program():
    library = _Library(_row("a"), _row("b"), _row("c"), _row("d"))
    alternatives = _alternatives(library)
    for exercise_id in ("a", "b", "c"):
        assert alternatives.top_up(exercise_id)
    assert library.reads == 1


def _curate(db, *exercise_ids):
    with db.catalog_conn:
        for exercise_id in exercise_ids:
            db.catalog_conn.execute(
                "INSERT OR REPLACE INTO exercise_curated_fields "
                "(exercise_id, primary_action, secondary_actions, primary_muscle, load_type, hidden, duplicate_of) "
                "VALUES (?, ?, '', 'Chest', NULL, 0, NULL)",
                (exercise_id, PRESS),
            )


def test_swapped_in_exercise_has_alternatives_and_nothing_is_stored(api):  # noqa: F811
    client, db = api
    headers = _make_player_with_program(client, db)
    _curate(db, "bp", "ohp")

    response = client.post("/programs/active/substitutions", headers=headers, json={
        "day_name": "Full A", "day_order": 1, "exercise_id": "bp", "replacement_exercise_id": "ohp",
    })

    assert response.status_code == 200, response.text
    for payload in (response.json(), client.get("/programs/active", headers=headers).json()):
        swapped = next(e for e in payload["days"][0]["exercises"] if e["exercise_id"] == "ohp")
        assert [item["exercise_name"] for item in swapped["suggested_substitutes"]] == ["Bench Press"]
        assert swapped["suggested_substitutes"][0]["image_path"] == "bench.png"
    stored = db.ledger.get_active_program().days[0].exercises
    assert all(exercise.suggested_substitutes == [] for exercise in stored)


def test_exercise_detail_carries_alternatives_outside_the_program(api):  # noqa: F811
    client, db = api
    headers = _make_player_with_program(client, db)
    _curate(db, "bp", "ohp")

    detail = client.get("/workouts/exercises/ohp", headers=headers).json()

    assert [item["exercise_id"] for item in detail["suggested_substitutes"]] == ["bp"]
    assert detail["suggested_substitutes"][0]["equipment"] == "barbell"


def test_without_a_ledger_the_program_is_left_as_saved(api):  # noqa: F811
    client, db = api
    _make_player_with_program(client, db)
    _curate(db, "bp", "ohp")
    payload = with_library_equipment(db.ledger.get_active_program(), db)
    assert all(e["suggested_substitutes"] == [] for e in payload["days"][0]["exercises"])
