"""Supplements a Player takes, ticked each day, with optional Food log counting (#975).

MAYOS records what the Player says they take; it never suggests a dose.
A supplement with nutrients (whey, a mass gainer) can count in the Food log:
ticking a dose adds a Quick add entry, and unticking removes it.
"""

import re
from datetime import UTC, date, datetime
from uuid import uuid4

from service.food_log import NUTRIENT_KEYS, recompute_day, require_write_day

MAX_SUPPLEMENTS = 20
MAX_TIMES = 6
UNITS = ("capsule", "tablet", "g", "scoop", "ml")
CUES = ("after_training", "with_meal")
_CLOCK = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")


class SupplementNotFound(LookupError):
    pass


def _clean(body):
    name = " ".join(str(body["name"]).split())
    if not 1 <= len(name) <= 60:
        raise ValueError("Give the supplement a name of 1 to 60 characters.")
    amount = float(body["amount"])
    if not 0 < amount <= 10000:
        raise ValueError("The amount must be above zero.")
    if body["unit"] not in UNITS:
        raise ValueError("Choose a unit.")
    times = sorted(set(body.get("times") or []))
    if len(times) > MAX_TIMES or any(not _CLOCK.match(time) for time in times):
        raise ValueError(f"Choose up to {MAX_TIMES} times as HH:MM.")
    cue = body.get("cue")
    if cue is not None and cue not in CUES:
        raise ValueError("Choose after training or with a meal.")
    if not times and cue is None:
        raise ValueError("Choose a time or when you take it.")
    if body.get("days", "every_day") not in ("every_day", "training_days"):
        raise ValueError("Choose every day or training days.")
    food = body.get("food")
    if food is not None:
        food = {key: float(food[key]) for key in NUTRIENT_KEYS}
        if any(not 0 <= value <= 5000 for value in food.values()):
            raise ValueError("Food log values must be between 0 and 5000.")
    return {"name": name, "amount": amount, "unit": body["unit"], "times": times, "cue": cue,
            "days": body.get("days", "every_day"), "remind": bool(body.get("remind", True)), "food": food}


def dose_count(supplement):
    """How many ticks a day: one per time, or one for a cue without times."""
    return max(len(supplement["times"]), 1)


def create(ledger, body):
    values = _clean(body)
    with ledger.ledger_transaction(immediate=True):
        if len(ledger.list_supplements()) >= MAX_SUPPLEMENTS:
            raise ValueError(f"You can keep up to {MAX_SUPPLEMENTS} supplements.")
        supplement = {"id": str(uuid4()), **values,
                      "created_at": datetime.now(UTC).isoformat(timespec="microseconds"), "archived_at": None}
        ledger.save_supplement(supplement)
    return supplement


def update(ledger, supplement_id, body):
    values = _clean(body)
    with ledger.ledger_transaction(immediate=True):
        current = ledger.get_supplement(supplement_id)
        if current is None or current["archived_at"]:
            raise SupplementNotFound("Supplement not found.")
        supplement = {**current, **values}
        ledger.save_supplement(supplement)
    return supplement


def archive(ledger, supplement_id):
    """Removed from the list; doses already ticked stay in history."""
    with ledger.ledger_transaction(immediate=True):
        current = ledger.get_supplement(supplement_id)
        if current is None or current["archived_at"]:
            raise SupplementNotFound("Supplement not found.")
        ledger.save_supplement({**current, "archived_at": datetime.now(UTC).isoformat(timespec="microseconds")})


def day(ledger, entry_date):
    """The Player's supplements with each dose's ticked time for ``entry_date``."""
    taken = {}
    for dose in ledger.list_supplement_doses(entry_date):
        taken[(dose["supplement_id"], dose["dose"])] = dose["taken_at"]
    return [{**supplement, "doses": [taken.get((supplement["id"], index)) for index in range(dose_count(supplement))]}
            for supplement in ledger.list_supplements()]


def _food_entry(supplement, entry_date, logged_time):
    return {"id": str(uuid4()), "entry_date": entry_date.isoformat(), "kind": "quick_add", "food_id": None,
            "name": supplement["name"][:60], "arabic_name": None, "grams": None, "unit": None,
            "quantity": None, "portion_label": None, "portion_grams": None, "nutrients_per_100g": None,
            "nutrients": dict(supplement["food"]), "meal_label": "snack", "logged_time": logged_time,
            "created_at": datetime.now(UTC).isoformat(timespec="microseconds")}


def take(ledger, supplement_id, entry_date: date, dose: int, today: date, logged_time: str):
    """Tick one dose; idempotent. A supplement with nutrients also adds a Food log entry."""
    require_write_day(entry_date, today)
    with ledger.ledger_transaction(immediate=True):
        supplement = ledger.get_supplement(supplement_id)
        if supplement is None or supplement["archived_at"]:
            raise SupplementNotFound("Supplement not found.")
        if not 0 <= dose < dose_count(supplement):
            raise ValueError("Unknown dose.")
        entry = _food_entry(supplement, entry_date, logged_time) if supplement["food"] else None
        taken_at = f"{entry_date.isoformat()}T{logged_time}"
        if ledger.add_supplement_dose(supplement_id, entry_date, dose, taken_at, entry and entry["id"]) and entry:
            ledger.insert_food_log_entry(entry)
            recompute_day(ledger, entry_date, today)
    return day(ledger, entry_date)


def untake(ledger, supplement_id, entry_date: date, dose: int, today: date):
    require_write_day(entry_date, today)
    with ledger.ledger_transaction(immediate=True):
        removed, food_entry_id = ledger.remove_supplement_dose(supplement_id, entry_date, dose)
        if removed and food_entry_id and ledger.get_food_log_entry(food_entry_id) is not None:
            ledger.delete_food_log_entry(food_entry_id)
            recompute_day(ledger, entry_date, today)
    return day(ledger, entry_date)


def model_context(ledger, entry_date):
    """What the assistant may know: names, amounts, times and today's ticks. Never advice."""
    return [{"name": supplement["name"], "amount": supplement["amount"], "unit": supplement["unit"],
             "times": supplement["times"], "cue": supplement["cue"], "days": supplement["days"],
             "taken_today": sum(1 for dose in supplement["doses"] if dose), "doses_per_day": len(supplement["doses"])}
            for supplement in day(ledger, entry_date)]
