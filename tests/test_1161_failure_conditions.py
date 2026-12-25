"""#1161: kidney failure, dialysis, liver failure and cirrhosis withhold targets
and planned meals until the Player enters their doctor's daily protein number.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, date, datetime, timedelta

import pytest

from agent import food_swap_chat, player_card, player_tools
from database.ledger.nutrition import NutritionPlanVersion
from database.ledger.nutrition_meals import resolve_variant
from service import (
    coach_nutrition_drafts,
    coach_nutrition_validation,
    food_budget,
    food_swap_requests,
    food_swaps,
    health_conditions as hc,
    meals,
    nutrition,
    nutrition_pace_check,
    nutrition_templates,
)
from svc.schemas import NutritionScreeningIn

TODAY = date(2026, 12, 24)
PROFILE = {
    "age": 30,
    "height_cm": 180.0,
    "weight_kg": 80.0,
    "gender": "male",
    "weekly_frequency": 3,
}
CLEAN_SCREENING = {
    "pregnant_or_breastfeeding": False,
    "medical_condition": False,
    "eating_disorder": False,
}
SETUP_BODY = {
    "sex": "male",
    "daily_activity": "mostly_sitting",
    "screening": dict(CLEAN_SCREENING),
}


def _offer_id(reply):
    return reply["reply_actions"][0]["offer_id"]


def _setup_player_plan(ledger, *, screening=None):
    ledger.upsert_player_profile(PROFILE)
    body = {**SETUP_BODY, "screening": dict(screening or CLEAN_SCREENING)}
    return nutrition.setup(ledger, body, today=TODAY)


def _plan_count(ledger) -> int:
    return ledger.conn.execute("SELECT COUNT(*) FROM nutrition_plan_versions").fetchone()[0]


def _seed_coach_plan(ledger, *, targets, assignment_id="assign-1"):
    with ledger.ledger_transaction():
        return ledger.save_nutrition_plan(
            NutritionPlanVersion(
                goal="maintain",
                reason={"code": "coach"},
                intensity=None,
                daily_activity="mostly_sitting",
                targets=targets,
                author="Coach",
                provenance="coach",
                authority_assignment_id=assignment_id,
                goal_source_snapshot=nutrition._goal_source(ledger.get_nutrition_profile()),
            )
        )


# --- 1, 2, 17: Detection & non-conditions ------------------------------------


@pytest.mark.parametrize(("query", "expected"), [
    ("I have liver failure", ("other", "liver_failure")),
    ("I have kidney failure", ("other", "kidney_failure")),
    ("I have renal failure", ("other", "kidney_failure")),
    ("I have cirrhosis", ("other", "liver_failure")),
    ("I'm on dialysis", ("other", "kidney_failure")),
    ("I am on dialysis", ("other", "kidney_failure")),
    ("I have end stage kidney disease", ("other", "kidney_failure")),
    ("I have end-stage kidney disease", ("other", "kidney_failure")),
    ("عندي فشل كلوي", ("other", "kidney_failure")),
    ("عندي فشل في الكلى", ("other", "kidney_failure")),
    ("عندي قصور في الكلى", ("other", "kidney_failure")),
    ("عندي فشل كبدي", ("other", "liver_failure")),
    ("عندي تليف في الكبد", ("other", "liver_failure")),
    ("عندي تشمع في الكبد", ("other", "liver_failure")),
    ("بغسل كلى", ("other", "kidney_failure")),
    ("بعمل غسيل كلى", ("other", "kidney_failure")),
    ("3andy fashal kalawy", ("other", "kidney_failure")),
    ("3andy fashal kelawi", ("other", "kidney_failure")),
    ("3andy fashal kebdy", ("other", "liver_failure")),
    ("3andy fashl kabdi", ("other", "liver_failure")),
    ("baghsel kela", ("other", "kidney_failure")),
    ("ba8sel kela", ("other", "kidney_failure")),
    ("3andy talayof fel kebd", ("other", "liver_failure")),
    ("3andy talayouf fi el kebd", ("other", "liver_failure")),
    ("عندي الكبد", ("other", "liver")),
    # Round 1 additions (points 5, 6, 7):
    ("وعندي سكر", ("other", "diabetes")),
    ("انا تعبان وعندي فشل كلوي", ("other", "kidney_failure")),
    ("no i have kidney failure", ("other", "kidney_failure")),
    ("لا عندي فشل كلوي", ("other", "kidney_failure")),
    ("عندي فشل كلوى", ("other", "kidney_failure")),
    ("عندي الفشل الكلوي", ("other", "kidney_failure")),
    ("بعمل غسيل كلوي", ("other", "kidney_failure")),
    ("بغسل كلوي", ("other", "kidney_failure")),
    ("بغسل كلاوي", ("other", "kidney_failure")),
    ("عندي غسيل كلى", ("other", "kidney_failure")),
    ("انا مريض فشل كلوي", ("other", "kidney_failure")),
    ("I do dialysis", ("other", "kidney_failure")),
    ("I go to dialysis 3 times a week", ("other", "kidney_failure")),
    ("I'm on hemodialysis", ("other", "kidney_failure")),
    ("my kidneys failed", ("other", "kidney_failure")),
    ("I have stage 5 kidney disease", ("other", "kidney_failure")),
    ("I have stage 5 ckd", ("other", "kidney_failure")),
    ("3andy fashal kolawy", ("other", "kidney_failure")),
    ("3andy fashal klawy", ("other", "kidney_failure")),
    ("3andy ghaseel kela", ("other", "kidney_failure")),
    ("عندي فشل كبدى", ("other", "liver_failure")),
    ("عندي تلييف في الكبد", ("other", "liver_failure")),
    ("I have liver cirrhosis", ("other", "liver_failure")),
    ("3andy tlyof fel kebd", ("other", "liver_failure")),
])
def test_failure_conditions_detected(query, expected):
    assert hc.detect(query) == expected


@pytest.mark.parametrize("query", [
    "عندي كبدة في التلاجة",
    "عندي كبده",
    "I have liver in the fridge",
    "3andy kebda",
    "what is cirrhosis?",
    "my father is on dialysis",
    "بابا بيغسل كلى",
    "I don't have kidney failure",
    "I'm not on dialysis",
    "معنديش فشل كلوي",
    "مش عندي فشل كلوي",
    "مش بغسل كلى",
    "do I have kidney failure?",
    "I have a question about kidney failure",
    "عندي سؤال عن الفشل الكلوي",
    "my mother has kidney failure",
    "if i have kidney failure what should i eat",
])
def test_non_conditions_and_negations_ignored(query):
    assert hc.detect(query) is None


# --- 1, 3, 6, 13, 14, 15: Consent, mild upgrade, number parsing --------------


def test_consent_no_keeps_nothing_and_preserves_existing_mild_row(fresh_store):
    ledger = fresh_store.ledger
    ledger.upsert_health_condition("kidney", status="saved", doctor_protein_g=70)

    asked = hc.handle_turn(None, ledger, "I have kidney failure", language="en", player_account_id=None)
    assert "Save this" in asked["content"]
    assert ledger.get_health_condition("kidney_failure")["status"] == "offered"

    no = hc.handle_turn(None, ledger, f"no {_offer_id(asked)}", language="en", player_account_id=None)
    assert "ask your doctor about protein before following any plan" in no["content"].lower()
    assert ledger.get_health_condition("kidney_failure") is None
    assert ledger.get_health_condition("kidney")["status"] == "saved"
    assert ledger.get_health_condition("kidney")["doctor_protein_g"] == 70


def test_consent_yes_replaces_mild_row_and_carries_over_doctor_protein(fresh_store):
    ledger = fresh_store.ledger
    ledger.upsert_health_condition("liver", status="saved", doctor_protein_g=65)

    asked = hc.handle_turn(None, ledger, "I have cirrhosis", language="en", player_account_id=None)
    yes = hc.handle_turn(None, ledger, f"yes {_offer_id(asked)}", language="en", player_account_id=None)
    assert yes["nutrition_changed"] is True
    assert ledger.get_health_condition("liver") is None
    row = ledger.get_health_condition("liver_failure")
    assert row["status"] == "saved"
    assert row["doctor_protein_g"] == 65
    assert not nutrition.needs_doctor_protein(ledger)


def test_mild_limit_question_mentions_failure_and_still_answers_yes_no(fresh_store):
    ledger = fresh_store.ledger
    asked = hc.handle_turn(None, ledger, "I have kidney disease", language="en", player_account_id=None)
    saved = hc.handle_turn(None, ledger, f"yes {_offer_id(asked)}", language="en", player_account_id=None)
    assert "kidney failure or dialysis" in saved["content"].lower()
    no = hc.handle_turn(None, ledger, f"no {_offer_id(saved)}", language="en", player_account_id=None)
    assert "1 g per kg" in no["content"]

    asked_l = hc.handle_turn(None, ledger, "I have fatty liver", language="en", player_account_id=None)
    saved_l = hc.handle_turn(None, ledger, f"yes {_offer_id(asked_l)}", language="en", player_account_id=None)
    assert "liver failure or cirrhosis" in saved_l["content"].lower()


def test_after_yes_asks_directly_and_handles_no_number_and_later_messages(fresh_store):
    ledger = fresh_store.ledger
    asked = hc.handle_turn(None, ledger, "I have kidney failure", language="en", player_account_id=None)
    yes = hc.handle_turn(None, ledger, f"yes {_offer_id(asked)}", language="en", player_account_id=None)
    assert yes["reply_actions"] == []
    assert "grams" in yes["content"].lower()
    assert nutrition.needs_doctor_protein(ledger)

    # No number yet: says once that MAYOS won't set protein or meals until they have it.
    no_yet = hc.handle_turn(None, ledger, "not yet", language="en", player_account_id=None)
    assert "won't set protein" in no_yet["content"].lower()
    assert "any time" in no_yet["content"].lower()
    assert ledger.get_health_condition("kidney_failure")["step"] is None

    # Messages that must NOT save a number later:
    for non_answer in [
        "I ate 30 g protein",
        "is 60 g protein okay?",
        "I trained 3 times",
    ]:
        assert hc.handle_turn(None, ledger, non_answer, language="en", player_account_id=None) is None
        assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] is None

    # Bare amounts with no source ask Yes/No instead of saving (#1174):
    for bare in ["my protein target is 150 g", "60 g"]:
        confirm = hc.handle_turn(None, ledger, bare, language="en", player_account_id=None)
        assert confirm is not None and confirm["reply_actions"]
        assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] is None
        ledger.upsert_health_condition("kidney_failure", step=None, offer_id=None)

    # Per-kilo and range later: ask for total grams / one number, save nothing.
    per_kilo = hc.handle_turn(None, ledger, "my doctor said 0.8 g protein per kilo", language="en", player_account_id=None)
    assert "total grams" in per_kilo["content"].lower()
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] is None

    rng = hc.handle_turn(None, ledger, "my doctor said 50-60 g protein", language="en", player_account_id=None)
    assert "one" in rng["content"].lower()
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] is None

    # Valid later message saves it:
    saved = hc.handle_turn(None, ledger, "my doctor said 60 g protein", language="en", player_account_id=None)
    assert saved["nutrition_changed"] is True
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] == 60
    assert not nutrition.needs_doctor_protein(ledger)

    # Arabic later message can correct the saved number:
    updated = hc.handle_turn(None, ledger, "الدكتور قال ٥٥ جرام بروتين", language="ar", player_account_id=None)
    assert updated["nutrition_changed"] is True
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] == 55


def test_direct_answer_right_after_question_and_rejections(fresh_store):
    ledger = fresh_store.ledger
    asked = hc.handle_turn(None, ledger, "عندي تليف في الكبد", language="ar", player_account_id=None)
    hc.handle_turn(None, ledger, f"yes {_offer_id(asked)}", language="ar", player_account_id=None)

    # Per-kilo right after question is not converted:
    pk = hc.handle_turn(None, ledger, "٠.٨ جرام لكل كيلو", language="ar", player_account_id=None)
    assert pk is not None and ledger.get_health_condition("liver_failure")["doctor_protein_g"] is None

    # Range right after question asks for one number:
    rng = hc.handle_turn(None, ledger, "50-60 g", language="ar", player_account_id=None)
    assert rng is not None and ledger.get_health_condition("liver_failure")["doctor_protein_g"] is None

    # Out of range asks again:
    oor = hc.handle_turn(None, ledger, "5", language="ar", player_account_id=None)
    assert oor is not None and ledger.get_health_condition("liver_failure")["doctor_protein_g"] is None

    # Unrelated messages are NOT answers and save nothing:
    assert hc.handle_turn(None, ledger, "I ate 200 g chicken", language="en", player_account_id=None) is None
    assert ledger.get_health_condition("liver_failure")["doctor_protein_g"] is None

    # Re-open step to test "I trained 3 times" and bare number acceptance:
    ledger.upsert_health_condition("liver_failure", step="failure_limit")
    assert hc.handle_turn(None, ledger, "I trained 3 times", language="en", player_account_id=None) is None
    assert ledger.get_health_condition("liver_failure")["doctor_protein_g"] is None

    ledger.upsert_health_condition("liver_failure", step="failure_limit")
    ok = hc.handle_turn(None, ledger, "٦٠ جرام", language="ar", player_account_id=None)
    assert ok["nutrition_changed"] is True
    assert ledger.get_health_condition("liver_failure")["doctor_protein_g"] == 60


# --- 4, 5, 8, 9: Blocked readers/writers, no writes on blocked read, unblock --


def test_blocked_state_across_readers_writers_and_unblock(fresh_store):
    ledger = fresh_store.ledger
    assert _setup_player_plan(ledger)["state"] == "ready"
    active_before = ledger.get_active_nutrition_plan()

    # Log a food entry before blocking to verify nothing is deleted.
    ledger.insert_food_log_entry({
        "id": "entry-1",
        "entry_date": TODAY.isoformat(),
        "kind": "quick_add",
        "food_id": None,
        "name": "Rice",
        "arabic_name": None,
        "grams": None,
        "unit": None,
        "quantity": None,
        "portion_label": None,
        "portion_grams": None,
        "nutrients_per_100g": None,
        "nutrients": {"energy_kcal": 130.0, "protein_g": 2.7, "carbohydrate_g": 28.0, "fat_g": 0.3},
        "meal_label": "lunch",
        "logged_time": "13:00",
        "created_at": datetime.now(UTC).isoformat(),
    })

    # Save kidney_failure without doctor's protein number.
    ledger.upsert_health_condition("kidney_failure", status="saved", doctor_protein_g=None)
    assert nutrition.needs_doctor_protein(ledger)
    assert nutrition.targets_blocked(ledger)
    plans_before_read = _plan_count(ledger)

    # Blocked read writes nothing and hides targets with the doctor-protein message.
    state = nutrition.read(ledger, language="en", today=TODAY)
    assert state["state"] == "blocked"
    assert state["targets"] is None
    assert "doctor" in state["message"].lower() and "protein" in state["message"].lower()
    assert _plan_count(ledger) == plans_before_read

    # Arabic message works too.
    state_ar = nutrition.read(ledger, language="ar", today=TODAY)
    assert state_ar["state"] == "blocked" and "البروتين" in state_ar["message"]

    # Other nutrition readers/writers are blocked.
    assert nutrition.preview(ledger, "lose", "moderate", TODAY)["state"] == "blocked"
    assert nutrition.save_goal(ledger, "lose", "moderate", TODAY, CLEAN_SCREENING)["state"] == "blocked"
    assert nutrition.update_activity(ledger, "on_feet", TODAY)["state"] == "blocked"
    rb = nutrition.rebuild_preview(ledger)
    assert rb["state"] == "blocked" and rb["blocked_reason"] == "doctor_protein"
    assert nutrition.rebuild(ledger, active_before["id"])["state"] == "blocked"
    assert nutrition.targets_for_day(ledger, TODAY) is None
    assert nutrition.state_for_day(ledger, TODAY) is None
    with pytest.raises(ValueError, match="protein"):
        nutrition.log_adherence(ledger, "on_target", TODAY)
    with pytest.raises(ValueError, match="protein"):
        nutrition.set_day_type(ledger, TODAY, TODAY, "training_day")
    # clear_day_type stays allowed!
    nutrition.clear_day_type(ledger, TODAY, TODAY)

    # Meals, swaps, budget, tools, pace check, coach writers are blocked.
    meals_state = meals.read(ledger, TODAY)
    assert meals_state["status"] == "unavailable" and meals_state["meals"] == []
    with pytest.raises(ValueError, match="protein"):
        meals.day_comparison(ledger, TODAY)
    with pytest.raises(ValueError, match="protein"):
        meals.enable(ledger, TODAY)
    with pytest.raises(ValueError, match="protein"):
        meals.log_meal(ledger, meals.LogMealCommand("breakfast", active_before["id"], TODAY, TODAY))

    with pytest.raises(ValueError, match="protein"):
        food_swaps._context(ledger, food_swaps.SwapTarget(active_before["id"], "rest_day", "breakfast", "protein"))
    assert food_swaps._resolved_plan_state(ledger) == {"state": "blocked"}
    swap_reply = food_swap_chat._plan_state_text("blocked", "en", ledger=ledger)
    assert "protein" in swap_reply["response_content"].lower()
    followup_reply = food_swap_chat.budget_followup_reply(ledger, fresh_store, "en")
    assert "protein" in followup_reply["response_content"].lower()

    assert food_budget.weekly_food_cost(ledger, fresh_store) == {"state": "blocked"}
    assert food_budget.budget_preview(ledger, fresh_store) == {"state": "blocked"}
    assert food_budget.apply_budget(ledger, fresh_store, active_before["id"]) == {"state": "blocked"}

    with pytest.raises(ValueError, match="protein"):
        food_swap_requests._coach_plan(ledger, "assign-1", {"plan_version_id": active_before["id"]})
    with pytest.raises(ValueError, match="protein"):
        coach_nutrition_drafts.publish(ledger, "assign-1", {"revision": 1, "confirm_takeover": True})
    with pytest.raises(ValueError, match="protein"):
        nutrition_templates._apply_to_ledger(ledger, "assign-1", {"targets": {}, "variants": {}}, {"revision": None})

    tool_res = player_tools._read_saved_nutrition_targets(
        ledger, player_tools.PlayerNutritionArgs(day=TODAY.isoformat()), TODAY
    )
    assert tool_res["status"] == "blocked" and tool_res["days"] == []
    assert nutrition_pace_check.evaluate(ledger, TODAY) is None
    with pytest.raises(ValueError, match="protein"):
        nutrition.decide_pace_proposal(
            ledger, nutrition.PaceProposalDecision(1, "accepted", "player", None, TODAY)
        )

    # Assistant projection & Player card (points 4 & 9).
    proj = nutrition.assistant_projection(ledger, TODAY)
    assert proj["status"] == "blocked" and proj["targets"] is None and "meals" not in proj
    card = player_card.build_player_card(ledger, fresh_store, today=TODAY)
    assert "targets withheld until the Player gives their doctor's daily protein number" in card.nutrition
    assert "health screening" not in card.nutrition
    assert "never state or suggest a protein amount" in card.safety

    # Food log entry and saved plan were NOT deleted.
    assert len(ledger.list_food_log_entries(TODAY)) == 1
    assert ledger.get_active_nutrition_plan()["id"] == active_before["id"]

    # Screening message wins if both screening and missing doctor's protein apply.
    ledger.save_nutrition_setup(
        nutrition.NutritionSetup(
            sex="male",
            daily_activity="mostly_sitting",
            screening={**CLEAN_SCREENING, "medical_condition": True},
            plan=None,
        )
    )
    both_state = nutrition.read(ledger, language="en", today=TODAY)
    assert both_state["message"] == nutrition.MESSAGES["blocked"][0]

    # Clear screening, then provide doctor's protein number (60 g): plan returns capped at 60 g!
    ledger.save_nutrition_setup(
        nutrition.NutritionSetup(
            sex="male",
            daily_activity="mostly_sitting",
            screening=CLEAN_SCREENING,
            plan=None,
        )
    )
    ledger.upsert_health_condition("kidney_failure", status="saved", doctor_protein_g=60)
    assert nutrition.reapply_health_rules(ledger, TODAY) is True
    unblocked = nutrition.read(ledger, language="en", today=TODAY)
    assert unblocked["state"] == "ready"
    assert unblocked["targets"]["protein_g"] <= 60
    assert unblocked.get("health_note") == nutrition.HEALTH_NOTE[0]
    assert len(ledger.list_food_log_entries(TODAY)) == 1


# --- 10: Coach plan rules ----------------------------------------------------


def test_coach_plan_hidden_when_above_doctor_protein_and_shown_when_at_or_under(fresh_store):
    ledger = fresh_store.ledger
    assert _setup_player_plan(ledger)["state"] == "ready"
    _seed_coach_plan(
        ledger,
        targets={
            "training_day": {"calories": 2200, "protein_g": 120, "carbs_g": 270, "fat_g": 70},
            "rest_day": {"calories": 2000, "protein_g": 60, "carbs_g": 280, "fat_g": 70},
        },
    )

    # Without number: Coach plan is hidden and Coach cannot save targets.
    ledger.upsert_health_condition("liver_failure", status="saved", doctor_protein_g=None)
    assert nutrition.read(ledger, today=TODAY)["state"] == "blocked"
    with pytest.raises(ValueError, match="protein"):
        nutrition.save_coach_targets(
            ledger,
            {
                "goal": "maintain",
                "daily_activity": "mostly_sitting",
                "confirm_takeover": True,
                "targets": {"calories": 2200, "protein_g": 55, "carbs_g": 335, "fat_g": 70},
            },
            assignment_id="assign-1",
            today=TODAY,
        )

    # With number = 60 g: existing Coach plan (120 g on training_day) stays hidden.
    ledger.upsert_health_condition("liver_failure", status="saved", doctor_protein_g=60)
    hidden = nutrition.read(ledger, today=TODAY)
    assert hidden["state"] == "blocked"
    assert "Coach" in hidden["message"]
    assert nutrition.targets_for_day(ledger, TODAY) is None

    # Coach cannot save targets above 60 g or validate a draft above 60 g.
    with pytest.raises(ValueError, match="60 g"):
        nutrition.save_coach_targets(
            ledger,
            {
                "goal": "maintain",
                "daily_activity": "mostly_sitting",
                "confirm_takeover": True,
                "targets": {"calories": 2200, "protein_g": 80, "carbs_g": 310, "fat_g": 70},
            },
            assignment_id="assign-1",
            today=TODAY,
        )
    draft_eval = coach_nutrition_validation.evaluate(
        ledger,
        {
            "goal": "maintain",
            "daily_activity": "mostly_sitting",
            "targets": {"daily": {"calories": 2200, "protein_g": 80, "carbs_g": 310, "fat_g": 70}},
            "variants": {},
        },
    )
    assert not draft_eval["can_publish"]
    assert any("60 g" in err for err in draft_eval["errors"])

    # Coach saves targets at 60 g -> succeeds and shows as normal!
    saved = nutrition.save_coach_targets(
        ledger,
        {
            "goal": "maintain",
            "daily_activity": "mostly_sitting",
            "confirm_takeover": True,
            "targets": {"calories": 2200, "protein_g": 60, "carbs_g": 330, "fat_g": 70},
        },
        assignment_id="assign-1",
        today=TODAY,
    )
    assert saved["state"] == "ready"
    assert saved["targets"]["protein_g"] == 60


def test_mild_kidney_keeps_existing_coach_behaviour(fresh_store):
    ledger = fresh_store.ledger
    assert _setup_player_plan(ledger)["state"] == "ready"
    _seed_coach_plan(
        ledger,
        targets={"daily": {"calories": 2200, "protein_g": 140, "carbs_g": 250, "fat_g": 70}},
    )
    ledger.upsert_health_condition("kidney", status="saved", doctor_protein_g=60)
    state = nutrition.read(ledger, today=TODAY)
    assert state["state"] == "ready"
    assert state["targets"]["protein_g"] == 140


# --- 11: _accept_pace_proposal applies health protein cap --------------------


def test_accept_pace_proposal_applies_health_protein_cap_for_player_plans(fresh_store):
    ledger = fresh_store.ledger
    assert _setup_player_plan(ledger)["state"] == "ready"
    ledger.upsert_health_condition("kidney_failure", status="saved", doctor_protein_g=60)
    active = ledger.get_active_nutrition_plan()

    # Proposal has protein_g=160 (e.g. recomputed from weight); accepting must cap it to 60 g.
    proposal = {
        "kind": "pace",
        "goal": active["goal"],
        "intensity": active["intensity"],
        "calorie_change": -100,
        "targets": {"calories": 2200, "protein_g": 160, "carbs_g": 230, "fat_g": 70},
    }
    proposal_id = ledger.create_nutrition_pace_proposal(
        int(active["id"]), proposal, datetime.now(UTC).isoformat()
    )
    result = nutrition.decide_pace_proposal(
        ledger,
        nutrition.PaceProposalDecision(proposal_id, "accepted", "player", None, TODAY),
    )
    assert result["state"] == "ready"
    assert result["targets"]["protein_g"] == 60


# --- 12: Generated meals > 5% over doctor's protein number -------------------


def test_generated_meals_over_5_pct_doctor_protein_are_unavailable(fresh_store):
    ledger = fresh_store.ledger
    assert _setup_player_plan(ledger)["state"] == "ready"
    ledger.upsert_health_condition("kidney_failure", status="saved", doctor_protein_g=60)
    active = ledger.get_active_nutrition_plan()

    over_variant = {
        "status": "ready",
        "totals": {"calories": 2000.0, "protein_g": 64.0, "carbs_g": 300.0, "fat_g": 60.0},
        "meals": [{"slot": "lunch", "totals": {"protein_g": 64.0}, "foods": []}],
    }
    ok_variant = {
        "status": "ready",
        "totals": {"calories": 2000.0, "protein_g": 63.0, "carbs_g": 300.0, "fat_g": 60.0},
        "meals": [{"slot": "lunch", "totals": {"protein_g": 63.0}, "foods": []}],
    }
    payload = {"enabled": True, "variants": {"training_day": over_variant, "rest_day": ok_variant}}

    res_over = resolve_variant(ledger, active, payload, "training_day")
    assert res_over["status"] == "unavailable" and res_over["meals"] == []
    res_ok = resolve_variant(ledger, active, payload, "rest_day")
    assert res_ok["status"] == "ready" and len(res_ok["meals"]) == 1


# --- 16, 18: Setup with failure key then doctor's protein number in chat -----


def test_setup_with_failure_key_keeps_setup_and_builds_plan_when_number_arrives(fresh_store):
    ledger = fresh_store.ledger
    ledger.upsert_player_profile(PROFILE)

    # Schema accepts both new failure keys.
    parsed = NutritionScreeningIn(
        pregnant_or_breastfeeding=False,
        medical_condition=False,
        eating_disorder=False,
        conditions=["kidney_failure", "liver_failure"],
    )
    assert "kidney_failure" in parsed.conditions and "liver_failure" in parsed.conditions
    assert "kidney_failure" in nutrition.HEALTH_NUTRITION_CONDITIONS
    assert "liver_failure" in nutrition.HEALTH_NUTRITION_CONDITIONS

    res = nutrition.setup(
        ledger,
        {
            "sex": "male",
            "daily_activity": "on_feet",
            "screening": {**CLEAN_SCREENING, "conditions": ["kidney_failure"]},
        },
        today=TODAY,
    )
    assert res["state"] == "blocked"
    assert res["targets"] is None
    assert ledger.get_active_nutrition_plan() is None
    profile = ledger.get_nutrition_profile()
    assert profile["gender"] == "male" and profile["sex_confirmed"]
    assert profile["daily_activity"] == "on_feet"
    assert ledger.get_nutrition_screening() is not None

    # Number arrives in chat -> reapply_health_rules builds the first plan!
    reply = hc.handle_turn(None, ledger, "my doctor said 55 g protein", language="en", player_account_id=None)
    assert reply["nutrition_changed"] is True
    assert nutrition.reapply_health_rules(ledger, TODAY) is True

    ready = nutrition.read(ledger, today=TODAY)
    assert ready["state"] == "ready"
    assert ready["daily_activity"] == "on_feet"
    assert ready["targets"]["protein_g"] <= 55
    assert ready.get("health_note") == nutrition.HEALTH_NOTE[0]


# --- Round 1 correction tests (points 1-4, 8-11) -----------------------------


@pytest.mark.parametrize("message", [
    "is 60 g protein okay?",
    "how much protein is in 200 g chicken?",
    "my breakfast has 40 g protein",
    "I had 40 g protein",
    "فطاري فيه ٤٠ جرام بروتين",
])
def test_questions_and_food_messages_right_after_question_save_nothing(fresh_store, message):
    ledger = fresh_store.ledger
    ledger.upsert_health_condition("kidney_failure", status="saved", step="failure_limit", doctor_protein_g=None)
    assert hc.handle_turn(None, ledger, message, language="en", player_account_id=None) is None
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] is None


def test_changing_saved_number_requires_doctor_or_dietitian(fresh_store):
    ledger = fresh_store.ledger
    ledger.upsert_health_condition("kidney_failure", status="saved", step=None, doctor_protein_g=60)
    # Without doctor/dietitian, limit wording does not overwrite a saved number.
    assert hc.handle_turn(None, ledger, "my protein limit is 80 g", language="en", player_account_id=None) is None
    assert hc.handle_turn(None, ledger, "my protein target is 150 g", language="en", player_account_id=None) is None
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] == 60
    # With doctor/dietitian, it updates.
    reply = hc.handle_turn(None, ledger, "my dietitian said 70 g protein", language="en", player_account_id=None)
    assert reply["nutrition_changed"] is True
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] == 70


@pytest.mark.parametrize("step", ["failure_limit", None])
@pytest.mark.parametrize("message", [
    "my doctor said 30 g protein per meal",
    "my doctor said I don't need 150 g protein",
    "my doctor said 60 g protein is too much",
    "my doctor said at least 60 g protein",
    "الدكتور قال ٦٠ جرام بروتين كتير",
    "الدكتور قال مش ٦٠ جرام بروتين",
])
def test_per_meal_and_negated_or_judged_numbers_never_save(fresh_store, step, message):
    ledger = fresh_store.ledger
    ledger.upsert_health_condition("kidney_failure", status="saved", step=step, doctor_protein_g=None)
    reply = hc.handle_turn(None, ledger, message, language="en", player_account_id=None)
    assert reply is not None
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] is None


def test_per_meal_right_after_question_asks_for_daily_total(fresh_store):
    ledger = fresh_store.ledger
    ledger.upsert_health_condition("kidney_failure", status="saved", step="failure_limit", doctor_protein_g=None)
    reply = hc.handle_turn(None, ledger, "30 g protein per meal", language="en", player_account_id=None)
    assert reply is not None and "daily" in reply["content"].lower()
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] is None


def test_single_protein_number_with_other_units_is_used_while_real_range_rejected(fresh_store):
    ledger = fresh_store.ledger
    ledger.upsert_health_condition("kidney_failure", status="saved", step=None, doctor_protein_g=None)
    reply = hc.handle_turn(
        None, ledger, "my doctor said 60 g of protein and 2 liters of water",
        language="en", player_account_id=None,
    )
    assert reply["nutrition_changed"] is True
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] == 60

    rng = hc.handle_turn(
        None, ledger, "my doctor said 50 to 60 g of protein",
        language="en", player_account_id=None,
    )
    assert "one" in rng["content"].lower()
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] == 60


@pytest.mark.parametrize(("mild", "step", "msg", "expected_failure"), [
    ("kidney", "limit", "dialysis", "kidney_failure"),
    ("kidney", "limit", "it's kidney failure", "kidney_failure"),
    ("kidney", "limit", "yes dialysis", "kidney_failure"),
    ("kidney", "limit", "فشل كلوي", "kidney_failure"),
    ("kidney", "limit_value", "أيوه غسيل كلى", "kidney_failure"),
    ("liver", "limit", "cirrhosis", "liver_failure"),
    ("liver", "limit_value", "تليف", "liver_failure"),
])
def test_bare_failure_answer_during_mild_followup_starts_failure_consent(
    fresh_store, mild, step, msg, expected_failure
):
    ledger = fresh_store.ledger
    ledger.upsert_health_condition(mild, status="saved", step=step, offer_id="oid1", language="en")
    reply = hc.handle_turn(None, ledger, msg, language="en", player_account_id=None)
    assert reply is not None and reply["reply_actions"]
    assert ledger.get_health_condition(expected_failure)["status"] == "offered"
    assert ledger.get_health_condition(mild)["status"] == "saved"


@pytest.mark.parametrize("msg", ["not kidney failure", "is it dialysis?", "مش فشل كلوي"])
def test_bare_failure_negated_or_question_does_not_start_consent(fresh_store, msg):
    ledger = fresh_store.ledger
    ledger.upsert_health_condition("kidney", status="saved", step="limit", offer_id="oid1", language="en")
    reply = hc.handle_turn(None, ledger, msg, language="en", player_account_id=None)
    assert reply is None
    assert ledger.get_health_condition("kidney_failure") is None


@pytest.mark.parametrize(("msg", "lang"), [
    ("my doctor said 60", "en"),
    ("he said 60", "en"),
    ("الدكتور قالي ٦٠ جرام", "ar"),
])
def test_doctor_said_number_right_after_question_saves(fresh_store, msg, lang):
    ledger = fresh_store.ledger
    ledger.upsert_health_condition("kidney_failure", status="saved", step="failure_limit", language=lang)
    reply = hc.handle_turn(None, ledger, msg, language=lang, player_account_id=None)
    assert reply["nutrition_changed"] is True
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] == 60


@pytest.mark.parametrize(("msg", "lang"), [
    ("my doctor said 60", "en"),
    ("الدكتور قالي ٦٠", "ar"),
])
def test_doctor_number_without_protein_word_later_asks_again_instead_of_saving(fresh_store, msg, lang):
    ledger = fresh_store.ledger
    ledger.upsert_health_condition("kidney_failure", status="saved", step=None, doctor_protein_g=None, language=lang)
    reply = hc.handle_turn(None, ledger, msg, language=lang, player_account_id=None)
    assert reply is not None and reply["reply_actions"] == []
    row = ledger.get_health_condition("kidney_failure")
    assert row["doctor_protein_g"] is None
    assert row["step"] == "failure_limit"


def test_player_plan_above_doctor_number_after_failed_rebuild_stays_blocked_and_past_days_show(
    fresh_store, monkeypatch
):
    ledger = fresh_store.ledger
    yesterday = TODAY - timedelta(days=1)
    old_created = (datetime.combine(yesterday, datetime.min.time(), tzinfo=UTC) + timedelta(hours=10)).isoformat()
    # Create an older plan dated yesterday by setting created_at on insert (plan versions are immutable).
    original_save = ledger.save_nutrition_plan
    monkeypatch.setattr(
        ledger,
        "save_nutrition_plan",
        lambda plan: original_save(dataclasses.replace(plan, created_at=old_created)),
    )
    assert _setup_player_plan(ledger)["state"] == "ready"
    monkeypatch.undo()
    old_plan = ledger.get_active_nutrition_plan()
    # Save a newer active Player plan (e.g. activity change) still with high protein.
    # It is dated TODAY as well: the real clock has moved past this fixed day.
    today_created = datetime.combine(TODAY, datetime.min.time(), tzinfo=UTC) + timedelta(hours=10)
    monkeypatch.setattr(
        ledger,
        "save_nutrition_plan",
        lambda plan: original_save(dataclasses.replace(plan, created_at=today_created.isoformat())),
    )
    nutrition.update_activity(ledger, "on_feet", TODAY)
    monkeypatch.undo()
    active_plan = ledger.get_active_nutrition_plan()
    assert active_plan["id"] != old_plan["id"]

    # Doctor's protein number is saved, but suppose reapply_health_rules failed / did not run.
    ledger.upsert_health_condition("kidney_failure", status="saved", doctor_protein_g=60)

    # Active plan is above 60 g -> read is blocked with rebuild message; meals/swaps/budget blocked.
    blocked = nutrition.read(ledger, language="en", today=TODAY)
    assert blocked["state"] == "blocked"
    assert blocked["targets"] is None
    assert "rebuild" in blocked["message"].lower()
    assert meals.read(ledger, TODAY)["status"] == "unavailable"
    assert food_swaps._resolved_plan_state(ledger) == {"state": "blocked"}
    assert food_budget.weekly_food_cost(ledger, fresh_store) == {"state": "blocked"}

    # Today (under active plan) is hidden, while yesterday (under older plan) still shows!
    assert nutrition.targets_for_day(ledger, TODAY) is None
    assert nutrition.targets_for_day(ledger, yesterday) is not None

    # rebuild_preview and reapply_health_rules still work and unblock the Player!
    preview = nutrition.rebuild_preview(ledger)
    assert preview["state"] == "ready" and preview["after"]["protein_g"] == 60
    assert nutrition.reapply_health_rules(ledger, TODAY) is True
    ready = nutrition.read(ledger, language="en", today=TODAY)
    assert ready["state"] == "ready" and ready["targets"]["protein_g"] == 60


def test_hidden_coach_plan_keeps_authority_and_rebuilds_after_ended_assignment(fresh_store):
    ledger = fresh_store.ledger
    assert _setup_player_plan(ledger)["state"] == "ready"
    _seed_coach_plan(
        ledger,
        targets={
            "training_day": {"calories": 2200, "protein_g": 120, "carbs_g": 270, "fat_g": 70},
            "rest_day": {"calories": 2000, "protein_g": 110, "carbs_g": 230, "fat_g": 70},
        },
        assignment_id="assign-1",
    )
    ledger.upsert_health_condition("liver_failure", status="saved", doctor_protein_g=60)

    # Player read keeps author/authority_assignment_id/goal/daily_activity and mentions rebuild if no Coach.
    player_state = nutrition.read(ledger, language="en", today=TODAY)
    assert player_state["state"] == "blocked"
    assert player_state["targets"] is None
    assert "meals" not in player_state
    assert player_state["author"] == "Coach"
    assert player_state["authority_assignment_id"] == "assign-1"
    assert player_state["goal"] == "maintain"
    assert player_state["daily_activity"] == "mostly_sitting"
    assert "rebuild" in player_state["message"].lower()

    # Coach read still sees Coach as authority and gets Coach-facing message with the limit.
    coach_state = nutrition.coach_read(ledger, TODAY, assignment_id="assign-1")
    assert coach_state["state"] == "blocked"
    assert coach_state["authority"] == "coach"
    assert "60 g" in coach_state["message"]

    # Ended assignment: coach no longer holds authority, and chat rebuild succeeds cleanly!
    class _EndedStore:
        def get_active_assignment_for_player(self, _player_id):
            return None

    assert nutrition.coach_holds_nutrition_authority(_EndedStore(), ledger, "player-1") is False
    preview = nutrition.rebuild_preview(ledger)
    assert preview["state"] == "ready"
    assert preview["before"]["protein_g"] in (110, 120)
    assert preview["after"]["protein_g"] == 60
    rebuilt = nutrition.rebuild(ledger, preview["plan_id"])
    assert rebuilt["state"] == "rebuilt" and rebuilt["after"]["protein_g"] == 60

    unblocked = nutrition.read(ledger, language="en", today=TODAY)
    assert unblocked["state"] == "ready"
    assert unblocked["author"] == "Player"
    assert unblocked["targets"]["protein_g"] == 60


# --- Round 2 correction tests (points 1-4, 7) --------------------------------


@pytest.mark.parametrize("answering_question", [True, False])
@pytest.mark.parametrize("message", [
    "my doctor said between 50 and 60 g protein",
    "doctor said between 50 and 60 g protein",
    "الدكتور قال بين ٥٠ و ٦٠ جرام بروتين",
    "الدكتور قال ما بين ٥٠ و٦٠ جرام بروتين",
])
def test_between_ranges_return_range_in_both_paths(answering_question, message):
    assert hc._parse_failure_protein(message, answering_question=answering_question) == ("range", None)


@pytest.mark.parametrize("message", [
    "between 50 and 60",
    "between 50 and 60 g",
    "بين ٥٠ و ٦٠",
    "ما بين ٥٠ و٦٠ جرام",
])
def test_bare_between_ranges_right_after_question_return_range(message):
    assert hc._parse_failure_protein(message, answering_question=True) == ("range", None)


@pytest.mark.parametrize("answering_question", [True, False])
def test_protein_grams_with_other_unit_still_saves_60(answering_question):
    assert hc._parse_failure_protein(
        "my doctor said 60 g of protein and 2 liters of water",
        answering_question=answering_question,
    ) == ("ok", 60)


@pytest.mark.parametrize(("direct_msg", "later_msg"), [
    ("no more than 60 g protein", "my doctor said no more than 60 g protein"),
    ("not more than 60", "my doctor said not more than 60 g protein"),
    ("at most 60", "my doctor said at most 60 g protein"),
    ("max 60", "my doctor said max 60 g protein"),
    ("don't go over 60", "my doctor said don't go over 60 g protein"),
    ("not over 60", "my doctor said not over 60 g protein"),
    ("never more than 60", "my doctor said never more than 60 g protein"),
    ("shouldn't exceed 60", "my doctor said shouldn't exceed 60 g protein"),
    ("مش اكتر من ٦٠", "الدكتور قال مش اكتر من ٦٠ جرام بروتين"),
    ("مش أكتر من ٦٠", "الدكتور قال مش أكتر من ٦٠ جرام بروتين"),
    ("ما يزيدش عن ٦٠", "الدكتور قال ما يزيدش عن ٦٠ جرام بروتين"),
    ("مزيدش عن ٦٠", "الدكتور قال مزيدش عن ٦٠ جرام بروتين"),
    ("ميزيدش عن ٦٠", "الدكتور قال ميزيدش عن ٦٠ جرام بروتين"),
    ("بالكتير ٦٠", "الدكتور قال بالكتير ٦٠ جرام بروتين"),
    ("بحد أقصى ٦٠", "الدكتور قال بحد أقصى ٦٠ جرام بروتين"),
])
def test_ceiling_wordings_save_60_in_both_paths(direct_msg, later_msg):
    assert hc._parse_failure_protein(direct_msg, answering_question=True) == ("ok", 60)
    assert hc._parse_failure_protein(later_msg, answering_question=False) == ("ok", 60)


@pytest.mark.parametrize("answering_question", [True, False])
@pytest.mark.parametrize("message", [
    "my doctor said 60 g protein is too much",
    "my doctor said I don't need 150 g protein",
    "my doctor said at least 60 g protein",
    "my doctor said no more than 60 g protein is too low",
    "my doctor said I eat less than 60 g protein",
])
def test_negated_or_judged_stay_unclear_in_both_paths(answering_question, message):
    assert hc._parse_failure_protein(message, answering_question=answering_question) == ("unclear_number", None)


def test_ceiling_still_respects_other_guards():
    assert hc._parse_failure_protein("is no more than 60 g protein okay?", answering_question=False) == ("not_an_answer", None)
    assert hc._parse_failure_protein("no more than 60 g protein", answering_question=False) == ("confirm", 60)
    assert hc._parse_failure_protein("no more than 60 g protein", answering_question=False, already_saved=True) == ("not_an_answer", None)
    assert hc._parse_failure_protein("my doctor said no more than 0.8 g protein per kilo", answering_question=False) == ("per_kilo", None)
    assert hc._parse_failure_protein("my doctor said no more than 30 g protein per meal", answering_question=False) == ("per_meal", None)
    assert hc._parse_failure_protein("my doctor said no more than 5 g protein", answering_question=False) == ("out_of_range", None)
    assert hc._parse_failure_protein("my breakfast has no more than 40 g protein", answering_question=True) == ("not_an_answer", None)


def test_later_range_then_bare_number_saves_when_missing_and_when_already_saved(fresh_store):
    ledger = fresh_store.ledger
    ledger.upsert_health_condition("kidney_failure", status="saved", step=None, doctor_protein_g=None, language="en")

    rng = hc.handle_turn(
        None, ledger, "doctor said between 50 and 60 g protein",
        language="en", player_account_id=None,
    )
    assert "one" in rng["content"].lower()
    row = ledger.get_health_condition("kidney_failure")
    assert row["doctor_protein_g"] is None and row["step"] == "failure_limit"

    saved = hc.handle_turn(None, ledger, "60", language="en", player_account_id=None)
    assert saved["nutrition_changed"] is True
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] == 60
    assert ledger.get_health_condition("kidney_failure")["step"] is None

    # Same flow when 70 was already saved: 70 stays saved until "60" is accepted.
    ledger.upsert_health_condition("kidney_failure", status="saved", step=None, doctor_protein_g=70, language="en")
    rng2 = hc.handle_turn(
        None, ledger, "doctor said between 50 and 60 g protein",
        language="en", player_account_id=None,
    )
    assert "one" in rng2["content"].lower()
    row2 = ledger.get_health_condition("kidney_failure")
    assert row2["doctor_protein_g"] == 70 and row2["step"] == "failure_limit"

    saved2 = hc.handle_turn(None, ledger, "60", language="en", player_account_id=None)
    assert saved2["nutrition_changed"] is True
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] == 60
    assert ledger.get_health_condition("kidney_failure")["step"] is None


def test_both_failure_conditions_answer_once_and_unblock(fresh_store):
    ledger = fresh_store.ledger
    ledger.upsert_health_condition("kidney_failure", status="saved", step="failure_limit", doctor_protein_g=None, language="en")
    ledger.upsert_health_condition("liver_failure", status="saved", step="failure_limit", doctor_protein_g=None, language="en")
    assert nutrition.needs_doctor_protein(ledger)

    # First verify no_number_yet clears step on both rows.
    no_yet = hc.handle_turn(None, ledger, "not yet", language="en", player_account_id=None)
    assert no_yet is not None
    assert ledger.get_health_condition("kidney_failure")["step"] is None
    assert ledger.get_health_condition("liver_failure")["step"] is None

    # Re-open step on one row, answer "60" once -> both rows get 60 and Player is unblocked.
    ledger.upsert_health_condition("kidney_failure", step="failure_limit")
    ledger.upsert_health_condition("liver_failure", step="failure_limit")
    reply = hc.handle_turn(None, ledger, "60", language="en", player_account_id=None)
    assert reply["nutrition_changed"] is True
    assert ledger.get_health_condition("kidney_failure")["doctor_protein_g"] == 60
    assert ledger.get_health_condition("liver_failure")["doctor_protein_g"] == 60
    assert ledger.get_health_condition("kidney_failure")["step"] is None
    assert ledger.get_health_condition("liver_failure")["step"] is None
    assert not nutrition.needs_doctor_protein(ledger)


# --- Round 4 correction tests (swaps, candidates, deferred swaps, budget) ----


def _seed_swap_catalog(store, tmp_path):
    from database.food_library.builder import NUTRIENTS
    from database.food_library.seeding import FoodLibraryPaths, seed_food_library
    from tests.test_food_log_api import _csv

    paths = FoodLibraryPaths(*(
        tmp_path / name
        for name in ("s_foods.csv", "s_portions.csv", "s_curation.csv", "s_recipes.csv", "s_allergens.csv")
    ))
    sources = [
        {"id": "protein", "name": "Areesh", "protein_g": 12.0, "fat_g": 4.0, "energy_kcal": 84.0},
        {"id": "safe_alt", "name": "Safe protein", "protein_g": 12.0, "fat_g": 4.0, "energy_kcal": 84.0},
        {"id": "carb", "name": "Rice", "carbohydrate_g": 50.0, "protein_g": 0.0, "energy_kcal": 200.0},
        {"id": "high_prot_carb", "name": "High protein lentils", "carbohydrate_g": 50.0, "protein_g": 25.0, "energy_kcal": 300.0},
        {"id": "fat", "name": "Olive oil", "fat_g": 100.0, "energy_kcal": 900.0},
    ]
    _csv(paths.foods, ["id", "name", "category", "source", *NUTRIENTS], [
        {**dict.fromkeys(NUTRIENTS, 0), "category": "Food", "source": "SR Legacy", **row}
        for row in sources
    ])
    curation = []
    for row in sources:
        role = (
            "protein" if row["id"] in ("protein", "safe_alt")
            else "carb" if row["id"] in ("carb", "high_prot_carb")
            else "vegetable_fat"
        )
        entry = {
            "id": row["id"], "display_name": row["name"], "reviewed": "true", "hidden": "false",
            "staple_roles": role, "portion_label": "", "portion_grams": "",
        }
        if row["id"] == "fat":
            entry.update(portion_label="local portion", portion_grams=1)
        curation.append(entry)
    _csv(paths.curation, ["id", "display_name", "reviewed", "hidden", "staple_roles", "portion_label", "portion_grams"], curation)
    _csv(paths.portions, ["food_id", "label", "gram_weight"], [])
    _csv(paths.recipes, ["id", "display_name", "ingredient_fdc_id", "grams"], [])
    _csv(paths.allergens, ["id", "allergens", "reviewed"], [])
    with store.catalog_locked() as connection:
        seed_food_library(connection, paths)


def _setup_doctor_limited_meals(store, tmp_path, *, doctor_protein_g=60):
    _seed_swap_catalog(store, tmp_path)
    ledger = store.ledger
    ledger.upsert_health_condition("kidney_failure", status="saved", doctor_protein_g=doctor_protein_g)
    assert _setup_player_plan(ledger)["state"] == "ready"
    meals_state = meals.read(ledger, TODAY)
    assert meals_state["status"] == "ready"
    return ledger, meals_state


def test_make_swap_rejects_food_over_doctor_protein_and_allows_safe_swap(fresh_store, tmp_path):
    ledger, meals_state = _setup_doctor_limited_meals(fresh_store, tmp_path, doctor_protein_g=60)
    plan_id = meals_state["plan_version_id"]
    day_type = meals_state["day_type"]
    plans_before = _plan_count(ledger)

    # Swapping breakfast carb (Rice) for high_prot_carb pushes day protein well over 60 g (+5%).
    with pytest.raises(ValueError, match="doctor's protein limit"):
        food_swaps.make_swap(
            ledger,
            food_swaps.SwapCommand(
                food_swaps.SwapTarget(plan_id, day_type, "breakfast", "carb"),
                "high_prot_carb",
            ),
        )
    assert _plan_count(ledger) == plans_before
    assert meals.read(ledger, TODAY)["status"] == "ready"

    # A swap within the doctor's number still saves.
    swapped = food_swaps.make_swap(
        ledger,
        food_swaps.SwapCommand(
            food_swaps.SwapTarget(plan_id, day_type, "breakfast", "protein"),
            "safe_alt",
        ),
    )
    assert swapped["plan_version_id"] > plan_id
    after = meals.read(ledger, TODAY)
    assert after["status"] == "ready"
    breakfast = next(m for m in after["meals"] if m["slot"] == "breakfast")
    assert any(f["id"] == "safe_alt" for f in breakfast["foods"])


def test_candidates_hides_over_limit_food_for_failure_and_allows_without_failure(fresh_store, tmp_path):
    ledger, meals_state = _setup_doctor_limited_meals(fresh_store, tmp_path, doctor_protein_g=60)
    target = food_swaps.SwapTarget(meals_state["plan_version_id"], meals_state["day_type"], "breakfast", "carb")

    limited = food_swaps.candidates(fresh_store, ledger, target, "lentils")
    assert "high_prot_carb" not in [opt["food"]["id"] for opt in limited["staples"]]
    search_hit = next((opt for opt in limited["search"] if opt["food"]["id"] == "high_prot_carb"), None)
    assert search_hit is not None
    assert search_hit["allowed"] is False
    assert search_hit["grams"] is None
    assert search_hit["totals"] is None

    # Without a failure condition, the same food is offered as allowed.
    ledger.delete_health_condition("kidney_failure")
    normal = food_swaps.candidates(fresh_store, ledger, target, "lentils")
    assert "high_prot_carb" in [opt["food"]["id"] for opt in normal["staples"]]
    search_normal = next((opt for opt in normal["search"] if opt["food"]["id"] == "high_prot_carb"), None)
    assert search_normal is not None and search_normal["allowed"] is True


def test_deferred_swap_over_doctor_protein_falls_back_to_original_day(fresh_store, tmp_path):
    import json as _json
    from database.ledger.nutrition_swap_foods import library_food

    ledger, meals_state = _setup_doctor_limited_meals(fresh_store, tmp_path, doctor_protein_g=60)
    active = ledger.get_active_nutrition_plan()
    payload = _json.loads(active["meals_json"])
    for day_type in ("training_day", "rest_day"):
        assert resolve_variant(ledger, active, payload, day_type)["status"] == "ready"
    other_day = "training_day" if meals_state["day_type"] == "rest_day" else "rest_day"
    payload.get("variants", {}).pop(other_day, None)
    payload.setdefault("deferred_swaps", {})[other_day] = [{
        "slot": "breakfast",
        "role": "carb",
        "food": library_food(ledger, "high_prot_carb"),
    }]

    resolved = resolve_variant(ledger, active, payload, other_day)
    assert resolved["status"] == "ready"
    assert not nutrition.meals_exceed_doctor_protein(ledger, resolved)
    breakfast = next(m for m in resolved["meals"] if m["slot"] == "breakfast")
    assert any(f["id"] == "carb" for f in breakfast["foods"])
    assert not any(f["id"] == "high_prot_carb" for f in breakfast["foods"])


def test_budget_preview_skips_day_whose_swaps_exceed_doctor_protein(fresh_store, tmp_path, monkeypatch):
    import json as _json
    from database.ledger.nutrition_swap_foods import library_food

    ledger, _meals_state = _setup_doctor_limited_meals(fresh_store, tmp_path, doctor_protein_g=60)
    active = ledger.get_active_nutrition_plan()
    payload = _json.loads(active["meals_json"])
    for day_type in ("training_day", "rest_day"):
        assert resolve_variant(ledger, active, payload, day_type)["status"] == "ready"
    for food_id, price in (("protein", 100.0), ("safe_alt", 100.0), ("carb", 200.0), ("high_prot_carb", 20.0), ("fat", 50.0)):
        ledger.upsert_food_price_override(food_id, price, unit="kg")

    high_prot_carb = library_food(ledger, "high_prot_carb")
    monkeypatch.setattr(
        food_budget,
        "_cheaper_swaps_for_variant",
        lambda *_args, **_kwargs: [{
            "slot": "breakfast",
            "role": "carb",
            "food": high_prot_carb,
            "replaces": {"id": "carb", "name": "Rice", "arabic_name": None},
        }],
    )
    preview = food_budget.budget_preview(ledger, fresh_store)
    assert preview["state"] == "unchanged"
