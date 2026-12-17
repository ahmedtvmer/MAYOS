"""Medical conditions told in chat, routed in code (#1061).

* Joint and spine conditions (scoliosis, a herniated disc, knee arthritis, …)
  record an injury on their area and start the #1038 injury follow-up.
* Other conditions (blood pressure, diabetes, kidney, liver, anemia, heart,
  asthma) get one fixed safety reply. Before anything is stored the Player is
  asked once, Yes/No, whether to save it; on No nothing is kept. A saved
  condition shows on the Player card's Safety line and to the Coach, and the
  Nutrition plan follows it. For kidney and liver MAYOS asks once whether the
  doctor gave a protein limit and uses the Player's number if so.

The model writes none of this. Thomas agreed the rules on 2026-12-15/16.
"""

from __future__ import annotations

import logging
import re
import uuid
from typing import Any

from agent.reply_actions import parse_offer_decision, yes_no_actions

logger = logging.getLogger(__name__)

OFFER_KIND = "health_condition"
CHAT_CONDITION_SOURCE_PREFIX = "chat-condition:"

# "I have …" / «عندي …» / "3andy …": a condition only counts as the Player's own.
_MINE = (
    r"(?:\bi\s*(?:have|'ve\s+got|ve\s+got|got|suffer\s+from)\b|\bi'?m\s+(?:a\s+)?(?:diabetic|anemic|anaemic|asthmatic)\b|"
    r"\bdiagnosed\s+with\b|\bmy\s+doctor\s+(?:said|says)\b|عندي|عندى|اتشخصت|بعاني\s*من|عندنا\s*في\s*العيلة(?!)|"
    r"\b3andy\b|\b3andi\b|\b3ndy\b)"
)

#: Joint and spine conditions: (key, pattern, #1038 area, English label, Arabic label).
JOINT_CONDITIONS: tuple[tuple[str, str, str, str, str], ...] = (
    ("scoliosis", r"scoliosis|جنف|انحراف\s*(?:في\s*)?(?:العمود|الضهر)|\bgonaf\b", "back", "scoliosis", "الجنف"),
    ("disc", r"(?:herniated|slipped|bulging|prolapsed)\s+disc|disc\s+(?:herniation|bulge)|ديسك|انزلاق\s*غضروفي|"
             r"\bdisk\b|\bdesk\s*fel\s*dahr\b", "back", "a disc problem", "الديسك"),
    ("sciatica", r"sciatica|عرق\s*النسا", "back", "sciatica", "عرق النسا"),
    ("neck_disc", r"(?:cervical|neck)\s+disc|ديسك\s*(?:في\s*)?الرقبة|فقرات\s*الرقبة", "neck",
     "a neck disc problem", "ديسك الرقبة"),
    ("knee_arthritis", r"(?:knee\s+(?:osteo)?arthritis|arthritis\s+in\s+(?:my\s+)?knee)|خشونة\s*(?:في\s*)?(?:الركبة|ركبة)",
     "knee", "knee arthritis", "خشونة الركبة"),
    ("hip_arthritis", r"hip\s+(?:osteo)?arthritis|خشونة\s*(?:في\s*)?(?:الحوض|مفصل\s*الحوض)", "hip",
     "hip arthritis", "خشونة الحوض"),
    ("frozen_shoulder", r"frozen\s+shoulder|rotator\s+cuff|تيبس\s*(?:في\s*)?الكتف|كتف\s*متجمد", "shoulder",
     "a shoulder condition", "مشكلة الكتف"),
)

#: Other conditions: (key, pattern, English label, Arabic label). Nutrition follows the first five.
OTHER_CONDITIONS: tuple[tuple[str, str, str, str], ...] = (
    ("blood_pressure", r"high\s+blood\s+pressure|hypertension|\bblood\s+pressure\b|ضغط\s*(?:عالي|مرتفع)|\bالضغط\b|"
                       r"\bضغط\b|\bda8t\b|\bdaght\b", "high blood pressure", "الضغط"),
    ("diabetes", r"diabet(?:es|ic)|type\s*[12]\s*diabetes|سكر(?:ي)?\b|السكر|مرض\s*السكر|\bsokk?ar\b", "diabetes", "السكر"),
    ("kidney", r"kidney\s+(?:disease|problem|failure|issue)s?|\bckd\b|renal|الكلى|كلى|\bkela\b", "a kidney condition",
     "الكلى"),
    ("liver", r"liver\s+(?:disease|problem|issue)s?|fatty\s+liver|hepatitis|الكبد|كبد|فيروس\s*سي|\bkebd\b",
     "a liver condition", "الكبد"),
    ("anemia", r"an(?:a)?emi[ac]|low\s+iron|iron\s+deficiency|أنيميا|انيميا|فقر\s*(?:ال)?دم|الحديد\s*(?:عندي\s*)?(?:واطي|قليل|ناقص)|"
               r"\banemia\b|\banimya\b", "anemia / low iron", "الأنيميا"),
    ("heart", r"heart\s+(?:disease|condition|problem)s?|القلب|\bal2alb\b", "a heart condition", "القلب"),
    ("asthma", r"asthma|ربو|حساسية\s*(?:على|في)?\s*الصدر|\brabw\b", "asthma", "الربو"),
)
NUTRITION_CONDITIONS = ("blood_pressure", "diabetes", "kidney", "liver", "anemia")
LIMIT_CONDITIONS = ("kidney", "liver")

_MINE_RE = re.compile(_MINE, re.IGNORECASE)
_JOINT_RES = tuple((key, re.compile(p, re.IGNORECASE), area, en, ar) for key, p, area, en, ar in JOINT_CONDITIONS)
_OTHER_RES = tuple((key, re.compile(p, re.IGNORECASE), en, ar) for key, p, en, ar in OTHER_CONDITIONS)
_NUMBER_RE = re.compile(r"(\d{1,3}(?:[.,]\d)?)")
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def _lang(language: str | None) -> str:
    return "ar" if str(language or "").startswith("ar") else "en"


# «عندي ضغط في الشغل» is work stress, not blood pressure.
_NOT_BLOOD_PRESSURE = re.compile(r"ضغط\s*(?:(?:في|ف)\s*(?:ال)?(?:شغل|مذاكرة|امتحانات|دراسة)|نفسي|عصبي)")


# Only small filler words may sit between "I have" / «عندي» and the condition,
# so «عندي سؤال عن السكر» (a question about sugar) is not a condition.
_GAP = re.compile(
    r"^[\s,]*(?:(?:a|an|the|some|bad|mild|severe|chronic|type\s*[12]|been|with|from|"
    r"مرض|حالة|شوية|بسيط|خفيف|مزمن|من|بـ?|ال)[\s,]*)*$",
    re.IGNORECASE,
)


def _near_mine(text: str, pattern: re.Pattern[str]) -> bool:
    mines = list(_MINE_RE.finditer(text))
    for match in pattern.finditer(text):
        for mine in mines:
            if mine.start() <= match.start() < mine.end():
                return True  # "I'm diabetic": the claim names the condition
            if mine.end() <= match.start() and _GAP.match(text[mine.end():match.start()]):
                return True
    return False


def detect(query: str) -> tuple[str, str] | None:
    """``("joint", key)`` or ``("other", key)`` for the Player's own condition; else None."""
    text = str(query or "")
    if not text or len(text) > 300 or not _MINE_RE.search(text):
        return None
    for key, pattern, *_rest in _JOINT_RES:
        if _near_mine(text, pattern):
            return "joint", key
    for key, pattern, *_rest in _OTHER_RES:
        if key == "blood_pressure" and _NOT_BLOOD_PRESSURE.search(text):
            continue
        if _near_mine(text, pattern):
            return "other", key
    return None


def _joint(key: str) -> tuple[str, str, str]:
    for k, _pattern, area, en, ar in _JOINT_RES:
        if k == key:
            return area, en, ar
    raise KeyError(key)


def _other_label(key: str, language: str) -> str:
    for k, _pattern, en, ar in _OTHER_RES:
        if k == key:
            return ar if language == "ar" else en
    raise KeyError(key)


def safety_reply(language: str) -> str:
    if language == "ar":
        return ("اتمرّن بموافقة دكتورك. ولو حسّيت بألم في الصدر أو دوخة أو ضيق نفس وانت بتتمرّن، "
                "وقّف وقول لدكتورك.")
    return ("Train with your doctor's OK. If you feel chest pain, dizziness or shortness of breath "
            "while training, stop and tell your doctor.")


def _consent_question(key: str, language: str) -> str:
    label = _other_label(key, language)
    if language == "ar":
        return f"شكرًا إنك قلتلي على {label}. {safety_reply('ar')}\n\nأحفظها عشان MAYOS ومدربك ياخدوها في الاعتبار؟"
    return (f"Thanks for telling me about {label}. {safety_reply('en')}\n\n"
            "Save this so MAYOS and your Coach take it into account?")


def _limit_question(language: str) -> str:
    if language == "ar":
        return "دكتورك حدّدلك كمية بروتين في اليوم؟"
    return "Did your doctor give you a daily protein limit?"


def _limit_value_question(language: str) -> str:
    if language == "ar":
        return "كام جرام بروتين في اليوم؟ اكتب الرقم بس."
    return "How many grams of protein a day? Just the number."


def _saved_reply(key: str, language: str) -> str:
    label = _other_label(key, language)
    if key in NUTRITION_CONDITIONS:
        return (f"حفظت {label}، وخطة الأكل هتمشي على حدود دكتورك." if language == "ar"
                else f"Saved {label}. Your Nutrition plan follows your doctor's limits.")
    return f"حفظت {label}." if language == "ar" else f"Saved {label}."


def _not_saved_reply(language: str) -> str:
    return ("تمام، مش هحفظها. " + safety_reply("ar")) if language == "ar" else (
        "Okay, I won't save it. " + safety_reply("en"))


def _offer(ledger: Any, key: str, language: str, *, step: str | None, text: str,
           yes_en: str = "Yes, save it", yes_ar: str = "أيوه، احفظها") -> dict[str, Any]:
    offer_id = uuid.uuid4().hex
    ledger.upsert_health_condition(key, offer_id=offer_id, language=language, step=step)
    return {"content": text, "reply_actions": yes_no_actions(
        offer_id, offer_kind=OFFER_KIND, yes_en=yes_en, yes_ar=yes_ar, no_en="No", no_ar="لأ")}


def _pending(ledger: Any) -> dict[str, Any] | None:
    rows = [row for row in ledger.list_health_conditions(saved_only=False)
            if row.get("offer_id") or row.get("step") == "limit_value"]
    return max(rows, key=lambda row: str(row.get("updated_at") or "")) if rows else None


def _answer_pending(ledger: Any, row: dict[str, Any], query: str) -> dict[str, Any] | None:
    key, language = row["condition"], _lang(row.get("language"))
    if row.get("step") == "limit_value":
        match = _NUMBER_RE.search(str(query or "").translate(_ARABIC_DIGITS))
        if match is None:
            ledger.upsert_health_condition(key, step=None, offer_id=None)
            return None
        grams = int(round(float(match.group(1).replace(",", "."))))
        if not 10 <= grams <= 300:
            return {"content": _limit_value_question(language), "reply_actions": []}
        ledger.upsert_health_condition(key, step=None, offer_id=None, doctor_protein_g=grams)
        return {"content": (f"تمام، هخلي البروتين {grams} جرام في اليوم بالظبط زي دكتورك." if language == "ar"
                            else f"Got it: your protein stays at {grams} g a day, as your doctor said."),
                "reply_actions": [], "nutrition_changed": True}
    decision, is_button = parse_offer_decision(query, row.get("offer_id"))
    if not is_button or decision is None:
        return None
    if row.get("step") == "limit":
        if decision == "yes":
            ledger.upsert_health_condition(key, step="limit_value", offer_id=None)
            return {"content": _limit_value_question(language), "reply_actions": []}
        ledger.upsert_health_condition(key, step=None, offer_id=None)
        return {"content": ("تمام، البروتين هيفضل في الحد العادي (1 جرام لكل كيلو من وزنك)." if language == "ar"
                            else "Okay, protein stays at the general level (1 g per kg of body weight)."),
                "reply_actions": []}
    if decision == "no":
        ledger.delete_health_condition(key)
        return {"content": _not_saved_reply(language), "reply_actions": []}
    ledger.upsert_health_condition(key, status="saved", offer_id=None, step=None)
    saved = _saved_reply(key, language)
    if key in LIMIT_CONDITIONS:
        follow = _offer(ledger, key, language, step="limit", text=f"{saved}\n\n{_limit_question(language)}",
                        yes_en="Yes", yes_ar="أيوه")
        return {**follow, "nutrition_changed": True}
    return {"content": saved, "reply_actions": [], "nutrition_changed": key in NUTRITION_CONDITIONS}


def _start_joint(db: Any, ledger: Any, key: str, language: str, player_account_id: str | None) -> dict[str, Any]:
    from core import intake_choices as choices
    from service import injuries as injuries_service, injury_followup

    area, label_en, label_ar = _joint(key)
    # The source key makes a repeat ("I have scoliosis" again) reuse the same record.
    record = injuries_service.create_injury(
        db, ledger, player_account_id=player_account_id,
        body_area=choices.INJURY_AREA_BODY_AREAS[area],
        description=f"{label_en} (told in chat)",
        source_event_key=CHAT_CONDITION_SOURCE_PREFIX + key,
    )
    ledger.sync_legacy_injuries_projection()
    injury_followup.start(ledger, [(area, str(record["id"]) if record and record.get("id") else None)], language)
    # The follow-up talks in the chat's language, even when a sign-up row for
    # this area already existed in another language (staging 2026-12-17).
    updater = getattr(ledger, "update_injury_followup", None)
    if callable(updater):
        try:
            updater(area, language=language)
        except Exception:  # noqa: BLE001
            logger.exception("Could not set the follow-up language")
    lead = (f"شكرًا إنك قلتلي على {label_ar}. كام سؤال سريع عشان برنامجك يناسبك." if language == "ar"
            else f"Thanks for telling me about {label_en}. A few quick questions so your program fits it.")
    question = injury_followup.current_question(ledger, language)
    if question is None:
        return {"content": lead, "reply_actions": []}
    text, actions = question
    return {"content": f"{lead}\n\n{text}", "reply_actions": actions}


def handle_turn(db: Any, ledger: Any, query: str, *, language: str | None,
                player_account_id: str | None) -> dict[str, Any] | None:
    """A condition reply in code, or None when this turn isn't about one."""
    lang = _lang(language)
    pending = _pending(ledger)
    if pending is not None:
        answered = _answer_pending(ledger, pending, query)
        if answered is not None:
            return answered
    found = detect(query)
    if found is None:
        return None
    kind, key = found
    if kind == "joint":
        return _start_joint(db, ledger, key, lang, player_account_id)
    existing = ledger.get_health_condition(key)
    if existing and existing.get("status") == "saved":
        return {"content": safety_reply(lang), "reply_actions": []}
    return _offer(ledger, key, lang, step=None, text=_consent_question(key, lang))


def safety_lines(ledger: Any) -> list[str]:
    """Saved conditions for the Player card's Safety section."""
    lines = []
    for row in ledger.list_health_conditions():
        label = _other_label(row["condition"], "en")
        extra = f"; doctor's protein limit {row['doctor_protein_g']} g/day" if row.get("doctor_protein_g") else ""
        lines.append(f"- health condition (saved by the Player): {label}{extra}; train with the doctor's OK, "
                     "never give medical advice or doses")
    return lines
