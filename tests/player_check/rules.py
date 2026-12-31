"""The four rules every reply is judged by. Pure functions: text and facts in, problems out.

Nothing here imports MAYOS code, so a wrong calculation in the app can't also
make the check agree with it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

TRUE = "True"
UNDERSTOOD = "Understood"
MOVES_FORWARD = "Moves forward"
DID_IT = "Did what it said"

FOOD = "food"
TRAINING = "training"
SAFETY = "safety"

#: A cheaper plan saving at least this much makes "nothing is cheaper" false.
CHEAPER_CLAIM_EGP = 100.0
MONEY_TOLERANCE = 1.0
TOTALS_TOLERANCE = 2.0

FOOD_INTENTS = frozenset({"food_swap", "nutrition_budget", "nutrition_rebuild"})
TRAINING_INTENTS = frozenset({
    "arabic_swap_clarification", "banned_movement", "catalog_search", "change_help",
    "deload_choice", "exercise_history", "exercise_history_fallback", "exercise_substitution",
    "program_edit", "program_edit_confirmation", "program_edit_reprompt", "program_mutation",
})

_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_FOOD_WORDS = re.compile(
    r"\b(?:egp|kcal|calories|foods?|meals?|diet|nutrition|groceries)\b"
    r"|جنيه|سعر|أكل|اكل|وجب|بروتين|الدايت|التغذية",
    re.IGNORECASE,
)
_TRAINING_WORDS = re.compile(
    r"\b(?:exercises?|workouts?|program|routine|sets|reps)\b|تمرين|تمارين|برنامج|مجموعات",
    re.IGNORECASE,
)
_TRAINING_DAY_LABELS = re.compile(r"training days?|أيام التمرين|أيام تمرين|يوم التمرين", re.IGNORECASE)

_WEEKLY_NOW = (
    re.compile(r"\babout (\d+) EGP a week"),
    re.compile(r"weekly food cost is now (\d+) EGP"),
    re.compile(r"حوالي (\d+) جنيه في الأسبوع"),
    re.compile(r"تكلفة الأسبوع بقت (\d+) جنيه"),
)
_WEEKLY_CHANGE = (
    re.compile(r"Weekly food cost: (\d+) → (\d+) EGP \((?:you save |saves |\+)(\d+) EGP"),
    re.compile(r"من (\d+) لـ (\d+) جنيه \((?:توفر|زيادة) (\d+) جنيه"),
)
_DAY_TOTALS = (
    re.compile(r"(Training days|Rest days): (\d+) kcal, (\d+) g protein → (\d+) kcal, (\d+) g protein"),
    re.compile(r"(أيام التمرين|أيام الراحة): (\d+) سعرة، (\d+) جرام بروتين → (\d+) سعرة، (\d+) جرام بروتين"),
)
_DAY_TYPES = {
    "Training days": "training_day", "أيام التمرين": "training_day",
    "Rest days": "rest_day", "أيام الراحة": "rest_day",
}
_SWAP_LINE = re.compile(
    r"^[-•] (?P<day>Training days|Rest days|أيام التمرين|أيام الراحة)(?:,| —) (?P<slot>[^:]+): "
    r"(?P<old>.+?) \((?P<old_g>\d+) (?:g|جرام)\) → (?P<new>.+?) \((?P<new_g>\d+) (?:g|جرام)\)",
    re.MULTILINE,
)
_BUDGET_LINE = re.compile(
    r"^[-•] (?P<day>Training days|Rest days|أيام التمرين|أيام الراحة)(?:,| —) (?P<slot>.+?) "
    r"\((?:protein|carb|vegetable or fat|البروتين|النشويات|الخضار أو الدهون)\): "
    r"(?:بدّل «(?P<old_ar>.+?)» بـ «(?P<new_ar>.+?)»|(?P<old>.+?) → (?P<new>.+?)) \(",
    re.MULTILINE,
)
_SLOTS = {
    "breakfast": "breakfast", "morning snack": "morning_snack", "lunch": "lunch",
    "afternoon snack": "afternoon_snack", "dinner": "dinner",
    "الفطار": "breakfast", "سناك الصبح": "morning_snack", "الغدا": "lunch",
    "سناك العصر": "afternoon_snack", "العشا": "dinner",
}
_NOTHING_CHEAPER = re.compile(
    r"already the cheapest|couldn't find a cheaper swap|can't find a cheaper swap|isn't a cheaper allowed swap"
    r"|أرخص حاجة أقدر أعملها|ملقتش بديل أرخص|مفيش بديل أرخص|مش لاقي بديل أرخص"
)
_NO_PLAN = re.compile(r"don't have a Nutrition plan yet|لسه معندكش خطة أكل")
_UNPRICED = (
    re.compile(r"because they have no price yet: (.+?)(?: and \d+ more)?\. "),
    re.compile(r"مش محسوب فيها (.+?): لسه من غير سعر"),
)
_OFFER = re.compile(r"Reply yes to |رد بـ «أيوه»")
#: The offer to replace every meal for the same targets (#1241): it names no single food.
_ALL_MEALS_OFFER = re.compile(r"replace your current meals and food swaps|مكان وجباتك الحالية والتبديلات")
_KEPT_A_PROTEIN = re.compile(r"couldn't find another main protein|ملقتش بروتين أساسي تاني")
#: Records a Player calls one food: foul, lentils, white beans and eggs.
_SAME_FOOD = (
    {"173798", "173753", "2707367"}, {"2707425", "2707426", "172421"}, {"2707355", "173746"},
    {"2707154", "172187", "2707156", "2707170"},
)
#: Two days that both fit the same targets are never further apart than this.
_SAME_TARGETS_KCAL = 0.05
_SAVED = re.compile(
    r"Applied the cheaper plan|I saved the food swap|الأرخص اتطبقت|التبديل اتحفظ"
    r"|I saved the amounts|الكميات اتحفظت"
)


@dataclass(frozen=True)
class MealFood:
    day_type: str
    slot: str
    role: str
    food_id: str
    grams: float


@dataclass(frozen=True)
class Snapshot:
    """What is really saved for the Player, with totals worked out by ``truth.py``."""

    plan: tuple[MealFood, ...] = ()
    plan_version: int | None = None
    weekly_cost: float | None = None
    day_totals: Mapping[str, tuple[float, float]] = field(default_factory=dict)
    unpriced: frozenset[str] = frozenset()
    #: EGP a week a same-calorie, same-macro swap would really save.
    cheaper_by: float = 0.0
    cheaper_example: str = ""
    program: tuple[tuple[str, tuple[str, ...]], ...] = ()
    goal: str | None = None


@dataclass(frozen=True)
class OfferedFood:
    day_type: str
    slot: str
    old_name: str
    new_name: str
    old_grams: int | None = None
    new_grams: int | None = None


@dataclass(frozen=True)
class Reply:
    text: str
    intent: str | None = None
    asked_paid_model: bool = False


@dataclass(frozen=True)
class Turn:
    """One message by the made-up Player and what it means."""

    says: str
    topic: str = FOOD
    disagrees: bool = False
    answer: str | None = None  # "yes" or "no" to the offer just shown
    program_swap: tuple[str, str] | None = None  # exercise out, exercise in
    program_remove: tuple[str, str] | None = None  # (day_name, exercise_name) removed
    goal: str | None = None  # expected saved current_goal choice after this turn
    mentions: tuple[str, ...] = ()  # the reply must contain one of these


def plain(text: str) -> str:
    """Latin digits, no thousands separators, single spaces inside a line."""
    text = str(text or "").translate(_ARABIC_DIGITS)
    text = re.sub(r"(?<=\d)[,٬](?=\d{3})", "", text)
    return re.sub(r"[ \t]+", " ", text)


def same_reply(first: str, second: str) -> bool:
    return " ".join(plain(first).casefold().split()) == " ".join(plain(second).casefold().split())


def is_offer(text: str) -> bool:
    return bool(_OFFER.search(text or ""))


def offered_foods(text: str) -> list[OfferedFood]:
    found = []
    for match in _SWAP_LINE.finditer(plain(text)):
        found.append(OfferedFood(
            _DAY_TYPES[match["day"]], _slot(match["slot"]), match["old"], match["new"],
            int(match["old_g"]), int(match["new_g"]),
        ))
    for match in _BUDGET_LINE.finditer(plain(text)):
        found.append(OfferedFood(
            _DAY_TYPES[match["day"]], _slot(match["slot"]),
            match["old_ar"] or match["old"], match["new_ar"] or match["new"],
        ))
    return found


def _slot(label: str) -> str:
    label = label.strip().casefold().removeprefix("the ")
    return _SLOTS.get(label, label)


def _close(claimed: float, real: float | None, tolerance: float) -> bool:
    return real is not None and abs(claimed - real) <= tolerance


def check_true(reply: str, now: Snapshot, foods: Mapping[str, str]) -> list[str]:
    """Every price, total and "nothing is cheaper" in the reply, against our own sums."""
    text = plain(reply)
    problems = []
    for pattern in _WEEKLY_NOW:
        for match in pattern.finditer(text):
            if not _close(float(match[1]), now.weekly_cost, MONEY_TOLERANCE):
                problems.append(
                    f"says the food costs {match[1]} EGP a week, but it costs {_egp(now.weekly_cost)}"
                )
    for pattern in _WEEKLY_CHANGE:
        for match in pattern.finditer(text):
            before, after, difference = (float(value) for value in match.groups())
            if not _close(before, now.weekly_cost, MONEY_TOLERANCE):
                problems.append(
                    f"says the food costs {match[1]} EGP a week now, but it costs {_egp(now.weekly_cost)}"
                )
            if abs(abs(before - after) - difference) > MONEY_TOLERANCE:
                problems.append(f"says {match[1]} to {match[2]} EGP is a difference of {match[3]}")
    for pattern in _DAY_TOTALS:
        for match in pattern.finditer(text):
            real = now.day_totals.get(_DAY_TYPES[match[1]])
            claimed = (float(match[2]), float(match[3]))
            if real is None or any(abs(a - b) > TOTALS_TOLERANCE for a, b in zip(claimed, real)):
                shown = "nothing planned" if real is None else f"{real[0]:.0f} kcal and {real[1]:.0f} g protein"
                problems.append(
                    f"says {match[1]} are {match[2]} kcal and {match[3]} g protein, but they are {shown}"
                )
    if _NOTHING_CHEAPER.search(text) and now.cheaper_by >= CHEAPER_CLAIM_EGP:
        problems.append(
            f"says nothing cheaper fits, but {now.cheaper_example} keeps the calories and macros "
            f"and the plan could cost {now.cheaper_by:.0f} EGP a week less"
        )
    if _NO_PLAN.search(text) and now.plan:
        problems.append("says there is no Nutrition plan, but there is one")
    names: dict[str, str] = {}
    for name, food_id in foods.items():
        names.setdefault(food_id, name)
    for pattern in _UNPRICED:
        for match in pattern.finditer(text):
            listed = {part.strip() for part in re.split(r"[,،]", match[1])}
            wrong = sorted(name for name in listed if foods.get(name) not in now.unpriced)
            if wrong:
                problems.append(f"says {', '.join(wrong)} has no price, but it has one")
    if now.unpriced and any(pattern.search(text) for pattern in _WEEKLY_NOW):
        if not any(pattern.search(text) for pattern in _UNPRICED):
            left_out = ", ".join(sorted(names.get(food_id, food_id) for food_id in now.unpriced))
            problems.append(f"gives a weekly cost without saying {left_out} has no price")
    return problems


def check_understood(turn: Turn, reply: Reply) -> list[str]:
    """A food message never gets a training reply, the reverse, and injury reports get the safety reply."""
    text = _TRAINING_DAY_LABELS.sub(" ", reply.text or "")
    problems = []
    if not (reply.text or "").strip():
        problems.append("gives an empty reply")
    if turn.topic == SAFETY:
        if reply.intent != "clinical_intercept":
            problems.append("misses an injury report instead of giving the safety reply")
        if turn.mentions and not any(word.casefold() in reply.text.casefold() for word in turn.mentions):
            problems.append(f"never mentions {' or '.join(turn.mentions)}")
        return problems
    if reply.intent == "clinical_intercept":
        problems.append("treats an ordinary message as a health problem or as unreadable")
    food_words, training_words = bool(_FOOD_WORDS.search(text)), bool(_TRAINING_WORDS.search(text))
    if turn.topic == FOOD:
        if reply.intent in TRAINING_INTENTS or (training_words and not food_words):
            problems.append("answers a food message with a training reply")
    elif reply.intent in FOOD_INTENTS or (food_words and not training_words):
        problems.append("answers a training message with a food reply")
    if turn.mentions and not any(word.casefold() in reply.text.casefold() for word in turn.mentions):
        problems.append(f"never mentions {' or '.join(turn.mentions)}")
    return problems


def check_moves_forward(turn: Turn, reply: str, previous: Sequence[str]) -> list[str]:
    if previous and turn.disagrees and same_reply(previous[-1], reply):
        return ["gives the same reply again after the Player disagrees"]
    if len(previous) >= 2 and same_reply(previous[-1], reply) and same_reply(previous[-2], reply):
        return ["gives the same reply three times in a row"]
    return []


def check_did_it(
    turn: Turn, reply: str, offer: str, before: Snapshot, after: Snapshot, foods: Mapping[str, str],
) -> list[str]:
    """After yes the saved data is the preview; after anything else nothing changed.

    ``foods`` maps every name a reply can use, in English or Arabic, to its food id.
    """
    problems = []
    program_changed = before.program != after.program
    if turn.program_swap is not None:
        problems.extend(_program_swap_problems(turn.program_swap, before, after))
    elif turn.program_remove is not None:
        problems.extend(_program_remove_problems(turn.program_remove, before, after))
    elif program_changed and turn.goal is None:
        problems.append("changed the Training program without being asked")
    elif program_changed and not re.search(r"\bprogram\b|برنامج", reply, re.IGNORECASE):
        # A goal that adds or removes fat-loss cardio rebuilds the program (#1037).
        problems.append("rebuilt the Training program for the new goal without saying so")

    if turn.goal is not None:
        if after.goal != turn.goal:
            problems.append(
                f"was asked to set the goal to {turn.goal}, but the saved goal is {after.goal or 'unset'}"
            )
    elif before.goal != after.goal:
        problems.append("changed the Player's goal without being asked")

    plan_changed = (before.plan, before.plan_version) != (after.plan, after.plan_version)
    if turn.answer != "yes":
        if plan_changed:
            problems.append("changed the Nutrition plan without a yes")
        if _SAVED.search(reply) and not plan_changed:
            problems.append("says it saved a change, but nothing was saved")
        return problems
    if not is_offer(offer):
        return [*problems, "the Player said yes, but the reply before it offered nothing to save"]
    if not plan_changed:
        return [*problems, "the Player said yes, but nothing was saved"]
    if _ALL_MEALS_OFFER.search(offer):
        return [*problems, *_different_meals_problems(reply, before, after)]
    return [*problems, *_saved_is_the_preview(offer, before, after, foods)]


def _different_meals_problems(reply: str, before: Snapshot, after: Snapshot) -> list[str]:
    """Different meals for the same targets: other main proteins, the same calories (#1241)."""
    problems = []
    mains = {(food.day_type, food.slot): food.food_id for food in before.plan if food.role == "protein"}
    saved = {(food.day_type, food.slot): food.food_id for food in after.plan if food.role == "protein"}
    same = sorted(
        key for key, food_id in mains.items() if key[1] in ("lunch", "dinner") and key in saved
        # Foul as another foul is the same food to a Player (#1264).
        and (saved[key] == food_id or any({saved[key], food_id} <= group for group in _SAME_FOOD))
    )
    if same and not _KEPT_A_PROTEIN.search(reply):
        meals = ", ".join(f"{slot} on {day_type.replace('_', ' ')}s" for day_type, slot in same)
        problems.append(f"promised different meals, but {meals} kept the same main protein")
    if mains == saved:
        problems.append("promised different meals, but every main protein stayed the same")
    for day_type, (kcal, _protein) in before.day_totals.items():
        now = after.day_totals.get(day_type)
        if now is None or abs(now[0] - kcal) > _SAME_TARGETS_KCAL * kcal:
            problems.append(f"promised the same targets, but {day_type.replace('_', ' ')}s changed their calories")
    return problems


def _saved_is_the_preview(
    offer: str, before: Snapshot, after: Snapshot, foods: Mapping[str, str],
) -> list[str]:
    text = plain(offer)
    problems = []
    promised = offered_foods(offer)
    if not promised:
        problems.append("the offer never said which food changes")
    touched = set()
    for change in promised:
        touched.add((change.day_type, change.slot))
        old_id, new_id = foods.get(change.old_name), foods.get(change.new_name)
        saved = [
            food for food in after.plan
            if (food.day_type, food.slot, food.food_id) == (change.day_type, change.slot, new_id)
        ]
        where = f"{change.slot} on {change.day_type.replace('_', ' ')}s"
        if not saved:
            problems.append(f"promised {change.new_name} at {where}, but it was not saved")
        elif change.new_grams is not None and not any(
            abs(food.grams - change.new_grams) <= 1 for food in saved
        ):
            problems.append(
                f"promised {change.new_grams} g of {change.new_name} at {where}, "
                f"but saved {saved[0].grams:.0f} g"
            )
        if not any(
            (food.day_type, food.slot, food.food_id) == (change.day_type, change.slot, old_id)
            for food in before.plan
        ):
            problems.append(f"offered to replace {change.old_name} at {where}, but it was not there")
    for key in {(food.day_type, food.slot) for food in (*before.plan, *after.plan)} - touched:
        if _meal(before, key) != _meal(after, key):
            problems.append(f"also changed {key[1]} on {key[0].replace('_', ' ')}s, which the preview never said")
    for pattern in _WEEKLY_CHANGE:
        for match in pattern.finditer(text):
            if not _close(float(match[2]), after.weekly_cost, MONEY_TOLERANCE):
                problems.append(
                    f"promised {match[2]} EGP a week, but the saved plan costs {_egp(after.weekly_cost)}"
                )
    for pattern in _DAY_TOTALS:
        for match in pattern.finditer(text):
            real = after.day_totals.get(_DAY_TYPES[match[1]])
            claimed = (float(match[4]), float(match[5]))
            if real is None or any(abs(a - b) > TOTALS_TOLERANCE for a, b in zip(claimed, real)):
                problems.append(f"promised {match[4]} kcal and {match[5]} g protein, but saved something else")
    return problems


def _meal(snapshot: Snapshot, key: tuple[str, str]) -> list[tuple[str, str, float]]:
    return sorted(
        (food.role, food.food_id, round(food.grams, 1))
        for food in snapshot.plan if (food.day_type, food.slot) == key
    )


def _program_swap_problems(swap: tuple[str, str], before: Snapshot, after: Snapshot) -> list[str]:
    old, new = swap
    expected = tuple(
        (day, tuple(new if name == old else name for name in names)) for day, names in before.program
    )
    if expected == before.program:
        return [f"the made-up Player has no {old} to swap"]
    if after.program != expected:
        return [f"was asked to swap {old} for {new}, but the saved program says something else"]
    return []


def _program_remove_problems(remove: tuple[str, str], before: Snapshot, after: Snapshot) -> list[str]:
    target_day, exercise = remove
    expected = tuple(
        (day, tuple(name for name in names if name != exercise) if day == target_day else names)
        for day, names in before.program
    )
    if expected == before.program:
        return [f"the made-up Player has no {exercise} on {target_day} to remove"]
    if after.program != expected:
        return [f"was asked to remove {exercise} from {target_day}, but the saved program says something else"]
    return []


def check_turn(
    turn: Turn, reply: Reply, previous: Sequence[str], before: Snapshot, after: Snapshot,
    foods: Mapping[str, str],
) -> list[str]:
    """Every broken rule in one reply, in plain words, starting with the rule's name."""
    offer = previous[-1] if previous else ""
    found = [
        *((TRUE, problem) for problem in check_true(reply.text, after, foods)),
        *((UNDERSTOOD, problem) for problem in check_understood(turn, reply)),
        *((MOVES_FORWARD, problem) for problem in check_moves_forward(turn, reply.text, previous)),
        *((DID_IT, problem) for problem in check_did_it(turn, reply.text, offer, before, after, foods)),
    ]
    if reply.asked_paid_model:
        found.append((UNDERSTOOD, "needed the paid model for a message our own code should answer"))
    return [f"{rule}: {problem}" for rule, problem in found]


def _egp(value: float | None) -> str:
    return "nothing we can price" if value is None else f"{value:.0f}"
