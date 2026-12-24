"""#1191: Structured message codes for every food-swap HTTP refusal."""

import json
from datetime import timedelta

from database.ledger.nutrition import NutritionPlanVersion
from service import food_swaps, meal_rules
from tests.test_food_swaps_api import _swap, _target
from tests.test_meals_api import _enable, _ledger_id, meals_api  # noqa: F401
from tests.test_nutrition_api import api  # noqa: F401


def _assert_swap_error(response, *, status_code: int, code: str, detail: str):
    assert response.status_code == status_code, response.text
    body = response.json()
    assert body["detail"] == detail
    assert body["message_code"] == code
    assert body["message_params"] == {}
    assert body["message_fallback"] == detail


def test_breakfast_needs_eggs_message_code(meals_api, monkeypatch):
    client, _db, headers, _today = meals_api
    plan = _enable(client, headers)
    monkeypatch.setattr(meal_rules, "rules_for", lambda ledger, staples=None: {"stub": True})
    monkeypatch.setattr(meal_rules, "animal_protein_mode_for", lambda *args, **kwargs: "eggs")
    monkeypatch.setattr(meal_rules, "swap_breaks_animal_rule", lambda *args, **kwargs: True)

    response = _swap(client, headers, plan)

    _assert_swap_error(
        response,
        status_code=409,
        code="food_swap.breakfast_needs_eggs.v1",
        detail="Breakfast needs eggs and cannot include meat, chicken, or fish. Choose eggs.",
    )


def test_breakfast_needs_dairy_message_code(meals_api, monkeypatch):
    client, _db, headers, _today = meals_api
    plan = _enable(client, headers)
    monkeypatch.setattr(meal_rules, "rules_for", lambda ledger, staples=None: {"stub": True})
    monkeypatch.setattr(meal_rules, "animal_protein_mode_for", lambda *args, **kwargs: "dairy")
    monkeypatch.setattr(meal_rules, "swap_breaks_animal_rule", lambda *args, **kwargs: True)

    response = _swap(client, headers, plan)

    _assert_swap_error(
        response,
        status_code=409,
        code="food_swap.breakfast_needs_dairy.v1",
        detail="Breakfast needs dairy and cannot include meat, chicken, or fish. Choose milk, yogurt, or cheese.",
    )


def test_main_meal_needs_animal_protein_message_code(meals_api, monkeypatch):
    client, _db, headers, _today = meals_api
    plan = _enable(client, headers)
    monkeypatch.setattr(meal_rules, "rules_for", lambda ledger, staples=None: {"stub": True})
    monkeypatch.setattr(meal_rules, "animal_protein_mode_for", lambda *args, **kwargs: "animal")
    monkeypatch.setattr(meal_rules, "swap_breaks_animal_rule", lambda *args, **kwargs: True)

    response = client.post(
        "/nutrition/meals/swap",
        headers=headers,
        json={**_target(plan), "slot": "lunch", "food_id": "alternative"},
    )

    _assert_swap_error(
        response,
        status_code=409,
        code="food_swap.main_meal_needs_animal_protein.v1",
        detail="Lunch and dinner need an animal protein. Choose meat, chicken, fish, eggs, or dairy.",
    )


def test_doctor_protein_limit_message_code(meals_api, monkeypatch):
    client, _db, headers, _today = meals_api
    plan = _enable(client, headers)
    monkeypatch.setattr(food_swaps, "_variants_exceed_doctor_protein", lambda ledger, variants: True)

    response = _swap(client, headers, plan)

    _assert_swap_error(
        response,
        status_code=409,
        code="food_swap.doctor_protein_limit.v1",
        detail=food_swaps.DOCTOR_PROTEIN_LIMIT_MESSAGE,
    )


def test_plan_changed_message_code(meals_api):
    client, _db, headers, _today = meals_api
    plan = _enable(client, headers)

    response = client.post(
        "/nutrition/meals/swap",
        headers=headers,
        json={**_target(plan), "plan_version_id": plan["plan_version_id"] + 99, "food_id": "alternative"},
    )

    _assert_swap_error(
        response,
        status_code=409,
        code="food_swap.plan_changed.v1",
        detail="The Nutrition plan changed. Refresh meals and try again.",
    )


def test_day_type_changed_message_code(meals_api):
    client, _db, headers, today = meals_api
    plan = _enable(client, headers)
    other_day_type = "rest_day" if plan["day_type"] == "training_day" else "training_day"

    response = client.post(
        "/nutrition/meals/swap",
        headers=headers,
        json={
            **_target(plan),
            "day_type": other_day_type,
            "food_id": "alternative",
            "scope": "today",
            "entry_date": today.isoformat(),
        },
    )

    _assert_swap_error(
        response,
        status_code=409,
        code="food_swap.day_type_changed.v1",
        detail="The day type changed. Refresh meals and try again.",
    )


def test_restrictions_or_library_changed_message_code(meals_api):
    client, db, headers, _today = meals_api
    plan = _enable(client, headers)
    with db.catalog_locked() as connection:
        connection.execute("UPDATE foods SET hidden=1 WHERE id='protein'")
        connection.commit()

    response = _swap(client, headers, plan)

    _assert_swap_error(
        response,
        status_code=409,
        code="food_swap.restrictions_or_library_changed.v1",
        detail="Food restrictions or the Food library changed. Refresh meals and try again.",
    )


def test_food_not_allowed_message_code(meals_api):
    client, db, headers, _today = meals_api
    plan = _enable(client, headers)
    with db.catalog_locked() as connection:
        connection.execute("UPDATE foods SET hidden=1 WHERE id='alternative'")
        connection.commit()

    response = _swap(client, headers, plan)

    _assert_swap_error(
        response,
        status_code=409,
        code="food_swap.food_not_allowed.v1",
        detail="This food is restricted, hidden, or is not a reviewed Staple food.",
    )


def test_wrong_meal_part_message_code(meals_api):
    client, _db, headers, _today = meals_api
    plan = _enable(client, headers)

    response = _swap(client, headers, plan, food_id="carb")

    _assert_swap_error(
        response,
        status_code=409,
        code="food_swap.wrong_meal_part.v1",
        detail="Swap a protein for another protein.",
    )


def test_same_food_message_code(meals_api):
    client, _db, headers, _today = meals_api
    plan = _enable(client, headers)

    response = _swap(client, headers, plan, food_id="protein")

    _assert_swap_error(
        response,
        status_code=409,
        code="food_swap.same_food.v1",
        detail="Choose a different food for the Food swap.",
    )


def test_only_for_today_message_code(meals_api):
    client, _db, headers, today = meals_api
    plan = _enable(client, headers)
    yesterday = (today - timedelta(days=1)).isoformat()

    swap_response = client.post(
        "/nutrition/meals/swap",
        headers=headers,
        json={
            **_target(plan),
            "food_id": "alternative",
            "scope": "today",
            "entry_date": yesterday,
        },
    )
    _assert_swap_error(
        swap_response,
        status_code=409,
        code="food_swap.only_for_today.v1",
        detail="Today's swap can only be made for today.",
    )

    undo_response = client.delete(
        "/nutrition/meals/swap",
        headers=headers,
        params={
            "entry_date": yesterday,
            "day_type": plan["day_type"],
            "slot": "breakfast",
            "role": "protein",
        },
    )
    _assert_swap_error(
        undo_response,
        status_code=409,
        code="food_swap.only_for_today.v1",
        detail="Today's swap can only be undone for today.",
    )


def test_not_own_plan_message_code(meals_api):
    client, db, headers, _today = meals_api
    _enable(client, headers)
    with db.open_ledger(_ledger_id(db)) as ledger:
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
    plan = client.get("/nutrition/meals", headers=headers).json()

    response = _swap(client, headers, plan)

    _assert_swap_error(
        response,
        status_code=403,
        code="food_swap.not_own_plan.v1",
        detail="Food swaps require your own Nutrition plan and Nutrition authority.",
    )


def test_meals_unavailable_message_code(meals_api):
    client, _db, headers, _today = meals_api
    plan = client.get("/nutrition/meals", headers=headers).json()

    response = _swap(client, headers, plan)

    _assert_swap_error(
        response,
        status_code=409,
        code="food_swap.meals_unavailable.v1",
        detail="Meals aren't available yet.",
    )
