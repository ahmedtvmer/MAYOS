"""#978 over HTTP: the weekly-cost read and the lifter's own food prices."""

from datetime import date

from tests.test_meals_api import meals_api  # noqa: F401 - fixture used by name
from tests.test_nutrition_api import api  # noqa: F401 - meals_api depends on it

TODAY = date.today().isoformat()
PRICES = [
    ("protein", 200.0, "kg"),
    ("alternative", 20.0, "kg"),
    ("carb", 40.0, "kg"),
    ("fat", 100.0, "unit"),
]


def _seed_catalog_prices(db):
    with db.catalog_locked() as conn:
        conn.execute("DELETE FROM food_prices")
        conn.executemany(
            "INSERT INTO food_prices (food_id, price_egp, unit, checked_on, source)"
            " VALUES (?, ?, ?, ?, 'test list')",
            [(food_id, price, unit, TODAY) for food_id, price, unit in PRICES],
        )


def test_the_weekly_cost_reads_over_http(meals_api):
    client, db, headers, _today = meals_api
    _seed_catalog_prices(db)
    enabled = client.post("/nutrition/meals/enable", headers=headers)
    assert enabled.status_code == 200, enabled.text

    response = client.get("/nutrition/weekly-cost", headers=headers)

    assert response.status_code == 200, response.text
    cost = response.json()
    assert cost["state"] == "ready"
    assert cost["training_days"] + cost["rest_days"] == 7
    assert cost["weekly"] > 0
    lines = [
        line
        for day in cost["day_costs"].values()
        for line in day["lines"]
    ]
    assert lines and all(line["price_note"].startswith("MAYOS list") for line in lines)


def test_the_player_price_override_round_trips_over_http(meals_api):
    client, _db, headers, _today = meals_api

    saved = client.put("/nutrition/food-prices/protein", headers=headers,
                       json={"price_egp": 150.5, "unit": "kg"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["price_egp"] == 150.5

    listed = client.get("/nutrition/food-prices", headers=headers)
    assert listed.status_code == 200
    listed_price = listed.json()["prices"][0]
    assert listed_price["food_id"] == "protein"
    assert listed_price["price_egp"] == 150.5
    assert listed_price["unit"] == "kg"

    # The override wins over the catalog list in the weekly cost.
    _seed_catalog_prices(_db)
    client.post("/nutrition/meals/enable", headers=headers)
    cost = client.get("/nutrition/weekly-cost", headers=headers).json()
    protein_lines = [
        line for day in cost["day_costs"].values() for line in day["lines"]
        if line["food_id"] == "protein"
    ]
    assert protein_lines and all(line["price_note"] == "your price" for line in protein_lines)

    removed = client.delete("/nutrition/food-prices/protein", headers=headers)
    assert removed.status_code == 200
    assert client.delete("/nutrition/food-prices/protein", headers=headers).status_code == 404


def test_invalid_prices_are_rejected_over_http(meals_api):
    client, _db, headers, _today = meals_api

    negative = client.put("/nutrition/food-prices/protein", headers=headers,
                          json={"price_egp": -5, "unit": "kg"})
    assert negative.status_code == 422  # schema: gt 0

    bad_unit = client.put("/nutrition/food-prices/protein", headers=headers,
                          json={"price_egp": 10, "unit": "gram"})
    assert bad_unit.status_code == 422
