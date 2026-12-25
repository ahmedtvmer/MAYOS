"""Water and supplement reminders for one day, shared by Android and Web Push (#975).

Water: every chosen interval from the end of Sleep hours until they start
again; today's stop once the water target is reached. Supplements: at each of
a supplement's times, on its days; a dose already ticked is skipped. Nothing
fires inside Sleep hours (the push quiet hours): a reminder there is skipped,
not moved.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from service.attendance import is_expected_day

GLASS_ML = 250
DEFAULT_AWAKE = (8 * 60, 22 * 60)
UNITS = {
    "en": {"capsule": "capsule", "tablet": "tablet", "g": "g", "scoop": "scoop", "ml": "ml"},
    "ar": {"capsule": "كبسولة", "tablet": "قرص", "g": "جم", "scoop": "سكوب", "ml": "مل"},
}
ROUTE = "/nutrition"


def _minutes(clock: str) -> int:
    hour, minute = map(int, clock.split(":"))
    return hour * 60 + minute


def in_sleep(minute: int, prefs: dict[str, Any]) -> bool:
    start, end = _minutes(prefs["quiet_start"]), _minutes(prefs["quiet_end"])
    if start == end:
        return False
    return start <= minute < end if start < end else minute >= start or minute < end


def water_minutes(prefs: dict[str, Any]) -> list[int]:
    """Minutes after midnight for water reminders: from waking, every interval, before sleep."""
    interval = int(prefs.get("water_interval_minutes") or 0)
    if interval <= 0:
        return []
    wake, sleep = _minutes(prefs["quiet_end"]), _minutes(prefs["quiet_start"])
    if wake == sleep:
        wake, sleep = DEFAULT_AWAKE
    if sleep <= wake:
        sleep += 24 * 60
    return sorted({minute % (24 * 60) for minute in range(wake, sleep, interval)
                   if not in_sleep(minute % (24 * 60), prefs)})


ACTIONS = {
    "en": {"water": "+ Glass", "supplement": "Taken", "later": "Later",
           "group": "All taken", "group_water": "Done"},
    "ar": {"water": "+ كوباية", "supplement": "اتاخد", "later": "بعدين",
           "group": "خدتهم كلهم", "group_water": "تم"},
}
# Reminders closer than this come as one notification (#983, option B).
MERGE_WINDOW = timedelta(minutes=30)
# Minimum spacing between a workout reminder and water/supplement reminders (#1196).
WORKOUT_REMINDER_GAP = timedelta(minutes=15)


def _sleep_at(at: datetime, prefs: dict[str, Any]) -> datetime:
    """When Sleep hours next start after ``at``: "Later" never moves a reminder past it."""
    start = _minutes(prefs["quiet_start"])
    if start == _minutes(prefs["quiet_end"]):
        start = DEFAULT_AWAKE[1]
    sleep = at.replace(hour=start // 60, minute=start % 60, second=0, microsecond=0)
    return sleep if sleep > at else sleep + timedelta(days=1)


def _with_actions(reminder: dict[str, Any], prefs: dict[str, Any], language: str) -> dict[str, Any]:
    labels = ACTIONS["ar" if language == "ar" else "en"]
    return {**reminder, "action_label": labels[reminder["kind"]], "later_label": labels["later"],
            "sleep_at": _sleep_at(reminder["at"], prefs)}


def _amount(value: float) -> str:
    return f"{value:g}"


def _water_copy(language: str, target_glasses: int | None) -> tuple[str, str]:
    if language == "ar":
        # Arabic counts: 3-10 take the plural, 1-2 and 11+ the singular.
        glasses = "كوبايات" if target_glasses and 3 <= target_glasses <= 10 else "كوباية"
        return "وقت الماية", (f"كوباية ماية دلوقتي. هدف النهارده: {target_glasses} {glasses}."
                             if target_glasses else "كوباية ماية دلوقتي.")
    return "Time for water", (f"A glass of water now. Today's target: {target_glasses} glasses."
                              if target_glasses else "A glass of water now.")


def _supplement_copy(language: str, supplement: dict[str, Any]) -> tuple[str, str]:
    units = UNITS["ar" if language == "ar" else "en"]
    body = f"{_amount(supplement['amount'])} {units[supplement['unit']]}"
    if supplement.get("cue") == "with_meal":
        body += " مع الأكل." if language == "ar" else ", with a meal."
    elif supplement.get("cue") == "after_training":
        body += " بعد التمرين." if language == "ar" else ", after training."
    else:
        body += "."
    return supplement["name"], body


def day_reminders(day: date, zone: ZoneInfo, prefs: dict[str, Any], language: str, *,
                  supplements: list[dict[str, Any]], expected_training_day: bool,
                  target_glasses: int | None, glasses: int | None = None,
                  taken: set[tuple[str, int]] = frozenset()) -> list[dict[str, Any]]:
    """Every water and supplement reminder for ``day``; ``glasses``/``taken`` only for today."""
    reminders = []
    if target_glasses is None or glasses is None or glasses < target_glasses:
        title, body = _water_copy(language, target_glasses)
        for minute in water_minutes(prefs):
            at = datetime.combine(day, time(minute // 60, minute % 60), tzinfo=zone)
            reminders.append({"kind": "water", "date": day.isoformat(), "at": at,
                              "key": f"water:{day.isoformat()}:{minute // 60:02d}{minute % 60:02d}",
                              "title": title, "body": body, "url": ROUTE})
    if prefs.get("supplement_reminders", True):
        for supplement in supplements:
            if not supplement["remind"] or (supplement["days"] == "training_days" and not expected_training_day):
                continue
            title, body = _supplement_copy(language, supplement)
            for dose, clock in enumerate(supplement["times"]):
                minute = _minutes(clock)
                if in_sleep(minute, prefs) or (supplement["id"], dose) in taken:
                    continue
                at = datetime.combine(day, time(minute // 60, minute % 60), tzinfo=zone)
                reminders.append({"kind": "supplement", "date": day.isoformat(), "at": at,
                                  "key": f"supplement:{supplement['id']}:{day.isoformat()}:{dose}",
                                  "supplement_id": supplement["id"], "dose": dose,
                                  "title": title, "body": body, "url": ROUTE})
    return sorted((_with_actions(reminder, prefs, language) for reminder in reminders),
                  key=lambda reminder: reminder["at"])


def ledger_facts(ledger: Any, account: dict[str, Any], today: date, days: int) -> dict[str, Any]:
    """What the plan needs from the ledger, read once."""
    from service import nutrition

    versions = ledger.list_training_schedules(account["ledger_id"])
    pauses = ledger.list_training_pauses(account["ledger_id"])
    targets = nutrition.targets_for_day(ledger, today) or {}
    water_ml = targets.get("water_ml")
    expected = {
        today + timedelta(days=offset): is_expected_day(versions, pauses, today + timedelta(days=offset))
        for offset in range(days)
    }
    chosen_today = ledger.get_nutrition_day_type(today)
    if chosen_today is not None and today in expected:
        expected[today] = chosen_today == "training_day"
    return {
        "supplements": ledger.list_supplements(),
        "expected": expected,
        "target_glasses": int(water_ml) // GLASS_ML if water_ml else None,
        "glasses": ledger.get_water_glasses(today),
        "taken": {(dose["supplement_id"], dose["dose"]) for dose in ledger.list_supplement_doses(today)},
    }


def _slot_title(at: datetime, language: str) -> str:
    if at.hour < 12:
        return "مكملات الصبح" if language == "ar" else "Morning supplements"
    if at.hour < 17:
        return "مكملات الضهر" if language == "ar" else "Afternoon supplements"
    return "مكملات بالليل" if language == "ar" else "Evening supplements"


def _merged(members: list[dict[str, Any]], language: str) -> dict[str, Any]:
    """One notification for reminders due together: "All taken" ticks every dose."""
    ar = language == "ar"
    supplements = [item for item in members if item["kind"] == "supplement"]
    water = any(item["kind"] == "water" for item in members)
    names = " · ".join(item["title"] for item in supplements)
    labels = ACTIONS["ar" if ar else "en"]
    if water and len(supplements) == 1:
        dose = supplements[0]["body"].rstrip(".")
        title = f"{supplements[0]['title']} + {'ماية' if ar else 'water'} 💧"
        body = f"{dose}، وكوباية ماية." if ar else f"{dose}, and a glass of water."
    elif water:
        title = f"{_slot_title(members[0]['at'], language)} + {'ماية' if ar else 'water'} 💧"
        body = f"{names} · {'كوباية ماية' if ar else 'a glass of water'}"
    else:
        title = f"{_slot_title(members[0]['at'], language)} 💊"
        body = names
    first = members[0]
    return {
        **first, "kind": "group", "title": title, "body": body,
        "key": f"group:{first['date']}:{first['at'].strftime('%H%M')}",
        "doses": [{"supplement_id": item["supplement_id"], "dose": item["dose"]} for item in supplements],
        "water": water, "action_label": labels["group_water" if water else "group"],
    }


def grouped(reminders: list[dict[str, Any]], language: str) -> list[dict[str, Any]]:
    """Supplements due at the same time, and anything within 30 minutes, as one push.

    Example: Vitamin D at 13:00 and water at 13:20 arrive together at 13:00 as
    "Vitamin D + water 💧". A reminder alone stays as it is.
    """
    result: list[dict[str, Any]] = []
    batch: list[dict[str, Any]] = []
    for reminder in sorted(reminders, key=lambda item: item["at"]):
        if batch and reminder["at"] - batch[0]["at"] < MERGE_WINDOW:
            batch.append(reminder)
            continue
        if batch:
            result.append(batch[0] if len(batch) == 1 else _merged(batch, language))
        batch = [reminder]
    if batch:
        result.append(batch[0] if len(batch) == 1 else _merged(batch, language))
    return result


def plan(facts: dict[str, Any], prefs: dict[str, Any], zone: ZoneInfo, language: str,
         today: date, now: datetime, days: int, *, group: bool = False) -> list[dict[str, Any]]:
    reminders = []
    for offset in range(days):
        day = today + timedelta(days=offset)
        reminders += day_reminders(
            day, zone, prefs, language, supplements=facts["supplements"],
            expected_training_day=facts["expected"][day], target_glasses=facts["target_glasses"],
            glasses=facts["glasses"] if offset == 0 else None,
            taken=facts["taken"] if offset == 0 else frozenset())
    if group:
        reminders = grouped(reminders, "ar" if language.startswith("ar") else "en")
    return [reminder for reminder in reminders if reminder["at"] > now]
