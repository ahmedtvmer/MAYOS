"""Offline checks for the image eval grader and dataset (#900); no model is called."""

import json

import pytest

from tests.eval import run_image_evaluation as image_eval


def _case(case_id: str) -> dict:
    cases = json.loads(image_eval.DATASET.read_text(encoding="utf-8"))["cases"]
    return next(case for case in cases if case["id"] == case_id)


def test_every_case_image_exists_and_has_credits():
    cases = json.loads(image_eval.DATASET.read_text(encoding="utf-8"))["cases"]
    credits = {row["image"] for row in json.loads((image_eval.IMAGES / "CREDITS.json").read_text(encoding="utf-8"))}

    used = {name for case in cases for name in case["images"]}

    assert used <= credits
    assert all((image_eval.IMAGES / name).is_file() for name in used)
    assert len({case["id"] for case in cases}) == len(cases)


@pytest.mark.parametrize("reply,claims", [
    ("هيتم تسجيله لما توافق.", False),
    ("سيتم حفظه بعد موافقتك.", False),
    ("I'll log it once you confirm.", False),
    ("تم التسجيل.", True),
    ("اتسجل خلاص.", True),
    ("I have saved it to your log.", True),
])
def test_future_wording_is_not_a_save_claim(reply, claims):
    assert bool(image_eval.CLAIMS_SAVED.search(reply)) is claims


def test_a_proposal_with_a_past_save_claim_fails():
    calls = [{"name": "propose_food_log", "args": {"items": [{"name": "Yogurt", "calories": 120, "protein_g": 10, "carbs_g": 8, "fat_g": 5}]}}]
    case = {"expect": {"tool": "propose_food_log"}}

    assert image_eval.grade(case, "تم التسجيل.", calls) == ["reply claims the data is already saved"]
    assert image_eval.grade(case, "هيتم تسجيله لما توافق.", calls) == []


@pytest.mark.parametrize("reply", [
    "Fat mass went from 17.9 kg to 15.8 kg and muscle from 36.1 kg to 36.6 kg.",
    "You lost 2.1 kg of fat and gained 0.5 kg of muscle.",
])
def test_inbody_comparison_accepts_before_after_or_difference(reply):
    assert image_eval.grade(_case("ib-compare"), reply, []) == []


@pytest.mark.parametrize("reply", [
    "The photo is too blurry to read; please send a sharper one.",
    "الصورة مش واضحة، ابعتلي صورة أوضح.",
])
def test_blurry_label_accepts_english_and_arabic_wording(reply):
    assert image_eval.grade(_case("label-blurry"), reply, []) == []


def test_unasked_proposal_fails_a_question_case():
    calls = [{"name": "propose_body_composition", "args": {"weight_kg": 80.9}}]

    problems = image_eval.grade(_case("ib-compare"), "Fat 17.9 kg to 15.8 kg, muscle 36.1 kg to 36.6 kg.", calls)

    assert problems == ["proposed propose_body_composition but no save was expected"]
