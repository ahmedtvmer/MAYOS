"""Today-only Food swap overlays, undo, history, restrictions and v81 migration (#1156)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

from database.ledger.nutrition import NutritionPlanVersion
from database.migration_manager import (
    CURRENT_LEDGER_SCHEMA_VERSION,
    apply_lazy_migrations,
    get_ledger_schema_version,
    set_ledger_schema_version,
)
from service import analytics, food_swaps
from service.weight_history import player_local_date as real_player_local_date
from svc.routers import food_log as food_log_router
from svc.routers import food_swaps as food_swaps_router
from svc.routers import nutrition as nutrition_router
from tests.test_food_swaps_api import _candidates, _swap, _target
from tests.test_meals_api import _enable, _ledger_id, meals_api  # noqa: F401
from tests.test_nutrition_api import _backdate_active_nutrition_plan, api  # noqa: F401


def _set_schedule(db, ledger_id, weekdays, timezone="UTC", effective_from="2026-01-01"):
    with db.open_ledger(ledger_id) as ledger:
        ledger.append_training_schedule(
            ledger_id, list(weekdays), timezone, effective_from, f"{effective_from}T00:00:00+00:00"
        )


def _plan_version_count(db, ledger_id):
    with db.open_ledger(ledger_id) as ledger:
        return ledger.conn.execute("SELECT COUNT(*) FROM nutrition_plan_versions").fetchone()[0]


def _add_catalog_food(db, base_id, *, food_id, name, arabic_name=None, nutrients=None, staple_roles=None,
                      portion_label=None, portion_grams=None, min_grams=None, max_grams=None):
    with db.catalog_locked() as connection:
        cursor = connection.execute("SELECT * FROM foods WHERE id=?", (base_id,))
        food = dict(zip([column[0] for column in cursor.description], cursor.fetchone()))
        food.update(
            id=food_id,
            name=name,
            source_name=name,
            arabic_name=arabic_name,
        )
        if nutrients is not None:
            existing = json.loads(food["nutrients_json"])
            existing.update(nutrients)
            food["nutrients_json"] = json.dumps(existing)
        if staple_roles is not None:
            food["staple_roles_json"] = json.dumps(staple_roles)
        if portion_label is not None:
            food["portion_label"] = portion_label
        if portion_grams is not None:
            food["portion_grams"] = portion_grams
        if min_grams is not None:
            food["min_grams"] = min_grams
        if max_grams is not None:
            food["max_grams"] = max_grams
        columns = ",".join(food)
        placeholders = ",".join("?" for _ in food)
        connection.execute(f"INSERT INTO foods ({columns}) VALUES ({placeholders})", list(food.values()))
        connection.commit()


def _today_swap(client, headers, plan, today, *, slot="breakfast", role="protein", food_id="alternative"):
    return client.post(
        "/nutrition/meals/swap",
        headers=headers,
        json={
            "plan_version_id": plan["plan_version_id"],
            "day_type": plan["day_type"],
            "slot": slot,
            "role": role,
            "food_id": food_id,
            "scope": "today",
            "entry_date": today.isoformat() if isinstance(today, date) else today,
        },
    )


def _undo_today_swap(client, headers, today, day_type, *, slot="breakfast", role="protein"):
    return client.delete(
        "/nutrition/meals/swap",
        headers=headers,
        params={
            "entry_date": today.isoformat() if isinstance(today, date) else today,
            "day_type": day_type,
            "slot": slot,
            "role": role,
        },
    )


def _today_candidates(client, headers, plan, *, slot="breakfast", role="protein", query="", scope="today"):
    response = client.get(
        "/nutrition/meals/swap-candidates",
        headers=headers,
        params={
            "plan_version_id": plan["plan_version_id"],
            "day_type": plan["day_type"],
            "slot": slot,
            "role": role,
            "q": query,
            "scope": scope,
        },
    )
    return response


def test_today_swap_updates_reads_and_log_without_new_plan_version_and_undo_restores(
    meals_api, recording_analytics
):  # noqa: F811
    client, db, headers, today = meals_api
    ledger_id = _ledger_id(db)
    # Use distinct macros and fixed grams so meal totals, day totals, and gap_note visibly change.
    _add_catalog_food(
        db,
        "alternative",
        food_id="lean_chicken",
        name="Lean chicken",
        arabic_name="فراخ مشوية",
        nutrients={"energy_kcal": 110.0, "protein_g": 24.0, "carbohydrate_g": 0.0, "fat_g": 1.5},
        staple_roles=["protein"],
        min_grams=150,
        max_grams=150,
    )
    before = _enable(client, headers)
    versions_before = _plan_version_count(db, ledger_id)
    with db.open_ledger(ledger_id) as ledger:
        meals_json_before = ledger.get_active_nutrition_plan()["meals_json"]

    # Missing entry_date for scope=today returns 422.
    missing_date = client.post(
        "/nutrition/meals/swap",
        headers=headers,
        json={**_target(before), "food_id": "lean_chicken", "scope": "today"},
    )
    assert missing_date.status_code == 422

    response = _today_swap(client, headers, before, today, food_id="lean_chicken")
    assert response.status_code == 201, response.text
    assert response.json()["plan_version_id"] == before["plan_version_id"]
    assert _plan_version_count(db, ledger_id) == versions_before
    with db.open_ledger(ledger_id) as ledger:
        assert ledger.get_active_nutrition_plan()["meals_json"] == meals_json_before

    after_meals = client.get("/nutrition/meals", headers=headers).json()
    assert after_meals["plan_version_id"] == before["plan_version_id"]
    swapped_food = after_meals["meals"][0]["foods"][0]
    assert swapped_food["id"] == "lean_chicken"
    assert swapped_food["grams"] == 150
    assert swapped_food["today_swap"] == {
        "original_id": "protein",
        "original_name": "Areesh",
        "original_arabic_name": None,
    }
    assert after_meals["meals"][0]["totals"] != before["meals"][0]["totals"]
    assert after_meals["day_totals"] != before["day_totals"]
    assert after_meals["totals"] == after_meals["day_totals"]
    assert set(after_meals["gap_note"]) == {"en", "ar"}
    assert after_meals["meals"][1:] == before["meals"][1:]

    after_nutrition = client.get("/nutrition", headers=headers).json()
    assert after_nutrition["meals"][0]["foods"][0]["id"] == "lean_chicken"
    assert after_nutrition["meals"][0]["foods"][0]["today_swap"]["original_id"] == "protein"

    # Logging the meal logs the swapped food with its swapped grams.
    logged = client.post(
        "/nutrition/meals/log",
        headers=headers,
        json={
            "slot": "breakfast",
            "entry_date": today.isoformat(),
            "plan_version_id": before["plan_version_id"],
        },
    )
    assert logged.status_code == 201, logged.text
    logged_entries = logged.json()["entries"]
    assert logged_entries[0]["food_id"] == "lean_chicken"
    assert logged_entries[0]["grams"] == 150

    # Analytics event keeps its name with a date/slot/role/food domain_key.
    events = [e for e in recording_analytics.events if e["event"] == "nutrition_food_swapped"]
    assert len(events) == 1
    expected_domain_key = (
        f"{ledger_id}:today-swap:{today.isoformat()}:breakfast:protein:lean_chicken"
    )
    assert events[0]["uuid"] == analytics.deterministic_event_uuid(
        "nutrition_food_swapped", expected_domain_key
    )

    # Undo restores everything; a second undo is fine.
    undone = _undo_today_swap(client, headers, today, before["day_type"])
    assert undone.status_code == 200, undone.text
    undone_again = _undo_today_swap(client, headers, today, before["day_type"])
    assert undone_again.status_code == 200, undone_again.text

    restored_meals = client.get("/nutrition/meals", headers=headers).json()
    assert restored_meals["meals"][0]["foods"][0]["id"] == "protein"
    assert "today_swap" not in restored_meals["meals"][0]["foods"][0]
    assert restored_meals["meals"][0]["totals"] == before["meals"][0]["totals"]
    assert restored_meals["day_totals"] == before["day_totals"]


def test_midnight_in_cairo_clears_next_day_rejects_yesterday_and_keeps_history(
    meals_api, monkeypatch
):  # noqa: F811
    client, db, headers, _today = meals_api
    ledger_id = _ledger_id(db)
    _set_schedule(db, ledger_id, [1, 2, 3, 4, 5, 6, 7], timezone="Africa/Cairo", effective_from="2026-11-01")
    _add_catalog_food(
        db,
        "alternative",
        food_id="cairo_protein",
        name="Cairo protein",
        nutrients={"energy_kcal": 115.0, "protein_g": 23.0, "carbohydrate_g": 0.0, "fat_g": 2.0},
        staple_roles=["protein"],
        min_grams=150,
        max_grams=150,
    )

    # 2026-11-16 21:30 UTC == 2026-11-16 23:30 Africa/Cairo.
    current_now = datetime(2026, 11, 16, 21, 30, tzinfo=UTC)
    fake_today = lambda ledger, lid: real_player_local_date(ledger, lid, now=current_now)  # noqa: E731
    monkeypatch.setattr(nutrition_router, "player_local_date", fake_today)
    monkeypatch.setattr(food_swaps_router, "player_local_date", fake_today)
    monkeypatch.setattr(food_log_router, "player_local_date", fake_today)

    _enable(client, headers)
    plan = client.get("/nutrition/meals", headers=headers).json()
    with db.open_ledger(ledger_id) as ledger:
        _backdate_active_nutrition_plan(ledger, date(2026, 11, 15))

    swapped = _today_swap(client, headers, plan, "2026-11-16", food_id="cairo_protein")
    assert swapped.status_code == 201, swapped.text
    on_nov16 = client.get("/nutrition/meals", headers=headers).json()
    assert on_nov16["meals"][0]["foods"][0]["id"] == "cairo_protein"

    # 2026-11-16 22:30 UTC == 2026-11-17 00:30 Africa/Cairo (still Nov 16 in UTC).
    current_now = datetime(2026, 11, 16, 22, 30, tzinfo=UTC)
    on_nov17 = client.get("/nutrition/meals", headers=headers).json()
    assert on_nov17["date"] == "2026-11-17"
    assert on_nov17["meals"][0]["foods"][0]["id"] == "protein"
    assert "today_swap" not in on_nov17["meals"][0]["foods"][0]

    # Requests with yesterday's date get 409 and change nothing.
    stale_swap = _today_swap(client, headers, on_nov17, "2026-11-16", food_id="alternative")
    assert stale_swap.status_code == 409
    stale_undo = _undo_today_swap(client, headers, "2026-11-16", on_nov16["day_type"])
    assert stale_undo.status_code == 409

    # Past day in the Food log still shows the swapped food and totals.
    past_log = client.get("/nutrition/food-log", headers=headers, params={"day": "2026-11-16"})
    assert past_log.status_code == 200, past_log.text
    past_log_body = past_log.json()
    assert past_log_body["date"] == "2026-11-16"
    planned = past_log_body["planned_meals"]
    assert planned is not None
    assert planned["meals"][0]["foods"][0]["id"] == "cairo_protein"
    assert planned["meals"][0]["foods"][0]["today_swap"]["original_id"] == "protein"
    assert planned["day_totals"] == on_nov16["day_totals"]


def test_today_swap_works_without_training_schedule(meals_api):  # noqa: F811
    client, _db, headers, today = meals_api
    plan = _enable(client, headers)
    assert plan["has_training_schedule"] is False
    assert plan["day_type"] == "rest_day"

    res = _today_swap(client, headers, plan, today, food_id="alternative")
    assert res.status_code == 201, res.text
    after = client.get("/nutrition/meals", headers=headers).json()
    assert after["meals"][0]["foods"][0]["id"] == "alternative"
    assert after["meals"][0]["foods"][0]["today_swap"]["original_id"] == "protein"


def test_plan_change_after_today_swap_keeps_or_skips_overlay_cleanly(meals_api):  # noqa: F811
    client, db, headers, today = meals_api
    ledger_id = _ledger_id(db)
    _add_catalog_food(
        db,
        "alternative",
        food_id="third_protein",
        name="Third protein",
        staple_roles=["protein"],
    )
    plan = _enable(client, headers)
    assert _today_swap(client, headers, plan, today, food_id="alternative").status_code == 201

    # Activity change creates a new plan version where breakfast/protein is still "protein".
    changed = client.put("/nutrition/activity", headers=headers, json={"daily_activity": "on_feet"})
    assert changed.status_code == 200, changed.text
    after_activity = client.get("/nutrition/meals", headers=headers).json()
    assert after_activity["plan_version_id"] > plan["plan_version_id"]
    assert after_activity["meals"][0]["foods"][0]["id"] == "alternative"
    assert after_activity["meals"][0]["foods"][0]["today_swap"]["original_id"] == "protein"

    # Now save a new plan version where breakfast/protein has a different original food ("third_protein"),
    # without deleting the overlay row directly: overlay is skipped and meals stay intact.
    with db.open_ledger(ledger_id) as ledger:
        active = ledger.get_active_nutrition_plan()
        payload = json.loads(active["meals_json"])
        for variant in payload["variants"].values():
            variant["meals"][0]["foods"][0] = {
                **variant["meals"][0]["foods"][0],
                "id": "third_protein",
                "name": "Third protein",
            }
        with ledger.ledger_transaction():
            ledger.save_nutrition_plan(
                NutritionPlanVersion(
                    goal=active["goal"],
                    reason=json.loads(active["goal_reason_data_json"]),
                    intensity=active["intensity"],
                    daily_activity=active["daily_activity"],
                    targets=json.loads(active["targets_json"]),
                    author="Player",
                    provenance="player_consented",
                    meals=payload,
                )
            )
    after_replaced_plan = client.get("/nutrition/meals", headers=headers).json()
    assert after_replaced_plan["status"] == "ready"
    assert len(after_replaced_plan["meals"]) == len(after_activity["meals"])
    assert after_replaced_plan["meals"][0]["foods"][0]["id"] == "third_protein"
    assert "today_swap" not in after_replaced_plan["meals"][0]["foods"][0]


def test_switching_day_type_isolates_today_swap_and_switching_back_restores_it(meals_api):  # noqa: F811
    client, db, headers, today = meals_api
    ledger_id = _ledger_id(db)
    _set_schedule(db, ledger_id, [today.isoweekday()])
    plan = _enable(client, headers)
    assert plan["day_type"] == "training_day"

    assert _today_swap(client, headers, plan, today, food_id="alternative").status_code == 201
    assert client.get("/nutrition/meals", headers=headers).json()["meals"][0]["foods"][0]["id"] == "alternative"

    # Switch today to rest_day: rest_day is untouched.
    switched = client.put(
        "/nutrition/day-type",
        headers=headers,
        json={"date": today.isoformat(), "day_type": "rest_day"},
    )
    assert switched.status_code == 200, switched.text
    assert switched.json()["day_type"] == "rest_day"
    assert switched.json()["meals"][0]["foods"][0]["id"] == "protein"
    assert "today_swap" not in switched.json()["meals"][0]["foods"][0]

    # Attempting a today swap with stale day_type gets 409.
    wrong_day_type = _today_swap(client, headers, plan, today, food_id="alternative")
    assert wrong_day_type.status_code == 409

    # Switch back to training_day: swap is visible again.
    restored = client.delete(f"/nutrition/day-type?date={today.isoformat()}", headers=headers)
    assert restored.status_code == 200, restored.text
    assert restored.json()["day_type"] == "training_day"
    assert restored.json()["meals"][0]["foods"][0]["id"] == "alternative"
    assert restored.json()["meals"][0]["foods"][0]["today_swap"]["original_id"] == "protein"


def test_two_swaps_in_one_meal_and_replacing_a_swap_match_today_candidates_preview(meals_api):  # noqa: F811
    client, db, headers, today = meals_api
    _add_catalog_food(
        db,
        "alternative",
        food_id="protein_b",
        name="Protein B",
        nutrients={"energy_kcal": 150.0, "protein_g": 26.0, "carbohydrate_g": 0.0, "fat_g": 4.5},
        staple_roles=["protein"],
    )
    _add_catalog_food(
        db,
        "carb",
        food_id="oats",
        name="Oats",
        nutrients={"energy_kcal": 380.0, "protein_g": 13.0, "carbohydrate_g": 66.0, "fat_g": 7.0},
        staple_roles=["carb"],
    )
    plan = _enable(client, headers)

    # 1. Swap breakfast/protein -> alternative (today only).
    assert _today_swap(client, headers, plan, today, slot="breakfast", role="protein", food_id="alternative").status_code == 201

    # 2. Preview breakfast/carb with scope=today, then save oats and verify exact match.
    carb_preview_res = _today_candidates(client, headers, plan, slot="breakfast", role="carb", scope="today")
    assert carb_preview_res.status_code == 200, carb_preview_res.text
    oats_preview = next(c for c in carb_preview_res.json()["staples"] if c["food"]["id"] == "oats")
    assert _today_swap(client, headers, plan, today, slot="breakfast", role="carb", food_id="oats").status_code == 201

    after_two = client.get("/nutrition/meals", headers=headers).json()
    breakfast_carb = next(f for f in after_two["meals"][0]["foods"] if f["role"] == "carb")
    assert breakfast_carb["id"] == "oats"
    assert breakfast_carb["grams"] == oats_preview["grams"]
    assert after_two["meals"][0]["totals"] == oats_preview["totals"]

    # 3. Replace breakfast/protein with protein_b: preview with scope=today uses oats overlay + original protein,
    #    and saving deletes the old protein row and inserts protein_b last so the result matches preview exactly.
    prot_preview_res = _today_candidates(client, headers, plan, slot="breakfast", role="protein", scope="today")
    assert prot_preview_res.status_code == 200, prot_preview_res.text
    prot_b_preview = next(c for c in prot_preview_res.json()["staples"] if c["food"]["id"] == "protein_b")
    assert _today_swap(client, headers, plan, today, slot="breakfast", role="protein", food_id="protein_b").status_code == 201

    after_replace = client.get("/nutrition/meals", headers=headers).json()
    breakfast_prot = next(f for f in after_replace["meals"][0]["foods"] if f["role"] == "protein")
    assert breakfast_prot["id"] == "protein_b"
    assert breakfast_prot["grams"] == prot_b_preview["grams"]
    assert after_replace["meals"][0]["totals"] == prot_b_preview["totals"]
    assert breakfast_prot["today_swap"]["original_id"] == "protein"


def test_new_restriction_blocks_today_overlay_on_today_but_past_day_keeps_it(
    meals_api, monkeypatch
):  # noqa: F811
    client, db, headers, _today = meals_api
    ledger_id = _ledger_id(db)
    _set_schedule(db, ledger_id, [1, 2, 3, 4, 5, 6, 7], timezone="UTC", effective_from="2026-11-01")
    _add_catalog_food(db, "carb", food_id="oats", name="Oats", staple_roles=["carb"])

    current_now = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
    fake_today = lambda ledger, lid: real_player_local_date(ledger, lid, now=current_now)  # noqa: E731
    monkeypatch.setattr(nutrition_router, "player_local_date", fake_today)
    monkeypatch.setattr(food_swaps_router, "player_local_date", fake_today)
    monkeypatch.setattr(food_log_router, "player_local_date", fake_today)

    _enable(client, headers)
    plan = client.get("/nutrition/meals", headers=headers).json()
    with db.open_ledger(ledger_id) as ledger:
        _backdate_active_nutrition_plan(ledger, date(2026, 11, 15))

    assert _today_swap(client, headers, plan, "2026-11-16", slot="breakfast", role="protein", food_id="alternative").status_code == 201
    assert _today_swap(client, headers, plan, "2026-11-16", slot="breakfast", role="carb", food_id="oats").status_code == 201

    # Restrict "alternative" via milk allergy.
    with db.catalog_locked() as connection:
        connection.execute(
            "UPDATE foods SET allergens_json='[\"milk\"]', allergens_reviewed=1 WHERE id='alternative'"
        )
        connection.commit()
    saved_setup = client.put(
        "/nutrition/meal-setup",
        headers=headers,
        json={
            "meal_count": 3,
            "training_time": "evening",
            "restrictions": {"allergies": ["milk"], "dislikes": [], "vegetarian": False},
        },
    )
    assert saved_setup.status_code == 200, saved_setup.text

    # Today: breakfast/protein returns to original; breakfast/carb overlay and other meals stay.
    today_meals = client.get("/nutrition/meals", headers=headers).json()
    assert today_meals["status"] == "ready"
    assert len(today_meals["meals"]) == len(plan["meals"])
    breakfast_foods = {f["role"]: f for f in today_meals["meals"][0]["foods"]}
    assert breakfast_foods["protein"]["id"] == "protein"
    assert "today_swap" not in breakfast_foods["protein"]
    assert breakfast_foods["carb"]["id"] == "oats"
    assert breakfast_foods["carb"]["today_swap"]["original_id"] == "carb"

    # Past day (next day): keeps the swapped "alternative" food that was shown that day.
    current_now = datetime(2026, 11, 17, 12, 0, tzinfo=UTC)
    past_log_res = client.get("/nutrition/food-log", headers=headers, params={"day": "2026-11-16"})
    assert past_log_res.status_code == 200, past_log_res.text
    past_log = past_log_res.json()
    assert past_log["date"] == "2026-11-16"
    past_breakfast = {f["role"]: f for f in past_log["planned_meals"]["meals"][0]["foods"]}
    assert past_breakfast["protein"]["id"] == "alternative"
    assert past_breakfast["protein"]["today_swap"]["original_id"] == "protein"
    assert past_breakfast["carb"]["id"] == "oats"


def test_always_swap_clears_same_part_overlay_keeps_other_and_computes_from_plan(meals_api):  # noqa: F811
    client, db, headers, today = meals_api
    ledger_id = _ledger_id(db)
    _add_catalog_food(
        db,
        "alternative",
        food_id="protein_b",
        name="Protein B",
        nutrients={"energy_kcal": 160.0, "protein_g": 28.0, "carbohydrate_g": 0.0, "fat_g": 4.0},
        staple_roles=["protein"],
    )
    _add_catalog_food(db, "carb", food_id="oats", name="Oats", staple_roles=["carb"])
    plan = _enable(client, headers)

    # Save today overlays on breakfast/protein (both day types) and breakfast/carb.
    assert _today_swap(client, headers, plan, today, slot="breakfast", role="protein", food_id="alternative").status_code == 201
    assert _today_swap(client, headers, plan, today, slot="breakfast", role="carb", food_id="oats").status_code == 201
    other_day_type = "training_day" if plan["day_type"] == "rest_day" else "rest_day"
    with db.open_ledger(ledger_id) as ledger:
        alt_food = food_swaps.library_food(ledger, "alternative")
        ledger.save_nutrition_today_swap(today, other_day_type, "breakfast", "protein", "protein", alt_food)

    # A refused permanent swap (same as plan's original "protein") deletes nothing.
    refused = _swap(client, headers, plan, food_id="protein")
    assert refused.status_code == 409
    with db.open_ledger(ledger_id) as ledger:
        assert len(ledger.list_nutrition_today_swaps(today, plan["day_type"])) == 2
        assert len(ledger.list_nutrition_today_swaps(today, other_day_type)) == 1

    # Permanent swap on breakfast/protein -> alternative SUCCEEDS (computed from plan's "protein", not overlay)
    # and removes today's overlay for breakfast/protein across BOTH day types while keeping breakfast/carb.
    perm = _swap(client, headers, plan, food_id="alternative")
    assert perm.status_code == 201, perm.text
    with db.open_ledger(ledger_id) as ledger:
        remaining_this = ledger.list_nutrition_today_swaps(today, plan["day_type"])
        remaining_other = ledger.list_nutrition_today_swaps(today, other_day_type)
    assert [(r["slot"], r["role"]) for r in remaining_this] == [("breakfast", "carb")]
    assert remaining_other == []

    # Chat path: apply_chat_swaps on breakfast/protein clears today's overlay for that part on both day types
    # and keeps breakfast/carb.
    plan2 = client.get("/nutrition/meals", headers=headers).json()
    assert _today_swap(client, headers, plan2, today, slot="breakfast", role="protein", food_id="protein_b").status_code == 201
    with db.open_ledger(ledger_id) as ledger:
        prot_b = food_swaps.library_food(ledger, "protein_b")
        ledger.save_nutrition_today_swap(today, other_day_type, "breakfast", "protein", "alternative", prot_b)
        applied = food_swaps.apply_chat_swaps(
            ledger, db, plan2["plan_version_id"],
            [{"slot": "breakfast", "role": "protein", "food_id": "protein_b"}],
        )
        assert applied["state"] == "applied"
        remaining_this = ledger.list_nutrition_today_swaps(today, plan2["day_type"])
        remaining_other = ledger.list_nutrition_today_swaps(today, other_day_type)
    assert [(r["slot"], r["role"]) for r in remaining_this] == [("breakfast", "carb")]
    assert remaining_other == []


def test_coach_authored_plan_blocks_today_swap_and_hides_existing_overlay(meals_api):  # noqa: F811
    client, db, headers, today = meals_api
    ledger_id = _ledger_id(db)
    plan = _enable(client, headers)
    assert _today_swap(client, headers, plan, today, food_id="alternative").status_code == 201
    assert client.get("/nutrition/meals", headers=headers).json()["meals"][0]["foods"][0]["id"] == "alternative"

    # Coach takes over during the day.
    with db.open_ledger(ledger_id) as ledger:
        active = ledger.get_active_nutrition_plan()
        coach_plan = NutritionPlanVersion(
            goal="maintain",
            reason={"code": "coach"},
            intensity=None,
            daily_activity="mostly_sitting",
            targets=json.loads(active["targets_json"]),
            author="Coach",
            provenance="coach",
            authority_assignment_id="assignment",
            meals=json.loads(active["meals_json"]),
        )
        with ledger.ledger_transaction():
            ledger.save_nutrition_plan(coach_plan)

    coach_meals = client.get("/nutrition/meals", headers=headers).json()
    assert coach_meals["meals"][0]["foods"][0]["id"] == "protein"
    assert "today_swap" not in coach_meals["meals"][0]["foods"][0]
    coach_nutrition = client.get("/nutrition", headers=headers).json()
    assert coach_nutrition["meals"][0]["foods"][0]["id"] == "protein"

    assert _today_swap(client, headers, coach_meals, today, food_id="alternative").status_code == 403
    assert _undo_today_swap(client, headers, today, coach_meals["day_type"]).status_code == 403
    assert _today_candidates(client, headers, coach_meals, scope="today").status_code == 403


def test_missing_scope_behaves_like_always_and_suggestions_match_previous_rules(meals_api):  # noqa: F811
    client, db, headers, today = meals_api
    ledger_id = _ledger_id(db)
    _add_catalog_food(
        db,
        "alternative",
        food_id="disliked_protein",
        name="Disliked protein",
        staple_roles=["protein"],
    )
    saved_setup = client.put(
        "/nutrition/meal-setup",
        headers=headers,
        json={
            "meal_count": 3,
            "training_time": "evening",
            "restrictions": {"allergies": [], "dislikes": ["disliked_protein"], "vegetarian": False},
        },
    )
    assert saved_setup.status_code == 200, saved_setup.text
    plan = _enable(client, headers)

    # Sheet suggestions exclude disliked staples and keep rotation order.
    sheet = _candidates(client, headers, plan)
    assert [c["food"]["id"] for c in sheet["staples"]] == ["alternative"]

    # Chat suggestions use the shared helper with allow_disliked=True and keep price/name ordering.
    with db.open_ledger(ledger_id) as ledger:
        restrictions = ledger.get_meal_setup()["restrictions"]
        chat_alts = food_swaps.cheapest_allowed_for_part(
            ledger, db, plan["meals"][0], "protein", "protein", restrictions, limit=3
        )
    assert [a["id"] for a in chat_alts] == ["alternative", "disliked_protein"]

    # Omitting scope still performs a permanent swap (new plan version).
    res = _swap(client, headers, plan, food_id="alternative")
    assert res.status_code == 201, res.text
    assert res.json()["plan_version_id"] == plan["plan_version_id"] + 1


def test_v80_to_v81_migration_keeps_existing_data_and_matches_fresh_schema(meals_api, tmp_path):  # noqa: F811
    _client, db, _headers, today = meals_api
    ledger_id = _ledger_id(db)
    with db.open_ledger(ledger_id) as ledger:
        conn = ledger.conn
        fresh_ddl = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='nutrition_today_swaps'"
        ).fetchone()[0]
        assert fresh_ddl

        # Seed existing data, drop the new table, and downgrade version to v80.
        ledger.change_water_glasses(today, 1)
        ledger.set_nutrition_day_type(today, "training_day")
        conn.execute("DROP TABLE nutrition_today_swaps")
        set_ledger_schema_version(conn, 80)
        conn.commit()

        apply_lazy_migrations(conn, "v80-upgrade", tmp_path / "ledgers", tmp_path / "backups")

        assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION == 82
        assert ledger.get_water_glasses(today) == 1
        assert ledger.get_nutrition_day_type(today) == "training_day"
        migrated_ddl = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='nutrition_today_swaps'"
        ).fetchone()[0]
        assert migrated_ddl == fresh_ddl
        assert conn.execute("SELECT COUNT(*) FROM nutrition_today_swaps").fetchone()[0] == 0
