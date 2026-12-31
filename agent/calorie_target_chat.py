"""Chat questions about the calorie target itself (#1338).

"Why this number?" and "can I eat less?" are answered by code with the same
explanation as the Targets view, so chat never works out another number. Any
other question, and a Player with no visible targets, continues to the model.
The patterns read text from ``_normalize_nutrition_query``.
"""

from __future__ import annotations

import re
from typing import Any

from service import nutrition, nutrition_explanation
from service.weight_history import player_local_date

_CALORIES = re.compile(r"\b(?:k?cals?|calou?ries?|calory|kalor\w*|so3r\w*|sa3r[ae]\w*|s3r[ae]\w*)\b|سعرات|سعره|سعراتي|كالوري")
_CALORIE_NUMBER = re.compile(r"(?<!\d)[1-5][,،]?\d{3}(?!\d)")
_TARGET = re.compile(r"\b(?:target|number|goal|hadaf\w*|rakam\w*|raqam\w*|target\w*)\b|هدف|تارجت|رقم")
#: Other numbers and plans that have their own answers.
_OTHER = re.compile(
    r"\b(?:proteins?|carbs?|carbohydrates?|fats?|fib(?:er|re)|water|sugars?|salt|sodium|weigh\w*|kilos?|kgs?|steps|sets|reps|"
    r"cardio|treadmill|burn\w*|work ?outs?|exercis\w*|program|price|cost|egp|meals?|breakfast|lunch|dinner|snacks?|"
    r"broten\w*|wazn\w*|tamr[ei]n\w*|mayy?a|fetar|ghada|3asha)\b"
    r"|بروتين|كارب|كربوهيدرات|دهون|الياف|مايه|ميه|سكر|ملح|وزن|كيلو|خطوات|مجموعات|عدات|كارديو|حرق|تمرين|تمارين|برنامج|"
    r"وجب|فطار|غدا|عشا|سناك|جنيه|بكام"
)
_WHY = re.compile(
    r"\bwhy\b|\bhow come\b|\bexplain\b|\bwhere (?:did|does|do|is)\b|"
    r"\bhow (?:did|do|does|was|were|is|are) .{0,40}\b(?:get|got|calculat\w*|work\w*|come up|came up|set|decid\w*|figur\w*|chos\w*|pick\w*)\b|"
    r"\b(?:leh|leih|leeh|lih|lyh|eshme3na|ezz?a[yi]|izz?a[yi]|mn[ie]+n|men[ei]+n)\b|"
    r"(?:^|\s)(?:ليه|لي[هة]|لماذا|اشمعني|ازاي|كيف|منين|اشرح\S*|فسر\S*)(?=\s|$|[؟?.!،,])"
)
_MINE = re.compile(
    r"\b(?:my|this|that|you|we|mayos|bta3\w*|btaa?3\w*|\w*7asab\w*|\w*7esb\w*|gebt\w*|gbt\w*|da|dah|dh|so3r\w*[yi])\b"
    r"|بتاعي|بتاعتي|سعراتي|هدفي|حسبت|حسبوا|حسبته|جبت|جبته|(?:^|\s)(?:ده|دي|دا|هذا|ليا|لي)(?=\s|$|[؟?.!،,])"
)
_END = r"(?=\s*(?:[?؟.!,،]|$)"
_EAT_LESS = re.compile(
    r"\b(?:can|could|may|should|shall|ok|okay|safe|fine|what if|allowed|want to|wanna)\b.{0,30}?"
    r"(?:\beat(?:ing)?\s+(?:even\s+)?(?:a\s+(?:bit|little|lot)\s+|much\s+)?(?:less|fewer|lower|below|under)"
    + _END + r"|\s+(?:than|calor\w*|k?cals?|food|if|to|and|so|this|that|my|\d))"
    r"|\b(?:go|drop|stay|be)\s+(?:below|under|lower|less)\b"
    r"|\b(?:lower|cut|reduce|drop|decrease)\s+(?:my|the|these|this)\s+(?:daily\s+)?(?:calor\w*|k?cals?))"
    r"|\b(?:yenfa3|ynfa3|yenf3|ynf3|momken|mumken|mmkn|a2dar|22dr|a2dr|3ady|3adi|law|lw|3ayez|3ayz|3ayza)\b.{0,20}?"
    r"(?:\b(?:a|2|2a)?a?k[aeo]?l\s+a2al{1,2}" + _END + r"|\s+(?:men|mn|mnen|so3r\w*|shwaya|3ashan|3shan))"
    r"|\b(?:a2all?el|anazz?el|2allel)\s+(?:el\s*)?so3r\w*)"
    r"|(?:^|\s)(?:ينفع|هينفع|ممكن|اقدر|عادي|لو|عايز|عايزه|عاوز|مسموح|يصح)(?=\s).{0,20}?"
    r"(?:\sا?اكلت?\s+(?:اكل\s+)?اقل" + _END + r"|\s+(?:من|سعرات|شويه|عشان|علشان))"
    r"|\s(?:انزل|اقلل|انقص|اخفض)\s+(?:عن\s+|تحت\s+|من\s+|في\s+)?(?:ال)?(?:سعرات|سعراتي|هدفي|هدف|\d))"
)
#: The whole message is "<one word> eat less?", so a typo in that word still counts.
_EAT_LESS_TYPO = re.compile(
    r"^(?:(?!(?:did|do|does|if|when|why|how|what|who|not|dont|never|leh|ezay|mesh|msh)\b)\w+\s+i\s+eat\s+less"
    r"|(?!(?:leh|leih|ezay|ezzay|emta|mesh|msh)\b)\w+\s+a?ko?l\s+a2al{1,2}"
    r"|(?!(?:ليه|ازاي|امتي|مش|لماذا|كيف)\s)\w+\s+ا?اكل\s+اقل)\s*[?؟]+\s*$"
)
#: Franco words of these questions: a Franco question gets its answer in Arabic.
_FRANCO = re.compile(
    r"\b(?:yenfa3|ynfa3|yenf3|ynf3|momken|mumken|mmkn|a2dar|22dr|a2dr|3ady|3adi|3ayez|3ayz|3ayza|a2al{1,2}|"
    r"leh|leih|leeh|lih|lyh|eshme3na|ezz?a[yi]|izz?a[yi]|keda|kda|bta3\w*|btaa?3\w*|so3r\w*|sa3r[ae]\w*|"
    r"\w*7asab\w*|hadaf\w*|ra[kq]am\w*)\b"
)
_ABOUT_CALORIES_REPLY = re.compile(r"kcal|calorie|سعرة|سعرات", re.IGNORECASE)


def question(text: str, previous_reply: str = "") -> str | None:
    """"why" or "less" when the message asks about the calorie target itself."""
    if not text or len(text) > 160 or _OTHER.search(text):
        return None
    if _EAT_LESS.search(text) or _EAT_LESS_TYPO.search(text):
        return "less"
    if not _WHY.search(text) or not _MINE.search(text):
        return None
    if _CALORIES.search(text):
        return "why"
    if _TARGET.search(text) and (
        _CALORIE_NUMBER.search(text) or _ABOUT_CALORIES_REPLY.search(previous_reply or "")
    ):
        return "why"
    return None


def route(text: str, previous_reply: str, ledger: Any, language: str) -> dict[str, Any] | None:
    """The routed turn with the fixed reply, or None to continue as before."""
    kind = question(text, previous_reply) if ledger is not None else None
    if kind is None:
        return None
    if _FRANCO.search(text):
        language = "ar"
    state = nutrition.read(ledger, language, today=player_local_date(ledger, ledger.ledger_id))
    explanations = state.get("explanation")
    if explanations is None:
        return None
    explanation = explanations["ar" if str(language).startswith("ar") else "en"]
    reply = (nutrition_explanation.why_reply(explanation, language) if kind == "why"
             else nutrition_explanation.eat_less_reply(explanation, language))
    if not reply:
        return None
    return {"intent": "telemetry_intercept", "intent_metadata": {"response_content": reply}, "active_intents": []}
