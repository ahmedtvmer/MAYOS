"""Chat questions about the Low budget option or the saved weekly budget (#1192).

Code answers with one fixed reply that points to the Nutrition tab. The model is
never told the option exists: the turn does not reach it, and the reply and the
question before it are left out of the history of later turns.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

REPLIES = {
    "en": (
        "Your weekly food budget and the Low budget option are in the Nutrition tab, under Food budget. "
        "You see them and change them there; nothing about them changes from this chat. "
        "They are part of Lifter Pro. If you can't see them, update the app first."
    ),
    "ar": (
        "ميزانية الأكل في الأسبوع واختيار «ميزانية قليلة» موجودين في صفحة التغذية، تحت «ميزانية الأكل». "
        "تقدر تشوفهم وتغيّرهم من هناك، ومفيش حاجة فيهم بتتغيّر من الشات. "
        "هما جزء من Lifter Pro. لو مش ظاهرين عندك، حدّث التطبيق الأول."
    ),
}
_REPLY_TEXTS = frozenset(REPLIES.values())

_BUDGET_EN = r"bud?[gj]{1,2}[ei]?t"
_BUDGET_AR = r"(?:ال)?مي?زا?ني"
_BUDGET_FRANCO = r"m[ei]?zan\w*"
#: The option by its name, in English, Arabic and Franco.
_LOW = (
    rf"(?:low[\s-]*{_BUDGET_EN}"
    rf"|{_BUDGET_AR}(?:ه|تي)\s+(?:ال)?قليله"
    r"|لو\s*با?د[جچ]ت"
    rf"|{_BUDGET_FRANCO}\s+(?:el\s*)?(?:2|a|o|q)?[oau]?l[aeiy]+l\w*)"
)
_CONTROL = (
    r"(?:turn(?:ed)?|switch(?:ed)?|enabled?|disabled?|activated?|deactivate|toggle|use|button|option|mode"
    r"|زر|زرار|خيار|اختيار|اوبشن|وضع|خاصيه|(?:ا|ت)?شغل(?:ي|لي|ها)?|تشغيل|ا?فعل|تفعيل"
    r"|ا?قفل(?:ي|لي)?|الغي|اطفي|طفي|وقف"
    r"|zo?rar|sha(?:gh|8)a[lr]\w*|fa3\w*l|[ae]?2fel\w*|etfi|waffaf)"
)
_RE_LOW_BUDGET = re.compile(
    rf"(?:^|\W){_CONTROL}\s+(?:\S+\s+){{0,3}}?(?:ال|el\s*)?{_LOW}(?:\W|$)"
    rf"|(?:^|\W){_LOW}\s+(?:button|option|mode|switch|toggle|feature|setting|زرار|zo?rar)(?:\W|$)"
    rf"|(?:^|\W){_LOW}\s+(?:on|off|شغاله?|مقفوله?|shaghal\w*|ma2fol\w*)\s*[?؟!.]*$"
    rf"|\b(?:what(?:'?s|\s+is|\s+does)?|how\s+does|where(?:'?s|\s+is)?|explain)\s+(?:the\s+)?{_LOW}(?:\W|$)"
    rf"|(?:^|\s)(?:يعني\s+ايه|ايه\s+(?:هو|هي)|فين|ya3ni\s+eh?|fe+i?n)\s+(?:el\s*)?{_LOW}(?:\W|$)"
    rf"|(?:^|\W){_LOW}\s+(?:دي?\s+)?(?:يعني\s+ايه|فين|بي?ت?عمل\s+ايه|ya3ni\s+eh?|fe+i?n)(?:\W|$)",
    re.IGNORECASE,
)
_RE_SAVED_BUDGET = re.compile(
    r"\b(?:what(?:'?s|\s+is|\s+was)?|where(?:'?s|\s+is)?|show(?:\s+me)?|see|change|update|edit|remove|delete"
    rf"|clear|reset)\s+my\s+(?:(?:saved|weekly|week|food)\s+){{0,2}}{_BUDGET_EN}\b"
    r"|(?:^|\s)(?:غير|اغير|عدل|اعدل|امسح|شيل|الغي|وريني|فين)\s+(?:لي\s+)?"
    rf"{_BUDGET_AR}(?:ه|تي)(?:\W|$)"
    rf"|(?:^|\s){_BUDGET_AR}تي\s+(?:الاسبوعيه\s+)?(?:كام|ايه|فين)(?:\W|$)"
    rf"|\b(?:a?(?:gh|8)ayy?ar|emsa7|she+l|wari+ni|fe+i?n)\s+(?:el\s*)?{_BUDGET_FRANCO}\b"
    r"|\bm[ei]?zan\w*t[iy]\s+(?:kam|eh?|fe+i?n)\b",
    re.IGNORECASE,
)
_RE_FOLLOW_UP = re.compile(
    r"\b(?:turn|switch|enable|disable|activate|on|off|where|how|do\s+it)\b"
    r"|(?:^|\s)(?:شغله|شغلها|شغلهولي|شغلهالي|اقفله|اقفلها|الغيه|الغيها|فين|ازاي)(?:\W|$)"
    r"|\b(?:sha(?:gh|8)alo?h?a?|e?2felo?h?a?|fe+i?n|e?za+y)\b",
    re.IGNORECASE,
)


def names_low_budget(text: str) -> bool:
    """True when normalized ``text`` is about the option itself, not a wish for a cheaper plan."""
    return _RE_LOW_BUDGET.search(text) is not None


def asks_saved_budget(text: str) -> bool:
    """True when normalized ``text`` asks to see, change or remove the saved budget, without an amount."""
    return not re.search(r"\d", _without_franco_digits(text)) and _RE_SAVED_BUDGET.search(text) is not None


def _without_franco_digits(text: str) -> str:
    """Franco letters such as the 7 in "emsa7" are not amounts."""
    return re.sub(r"(?<=[a-z])\d|\d(?=[a-z])", "", text)


def follows_up(text: str, previous_reply: str) -> bool:
    """True for a short "turn it on" right after the fixed reply."""
    return is_fixed_reply(previous_reply) and len(text.split()) <= 6 and _RE_FOLLOW_UP.search(text) is not None


def is_fixed_reply(text: str) -> bool:
    return text.strip() in _REPLY_TEXTS


def route(language: str) -> dict:
    """The routed turn that answers with the fixed reply and never calls the model."""
    reply = REPLIES["ar" if str(language).startswith("ar") else "en"]
    return {"intent": "telemetry_intercept", "intent_metadata": {"response_content": reply}, "active_intents": []}


def hidden_indexes(roles_and_texts: Sequence[tuple[str, str]]) -> set[int]:
    """Positions of every fixed reply and of the question it answered."""
    hidden: set[int] = set()
    for index, (role, text) in enumerate(roles_and_texts):
        if role == "assistant" and is_fixed_reply(text):
            hidden.add(index)
            if index and roles_and_texts[index - 1][0] == "user":
                hidden.add(index - 1)
    return hidden
