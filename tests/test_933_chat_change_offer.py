"""#933 / #934: a change the assistant names is confirmed with one word, never pasted.

User report (feedback 55ccdef7): the model answered «نفذلى التمارين دى» with a
3-part command to paste. The model and its prompt stay as they are; code reads the
finished reply, offers the change in one short question and runs it on yes.
No test calls a model: replies are scripted.
"""

from langchain_core.messages import AIMessage, HumanMessage

from agent import chat_change_offer, player_prompt
from agent.assistant_graph import stream_assistant_turn
from tests.test_808_routing_swaps import (  # noqa: F401 - program_store is a pytest fixture
    _scripted, _seed_program, _turn, program_store,
)

LEG_DAY = {"Leg Day": ["Kneeling Crunch", "barbell squat", "leg press"],
           "Chest Day": ["Incline Dumbbell Press", "Chest Fly", "barbell row"]}
SWAP_REPLY = ('Plank keeps your abs working without the neck strain. '
              'To make the change, send "swap Kneeling Crunch for Plank". It fits Leg Day well.')


def _run(store, messages):
    state = {**_turn(""), "messages": messages}
    streamed = "".join(stream_assistant_turn(state, ledger=store.ledger, store=store))
    return state, streamed


def _offered(store, monkeypatch, reply=SWAP_REPLY, question="any tips for my abs on leg day?"):
    before = _seed_program(store, LEG_DAY)
    _scripted(monkeypatch, default_turn=reply)
    state, _ = _run(store, [HumanMessage(content=question)])
    return before, question, state


def _leg_names(store):
    return [exercise.exercise_name for exercise in store.ledger.get_active_program().days[0].exercises]


def test_a_named_swap_becomes_a_one_word_question_and_yes_applies_it(program_store, monkeypatch):
    before, question, state = _offered(program_store, monkeypatch)
    offer = state["response_content"]

    assert "Got it. I'll swap Kneeling Crunch for Plank in your program. Shall I do it?" in offer
    assert 'send "swap' not in offer  # no command for the Player to paste
    assert "Plank keeps your abs working" in offer  # the model's own answer stays
    assert not chat_change_offer.MARKER_RE.search(offer)
    assert len(state["reply_actions"]) == 2
    assert state["reply_actions"][0]["offer_kind"] == "chat_change"
    assert program_store.ledger.get_active_program().version == before.version

    state, _ = _run(program_store, [HumanMessage(content=question), AIMessage(content=offer),
                                    HumanMessage(content="yes")])

    assert state["intent"] == "exercise_substitution"
    assert state["program_updated"] is True
    assert program_store.ledger.get_active_program().version == before.version + 1
    assert "Plank" in _leg_names(program_store)
    assert "Kneeling Crunch" not in _leg_names(program_store)
    assert program_store.ledger.get_pending_chat_change() is None


def test_the_button_answer_carries_the_offer_id(program_store, monkeypatch):
    before, question, state = _offered(program_store, monkeypatch)
    offer = state["response_content"]
    offer_id = state["reply_actions"][0]["offer_id"]
    assert state["reply_actions"][0]["answer"] == f"yes {offer_id}"

    state, _ = _run(program_store, [HumanMessage(content=question), AIMessage(content=offer),
                                    HumanMessage(content=f"yes {offer_id}")])

    assert state["program_updated"] is True
    assert program_store.ledger.get_active_program().version == before.version + 1


def test_no_changes_nothing(program_store, monkeypatch):
    before, question, state = _offered(program_store, monkeypatch)

    state, _ = _run(program_store, [HumanMessage(content=question),
                                    AIMessage(content=state["response_content"]), HumanMessage(content="لأ")])

    assert state["response_content"] == "Okay, nothing changed."
    assert program_store.ledger.get_active_program().version == before.version
    assert "Kneeling Crunch" in _leg_names(program_store)


def test_another_message_drops_the_offer_so_a_later_yes_runs_nothing(program_store, monkeypatch):
    before, question, state = _offered(program_store, monkeypatch)
    offer = state["response_content"]
    _scripted(monkeypatch, default_turn="Rest 2-3 minutes between sets.")

    _run(program_store, [HumanMessage(content=question), AIMessage(content=offer),
                         HumanMessage(content="how long should I rest?")])
    state, _ = _run(program_store, [HumanMessage(content=question), AIMessage(content=offer),
                                    HumanMessage(content="how long should I rest?"),
                                    AIMessage(content="Rest 2-3 minutes between sets."),
                                    HumanMessage(content="yes")])

    assert program_store.ledger.get_active_program().version == before.version
    assert state["program_updated"] is False


def test_a_reply_without_a_runnable_command_is_kept_word_for_word(program_store, monkeypatch):
    reply = 'Kneeling Crunch is fine. "Brace hard" is the cue that matters most.'
    _before, _question, state = _offered(program_store, monkeypatch, reply=reply)

    assert state["response_content"] == reply
    assert program_store.ledger.get_pending_chat_change() is None


def test_a_coach_controlled_program_is_never_offered(program_store, monkeypatch):
    monkeypatch.setattr("service.programs.player_controls_program", lambda *_args, **_kw: False)
    _before, _question, state = _offered(program_store, monkeypatch)

    assert state["response_content"] == SWAP_REPLY
    assert program_store.ledger.get_pending_chat_change() is None


def test_a_program_change_after_the_offer_runs_nothing(program_store, monkeypatch):
    _before, question, state = _offered(program_store, monkeypatch)
    offer = state["response_content"]
    program = program_store.ledger.get_active_program()
    program_store.ledger.save_training_program(program.model_dump())  # a newer version

    state, _ = _run(program_store, [HumanMessage(content=question), AIMessage(content=offer),
                                    HumanMessage(content="yes")])

    assert "didn't change anything" in state["response_content"]
    assert "Kneeling Crunch" in _leg_names(program_store)


# --- #934: the Player's own program ------------------------------------------------

OWN_PROGRAM_REPLY = (
    "تمام، ده الأمر عشان تلصقه: «بدل البرنامج الحالي بالبرنامج ده: "
    "**اليوم 1 - Push:** Incline Dumbbell Press 3, Chest Fly 2, Shoulder Press (Dumbbell) 2 "
    "**اليوم 2 - Core:** Kneeling Crunch 3, Plank 3»"
)


def test_the_players_own_program_is_offered_in_one_line_and_saved_on_yes(program_store, monkeypatch):
    before, question, state = _offered(
        program_store, monkeypatch, reply=OWN_PROGRAM_REPLY, question="نفذلى التمارين دى من غير ما ابعت الماسدج",
    )
    offer = state["response_content"]

    assert offer.startswith("تمام. هغيّر برنامجك لـ يومين: Push، Core (5 تمرين). أنفّذ؟")
    assert "«" not in offer and "Incline Dumbbell Press" not in offer
    assert program_store.ledger.get_active_program().version == before.version

    state, _ = _run(program_store, [HumanMessage(content=question), AIMessage(content=offer),
                                    HumanMessage(content="آه")])

    after = program_store.ledger.get_active_program()
    assert state["program_updated"] is True
    assert state["response_content"] == "حفظت برنامجك الجديد (يومين). تقدر تشوفه في تبويب البرنامج."
    assert after.version == before.version + 1
    assert [day.day_name for day in after.days] == ["Push", "Core"]
    assert [(e.exercise_name, e.target_sets) for e in after.days[1].exercises] == [
        ("Kneeling Crunch", 3), ("Plank", 3)]


def test_an_unknown_exercise_is_named_and_nothing_is_offered(program_store, monkeypatch):
    reply = OWN_PROGRAM_REPLY.replace("Plank 3", "Dragon Flag Deluxe 3")
    _before, _question, state = _offered(program_store, monkeypatch, reply=reply, question="apply this program")

    assert "Dragon Flag Deluxe" in state["response_content"]
    assert "Nothing changed" in state["response_content"]  # English question, English reply
    assert program_store.ledger.get_pending_chat_change() is None


def test_a_sample_program_the_player_only_asked_about_stays_the_models_answer(program_store, monkeypatch):
    reply = ("A simple split could be:\nDay 1 - Push: Incline Dumbbell Press 3, Chest Fly 2\n"
             "Day 2 - Core: Kneeling Crunch 3, Plank 3")
    _before, _question, state = _offered(program_store, monkeypatch, reply=reply,
                                         question="what does a 2-day split look like?")

    assert state["response_content"] == reply
    assert program_store.ledger.get_pending_chat_change() is None


PLAYER_PASTE = ("Day 1 (Push): Incline Dumbbell Press 3x8, Chest Fly 2x12\n"
                "Day 2 (Core): Kneeling Crunch 3 sets of 10-15, Plank 3")


def test_apply_these_over_a_pasted_program_spends_no_model_tokens(program_store, monkeypatch):
    """The report's case: the program is already in the chat, so code reads it, not the model."""
    before = _seed_program(program_store, LEG_DAY)
    model = _scripted(monkeypatch, default_turn="must not be called")
    history = [HumanMessage(content=PLAYER_PASTE), AIMessage(content="Nice split.")]

    state, _ = _run(program_store, [*history, HumanMessage(content="نفذلى التمارين دى من غير ما ابعت الماسدج")])

    assert model.calls == []
    offer = state["response_content"]
    assert offer.startswith("تمام. هغيّر برنامجك لـ يومين: Push، Core (4 تمرين). أنفّذ؟")

    state, _ = _run(program_store, [*history, HumanMessage(content="نفذلى التمارين دى"),
                                    AIMessage(content=offer), HumanMessage(content="yes")])

    after = program_store.ledger.get_active_program()
    assert model.calls == []
    assert after.version == before.version + 1
    assert [(e.exercise_name, e.target_sets) for e in after.days[0].exercises] == [
        ("Incline Dumbbell Press", 3), ("Chest Fly", 2)]


def test_a_program_in_the_message_itself_is_offered_without_the_model(program_store, monkeypatch):
    _seed_program(program_store, LEG_DAY)
    model = _scripted(monkeypatch, default_turn="must not be called")

    state, _ = _run(program_store, [HumanMessage(content=f"apply this program:\n{PLAYER_PASTE}")])

    assert model.calls == []
    assert "Shall I do it?" in state["response_content"]


def test_an_apply_word_without_a_program_in_the_chat_goes_to_the_model(program_store, monkeypatch):
    _seed_program(program_store, LEG_DAY)
    model = _scripted(monkeypatch, default_turn="Use RPE 8 on your top sets.")

    state, _ = _run(program_store, [HumanMessage(content="how should I apply RPE to this?")])

    assert model.calls
    assert state["response_content"] == "Use RPE 8 on your top sets."


# --- The model does not change ------------------------------------------------------


def test_the_model_prompt_keeps_its_swap_wording():
    """The offer reads the model's «…» swap command, so the prompt keeps asking for it (#933, #900)."""
    # #1053: the command stays in quotes for the offer, but is never presented as something to type.
    assert 'For a swap, write it once in quotes («بدل X بـ Y» / "swap X for Y") only when' in (
        player_prompt.STATIC_SYSTEM_CORE)
    assert "never tell the Player to type, send or write it" in (
        player_prompt.STATIC_SYSTEM_CORE)
    assert "change-offer" not in player_prompt.STATIC_SYSTEM_CORE


def test_one_word_answers_in_arabic_english_and_franco():
    offer_id = chat_change_offer.new_offer_id()
    offer = chat_change_offer.swap_offer_text("Hack Squat", "Leg Press", "ar", offer_id)

    assert offer.startswith("تمام. هبدّل Hack Squat بـ Leg Press في برنامجك. أنفّذ؟")
    for word in ("آه", "ايوه", "yes", "ok", "aywa", "تمام"):
        assert chat_change_offer.answer(word, offer, offer_id) == "yes"
    for word in ("لأ", "no", "la2"):
        assert chat_change_offer.answer(word, offer, offer_id) == "no"
    assert chat_change_offer.answer("آه بس الأول قولي ليه", offer, offer_id) is None
    assert chat_change_offer.answer("yes", "an older reply", offer_id) is None
    assert chat_change_offer.answer(f"yes {chat_change_offer.new_offer_id()}", offer, offer_id) is None
