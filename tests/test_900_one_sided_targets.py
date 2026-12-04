"""#900: a swap never installs a one-sided variant the Player did not ask for.

V4.1 Flash turned «استبدل تمرين تمديد الساق بضغط الساق» into "Horizontal Leg
Press (Machine)", whose only library match was Single-Leg Horizontal Leg Press,
and the swap installed it. Code now asks which two-sided leg press is meant.
No test calls a model.
"""

import pytest

from agent.assistant_graph import RE_ONE_SIDED, router_node
from tests.test_808_routing_swaps import _config, _scripted, _seed_program, _turn

LEG_EXERCISES = (
    ("900-leg-extension", "Leg Extension (Machine)", "leverage machine"),
    ("900-single-leg-press", "Single-Leg Horizontal Leg Press (Machine)", "leverage machine"),
    ("900-45-leg-press", "45° Leg Press (Plate-Loaded)", "sled machine"),
    ("900-smith-leg-press", "Leg Press (Smith Machine)", "smith machine"),
    ("900-lying-leg-curl", "Lying Leg Curl (Machine)", "leverage machine"),
    ("900-calf-raise", "Standing Calf Raise (Machine)", "leverage machine"),
)
MESSAGE = "استبدل تمرين تمديد الساق بضغط الساق"


@pytest.fixture
def leg_store(fresh_store):
    with fresh_store.catalog_locked() as conn:
        for exercise_id, name, equipment in LEG_EXERCISES:
            conn.execute(
                "INSERT INTO exercises (id, name, body_part, target_muscle, equipment) VALUES (?, ?, ?, ?, ?)",
                (exercise_id, name, "upper legs", "quads", equipment),
            )
            conn.execute(
                "INSERT INTO exercise_display_names (exercise_id, display_name, is_reviewed) VALUES (?, ?, 1)",
                (exercise_id, name),
            )
        conn.commit()
    # A generated day needs at least three exercises.
    _seed_program(fresh_store, {"Legs": [
        "Leg Extension (Machine)", "Lying Leg Curl (Machine)", "Standing Calf Raise (Machine)",
    ]})
    return fresh_store


@pytest.mark.parametrize("target", ["Horizontal Leg Press (Machine)", "Leg Press (Machine)", "Leg Press"])
def test_a_plain_leg_press_never_becomes_single_leg(leg_store, monkeypatch, target):
    _scripted(monkeypatch, [{
        "intent": "exercise_substitution",
        "source_exercise": "Leg Extension (Machine)",
        "target_exercise": target,
    }])

    route = router_node(_turn(MESSAGE), _config(leg_store))

    metadata = route.get("intent_metadata") or {}
    named = [str(candidate.get("name")) for candidate in metadata.get("clarification_candidates") or []]
    named.append(str(metadata.get("target_exercise") or ""))
    assert not any("Single-Leg" in name for name in named)
    assert route["intent"] in {"arabic_swap_clarification", "exercise_substitution"}
    if route["intent"] == "arabic_swap_clarification":
        assert set(named) - {""} <= {"45° Leg Press (Plate-Loaded)", "Leg Press (Smith Machine)"}


def test_a_named_single_leg_press_is_still_allowed(leg_store, monkeypatch):
    _scripted(monkeypatch, [{
        "intent": "exercise_substitution",
        "source_exercise": "Leg Extension (Machine)",
        "target_exercise": "Single-Leg Horizontal Leg Press (Machine)",
    }])

    route = router_node(_turn("استبدل تمديد الساق بضغط رجل واحدة"), _config(leg_store))

    assert route["intent"] == "exercise_substitution"
    assert "Single-Leg" in str(route["intent_metadata"].get("target_exercise"))


@pytest.mark.parametrize("message", ["شيل الليج اكستنشن وحط سميث ليج برس", "عايز اشيل الليج اكستنشن واحط سميث ليج برس"])
def test_remove_and_put_is_a_swap(leg_store, monkeypatch, message):
    # «شيل X وحط Y» was sent back to coaching even when the classifier saw the swap.
    _scripted(monkeypatch, [{
        "intent": "exercise_substitution",
        "source_exercise": "Leg Extension (Machine)",
        "target_exercise": "Leg Press (Smith Machine)",
    }])

    route = router_node(_turn(message), _config(leg_store))

    assert route["intent"] == "exercise_substitution"
    assert route["intent_metadata"]["target_exercise"] == "Leg Press (Smith Machine)"


@pytest.mark.parametrize("name, one_sided", [
    ("Single-Leg Horizontal Leg Press (Machine)", True),
    ("One Arm Dumbbell Row", True),
    ("Unilateral Cable Row", True),
    ("Single Arm Lat Pulldown", True),
    ("45° Leg Press (Plate-Loaded)", False),
    ("Leg Press (Smith Machine)", False),
    ("Alternating Dumbbell Curl", False),
])
def test_one_sided_names(name, one_sided):
    assert bool(RE_ONE_SIDED.search(name)) is one_sided


def test_x_becomes_y_is_a_swap(leg_store, monkeypatch):
    # «لات بول داون يبقى بول اب» was answered as off-topic.
    _scripted(monkeypatch, [{
        "intent": "exercise_substitution",
        "source_exercise": "Leg Extension (Machine)",
        "target_exercise": "Leg Press (Smith Machine)",
    }])

    route = router_node(_turn("الليج اكستنشن يبقى سميث ليج برس"), _config(leg_store))

    assert route["intent"] == "exercise_substitution"
    assert route["intent_metadata"]["target_exercise"] == "Leg Press (Smith Machine)"
