"""Ticket #1185: carried-over swaps follow meal combinations, weekly limits, and doctor protein."""

from __future__ import annotations

import copy
import json
from datetime import date

import pytest
from langchain_core.messages import HumanMessage

from agent import assistant_graph
from agent.assistant_graph import stream_assistant_turn
from core.meal_combinations import (
    load_meal_combinations,
    meal_matches_combination,
    validate_meal_combinations,
)
from core.meal_generator import MealGenerationInput, generate_meals
from database.ledger.nutrition import NutritionMealGenerationCacheKey, NutritionPlanVersion
from database.ledger.nutrition_meals import (
    _variant_fingerprint,
    generate_variants,
    materialize_plan_meals,
    resolve_variant,
)
from database.ledger.nutrition_swap_foods import library_food
from service import meal_rules, nutrition
from tests.test_1159_swap_rules import (
    BEEF,
    BOILED_EGGS,
    BREAD,
    CANNED_TUNA,
    CHICKEN,
    CUCUMBER,
    GIZZARDS,
    LIVER,
    OILY_FISH,
    PASTA,
    RICE,
    TOMATO,
    _combo_catalog_sources,
    _make_full_meal,
    _make_full_variant,
    _seed_combo_store,
)
from tests.test_808_routing_swaps import (  # noqa: F401 - fixtures used by name
    program_store,
)

# Real FNDDS ids from the production incident (#1185) + vegetarian main protein + personal food.
FLOUR = "789951"
BLACK_BEANS = "175237"
CANOLA_OIL = "2710188"
COTTAGE_CHEESE = "172179"
LENTILS = "2707425"
PERSONAL_FLATBREAD = "9900001"  # Non-staple personal/searched food (staple_roles=[])

TRAINING_DATE = date(2026, 12, 21)  # Monday (isoweekday=1, in weekdays=(1, 3, 5))
REST_DATE = date(2026, 12, 22)      # Tuesday (isoweekday=2, not in weekdays=(1, 3, 5))

PROFILE = {
    "age": 30,
    "height_cm": 180.0,
    "weight_kg": 85.0,
    "gender": "male",
    "weekly_frequency": 3,
}
SETUP = {
    "sex": "male",
    "daily_activity": "mostly_sitting",
    "screening": {
        "pregnant_or_breastfeeding": False,
        "medical_condition": False,
        "eating_disorder": False,
    },
}

_NON_VEG_CATEGORIES = {
    CHICKEN: "Poultry",
    BEEF: "Beef",
    GIZZARDS: "Organ meats",
    LIVER: "Organ meats",
    CANNED_TUNA: "Fish",
    OILY_FISH: "Fish",
}


def _sources_with_incident_foods():
    """Combo catalog plus the real-case foods (flour, black beans, canola oil, cottage cheese, lentils, personal)."""
    base = [
        {**row, "category": _NON_VEG_CATEGORIES.get(row["id"], row.get("category", "Food"))}
        for row in _combo_catalog_sources()
    ]
    extra = [
        {
            "id": FLOUR, "name": "All-purpose wheat flour", "arabic_name": "دقيق قمح",
            "category": "Cereal Grains and Pasta", "role": "carb",
            "protein_g": 10.3, "carbohydrate_g": 76.3, "fat_g": 1.0, "energy_kcal": 364,
        },
        {
            "id": BLACK_BEANS, "name": "Boiled black beans", "arabic_name": "فاصوليا سوداء مسلوقة",
            "category": "Legumes and Legume Products", "role": "breakfast_protein|main_protein",
            "protein_g": 8.9, "carbohydrate_g": 23.7, "fat_g": 0.5, "energy_kcal": 132,
        },
        {
            "id": CANOLA_OIL, "name": "Canola oil", "arabic_name": "زيت كانولا",
            "category": "Fats and Oils", "role": "vegetable_fat",
            "protein_g": 0.0, "carbohydrate_g": 0.0, "fat_g": 100.0, "energy_kcal": 884,
            "portion_label": "tbsp", "portion_grams": 5,
        },
        {
            "id": COTTAGE_CHEESE, "name": "Creamed cottage cheese", "arabic_name": "جبن قريش كامل الدسم",
            "category": "Dairy and Egg Products", "role": "breakfast_protein|main_protein",
            "protein_g": 11.1, "carbohydrate_g": 3.4, "fat_g": 4.3, "energy_kcal": 98,
        },
        {
            "id": LENTILS, "name": "Cooked lentils", "arabic_name": "عدس مطبوخ",
            "category": "Legumes and Legume Products", "role": "main_protein",
            "protein_g": 9.0, "carbohydrate_g": 20.1, "fat_g": 0.4, "energy_kcal": 116,
        },
        {
            "id": PERSONAL_FLATBREAD, "name": "Homemade oat flatbread", "arabic_name": "",
            "category": "Baked Products", "role": "",
            "protein_g": 8.0, "carbohydrate_g": 48.0, "fat_g": 2.0, "energy_kcal": 242,
            "portion_label": "piece", "portion_grams": 80,
        },
    ]
    return [*base, *extra]


def _save_plan_version(ledger, active, *, targets=None, meals=None, author=None, authority_assignment_id=None):
    snapshot = ledger.get_nutrition_goal_offer_snapshot(active["id"])
    with ledger.ledger_transaction(immediate=True):
        ledger.save_nutrition_plan(
            NutritionPlanVersion(
                goal=active["goal"],
                reason=json.loads(active["goal_reason_data_json"]),
                intensity=active["intensity"],
                daily_activity=active["daily_activity"],
                targets=targets if targets is not None else json.loads(active["targets_json"]),
                author=author or active["author"],
                provenance="coach" if (author or active["author"]) == "Coach" else active["provenance"],
                authority_assignment_id=(
                    authority_assignment_id
                    if authority_assignment_id is not None
                    else active["authority_assignment_id"]
                ),
                meals=meals,
                goal_source_snapshot=json.loads(snapshot[0]) if snapshot else None,
            )
        )
    return ledger.get_active_nutrition_plan()


def _meal_food_ids(variant):
    return {str(f["id"]) for meal in variant.get("meals", []) for f in meal.get("foods", [])}


def _slot_food_ids(variant, slot):
    meal = next(m for m in variant["meals"] if m["slot"] == slot)
    return {f.get("role"): str(f["id"]) for f in meal["foods"] if f.get("role")}


def _forbid_model(monkeypatch):
    class _NeverCalledModel:
        def bind_tools(self, _tools):
            return self

        def invoke(self, _messages):
            raise AssertionError("Model must not be called in deterministic #1185 tests")

        def stream(self, _messages):
            raise AssertionError("Model must not be called in deterministic #1185 tests")

    monkeypatch.setattr(assistant_graph, "llm", _NeverCalledModel())
    monkeypatch.setattr(
        assistant_graph, "get_llm", lambda *_args, **_kwargs: _NeverCalledModel(), raising=False,
    )


# --- 1. Real production case --------------------------------------------------


def test_real_case_vegetarian_rebuild_drops_flour_and_stays_under_100g_protein(program_store, tmp_path):
    store = _seed_combo_store(
        program_store,
        tmp_path,
        sources=_sources_with_incident_foods(),
        profile=PROFILE,
        setup=SETUP,
        weekdays=(1, 3, 5),
    )
    ledger = store.ledger
    with ledger.ledger_transaction(immediate=True):
        ledger.save_meal_setup({
            "meal_count": 3,
            "training_time": "evening",
            "restrictions": {"allergies": [], "dislikes": [], "vegetarian": True},
        })

    # Previous version at 133 g protein (pre-rules payload, no generation_requests)
    # carrying the exact swaps from the real incident.
    active = ledger.get_active_nutrition_plan()
    old_targets = {
        **json.loads(active["targets_json"]),
        "calories": 2100,
        "protein_g": 133,
        "carbs_g": 240,
        "fat_g": 65,
    }
    incident_swaps = {
        "training_day": {
            "breakfast": {"carb": FLOUR},
            "lunch": {"protein": BLACK_BEANS, "carb": FLOUR, "vegetable_fat": CANOLA_OIL},
            "dinner": {"protein": COTTAGE_CHEESE, "carb": FLOUR},
        },
        "rest_day": {
            "lunch": {"protein": BLACK_BEANS, "carb": PASTA},
        },
    }
    _save_plan_version(
        ledger,
        active,
        targets=old_targets,
        meals={"enabled": True, "variants": {}, "swaps": incident_swaps, "targets_changed": False},
    )

    # Doctor sets 100 g protein limit and rebuilds the plan (meals=None carries swaps via meals_for_version).
    ledger.upsert_health_condition(
        "kidney_failure",
        status="saved",
        step=None,
        offer_id=None,
        doctor_protein_g=100,
        language="en",
    )
    assert nutrition.reapply_health_rules(ledger, TRAINING_DATE) is True

    rebuilt = ledger.get_active_nutrition_plan()
    assert json.loads(rebuilt["targets_json"])["protein_g"] == 100
    assert json.loads(rebuilt["meals_json"]).get("swaps_from_before_rules") == {
        "training_day": True,
        "rest_day": True,
    }

    # Materialize both day types (training day first, then rest day).
    rebuilt = materialize_plan_meals(ledger, rebuilt, "training_day")
    rebuilt = materialize_plan_meals(ledger, rebuilt, "rest_day")
    payload = json.loads(rebuilt["meals_json"])
    rules = load_meal_combinations()
    assert "swaps_from_before_rules" not in payload

    for day_type in ("training_day", "rest_day"):
        variant = payload["variants"][day_type]
        assert variant["status"] == "ready"
        assert FLOUR not in _meal_food_ids(variant)
        assert BLACK_BEANS not in _meal_food_ids(variant)
        assert variant["totals"]["protein_g"] <= 100.0 + 1e-6
        for meal in variant["meals"]:
            assert meal_matches_combination(rules, meal["slot"], meal["foods"], strict=True)
        # Saved payload swaps must not list dropped foods.
        saved_day_swaps = payload.get("swaps", {}).get(day_type, {})
        for roles in saved_day_swaps.values():
            assert FLOUR not in roles.values()
            assert BLACK_BEANS not in roles.values()


# --- 2. Personal food & searched ungrouped food on a plan WITH rules ----------


def test_personal_and_searched_ungrouped_food_on_rules_plan_survive_two_rebuilds(
    program_store, tmp_path, monkeypatch,
):
    store = _seed_combo_store(
        program_store,
        tmp_path,
        sources=_sources_with_incident_foods(),
        profile=PROFILE,
        setup=SETUP,
        weekdays=(1, 3, 5),
    )
    ledger = store.ledger
    active = ledger.get_active_nutrition_plan()
    targets = json.loads(active["targets_json"])

    # Plan built WITH rules where the Player chose a personal food (breakfast carb)
    # and a searched ungrouped food (black beans in lunch protein).
    payload_with_rules = generate_variants(ledger, targets, {})
    payload_with_rules["swaps"] = {
        "training_day": {
            "breakfast": {"carb": PERSONAL_FLATBREAD},
            "lunch": {"protein": BLACK_BEANS},
        },
        "rest_day": {},
    }
    v_rules = _save_plan_version(ledger, active, meals=payload_with_rules)

    # Rebuild 1 (new targets): no swaps_from_before_rules mark because v_rules had rules.
    t2 = {**targets, "calories": int(targets["calories"]) + 40}
    v_r1 = _save_plan_version(ledger, v_rules, targets=t2, meals=None)
    assert "swaps_from_before_rules" not in json.loads(v_r1["meals_json"])
    v_r1 = materialize_plan_meals(ledger, v_r1, "training_day")
    v_r1 = materialize_plan_meals(ledger, v_r1, "rest_day")
    p1 = json.loads(v_r1["meals_json"])
    assert _slot_food_ids(p1["variants"]["training_day"], "breakfast")["carb"] == PERSONAL_FLATBREAD
    assert _slot_food_ids(p1["variants"]["training_day"], "lunch")["protein"] == BLACK_BEANS

    # Chat rebuild must NOT call this plan rule-breaking.
    assert nutrition.saved_meals_break_rules(ledger, v_r1) is False
    # Align targets to profile so rebuild_preview checks saved_meals_break_rules.
    v_aligned = _save_plan_version(ledger, v_r1, targets=targets, meals=p1)
    assert nutrition.saved_meals_break_rules(ledger, v_aligned) is False
    _forbid_model(monkeypatch)
    state = {
        "messages": [HumanMessage(content="rebuild my nutrition plan")],
        "display_language": "en",
        "player_account_id": None,
    }
    reply = "".join(stream_assistant_turn(state, ledger=ledger, store=store))
    assert state["intent"] == "nutrition_rebuild"
    assert "already match your current profile" in reply
    # The offer of different meals (#1241), not the one that replaces rule-breaking meals.
    assert [action["label_en"] for action in state["reply_actions"]] == ["Yes, new meals", "No"]
    assert ledger.get_pending_nutrition_rebuild()["different_meals"] is True
    assert "old swaps won't carry over" not in reply.lower()
    # Nothing is replaced before the Player says yes.
    saved = json.loads(ledger.get_active_nutrition_plan()["meals_json"])
    training_day = saved["variants"]["training_day"]
    assert _slot_food_ids(training_day, "breakfast")["carb"] == PERSONAL_FLATBREAD
    assert _slot_food_ids(training_day, "lunch")["protein"] == BLACK_BEANS

    # Rebuild 2: both personal food and black beans still survive!
    t3 = {**targets, "calories": int(targets["calories"]) + 80}
    v_r2 = _save_plan_version(ledger, v_r1, targets=t3, meals=None)
    v_r2 = materialize_plan_meals(ledger, v_r2, "training_day")
    p2 = json.loads(v_r2["meals_json"])
    assert _slot_food_ids(p2["variants"]["training_day"], "breakfast")["carb"] == PERSONAL_FLATBREAD
    assert _slot_food_ids(p2["variants"]["training_day"], "lunch")["protein"] == BLACK_BEANS


# --- 3. Strict check once for swaps from before rules -------------------------


def test_black_beans_dropped_from_pre_rules_plan_while_personal_food_kept(program_store, tmp_path):
    store = _seed_combo_store(
        program_store,
        tmp_path,
        sources=_sources_with_incident_foods(),
        profile=PROFILE,
        setup=SETUP,
        weekdays=(1, 3, 5),
    )
    ledger = store.ledger
    active = ledger.get_active_nutrition_plan()
    targets = json.loads(active["targets_json"])

    # Pre-rules plan (rules=None) with BOTH black beans (ungrouped staple) and personal food.
    pre_rules = generate_variants(
        ledger,
        targets,
        {
            "variants": {},
            "swaps": {
                "training_day": {
                    "breakfast": {"carb": PERSONAL_FLATBREAD},
                    "lunch": {"protein": BLACK_BEANS},
                },
                "rest_day": {},
            },
        },
    )
    for frozen in pre_rules["generation_requests"].values():
        frozen["rules"] = None
    v_pre = _save_plan_version(ledger, active, meals=pre_rules)

    # Rebuild onto rules: marked strict -> black beans dropped, personal food kept, mark cleared.
    t2 = {**targets, "calories": int(targets["calories"]) + 40}
    v_new = _save_plan_version(ledger, v_pre, targets=t2, meals=None)
    assert json.loads(v_new["meals_json"]).get("swaps_from_before_rules") == {"training_day": True}

    v_mat = materialize_plan_meals(ledger, v_new, "training_day")
    payload = json.loads(v_mat["meals_json"])
    variant = payload["variants"]["training_day"]
    assert BLACK_BEANS not in _meal_food_ids(variant)
    assert _slot_food_ids(variant, "breakfast")["carb"] == PERSONAL_FLATBREAD
    assert "swaps_from_before_rules" not in payload


def test_pre_rules_mark_persists_for_unbuilt_day_across_new_version(program_store, tmp_path):
    store = _seed_combo_store(
        program_store,
        tmp_path,
        sources=_sources_with_incident_foods(),
        profile=PROFILE,
        setup=SETUP,
        weekdays=(1, 3, 5),
    )
    ledger = store.ledger
    active = ledger.get_active_nutrition_plan()
    targets = json.loads(active["targets_json"])

    # Pre-rules plan with black beans on both day types.
    v_pre = _save_plan_version(
        ledger,
        active,
        meals={
            "enabled": True,
            "variants": {},
            "swaps": {
                "training_day": {"lunch": {"protein": BLACK_BEANS}},
                "rest_day": {"lunch": {"protein": BLACK_BEANS}},
            },
            "targets_changed": False,
        },
    )

    # Rebuild 1: both days marked.
    t2 = {**targets, "calories": int(targets["calories"]) + 30}
    v_r1 = _save_plan_version(ledger, v_pre, targets=t2, meals=None)
    assert json.loads(v_r1["meals_json"]).get("swaps_from_before_rules") == {
        "training_day": True,
        "rest_day": True,
    }

    # Build only training_day -> training_day mark clears, rest_day mark remains.
    v_r1 = materialize_plan_meals(ledger, v_r1, "training_day")
    p_after_train = json.loads(v_r1["meals_json"])
    assert BLACK_BEANS not in _meal_food_ids(p_after_train["variants"]["training_day"])
    assert p_after_train.get("swaps_from_before_rules") == {"rest_day": True}

    # Save another version before rest_day is built -> rest_day mark stays!
    t3 = {**targets, "calories": int(targets["calories"]) + 60}
    v_r2 = _save_plan_version(ledger, v_r1, targets=t3, meals=None)
    assert json.loads(v_r2["meals_json"]).get("swaps_from_before_rules") == {"rest_day": True}

    # Later read on rest_day builds it strictly: black beans dropped and mark cleared.
    v_r2 = materialize_plan_meals(ledger, v_r2, "rest_day")
    p_after_rest = json.loads(v_r2["meals_json"])
    assert BLACK_BEANS not in _meal_food_ids(p_after_rest["variants"]["rest_day"])
    assert "swaps_from_before_rules" not in p_after_rest


# --- 4. Flour (never_alone) dropped in both cases & validator checks ----------


def test_flour_dropped_on_both_rules_and_pre_rules_plans(program_store, tmp_path):
    store = _seed_combo_store(
        program_store,
        tmp_path,
        sources=_sources_with_incident_foods(),
        profile=PROFILE,
        setup=SETUP,
        weekdays=(1, 3, 5),
    )
    ledger = store.ledger
    active = ledger.get_active_nutrition_plan()
    targets = json.loads(active["targets_json"])

    # Case A: plan WITH rules carrying flour -> still dropped even without pre-rules mark.
    p_with_rules = generate_variants(ledger, targets, {})
    p_with_rules["swaps"] = {"training_day": {"breakfast": {"carb": FLOUR}}, "rest_day": {}}
    v_rules = _save_plan_version(ledger, active, meals=p_with_rules)
    t2 = {**targets, "calories": int(targets["calories"]) + 30}
    v_from_rules = _save_plan_version(ledger, v_rules, targets=t2, meals=None)
    assert "swaps_from_before_rules" not in json.loads(v_from_rules["meals_json"])
    v_from_rules = materialize_plan_meals(ledger, v_from_rules, "training_day")
    assert FLOUR not in _meal_food_ids(json.loads(v_from_rules["meals_json"])["variants"]["training_day"])

    # Case B: plan WITHOUT rules carrying flour -> dropped too.
    v_no_rules = _save_plan_version(
        ledger,
        v_from_rules,
        meals={
            "enabled": True,
            "variants": {},
            "swaps": {"training_day": {"breakfast": {"carb": FLOUR}}, "rest_day": {}},
            "targets_changed": False,
        },
    )
    t3 = {**targets, "calories": int(targets["calories"]) + 60}
    v_from_no_rules = _save_plan_version(ledger, v_no_rules, targets=t3, meals=None)
    v_from_no_rules = materialize_plan_meals(ledger, v_from_no_rules, "training_day")
    assert FLOUR not in _meal_food_ids(json.loads(v_from_no_rules["meals_json"])["variants"]["training_day"])


def test_validator_rejects_unknown_or_grouped_never_alone_id():
    base = load_meal_combinations()

    with_unknown = copy.deepcopy(base)
    with_unknown["never_alone"] = [*with_unknown.get("never_alone", []), "999999999"]
    with pytest.raises(ValueError, match="unknown food id"):
        validate_meal_combinations(with_unknown)

    with_grouped = copy.deepcopy(base)
    with_grouped["never_alone"] = [*with_grouped.get("never_alone", []), CHICKEN]
    with pytest.raises(ValueError, match="must not be in any group"):
        validate_meal_combinations(with_grouped)


# --- 5. Good swaps match normal path; bad swap dropped within/across meals ----


def test_only_good_swaps_match_normal_generation_path_exactly(program_store, tmp_path):
    store = _seed_combo_store(
        program_store,
        tmp_path,
        sources=_sources_with_incident_foods(),
        profile=PROFILE,
        setup=SETUP,
        weekdays=(1, 3, 5),
    )
    ledger = store.ledger
    active = ledger.get_active_nutrition_plan()
    targets = json.loads(active["targets_json"])

    base_payload = generate_variants(ledger, targets, {})
    base_train = resolve_variant(ledger, active, base_payload, "training_day")
    base_lunch = next(m for m in base_train["meals"] if m["slot"] == "lunch")
    lunch_veg_id = next(str(f["id"]) for f in base_lunch["foods"] if f.get("role") == "vegetable_fat")
    good_veg = CUCUMBER if lunch_veg_id != CUCUMBER else TOMATO

    # Plan WITH rules carrying only a good swap (no mark, no never-alone).
    p_rules = generate_variants(ledger, targets, {})
    p_rules["swaps"] = {"training_day": {"lunch": {"vegetable_fat": good_veg}}, "rest_day": {}}
    v_rules = _save_plan_version(ledger, active, meals=p_rules)
    t2 = {**targets, "calories": int(targets["calories"]) + 30}
    v_new = _save_plan_version(ledger, v_rules, targets=t2, meals=None)
    new_payload = json.loads(v_new["meals_json"])

    resolved = resolve_variant(ledger, v_new, new_payload, "training_day")
    normal_request = MealGenerationInput(**new_payload["generation_requests"]["training_day"])
    expected_normal = generate_meals(normal_request)
    assert resolved == expected_normal
    assert _slot_food_ids(resolved, "lunch")["vegetable_fat"] == good_veg


def test_good_swap_kept_while_bad_swap_dropped_across_and_within_meals(program_store, tmp_path):
    store = _seed_combo_store(
        program_store,
        tmp_path,
        sources=_sources_with_incident_foods(),
        profile=PROFILE,
        setup=SETUP,
        weekdays=(1, 3, 5),
    )
    ledger = store.ledger
    active = ledger.get_active_nutrition_plan()

    base_payload = generate_variants(ledger, json.loads(active["targets_json"]), {})
    base_train = resolve_variant(ledger, active, base_payload, "training_day")
    base_lunch = next(m for m in base_train["meals"] if m["slot"] == "lunch")
    lunch_veg_id = next(str(f["id"]) for f in base_lunch["foods"] if f.get("role") == "vegetable_fat")
    good_lunch_veg = CUCUMBER if lunch_veg_id != CUCUMBER else TOMATO

    carried = {
        "training_day": {
            "breakfast": {"carb": FLOUR},
            "lunch": {"carb": FLOUR, "vegetable_fat": good_lunch_veg},
        },
        "rest_day": {},
    }
    v_old = _save_plan_version(
        ledger,
        active,
        meals={"enabled": True, "variants": {}, "swaps": carried, "targets_changed": False},
    )
    new_targets = {**json.loads(v_old["targets_json"]), "calories": int(json.loads(v_old["targets_json"])["calories"]) + 50}
    v_new = _save_plan_version(ledger, v_old, targets=new_targets, meals=None)
    v_mat = materialize_plan_meals(ledger, v_new, "training_day")
    payload = json.loads(v_mat["meals_json"])
    variant = payload["variants"]["training_day"]

    assert variant["status"] == "ready"
    assert FLOUR not in _meal_food_ids(variant)
    assert _slot_food_ids(variant, "lunch")["vegetable_fat"] == good_lunch_veg
    rules = load_meal_combinations()
    for meal in variant["meals"]:
        assert meal_matches_combination(rules, meal["slot"], meal["foods"], strict=True)

    saved_swaps = payload["swaps"]["training_day"]
    assert saved_swaps.get("breakfast", {}) == {}
    assert saved_swaps["lunch"] == {"vegetable_fat": good_lunch_veg}


# --- 6. Dropped swap does not return after a second rebuild & stale cache -----


def test_dropped_swap_does_not_return_after_second_rebuild_and_old_cache_ignored(program_store, tmp_path):
    store = _seed_combo_store(
        program_store,
        tmp_path,
        sources=_sources_with_incident_foods(),
        profile=PROFILE,
        setup=SETUP,
        weekdays=(1, 3, 5),
    )
    ledger = store.ledger
    active = ledger.get_active_nutrition_plan()
    v1 = _save_plan_version(
        ledger,
        active,
        meals={
            "enabled": True,
            "variants": {},
            "swaps": {"training_day": {"breakfast": {"carb": FLOUR}}, "rest_day": {}},
            "targets_changed": False,
        },
    )

    t2 = {**json.loads(v1["targets_json"]), "calories": int(json.loads(v1["targets_json"])["calories"]) + 50}
    v2 = _save_plan_version(ledger, v1, targets=t2, meals=None)

    v2_payload = json.loads(v2["meals_json"])
    stale_variant = _make_full_variant([
        _make_full_meal("breakfast", [(BOILED_EGGS, "protein", 100), (BREAD, "carb", 100), (TOMATO, "vegetable_fat", 100)]),
    ])
    stale_variant["meals"][0]["foods"][1]["id"] = FLOUR
    stale_key = NutritionMealGenerationCacheKey(
        v2["created_at"][:10], v2["id"], "stale-v6-fingerprint", "training_day",
    )
    ledger.save_nutrition_meal_generation_cache(stale_key, stale_variant)

    req = MealGenerationInput(**v2_payload["generation_requests"]["training_day"])
    assert _variant_fingerprint(req, [], checked=True) != _variant_fingerprint(req, [], checked=False)
    assert _variant_fingerprint(req, [], checked=True, strict_swaps=True) != _variant_fingerprint(
        req, [], checked=True, strict_swaps=False,
    )

    v2_mat = materialize_plan_meals(ledger, v2, "training_day")
    p2 = json.loads(v2_mat["meals_json"])
    assert FLOUR not in _meal_food_ids(p2["variants"]["training_day"])
    assert FLOUR not in str(p2.get("swaps", {}).get("training_day", {}))

    t3 = {**t2, "calories": int(t2["calories"]) + 50}
    v3 = _save_plan_version(ledger, v2_mat, targets=t3, meals=None)
    p3 = json.loads(v3["meals_json"])
    assert FLOUR not in str(p3.get("swaps", {}).get("training_day", {}))
    assert FLOUR not in str(p3["generation_requests"]["training_day"]["swaps"])

    v3_mat = materialize_plan_meals(ledger, v3, "training_day")
    p3_mat = json.loads(v3_mat["meals_json"])
    assert FLOUR not in _meal_food_ids(p3_mat["variants"]["training_day"])


# --- 7. Day type built later (read on the other day type) follows rules -------


def test_day_type_built_later_on_other_day_read_follows_rules(program_store, tmp_path):
    store = _seed_combo_store(
        program_store,
        tmp_path,
        sources=_sources_with_incident_foods(),
        profile=PROFILE,
        setup=SETUP,
        weekdays=(1, 3, 5),
    )
    ledger = store.ledger
    active = ledger.get_active_nutrition_plan()
    v1 = _save_plan_version(
        ledger,
        active,
        meals={
            "enabled": True,
            "variants": {},
            "swaps": {
                "training_day": {"breakfast": {"carb": FLOUR}},
                "rest_day": {"breakfast": {"carb": FLOUR}},
            },
            "targets_changed": False,
        },
    )
    t2 = {**json.loads(v1["targets_json"]), "calories": int(json.loads(v1["targets_json"])["calories"]) + 40}
    _save_plan_version(ledger, v1, targets=t2, meals=None)

    train_state = nutrition.read(ledger, today=TRAINING_DATE)
    assert train_state["state"] == "ready"
    after_train = ledger.get_active_nutrition_plan()
    p_after_train = json.loads(after_train["meals_json"])
    assert "training_day" in p_after_train["variants"]
    assert "rest_day" not in p_after_train["variants"]
    assert FLOUR not in _meal_food_ids(p_after_train["variants"]["training_day"])

    rest_state = nutrition.read(ledger, today=REST_DATE)
    assert rest_state["state"] == "ready"
    after_rest = ledger.get_active_nutrition_plan()
    p_after_rest = json.loads(after_rest["meals_json"])
    assert "rest_day" in p_after_rest["variants"]
    assert FLOUR not in _meal_food_ids(p_after_rest["variants"]["rest_day"])
    assert FLOUR not in str(p_after_rest["swaps"].get("rest_day", {}))
    rules = load_meal_combinations()
    for meal in p_after_rest["variants"]["rest_day"]["meals"]:
        assert meal_matches_combination(rules, meal["slot"], meal["foods"], strict=True)


# --- 8. Weekly limits (gizzards, >4 eggs) and doctor's number -----------------


def test_swaps_exceeding_weekly_organ_meat_and_egg_limits_are_dropped(program_store, tmp_path):
    store = _seed_combo_store(
        program_store,
        tmp_path,
        sources=_sources_with_incident_foods(),
        profile=PROFILE,
        setup=SETUP,
        weekdays=(1, 3, 5),
    )
    ledger = store.ledger
    active = ledger.get_active_nutrition_plan()

    carried = {
        "training_day": {
            "breakfast": {"protein": BOILED_EGGS, "carb": BREAD, "vegetable_fat": TOMATO},
            "lunch": {"protein": GIZZARDS},
            "dinner": {"protein": BOILED_EGGS, "carb": BREAD, "vegetable_fat": TOMATO},
        },
        "rest_day": {
            "lunch": {"protein": GIZZARDS},
        },
    }
    v1 = _save_plan_version(
        ledger,
        active,
        meals={"enabled": True, "variants": {}, "swaps": carried, "targets_changed": False},
    )
    t2 = {**json.loads(v1["targets_json"]), "calories": int(json.loads(v1["targets_json"])["calories"]) + 30}
    v2 = _save_plan_version(ledger, v1, targets=t2, meals=None)
    v2 = materialize_plan_meals(ledger, v2, "training_day")
    v2 = materialize_plan_meals(ledger, v2, "rest_day")
    payload = json.loads(v2["meals_json"])

    for day_type in ("training_day", "rest_day"):
        assert GIZZARDS not in _meal_food_ids(payload["variants"][day_type])

    day_weights, sex, conditions = meal_rules.player_limit_context(ledger)
    excess = meal_rules.limit_excess(payload["variants"], day_weights, sex, conditions)
    assert excess["organ_meat_days"] == 0
    assert excess["whole_eggs"] == 0


def test_swap_exceeding_doctor_protein_dropped_while_good_swap_kept(program_store, tmp_path):
    store = _seed_combo_store(
        program_store,
        tmp_path,
        sources=_sources_with_incident_foods(),
        profile=PROFILE,
        setup=SETUP,
        weekdays=(1, 3, 5),
    )
    ledger = store.ledger
    ledger.upsert_health_condition(
        "kidney_failure", status="saved", step=None, offer_id=None, doctor_protein_g=80, language="en",
    )
    assert nutrition.reapply_health_rules(ledger, TRAINING_DATE) is True
    active = ledger.get_active_nutrition_plan()

    base_payload = generate_variants(ledger, json.loads(active["targets_json"]), {})
    base_train = resolve_variant(ledger, active, base_payload, "training_day")
    assert base_train["status"] == "ready"
    assert base_train["totals"]["protein_g"] <= 80.0 + 1e-6

    base_lunch = next(m for m in base_train["meals"] if m["slot"] == "lunch")
    lunch_veg_id = next(str(f["id"]) for f in base_lunch["foods"] if f.get("role") == "vegetable_fat")
    good_veg_id = CUCUMBER if lunch_veg_id != CUCUMBER else TOMATO
    good_veg = library_food(ledger, good_veg_id)

    base_dinner = next(m for m in base_train["meals"] if m["slot"] == "dinner")
    dinner_carb_id = next(str(f["id"]) for f in base_dinner["foods"] if f.get("role") == "carb")
    high_prot_carb = {
        **library_food(ledger, dinner_carb_id),
        "nutrients": {
            "energy_kcal": 250.0,
            "protein_g": 60.0,
            "carbohydrate_g": 1.0,
            "fat_g": 1.0,
        },
    }
    base_payload["deferred_swaps"] = {
        "training_day": [
            {"slot": "lunch", "role": "vegetable_fat", "food": good_veg},
            {"slot": "dinner", "role": "carb", "food": high_prot_carb},
        ],
    }
    v_with_deferred = _save_plan_version(ledger, active, meals=base_payload)
    v_mat = materialize_plan_meals(ledger, v_with_deferred, "training_day")
    mat_payload = json.loads(v_mat["meals_json"])
    variant = mat_payload["variants"]["training_day"]

    assert variant["status"] == "ready"
    assert variant["totals"]["protein_g"] <= 80.0 + 1e-6
    assert not nutrition.meals_exceed_doctor_protein(ledger, variant)
    assert _slot_food_ids(variant, "lunch")["vegetable_fat"] == good_veg_id
    remaining_deferred = mat_payload.get("deferred_swaps", {}).get("training_day", [])
    assert all(entry["slot"] != "dinner" for entry in remaining_deferred)
    assert any(entry["slot"] == "lunch" and entry["food"]["id"] == good_veg_id for entry in remaining_deferred)


# --- 9. Plans pinned without rules behave as before; Coach plan unchanged -----


def test_plan_pinned_without_rules_keeps_old_behavior_and_coach_plan_unchanged(program_store, tmp_path):
    store = _seed_combo_store(
        program_store,
        tmp_path,
        sources=_sources_with_incident_foods(),
        profile=PROFILE,
        setup=SETUP,
        weekdays=(1, 3, 5),
    )
    ledger = store.ledger
    active = ledger.get_active_nutrition_plan()
    targets = json.loads(active["targets_json"])

    payload_no_rules = generate_variants(
        ledger,
        targets,
        {"variants": {}, "swaps": {"training_day": {"breakfast": {"carb": FLOUR}}, "rest_day": {}}},
    )
    for frozen in payload_no_rules["generation_requests"].values():
        frozen["rules"] = None
        frozen["limits"] = None
    v_old = _save_plan_version(ledger, active, meals=payload_no_rules)

    resolved = resolve_variant(ledger, v_old, json.loads(v_old["meals_json"]), "training_day")
    assert resolved["status"] == "ready"
    assert FLOUR in _meal_food_ids(resolved)

    coach_variant = _make_full_variant([
        _make_full_meal("breakfast", [(BOILED_EGGS, "protein", 100), (BREAD, "carb", 100), (TOMATO, "vegetable_fat", 100)]),
    ])
    coach_variant["meals"][0]["foods"][1]["id"] = FLOUR
    coach_payload = {
        "enabled": True,
        "variants": {"training_day": coach_variant, "rest_day": coach_variant},
        "swaps": {},
        "targets_changed": False,
    }
    v_coach = _save_plan_version(
        ledger,
        v_old,
        meals=coach_payload,
        author="Coach",
        authority_assignment_id="assign-coach-1",
    )
    assert nutrition.saved_meals_break_rules(ledger, v_coach) is False
    coach_state = nutrition.read(ledger, today=TRAINING_DATE)
    assert coach_state["state"] == "ready"
    assert any(str(f["id"]) == FLOUR for m in coach_state["meals"] for f in m["foods"])


# --- 10. Chat rebuild on plan with unbuilt day that breaks rules --------------


def test_chat_rebuild_offers_fresh_meals_for_unbuilt_day_without_rules_and_stays_readonly(
    program_store, tmp_path, monkeypatch,
):
    store = _seed_combo_store(
        program_store,
        tmp_path,
        sources=_sources_with_incident_foods(),
        profile=PROFILE,
        setup=SETUP,
        weekdays=(1, 3, 5),
    )
    ledger = store.ledger
    active = ledger.get_active_nutrition_plan()
    targets = json.loads(active["targets_json"])

    payload = generate_variants(ledger, targets, {})
    valid_train = resolve_variant(ledger, active, payload, "training_day")
    assert valid_train["status"] == "ready"
    payload["variants"] = {"training_day": valid_train}
    payload["generation_requests"]["rest_day"]["rules"] = None
    v_mixed = _save_plan_version(ledger, active, meals=payload)

    ledger.conn.execute("DELETE FROM nutrition_meal_generation_cache")
    ledger.conn.commit()
    plans_before = ledger.conn.execute("SELECT COUNT(*) FROM nutrition_plan_versions").fetchone()[0]
    cache_before = ledger.conn.execute("SELECT COUNT(*) FROM nutrition_meal_generation_cache").fetchone()[0]

    assert nutrition.saved_meals_break_rules(ledger, v_mixed) is True
    assert ledger.conn.execute("SELECT COUNT(*) FROM nutrition_plan_versions").fetchone()[0] == plans_before
    assert ledger.conn.execute("SELECT COUNT(*) FROM nutrition_meal_generation_cache").fetchone()[0] == cache_before

    _forbid_model(monkeypatch)
    state = {
        "messages": [HumanMessage(content="rebuild my nutrition plan")],
        "display_language": "en",
        "player_account_id": None,
    }
    reply = "".join(stream_assistant_turn(state, ledger=ledger, store=store))
    assert state["intent"] == "nutrition_rebuild"
    assert len(state.get("reply_actions") or []) == 2
    assert "old swaps won't carry over" in reply.lower()
    assert ledger.conn.execute("SELECT COUNT(*) FROM nutrition_plan_versions").fetchone()[0] == plans_before


def test_chat_rebuild_offers_fresh_meals_when_unbuilt_day_solved_in_memory_breaks_rules(
    program_store, tmp_path, monkeypatch,
):
    store = _seed_combo_store(
        program_store,
        tmp_path,
        sources=_sources_with_incident_foods(),
        profile=PROFILE,
        setup=SETUP,
        weekdays=(1, 3, 5),
    )
    ledger = store.ledger
    active = ledger.get_active_nutrition_plan()
    targets = json.loads(active["targets_json"])

    payload = generate_variants(ledger, targets, {})
    valid_train = resolve_variant(ledger, active, payload, "training_day")
    assert valid_train["status"] == "ready"
    payload["variants"] = {"training_day": valid_train}
    rest_req = payload["generation_requests"]["rest_day"]
    rest_req["limits"]["max_whole_eggs_per_day"] = 4
    rest_req["setup"]["restrictions"]["dislikes"] = [
        f["id"] for f in rest_req["staples"]
        if f["id"] not in {BOILED_EGGS, BREAD, TOMATO, CHICKEN, RICE, CUCUMBER}
    ]
    v_plan = _save_plan_version(ledger, active, meals=payload)

    ledger.upsert_health_condition(
        "diabetes", status="saved", step=None, offer_id=None, language="en",
    )
    ledger.conn.execute("DELETE FROM nutrition_meal_generation_cache")
    ledger.conn.commit()

    plans_before = ledger.conn.execute("SELECT COUNT(*) FROM nutrition_plan_versions").fetchone()[0]
    cache_before = ledger.conn.execute("SELECT COUNT(*) FROM nutrition_meal_generation_cache").fetchone()[0]
    assert nutrition.saved_meals_break_rules(ledger, v_plan) is True
    assert ledger.conn.execute("SELECT COUNT(*) FROM nutrition_plan_versions").fetchone()[0] == plans_before
    assert ledger.conn.execute("SELECT COUNT(*) FROM nutrition_meal_generation_cache").fetchone()[0] == cache_before

    _forbid_model(monkeypatch)
    state = {
        "messages": [HumanMessage(content="rebuild my nutrition plan")],
        "display_language": "en",
        "player_account_id": None,
    }
    reply = "".join(stream_assistant_turn(state, ledger=ledger, store=store))
    assert state["intent"] == "nutrition_rebuild"
    assert len(state.get("reply_actions") or []) == 2
    assert "old swaps won't carry over" in reply.lower()
