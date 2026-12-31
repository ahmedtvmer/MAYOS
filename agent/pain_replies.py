"""Fixed Player chat replies for normal soreness and an ordinary joint ache (#1357).

Both are strict on purpose: a longer message, a question or any warning sign
keeps the usual path, so when it is unclear the full warning still wins.
"""

from __future__ import annotations

import re

from agent.clinical_guard import (
    ARABIC_SCRIPT_RE,
    is_mild_ache_without_red_flags,
    is_normal_muscle_soreness,
)
from core.arabic import normalize_arabic_text
from core.injuries import INJURY_BODY_AREA_LABELS, body_area_in_text

SORENESS_REPLIES = {
    "en": (
        "That sounds like normal muscle soreness. It often comes a day or two after a hard or new workout "
        "and eases in a few days.\n\n"
        "**You can still train:** use lighter weights, do fewer sets, or train other muscles today. "
        "Ask me for a lighter workout and I'll help.\n\n"
        "If the pain is sharp, or you see swelling or very dark urine, see a doctor."
    ),
    "ar": (
        "ده غالبًا تكسير عضلات عادي. بييجي بعد تمرين تقيل أو جديد بيوم أو يومين، وبيخف في كام يوم.\n\n"
        "**تقدر تتمرّن عادي:** خفّف الأوزان، أو قلّل المجموعات، أو العب عضلات تانية النهارده. "
        "اطلب مني تمرين أخف وأنا أساعدك.\n\n"
        "لو الوجع حاد، أو فيه ورم، أو لون البول غامق جدًا، اكشف عند دكتور."
    ),
}

_JOINT_REPLIES = {
    "en": (
        "Sorry about your {area}. Stop any exercise that makes it hurt for now.\n\n"
        "**How bad is the pain?**\n"
        "- **Mild:** you can train what doesn't hurt it. If it's still there after a few days, see a doctor or "
        "physiotherapist.\n"
        "- **Strong, sharp or sudden, or with swelling, numbness or popping:** don't train it, and see a doctor "
        "or physiotherapist.\n\n"
        "MAYOS isn't a doctor and can't tell you what's causing it."
    ),
    "ar": (
        "سلامتك من وجع {area}. وقّف أي تمرين بيزوّد الوجع دلوقتي.\n\n"
        "**الوجع قد إيه؟**\n"
        "- **خفيف:** اتمرّن على اللي ما بيوجعكش. لو فضل كام يوم، اكشف عند دكتور أو أخصائي علاج طبيعي.\n"
        "- **شديد أو حاد أو مفاجئ، أو معاه ورم أو تنميل أو طقطقة:** ما تتمرّنش عليه، واكشف عند دكتور أو أخصائي "
        "علاج طبيعي.\n\n"
        "MAYOS مش دكتور ومش هيقدر يعرف السبب."
    ),
}

_MAX_SORENESS_WORDS = 10
_MAX_ACHE_WORDS = 7

#: A question, a request, a number or "it's gone" is for the usual path.
_NOT_A_PLAIN_REPORT = re.compile(
    r"[?؟0-9٠-٩]"
    r"|\b(?:can|could|should|would|may|what|which|how|why|when|is\s+it|do|does|did|help|give|show|make|change|swap|"
    r"replace|move|skip|want|need|today|not|no|never|dont|isnt|gone|better|anymore|was|were|used|if)\b|n['’]t\b"
    r"|(?<![\u0621-\u064A])(?:ينفع|اقدر|ممكن|هل|ايه|اي|ازاي|ليه|عايز|عايزه|عاوز|عاوزه|محتاج|محتاجه|اعمل|غير|بدل|"
    r"شيل|لازم|النهارده|انهارده|مش|مفيش|مافيش|معنديش|ماعنديش|بدون|راح|خف|كان|كانت|لو)(?![\u0621-\u064A])",
    re.IGNORECASE,
)
#: Too strong, too long-lasting or after a hit or fall: the full warning.
_MORE_THAN_AN_ACHE = re.compile(
    r"\b(?:very|really|so|too|lot|bad|badly|worse|worst|terribl[ey]|awful|horribl[ey]|unbearable|killing|extreme(?:ly)?|"
    r"sudden(?:ly)?|strong|weeks?|months?|always|constant(?:ly)?|night|sleep|fell|fall|hit|crash(?:ed)?|accident|"
    r"twist(?:ed)?|weak|hot|red|fever)\b"
    r"|(?<![\u0621-\u064A])(?:و?(?:اوي|قوي|جدا|خالص|موت|هموت|مموتني|فظيع|رهيب|صعب|فجاه|بيزيد|زاد|شهر|شهور|اسبوع|"
    r"اسابيع|دايما|طول|نوم|انام|وقعت|وقع|خبطت|اتخبطت|خبطه|حادثه|لويت|ضعيف|سخن|سخنه|احمر|حراره))(?![\u0621-\u064A])",
    re.IGNORECASE,
)


def _language(message: str) -> str:
    return "ar" if ARABIC_SCRIPT_RE.search(message) else "en"


def _is_plain_report(message: str, max_words: int) -> bool:
    text = normalize_arabic_text(message)
    return len(message.split()) <= max_words and not (
        _NOT_A_PLAIN_REPORT.search(message)
        or _NOT_A_PLAIN_REPORT.search(text)
        or _MORE_THAN_AN_ACHE.search(message)
        or _MORE_THAN_AN_ACHE.search(text)
    )


def soreness_reply(message: str) -> str | None:
    """The fixed reply when the Player only says that muscles are sore."""
    if not _is_plain_report(message, _MAX_SORENESS_WORDS) or not is_normal_muscle_soreness(message):
        return None
    return SORENESS_REPLIES[_language(message)]


def joint_ache_reply(message: str) -> str | None:
    """The short reply that names the joint, or None when the full warning fits."""
    area = body_area_in_text(message)
    if (
        area is None
        or not _is_plain_report(message, _MAX_ACHE_WORDS)
        or not is_mild_ache_without_red_flags(message)
    ):
        return None
    language = _language(message)
    return _JOINT_REPLIES[language].format(area=INJURY_BODY_AREA_LABELS[language][area])


_HOW_BAD = ("**How bad is the pain?**", "**الوجع قد إيه؟**")
_STRONG = re.compile(
    r"\b(?:strong|sharp|sudden|bad|severe|swollen|swelling|numb\w*|popp?\w*|a\s+lot)\b"
    r"|(?<![\u0621-\u064A])(?:شديد|جامد|حاد|مفاجئ|فجاه|قوي|اوي|ورم|وارم|تنميل|منمل|طقطقه)(?![\u0621-\u064A])",
    re.IGNORECASE,
)
_NOT_STRONG = re.compile(r"\b(?:not|no|isnt)\b|n['’]t\b|(?<![\u0621-\u064A])(?:مش|مفيش|مافيش)(?![\u0621-\u064A])", re.IGNORECASE)


def answers_strong_pain(message: str, previous_reply: str) -> bool:
    """Whether a short answer to "How bad is the pain?" says it is strong."""
    text = normalize_arabic_text(message)
    return (
        any(question in previous_reply for question in _HOW_BAD)
        and len(message.split()) <= 5
        and bool(_STRONG.search(text))
        and not _NOT_STRONG.search(text)
    )


def doctor_question(body_area: str | None, message: str) -> str | None:
    """The doctor question with the body area in it, or None when no area is saved."""
    language = _language(message)
    label = INJURY_BODY_AREA_LABELS[language].get(body_area or "")
    if label is None:
        return None
    if language == "ar":
        return f"كشفت عند دكتور على وجع {label}؟"
    return f"Have you seen a doctor about your {label}?"
