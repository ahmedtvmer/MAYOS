"""A yes to a food allergy in chat also keeps the food out of the meals (#1377)."""

import json
import sqlite3

import pytest

from agent import fact_memory, player_facts
from core import food_allergy
from core.food_allergy import named_allergy
from core.meal_setup import restriction_reasons
from database.ledger.nutrition import NutritionPlanVersion
from database.ledger.nutrition_meals import materialize_plan_meals, resolve_variant, reviewed_staples
from database.ledger.nutrition_swap_foods import library_food, swap_allowed
from database.migration_manager import MIGRATION_REGISTRY
from service import allergy_meals, meal_setup, meals, nutrition
from tests.test_1241_different_meals import meals_store  # noqa: F401 - fixture used by name
from tests.test_1341_auto_facts import _fact, _request, _turn
from tests.test_808_routing_swaps import program_store  # noqa: F401 - fixture used by name

DAYS = ("training_day", "rest_day")


@pytest.fixture
def ledger(meals_store):  # noqa: F811
    handle = meals_store.ledger
    for day in DAYS:
        materialize_plan_meals(handle, handle.get_active_nutrition_plan(), day)
    assert set(_payload(handle)["variants"]) == set(DAYS)
    return handle


def _payload(ledger):
    return json.loads(ledger.get_active_nutrition_plan()["meals_json"])


def _foods(ledger):
    """Every food of both days, the day not built yet included."""
    active, payload = ledger.get_active_nutrition_plan(), _payload(ledger)
    found = {}
    for day in DAYS:
        variant = resolve_variant(ledger, active, payload, day)
        assert variant["status"] == "ready", (day, variant)
        found |= {food["id"]: food["name"] for meal in variant["meals"] for food in meal["foods"]}
    return found


def _tell(ledger, text, **changes):
    """The Player says it; returns the line with the yes/no question."""
    message = text.replace("You are", "I am")
    lines = fact_memory.save_facts(
        ledger, _request(ledger, message), [_fact(text, message, health=True, **changes)], **_turn(ledger, message),
    )
    assert [line["state"] for line in lines] == ["asked"]
    return lines[0]


def _allergen_in_meals(ledger):
    """An allergen of today's plan, and its foods; the meals can be built without it."""
    for tag in ("eggs", "fish", "wheat_gluten", "sesame", "tree_nuts"):
        foods = {food_id for food_id in _foods(ledger) if tag in library_food(ledger, food_id)["allergens"]}
        if foods:
            return tag, foods
    raise AssertionError("the test plan holds no allergen food")


def _plain_food_in_meals(ledger):
    """A named food outside the nine allergens that is in the plan."""
    held = {food_id: library_food(ledger, food_id) for food_id in _foods(ledger)}
    for group in food_allergy.FOOD_GROUPS:
        if group.key in {"legumes", "beans", "red_meat", "chicken", "beef", "olive", "rice"}:
            continue
        foods = {food_id for food_id, food in held.items()
                 if food_allergy.food_in_groups([food["name"], food["source_name"]], (group,))}
        if foods:
            return group, foods
    raise AssertionError("the test plan holds no named food")


def _plain_food_not_in_meals(ledger):
    """A named food the plan could hold but does not."""
    held = set(_foods(ledger))
    for group in food_allergy.FOOD_GROUPS:
        foods = {food["id"] for food in reviewed_staples(ledger)
                 if food_allergy.food_in_groups([food["name"], food["source_name"]], (group,))}
        if foods and not foods & held:
            return group
    raise AssertionError("every named food is in the test plan")


# --- Which food an allergy is about -------------------------------------------


@pytest.mark.parametrize("text,allergens,groups", [
    ("You are allergic to peanuts", ["peanuts"], []),
    ("You are allergic to peanut butter", ["peanuts"], []),
    ("You are allergic to almond milk", ["tree_nuts"], []),
    ("You have a nut allergy", ["peanuts", "tree_nuts"], []),
    ("You are allergic to seafood", ["fish", "shellfish"], []),
    ("You are lactose intolerant", ["milk"], []),
    ("You have celiac disease", ["wheat_gluten"], []),
    ("You like eggs but are allergic to fish", ["fish"], []),
    ("You are allergic to eggs, milk and bananas", ["eggs", "milk"], ["banana"]),
    ("You are allergic to eggplant", [], ["eggplant"]),
    ("You are allergic to strawberries", [], ["strawberry"]),
    ("عندك حساسية من الفول السوداني", ["peanuts"], []),
    ("عندك حساسية من الفول", [], ["fava"]),
    ("عندك حساسية من البيض", ["eggs"], []),
    ("عندك حساسية من الفراولة", [], ["strawberry"]),
    ("عندك حساسية من الموز واللبن", ["milk"], ["banana"]),
    ("مش بتاكل السمك عشان عندك حساسية منه", ["fish"], []),
])
def test_the_named_food_is_found(text, allergens, groups):
    named = named_allergy(text)
    assert list(named.allergens) == allergens
    assert [group.key for group in named.groups] == groups
    assert named.unchecked is False


@pytest.mark.parametrize("text", [
    "You are allergic to kiwi", "You are allergic to coconut", "You are allergic to black pepper",
    "عندك حساسية من الكيوي", "عندك حساسية من لبن جوز الهند",
])
def test_a_food_we_do_not_have_is_named_as_not_checked(text):
    named = named_allergy(text)
    assert named.unchecked and not named.allergens and not named.groups


@pytest.mark.parametrize("text", [
    "You are not allergic to peanuts", "You are no longer allergic to eggs", "You don't have any food allergies",
    "You are allergic to all nuts except almonds", "You don't like tuna", "You are allergic to dust",
    "You are allergic to penicillin", "You have seasonal allergies", "You have a severe food allergy",
    "معندكش حساسية من اللبن", "عندك حساسية على الصدر", "عندك حساسية من البنسلين", "عندك حساسية من التراب",
])
def test_nothing_is_offered_when_no_food_allergy_is_named(text):
    assert named_allergy(text) is None


# --- Yes ------------------------------------------------------------------------


def test_the_question_changes_nothing_until_yes_and_no_keeps_it_so(ledger):
    tag, foods = _allergen_in_meals(ledger)
    setup, plan = ledger.get_meal_setup(), ledger.get_active_nutrition_plan()["id"]
    line = _tell(ledger, f"You are allergic to {food_allergy.ALLERGEN_NAMES[tag][0]}")

    assert "If you say yes" in line["meals"]["en"] and "your Food allergies" in line["meals"]["en"]
    assert line["meals"]["tone"] == "info" and line["meals"]["link"] is None
    declined = allergy_meals.decide(ledger, line["id"], "no")
    assert (declined["state"], declined["meals"]) == ("declined", None)
    assert ledger.get_meal_setup() == setup
    assert ledger.get_active_nutrition_plan()["id"] == plan
    assert foods <= set(_foods(ledger))


def test_yes_adds_the_allergy_and_takes_the_food_out_of_both_days(ledger):
    tag, foods = _allergen_in_meals(ledger)
    line = allergy_meals.decide(ledger, _tell(ledger, f"You are allergic to {tag.replace('_', ' ')}")["id"], "yes")

    assert line["state"] == "saved"
    assert line["meals"]["tone"] == "done" and line["meals"]["link"] == "see"
    assert "and replaced" in line["meals"]["en"]
    assert ledger.get_meal_setup()["restrictions"]["allergies"] == [tag]
    after = _foods(ledger)
    assert not foods & set(after)
    assert not [name for food_id, name in after.items() if tag in library_food(ledger, food_id)["allergens"]]


def test_a_food_outside_the_nine_is_blocked_and_no_swap_brings_it_back(ledger):
    group, foods = _plain_food_in_meals(ledger)
    line = allergy_meals.decide(ledger, _tell(ledger, f"You are allergic to {group.name_en}")["id"], "yes")

    assert line["meals"]["tone"] == "done"
    assert "your Disliked foods" in line["meals"]["en"] and "label" in line["meals"]["en"]
    restrictions = ledger.get_meal_setup()["restrictions"]
    assert restrictions["allergies"] == []
    assert foods <= set(restrictions["dislikes"]) == set(restrictions["allergy_foods"])
    assert not foods & set(_foods(ledger))
    food = library_food(ledger, next(iter(foods)))
    assert "allergy_food" in restriction_reasons(food, restrictions)
    assert not swap_allowed(food, restrictions)
    assert swap_allowed(food, {**restrictions, "allergy_foods": []})  # a plain dislike stays soft


def test_a_day_without_the_food_keeps_its_meals(ledger):
    line = _tell(ledger, f"You are allergic to {_plain_food_not_in_meals(ledger).name_en}")
    before = _payload(ledger)["variants"]
    held = {food["id"] for day in before.values() for meal in day["meals"] for food in meal["foods"]}
    blocked = set(ledger.fact_meal_change(line["id"])[1]["foods"])
    assert blocked and not blocked & held
    done = allergy_meals.decide(ledger, line["id"], "yes")
    assert _payload(ledger)["variants"] == before
    assert "replace" not in done["meals"]["en"]


def test_saving_meal_setup_keeps_the_block_until_the_food_is_taken_out(meals_store, ledger):  # noqa: F811
    allergy_meals.decide(ledger, _tell(ledger, f"You are allergic to {_plain_food_in_meals(ledger)[0].name_en}")["id"], "yes")
    shown = meal_setup.read(meals_store, ledger)
    sent = {
        "meal_count": shown["meal_count"], "training_time": shown["training_time"],
        "restrictions": {"allergies": [], "vegetarian": False, "dislikes": shown["restrictions"]["dislikes"]},
    }
    meal_setup.save(meals_store, ledger, sent)
    assert ledger.get_meal_setup()["restrictions"]["allergy_foods"] == sent["restrictions"]["dislikes"]
    meal_setup.save(meals_store, ledger, {**sent, "restrictions": {**sent["restrictions"], "dislikes": []}})
    assert "allergy_foods" not in ledger.get_meal_setup()["restrictions"]


def test_a_food_we_do_not_have_changes_nothing_and_says_so(ledger):
    setup, plan = ledger.get_meal_setup(), ledger.get_active_nutrition_plan()["id"]
    asked = _tell(ledger, "You are allergic to kiwi")
    assert "can't check for this food" in asked["meals"]["en"]
    line = allergy_meals.decide(ledger, asked["id"], "yes")
    assert (line["meals"]["tone"], line["meals"]["link"]) == ("warn", "see")
    assert ledger.get_meal_setup() == setup and ledger.get_active_nutrition_plan()["id"] == plan


def test_an_allergy_the_meals_already_leave_out_is_only_a_fact(ledger):
    allergy_meals.decide(ledger, _tell(ledger, "You are allergic to peanuts")["id"], "yes")
    assert _tell(ledger, "You are allergic to peanut butter")["meals"] is None


def test_a_typed_yes_does_the_same_and_says_it(ledger):
    _tell(ledger, "You are allergic to peanuts")
    reply = player_facts.confirmation_reply(ledger, "yes", "Noted.", "en")
    assert "You are allergic to peanuts" in reply["response_content"]
    assert "your Food allergies" in reply["response_content"]
    assert ledger.get_meal_setup()["restrictions"]["allergies"] == ["peanuts"]


# --- Undo -----------------------------------------------------------------------


def test_undo_brings_back_the_settings_and_the_same_meals(ledger):
    tag, _held = _allergen_in_meals(ledger)
    setup, before, foods = ledger.get_meal_setup(), _payload(ledger)["variants"], _foods(ledger)
    line = _tell(ledger, f"You are allergic to {tag.replace('_', ' ')}")
    allergy_meals.decide(ledger, line["id"], "yes")
    for day in DAYS:  # opening the other day saves one more version
        materialize_plan_meals(ledger, ledger.get_active_nutrition_plan(), day)

    undone = allergy_meals.decide(ledger, line["id"], "undo")
    assert undone["state"] == "undone" and "back as they were" in undone["meals"]["en"]
    assert ledger.get_meal_setup() == setup
    assert _payload(ledger)["variants"] == before and _foods(ledger) == foods
    assert ledger.list_player_facts() == []
    assert allergy_meals.decide(ledger, line["id"], "undo") == undone


def test_undo_keeps_what_the_player_had_or_another_allergy_needs(ledger):
    setup = ledger.get_meal_setup()
    ledger.save_meal_setup({**setup, "restrictions": {**setup["restrictions"], "allergies": ["peanuts"]}})
    first = _tell(ledger, "You are allergic to nuts")
    allergy_meals.decide(ledger, first["id"], "yes")
    second = _tell(ledger, "You are allergic to almonds and soy")
    allergy_meals.decide(ledger, second["id"], "yes")
    allergy_meals.decide(ledger, first["id"], "undo")
    assert set(ledger.get_meal_setup()["restrictions"]["allergies"]) == {"peanuts", "tree_nuts", "soy"}


def test_undo_does_not_overwrite_a_setting_the_player_changed_since(ledger):
    line = _tell(ledger, "You are allergic to peanuts")
    allergy_meals.decide(ledger, line["id"], "yes")
    setup = ledger.get_meal_setup()
    ledger.save_meal_setup({**setup, "meal_count": 4})
    meals.refresh_setup(ledger)
    undone = allergy_meals.decide(ledger, line["id"], "undo")
    assert "were updated" in undone["meals"]["en"]
    after = ledger.get_meal_setup()
    assert after["meal_count"] == 4 and after["restrictions"]["allergies"] == []
    assert len(next(iter(_payload(ledger)["variants"].values()))["meals"]) >= 4


# --- Coach, failure, switch -----------------------------------------------------


def test_a_coachs_meals_never_change(ledger):
    tag, _held = _allergen_in_meals(ledger)
    active = ledger.get_active_nutrition_plan()
    ledger.save_nutrition_plan(NutritionPlanVersion(
        goal="maintain", reason={"code": "coach"}, intensity=None, daily_activity="mostly_sitting",
        targets=json.loads(active["targets_json"]), author="Coach", provenance="coach",
        authority_assignment_id="assign-1", meals=json.loads(active["meals_json"]),
        goal_source_snapshot=nutrition._goal_source(ledger.get_nutrition_profile()),
    ))
    ledger.commit_ledger()
    coach = dict(ledger.get_active_nutrition_plan())
    asked = _tell(ledger, f"You are allergic to {tag.replace('_', ' ')}")
    assert "Your Coach plans your meals" in asked["meals"]["en"]
    line = allergy_meals.decide(ledger, asked["id"], "yes")
    assert (line["meals"]["tone"], line["meals"]["link"]) == ("warn", None)
    assert "tell your Coach" in line["meals"]["en"]
    assert ledger.get_meal_setup()["restrictions"]["allergies"] == [tag]
    assert dict(ledger.get_active_nutrition_plan()) == coach
    allergy_meals.decide(ledger, asked["id"], "undo")
    assert ledger.get_meal_setup()["restrictions"]["allergies"] == []
    assert dict(ledger.get_active_nutrition_plan()) == coach


@pytest.mark.parametrize("error", [True, False], ids=["error", "no-meals-fit"])
def test_when_the_meals_cannot_change_the_allergy_stays_and_the_food_is_named(ledger, monkeypatch, error):
    tag, _held = _allergen_in_meals(ledger)

    def fail(_ledger):
        if error:
            raise RuntimeError("solver")
        return None

    monkeypatch.setattr(meals, "leave_out_blocked_foods", fail)
    asked = _tell(ledger, f"You are allergic to {tag.replace('_', ' ')}")
    line = allergy_meals.decide(ledger, asked["id"], "yes")
    assert line["state"] == "saved"
    assert (line["meals"]["tone"], line["meals"]["link"]) == ("warn", "open")
    assert "couldn't change your meals. Don't eat" in line["meals"]["en"]
    assert ledger.get_meal_setup()["restrictions"]["allergies"] == [tag]


def test_switched_off_a_yes_saves_only_the_fact_but_undo_still_works(ledger, monkeypatch):
    done = _tell(ledger, "You are allergic to peanuts")
    allergy_meals.decide(ledger, done["id"], "yes")
    asked = _tell(ledger, "You are allergic to soy")
    monkeypatch.setenv("CHAT_ALLERGY_TO_MEALS_ENABLED", "0")
    line = allergy_meals.decide(ledger, asked["id"], "yes")
    assert (line["state"], line["meals"]) == ("saved", None)
    assert _tell(ledger, "You are allergic to sesame")["meals"] is None
    assert ledger.get_meal_setup()["restrictions"]["allergies"] == ["peanuts"]
    allergy_meals.decide(ledger, done["id"], "undo")
    assert ledger.get_meal_setup()["restrictions"]["allergies"] == []


def test_the_sentences_read_well_in_both_languages():
    change = {"kind": "blocked", "allergens": ["peanuts"], "group_names": [], "status": "done", "meals": "player",
              "in_meals": [{"id": "1", "name": "Peanut butter", "arabic_name": "زبدة فول سوداني"}]}
    note = food_allergy.meal_note(change, "saved")
    assert note["en"] == "I added peanuts to your Food allergies and replaced peanut butter in your meals."
    assert note["ar"] == "ضفت الفول السوداني لقايمة الحساسية الغذائية، وبدّلت زبدة فول سوداني في وجباتك."
    both = {**change, "group_names": [["bananas", "الموز"]], "in_meals": []}
    assert food_allergy.meal_note(both, "asked")["en"] == (
        "If you say yes, I also add peanuts to your Food allergies and bananas to your Disliked foods."
        " Read the label on packaged food too."
    )


def test_v93_migration_adds_an_empty_column_and_is_repeatable():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE player_fact_updates (id TEXT PRIMARY KEY)")
    conn.execute("INSERT INTO player_fact_updates VALUES ('old')")
    MIGRATION_REGISTRY[92](conn)
    MIGRATION_REGISTRY[92](conn)
    assert conn.execute("SELECT id, meal_change_json FROM player_fact_updates").fetchall() == [("old", None)]
