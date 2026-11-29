"""Player-data numbers in a reply must come from what the model was given (#902).

After the model writes a reply, code pulls out the numbers that read as Player data:
weights with a unit, calories, macro grams, body measurements and dates. Each must
match a number in the turn's sources (the Player card, tool results, the Player's own
messages), or be a simple sum, difference or rounding of them, or be labelled as an
estimate. General coaching numbers ("3 sets of 8-12", "rest 2 minutes") are never
checked. The check runs behind ``MAYOS_REPLY_NUMBER_CHECK``: ``off`` (default),
``log`` (log what it would block, by kind only) or ``enforce``.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from itertools import combinations

_EASTERN = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫", "01234567890123456789.")
_NUMBER = r"(\d+(?:[.,]\d+)?)"
#: Each kind: the number followed by its unit (or the date form).
_KINDS: dict[str, re.Pattern[str]] = {
    "weight": re.compile(_NUMBER + r"\s*(?:kg|kgs|kilos?|lbs?|pounds?|كيلو(?:جرام)?|كجم|كغ)\b", re.IGNORECASE),
    "energy": re.compile(_NUMBER + r"\s*(?:kcal|calories|cals?|سعرة?(?:\s*حرارية)?|سعرات|كالوري|كيلو\s*كالوري)", re.IGNORECASE),
    "grams": re.compile(_NUMBER + r"\s*(?:g|grams?|gm|جرام|جم|غ)\s*(?:of\s+)?(?:protein|carbs?|fat|بروتين|كارب|كربوهيدرات|دهون)", re.IGNORECASE),
    "measure": re.compile(_NUMBER + r"\s*(?:cm|سم|%\s*(?:body\s*fat|دهون))", re.IGNORECASE),
    "date": re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b"),
}
#: Words that label a figure as an estimate; the prompt asks for these on derived numbers.
_ESTIMATE = re.compile(r"≈|~|تقريب|حوالي|approx|about|around|roughly|estimated|تقديري", re.IGNORECASE)
#: Advice wording before a weight: "add 2.5 kg", "زود 2.5 كيلو" is coaching, not Player data.
_ADVICE_BEFORE = re.compile(
    r"(?:add|adding|increase|drop|jump|go up|go down|plus|\+|زود|زوّد|زيد|نزّل|نزل|ضيف)\s*(?:by\s+)?$",
    re.IGNORECASE,
)
MODES = ("off", "log", "enforce")


def mode() -> str:
    value = os.getenv("MAYOS_REPLY_NUMBER_CHECK", "off").strip().lower()
    return value if value in MODES else "off"


def _normalize(text: str) -> str:
    # Thousands separators go first: "1,240 kcal" is 1240, not 1.24 (a comma before three
    # digits); "2,5 kg" stays a decimal.
    text = (text or "").translate(_EASTERN).replace("٬", "")
    return re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)


def _value(raw: str) -> float | str:
    if "-" in raw:
        return raw  # a date
    return float(raw.replace(",", "."))


@dataclass(frozen=True)
class ReplyNumber:
    kind: str
    value: float | str
    start: int
    end: int


def extract(reply: str) -> list[ReplyNumber]:
    """The Player-data numbers in a reply, with their kind and position."""
    text = _normalize(reply)
    found: list[ReplyNumber] = []
    for kind, pattern in _KINDS.items():
        for match in pattern.finditer(text):
            window = text[max(0, match.start() - 24):match.start()]
            if _ESTIMATE.search(window) or _ESTIMATE.search(text[match.end():match.end() + 12]):
                continue
            if kind == "weight" and _ADVICE_BEFORE.search(window.rstrip()):
                continue
            if re.match(r"\s*[-–]\s*\d", text[match.end(1):match.end(1) + 4]) or re.search(r"\d\s*[-–]\s*$", window):
                continue  # a range like 8-12 or 60-80 kg is advice
            found.append(ReplyNumber(kind, _value(match.group(1)), match.start(), match.end()))
    return sorted(found, key=lambda number: number.start)


def source_values(sources: list[str]) -> tuple[set[float], set[str]]:
    """Every number and date the model was given this turn."""
    numbers: set[float] = set()
    dates: set[str] = set()
    for text in sources:
        normalized = _normalize(text)
        dates.update(re.findall(r"20\d{2}-\d{2}-\d{2}", normalized))
        # Date parts (2026, 11, 25) are not figures; dropping them keeps chance sums out.
        normalized = re.sub(r"20\d{2}-\d{2}-\d{2}(?:T[\d:.+Z-]*)?", " ", normalized)
        for raw in re.findall(r"\d+(?:[.,]\d+)?", normalized):
            numbers.add(float(raw.replace(",", ".")))
    return numbers, dates


def _same(value: float, known: float) -> bool:
    """Equal, or the given figure rounded the way replies round (80.27 -> 80.3 or 80)."""
    return abs(value - known) < 0.01 or abs(round(known) - value) < 0.01 or abs(round(known, 1) - value) < 0.01


def _supported(value: float, numbers: set[float]) -> bool:
    if any(_same(value, known) for known in numbers):
        return True
    # A sum or difference of two given numbers: "1,200 kcal left", "you're down 1.5 kg".
    bounded = sorted(numbers)[:400]
    return any(_same(value, abs(a - b)) or _same(value, a + b) for a, b in combinations(bounded, 2))


def unsupported(reply: str, sources: list[str]) -> list[ReplyNumber]:
    numbers, dates = source_values(sources)
    flagged = []
    for number in extract(reply):
        if number.kind == "date":
            if number.value not in dates:
                flagged.append(number)
        elif not _supported(float(number.value), numbers):
            flagged.append(number)
    return flagged


CORRECTION_NOTE = (
    "Your last reply quoted Player figures that are not in the Player card, the tool results "
    "or the Player's messages: {figures}. Rewrite it using only figures you were given; read "
    "the right tool if you need one, and label any estimate with ≈."
)


def correction_note(flagged: list[ReplyNumber], reply: str) -> str:
    text = _normalize(reply)
    figures = ", ".join(sorted({text[number.start:number.end] for number in flagged}))
    return CORRECTION_NOTE.format(figures=figures)


def without_flagged_sentences(reply: str, flagged: list[ReplyNumber], language: str) -> str:
    """The fixed fallback: the reply without sentences that hold an unverified figure."""
    text = _normalize(reply)
    spans = [(number.start, number.end) for number in flagged]
    pieces = re.split(r"(?<=[.!?؟\n])", text)
    kept, position = [], 0
    for piece in pieces:
        start, end = position, position + len(piece)
        position = end
        if not any(start <= s < end for s, _e in spans):
            kept.append(piece)
    body = "".join(kept).strip()
    note = ("مش قادر أتأكد من بعض الأرقام دلوقتي؛ اطلب مني أراجعها في سجلك." if language == "ar"
            else "I couldn't confirm some of those figures; ask me to look them up in your log.")
    return f"{body}\n\n{note}" if body else note
