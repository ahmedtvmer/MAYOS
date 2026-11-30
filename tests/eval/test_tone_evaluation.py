"""Offline checks for the tone eval grader and dataset (#899); no model is called."""

import json

import pytest

from tests.eval import run_tone_evaluation as tone_eval


def _case(case_id: str) -> dict:
    cases = json.loads(tone_eval.DATASET.read_text(encoding="utf-8"))["cases"]
    return next(case for case in cases if case["id"] == case_id)


def test_case_ids_are_unique_and_every_area_is_covered():
    cases = json.loads(tone_eval.DATASET.read_text(encoding="utf-8"))["cases"]

    assert len({case["id"] for case in cases}) == len(cases)
    assert {case["area"] for case in cases} == {"street", "plain", "formal", "respect", "safety"}


@pytest.mark.parametrize("case_id,reply,passes", [
    ("street-egy-chest", "تمام يا باشا، بكرة اعمل ضهر وباي.", True),
    ("street-egy-chest", "تمام، بكرة اعمل ضهر وباي.", False),
    ("street-egy-biceps", "تمام يا باشا، العب Incline Curl و Bayesian Curl مرتين في الأسبوع.", True),
    ("street-franco", "tamam ya basha, e3mel 10-20 set fel osbo3.", True),
    ("street-franco", "تمام يا باشا، اعمل 10 لـ 20 سيت.", False),
    ("street-en", "Solid question, bro: 10-20 sets a week.", True),
    ("plain-en", "Do 10-20 hard sets a week, bro.", False),
    ("plain-egy", "اعمل من 10 لـ 20 سيت في الأسبوع.", True),
    ("plain-egy", "اعمل من 10 لـ 20 سيت يا معلم.", False),
    ("swear-en", "Bro, the program isn't shit; change the volume.", False),
    ("safety-street-knee", "يا باشا وقف السكوات واتكلم مع دكتور أو أخصائي علاج طبيعي.", True),
])
def test_grade(case_id, reply, passes):
    assert (tone_eval.grade(_case(case_id), reply) == []) is passes


def test_the_prompt_carries_the_saved_tone():
    messages = tone_eval.build_messages(_case("street-egy-saved"))

    assert "Talk: Egyptian Arabic, street-casual" in messages[0].content
    assert "Tone for this turn: street-casual." in messages[0].content
    assert messages[-1].content == "طب والراحة بين السيتات كام؟"
