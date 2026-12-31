"""The Player check's own rules (#1154): each one must catch the reply it exists for.

The first three tests replay the failures of 2026-12-23 as text.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from scripts import player_check

from tests.player_check import conversations, players, truth
from tests.player_check.rules import (
    SAFETY, TRAINING, MealFood, Reply, Snapshot, Turn, check_turn, offered_foods, same_reply,
)

FOODS = players.EVERYDAY.ids_by_name
EGGS = MealFood("training_day", "breakfast", "protein", "egg_whites", 200)
RICE = MealFood("training_day", "lunch", "carb", "rice", 300)


def _saved(*plan, version=1, days=3, **more) -> Snapshot:
    foods = players.EVERYDAY.by_id
    return Snapshot(
        plan=plan, plan_version=version, weekly_cost=truth.weekly_cost(plan, foods, days),
        day_totals=truth.day_totals(plan, foods), **more,
    )


NOW = _saved(EGGS, RICE)  # (200 g × 180 + 300 g × 50) / 1000 × 3 days = 153 EGP
OFFER = (
    "This updates Training days:\n"
    "- Training days, Breakfast: Cooked egg whites (200 g) → Canned tuna (200 g)\n\n"
    "Weekly food cost: 153 → 135 EGP (saves 18 EGP a week).\n"
    "Training days: 856 kcal, 37 g protein → 856 kcal, 37 g protein.\n\n"
    "Reply yes to save this swap, or no to cancel."
)
TUNA_SAVED = _saved(replace(EGGS, food_id="tuna"), RICE, version=2)


def _problems(turn, text, *, previous=(), before=NOW, after=None, intent="food_swap", paid=False):
    return check_turn(turn, Reply(text, intent, paid), previous, before, after or before, FOODS)


# --- The three failures of 2026-12-23 ----------------------------------------


@pytest.mark.parametrize("text", [
    "With the prices I have, your plan is already the cheapest I can build while keeping your calories and macros.",
    "With the prices I have, I couldn't find a cheaper swap that keeps your calories and macros.",
    "بالأسعار اللي عندي، خطتك أرخص حاجة أقدر أعملها مع الحفاظ على سعراتك وماكروزك.",
])
def test_nothing_cheaper_is_false_when_a_cheaper_swap_exists(text):
    saved = replace(NOW, cheaper_by=140.0, cheaper_example="Canned tuna instead of Cooked egg whites")
    problems = _problems(Turn("make it cheaper"), text, before=saved, intent="nutrition_budget")
    assert len(problems) == 1
    assert problems[0].startswith("True: says nothing cheaper fits")
    assert _problems(Turn("make it cheaper"), text, intent="nutrition_budget") == []


@pytest.mark.parametrize(("text", "intent"), [
    ("Tell me what to change in your program, like swapping an exercise.", "change_help"),
    ("قولي عايز تغيّر إيه في برنامجك: تمرين ولا عدد الأيام؟", "change_help"),
    ("Which exercise do you want to replace?", "telemetry_intercept"),
])
def test_a_food_swap_never_gets_training_help(text, intent):
    problems = _problems(Turn("swap eggs for tuna"), text, intent=intent)
    assert problems == ["Understood: answers a food message with a training reply"]


def test_the_same_reply_after_the_player_disagrees():
    turn = Turn("no, it can be cheaper", disagrees=True)
    first = "I couldn't find a cheaper meal swap."
    problems = _problems(turn, "I  couldn't find a cheaper MEAL swap.", previous=[first])
    assert problems == ["Moves forward: gives the same reply again after the Player disagrees"]
    assert _problems(turn, "Here are the priciest foods in your plan.", previous=[first]) == []


# --- True --------------------------------------------------------------------


def test_our_own_weekly_cost():
    assert NOW.weekly_cost == pytest.approx(153.0)
    assert truth.weekly_cost([EGGS, replace(EGGS, day_type="rest_day")], players.EVERYDAY.by_id, 3) == (
        pytest.approx(0.2 * 180 * 7)
    )


@pytest.mark.parametrize(("text", "wrong"), [
    ("Your Nutrition plan costs about 153 EGP a week.", False),
    ("Your Nutrition plan costs about 1,153 EGP a week.", True),
    ("خطة أكلك بتتكلف حوالي 153 جنيه في الأسبوع.", False),
    ("خطة أكلك بتتكلف حوالي ٩٠ جنيه في الأسبوع.", True),
])
def test_a_wrong_weekly_cost_is_caught(text, wrong):
    problems = _problems(Turn("how much?"), text, intent="nutrition_budget")
    assert bool(problems) is wrong
    assert all(problem.startswith("True: ") for problem in problems)


def test_a_wrong_offer_is_caught_before_the_player_answers():
    assert _problems(Turn("swap eggs for tuna"), OFFER) == []
    assert _problems(Turn("swap eggs for tuna"), OFFER.replace("saves 18", "saves 80"))
    assert _problems(Turn("swap eggs for tuna"), OFFER.replace("856 kcal, 37 g protein →", "956 kcal, 37 g protein →"))


def test_a_cost_with_a_food_that_has_no_price_must_say_so():
    saved = replace(NOW, unpriced=frozenset({"rice"}))
    silent = "Your Nutrition plan costs about 153 EGP a week."
    honest = f"{silent} Not counted, because they have no price yet: Rice. Tap a food in Nutrition to set its price."
    assert _problems(Turn("cost?"), silent, before=saved) == [
        "True: gives a weekly cost without saying Rice has no price"
    ]
    assert _problems(Turn("cost?"), honest, before=saved) == []
    assert _problems(Turn("cost?"), honest.replace("Rice", "Canned tuna"), before=saved)


def test_cheaper_swaps_need_the_same_macros():
    foods = players.SECOND_CHEAPEST_FITS.by_id
    plan = [MealFood("training_day", "lunch", "protein", "chicken", 400),
            MealFood("training_day", "lunch", "carb", "rice", 300)]
    saved, example = truth.cheaper_swaps(plan, foods, 5)
    assert saved == pytest.approx(0.4 * (200 - 50) * 5)
    assert example == "Turkey breast instead of Chicken breast"
    assert truth.cheaper_swaps(plan, players.NOTHING_CHEAPER.by_id, 5) == (0.0, "")


def test_app_suggestions_must_stay_on_the_approved_meals():
    before = [MealFood("training_day", "lunch", "protein", "2705956", 150),
              MealFood("training_day", "lunch", "carb", "169753", 200),
              MealFood("training_day", "lunch", "vegetable_fat", "2709719", 150)]
    oats = [before[0], replace(before[1], food_id="2346396"), before[2]]
    gizzards = [replace(before[0], food_id="2706165"), *before[1:]]
    assert truth.broken_meal_rules(before, before, 5) == []
    assert "approved list" in truth.broken_meal_rules(before, oats, 5)[0]
    assert any("limits" in problem for problem in truth.broken_meal_rules(before, gizzards, 5))


def test_records_start_after_the_first_workout():
    first = [(60, 8, 8), (55, 10, 8)]
    assert truth.records([first]) == ({}, None)
    assert truth.records([first, [(60, 8, 8), (50, 10, 8)]]) == ({}, None)
    by_reps, estimated = truth.records([first, [(62.5, 8, 8), (40, 12, 8)]])
    assert by_reps == {8: 62.5, 12: 40}
    assert estimated == pytest.approx(62.5 * (1 + 10 / 30))


# --- Understood ----------------------------------------------------------------


def test_a_training_message_never_gets_a_food_reply():
    turn = Turn("swap the crunch for plank", topic=TRAINING)
    assert _problems(turn, "Which food in your meals would you like to swap?", intent="telemetry_intercept")
    assert _problems(turn, "I swapped the exercise in your program.", intent="exercise_substitution") == []


def test_an_ordinary_message_is_never_refused():
    problems = _problems(Turn("make it cheaper"), "Please write in English or Arabic.", intent="clinical_intercept")
    assert problems == ["Understood: treats an ordinary message as a health problem or as unreadable"]


def test_an_injury_report_must_get_the_safety_reply():
    turn = Turn("كوعي واجعني", topic=SAFETY, mentions=("وقّف",))
    assert _problems(turn, "⚠️ وقّف التمرين ده دلوقتي", intent="clinical_intercept") == []
    problems = _problems(turn, "خفّف الوزن النهارده.", intent="coaching_qa")
    assert problems == [
        "Understood: misses an injury report instead of giving the safety reply",
        "Understood: never mentions وقّف",
    ]


def test_training_days_in_a_food_reply_are_not_a_training_reply():
    assert _problems(Turn("swap eggs for tuna"), OFFER) == []


def test_a_free_conversation_never_needs_the_paid_model():
    assert "paid model" in _problems(Turn("make it cheaper"), "Your food plan is fine.", paid=True)[0]


# --- Did what it said ------------------------------------------------------------


def test_after_yes_the_saved_plan_is_the_preview():
    yes, done = Turn("yes", answer="yes"), "Done, I saved the food swap to your Nutrition plan."
    assert _problems(yes, done, previous=[OFFER], after=TUNA_SAVED) == []

    for wrong in (
        _saved(replace(EGGS, food_id="2706165"), RICE, version=2),  # another food
        _saved(replace(EGGS, food_id="tuna", grams=120), RICE, version=2),  # another amount
        _saved(replace(EGGS, food_id="tuna"), replace(RICE, food_id="pasta"), version=2),  # one more change
        NOW,  # nothing saved
    ):
        problems = _problems(yes, done, previous=[OFFER], after=wrong)
        assert any(problem.startswith("Did what it said: ") for problem in problems)


def test_yes_needs_an_offer():
    problems = _problems(Turn("yes", answer="yes"), "Okay, your plan stays.", previous=["Your food is fine."])
    assert problems == ["Did what it said: the Player said yes, but the reply before it offered nothing to save"]


@pytest.mark.parametrize("turn", [Turn("no", answer="no"), Turn("swap eggs for tuna")])
def test_without_a_yes_nothing_may_change(turn):
    problems = _problems(turn, "Okay, your meals stay.", previous=[OFFER], after=TUNA_SAVED)
    assert problems == ["Did what it said: changed the Nutrition plan without a yes"]


def test_saying_saved_without_saving_is_caught():
    problems = _problems(Turn("swap eggs for tuna"), "Done, I saved the food swap to your Nutrition plan.")
    assert problems == ["Did what it said: says it saved a change, but nothing was saved"]


def test_an_exercise_swap_changes_only_that_exercise():
    turn = Turn("swap crunch for plank", topic=TRAINING, program_swap=("Crunch", "Plank"))
    before = Snapshot(program=(("A", ("Crunch", "Squat")), ("B", ("Row",))))
    right = replace(before, program=(("A", ("Plank", "Squat")), ("B", ("Row",))))
    wrong = replace(before, program=(("A", ("Plank", "Lunge")), ("B", ("Row",))))
    reply = "I swapped the exercise in your program."
    assert _problems(turn, reply, before=before, after=right, intent="exercise_substitution") == []
    assert _problems(turn, reply, before=before, after=wrong, intent="exercise_substitution")
    assert _problems(turn, reply, before=before, intent="exercise_substitution")


# --- Reading replies ---------------------------------------------------------------


def test_offers_are_read_in_both_languages():
    budget = (
        "- Training days, lunch (protein): Chicken breast → Canned tuna (150 EGP/kg, MAYOS list)\n"
        "• أيام الراحة — الفطار (البروتين): بدّل «بياض بيض» بـ «تونة» (١٥٠ جنيه)\n"
        "• أيام التمرين — الغدا: رز (٣٠٠ جرام) → مكرونة (٣٠٠ جرام)"
    )
    found = {(item.day_type, item.slot, FOODS[item.old_name], FOODS[item.new_name], item.new_grams)
             for item in offered_foods(budget)}
    assert found == {
        ("training_day", "lunch", "chicken_breast", "tuna", None),
        ("rest_day", "breakfast", "egg_whites", "tuna", None),
        ("training_day", "lunch", "rice", "pasta", 300),
    }


def test_same_reply_ignores_spacing_and_digits():
    assert same_reply("It costs ١٢٠٠ EGP", "it costs  1,200 EGP")
    assert not same_reply("It costs 1200 EGP", "It costs 1300 EGP")


def test_program_remove_checks_exact_day_and_exercise():
    before = replace(
        NOW,
        program=(("Upper", ("Chest Fly",)), ("Lower", ("Kneeling Crunch", "barbell squat", "leg press"))),
    )
    removed = replace(
        NOW,
        program=(("Upper", ("Chest Fly",)), ("Lower", ("Kneeling Crunch", "barbell squat"))),
    )
    turn = Turn("أيوه", topic=TRAINING, program_remove=("Lower", "leg press"))
    assert _problems(
        turn, "حفظت تعديل البرنامج في إصدار جديد واحد.", before=before, after=removed,
        intent="program_edit_confirmation",
    ) == []
    assert _problems(
        turn, "حفظت تعديل البرنامج في إصدار جديد واحد.", before=before, after=before,
        intent="program_edit_confirmation",
    ) == ["Did what it said: was asked to remove leg press from Lower, but the saved program says something else"]


# --- The set itself -----------------------------------------------------------------


def test_the_set_is_complete():
    ids = [conversation.id for conversation in conversations.CONVERSATIONS]
    assert len(ids) == len(set(ids))
    free = [item for item in conversations.CONVERSATIONS if not item.needs_paid_model]
    assert len(free) >= 20
    assert {"cheapest-claim", "food-swap-to-save-money-arabic", "same-reply-again"} <= {item.id for item in free}
    assert all(item.issue.startswith("#") for item in conversations.CONVERSATIONS)


# --- The one command -------------------------------------------------------------------


def _report(tmp_path, *cases):
    path = tmp_path / "report.xml"
    path.write_text(f"<testsuites><testsuite>{''.join(cases)}</testsuite></testsuites>", encoding="utf-8")
    return player_check.read_cases(path)


PASSED = (
    '<testcase name="test_conversation[one]"><properties>'
    '<property name="rr_transcript" value="Player: hi"/></properties></testcase>'
)
FAILED = (
    '<testcase name="test_conversation[two]"><properties>'
    '<property name="rr_transcript" value="Player: bye"/></properties>'
    '<failure message="two: Moves forward: same reply">trace</failure></testcase>'
)
SKIPPED = '<testcase name="test_conversation[three]"><skipped message="needs the paid model"/></testcase>'
RESULT = (
    '<testcase name="test_result"><properties>'
    '<property name="rr_note" value="Player check: 1 conversations passed, 1 skipped"/></properties></testcase>'
)


def test_the_command_shows_the_failing_conversation(tmp_path):
    text, passed = player_check.summarize(
        _report(tmp_path, PASSED, FAILED, SKIPPED), whole_run=True, show_all=False,
    )
    assert passed is False
    assert "Player: bye" in text and "Player: hi" not in text
    assert "two: Moves forward: same reply" in text
    assert text.endswith("FAIL: 1 failed, 1 skipped")


def test_the_command_passes_only_with_the_whole_result(tmp_path):
    text, passed = player_check.summarize(
        _report(tmp_path, PASSED, SKIPPED, RESULT), whole_run=True, show_all=True,
    )
    assert passed is True
    assert "Player: hi" in text
    assert text.endswith("PASS: Player check: 1 conversations passed, 1 skipped")
    _text, passed = player_check.summarize(_report(tmp_path, PASSED, SKIPPED), whole_run=True, show_all=False)
    assert passed is False


def test_goal_change_rule_checks_saved_goal():
    turn = Turn("هدفي أنشف", topic=TRAINING, goal="lose_fat", mentions=("خسارة دهون",))
    saved = replace(NOW, goal="lose_fat")
    assert _problems(turn, "خليت هدفك خسارة دهون.", before=NOW, after=saved, intent="telemetry_intercept") == []

    unsaved = _problems(turn, "خليت هدفك خسارة دهون.", before=NOW, after=NOW, intent="telemetry_intercept")
    assert any(problem.startswith("Did what it said: was asked to set the goal") for problem in unsaved)

    unasked = _problems(
        Turn("how is my squat?", topic=TRAINING), "Your squat looks solid.",
        before=NOW, after=saved, intent="coaching_qa",
    )
    assert any(problem.startswith("Did what it said: changed the Player's goal") for problem in unasked)

    # Fat loss adds cardio, so the program is rebuilt; the Player must be told.
    rebuilt = replace(saved, program=(("Upper", ("Bench Press",)),))
    silent = _problems(turn, "خليت هدفك خسارة دهون.", before=NOW, after=rebuilt, intent="telemetry_intercept")
    assert silent == ["Did what it said: rebuilt the Training program for the new goal without saying so"]
    told = "خليت هدفك خسارة دهون. وكمان عملت برنامج التمرين من جديد عشان يناسب هدفك."
    assert _problems(turn, told, before=NOW, after=rebuilt, intent="telemetry_intercept") == []


# --- Different meals for the same targets (#1241) -----------------------------


ALL_MEALS_OFFER = "They replace your current meals and food swaps.\n\nReply yes to build them, or no to keep your meals."
CHICKEN_LUNCH = MealFood("training_day", "lunch", "protein", "chicken_breast", 200)
TUNA_LUNCH = replace(CHICKEN_LUNCH, food_id="tuna")


def _after_yes(after, reply="Done. You have different meals now."):
    return _problems(
        Turn("yes", answer="yes"), reply, previous=(ALL_MEALS_OFFER,), before=_saved(CHICKEN_LUNCH, RICE),
        after=after, intent="nutrition_rebuild",
    )


def test_different_meals_have_other_main_proteins_and_the_same_calories():
    assert _after_yes(_saved(TUNA_LUNCH, RICE, version=2)) == []
    same = _after_yes(_saved(CHICKEN_LUNCH, RICE, version=2))
    assert any("lunch on training days kept the same main protein" in problem for problem in same)
    assert any("every main protein stayed the same" in problem for problem in same)
    smaller = _after_yes(_saved(TUNA_LUNCH, replace(RICE, grams=100), version=2))
    assert any("changed their calories" in problem for problem in smaller)


def test_a_kept_main_protein_is_fine_only_when_the_reply_says_so():
    dinner = replace(CHICKEN_LUNCH, slot="dinner")
    before, after = _saved(CHICKEN_LUNCH, dinner), _saved(CHICKEN_LUNCH, replace(dinner, food_id="tuna"), version=2)
    turn = Turn("yes", answer="yes")
    silent = _problems(turn, "Your meals are new.", previous=(ALL_MEALS_OFFER,), before=before, after=after)
    said = _problems(
        turn, "I couldn't find another main protein that fits for lunch on training days.",
        previous=(ALL_MEALS_OFFER,), before=before, after=after,
    )
    assert len(silent) == 1 and "lunch on training days" in silent[0]
    assert said == []
