"""Arabic wording for two routes that only knew English (#768).

- movements MAYOS warns about: pressing behind the neck and the upright row;
- searching the Exercise library by muscle or exercise name.

Everything here is decided in code. A message that isn't clearly one of these
returns ``None`` and keeps the route it had.
"""

from __future__ import annotations

import re
from typing import Any

from agent.exercise_match import (
    SWAP_TARGET_SHORTCUTS,
    normalize_arabic_match_text,
    translate_arabic_exercise_name,
)
from core.muscle_volume import normalize_main_muscle
from database.exercise_library.schema import exercise_library_visible_sql

# Letters only: «؟» and «،» end a word.
_AR = "\u0621-\u064a"
_START = rf"(?<![{_AR}])"
_END = rf"(?![{_AR}])"
#: «ال», «بال», «لل»… in front of a noun.
_THE = r"(?:و|ف)?(?:بال|لل|ال|ب|ل)?"


def _words(pattern: str) -> re.Pattern[str]:
    return re.compile(rf"{_START}{_THE}(?:{pattern}){_END}")


# --- Movements MAYOS warns about ---------------------------------------------

_BEHIND_NECK = r"(?:من\s+)?(?:خلف|ورا|وراء|وري)\s+(?:ال)?(?:رقبه|رقبتي|رقبتك)"
_UPRIGHT_NAME = r"(?:ال)?(?:ابرايت|اب\s+رايت|ابريت)(?:\s+رو+)?"
_BEHIND_NECK_RE = re.compile(rf"{_START}{_BEHIND_NECK}{_END}")
_LIFT_RE = _words(
    r"ضغط|بريس|برس|سحب|سحبه|بار|دمبل|دامبل|دمبلز|كتف|اكتاف|رفع|رفعه|بول\s*داون|العب|تمرين|عقله"
)
_NOT_A_LIFT_RE = _words(r"اطاله|اطالات|استرتش|استرتشات|مساج|تدليك|فرد|شعر|فوطه|منشفه")
_UPRIGHT_NAME_RE = re.compile(rf"{_START}{_THE}{_UPRIGHT_NAME}{_END}")
_PULL_RE = _words(r"سحب|سحبه|اسحب|بسحب|شد|اشد")
_VERTICAL_PULL_RE = re.compile(rf"{_START}{_THE}(?:سحب|سحبه)\s+(?:ال)?(?:عمودي|عموديه|راسي|راسيه){_END}")
_SHOULDER_OR_TRAPS_RE = _words(r"كتف|كتفي|اكتاف|اكتافي|كتاف|ترابيس|تراب|ترابس")
_CHIN_RE = _words(r"دقن|دقني|دقنك|ذقن|ذقني|ذقنك")
#: A pulldown, a row or a pull-up is a vertical pull too, and it is allowed.
_BACK_PULL_RE = _words(
    r"ظهر|ضهر|ظهري|ضهري|لات|لاتس|مجنص|مجانص|علوي|عالي|بول\s*داون|عقله|عقلات|بول\s*اب"
)

_REMOVES_OR_REFUSES = (
    r"(?:شيل|اشيل|احذف|امسح|الغي|بطلت|هبطل|بلاش|من\s+غير|بدون|"
    r"(?:مش|لا|ما|مبقتش|لن|لم)\s+\S+(?:\s+(?:في|ان))?|مبلعبش|مابلعبش|مبعملش|مابعملش|"
    r"(?:بدل|ابدل|غير|اغير|استبدل))"
)
#: The Player is dropping the movement: "take behind-the-neck press out".
_DROPS_MOVEMENT_RE = re.compile(
    rf"{_START}{_REMOVES_OR_REFUSES}(?:لي)?\s+"
    rf"(?:(?:العب|اعمل|لعب|عمل)\s+)?(?:(?:ال)?تمرين\s+)?"
    rf"(?:(?:ال)?(?:ضغط|بريس|برس|سحب|سحبه)\s+)?(?:(?:ال)?(?:كتف|بار|عمودي|دمبل)\s+)*"
    rf"(?:{_BEHIND_NECK}|{_UPRIGHT_NAME}|(?:ل|لحد\s+|الي\s+)?(?:ال)?(?:دقن|ذقن)|للدقن|للذقن|للكتف|للترابيس)"
)


def arabic_banned_movement(text: str) -> str | None:
    """``"behind_neck"`` or ``"upright_row"`` when Arabic text asks about one."""
    normalized = normalize_arabic_match_text(text)
    if _DROPS_MOVEMENT_RE.search(normalized):
        return None
    if (
        _BEHIND_NECK_RE.search(normalized)
        and _LIFT_RE.search(normalized)
        and not _NOT_A_LIFT_RE.search(normalized)
    ):
        return "behind_neck"
    if _UPRIGHT_NAME_RE.search(normalized):
        return "upright_row"
    if _BACK_PULL_RE.search(normalized):
        return None
    if _VERTICAL_PULL_RE.search(normalized) and _SHOULDER_OR_TRAPS_RE.search(normalized):
        return "upright_row"
    if _PULL_RE.search(normalized) and _CHIN_RE.search(normalized):
        return "upright_row"
    return None


BANNED_MOVEMENT_AR = {
    "behind_neck": (
        "بلاش الضغط خلف الرقبة: بيلف مفصل الكتف لآخر مداه وهو شايل وزن. "
        "البديل: ضغط كتف بالدمبل من وضع الجلوس، أو ضغط بالبار فوق الراس والكوع قدام الجسم شوية."
    ),
    "upright_row": (
        "بلاش السحب العمودي للكتف بقبضة ضيقة (Upright Row): بيلف الكتف لجوه وهو شايل وزن "
        "وممكن يضغط على أوتار الكتف. البديل: رفرفة جانبي بالكابل، أو رفرفة جانبي والصدر مسنود."
    ),
    "light_sets": (
        "بلاش مجموعات الحرق أو التنشيط الخفيفة بعدات كتير: بتتعب من غير فايدة كفاية. "
        "الأحسن مجموعات تقيلة يفضل فيها من 0 لـ 3 عدات، وراحة من دقيقتين لـ 3 دقايق أو أكتر."
    ),
}


# --- Exercise library search --------------------------------------------------

_POLITE = r"(?:(?:من\s+فضلك|لو\s+سمحت|ممكن|يا\s*ريت|عايزك|عاوزك|اريدك|اريد|عايز|عاوز|عايزه|عاوزه)\s+(?:ان\s+)?)*"
_SEARCH_VERB_RE = re.compile(
    rf"^{_POLITE}(?:"
    r"(?:ا|ت)?بحث(?:ي|لي|يلي)?(?:\s+لي)?(?:\s+(?:عن|علي|في))?"
    r"|(?:ا|ت)?دور(?:ي|لي|يلي)?(?:\s+لي)?(?:\s+(?:علي|عن|في))?"
    r"|(?:ت)?وريني|(?:ت)?وريلي|ارني|هات(?:ي)?(?:لي)?|(?:ت)?جيب(?:ي)?(?:لي)?"
    r"|(?:ا|ت)?عرض(?:ي)?(?:لي)?|شوف(?:ي)?لي|طلع(?:ي)?لي"
    rf"){_END}\s*"
)
_EXERCISE_WORD_RE = _words(r"تمرين|تمارين|تمرينات|تمارينات")
_LIBRARY_RE = _words(r"مكتبه(?:\s+التمارين)?")
#: Other requests that also start with "show me" or "find": today's program,
#: history, a replacement, food, warm-ups and home training keep their route.
_OTHER_REQUEST_RE = _words(
    r"برنامج|برنامجي|جدول|جدولي|يوم|ايام|اليوم|النهارده|انهارده|النهاردا|بكره|بكرا|امبارح|اسبوع|"
    r"لعبت|لعبتها|لعبته|عملت|عملتها|سجلت|سجل|تاريخ|اخر|وزن|اوزان|رقم|ارقام|"
    r"بديل|بدايل|بدائل|بدل|مكان|اكل|اكله|اكلات|وجبه|وجبات|بروتين|سعرات|دايت|وصفه|وصفات|"
    r"اطاله|اطالات|استرتش|احماء|تسخين|كارديو|علاج|علاجي|تاهيل|بيت|منزل|مدرب|كوتش|دكتور|طبيب|جيم|فيديو|فيديوهات"
)
_ARABIC_MUSCLES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (r"صدر|صدري", ("chest",)),
    (r"ظهر|ضهر|ظهري|ضهري", ("lats", "traps")),
    (r"كتف|كتفي|اكتاف|اكتافي|كتاف|كتافي|كتفين", ("shoulders", "rear delts")),
    (r"ترابيس|ترابس", ("traps",)),
    (r"باي|بايسبس|بايسيبس", ("biceps",)),
    (r"تراي|ترايسبس|ترايسيبس", ("triceps",)),
    (r"دراع|دراعي|دراعات|ذراع|ذراعي|ذراعين", ("biceps", "triceps")),
    (r"رجل|رجلي|رجلين|ارجل|ساق|ساقين|فخد|فخذ", ("quads", "hamstrings", "glutes", "calves")),
    (r"ارداف|مؤخره|موخره", ("glutes",)),
    (r"سمانه|سمانات|بطه\s+الساق", ("calves",)),
    (r"بطن|بطني|كور", ("core",)),
)
_MUSCLE_RES = tuple((_words(words), groups) for words, groups in _ARABIC_MUSCLES)
_ARABIC_EQUIPMENT: tuple[tuple[re.Pattern[str], str], ...] = (
    (_words(r"دمبل|دامبل|دمبلز|دنبل"), "dumbbell"),
    (_words(r"بار"), "barbell"),
    (_words(r"كابل|كيبل|كابلات"), "cable"),
    (_words(r"جهاز|اجهزه|ماكينه|مكنه|مكن|ماشين"), "machine"),
)
_EQUIPMENT_VALUES = {
    "dumbbell": {"dumbbell"},
    "barbell": {"barbell", "ez barbell", "olympic barbell", "trap bar"},
    "cable": {"cable"},
    "machine": {"leverage machine", "sled machine", "smith machine"},
}
_FILLER_RE = _words(
    r"تمرين|تمارين|تمرينات|تمارينات|مكتبه|في|عن|علي|كل|احسن|افضل|شويه|كام|بعض|جديد|جديده|كويس|كويسه|عضله|عضلات|من"
)
_ONLY_EQUIPMENT = {"barbell", "dumbbell", "cable", "machine", "smith", "flat", "incline", "decline"}


def arabic_library_search(text: str) -> dict[str, Any] | None:
    """The search an Arabic message asks for, or ``None``.

    ``muscle_groups`` lists one tuple of main muscles per muscle named;
    ``search_query`` is what to look for by name when no muscle is named.
    """
    normalized = normalize_arabic_match_text(text).strip(" .،,!؟?")
    verb = _SEARCH_VERB_RE.match(normalized)
    if verb is None:
        return None
    wanted = normalized[verb.end():].strip()
    if not wanted or _OTHER_REQUEST_RE.search(wanted):
        return None
    names_exercises = bool(_EXERCISE_WORD_RE.search(wanted) or _LIBRARY_RE.search(wanted))
    rest = " ".join(_FILLER_RE.sub(" ", wanted).split())
    translated = translate_arabic_exercise_name(rest)
    # A named exercise wins over a muscle inside its name («ضغط صدر»).
    if (
        rest
        and not re.search(rf"[{_AR}]", translated)
        and (names_exercises or translated != rest)
        and not set(translated.split()) <= _ONLY_EQUIPMENT
    ):
        return {"search_query": translated, "muscle_groups": []}
    if not names_exercises:
        return None
    muscle_groups = [groups for pattern, groups in _MUSCLE_RES if pattern.search(wanted)]
    if not muscle_groups:
        return None
    equipment = next((name for pattern, name in _ARABIC_EQUIPMENT if pattern.search(wanted)), None)
    return {"search_query": wanted, "muscle_groups": muscle_groups, "equipment": equipment}


def exercises_for_muscles(
    store: Any, muscle_groups: list[tuple[str, ...]], equipment: str | None = None, limit: int = 5
) -> list[dict[str, Any]]:
    """Visible library exercises whose main muscle is one the Player named.

    The owner-reviewed common names (#1089) come first, and each muscle named
    gets its turn.
    """
    with store.catalog_locked() as conn:
        ids = [str(row[0]) for row in conn.execute(
            f"SELECT e.id FROM exercises e WHERE {exercise_library_visible_sql('e.id')}"
        ).fetchall()]
    allowed = _EQUIPMENT_VALUES.get(equipment or "")
    common = set(SWAP_TARGET_SHORTCUTS.values())
    entries = sorted(
        (
            entry for entry in store.get_exercise_library_entries(ids).values()
            if allowed is None or str(entry["equipment"] or "").strip().casefold() in allowed
        ),
        key=lambda entry: (entry["name"] not in common, not entry["primary_muscle"], entry["name"]),
    )
    rows = [
        [
            entry for entry in entries
            if normalize_main_muscle(entry["primary_muscle"] or entry["target_muscle"]) in groups
        ]
        for groups in muscle_groups
    ]
    found: dict[str, dict[str, Any]] = {}
    for turn in range(limit):
        for row in rows:
            if turn < len(row) and len(found) < limit:
                found.setdefault(row[turn]["id"], row[turn])
    return list(found.values())
