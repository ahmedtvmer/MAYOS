"""Player injury record operations shared by Profile, chat, and Coach reads."""

from __future__ import annotations

from dataclasses import dataclass
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from core.arabic import normalize_arabic_text
from core.injuries import (
    INJURY_BODY_AREAS,
    INJURY_STATUSES,
    body_area_in_text,
    is_none_answer,
    injury_body_parts,
    normalize_body_area,
    render_injury_record,
)
from database.shared import _normalize_exercise_name
from service import profile_change_alerts
from service.text_normalization import normalize_digits
from utils.logger import MayosLogger

if TYPE_CHECKING:
    from agent.exercise_match import LibraryExerciseMatch

logger = MayosLogger().get_logger(__name__)

MAX_INJURY_DESCRIPTION_LENGTH = 2000
LEGACY_INJURY_SOURCE_EVENT_KEY = "migration:v28:legacy-profile"
CLEARANCE_VERDICTS = ("cleared", "not_cleared", "cleared_with_limits")
MAX_CLEARANCE_NOTE_LENGTH = 1000
MAX_EXERCISE_FOLLOWUP_QUESTIONS = 2

_INTERNAL_INJURY_FIELDS = (
    "physician_followup_asked_at",
    "physician_followup_pending",
    "resolution_pending",
    "pending_exercise_id",
    "pending_exercise_name",
    "exercise_followup_asked_count",
)

_SHORT_AREA_REPLY_RE = re.compile(
    r"^(?:left|right|upper|lower|middle|front|side|area|joint|here|there|same|"
    r"not\s+sure|i\s+don['’]?t\s+know)(?:\s+(?:side|area|joint|spot|place))?[.!]*$",
    re.IGNORECASE,
)


class InjuryValidationError(ValueError):
    """An injury record contains an unsupported area, description, or status."""


@dataclass(frozen=True)
class LegacyInjuryImport:
    player_account_id: str | None
    injury_text: Any
    client_context: Any = None


def list_injuries(ledger: Any) -> list[dict[str, Any]]:
    records = []
    for record in ledger.list_injury_records():
        rendered = render_public_injury_record(record)
        rendered["clearances"] = ledger.list_exercise_clearances(str(record["id"]))
        records.append(rendered)
    return records


def render_public_injury_record(record: dict[str, Any]) -> dict[str, Any]:
    """Renders an injury without the state used only by chat routing."""
    rendered = render_injury_record(record)
    for internal_field in _INTERNAL_INJURY_FIELDS:
        rendered.pop(internal_field, None)
    return rendered


def list_exercise_clearances(ledger: Any, injury_id: str) -> list[dict[str, Any]]:
    return ledger.list_exercise_clearances(injury_id)


def _validated_clearance(verdict: Any, note: Any) -> tuple[str, str | None]:
    normalized = str(verdict or "").strip()
    if normalized not in CLEARANCE_VERDICTS:
        raise InjuryValidationError(f"Verdict must be one of: {', '.join(CLEARANCE_VERDICTS)}.")
    cleaned_note = str(note).strip() if note is not None else None
    if cleaned_note == "":
        cleaned_note = None
    if cleaned_note and len(cleaned_note) > MAX_CLEARANCE_NOTE_LENGTH:
        raise InjuryValidationError("Clearance note is too long.")
    return normalized, cleaned_note


def _validated_original_wording(value: Any) -> str:
    wording = str(value or "").strip()
    if not wording or len(wording) > MAX_INJURY_DESCRIPTION_LENGTH:
        raise InjuryValidationError("Original wording must be between 1 and 2000 characters.")
    return wording


def create_exercise_clearance(
    db: Any,
    ledger: Any,
    injury_id: str,
    *,
    player_account_id: str | None,
    exercise_name: str,
    original_wording: str,
    verdict: str,
    note: str | None = None,
    exercise_id: str | None = None,
    source_event_key: str | None = None,
    client: Any = None,
) -> dict[str, Any] | None:
    if ledger.get_injury_record(injury_id) is None:
        return None
    clean_name = str(exercise_name or "").strip()
    if not clean_name or len(clean_name) > 200:
        raise InjuryValidationError("Exercise name must be between 1 and 200 characters.")
    wording = _validated_original_wording(original_wording)
    clean_verdict, clean_note = _validated_clearance(verdict, note)
    clearance, created = ledger.create_exercise_clearance(
        injury_id=injury_id,
        exercise_id=exercise_id,
        exercise_name=clean_name,
        original_wording=wording,
        verdict=clean_verdict,
        note=clean_note,
        source_event_key=source_event_key,
    )
    if created and clearance:
        profile_change_alerts.record_clearance_change(
            db, player_account_id, clearance, change="created", client=client
        )
    return clearance


def update_exercise_clearance(
    db: Any,
    ledger: Any,
    clearance_id: str,
    *,
    player_account_id: str | None,
    exercise_name: str,
    original_wording: str,
    verdict: str,
    note: str | None = None,
    client: Any = None,
) -> dict[str, Any] | None:
    before = ledger.get_exercise_clearance(clearance_id)
    if before is None:
        return None
    clean_verdict, clean_note = _validated_clearance(verdict, note)
    wording = _validated_original_wording(original_wording)
    name = str(exercise_name or "").strip()
    if not name or len(name) > 200:
        raise InjuryValidationError("Exercise name must be between 1 and 200 characters.")
    if wording != before["original_wording"]:
        raise InjuryValidationError("Original player wording cannot be changed.")
    if before.get("exercise_id") is not None and name != before["exercise_name"]:
        raise InjuryValidationError("A catalog exercise name cannot be changed.")
    after = ledger.update_exercise_clearance(
        clearance_id,
        exercise_name=name,
        original_wording=wording,
        verdict=clean_verdict,
        note=clean_note,
    )
    if after is not None and any(before.get(key) != after.get(key) for key in (
        "exercise_name", "original_wording", "verdict", "note"
    )):
        profile_change_alerts.record_clearance_change(
            db, player_account_id, after, change="updated", client=client
        )
    return after


def delete_exercise_clearance(
    db: Any,
    ledger: Any,
    clearance_id: str,
    *,
    player_account_id: str | None,
    client: Any = None,
) -> bool:
    before = ledger.get_exercise_clearance(clearance_id)
    deleted = ledger.delete_exercise_clearance(clearance_id)
    if deleted and before:
        profile_change_alerts.record_clearance_change(
            db, player_account_id, before, change="deleted", client=client
        )
    return deleted


# A negated permission ("hasn't cleared me", "غير مسموح") must never read as one.
_NEGATED_PERMISSION = (
    r"(?:\bnot|\bnever|\bno\s+longer|n['’]t)\s+(?:\w+\s+){0,2}?(?:cleared|allowed|approved)\b"
    r"|(?:مش|غير|مو)\s+مسموح|مسموحش|ممنوع"
)
# "Not ok" is everyday wording: it denies a permission but is no restriction by itself.
_NEGATED_OK = r"(?:\bnot|\bnever|n['’]t)\s+(?:\w+\s+)?(?:okay|ok|safe)\b|(?:مش|غير|مو)\s+آمن"
_CLEARANCE_NEGATIVE_RE = re.compile(
    r"\b(?:no|avoid|shouldn['’]?t|can['’]?t\s+do|cannot\s+do|forbidden)\b"
    r"|بلاش|منع(?:ني|نى)?\s+(?:من|عن)|(?:ما\s*|م)(?:تلعبش|العبش|ألعبش|لعبش)|"
    + _NEGATED_PERMISSION + "|" + _NEGATED_OK,
    re.IGNORECASE,
)
_CLEARANCE_LIMITS_RE = re.compile(
    r"\b(?:with\s+limits?|limited|modify|modified|only\s+if|partial\s+range|light\s+weight)\b|بحدود|بأوزان\s+خفيفة",
    re.IGNORECASE,
)
_CLEARANCE_POSITIVE_RE = re.compile(
    r"\b(?:cleared|approved|okay\s+to|ok\s+to|allowed\s+to|can\s+do|safe\s+to)\b|مسموح",
    re.IGNORECASE,
)
_LEADING_YES_NO_RE = re.compile(
    r"^(?:"
    r"(?:أيوة|أيوه|ايوة|ايوه|آه|اه|اها|نعم|تمام|ماشي|طيب|لأ|لا|لاء|والله|بص|"
    r"بردو|برضو|برضه|برده|برضة|كمان|وكمان|وبردو|وبرضه|وبرضو)(?:[\s,،:]+)"
    r"|(?:yes|yeah|yep|yup|ok|okay|sure|well|actually|also|and\s+also|plus)(?:[\s,:]+)"
    r"|(?:no|nope|nah)(?:[\s,:]+(?=(?:(?:my|the)\s+)?(?:physician|doctor|doc|physio(?:therapist)?|clinician|he|she|they)\b|[\u0600-\u06ff]))"
    r")",
    re.IGNORECASE,
)
_TRAILING_FILLER_RE = re.compile(
    r"(?:[\s,،]+)(?:"
    r"(?:(?:هو|هي)\s+)?(?:بردو|برضو|برضه|برده|برضة|كمان|أيضاً|أيضا|ايضا|كذلك|كده|خالص|نهائي|نهائيا|أبدا|ابدا)"
    r"|\b(?:as\s+well|too|also|either|anymore|at\s+all)\b"
    r")[\s.,!?؟،]*$",
    re.IGNORECASE,
)
_ARABIC_DOCTOR_NOUN = r"(?:ال)?(?:دكتور(?:ة|ه|ي|ى)?|طبيب(?:ة|ه|ي|ى)?)"
_ARABIC_DOCTOR_VERB = (
    r"(?:(?:قال|فال)(?:لي|لى|تلي|تلى|ت|ي|ى|\s*لي(?:ا)?)?"
    r"|قل(?:ي|ى)"
    r"|سمح(?:ت)?(?:لي|لى|\s*لي(?:ا)?)?"
    r"|منع(?:ت)?(?:ني|نى)?(?:\s+(?:من|عن))?"
    r"|(?:أكد|اكد)(?:لي|لى|\s*لي(?:ا)?)?"
    r"|نصح(?:ني|نى)|وصا(?:ني|نى))"
)
_ARABIC_PHYSICIAN_PREFIX_RE = re.compile(
    rf"^(?:(?:هو|هي|هيا)\s+)?{_ARABIC_DOCTOR_NOUN}\s+{_ARABIC_DOCTOR_VERB}\s+(?:(?:إن|ان|أن)\s+)?"
)
_ARABIC_PRONOUN_SAID_PREFIX_RE = re.compile(
    r"^(?:(?:هو|هي|هيا)\s+)?"
    r"(?:(?:قال|فال)(?:لي|لى|تلي|تلى|ت|ي|ى|\s*لي(?:ا)?)?|قل(?:ي|ى)|"
    r"سمح(?:ت)?(?:لي|لى|\s*لي(?:ا)?)?|منع(?:ت)?(?:ني|نى)?(?:\s+(?:من|عن))?)"
    r"\s+(?:(?:إن|ان|أن)\s+)?"
)
_ENGLISH_PRONOUN_SAID_PREFIX_RE = re.compile(
    r"^(?:he|she|they)\s+(?:also\s+)?(?:said|told\s+me|advised\s+me|cleared(?:\s+me)?\s+to|"
    r"cleared|approved|forbade\s+me(?:\s+from)?|banned\s+me(?:\s+from)?)\s+",
    re.IGNORECASE,
)
_PHYSICIAN_PREFIX_RE = re.compile(
    r"^(?:(?:my|the)\s+)?(?:physician|doctor|doc|physio(?:therapist)?|clinician)\s+"
    r"(?:also\s+)?(?:said|told\s+me|advised\s+me|cleared(?:\s+me)?\s+to|cleared|approved)\s+",
    re.IGNORECASE,
)

# #865: a question is never physician advice. The lookahead keeps clipped
# statements ("should avoid squats", "am not allowed to bench") as statements.
_QUESTION_LEAD_RE = re.compile(
    r"^(?:(?:so|and|but|ok|okay|hey|hi|well|also)[\s,]+)?(?:"
    r"(?:is|are|am|was|were|does|did|has|should|could|would|will|may)\b"
    r"(?!\s+(?:not|avoid|never|be|been|told|advised|cleared)\b)"
    r"|(?:can|do|have)\s+(?:i|we|you|they)\b"
    r"|(?:what|which|when|why|how|who|where)\b)"
    r"|^(?:هل|ينفع|ممكن|إزاي|ازاي|ليه|لماذا|متى|امتى|إمتى|كيف|أقدر|اقدر)(?=\s)"
    r"|^هو\s+(?:ال)?(?:دكتور|طبيب)(?=\s)",
    re.IGNORECASE,
)
_REPORTED_ADVICE_RE = re.compile(
    r"^(?:(?:yes|yeah|yep|no|ok|okay|ايوة|أيوه|ايوه|أيوة|اه|آه|لا|لأ)[\s,،]+)*"
    r"(?:(?:(?:my|the)\s+)?(?:physician|doctor|doc|physio(?:therapist)?|clinician)\s+(?:said|told|advised|cleared|approved)\b"
    rf"|{_ARABIC_DOCTOR_NOUN}\s+{_ARABIC_DOCTOR_VERB}(?=\s))",
    re.IGNORECASE,
)
_PHYSICIAN_RE = re.compile(
    r"\b(?:physician|doctor|doc|physio(?:therapist)?|clinician)\b|دكتور|طبيب",
    re.IGNORECASE,
)
_EXPLICIT_RESTRICTION_RE = re.compile(r"\bforbidden\b|" + _NEGATED_PERMISSION, re.IGNORECASE)
# Wording a Player also uses in ordinary messages; it counts only for a real exercise.
_EXERCISE_BOUND_RE = re.compile(
    r"\bcleared\b|\bavoid\b|\bshouldn['’]?t\b|^no\s+\w", re.IGNORECASE
)
_UNSURE_RE = re.compile(
    r"\bnot\s+sure\b|\b(?:don['’]?t|do\s+not)\s+know\b|\b(?:maybe|if)\b.{0,20}\b(?:cleared|allowed)\b|مش\s+عارف|مش\s+متأكد",
    re.IGNORECASE,
)
_SHORT_ANSWER_RE = re.compile(
    r"(?:(?:yes|yeah|no|ايوة|أيوه|ايوه|أيوة|اه|آه|لا|لأ)[\s,،]+)*"
    r"(?:(?:(?:he|she|they|(?:(?:my|the)\s+)?(?:physician|doctor|doc|physio(?:therapist)?|clinician))\s+(?:said|told\s+me)\s+)?"
    r"(?:it(?:['’]?s|\s+is|\s+was)?\s+|i(?:['’]?m|\s+am)\s+)?"
    r"(?:(?:not\s+)?(?:cleared|allowed|approved)(?:\s+with\s+limits?)?|avoid(?:\s+it)?|forbidden|with\s+limits?|limited|"
    r"(?:only\s+)?(?:light\s+weight|partial\s+range)(?:\s+only)?|modif(?:y\s+it|ied))"
    rf"|(?:(?:(?:هو|هي)\s+)?(?:{_ARABIC_DOCTOR_NOUN}\s+)?{_ARABIC_DOCTOR_VERB}\s+)?"
    r"(?:(?:مش\s+|غير\s+)?مسموح(?:\s+بحدود)?|ممنوع|بلاش|(?:ما\s*|م)(?:تلعبش|العبش|ألعبش|لعبش)|بحدود|بأوزان\s+خفيفة))",
    re.IGNORECASE,
)
_ARABIC_VERDICT_WORDS_RE = re.compile(
    rf"{_ARABIC_DOCTOR_NOUN}\s+{_ARABIC_DOCTOR_VERB}\s+(?:(?:إن|ان|أن)\s+)?"
    r"|(?:(?:مش|غير|مو)\s+)?(?:مسموح|آمن)(?:ش)?(?:\s+(?:لي|ليا|بيه|بيها))?|ممنوع(?:ة)?(?:\s+(?:عليا|علي|عليّ))?"
    r"|بلاش(?:\s+(?:تلعب|العب|ألعب|لعب))?|(?:ما\s*|م)(?:تلعبش|العبش|ألعبش|لعبش)|بحدود|بأوزان\s+خفيفة"
)
_CLEARANCE_DEMONSTRATIVE_AR = frozenset({
    "ده", "دي", "دا", "دول", "دولت", "هذا", "هذه", "ذلك", "هؤلاء",
    "التمرين ده", "التمرين دي", "التمرين دا", "اللي فات", "التمرين اللي فات",
})
_CLEARANCE_DEMONSTRATIVE_EN = frozenset({
    "this", "this one", "that", "that one", "it", "them", "those", "these",
    "this exercise", "that exercise",
})
_EQUIPMENT_WORDS = frozenset(
    "barbell dumbbell cable machine smith band kettlebell plate loaded ez bar".split()
)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?؟])\s+|\n+")
_TRAILING_QUESTION_RE = re.compile(
    r"\s+(?:"
    r"\b(?:what|which|how|can\s+i|should\s+i)\b"
    r"|(?:ايه|إيه|ازاي|إزاي|أعمل|اعمل|ألعب|العب|ينفع|ممكن|أقدر|اقدر|بدل|بداله)(?=\s|$|[؟?!.])"
    r").*$",
    re.IGNORECASE,
)
_TRAILING_REASON_RE = re.compile(
    r"\s+(?:\b(?:because(?:\s+of)?|due\s+to|for\s+my)\b|(?:عشان|علشان|بسبب|لأن|لان)(?=\s|$)).*$",
    re.IGNORECASE,
)


def _sentences(message: str) -> list[str]:
    return [part.strip() for part in _SENTENCE_SPLIT_RE.split(message.strip()) if part.strip()]


def _is_question(text: str) -> bool:
    return bool(_QUESTION_LEAD_RE.match(text)) or text.endswith(("?", "؟"))


def _statement_before_trailing_question(clause: str) -> str | None:
    """When reported advice is followed by a question in the same clause without
    a comma ("my doctor said avoid squats what should I do instead?"), keep
    only the advice before the question."""
    if not _REPORTED_ADVICE_RE.match(clause):
        return None
    match = _TRAILING_QUESTION_RE.search(clause)
    if match is None:
        return None
    prefix = clause[: match.start()].strip(" ,،;:-")
    if not prefix or _is_question(prefix) or not _clearance_exercise(prefix):
        return None
    return prefix


def _reported_wording(message: str) -> str:
    """The message without its questions (#865).

    A question never reports advice, but a restriction stated next to one
    ("squat is not cleared, what instead?") must not be lost.
    """
    kept = []
    for sentence in _sentences(message):
        if not _is_question(sentence):
            kept.append(_statement_before_trailing_question(sentence) or sentence)
            continue
        for clause in (part.strip() for part in re.split(r"[,،;]", sentence)):
            if not _is_question(clause):
                if _REPORTED_ADVICE_RE.match(clause) or _CLEARANCE_NEGATIVE_RE.search(clause):
                    kept.append(_statement_before_trailing_question(clause) or clause)
            else:
                prefix = _statement_before_trailing_question(clause)
                if prefix:
                    kept.append(prefix)
    return " ".join(kept)


def _asked_sentences_removed(message: str) -> str:
    """Drops only sentences that open as a question: "I saw a doctor, can I
    train?" still reports the visit."""
    return " ".join(
        sentence for sentence in _sentences(message) if not _QUESTION_LEAD_RE.match(sentence)
    )


def _strip_leading_yes_no(text: str) -> str:
    stripped = text.strip()
    while True:
        updated = _LEADING_YES_NO_RE.sub("", stripped, count=1).strip()
        if updated == stripped:
            return stripped
        stripped = updated


def _has_pronoun_said_prefix(text: str) -> bool:
    stripped = _strip_leading_yes_no(text)
    return bool(
        _ARABIC_PRONOUN_SAID_PREFIX_RE.match(stripped)
        or _ENGLISH_PRONOUN_SAID_PREFIX_RE.match(stripped)
    )


def is_clearance_demonstrative(exercise_name: str) -> bool:
    """True when the extracted exercise phrase is a demonstrative like ده / this one."""
    cleaned = str(exercise_name or "").strip(" .!?؟،,")
    if not cleaned:
        return False
    if re.search(r"[\u0600-\u06ff]", cleaned):
        from core.arabic import normalize_arabic_text

        norm = " ".join(normalize_arabic_text(cleaned).split())
        return norm in _CLEARANCE_DEMONSTRATIVE_AR
    return " ".join(cleaned.casefold().split()) in _CLEARANCE_DEMONSTRATIVE_EN


def parse_clearance_statement(
    message: str,
    pending_exercise_name: str | None = None,
    *,
    doctor_context: bool = False,
) -> dict[str, str] | None:
    """Extracts only explicit player wording; the model never supplies this verdict."""
    text = _reported_wording(message)
    if not text:
        return None
    if _UNSURE_RE.search(text):
        return None
    verdict, note = _clearance_verdict(text)
    if verdict is None:
        return None
    if pending_exercise_name and _SHORT_ANSWER_RE.fullmatch(text.strip(" .,!؟?")):
        return {"exercise_name": pending_exercise_name, "verdict": verdict, "note": note or ""}
    has_doctor_signal = bool(
        _PHYSICIAN_RE.search(text)
        or (doctor_context and _has_pronoun_said_prefix(text))
    )
    if not (
        has_doctor_signal or _EXPLICIT_RESTRICTION_RE.search(text) or _EXERCISE_BOUND_RE.search(text)
    ):
        return None
    exercise = _clearance_exercise(text)
    if not exercise or re.match(
        r"^(?:i|me|my|we|you|he|she|they|no|physician|doctor|doc|physio|clinician|injury|pain)\b"
        rf"|^{_ARABIC_DOCTOR_NOUN}(?:\s|$)",
        exercise,
        re.I,
    ):
        return None
    return {"exercise_name": exercise, "verdict": verdict, "note": note or ""}


def _clearance_verdict(text: str) -> tuple[str | None, str | None]:
    if _EXPLICIT_RESTRICTION_RE.search(text):
        return "not_cleared", None
    if _CLEARANCE_LIMITS_RE.search(text):
        note_match = re.search(r"\b(?:with\s+limits?|limited|modify|only\s+if)\b\s*(.*)$", text, re.I)
        return "cleared_with_limits", note_match.group(1).strip(" .,!?") if note_match else None
    if _CLEARANCE_NEGATIVE_RE.search(text):
        return "not_cleared", None
    if _CLEARANCE_POSITIVE_RE.search(text):
        return "cleared", None
    return None, None


def _strip_trailing_fillers(text: str) -> str:
    stripped = text.strip(" .,!?؟،")
    while True:
        updated = _TRAILING_FILLER_RE.sub("", stripped).strip(" .,!?؟،")
        if updated == stripped:
            return stripped
        stripped = updated


def _clearance_exercise(text: str) -> str:
    """The exercise words left once the advice wording is removed."""
    exercise = _strip_leading_yes_no(text)
    exercise = _PHYSICIAN_PREFIX_RE.sub("", exercise)
    exercise = _ARABIC_PHYSICIAN_PREFIX_RE.sub("", exercise)
    exercise = _ENGLISH_PRONOUN_SAID_PREFIX_RE.sub("", exercise)
    exercise = _ARABIC_PRONOUN_SAID_PREFIX_RE.sub("", exercise)
    exercise = _strip_leading_yes_no(exercise)
    exercise = re.sub(
        r"^(?:(?:my|the)\s+)?(?:physician|doctor|doc|physio(?:therapist)?|clinician)\s+"
        r"(?:(?:has|have|had|did)(?:n['’]?t|\s+not|\s+never)|never)\s+"
        r"(?:\w+\s+)?(?:cleared|clear|allowed|allow|approved|approve)(?:\s+me)?\s+(?:to\s+|for\s+)?",
        "", exercise, flags=re.I,
    )
    exercise = re.sub(
        r"^(?:i['’]?m|i\s+am|am|i['’]?ve\s+been|i\s+have\s+been|i)\s+"
        r"(?=(?:not\s+|no\s+longer\s+|never\s+)?(?:allowed|cleared)\b|should(?:n['’]?t|\s+not|\s+avoid)\b)",
        "", exercise, flags=re.I,
    )
    exercise = re.sub(r"^(?:the\s+)?(?:exercise\s+)?", "", exercise, flags=re.I)
    exercise = re.sub(
        r"^(?:no\s+longer\s+(?:allowed|cleared)|no|(?:not|never)\s+(?:cleared|allowed)|should\s+(?:avoid|not)|avoid|"
        r"shouldn['’]?t|can['’]?t\s+do|cannot\s+do|cleared|approved|okay|ok|allowed|can\s+do|safe)(?:\s+(?:to|for))?\s+",
        "", exercise, flags=re.I,
    )
    exercise = re.sub(
        r"\s+(?:is|are|was|were)?(?:n['’]?t)?\s*(?:not\s+cleared|not\s+allowed|not\s+safe|cleared|allowed|approved|okay|safe|"
        r"forbidden|with\s+limits?|limited).*$",
        "", exercise, flags=re.I,
    )
    exercise = re.sub(r"\s+", " ", _ARABIC_VERDICT_WORDS_RE.sub("", exercise.strip())).strip(" .,!?؟،")
    exercise = _TRAILING_REASON_RE.sub("", exercise).strip(" .,!?؟،")
    exercise = _strip_leading_yes_no(exercise)
    exercise = re.sub(r"^(?:me\s+to|to|for)\s+(?:do\s+)?|^(?:do|doing)\s+", "", exercise, flags=re.I).strip(" .,!?؟،")
    return _strip_trailing_fillers(exercise)


def is_ordinary_wording(
    message: str,
    clearance: dict[str, str],
    pending_exercise_name: str | None,
    *,
    doctor_context: bool = False,
) -> bool:
    """Advice wording with no physician behind it."""
    text = _reported_wording(message)
    if pending_exercise_name and clearance.get("exercise_name") == pending_exercise_name:
        return False
    if _PHYSICIAN_RE.search(text):
        return False
    if doctor_context and _has_pronoun_said_prefix(text):
        return False
    return True


def names_library_exercise(store: Any, exercise_name: str) -> bool:
    """Every word belongs to one library exercise, and not only to its equipment."""

    def stem(word: str) -> str:
        if len(word) > 5 and word.endswith("ing"):
            word = word[:-3]
            if word[-1] == word[-2] and word[-1] != "s":
                word = word[:-1]
        return word[:-1] if len(word) > 3 and word.endswith("s") else word

    def words(value: str) -> set[str]:
        return {stem(word) for word in re.findall(r"[^\W\d_]+", str(value or "").casefold())}

    translated = _translate_if_arabic(exercise_name)
    lookup = re.sub(r"^(?:do|doing|perform|performing)\s+", "", translated, flags=re.I)
    wanted = words(lookup)
    if not wanted - _EQUIPMENT_WORDS:
        return False
    return any(
        wanted <= words(match.get("name", "")) | words(match.get("display_name", ""))
        for query in dict.fromkeys((lookup, " ".join(sorted(wanted, key=lookup.casefold().find))))
        for match in store.find_exercises_by_name(query, limit=20)
    )


def extract_exercises_from_assistant_message(
    text: str, ledger: Any, store: Any
) -> list[dict[str, Any]]:
    """Return distinct real exercises named in the previous assistant reply, in order."""
    cleaned = re.sub(r"[\u2066\u2069\u200e\u200f]", "", str(text or ""))
    if not cleaned.strip():
        return []
    cleaned_lower = cleaned.casefold()
    pool: dict[str, dict[str, Any]] = {}
    program_ids: set[str] = set()
    get_program = getattr(ledger, "get_active_program_view", None) if ledger is not None else None
    program = get_program() if callable(get_program) else None
    if program is not None:
        for day in getattr(program, "days", ()) or ():
            for ex in getattr(day, "exercises", ()) or ():
                ex_id = str(getattr(ex, "exercise_id", "") or "").strip()
                ex_name = str(getattr(ex, "exercise_name", "") or "").strip()
                if ex_id and ex_name:
                    program_ids.add(ex_id)
                    pool.setdefault(ex_id, {"id": ex_id, "name": ex_name, "in_program": True})
    catalog_locked = getattr(store, "catalog_locked", None) if store is not None else None
    if callable(catalog_locked):
        from database.exercise_library.schema import (
            effective_exercise_name_sql,
            exercise_library_visible_sql,
        )

        name_expr, display_join = effective_exercise_name_sql()
        visible_sql = exercise_library_visible_sql("e.id")
        with catalog_locked() as conn:
            rows = conn.execute(
                f"SELECT e.id, {name_expr} AS display_name "
                f"FROM exercises e {display_join} "
                f"WHERE ({visible_sql}) AND INSTR(?, LOWER({name_expr})) > 0",
                (cleaned_lower,),
            ).fetchall()
        for row in rows:
            ex_id = str(row[0]).strip()
            ex_name = str(row[1] or "").strip()
            if ex_id and ex_name:
                pool.setdefault(
                    ex_id,
                    {"id": ex_id, "name": ex_name, "in_program": ex_id in program_ids},
                )

    ordered_pool = sorted(
        pool.values(),
        key=lambda item: (-len(item["name"]), 0 if item["in_program"] else 1),
    )
    claimed_spans: list[tuple[int, int]] = []
    found: list[tuple[int, dict[str, Any]]] = []
    for item in ordered_pool:
        pattern = re.compile(
            rf"(?<![A-Za-z0-9]){re.escape(item['name'])}(?![A-Za-z0-9])",
            re.IGNORECASE,
        )
        for match in pattern.finditer(cleaned):
            start, end = match.span()
            if any(not (end <= s or start >= e) for s, e in claimed_spans):
                continue
            claimed_spans.append((start, end))
            found.append((start, item))
            break

    found.sort(key=lambda pair: pair[0])
    return [item for _, item in found]


def select_injury_for_clearance(
    ledger: Any,
    store: Any,
    *,
    query_area: str | None = None,
    exercise_ids: list[str] | tuple[str, ...] = (),
    current: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Pick the active injury that fits the clearance:
    1. Explicit body area named by the Player, if an active injury has that area.
    2. If ``current`` already fits the exercises' body parts, keep ``current``.
    3. Else if any active injury fits the exercises' body parts, use the newest
       fitting one (preferring ``current`` when several fit).
    4. Else keep ``current`` when provided; only fall back to the newest active
       injury when no ``current`` injury was supplied.
    """
    active = [
        inj for inj in ledger.list_injury_records() if inj.get("status") != "resolved"
    ]
    if not active:
        return current
    current_id = str(current["id"]) if current and current.get("id") is not None else None
    if query_area is not None:
        area_match = next(
            (inj for inj in active if normalize_body_area(inj.get("body_area")) == query_area),
            None,
        )
        if area_match is not None:
            return area_match
    if exercise_ids and store is not None:
        ex_parts: set[str] = set()
        for ex_id in exercise_ids:
            if not ex_id:
                continue
            entry = store.get_exercise_library_entry(str(ex_id))
            if entry and entry.get("body_part"):
                ex_parts.add(str(entry["body_part"]).casefold())
        if ex_parts:
            part_matches = [
                inj
                for inj in active
                if {p.casefold() for p in injury_body_parts(inj.get("body_area"))} & ex_parts
            ]
            if part_matches:
                if current_id is not None:
                    kept = next(
                        (inj for inj in part_matches if str(inj["id"]) == current_id),
                        None,
                    )
                    if kept is not None:
                        return kept
                return part_matches[0]
    if current is not None:
        return current
    return active[0]


#: How close a meaning match had to be under the rule before #1090.
_OLD_RULE_MAX_DISTANCE = 0.27


def old_rule_exercise_matches(
    store: Any, exercise_name: str, embed_query: Callable[[str], list[float]] | None = None
) -> list[dict[str, Any]]:
    """The injury lookup as it was before #1090: by name, then by meaning."""
    if not str(exercise_name or "").strip():
        return []
    matches = store.find_exercises_by_name(exercise_name, limit=None)
    if matches:
        return _distinct_exercises(matches)
    if embed_query is None:
        from core.embeddings import get_embedding_model

        embed_query = get_embedding_model().embed_query
    candidates = store.search_similar_exercises(embed_query(exercise_name), limit=12)
    return [
        candidate for candidate in candidates
        if float(candidate.get("distance", 1.0)) <= _OLD_RULE_MAX_DISTANCE
    ]


def careful_exercise_matches(
    resolved: LibraryExerciseMatch, old_matches: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """The matches injuries use: a new single never replaces a different old answer (#1090)."""
    if resolved.exercise is None:
        return list(resolved.all_matches or resolved.candidates)
    new_id = str(resolved.exercise.get("id"))
    if old_matches and {str(item.get("id")) for item in old_matches} != {new_id}:
        return old_matches
    return [resolved.exercise]


def resolve_exercise_matches(store: Any, exercise_name: str) -> list[dict[str, Any]]:
    from agent.exercise_match import resolve_library_exercise

    resolved = resolve_library_exercise(store, exercise_name)
    if resolved.exercise is None:
        return careful_exercise_matches(resolved, [])
    try:
        old_matches = old_rule_exercise_matches(store, exercise_name)
    except Exception as error:
        # Unconfirmed: name nothing, so the Player is asked and nothing is cleared.
        logger.warning("Injury exercise match could not be confirmed (%s)", type(error).__name__)
        return []
    matches = careful_exercise_matches(resolved, old_matches)
    if matches is old_matches:
        # Ids only: the words came from the Player.
        logger.info(
            "Injury exercise match kept the careful old result: old=%s new=%s",
            [str(item.get("id")) for item in old_matches], str(resolved.exercise.get("id")),
        )
    return matches


def _distinct_exercises(matches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    unique: dict[str, dict[str, Any]] = {}
    for candidate in matches:
        unique.setdefault(str(candidate.get("id")), candidate)
    return list(unique.values())


def source_event_key(ledger: Any, message: str) -> str | None:
    history = ledger.get_chat_history()
    if history and history[-1].get("role") == "user" and history[-1].get("content") == message:
        return f"clearance-chat:{history[-1]['id']}"
    return None


PENDING_CLEARANCE_TTL_SECONDS = 30 * 60

CLEARANCE_CHOICE_TAP_RE = re.compile(
    r"\s*clearance_choice\s+(\S+)\s+"
    r"([0-9a-f]{32}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\s*",
    re.IGNORECASE,
)

_CLEARANCE_LEAD_IN_RE = re.compile(
    r"^(?:(?:i\s+mean|it['’]?s|its|the|exercise)\s+|"
    r"(?:أقصد|اقصد|قصدي|قصدى|أعني|اعني)\s+(?:تمرين\s+)?|"
    r"تمرين\s+)",
    re.IGNORECASE,
)
_CLEARANCE_OTHER_EN_RE = re.compile(
    r"^(?:another\s+exercise|other\s+exercise|another\s+one|other|another|"
    r"none\s+of\s+(?:these|them)|something\s+else|different\s+exercise)$",
    re.IGNORECASE,
)
_CLEARANCE_OTHER_AR_SET = frozenset({
    "تمرين تاني",
    "تمرين ثاني",
    "تمرين اخر",
    "تمرين غيره",
    "غيره",
    "غيرهم",
    "مش موجود",
    "مش فيهم",
    "ولا واحد",
    "ولا واحد فيهم",
})
_CLEARANCE_ALL_EN_STANDALONE_RE = re.compile(
    r"^(?:all(?:\s+of\s+them)?(?:\s+in\s+my\s+program)?|all\s+in\s+my\s+program|"
    r"any(?:\s+of\s+them)?|both(?:\s+of\s+them)?|every\s+one|all\s+program)$",
    re.IGNORECASE,
)
_CLEARANCE_ALL_EN_QUALIFIED_RE = re.compile(
    r"^(?:all|any|every|both)\s+(?:the\s+)?(?P<term>[a-z][a-z\s-]{1,30})$",
    re.IGNORECASE,
)
_CLEARANCE_ALL_AR_STANDALONE_SET = frozenset({
    "كلهم",
    "كله",
    "الكل",
    "الجميع",
    "كل اللي في برنامجي",
    "كل الي في برنامجي",
    "كل اللي ف برنامجي",
    "كلهم في برنامجي",
    "كلهم ف برنامجي",
    "كل تمارين برنامجي",
    "كل التمارين",
    "اي واحد",
    "اي تمرين",
    "الاتنين",
    "الاثنين",
})
_CLEARANCE_ALL_AR_QUALIFIED_RE = re.compile(
    r"^(?:اي|كل)\s+(?:ال)?(?:تمارين\s+)?(?P<term>[\u0621-\u064aA-Za-z\s-]{2,30})$"
)
_ARABIC_DOC_PERM_EXTRACT_RE = re.compile(
    r"(?:يسمح|تسمح|بيسمح|بتسمح|هيسمح|هتسمح|سيسمح|ستسمح|سمح|"
    r"يوافق|توافق|بيوافق|هيوافق|وافق|"
    r"يرض[يى]|ترض[يى]|هيرض[يى]|"
    r"يمنع|بيمنع|هيمنع|منع)"
    r"(?:لي|لى|ليا|لك|لنا|ني|نى|ه|ها|هم)?"
    r"(?:\s+(?:لي|لى|ليا|عليا|علي|عليّ|من|عن|على|علي|ب|في|ف))*"
    r"(?:\s+(?:اني|إني|ان|أن))?"
    r"(?P<play>\s+(?:العب|ألعب|تلعب|لعب|اتمرن|أتمرن|اعمل|أعمل))?"
    r"\s+(?P<exercise>.+)$"
)
_ENGLISH_DOC_PERM_EXTRACT_RE = re.compile(
    r"\b(?:let\s+me|allow(?:\s+me)?|clear(?:\s+me)?|approve(?:\s+me)?|ok(?:ay)?\s+me|"
    r"forbid(?:\s+me)?|ban(?:\s+me)?|stop\s+me\s+from|tell\s+me\s+(?:not\s+)?to)"
    r"(?:\s+(?:to|for|from))?"
    r"(?:\s+(?:do|doing|perform|performing|keep\s+doing|train|training|lift|lifting))?"
    r"\s+(?P<exercise>.+)$",
    re.IGNORECASE,
)


def _is_timestamp_expired(
    timestamp: Any, *, now: datetime | None = None
) -> bool:
    if not timestamp:
        return False
    try:
        raw = str(timestamp).strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        updated_dt = datetime.fromisoformat(raw)
        if updated_dt.tzinfo is None:
            updated_dt = updated_dt.replace(tzinfo=UTC)
    except (TypeError, ValueError):
        return False
    current = now if now is not None else datetime.now(UTC)
    return (current - updated_dt).total_seconds() > PENDING_CLEARANCE_TTL_SECONDS


def _is_pending_clearance_expired(
    pending: dict[str, Any], *, now: datetime | None = None
) -> bool:
    return _is_timestamp_expired(pending.get("updated_at"), now=now)


def pending_clearance_question(
    ledger: Any, *, now: datetime | None = None
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    for injury in ledger.list_injury_records():
        pending = ledger.get_pending_exercise_clearance(str(injury["id"]))
        if pending:
            if _is_pending_clearance_expired(pending, now=now):
                ledger.clear_pending_exercise_clearance(str(injury["id"]))
                continue
            return injury, pending
    return None


def pending_exercise_followup(
    ledger: Any, *, now: datetime | None = None
) -> dict[str, Any] | None:
    for injury in ledger.list_injury_records():
        if injury.get("status") == "resolved" or not injury.get("pending_exercise_id"):
            continue
        timestamp = injury.get("physician_followup_asked_at") or injury.get("reported_at")
        if _is_timestamp_expired(timestamp, now=now):
            ledger.clear_pending_exercise_followup(str(injury["id"]))
            continue
        return injury
    return None


def _singular_tokens(value: str) -> list[str]:
    tokens = _normalize_exercise_name(value).split()
    return [tok[:-1] if len(tok) > 3 and tok.endswith("s") else tok for tok in tokens]


def _translate_if_arabic(text: str) -> str:
    if re.search(r"[\u0600-\u06ff]", text):
        from agent.exercise_match import translate_arabic_exercise_name

        return translate_arabic_exercise_name(text)
    return text


def choose_clearance_candidate(candidates: list[dict[str, Any]], reply: str) -> dict[str, Any] | None:
    text = str(reply or "").strip()
    if not text or not candidates:
        return None
    normalized_reply = normalize_digits(text)
    number = re.fullmatch(
        r"(?:(?:the\s+)?(?:number\s*)?(\d{1,2})(?:st|nd|rd|th)?|"
        r"(?:اختيار|الاختيار|رقم)\s*(\d{1,2}))[.!?؟]*",
        normalized_reply.strip(),
        re.I,
    )
    if number:
        index = int(number.group(1) or number.group(2)) - 1
        if 0 <= index < len(candidates):
            return candidates[index]

    cleaned = _CLEARANCE_LEAD_IN_RE.sub("", text).strip(" .!?؟،,")
    if not cleaned:
        return None

    normalized_raw = _normalize_exercise_name(cleaned)
    translated = _translate_if_arabic(cleaned)
    normalized_translated = _normalize_exercise_name(translated)

    for probe in dict.fromkeys(p for p in (normalized_raw, normalized_translated) if p):
        exact = [
            item
            for item in candidates
            if (name := _normalize_exercise_name(str(item.get("name", ""))))
            and (
                name == probe
                or _normalize_exercise_name(re.sub(r"\s*\([^)]*\)\s*$", "", str(item.get("name", ""))))
                == probe
            )
        ]
        if len(exact) == 1:
            return exact[0]

    # Do not match long or interrogative sentences as partial exercise names.
    if text.endswith(("?", "؟")) or len(cleaned.split()) > 6:
        return None

    # Short partial / translated token match: every reply token must belong to the candidate.
    for probe_text in dict.fromkeys(p for p in (cleaned, translated) if p):
        reply_tokens = _singular_tokens(probe_text)
        if not reply_tokens or len(reply_tokens) > 5:
            continue
        reply_set = set(reply_tokens)
        token_hits = [
            item
            for item in candidates
            if (cand_tokens := set(_singular_tokens(str(item.get("name", "")))))
            and reply_set <= cand_tokens
        ]
        if len(token_hits) == 1:
            return token_hits[0]

    return None


def _is_other_exercise_reply(text: str) -> bool:
    stripped = text.strip(" .!?؟،,")
    if not stripped:
        return False
    if _CLEARANCE_OTHER_EN_RE.fullmatch(stripped):
        return True
    if re.search(r"[\u0600-\u06ff]", stripped):
        from core.arabic import normalize_arabic_text

        norm = " ".join(normalize_arabic_text(stripped).split())
        if norm in _CLEARANCE_OTHER_AR_SET:
            return True
    return False


def _term_matches_pending(term: str, pending: dict[str, Any]) -> bool:
    cleaned = term.strip(" .!?؟،,")
    if not cleaned or len(cleaned.split()) > 3:
        return False
    translated = _translate_if_arabic(cleaned)
    term_tokens = set(_singular_tokens(translated)) | set(_singular_tokens(cleaned))
    if not term_tokens:
        return False
    pool_tokens: set[str] = set()
    query_term = str(pending.get("query_term") or "").strip()
    if query_term:
        pool_tokens |= set(_singular_tokens(_translate_if_arabic(query_term)))
        pool_tokens |= set(_singular_tokens(query_term))
    for cand in pending.get("candidates") or []:
        pool_tokens |= set(_singular_tokens(str(cand.get("name", ""))))
    return bool(term_tokens & pool_tokens)


def _is_all_standalone_reply(text: str) -> bool:
    stripped = text.strip(" .!?؟،,")
    if not stripped:
        return False
    if _CLEARANCE_ALL_EN_STANDALONE_RE.fullmatch(stripped):
        return True
    if re.search(r"[\u0600-\u06ff]", stripped):
        from core.arabic import normalize_arabic_text

        norm = " ".join(normalize_arabic_text(stripped).split())
        if norm in _CLEARANCE_ALL_AR_STANDALONE_SET:
            return True
    return False


def _extract_all_matching_term(text: str) -> str | None:
    stripped = text.strip(" .!?؟،,")
    if not stripped:
        return None
    en_match = _CLEARANCE_ALL_EN_QUALIFIED_RE.fullmatch(stripped)
    if en_match is not None:
        return en_match.group("term").strip(" .!?؟،,")
    if re.search(r"[\u0600-\u06ff]", stripped):
        from core.arabic import normalize_arabic_text

        norm = " ".join(normalize_arabic_text(stripped).split())
        ar_match = _CLEARANCE_ALL_AR_QUALIFIED_RE.fullmatch(norm)
        if ar_match is not None:
            return ar_match.group("term").strip(" .!?؟،,")
    return None


def _is_all_program_reply(text: str, pending: dict[str, Any]) -> bool:
    if _is_all_standalone_reply(text):
        return True
    term = _extract_all_matching_term(text)
    if term is not None:
        return _term_matches_pending(term, pending)
    return False


def match_clearance_question_answer(
    pending: dict[str, Any], reply: str, *, store: Any = None
) -> dict[str, Any] | None:
    """Match a Player reply against an open clearance choice question (#991).

    Returns a structured action dict when the reply answers the question, or
    ``None`` when the message is unrelated (so routing clears the pending
    question and handles the message normally in the same turn).
    """
    text = str(reply or "").strip()
    if not text:
        return None
    offer_id = str(pending.get("offer_id") or pending.get("injury_id") or "").strip().lower()
    candidates = list(pending.get("candidates") or [])
    program_candidates = list(pending.get("program_candidates") or [])
    awaiting_other = bool(pending.get("awaiting_other", False))

    tap = CLEARANCE_CHOICE_TAP_RE.fullmatch(text)
    if tap is not None:
        val, tapped_offer_id = tap.group(1), tap.group(2).lower()
        if not offer_id or tapped_offer_id != offer_id:
            return None
        if val.lower() == "all":
            return {"kind": "all"} if len(program_candidates) >= 2 else None
        if val.lower() == "other":
            return {"kind": "other"}
        chosen = next((c for c in candidates if str(c.get("id")) == val), None)
        return {"kind": "candidate", "candidate": chosen} if chosen is not None else None

    if awaiting_other:
        if (
            text.endswith(("?", "؟"))
            or _QUESTION_LEAD_RE.match(text)
            or len(text.split()) > 6
            or parse_clearance_statement(text) is not None
        ):
            return None
        if _is_all_standalone_reply(text):
            if program_candidates:
                return {"kind": "all"}
            query_term = str(pending.get("query_term") or "").strip()
            if query_term:
                lookup_name = _translate_if_arabic(query_term)
                if store is None or resolve_exercise_matches(store, lookup_name):
                    return {"kind": "all_matching", "term": query_term, "lookup_name": lookup_name}
            return None
        all_term = _extract_all_matching_term(text)
        if all_term is not None:
            lookup_name = _translate_if_arabic(all_term)
            if store is not None and not (lookup_name and resolve_exercise_matches(store, lookup_name)):
                return None
            return {"kind": "all_matching", "term": all_term, "lookup_name": lookup_name}
        cleaned = _CLEARANCE_LEAD_IN_RE.sub("", text).strip(" .!?؟،,")
        if not cleaned:
            return None
        lookup_name = _translate_if_arabic(cleaned)
        if store is not None:
            matches = resolve_exercise_matches(store, lookup_name) if lookup_name else []
            if not matches:
                return None
        return {"kind": "other_name", "text": cleaned, "lookup_name": lookup_name}

    if _is_other_exercise_reply(text):
        return {"kind": "other"}

    if len(program_candidates) >= 2 and _is_all_program_reply(text, pending):
        return {"kind": "all"}

    all_term = _extract_all_matching_term(text)
    if all_term is not None:
        lookup_name = _translate_if_arabic(all_term)
        if store is None or (lookup_name and resolve_exercise_matches(store, lookup_name)):
            return {"kind": "all_matching", "term": all_term, "lookup_name": lookup_name}

    selected = choose_clearance_candidate(candidates, text)
    if selected is not None:
        return {"kind": "candidate", "candidate": selected}

    return None


def extract_doctor_permission_exercise(query: str) -> str:
    """Extracts the exercise phrase from an Arabic or English doctor-permission
    question (#991). Returns empty string when no exercise is named."""
    text = str(query or "").strip().strip(" ؟?!.,،")
    if not text:
        return ""
    if re.search(r"[\u0600-\u06ff]", text):
        match = _ARABIC_DOC_PERM_EXTRACT_RE.search(text)
        if match is None:
            return ""
        exercise = match.group("exercise").strip(" ؟?!.,،")
        exercise = _TRAILING_REASON_RE.sub("", exercise).strip(" ؟?!.,،")
        exercise = _TRAILING_QUESTION_RE.sub("", exercise).strip(" ؟?!.,،")
        if (
            not match.group("play")
            and exercise.startswith("ب")
            and len(exercise) > 2
            and not exercise.startswith(("بنش", "بار", "باك", "بول"))
        ):
            exercise = exercise[1:]
        return exercise.strip(" ؟?!.,،")
    match = _ENGLISH_DOC_PERM_EXTRACT_RE.search(text)
    if match is None:
        return ""
    exercise = match.group("exercise").strip(" ?!.,")
    exercise = _TRAILING_REASON_RE.sub("", exercise).strip(" ?!.,")
    exercise = re.sub(r"\s+(?:again|yet|now|anymore)$", "", exercise, flags=re.IGNORECASE).strip(" ?!.,")
    return exercise


def matching_program_exercise(
    ledger: Any,
    store: Any,
    injury: dict[str, Any],
    *,
    exclude_exercise_ids: set[str] | frozenset[str] = frozenset(),
) -> dict[str, Any] | None:
    area = normalize_body_area(injury.get("body_area"))
    body_parts = {part.casefold() for part in injury_body_parts(area)}
    program = ledger.get_active_program_view()
    if program is None or not body_parts:
        return None
    cleared: set[str] = set(exclude_exercise_ids)
    seen_injury_ids: set[str] = set()
    for record in ledger.list_injury_records():
        rec_id = str(record.get("id") or "")
        if not rec_id or rec_id in seen_injury_ids:
            continue
        seen_injury_ids.add(rec_id)
        for item in ledger.list_exercise_clearances(rec_id):
            if item.get("exercise_id"):
                cleared.add(str(item["exercise_id"]))
    injury_id = str(injury["id"])
    if injury_id not in seen_injury_ids:
        for item in ledger.list_exercise_clearances(injury_id):
            if item.get("exercise_id"):
                cleared.add(str(item["exercise_id"]))
    pending_id = injury.get("pending_exercise_id")
    if (
        pending_id
        and str(pending_id) not in cleared
        and not _is_timestamp_expired(
            injury.get("physician_followup_asked_at") or injury.get("reported_at")
        )
    ):
        return {"id": str(pending_id), "name": injury.get("pending_exercise_name") or str(pending_id)}
    for day in getattr(program, "days", ()) or ():
        for exercise in getattr(day, "exercises", ()) or ():
            exercise_id = str(getattr(exercise, "exercise_id", ""))
            if not exercise_id or exercise_id in cleared:
                continue
            entry = store.get_exercise_library_entry(exercise_id)
            if entry and str(entry.get("body_part") or "").casefold() in body_parts:
                return {"id": exercise_id, "name": str(entry.get("name") or getattr(exercise, "exercise_name", exercise_id))}
    return None


def pending_physician_followup(ledger: Any, query: str) -> dict[str, Any] | None:
    from service import injury_followup

    records = ledger.list_injury_records()
    for injury in records:
        if injury.get("status") != "reported":
            continue
        if injury_followup.owns_injury(ledger, injury.get("id")):
            continue  # a sign-up injury: the injury follow-up asks its own questions (#1038)
        asked = injury.get("physician_followup_asked_at")
        advice_for_area = bool(
            injury.get("body_area")
            and normalize_body_area(injury.get("body_area")) == body_area_in_text(query)
            and re.search(r"\b(?:train|training|workout|exercise|lift|squat|run|program|safe|should|can\s+i|could\s+i)\b", query, re.I)
        )
        if not asked or advice_for_area:
            return injury
    return None


def pending_physician_followup_answer(ledger: Any) -> dict[str, Any] | None:
    return next(
        (injury for injury in ledger.list_injury_records()
         if injury.get("status") == "reported" and injury.get("physician_followup_pending")),
        None,
    )


def mark_physician_followup_asked(ledger: Any, injury_id: str) -> None:
    ledger.mark_physician_followup_asked(injury_id, datetime.now(UTC).isoformat())


def pending_clarification(ledger: Any) -> dict[str, Any] | None:
    """Return a real pending injury row, ignoring dynamically mocked methods."""
    try:
        record = ledger.get_pending_injury_clarification()
    except AttributeError:
        return None
    return record if type(record) is dict else None


def _validated_description(value: Any) -> str:
    description = str(value or "").strip()
    if not description or len(description) > MAX_INJURY_DESCRIPTION_LENGTH:
        raise InjuryValidationError("Description must be between 1 and 2000 characters.")
    return description


def _validated_area(value: Any) -> str | None:
    if value is None or (isinstance(value, str) and value.strip().casefold() in {"", "unknown"}):
        return None
    area = normalize_body_area(value)
    if area is None:
        raise InjuryValidationError(f"Body area must be one of: {', '.join(INJURY_BODY_AREAS)}.")
    return area


def create_injury(
    db: Any,
    ledger: Any,
    *,
    player_account_id: str | None,
    body_area: Any,
    description: Any,
    source_event_key: str | None = None,
    clarification_pending: bool = False,
    client: Any = None,
) -> dict[str, Any] | None:
    area = _validated_area(body_area)
    detail = _validated_description(description)
    record, created = ledger.create_injury_record(
        area,
        detail,
        clarification_pending=clarification_pending and area is None,
        source_event_key=source_event_key,
    )
    if created:
        _sync_legacy_limitations(ledger)
        profile_change_alerts.record_injury_change(
            db,
            player_account_id,
            record,
            change="created",
            client=client,
        )
    if not record:
        return None
    return render_injury_record(record)


def import_legacy_injury_text(
    db: Any,
    ledger: Any,
    command: LegacyInjuryImport,
) -> dict[str, Any] | None:
    """Imports legacy free text through the same idempotent slot as v28."""
    description = str(command.injury_text or "").strip()
    if is_none_answer(description):
        _sync_legacy_limitations(ledger)
        return None

    deleted_source = ledger.get_deleted_injury_source_event(
        LEGACY_INJURY_SOURCE_EVENT_KEY
    )
    if deleted_source:
        if deleted_source == description:
            _sync_legacy_limitations(ledger)
            return None
        # The legacy key represents the profile's current free-text value. A changed
        # value is a new report, so it may consume the key again.
        ledger.clear_deleted_injury_source_event(LEGACY_INJURY_SOURCE_EVENT_KEY)

    area = body_area_in_text(description)
    record, created = ledger.create_injury_record(
        area,
        description,
        source_event_key=LEGACY_INJURY_SOURCE_EVENT_KEY,
    )
    if created:
        return _record_imported_injury(db, ledger, record, command)
    if not record:
        _sync_legacy_limitations(ledger)
        return None

    if record.get("description") != description or record.get("body_area") != area:
        return _update_imported_injury(db, ledger, record, command)

    _sync_legacy_limitations(ledger)
    return render_injury_record(record)


def _record_imported_injury(
    db: Any,
    ledger: Any,
    record: dict[str, Any],
    command: LegacyInjuryImport,
) -> dict[str, Any]:
    _sync_legacy_limitations(ledger)
    profile_change_alerts.record_injury_change(
        db,
        command.player_account_id,
        record,
        change="created",
        client=command.client_context,
    )
    return render_injury_record(record)


def _update_imported_injury(
    db: Any,
    ledger: Any,
    record: dict[str, Any],
    command: LegacyInjuryImport,
) -> dict[str, Any]:
    description = str(command.injury_text or "").strip()
    after = ledger.update_injury_record(
        str(record["id"]),
        body_area=body_area_in_text(description),
        update_body_area=True,
        description=description,
        status="reported",
        clarification_pending=False,
    )
    if after is None:
        return render_injury_record(record)
    _sync_legacy_limitations(ledger)
    profile_change_alerts.record_injury_change(
        db,
        command.player_account_id,
        after,
        change="updated",
        previous_status=record.get("status"),
        client=command.client_context,
    )
    return render_injury_record(after)


def update_injury(
    db: Any,
    ledger: Any,
    injury_id: str,
    *,
    player_account_id: str | None,
    body_area: Any,
    description: Any,
    status: Any,
    client: Any = None,
) -> dict[str, Any] | None:
    before = ledger.get_injury_record(injury_id)
    if before is None:
        return None
    area = _validated_area(body_area)
    detail = _validated_description(description)
    next_status = str(status or "").strip()
    if next_status not in INJURY_STATUSES:
        raise InjuryValidationError(f"Status must be one of: {', '.join(INJURY_STATUSES)}.")
    after = ledger.update_injury_record(
        injury_id,
        body_area=area,
        update_body_area=True,
        description=detail,
        status=next_status,
        clarification_pending=False,
    )
    if after is None:
        return None
    if any(before.get(field) != after.get(field) for field in ("body_area", "description", "status")):
        _sync_legacy_limitations(ledger)
    if before.get("status") != after.get("status"):
        if next_status != "reported":
            ledger.set_physician_followup_pending(injury_id, False)
        if next_status == "resolved":
            ledger.set_resolution_pending(injury_id, False)
            ledger.clear_pending_exercise_followup(injury_id)
        profile_change_alerts.record_injury_change(
            db,
            player_account_id,
            after,
            change="status_changed",
            previous_status=before.get("status"),
            client=client,
        )
    return render_injury_record(after)


def delete_injury(
    db: Any,
    ledger: Any,
    injury_id: str,
    *,
    player_account_id: str | None,
    client: Any = None,
) -> bool:
    before = ledger.delete_injury_record(injury_id)
    if before is None:
        return False
    _sync_legacy_limitations(ledger)
    profile_change_alerts.record_injury_change(
        db, player_account_id, before, change="deleted", client=client
    )
    return True


def _sync_legacy_limitations(ledger: Any) -> None:
    """Keeps old program builders and clients on a bounded active-record projection."""
    ledger.sync_legacy_injuries_projection()


_PHYSICIAN_SEEN_RE = re.compile(
    r"\b(?:saw|seen|visited|consulted|checked\s+by)\s+(?:a\s+)?(?:physician|doctor|clinician)\b|"
    r"\b(?:physician|doctor|clinician)\s+(?:saw|examined|checked)\b",
    re.IGNORECASE,
)
_ARABIC_VISIT_NEGATED_RE = re.compile(
    r"(?<![\u0621-\u064a])(?:"
    r"(?:ما|م|مش|لم|لن|لسه\s+ما|لسه\s+م)\s*(?:رحت|روحت|زرت|كشفت|اتكشفت|شفت|شوفت|قابلت|راجعت|ذهبت)(?:ش)?"
    r"|(?:مروحتش|ماروحتش|مرحتش|مارحتش|مرحش|مكشفتش|ماكشفتش|مزرتش|مازرتش|مشفتش|ماشفتش|مشوفتش|ماشوفتش|مقابلتش|ماقابلتش|مراجعتش|ماراجعتش)"
    r"|(?:لم|لن|ما)\s+(?:اذهب|ازور|ازر|اكشف|اقابل|اراجع|اري|اشوف)"
    r")(?![\u0621-\u064a])"
)
_ARABIC_VISIT_FUTURE_RE = re.compile(
    r"(?<![\u0621-\u064a])(?:"
    r"هروح|حروح|ساروح|ساذهب|هزور|حزور|سازور|هكشف|حكشف|ساكشف|هشوف|حشوف|هقابل|حقابل|ساقابل|هراجع|حراجع|ساراجع"
    r"|رايح|رايحه|ناوي|ناويه|بفكر\s+اروح|عايز\s+اروح|عاوز\s+اروح|محتاج\s+اروح"
    r"|اريد\s+(?:ان\s+اذهب|زياره)|ارغب\s+في\s+زياره|سوف\s+(?:اذهب|ازور|اكشف|اراجع)"
    r"|عندي\s+(?:ميعاد|موعد|كشف|زياره)|حجزت\s+(?:مع|عند)"
    r")(?![\u0621-\u064a])"
)
_ARABIC_PHYSICIAN_SEEN_RE = re.compile(
    r"(?<![\u0621-\u064a])(?:"
    r"كشفت|كشف\s+علي(?:ا)?|اتكشفت"
    r"|(?:رحت|روحت|ذهبت|راجعت|زرت|قابلت|شفت|شوفت)\s+"
    r"(?:(?:عند|الي|ل|مع)\s+)?(?:لل|ل|ال)?(?:دكتور|طبيب|علاج\s+طبيعي|علاج\s+فيزيائي|فيزيو(?:ثيرابي)?)"
    r"|(?:ال)?(?:دكتور|طبيب)\s+(?:كشف\s+علي(?:ا)?|فحصني)"
    r")(?![\u0621-\u064a])"
)
_FULL_PHYSICIAN_CLEARANCE_RE = re.compile(
    r"\b(?:physician|doctor|clinician)\b[^.!?]{0,50}\b(?:"
    r"i(?:['’]m| am| have been| was)\s+(?:fully|completely)\s+cleared|"
    r"(?:fully|completely)\s+cleared\s+(?:me|my(?:\s+[a-z]+)?\s+injury|the injury|my recovery)|"
    r"cleared\s+(?:me|my(?:\s+[a-z]+)?\s+injury|the injury|my recovery)\s+(?:fully|completely)"
    r")\b|"
    r"\b(?:fully|completely)\s+cleared\s+(?:me|my(?:\s+[a-z]+)?\s+injury|the injury|my recovery)\s+"
    r"by\s+(?:my\s+)?(?:physician|doctor|clinician)\b",
    re.IGNORECASE,
)
_ARABIC_FULL_CLEARANCE_NEGATED_RE = re.compile(
    r"(?<![\u0621-\u064a])(?:"
    r"متعافيتش|ماتعافيتش|مخفيتش|ماخفيتش"
    r"|(?:مش|ما|لم|لسه\s+م|لسه\s+ما)\s*(?:اتعافيت|تعافيت|شفيت|خفيت|اتعاف|اشف)"
    # A condition, a wait or a prediction is not a clearance: "when I fully
    # recover", "full recovery takes two months".
    r"|(?:و|ف)?(?:لو|اذا|لما|عندما|لحد|لغايه|حتي|قبل|بعد|لسه|قريب|قريبا|محتاج|محتاجه|يحتاج|تحتاج|"
    r"هياخد|ياخد|بياخد|سيستغرق|يستغرق|هيبقي|هكون|هبقي|ساكون|مش|ليس|لم|لن)"
    r"|(?:ال)?(?:اسبوع|اسبوعين|اسابيع|شهر|شهرين|شهور|اشهر)"
    r")(?![\u0621-\u064a])"
)
#: Someone else's visit, or a doctor who doesn't treat injuries: "the doctor
#: examined my brother", "I went to the dentist".
_ARABIC_SOMEONE_ELSE_RE = re.compile(
    r"(?<![\u0621-\u064a])(?:و|ل|ب|مع\s+)?(?:اخويا|اخي|اختي|ابني|بنتي|مراتي|زوجتي|جوزي|زوجي|ماما|بابا|"
    r"امي|والدتي|ابويا|ابي|والدي|صاحبي|صاحبتي|صديقي|صديقتي|عمي|خالي|"
    r"(?:ال)?(?:اسنان|سنان|عيون|جلديه|نسا|نساء|اطفال|باطنه|نفسي|نفساني|تغذيه|بيطري|تجميل))"
    r"(?![\u0621-\u064a])"
)
_ARABIC_DOCTOR = r"(?:ال)?(?:دكتور|طبيب)"
_ARABIC_TOLD_ME = (
    r"(?:اكد|قالي|قاللي|قال\s+لي|قال|اخبرني|بلغني|ابلغني|طمني|صرحلي|صرح\s+لي|صرح|سمحلي|سمح\s+لي)"
)
_ARABIC_FULL_CLEARANCE_RE = re.compile(
    # "The doctor told me…" and the formal "told me the doctor…".
    rf"(?<![\u0621-\u064a])(?:{_ARABIC_DOCTOR}\s+{_ARABIC_TOLD_ME}|{_ARABIC_TOLD_ME}\s+{_ARABIC_DOCTOR})"
    r"[^.!?؟]{0,45}(?:"
    r"(?:اتعافيت|تعافيت|شفيت|خفيت|اتعافت|تعافت|خفت)\s+(?:تماما|تمام|خالص|بالكامل|كليا|نهائيا)"
    r"|(?:التعافي|الشفاء)\s+(?:الكامل|التام)"
    r"|(?:ب)?العوده\s+الكامله"
    r")(?![\u0621-\u064a])"
)
_CONFIRM_RE = re.compile(
    r"^(?:yes|yeah|yep|confirm|confirmed|i confirm|تمام|أيوه|ايوه|نعم)[.!\s]*$", re.I
)
_DECLINE_RE = re.compile(
    r"^(?:no|nope|not yet|cancel|don't|do not|لأ|لا|مش دلوقتي)[.!\s]*$", re.I
)


def update_from_chat(
    db: Any,
    ledger: Any,
    *,
    player_account_id: str | None,
    message: str,
    client: Any = None,
) -> dict[str, Any] | None:
    """Applies explicit physician-seen/resolved statements to a matching record."""
    status = _status_from_message(message)
    if status is None:
        return None
    area = body_area_in_text(message)
    record = _latest_active_injury(ledger, area)
    if record is None:
        return None
    return update_injury(
        db,
        ledger,
        str(record["id"]),
        player_account_id=player_account_id,
        body_area=record["body_area"],
        description=record["description"],
        status=status,
        client=client,
    )


def has_open_injury(ledger: Any, area: str | None = None) -> bool:
    """Whether an injury is still open, for ``area`` when one is named."""
    return _latest_active_injury(ledger, area) is not None


def has_matching_status_update(ledger: Any, message: str) -> bool:
    """Only route a status update when a real active injury record can match it."""
    status = _status_from_message(message)
    if status is None:
        return False
    return _latest_active_injury(ledger, body_area_in_text(message)) is not None


def is_physician_seen_statement(message: str) -> bool:
    """True when ``message`` reports a completed visit to a doctor or physio."""
    cleaned = _asked_sentences_removed(message)
    if not cleaned:
        return False
    if _PHYSICIAN_SEEN_RE.search(cleaned):
        return True
    normalized = normalize_arabic_text(cleaned)
    if (
        _ARABIC_VISIT_NEGATED_RE.search(normalized)
        or _ARABIC_VISIT_FUTURE_RE.search(normalized)
        or _ARABIC_SOMEONE_ELSE_RE.search(normalized)
    ):
        return False
    return bool(_ARABIC_PHYSICIAN_SEEN_RE.search(normalized))


def _status_from_message(message: str) -> str | None:
    if is_physician_seen_statement(message):
        return "physician_seen"
    return None


def full_physician_clearance(message: str) -> bool:
    cleaned = _asked_sentences_removed(message)
    if not cleaned:
        return False
    if _FULL_PHYSICIAN_CLEARANCE_RE.search(cleaned):
        return True
    normalized = normalize_arabic_text(cleaned)
    if _ARABIC_FULL_CLEARANCE_NEGATED_RE.search(normalized) or _ARABIC_SOMEONE_ELSE_RE.search(
        normalized
    ):
        return False
    return bool(_ARABIC_FULL_CLEARANCE_RE.search(normalized))


def pending_resolution(ledger: Any) -> dict[str, Any] | None:
    for record in ledger.list_injury_records():
        if record.get("resolution_pending"):
            return record
    return None


def confirmation_reply(message: str) -> bool | None:
    if _CONFIRM_RE.fullmatch(message.strip()):
        return True
    if _DECLINE_RE.fullmatch(message.strip()):
        return False
    return None


def _latest_active_injury(ledger: Any, area: str | None) -> dict[str, Any] | None:
    try:
        record = ledger.get_latest_active_injury(area)
    except AttributeError:
        return None
    return record if type(record) is dict else None


def record_clarified_area(ledger: Any, injury_id: str, area: str) -> None:
    ledger.update_injury_record(
        injury_id,
        body_area=area,
        update_body_area=True,
        clarification_pending=False,
    )


def consume_pending_clarification(ledger: Any, injury_id: str) -> None:
    """Closes an unanswered area question after the player moves on."""
    ledger.update_injury_record(injury_id, clarification_pending=False)


def record_from_clinical_message(
    db: Any,
    ledger: Any,
    *,
    player_account_id: str | None,
    message: str,
) -> None:
    """Record a clinical chat turn, deduping retries by the persisted chat row."""
    updated = update_from_chat(
        db,
        ledger,
        player_account_id=player_account_id,
        message=message,
    )
    if updated is not None:
        return
    area = body_area_in_text(message)
    create_injury(
        db,
        ledger,
        player_account_id=player_account_id,
        body_area=area,
        description=message,
        source_event_key=_clinical_source_event_key(ledger, message),
        clarification_pending=area is None,
    )


def _clinical_source_event_key(ledger: Any, message: str) -> str | None:
    history = ledger.get_chat_history()
    if not history or history[-1].get("role") != "user" or history[-1].get("content") != message:
        return None
    return f"chat:{history[-1]['id']}"
