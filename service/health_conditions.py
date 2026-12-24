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
_AR_PRE = r"(?:^|(?<=[\s،,.;:!?()\-]))[وف]?"
_MINE = (
    r"(?:\bi\s*(?:have|['’]ve\s+got|ve\s+got|got|suffer\s+from)\b|"
    r"\bi(?:['’]m|\s+am)\s+(?:(?:a\s+)?(?:diabetic|anemic|anaemic|asthmatic)|on\s+(?:hemo|haemo|peritoneal\s+)?dialys[ie]s)\b|"
    r"\bi\s+(?:do|go\s+to)\s+(?:hemo|haemo|peritoneal\s+)?dialys[ie]s\b|"
    r"\bmy\s+kidneys?\s+failed\b|"
    r"\bdiagnosed\s+with\b|\bmy\s+doctor\s+(?:said|says)\b|"
    + _AR_PRE
    + r"(?:عندي|عندى|اتشخصت|بعاني\s*من|"
      r"(?:انا|أنا)\s*مريض(?:ة|ه)?|"
      r"بغسل\s*(?:ال)?كل(?:[ىي]|و[ىي]|او[ىي])|"
      r"بعمل\s*غسيل\s*(?:ال)?كل(?:[ىي]|و[ىي]|او[ىي]))(?![\u0600-\u06ff])|"
    r"\b(?:3andy|3andi|3ndy|ba(?:gh|8)s[ei]l\s*k[ei]?l?a|ba3m[ei]l\s*(?:gh|8)as[ei]{1,2}l\s*k[ei]?l?a)\b)"
)

_NEGATED_BEFORE = re.compile(
    r"(?:\b(?:don['’]?t|do\s+not|doesn['’]?t|haven['’]?t|never|not|msh|mesh|mish|ma)\s*|"
    r"(?:^|(?<=[\s،,.;:!?()\-]))(?:مش|موش|ما|مفيش|ليس)\s*)$",
    re.IGNORECASE,
)
_QUESTION_BEFORE = re.compile(
    r"(?:\b(?:do|did|could|can|might|would|should|if)\s*|"
    r"(?:^|(?<=[\s،,.;:!?()\-]))(?:هل|لو)\s*)$",
    re.IGNORECASE,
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

#: Other conditions: (key, pattern, English label, Arabic label). Nutrition follows the first seven.
OTHER_CONDITIONS: tuple[tuple[str, str, str, str], ...] = (
    ("blood_pressure", r"high\s+blood\s+pressure|hypertension|\bblood\s+pressure\b|ضغط\s*(?:عالي|مرتفع)|\bالضغط\b|"
                       r"\bضغط\b|\bda8t\b|\bdaght\b", "high blood pressure", "الضغط"),
    ("diabetes", r"diabet(?:es|ic)|type\s*[12]\s*diabetes|سكر(?:ي)?\b|السكر|مرض\s*السكر|\bsokk?ar\b", "diabetes", "السكر"),
    (
        "kidney_failure",
        r"kidney\s+failure|renal\s+failure|kidneys?\s+failed|"
        r"end[\s-]+stage\s+(?:kidney|renal)\s+disease|stage\s*5\s*(?:kidney(?:\s+disease)?|renal(?:\s+disease)?|ckd)|\bes[kr]d\b|"
        r"(?:on\s+)?(?:hemo|haemo|peritoneal\s+)?dialys[ie]s|"
        r"(?:ال)?فشل\s*(?:(?:في|ف)\s*)?(?:ال)?كل(?:[ىي]|و[ىي])|"
        r"(?:ال)?قصور\s*(?:(?:في|ف)\s*)?(?:ال)?كل(?:[ىي]|و[ىي])|"
        r"(?:بغسل|بعمل\s*غسيل|(?:ال)?غسيل)\s*(?:ال)?كل(?:[ىي]|و[ىي]|او[ىي])|"
        r"fash[ae]?l\s+(?:k[aoe]?law[yi]|f(?:el|i\s*el)\s*k[ei]?l?a)|"
        r"(?:ba(?:gh|8)s[ei]l|(?:ba3m[ei]l\s*)?(?:gh|8)as[ei]{1,2}l)\s*k[ei]?l?a",
        "kidney failure",
        "الفشل الكلوي",
    ),
    (
        "liver_failure",
        r"liver\s+failure|(?:liver\s+)?cirrh?osis|"
        r"(?:ال)?فشل\s*(?:(?:في|ف)\s*)?(?:ال)?كبد(?:[ىي]|(?![\u0600-\u06ff]))|"
        r"(?:ال)?تلي+ف\s*(?:(?:في|ف)\s*)?(?:ال)?كبد(?:[ىي]|(?![\u0600-\u06ff]))|"
        r"(?:ال)?تشمع\s*(?:(?:في|ف)\s*)?(?:ال)?كبد(?:[ىي]|(?![\u0600-\u06ff]))|"
        r"fash[ae]?l\s+(?:k[ae]bd[yi]|f(?:el|i\s*el)\s*k[ae]bd)|"
        r"t[ae]?l[ae]?y+[ou]{1,2}f\s+(?:f(?:el|i\s*el)\s*k[ae]bd|k[ae]bd[yi])",
        "liver failure",
        "الفشل الكبدي",
    ),
    ("kidney", r"kidney\s+(?:disease|problem|issue)s?|\bckd\b|renal|الكلى|كلى|\bkela\b", "a kidney condition",
     "الكلى"),
    (
        "liver",
        r"liver\s+(?:disease|problem|issue)s?|fatty\s+liver|hepatitis|"
        r"(?<![\u0600-\u06ff])(?:ال)?كبد(?![\u0600-\u06ff])|فيروس\s*سي|\bkebd\b",
        "a liver condition",
        "الكبد",
    ),
    ("anemia", r"an(?:a)?emi[ac]|low\s+iron|iron\s+deficiency|أنيميا|انيميا|فقر\s*(?:ال)?دم|الحديد\s*(?:عندي\s*)?(?:واطي|قليل|ناقص)|"
               r"\banemia\b|\banimya\b", "anemia / low iron", "الأنيميا"),
    ("heart", r"heart\s+(?:disease|condition|problem)s?|القلب|\bal2alb\b", "a heart condition", "القلب"),
    ("asthma", r"asthma|ربو|حساسية\s*(?:على|في)?\s*الصدر|\brabw\b", "asthma", "الربو"),
)
FAILURE_CONDITIONS = ("kidney_failure", "liver_failure")
FAILURE_PAIR = {"kidney_failure": "kidney", "liver_failure": "liver"}
MILD_TO_FAILURE = {"kidney": "kidney_failure", "liver": "liver_failure"}
NUTRITION_CONDITIONS = ("blood_pressure", "diabetes", "kidney_failure", "liver_failure", "kidney", "liver", "anemia")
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
            prefix = text[:mine.start()]
            if _NEGATED_BEFORE.search(prefix) or _QUESTION_BEFORE.search(prefix):
                continue
            if mine.start() <= match.start() < mine.end():
                return True  # "I'm diabetic" / "I'm on dialysis": the claim names the condition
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


def _limit_question(key: str, language: str) -> str:
    if key == "kidney":
        if language == "ar":
            return "دكتورك حدّدلك كمية بروتين في اليوم؟ لو ده فشل كلوي أو غسيل كلى، قولّي."
        return "Did your doctor give you a daily protein limit? If it is kidney failure or dialysis, tell me."
    if key == "liver":
        if language == "ar":
            return "دكتورك حدّدلك كمية بروتين في اليوم؟ لو ده فشل كبدي أو تليف كبد، قولّي."
        return "Did your doctor give you a daily protein limit? If it is liver failure or cirrhosis, tell me."
    if language == "ar":
        return "دكتورك حدّدلك كمية بروتين في اليوم؟"
    return "Did your doctor give you a daily protein limit?"


def _failure_limit_question(language: str) -> str:
    if language == "ar":
        return "دكتورك حدّدلك كام جرام بروتين في اليوم؟ لو لسه معندكش رقم، قولّي."
    return "What daily protein amount (in grams) did your doctor give you? If you don't have a number yet, tell me."


def _failure_no_number_reply(language: str) -> str:
    if language == "ar":
        return ("تمام. MAYOS مش هيحددلك هدف بروتين ولا وجبات مخططة غير لما تجيب رقم البروتين اليومي من دكتورك. "
                "اسأل دكتورك أو أخصائي التغذية، وابعتلي الرقم هنا في أي وقت.")
    return ("Okay. MAYOS won't set protein targets or planned meals until you have your doctor's daily protein number. "
            "Please speak with your doctor or dietitian, and send the number here any time.")


def _failure_per_kilo_reply(language: str) -> str:
    if language == "ar":
        return "ابعتلي إجمالي جرامات البروتين في اليوم من دكتورك، مش بالجرام لكل كيلو."
    return "Please send the total grams of protein a day from your doctor, not grams per kilo."


def _failure_per_meal_reply(language: str) -> str:
    if language == "ar":
        return "ابعتلي إجمالي جرامات البروتين في اليوم من دكتورك، مش بالجرام في الوجبة."
    return "Please send your doctor's total daily protein number in grams, not grams per meal."


def _failure_unclear_number_reply(language: str) -> str:
    if language == "ar":
        return "ابعتلي رقم واحد بس لكمية البروتين اليومية بالجرام من دكتورك."
    return "Please send the one daily protein number in grams from your doctor."


def _failure_range_reply(language: str) -> str:
    if language == "ar":
        return "ابعتلي رقم واحد بس لكمية البروتين اليومية بالجرام، مش مدى من رقمين."
    return "Please send one daily protein number in grams, not a range."


def _failure_out_of_range_reply(language: str) -> str:
    if language == "ar":
        return "ابعتلي رقم البروتين اليومي من دكتورك بالجرام (بين 10 و300)."
    return "Please send your doctor's daily protein number in grams (between 10 and 300)."


def _limit_value_question(language: str) -> str:
    if language == "ar":
        return "كام جرام بروتين في اليوم؟ اكتب الرقم بس."
    return "How many grams of protein a day? Just the number."


def _saved_reply(key: str, language: str) -> str:
    label = _other_label(key, language)
    if key in FAILURE_CONDITIONS:
        return f"حفظت {label}." if language == "ar" else f"Saved {label}."
    if key in NUTRITION_CONDITIONS:
        return (f"حفظت {label}، وخطة الأكل هتمشي على حدود دكتورك." if language == "ar"
                else f"Saved {label}. Your Nutrition plan follows your doctor's limits.")
    return f"حفظت {label}." if language == "ar" else f"Saved {label}."


def _not_saved_reply(key: str, language: str) -> str:
    if key in FAILURE_CONDITIONS:
        if language == "ar":
            return ("تمام، مش هحفظها. " + safety_reply("ar")
                    + " اسأل دكتورك عن كمية البروتين قبل ما تمشي على أي خطة أكل.")
        return ("Okay, I won't save it. " + safety_reply("en")
                + " Ask your doctor about protein before following any plan.")
    return ("تمام، مش هحفظها. " + safety_reply("ar")) if language == "ar" else (
        "Okay, I won't save it. " + safety_reply("en"))


_ALL_NUMBERS_RE = re.compile(r"\d+(?:[.,]\d+)?")
_RANGE_RE = re.compile(
    r"(?:"
    r"\d+(?:[.,]\d+)?\s*(?:-|–|—|\bto\b|\bor\b|لـ?|ل|إلى|الى|أو|او)\s*\d+(?:[.,]\d+)?|"
    r"\bbetween\s+\d+(?:[.,]\d+)?(?:\s*(?:g|gm|gms|gram|grams))?\s+and\s+\d+(?:[.,]\d+)?|"
    r"(?:ما\s*)?بين\s+\d+(?:[.,]\d+)?(?:\s*(?:جرام|جم|غرام))?\s*و\s*\d+(?:[.,]\d+)?"
    r")",
    re.IGNORECASE,
)
_CEILING_BEFORE_NUMBER_RE = re.compile(
    r"(?:"
    r"\b(?:no\s+more\s+than|not\s+more\s+than|never\s+more\s+than|at\s+most|max(?:imum)?|"
    r"(?:don['’]?t|do\s+not|never)\s+(?:go\s+over|exceed)|"
    r"(?:shouldn['’]?t|should\s+not|can['’]?t|cannot|mustn['’]?t|must\s+not)\s+(?:go\s+over|exceed)|"
    r"(?:not|never)\s+over)\b"
    r"|(?:^|(?<=[\s،,.;:!?()\-]))(?:"
    r"مش\s*[أا]ك[تث]ر\s*من|"
    r"(?:ما\s*|م|لا\s*)?[يت]?زيدش\s*عن|لا\s*[يت]زيد\s*عن|"
    r"بالك[تث]ير|"
    r"ب?حد\s*[أا]قصى"
    r")(?![\u0600-\u06ff])"
    r")(?=\s+(?:(?:about|around|roughly|تقريبا|تقريبًا|حوالي)\s+)?\d)",
    re.IGNORECASE,
)
_PROTEIN_GRAM_NUMBER_RE = re.compile(
    r"(?:(\d+(?:[.,]\d+)?)\s*(?:g|gm|gms|gram|grams|جرام|جم|غرام)\s*(?:of\s+)?(?:protein|بروتين|بروتيين)|"
    r"(?:protein|بروتين|بروتيين)\s*(?:is|of|at|:|حوالي|بـ)?\s*(\d+(?:[.,]\d+)?)\s*(?:g|gm|gms|gram|grams|جرام|جم|غرام)?)",
    re.IGNORECASE,
)
_PER_KILO_RE = re.compile(
    r"(?:per\s*(?:kg|kilo|kilogram)|/\s*kg\b|لكل\s*كيلو|في\s*الكيلو|ف\s*الكيلو|على\s*الكيلو)",
    re.IGNORECASE,
)
_PER_MEAL_RE = re.compile(
    r"(?:per\s*meal|a\s*meal|each\s*meal|every\s*meal|/\s*meal\b|"
    r"في\s*الوجب[ةه]|ف\s*الوجب[ةه]|لكل\s*وجب[ةه]|كل\s*وجب[ةه])",
    re.IGNORECASE,
)
_PROTEIN_WORD_RE = re.compile(r"\bprotein\b|بروتين|بروتيين", re.IGNORECASE)
_DOCTOR_WORD_RE = re.compile(
    r"\b(?:doctor|dr\.?|doc|nephrologist|hepatologist|dietitian|dietician|nutritionist|physician)\b|"
    r"دكتور(?:ي|ة|تي)?|الدكتور(?:ة)?|طبيب|الطبيب|أخصائي|اخصائي",
    re.IGNORECASE,
)
_DOCTOR_OR_PRONOUN_SAID_RE = re.compile(
    r"(?:\b(?:(?:my|the)\s+)?(?:doctor|dr\.?|doc|nephrologist|hepatologist|dietitian|dietician|nutritionist|physician|he|she)\s+"
    r"(?:said|says|told\s+me|gave\s+me|recommended|set|wants)\b|"
    r"(?:الدكتور(?:ة)?|دكتور(?:ي|ة|تي)?|هو|هي)\s*(?:قال(?:ي|لي|تلي)?|قالي|حدّد(?:لي)?|حدد(?:لي)?))",
    re.IGNORECASE,
)
_LIMIT_WORD_RE = re.compile(
    r"\b(?:my\s+(?:daily\s+)?(?:protein\s+)?(?:limit|cap)|"
    r"limit\s+(?:is|of|to)|capped\s+at|protein\s+(?:limit|cap))\b|"
    r"حد(?:ي|\s+البروتين|\s+أقصى|\s+اقصى)|الحد\s+(?:بتاعي|الأقصى|الاقصى|اليومي)|"
    r"مسموح(?:لي|\s*لي)|المسموح\s*لي",
    re.IGNORECASE,
)
_QUESTION_RE = re.compile(
    r"[?؟]|^\s*(?:is|are|can|could|should|would|will|do|does|what|how|why|"
    r"هل|ايه|إيه|كام|كم|ينفع|ممكن)\b",
    re.IGNORECASE,
)
_NEGATED_OR_JUDGED_RE = re.compile(
    r"(?:\b(?:don['’]?t|do\s+not|doesn['’]?t|not|never|no\s+more\s+than|at\s+least|at\s+most|"
    r"too\s+much|too\s+high|too\s+low|too\s+little|more\s+than|less\s+than|over|under|avoid|stop)\b|"
    r"(?:^|(?<=[\s،,.;:!?()\-]))(?:مش|موش|لا|كتير|كثير|قليل|أكتر\s*من|اكتر\s*من|أقل\s*من|اقل\s*من|على\s*الأقل|علي\s*الأقل|بلاش)(?![\u0600-\u06ff]))",
    re.IGNORECASE,
)
_NO_NUMBER_YET_RE = re.compile(
    r"^\s*(?:no|nope|not\s+yet|none|nothing|don['’]?t\s+(?:have|know)|i\s+don['’]?t\s+(?:have|know)|"
    r"haven['’]?t\s+(?:asked|got)|not\s+sure|idk|"
    r"لأ|لا|لسه|لسا|معرفش|ما\s*عرفش|معنديش|ما\s*عنديش|مش\s*عارف|مقالش|محددش|مفيش)(?:\b|$|[.!؟،,\s])",
    re.IGNORECASE,
)
_GRAMS_ONLY_RE = re.compile(
    r"^\s*(?:around|about|roughly|maybe|between|تقريبا|تقريبًا|حوالي|من|(?:ما\s*)?بين)?\s*"
    r"\d+(?:[.,]\d+)?(?:\s*(?:-|–|—|\bto\b|\bor\b|\band\b|لـ?|ل|إلى|الى|أو|او|و)\s*\d+(?:[.,]\d+)?)?\s*"
    r"(?:g|gm|gms|gram|grams|جرام|جم|غرام)?"
    r"(?:\s*(?:a\s+day|per\s+day|daily|/\s*day|في\s+اليوم|ف\s+اليوم|يوميا|يوميًا))?\s*[.!]?\s*$",
    re.IGNORECASE,
)
_FOOD_OR_WORKOUT_LOG_RE = re.compile(
    r"\b(?:ate|eaten|drank|had|trained|lifted|ran|walked|"
    r"breakfast|lunch|dinner|snack|meal|chicken|beef|meat|fish|tuna|eggs?|rice|oats|shake|whey|scoops?|milk|yogurt|cheese)\b|"
    r"\b(?:has|have)\s+(?:about\s+|around\s+)?\d|"
    r"أكلت|اكلت|شربت|اتمرنت|فطار(?:ي)?|غدا(?:يا|ئي)?|عشا(?:يا|ئي)?|سناك|وجب(?:ة|ه|تي)|"
    r"فراخ|دجاج|لحم(?:ة|ه)?|سمك|تونة|تونه|بيض|شيك|سكوب|فيه|فيها",
    re.IGNORECASE,
)
_BARE_UPGRADE_NEGATED_RE = re.compile(
    r"(?:\b(?:not|don['’]?t|doesn['’]?t|isn['’]?t|never|no\s+(?:kidney|renal|liver|dialys|cirrh))\b|"
    r"(?:^|(?<=[\s،,.;:!?()\-]))(?:مش|موش|معنديش|ما\s*عنديش|مبغسلش|مفيش)(?![\u0600-\u06ff]))",
    re.IGNORECASE,
)
_BARE_LIVER_UPGRADE_RE = re.compile(
    r"(?:^|(?<=[\s،,.;:!?()\-]))(?:ال)?(?:تلي+ف|تشمع)(?![\u0600-\u06ff])",
    re.IGNORECASE,
)


def _extract_single_number(normalized: str, numbers: list[str]) -> tuple[str, int | None]:
    if len(numbers) >= 2:
        if _RANGE_RE.search(normalized):
            return "range", None
        protein_nums = [m.group(1) or m.group(2) for m in _PROTEIN_GRAM_NUMBER_RE.finditer(normalized)]
        if len(protein_nums) == 1:
            numbers = protein_nums
        else:
            return "range", None
    grams = int(round(float(numbers[0].replace(",", "."))))
    if not 10 <= grams <= 300:
        return "out_of_range", None
    return "ok", grams


def _parse_failure_protein(
    query: str, *, answering_question: bool, already_saved: bool = False
) -> tuple[str, int | None]:
    raw = str(query or "").strip()
    if not raw or len(raw) > 300:
        return "not_an_answer", None
    normalized = raw.translate(_ARABIC_DIGITS)
    numbers = _ALL_NUMBERS_RE.findall(normalized)
    if answering_question and not numbers and _NO_NUMBER_YET_RE.search(normalized):
        return "no_number_yet", None
    if not numbers:
        return "not_an_answer", None
    if _QUESTION_RE.search(normalized):
        return "not_an_answer", None
    cleaned = _CEILING_BEFORE_NUMBER_RE.sub("", normalized)
    if answering_question:
        if _PER_KILO_RE.search(normalized):
            return "per_kilo", None
        if _PER_MEAL_RE.search(normalized):
            return "per_meal", None
        if _FOOD_OR_WORKOUT_LOG_RE.search(normalized):
            return "not_an_answer", None
        is_grams_answer = bool(_GRAMS_ONLY_RE.fullmatch(cleaned.strip()))
        names_protein = bool(_PROTEIN_WORD_RE.search(normalized))
        doctor_said = bool(_DOCTOR_OR_PRONOUN_SAID_RE.search(normalized))
        if not (is_grams_answer or names_protein or doctor_said):
            return "not_an_answer", None
        if _NEGATED_OR_JUDGED_RE.search(cleaned):
            return "unclear_number", None
        return _extract_single_number(normalized, numbers)

    # Later message (not directly answering our question).
    has_doctor = bool(_DOCTOR_WORD_RE.search(normalized))
    has_limit = bool(_LIMIT_WORD_RE.search(normalized))
    has_protein = bool(_PROTEIN_WORD_RE.search(normalized))
    if not has_protein:
        # While the number is still missing, a short message naming the doctor and one number
        # without the word "protein" asks again instead of silently ignoring or saving.
        if (not already_saved and has_doctor and len(normalized) <= 80
                and len(numbers) == 1 and not _FOOD_OR_WORKOUT_LOG_RE.search(normalized)
                and not _NEGATED_OR_JUDGED_RE.search(cleaned)):
            return "ask_again", None
        return "not_an_answer", None
    if already_saved:
        if not has_doctor:
            return "not_an_answer", None
    else:
        if not (has_doctor or has_limit):
            return "not_an_answer", None
    if _PER_KILO_RE.search(normalized):
        return "per_kilo", None
    if _PER_MEAL_RE.search(normalized):
        return "per_meal", None
    if _FOOD_OR_WORKOUT_LOG_RE.search(normalized):
        return "not_an_answer", None
    if _NEGATED_OR_JUDGED_RE.search(cleaned):
        return "unclear_number", None
    return _extract_single_number(normalized, numbers)


def _bare_failure_upgrade(mild_key: str, query: str) -> str | None:
    """Detect a short bare answer naming kidney/liver failure during the mild limit follow-up."""
    text = str(query or "").strip()
    if not text or len(text) > 80:
        return None
    if _QUESTION_RE.search(text) or _BARE_UPGRADE_NEGATED_RE.search(text):
        return None
    failure_key = MILD_TO_FAILURE.get(mild_key)
    if failure_key is None:
        return None
    for key, pattern, *_rest in _OTHER_RES:
        if key == failure_key and pattern.search(text):
            return failure_key
    if failure_key == "liver_failure" and _BARE_LIVER_UPGRADE_RE.search(text):
        return failure_key
    return None


def _failure_saved_number_reply(grams: int, language: str) -> str:
    if language == "ar":
        return f"تمام، هخلي البروتين {grams} جرام في اليوم بالظبط زي دكتورك."
    return f"Got it: your protein stays at {grams} g a day, as your doctor said."


def _save_failure_number(ledger: Any, keys: list[str], grams: int, language: str) -> dict[str, Any]:
    for key in keys:
        ledger.upsert_health_condition(key, status="saved", step=None, offer_id=None, doctor_protein_g=grams)
    return {
        "content": _failure_saved_number_reply(grams, language),
        "reply_actions": [],
        "nutrition_changed": True,
    }


def _offer(ledger: Any, key: str, language: str, *, step: str | None, text: str,
           yes_en: str = "Yes, save it", yes_ar: str = "أيوه، احفظها") -> dict[str, Any]:
    offer_id = uuid.uuid4().hex
    ledger.upsert_health_condition(key, offer_id=offer_id, language=language, step=step)
    return {"content": text, "reply_actions": yes_no_actions(
        offer_id, offer_kind=OFFER_KIND, yes_en=yes_en, yes_ar=yes_ar, no_en="No", no_ar="لأ")}


def _pending(ledger: Any) -> dict[str, Any] | None:
    rows = [row for row in ledger.list_health_conditions(saved_only=False)
            if row.get("offer_id") or row.get("step") in ("limit_value", "failure_limit")]
    return max(rows, key=lambda row: str(row.get("updated_at") or "")) if rows else None


def _saved_failure_keys(ledger: Any) -> list[str]:
    return [
        row["condition"]
        for row in ledger.list_health_conditions()
        if row["condition"] in FAILURE_CONDITIONS
    ]


def _set_failure_limit_step(ledger: Any, keys: list[str], language: str) -> None:
    for key in keys:
        ledger.upsert_health_condition(key, step="failure_limit", offer_id=None, language=language)


def _clear_failure_limit_step(ledger: Any, keys: list[str]) -> None:
    for key in keys:
        ledger.upsert_health_condition(key, step=None, offer_id=None)


def _answer_pending(ledger: Any, row: dict[str, Any], query: str) -> dict[str, Any] | None:
    key, language = row["condition"], _lang(row.get("language"))
    if key in LIMIT_CONDITIONS and row.get("step") in ("limit", "limit_value"):
        upgrade_key = _bare_failure_upgrade(key, query)
        if upgrade_key is not None:
            ledger.upsert_health_condition(key, step=None, offer_id=None)
            return _offer(ledger, upgrade_key, language, step=None, text=_consent_question(upgrade_key, language))
    if row.get("step") == "failure_limit":
        failure_keys = list(dict.fromkeys([key, *_saved_failure_keys(ledger)]))
        outcome, grams = _parse_failure_protein(query, answering_question=True)
        if outcome == "no_number_yet":
            _clear_failure_limit_step(ledger, failure_keys)
            return {"content": _failure_no_number_reply(language), "reply_actions": []}
        if outcome == "per_kilo":
            return {"content": _failure_per_kilo_reply(language), "reply_actions": []}
        if outcome == "per_meal":
            return {"content": _failure_per_meal_reply(language), "reply_actions": []}
        if outcome == "unclear_number":
            return {"content": _failure_unclear_number_reply(language), "reply_actions": []}
        if outcome == "range":
            return {"content": _failure_range_reply(language), "reply_actions": []}
        if outcome == "out_of_range":
            return {"content": _failure_out_of_range_reply(language), "reply_actions": []}
        if outcome == "ok" and grams is not None:
            return _save_failure_number(ledger, failure_keys, grams, language)
        _clear_failure_limit_step(ledger, failure_keys)
        return None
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
        return {"content": _not_saved_reply(key, language), "reply_actions": []}
    if key in FAILURE_CONDITIONS:
        mild_key = FAILURE_PAIR[key]
        mild_row = ledger.get_health_condition(mild_key)
        carried = (
            int(mild_row["doctor_protein_g"])
            if mild_row and mild_row.get("status") == "saved" and mild_row.get("doctor_protein_g")
            else None
        )
        if mild_row is not None:
            ledger.delete_health_condition(mild_key)
        saved = _saved_reply(key, language)
        if carried is not None:
            ledger.upsert_health_condition(key, status="saved", offer_id=None, step=None, doctor_protein_g=carried)
            return {
                "content": f"{saved} {_failure_saved_number_reply(carried, language)}",
                "reply_actions": [],
                "nutrition_changed": True,
            }
        ledger.upsert_health_condition(key, status="saved", offer_id=None, step="failure_limit")
        return {
            "content": f"{saved}\n\n{_failure_limit_question(language)}",
            "reply_actions": [],
            "nutrition_changed": True,
        }
    ledger.upsert_health_condition(key, status="saved", offer_id=None, step=None)
    saved = _saved_reply(key, language)
    if key in LIMIT_CONDITIONS:
        follow = _offer(ledger, key, language, step="limit", text=f"{saved}\n\n{_limit_question(key, language)}",
                        yes_en="Yes", yes_ar="أيوه")
        return {**follow, "nutrition_changed": True}
    return {"content": saved, "reply_actions": [], "nutrition_changed": key in NUTRITION_CONDITIONS}


def _answer_later_failure_protein(ledger: Any, query: str, language: str) -> dict[str, Any] | None:
    saved_failures = [
        row for row in ledger.list_health_conditions()
        if row["condition"] in FAILURE_CONDITIONS
    ]
    if not saved_failures:
        return None
    failure_keys = [row["condition"] for row in saved_failures]
    already_saved = any(bool(row.get("doctor_protein_g")) for row in saved_failures)
    outcome, grams = _parse_failure_protein(query, answering_question=False, already_saved=already_saved)
    if outcome == "not_an_answer":
        return None
    if outcome == "ask_again":
        _set_failure_limit_step(ledger, failure_keys, language)
        return {"content": _failure_limit_question(language), "reply_actions": []}
    if outcome == "per_kilo":
        _set_failure_limit_step(ledger, failure_keys, language)
        return {"content": _failure_per_kilo_reply(language), "reply_actions": []}
    if outcome == "per_meal":
        _set_failure_limit_step(ledger, failure_keys, language)
        return {"content": _failure_per_meal_reply(language), "reply_actions": []}
    if outcome == "unclear_number":
        _set_failure_limit_step(ledger, failure_keys, language)
        return {"content": _failure_unclear_number_reply(language), "reply_actions": []}
    if outcome == "range":
        _set_failure_limit_step(ledger, failure_keys, language)
        return {"content": _failure_range_reply(language), "reply_actions": []}
    if outcome == "out_of_range":
        _set_failure_limit_step(ledger, failure_keys, language)
        return {"content": _failure_out_of_range_reply(language), "reply_actions": []}
    if outcome == "ok" and grams is not None:
        return _save_failure_number(ledger, failure_keys, grams, language)
    return None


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
    later_number = _answer_later_failure_protein(ledger, query, lang)
    if later_number is not None:
        return later_number
    found = detect(query)
    if found is None:
        return None
    kind, key = found
    if kind == "joint":
        return _start_joint(db, ledger, key, lang, player_account_id)
    if key in MILD_TO_FAILURE:
        failure_existing = ledger.get_health_condition(MILD_TO_FAILURE[key])
        if failure_existing and failure_existing.get("status") == "saved":
            return {"content": safety_reply(lang), "reply_actions": []}
    existing = ledger.get_health_condition(key)
    if existing and existing.get("status") == "saved":
        return {"content": safety_reply(lang), "reply_actions": []}
    return _offer(ledger, key, lang, step=None, text=_consent_question(key, lang))


def safety_lines(ledger: Any) -> list[str]:
    """Saved conditions for the Player card's Safety section."""
    lines = []
    for row in ledger.list_health_conditions():
        key = row["condition"]
        label = _other_label(key, "en")
        if row.get("doctor_protein_g"):
            extra = f"; doctor's protein limit {row['doctor_protein_g']} g/day"
        elif key in FAILURE_CONDITIONS:
            extra = "; no doctor's protein number yet: never state or suggest a protein amount"
        else:
            extra = ""
        lines.append(f"- health condition (saved by the Player): {label}{extra}; train with the doctor's OK, "
                     "never give medical advice or doses")
    return lines
