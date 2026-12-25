"""#978: food prices — the MAYOS list in the catalog and the Player's own override.

The override is the price the Player actually pays; it wins over the MAYOS
list for them only, carries its own unit (kg or per unit), and validates
before any write. The list rows carry their source and check date, and a
price older than 45 days reads as stale.
"""

import csv
import json
from datetime import date

import pytest

from core.meal_combinations import COMBINATIONS_PATH
from database.food_library.builder import CURATION_PATH, PRICE_PATH, build_food_prices
from database.food_library.lookup import FOOD_PRICE_STALE_DAYS
from database.food_library.seeding import _seed_food_prices
from database.ledger.food_prices import MAX_PRICE_EGP, clean_price_egp

PRICE_FIELDS = ["food_id", "price_egp", "unit", "checked_on", "source"]


def _prices_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=PRICE_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def test_override_round_trip_upsert_and_delete(fresh_store):
    ledger = fresh_store.ledger

    assert ledger.list_food_price_overrides() == []
    saved = ledger.upsert_food_price_override("174030", 120.0)
    assert saved["price_egp"] == 120.0
    assert saved["unit"] == "kg"

    updated = ledger.upsert_food_price_override("174030", 135.5, unit="unit")
    assert updated["price_egp"] == 135.5
    assert updated["unit"] == "unit"
    listed = ledger.list_food_price_overrides()
    assert len(listed) == 1  # a re-set replaces; it never appends a second row
    assert listed[0]["food_id"] == "174030"
    assert ledger.get_food_price_override("174030")["price_egp"] == 135.5
    assert ledger.get_food_price_override("missing") is None

    assert ledger.delete_food_price_override("174030") is True
    assert ledger.delete_food_price_override("174030") is False
    assert ledger.get_food_price_override("174030") is None


@pytest.mark.parametrize("bad", [-5, 0, "abc", None, MAX_PRICE_EGP * 10])
def test_invalid_prices_are_rejected(fresh_store, bad):
    with pytest.raises(ValueError):
        ledger = fresh_store.ledger
        ledger.upsert_food_price_override("174030", bad)


def test_invalid_units_and_empty_ids_are_rejected(fresh_store):
    ledger = fresh_store.ledger
    with pytest.raises(ValueError):
        ledger.upsert_food_price_override("174030", 10, unit="gram")
    with pytest.raises(ValueError):
        ledger.upsert_food_price_override("   ", 10)
    assert ledger.list_food_price_overrides() == []


def test_prices_are_rounded_to_piasters(fresh_store):
    ledger = fresh_store.ledger
    saved = ledger.upsert_food_price_override("mayos:koshary", 119.999)
    assert saved["price_egp"] == 120.0
    assert clean_price_egp("45.254") == 45.25


# --- the MAYOS list in the catalog -------------------------------------------


def test_price_rows_require_a_source_a_date_and_a_real_unit(tmp_path):
    path = tmp_path / "prices.csv"
    _prices_csv(path, [
        {"food_id": "174030", "price_egp": "120", "unit": "kg", "checked_on": "2026-12-01",
         "source": "Egyptian retailer survey, Dec 2026"},
        {"food_id": "748967", "price_egp": "3.5", "unit": "unit", "checked_on": "2026-12-01",
         "source": "Egyptian retailer survey, Dec 2026"},
    ])
    prices = build_food_prices(path)
    assert prices[0] == {
        "food_id": "174030", "price_egp": 120.0, "unit": "kg",
        "checked_on": "2026-12-01", "source": "Egyptian retailer survey, Dec 2026",
    }
    assert prices[1]["unit"] == "unit"


@pytest.mark.parametrize("row, problem", [
    ({"food_id": "1", "price_egp": "0", "unit": "kg", "checked_on": "2026-12-01", "source": "x"}, "price"),
    ({"food_id": "1", "price_egp": "abc", "unit": "kg", "checked_on": "2026-12-01", "source": "x"}, "price"),
    ({"food_id": "1", "price_egp": "10", "unit": "gram", "checked_on": "2026-12-01", "source": "x"}, "unit"),
    ({"food_id": "1", "price_egp": "10", "unit": "kg", "checked_on": "", "source": "x"}, "checked_on"),
    ({"food_id": "1", "price_egp": "10", "unit": "kg", "checked_on": "2026-12-01", "source": ""}, "source"),
])
def test_invalid_price_rows_are_refused(tmp_path, row, problem):
    path = tmp_path / "prices.csv"
    _prices_csv(path, [row])
    with pytest.raises(ValueError, match=problem):
        build_food_prices(path)


def test_duplicate_price_rows_are_refused(tmp_path):
    path = tmp_path / "prices.csv"
    row = {"food_id": "1", "price_egp": "10", "unit": "kg", "checked_on": "2026-12-01", "source": "x"}
    _prices_csv(path, [row, row])
    with pytest.raises(ValueError, match="twice"):
        build_food_prices(path)


def test_seed_and_lookup_flag_stale_prices(fresh_store, tmp_path):
    today = date.today().isoformat()
    _prices_csv(tmp_path / "prices.csv", [
        {"food_id": "174030", "price_egp": "120", "unit": "kg", "checked_on": today, "source": "survey"},
        {"food_id": "748967", "price_egp": "3.5", "unit": "unit",
         "checked_on": "2026-01-01", "source": "older survey"},
    ])
    _seed_food_prices(fresh_store.catalog_conn, tmp_path / "prices.csv")
    fresh_store._commit_catalog()

    prices = fresh_store.mayos_food_prices(["174030", "748967", "unknown"])
    assert "unknown" not in prices
    assert prices["174030"]["price_egp"] == 120.0
    assert prices["174030"]["stale"] is False
    assert prices["748967"]["stale"] is True
    assert fresh_store.mayos_food_price("174030")["source"] == "survey"
    assert fresh_store.mayos_food_price("nothing") is None


def test_an_unlisted_food_reads_as_no_price(fresh_store):
    assert fresh_store.mayos_food_prices(["174030"]) == {}


def test_the_staleness_bar_is_45_days():
    assert FOOD_PRICE_STALE_DAYS == 45


def test_every_food_a_plan_can_use_has_a_shipped_price():
    priced_ids = {row["food_id"] for row in build_food_prices(PRICE_PATH)}
    combos = json.loads(COMBINATIONS_PATH.read_text(encoding="utf-8"))
    group_ids = {
        str(food_id).strip()
        for members in combos["groups"].values()
        for food_id in members
    }

    missing = []
    with CURATION_PATH.open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            food_id = (row.get("id") or "").strip()
            if not food_id:
                continue
            hidden = (row.get("hidden") or "").strip().casefold() == "true"
            has_staple_role = any(
                part.strip()
                for part in (row.get("staple_roles") or "").replace(";", "|").split("|")
            )
            if not hidden and (has_staple_role or food_id in group_ids):
                if food_id not in priced_ids:
                    name = (row.get("display_name") or "").strip() or food_id
                    missing.append(f"{food_id} ({name})")

    assert missing == [], (
        "Plan foods missing from data/food_prices.csv: " + ", ".join(missing)
    )
