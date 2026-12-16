"""#1061: medical conditions told in chat are handled in code."""

from __future__ import annotations

import pytest

from service import health_conditions as hc


@pytest.mark.parametrize(("query", "expected"), [
    ("I have scoliosis", ("joint", "scoliosis")),
    ("i have a herniated disc", ("joint", "disc")),
    ("عندي جنف", ("joint", "scoliosis")),
    ("عندي ديسك", ("joint", "disc")),
    ("عندي انزلاق غضروفي", ("joint", "disc")),
    ("عندي خشونة في الركبة", ("joint", "knee_arthritis")),
    ("I have asthma", ("other", "asthma")),
    ("عندي سكر", ("other", "diabetes")),
    ("I'm diabetic", ("other", "diabetes")),
    ("3andy sokkar", ("other", "diabetes")),
    ("عندي أنيميا", ("other", "anemia")),
    ("عندي فقر دم", ("other", "anemia")),
    ("عندي الحديد واطي", ("other", "anemia")),
    ("i have high blood pressure", ("other", "blood_pressure")),
    ("عندي ضغط", ("other", "blood_pressure")),
    ("diagnosed with fatty liver", ("other", "liver")),
    ("i have kidney disease", ("other", "kidney")),
])
def test_conditions_are_detected_in_loose_wording(query, expected):
    assert hc.detect(query) == expected


@pytest.mark.parametrize("query", [
    "what should diabetics eat?",
    "is sugar bad",
    "how do I improve my blood pressure readings",
    "my friend has scoliosis",
    "عايز اكل سكر",
    "عندي سؤال عن السكر",
    "عندي ضغط في الشغل",
    "",
])
def test_ordinary_messages_are_not_caught(query):
    assert hc.detect(query) is None


class _Ledger:
    def __init__(self):
        self.rows = {}

    def list_health_conditions(self, *, saved_only=True):
        return [dict(condition=k, **v) for k, v in self.rows.items()
                if not saved_only or v["status"] == "saved"]

    def get_health_condition(self, key):
        row = self.rows.get(key)
        return dict(condition=key, **row) if row else None

    def upsert_health_condition(self, key, **fields):
        row = self.rows.setdefault(key, {"status": "offered", "step": None, "offer_id": None,
                                         "language": "en", "doctor_protein_g": None,
                                         "updated_at": "1"})
        row.update(fields)
        row["updated_at"] = str(int(row["updated_at"]) + 1)

    def delete_health_condition(self, key):
        return self.rows.pop(key, None) is not None


def _offer_id(reply):
    return reply["reply_actions"][0]["offer_id"]


def test_consent_yes_saves_and_no_keeps_nothing():
    ledger = _Ledger()
    asked = hc.handle_turn(None, ledger, "I have asthma", language="en", player_account_id=None)
    assert "Save this" in asked["content"] and "doctor" in asked["content"]
    no = hc.handle_turn(None, ledger, f"no {_offer_id(asked)}", language="en", player_account_id=None)
    assert "won't save" in no["content"] and ledger.rows == {}

    asked = hc.handle_turn(None, ledger, "عندي سكر", language="ar", player_account_id=None)
    yes = hc.handle_turn(None, ledger, f"yes {_offer_id(asked)}", language="ar", player_account_id=None)
    assert ledger.rows["diabetes"]["status"] == "saved"
    assert "حفظت" in yes["content"]
    assert any("diabetes" in line for line in hc.safety_lines(ledger))


def test_kidney_asks_once_for_the_doctors_protein_limit():
    ledger = _Ledger()
    asked = hc.handle_turn(None, ledger, "i have kidney disease", language="en", player_account_id=None)
    saved = hc.handle_turn(None, ledger, f"yes {_offer_id(asked)}", language="en", player_account_id=None)
    assert "protein limit" in saved["content"]
    grams_q = hc.handle_turn(None, ledger, f"yes {_offer_id(saved)}", language="en", player_account_id=None)
    assert "How many grams" in grams_q["content"]
    done = hc.handle_turn(None, ledger, "٦٠", language="en", player_account_id=None)
    assert "60 g" in done["content"] and ledger.rows["kidney"]["doctor_protein_g"] == 60
    assert any("60 g/day" in line for line in hc.safety_lines(ledger))


def test_no_doctor_limit_keeps_general_protein():
    ledger = _Ledger()
    asked = hc.handle_turn(None, ledger, "I have fatty liver", language="en", player_account_id=None)
    saved = hc.handle_turn(None, ledger, f"yes {_offer_id(asked)}", language="en", player_account_id=None)
    reply = hc.handle_turn(None, ledger, f"no {_offer_id(saved)}", language="en", player_account_id=None)
    assert "1 g per kg" in reply["content"] and ledger.rows["liver"]["status"] == "saved"


def test_a_saved_condition_repeats_only_the_safety_reply():
    ledger = _Ledger()
    ledger.rows["asthma"] = {"status": "saved", "step": None, "offer_id": None, "language": "en",
                             "doctor_protein_g": None, "updated_at": "1"}
    reply = hc.handle_turn(None, ledger, "I have asthma", language="en", player_account_id=None)
    assert reply["content"] == hc.safety_reply("en") and reply["reply_actions"] == []


def test_a_joint_condition_records_an_injury_and_starts_the_follow_up(monkeypatch):
    created, started = [], []
    monkeypatch.setattr("service.injuries.create_injury",
                        lambda db, ledger, **kw: created.append(kw) or {"id": "inj1"})
    monkeypatch.setattr("service.injury_followup.start", lambda ledger, areas, lang: started.append(areas))
    monkeypatch.setattr("service.injury_followup.current_question",
                        lambda ledger, lang: ("Did a doctor diagnose it?", [{"kind": "reply"}]))

    class L(_Ledger):
        def sync_legacy_injuries_projection(self):
            pass

    reply = hc.handle_turn(None, L(), "عندي جنف", language="ar", player_account_id="acct")
    assert created[0]["body_area"] == "lower_back"
    assert created[0]["source_event_key"] == "chat-condition:scoliosis"
    assert started == [[("back", "inj1")]]
    assert "الجنف" in reply["content"] and reply["reply_actions"]


def test_health_conditions_table_round_trip(fresh_store):
    ledger = fresh_store.ledger
    ledger.upsert_health_condition("anemia", status="saved", language="ar")
    assert [row["condition"] for row in ledger.list_health_conditions()] == ["anemia"]
    assert ledger.delete_health_condition("anemia")
    assert ledger.list_health_conditions(saved_only=False) == []


# --- Part 3: the Nutrition plan follows saved conditions ------------------------------

from core.health_food_rules import condition_reasons, iron_rich  # noqa: E402
from core.meal_setup import restriction_reasons  # noqa: E402
from service import nutrition  # noqa: E402


class _Saved:
    def __init__(self, *rows):
        self.rows = [dict(row) for row in rows]

    def list_health_conditions(self, *, saved_only=True):
        return self.rows


def test_kidney_or_liver_caps_protein_at_1_g_per_kg_and_moves_the_rest_to_carbs():
    targets = {"calories": 2400, "protein_g": 160, "carbs_g": 250, "fat_g": 70}
    nutrition._apply_health_protein_cap(_Saved({"condition": "kidney"}), targets, 80.0)
    assert (targets["protein_g"], targets["carbs_g"]) == (80, 330)


def test_the_doctors_number_wins():
    targets = {"calories": 2400, "protein_g": 160, "carbs_g": 250, "fat_g": 70}
    nutrition._apply_health_protein_cap(
        _Saved({"condition": "liver", "doctor_protein_g": 60}), targets, 80.0)
    assert targets["protein_g"] == 60 and targets["carbs_g"] == 350


def test_no_kidney_or_liver_leaves_protein():
    targets = {"protein_g": 160, "carbs_g": 250}
    nutrition._apply_health_protein_cap(_Saved({"condition": "diabetes"}), targets, 80.0)
    assert targets["protein_g"] == 160


@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_plan_note_shows_for_a_nutrition_condition(language):
    assert nutrition.health_note(_Saved({"condition": "anemia"}), language)
    assert nutrition.health_note(_Saved({"condition": "asthma"}), language) is None
    assert nutrition.health_note(_Saved(), language) is None


FOOD = {"id": "x", "category": "", "name": "", "allergens": [], "allergens_reviewed": False}


@pytest.mark.parametrize(("condition", "name", "category"), [
    ("blood_pressure", "Pickled cucumber", ""),
    ("blood_pressure", "جبنة مطبوخة", ""),
    ("blood_pressure", "Beef sausage", "sausages and luncheon meats"),
    ("blood_pressure", "Indomie noodles", ""),
    ("diabetes", "Cola soft drink", ""),
    ("diabetes", "مربى فراولة", ""),
    ("diabetes", "Honey", ""),
    ("anemia", "Black tea", ""),
    ("anemia", "قهوة", ""),
])
def test_condition_filters_remove_foods(condition, name, category):
    food = {**FOOD, "name": name, "category": category}
    assert condition_reasons(food, [condition]) == [f"health:{condition}"]
    restrictions = {"allergies": [], "vegetarian": False, "dislikes": [], "health_conditions": [condition]}
    assert f"health:{condition}" in restriction_reasons(food, restrictions)


@pytest.mark.parametrize("name", ["Chicken breast", "Brown rice", "Sugar snap peas", "Lentils"])
def test_ordinary_foods_stay(name):
    food = {**FOOD, "name": name}
    assert condition_reasons(food, ["blood_pressure", "diabetes", "anemia"]) == []


def test_old_meal_setups_without_conditions_still_work():
    restrictions = {"allergies": [], "vegetarian": False, "dislikes": []}
    assert restriction_reasons({**FOOD, "name": "Honey"}, restrictions) == []


def test_iron_rich_foods_are_recognized():
    assert iron_rich({**FOOD, "name": "Beef liver"}) and iron_rich({**FOOD, "name": "عدس"})
    assert not iron_rich({**FOOD, "name": "Rice"})


def test_saved_conditions_join_the_meal_setup(fresh_store):
    ledger = fresh_store.ledger
    ledger.upsert_health_condition("diabetes", status="saved")
    ledger.upsert_health_condition("asthma", status="offered")
    assert ledger.get_meal_setup()["restrictions"]["health_conditions"] == ["diabetes"]
