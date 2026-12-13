"""Code check on Arabic assistant replies (#1019).

Flags broken or split known Egyptian gym terms (e.g. «باي سيبس», «تراي سيبس»),
English anatomy words mid-Arabic (e.g. «الـ brachialis», standalone «الـ biceps»),
and register switches inside one reply (e.g. Egyptian «دراعك» mixed with formal
«الذراع»). English exercise names («Hammer Curl», «Biceps Curl (Machine)») and
established abbreviations («PR», «RIR», «XP») are preserved.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from service.kind_push import BLAME_WORDS

_ARABIC_LETTER_RE = re.compile(r"[\u0621-\u064A]")
_ARABIC_WORD_RE = re.compile(r"[\u0621-\u064A]{2,}")
_LATIN_LETTER_RE = re.compile(r"[A-Za-z]")
_ARABIC_LATIN_PREFIX_RE = re.compile(r"[\u0621-\u064A]+ـ\s*[A-Za-z]")
_ARABIC_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670]")
_ARABIC_BOUNDARY_BEFORE = r"(?<![\u0621-\u064A])"
_ARABIC_BOUNDARY_AFTER = r"(?![\u0621-\u064A])"

_ARABIC_PROCLITIC_PREFIX = r"(?:[وبلف]?لل|[وبلف]?(?:ال(?:ـ\s*)?)?)"

#: Broken or split compound gym terms: (pattern, canonical_joined_stem, suggestion).
#: Proclitics (و، ب، ل، ف، ال، لل، ولل، فلل) are preserved when repairing.
_SPLIT_TERMS: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (
        re.compile(
            rf"{_ARABIC_BOUNDARY_BEFORE}(?P<prefix>{_ARABIC_PROCLITIC_PREFIX})"
            rf"باي[\s\-ـ]+س[يِ]?بس{_ARABIC_BOUNDARY_AFTER}"
        ),
        "بايسبس",
        "بايسبس",
    ),
    (
        re.compile(
            rf"{_ARABIC_BOUNDARY_BEFORE}(?P<prefix>{_ARABIC_PROCLITIC_PREFIX})"
            rf"تراي[\s\-ـ]+س[يِ]?بس{_ARABIC_BOUNDARY_AFTER}"
        ),
        "ترايسبس",
        "ترايسبس",
    ),
    (
        re.compile(
            rf"{_ARABIC_BOUNDARY_BEFORE}(?P<prefix>{_ARABIC_PROCLITIC_PREFIX})"
            rf"كواد[\s\-ـ]+ر[يِ]?س[يِ]?بس{_ARABIC_BOUNDARY_AFTER}"
        ),
        "كوادريسبس",
        "أماميات الرجل",
    ),
    (
        re.compile(
            rf"{_ARABIC_BOUNDARY_BEFORE}(?P<prefix>{_ARABIC_PROCLITIC_PREFIX})"
            rf"هام[\s\-ـ]+ستر[يِ]?نج{_ARABIC_BOUNDARY_AFTER}"
        ),
        "هامسترينج",
        "خلفيات الرجل",
    ),
    (
        re.compile(
            rf"{_ARABIC_BOUNDARY_BEFORE}(?P<prefix>{_ARABIC_PROCLITIC_PREFIX})"
            rf"فور[\s\-ـ]+[اأآ]رم{_ARABIC_BOUNDARY_AFTER}"
        ),
        "فورآرم",
        "الساعد",
    ),
)

#: Anatomical / Latin muscle terms that should never appear inside Arabic prose.
_PURE_ENGLISH_ANATOMY: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bbrachioradialis\b", re.IGNORECASE), "عضلة الساعد العلوية"),
    (re.compile(r"\bcoracobrachialis\b", re.IGNORECASE), "العضلة الأمامية للذراع"),
    (re.compile(r"\bbrachialis\b", re.IGNORECASE), "العضلة اللي تحت البايسبس"),
    (re.compile(r"\bdeltoids?\b", re.IGNORECASE), "الأكتاف"),
    (re.compile(r"\bpectoralis(?:\s+(?:major|minor))?\b", re.IGNORECASE), "الصدر"),
    (re.compile(r"\blatissimus(?:\s+dorsi)?\b", re.IGNORECASE), "اللاتس"),
    (re.compile(r"\btrapezius\b", re.IGNORECASE), "الترابيس"),
    (re.compile(r"\brhomboids?\b", re.IGNORECASE), "عضلات الضهر العلوية"),
    (re.compile(r"\bgastrocnemius\b", re.IGNORECASE), "السمانة"),
    (re.compile(r"\bsoleus\b", re.IGNORECASE), "السمانة"),
    (re.compile(r"\bquadriceps\b", re.IGNORECASE), "أماميات الرجل"),
    (re.compile(r"\bgluteus(?:\s+(?:maximus|medius|minimus))?\b", re.IGNORECASE), "الجلوتس"),
    (re.compile(r"\b(?:rectus|transverse)\s+abdominis\b", re.IGNORECASE), "البطن"),
    (re.compile(r"\brectus\s+femoris\b", re.IGNORECASE), "أماميات الرجل"),
    (re.compile(r"\bbiceps\s+femoris\b", re.IGNORECASE), "خلفيات الرجل"),
    (re.compile(r"\bvastus\s+(?:lateralis|medialis|intermedius)\b", re.IGNORECASE), "أماميات الرجل"),
    (re.compile(r"\berector\s+spinae\b", re.IGNORECASE), "أسفل الضهر"),
    (re.compile(r"\bserratus(?:\s+anterior)?\b", re.IGNORECASE), "عضلات الجنب"),
    (
        re.compile(r"\b(?:infraspinatus|supraspinatus|subscapularis|teres\s+(?:major|minor)|rotator\s+cuff)\b", re.IGNORECASE),
        "عضلات الكتف الداخلية",
    ),
    (re.compile(r"\b(?:semitendinosus|semimembranosus)\b", re.IGNORECASE), "خلفيات الرجل"),
    (re.compile(r"\biliopsoas\b", re.IGNORECASE), "عضلات الحوض الأمامية"),
    (re.compile(r"\b(?:long|short|lateral|medial|clavicular|sternal)\s+head\b", re.IGNORECASE), "رأس العضلة"),
    (re.compile(r"\b(?:anterior|posterior|medial|lateral)\s+delts?\b", re.IGNORECASE), "الأكتاف"),
)

#: Everyday English muscle words flagged only when standalone inside Arabic prose
#: (never when adjacent to another Latin word inside an English exercise name
#: such as «Biceps Curl», «Triceps Pushdown», «Cable Chest Fly» or «Lat Pulldown»).
_STANDALONE_ENGLISH_ANATOMY: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bbiceps?\b", re.IGNORECASE), "بايسبس"),
    (re.compile(r"\btriceps?\b", re.IGNORECASE), "ترايسبس"),
    (re.compile(r"\bquads?\b", re.IGNORECASE), "أماميات الرجل"),
    (re.compile(r"\bhamstrings?\b", re.IGNORECASE), "خلفيات الرجل"),
    (re.compile(r"\bcalves\b", re.IGNORECASE), "السمانة"),
    (re.compile(r"\bglutes?\b", re.IGNORECASE), "الجلوتس"),
    (re.compile(r"\bforearms?\b", re.IGNORECASE), "الساعد"),
    (re.compile(r"\bdelts?\b", re.IGNORECASE), "الأكتاف"),
    (re.compile(r"\b(?:pecs?|pectorals?)\b", re.IGNORECASE), "الصدر"),
    (re.compile(r"\bobliques?\b", re.IGNORECASE), "الجناب"),
    (re.compile(r"\badductors?\b", re.IGNORECASE), "الضامة"),
    (re.compile(r"\babductors?\b", re.IGNORECASE), "العضلة الجانبية للرجل"),
    (re.compile(r"\blats\b", re.IGNORECASE), "اللاتس"),
    (re.compile(r"\btraps\b", re.IGNORECASE), "الترابيس"),
    (re.compile(r"\babs\b", re.IGNORECASE), "بطن"),
    (re.compile(r"\bshoulders?\b", re.IGNORECASE), "أكتاف"),
    (re.compile(r"\bchest\b", re.IGNORECASE), "صدر"),
)

_ADJACENT_LATIN_BEFORE_RE = re.compile(r"[A-Za-z][-\s/]*$")
_ADJACENT_LATIN_AFTER_RE = re.compile(r"^[-\s/]*[A-Za-z]")

#: Formal Arabic anatomy/body terms that clash with an Egyptian Arabic reply.
_FORMAL_ANATOMY_IN_EGYPTIAN: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(rf"{_ARABIC_BOUNDARY_BEFORE}(?:لل|[وبلف]?ال)ذراعين{_ARABIC_BOUNDARY_AFTER}"), "الدراعين"),
    (re.compile(rf"{_ARABIC_BOUNDARY_BEFORE}(?:لل|[وبلف]?ال)ذراع{_ARABIC_BOUNDARY_AFTER}"), "الدراع"),
    (re.compile(rf"{_ARABIC_BOUNDARY_BEFORE}[وبلف]?ذراعك{_ARABIC_BOUNDARY_AFTER}"), "دراعك"),
    (re.compile(rf"{_ARABIC_BOUNDARY_BEFORE}(?:لل|[وبلف]?ال)عضلات\s+الخلفية{_ARABIC_BOUNDARY_AFTER}"), "خلفيات الرجل"),
    (re.compile(rf"{_ARABIC_BOUNDARY_BEFORE}(?:(?:لل|[وبلف]?ال)عضلة\s+)?ذات\s+الرأسين{_ARABIC_BOUNDARY_AFTER}"), "البايسبس"),
    (re.compile(rf"{_ARABIC_BOUNDARY_BEFORE}(?:(?:لل|[وبلف]?ال)عضلة\s+)?ثلاثية\s+الرؤوس{_ARABIC_BOUNDARY_AFTER}"), "الترايسبس"),
    (re.compile(rf"{_ARABIC_BOUNDARY_BEFORE}(?:لل|[وبلف]?ال)عضلة\s+العضدية{_ARABIC_BOUNDARY_AFTER}"), "العضلة اللي تحت البايسبس"),
)

#: Street/colloquial Egyptian markers that clash with a formal register reply.
_STREET_OR_EGYPTIAN_IN_FORMAL: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(rf"{_ARABIC_BOUNDARY_BEFORE}(?:يا\s*وحش|يسط[اى]|يا\s*باشا|يا\s*معلم|يا\s*كبير|يا\s*برنس|يا\s*ريس){_ARABIC_BOUNDARY_AFTER}"), ""),
    (re.compile(rf"{_ARABIC_BOUNDARY_BEFORE}[وبلف]?(?:الدراع|دراعك|دراعي){_ARABIC_BOUNDARY_AFTER}"), "الذراع"),
)

#: Signals that an Arabic reply without an explicit register is written in Egyptian Arabic.
_EGYPTIAN_REPLY_MARKER_RE = re.compile(
    rf"{_ARABIC_BOUNDARY_BEFORE}(?:"
    r"دراعك|دراعي|الدراع|عايز|عايزة|عاوز|مش|مفيش|ده|دي|كده|كدا|اللي|عشان|علشان|"
    r"باين|عاش|شوية|تقيل|شغلك|تقدر|إزاي|ازاي|دلوقتي|حلو|كويس|جامد|يا\s*وحش|يا\s*باشا|يسط[اى]"
    rf"){_ARABIC_BOUNDARY_AFTER}"
)


@dataclass(frozen=True)
class ArabicWordingIssue:
    """One Arabic wording defect detected in an assistant reply."""

    kind: str
    matched: str
    suggestion: str
    start: int
    end: int


def is_arabic_reply(reply: str) -> bool:
    """True when the reply is written in Arabic (not pure English or Franco)."""
    text = reply or ""
    arabic_words = _ARABIC_WORD_RE.findall(text)
    if len(arabic_words) >= 3:
        return True
    arabic_letters = len(_ARABIC_LETTER_RE.findall(text))
    latin_letters = len(_LATIN_LETTER_RE.findall(text))
    if arabic_letters >= 2 and arabic_letters > latin_letters:
        return True
    return len(arabic_words) >= 2 and bool(_ARABIC_LATIN_PREFIX_RE.search(text))


def _overlaps(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(not (end <= other_start or start >= other_end) for other_start, other_end in spans)


def _is_inside_latin_phrase(text: str, start: int, end: int) -> bool:
    return bool(
        _ADJACENT_LATIN_BEFORE_RE.search(text[:start])
        or _ADJACENT_LATIN_AFTER_RE.search(text[end:])
    )


def check_arabic_reply(reply: str, *, register: str | None = None) -> list[ArabicWordingIssue]:
    """Flag split known gym terms, English anatomy words, and register switches in Arabic replies."""
    if not is_arabic_reply(reply):
        return []

    issues: list[ArabicWordingIssue] = []
    claimed_spans: list[tuple[int, int]] = []

    def record(kind: str, match: re.Match[str], suggestion: str) -> None:
        start, end = match.span()
        if _overlaps(start, end, claimed_spans):
            return
        claimed_spans.append((start, end))
        issues.append(ArabicWordingIssue(kind, match.group(0), suggestion, start, end))

    for pattern, _joined, suggestion in _SPLIT_TERMS:
        for match in pattern.finditer(reply):
            record("split_term", match, suggestion)

    for pattern, suggestion in _PURE_ENGLISH_ANATOMY:
        for match in pattern.finditer(reply):
            record("english_anatomy", match, suggestion)

    for pattern, suggestion in _STANDALONE_ENGLISH_ANATOMY:
        for match in pattern.finditer(reply):
            if _is_inside_latin_phrase(reply, match.start(), match.end()):
                continue
            record("english_anatomy", match, suggestion)

    if register == "formal":
        for pattern, suggestion in _STREET_OR_EGYPTIAN_IN_FORMAL:
            for match in pattern.finditer(reply):
                record("mixed_register", match, suggestion)
    elif register in {"street", "friendly"} or _EGYPTIAN_REPLY_MARKER_RE.search(reply):
        for pattern, suggestion in _FORMAL_ANATOMY_IN_EGYPTIAN:
            for match in pattern.finditer(reply):
                record("mixed_register", match, suggestion)

    return sorted(issues, key=lambda item: item.start)


def repair_split_terms(reply: str) -> str:
    """Rejoin unambiguously split Arabic gym terms while preserving proclitics."""
    if not is_arabic_reply(reply):
        return reply
    repaired = reply
    for pattern, joined_stem, _suggestion in _SPLIT_TERMS:
        def _replace(match: re.Match[str], stem: str = joined_stem) -> str:
            prefix = (match.group("prefix") or "").replace("ـ", "").strip()
            return f"{prefix}{stem}"

        repaired = pattern.sub(_replace, repaired)
    return repaired


def blame_words_in(reply: str) -> list[str]:
    """Return any kind-push blame words (#983) found in an English or Arabic reply."""
    text = _ARABIC_DIACRITICS_RE.sub("", reply or "")
    found: list[str] = []
    for word in BLAME_WORDS:
        if _ARABIC_LETTER_RE.search(word):
            pattern = rf"{_ARABIC_BOUNDARY_BEFORE}{re.escape(word)}{_ARABIC_BOUNDARY_AFTER}"
        else:
            pattern = rf"\b{re.escape(word)}\b"
        if re.search(pattern, text, re.IGNORECASE):
            found.append(word)
    return found


__all__ = [
    "ArabicWordingIssue",
    "blame_words_in",
    "check_arabic_reply",
    "is_arabic_reply",
    "repair_split_terms",
]
