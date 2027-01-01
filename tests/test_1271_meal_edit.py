"""#1271: a Player changes, adds and deletes the foods of a planned meal.

Nothing is saved before the save call; only the doctor's protein number and Food
restrictions refuse a change.
"""

from __future__ import annotations

import json
from datetime import timedelta

import pytest

from core.meal_edit import food_amounts
from database.migration_manager import (
    CURRENT_LEDGER_SCHEMA_VERSION,
    apply_lazy_migrations,
    get_ledger_schema_version,
    set_ledger_schema_version,
)
from service import food_swaps, meal_edit, nutrition, shopping_list
from service.food_swaps import FoodSwapError, FoodSwapPermissionError
from service.weight_history import player_local_date
from tests.test_1151_food_swap_chat import program_store, swap_store  # noqa: F401 - fixtures used by name
from tests.test_1241_different_meals import meals_store  # noqa: F401 - fixture used by name
from tests.test_meals_api import _enable, _ledger_id, meals_api  # noqa: F401
from tests.test_nutrition_api import api  # noqa: F401


# --- helpers -----------------------------------------------------------------


def _body(plan, foods, *, scope="today", slot="lunch", **changes):
    return {
        "plan_version_id": plan["plan_version_id"], "day_type": plan["day_type"], "slot": slot,
        "scope": scope, "entry_date": plan["date"],
        "foods": [{"food_id": food_id, "grams": grams} for food_id, grams in foods], **changes,
    }


def _meal(plan, slot="lunch"):
    return next(meal for meal in plan["meals"] if meal["slot"] == slot)


def _amounts(plan, slot="lunch"):
    return {food["id"]: food["grams"] for food in _meal(plan, slot)["foods"]}


def _today_plan(client, headers):
    response = client.get("/nutrition/meals", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _save(client, headers, body):
    response = client.post("/nutrition/meals/edit", headers=headers, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _days(ledger):
    return food_swaps.plan_foods(ledger)["variants"]


def _slot(variant, slot="lunch"):
    return next(meal for meal in variant["meals"] if meal["slot"] == slot)


def _today(ledger):
    return player_local_date(ledger, str(ledger.ledger_id))


def _edit(ledger, foods, *, scope="always", slot="lunch", day_type=None):
    today = _today(ledger)
    return meal_edit.MealEdit(
        target=meal_edit.MealTarget(
            ledger.get_active_nutrition_plan()["id"],
            day_type or nutrition.day_type_for_day(ledger, today), slot,
        ),
        scope=scope, foods=tuple(foods), entry_date=today if scope == "today" else None,
    )


def _own_foods(ledger, slot="lunch"):
    """Today's day type and the saved foods of its meal, as ``{id: grams}``."""
    day_type = nutrition.day_type_for_day(ledger, _today(ledger))
    return {str(food["id"]): food["grams"] for food in _slot(_days(ledger)[day_type], slot)["foods"]}


# --- today only ----------------------------------------------------------------


def test_today_only_changes_adds_and_deletes_without_a_new_plan_version(meals_api):  # noqa: F811
    client, _db, headers, _today_date = meals_api
    before = _enable(client, headers)
    assert before["can_edit_meals"] is True
    planned = _amounts(before)
    foods = [("protein", planned["protein"] + 50), ("fat", planned["fat"]), ("alternative", 80)]

    checked = client.post("/nutrition/meals/edit/preview", headers=headers, json=_body(before, foods)).json()
    assert checked["state"] == "ready"
    assert {change["id"]: (change["grams_before"], change["grams_after"]) for change in checked["changes"]} == {
        "protein": (planned["protein"], planned["protein"] + 50),
        "carb": (planned["carb"], None),
        "alternative": (None, 80),
    }
    assert _today_plan(client, headers) == before, "a check saves nothing"

    _save(client, headers, _body(before, foods))
    after = _today_plan(client, headers)
    assert after["plan_version_id"] == before["plan_version_id"]
    assert _amounts(after) == dict(foods)
    assert round(after["day_totals"]["calories"]) == checked["day"]["after"]["calories"]
    assert _meal(after)["edited_today"]
    assert all(food["role"] == "" for food in _meal(after)["foods"]), "changed again with Edit, not swapped"
    assert [m for m in after["meals"] if m["slot"] != "lunch"] == [
        m for m in before["meals"] if m["slot"] != "lunch"
    ]
    assert after["has_own_meals"] is False


def test_the_planned_meal_can_be_put_back_for_today(meals_api):  # noqa: F811
    client, db, headers, _today_date = meals_api
    before = _enable(client, headers)
    planned = _amounts(before)
    _save(client, headers, _body(before, [("protein", 90)]))

    target = {"plan_version_id": before["plan_version_id"], "day_type": before["day_type"], "slot": "lunch"}
    shown = client.get("/nutrition/meals/edit", headers=headers, params=target).json()
    assert {food["id"]: food["grams"] for food in shown["today"]["foods"]} == {"protein": 90}
    assert {food["id"]: food["grams"] for food in shown["today"]["planned"]} == planned
    assert {food["id"]: food["grams"] for food in shown["always"]["foods"]} == planned

    _save(client, headers, _body(before, list(planned.items())))
    assert _today_plan(client, headers) == before
    with db.open_ledger(_ledger_id(db)) as ledger:
        assert ledger.conn.execute("SELECT COUNT(*) FROM nutrition_today_meals").fetchone()[0] == 0


def test_today_edit_replaces_todays_swap_of_that_meal_only(meals_api):  # noqa: F811
    client, _db, headers, _today_date = meals_api
    before = _enable(client, headers)
    for slot in ("breakfast", "lunch"):
        swapped = client.post("/nutrition/meals/swap", headers=headers, json={
            "plan_version_id": before["plan_version_id"], "day_type": before["day_type"], "slot": slot,
            "role": "protein", "food_id": "alternative", "scope": "today", "entry_date": before["date"],
        })
        assert swapped.status_code == 201, swapped.text
    _save(client, headers, _body(before, [("alternative", 120), ("carb", 60)]))

    after = _today_plan(client, headers)
    assert _amounts(after) == {"alternative": 120, "carb": 60}
    assert "alternative" in _amounts(after, "breakfast")
    again = client.post("/nutrition/meals/swap", headers=headers, json={
        "plan_version_id": before["plan_version_id"], "day_type": before["day_type"], "slot": "lunch",
        "role": "protein", "food_id": "alternative", "scope": "today", "entry_date": before["date"],
    })
    assert again.status_code == 409


def test_log_writes_the_foods_the_player_set(meals_api):  # noqa: F811
    client, _db, headers, _today_date = meals_api
    before = _enable(client, headers)
    _save(client, headers, _body(before, [("protein", 90), ("alternative", 40)]))
    logged = client.post("/nutrition/meals/log", headers=headers, json={
        "plan_version_id": before["plan_version_id"], "entry_date": before["date"], "slot": "lunch",
    })
    assert logged.status_code in (200, 201), logged.text
    entries = client.get("/nutrition/food-log", headers=headers).json()["entries"]
    assert {entry["food_id"]: entry["grams"] for entry in entries} == {"protein": 90, "alternative": 40}


def test_today_edit_stops_applying_when_the_plans_meal_changes(meals_store):  # noqa: F811
    ledger = meals_store.ledger
    foods = _own_foods(ledger)
    first = next(iter(foods))
    meal_edit.save(ledger, _edit(ledger, [(first, 77)], scope="today"), _today(ledger))
    day_type = nutrition.day_type_for_day(ledger, _today(ledger))
    applied = meal_edit.apply_today_swaps(
        ledger, _days(ledger)[day_type], _today(ledger), day_type, check_restrictions=True,
    )
    assert food_amounts(_slot(applied)["foods"]) == [(first, 77.0)]

    changed = {**foods, first: foods[first] + 10}
    variant = _days(ledger)[day_type]
    moved = meal_edit.with_meals(variant, {"lunch": meal_edit.edited_meal(
        _slot(variant), [{**food, "grams": changed[str(food["id"])]} for food in _slot(variant)["foods"]],
    )})
    assert meal_edit.apply_today_swaps(
        ledger, moved, _today(ledger), day_type, check_restrictions=True,
    ) is moved


def test_a_day_the_player_changed_is_not_an_earlier_plan(meals_store):  # noqa: F811
    ledger = meals_store.ledger
    day_type = nutrition.day_type_for_day(ledger, _today(ledger))
    planned = _days(ledger)[day_type]
    first = next(iter(_own_foods(ledger)))
    meal_edit.save(ledger, _edit(ledger, [(first, 77)], scope="today"), _today(ledger))
    applied = meal_edit.apply_today_swaps(ledger, planned, _today(ledger), day_type, check_restrictions=True)
    assert shopping_list._planned_foods(applied["meals"]) == shopping_list._planned_foods(planned["meals"])


# --- always --------------------------------------------------------------------


def test_always_saves_one_new_plan_version_with_the_exact_foods(meals_api):  # noqa: F811
    client, db, headers, _today_date = meals_api
    before = _enable(client, headers)
    planned = _amounts(before)
    foods = [("protein", 100), ("carb", planned["carb"]), ("alternative", 60)]
    checked = client.post(
        "/nutrition/meals/edit/preview", headers=headers, json=_body(before, foods, scope="always"),
    ).json()
    saved = _save(client, headers, _body(before, foods, scope="always"))
    after = _today_plan(client, headers)
    assert after["plan_version_id"] == saved["plan_version_id"] == before["plan_version_id"] + 1
    assert _amounts(after) == dict(foods)
    assert after["has_own_meals"] is True
    assert "planned_meal" not in _meal(after)
    with db.open_ledger(_ledger_id(db)) as ledger:
        days = _days(ledger)
    for day_type, variant in days.items():
        same = {food["id"]: food["grams"] for food in _slot(variant)["foods"]} == dict(foods)
        assert same == (day_type in checked["day_types"])


def test_always_can_be_put_back(meals_store):  # noqa: F811
    ledger = meals_store.ledger
    planned = _own_foods(ledger)
    first = next(iter(planned))
    meal_edit.save(ledger, _edit(ledger, [(first, 60)]), _today(ledger))
    meal_edit.save(ledger, _edit(ledger, [(first, 80)]), _today(ledger))
    target = _edit(ledger, [(first, 80)]).target
    shown = meal_edit.read(ledger, target, _today(ledger))["always"]
    assert {food["id"]: food["grams"] for food in shown["planned"]} == planned
    meal_edit.save(ledger, _edit(ledger, planned.items()), _today(ledger))
    assert _own_foods(ledger) == planned
    payload = json.loads(ledger.get_active_nutrition_plan()["meals_json"])
    assert meal_edit.PLANNED_MEAL_KEY not in _slot(payload["variants"][target.day_type])


def test_a_swap_on_the_other_day_still_works_after_a_part_was_deleted(meals_api):  # noqa: F811
    client, db, headers, _today_date = meals_api
    before = _enable(client, headers)
    other = "rest_day" if before["day_type"] == "training_day" else "training_day"
    with db.open_ledger(_ledger_id(db)) as ledger:
        active = ledger.get_active_nutrition_plan()
        payload = json.loads(active["meals_json"])
        payload["variants"] = _days(ledger)
        lunch = _slot(payload["variants"][other])
        payload["variants"][other] = meal_edit.with_meals(payload["variants"][other], {"lunch": meal_edit.edited_meal(
            lunch, [food for food in lunch["foods"] if food["role"] != "protein"],
        )})
        version = meal_edit._save_player_meals(ledger, active, payload)
    swapped = client.post("/nutrition/meals/swap", headers=headers, json={
        "plan_version_id": version, "day_type": before["day_type"], "slot": "lunch",
        "role": "protein", "food_id": "alternative",
    })
    assert swapped.status_code == 201, swapped.text
    with db.open_ledger(_ledger_id(db)) as ledger:
        days = _days(ledger)
    assert "alternative" in {food["id"] for food in _slot(days[before["day_type"]])["foods"]}
    assert "alternative" not in {food["id"] for food in _slot(days[other])["foods"]}


def test_new_meals_can_still_be_built_after_an_edit(meals_store):  # noqa: F811
    ledger = meals_store.ledger
    planned = _own_foods(ledger)
    assert nutrition.rebuild_preview(ledger)["state"] == "unchanged"
    meal_edit.save(ledger, _edit(ledger, [(next(iter(planned)), 60)]), _today(ledger))
    active = ledger.get_active_nutrition_plan()
    assert nutrition.saved_meals_break_rules(ledger, active) is False, "the Player's own meal is no mistake to repair"
    assert nutrition.rebuild_preview(ledger)["state"] == "unchanged"
    result = nutrition.rebuild(ledger, ledger.get_active_nutrition_plan()["id"], different_meals=True)
    assert result["state"] == "different_meals"


# --- notes and refusals ----------------------------------------------------------


def test_taking_out_the_only_animal_protein_is_a_note(meals_store):  # noqa: F811
    ledger = meals_store.ledger
    day_type = nutrition.day_type_for_day(ledger, _today(ledger))
    lunch = _slot(_days(ledger)[day_type])
    rest = [(str(food["id"]), food["grams"]) for food in lunch["foods"] if food["role"] != "protein"]
    checked = meal_edit.preview(ledger, meals_store, _edit(ledger, rest), _today(ledger))
    assert checked["state"] == "ready" and checked["no_animal_protein"] is True
    meal_edit.save(ledger, _edit(ledger, rest), _today(ledger))
    assert _own_foods(ledger) == dict(rest)

    kept = meal_edit.preview(ledger, meals_store, _edit(ledger, [*rest[:-1], (rest[-1][0], 33)]), _today(ledger))
    assert kept["no_animal_protein"] is False, "said once, when it happens"


@pytest.mark.parametrize("scope", ["today", "always"])
def test_going_over_the_budget_is_a_note(swap_store, scope):  # noqa: F811
    ledger = swap_store.ledger
    planned = _own_foods(ledger)
    more = [(food_id, min(grams * 2, 1000)) for food_id, grams in planned.items()]
    cost = meal_edit.preview(ledger, swap_store, _edit(ledger, more, scope=scope), _today(ledger))["cost"]
    assert cost["after"] > cost["before"] > 0
    ledger.save_nutrition_budget(weekly_budget_egp=round(cost["before"]) + 1, low_budget=False)
    checked = meal_edit.preview(ledger, swap_store, _edit(ledger, more, scope=scope), _today(ledger))
    assert checked["state"] == "ready"
    assert checked["over_budget"] == round(cost["after"] - checked["weekly_budget"])
    less = [(food_id, max(grams / 2, 1)) for food_id, grams in planned.items()]
    assert meal_edit.preview(
        ledger, swap_store, _edit(ledger, less, scope=scope), _today(ledger),
    )["over_budget"] is None


@pytest.mark.parametrize("scope", ["today", "always"])
def test_the_doctors_number_is_never_passed(meals_store, scope):  # noqa: F811
    ledger = meals_store.ledger
    ledger.upsert_health_condition(
        "kidney_failure", status="saved", step=None, offer_id=None, doctor_protein_g=100, language="en",
    )
    assert nutrition.rebuild(ledger, nutrition.rebuild_preview(ledger)["plan_id"])["state"] == "rebuilt"
    planned = _own_foods(ledger)
    edit = _edit(ledger, [*list(planned.items())[1:], (next(iter(planned)), 900)], scope=scope)
    checked = meal_edit.preview(ledger, meals_store, edit, _today(ledger))
    assert checked["state"] == "protein_limit"
    assert checked["limit_g"] == 100 and checked["from_doctor"] is True and checked["protein_g"] > 100
    with pytest.raises(FoodSwapError) as refused:
        meal_edit.save(ledger, edit, _today(ledger))
    assert refused.value.message_code == "food_swap.doctor_protein_limit.v1"
    assert _own_foods(ledger) == planned


def test_a_restricted_food_is_refused_and_not_offered(meals_api):  # noqa: F811
    client, db, headers, _today_date = meals_api
    before = _enable(client, headers)
    with db.catalog_locked() as connection:
        connection.execute(
            "UPDATE foods SET allergens_json='[\"milk\"]', allergens_reviewed=1 WHERE id='alternative'",
        )
        connection.commit()
    offered = client.get("/nutrition/meals/edit/foods", headers=headers).json()["foods"]
    assert "alternative" in {row["food"]["id"] for row in offered}
    with db.open_ledger(_ledger_id(db)) as ledger:
        setup = ledger.get_meal_setup()
        restrictions = {**setup["restrictions"], "allergies": ["milk"]}
        original = type(ledger).get_meal_setup
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(type(ledger), "get_meal_setup", lambda self: {**original(self), "restrictions": restrictions})
        for query in ("", "Alternative"):
            offered = client.get("/nutrition/meals/edit/foods", headers=headers, params={"q": query}).json()["foods"]
            assert "alternative" not in {row["food"]["id"] for row in offered}
        refused = client.post(
            "/nutrition/meals/edit", headers=headers, json=_body(before, [("protein", 90), ("alternative", 50)]),
        )
    assert refused.status_code == 409
    assert refused.json()["message_code"] == "food_swap.food_not_allowed.v1"
    assert _today_plan(client, headers) == before


# --- who, when, and the way back ---------------------------------------------------


def test_only_the_shown_plan_and_the_current_day_can_be_changed(meals_api):  # noqa: F811
    client, _db, headers, today = meals_api
    plan = _enable(client, headers)
    foods = [("protein", 90)]
    old = client.post("/nutrition/meals/edit", headers=headers,
                      json=_body(plan, foods, plan_version_id=plan["plan_version_id"] - 1))
    assert (old.status_code, old.json()["message_code"]) == (409, "food_swap.plan_changed.v1")
    late = client.post("/nutrition/meals/edit", headers=headers,
                       json=_body(plan, foods, entry_date=(today - timedelta(days=1)).isoformat()))
    assert (late.status_code, late.json()["message_code"]) == (409, "food_swap.only_for_today.v1")
    for bad in ([], [("protein", 0)], [("protein", 1001)], [("protein", 50), ("protein", 60)]):
        assert client.post(
            "/nutrition/meals/edit", headers=headers, json=_body(plan, bad),
        ).status_code == 422
    assert _today_plan(client, headers) == plan


def test_it_is_part_of_lifter_pro_and_can_be_switched_off(meals_api, monkeypatch):  # noqa: F811
    client, _db, headers, _today_date = meals_api
    plan = _enable(client, headers)
    body = _body(plan, [("protein", 90)])
    monkeypatch.setenv("LIFTER_CLOSED_TRIAL_OVERRIDE", "0")
    assert _today_plan(client, headers)["can_edit_meals"] is False
    refused = client.post("/nutrition/meals/edit", headers=headers, json=body)
    assert (refused.status_code, refused.json()["message_code"]) == (403, "meal_edit.pro_required.v1")

    monkeypatch.setenv("LIFTER_CLOSED_TRIAL_OVERRIDE", "1")
    monkeypatch.setenv("MEAL_EDIT_ENABLED", "0")
    assert _today_plan(client, headers)["can_edit_meals"] is False
    assert client.post("/nutrition/meals/edit", headers=headers, json=body).status_code == 409


def test_a_coach_plan_cannot_be_changed(meals_store, monkeypatch):  # noqa: F811
    ledger = meals_store.ledger
    edit = _edit(ledger, [(next(iter(_own_foods(ledger))), 90)])
    monkeypatch.setattr(food_swaps, "_resolved_plan_state", lambda _ledger: {"state": "coach"})
    with pytest.raises(FoodSwapPermissionError):
        meal_edit.save(ledger, edit, _today(ledger))


def test_the_edit_event_holds_no_food_details(meals_api, recording_analytics):  # noqa: F811
    client, _db, headers, _today_date = meals_api
    plan = _enable(client, headers)
    _save(client, headers, _body(plan, [("protein", 90)]))
    events = [event for event in recording_analytics.events if event["event"] == "nutrition_meal_edited"]
    assert len(events) == 1
    assert "protein" not in json.dumps(events[0]["properties"])


def test_v85_to_v86_migration_matches_a_fresh_ledger(meals_api, tmp_path):  # noqa: F811
    _client, db, _headers, today = meals_api
    ddl = "SELECT sql FROM sqlite_master WHERE type='table' AND name='nutrition_today_meals'"
    with db.open_ledger(_ledger_id(db)) as ledger:
        conn = ledger.conn
        fresh = conn.execute(ddl).fetchone()[0]
        ledger.change_water_glasses(today, 1)
        conn.execute("DROP TABLE nutrition_today_meals")
        set_ledger_schema_version(conn, 85)
        conn.commit()
        apply_lazy_migrations(conn, "v85-upgrade", tmp_path / "ledgers", tmp_path / "backups")
        assert get_ledger_schema_version(conn) == CURRENT_LEDGER_SCHEMA_VERSION == 93
        assert conn.execute(ddl).fetchone()[0] == fresh
        assert ledger.get_water_glasses(today) == 1
