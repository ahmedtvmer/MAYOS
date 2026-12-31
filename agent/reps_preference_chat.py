"""Changing the reps preference from chat, with buttons (#1045).

Reps preference left the intake (#1037). A request such as "change my reps",
"I want heavier, lower reps", «عايز عدات أقل» or "3ayez 3adat a2al" gets a
fixed question with Low / Balanced / High buttons and one line each on what
changes. A tap saves it through the profile path, which rebuilds the program.
Code asks and code saves; the model is not involved.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from agent.reply_actions import choice_actions

REPS_OFFER_KIND = "rep_preference"
REPS_VALUES = ("low", "balanced", "high")
_ANSWERS = {f"reps {value}": value for value in REPS_VALUES}

_REPS_WORD = r"(?:re+p+s?|repetitions?|rep\s*range|rep\s*preference)"
_EN_CHANGE = re.compile(
    r"\b(?:change|chang|chnage|chnge|chage|cahnge|switch|update|edit|set|adjust|modify)\b.{0,25}?\b(?:my\s+)?"
    + _REPS_WORD + r"\b",
    re.IGNORECASE,
)
_EN_DIRECTION = re.compile(
    r"\b(?:low(?:er)?|high(?:er)?|fewer|less|more|heav(?:y|ier)|light(?:er)?)\b"
    r"(?:[\s,]+(?:weights?|and|but|with|,))*[\s,]+(?:low(?:er)?\s+|high(?:er)?\s+|more\s+|fewer\s+|less\s+)?"
    + _REPS_WORD + r"\b",
    re.IGNORECASE,
)
_EN_REPS_THEN_DIRECTION = re.compile(
    _REPS_WORD + r"\s+(?:lower|higher|less|more|fewer|heavier|lighter)\b", re.IGNORECASE
)
_EN_PREFERENCE = re.compile(r"\brep(?:s)?\s*(?:preference|range|scheme)\b", re.IGNORECASE)
_AR_REPS = re.compile(r"(?:عد(?:ّ)?ات|العد(?:ّ)?ات|تكرارات|التكرارات|عدد\s+العد(?:ّ)?ات|ريبس|الريبس|ريبات)")
_AR_CHANGE = re.compile(
    r"(?:غي(?:ّ)?ر|اغي(?:ّ)?ر|أغي(?:ّ)?ر|نغي(?:ّ)?ر|عايز|عاوز|عاوزه|عايزه|محتاج|أقل|اقل|أكتر|اكتر|أكثر|اكثر|كتير|قليل(?:ة|ه)?|تقيل|تقيلة|خفيف|خفيفة|زو(?:ّ)?د|قل(?:ّ)?ل)"
)
_FRANCO_REPS = re.compile(r"\b(?:3a?dd?at|3eddat|t[ae]?krar(?:at)?|reps?)\b", re.IGNORECASE)
_FRANCO_CHANGE = re.compile(
    r"\b(?:a2al|a2all|aktar|aktr|3ayz|3ayez|3awz|3awez|8ayar|ghayar|8ayyar|t2eel|t2il|5afeef|5afif|kteer|2olayel)\b",
    re.IGNORECASE,
)
# A question about one exercise ("more reps on bench?") is not the preference.
_ONE_EXERCISE = re.compile(r"\b(?:on|for|in)\s+(?:the\s+)?[a-z]{3,}", re.IGNORECASE)

_COPY = {
    "en": {
        "question": "Which reps suit you? This changes the rep ranges in your whole program.",
        "lines": {
            "low": "Low reps: heavier weights, about 5–9 reps on big lifts and 9–14 on small ones.",
            "balanced": "Balanced: 6–10 reps on big lifts and 10–15 on small ones (the default).",
            "high": "High reps: lighter weights, about 8–12 reps on big lifts and 12–17 on small ones.",
        },
        "labels": {"low": "Low reps", "balanced": "Balanced", "high": "High reps"},
        "current": "Now: {label}.",
        "saved": "Done, your reps are now {label}. I rebuilt your program with the new ranges.",
        "saved_no_rebuild": "Done, your reps are now {label}.",
        "same": "Your reps are already {label}; nothing changed.",
        "coach": "Saved {label}. Your Coach controls your program, so they'll see it.",
    },
    "ar": {
        "question": "أنهي عدّات تناسبك؟ ده بيغيّر مدى العدّات في برنامجك كله.",
        "lines": {
            "low": "عدّات قليلة: أوزان أتقل، حوالي 5–9 عدّات في التمارين الكبيرة و9–14 في الصغيرة.",
            "balanced": "متوازن: 6–10 عدّات في التمارين الكبيرة و10–15 في الصغيرة (الافتراضي).",
            "high": "عدّات كتير: أوزان أخف، حوالي 8–12 عدّة في التمارين الكبيرة و12–17 في الصغيرة.",
        },
        "labels": {"low": "عدّات قليلة", "balanced": "متوازن", "high": "عدّات كتير"},
        "current": "دلوقتي: {label}.",
        "saved": "تمام، عدّاتك بقت {label}. وعدّلت برنامجك على المدى الجديد.",
        "saved_no_rebuild": "تمام، عدّاتك بقت {label}.",
        "same": "عدّاتك أصلًا {label}، مفيش حاجة اتغيرت.",
        "coach": "حفظت {label}. مدربك هو اللي ماسك برنامجك، فهيشوفها.",
    },
}


def _lang(language: str) -> str:
    return "ar" if str(language or "").startswith("ar") else "en"


def is_reps_request(query: str) -> bool:
    """A request to change the reps preference, loosely worded (EN, AR, Franco)."""
    text = str(query or "").strip()
    if not text or len(text) > 200:
        return False
    if _EN_PREFERENCE.search(text) or _EN_CHANGE.search(text) or _EN_REPS_THEN_DIRECTION.search(text):
        return True
    if _EN_DIRECTION.search(text) and not _ONE_EXERCISE.search(text.split("rep", 1)[-1]):
        return True
    if _AR_REPS.search(text) and _AR_CHANGE.search(text):
        return True
    return bool(_FRANCO_REPS.search(text) and _FRANCO_CHANGE.search(text))


def question(language: str, current: str | None) -> dict[str, Any]:
    """The fixed question with one button per reps preference."""
    copy = _COPY[_lang(language)]
    lines = [copy["question"], *(f"• {copy['lines'][value]}" for value in REPS_VALUES)]
    if current in REPS_VALUES:
        lines.append(copy["current"].format(label=copy["labels"][current]))
    return {
        "response_content": "\n".join(lines),
        "reply_actions": choice_actions(
            uuid.uuid4().hex,
            [
                (_COPY["en"]["labels"][value], _COPY["ar"]["labels"][value], f"reps {value}")
                for value in REPS_VALUES
            ],
            offer_kind=REPS_OFFER_KIND,
        ),
    }


def tapped_value(query: str, latest_actions: list[dict[str, Any]] | None) -> str | None:
    """The preference a tap on the latest question chose, or None."""
    answer = str(query or "").strip().casefold()
    if answer not in _ANSWERS:
        return None
    offered = {
        str(action.get("answer") or "").strip().casefold()
        for action in latest_actions or []
        if action.get("offer_kind") == REPS_OFFER_KIND
    }
    return _ANSWERS[answer] if answer in offered else None


def saved_reply(value: str, previous: str | None, result: dict[str, Any], language: str) -> str:
    copy = _COPY[_lang(language)]
    label = copy["labels"][value]
    if previous == value:
        return copy["same"].format(label=label)
    if result.get("program_blocked"):
        return copy["coach"].format(label=label)
    if result.get("program_rebuilt"):
        from service.focus_extras import with_explanation

        return with_explanation(
            copy["saved"].format(label=label),
            result.get("focus_cross_day_explanation"), _lang(language),
        )
    return copy["saved_no_rebuild"].format(label=label)


def turn(
    query: str,
    ledger: Any,
    store: Any,
    player_account_id: str | None,
    latest_actions: list[dict[str, Any]] | None,
    language: str,
) -> dict[str, Any] | None:
    """Handles a reps request or a tap on the reps buttons; None otherwise."""
    profile = ledger.get_player_profile() or {}
    current = profile.get("rep_preference")
    value = tapped_value(query, latest_actions)
    if value is not None:
        from service.profile import update_profile

        result = (
            {} if current == value
            else update_profile(store, ledger.ledger_id, {"rep_preference": value}, player_account_id, ledger)
        )
        return {"response_content": saved_reply(value, current, result or {}, language)}
    if is_reps_request(query):
        return question(language, current)
    return None
