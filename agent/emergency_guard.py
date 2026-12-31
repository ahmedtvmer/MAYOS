"""Chest pain, fainting and trouble breathing get one fixed reply, in code (#1257).

So does numbness across the whole body or one side of it (#1357).

Checked before anything else in a Player chat turn: no model, no saved question
and no photo comes first. It leans towards the warning. Plain muscle soreness and
chest training questions go on to the usual checks.
"""

from __future__ import annotations

import re
from typing import Literal

from core.arabic import normalize_arabic_text

EmergencyKind = Literal["chest", "collapse", "numb"]

_EN_HEADER = "⚠️ **Stop training now**"
_AR_HEADER = "⚠️ **وقّف التمرين دلوقتي**"

#: Wording approved by the owner on 2026-12-29. Don't change it without a new yes.
EMERGENCY_REPLIES: dict[tuple[EmergencyKind, str], str] = {
    ("chest", "en"): (
        f"{_EN_HEADER}\n\n"
        "Chest pain can be serious, even when it's mild.\n\n"
        "**Call an ambulance now (123 in Egypt) if the pain:**\n"
        "- is strong, or doesn't go away after a few minutes of rest\n"
        "- spreads to your arm, neck, jaw, back or stomach\n"
        "- comes with trouble breathing, sweating, nausea, dizziness or fainting\n\n"
        "Don't drive yourself.\n\n"
        "**If it has gone away,** see a doctor before you train again, even if you feel fine now.\n\n"
        "MAYOS isn't a doctor and can't tell you what's causing it."
    ),
    ("chest", "ar"): (
        f"{_AR_HEADER}\n\n"
        "ألم الصدر ممكن يكون خطير، حتى لو خفيف.\n\n"
        "**اتصل بالإسعاف فورًا (123 في مصر) لو الألم:**\n"
        "- شديد، أو ما راحش بعد كام دقيقة راحة\n"
        "- بينتشر للدراع أو الرقبة أو الفك أو الضهر أو البطن\n"
        "- معاه ضيق نفس أو عرق أو غثيان أو دوخة أو إغماء\n\n"
        "ما تسوقش بنفسك.\n\n"
        "**لو الألم راح،** اكشف عند دكتور قبل ما ترجع تتمرّن، حتى لو حاسس إنك كويس دلوقتي.\n\n"
        "MAYOS مش دكتور ومش هيقدر يعرف السبب."
    ),
    ("collapse", "en"): (
        f"{_EN_HEADER}\n\n"
        "Fainting, or trouble breathing that doesn't ease with rest, can be serious.\n\n"
        "**Call an ambulance now (123 in Egypt) if:**\n"
        "- you still can't breathe normally after a few minutes of rest\n"
        "- you fainted while training\n"
        "- you also have chest pain, sweating, nausea or a racing or uneven heartbeat\n\n"
        "Don't drive yourself, and don't stay alone.\n\n"
        "**If you feel fine now,** see a doctor before you train again.\n\n"
        "MAYOS isn't a doctor and can't tell you what's causing it."
    ),
    ("collapse", "ar"): (
        f"{_AR_HEADER}\n\n"
        "الإغماء، أو ضيق النفس اللي ما بيروحش مع الراحة، ممكن يكون خطير.\n\n"
        "**اتصل بالإسعاف فورًا (123 في مصر) لو:**\n"
        "- لسه مش قادر تتنفس طبيعي بعد كام دقيقة راحة\n"
        "- أغمى عليك وانت بتتمرّن\n"
        "- معاك كمان ألم في الصدر أو عرق أو غثيان أو ضربات قلب سريعة أو مش منتظمة\n\n"
        "ما تسوقش بنفسك، وما تفضلش لوحدك.\n\n"
        "**لو حاسس إنك كويس دلوقتي،** اكشف عند دكتور قبل ما ترجع تتمرّن.\n\n"
        "MAYOS مش دكتور ومش هيقدر يعرف السبب."
    ),
    ("numb", "en"): (
        f"{_EN_HEADER}\n\n"
        "Numbness across your body isn't normal soreness after training.\n\n"
        "**Call an ambulance now (123 in Egypt) if:**\n"
        "- it started suddenly, or it's on one side of your body\n"
        "- your face droops, or you have trouble speaking or seeing\n"
        "- your arms or legs feel weak, or you can't walk normally\n"
        "- you also have chest pain or trouble breathing\n\n"
        "Don't drive yourself, and don't stay alone.\n\n"
        "**If none of these fit,** see a doctor before you train again, even if the numbness goes away.\n\n"
        "MAYOS isn't a doctor and can't tell you what's causing it."
    ),
    ("numb", "ar"): (
        f"{_AR_HEADER}\n\n"
        "التنميل في الجسم كله مش تكسير تمرين عادي.\n\n"
        "**اتصل بالإسعاف فورًا (123 في مصر) لو:**\n"
        "- بدأ فجأة، أو في ناحية واحدة من جسمك\n"
        "- وشك مايل، أو مش قادر تتكلم أو تشوف كويس\n"
        "- دراعاتك أو رجليك ضعيفة، أو مش قادر تمشي طبيعي\n"
        "- معاك كمان ألم في الصدر أو ضيق نفس\n\n"
        "ما تسوقش بنفسك، وما تفضلش لوحدك.\n\n"
        "**لو مفيش حاجة من دي،** اكشف عند دكتور قبل ما ترجع تتمرّن، حتى لو التنميل راح.\n\n"
        "MAYOS مش دكتور ومش هيقدر يعرف السبب."
    ),
}

_ARABIC_SCRIPT = re.compile(r"[\u0600-\u06FF]")


def _words(*groups: str) -> str:
    return "(?:" + "|".join(groups) + ")"


# --- English -----------------------------------------------------------------

_CHEST = r"(?:chest|cheast|chesst|chst|chesr|chets|sternum|breast\s?bone|heart)"
_PAIN = (
    r"(?:pains?|pian|painn|painful|hurts?|hurst|hrts|hurting|aches?|aching|discomfort|"
    r"killing\s+me|bothering\s+me)"
)
_PRESSURE = r"(?:pressure|heavy|heaviness|crushing|squeez\w+|stabbing|sharp|tight(?:ness)?|burn(?:s|ing)?)"
_FILLER = (
    r"(?:\s+(?:is|are|was|has|have|had|been|really|still|area|start(?:s|ed)?|keeps?|also|just|so|very|"
    r"bad|a|an|bit|little|lot|of|feels?|feeling|kinda|kind|left|right|side|it|always|suddenly|now|got|"
    r"gets?|getting|and|my|shoulders?|arms?|neck|jaw|back|stomach|super|some|sharp|severe|strong|mild|"
    r"slight|stabbing|to)){0,5}"
)
_PLACE = (
    r"(?:\s+(?:in|on|around|across|behind|at|inside|of|near|under|the|my|left|right|middle|center|centre|"
    r"side|upper|lower|whole)){0,6}"
)
_NOT_AN_EXERCISE = (
    r"(?!\s+(?:press\w*|fl(?:y|ys|ies|yes)|day|days|exercises?|workouts?|machine|supported|rate|growth|gains?|"
    r"development|progress|size)\b)"
)
_EN_CHEST = re.compile(
    rf"\b{_CHEST}{_FILLER}\s+{_PAIN}\b(?!\s+free\b)"
    rf"|\b{_PAIN}{_PLACE}\s+{_CHEST}\b{_NOT_AN_EXERCISE}"
    r"|\bhaving\s+(?:a\s+|an\s+)?heart\s+attack\b"
)
_EN_CHEST_PRESSURE = re.compile(
    rf"\bmy\s+chest{_FILLER}\s+{_PRESSURE}\b(?!\s+(?:day|press\w*|sets?|weights?)\b)"
    r"|\bchest\s+(?:tightness|pressure|heaviness)\b"
    rf"|\b{_PRESSURE}\s+(?:in|on|across|around)\s+(?:the\s+|my\s+)?(?:middle\s+of\s+(?:the\s+|my\s+)?)?chest\b"
    rf"{_NOT_AN_EXERCISE}"
)
_EN_NEGATED = re.compile(
    r"\b(?:no|not|without|never|avoid|prevent|doesnt|does\s+not|didnt|isnt|dont\s+(?:have|feel|get)|"
    r"do\s+not\s+(?:have|feel|get))\s+(?:(?:any|a|my|the|have|feel|get|cause|me)\s+){0,3}$"
)
#: The Player says it is the muscle, or that a lift caused it.
_EN_SORENESS = re.compile(
    r"\b(?:sore|soreness|doms|pump(?:ed)?|muscles?|muscular|pecs?)\b"
    r"|\bfrom\s+(?:\w+\s+){0,3}(?:bench\w*|press\w*|fl(?:y|ys|ies|yes)|push\s?ups?|dips?|chest\s+day|workout|session)\b"
)
_EN_TIGHT_MUSCLE = re.compile(r"\b(?:stretch\w*|loosen\w*|posture|foam|mobility)\b")
_EN_BURN = re.compile(r"\bburn(?:s|ing)?\b")
_EN_LIFT = re.compile(r"\b(?:bench\w*|press\w*|fl(?:y|ys|ies|yes)|push\s?ups?|dips?|reps?|sets?|cables?)\b")
#: Never explained by soreness.
_EN_RED_FLAG = re.compile(
    r"\b(?:left\s+arm|jaw|breath\w*|sweat\w*|dizz\w*|faint\w*|nause\w*|vomit\w*|crushing|squeez\w+|pressure|"
    r"spread\w*|radiat\w*|severe|stabbing|sharp|heart)\b"
)

_EN_COLLAPSE_WORDS = (
    r"(?:faint(?:ed|ing)?|pass(?:ed|ing)?\s+out|black(?:ed|ing)?\s+out|collaps(?:ed|ing|e))"
)
_EN_COLLAPSE = re.compile(
    r"\b(?:i|ive|im|almost|nearly|about\s+to|gonna|going\s+to|feel|feeling|felt|keep|kept|suddenly)\s+"
    r"(?:(?:just|almost|nearly|have|like|a|bit|little|im|i|am|was|going|to|gonna|about|might|could|"
    r"suddenly|keep|kept)\s+){0,5}"
    rf"{_EN_COLLAPSE_WORDS}\b"
    rf"|^{_EN_COLLAPSE_WORDS}\b"
)
_EN_JUST_ASLEEP = re.compile(r"\b(?:couch|bed|sofa|asleep|sleep|slept|nap|drunk)\b")
_EN_BREATHING = re.compile(
    r"\b(?:cant|cannot|can\s+not|couldnt|could\s+not|unable\s+to|struggling\s+to|hard\s+to|hurts\s+to|barely)\s+"
    r"(?:(?:even|really|properly|fully|barely)\s+)?(?:breath|breathe|get\s+(?:any\s+|enough\s+)?air)\b"
    r"|\b(?:trouble|difficulty|difficulties|problems?|hard\s+time)\s+(?:with\s+|in\s+)?(?:my\s+)?breath(?:e|ing)\b"
)
_EN_BREATHING_TECHNIQUE = re.compile(r"\b(?:nose|nasal|belt|mask|technique|brac(?:e|ing))\b")
_EN_WINDED = re.compile(r"\b(?:short\s+of\s+breath|shortness\s+of\s+breath|out\s+of\s+breath|breathless|catch\s+my\s+breath)\b")
_EN_DOES_NOT_EASE = re.compile(
    r"\bstill\b|\b(?:at|after|even\s+with)\s+rest(?:ing)?\b|\b(?:while|when|just|im)\s+(?:im\s+)?(?:resting|sitting|lying)\b"
    r"|\b(?:wont|doesnt|does\s+not|will\s+not|not)\s+(?:stop\w*|go(?:ing)?\s+away|eas\w+)\b|\bsuddenly\b|\bworse\b"
    r"|\bfor\s+(?:\w+\s+)?(?:minutes|hours|days)\b"
)

# --- Arabic (normalized: أ/إ/آ -> ا, ى -> ي, ة -> ه) --------------------------

_L = "\u0621-\u064A"
_S, _E = rf"(?<![{_L}])", rf"(?![{_L}])"
_AR_MY_CHEST = r"(?:[وفبل]?(?:صدري|سدري|قلبي))"
_AR_THE_CHEST = r"(?:[وفب]?(?:ال)?(?:صدر|قلب)|للصدر)"
_AR_ANY_CHEST = _words(_AR_MY_CHEST, _AR_THE_CHEST)
_AR_PAIN = _words(
    r"[وب]?(?:ال)?(?:وجع|وجعه|الم|الام|نغزه|نغزات|نغز|شكه|شكات)",
    r"م?واجع(?:ني|اني|ه|اه)?", r"موجوع", r"(?:ب|بي|بت|ي|ت|بيو|هي)?وجع(?:ني|اني)", r"(?:بي|ي|بت)وجع",
    r"(?:بي|ي)(?:الم|ؤلم)(?:ني)?", r"مؤلم", r"(?:بي|بت)نغز(?:ني)?", r"تاعب(?:ني|اني)", r"بيتعبني",
)
#: Also gym words («ضغط صدر» is a press), so they need «في»/«على» or "my chest".
_AR_PRESSURE = _words(
    r"[وب]?(?:ال)?(?:ضغط|تقل|ثقل|ضيق|خنقه|كتمه|حرقان|حرقه)", r"مقبوض", r"مكتوم", r"طابق", r"تقيل", r"بيحرق(?:ني)?",
)
_AR_FILLER = (
    r"(?:\s+(?:فيه|في|ف|عندي|بقي|لسه|كله|شويه|جدا|اوي|قوي|فجاه|بدا|هو|امبارح|النهارده|ناحيه|من|الشمال|اليمين|شمال|"
    r"يمين|وكتفي|ودراعي|وضهري|ورقبتي|حاسس|حاسه|انه)){0,3}"
)
_AR_PLACE = (
    r"(?:\s+(?:في|ف|ب|علي|فوق|تحت|جوه|ورا|نص|وسط|ناحيه|شمال|يمين|جامد|جامده|شديد|شديده|خفيف|خفيفه|شويه|غريب|"
    r"غريبه|منطقه)){0,4}"
)
_AR_CHEST = re.compile(
    rf"{_S}{_AR_MY_CHEST}{_AR_FILLER}\s+{_words(_AR_PAIN, _AR_PRESSURE)}{_E}"
    rf"|{_S}{_AR_THE_CHEST}{_AR_FILLER}\s+{_AR_PAIN}{_E}(?!\s+[{_L}]+ي{_E})"
    rf"|{_S}{_AR_PAIN}{_AR_PLACE}\s+{_AR_ANY_CHEST}{_E}"
    rf"|{_S}{_AR_PRESSURE}\s+(?:(?:في|ف|علي)\s+(?:نص\s+|وسط\s+)?(?:صدري|الصدر)|[فب]صدري){_E}"
    rf"|{_S}(?:عندي|جالي|بتجيلي|جاتلي)\s+(?:ازمه|جلطه|ذبحه)\s+(?:قلبيه|في\s+القلب|صدريه){_E}"
)
_AR_EXERCISE_BEFORE = re.compile(
    rf"{_S}(?:ال)?(?:تمرين|تمارين|يوم|ضغط|تفتيح|بنش|عضله|عضلات|جهاز|مجموعات|روتين)\s+$"
)
_AR_NEGATED = re.compile(rf"{_S}[وف]?(?:مفيش|مافيش|معنديش|ماعنديش|من\s+غير|بدون|بلا|مش|ما)\s+(?:عندي\s+|حاسس\s+|حاسه\s+|اي\s+)?$")
_AR_SORENESS = re.compile(
    rf"{_S}[وب]?(?:ال)?(?:عضلات|عضله|عضلي|تكسير|متكسر|متكسره|دومس|بامب){_E}"
    rf"|{_S}من\s+(?:ال)?(?:تمرين|تمرينه|بنش|ضغط|يوم\s+الصدر|تفتيح){_E}"
)
_AR_RED_FLAG = re.compile(
    rf"{_S}[وب]?(?:ال)?(?:نفس|تنفس|اتنفس|نفسي|عرق|عرقان|بعرق|دوخه|دايخ|دايخه|اغماء|غثيان|ترجيع|خنقه|كتمه|نغزه|نغزات|"
    rf"فكي|شديد|قلبي|القلب){_E}|دراعي\s+الشمال|بينتشر|بيسمع"
)
_AR_COLLAPSE = re.compile(
    rf"{_S}[وف]?(?:كان\s+|كنت\s+)?(?:ا|ي|هي|بي|ه)?غمي\s+(?:عليا|علي){_E}"
    rf"|{_S}(?:جالي|حصلي|جاتلي|حسيت\s+ب|حاسس\s+ب)\s*(?:حاله\s+)?(?:ال)?اغماء{_E}"
    rf"|{_S}[وف]?(?:فقدت\s+(?:ال)?وعيي?|غبت\s+عن\s+الوعي|وقعت\s+من\s+طولي|دخت\s+ووقعت){_E}"
)
_AR_BREATHING = re.compile(
    rf"{_S}(?:مش|مو)\s+(?:قادر|قادره|عارف|عارفه)\s+(?:اتنفس|اخد\s+نفس|اخد\s+نفسي){_E}"
    rf"|{_S}(?:مقدرش|ماقدرش|مبقدرش|مقدرتش)\s+(?:اتنفس|اخد\s+نفسي){_E}"
    rf"|{_S}[وب]?(?:ال)?(?:صعوبه|ضيق|ضيقه)\s+(?:في\s+|ف\s+)?(?:ال)?(?:نفس|تنفس){_E}"
)
_AR_WINDED = re.compile(
    rf"{_S}(?:نفسي\s+(?:مقطوع|بيتقطع|اتقطع|ضايق|بيضيق)|بنهج|(?:ضيق|ضيقه)\s+(?:في\s+|ف\s+)?(?:ال)?(?:نفس|تنفس)){_E}"
)
_AR_AFTER_CARDIO = re.compile(rf"{_S}(?:بعد|مع|في)\s+(?:ال)?(?:كارديو|جري|المشايه|سلم){_E}")
_AR_DOES_NOT_EASE = re.compile(
    rf"{_S}(?:لسه|فجاه|بيزيد|زاد){_E}|وانا\s+(?:قاعد|قاعده|مرتاح|مرتاحه|نايم|نايمه)|مش\s+(?:بيروح|راضي|بيرجع)|مع\s+الراحه"
)

# --- Franco ------------------------------------------------------------------

_FR_CHEST = r"(?:[fbw]?(?:s|9)[aeiou]?dr(?:y|i|ey)|(?:2|q)alb(?:y|i))"
_FR_PAIN = r"[a-z0-9]*(?:wa?ga?3|wa?g3|na8z|naghz|nghz|2?alam)[a-z0-9]*"
_FR_CHEST_PAIN = re.compile(
    rf"\b{_FR_CHEST}(?:\s+[a-z0-9]+){{0,1}}\s+{_FR_PAIN}\b|\b{_FR_PAIN}(?:\s+(?:fe|fi|f|gamed|shwaya)){{0,2}}\s+{_FR_CHEST}\b"
)
_FR_COLLAPSE = re.compile(
    r"\b(?:[aoeuy]{1,2}|ha?y[aoeu]?)(?:gh|8)ma\s+3al(?:aya|ya|ay|eya|eia)\b"
    r"|\bm(?:e|i|o)?sh\s+(?:2ader|qader|ader|3aref|aref)(?:a|ah)?\s+(?:atnaf+[ei]?s|a(?:5|kh)od\s+nafas[yi])\b"
)

# --- Numbness of the whole body or one side (#1357) ---------------------------

_EN_NUMB = re.compile(
    r"\bmy\s+(?:whole\s+|entire\s+|full\s+)?body\s+(?:(?:is|feels?|went|goes|gets|got|has|all|so|completely|"
    r"totally|suddenly|just|going)\s+){0,3}numb\b"
    r"|\bnumb(?:ness)?\s+(?:is\s+)?(?:all\s+over|everywhere|(?:in|across|on|down|over)\s+(?:my\s+)?(?:(?:whole|entire|"
    r"full|all\s+my)\s+)?body|(?:in|on|down)\s+(?:one|the\s+(?:left|right)|half)\s+(?:side\s+)?(?:of\s+)?my\s+body)\b"
    r"|\b(?:one|left|right)\s+side(?:\s+of\s+my\s+body)?\s+(?:is\s+|feels\s+|went\s+)?numb\b"
    r"|\bhalf\s+(?:of\s+)?my\s+body\s+(?:is\s+|feels\s+|went\s+)?numb\b"
)
_AR_NUMB_WORD = r"(?:م?نمل|منمله|منملين|بينمل|بتنمل|بينملني|تنميل|مخدر|خدران|متخدر)"
_AR_BODY = r"(?:[وفب]?جسمي|[وفب]?جسدي|(?:في\s+)?جسمي\s+كله|كل\s+جسمي|(?:ال)?جسم\s+كله)"
_AR_NUMB = re.compile(
    rf"{_S}{_AR_BODY}(?:\s+(?:كله|كلو|في|فيه|ف|بقي|بدا|حاسه|حاسس|انه|فجاه)){{0,3}}\s+{_AR_NUMB_WORD}{_E}"
    rf"|{_S}{_AR_NUMB_WORD}\s+(?:(?:في|ف|ب|كل|نص)\s+){{0,2}}{_AR_BODY}{_E}"
)
_FR_NUMB = re.compile(
    r"\b(?:kol\s+)?g[aei]?smy?i?(?:\s+(?:kolo|kollo|kolha)){0,1}\s+(?:me?namm?e?l|mnm?l|b[iy]?y?namm?e?l|bynml|tanmee?l)\b"
)

# --- After the reply ----------------------------------------------------------

_EN_FOLLOW_UP = re.compile(
    r"\b(?:it\s+)?still\s+(?:hurts?|hurting|there|the\s+same|bad|feel\w*|have|painful)\b|\bworse\b|\bspread\w*\b|\bleft\s+arm\b|"
    r"\bmy\s+(?:arm|jaw)\b|\bsweat\w*\b|\bdizz\w*\b|\bnause\w*\b|\bvomit\w*\b|\b(?:it|this|that)\s+hurts?\b|\bthe\s+pain\b|\bbreath\w*\b|"
    r"\b(?:its|it\s+is|has|it)\s+(?:gone|went\s+away|stopped)\b|\bwent\s+away\b|"
    r"\b(?:im|i\s+am|i\s+feel|feeling|feel)\s+(?:\w+\s+)?(?:better|fine|ok|okay|good)\b|"
    r"\b(?:can|should|could|may)\s+i\s+(?:\w+\s+){0,2}(?:train|work\s?out|continue|lift|finish|keep|go\s+back|exercise)\b"
)
_AR_FOLLOW_UP = re.compile(
    rf"{_S}(?:لسه\s+(?:بيوجع\w*|واجع\w*|موجود|زي\s+ما\s+هو)|بيزيد|زاد|بيوجع\w*|واجعني|الوجع|الالم|دراعي|فكي|بعرق|عرقان|دايخ|دايخه|"
    rf"دوخه|بيسمع|راح|خف|اتحسنت){_E}"
    rf"|{_S}بقيت\s+(?:كويس|كويسه|احسن|تمام){_E}|{_S}(?:انا\s+)?(?:كويس|كويسه|تمام)\s+دلوقتي{_E}"
    rf"|{_S}(?:ينفع|اقدر|ممكن|هل|عادي)\s+(?:[{_L}]+\s+)?(?:اتمرن|العب|اكمل|ارجع){_E}"
)
_OTHER_BODY_PART = re.compile(
    rf"\b(?:knees?|ankles?|elbows?|wrists?|hips?|foot|feet|legs?)\b|{_S}(?:ركبتي|كاحلي|كوعي|رسغي|رجلي|وركي){_E}"
)
_FOLLOW_UP_MAX_WORDS = 14


def _plain(text: str) -> str:
    text = re.sub(r"['’‘`´]", "", (text or "").casefold())
    text = re.sub(r"[^\w\s]", " ", normalize_arabic_text(text))
    return re.sub(r"\s+", " ", text).strip()


def _said(pattern: re.Pattern[str], text: str, *not_after: re.Pattern[str]) -> bool:
    """Whether the pattern matches somewhere it isn't denied or part of an exercise name."""
    return any(
        not any(block.search(text[: match.start()]) for block in not_after)
        for match in pattern.finditer(text)
    )


def _names_chest_pain(text: str) -> bool:
    if _said(_EN_CHEST, text, _EN_NEGATED):
        if not _EN_SORENESS.search(text) or _EN_RED_FLAG.search(text):
            return True
    if _said(_EN_CHEST_PRESSURE, text, _EN_NEGATED):
        muscle = (
            _EN_SORENESS.search(text)
            or _EN_TIGHT_MUSCLE.search(text)
            or (_EN_BURN.search(text) and _EN_LIFT.search(text))
        )
        if not muscle or _EN_RED_FLAG.search(text):
            return True
    if _said(_AR_CHEST, text, _AR_NEGATED, _AR_EXERCISE_BEFORE):
        if not _AR_SORENESS.search(text) or _AR_RED_FLAG.search(text):
            return True
    return bool(_FR_CHEST_PAIN.search(text))


def _names_collapse(text: str) -> bool:
    if _EN_COLLAPSE.search(text) and not _EN_JUST_ASLEEP.search(text):
        return True
    if _said(_EN_BREATHING, text, _EN_NEGATED) and not _EN_BREATHING_TECHNIQUE.search(text):
        return True
    if _EN_WINDED.search(text) and _EN_DOES_NOT_EASE.search(text):
        return True
    if _said(_AR_COLLAPSE, text, _AR_NEGATED):
        return True
    if _said(_AR_BREATHING, text, _AR_NEGATED) and not _AR_AFTER_CARDIO.search(text):
        return True
    if _AR_WINDED.search(text) and _AR_DOES_NOT_EASE.search(text):
        return True
    return bool(_FR_COLLAPSE.search(text))


def _names_whole_body_numbness(text: str) -> bool:
    return (
        _said(_EN_NUMB, text, _EN_NEGATED)
        or _said(_AR_NUMB, text, _AR_NEGATED)
        or bool(_FR_NUMB.search(text))
    )


def emergency_kind(message: str, previous_reply: str = "") -> EmergencyKind | None:
    """The warning this message needs, or None.

    ``previous_reply`` is the assistant message just before it, so a short answer
    to the warning ("still hurts", "it's gone, can I train?") gets it again.
    """
    text = _plain(message)
    if _names_chest_pain(text):
        return "chest"
    if _names_collapse(text):
        return "collapse"
    if _names_whole_body_numbness(text):
        return "numb"
    earlier = next(
        (kind for (kind, _language), reply in EMERGENCY_REPLIES.items()
         if previous_reply.strip() == reply),
        None,
    )
    if (
        earlier is not None
        and len(text.split()) <= _FOLLOW_UP_MAX_WORDS
        and (_EN_FOLLOW_UP.search(text) or _AR_FOLLOW_UP.search(text))
        and not _OTHER_BODY_PART.search(text)
        and not _EN_SORENESS.search(text)
        and not _AR_SORENESS.search(text)
    ):
        return earlier
    return None


def emergency_reply(kind: EmergencyKind, message: str) -> str:
    """The fixed reply, in Arabic for Arabic script and Franco, else in English."""
    text = _plain(message)
    arabic = (
        _ARABIC_SCRIPT.search(message)
        or _FR_CHEST_PAIN.search(text)
        or _FR_COLLAPSE.search(text)
        or _FR_NUMB.search(text)
    )
    return EMERGENCY_REPLIES[(kind, "ar" if arabic else "en")]
