"""A yes to an allergy in chat also keeps the food out of the Player's meals (#1377).

The fact and the Meal setup change are saved together, then the meals are
rebuilt. If that last step fails the allergy stays saved and the chat says so.
Undo takes back only what this yes added. A Coach's meals are never changed.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from core import food_allergy
from database.ledger.nutrition_meals import meal_switch_enabled, reviewed_staples
from database.ledger.nutrition_swap_foods import library_food
from service import meals, nutrition
from utils.env_flags import env_flag

logger = logging.getLogger(__name__)


def allergy_to_meals_enabled() -> bool:
    """Off: a yes saves the allergy as a fact only. What it changed before can still be undone."""
    return env_flag("CHAT_ALLERGY_TO_MEALS_ENABLED", default=True)


def _names(ledger: Any, food: dict[str, Any]) -> list[str]:
    parts = [library_food(ledger, item["food_id"]) for item in food.get("ingredients") or ()]
    return [text for item in (food, *filter(None, parts)) for text in (item.get("name"), item.get("source_name"))]


def _plan(ledger: Any) -> tuple[str, Any, dict[str, Any] | None]:
    """Who plans the meals the Player sees: "player", "coach", or "none" when there are no meals."""
    active = ledger.get_active_nutrition_plan()
    if active is None or nutrition.targets_blocked(ledger):
        return "none", active, None
    payload = json.loads(active["meals_json"]) if active["meals_json"] else None
    if not meal_switch_enabled(ledger, active, payload):
        return "none", active, payload
    return ("player" if active["author"] == "Player" else "coach"), active, payload


def _in_meals(ledger: Any, payload: dict[str, Any] | None, change: dict[str, Any]) -> list[dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for variant in ((payload or {}).get("variants") or {}).values():
        for meal in variant.get("meals") or ():
            for food in meal["foods"]:
                known = library_food(ledger, food["id"]) or {}
                tags = known.get("allergens") or ()
                if food["id"] in change["foods"] or set(tags) & set(change["allergens"]):
                    found[food["id"]] = {"id": food["id"], "name": food["name"], "arabic_name": food.get("arabic_name")}
    return list(found.values())


def change_for(ledger: Any, text: str) -> dict[str, Any] | None:
    """What a yes to ``text`` would change, read from the saved sentence; None when it is not a food allergy."""
    if not allergy_to_meals_enabled():
        return None
    named = food_allergy.named_allergy(text)
    if named is None:
        return None
    blocked = {
        group.key: [str(food["id"]) for food in reviewed_staples(ledger)
                    if food_allergy.food_in_groups(_names(ledger, food), (group,))]
        for group in named.groups
    }
    groups = [group for group in named.groups if blocked[group.key]]
    change: dict[str, Any] = {
        "kind": "blocked" if named.allergens or groups else "unchecked",
        "allergens": list(named.allergens),
        "foods": list(dict.fromkeys(food_id for group in groups for food_id in blocked[group.key])),
        "group_names": [[group.name_en, group.name_ar] for group in groups],
        "status": "offered",
    }
    change["meals"], _active, payload = _plan(ledger)
    change["in_meals"] = _in_meals(ledger, payload, change)
    restrictions = ledger.get_meal_setup()["restrictions"]
    if change["kind"] == "blocked" and not change["in_meals"] and (
        set(change["allergens"]) <= set(restrictions["allergies"])
        and set(change["foods"]) <= set(restrictions.get("allergy_foods") or ())
    ):
        return None  # the meals already leave it out
    return change


def _block(ledger: Any, change: dict[str, Any]) -> dict[str, Any]:
    setup = ledger.get_meal_setup()
    restrictions = setup["restrictions"]
    allergy_foods = restrictions.get("allergy_foods") or []
    added = {
        "allergies": [tag for tag in change["allergens"] if tag not in restrictions["allergies"]],
        "dislikes": [food for food in change["foods"] if food not in restrictions["dislikes"]],
        "allergy_foods": [food for food in change["foods"] if food not in allergy_foods],
    }
    after = {**restrictions, "allergies": restrictions["allergies"] + added["allergies"],
             "dislikes": restrictions["dislikes"] + added["dislikes"]}
    if change["foods"]:
        after["allergy_foods"] = allergy_foods + added["allergy_foods"]
    author, active, payload = _plan(ledger)
    ledger.save_meal_setup({**setup, "restrictions": after})
    return {
        **change, "added": added, "meals": author, "in_meals": _in_meals(ledger, payload, change),
        "setup_before": setup, "plan_before": active["id"] if active is not None else None,
        # Said until the meals are really rebuilt.
        "status": "failed" if author == "player" else "done",
    }


def _rebuild(ledger: Any, change: dict[str, Any]) -> dict[str, Any] | None:
    """The change after the meals were rebuilt without the food, or None when they could not be."""
    try:
        version = meals.leave_out_blocked_foods(ledger)
    except Exception:
        logger.exception("Could not rebuild meals after an allergy was added from chat")
        return None
    return {**change, "status": "done", "plan_after": version} if version is not None else None


def _payload_of(ledger: Any, plan_id: int | None) -> tuple[Any, dict[str, Any]]:
    row = ledger.conn.execute("SELECT * FROM nutrition_plan_versions WHERE id=?", (plan_id,)).fetchone()
    return row, json.loads(row["meals_json"]) if row is not None and row["meals_json"] else {}


def _unblock(ledger: Any, update_id: str, change: dict[str, Any]) -> dict[str, Any]:
    """Takes back what this yes added, unless another saved allergy needs it too."""
    others = ledger.saved_fact_meal_changes(except_id=update_id)
    keep_allergens = {tag for other in others for tag in other["allergens"]}
    keep_foods = {food for other in others for food in other["foods"]}
    setup = ledger.get_meal_setup()
    restrictions = dict(setup["restrictions"])
    for key, keep in (("allergies", keep_allergens), ("dislikes", keep_foods), ("allergy_foods", keep_foods)):
        gone = set(change["added"][key]) - keep
        restrictions[key] = [item for item in restrictions.get(key) or () if item not in gone]
    if not restrictions["allergy_foods"]:
        restrictions.pop("allergy_foods")
    ledger.save_meal_setup({**setup, "restrictions": restrictions})
    author, active, payload = _plan(ledger)
    if author != "player" or change["status"] == "offered":
        return {**change, "undo": "settings"}
    before, before_payload = _payload_of(ledger, change["plan_before"])
    _after, after_payload = _payload_of(ledger, change.get("plan_after"))
    shown = (payload or {}).get("variants") or {}
    untouched = (
        before_payload.get("variants") and after_payload
        and ledger.get_meal_setup() == change["setup_before"]
        and active["targets_json"] == before["targets_json"]
        and all(shown.get(day) == variant for day, variant in (after_payload.get("variants") or {}).items())
    )
    if untouched:
        meals._save_player_meals(ledger, active, before_payload)
        return {**change, "undo": "restored"}
    meals.refresh_setup(ledger)
    return {**change, "undo": "rebuilt"}


def decide(ledger: Any, update_id: str, decision: str) -> dict[str, Any] | None:
    """Applies the Player's yes, no or undo to the fact, and to the meals when it is a food allergy."""
    blocked = None
    with ledger.ledger_transaction(immediate=True):
        before = ledger.fact_meal_change(update_id)
        line = ledger.decide_fact_update(update_id, decision)
        if line is None or before is None:
            return line
        state, change = before
        if state == "asked" and line["state"] == "saved" and change["kind"] == "blocked":
            if allergy_to_meals_enabled():
                blocked = _block(ledger, change)
                ledger.set_fact_meal_change(update_id, blocked)
            else:
                ledger.set_fact_meal_change(update_id, None)
        elif state == "saved" and line["state"] == "undone" and change.get("added"):
            ledger.set_fact_meal_change(update_id, _unblock(ledger, update_id, change))
    if blocked is not None and blocked["meals"] == "player":
        rebuilt = _rebuild(ledger, blocked)
        if rebuilt is not None:
            ledger.set_fact_meal_change(update_id, rebuilt)
    return ledger.fact_update_line(update_id)
