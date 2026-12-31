"""#1235: Arabic delete-exercise requests reach program_edit, not saved preferences.

Covers routing through ``router_node``, preview and confirmation through the
real ``program_edit_chat_node`` / ``program_edit_confirmation_node``, and
saved-preference deletion through ``assistant_preference_delete_node``.
No test calls a real language model.
"""

from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from agent.assistant_graph import (
    assistant_preference_delete_node,
    program_edit_chat_node,
    program_edit_confirmation_node,
    router_node,
)
from tests.test_808_routing_swaps import (  # noqa: F401 - program_store fixture
    _config,
    _exercise_slot,
    _scripted,
    _seed_program,
    _turn,
    program_store,
)

ACCOUNT_ID = "00000000-0000-4000-8000-000000000001"
DEFAULT_DAYS = {
    "Leg Day": ["Kneeling Crunch", "barbell squat", "leg press"],
    "Chest Day": ["Bench Press (Barbell)", "Chest Fly", "barbell row"],
}


def _program_snapshot(ledger) -> dict[str, list[str]]:
    active = ledger.get_active_program()
    assert active is not None
    return {
        day.day_name: [exercise.exercise_name for exercise in day.exercises]
        for day in active.days
    }


def _shown(store, name: str) -> str:
    """The Exercise library name the Player sees for a seeded exercise."""
    exercise_id = _exercise_slot(store, name).exercise_id
    row = store.catalog_conn.execute(
        "SELECT display_name FROM exercise_display_names WHERE exercise_id = ?", (exercise_id,)
    ).fetchone()
    return str(row[0]) if row else name


def _without(snapshot, seeded, removed: dict[str, set[str]]) -> dict[str, list[str]]:
    """``snapshot`` without the seeded exercises in ``removed``, by position."""
    return {
        day: [
            saved for saved, name in zip(names, seeded[day], strict=True)
            if name not in removed.get(day, set())
        ]
        for day, names in snapshot.items()
    }


def _turn_with_history(messages, *, language: str = "ar"):
    state = _turn(messages[-1].content)
    state["messages"] = list(messages)
    state["display_language"] = language
    state["player_account_id"] = ACCOUNT_ID
    return state


def _run_delete_flow(store, message: str, confirm_reply: str = "نعم"):
    config = _config(store)
    first_state = _turn_with_history([HumanMessage(content=message)])
    route = router_node(first_state, config)
    assert route["intent"] == "program_edit", (message, route)

    preview_state = {**first_state, **route}
    preview = program_edit_chat_node(preview_state, config)
    return route, preview


# --- Delete-exercise phrasings (Egyptian & formal, with & without day, short) -


DELETE_CASES = [
    pytest.param("احذف تمرين القرفصاء من يوم الرجل", "Leg Day", "barbell squat", id="msa-delete-from-leg-day"),
    pytest.param("امسح تمرين البنش من يوم الصدر", "Chest Day", "Bench Press (Barbell)", id="msa-erase-from-chest-day"),
    pytest.param("شيل تمرين الكرنش من يوم الرجل", "Leg Day", "Kneeling Crunch", id="egyptian-remove-from-leg-day"),
    pytest.param("الغي تمرين الليج برس من يوم الرجل", "Leg Day", "leg press", id="egyptian-cancel-from-leg-day"),
    pytest.param("احذف القرفصاء", "Leg Day", "barbell squat", id="formal-short-no-day"),
    pytest.param("شيل السكوات", "Leg Day", "barbell squat", id="egyptian-short-no-day"),
    pytest.param("امسح البنش", "Chest Day", "Bench Press (Barbell)", id="erase-short-no-day"),
    pytest.param("الغي الكرنش", "Leg Day", "Kneeling Crunch", id="cancel-short-no-day"),
]


@pytest.mark.parametrize(("message", "expected_day", "expected_exercise"), DELETE_CASES)
def test_arabic_delete_phrasings_preview_then_remove_only_target_after_yes(
    program_store, monkeypatch, message, expected_day, expected_exercise
):
    _seed_program(program_store, DEFAULT_DAYS)
    model = _scripted(monkeypatch, [])
    before_version = program_store.ledger.get_active_program().version
    before_snapshot = _program_snapshot(program_store.ledger)

    _route, preview = _run_delete_flow(program_store, message)

    assert model.calls == []
    assert preview.get("program_edit_preview") is not None
    assert preview["program_updated"] is False
    assert expected_day in preview["response_content"]
    assert _shown(program_store, expected_exercise) in preview["response_content"]
    # Nothing changes before confirmation.
    assert program_store.ledger.get_active_program().version == before_version
    assert _program_snapshot(program_store.ledger) == before_snapshot

    confirm_messages = [
        HumanMessage(content=message),
        AIMessage(content=preview["response_content"]),
        HumanMessage(content="أيوه"),
    ]
    confirm_state = _turn_with_history(confirm_messages)
    confirm_route = router_node(confirm_state, _config(program_store))
    assert confirm_route["intent"] == "program_edit_confirmation"
    assert confirm_route["intent_metadata"]["confirm"] is True

    outcome = program_edit_confirmation_node({**confirm_state, **confirm_route}, _config(program_store))
    assert outcome["program_updated"] is True
    assert program_store.ledger.get_active_program().version == before_version + 1

    assert _program_snapshot(program_store.ledger) == _without(
        before_snapshot, DEFAULT_DAYS, {expected_day: {expected_exercise}}
    )


def test_arabic_delete_declined_leaves_program_unchanged(program_store, monkeypatch):
    _seed_program(program_store, DEFAULT_DAYS)
    _scripted(monkeypatch, [])
    before_version = program_store.ledger.get_active_program().version
    before_snapshot = _program_snapshot(program_store.ledger)

    _route, preview = _run_delete_flow(program_store, "احذف تمرين القرفصاء من يوم الرجل")
    decline_messages = [
        HumanMessage(content="احذف تمرين القرفصاء من يوم الرجل"),
        AIMessage(content=preview["response_content"]),
        HumanMessage(content="لا"),
    ]
    decline_state = _turn_with_history(decline_messages)
    decline_route = router_node(decline_state, _config(program_store))
    assert decline_route["intent"] == "program_edit_confirmation"
    assert decline_route["intent_metadata"]["confirm"] is False

    program_edit_confirmation_node({**decline_state, **decline_route}, _config(program_store))
    assert program_store.ledger.get_active_program().version == before_version
    assert _program_snapshot(program_store.ledger) == before_snapshot


# --- Exercise not in the program ----------------------------------------------


@pytest.mark.parametrize("message", [
    "احذف تمرين الديدليفت من يوم الرجل",
    "شيل الديدليفت",
    "امسح تمرين البنش من يوم الرجل",
])
def test_arabic_delete_missing_exercise_returns_clear_answer_without_changes(
    program_store, monkeypatch, message
):
    _seed_program(program_store, DEFAULT_DAYS)
    model = _scripted(monkeypatch, [])
    before_version = program_store.ledger.get_active_program().version
    before_snapshot = _program_snapshot(program_store.ledger)

    _route, result = _run_delete_flow(program_store, message)

    assert model.calls == []
    assert result.get("program_edit_preview") is None
    assert "مش موجود" in result["response_content"]
    assert "مفيش حاجة اتغيرت" in result["response_content"]
    assert program_store.ledger.get_active_program().version == before_version
    assert _program_snapshot(program_store.ledger) == before_snapshot


# --- Preference deletion phrasings still work and delete after confirmation ---


PREFERENCE_FORGET_CASES = [
    pytest.param("انسى إني بحب أتمرن الصبح", "بحب أتمرن الصبح", "نعم", id="arabic-insa-statement"),
    pytest.param("انسَ التمرين الصبح", "بحب أتمرن الصبح", "نعم", id="arabic-insa-fatha"),
    pytest.param("forget that I train in the morning", "I train in the morning", "yes", id="english-forget"),
    pytest.param("احذف إني بحب أتمرن الصبح", "بحب أتمرن الصبح", "نعم", id="delete-inni"),
    pytest.param("امسح انني بحب أتمرن الصبح", "بحب أتمرن الصبح", "نعم", id="erase-annani"),
    pytest.param("احذف إن التمرين الصبح", "بحب أتمرن الصبح", "نعم", id="delete-in"),
    pytest.param("احذف تفضيل التمرين الصبح", "بحب أتمرن الصبح", "نعم", id="delete-names-preference"),
    pytest.param("امسح المعلومة اللي حفظتها عن الصبح", "بحب أتمرن الصبح", "نعم", id="erase-names-remembered"),
    pytest.param("احذف بحب أتمرن الصبح", "بحب أتمرن الصبح", "نعم", id="delete-matches-saved-pref"),
    pytest.param("امسح أتمرن الصبح", "بحب أتمرن الصبح", "نعم", id="erase-matches-saved-pref"),
]


@pytest.mark.parametrize(("message", "saved_pref", "confirm_word"), PREFERENCE_FORGET_CASES)
def test_preference_forget_phrasings_delete_after_confirmation(
    program_store, monkeypatch, message, saved_pref, confirm_word
):
    _seed_program(program_store, DEFAULT_DAYS)
    _scripted(monkeypatch, [])
    ledger = program_store.ledger
    pref = ledger.add_assistant_preference(saved_pref)
    assert pref is not None

    config = _config(program_store)
    first_state = _turn_with_history([HumanMessage(content=message)])
    route = router_node(first_state, config)

    assert route["intent"] == "telemetry_intercept", (message, route)
    offer = route["intent_metadata"]["response_content"]
    assert saved_pref in offer
    assert ledger.get_pending_assistant_preference_deletion() is not None
    assert len(ledger.list_assistant_preferences()) == 1

    confirm_state = _turn_with_history([
        HumanMessage(content=message),
        AIMessage(content=offer),
        HumanMessage(content=confirm_word),
    ])
    confirm_route = router_node(confirm_state, config)
    assert confirm_route["intent"] == "assistant_preference_delete_confirmed"

    assistant_preference_delete_node({**confirm_state, **confirm_route}, config)
    assert ledger.list_assistant_preferences() == []


def test_pending_preference_confirmation_accepts_ahzafha_and_rejects_no(program_store, monkeypatch):
    _seed_program(program_store, DEFAULT_DAYS)
    _scripted(monkeypatch, [])
    ledger = program_store.ledger
    ledger.add_assistant_preference("بحب أتمرن الصبح")
    config = _config(program_store)

    # First ask to forget, then decline with "لا": preference stays.
    ask = router_node(_turn_with_history([HumanMessage(content="احذف تفضيل التمرين الصبح")]), config)
    offer = ask["intent_metadata"]["response_content"]
    decline = router_node(
        _turn_with_history([
            HumanMessage(content="احذف تفضيل التمرين الصبح"),
            AIMessage(content=offer),
            HumanMessage(content="لا"),
        ]),
        config,
    )
    assert decline["intent"] == "telemetry_intercept"
    assert len(ledger.list_assistant_preferences()) == 1

    # Ask again, then confirm with "احذفها": preference is deleted.
    ask_again = router_node(_turn_with_history([HumanMessage(content="احذف تفضيل التمرين الصبح")]), config)
    offer_again = ask_again["intent_metadata"]["response_content"]
    confirm_state = _turn_with_history([
        HumanMessage(content="احذف تفضيل التمرين الصبح"),
        AIMessage(content=offer_again),
        HumanMessage(content="احذفها"),
    ])
    confirm = router_node(confirm_state, config)
    assert confirm["intent"] == "assistant_preference_delete_confirmed"

    assistant_preference_delete_node({**confirm_state, **confirm}, config)
    assert ledger.list_assistant_preferences() == []


# --- Saved preference about an exercise + delete from leg day -> program ------


def test_saved_exercise_preference_plus_delete_from_leg_day_goes_to_program(program_store, monkeypatch):
    _seed_program(program_store, DEFAULT_DAYS)
    model = _scripted(monkeypatch, [])
    ledger = program_store.ledger
    ledger.add_assistant_preference("بحب تمرين القرفصاء")
    before_version = ledger.get_active_program().version

    route, preview = _run_delete_flow(program_store, "احذف تمرين القرفصاء من يوم الرجل")

    assert model.calls == []
    assert route["intent"] == "program_edit"
    assert preview.get("program_edit_preview") is not None
    assert _shown(program_store, "barbell squat") in preview["response_content"]
    assert "Leg Day" in preview["response_content"]
    # Saved preference is untouched and no preference deletion is pending.
    assert ledger.get_pending_assistant_preference_deletion() is None
    assert [item["text"] for item in ledger.list_assistant_preferences()] == ["بحب تمرين القرفصاء"]
    assert ledger.get_active_program().version == before_version


# --- Other requests starting with delete verbs do not trigger wrong actions ---


@pytest.mark.parametrize("message", [
    "احذف الفطار",
    "امسح الغدا من سجل الأكل",
    "احذف تمرينة امبارح",
    "امسح آخر جلسة",
    "احذف",
    "امسح",
])
def test_non_program_non_preference_delete_requests_do_not_misroute(
    program_store, monkeypatch, message
):
    _seed_program(program_store, DEFAULT_DAYS)
    _scripted(monkeypatch, [{"intent": "coaching_qa"}])

    route = router_node(_turn_with_history([HumanMessage(content=message)]), _config(program_store))

    assert route["intent"] not in {"telemetry_intercept", "program_edit"}
    assert program_store.ledger.get_pending_assistant_preference_deletion() is None


# --- Round 1 review: workouts, muscles, replace wording, multi-delete, edges --


@pytest.mark.parametrize("message", [
    "الغي تمرين النهارده",
    "احذف تمرين بكره",
    "الغي تمرين يوم الخميس",
    "شيل تمرين الرجل النهارده",
])
def test_workout_cancellation_with_time_or_weekday_does_not_hit_program_edit(
    program_store, monkeypatch, message
):
    from service.chat_program_edit import parse_arabic_delete_request

    _seed_program(program_store, DEFAULT_DAYS)
    _scripted(monkeypatch, [{"intent": "coaching_qa"}])
    before_version = program_store.ledger.get_active_program().version

    assert parse_arabic_delete_request(message) is None
    route = router_node(_turn_with_history([HumanMessage(content=message)]), _config(program_store))

    assert route["intent"] == "coaching_qa"
    assert program_store.ledger.get_active_program().version == before_version


@pytest.mark.parametrize(("message", "expected_exercises"), [
    ("احذف تمارين الصدر", ("Bench Press (Barbell)", "Chest Fly")),
    ("شيل تمرين البطن من يوم الرجل", ("Kneeling Crunch",)),
    ("احذف تمارين الكتف من البرنامج", ("Shoulder Press (Dumbbell)",)),
])
def test_muscle_delete_asks_which_exercise_and_lists_matches_without_changing_program(
    program_store, monkeypatch, message, expected_exercises
):
    _seed_program(program_store, {
        "Leg Day": ["Kneeling Crunch", "barbell squat", "leg press"],
        "Chest Day": ["Bench Press (Barbell)", "Chest Fly", "Shoulder Press (Dumbbell)"],
    })
    model = _scripted(monkeypatch, [])
    before_version = program_store.ledger.get_active_program().version
    before_snapshot = _program_snapshot(program_store.ledger)

    _route, result = _run_delete_flow(program_store, message)

    assert model.calls == []
    assert result.get("program_edit_preview") is None
    assert "مش موجود" not in result["response_content"]
    assert "أنهي تمرين" in result["response_content"]
    for exercise_name in expected_exercises:
        assert _shown(program_store, exercise_name) in result["response_content"]
    assert program_store.ledger.get_active_program().version == before_version
    assert _program_snapshot(program_store.ledger) == before_snapshot


def test_short_gym_word_for_biceps_asks_which_exercise(program_store, monkeypatch):
    _seed_program(program_store, {
        "Leg Day": ["biceps curl", "barbell squat", "leg press"],
    })
    model = _scripted(monkeypatch, [])
    before_version = program_store.ledger.get_active_program().version

    _route, result = _run_delete_flow(program_store, "شيل الباي من يوم الرجل")

    assert model.calls == []
    assert result.get("program_edit_preview") is None
    assert "أنهي تمرين" in result["response_content"]
    assert _shown(program_store, "biceps curl") in result["response_content"]
    assert program_store.ledger.get_active_program().version == before_version


@pytest.mark.parametrize(("message", "expected_day", "expected_exercise"), [
    ("احذف تمرين ضغط الصدر من يوم الصدر", "Chest Day", "Bench Press (Barbell)"),
    ("شيل سحب الظهر", "Chest Day", "barbell row"),
])
def test_exercise_name_containing_body_part_still_deletes_as_exercise(
    program_store, monkeypatch, message, expected_day, expected_exercise
):
    _seed_program(program_store, DEFAULT_DAYS)
    model = _scripted(monkeypatch, [])
    before_version = program_store.ledger.get_active_program().version

    _route, preview = _run_delete_flow(program_store, message)

    assert model.calls == []
    assert preview.get("program_edit_preview") is not None
    assert expected_day in preview["response_content"]
    assert _shown(program_store, expected_exercise) in preview["response_content"]
    assert program_store.ledger.get_active_program().version == before_version


@pytest.mark.parametrize(("message", "source_exercise", "target_exercise"), [
    ("احذف البنش وحط مكانه الدمبل بريس", "Bench Press (Barbell)", "Dumbbell Press"),
    ("شيل السكوات وحط ليج برس", "barbell squat", "leg press"),
])
def test_arabic_replace_wording_routes_to_swap_not_delete(
    program_store, monkeypatch, message, source_exercise, target_exercise
):
    _seed_program(program_store, {
        "Leg Day": ["Kneeling Crunch", "barbell squat", "seated leg curl"],
        "Chest Day": ["Bench Press (Barbell)", "Chest Fly", "barbell row"],
    })
    _scripted(monkeypatch, [{
        "intent": "exercise_substitution",
        "source_exercise": source_exercise,
        "target_exercise": target_exercise,
    }])
    before_version = program_store.ledger.get_active_program().version

    route = router_node(_turn_with_history([HumanMessage(content=message)]), _config(program_store))

    # A swap, or the swap's own "which one did you mean?"; never a deletion.
    assert route["intent"] in {"exercise_substitution", "arabic_swap_clarification"}
    assert program_store.ledger.get_active_program().version == before_version


def test_two_exercises_delete_previews_and_removes_both_after_yes(program_store, monkeypatch):
    _seed_program(program_store, DEFAULT_DAYS)
    model = _scripted(monkeypatch, [])
    before_version = program_store.ledger.get_active_program().version
    before_snapshot = _program_snapshot(program_store.ledger)

    message = "شيل السكوات والليج برس من يوم الرجل"
    _route, preview = _run_delete_flow(program_store, message)

    assert model.calls == []
    assert preview.get("program_edit_preview") is not None
    assert "Leg Day" in preview["response_content"]
    assert _shown(program_store, "barbell squat") in preview["response_content"]
    assert _shown(program_store, "leg press") in preview["response_content"]
    assert program_store.ledger.get_active_program().version == before_version
    assert _program_snapshot(program_store.ledger) == before_snapshot

    confirm_state = _turn_with_history([
        HumanMessage(content=message),
        AIMessage(content=preview["response_content"]),
        HumanMessage(content="أيوه"),
    ])
    confirm_route = router_node(confirm_state, _config(program_store))
    assert confirm_route["intent"] == "program_edit_confirmation"

    outcome = program_edit_confirmation_node({**confirm_state, **confirm_route}, _config(program_store))
    assert outcome["program_updated"] is True
    assert _program_snapshot(program_store.ledger) == _without(
        before_snapshot, DEFAULT_DAYS, {"Leg Day": {"barbell squat", "leg press"}}
    )


def test_delete_exercise_on_two_days_without_day_names_both_days_in_preview(program_store, monkeypatch):
    seeded = {
        "Leg A": ["barbell squat", "leg press", "seated leg curl"],
        "Leg B": ["barbell squat", "Kneeling Crunch", "Plank"],
    }
    _seed_program(program_store, seeded)
    before_snapshot = _program_snapshot(program_store.ledger)
    model = _scripted(monkeypatch, [])
    before_version = program_store.ledger.get_active_program().version

    message = "احذف القرفصاء"
    _route, preview = _run_delete_flow(program_store, message)

    assert model.calls == []
    assert preview.get("program_edit_preview") is not None
    assert "Leg A" in preview["response_content"]
    assert "Leg B" in preview["response_content"]
    assert _shown(program_store, "barbell squat") in preview["response_content"]
    assert program_store.ledger.get_active_program().version == before_version

    confirm_state = _turn_with_history([
        HumanMessage(content=message),
        AIMessage(content=preview["response_content"]),
        HumanMessage(content="نعم"),
    ])
    confirm_route = router_node(confirm_state, _config(program_store))
    assert confirm_route["intent"] == "program_edit_confirmation"

    outcome = program_edit_confirmation_node({**confirm_state, **confirm_route}, _config(program_store))
    assert outcome["program_updated"] is True
    assert _program_snapshot(program_store.ledger) == _without(
        before_snapshot, seeded, {"Leg A": {"barbell squat"}, "Leg B": {"barbell squat"}}
    )


def test_delete_only_exercise_on_day_returns_clear_answer_and_saves_no_empty_day(program_store, monkeypatch):
    # A generated day needs three exercises; a Player's own edits can leave one.
    _seed_program(program_store, DEFAULT_DAYS)
    saved = program_store.ledger.get_active_program().model_dump()
    for key in ("id", "version", "weeks"):
        saved.pop(key, None)
    saved["days"][0]["exercises"] = saved["days"][0]["exercises"][1:2]
    program_store.ledger.save_training_program(saved)
    model = _scripted(monkeypatch, [])
    before_version = program_store.ledger.get_active_program().version
    before_snapshot = _program_snapshot(program_store.ledger)

    _route, result = _run_delete_flow(program_store, "احذف تمرين القرفصاء من يوم الرجل")

    assert model.calls == []
    assert result.get("program_edit_preview") is None
    assert "Leg Day" in result["response_content"]
    assert "تمرين واحد على الأقل" in result["response_content"]
    assert "مفيش حاجة اتغيرت" in result["response_content"]
    assert program_store.ledger.get_active_program().version == before_version
    assert _program_snapshot(program_store.ledger) == before_snapshot
