"""#999 over HTTP: the food profile read and priced swap alternatives."""

from datetime import date

from tests.test_meals_api import _enable, meals_api  # noqa: F401 - fixture used by name
from tests.test_nutrition_api import api  # noqa: F401 - meals_api depends on it

TODAY = date.today().isoformat()


def _seed_price(db, food_id, price, unit="kg"):
    with db.catalog_locked() as conn:
        conn.execute("DELETE FROM food_prices WHERE food_id=?", (food_id,))
        conn.execute(
            "INSERT INTO food_prices (food_id, price_egp, unit, checked_on, source)"
            " VALUES (?, ?, ?, ?, 'test list')",
            (food_id, price, unit, TODAY),
        )


def _profile(client, headers, food_id):
    response = client.get(f"/nutrition/foods/{food_id}/profile", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_the_profile_has_nutrition_parts_portions_allergens_and_no_price(meals_api):
    client, db, headers, _today = meals_api
    with db.catalog_locked() as conn:
        conn.execute(
            "UPDATE foods SET allergens_json='[\"milk\"]', allergens_reviewed=1,"
            " portions_json='[{\"grams\": 50.0, \"label\": \"cup\"}]' WHERE id='protein'"
        )

    profile = _profile(client, headers, "protein")

    assert profile["food"]["id"] == "protein"
    assert profile["food"]["name"] == "Areesh"
    assert profile["food"]["nutrients"]["energy_kcal"] == 128
    assert profile["food"]["nutrients"]["protein_g"] == 18.5
    assert profile["parts"] == ["protein"]
    assert profile["allergens"] == ["milk"]
    assert profile["portions"] == [{"label": "cup", "grams": 50.0}]
    assert profile["price"] is None


def test_the_profile_folds_staple_roles_into_parts(meals_api):
    client, _db, headers, _today = meals_api

    assert _profile(client, headers, "carb")["parts"] == ["carb"]
    assert _profile(client, headers, "fat")["parts"] == ["fat"]


def test_the_profile_price_is_the_mayos_list_then_the_players_own(meals_api):
    client, db, headers, _today = meals_api
    _seed_price(db, "protein", 200.0)

    listed = _profile(client, headers, "protein")["price"]
    assert listed["price_egp"] == 200.0
    assert listed["unit"] == "kg"
    assert listed["label"] == "MAYOS list"
    assert listed["source"] == "test list"
    assert listed["checked_on"] == TODAY
    assert listed["stale"] is False

    saved = client.put("/nutrition/food-prices/protein", headers=headers,
                       json={"price_egp": 150.5, "unit": "kg"})
    assert saved.status_code == 200, saved.text
    own = _profile(client, headers, "protein")["price"]
    assert own["price_egp"] == 150.5
    assert own["label"] == "your price"
    assert own["source"] is None


def test_an_unknown_food_is_404_and_the_profile_needs_a_login(meals_api):
    client, _db, headers, _today = meals_api

    missing = client.get("/nutrition/foods/no-such-food/profile", headers=headers)
    assert missing.status_code == 404
    assert client.get("/nutrition/foods/protein/profile").status_code == 401


def test_a_personal_food_has_a_profile_too(meals_api):
    client, _db, headers, _today = meals_api
    created = client.post("/nutrition/personal-foods", headers=headers, json={
        "name": "Mum's lentil soup",
        "energy_kcal": 90, "protein_g": 6, "carbohydrate_g": 14, "fat_g": 1,
    })
    assert created.status_code == 201, created.text
    food_id = created.json()["id"]

    profile = _profile(client, headers, food_id)

    assert profile["food"]["name"] == "Mum's lentil soup"
    assert profile["parts"] == []
    assert profile["price"] is None


def test_swap_alternatives_carry_their_resolved_price(meals_api):
    client, db, headers, _today = meals_api
    plan = _enable(client, headers)
    _seed_price(db, "alternative", 20.0)

    response = client.get("/nutrition/meals/swap-candidates", headers=headers, params={
        "plan_version_id": plan["plan_version_id"], "day_type": plan["day_type"],
        "slot": "breakfast", "role": "protein", "q": "",
    })

    assert response.status_code == 200, response.text
    staples = {option["food"]["id"]: option for option in response.json()["staples"]}
    assert staples["alternative"]["price"]["price_egp"] == 20.0
    assert staples["alternative"]["price"]["label"] == "MAYOS list"
