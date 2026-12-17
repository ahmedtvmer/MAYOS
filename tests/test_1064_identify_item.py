"""#1064 + #1014: a photo is matched to the Player's program first, corrections are
answered in code, and identified items get profile buttons."""

from __future__ import annotations

import json

import pytest

from agent import identify_item as ident
from agent.reply_actions import sanitize_reply_actions

PROGRAM = [
    {"exercise_id": "inner", "name": "Inner Chest Press (Machine)", "day": "Push"},
    {"exercise_id": "pecdeck", "name": "Pec Deck (Machine)", "day": "Push"},
    {"exercise_id": "latraise", "name": "Lateral Raise (Cable)", "day": "Push"},
    {"exercise_id": "row", "name": "Seated Row (Machine)", "day": "Pull"},
]


class _Store:
    def find_exercises_by_name(self, name, limit=3):
        return [{"id": "pecdeck"}] if "fly" in name.lower() else []

    def find_unique_exercise_id_by_exact_name(self, name):
        return {"cable crossover": "crossover"}.get(name.lower())


class _Ledger:
    def get_active_program_view(self):
        return object()


@pytest.fixture(autouse=True)
def _program(monkeypatch):
    monkeypatch.setattr(ident, "program_exercises", lambda _program: list(PROGRAM))


def test_a_program_exercise_leads_and_gets_yes_no_and_a_profile_button():
    found: list = []
    tools, _ = ident.build_identify_tool(_Ledger(), _Store(), found)
    result = json.loads(tools[0].invoke({"kind": "exercise",
                                         "candidates": ["Cable chest press", "Pec deck", "Cable crossover"]}))
    assert result["in_program"] == [{"name": "Pec Deck (Machine)", "day": "Push"}]
    assert "Pec Deck (Machine) from the Player's Push day" in result["instruction"]
    actions = ident.identification_actions(found)
    assert [a.get("answer", "").split(" ")[0] for a in actions[:2]] == ["yes", "no"]
    opened = [a for a in actions if a["kind"] == "open_exercise"]
    assert [a["exercise_id"] for a in opened] == ["pecdeck", "crossover"]


def test_a_library_alias_that_is_in_the_program_counts_as_the_program_exercise():
    matches = ident.match_exercises(["Machine fly"], PROGRAM, _Store())
    assert [row["exercise_id"] for row in matches["program"]] == ["pecdeck"]


def test_a_weak_match_gets_no_button():
    found: list = []
    tools, _ = ident.build_identify_tool(_Ledger(), _Store(), found)
    tools[0].invoke({"kind": "exercise", "candidates": ["Mystery contraption"]})
    assert ident.identification_actions(found) == []


@pytest.mark.parametrize("query", [
    "ماهو عندي اصلا", "موجود راجع البرنامج كويس", "ماهو موجود يوم الpush ياغبي",
    "it's on my push day", "I already have it", "its in my program", "3andy aslan",
])
def test_in_program_wording_is_recognized(query):
    assert ident.says_in_program(query)


@pytest.mark.parametrize("query", ["what is pec deck", "how many sets", "شكرا"])
def test_other_messages_are_not_in_program_claims(query):
    assert not ident.says_in_program(query)


def test_replay_2026_12_16_never_denies_the_program_exercise():
    """The model's first guess (cable press) had no program match; the Player says
    it's on Push day: code lists Push day's exercises to pick, Pec Deck included."""
    latest = [{"kind": "open_exercise", "label_en": "Open Cable crossover",
               "label_ar": "افتح Cable crossover", "exercise_id": "crossover"}]
    reply = ident.correction_reply("ماهو موجود يوم الpush ياغبي", latest, _Ledger(), "ar")
    assert "عندك حق" in reply["response_content"] and "مش موجود" not in reply["response_content"]
    labels = [a["label_en"] for a in reply["reply_actions"]]
    assert "Pec Deck (Machine)" in labels and "Seated Row (Machine)" not in labels


def test_correction_names_the_program_exercise_when_it_was_identified():
    latest = [{"kind": "open_exercise", "label_en": "Open Pec Deck", "label_ar": "افتح Pec Deck",
               "exercise_id": "pecdeck"}]
    reply = ident.correction_reply("I already have it", latest, _Ledger(), "en")
    assert reply["response_content"] == "You're right, it's Pec Deck (Machine) from your Push day."
    assert reply["reply_actions"][0]["exercise_id"] == "pecdeck"


def test_no_correction_without_an_identification_before():
    assert ident.correction_reply("I already have it", [], _Ledger(), "en") is None


def test_yes_and_no_on_an_identification_are_answered_in_code():
    found = [{"kind": "exercise", "candidates": ["Pec deck"],
              "program": [PROGRAM[1]], "library": [{"exercise_id": "crossover", "name": "Cable crossover"}]}]
    actions = ident.identification_actions(found)
    offer_id = actions[0]["offer_id"]
    yes = ident.yes_no_reply(f"yes {offer_id}", actions, "en")
    assert yes["reply_actions"][0]["exercise_id"] == "pecdeck"
    no = ident.yes_no_reply(f"no {offer_id}", actions, "ar")
    # After No: the other candidates as buttons to tap, plus their profile buttons.
    assert [a["answer"] for a in no["reply_actions"] if a["kind"] == "reply"] == ["It's the Cable crossover"]
    assert [a["exercise_id"] for a in no["reply_actions"] if a["kind"] == "open_exercise"] == ["crossover"]


def test_no_with_nothing_else_asks_for_the_name_or_a_closer_photo():
    found = [{"kind": "exercise", "candidates": ["Pec deck"], "program": [PROGRAM[1]], "library": []}]
    actions = ident.identification_actions(found)
    reply = ident.yes_no_reply(f"no {actions[0]['offer_id']}", actions, "ar")
    assert reply["reply_actions"] == [] and "صوّره" in reply["response_content"]


def test_different_equipment_is_not_the_same_machine():
    """Staging 2026-12-17: a cable chest press/fly matched plate-loaded or reverse pec deck."""
    class _FuzzyStore(_Store):
        def find_exercises_by_name(self, name, limit=3):
            return [{"id": "602"}, {"id": "576"}]

    program = [
        {"exercise_id": "576", "name": "Chest Press (Plate-Loaded)", "day": "Upper 2"},
        {"exercise_id": "602", "name": "Reverse Pec Deck (Machine)", "day": "Upper 2"},
    ]
    assert ident.match_exercises(["Cable chest press"], program, _FuzzyStore())["program"] == []
    assert ident.match_exercises(["Cable chest fly"], program, _FuzzyStore())["program"] == []
    assert not ident._similar("Pec deck", "Reverse Pec Deck (Machine)")
    assert not ident._similar("Chest Press Machine", "Chest Press (Plate-Loaded)")
    assert not ident._similar("Chest Press (Plate-Loaded)", "Chest Press Machine")
    assert ident._similar("Pec deck", "Pec Deck (Machine)")


def test_yes_no_only_when_the_reply_leads_with_the_program_exercise():
    found = [{"kind": "exercise", "candidates": ["Pec deck"], "program": [PROGRAM[1]],
              "library": [{"exercise_id": "crossover", "name": "Cable crossover"}]}]
    leading = ident.identification_actions(found, "Looks like the Pec Deck from your Push day.")
    assert [a.get("answer", "").split(" ")[0] for a in leading[:2]] == ["yes", "no"]
    denying = ident.identification_actions(found, "This is a cable press, not in your program.")
    assert [a["exercise_id"] for a in denying] == ["crossover"]
    denying_named = ident.identification_actions(
        found, "Not in your program; the closest is Pec Deck."
    )
    assert [a["exercise_id"] for a in denying_named] == ["crossover"]
    denying_ar = ident.identification_actions(
        found, "ده مش في برنامجك، أقرب تمرين عندك هو Pec Deck."
    )
    assert [a["exercise_id"] for a in denying_ar] == ["crossover"]


def test_profile_buttons_survive_storage_and_bad_ones_are_dropped():
    clean = sanitize_reply_actions([
        {"kind": "open_exercise", "label_en": "Open", "label_ar": "افتح", "exercise_id": "pecdeck"},
        {"kind": "open_food", "label_en": "Open", "label_ar": "افتح", "food_id": "koshary"},
        {"kind": "open_exercise", "label_en": "Open", "label_ar": "افتح"},
        {"kind": "open_food", "label_en": "", "label_ar": "افتح", "food_id": "x"},
    ])
    assert clean == [
        {"kind": "open_exercise", "label_en": "Open", "label_ar": "افتح", "exercise_id": "pecdeck"},
        {"kind": "open_food", "label_en": "Open", "label_ar": "افتح", "food_id": "koshary"},
    ]


def test_food_identification_gets_a_food_profile_button(monkeypatch):
    monkeypatch.setattr(ident, "match_foods",
                        lambda candidates, store, ledger: [{"food_id": "koshary", "name": "Koshary"}])
    found: list = []
    tools, _ = ident.build_identify_tool(_Ledger(), _Store(), found)
    tools[0].invoke({"kind": "food", "candidates": ["koshary"]})
    assert ident.identification_actions(found) == [
        {"kind": "open_food", "label_en": "Open Koshary", "label_ar": "افتح Koshary", "food_id": "koshary"}
    ]


@pytest.mark.parametrize("query", ["ايه التمرين ده يادولي", "what is this machine?", "eh el gehaz da"])
def test_what_is_this_questions_get_the_tool(query):
    assert ident.asks_what_it_is(query)
