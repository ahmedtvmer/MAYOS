"""Chat food swaps (#1151 Part A) and relaxed budget follow-up (#1151 Part B).

All parsing, food matching, swap preview/save and reply texts are deterministic
code. The model never picks a food, price or portion.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage

from agent.exercise_match import (
    resolve_arabic_program_exercise,
    singular_exercise_words,
    unique_library_exercise_id,
    whole_word_library_hits,
    whole_word_program_matches,
)
from agent.reply_actions import (
    actions_have_offer_id,
    choice_actions,
    parse_offer_decision,
    yes_no_actions,
)
from core.food_search import food_match_rank, normalize_food_query
from core.meal_limits import MAX_ORGAN_MEAT_DAYS_PER_WEEK
from service import food_swaps as food_swaps_service
from service import nutrition as nutrition_service
from service.food_swaps import singular_english

# --- regexes ------------------------------------------------------------------

_RE_ARABIC_DIACRITICS = re.compile(r"[\u064b-\u065f\u0670\u0640]")
_RE_ARABIC_SCRIPT = re.compile(r"[\u0600-\u06ff]")

# Trailing reason dropped from the target (and end of query) before matching.
_RE_TRAILING_REASON = re.compile(
    r"(?:\s*[،,]?\s*)(?:"
    r"(?:عشان|علشان|لأن|لان|بسبب)\s+.+"
    r"|\b(?:because|since|so(?:\s+that)?)\s+.+"
    r"|\b(?:3ashan|3shan|ashan|3alashan|la2en|la2an)\s+.+"
    r")$",
    re.IGNORECASE,
)

_RE_TRAILING_POLITE = re.compile(
    r"\s+(?:لو\s+سمحت|من\s+فضلك|بليز|please|pls|plz)\s*[.!?؟]*$",
    re.IGNORECASE,
)

_RE_LEADING_CAN_AR = re.compile(r"^\s*(?:ممكن|ينفع|تقدر|أقدر|اقدر)\s+")
_RE_LEADING_CAN_EN = re.compile(
    r"^\s*(?:can\s+(?:you|we|i)|could\s+(?:you|we|i)|please|pls|i\s+want\s+to|i'?d\s+like\s+to)\s+",
    re.IGNORECASE,
)

# Prefix of an Arabic named swap up to and including the swap verb.
# Supports plain alef («ابدل», «اغير») and attached «لي»/«ي» («غيرلي», «بدلي»).
_RE_ARABIC_SWAP_PREFIX = re.compile(
    r"^\s*(?:(?:تمام|ماشي|اوكي|أوكي|طيب|خلاص)\s*[،,]?\s*(?:بس\s+|و\s*)?)?"
    r"(?:(?:من\s+فضلك|لو\s+سمحت|ممكن|ينفع|تقدر|أقدر|اقدر)\s+)?"
    r"(?:(?:عايز|عاوز|عايزة|عاوزة|محتاج|محتاجة)\s+)?"
    r"(?:[اأ]?بدل|[اأ]?غير|استبدل)(?:\s*لي|ي)?\s+"
)

# Split points inside an Arabic swap body (« ب…», « بـ…», « بال…», or EN preposition).
_RE_ARABIC_SPLIT_POINT = re.compile(
    r"\s+(?:ب(?:ـ|ال)?|\b(?:for|with|instead\s+of|to)\b)\s*",
    re.IGNORECASE,
)

# Capture groups for RE_ARABIC_REMOVE_AND_PUT («شيل X وحط Y»).
_RE_ARABIC_REMOVE_PUT_PARTS = re.compile(
    r"^\s*(?:(?:تمام|ماشي|اوكي|أوكي|طيب|خلاص)\s*[،,]?\s*(?:بس\s+|و\s*)?)?"
    r"(?:(?:من\s+فضلك|لو\s+سمحت|ممكن|ينفع)\s+)?"
    r"(?:(?:عايز|عاوز|عايزة|عاوزة|محتاج|محتاجة)\s+)?"
    r"[اأ]?شيل(?:لي)?\s+(?P<source>.+?)\s+و\s*[اأ]?حط(?:لي)?\s+(?P<target>.+?)\s*[.!?؟]*$"
)

# Anchored remove directive at start of sentence (for unresolved clarification).
_RE_ARABIC_REMOVE_START = re.compile(
    r"^\s*(?:(?:تمام|ماشي|اوكي|أوكي|طيب|خلاص)\s*[،,]?\s*(?:بس\s+|و\s*)?)?"
    r"(?:(?:من\s+فضلك|لو\s+سمحت|ممكن|ينفع)\s+)?"
    r"(?:(?:عايز|عاوز|عايزة|عاوزة|محتاج|محتاجة)\s+)?"
    r"[اأ]?شيل(?:لي)?\s+"
)

# Simple «بدل ما آكل X خليها Y» / «بدل ما اكل X حط Y».
_RE_ARABIC_INSTEAD_OF_EATING = re.compile(
    r"^\s*(?:(?:عايز|عاوز|عايزة|عاوزة|ممكن|ينفع)\s+)?"
    r"بدل\s+ما\s+[اأآ]كل\s+(?P<source>.+?)\s+"
    r"(?:خلي(?:ها|ه)?|حط(?:لي)?|تبق[ىي]|يبق[ىي])\s+(?P<target>.+?)\s*[.!?؟]*$"
)

# Franco «sheel X w hot Y».
_RE_FRANCO_REMOVE_PUT = re.compile(
    r"^\s*(?:(?:3ayez|3awz|3ayza|3awza|momken|mumkin)\s+)?(?:a\s+)?"
    r"(?:sheel|shil|sheelli|shilli|asheel|ashil)\s+"
    r"(?:(?:el|il)\s+)?(?P<source>.+?)\s+"
    r"(?:w|we|wa)\s+(?:a)?(?:hot|7ot|7ott|hott)(?:li)?\s+"
    r"(?:(?:el|il)\s+)?(?P<target>.+?)\s*[.!?؟]*$",
    re.IGNORECASE,
)

# English "swap out X for Y" (supplements RE_EXPLICIT_SWAP which has switch out).
_RE_EN_SWAP_OUT = re.compile(
    r"\bswap\s+out\s+(?P<source>.+?)\s+\b(?:for|with|instead\s+of|to)\b\s+(?P<target>.+?)\s*[.!?]*$",
    re.IGNORECASE,
)

# Leading possessives/articles stripped when matching food names.
_RE_LEADING_FOOD_FILLER = re.compile(
    r"^(?:(?:my|the|some|a|an|el|il)\s+)+", re.IGNORECASE
)

# Trailing meal slot patterns (EN, AR, Franco) stripped off target or source (#1151 #2).
_MEAL_SLOT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "morning_snack",
        re.compile(
            r"\s+(?:"
            r"(?:at|for|in|on|during)\s+(?:my\s+|the\s+)?(?:morning\s+snack|first\s+snack)"
            r"|(?:في|ف|على|علي|بتاع|بتاعة)\s+(?:سناك\s+(?:ال)?صبح|(?:ال)?سناك\s+(?:ال)?[اأ]ول)"
            r"|ل(?:سناك\s+(?:ال)?صبح|(?:ال)?سناك\s+(?:ال)?[اأ]ول)"
            r"|(?:fel|fil|fe\s+el|fi\s+el|f\s+el|fe|fi)\s+snack\s+(?:el\s+)?sob[h7]"
            r")$",
            re.IGNORECASE,
        ),
    ),
    (
        "afternoon_snack",
        re.compile(
            r"\s+(?:"
            r"(?:at|for|in|on|during)\s+(?:my\s+|the\s+)?(?:afternoon\s+snack|second\s+snack|evening\s+snack)"
            r"|(?:في|ف|على|علي|بتاع|بتاعة)\s+(?:سناك\s+(?:ال)?عصر|(?:ال)?سناك\s+(?:ال)?(?:تاني|ثاني))"
            r"|ل(?:سناك\s+(?:ال)?عصر|(?:ال)?سناك\s+(?:ال)?(?:تاني|ثاني))"
            r"|(?:fel|fil|fe\s+el|fi\s+el|f\s+el|fe|fi)\s+snack\s+(?:el\s+)?3asr"
            r")$",
            re.IGNORECASE,
        ),
    ),
    (
        "breakfast",
        re.compile(
            r"\s+(?:"
            r"(?:at|for|in|on|during)\s+(?:my\s+|the\s+)?breakfast"
            r"|(?:في|ف|على|علي|بتاع|بتاعة)\s+(?:ال)?(?:فطار|[اإأ]فطار)"
            r"|لل?(?:فطار|[اإأ]فطار)"
            r"|(?:fel|fil|fe\s+el|fi\s+el|f\s+el|fe|fi)\s+(?:el\s+)?(?:fetar|fotar|fetaar)"
            r")$",
            re.IGNORECASE,
        ),
    ),
    (
        "lunch",
        re.compile(
            r"\s+(?:"
            r"(?:at|for|in|on|during)\s+(?:my\s+|the\s+)?lunch"
            r"|(?:في|ف|على|علي|بتاع|بتاعة)\s+(?:ال)?غداء?"
            r"|لل?غداء?"
            r"|(?:fel|fil|fe\s+el|fi\s+el|f\s+el|fe|fi)\s+(?:el\s+)?(?:ghada|8ada)"
            r")$",
            re.IGNORECASE,
        ),
    ),
    (
        "dinner",
        re.compile(
            r"\s+(?:"
            r"(?:at|for|in|on|during)\s+(?:my\s+|the\s+)?(?:dinner|supper)"
            r"|(?:في|ف|على|علي|بتاع|بتاعة)\s+(?:ال)?عشاء?"
            r"|لل?عشاء?"
            r"|(?:fel|fil|fe\s+el|fi\s+el|f\s+el|fe|fi)\s+(?:el\s+)?(?:3asha|asha)"
            r")$",
            re.IGNORECASE,
        ),
    ),
)

# Non-food swap sides: muscle groups, day names, times, goals, training words (#1151 #4b).
_RE_TIME_EXPRESSION = re.compile(
    r"(?:\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b"
    r"|\b\d{1,2}:\d{2}\b"
    r"|(?:^|\s)(?:الساعه|الساعة|ساعه|ساعة)\s*\d+"
    r"|\d{1,2}\s*(?:صباحا|مساء|الصبح|بالليل|الضهر|العصر))",
    re.IGNORECASE,
)
_RE_NON_FOOD_EN = re.compile(
    r"\b(?:day|days|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"chest|shoulders?|arms?|biceps?|triceps?|abs|core|glutes?|quads?|"
    r"hamstrings?|calves|lats?|traps?|delts?|forearms?|pecs?|upper|lower|push|pull|ppl|"
    r"full\s*body|split|program|routine|workout|exercise|training|sets?|reps?|"
    r"goal|fat\s*loss|muscle\s*gain|bulking|cutting|recomp|weight|schedule|time|"
    r"breakfast|lunch|dinner|snack)\b",
    re.IGNORECASE,
)
# leg/legs/back are muscles unless paired with a poultry or meat word (#7).
_RE_EN_AMBIGUOUS_BODY = re.compile(r"\b(?:legs?|back)\b", re.IGNORECASE)
_RE_EN_MEAT_WORD = re.compile(
    r"\b(?:chicken|turkey|duck|lamb|beef|mutton|veal|poultry|meat)\b", re.IGNORECASE
)
_RE_NON_FOOD_AR = re.compile(
    r"(?:^|\s)(?:ال)?(?:"
    r"يوم|ايام|أيام|السبت|الاحد|الأحد|الاثنين|الثلاثاء|الاربعاء|الأربعاء|الخميس|الجمعة|الجمعه|"
    r"ضهر|ظهر|رجل|رجلين|كتف|اكتاف|أكتاف|باي|تراي|ساق|بنش|سكوات|ديدليفت|عقلة|ضغط|دامبل|بار|كيبل|"
    r"تمرين|تمارين|برنامج|برنامجي|روتين|روتيني|سبليت|تقسيمه|تقسيمة|جدول|جيم|"
    r"هدف|هدفي|سيتات|مجموعات|عدات|ساعة|الساعة|ميعاد|وقت"
    r")(?:\s|$|[.!?؟،,])"
)
# Bare «صدر» / «الصدر» (muscle) unless paired with poultry («فراخ»/«دجاج»/«رومي»/«بانيه»).
_RE_ARABIC_BARE_CHEST = re.compile(r"(?:^|\s)(?:ال)?صدر(?:\s|$|[.!?؟،,])")
_RE_ARABIC_POULTRY = re.compile(r"(?:فراخ|دجاج|رومي|بانيه|بانية)")

# Arabic food/meal noun words (used when verifying a food/meal is what is being changed).
_RE_ARABIC_FOOD_NOUN = (
    r"(?:ال)?(?:"
    r"اكل|أكل|اكله|أكلة|اكلات|أكلات|وجبه|وجبة|وجبات|فطار|غدا|غداء|عشا|عشاء|سناك|"
    r"بيض|بياض|فراخ|دجاج|صدور|وراك|بانيه|بانية|رز|أرز|ارز|مكرونه|مكرونة|قوانص|كبده|كبدة|لحمه|لحمة|سمك|تونه|تونة|"
    r"جبنه|جبنة|قريش|شوفان|بطاطس|بطاطا|عيش|خبز|فول|عدس|زبادي|لبن|حليب|موز|تفاح|زيت|سلطه|سلطة|"
    r"بروتين|كارب|نشويات|دهون"
    r")"
)
_RE_ARABIC_FOOD_CHANGE_TARGET = re.compile(
    rf"(?:[اأ]?بدل|[اأ]?غير|استبدل|[اأ]?شيل)(?:\s*لي|ي)?\s+{_RE_ARABIC_FOOD_NOUN}(?:\s|$|[.!?؟،,])"
)
_RE_ARABIC_QUESTION = re.compile(
    r"[?؟]|(?:^|\s)(?:ازاي|إزاي|ليه|ايه|إيه|هل|كام|كم|فين|امتى|إمتى)(?:\s|$)"
)
_RE_ARABIC_WITHOUT = re.compile(r"(?:^|\s)من\s+غير(?:\s|$)")
_RE_ARABIC_WHOLE_DIET = re.compile(
    r"(?:الدايت\s+كله|خط[ةه]\s+(?:ال)?[اأ]كل|النظام\s+كله|نظام\s+(?:ال)?[اأ]كل)"
)

# Plain English food words accepted by the pure Franco food-swap exemption (#2).
_PLAIN_EN_FOOD_WORDS: frozenset[str] = frozenset({
    "egg", "eggs", "chicken", "breast", "pane", "panee", "baneh", "banee",
    "gizzard", "gizzards", "liver", "tuna", "salmon", "fish", "beef", "meat",
    "turkey", "rice", "pasta", "oats", "oat", "bread", "potato", "potatoes",
    "cheese", "milk", "yogurt", "banana", "apple", "oil", "salad", "beans",
    "lentils", "peanuts", "nuts", "fruit",
})

# Closed list of benign trailing-reason words for Franco food-swap semantic-guard exemption (#1151).
_FRANCO_BENIGN_REASON_WORDS: frozenset[str] = frozenset({
    "3ashan", "3shan", "ashan", "3alashan", "la2en", "la2an", "because", "so",
    "el", "il", "da", "dah", "di", "shwaya", "awy", "aktar", "a2al", "yeb2a", "tkon",
    "nerakhas", "arkhas", "rakhis", "rekhis", "rekhees", "ghali", "ghaly",
    "8ali", "8aly", "se3r", "se3ro", "floos", "felos", "diet", "el-diet",
    "akl", "protein", "macros", "calories", "cheaper", "cheap", "price", "expensive",
})

# Part B: follow-up / disagreement after the unchanged budget reply.
_RE_BUDGET_FOLLOWUP_EN = re.compile(
    r"\b(?:let'?s\s+think(?:\s+together)?|think\s+together|think\s+with\s+me|"
    r"must\s+be\s+(?:something\s+)?cheaper|can\s+be\s+cheaper|could\s+be\s+cheaper|"
    r"has\s+to\s+be\s+cheaper|still\s+(?:too\s+)?expensive|any\s+cheaper|cheaper\s+option|"
    r"other\s+options?|what\s+can\s+i\s+swap|what\s+else)\b",
    re.IGNORECASE,
)
_RE_BUDGET_FOLLOWUP_AR = re.compile(
    r"(?:ينفع|ممكن|اكيد|أكيد|لازم)\s+(?:تبقى|تبق[ىي]|يبق[ىي]|فيه|في|نلاقي|نرخص).*?(?:ارخص|أرخص|نرخص)"
    r"|(?:تعال[ىي]|تعال|يلا|خلينا)\s+نفكر(?:\s+سوا|\s+مع\s+بعض)?"
    r"|فكر\s+معايا"
    r"|(?:لا|لأ)\s*[،,]?\s*(?:ينفع|ممكن|تقدر)"
    r"|(?:لسه|مازال)\s+غالي"
    r"|(?:ايه|إيه)\s+(?:أغلى|اغلى|ممكن\s+أبدله|ممكن\s+نبدله)"
)
_RE_BUDGET_FOLLOWUP_FRANCO = re.compile(
    r"\b(?:yenfa3|momken|akeed|lazem).{0,25}(?:arkhas|nar[a]?khas)"
    r"|\b(?:ta3ala|yalla)\s+nefak+ar(?:\s+sawa)?"
    r"|\bfak+ar\s+ma3aya\b"
    r"|\blessa\s+ghal[iy]\b",
    re.IGNORECASE,
)

# Common Egyptian Franco food words -> (Arabic, English) priority search terms.
_FRANCO_FOOD_ALIASES: dict[str, tuple[str, ...]] = {
    "beid": ("بيض", "egg"),
    "bed": ("بيض", "egg"),
    "bayd": ("بيض", "egg"),
    "baid": ("بيض", "egg"),
    "awanes": ("قوانص", "gizzards"),
    "2awanes": ("قوانص", "gizzards"),
    "qawanes": ("قوانص", "gizzards"),
    "roz": ("رز", "rice"),
    "rozz": ("رز", "rice"),
    "ruz": ("رز", "rice"),
    "makarona": ("مكرونة", "pasta"),
    "makrona": ("مكرونة", "pasta"),
    "macarona": ("مكرونة", "pasta"),
    "ferakh": ("فراخ", "chicken"),
    "ferekh": ("فراخ", "chicken"),
    "frah": ("فراخ", "chicken"),
    "sodor": ("صدور", "chicken breast"),
    "sodoor": ("صدور", "chicken breast"),
    "sudor": ("صدور", "chicken breast"),
    "sedr": ("صدر فراخ", "chicken breast"),
    "sadr": ("صدر فراخ", "chicken breast"),
    "panee": ("صدور فراخ", "chicken breast"),
    "pane": ("صدور فراخ", "chicken breast"),
    "baneh": ("صدور فراخ", "chicken breast"),
    "banee": ("صدور فراخ", "chicken breast"),
    "panie": ("صدور فراخ", "chicken breast"),
    "banie": ("صدور فراخ", "chicken breast"),
    "kebda": ("كبدة", "liver"),
    "kibda": ("كبدة", "liver"),
    "shofan": ("شوفان", "oats"),
    "shofen": ("شوفان", "oats"),
    "gebna": ("جبنة", "cheese"),
    "gibna": ("جبنة", "cheese"),
    "areesh": ("قريش", "cottage cheese"),
    "2areesh": ("قريش", "cottage cheese"),
    "batates": ("بطاطس", "potato"),
    "batatas": ("بطاطس", "potato"),
    "3eish": ("عيش", "bread"),
    "3esh": ("عيش", "bread"),
    "eish": ("عيش", "bread"),
    "fool": ("فول", "fava beans"),
    "foul": ("فول", "fava beans"),
    "tuna": ("تونة", "tuna"),
    "tona": ("تونة", "tuna"),
    "lahma": ("لحمة", "beef"),
    "la7ma": ("لحمة", "beef"),
    "samak": ("سمك", "fish"),
    "zabadi": ("زبادي", "yogurt"),
    "zabady": ("زبادي", "yogurt"),
    "laban": ("لبن", "milk"),
    "moz": ("موز", "banana"),
    "mooz": ("موز", "banana"),
    "tofah": ("تفاح", "apple"),
    "tofa7": ("تفاح", "apple"),
    "zeit": ("زيت", "oil"),
    "zet": ("زيت", "oil"),
}

# Swap-only priority names (#1171): in Egypt, «بانيه» and chicken breast names
# mean boneless, skinless chicken breast (2705956) when choosing a plan food,
# unless the Player asks for fried/breaded pane (mayos:chicken_pane).
# Food logging is untouched.
_SKINLESS_CHICKEN_BREAST_ID = "2705956"
_BREADED_CHICKEN_PANE_ID = "mayos:chicken_pane"
_BREADED_MODIFIER_WORDS: frozenset[str] = frozenset({
    "مقلي", "مقليه", "مقرمش", "مقرمشه", "بقسماط", "بالبقسماط",
    "breaded", "fried", "crispy", "ma2li", "ma2ly", "maqli",
})
_PANE_INDICATOR_WORDS: frozenset[str] = frozenset({
    "بانيه", "بانيهه", "panee", "pane", "baneh", "banee", "panie", "banie",
})
_BREAST_WORDS: frozenset[str] = frozenset({
    "صدر", "صدور", "اصدر", "breast", "breasts",
    "sodor", "sodoor", "sudor", "sedr", "sadr",
})
_CHICKEN_WORDS: frozenset[str] = frozenset({
    "فراخ", "دجاج", "chicken", "chickens", "ferakh", "ferekh", "frah",
})
_SKINLESS_BONELESS_MODIFIERS: frozenset[str] = frozenset({
    "boneless", "skinless", "fillet", "fillets",
    "مخلي", "مخليه", "فيليه", "فليه",
})
_RE_SKINLESS_PHRASE_MODIFIER = re.compile(
    r"(?:\b(?:without|no)\s+skin\b|(?:^|\s)(?:بدون|من\s+غير|بلا)\s+(?:ال)?جلد(?:\s|$))",
    re.IGNORECASE,
)

# Leading filler words dropped from a typed food answer to choose_target / choose_source (#1171).
_RE_LEADING_TYPED_ANSWER = re.compile(
    r"^\s*(?:"
    r"طب|طيب|تمام|ماشي|اوكي|أوكي|خلّ?يها|خلّ?يه|حط(?:لي|لها)?|"
    r"عايز|عاوز|عايزة|عاوزة|محتاج|محتاجة|ممكن|ينفع|جرّ?ب|بدلها\s+بـ?|بدله\s+بـ?|بـ\s*|ب\s+|"
    r"ok(?:ay)?|well|then|so|please|pls|plz|make\s+(?:it|that)|i\s+want|i'?d\s+like|i\s+would\s+like|"
    r"let'?s\s+(?:use|do|try)|give\s+me|try|use|put|how\s+about|what\s+about|instead|"
    r"tab|tayeb|tamam|mashi|mashy|khaliha|5aliha|khaleeha|khali|hot(?:li)?|7ot(?:li)?|"
    r"3ayez|3awz|3ayza|3awza|momken|mumkin|gar+ab"
    r")(?:\s*[،,]\s*|\s+)",
    re.IGNORECASE,
)

# Clear cancellation words that close an open food swap question (#1171).
_CANCEL_PHRASES: frozenset[str] = frozenset({
    "no", "nope", "nah", "cancel", "never mind", "nevermind", "forget it", "stop", "nothing",
    "la", "la2", "laa", "khalas", "5alas", "balash",
    "mesh 3ayez", "mish 3ayez", "msh 3ayez", "mesh 3awz", "msh 3awz",
    "لا", "لأ", "لاء", "الغي", "الغاء", "كنسل", "خلاص", "بلاش",
    "مش عايز", "مش عاوز", "مش عايزه", "مش عاوزه", "سيبها", "سيبه",
    "خليها زي ما هي", "مفيش داعي", "لا شكرا", "خلاص شكرا",
})

# General question starters that are NOT typed food answers (#1171).
_RE_TYPED_ANSWER_GENERAL_QUESTION = re.compile(
    r"[?؟]$"
    r"|^\s*(?:how\s+(?:much|many|long|often|do|does|can|should)|why|when|where|who|what\s+(?:is|are|should|does)|is|are|does|should|can\s+i)\b"
    r"|^\s*(?:ازاي|إزاي|ليه|هل|كام|كم|فين|امتى|إمتى|ايه|إيه)(?:\s|$)",
    re.IGNORECASE,
)

# Negations that disqualify a typed food answer (e.g. "I don't have tuna") (#1171).
_RE_TYPED_ANSWER_NEGATION = re.compile(
    r"\b(?:don'?t|do\s+not|doesn'?t|does\s+not|haven'?t|no|not|without|never|"
    r"msh|mesh|mish|m3ndeesh|ma3ndeesh|m3ndish|ma3ndish|balash)\b"
    r"|(?:^|\s)(?:مش|من\s+غير|بلاش|معنديش|ما\s+عنديش|مفيش|مافيش|لا|لأ)(?:\s|$|[.!?؟،,])",
    re.IGNORECASE,
)

# Point 3: questioning/complaining about a "not found" or "closest" reply (#1171).
_RE_NOT_FOUND_COMPLAINT_AR = re.compile(
    r"(?:معندكش|ما\s+عندكش|معندكوش|مش\s+عندك)"
    r"|(?:متعرفش|ماتعرفش|مبتعرفش|متعرفوش)"
    r"|(?:ازاي|إزاي)\s+(?:يعني\s+)?(?:معندكش|ما\s+عندكش|متعرفش|ماتعرفش|مفيش|مافيش|مش\s+موجود|ملقتش|مش\s+عندك)"
    r"|(?:يعني\s+(?:ايه|إيه)|معقول(?:ه|ة)?)\s+(?:\S+\s+){0,2}"
    r"(?:معندكش|ما\s+عندكش|متعرفش|ماتعرفش|مش\s+موجود|ملقتش|مش\s+لاقي|مش\s+عندك|مفيش|مافيش|الاسمين)"
    r"|(?:مفيش|مافيش|مش\s+موجود|مش\s+لاقي|ملقتش)\s+(?:عندك|في\s+(?:ال)?مكتب[ةه])"
)
_RE_NOT_FOUND_COMPLAINT_EN = re.compile(
    r"\b(?:you|mayos|(?:the|your)\s+(?:food\s+)?library)\s+"
    r"(?:don'?t|do\s+not|doesn'?t|does\s+not|haven'?t)\s+(?:have|got|know)\b"
    r"|^\s*(?:don'?t|do\s+not)\s+(?:have|know)\b.*\?"
    r"|\bhow\s+come\b"
    r"|\bhow\s+(?:do|can)\s+you\s+not\b"
    r"|\b(?:you|mayos)\s+never\s+heard\s+of\b"
    r"|^\s*never\s+heard\s+of\b"
    r"|\bnot\s+in\s+(?:your|the)\s+(?:food\s+)?library\b",
    re.IGNORECASE,
)
_RE_NOT_FOUND_COMPLAINT_FRANCO = re.compile(
    r"\b(?:m3ndaksh|ma3ndaksh|m3ndksh|ma3ndksh|m3ndakch|msh\s+3andak|mesh\s+3andak|mish\s+3andak)\b"
    r"|\b(?:mat3rafsh|mt3rfsh|mabta3rafsh)\b"
    r"|\b(?:mafeesh|mafish|mfish)\s+(?:3andak|fel\s+library|f\s+el\s+library)\b"
    r"|\b(?:ezay|ezai|izay|ma32ool|ma32ol|ya3ni\s+eh|ya3ny\s+eh)\s+(?:\w+\s+){0,2}"
    r"(?:m3ndaksh|ma3ndaksh|m3ndksh|ma3ndksh|mat3rafsh|mt3rfsh|mafeesh|mafish|mfish|msh\s+3andak|mesh\s+3andak)\b",
    re.IGNORECASE,
)
_COMPLAINT_NON_FOOD_WORDS: frozenset[str] = frozenset({
    "ازاي", "يعني", "معندكش", "عندكش", "معندكوش", "متعرفش", "ماتعرفش", "عارف",
    "مبتعرفش", "متعرفوش", "الاسمين", "الاسم", "اسم", "اسماء", "معقول", "معقوله",
    "مفيش", "مافيش", "موجود", "موجوده", "ملقتش", "لاقي", "مكتبه", "المكتبه", "عندك",
    "بجد", "غريبه", "ايه", "ليه",
    "how", "come", "dont", "don't", "doesnt", "doesn't", "have", "know", "you",
    "your", "really", "seriously", "library", "missing", "never", "heard", "both",
    "names", "name", "what", "mean", "that",
    "ezay", "ezai", "izay", "m3ndaksh", "ma3ndaksh", "m3ndksh", "ma3ndksh",
    "mat3rafsh", "mt3rfsh", "mafeesh", "mafish", "ya3ni", "ya3ny", "3aref", "3andak",
})

_SLOT_LABELS = {
    "en": {
        "breakfast": "Breakfast",
        "morning_snack": "Morning snack",
        "lunch": "Lunch",
        "afternoon_snack": "Afternoon snack",
        "dinner": "Dinner",
    },
    "ar": {
        "breakfast": "الفطار",
        "morning_snack": "سناك الصبح",
        "lunch": "الغدا",
        "afternoon_snack": "سناك العصر",
        "dinner": "العشا",
    },
}

_DAY_LABELS = {
    "en": {"training_day": "Training days", "rest_day": "Rest days"},
    "ar": {"training_day": "أيام التمرين", "rest_day": "أيام الراحة"},
}

_PART_LABELS = {
    "en": {"protein": "protein", "carb": "carb", "vegetable_fat": "vegetable or fat"},
    "ar": {"protein": "البروتين", "carb": "النشويات", "vegetable_fat": "الخضار أو الدهون"},
}

# Prefix markers used to recognize Part B replies across turns.
_BUDGET_OPTIONS_HEAD_EN = "Here are the priciest foods in your plan and the cheapest allowed swap for each"
_BUDGET_OPTIONS_HEAD_AR = "دي أغلى الأكلات المسعّرة في خطتك وأرخص بديل مسموح لكل واحدة"
_BUDGET_NONE_HEAD_EN = "There isn't a cheaper allowed swap left in your priced foods."
_BUDGET_NONE_HEAD_AR = "مفيش بديل أرخص مسموح في الأكلات اللي ليها سعر دلوقتي."
_BUDGET_THIRD_HEAD_EN = "Those are still the only cheaper allowed swaps with today's prices."
_BUDGET_THIRD_HEAD_AR = "دي لسه البدائل الأرخص الوحيدة المسموحة بالأسعار الحالية."
_BUDGET_THIRD_NONE_HEAD_EN = "I still can't find a cheaper swap that fits."
_BUDGET_THIRD_NONE_HEAD_AR = "لسه مش لاقي بديل أرخص يناسب خطتك."
_BUDGET_FOURTH_HEAD_EN = "To go any cheaper from here, pick one of the swaps below, name a food to swap, or update your prices in Nutrition."
_BUDGET_FOURTH_HEAD_AR = "عشان نرخص أكتر من كده، اختار تبديل من تحت، أو سمّي أكلة تبدّلها بإيه، أو عدّل أسعارك في صفحة التغذية."


# --- helpers ------------------------------------------------------------------


def _lang(language: str | None) -> str:
    return "ar" if str(language or "").startswith("ar") else "en"


def _food_label(food: dict[str, Any], language: str) -> str:
    if _lang(language) == "ar":
        return str(food.get("arabic_name") or food.get("name") or food.get("id") or "")
    return str(food.get("name") or food.get("id") or "")


def _egp(value: Any) -> str:
    return f"{round(float(value or 0)):,}"


def _grams_label(grams: Any, language: str) -> str:
    amount = round(float(grams or 0))
    return f"{amount} جرام" if _lang(language) == "ar" else f"{amount} g"


def _strip_trailing_reason(text: str) -> str:
    cleaned = _RE_TRAILING_REASON.sub("", (text or "").strip()).strip(" ,،;.!?؟")
    cleaned = _RE_TRAILING_POLITE.sub("", cleaned).strip(" ,،;.!?؟")
    return cleaned


def _strip_trailing_meal_slot(text: str) -> tuple[str, str | None]:
    """Strip a trailing meal slot (breakfast/lunch/dinner/snacks) in EN/AR/Franco."""
    cleaned = (text or "").strip()
    norm = _RE_ARABIC_DIACRITICS.sub("", cleaned)
    for slot, pattern in _MEAL_SLOT_PATTERNS:
        match = pattern.search(norm)
        if match is not None:
            head = norm[: match.start()].strip(" ,،;.!?؟")
            if head:
                return head, slot
    return cleaned, None


def _clean_food_phrase(text: str) -> str:
    cleaned = _strip_trailing_reason(text)
    cleaned = _RE_LEADING_FOOD_FILLER.sub("", cleaned).strip(" ,،;.!?؟\"'«»")
    return cleaned


def _lookup_franco_alias(word: str) -> tuple[str, ...] | None:
    """Look up ``word`` in ``_FRANCO_FOOD_ALIASES`` by casefolded raw form
    (punctuation stripped) first, then by its normalized form.
    """
    raw = str(word or "").strip(" ,،;.!?؟\"'«»()[]{}:").casefold()
    if not raw:
        return None
    hit = _FRANCO_FOOD_ALIASES.get(raw)
    if hit is not None:
        return hit
    norm = normalize_food_query(raw)
    return _FRANCO_FOOD_ALIASES.get(norm) if norm else None


def _strip_al(word: str) -> str:
    return word[2:] if word.startswith("ال") and len(word) >= 4 else word


def _normalized_bare_tokens(phrase: str) -> list[str]:
    norm = normalize_food_query(phrase)
    tokens = []
    for tok in norm.split():
        if tok in {"el", "il"}:
            continue
        tokens.append(_strip_al(tok))
    return tokens


def _is_breaded_pane_phrase(phrase: str) -> bool:
    tokens = _normalized_bare_tokens(phrase)
    if not tokens:
        return False
    token_set = set(tokens)
    has_breaded = bool(token_set & _BREADED_MODIFIER_WORDS)
    if not has_breaded:
        return False
    return bool(token_set & _PANE_INDICATOR_WORDS) or "breaded" in token_set


def _is_skinless_pane_phrase(phrase: str) -> bool:
    if _is_breaded_pane_phrase(phrase):
        return False
    stripped = _RE_SKINLESS_PHRASE_MODIFIER.sub(" ", normalize_food_query(phrase))
    tokens = _normalized_bare_tokens(stripped)
    if not tokens:
        return False
    token_set = set(tokens)
    allowed = _PANE_INDICATOR_WORDS | _BREAST_WORDS | _CHICKEN_WORDS | _SKINLESS_BONELESS_MODIFIERS
    if not token_set <= allowed:
        return False
    has_pane = bool(token_set & _PANE_INDICATOR_WORDS)
    has_breast_and_chicken = bool(token_set & _BREAST_WORDS) and bool(token_set & _CHICKEN_WORDS)
    return has_pane or has_breast_and_chicken


def _swap_priority_food_ids(phrase: str) -> tuple[str, ...]:
    if _is_breaded_pane_phrase(phrase):
        return (_BREADED_CHICKEN_PANE_ID,)
    if _is_skinless_pane_phrase(phrase):
        return (_SKINLESS_CHICKEN_BREAST_ID,)
    return ()


def _swap_priority_queries(phrase: str) -> list[str]:
    if _is_breaded_pane_phrase(phrase):
        return ["Chicken pane", "فراخ بانيه"]
    if _is_skinless_pane_phrase(phrase):
        return ["صدور فراخ", "chicken breast"]
    return _franco_priority_queries(phrase)


def _franco_priority_queries(phrase: str) -> list[str]:
    """Franco alias terms that must win over prefix matches (e.g. 'moz' -> banana)."""
    priority: list[str] = []
    for token in str(phrase or "").split():
        mapped = _lookup_franco_alias(token)
        if mapped:
            for item in mapped:
                if item not in priority:
                    priority.append(item)
    return priority


def _fallback_queries(phrase: str) -> list[str]:
    """Singularized fallback query for English plurals."""
    norm = normalize_food_query(phrase)
    singular = singular_english(norm)
    return [singular] if singular and singular != norm else []


def _is_non_food_swap_side(phrase: str) -> bool:
    """True when ``phrase`` names a muscle group, day, time, goal, or training term."""
    text = _RE_ARABIC_DIACRITICS.sub("", str(phrase or "").strip())
    if not text:
        return True
    if _RE_TIME_EXPRESSION.search(text):
        return True
    if _RE_NON_FOOD_EN.search(text):
        return True
    if _RE_EN_AMBIGUOUS_BODY.search(text) and not _RE_EN_MEAT_WORD.search(text):
        return True
    if _RE_NON_FOOD_AR.search(text):
        return True
    if _RE_ARABIC_BARE_CHEST.search(text) and not _RE_ARABIC_POULTRY.search(text):
        return True
    return False


def _graph_swap_regexes():
    """Reuse the swap regexes defined in agent.assistant_graph without circular import."""
    from agent.assistant_graph import (
        RE_ARABIC_NAMED_SWAP,
        RE_ARABIC_REMOVE_AND_PUT,
        RE_ARABIC_SWAP_REQUEST,
        RE_EXPLICIT_SWAP,
        RE_FRANCO_NAMED_SWAP,
    )
    return (
        RE_ARABIC_NAMED_SWAP,
        RE_ARABIC_REMOVE_AND_PUT,
        RE_ARABIC_SWAP_REQUEST,
        RE_FRANCO_NAMED_SWAP,
        RE_EXPLICIT_SWAP,
    )


def _finalize_candidate(source_raw: str, target_raw: str) -> tuple[str, str, str | None] | None:
    target_no_meal, target_slot = _strip_trailing_meal_slot(_strip_trailing_reason(target_raw))
    source_no_meal, source_slot = _strip_trailing_meal_slot(_strip_trailing_reason(source_raw))
    source = _clean_food_phrase(source_no_meal)
    target = _clean_food_phrase(target_no_meal)
    if not source or not target:
        return None
    return source, target, target_slot or source_slot


def extract_swap_candidates(query: str) -> list[tuple[str, str, str | None]]:
    """Return all ``(source, target, requested_slot)`` candidates for a swap wording.

    For Arabic named swaps, considers every « ب…» split point so sources or
    targets containing words starting with «ب» (e.g. «بياض بيض بتونة») split cleanly.
    """
    raw = str(query or "").strip()
    if not raw or len(raw) > 260:
        return []
    stripped = _strip_trailing_reason(raw)
    if not stripped:
        return []

    re_ar_named, re_ar_remove_put, _re_ar_req, re_franco_named, re_en_explicit = _graph_swap_regexes()
    norm_ar = _RE_ARABIC_DIACRITICS.sub("", stripped)
    norm_ar_no_can = _RE_LEADING_CAN_AR.sub("", norm_ar).strip()

    candidates: list[tuple[str, str, str | None]] = []
    seen: set[tuple[str, str, str | None]] = set()

    def _add(src: str, tgt: str) -> None:
        item = _finalize_candidate(src, tgt)
        if item is not None and item not in seen:
            seen.add(item)
            candidates.append(item)

    # 1. Simple «بدل ما آكل X خليها Y» before the generic Arabic prefix so «بدل »
    #    doesn't swallow «ما آكل» and split on the «ب» of «بياض» (#1).
    match = _RE_ARABIC_INSTEAD_OF_EATING.fullmatch(norm_ar)
    if match is not None:
        _add(match.group("source"), match.group("target"))
        return candidates

    # 2. Arabic named swap: match our prefix (including plain alef and attached لي/ي)
    #    and consider every « ب…» / preposition split point (#1, #3).
    prefix_match = _RE_ARABIC_SWAP_PREFIX.match(norm_ar)
    if prefix_match is not None:
        body = norm_ar[prefix_match.end():].strip(" .!?؟")
        for split_match in _RE_ARABIC_SPLIT_POINT.finditer(body):
            src_part = body[: split_match.start()].strip()
            tgt_part = body[split_match.end():].strip()
            if src_part and tgt_part:
                _add(src_part, tgt_part)
        if candidates:
            return candidates
        m = re_ar_named.fullmatch(norm_ar) or re_ar_named.fullmatch(norm_ar_no_can)
        if m is not None:
            _add(m.group("source"), m.group("target"))
            return candidates

    # 3. Arabic remove-and-put (reuses RE_ARABIC_REMOVE_AND_PUT).
    if re_ar_remove_put.search(norm_ar):
        match = _RE_ARABIC_REMOVE_PUT_PARTS.fullmatch(norm_ar)
        if match is not None:
            _add(match.group("source"), match.group("target"))
            return candidates

    # 4. Franco named swap (reuses RE_FRANCO_NAMED_SWAP) and Franco remove-and-put.
    for pattern in (re_franco_named, _RE_FRANCO_REMOVE_PUT):
        match = pattern.fullmatch(stripped)
        if match is not None:
            _add(match.group("source"), match.group("target"))
            return candidates

    # 5. English explicit swap (reuses RE_EXPLICIT_SWAP) and "swap out X for Y".
    en_text = _RE_LEADING_CAN_EN.sub("", stripped).strip()
    for pattern in (_RE_EN_SWAP_OUT, re_en_explicit):
        match = pattern.search(en_text)
        if match is not None:
            _add(match.group("source"), match.group("target"))
            return candidates

    return candidates


def extract_swap_parts(query: str) -> tuple[str, str] | None:
    """First ``(source, target)`` pair extracted from ``query``, or ``None``."""
    cands = extract_swap_candidates(query)
    if not cands:
        return None
    return cands[0][0], cands[0][1]


def _is_program_exercise(phrase: str, program: Any) -> bool:
    if program is None or not phrase:
        return False
    days = list(getattr(program, "days", None) or [])
    if not days:
        return False
    if whole_word_program_matches(days, phrase):
        return True
    singular = singular_exercise_words(phrase)
    if singular != phrase and whole_word_program_matches(days, singular):
        return True
    if resolve_arabic_program_exercise(program, phrase) is not None:
        return True
    return False


def _is_library_exercise(phrase: str, store: Any) -> bool:
    if store is None or not phrase:
        return False
    if unique_library_exercise_id(phrase, store) is not None:
        return True
    if whole_word_library_hits(phrase, store):
        return True
    singular = singular_exercise_words(phrase)
    if singular != phrase:
        if unique_library_exercise_id(singular, store) is not None:
            return True
        if whole_word_library_hits(singular, store):
            return True
    return False


def _fuzzy_token_match(query_norm: str, target_texts: list[str]) -> bool:
    q_tokens = [tok for tok in query_norm.split() if tok]
    if not q_tokens:
        return False
    candidate_tokens = [
        tok for text in target_texts for tok in text.split() if tok
    ]
    if not candidate_tokens:
        return False
    for q_tok in q_tokens:
        min_len = 3 if _RE_ARABIC_SCRIPT.search(q_tok) else 4
        if len(q_tok) < min_len:
            if q_tok not in candidate_tokens:
                return False
            continue
        q_stripped = q_tok[2:] if q_tok.startswith("ال") and len(q_tok) >= 4 else q_tok
        best = max(
            (
                difflib.SequenceMatcher(
                    None,
                    q_stripped,
                    c_tok[2:] if c_tok.startswith("ال") and len(c_tok) >= 4 else c_tok,
                ).ratio()
                for c_tok in candidate_tokens
            ),
            default=0.0,
        )
        if best < 0.78:
            return False
    return True


def match_plan_food(source_phrase: str, plan_foods_list: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Match ``source_phrase`` against the active plan's foods only."""
    priority = [normalize_food_query(q) for q in _franco_priority_queries(source_phrase)]
    raw_norm = normalize_food_query(source_phrase)
    fallbacks = [normalize_food_query(q) for q in _fallback_queries(source_phrase)]
    queries = list(dict.fromkeys(q for q in (*priority, raw_norm, *fallbacks) if q))
    if not queries:
        return []

    def _score_for(query_list: list[str]) -> list[tuple[int, dict[str, Any]]]:
        scored: list[tuple[int, dict[str, Any]]] = []
        for food in plan_foods_list:
            names = [normalize_food_query(food.get("name") or "")]
            if food.get("arabic_name"):
                names.append(normalize_food_query(food["arabic_name"]))
            aliases = [
                normalize_food_query(alias)
                for alias in (*(food.get("aliases_en") or ()), *(food.get("aliases_ar") or ()))
                if alias
            ]
            best_rank: int | None = None
            for q in query_list:
                rank = food_match_rank(names, aliases, q)
                if rank is not None and (best_rank is None or rank < best_rank):
                    best_rank = rank
            if best_rank is not None:
                scored.append((best_rank, food))
        return scored

    # Franco aliases win over prefix/substring matches on the raw token.
    if priority:
        p_scored = _score_for([q for q in priority if q])
        if p_scored:
            min_rank = min(rank for rank, _ in p_scored)
            return [food for rank, food in p_scored if rank == min_rank]

    scored = _score_for(queries)
    if scored:
        min_rank = min(rank for rank, _ in scored)
        return [food for rank, food in scored if rank == min_rank]

    # Typo / misspelling fallback on plan foods only.
    fuzzy_hits: list[dict[str, Any]] = []
    for food in plan_foods_list:
        texts = [normalize_food_query(food.get("name") or "")]
        if food.get("arabic_name"):
            texts.append(normalize_food_query(food["arabic_name"]))
        texts.extend(
            normalize_food_query(alias)
            for alias in (*(food.get("aliases_en") or ()), *(food.get("aliases_ar") or ()))
            if alias
        )
        if any(_fuzzy_token_match(q, texts) for q in queries):
            fuzzy_hits.append(food)
    return fuzzy_hits


def _word_tokens(text: str) -> set[str]:
    norm = normalize_food_query(text)
    tokens: set[str] = set()
    for tok in norm.split():
        tokens.add(tok)
        if tok.startswith("ال") and len(tok) >= 4:
            tokens.add(tok[2:])
        sing = singular_english(tok)
        if sing != tok:
            tokens.add(sing)
    return tokens


def _food_whole_word_matches(food: dict[str, Any], query: str) -> bool:
    q_tokens = _word_tokens(query)
    if not q_tokens:
        return False
    texts = [
        food.get("name") or "",
        food.get("arabic_name") or "",
        *(food.get("aliases_en") or ()),
        *(food.get("aliases_ar") or ()),
    ]
    for text in texts:
        if not text:
            continue
        f_tokens = _word_tokens(text)
        # Every query word (normalized) must match a whole word in the food's name or alias.
        raw_q = [tok for tok in normalize_food_query(query).split() if tok]
        if raw_q and all(
            (
                tok in f_tokens
                or (tok.startswith("ال") and len(tok) >= 4 and tok[2:] in f_tokens)
                or singular_english(tok) in f_tokens
            )
            for tok in raw_q
        ):
            return True
    return False


def _library_has_food(phrase: str, store: Any, *, whole_word: bool = False) -> bool:
    if store is None or not callable(getattr(store, "search_food_library", None)):
        return False
    queries = [
        q for q in (*_swap_priority_queries(phrase), phrase, *_fallback_queries(phrase))
        if str(q or "").strip()
    ]
    for q in queries:
        hits = store.search_food_library(q, limit=20)
        if not hits:
            continue
        if not whole_word:
            return True
        if any(_food_whole_word_matches(food, q) for food in hits):
            return True
    return False


def _is_cancel_reply(query: str, yes_no_parser: Any) -> bool:
    raw = str(query or "").strip()
    if not raw:
        return False
    if yes_no_parser is not None and yes_no_parser(raw) == "no":
        return True
    norm = normalize_food_query(raw)
    lowered = raw.strip(" ,،;.!?؟\"'«»").casefold()
    return norm in _CANCEL_PHRASES or lowered in _CANCEL_PHRASES


def _clean_typed_food_answer(query: str) -> str:
    text = _strip_trailing_reason(str(query or "").strip())
    text = _RE_ARABIC_DIACRITICS.sub("", text)
    for _ in range(4):
        updated = _RE_LEADING_TYPED_ANSWER.sub("", text).strip(" ,،;.!?؟\"'«»")
        if updated == text:
            break
        text = updated
    return _clean_food_phrase(text)


def _phrase_has_library_food_word(phrase: str, store: Any) -> bool:
    if not phrase or store is None:
        return False
    if _swap_priority_food_ids(phrase):
        return True
    if _library_has_food(phrase, store, whole_word=True):
        return True
    for raw_token in phrase.split():
        token = raw_token.strip(" ,،;.!?؟\"'«»()[]{}:")
        if not token:
            continue
        mapped = _lookup_franco_alias(token)
        if mapped:
            if any(_library_has_food(alias, store, whole_word=True) for alias in mapped):
                return True
            continue
        norm_tok = normalize_food_query(token)
        if len(norm_tok) < 2:
            continue
        if _library_has_food(token, store, whole_word=True):
            return True
    return False


def _is_not_found_complaint(query: str) -> bool:
    raw = _RE_ARABIC_DIACRITICS.sub("", str(query or "").strip())
    if not raw:
        return False
    norm = normalize_food_query(raw)
    return bool(
        _RE_NOT_FOUND_COMPLAINT_AR.search(raw)
        or _RE_NOT_FOUND_COMPLAINT_AR.search(norm)
        or _RE_NOT_FOUND_COMPLAINT_EN.search(raw)
        or _RE_NOT_FOUND_COMPLAINT_FRANCO.search(raw)
    )


def _extract_complaint_food_words(text: str, store: Any) -> tuple[list[str], tuple[str, ...]]:
    """Extract food words (and any swap-priority food ids) from a complaint or phrase."""
    found_words: list[str] = []
    priority_ids: list[str] = []
    seen_words: set[str] = set()
    for raw_token in str(text or "").split():
        token = raw_token.strip(" ,،;.!?؟\"'«»()[]{}:")
        if not token:
            continue
        norm_tok = normalize_food_query(token)
        bare = _strip_al(norm_tok)
        if not norm_tok or norm_tok in _COMPLAINT_NON_FOOD_WORDS or bare in _COMPLAINT_NON_FOOD_WORDS:
            continue
        pids = _swap_priority_food_ids(token)
        if pids:
            for pid in pids:
                if pid not in priority_ids:
                    priority_ids.append(pid)
            if norm_tok not in seen_words:
                seen_words.add(norm_tok)
                found_words.append(token)
            continue
        if _lookup_franco_alias(token) is not None or (
            len(norm_tok) >= 3 and _library_has_food(token, store, whole_word=True)
        ):
            if norm_tok not in seen_words:
                seen_words.add(norm_tok)
                found_words.append(token)
    return found_words, tuple(priority_ids)


def choose_swap_candidate(
    candidates: list[tuple[str, str, str | None]],
    plan_foods_list: list[dict[str, Any]],
    store: Any,
) -> tuple[str, str, str | None, list[dict[str, Any]]]:
    """Pick the best ``(source, target, slot, matched_sources)`` among split candidates.

    Prefers a candidate whose source matches a plan food and whose target finds a
    library food, breaking ties by longest source.
    """
    best_both: list[tuple[int, str, str, str | None, list[dict[str, Any]]]] = []
    best_source_only: list[tuple[int, str, str, str | None, list[dict[str, Any]]]] = []
    best_lib_both: list[tuple[int, str, str, str | None]] = []

    for source, target, slot in candidates:
        matched = match_plan_food(source, plan_foods_list) if plan_foods_list else []
        if matched:
            if _library_has_food(target, store):
                best_both.append((len(source), source, target, slot, matched))
            else:
                best_source_only.append((len(source), source, target, slot, matched))
        elif _library_has_food(source, store, whole_word=True) and _library_has_food(
            target, store, whole_word=True
        ):
            best_lib_both.append((len(source), source, target, slot))

    if best_both:
        best_both.sort(key=lambda item: -item[0])
        _, src, tgt, slot, matched = best_both[0]
        return src, tgt, slot, matched
    if best_source_only:
        best_source_only.sort(key=lambda item: -item[0])
        _, src, tgt, slot, matched = best_source_only[0]
        return src, tgt, slot, matched
    if best_lib_both:
        best_lib_both.sort(key=lambda item: -item[0])
        _, src, tgt, slot = best_lib_both[0]
        return src, tgt, slot, []
    src, tgt, slot = candidates[0]
    return src, tgt, slot, []


def _is_known_food_word(word: str) -> bool:
    raw = str(word or "").strip(" ,،;.!?؟\"'«»()[]{}:").casefold()
    if not raw:
        return False
    if _lookup_franco_alias(raw) is not None:
        return True
    if raw in _PLAIN_EN_FOOD_WORDS or singular_english(raw) in _PLAIN_EN_FOOD_WORDS:
        return True
    norm = normalize_food_query(raw)
    return bool(norm) and (
        norm in _PLAIN_EN_FOOD_WORDS or singular_english(norm) in _PLAIN_EN_FOOD_WORDS
    )


def _phrase_has_known_food_word(phrase: str) -> bool:
    tokens = [tok for tok in str(phrase or "").split() if tok.strip(" ,،;.!?؟\"'«»()[]{}:")]
    return bool(tokens) and any(_is_known_food_word(tok) for tok in tokens)


def _phrase_only_known_food_words(phrase: str) -> bool:
    tokens = [
        tok.strip(" ,،;.!?؟\"'«»()[]{}:").casefold()
        for tok in str(phrase or "").split()
    ]
    tokens = [tok for tok in tokens if tok]
    return bool(tokens) and all(
        tok in {"el", "il"} or _is_known_food_word(tok) for tok in tokens
    )


def _parse_franco_food_swap(query: str) -> tuple[str, str] | None:
    raw = str(query or "").strip()
    if not raw or len(raw) > 260 or _RE_ARABIC_SCRIPT.search(raw):
        return None
    stripped = _strip_trailing_reason(raw)
    if not stripped:
        return None
    _, _, _, re_franco_named, _ = _graph_swap_regexes()
    match = re_franco_named.fullmatch(stripped) or _RE_FRANCO_REMOVE_PUT.fullmatch(stripped)
    if match is None:
        return None
    finalized = _finalize_candidate(match.group("source"), match.group("target"))
    if finalized is None:
        return None
    source, target, _slot = finalized
    if _is_non_food_swap_side(source) or _is_non_food_swap_side(target):
        return None
    return source, target


def is_franco_food_swap_request(query: str) -> bool:
    """Pure exemption for ``_clinical_turn_metadata`` (#2): True only when the
    text parses as one Franco swap AND both sides name foods (no store access).
    """
    parsed = _parse_franco_food_swap(query)
    if parsed is None:
        return False
    source, target = parsed
    return _phrase_has_known_food_word(source) and _phrase_has_known_food_word(target)


def franco_food_swap_reason_is_benign(query: str) -> bool:
    """True when the trailing reason (if any) uses only the closed list of benign
    reason connectors, fillers, and cost/diet words, AND every word of both food
    names is a known food word or ``el``/``il``. Any unknown word returns False.
    """
    raw = str(query or "").strip()
    match = _RE_TRAILING_REASON.search(raw)
    if match is not None:
        reason = match.group(0).strip(" ,،;.!?؟")
        words = [w.strip(" ,،;.!?؟\"'«»").casefold() for w in reason.split()]
        words = [w for w in words if w]
        if not all(w in _FRANCO_BENIGN_REASON_WORDS for w in words):
            return False
    parsed = _parse_franco_food_swap(raw)
    if parsed is None:
        return False
    source, target = parsed
    return _phrase_only_known_food_words(source) and _phrase_only_known_food_words(target)


def is_food_naming_arabic_request(query: str) -> bool:
    """Guard for ``_is_program_change_request``: True only when a food, meal, or
    the diet/Nutrition plan is what the Arabic request is changing (#1151 A.7 / #4).
    """
    text = _RE_ARABIC_DIACRITICS.sub("", str(query or ""))
    if not _RE_ARABIC_SCRIPT.search(text):
        return False
    if _RE_NON_FOOD_AR.search(text):
        return False
    if _RE_ARABIC_BARE_CHEST.search(text) and not _RE_ARABIC_POULTRY.search(text):
        return False
    if _RE_ARABIC_WHOLE_DIET.search(text):
        return True
    if _RE_ARABIC_FOOD_CHANGE_TARGET.search(text):
        return True
    if _RE_ARABIC_INSTEAD_OF_EATING.fullmatch(_strip_trailing_reason(text)):
        return True
    return False


# --- Part B detection helpers -------------------------------------------------


def is_unchanged_budget_reply(text: str) -> bool:
    from agent.assistant_graph import _NUTRITION_BUDGET_TEXT

    cleaned = (text or "").strip()
    if not cleaned:
        return False
    return cleaned.startswith(_NUTRITION_BUDGET_TEXT["unchanged"][0]) or cleaned.startswith(
        _NUTRITION_BUDGET_TEXT["unchanged"][1]
    )


def is_budget_options_reply(text: str) -> bool:
    cleaned = (text or "").strip()
    if not cleaned:
        return False
    return (
        cleaned.startswith(_BUDGET_OPTIONS_HEAD_EN)
        or cleaned.startswith(_BUDGET_OPTIONS_HEAD_AR)
        or cleaned.startswith(_BUDGET_NONE_HEAD_EN)
        or cleaned.startswith(_BUDGET_NONE_HEAD_AR)
    )


def is_budget_third_reply(text: str) -> bool:
    cleaned = (text or "").strip()
    if not cleaned:
        return False
    return (
        cleaned.startswith(_BUDGET_THIRD_HEAD_EN)
        or cleaned.startswith(_BUDGET_THIRD_HEAD_AR)
        or cleaned.startswith(_BUDGET_THIRD_NONE_HEAD_EN)
        or cleaned.startswith(_BUDGET_THIRD_NONE_HEAD_AR)
        or cleaned.startswith(_BUDGET_FOURTH_HEAD_EN)
        or cleaned.startswith(_BUDGET_FOURTH_HEAD_AR)
    )


def budget_followup_stage(previous_assistant_text: str) -> str | None:
    """Return the Part B stage for a follow-up after an unchanged budget reply."""
    if is_unchanged_budget_reply(previous_assistant_text):
        return "options"
    if is_budget_options_reply(previous_assistant_text):
        return "third"
    if is_budget_third_reply(previous_assistant_text):
        return "fourth"
    return None


def is_budget_unchanged_followup(query: str, previous_assistant_text: str) -> str | None:
    """Return ``'options'``, ``'third'``, or ``'fourth'`` when the Player follows up."""
    mode = budget_followup_stage(previous_assistant_text)
    if mode is None:
        return None
    text = _RE_ARABIC_DIACRITICS.sub("", str(query or "").strip())
    if not text:
        return None
    if (
        _RE_BUDGET_FOLLOWUP_EN.search(text)
        or _RE_BUDGET_FOLLOWUP_AR.search(text)
        or _RE_BUDGET_FOLLOWUP_FRANCO.search(text)
    ):
        return mode
    return None


# --- pending offer & question routing -----------------------------------------


def _latest_assistant_text(messages: Sequence[BaseMessage]) -> str:
    for item in reversed(messages[:-1]):
        if isinstance(item, AIMessage):
            content = item.content
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                return "".join(
                    part.get("text", "") if isinstance(part, dict) else str(part)
                    for part in content
                )
    return ""


def _latest_assistant_actions(messages: Sequence[BaseMessage]) -> list[dict[str, Any]]:
    for item in reversed(messages[:-1]):
        if isinstance(item, AIMessage):
            kwargs = getattr(item, "additional_kwargs", None) or {}
            actions = kwargs.get("reply_actions")
            if isinstance(actions, list):
                return actions
            return []
    return []


def _match_question_choice(query: str, choices: list[dict[str, Any]]) -> dict[str, Any] | None:
    raw = str(query or "").strip()
    if not raw or not choices:
        return None
    lowered = raw.casefold()
    norm = normalize_food_query(raw)

    # 1. Exact button answer match.
    for choice in choices:
        if str(choice.get("answer") or "").strip().casefold() == lowered:
            return choice

    # 2. 1-based numeric index match.
    if lowered.isdigit():
        idx = int(lowered) - 1
        if 0 <= idx < len(choices):
            return choices[idx]

    # 3. "all" / "all of them" / "كلهم" / "الكل".
    if lowered in {"all", "all of them", "both", "every meal"} or norm in {"كلهم", "الكل", "كل الوجبات"}:
        for choice in choices:
            if choice.get("answer") == "meal:all":
                return choice

    # 4. Label match (EN or AR).
    for choice in choices:
        for key in ("label_en", "label_ar"):
            label = str(choice.get(key) or "").strip()
            if not label:
                continue
            if label.casefold() == lowered or normalize_food_query(label) == norm:
                return choice
    return None


def peek_matching_open_question(
    messages: Sequence[BaseMessage],
    ledger: Any,
) -> dict[str, Any] | None:
    """Return an active ``choose_target`` or ``choose_source`` question if it is the
    latest assistant turn, without clearing it (#1171)."""
    if ledger is None:
        return None
    pending_q = ledger.get_pending_food_swap_question()
    if pending_q is None:
        return None
    if pending_q.get("mode") not in {"choose_target", "choose_source"}:
        return None
    latest_text = _latest_assistant_text(messages)
    latest_actions = _latest_assistant_actions(messages)
    matches_turn = (
        latest_text.strip() == str(pending_q.get("offer_text") or "").strip()
        or actions_have_offer_id(latest_actions, pending_q.get("offer_id"))
    )
    return dict(pending_q) if matches_turn else None


def is_open_question_answer(
    query: str,
    pending_q: dict[str, Any] | None,
    ledger: Any,
    store: Any,
) -> bool:
    """True when ``query`` answers an open ``choose_target`` or ``choose_source``
    question via choice, cancel, complaint, or typed food answer (#1171)."""
    if not pending_q:
        return False
    if _match_question_choice(query, list(pending_q.get("choices") or [])) is not None:
        return True
    if _is_cancel_reply(query, None):
        return True
    return fallback_pending_question_route(query, pending_q, ledger, store) is not None


def fallback_pending_question_route(
    query: str,
    pending_q: dict[str, Any] | None,
    ledger: Any,
    store: Any,
) -> dict[str, Any] | None:
    """Handle a typed answer or 'not found' complaint for an open ``choose_target``
    or ``choose_source`` question only after every other route has passed (#1171)."""
    if not pending_q or ledger is None or store is None:
        return None
    mode = pending_q.get("mode")
    raw = str(query or "").strip()
    if not raw:
        return None

    # Point 3: questioning/complaining about a "not found" or "closest" reply.
    if (
        mode == "choose_target"
        and pending_q.get("reason") in {"not_found", "closest"}
        and _is_not_found_complaint(raw)
    ):
        return {
            "intent": "food_swap",
            "intent_metadata": {
                "action": "not_found_complaint",
                "pending_q": pending_q,
                "query": raw,
                "language": pending_q.get("language"),
            },
        }

    # Point 2: short typed food name (at most 6 words) answering choose_target / choose_source.
    raw_words = [w for w in raw.split() if w.strip(" ,،;.!?؟\"'«»()[]{}:")]
    if not (1 <= len(raw_words) <= 6):
        return None
    raw_no_diacritics = _RE_ARABIC_DIACRITICS.sub("", raw)
    if _RE_TYPED_ANSWER_GENERAL_QUESTION.search(raw_no_diacritics):
        return None

    cleaned = _clean_typed_food_answer(raw)
    if not cleaned or _is_non_food_swap_side(cleaned):
        return None
    if not _is_skinless_pane_phrase(cleaned) and _RE_TYPED_ANSWER_NEGATION.search(raw_no_diacritics):
        return None

    if mode == "choose_target":
        if not _phrase_has_library_food_word(cleaned, store):
            return None
        return {
            "intent": "food_swap",
            "intent_metadata": {
                "action": "typed_target_reply",
                "plan_id": pending_q.get("plan_id"),
                "source_id": pending_q.get("source_id"),
                "slots": pending_q.get("slots"),
                "requested_slot": pending_q.get("requested_slot"),
                "target_phrase": cleaned,
                "language": pending_q.get("language"),
            },
        }

    if mode == "choose_source":
        pf = food_swaps_service.plan_foods(ledger)
        if pf["state"] != "ready":
            return None
        matched = match_plan_food(cleaned, pf.get("foods", []))
        if len(matched) == 1:
            return {
                "intent": "food_swap",
                "intent_metadata": {
                    "action": "question_reply",
                    "mode": "choose_source",
                    "plan_id": pending_q.get("plan_id"),
                    "target_phrase": pending_q.get("target_phrase"),
                    "requested_slot": pending_q.get("requested_slot"),
                    "chosen": {"food_id": matched[0]["id"]},
                    "language": pending_q.get("language"),
                },
            }

    return None


def pending_route(
    query: str,
    messages: Sequence[BaseMessage],
    ledger: Any,
    yes_no_parser: Any,
) -> dict[str, Any] | None:
    """Handle a reply to a pending ``food_swap`` offer or ``food_swap_question``."""
    if ledger is None:
        return None

    latest_text = _latest_assistant_text(messages)
    latest_actions = _latest_assistant_actions(messages)

    pending_offer = ledger.get_pending_food_swap()
    if pending_offer is not None:
        button_decision, is_button = parse_offer_decision(query, pending_offer.get("offer_id"))
        if is_button and button_decision is None:
            return None
        answer = button_decision if is_button else yes_no_parser(query)
        matches_turn = (
            is_button
            or latest_text.strip() == str(pending_offer.get("offer_text") or "").strip()
            or actions_have_offer_id(latest_actions, pending_offer.get("offer_id"))
        )
        if answer is not None and matches_turn:
            amounts = pending_offer.get("amounts")
            if answer == "yes" and amounts:
                return {
                    "intent": "food_swap",
                    "intent_metadata": {
                        "action": "amounts_confirm",
                        "plan_id": pending_offer.get("plan_id"),
                        "amounts": amounts,
                        "language": pending_offer.get("language"),
                    },
                }
            if answer == "yes":
                return {
                    "intent": "food_swap",
                    "intent_metadata": {
                        "action": "confirm",
                        "plan_id": pending_offer.get("plan_id"),
                        "swaps": pending_offer.get("swaps") or [],
                        "language": pending_offer.get("language"),
                    },
                }
            ledger.clear_pending_food_swap()
            lang = _lang(pending_offer.get("language"))
            cancelled = (
                "تمام، ألغيت تبديل الأكلة. مفيش حاجة اتغيرت."
                if lang == "ar"
                else "Okay, I cancelled the food swap. Nothing changed."
            )
            if amounts:
                cancelled = (
                    "تمام، سيبت الكميات زي ما هي. مفيش حاجة اتغيرت."
                    if lang == "ar"
                    else "Okay, I left the amounts as they were. Nothing changed."
                )
            return {
                "intent": "telemetry_intercept",
                "intent_metadata": {"response_content": cancelled},
            }
        ledger.clear_pending_food_swap()
        return None

    pending_q = ledger.get_pending_food_swap_question()
    if pending_q is not None:
        matches_turn = (
            latest_text.strip() == str(pending_q.get("offer_text") or "").strip()
            or actions_have_offer_id(latest_actions, pending_q.get("offer_id"))
        )
        choices = list(pending_q.get("choices") or [])
        chosen = _match_question_choice(query, choices) if matches_turn else None
        if chosen is not None:
            ledger.clear_pending_food_swap_question()
            return {
                "intent": "food_swap",
                "intent_metadata": {
                    "action": "question_reply",
                    "mode": pending_q.get("mode"),
                    "plan_id": pending_q.get("plan_id"),
                    "source_id": pending_q.get("source_id"),
                    "target_id": pending_q.get("target_id"),
                    "target_phrase": pending_q.get("target_phrase"),
                    "requested_slot": pending_q.get("requested_slot"),
                    "slots": pending_q.get("slots"),
                    "chosen": chosen,
                    "language": pending_q.get("language"),
                },
            }
        if matches_turn and _is_cancel_reply(query, yes_no_parser):
            ledger.clear_pending_food_swap_question()
            lang = _lang(pending_q.get("language"))
            cancelled = (
                "تمام، ألغيت تبديل الأكلة. مفيش حاجة اتغيرت."
                if lang == "ar"
                else "Okay, I cancelled the food swap. Nothing changed."
            )
            return {
                "intent": "telemetry_intercept",
                "intent_metadata": {"response_content": cancelled},
            }
        ledger.clear_pending_food_swap_question()
        return None

    return None


# --- detection & routing ------------------------------------------------------


def _is_other_nutrition_route(query: str) -> bool:
    from agent.assistant_graph import (
        _is_nutrition_budget_request,
        _is_nutrition_cost_question,
        _is_nutrition_rebuild_request,
    )

    return bool(
        _is_nutrition_budget_request(query)
        or _is_nutrition_cost_question(query)
        or _is_nutrition_rebuild_request(query)
    )


def route_food_swap(
    query: str,
    ledger: Any,
    store: Any,
    program: Any,
) -> dict[str, Any] | None:
    """Detect a food swap request in Arabic, Franco, or English.

    Runs after clinical/safety/pending checks and before program-change and
    ``nutrition_budget`` routing. Exercise swaps always return ``None``.
    """
    if ledger is None or store is None:
        return None

    from agent import meal_amounts_chat

    amounts_route = meal_amounts_chat.route(query, ledger, store)
    if amounts_route is not None:
        return amounts_route

    candidates = extract_swap_candidates(query)
    if candidates:
        pf = food_swaps_service.plan_foods(ledger)
        plan_state = pf["state"]
        plan_foods_list = pf.get("foods", []) if plan_state == "ready" else []

        source_phrase, target_phrase, requested_slot, matched_sources = choose_swap_candidate(
            candidates, plan_foods_list, store
        )

        # Non-food sides (muscles, days, times, goals, training terms) never route here (#4b).
        if _is_non_food_swap_side(source_phrase) or _is_non_food_swap_side(target_phrase):
            return None

        # Exercise swap always wins when source is on the active program.
        if _is_program_exercise(source_phrase, program):
            return None

        if plan_state == "ready":
            if matched_sources:
                # If the words match both a food and an exercise, keep it an exercise swap.
                if _is_library_exercise(source_phrase, store) and _is_library_exercise(target_phrase, store):
                    return None
                return {
                    "intent": "food_swap",
                    "intent_metadata": {
                        "action": "request",
                        "source_phrase": source_phrase,
                        "target_phrase": target_phrase,
                        "requested_slot": requested_slot,
                        "matched_source_ids": [f["id"] for f in matched_sources],
                    },
                }
            # Source not in active plan: BOTH sides must name library foods by whole-word match (#4b).
            if (
                not _is_library_exercise(source_phrase, store)
                and _library_has_food(source_phrase, store, whole_word=True)
                and _library_has_food(target_phrase, store, whole_word=True)
            ):
                return {
                    "intent": "food_swap",
                    "intent_metadata": {
                        "action": "source_not_in_plan",
                        "source_phrase": source_phrase,
                        "target_phrase": target_phrase,
                    },
                }
            return None

        # No active Nutrition plan, meals off, Coach authority, or restrictions changed:
        # BOTH words must clearly name library foods by whole-word match (#4b).
        if (
            not _is_library_exercise(source_phrase, store)
            and _library_has_food(source_phrase, store, whole_word=True)
            and _library_has_food(target_phrase, store, whole_word=True)
        ):
            return {
                "intent": "food_swap",
                "intent_metadata": {
                    "action": "plan_unavailable",
                    "plan_state": plan_state,
                    "source_phrase": source_phrase,
                    "target_phrase": target_phrase,
                },
            }
        return None

    # Part A.7 / #4a / #4: only clarify for a real Arabic swap directive naming a food/meal,
    # never for questions, «من غير», budget, cost, or nutrition-rebuild requests.
    if _is_other_nutrition_route(query):
        return None
    norm_ar = _RE_ARABIC_DIACRITICS.sub("", str(query or "").strip())
    if (
        not _RE_ARABIC_SCRIPT.search(norm_ar)
        or _RE_ARABIC_QUESTION.search(norm_ar)
        or _RE_ARABIC_WITHOUT.search(norm_ar)
    ):
        return None
    _, _, re_ar_req, _, _ = _graph_swap_regexes()
    is_directive = bool(
        re_ar_req.search(norm_ar)
        or _RE_ARABIC_SWAP_PREFIX.match(norm_ar)
        or _RE_ARABIC_REMOVE_START.match(norm_ar)
    )
    if is_directive and _RE_ARABIC_WHOLE_DIET.search(norm_ar) and not _RE_NON_FOOD_AR.search(norm_ar):
        return {
            "intent": "food_swap",
            "intent_metadata": {"action": "whole_diet_question"},
        }
    if is_directive and is_food_naming_arabic_request(norm_ar):
        return {
            "intent": "food_swap",
            "intent_metadata": {"action": "clarify_food"},
        }
    return None


# --- reply formatters ---------------------------------------------------------


def _finalize(text: str) -> str:
    from agent.assistant_graph import finalize_coach_output

    return finalize_coach_output(text)


def _organ_meat_warning_text(preview: dict[str, Any], language: str) -> str | None:
    """One organ-meat warning at most; weekly days warning replaces the 1-meal/day note."""
    arabic = _lang(language) == "ar"
    if preview.get("organ_meat_over_days"):
        days_count = int(preview.get("organ_meat_days_per_week") or 0)
        is_liver = bool(preview.get("organ_meat_is_liver"))
        if arabic:
            limit_phrase = (
                "يومين في الأسبوع"
                if MAX_ORGAN_MEAT_DAYS_PER_WEEK == 2
                else f"{MAX_ORGAN_MEAT_DAYS_PER_WEEK} أيام في الأسبوع"
            )
            text = (
                f"خلي بالك: ده هيحط الكبدة أو القوانص في {days_count} أيام في الأسبوع. "
                f"نصيحة MAYOS إنها متزيدش عن {limit_phrase}، "
                "وتقدر تسجّل بروتين تاني في باقي الأيام. "
                "لو عندك نقرس أو يوريك أسيد عالي أو كوليسترول عالي، اسأل دكتور الأول."
            )
            if is_liver:
                text += " وبلاش كبدة في الحمل."
            return text
        text = (
            f"Heads up: this puts organ meat on {days_count} days a week. "
            f"MAYOS advises at most {MAX_ORGAN_MEAT_DAYS_PER_WEEK} days a week, "
            "so you can log another protein on the other days. "
            "If you have gout, high uric acid, or high cholesterol, ask a doctor first."
        )
        if is_liver:
            text += " Avoid liver in pregnancy."
        return text

    if preview.get("organ_meat_over_limit"):
        return (
            "ملحوظة: الخطة التلقائية بتخلي الكبدة والقوانص وجبة واحدة في اليوم، بس اختيارك مسموح عادي."
            if arabic
            else "Note: automatic plans keep organ meats to 1 meal a day, but your own choice is allowed."
        )
    return None


def _format_adjusted_sentence(adjusted_foods: list[dict[str, Any]], language: str) -> str:
    """One short sentence naming other meal foods whose amounts changed (#1198)."""
    if not adjusted_foods:
        return ""
    arabic = _lang(language) == "ar"
    parts = []
    for item in adjusted_foods:
        name = (
            item.get("arabic_name") or item.get("name") or item.get("food_id")
            if arabic else item.get("name") or item.get("food_id")
        )
        before_g = _grams_label(item.get("grams_before"), language)
        after_g = _grams_label(item.get("grams_after"), language)
        if not item.get("grams_before"):  # a small side joins the meal (#1220)
            parts.append(f"هنضيف {name} ({after_g})" if arabic else f"{name} is added ({after_g})")
        elif not item.get("grams_after"):
            parts.append(f"{name} مش هيبقى في الوجبة" if arabic else f"{name} is no longer added")
        elif arabic:
            parts.append(f"{name} هيتعدل من {before_g} لـ {after_g}")
        else:
            parts.append(f"{name} goes from {before_g} to {after_g}")
    joined = "، ".join(parts) if arabic else ", ".join(parts)
    return f"{joined}."


def _format_meal_gap(gap: dict[str, Any] | None, language: str) -> str:
    """Say it before the Player's yes when the meal cannot stay close to the first one (#1220)."""
    if not gap:
        return ""
    arabic = _lang(language) == "ar"
    names = {
        "protein_g": ("protein", "بروتين"), "carbs_g": ("carbs", "كارب"), "fat_g": ("fat", "دهون"),
    }
    parts = []
    calories = round(float(gap["calories"]))
    if abs(calories) > 50:
        parts.append(
            f"{abs(calories)} سعرة {'أكتر' if calories > 0 else 'أقل'}"
            if arabic else f"{abs(calories)} kcal {'more' if calories > 0 else 'less'}"
        )
    macro = max(names, key=lambda key: abs(float(gap[key])))
    grams = round(float(gap[macro]))
    if abs(float(gap[macro])) > 10:
        english, arabic_name = names[macro]
        parts.append(
            f"{abs(grams)} جرام {arabic_name} {'أكتر' if grams > 0 else 'أقل'}"
            if arabic else f"{abs(grams)} g {'more' if grams > 0 else 'less'} {english}"
        )
    if not parts:
        return ""
    joined = " و".join(parts) if arabic else " and ".join(parts)
    return f"الوجبة هتبقى تقريبًا {joined} من الأصلية." if arabic else f"This meal ends with about {joined} than the first one."


def _format_offer_text(preview: dict[str, Any], language: str) -> str:
    arabic = _lang(language) == "ar"
    slots = _SLOT_LABELS["ar" if arabic else "en"]
    days = _DAY_LABELS["ar" if arabic else "en"]
    day_types = preview.get("day_types") or []

    if set(day_types) >= {"training_day", "rest_day"}:
        header = (
            "ده هيعدّل أيام التمرين وأيام الراحة:"
            if arabic
            else "This updates both your training days and rest days:"
        )
    elif day_types:
        day_str = (
            " و".join(days.get(dt, dt) for dt in day_types)
            if arabic
            else " and ".join(days.get(dt, dt) for dt in day_types)
        )
        header = f"ده هيعدّل {day_str}:" if arabic else f"This updates {day_str}:"
    else:
        header = "تفاصيل التبديل:" if arabic else "Swap preview:"

    meal_lines = []
    for change in preview["meal_changes"]:
        day = days.get(change["day_type"], change["day_type"])
        slot = slots.get(change["slot"], change["slot"])
        old_name = (
            change.get("old_arabic_name") or change.get("old_name")
            if arabic else change.get("old_name")
        )
        new_name = (
            change.get("new_arabic_name") or change.get("new_name")
            if arabic else change.get("new_name")
        )
        old_g = _grams_label(change["old_grams"], language)
        new_g = _grams_label(change["new_grams"], language)
        adj_sentence = _format_adjusted_sentence(change.get("adjusted_foods") or [], language)
        if arabic:
            line = f"• {day} — {slot}: {old_name} ({old_g}) → {new_name} ({new_g})"
        else:
            line = f"- {day}, {slot}: {old_name} ({old_g}) → {new_name} ({new_g})"
        if adj_sentence:
            line = f"{line}. {adj_sentence}"
        gap_sentence = _format_meal_gap(change.get("meal_gap"), language)
        if gap_sentence:
            line = f"{line} {gap_sentence}" if adj_sentence else f"{line}. {gap_sentence}"
        meal_lines.append(line)

    # Weekly cost line.
    if preview.get("cost_delta_available"):
        before_w = float(preview["before_weekly"] or 0.0)
        after_w = float(preview["after_weekly"] or 0.0)
        diff = round(after_w - before_w, 2)
        if diff < -0.5:
            saving = _egp(abs(diff))
            cost_line = (
                f"تكلفة الأكل في الأسبوع: من {_egp(before_w)} لـ {_egp(after_w)} جنيه (توفر {saving} جنيه في الأسبوع)."
                if arabic
                else f"Weekly food cost: {_egp(before_w)} → {_egp(after_w)} EGP (saves {saving} EGP a week)."
            )
        elif diff > 0.5:
            extra = _egp(diff)
            cost_line = (
                f"تكلفة الأكل في الأسبوع: من {_egp(before_w)} لـ {_egp(after_w)} جنيه (زيادة {extra} جنيه في الأسبوع)."
                if arabic
                else f"Weekly food cost: {_egp(before_w)} → {_egp(after_w)} EGP (+{extra} EGP a week)."
            )
        else:
            cost_line = (
                f"تكلفة الأكل في الأسبوع هتفضل حوالي {_egp(after_w)} جنيه."
                if arabic
                else f"Weekly food cost stays about {_egp(after_w)} EGP a week."
            )
    else:
        missing = preview.get("missing_prices") or []
        names = [
            str(item.get("arabic_name") or item.get("name") or item.get("id"))
            if arabic else str(item.get("name") or item.get("id"))
            for item in missing
        ]
        joined = "، ".join(names) if arabic else ", ".join(names)
        cost_line = (
            f"مش هقدر أحسب فرق التكلفة في الأسبوع عشان مفيش سعر لسه لـ: {joined}."
            if arabic
            else f"Weekly cost change can't be calculated because there's no price yet for: {joined}."
        )

    # Day calories and protein before and after.
    total_lines = []
    for day_type, totals in (preview.get("day_totals") or {}).items():
        day = days.get(day_type, day_type)
        b = totals["before"]
        a = totals["after"]
        if arabic:
            total_lines.append(
                f"{day}: {b['calories']:,} سعرة، {b['protein_g']} جرام بروتين → "
                f"{a['calories']:,} سعرة، {a['protein_g']} جرام بروتين."
            )
        else:
            total_lines.append(
                f"{day}: {b['calories']:,} kcal, {b['protein_g']} g protein → "
                f"{a['calories']:,} kcal, {a['protein_g']} g protein."
            )

    sections = [header, "\n".join(meal_lines), "", cost_line, "\n".join(total_lines)]

    warning_lines = [
        f"{days.get(day_type, day_type)}: {note['ar' if arabic else 'en']}"
        for day_type, note in (preview.get("gap_notes") or {}).items()
    ]
    organ_warning = _organ_meat_warning_text(preview, language)
    if organ_warning:
        warning_lines.append(organ_warning)
    for warning in preview.get("limit_warnings") or ():
        if warning.get("group") == "organ_meat" and organ_warning:
            continue
        line = warning.get("ar" if arabic else "en")
        if line:
            warning_lines.append(line)
    if warning_lines:
        sections.extend(["", "\n".join(warning_lines)])

    confirm = (
        "رد بـ «أيوه» عشان أحفظ التبديل ده، أو «لا» عشان ألغيه."
        if arabic
        else "Reply yes to save this swap, or no to cancel."
    )
    if preview.get("kind") == "amounts":
        confirm = (
            "لو عملت وجبات جديدة بعد كده، هتاخد كميات جديدة.\n"
            "رد بـ «أيوه» عشان أحفظ الكميات دي، أو «لا» عشان ألغيها."
            if arabic
            else "New meals you build later get new amounts.\n"
            "Reply yes to save these amounts, or no to cancel."
        )
    sections.extend(["", confirm])
    return "\n".join(sections)


def _slot_item(occurrence: dict[str, Any]) -> dict[str, Any]:
    """The meal part to swap, with the days whose meal holds the named food (#1221)."""
    item = {"slot": occurrence["slot"], "role": occurrence["role"]}
    if occurrence.get("day_types"):
        item["day_types"] = list(occurrence["day_types"])
    return item


def _offer_response(ledger: Any, preview: dict[str, Any], swaps: list[dict[str, Any]], language: str) -> dict[str, Any]:
    text = _finalize(_format_offer_text(preview, language))
    offer_id = ledger.set_pending_food_swap(
        {"plan_id": preview["plan_id"], "swaps": swaps, "language": language},
        text,
    )
    return {
        "response_content": text,
        "reply_actions": yes_no_actions(
            offer_id,
            offer_kind="food_swap",
            yes_en="Yes, swap it",
            yes_ar="أيوه، بدّلها",
            no_en="No",
            no_ar="لا",
        ),
    }


def _ask_which_meal(
    ledger: Any,
    plan_id: Any,
    source_food: dict[str, Any],
    target_food: dict[str, Any],
    occurrences: list[dict[str, Any]],
    all_allowed: bool,
    language: str,
    *,
    missing_requested_slot: str | None = None,
) -> dict[str, Any]:
    arabic = _lang(language) == "ar"
    src_label = _food_label(source_food, language)
    tgt_label = _food_label(target_food, language)
    choices: list[dict[str, Any]] = []
    action_tuples: list[tuple[str, str, str]] = []
    for occ in occurrences[:5]:
        slot = occ["slot"]
        label_en = _SLOT_LABELS["en"].get(slot, slot)
        label_ar = _SLOT_LABELS["ar"].get(slot, slot)
        answer = f"meal:{slot}"
        choices.append({
            "answer": answer,
            "label_en": label_en,
            "label_ar": label_ar,
            "slots": [_slot_item(occ)],
        })
        action_tuples.append((label_en, label_ar, answer))
    if all_allowed and len(occurrences) > 1:
        choices.append({
            "answer": "meal:all",
            "label_en": "All of them",
            "label_ar": "كلهم",
            "slots": [_slot_item(occ) for occ in occurrences],
        })
        action_tuples.append(("All of them", "كلهم", "meal:all"))

    if missing_requested_slot:
        slot_name = _SLOT_LABELS["ar" if arabic else "en"].get(
            missing_requested_slot, missing_requested_slot
        )
        raw_text = (
            f"«{src_label}» مش موجود في {slot_name}. عايز تبدّله بـ «{tgt_label}» في أنهي وجبة من دول؟"
            if arabic
            else f"{src_label} isn't in {slot_name}. Which of these meals should I swap for {tgt_label}?"
        )
    else:
        raw_text = (
            f"«{src_label}» موجود في أكتر من وجبة. عايز تبدّله بـ «{tgt_label}» في أنهي وجبة؟"
            if arabic
            else f"{src_label} is in more than one meal. Which meal should I swap for {tgt_label}?"
        )
    text = _finalize(raw_text)
    offer_id = ledger.set_pending_food_swap_question(
        {
            "mode": "choose_meal",
            "plan_id": plan_id,
            "source_id": source_food["id"],
            "target_id": target_food["id"],
            "language": language,
            "choices": choices,
        },
        text,
    )
    return {
        "response_content": text,
        "reply_actions": choice_actions(offer_id, action_tuples, offer_kind="food_swap_question"),
    }


def _ask_choose_source(
    ledger: Any,
    plan_id: Any,
    source_phrase: str,
    target_phrase: str,
    requested_slot: str | None,
    matched_foods: list[dict[str, Any]],
    language: str,
) -> dict[str, Any]:
    arabic = _lang(language) == "ar"
    choices: list[dict[str, Any]] = []
    action_tuples: list[tuple[str, str, str]] = []
    for food in matched_foods[:3]:
        fid = str(food["id"])
        label_en = str(food.get("name") or fid)
        label_ar = str(food.get("arabic_name") or label_en)
        answer = f"source:{fid}"
        choices.append({
            "answer": answer,
            "food_id": fid,
            "label_en": label_en,
            "label_ar": label_ar,
        })
        action_tuples.append((label_en, label_ar, answer))

    prompt_text = _finalize(
        f"فيه أكتر من أكلة في وجباتك بنفس الاسم «{source_phrase}». تقصد تبدّل أنهي واحدة؟"
        if arabic
        else f"More than one food in your meals matches \"{source_phrase}\". Which one do you want to swap?"
    )
    offer_id = ledger.set_pending_food_swap_question(
        {
            "mode": "choose_source",
            "plan_id": plan_id,
            "target_phrase": target_phrase,
            "requested_slot": requested_slot,
            "language": language,
            "choices": choices,
        },
        prompt_text,
    )
    return {
        "response_content": prompt_text,
        "reply_actions": choice_actions(offer_id, action_tuples, offer_kind="food_swap_question"),
    }


def _ask_choose_target(
    ledger: Any,
    plan_id: Any,
    source_food: dict[str, Any],
    occurrences: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    prompt_text: str,
    language: str,
    *,
    requested_slot: str | None = None,
    target_phrase: str | None = None,
    reason: str | None = None,
) -> dict[str, Any]:
    choices: list[dict[str, Any]] = []
    action_tuples: list[tuple[str, str, str]] = []
    for cand in candidates[:3]:
        cid = str(cand["id"])
        label_en = str(cand.get("name") or cid)
        label_ar = str(cand.get("arabic_name") or label_en)
        answer = f"food:{cid}"
        choices.append({
            "answer": answer,
            "food_id": cid,
            "label_en": label_en,
            "label_ar": label_ar,
        })
        action_tuples.append((label_en, label_ar, answer))

    if not choices:
        return {"response_content": prompt_text}

    prompt_text = _finalize(prompt_text)
    offer_id = ledger.set_pending_food_swap_question(
        {
            "mode": "choose_target",
            "plan_id": plan_id,
            "source_id": source_food["id"],
            "target_phrase": target_phrase,
            "reason": reason,
            "requested_slot": requested_slot,
            "slots": [_slot_item(occ) for occ in occurrences],
            "language": language,
            "choices": choices,
        },
        prompt_text,
    )
    return {
        "response_content": prompt_text,
        "reply_actions": choice_actions(offer_id, action_tuples, offer_kind="food_swap_question"),
    }


def _disallowed_reason_text(
    reason: str, target_phrase: str, role: str, has_alternatives: bool, language: str
) -> str:
    arabic = _lang(language) == "ar"
    part = _PART_LABELS["ar" if arabic else "en"].get(role, role)
    if reason == "not_found":
        base = (
            f"ملقتش «{target_phrase}» في مكتبة الأكل."
            if arabic else f"I couldn't find \"{target_phrase}\" in the Food library."
        )
    elif reason == "wrong_part":
        base = (
            f"«{target_phrase}» مش من نفس جزء الوجبة ({part})."
            if arabic else f"\"{target_phrase}\" doesn't fit this part of the meal ({part})."
        )
    elif reason == "same_food":
        base = (
            "دي نفس الأكلة الموجودة أصلًا."
            if arabic else "That's already the same food in your meal."
        )
    elif reason == "unavailable":
        base = (
            f"لسه معنديش بيانات كاملة لـ «{target_phrase}»، فمقدرش أحطه في خطتك دلوقتي."
            if arabic else f"I don't have complete data for \"{target_phrase}\" yet, so I can't put it in your plan."
        )
    else:
        base = (
            f"«{target_phrase}» مش مسموح في خطتك بسبب قيود الأكل أو الحساسية."
            if arabic else f"\"{target_phrase}\" isn't allowed with your current food restrictions."
        )
    if has_alternatives:
        tail = (
            " تقدر تختار من أرخص البدائل المسموحة هنا:"
            if arabic else " You can pick from the cheapest allowed options for this part:"
        )
        return base + tail
    return base


# --- node execution -----------------------------------------------------------


def _start_or_ask_meals(
    ledger: Any,
    store: Any,
    plan_id: Any,
    source_food: dict[str, Any],
    target_food: dict[str, Any],
    occurrences: list[dict[str, Any]],
    restrictions: dict[str, Any],
    language: str,
    *,
    requested_slot: str | None = None,
) -> dict[str, Any]:
    from core.food_swap import swap_role_fits
    from database.ledger.nutrition_swap_foods import swap_allowed

    if requested_slot:
        matching_slot = [occ for occ in occurrences if occ["slot"] == requested_slot]
        if matching_slot:
            swaps = [
                {**_slot_item(occ), "food_id": str(target_food["id"])}
                for occ in matching_slot
            ]
            preview = food_swaps_service.preview_chat_swaps(ledger, store, swaps)
            if preview["state"] != "ready":
                return _plan_state_text(preview["state"], language, ledger=ledger, preview=preview)
            return _offer_response(ledger, preview, swaps, language)
        # Source food is not in the requested meal: say so and ask among meals that have it.
        allowed_occs = [
            occ for occ in occurrences
            if swap_allowed(target_food, restrictions) and swap_role_fits(target_food, occ["role"], occ["slot"])
        ]
        all_allowed = len(allowed_occs) == len(occurrences)
        return _ask_which_meal(
            ledger, plan_id, source_food, target_food, allowed_occs or occurrences,
            all_allowed, language, missing_requested_slot=requested_slot,
        )

    if len(occurrences) == 1:
        swaps = [{**_slot_item(occurrences[0]), "food_id": str(target_food["id"])}]
        preview = food_swaps_service.preview_chat_swaps(ledger, store, swaps)
        if preview["state"] != "ready":
            return _plan_state_text(preview["state"], language, ledger=ledger, preview=preview)
        return _offer_response(ledger, preview, swaps, language)

    allowed_occs = [
        occ for occ in occurrences
        if swap_allowed(target_food, restrictions) and swap_role_fits(target_food, occ["role"], occ["slot"])
    ]
    all_allowed = len(allowed_occs) == len(occurrences)
    return _ask_which_meal(
        ledger, plan_id, source_food, target_food, allowed_occs or occurrences, all_allowed, language
    )


def _continue_with_source(
    ledger: Any,
    store: Any,
    pf: dict[str, Any],
    source_food: dict[str, Any],
    target_phrase: str,
    requested_slot: str | None,
    language: str,
) -> dict[str, Any]:
    arabic = _lang(language) == "ar"
    occurrences = source_food["occurrences"]
    first_occ = next(
        (occ for occ in occurrences if requested_slot and occ["slot"] == requested_slot),
        occurrences[0],
    )
    first_variant = next(iter(pf["variants"].values()))
    first_meal = next(m for m in first_variant["meals"] if m["slot"] == first_occ["slot"])

    resolution = food_swaps_service.resolve_target_candidates(
        ledger,
        store,
        source_food["id"],
        first_occ["role"],
        first_meal,
        target_phrase,
        pf["restrictions"],
        fallback_queries=_fallback_queries(target_phrase),
        priority_queries=_swap_priority_queries(target_phrase),
        variants=pf["variants"],
        language=language,
        priority_food_ids=_swap_priority_food_ids(target_phrase),
        word_alias_lookup=_lookup_franco_alias,
    )

    if resolution["status"] == "clear":
        return _start_or_ask_meals(
            ledger, store, pf["plan_id"], source_food, resolution["food"],
            occurrences, pf["restrictions"], language, requested_slot=requested_slot,
        )

    if resolution["status"] == "closest":
        cands = resolution["candidates"]
        prompt = (
            f"ملقتش «{target_phrase}» بالظبط. أقرب حاجات عندي:"
            if arabic
            else f'I couldn\'t find "{target_phrase}" exactly. The closest foods I have:'
        )
        return _ask_choose_target(
            ledger, pf["plan_id"], source_food, occurrences, cands, prompt, language,
            requested_slot=requested_slot, target_phrase=target_phrase, reason="closest",
        )

    if resolution["status"] == "ambiguous":
        cands = resolution["candidates"]
        prompt = (
            f"فيه أكتر من أكلة بنفس الاسم «{target_phrase}». تقصد أنهي واحدة؟"
            if arabic
            else f"More than one food matches \"{target_phrase}\". Which one do you mean?"
        )
        return _ask_choose_target(
            ledger, pf["plan_id"], source_food, occurrences, cands, prompt, language,
            requested_slot=requested_slot, target_phrase=target_phrase, reason="ambiguous",
        )

    alts = resolution.get("alternatives") or []
    prompt = _disallowed_reason_text(
        resolution["reason"], target_phrase, first_occ["role"], bool(alts), language
    )
    return _ask_choose_target(
        ledger, pf["plan_id"], source_food, occurrences, alts, prompt, language,
        requested_slot=requested_slot, target_phrase=target_phrase, reason=resolution["reason"],
    )


def _plan_state_text(
    state_name: str, language: str, ledger: Any = None, *, preview: dict[str, Any] | None = None,
) -> dict[str, Any]:
    from agent.assistant_graph import _NUTRITION_BUDGET_TEXT, _offer_nutrition_rebuild_for_doctor_protein
    from service import health_conditions

    lang = _lang(language)
    idx = 1 if lang == "ar" else 0
    if isinstance(preview, dict) and preview.get("reason") == "animal_rule":
        text = preview.get("error_ar") if idx == 1 else preview.get("error")
        if text:
            return {"response_content": str(text)}
    if state_name == "blocked":
        if ledger is not None:
            if not nutrition_service.screening_blocks_targets(ledger) and nutrition_service.needs_doctor_protein(ledger):
                health_conditions.open_failure_limit_step(ledger, lang)
                return {"response_content": nutrition_service.blocked_message(ledger, lang)}
            offer = _offer_nutrition_rebuild_for_doctor_protein(ledger, lang)
            if offer is not None:
                return offer
            return {"response_content": nutrition_service.blocked_message(ledger, lang)}
        return {"response_content": nutrition_service._message("blocked_doctor_protein", lang)}
    if state_name == "protein_cap":
        return {
            "response_content": (
                "التبديل ده هيزوّد بروتين اليوم فوق الحد المسموح ليك، فمقدرش أحفظه. "
                "راجع دكتورك الأول قبل ما تزوّد البروتين."
                if idx == 1
                else "This swap would take your daily protein over your protein limit, so I can't save it. "
                "Check with your doctor before raising your protein."
            )
        }
    if state_name == "restrictions_changed":
        return {
            "response_content": (
                "قيود الأكل أو مكتبة الأكل اتغيرت بعد ما الوجبات اتعملت. حدّث وجباتك من صفحة التغذية وجرّب تاني."
                if idx == 1
                else "Your food restrictions or the Food library changed after your meals were built. Refresh your meals in Nutrition and try again."
            )
        }
    if state_name in _NUTRITION_BUDGET_TEXT:
        return {"response_content": _NUTRITION_BUDGET_TEXT[state_name][idx]}
    return {
        "response_content": (
            "مقدرتش أجهّز التبديل ده دلوقتي. جرّب تاني."
            if idx == 1 else "I couldn't prepare that food swap right now. Please try again."
        )
    }


def food_swap_reply(
    metadata: dict[str, Any],
    ledger: Any,
    store: Any,
    player_account_id: Any,
    language: str,
) -> dict[str, Any]:
    """Execute the ``food_swap`` node deterministically."""
    arabic = _lang(language) == "ar"

    # Coach authority check first (Part A.6).
    if nutrition_service.coach_holds_nutrition_authority(store, ledger, player_account_id):
        ledger.clear_pending_food_swap()
        ledger.clear_pending_food_swap_question()
        return _plan_state_text("coach", language)

    action = metadata.get("action")

    if action in {"amounts", "amounts_confirm"}:
        from agent import meal_amounts_chat

        if action == "amounts":
            return meal_amounts_chat.reply(str(metadata.get("query") or ""), ledger, store, language)
        return meal_amounts_chat.confirm(metadata, ledger, language)

    if action == "plan_unavailable":
        return _plan_state_text(str(metadata.get("plan_state") or "no_plan"), language, ledger=ledger)

    if action == "whole_diet_question":
        return {
            "response_content": (
                "عايز تبدّل أكلة واحدة (قول «بدل X بـ Y»)، ولا ترخّص الخطة (قول «خلي الأكل أرخص»)، "
                "ولا تعمل خطة أكل جديدة (قول «اعمل خطة أكل جديدة»)؟"
                if arabic
                else "Do you want to swap one food (say \"swap X for Y\"), make the plan cheaper "
                "(say \"make it cheaper\"), or build a new Nutrition plan (say \"rebuild my nutrition plan\")?"
            )
        }

    if action == "clarify_food":
        return {
            "response_content": (
                "تقصد تبدّل أنهي أكلة في وجباتك، وبإيه؟"
                if arabic else "Which food in your meals would you like to swap, and for what?"
            )
        }

    if action == "source_not_in_plan":
        source_phrase = str(metadata.get("source_phrase") or "")
        return {
            "response_content": (
                f"مش لاقي «{source_phrase}» في وجباتك المخططة. تقصد أنهي أكلة في خطتك؟"
                if arabic
                else f"I couldn't find \"{source_phrase}\" in your planned meals. Which food in your meals did you mean?"
            )
        }

    if action == "confirm":
        ledger.clear_pending_food_swap()
        swaps = list(metadata.get("swaps") or [])
        result = food_swaps_service.apply_chat_swaps(
            ledger, store, metadata.get("plan_id"), swaps
        )
        if result["state"] == "applied":
            return {
                "response_content": (
                    "تمام، التبديل اتحفظ في خطة أكلك."
                    if arabic else "Done, I saved the food swap to your Nutrition plan."
                ),
                "nutrition_updated": True,
            }
        if result["state"] == "stale":
            return {
                "response_content": (
                    "خطة الأكل اتغيرت بعد ما وريتك التبديل، فمفيش حاجة اتحفظت. اطلبه تاني عشان أوريك التبديل على الخطة الجديدة."
                    if arabic
                    else "Your Nutrition plan changed after I showed that swap, so nothing was saved. Ask again to see it on your current plan."
                )
            }
        return _plan_state_text(result["state"], language, ledger=ledger, preview=result)

    if action == "typed_target_reply":
        pf = food_swaps_service.plan_foods(ledger)
        if pf["state"] != "ready":
            return _plan_state_text(pf["state"], language, ledger=ledger)
        if str(pf["plan_id"]) != str(metadata.get("plan_id")):
            return {
                "response_content": (
                    "خطة الأكل اتغيرت بعد السؤال ده، فمفيش حاجة اتغيرت. اطلب التبديل تاني."
                    if arabic
                    else "Your Nutrition plan changed after that question, so nothing changed. Ask for the swap again."
                )
            }
        source_id = str(metadata.get("source_id") or "")
        source_food = next((f for f in pf["foods"] if f["id"] == source_id), None)
        if source_food is None:
            return _plan_state_text("invalid", language)
        if metadata.get("slots"):
            source_food = {**source_food, "occurrences": list(metadata["slots"])}
        return _continue_with_source(
            ledger, store, pf, source_food,
            str(metadata.get("target_phrase") or ""),
            metadata.get("requested_slot"),
            language,
        )

    if action == "not_found_complaint":
        pending_q = dict(metadata.get("pending_q") or {})
        pf = food_swaps_service.plan_foods(ledger)
        if pf["state"] != "ready":
            return _plan_state_text(pf["state"], language, ledger=ledger)
        if str(pf["plan_id"]) != str(pending_q.get("plan_id")):
            return {
                "response_content": (
                    "خطة الأكل اتغيرت بعد السؤال ده، فمفيش حاجة اتغيرت. اطلب التبديل تاني."
                    if arabic
                    else "Your Nutrition plan changed after that question, so nothing changed. Ask for the swap again."
                )
            }
        source_id = str(pending_q.get("source_id") or "")
        source_food = next((f for f in pf["foods"] if f["id"] == source_id), None)
        if source_food is None:
            return _plan_state_text("invalid", language)
        occurrences = list(pending_q.get("slots") or source_food["occurrences"])
        requested_slot = pending_q.get("requested_slot")
        first_occ = next(
            (occ for occ in occurrences if requested_slot and occ["slot"] == requested_slot),
            occurrences[0],
        )
        first_variant = next(iter(pf["variants"].values()))
        first_meal = next(m for m in first_variant["meals"] if m["slot"] == first_occ["slot"])

        complaint_query = str(metadata.get("query") or "")
        stored_phrase = str(pending_q.get("target_phrase") or "")
        msg_words, msg_pids = _extract_complaint_food_words(complaint_query, store)
        stored_words, stored_pids = _extract_complaint_food_words(stored_phrase, store)
        combined_words = list(dict.fromkeys([*msg_words, *stored_words]))
        combined_pids = tuple(dict.fromkeys([*msg_pids, *stored_pids]))

        if combined_words or combined_pids:
            combined_phrase = " ".join(combined_words) if combined_words else stored_phrase
            cands = food_swaps_service.closest_target_candidates(
                ledger, store, source_food["id"], first_occ["role"], first_meal,
                combined_phrase, pf["restrictions"],
                language=language, word_alias_lookup=_lookup_franco_alias,
                priority_food_ids=combined_pids, limit=3,
            )
            if cands:
                shown_phrase = " ".join(msg_words) if msg_words else (stored_phrase or combined_phrase)
                prompt = (
                    f"ملقتش «{shown_phrase}» بالظبط. أقرب حاجات عندي:"
                    if arabic
                    else f'I couldn\'t find "{shown_phrase}" exactly. The closest foods I have:'
                )
                return _ask_choose_target(
                    ledger, pf["plan_id"], source_food, occurrences, cands, prompt, language,
                    requested_slot=requested_slot, target_phrase=shown_phrase, reason="closest",
                )

        # No food word found (or no closest hits): repeat the open question with its buttons.
        prev_text = _finalize(str(pending_q.get("offer_text") or ""))
        prev_choices = list(pending_q.get("choices") or [])
        action_tuples = [
            (
                str(c.get("label_en") or c.get("food_id") or ""),
                str(c.get("label_ar") or c.get("label_en") or c.get("food_id") or ""),
                str(c.get("answer") or ""),
            )
            for c in prev_choices
        ]
        reopen_payload = {
            "mode": "choose_target",
            "plan_id": pending_q.get("plan_id"),
            "source_id": pending_q.get("source_id"),
            "target_phrase": pending_q.get("target_phrase"),
            "reason": pending_q.get("reason"),
            "requested_slot": pending_q.get("requested_slot"),
            "slots": pending_q.get("slots"),
            "language": pending_q.get("language") or language,
            "choices": prev_choices,
        }
        offer_id = ledger.set_pending_food_swap_question(reopen_payload, prev_text)
        return {
            "response_content": prev_text,
            "reply_actions": choice_actions(offer_id, action_tuples, offer_kind="food_swap_question"),
        }

    if action == "question_reply":
        mode = metadata.get("mode")
        chosen = metadata.get("chosen") or {}
        pf = food_swaps_service.plan_foods(ledger)
        if pf["state"] != "ready":
            return _plan_state_text(pf["state"], language, ledger=ledger)
        if str(pf["plan_id"]) != str(metadata.get("plan_id")):
            return {
                "response_content": (
                    "خطة الأكل اتغيرت بعد السؤال ده، فمفيش حاجة اتغيرت. اطلب التبديل تاني."
                    if arabic
                    else "Your Nutrition plan changed after that question, so nothing changed. Ask for the swap again."
                )
            }

        if mode == "budget_options":
            swaps = [
                {"slot": s["slot"], "role": s["role"], "food_id": str(chosen["target_id"])}
                for s in (chosen.get("slots") or [])
            ]
            preview = food_swaps_service.preview_chat_swaps(ledger, store, swaps)
            if preview["state"] != "ready":
                return _plan_state_text(preview["state"], language, ledger=ledger, preview=preview)
            return _offer_response(ledger, preview, swaps, language)

        if mode == "choose_source":
            source_id = str(chosen.get("food_id") or "")
            source_food = next((f for f in pf["foods"] if f["id"] == source_id), None)
            if source_food is None:
                return _plan_state_text("invalid", language)
            return _continue_with_source(
                ledger, store, pf, source_food,
                str(metadata.get("target_phrase") or ""),
                metadata.get("requested_slot"),
                language,
            )

        if mode == "choose_meal":
            target_id = str(metadata.get("target_id") or "")
            swaps = [
                {**_slot_item(s), "food_id": target_id}
                for s in (chosen.get("slots") or [])
            ]
            preview = food_swaps_service.preview_chat_swaps(ledger, store, swaps)
            if preview["state"] != "ready":
                return _plan_state_text(preview["state"], language, ledger=ledger, preview=preview)
            return _offer_response(ledger, preview, swaps, language)

        if mode == "choose_target":
            from database.ledger.nutrition_swap_foods import library_food

            target_id = str(chosen.get("food_id") or "")
            target_food = library_food(ledger, target_id)
            source_id = str(metadata.get("source_id") or "")
            source_food = next((f for f in pf["foods"] if f["id"] == source_id), None)
            if target_food is None or source_food is None:
                return _plan_state_text("invalid", language)
            occurrences = list(metadata.get("slots") or source_food["occurrences"])
            return _start_or_ask_meals(
                ledger, store, pf["plan_id"], source_food, target_food, occurrences,
                pf["restrictions"], language, requested_slot=metadata.get("requested_slot"),
            )

        return _plan_state_text("invalid", language)

    # action == "request"
    pf = food_swaps_service.plan_foods(ledger)
    if pf["state"] != "ready":
        return _plan_state_text(pf["state"], language, ledger=ledger)

    source_phrase = str(metadata.get("source_phrase") or "")
    target_phrase = str(metadata.get("target_phrase") or "")
    requested_slot = metadata.get("requested_slot")
    matched_ids = set(metadata.get("matched_source_ids") or [])
    matched_foods = [f for f in pf["foods"] if f["id"] in matched_ids]
    if not matched_foods:
        matched_foods = match_plan_food(source_phrase, pf["foods"])
    if not matched_foods:
        return {
            "response_content": (
                f"مش لاقي «{source_phrase}» في وجباتك المخططة. تقصد أنهي أكلة في خطتك؟"
                if arabic
                else f"I couldn't find \"{source_phrase}\" in your planned meals. Which food in your meals did you mean?"
            )
        }

    # Multiple different plan foods matched equally -> ask which one (#3).
    if len(matched_foods) > 1:
        return _ask_choose_source(
            ledger, pf["plan_id"], source_phrase, target_phrase, requested_slot, matched_foods, language
        )

    return _continue_with_source(
        ledger, store, pf, matched_foods[0], target_phrase, requested_slot, language
    )


# --- Part B: budget unchanged follow-up reply ---------------------------------


def _build_budget_option_choices(options: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[tuple[str, str, str]]]:
    choices: list[dict[str, Any]] = []
    action_tuples: list[tuple[str, str, str]] = []
    for idx, opt in enumerate(options):
        src_en = str(opt["source_name"])
        src_ar = str(opt.get("source_arabic_name") or src_en)
        tgt_en = str(opt["target_name"])
        tgt_ar = str(opt.get("target_arabic_name") or tgt_en)
        answer = f"budget_swap:{idx}"
        choices.append({
            "answer": answer,
            "label_en": f"{src_en} → {tgt_en}",
            "label_ar": f"{src_ar} → {tgt_ar}",
            "source_id": opt["source_id"],
            "target_id": opt["target_id"],
            "slots": opt["slots"],
        })
        action_tuples.append((f"{src_en} → {tgt_en}", f"{src_ar} → {tgt_ar}", answer))
    return choices, action_tuples


def budget_followup_reply(
    ledger: Any,
    store: Any,
    language: str,
    *,
    stage: str = "options",
) -> dict[str, Any]:
    """Concrete relaxed-macro swap options after an ``unchanged`` budget reply (#1151 Part B)."""
    arabic = _lang(language) == "ar"
    result = food_swaps_service.budget_relax_options(ledger, store, limit=3)
    if result.get("state") == "blocked":
        return _plan_state_text("blocked", language, ledger=ledger)

    unpriced = (result.get("unpriced_ar") or result.get("unpriced")) if arabic else result.get("unpriced")
    unpriced = [str(name) for name in (unpriced or []) if name]
    options = result.get("options") or []

    if stage == "third":
        if options:
            choices, action_tuples = _build_budget_option_choices(options)
            head = _BUDGET_THIRD_HEAD_AR if arabic else _BUDGET_THIRD_HEAD_EN
            tail = (
                "دوس على أي اختيار من تحت عشان نبدأ التبديل، أو قولّي تبدّل أنهي أكلة بإيه."
                if arabic
                else "Tap any option below to preview the swap, or tell me which food to swap for what."
            )
            text = _finalize(f"{head} {tail}")
            offer_id = ledger.set_pending_food_swap_question(
                {
                    "mode": "budget_options",
                    "plan_id": result["plan_id"],
                    "language": language,
                    "choices": choices,
                },
                text,
            )
            return {
                "response_content": text,
                "reply_actions": choice_actions(offer_id, action_tuples, offer_kind="food_swap_question"),
            }
        # No options: never mention buttons; distinct opening (#5).
        if unpriced:
            shown = "، ".join(unpriced[:3]) if arabic else ", ".join(unpriced[:3])
            text = (
                f"{_BUDGET_THIRD_NONE_HEAD_AR} لسه فيه أكلات من غير سعر ({shown}) — حط سعرها في صفحة التغذية أو قولّي تبدّل أنهي أكلة بإيه."
                if arabic
                else f"{_BUDGET_THIRD_NONE_HEAD_EN} Set prices in Nutrition for your unpriced foods ({shown}), or tell me a specific food swap."
            )
        else:
            text = (
                f"{_BUDGET_THIRD_NONE_HEAD_AR} عدّل أسعار الأكل في صفحة التغذية أو قولّي تبدّل أنهي أكلة بإيه."
                if arabic
                else f"{_BUDGET_THIRD_NONE_HEAD_EN} Update your food prices in Nutrition or tell me a specific food swap."
            )
        return {"response_content": text}

    if stage == "fourth":
        if options:
            choices, action_tuples = _build_budget_option_choices(options)
            text = _finalize(_BUDGET_FOURTH_HEAD_AR if arabic else _BUDGET_FOURTH_HEAD_EN)
            offer_id = ledger.set_pending_food_swap_question(
                {
                    "mode": "budget_options",
                    "plan_id": result["plan_id"],
                    "language": language,
                    "choices": choices,
                },
                text,
            )
            return {
                "response_content": text,
                "reply_actions": choice_actions(offer_id, action_tuples, offer_kind="food_swap_question"),
            }
        text = (
            "مقدرش أرخصها أكتر من غير أسعار جديدة أو تبديل تختاره بنفسك. قولّي «بدل X بـ Y» أو حدّث أسعارك في صفحة التغذية."
            if arabic
            else "I can't bring it down further without new prices or a swap you choose. Say \"swap X for Y\" or update your prices in Nutrition."
        )
        return {"response_content": text}

    # stage == "options" (Turn 2)
    if not options:
        head = _BUDGET_NONE_HEAD_AR if arabic else _BUDGET_NONE_HEAD_EN
        if unpriced:
            shown = "، ".join(unpriced[:4]) if arabic else ", ".join(unpriced[:4])
            tail = (
                f" فيه أكلات لسه من غير سعر: {shown}. دوس على أي أكلة في صفحة التغذية وحط سعرها عشان أقدر ألاقي لك بدائل أرخص."
                if arabic
                else f" Some foods still have no price: {shown}. Tap them in Nutrition to set their prices so I can look for cheaper options."
            )
        else:
            tail = (
                " تقدر تعدّل أسعار الأكل في صفحة التغذية أو تقولي تبدّل أكلة معينة بإيه."
                if arabic
                else " You can update your food prices in Nutrition or ask me to swap a specific food."
            )
        return {"response_content": head + tail}

    head = (
        f"{_BUDGET_OPTIONS_HEAD_AR} (الماكروز ممكن تتحرك حاجة بسيطة):"
        if arabic
        else f"{_BUDGET_OPTIONS_HEAD_EN} (macros may shift slightly):"
    )
    lines = [head]
    for opt in options:
        src_en = str(opt["source_name"])
        src_ar = str(opt.get("source_arabic_name") or src_en)
        tgt_en = str(opt["target_name"])
        tgt_ar = str(opt.get("target_arabic_name") or tgt_en)
        src_cost = _egp(opt["source_weekly_cost"])
        saving = _egp(opt["saving"])
        after_tot = opt["day_totals"][opt["rep_day"]]["after"]
        kcal = after_tot["calories"]
        prot = after_tot["protein_g"]

        if arabic:
            lines.append(
                f"• {src_ar} (حوالي {src_cost} جنيه/الأسبوع) → {tgt_ar} "
                f"(توفر {saving} جنيه/الأسبوع؛ اليوم هيبقى {kcal:,} سعرة و{prot} جرام بروتين)"
            )
        else:
            lines.append(
                f"- {src_en} (~{src_cost} EGP/week) → {tgt_en} "
                f"(saves {saving} EGP/week; day becomes {kcal:,} kcal, {prot} g protein)"
            )

    tail = (
        "دوس على أي اختيار عشان أوريك تفاصيل التبديل قبل ما يتحفظ."
        if arabic
        else "Tap an option to see the full swap preview before anything saves."
    )
    lines.append("")
    lines.append(tail)
    text = _finalize("\n".join(lines))

    choices, action_tuples = _build_budget_option_choices(options)
    offer_id = ledger.set_pending_food_swap_question(
        {
            "mode": "budget_options",
            "plan_id": result["plan_id"],
            "language": language,
            "choices": choices,
        },
        text,
    )
    return {
        "response_content": text,
        "reply_actions": choice_actions(offer_id, action_tuples, offer_kind="food_swap_question"),
    }
