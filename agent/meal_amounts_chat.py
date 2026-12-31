"""Chat: the Player sets their own grams for a planned meal (#1265).

"edit lunch to be 350 g rice and 150 g chicken" is read by code, shown with its
new calories and protein, and saved only after yes. English, Arabic and Franco.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from agent import food_swap_chat as swaps
from agent.reply_actions import yes_no_actions
from service import food_swaps, meal_amounts

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_UNIT = r"(?:grams?|grammes?|gramat|geram|garam|gms?|grm|gr|g|جرامات|جرام|جراما|غرام|جم|غ|ج)"
_AMOUNT = re.compile(rf"(?<![\w.])(\d{{1,4}})(?:\s*({_UNIT})(?!\w)|(?![\w.%]))", re.IGNORECASE)
#: A bare number after one of these is not grams.
_OTHER_UNIT = re.compile(
    r"\s*(?:k?cal\w*|egp|le|pounds?|eggs?|pieces?|cups?|spoons?|tbsp|tsp|slices?|loa\w+|times|days?|min\w*|kg|ml|l"
    r"|سعر\w*|جنيه|بيض\w*|حبة|حبات|كوب\w*|معلق\w*|رغيف|أرغفة|ارغفة|مرات|يوم|أيام|دقيق\w*|كيلو|مل|لتر)(?!\w)",
    re.IGNORECASE,
)
_VERB = re.compile(
    r"\b(?:edit|edti|eidt|change|chang|chnge|chagne|make|mak|set|put|update|adjust|modify|increase|decrease|reduce|raise|lower|want|need"
    r"|(?:5|kh)a+l+[iye]*\w*|3ad+[ie]l\w*|(?:8|gh)ay+[aie]r\w*|zaw+[ie]d\w*|[2a]?al+[ie]l\w*|7ot+\w*|hot+[ao]?|3a[yw][ie]?z\w*|zab+at\w*)\b"
    r"|(?<!\w)(?:و)?(?:خا?ل[يى]\w*|عد[ّ]?ل\w*|غي[ّ]?ر\w*|زو[ّ]?د\w*|قل[ّ]?ل\w*|حط\w*|ظبط\w*|اظبط\w*|اعمل\w*|عايز\w*|عاوز\w*)",
    re.IGNORECASE,
)
_NOT_A_CHANGE = re.compile(
    r"^\s*(?:how|what|whats|is|are|should|does|do|did|why|which|when|هل|كام|ليه|لية|ايه|إيه|كم)\b"
    r"|\bhow\s+(?:many|much)\b|كام\s+(?:سعر|جرام|بروتين)|\bkam\b"
    r"|\b(?:ate|eaten|had|log|logged|record|recipe|akalt|kalt|sag+el)\b|(?<!\w)(?:أكلت|اكلت|كلت|سج[ّ]?ل\w*|وصفة|وصفه)(?!\w)"
    r"|\b(?:swap|replace|switch|substitute|instead|badal|badel|baddel)\b|(?<!\w)(?:بد[ّ]?ل\w*|استبدل\w*|مكان)(?!\w)",
    re.IGNORECASE,
)
_MACRO = re.compile(
    r"^(?:(?:of|my|the|daily|total)\s+)*(?:protein|carbs?|carbohydrates?|fats?|fib(?:er|re)|sugar|calories|macros"
    r"|(?:ال)?بروتين|(?:ال)?كارب\w*|(?:ال)?كربوهيدرات|(?:ال)?نشويات|(?:ال)?دهون|(?:ال)?سعرات|(?:ال)?سكر)$",
    re.IGNORECASE,
)
#: "50 g more" asks for a change by an amount, and only a final amount is safe to save.
_RELATIVE = re.compile(
    r"\bby\s+\d|\d\s*(?:g|gm|grams?)?\s*(?:more|less|extra)\b|\b(?:extra|another)\s+\d"
    r"|(?<!\w)ب\s?\d|\d\s*(?:جرام|جم)?\s*(?:زيادة|زياده|كمان|أقل|اقل|أكتر|اكتر)(?!\w)",
    re.IGNORECASE,
)
_AR_IN = r"(?:و)?(?:في\s+|ف\s+|بتاع\s+|على\s+)?(?:ال|لل|ل|بال)?"
_SLOTS = (
    ("morning_snack", re.compile(r"\b(?:morning|first)\s+snack\b|\bsnack\s+(?:el\s+)?sob[h7]\b|(?<!\w)(?:ال)?سناك\s+(?:ال)?(?:صبح|أول|اول)(?!\w)", re.I)),
    ("afternoon_snack", re.compile(r"\b(?:afternoon|evening|second)\s+snack\b|\bsnack\s+(?:el\s+)?3asr\b|(?<!\w)(?:ال)?سناك\s+(?:ال)?(?:عصر|تاني|ثاني)(?!\w)", re.I)),
    ("breakfast", re.compile(rf"\b(?:break?fast|brekfast|brakfast|fetar|fotar|fetaar|ftar)\b|(?<!\w){_AR_IN}(?:فطار|فطور|إفطار|افطار)(?!\w)", re.I)),
    ("lunch", re.compile(rf"\b(?:lunch|launch|lunsh|ghada|8ada)\b|(?<!\w){_AR_IN}(?:غداء|غدا|غدايا)(?!\w)", re.I)),
    ("dinner", re.compile(rf"\b(?:dinner|diner|dinnar|supper|3asha)\b|(?<!\w){_AR_IN}(?:عشاء|عشا|عشايا)(?!\w)", re.I)),
)
_DAYS = (
    ("training_day", re.compile(r"\b(?:on\s+)?(?:my\s+)?(?:training|workout|gym)\s+days?\b|(?<!\w)(?:في\s+)?(?:يوم|أيام|ايام)\s+(?:ال)?(?:تمرين|جيم)(?!\w)", re.I)),
    ("rest_day", re.compile(r"\b(?:on\s+)?(?:my\s+)?(?:rest|off)\s+days?\b|(?<!\w)(?:في\s+)?(?:يوم|أيام|ايام)\s+(?:ال)?(?:راحة|راحه)(?!\w)", re.I)),
)
_JOINERS = re.compile(
    r"[,،;.!?؟\n+&:=]|\b(?:and|with|plus|then|but|w|we|ma3a?)\b|(?<!\w)(?:و|مع|وكمان|بس)(?!\w)", re.IGNORECASE,
)
#: Words around a food name that never name the food, cooking words included.
_FILLER = re.compile(
    r"\b(?:to|be|is|it|of|my|the|a|an|for|at|in|on|as|me|i|we|you|can|could|please|pls|have|only|just|about|around|from"
    r"|meal|plan|amounts?|grams?|same|current|roasted|grilled|boiled|baked|cooked|el|il|fel|fil|fi|fe|yeb2a|yb2a|tb2a|teb2a"
    r"|le|la|mashwy|mashwi|maslo2|maslouk|men|mn)\b"
    r"|(?<!\w)(?:من|في|ف|على|علي|يبقى|يبقي|تبقى|تبقي|يكون|تكون|لو|سمحت|ممكن|بس|الوجبة|وجبة|كمية|مشوي|مشوية|مسلوق|مسلوقة|ل|الى|إلى|لحد)(?!\w)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class AmountRequest:
    slot: str | None
    day_type: str | None
    #: ``(grams, words after the number, words before it)``
    amounts: tuple[tuple[int, str, str], ...]
    relative: bool
    other_units: bool


def _phrase(text: str, *, last: bool = False) -> str:
    """The food words next to a number: up to the first joiner after it, or from the last one before it."""
    chunks = [_FILLER.sub(" ", _VERB.sub(" ", chunk)) for chunk in _JOINERS.split(text)]
    chunks = [" ".join(chunk.split()) for chunk in chunks]
    chunks = [chunk for chunk in chunks if chunk]
    if not chunks:
        return ""
    return chunks[-1 if last else 0]


def parse(query: str, *, any_wording: bool = False) -> AmountRequest | None:
    """The amounts a message sets, or None when it is not a request to set amounts.

    ``any_wording`` also reads a message without a known verb, for a check that saves nothing.
    """
    text = swaps._RE_ARABIC_DIACRITICS.sub("", str(query or "")).translate(_DIGITS)
    text = re.sub(r"(?<!\w)([وبل])(?=\d)", r"\1 ", text)
    if not (any_wording or _VERB.search(text)) or _NOT_A_CHANGE.search(text):
        return None
    slots = [slot for slot, pattern in _SLOTS if pattern.search(text)]
    days = [day for day, pattern in _DAYS if pattern.search(text)]
    if len(slots) > 1:
        return None
    for _name, pattern in (*_SLOTS, *_DAYS):
        text = pattern.sub(" ", text)
    text = re.sub(r"(?<!\w)و(?=[\u0621-\u064a]{2,}\s+\d)", "و ", text)
    found = list(_AMOUNT.finditer(text))
    if not any(match[2] for match in found):
        return None
    grams = [
        match for match in found
        if match[2] or (int(match[1]) >= MIN_BARE_GRAMS and not _OTHER_UNIT.match(text, match.end()))
    ]
    amounts = []
    for index, match in enumerate(grams):
        start = grams[index - 1].end() if index else 0
        end = grams[index + 1].start() if index + 1 < len(grams) else len(text)
        amounts.append((int(match[1]), _phrase(text[match.end():end]), _phrase(text[start:match.start()], last=True)))
    if any(_MACRO.match(words) for _grams, *sides in amounts for words in sides if words):
        return None
    return AmountRequest(
        slots[0] if slots else None, days[0] if len(days) == 1 else None, tuple(amounts),
        bool(_RELATIVE.search(text)), len(grams) < len(found),
    )


#: "350 g rice and 150 chicken": a number this big without a unit is grams too.
MIN_BARE_GRAMS = 20


def names_amounts(query: str) -> bool:
    return meal_amounts.feature_enabled() and parse(query) is not None


#: Words of a reply that says a change was made.
_SAYS_CHANGED = re.compile(
    r"\b(?:done|now|updated|changed|adjusted|saved|set|edited|modified)\b"
    r"|(?<!\w)(?:تمام|دلوقتي|دلوقت|خلاص|بق[تىي]\w*|ات(?:غير|عدل|حفظ|سجل|ظبط)\w*|(?:عدل|غير|حفظ|خلي|ظبط|سجل)ت\w*)(?!\w)",
    re.IGNORECASE,
)


def unsaved_claim_reply(query: str, reply: str, language: str) -> str | None:
    """What to say instead when the model reports new meal amounts, which only code can save (#1268)."""
    if not meal_amounts.feature_enabled():
        return None
    request = parse(query, any_wording=True)
    text = swaps._RE_ARABIC_DIACRITICS.sub("", str(reply or ""))
    if request is None or request.slot is None or not _SAYS_CHANGED.search(text):
        return None
    return _say(
        swaps._lang(language) == "ar",
        "I haven't changed your meals. To set your own amounts, send the meal and the grams, "
        "like \"make lunch 300 g rice\", and I'll show you the new numbers before anything is saved.",
        "لسه مغيّرتش حاجة في وجباتك. عشان تحدد الكميات بنفسك، ابعت الوجبة والجرامات، "
        "زي «خلي الغدا 300 جرام رز»، وهوريك الأرقام الجديدة قبل ما أحفظ أي حاجة.",
    )["response_content"]


def _franco_as_arabic(phrase: str) -> str:
    """ "sodor ferakh" as one Arabic name, so it is not matched word by word to any chicken."""
    known = [swaps._lookup_franco_alias(word) for word in phrase.split()]
    if len(known) < 2 or not all(known):
        return phrase
    return " ".join(dict.fromkeys(word for terms in known for word in terms[0].split()))


def _in_plan(phrase: str, foods: list[dict[str, Any]], store: Any) -> dict[str, Any] | None:
    """The planned food a phrase names. "Brown rice" is not the plan's white rice when the library has it."""
    words = phrase.split()
    for size in range(len(words), 0, -1):
        for start in range(len(words) - size + 1):
            matches = swaps.match_plan_food(" ".join(words[start:start + size]), foods)
            if matches:
                return matches[0]
        if size == len(words) and size > 1 and swaps._library_has_food(phrase, store, whole_word=True):
            return None
    return None


def _named(request: AmountRequest, foods: list[dict[str, Any]], store: Any) -> list[tuple[int, str, Any]]:
    """``(grams, words, food)`` per amount. The food is a planned one, True for a library food, or None."""
    readings = []
    for side in (1, 2):
        reading = []
        for amount in request.amounts:
            words = _franco_as_arabic(amount[side])
            food = _in_plan(words, foods, store) if words else None
            if food is None and words and swaps._library_has_food(words, store, whole_word=True):
                food = True
            reading.append((amount[0], words, food))
        readings.append(reading)
    # "350 g rice" and "rice 350 g": the side that names every food is the one meant.
    return max(readings, key=lambda reading: sum(food is not None for _grams, _words, food in reading))


def _slots_of(food: dict[str, Any]) -> set[str]:
    return {occurrence["slot"] for occurrence in food["occurrences"]}


def route(query: str, ledger: Any, store: Any) -> dict[str, Any] | None:
    """The food_swap route for a request to set amounts, or None for any other message."""
    request = parse(query) if meal_amounts.feature_enabled() else None
    if request is None:
        return None
    plan = food_swaps.plan_foods(ledger)
    if plan["state"] == "ready":
        foods = plan["foods"]
        if request.slot is not None:
            foods = [food for food in foods if request.slot in _slots_of(food)]
        named = [food for _grams, _words, food in _named(request, foods, store)]
        known = any(named) if request.slot is not None else all(isinstance(food, dict) for food in named)
    else:
        known = request.slot is not None and any(food for *_words, food in _named(request, [], store))
    if not known:
        return None
    return {"intent": "food_swap", "intent_metadata": {"action": "amounts", "query": query}}


def _say(arabic: bool, english: str, arabic_text: str) -> dict[str, Any]:
    return {"response_content": arabic_text if arabic else english}


def _library_change(ledger, store, plan, slot, meal, words, claimed, language):
    """``(role, food, None)`` for a food new to the meal, or ``(None, None, reply)``."""
    arabic = swaps._lang(language) == "ar"
    label = swaps._SLOT_LABELS["ar" if arabic else "en"].get(slot, slot)
    reasons = set()
    for part in meal["foods"]:
        role = part.get("role")
        if role not in food_swaps.SWAP_PART_MESSAGES or role in claimed:
            continue
        found = food_swaps.resolve_target_candidates(
            ledger, store, part["id"], role, meal, words, plan["restrictions"],
            fallback_queries=swaps._fallback_queries(words),
            priority_queries=swaps._swap_priority_queries(words),
            variants=plan["variants"], language=language,
            priority_food_ids=swaps._swap_priority_food_ids(words),
            word_alias_lookup=swaps._lookup_franco_alias,
        )
        if found["status"] == "clear":
            return role, found["food"], None
        if found["status"] in {"ambiguous", "closest"}:
            names = [swaps._food_label(food, language) for food in found["candidates"]]
            return None, None, _say(
                arabic,
                f"Which one do you mean by \"{words}\": {', '.join(names)}? Send the amounts again with that name.",
                f"تقصد إيه بـ «{words}»: {'، '.join(names)}؟ ابعت الكميات تاني بالاسم ده.",
            )
        reasons.add(found.get("reason"))
    if "restricted" in reasons:
        return None, None, _say(
            arabic,
            f"I can't put {words} in {label}: it doesn't fit your food restrictions. Nothing changed.",
            f"مش هقدر أحط «{words}» في {label}: مش مناسب لقيود الأكل بتاعتك. مفيش حاجة اتغيرت.",
        )
    return None, None, _say(
        arabic,
        f"I can't put {words} in {label}: it doesn't take the place of any food there. Nothing changed.",
        f"مش هقدر أحط «{words}» في {label}: مش بياخد مكان أي أكلة فيها. مفيش حاجة اتغيرت.",
    )


def _changes(ledger, store, plan, slot, day_type, named, language):
    """``(changes, None)`` for the days whose meal holds most of the named foods, or ``(None, reply)``."""
    meals = {
        day: meal for day, variant in plan["variants"].items()
        for meal in variant["meals"] if meal["slot"] == slot and day_type in (None, day)
    }
    ids = {food["id"] for _grams, _words, food in named if isinstance(food, dict)}
    held = {day: len(ids & {str(food["id"]) for food in meal["foods"]}) for day, meal in meals.items()}
    changes = []
    for day, meal in meals.items():
        if held[day] < max(held.values()):
            continue
        parts = {str(food["id"]): food for food in meal["foods"] if food.get("role") in food_swaps.SWAP_PART_MESSAGES}
        claimed = {parts[food["id"]]["role"] for *_words, food in named if isinstance(food, dict) and food["id"] in parts}
        for grams, words, food in named:
            if isinstance(food, dict) and food["id"] in parts:
                old = parts[food["id"]]
                role, food_id = old["role"], food["id"]
            else:
                if isinstance(food, dict):
                    words = food["name"]
                role, new, reply = _library_change(ledger, store, plan, slot, meal, words, claimed, language)
                if reply is not None:
                    return None, reply
                claimed.add(role)
                old = next(part for part in meal["foods"] if part.get("role") == role)
                food_id = str(new["id"])
            if food_id != str(old["id"]) or float(old["grams"]) != grams:
                changes.append({
                    "day_type": day, "slot": slot, "role": role,
                    "old_id": str(old["id"]), "food_id": food_id, "grams": grams,
                })
    return changes, None


def _refusal(result: dict[str, Any], language: str, ledger: Any) -> dict[str, Any]:
    arabic = swaps._lang(language) == "ar"
    if result["state"] == "protein_cap":
        return _say(
            arabic,
            "These amounts would take your daily protein over your protein limit, so I can't save them. "
            "Check with your doctor before raising your protein.",
            "الكميات دي هتزوّد بروتين اليوم فوق الحد المسموح ليك، فمقدرش أحفظها. "
            "راجع دكتورك الأول قبل ما تزوّد البروتين.",
        )
    if result["state"] == "stale":
        return _say(
            arabic,
            "Your Nutrition plan changed after I showed those amounts, so nothing was saved. "
            "Send them again to see them on your current plan.",
            "خطة الأكل اتغيرت بعد ما وريتك الكميات، فمفيش حاجة اتحفظت. ابعتها تاني عشان أوريهالك على الخطة الجديدة.",
        )
    if result["state"] == "invalid" and result.get("reason") != "animal_rule":
        return _say(
            arabic,
            "I couldn't set those amounts in your plan. Nothing changed.",
            "مقدرتش أظبط الكميات دي في خطتك. مفيش حاجة اتغيرت.",
        )
    return swaps._plan_state_text(result["state"], language, ledger=ledger, preview=result)


def reply(query: str, ledger: Any, store: Any, language: str) -> dict[str, Any]:
    """Show what the asked amounts change and wait for yes, or say what is missing."""
    arabic = swaps._lang(language) == "ar"
    request = parse(query)
    plan = food_swaps.plan_foods(ledger)
    if plan["state"] != "ready" or request is None:
        return swaps._plan_state_text(plan["state"], language, ledger=ledger)
    if request.relative or request.other_units:
        return _say(
            arabic,
            "Tell me the final amount of each food in grams, like \"make lunch 200 g rice and 150 g chicken\". "
            "Nothing changed yet.",
            "قولي الكمية النهائية لكل أكلة بالجرام، زي «خلي الغدا 200 جرام رز و 150 جرام فراخ». لسه مفيش حاجة اتغيرت.",
        )
    slot, foods = request.slot, plan["foods"]
    if slot is not None:
        foods = [food for food in foods if slot in _slots_of(food)]
        if not foods:
            label = swaps._SLOT_LABELS["ar" if arabic else "en"].get(slot, slot)
            return _say(arabic, f"Your plan has no {label}. Nothing changed.", f"خطتك مفيهاش {label}. مفيش حاجة اتغيرت.")
    named = _named(request, foods, store)
    unknown = [words for _grams, words, food in named if food is None]
    ids = [food["id"] for *_words, food in named if isinstance(food, dict)]
    if unknown or len(ids) != len(set(ids)):
        about = f" \"{unknown[0]}\"" if unknown and unknown[0] else ""
        about_ar = f" «{unknown[0]}»" if about else ""
        return _say(
            arabic,
            f"I couldn't tell which food you mean by one of the amounts{about}. "
            "Write each food next to its grams, like \"200 g rice and 150 g chicken\". Nothing changed.",
            f"معرفتش تقصد أنهي أكلة في واحدة من الكميات{about_ar}. "
            "اكتب كل أكلة جنب الجرامات بتاعتها، زي «200 جرام رز و 150 جرام فراخ». مفيش حاجة اتغيرت.",
        )
    if any(not meal_amounts.MIN_GRAMS <= grams <= meal_amounts.MAX_GRAMS for grams, *_rest in named):
        return _say(
            arabic,
            f"Each amount has to be between {meal_amounts.MIN_GRAMS} and {meal_amounts.MAX_GRAMS} g. Nothing changed.",
            f"كل كمية لازم تكون بين {meal_amounts.MIN_GRAMS} و {meal_amounts.MAX_GRAMS} جرام. مفيش حاجة اتغيرت.",
        )
    if slot is None:
        shared = set.intersection(*(_slots_of(food) for *_words, food in named))
        if len(shared) != 1:
            return _say(
                arabic,
                "Which meal should I change? Send the amounts again with the meal, "
                "like \"make lunch 200 g rice\". Nothing changed yet.",
                "أغيّر أنهي وجبة؟ ابعت الكميات تاني ومعاها الوجبة، زي «خلي الغدا 200 جرام رز». لسه مفيش حاجة اتغيرت.",
            )
        slot = shared.pop()
    changes, problem = _changes(ledger, store, plan, slot, request.day_type, named, language)
    if problem is not None:
        return problem
    if not changes:
        return _say(arabic, "Your plan already has these amounts.", "الكميات دي موجودة في خطتك فعلاً.")
    preview = meal_amounts.preview(ledger, store, changes)
    if preview["state"] != "ready":
        return _refusal(preview, language, ledger)
    text = swaps._finalize(swaps._format_offer_text(preview, language))
    offer_id = ledger.set_pending_food_swap(
        {"plan_id": preview["plan_id"], "amounts": changes, "language": language}, text,
    )
    return {
        "response_content": text,
        "reply_actions": yes_no_actions(
            offer_id, offer_kind="food_swap",
            yes_en="Yes, save it", yes_ar="أيوه، احفظها", no_en="No", no_ar="لا",
        ),
    }


def confirm(metadata: dict[str, Any], ledger: Any, language: str) -> dict[str, Any]:
    ledger.clear_pending_food_swap()
    result = meal_amounts.apply(ledger, metadata.get("plan_id"), list(metadata.get("amounts") or []))
    if result["state"] != "applied":
        return _refusal(result, language, ledger)
    return {
        **_say(
            swaps._lang(language) == "ar",
            "Done, I saved the amounts to your Nutrition plan.",
            "تمام، الكميات اتحفظت في خطة أكلك.",
        ),
        "nutrition_updated": True,
    }
