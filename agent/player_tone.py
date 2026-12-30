"""How the Player talks, learned by code from their chat messages (#899).

The assistant answers like a training buddy, in the Player's own language and
tone. Code reads each Player message for a few fixed markers and saves the tone
to the Player card after it is seen in ``STREAK_TO_SAVE`` messages; the model
never writes it. Only fixed choices are stored, never the Player's words.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

DIALECTS = ("egyptian", "msa", "franco", "english")
REGISTERS = ("street", "friendly", "formal")
STREAK_TO_SAVE = 3  # same tone in 3 messages, so one joke message changes nothing
QUIET_TO_RESET = 10  # 10 real messages without street or formal words: back to friendly

DIALECT_LABELS = {
    "egyptian": "Egyptian Arabic",
    "msa": "formal Modern Standard Arabic",
    "franco": "Egyptian Arabic in Arabic script (the Player types Franco)",
    "english": "English",
}
REGISTER_LABELS = {
    "street": "street-casual, like a gym buddy (يسطا، يا باشا، يا معلم)",
    "friendly": "friendly everyday",
    "formal": "formal and polite (حضرتك)",
}

_DIACRITICS_RE = re.compile(r"[ً-ٰٟـ]")
_ARABIC_LETTER_RE = re.compile(r"[ء-ي]")
_LATIN_LETTER_RE = re.compile(r"[A-Za-z]")
_WORD_RE = re.compile(r"[\w']+", re.UNICODE)
# "3ayez", "7aga"; two letters at least, so set notation like "5x5" is not Franco.
_FRANCO_DIGIT_WORD_RE = re.compile(r"^(?=(?:.*[a-z]){2})(?=.*[235789])[a-z235789']+$")


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").casefold()
    text = _DIACRITICS_RE.sub("", text)
    return text.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه"}))


def _words(*items: str) -> frozenset[str]:
    return frozenset(_normalize(item) for item in items)


_EGYPTIAN_WORDS = _words(
    "عايز", "عايزة", "عاوز", "ازاي", "إزاي", "ده", "دي", "دلوقتي", "مش", "كده", "كدا", "ايه",
    "إيه", "امبارح", "النهارده", "انهارده", "بتاع", "بتاعي", "اوي", "أوي", "خالص", "برضه",
    "بقى", "بقي", "فين", "ليه", "اتمرنت", "يعني", "عشان", "علشان", "حاجة", "ينفع", "هعمل",
    "معلش", "تمام", "ماشي", "اوك", "لسه", "ازيك", "عامل",
)
_MSA_WORDS = _words(
    "ماذا", "لماذا", "كيف", "أريد", "اريد", "ليس", "سوف", "يمكنني", "يمكن", "هذا", "هذه",
    "الذي", "التي", "لدي", "لقد", "أيضا", "ايضا", "الآن", "الان", "أين", "متى", "لكن",
    "عندما", "حيث", "قمت", "أود", "اود",
)
_FRANCO_WORDS = _words(
    "ana", "enta", "enty", "inta", "eh", "ezay", "ezzay", "keda", "kda", "msh", "mesh",
    "3ayez", "3ayz", "3awz", "3ayza", "leh", "feen", "fen", "delwa2ty", "dlw2ty", "emba7",
    "ennaharda", "nharda", "tamam", "awy", "khales", "ya3ni", "3shan", "3lshan", "7aga",
    "yasta", "etmarant", "et3awart", "bta3", "beta3", "ma3lesh", "kowayes", "kwayes",
)
_ENGLISH_WORDS = _words(
    "i", "the", "is", "are", "what", "how", "my", "you", "do", "did", "should", "can",
    "and", "to", "for", "with", "it", "this", "that", "was", "a", "of", "in", "me", "have",
)
_STREET_PHRASES = tuple(_normalize(item) for item in (
    "يسطا", "يسطى", "اسطى", "اسطا", "يا باشا", "يباشا", "باشا", "يا معلم", "يامعلم", "يا كبير",
    "ياكبير", "يا برنس", "يابرنس", "يا وحش", "ياوحش", "ياعم", "يا عم", "يا زعيم", "يا صاحبي",
    "ياصاحبي", "يا بطل", "يابطل", "يا ريس", "ياريس", "يا هندسة", "يا نجم", "يا رجولة",
    "ya sta", "yasta", "ya basha", "yabasha", "ya m3lm", "ya me3alem", "ya kbeer", "ya kber",
    "ya 3am", "ya3am", "ya brens", "ya wa7sh", "ya rayes", "ya ba6al", "ya batal",
    "bro", "bruh", "dude", "mate", "yo", "fam", "homie", "lol", "lmao",
))
_FORMAL_PHRASES = tuple(_normalize(item) for item in (
    "حضرتك", "سيادتك", "سعادتك", "أرجو", "ارجو", "تفضل", "شكرا جزيلا",
    "7adratak", "7adretak", "hadratak", "hadretak",
    "could you please", "would you please", "would you kindly", "kindly", "sir", "madam",
    "i would like", "i would appreciate", "thank you very much",
))


@dataclass(frozen=True)
class ToneObservation:
    dialect: str | None
    register: str | None


def _has_phrase(text: str, phrases: tuple[str, ...]) -> bool:
    padded = f" {' '.join(_WORD_RE.findall(text))} "
    return any(f" {phrase} " in padded for phrase in phrases)


def _dialect(text: str, words: list[str]) -> str | None:
    arabic = len(_ARABIC_LETTER_RE.findall(text))
    latin = len(_LATIN_LETTER_RE.findall(text))
    if arabic > latin:
        egyptian = sum(word in _EGYPTIAN_WORDS for word in words)
        msa = sum(word in _MSA_WORDS for word in words)
        if egyptian and egyptian > msa:
            return "egyptian"
        if msa >= 2 and not egyptian:
            return "msa"
        return None
    if latin > arabic:
        franco = sum(word in _FRANCO_WORDS or bool(_FRANCO_DIGIT_WORD_RE.match(word)) for word in words)
        english = sum(word in _ENGLISH_WORDS for word in words)
        if franco >= 2 and franco >= english:
            return "franco"
        if english >= 2 and english > franco:
            return "english"
    return None


def detect(message: str) -> ToneObservation:
    """The tone one message shows; None on an axis the message doesn't show."""
    text = _normalize(message)
    words = _WORD_RE.findall(text)
    if len(words) < 2:
        return ToneObservation(None, None)
    register = (
        "street" if _has_phrase(text, _STREET_PHRASES)
        else "formal" if _has_phrase(text, _FORMAL_PHRASES)
        else None
    )
    return ToneObservation(_dialect(text, words), register)


def _advance(saved: str | None, candidate: str | None, count: int, seen: str | None) -> tuple[str | None, str | None, int]:
    """One axis: (saved, candidate, count) after a message that showed ``seen``."""
    if seen is None:
        return saved, candidate, count
    count = count + 1 if seen == candidate else 1
    if seen == saved:
        return saved, None, 0
    if count >= STREAK_TO_SAVE:
        return seen, None, 0
    return saved, seen, count


def observe(ledger: Any, message: str) -> None:
    """Counts this Player message toward their saved tone; never fails the turn."""
    getter = getattr(ledger, "get_player_tone_state", None)
    if not callable(getter):
        return
    try:
        seen = detect(message)
        state = getter()
        dialect, dialect_candidate, dialect_count = _advance(
            state["dialect"], state["dialect_candidate"], state["dialect_count"], seen.dialect
        )
        register, register_candidate, register_count = _advance(
            state["register"], state["register_candidate"], state["register_count"], seen.register
        )
        quiet = state["quiet_count"]
        if seen.register is not None:
            quiet = 0
        elif seen.dialect is not None and register in {"street", "formal"}:
            quiet += 1
            if quiet >= QUIET_TO_RESET:
                register, register_candidate, register_count, quiet = "friendly", None, 0, 0
        ledger.save_player_tone_state({
            "dialect": dialect, "dialect_candidate": dialect_candidate, "dialect_count": dialect_count,
            "register": register, "register_candidate": register_candidate,
            "register_count": register_count, "quiet_count": quiet,
        })
    except Exception:  # noqa: BLE001 - tone is a nicety; the chat turn always goes on
        logger.exception("Player tone could not be updated")


def talk_line(tone: dict[str, Any] | None) -> str:
    """The Player card's Talk line, from fixed labels only."""
    dialect = DIALECT_LABELS.get((tone or {}).get("dialect") or "")
    register = REGISTER_LABELS.get((tone or {}).get("register") or "")
    if not dialect and not register:
        return "Talk: not learned yet; talk the way the Player's latest message does."
    described = ", ".join(item for item in (dialect, register) if item)
    return f"Talk: {described}. Answer the same way, familiar but respectful."


def is_franco(message: str) -> bool:
    return detect(message).dialect == "franco"


__all__ = [
    "DIALECTS", "REGISTERS", "ToneObservation", "detect", "is_franco", "observe", "talk_line",
]
