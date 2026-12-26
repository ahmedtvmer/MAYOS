"""7-day Shopping list, buying factors, bought-basis prices, and v82 migration (#1157)."""

from __future__ import annotations

import csv
import json
import math
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from core.food_buying import (
    BUYING_CATEGORIES,
    food_ids_for_buy_name,
    get_food_buying,
    load_food_buying,
    validate_food_buying,
)
from database.ledger.nutrition import NutritionPlanVersion
from database.migration_manager import (
    CURRENT_LEDGER_SCHEMA_VERSION,
    apply_lazy_migrations,
    get_ledger_schema_version,
    set_ledger_schema_version,
)
from service import food_budget
from service.weight_history import player_local_date as real_player_local_date
from svc.routers import nutrition as nutrition_router
from tests.test_meals_api import _enable, _ledger_id, meals_api  # noqa: F401
from tests.test_nutrition_api import api  # noqa: F401

REPO_ROOT = Path(__file__).resolve().parent.parent
TODAY_STR = date.today().isoformat()


def _set_schedule(db, ledger_id, weekdays, timezone="UTC", effective_from="2026-01-01"):
    with db.open_ledger(ledger_id) as ledger:
        ledger.append_training_schedule(
            ledger_id,
            list(weekdays),
            timezone,
            effective_from,
            f"{effective_from}T00:00:00+00:00",
        )


def _seed_prices(db, rows: list[tuple[str, float, str]]):
    with db.catalog_locked() as conn:
        conn.execute("DELETE FROM food_prices")
        conn.executemany(
            "INSERT INTO food_prices (food_id, price_egp, unit, checked_on, source)"
            " VALUES (?, ?, ?, ?, 'test list')",
            [(fid, price, unit, TODAY_STR) for fid, price, unit in rows],
        )


def _with_nutrients_per_100g(food: dict) -> dict:
    if "nutrients_per_100g" in food:
        return food
    grams = float(food.get("grams") or 100.0)
    scale = 100.0 / grams if grams > 0 else 1.0
    if any(k in food for k in ("energy_kcal", "protein_g", "carbohydrate_g", "fat_g")):
        per_100g = {
            "energy_kcal": round(float(food.get("energy_kcal", 0.0)) * scale, 2),
            "protein_g": round(float(food.get("protein_g", 0.0)) * scale, 2),
            "carbohydrate_g": round(float(food.get("carbohydrate_g", 0.0)) * scale, 2),
            "fat_g": round(float(food.get("fat_g", 0.0)) * scale, 2),
        }
    else:
        per_100g = {
            "energy_kcal": 150.0,
            "protein_g": 20.0,
            "carbohydrate_g": 10.0,
            "fat_g": 3.0,
        }
    return {**food, "nutrients_per_100g": per_100g}


def _make_variant(foods: list[dict], *, slot: str = "lunch") -> dict:
    enriched = [_with_nutrients_per_100g(f) for f in foods]
    totals = {
        "calories": round(
            sum(f["nutrients_per_100g"]["energy_kcal"] * float(f.get("grams") or 0.0) / 100.0 for f in enriched),
            2,
        ),
        "protein_g": round(
            sum(f["nutrients_per_100g"]["protein_g"] * float(f.get("grams") or 0.0) / 100.0 for f in enriched),
            2,
        ),
        "carbs_g": round(
            sum(f["nutrients_per_100g"]["carbohydrate_g"] * float(f.get("grams") or 0.0) / 100.0 for f in enriched),
            2,
        ),
        "fat_g": round(
            sum(f["nutrients_per_100g"]["fat_g"] * float(f.get("grams") or 0.0) / 100.0 for f in enriched),
            2,
        ),
    }
    return {
        "status": "ready",
        "meals": [
            {
                "slot": slot,
                "name": slot.title(),
                "foods": enriched,
                "totals": dict(totals),
                "targets": dict(totals),
            }
        ],
        "totals": dict(totals),
    }


def _insert_catalog_food(
    conn,
    food_id: str,
    name: str,
    arabic_name: str,
    nutrients_json: str,
    staple_roles_json: str,
    *,
    portion_label: str | None = None,
    portion_grams: float | None = None,
    staple_order: int = 1,
):
    conn.execute(
        "INSERT OR REPLACE INTO foods ("
        " id, name, source_name, arabic_name, nutrients_json, portions_json,"
        " aliases_en_json, aliases_ar_json, staple_roles_json, hidden, reviewed,"
        " portion_label, portion_grams, category, vegetarian, allergens_json,"
        " allergens_reviewed, staple_order)"
        " VALUES (?, ?, ?, ?, ?, '[]', '[]', '[]', ?, 0, 1, ?, ?, 'Food', 0, '[]', 1, ?)",
        (
            food_id,
            name,
            name,
            arabic_name,
            nutrients_json,
            staple_roles_json,
            portion_label,
            portion_grams,
            staple_order,
        ),
    )


def _save_plan_with_variants(
    ledger,
    *,
    training_foods: list[dict],
    rest_foods: list[dict] | None = None,
    author: str = "Player",
    created_at: str | None = None,
    enabled: bool = True,
    generation_requests: dict | None = None,
):
    rest = rest_foods if rest_foods is not None else training_foods
    payload = {
        "enabled": enabled,
        "variants": {
            "training_day": _make_variant(training_foods),
            "rest_day": _make_variant(rest),
        },
        "targets_changed": False,
        **({"generation_requests": generation_requests} if generation_requests is not None else {}),
    }
    targets = {
        "training_day": {"calories": 2200, "protein_g": 150, "carbs_g": 240, "fat_g": 65},
        "rest_day": {"calories": 1900, "protein_g": 150, "carbs_g": 170, "fat_g": 65},
    }
    version_id = ledger.save_nutrition_plan(
        NutritionPlanVersion(
            goal="maintain",
            reason={"code": "default"},
            intensity=None,
            daily_activity="mostly_sitting",
            targets=targets,
            author=author,
            provenance="coach" if author == "Coach" else "player_consented",
            meals=payload,
            created_at=created_at,
        )
    )
    ledger.conn.commit()
    return version_id


# ---------------------------------------------------------------------------
# 1. Buying data validation & Staple coverage
# ---------------------------------------------------------------------------


def test_every_reviewed_visible_staple_has_a_buying_row():
    buying = load_food_buying()
    curation_path = REPO_ROOT / "data" / "food_curation.csv"
    missing = []
    with curation_path.open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            reviewed = (row.get("reviewed") or "").strip().lower() == "true"
            hidden = (row.get("hidden") or "").strip().lower() == "true"
            roles = (row.get("staple_roles") or "").strip()
            if reviewed and not hidden and roles:
                food_id = (row.get("id") or "").strip()
                if food_id not in buying:
                    missing.append(food_id)
    assert missing == [], f"Reviewed visible Staple foods missing from data/food_buying.csv: {missing}"


@pytest.mark.parametrize(
    ("bad_rows", "match"),
    [
        (
            [
                {
                    "food_id": "1",
                    "buy_name_en": "X",
                    "buy_name_ar": "س",
                    "category": "snacks",
                    "buy_unit": "kg",
                    "bought_per_plan_gram": "1",
                }
            ],
            "category",
        ),
        (
            [
                {
                    "food_id": "1",
                    "buy_name_en": "X",
                    "buy_name_ar": "س",
                    "category": "meat",
                    "buy_unit": "box",
                    "bought_per_plan_gram": "1",
                }
            ],
            "buy_unit",
        ),
        (
            [
                {
                    "food_id": "1",
                    "buy_name_en": "X",
                    "buy_name_ar": "س",
                    "category": "meat",
                    "buy_unit": "kg",
                    "bought_per_plan_gram": "0",
                }
            ],
            "bought_per_plan_gram",
        ),
        (
            [
                {
                    "food_id": "1",
                    "buy_name_en": "X",
                    "buy_name_ar": "س",
                    "category": "meat",
                    "buy_unit": "kg",
                    "bought_per_plan_gram": "nan",
                }
            ],
            "bought_per_plan_gram",
        ),
        (
            [
                {
                    "food_id": "1",
                    "buy_name_en": "X",
                    "buy_name_ar": "س",
                    "category": "meat",
                    "buy_unit": "kg",
                    "bought_per_plan_gram": "1",
                },
                {
                    "food_id": "1",
                    "buy_name_en": "Y",
                    "buy_name_ar": "ص",
                    "category": "meat",
                    "buy_unit": "kg",
                    "bought_per_plan_gram": "1",
                },
            ],
            "duplicate",
        ),
        (
            [
                {
                    "food_id": "1",
                    "buy_name_en": "X",
                    "buy_name_ar": "",
                    "category": "meat",
                    "buy_unit": "kg",
                    "bought_per_plan_gram": "1",
                }
            ],
            "buy_name_ar",
        ),
        (
            [
                {
                    "food_id": "1",
                    "buy_name_en": "Same",
                    "buy_name_ar": "نفسه",
                    "category": "meat",
                    "buy_unit": "kg",
                    "bought_per_plan_gram": "1",
                },
                {
                    "food_id": "2",
                    "buy_name_en": "Same",
                    "buy_name_ar": "مختلف",
                    "category": "meat",
                    "buy_unit": "kg",
                    "bought_per_plan_gram": "1",
                },
            ],
            "disagrees",
        ),
    ],
)
def test_buying_csv_validation_rejects_bad_rows(tmp_path, bad_rows, match):
    path = tmp_path / "bad_buying.csv"
    fields = ["food_id", "buy_name_en", "buy_name_ar", "category", "buy_unit", "bought_per_plan_gram"]
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(bad_rows)
    with pytest.raises(ValueError, match=match):
        validate_food_buying(path)


# ---------------------------------------------------------------------------
# 2. Total equals weekly_food_cost; day switch & Today's swap change only today
# ---------------------------------------------------------------------------


def test_total_equals_weekly_food_cost_and_is_read_only(meals_api):
    client, db, headers, _today = meals_api
    ledger_id = _ledger_id(db)
    _set_schedule(db, ledger_id, [1, 3, 5])
    _seed_prices(
        db,
        [
            ("protein", 200.0, "kg"),
            ("alternative", 80.0, "kg"),
            ("carb", 40.0, "kg"),
            ("fat", 100.0, "unit"),
        ],
    )
    _enable(client, headers)

    with db.open_ledger(ledger_id) as ledger:
        plans_before = ledger.conn.execute(
            "SELECT COUNT(*) FROM nutrition_plan_versions"
        ).fetchone()[0]

    weekly = client.get("/nutrition/weekly-cost", headers=headers).json()
    slist = client.get("/nutrition/shopping-list", headers=headers).json()

    assert weekly["state"] == "ready"
    assert slist["state"] == "ready"
    priced_line_count = sum(len(day["lines"]) for day in weekly["day_costs"].values())
    assert abs(slist["total_egp"] - weekly["weekly"]) <= 0.05 * max(1, priced_line_count)

    with db.open_ledger(ledger_id) as ledger:
        plans_after = ledger.conn.execute(
            "SELECT COUNT(*) FROM nutrition_plan_versions"
        ).fetchone()[0]
    assert plans_after == plans_before


def test_two_reads_generate_unsaved_plan_meals_at_most_once_per_day_type(meals_api, monkeypatch):
    from database.ledger import nutrition_meals

    client, db, headers, _today = meals_api
    ledger_id = _ledger_id(db)
    _set_schedule(db, ledger_id, [1, 3, 5])
    _seed_prices(
        db,
        [
            ("protein", 200.0, "kg"),
            ("alternative", 80.0, "kg"),
            ("carb", 40.0, "kg"),
            ("fat", 100.0, "unit"),
        ],
    )

    # Save a new plan version with pinned generation_requests and no saved variants
    with db.open_ledger(ledger_id) as ledger:
        ledger.set_nutrition_meal_preference(True)
        active = dict(ledger.get_active_nutrition_plan())
        targets = json.loads(active["targets_json"])
        pinned = nutrition_meals.generate_variants(ledger, targets, {})
        assert pinned["variants"] == {}
        ledger.save_nutrition_plan(
            NutritionPlanVersion(
                goal=active["goal"],
                reason=json.loads(active["goal_reason_data_json"]),
                intensity=active["intensity"],
                daily_activity=active["daily_activity"],
                targets=targets,
                author=active["author"],
                provenance=active["provenance"],
                meals=pinned,
            )
        )
        ledger.conn.execute("DELETE FROM nutrition_meal_generation_cache")
        ledger.conn.commit()
        plans_before = ledger.conn.execute(
            "SELECT COUNT(*) FROM nutrition_plan_versions"
        ).fetchone()[0]

    calls: list[bool] = []
    real_generate = nutrition_meals.generate_meals_bounded

    def counting_generate(request, key):
        calls.append(request.training_day)
        return real_generate(request, key)

    monkeypatch.setattr(nutrition_meals, "generate_meals_bounded", counting_generate)

    first = client.get("/nutrition/shopping-list", headers=headers)
    second = client.get("/nutrition/shopping-list", headers=headers)
    assert first.status_code == 200 and first.json()["state"] == "ready"
    assert second.status_code == 200 and second.json()["state"] == "ready"

    # At most once per day type (training_day and rest_day) across both reads
    assert len(calls) <= 2
    assert calls.count(True) <= 1
    assert calls.count(False) <= 1

    # The plan itself is still never written
    with db.open_ledger(ledger_id) as ledger:
        plans_after = ledger.conn.execute(
            "SELECT COUNT(*) FROM nutrition_plan_versions"
        ).fetchone()[0]
    assert plans_after == plans_before


def test_day_switch_and_today_swap_change_only_today_and_undo_restores_total(meals_api):
    client, db, headers, today = meals_api
    ledger_id = _ledger_id(db)
    _set_schedule(db, ledger_id, [today.isoweekday()])
    _seed_prices(
        db,
        [
            ("protein", 200.0, "kg"),
            ("alternative", 20.0, "kg"),
            ("carb", 40.0, "kg"),
            ("fat", 100.0, "unit"),
        ],
    )
    plan = _enable(client, headers)

    base = client.get("/nutrition/shopping-list", headers=headers).json()
    base_total = base["total_egp"]
    assert base["today_changes"]["day_type_switched"] is False
    assert base["today_changes"]["swaps"] == []

    # Today's swap on breakfast protein (protein 200 EGP/kg -> alternative 20 EGP/kg)
    swapped = client.post(
        "/nutrition/meals/swap",
        headers=headers,
        json={
            "plan_version_id": plan["plan_version_id"],
            "day_type": plan["day_type"],
            "slot": "breakfast",
            "role": "protein",
            "food_id": "alternative",
            "scope": "today",
            "entry_date": today.isoformat(),
        },
    )
    assert swapped.status_code == 201, swapped.text
    after_swap = client.get("/nutrition/shopping-list", headers=headers).json()
    assert after_swap["total_egp"] < base_total
    assert len(after_swap["today_changes"]["swaps"]) == 1
    assert after_swap["today_changes"]["swaps"][0]["original_food_id"] == "protein"
    assert after_swap["today_changes"]["swaps"][0]["new_food_id"] == "alternative"

    # Undo today's swap restores the exact total
    undone = client.delete(
        "/nutrition/meals/swap",
        headers=headers,
        params={
            "entry_date": today.isoformat(),
            "day_type": plan["day_type"],
            "slot": "breakfast",
            "role": "protein",
        },
    )
    assert undone.status_code == 200, undone.text
    restored = client.get("/nutrition/shopping-list", headers=headers).json()
    assert restored["total_egp"] == base_total
    assert restored["today_changes"]["swaps"] == []

    # Switch today's day type (training_day -> rest_day)
    other_day = "rest_day" if plan["day_type"] == "training_day" else "training_day"
    switched = client.put(
        "/nutrition/day-type",
        headers=headers,
        json={"date": today.isoformat(), "day_type": other_day},
    )
    assert switched.status_code == 200, switched.text
    after_switch = client.get("/nutrition/shopping-list", headers=headers).json()
    assert after_switch["today_changes"]["day_type_switched"] is True
    assert after_switch["today_changes"]["day_type"] == other_day

    # Undo day switch restores total
    cleared = client.delete(
        "/nutrition/day-type",
        headers=headers,
        params={"date": today.isoformat()},
    )
    assert cleared.status_code == 200, cleared.text
    restored_switch = client.get("/nutrition/shopping-list", headers=headers).json()
    assert restored_switch["total_egp"] == base_total
    assert restored_switch["today_changes"]["day_type_switched"] is False


# ---------------------------------------------------------------------------
# 3. Rice, chicken, blank factor, unpriced, eggs, portions, bought vs plan price
# ---------------------------------------------------------------------------


def test_rice_chicken_eggs_blank_factor_unpriced_and_portions(meals_api):
    client, db, headers, today = meals_api
    ledger_id = _ledger_id(db)
    _set_schedule(db, ledger_id, [1, 2, 3, 4, 5, 6, 7])

    # Prices are per PLAN gram (kg or unit):
    # - 169753 white rice (cooked): factor 0.357094, plan price 12.50 EGP/kg (= 35 EGP/kg dry)
    # - 2705956 chicken breast (cooked): factor 1.388889, plan price 263.89 EGP/kg (= 190 EGP/kg raw)
    # - 2707154 hard-boiled egg: factor 0.02, plan price 4.25 EGP/unit (50g portion)
    # - 172187 scrambled egg: factor 0.021978, plan price 93.41 EGP/kg
    # - 2705955 roasted chicken breast with skin: blank factor, priced 250 EGP/kg
    # - 2707730 whole-wheat pita: factor 1, reviewed portion 60g ("pita loaf"), priced 25 EGP/kg
    # - 169704 brown rice: unpriced
    _seed_prices(
        db,
        [
            ("169753", 12.50, "kg"),
            ("2705956", 263.89, "kg"),
            ("2707154", 4.25, "unit"),
            ("172187", 93.41, "kg"),
            ("2705955", 250.0, "kg"),
            ("2707730", 25.0, "kg"),
        ],
    )
    foods = [
        {"id": "169753", "name": "White rice, cooked", "arabic_name": "رز أبيض", "grams": 200.0},
        {"id": "2705956", "name": "Chicken breast, roasted", "arabic_name": "صدر دجاج", "grams": 150.0},
        {
            "id": "2707154",
            "name": "Hard-boiled egg",
            "arabic_name": "بيض مسلوق",
            "grams": 100.0,
            "portion_label": "large egg",
            "portion_grams": 50.0,
        },
        {"id": "172187", "name": "Scrambled egg", "arabic_name": "بيض مخفوق", "grams": 50.0},
        {"id": "2705955", "name": "Roasted chicken breast with skin", "arabic_name": "صدر دجاج بالجلد", "grams": 100.0},
        {
            "id": "2707730",
            "name": "Whole-wheat pita",
            "arabic_name": "خبز قمح كامل",
            "grams": 120.0,
            "portion_label": "pita",
            "portion_grams": 60.0,
        },
        {"id": "169704", "name": "Brown rice, cooked", "arabic_name": "رز بني", "grams": 100.0},
    ]
    with db.open_ledger(ledger_id) as ledger:
        ledger.set_nutrition_meal_preference(True)
        _save_plan_with_variants(ledger, training_foods=foods)

    resp = client.get("/nutrition/shopping-list", headers=headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["state"] == "ready"

    # Category ordering: meat, eggs, grains, ...
    cat_names = [group["category"] for group in data["categories"]]
    expected_order = [c for c in BUYING_CATEGORIES if c in cat_names]
    assert cat_names == expected_order

    by_key = {item["key"]: item for item in data["items"]}

    # Rice: 7 * 200 = 1400g plan; dry amount = 1400 * 0.357094 = 499.93g; cost = 7 * (0.2 * 12.50) = 17.50
    rice = by_key["buy:White rice, dry"]
    assert rice["amount_basis"] == "bought"
    assert rice["unit"] == "g"
    assert rice["plan_grams"] == 1400.0
    assert rice["amount"] == round(1400.0 * 0.357094, 2)
    assert rice["cost_egp"] == 17.50
    assert rice["price_label"] == "MAYOS list"

    # Chicken breast: 7 * 150 = 1050g plan; raw amount = 1050 * 1.388889 = 1458.33g;
    # cost = 7 * round(0.15 * 263.89, 2) = 7 * 39.58 = 277.06
    chicken = by_key["buy:Chicken breast fillet, raw"]
    assert chicken["amount_basis"] == "bought"
    assert chicken["unit"] == "g"
    assert chicken["plan_grams"] == 1050.0
    assert chicken["amount"] == round(1050.0 * 1.388889, 2)
    assert chicken["cost_egp"] == round(7 * round(0.15 * 263.89, 2), 2)

    # Eggs merged (per-unit 2707154 + per-kg 172187):
    # raw eggs = 7 * (100 * 0.02 + 50 * 0.021978) = 7 * 3.0989 = 21.6923 -> ceil = 22 eggs
    eggs = by_key["buy:Eggs"]
    assert eggs["unit"] == "egg"
    assert eggs["amount_basis"] == "bought"
    assert eggs["amount"] == math.ceil(7 * (100.0 * 0.02 + 50.0 * 0.021978))
    assert eggs["food_ids"] == ["172187", "2707154"]
    expected_egg_cost = round(7 * (round(100 / 50 * 4.25, 2) + round(50 / 1000 * 93.41, 2)), 2)
    assert eggs["cost_egp"] == expected_egg_cost

    # Blank factor: shown in plan grams, amount_basis="plan"
    blank_chicken = by_key["buy:Roasted chicken breast with skin"]
    assert blank_chicken["amount_basis"] == "plan"
    assert blank_chicken["amount"] == 700.0
    assert blank_chicken["plan_grams"] == 700.0

    # Factor == 1 with reviewed portion returns portion_label and portion_grams
    pita = by_key["buy:Whole-wheat pita"]
    assert pita["portion_label"] == "pita"
    assert pita["portion_grams"] == 60.0

    # Unpriced food goes in unpriced_items, cost_egp is None, counted in unpriced_count
    assert data["unpriced_count"] == 1
    assert [it["key"] for it in data["unpriced_items"]] == ["buy:Brown rice, dry"]
    assert data["unpriced_items"][0]["cost_egp"] is None
    assert data["unpriced_items"][0]["price_label"] is None


def test_merged_item_with_one_unpriced_food_has_null_cost(meals_api):
    client, db, headers, _today = meals_api
    ledger_id = _ledger_id(db)
    _set_schedule(db, ledger_id, [1, 2, 3, 4, 5, 6, 7])
    # Only 169753 is priced; 168930 shares buy_name_en "White rice, dry" and is unpriced.
    _seed_prices(db, [("169753", 12.50, "kg")])
    foods = [
        {"id": "169753", "name": "White rice, long", "grams": 100.0},
        {"id": "168930", "name": "White rice, short", "grams": 100.0},
    ]
    with db.open_ledger(ledger_id) as ledger:
        ledger.set_nutrition_meal_preference(True)
        _save_plan_with_variants(ledger, training_foods=foods)

    data = client.get("/nutrition/shopping-list", headers=headers).json()
    assert data["unpriced_count"] == 1
    assert data["categories"] == []
    item = data["unpriced_items"][0]
    assert item["key"] == "buy:White rice, dry"
    assert item["cost_egp"] is None
    assert item["price_label"] is None


def test_bought_price_override_group_save_delete_conversion_and_chat_lookup(meals_api):
    client, db, headers, _today = meals_api
    ledger_id = _ledger_id(db)
    _set_schedule(db, ledger_id, [1, 2, 3, 4, 5, 6, 7])

    # Blank-factor food rejects basis="bought" with 400
    rejected = client.put(
        "/nutrition/food-prices/2705955",
        headers=headers,
        json={"price_egp": 200.0, "basis": "bought"},
    )
    assert rejected.status_code == 400

    # Unknown food rejects basis="bought" with 400
    rejected_unknown = client.put(
        "/nutrition/food-prices/protein",
        headers=headers,
        json={"price_egp": 200.0, "basis": "bought"},
    )
    assert rejected_unknown.status_code == 400

    # Older app PUT without basis keeps plan behavior and sets needs_basis_check
    old_put = client.put(
        "/nutrition/food-prices/2705956",
        headers=headers,
        json={"price_egp": 263.89, "unit": "kg"},
    )
    assert old_put.status_code == 200
    assert old_put.json()["basis"] == "plan"

    listed = client.get("/nutrition/food-prices", headers=headers).json()["prices"]
    chicken_row = next(p for p in listed if p["food_id"] == "2705956")
    assert chicken_row["basis"] == "plan"
    assert chicken_row["buy_name_en"] == "Chicken breast fillet, raw"
    assert chicken_row["buy_name_ar"] == "صدور فراخ مخلية نية"
    assert chicken_row["buy_unit"] == "kg"
    assert chicken_row["bought_per_plan_gram"] == pytest.approx(1.388889)
    assert chicken_row["needs_basis_check"] is True

    # Set up plan with chicken breast and compare plan price vs equivalent bought price
    foods = [{"id": "2705956", "name": "Chicken breast, roasted", "grams": 200.0}]
    with db.open_ledger(ledger_id) as ledger:
        ledger.set_nutrition_meal_preference(True)
        _save_plan_with_variants(ledger, training_foods=foods)

    plan_cost = client.get("/nutrition/shopping-list", headers=headers).json()
    assert plan_cost["items"][0]["needs_basis_check"] is True
    plan_total = plan_cost["total_egp"]

    # Save bought price 190 EGP/kg raw (190 * 1.388889 = 263.88891 EGP/kg plan)
    bought_put = client.put(
        "/nutrition/food-prices/2705956",
        headers=headers,
        json={"price_egp": 190.0, "basis": "bought"},
    )
    assert bought_put.status_code == 200
    assert bought_put.json()["basis"] == "bought"
    assert bought_put.json()["unit"] == "kg"

    # Saved for every food sharing "Chicken breast fillet, raw"
    chicken_group = set(food_ids_for_buy_name("Chicken breast fillet, raw"))
    assert len(chicken_group) >= 2
    listed_after = client.get("/nutrition/food-prices", headers=headers).json()["prices"]
    saved_ids = {p["food_id"] for p in listed_after if p["basis"] == "bought"}
    assert chicken_group.issubset(saved_ids)
    assert all(
        p["needs_basis_check"] is False
        for p in listed_after
        if p["food_id"] in chicken_group
    )

    # Same bought price gives the same cost as the equal plan price
    bought_cost = client.get("/nutrition/shopping-list", headers=headers).json()
    assert bought_cost["items"][0]["needs_basis_check"] is False
    assert abs(bought_cost["total_egp"] - plan_total) <= 0.02

    # Bought price reaches weekly_food_cost and budget_preview (cheaper plan) converted
    with db.open_ledger(ledger_id) as ledger:
        resolved = food_budget.resolved_prices(ledger, db, ["2705956"])["2705956"]
        assert resolved["basis"] == "bought"
        assert resolved["bought_price_egp"] == 190.0
        assert resolved["unit"] == "kg"
        assert resolved["price_egp"] == round(190.0 * 1.388889, 2) == 263.89
        assert resolved["needs_basis_check"] is False
        # Build a plan with generation_requests so weekly_food_cost & budget_preview run
        weekly_with_bought = food_budget.weekly_food_cost(
            ledger,
            db,
            active=dict(ledger.get_active_nutrition_plan()),
            payload={
                "enabled": True,
                "generation_requests": {"training_day": {}, "rest_day": {}},
                "variants": {
                    "training_day": _make_variant(foods),
                    "rest_day": _make_variant(foods),
                },
            },
        )
        assert weekly_with_bought["state"] == "ready"
        assert abs(weekly_with_bought["weekly"] - bought_cost["total_egp"]) <= 0.02
        # Add a cheaper alternative staple and verify budget_preview uses the converted bought price
        with db.catalog_locked() as conn:
            _insert_catalog_food(
                conn,
                "2705956",
                "Chicken breast",
                "صدور فراخ",
                '{"energy_kcal":165,"protein_g":31,"carbohydrate_g":0,"fat_g":3.6}',
                '["protein"]',
                staple_order=1,
            )
            _insert_catalog_food(
                conn,
                "2706165",
                "Chicken gizzards",
                "قوانص فراخ",
                '{"energy_kcal":154,"protein_g":30,"carbohydrate_g":0,"fat_g":2.7}',
                '["protein"]',
                staple_order=2,
            )
            conn.commit()
        _seed_prices(db, [("2706165", 118.18, "kg")])
        _save_plan_with_variants(
            ledger,
            training_foods=[
                {
                    "id": "2705956",
                    "name": "Chicken breast",
                    "grams": 200.0,
                    "role": "protein",
                    "energy_kcal": 330.0,
                    "protein_g": 62.0,
                    "carbohydrate_g": 0.0,
                    "fat_g": 7.2,
                }
            ],
            generation_requests={"training_day": {}, "rest_day": {}},
        )
        preview = food_budget.budget_preview(ledger, db)
        assert preview["state"] in ("ready", "unchanged")
        before_weekly = (
            preview["before"]["weekly"]
            if preview["state"] == "ready"
            else preview["weekly"]
        )
        assert before_weekly == pytest.approx(weekly_with_bought["weekly"], abs=0.02)
        if preview["state"] == "ready":
            assert preview["after"]["weekly"] < before_weekly

    # Chat lookup_food_price reports the typed bought price and "per kg, as you buy it"
    with db.open_ledger(ledger_id) as ledger:
        lookup = food_budget.lookup_food_price("Chicken breast", ledger=ledger, store=db)
    assert lookup["status"] == "ok"
    first = lookup["prices"][0]
    assert first["price_egp"] == 190.0
    assert first["basis"] == "bought"
    assert first["price_for"] == "per kg, as you buy it"

    # Eggs bought price uses unit="unit" and saves across all egg food ids
    egg_put = client.put(
        "/nutrition/food-prices/2707154",
        headers=headers,
        json={"price_egp": 5.0, "basis": "bought"},
    )
    assert egg_put.status_code == 200
    assert egg_put.json()["unit"] == "unit"
    egg_group = set(food_ids_for_buy_name("Eggs"))
    with db.open_ledger(ledger_id) as ledger:
        egg_prices = food_budget.resolved_prices(ledger, db, list(egg_group))
        for fid in egg_group:
            entry = get_food_buying(fid)
            assert egg_prices[fid]["unit"] == "kg"
            assert egg_prices[fid]["price_egp"] == round(5.0 * entry.bought_per_plan_gram * 1000.0, 2)

    # Deleting a bought price removes it from all foods in the buy group
    deleted = client.delete("/nutrition/food-prices/2705956", headers=headers)
    assert deleted.status_code == 200
    with db.open_ledger(ledger_id) as ledger:
        remaining_ids = {p["food_id"] for p in ledger.list_food_price_overrides()}
    assert remaining_ids.isdisjoint(chicken_group)


# ---------------------------------------------------------------------------
# 4. Ticks: persistence, +1 g / +1 egg untick, smaller stays ticked, start clears
# ---------------------------------------------------------------------------


def test_ticks_persist_untick_on_increase_stay_on_decrease_and_clear_on_start(meals_api):
    client, db, headers, today = meals_api
    ledger_id = _ledger_id(db)
    _set_schedule(db, ledger_id, [1, 2, 3, 4, 5, 6, 7])
    _seed_prices(db, [("2705956", 263.89, "kg"), ("2707154", 4.25, "unit")])
    foods = [
        {"id": "2705956", "name": "Chicken breast", "grams": 100.0},
        {"id": "2707154", "name": "Hard-boiled egg", "grams": 100.0, "portion_label": "large egg", "portion_grams": 50.0},
    ]
    with db.open_ledger(ledger_id) as ledger:
        ledger.set_nutrition_meal_preference(True)
        _save_plan_with_variants(ledger, training_foods=foods)

    initial = client.get("/nutrition/shopping-list", headers=headers).json()
    assert all(not it["ticked"] for it in initial["items"])

    # Unknown item key returns 404
    missing = client.put(
        "/nutrition/shopping-list/items",
        headers=headers,
        json={"key": "buy:Nonexistent", "ticked": True},
    )
    assert missing.status_code == 404

    # Tick both items
    t1 = client.put(
        "/nutrition/shopping-list/items",
        headers=headers,
        json={"key": "buy:Chicken breast fillet, raw", "ticked": True},
    )
    assert t1.status_code == 200
    t2 = client.put(
        "/nutrition/shopping-list/items",
        headers=headers,
        json={"key": "buy:Eggs", "ticked": True},
    )
    assert t2.status_code == 200

    # Re-reading (new ledger handle) keeps ticks
    reread = client.get("/nutrition/shopping-list", headers=headers).json()
    assert all(it["ticked"] for it in reread["items"])

    # Lower amount stays ticked
    smaller_foods = [
        {"id": "2705956", "name": "Chicken breast", "grams": 80.0},
        {"id": "2707154", "name": "Hard-boiled egg", "grams": 50.0, "portion_label": "large egg", "portion_grams": 50.0},
    ]
    with db.open_ledger(ledger_id) as ledger:
        _save_plan_with_variants(ledger, training_foods=smaller_foods)
    after_smaller = client.get("/nutrition/shopping-list", headers=headers).json()
    assert all(it["ticked"] for it in after_smaller["items"])

    # Higher amount (+1 g or any more eggs) unticks
    larger_foods = [
        {"id": "2705956", "name": "Chicken breast", "grams": 102.0},
        {"id": "2707154", "name": "Hard-boiled egg", "grams": 150.0, "portion_label": "large egg", "portion_grams": 50.0},
    ]
    with db.open_ledger(ledger_id) as ledger:
        _save_plan_with_variants(ledger, training_foods=larger_foods)
    after_larger = client.get("/nutrition/shopping-list", headers=headers).json()
    assert all(not it["ticked"] for it in after_larger["items"])

    # A tick for an item no longer on the list is ignored, not deleted
    with db.open_ledger(ledger_id) as ledger:
        ledger.set_shopping_list_tick("buy:Bananas", 500.0)
    _ = client.get("/nutrition/shopping-list", headers=headers).json()
    with db.open_ledger(ledger_id) as ledger:
        assert "buy:Bananas" in ledger.list_shopping_list_ticks()

    # Start new list clears all ticks
    restarted = client.post("/nutrition/shopping-list/start", headers=headers)
    assert restarted.status_code == 200
    assert restarted.json()["start_date"] == today.isoformat()
    with db.open_ledger(ledger_id) as ledger:
        assert ledger.list_shopping_list_ticks() == {}


def test_preview_never_starts_restarts_clears_ticks_or_counts_activity(meals_api, monkeypatch):
    client, db, headers, _today = meals_api
    ledger_id = _ledger_id(db)
    account_id = db.get_active_account_by_username("meal-player")["account_id"]
    _set_schedule(db, ledger_id, [1, 2, 3, 4, 5, 6, 7])
    _seed_prices(db, [("2705956", 263.89, "kg")])
    with db.open_ledger(ledger_id) as ledger:
        ledger.set_nutrition_meal_preference(True)
        _save_plan_with_variants(
            ledger,
            training_foods=[{"id": "2705956", "name": "Chicken breast", "grams": 150.0}],
            created_at="2026-12-01T00:00:00+00:00",
        )

    day1 = date(2026, 12, 10)
    monkeypatch.setattr(nutrition_router, "player_local_date", lambda ledger, lid: day1)

    # 1) No current list: preview shows 7 days from today, nothing ticked, does NOT create a list
    preview_empty = client.get("/nutrition/shopping-list?preview=true", headers=headers)
    assert preview_empty.status_code == 200
    body = preview_empty.json()
    assert body["state"] == "ready"
    assert body["start_date"] == "2026-12-10"
    assert body["end_date"] == "2026-12-16"
    assert all(not it["ticked"] for it in body["items"])
    with db.open_ledger(ledger_id) as ledger:
        assert ledger.get_shopping_list() is None

    # Preview did NOT record shopping_list_opened activity
    client.app.state.account_activity.flush(db)
    with db.catalog_locked() as conn:
        opened_count = conn.execute(
            "SELECT COALESCE(SUM(count), 0) FROM account_daily_activity "
            "WHERE account_id = ? AND activity = 'shopping_list_opened'",
            (account_id,),
        ).fetchone()[0]
    assert opened_count == 0

    # 2) Opening the real list starts it and counts shopping_list_opened
    opened = client.get("/nutrition/shopping-list", headers=headers)
    assert opened.status_code == 200
    client.app.state.account_activity.flush(db)
    with db.catalog_locked() as conn:
        opened_count = conn.execute(
            "SELECT COALESCE(SUM(count), 0) FROM account_daily_activity "
            "WHERE account_id = ? AND activity = 'shopping_list_opened'",
            (account_id,),
        ).fetchone()[0]
    assert opened_count == 1

    # Tick an item; preview on an active list reflects the tick and still skips activity
    client.put(
        "/nutrition/shopping-list/items",
        headers=headers,
        json={"key": "buy:Chicken breast fillet, raw", "ticked": True},
    )
    preview_active = client.get("/nutrition/shopping-list?preview=true", headers=headers).json()
    assert preview_active["start_date"] == "2026-12-10"
    assert preview_active["items"][0]["ticked"] is True

    # 3) On day 8 (expired list): preview shows 7 unticked days from today,
    #    does NOT restart the stored list and does NOT clear stored ticks
    day8 = date(2026, 12, 17)
    monkeypatch.setattr(nutrition_router, "player_local_date", lambda ledger, lid: day8)
    preview_expired = client.get("/nutrition/shopping-list?preview=true", headers=headers).json()
    assert preview_expired["start_date"] == "2026-12-17"
    assert preview_expired["end_date"] == "2026-12-23"
    assert all(not it["ticked"] for it in preview_expired["items"])
    with db.open_ledger(ledger_id) as ledger:
        assert ledger.get_shopping_list()["start_date"] == "2026-12-10"
        assert "buy:Chicken breast fillet, raw" in ledger.list_shopping_list_ticks()

    client.app.state.account_activity.flush(db)
    with db.catalog_locked() as conn:
        opened_count_after = conn.execute(
            "SELECT COALESCE(SUM(count), 0) FROM account_daily_activity "
            "WHERE account_id = ? AND activity = 'shopping_list_opened'",
            (account_id,),
        ).fetchone()[0]
    assert opened_count_after == 1


def test_ensure_shopping_list_started_does_not_overwrite_concurrent_start_or_ticks(meals_api):
    _client, db, _headers, today = meals_api
    ledger_id = _ledger_id(db)
    with db.open_ledger(ledger_id) as ledger:
        first = ledger.ensure_shopping_list_started(today)
        ledger.set_shopping_list_tick("buy:Eggs", 12.0)

        # A second concurrent autostart sees the active list inside the immediate tx
        # and keeps both the list and the tick made in between.
        second = ledger.ensure_shopping_list_started(today)
        assert second == first
        assert "buy:Eggs" in ledger.list_shopping_list_ticks()

        # Explicit "Start new list" always restarts and clears ticks.
        ledger.start_shopping_list(today)
        assert ledger.list_shopping_list_ticks() == {}


# ---------------------------------------------------------------------------
# 5. Timezone (Africa/Cairo midnight), Day 7 vs Day 8, schedules, plan change
# ---------------------------------------------------------------------------


def test_cairo_midnight_and_day_7_vs_day_8_rollover(meals_api, monkeypatch):
    client, db, headers, _today = meals_api
    ledger_id = _ledger_id(db)
    _set_schedule(db, ledger_id, [1, 3, 5], timezone="Africa/Cairo")
    _seed_prices(db, [("2705956", 263.89, "kg")])
    with db.open_ledger(ledger_id) as ledger:
        ledger.set_nutrition_meal_preference(True)
        _save_plan_with_variants(
            ledger,
            training_foods=[{"id": "2705956", "name": "Chicken breast", "grams": 150.0}],
            created_at="2026-12-01T00:00:00+00:00",
        )

    # 2026-12-20T22:30:00Z is 2026-12-21 00:30 in Africa/Cairo (UTC+2)
    cairo_moment = datetime(2026, 12, 20, 22, 30, tzinfo=UTC)
    monkeypatch.setattr(
        nutrition_router,
        "player_local_date",
        lambda ledger, lid: real_player_local_date(ledger, lid, now=cairo_moment),
    )
    first = client.get("/nutrition/shopping-list", headers=headers).json()
    assert first["start_date"] == "2026-12-21"
    assert first["end_date"] == "2026-12-27"

    client.put(
        "/nutrition/shopping-list/items",
        headers=headers,
        json={"key": "buy:Chicken breast fillet, raw", "ticked": True},
    )

    # Day 7 (2026-12-27): list stays fixed, ticks remain
    day7 = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
    monkeypatch.setattr(
        nutrition_router,
        "player_local_date",
        lambda ledger, lid: real_player_local_date(ledger, lid, now=day7),
    )
    on_day7 = client.get("/nutrition/shopping-list", headers=headers).json()
    assert on_day7["start_date"] == "2026-12-21"
    assert on_day7["items"][0]["ticked"] is True

    # Day 8 (2026-12-28): 7 days are over, list auto-starts at 2026-12-28 and clears ticks
    day8 = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
    monkeypatch.setattr(
        nutrition_router,
        "player_local_date",
        lambda ledger, lid: real_player_local_date(ledger, lid, now=day8),
    )
    on_day8 = client.get("/nutrition/shopping-list", headers=headers).json()
    assert on_day8["start_date"] == "2026-12-28"
    assert on_day8["end_date"] == "2027-01-03"
    assert on_day8["items"][0]["ticked"] is False


def test_no_schedule_midlist_schedule_change_and_midlist_plan_change(meals_api, monkeypatch):
    client, db, headers, _today = meals_api
    ledger_id = _ledger_id(db)
    _seed_prices(db, [("169753", 12.50, "kg"), ("2705956", 263.89, "kg")])

    # 1) No schedule set -> all 7 days are rest_day
    with db.open_ledger(ledger_id) as ledger:
        ledger.conn.execute("DELETE FROM training_schedules")
        ledger.conn.commit()
        ledger.set_nutrition_meal_preference(True)
        _save_plan_with_variants(
            ledger,
            training_foods=[{"id": "2705956", "name": "Chicken breast", "grams": 200.0}],
            rest_foods=[{"id": "169753", "name": "White rice", "grams": 100.0}],
            created_at="2026-12-01T00:00:00+00:00",
        )

    day1 = date(2026, 12, 14)  # Monday
    monkeypatch.setattr(nutrition_router, "player_local_date", lambda ledger, lid: day1)
    no_sched = client.get("/nutrition/shopping-list", headers=headers).json()
    assert no_sched["state"] == "ready"
    assert [it["key"] for it in no_sched["items"]] == ["buy:White rice, dry"]
    assert no_sched["items"][0]["plan_grams"] == 700.0

    # 2) Schedule change mid-list: Dec 14..16 have no training days; from Dec 17 every day is training
    _set_schedule(db, ledger_id, [], timezone="UTC", effective_from="2026-12-01")
    _set_schedule(db, ledger_id, [1, 2, 3, 4, 5, 6, 7], timezone="UTC", effective_from="2026-12-17")
    mid_sched = client.get("/nutrition/shopping-list", headers=headers).json()
    by_key = {it["key"]: it for it in mid_sched["items"]}
    # 3 rest days (Dec 14, 15, 16) + 4 training days (Dec 17, 18, 19, 20)
    assert by_key["buy:White rice, dry"]["plan_grams"] == 300.0
    assert by_key["buy:Chicken breast fillet, raw"]["plan_grams"] == 800.0

    # 3) Plan change mid-list: move today to Dec 16, save a new plan on Dec 16.
    # Past days (Dec 14, 15) keep the old plan (rest_foods = rice 100g/day = 200g).
    # Today + future (Dec 16 rest, Dec 17-20 training) use the new plan!
    day3 = date(2026, 12, 16)
    monkeypatch.setattr(nutrition_router, "player_local_date", lambda ledger, lid: day3)
    with db.open_ledger(ledger_id) as ledger:
        _save_plan_with_variants(
            ledger,
            training_foods=[{"id": "2705956", "name": "Chicken breast", "grams": 300.0}],
            rest_foods=[{"id": "169753", "name": "White rice", "grams": 150.0}],
            created_at="2026-12-16T08:00:00+00:00",
        )
    after_plan_change = client.get("/nutrition/shopping-list", headers=headers).json()
    by_key2 = {it["key"]: it for it in after_plan_change["items"]}
    # Dec 14 + Dec 15 (old plan rest: 100*2=200) + Dec 16 (new plan rest: 150) = 350g rice
    assert by_key2["buy:White rice, dry"]["plan_grams"] == 350.0
    # Dec 17-20 (new plan training: 300*4=1200) = 1200g chicken
    assert by_key2["buy:Chicken breast fillet, raw"]["plan_grams"] == 1200.0
    assert after_plan_change["missing_days"] == 0
    # Dec 14 and 15 differ from what the new plan has for a rest day (#1270).
    assert after_plan_change["earlier_plan_days"] == 2
    rice = by_key2["buy:White rice, dry"]
    assert after_plan_change["earlier_plan_egp"] == pytest.approx(rice["cost_egp"] * 200 / 350, abs=0.02)
    assert no_sched["earlier_plan_days"] == 0 and no_sched["earlier_plan_egp"] is None
    assert mid_sched["earlier_plan_days"] == 0

    # Saving the plan again with the same meals isn't an earlier plan for those days.
    day4 = date(2026, 12, 17)
    monkeypatch.setattr(nutrition_router, "player_local_date", lambda ledger, lid: day4)
    with db.open_ledger(ledger_id) as ledger:
        _save_plan_with_variants(
            ledger,
            training_foods=[{"id": "2705956", "name": "Chicken breast", "grams": 300.0}],
            rest_foods=[{"id": "169753", "name": "White rice", "grams": 150.0}],
            created_at="2026-12-17T08:00:00+00:00",
        )
    same_meals = client.get("/nutrition/shopping-list", headers=headers).json()
    assert same_meals["earlier_plan_days"] == 2  # Dec 14 and 15 only, not Dec 16
    assert same_meals["total_egp"] == after_plan_change["total_egp"]


def test_coach_plan_and_custom_food_and_missing_past_day(meals_api, monkeypatch):
    client, db, _headers, _today = meals_api
    # Fresh player with no earlier plan on Dec 10, then Coach publishes a plan on Dec 11
    reg = client.post(
        "/auth/register",
        json={
            "accept_privacy_policy": True,
            "trainee_id": "coach-shopping-player",
            "password": "correct-horse-1",
        },
    ).json()
    coach_headers = {"Authorization": f"Bearer {reg['access_token']}"}
    coach_ledger_id = db.get_active_account_by_username("coach-shopping-player")["ledger_id"]
    _set_schedule(db, coach_ledger_id, [1, 2, 3, 4, 5, 6, 7])
    _seed_prices(db, [("2705956", 263.89, "kg")])

    with db.open_ledger(coach_ledger_id) as ledger:
        ledger.start_shopping_list("2026-12-10")
        _save_plan_with_variants(
            ledger,
            training_foods=[
                {"id": "2705956", "name": "Chicken breast", "grams": 100.0},
                {"id": "personal:coach-shake", "name": "Coach Protein Shake", "grams": 250.0},
            ],
            author="Coach",
            created_at="2026-12-11T09:00:00+00:00",
        )

    monkeypatch.setattr(nutrition_router, "player_local_date", lambda ledger, lid: date(2026, 12, 11))
    data = client.get("/nutrition/shopping-list", headers=coach_headers).json()
    assert data["state"] == "ready"
    assert data["missing_days"] == 1  # Dec 10 had no saved plan
    by_key = {it["key"]: it for it in data["items"]}
    # 6 days (Dec 11..16)
    assert by_key["buy:Chicken breast fillet, raw"]["plan_grams"] == 600.0
    custom = by_key["food:personal:coach-shake"]
    assert custom["category"] == "other"
    assert custom["amount_basis"] == "plan"
    assert custom["amount"] == 1500.0
    assert custom["cost_egp"] is None


def test_states_blocked_no_plan_and_meals_off(meals_api):
    client, db, headers, _today = meals_api
    ledger_id = _ledger_id(db)

    # Fresh player with no Nutrition plan -> state "no_plan"
    reg = client.post(
        "/auth/register",
        json={
            "accept_privacy_policy": True,
            "trainee_id": "no-plan-shopping-player",
            "password": "correct-horse-1",
        },
    ).json()
    no_plan_headers = {"Authorization": f"Bearer {reg['access_token']}"}
    assert client.get("/nutrition/shopping-list", headers=no_plan_headers).json() == {"state": "no_plan"}

    # Meals disabled -> state "meals"
    assert client.get("/nutrition/shopping-list", headers=headers).json() == {"state": "meals"}

    # Enable meals -> ready
    _enable(client, headers)
    assert client.get("/nutrition/shopping-list", headers=headers).json()["state"] == "ready"

    # Doctor's protein number missing (saved kidney_failure without doctor limit) -> blocked
    with db.open_ledger(ledger_id) as ledger:
        ledger.upsert_health_condition(
            "kidney_failure", status="saved", step="failure_limit", doctor_protein_g=None
        )
    assert client.get("/nutrition/shopping-list", headers=headers).json() == {"state": "blocked"}

    # Doctor's protein number missing for liver_failure -> blocked
    with db.open_ledger(ledger_id) as ledger:
        ledger.delete_health_condition("kidney_failure")
        ledger.upsert_health_condition(
            "liver_failure", status="saved", step="failure_limit", doctor_protein_g=None
        )
    assert client.get("/nutrition/shopping-list", headers=headers).json() == {"state": "blocked"}

    # Doctor's protein number set below plan protein -> blocked
    with db.open_ledger(ledger_id) as ledger:
        ledger.delete_health_condition("liver_failure")
        ledger.upsert_health_condition(
            "kidney_failure", status="saved", step=None, doctor_protein_g=40
        )
    assert client.get("/nutrition/shopping-list", headers=headers).json() == {"state": "blocked"}

    # Clear condition, set positive health screening -> blocked
    with db.open_ledger(ledger_id) as ledger:
        ledger.delete_health_condition("kidney_failure")
        answers = json.dumps(
            {"pregnant_or_breastfeeding": True, "medical_condition": False, "eating_disorder": False}
        )
        ledger.conn.execute(
            "INSERT INTO nutrition_screening(id, answers_json, answered_at) VALUES(1, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET answers_json=excluded.answers_json, answered_at=excluded.answered_at",
            (answers, datetime.now(UTC).isoformat()),
        )
        ledger.conn.commit()
    assert client.get("/nutrition/shopping-list", headers=headers).json() == {"state": "blocked"}


# ---------------------------------------------------------------------------
# 6. Ledger migration v81 -> v82
# ---------------------------------------------------------------------------


def test_v81_to_v82_migration_preserves_prices_and_matches_fresh_schema(meals_api, tmp_path):
    _client, db, _headers, _today = meals_api
    ledger_id = _ledger_id(db)
    with db.open_ledger(ledger_id) as ledger:
        conn = ledger.conn

        fresh_schemas = {
            name: conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (name,)
            ).fetchone()[0]
            for name in ("food_price_overrides", "shopping_list", "shopping_list_ticks")
        }

        # Recreate v81 state: no shopping_list tables, food_price_overrides without basis
        conn.execute("DROP TABLE shopping_list")
        conn.execute("DROP TABLE shopping_list_ticks")
        conn.execute("DROP TABLE food_price_overrides")
        conn.execute(
            "CREATE TABLE food_price_overrides ("
            " food_id TEXT PRIMARY KEY,"
            " price_egp REAL NOT NULL CHECK (price_egp > 0),"
            " unit TEXT NOT NULL DEFAULT 'kg' CHECK (unit IN ('kg', 'unit')),"
            " updated_at TEXT NOT NULL"
            ")"
        )
        conn.execute(
            "INSERT INTO food_price_overrides (food_id, price_egp, unit, updated_at) "
            "VALUES ('2705956', 250.0, 'kg', '2026-12-01T00:00:00+00:00')"
        )
        set_ledger_schema_version(conn, 81)
        conn.commit()

        # Migrate twice to verify idempotence
        apply_lazy_migrations(conn, "shopping-v82", tmp_path / "ledgers", tmp_path / "backups")
        apply_lazy_migrations(conn, "shopping-v82", tmp_path / "ledgers", tmp_path / "backups")

        assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION == 86

        for name, expected_sql in fresh_schemas.items():
            actual_sql = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (name,)
            ).fetchone()[0]
            assert actual_sql == expected_sql, f"Schema mismatch for {name}"

        row = conn.execute(
            "SELECT food_id, price_egp, unit, basis FROM food_price_overrides WHERE food_id = '2705956'"
        ).fetchone()
        assert tuple(row) == ("2705956", 250.0, "kg", "plan")


# ---------------------------------------------------------------------------
# 7. GET /nutrition/food-prices/{food_id} (price sheet detail)
# ---------------------------------------------------------------------------


def test_food_price_detail_route_rice_eggs_blank_factor_no_price_and_404(meals_api):
    client, db, headers, _today = meals_api
    _seed_prices(
        db,
        [
            ("169753", 12.50, "kg"),     # White rice, dry (factor 0.357094 -> 35.00 EGP/kg bought)
            ("2707154", 4.25, "unit"),   # Hard-boiled egg (unit price stays 4.25)
            ("172187", 93.41, "kg"),     # Scrambled egg (per-kg -> 93.41 / 0.021978 / 1000 = 4.25)
            ("2705955", 250.0, "kg"),    # Roasted chicken breast with skin (blank factor)
        ],
    )

    # Save an old plan-basis price on rice to verify your_price + needs_basis_check
    client.put(
        "/nutrition/food-prices/169753",
        headers=headers,
        json={"price_egp": 30.0, "unit": "kg"},
    )

    # Rice
    rice = client.get("/nutrition/food-prices/169753", headers=headers)
    assert rice.status_code == 200, rice.text
    rice_body = rice.json()
    assert rice_body["food_id"] == "169753"
    assert rice_body["buy_name_en"] == "White rice, dry"
    assert rice_body["buy_name_ar"] == "رز أبيض ناشف"
    assert rice_body["category"] == "grains"
    assert rice_body["buy_unit"] == "kg"
    assert rice_body["bought_per_plan_gram"] == pytest.approx(0.357094)
    assert rice_body["your_price"] == {
        "price_egp": 30.0,
        "unit": "kg",
        "basis": "plan",
        "needs_basis_check": True,
    }
    assert rice_body["mayos_price"]["plan_price_egp"] == 12.50
    assert rice_body["mayos_price"]["unit"] == "kg"
    assert rice_body["mayos_price"]["bought_price_egp"] == 35.0
    assert rice_body["mayos_price"]["checked_on"] == TODAY_STR
    assert rice_body["mayos_price"]["stale"] is False

    # Eggs priced per unit (2707154)
    egg_unit = client.get("/nutrition/food-prices/2707154", headers=headers).json()
    assert egg_unit["category"] == "eggs"
    assert egg_unit["buy_unit"] == "egg"
    assert egg_unit["mayos_price"]["unit"] == "unit"
    assert egg_unit["mayos_price"]["bought_price_egp"] == 4.25
    assert egg_unit["your_price"] is None

    # Eggs priced per kg (172187): saved plan per-kg price never triggers needs_basis_check
    client.put(
        "/nutrition/food-prices/172187",
        headers=headers,
        json={"price_egp": 100.0, "unit": "kg"},
    )
    egg_kg = client.get("/nutrition/food-prices/172187", headers=headers).json()
    assert egg_kg["buy_unit"] == "egg"
    assert egg_kg["mayos_price"]["unit"] == "kg"
    assert egg_kg["mayos_price"]["bought_price_egp"] == 4.25
    assert egg_kg["your_price"] == {
        "price_egp": 100.0,
        "unit": "kg",
        "basis": "plan",
        "needs_basis_check": False,
    }

    # Blank factor (2705955): bought_price_egp is None
    blank = client.get("/nutrition/food-prices/2705955", headers=headers).json()
    assert blank["category"] == "meat"
    assert blank["bought_per_plan_gram"] is None
    assert blank["mayos_price"]["plan_price_egp"] == 250.0
    assert blank["mayos_price"]["bought_price_egp"] is None

    # No price (169704 Brown rice, dry): mayos_price is None, your_price is None
    unpriced = client.get("/nutrition/food-prices/169704", headers=headers).json()
    assert unpriced["buy_name_en"] == "Brown rice, dry"
    assert unpriced["mayos_price"] is None
    assert unpriced["your_price"] is None

    # Unknown food -> 404
    missing = client.get("/nutrition/food-prices/does-not-exist", headers=headers)
    assert missing.status_code == 404


def test_price_food_id_prefers_needs_basis_check_then_unpriced_then_first(meals_api):
    client, db, headers, _today = meals_api
    ledger_id = _ledger_id(db)
    _set_schedule(db, ledger_id, [1, 2, 3, 4, 5, 6, 7])
    # 168930 and 169753 share "White rice, dry" (sorted: 168930 < 169753).
    # 168930 is priced on MAYOS list; 169753 is unpriced -> price_food_id picks 169753.
    _seed_prices(db, [("168930", 12.61, "kg")])
    foods = [
        {"id": "168930", "name": "White rice, short", "grams": 100.0},
        {"id": "169753", "name": "White rice, long", "grams": 100.0},
    ]
    with db.open_ledger(ledger_id) as ledger:
        ledger.set_nutrition_meal_preference(True)
        _save_plan_with_variants(ledger, training_foods=foods)

    unpriced_list = client.get("/nutrition/shopping-list", headers=headers).json()
    assert unpriced_list["items"][0]["price_food_id"] == "169753"

    # Now price both, and give 169753 (second alphabetically) a plan price needing basis check
    _seed_prices(db, [("168930", 12.61, "kg"), ("169753", 12.50, "kg")])
    client.put(
        "/nutrition/food-prices/169753",
        headers=headers,
        json={"price_egp": 30.0, "unit": "kg"},
    )
    check_list = client.get("/nutrition/shopping-list", headers=headers).json()
    assert check_list["items"][0]["needs_basis_check"] is True
    assert check_list["items"][0]["price_food_id"] == "169753"

    # Once saved as bought, needs_basis_check clears for all foods and price_food_id falls back to first
    client.put(
        "/nutrition/food-prices/169753",
        headers=headers,
        json={"price_egp": 30.0, "basis": "bought"},
    )
    clean_list = client.get("/nutrition/shopping-list", headers=headers).json()
    assert clean_list["items"][0]["needs_basis_check"] is False
    assert clean_list["items"][0]["price_food_id"] == "168930"


# ---------------------------------------------------------------------------
# 8. shown_price: shop prices in chat, food profile, and swap options
# ---------------------------------------------------------------------------


def test_shown_price_with_shipped_data_in_chat_profile_and_swaps(meals_api):
    from database.food_library.builder import build_food_prices
    from service import food_profile, food_swaps

    _client, db, _headers, _today = meals_api
    ledger_id = _ledger_id(db)
    shipped = {item["food_id"]: item for item in build_food_prices(REPO_ROOT / "data" / "food_prices.csv")}

    # Seed shipped prices for gizzards, boiled egg, scrambled egg, white rice, blank-factor chicken
    selected_ids = ("2706165", "2707154", "172187", "169753", "2705955")
    with db.catalog_locked() as conn:
        conn.execute("DELETE FROM food_prices")
        conn.executemany(
            "INSERT INTO food_prices (food_id, price_egp, unit, checked_on, source) VALUES (?, ?, ?, ?, ?)",
            [
                (fid, shipped[fid]["price_egp"], shipped[fid]["unit"], TODAY_STR, shipped[fid]["source"])
                for fid in selected_ids
            ],
        )
        # Seed matching catalog food rows
        catalog_rows = [
            ("2706165", "Chicken gizzards", "قوانص فراخ", '{"energy_kcal":154,"protein_g":30,"carbohydrate_g":0,"fat_g":2.7}', '["protein"]', None, None),
            ("2707154", "Hard-boiled egg", "بيض مسلوق", '{"energy_kcal":155,"protein_g":13,"carbohydrate_g":1.1,"fat_g":11}', '["protein"]', "large egg", 50.0),
            ("172187", "Scrambled egg", "بيض مخفوق", '{"energy_kcal":149,"protein_g":10,"carbohydrate_g":1.6,"fat_g":11}', '["protein"]', None, None),
            ("169753", "White rice, cooked", "رز أبيض مطبوخ", '{"energy_kcal":130,"protein_g":2.7,"carbohydrate_g":28,"fat_g":0.3}', '["carb"]', None, None),
            ("2705955", "Roasted chicken breast with skin", "صدر دجاج مشوي بالجلد", '{"energy_kcal":197,"protein_g":30,"carbohydrate_g":0,"fat_g":7.8}', '["protein"]', None, None),
        ]
        for fid, name, ar, nutrients, roles, p_label, p_grams in catalog_rows:
            _insert_catalog_food(
                conn,
                fid,
                name,
                ar,
                nutrients,
                roles,
                portion_label=p_label,
                portion_grams=p_grams,
            )
        conn.commit()

    with db.open_ledger(ledger_id) as ledger:
        # 1) Chat lookup_food_price
        gizzard_chat = food_budget.lookup_food_price("Chicken gizzards", ledger=ledger, store=db)
        assert gizzard_chat["prices"][0]["price_egp"] == 65.0
        assert gizzard_chat["prices"][0]["unit"] == "kg"
        assert gizzard_chat["prices"][0]["basis"] == "bought"
        assert gizzard_chat["prices"][0]["price_for"] == "per kg, as you buy it"

        egg_chat = food_budget.lookup_food_price("Hard-boiled egg", ledger=ledger, store=db)
        assert egg_chat["prices"][0]["price_egp"] == 4.25
        assert egg_chat["prices"][0]["unit"] == "unit"

        scrambled_chat = food_budget.lookup_food_price("Scrambled egg", ledger=ledger, store=db)
        assert scrambled_chat["prices"][0]["price_egp"] == 4.25
        assert scrambled_chat["prices"][0]["unit"] == "unit"

        rice_chat = food_budget.lookup_food_price("White rice", ledger=ledger, store=db)
        assert rice_chat["prices"][0]["price_egp"] == 35.0
        assert rice_chat["prices"][0]["unit"] == "kg"

        blank_chat = food_budget.lookup_food_price("Roasted chicken breast with skin", ledger=ledger, store=db)
        assert blank_chat["prices"][0]["price_egp"] == 250.0
        assert blank_chat["prices"][0]["price_for"] == "per kg, weight after cooking"
        assert blank_chat["prices"][0]["price_for_ar"] == "للكيلو، الوزن بعد الطبخ"

        # 2) Food profile
        assert food_profile.profile(db, ledger, "2706165")["price"]["price_egp"] == 65.0
        assert food_profile.profile(db, ledger, "2707154")["price"]["price_egp"] == 4.25
        assert food_profile.profile(db, ledger, "172187")["price"]["price_egp"] == 4.25
        assert food_profile.profile(db, ledger, "172187")["price"]["unit"] == "unit"
        assert food_profile.profile(db, ledger, "169753")["price"]["price_egp"] == 35.0
        assert food_profile.profile(db, ledger, "2705955")["price"]["price_for"] == "per kg, weight after cooking"

        # 3) Swap options (cheapest_allowed_for_part): cost uses plan price, displayed price uses shop price
        meal = {
            "slot": "lunch",
            "foods": [
                {
                    "id": "2705955",
                    "name": "Roasted chicken breast with skin",
                    "role": "protein",
                    "grams": 150.0,
                    "nutrients_per_100g": {
                        "energy_kcal": 197.0,
                        "protein_g": 30.0,
                        "carbohydrate_g": 0.0,
                        "fat_g": 7.8,
                    },
                }
            ],
            "totals": {"calories": 295.5, "protein_g": 45.0, "carbs_g": 0.0, "fat_g": 11.7},
            "targets": {"calories": 295.5, "protein_g": 45.0, "carbs_g": 0.0, "fat_g": 11.7},
        }
        options = food_swaps.cheapest_allowed_for_part(
            ledger, db, meal, "protein", "2705955", {"allergies": [], "dislikes": [], "vegetarian": False}, limit=10
        )
        by_id = {opt["id"]: opt for opt in options}
        assert by_id["2706165"]["price"]["price_egp"] == 65.0
        # Cost uses the plan price (118.18 EGP/kg), not 65.0!
        expected_gizzard_cost = round(by_id["2706165"]["grams"] / 1000.0 * 118.18, 2)
        assert by_id["2706165"]["cost"] == expected_gizzard_cost
        assert by_id["2707154"]["price"]["price_egp"] == 4.25
        assert by_id["172187"]["price"]["price_egp"] == 4.25
        assert by_id["172187"]["price"]["unit"] == "unit"

        # 4) Player's own bought price shows as typed in all three, while resolved_prices stays converted
        ledger.upsert_food_price_override("2706165", 70.0, basis="bought")
        raw_resolved = food_budget.resolved_prices(ledger, db, ["2706165"])["2706165"]
        assert raw_resolved["price_egp"] == round(70.0 * 1.818182, 2)
        assert food_budget.lookup_food_price("Chicken gizzards", ledger=ledger, store=db)["prices"][0]["price_egp"] == 70.0
        assert food_profile.profile(db, ledger, "2706165")["price"]["price_egp"] == 70.0
        options_after = food_swaps.cheapest_allowed_for_part(
            ledger, db, meal, "protein", "2705955", {"allergies": [], "dislikes": [], "vegetarian": False}, limit=10
        )
        by_id_after = {opt["id"]: opt for opt in options_after}
        assert by_id_after["2706165"]["price"]["price_egp"] == 70.0
        assert by_id_after["2706165"]["cost"] == round(
            by_id_after["2706165"]["grams"] / 1000.0 * raw_resolved["price_egp"], 2
        )
