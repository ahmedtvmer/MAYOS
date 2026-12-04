"""#978: the Player's own food prices — per-food ledger overrides of the MAYOS list.

The override is the price the Player actually pays; it wins over the MAYOS
list for them only, carries its own unit (kg or per unit), and validates
before any write.
"""

import pytest

from database.ledger.food_prices import MAX_PRICE_EGP, clean_price_egp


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
