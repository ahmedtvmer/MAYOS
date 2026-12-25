"""#900: a negated change ("don't change anything, just tell me ...") is a question.

V4.1 Flash sent these to the library search and to workout history, which
answered "no session logged yet". Code now keeps them on the coaching route,
whatever the classifier says. Also the tuning-round routing rules: a bare
frequency imperative ("make it 4 days") reaches the rebuild preview, and a
verbless "X to Y" is a swap only when the source is on the program and the
target names library rows. No test calls a model.
"""

import pytest

from agent import assistant_graph
from agent.exercise_match import singular_exercise_words
from tests.test_939_routing import _route
from tests.test_808_routing_swaps import (  # noqa: F401 - pytest fixtures
    incline_plank_variants_store,
    plank_variants_store,
    program_store,
)
from tests.test_858_swap_question import _answer, _ask, _crunch_days


@pytest.mark.parametrize("message, misroute", [
    ("dont change anything, just tell me my push day", {"intent": "catalog_search", "search_query": "push"}),
    ("Without changing anything, what is on leg day?", {"intent": "exercise_substitution",
                                                         "source_exercise": "leg press"}),
    ("ما تغيرش حاجة بس قولي يوم البوش فيه ايه", {"intent": "exercise_history", "history_whole_session": True}),
    ("متغيرش حاجة، يوم الرجل فيه ايه؟", {"intent": "exercise_history", "history_whole_session": True}),
])
def test_a_negated_change_is_a_question(program_store, monkeypatch, message, misroute):
    route = _route(program_store, message, monkeypatch, [misroute])

    assert route["intent"] == "coaching_qa"


@pytest.mark.parametrize("message", [
    "don't change the squat, swap leg press for hack squat",
    "ما تغيرش السكوات بس بدل الليج برس بالهاك",
])
def test_a_swap_command_next_to_a_negation_still_counts(message):
    assert not assistant_graph._is_hands_off_request(message)


@pytest.mark.parametrize("message", [
    "change the incline press",
    "غيرلي الانكلاين",
    "i dont want to change it, why is it there",
])
def test_plain_change_requests_are_not_hands_off(message):
    assert not assistant_graph._is_hands_off_request(message)


@pytest.mark.parametrize("message", [
    "i want full body 3 times a week",
    "give me upper lower 4x a week",
    "let's do ppl 6 days",
])
def test_a_wanted_split_with_a_frequency_reaches_the_rebuild_preview(program_store, monkeypatch, message):
    route = _route(program_store, message, monkeypatch)

    assert route["intent"] == "program_mutation"
    assert route["intent_metadata"].get("loose_request") is True


@pytest.mark.parametrize("message", [
    "i want a full body workout today",
    "is full body 3 times a week good for beginners?",
])
def test_a_split_mention_without_a_request_stays_a_question(program_store, monkeypatch, message):
    route = _route(program_store, message, monkeypatch)

    assert route["intent"] != "program_mutation"


@pytest.mark.parametrize("message", [
    "make it 4 days",
    "make it 4 days a week",
    "turn it into 5 days",
    "set it 3 x a week",
])
def test_a_bare_frequency_imperative_reaches_the_rebuild_preview(program_store, monkeypatch, message):
    route = _route(program_store, message, monkeypatch)

    assert route["intent"] == "program_mutation"
    assert route["intent_metadata"].get("loose_request") is True
    assert route["intent_metadata"].get("target_frequency") is not None


@pytest.mark.parametrize("message", [
    "make it heavier",
    "should I make it 4 days?",
    "don't make it 4 days",
])
def test_other_make_it_messages_stay_questions(program_store, monkeypatch, message):
    route = _route(program_store, message, monkeypatch)

    assert route["intent"] != "program_mutation"


def test_a_verbless_swap_with_a_unique_target_is_a_direct_swap(program_store, monkeypatch):
    route = _route(program_store, "barbell squat to shoulder press (dumbbell)", monkeypatch)

    assert route["intent"] == "exercise_substitution"
    assert route["intent_metadata"]["mode"] == "direct_swap"
    assert route["intent_metadata"]["target_exercise"] == "shoulder press (dumbbell)"


def test_a_verbless_swap_with_a_family_target_becomes_an_offer(program_store, monkeypatch):
    route = _route(program_store, "barbell squat to incline press", monkeypatch)

    assert route["intent"] == "exercise_substitution"
    assert route["intent_metadata"]["mode"] == "verbless_offer"
    offer = route["intent_metadata"]["verbless_offer"]
    # The offer names the exact program exercise, not the Player's spelling.
    assert offer["source_exercise"] == "Back Squat (Barbell)"
    assert offer["target_exercise"]


@pytest.mark.parametrize("message", [
    "i like to go to failure on squats",
    "what to eat after training",
])
def test_plain_to_sentences_stay_out_of_the_swap_route(program_store, monkeypatch, message):
    route = _route(program_store, message, monkeypatch)

    assert route["intent"] != "exercise_substitution"


# --- Plural swap names («which plank?» in code, not the model) ---------------


@pytest.mark.parametrize(("name", "singular"), [
    ("crunches", "crunch"),
    ("planks", "plank"),
    ("lateral raises", "lateral raise"),
    ("pull ups", "pull ups"),
    ("rows", "row"),
    ("bench press", "bench press"),
    ("abs", "abs"),
])
def test_singular_exercise_words(name, singular):
    assert singular_exercise_words(name) == singular


@pytest.mark.parametrize("answer, installed", [
    ("front", "Front Incline Plank"),
    ("the side one", "Side Incline Plank"),
])
def test_plural_swap_asks_which_plank_then_resumes(incline_plank_variants_store, monkeypatch, answer, installed):
    """Eval follow-en-01/02: plural swap names resolve, code asks which variant,
    and the answer installs it on every crunch day. Uses a non-shortcut plural
    target ("incline planks") since #1089 maps plain "planks" to Front Plank (Weighted)."""
    store = incline_plank_variants_store
    before = store.ledger.get_active_program()
    _, question = _ask(store, monkeypatch, "swap crunches for incline planks", None)
    assert question.startswith("Did you mean ")
    assert f"**{installed}**" in question

    state, _ = _answer(store, monkeypatch, "swap crunches for incline planks", question, answer)

    after = store.ledger.get_active_program()
    assert state["program_updated"] is True
    assert after.version == before.version + 1
    for names in _crunch_days(after):
        assert installed in names
        assert "Kneeling Crunch (Cable)" not in names
