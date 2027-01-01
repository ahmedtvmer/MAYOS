"""Which foods an allergy told in chat is about, and what the chat says about them (#1377).

Code decides, never the model. A food is one of the nine allergens that reviewed
Staple foods are tagged with, one of the named foods below, or not checkable.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

_DIACRITICS_RE = re.compile(r"[\u064b-\u065f\u0670\u0640]")
_ARABIC_FOLD = str.maketrans("أإآىة", "ااايه")

ALLERGEN_NAMES = {
    "milk": ("milk", "اللبن"), "eggs": ("eggs", "البيض"), "wheat_gluten": ("wheat / gluten", "القمح / الجلوتين"),
    "peanuts": ("peanuts", "الفول السوداني"), "tree_nuts": ("tree nuts", "المكسرات"), "fish": ("fish", "السمك"),
    "shellfish": ("shellfish", "الجمبري والقشريات"), "sesame": ("sesame", "السمسم"), "soy": ("soy", "الصويا"),
}


def _normalized(text: str) -> str:
    folded = _DIACRITICS_RE.sub("", unicodedata.normalize("NFKC", text or "")).casefold()
    return folded.replace("’", "'").translate(_ARABIC_FOLD)


def _pattern(english: str, arabic: str = "") -> re.Pattern[str]:
    parts = [rf"(?:{english})(?:s|es)?"]
    if arabic:
        parts.append(rf"و?[بلكف]?(?:ال|لل)?(?:{arabic})")
    return re.compile(rf"(?<!\w)(?:{'|'.join(parts)})(?!\w)")


#: Words for an allergen, compound names first: each match is taken out of the
#: text, so "peanut butter" is never read as butter, nor "almond milk" as milk.
_ALLERGEN_WORDS: tuple[tuple[tuple[str, ...], re.Pattern[str]], ...] = (
    (("tree_nuts",), _pattern(r"almond (?:milk|butter|flour)", r"لبن (?:ال)?لوز|زبده (?:ال)?لوز")),
    (("soy",), _pattern(r"soya? (?:milk|beans?|sauce|protein)|soybean|soya?|tofu|edamame",
                        r"(?:لبن|فول|حليب) (?:ال)?صويا|صويا|توفو")),
    ((), _pattern(r"coconut(?: (?:milk|oil))?", r"(?:لبن |حليب |زيت )?جوز (?:ال)?هند")),
    ((), _pattern(r"(?:oat|rice) milk", r"لبن (?:ال)?(?:شوفان|رز|ارز)")),
    ((), _pattern(r"corn ?(?:flour|starch)", r"دقيق (?:ال)?ذره|نشا(?: (?:ال)?ذره)?")),
    ((), _pattern(r"black pepper", r"فلفل (?:ال)?اسود")),
    (("peanuts",), _pattern(r"peanut(?: butter)?|groundnut", r"(?:زبده (?:ال)?)?فول (?:ال)?سوداني|سوداني")),
    (("tree_nuts",), _pattern(
        r"tree ?nut|almond|cashew|walnut|hazelnut|pistachio|pecan|macadamia(?: nut)?|brazil nut",
        r"لوز|كاجو|عين (?:ال)?جمل|جوز|بندق|فستق")),
    (("peanuts", "tree_nuts"), _pattern(r"nut", r"مكسرات")),
    (("fish", "shellfish"), _pattern(r"sea ?food", r"سي فود|سيفود|ماكولات (?:ال)?بحريه|اكل (?:ال)?بحر")),
    (("shellfish",), _pattern(
        r"shell ?fish|shrimp|prawn|crab|lobster|calamari|squid|mussel|oyster|clam|octopus|crustacean",
        r"جمبري|كابوريا|كاليماري|استاكوزا|سبيط|محار|قشريات")),
    (("fish",), _pattern(
        r"fish|tuna|salmon|sardine|tilapia|mackerel|cod|anchov(?:y|ie)|herring|sea ?bass",
        r"سمك|اسماك|تونه|سلمون|سالمون|سردين|بلطي|ماكريل|بوري|رنجه|فسيخ")),
    (("sesame",), _pattern(r"sesame(?: seed)?|tahini|halawa", r"سمسم|طحينه|حلاوه(?: طحينيه)?")),
    (("eggs",), _pattern(r"egg(?: (?:white|yolk))?", r"(?:بياض |صفار )?(?:ال)?بيضه?")),
    (("milk",), _pattern(
        r"milk|dairy|lactose|whey|casein|cheese|yogh?urt|butter|cream|labneh|ghee",
        r"لبن|حليب|البان|لاكتوز|جبنه?|زبادي|زبده|قشطه|سمنه?(?: بلدي)?|كازين|لبنه")),
    (("wheat_gluten",), _pattern(
        r"wheat|gluten|c(?:o)?eliac(?: disease)?|bread|flour|pasta|barley|semolina|bulgur|couscous|rye",
        r"قمح|جلوتين|غلوتين|دقيق|عيش|خبز|مكرونه|شعير|سميد|برغل|كسكسي?|سيلياك")),
)


@dataclass(frozen=True)
class FoodGroup:
    """A food outside the nine allergens: what the Player may call it and how the catalog names it."""

    key: str
    name_en: str
    name_ar: str
    said: re.Pattern[str]
    in_food: re.Pattern[str]


def _group(key: str, name_en: str, name_ar: str, english: str, arabic: str, in_food: str | None = None) -> FoodGroup:
    return FoodGroup(key, name_en, name_ar, _pattern(english, arabic), _pattern(in_food or english))


#: Compound names first, as above.
FOOD_GROUPS: tuple[FoodGroup, ...] = (
    _group("sweet_potato", "sweet potatoes", "البطاطا", r"sweet ?potato", r"بطاطا"),
    _group("green_beans", "green beans", "الفاصوليا الخضرا", r"green bean|string bean",
           r"فاصوليا (?:ال)?خضرا?ء?|لوبيا خضرا", r"beans?, (?:string, )?green|green bean|beans, string"),
    _group("fava", "fava beans", "الفول", r"fava(?: bean)?|broad ?bean|foul|ful", r"فول(?: مدمس)?|طعميه",
           r"fava|broadbean|falafel"),
    _group("molasses", "molasses", "العسل الأسود", r"molasses", r"عسل (?:ال)?اسود"),
    _group("strawberry", "strawberries", "الفراولة", r"strawberr(?:y|ie)", r"فراوله"),
    _group("banana", "bananas", "الموز", r"banana", r"موزه?"),
    _group("mango", "mango", "المانجة", r"mango", r"مانجو|مانجه|مانجا"),
    _group("citrus", "citrus fruit", "الموالح", r"citrus(?: fruit)?", r"موالح|حمضيات", r"orange|tangerine"),
    _group("orange", "oranges", "البرتقال", r"orange", r"برتقال"),
    _group("tangerine", "tangerines", "اليوسفي", r"tangerine|mandarin", r"يوسفي|يوسف افندي", r"tangerine|mandarin"),
    _group("apple", "apples", "التفاح", r"apple", r"تفاح"),
    _group("apricot", "apricots", "المشمش", r"apricot", r"مشمش(?:يه)?"),
    _group("grape", "grapes", "العنب", r"grape", r"عنب"),
    _group("guava", "guava", "الجوافة", r"guava", r"جوافه"),
    _group("peach", "peaches", "الخوخ", r"peach", r"خوخ"),
    _group("plum", "plums", "البرقوق", r"plum", r"برقوق"),
    _group("pomegranate", "pomegranate", "الرمان", r"pomegranate", r"رمان"),
    _group("watermelon", "watermelon", "البطيخ", r"watermelon", r"بطيخ"),
    _group("cantaloupe", "cantaloupe", "الكانتالوب", r"cantaloupe|melon", r"كانتالوب|شمام", r"cantaloupe"),
    _group("fig", "figs", "التين", r"fig", r"تين"),
    _group("date", "dates", "البلح", r"date", r"بلح|تمر"),
    _group("pear", "pears", "الكمثرى", r"pear", r"كمثري"),
    _group("avocado", "avocado", "الأفوكادو", r"avocado", r"افوكادو"),
    _group("tomato", "tomatoes", "الطماطم", r"tomato", r"طماطم|قوطه|بندوره"),
    _group("potato", "potatoes", "البطاطس", r"potato", r"بطاطس", r"(?<!sweet )potato"),
    _group("eggplant", "eggplant", "الباذنجان", r"eggplant|aubergine", r"باذنجان|بتنجان|بدنجان"),
    _group("bell_pepper", "peppers", "الفلفل", r"(?:bell |green |red |sweet )?pepper", r"فلفل(?: رومي)?(?! (?:ال)?اسود)"),
    _group("onion", "onions", "البصل", r"onion", r"بصل"),
    _group("carrot", "carrots", "الجزر", r"carrot", r"جزر"),
    _group("cucumber", "cucumber", "الخيار", r"cucumber", r"خيار"),
    _group("mushroom", "mushrooms", "المشروم", r"mushroom", r"مشروم|عيش (?:ال)?غراب|فطر"),
    _group("spinach", "spinach", "السبانخ", r"spinach", r"سبانخ"),
    _group("molokhia", "molokhia", "الملوخية", r"m[ou]lokh?[ie]ya?h?", r"ملوخيه", r"jute"),
    _group("okra", "okra", "البامية", r"okra|bamya", r"باميه", r"okra"),
    _group("zucchini", "zucchini", "الكوسة", r"zucchini|courgette", r"كوسه", r"zucchini"),
    _group("cauliflower", "cauliflower", "القرنبيط", r"cauliflower", r"قرنبيط"),
    _group("broccoli", "broccoli", "البروكلي", r"broccoli", r"بروكلي"),
    _group("brussels_sprouts", "Brussels sprouts", "كرنب بروكسل", r"brussels? sprout", r"كرنب بروكسل"),
    _group("cabbage", "cabbage", "الكرنب", r"cabbage", r"كرنب|ملفوف"),
    _group("asparagus", "asparagus", "الهليون", r"asparagus", r"هليون|اسبراجوس"),
    _group("beet", "beetroot", "البنجر", r"beet(?:root)?", r"بنجر|شمندر"),
    _group("lettuce", "lettuce", "الخس", r"lettuce", r"خس"),
    _group("arugula", "arugula", "الجرجير", r"arugula|rocket", r"جرجير", r"arugula"),
    _group("taro", "taro", "القلقاس", r"taro|colocasia", r"قلقاس", r"taro"),
    _group("corn", "corn", "الذرة", r"(?:sweet ?)?corn|maize", r"ذره", r"corn|cornmeal"),
    _group("oats", "oats", "الشوفان", r"oat(?:meal)?", r"شوفان", r"oat|oatmeal"),
    _group("rice", "rice", "الأرز", r"rice", r"ا?رز"),
    _group("lentil", "lentils", "العدس", r"lentil", r"عدس"),
    _group("chickpea", "chickpeas", "الحمص", r"chick ?pea|garbanzo(?: bean)?|hummus|falafel", r"حمص|فلافل",
           r"chickpea|chick pea|garbanzo|hummus|falafel"),
    _group("peas", "peas", "البسلة", r"(?:green |split )?pea", r"بسله|بازلاء?"),
    _group("beans", "beans", "الفاصوليا", r"(?:white |black |kidney |red |pinto |navy )?bean", r"فاصوليا|لوبيا",
           r"bean"),
    _group("legumes", "legumes", "البقوليات", r"legume|pulses?", r"بقوليات|بقول",
           r"bean|lentil|chickpea|pea|falafel|fava"),
    _group("chicken", "chicken", "الفراخ", r"chicken|poultry", r"فراخ|فرخه|دجاج|دواجن", r"chicken|gizzard"),
    _group("turkey", "turkey", "الديك الرومي", r"turkey", r"ديك رومي|رومي"),
    _group("duck", "duck", "البط", r"duck", r"بط"),
    _group("lamb", "lamb", "الضاني", r"lamb|mutton", r"ضاني|خروف"),
    _group("rabbit", "rabbit", "الأرانب", r"rabbit", r"ارانب|ارنب"),
    _group("red_meat", "red meat", "اللحمة", r"(?:red )?meat", r"لحمه|لحوم|لحم(?: احمر)?", r"beef|lamb"),
    _group("beef", "beef", "اللحم البقري", r"beef|veal", r"لحم بقري|بقري|كندوز"),
    _group("honey", "honey", "العسل", r"honey", r"عسل(?: (?:ال)?(?:نحل|ابيض))?"),
    _group("sunflower", "sunflower seeds", "لب دوار الشمس", r"sunflower(?: seed)?", r"(?:لب |بذور )?دوار الشمس",
           r"sunflower"),
    _group("pumpkin", "pumpkin seeds", "لب القرع", r"pumpkin(?: seed)?", r"(?:لب |بذور )?قرع(?: عسلي)?", r"pumpkin"),
    _group("canola", "canola oil", "زيت الكانولا", r"canola(?: oil)?|rapeseed", r"(?:زيت )?كانولا", r"canola"),
    _group("olive", "olives", "الزيتون", r"olive(?: oil)?", r"(?:زيت )?(?:ال)?زيتون", r"olive"),
)
# "لحم بقري" must be read before the plain word for meat.
FOOD_GROUPS = tuple(sorted(FOOD_GROUPS, key=lambda group: group.key == "red_meat"))

_ALLERGY_RE = re.compile(r"allerg|intoleran|c(?:o)?eliac|حساسي|سيلياك")
_CLAUSE_RE = re.compile(r"[.;؛]|(?<!\w)(?:but|however|although|بس|لكن)(?!\w)")
_NOT_ALLERGIC_RE = re.compile(
    r"(?<!\w)(?:not|no|never|without|(?:do|does|did)(?:n't| not) have)\s+(?:\w+\s+){0,3}(?:allerg|intoleran)"
    r"|(?:م|ما )?عندكش|مالكش|مبقاش|مبقتش|ماعادش|مفيش|من غير حساسي|مش\s+(?:\w+\s+)?حساسي"
)
#: "Everything except ..." turns the named food around, so nothing is offered.
_EXCEPT_RE = re.compile(r"(?<!\w)(?:except|apart from|other than|ما ?عدا|غير|الا)(?!\w)")
_NOT_FOOD_RE = re.compile(
    r"(?<!\w)(?:dust|pollen|hay ?fever|season\w*|spring|cat|dog|pet|animal|fur|latex|perfume|fragrance|nickel|metal"
    r"|bee|wasp|insect|sting|sun(?:light)?|cold|sweat|skin|eczema|rhinitis|nasal|chest|asthma|mold|mould|smoke"
    r"|medic\w+|drug|penicillin|\w*cillin|antibiotic|aspirin|ibuprofen|sulfa\w*|anesthe\w+|anaesthe\w+|pills?)s?(?!\w)"
    r"|(?<!\w)و?[بلف]?(?:ال|لل)?(?:تراب|غبار|ربيع|قطط|قطه|كلاب|حيوانات|برفان|عطور|ريحه|شمس|برد|عرق|جلد|بشره"
    r"|انف|مناخير|جيوب|صدر|ربو|دوا|ادويه|بنسلين|مضاد\w*|اسبرين|نحل|حشرات|معدن|دخان)(?!\w)"
)


@dataclass(frozen=True)
class NamedAllergy:
    """What one saved sentence says; ``unchecked`` is a food the meals can't look for."""

    allergens: tuple[str, ...] = ()
    groups: tuple[FoodGroup, ...] = ()
    unchecked: bool = False


def named_allergy(text: str) -> NamedAllergy | None:
    """Reads a fact such as "You are allergic to peanuts"; None when it names no food allergy."""
    allergens: list[str] = []
    groups: list[FoodGroup] = []
    unchecked = False
    for clause in _CLAUSE_RE.split(_normalized(text)):
        if not _ALLERGY_RE.search(clause) or _NOT_ALLERGIC_RE.search(clause) or _EXCEPT_RE.search(clause):
            continue
        rest, found = clause, False
        for tags, pattern in _ALLERGEN_WORDS:
            rest, count = pattern.subn(" , ", rest)
            if count and tags:
                allergens += tags
                found = True
            elif count:
                unchecked = True
        for group in FOOD_GROUPS:
            rest, count = group.said.subn(" , ", rest)
            if count:
                groups.append(group)
                found = True
        if not found and not _NOT_FOOD_RE.search(clause) and _names_something(rest):
            unchecked = True
    if not (allergens or groups or unchecked):
        return None
    return NamedAllergy(tuple(dict.fromkeys(allergens)), tuple(groups), unchecked)


_FILLER_RE = re.compile(
    r"(?<!\w)(?:you|are|have|has|had|a|an|the|to|of|is|been|very|severe(?:ly)?|mild(?:ly)?|bad|strong|food|some|your"
    r"|allerg\w*|intoleran\w*|عندك|انت|من|في|علي|شديده|خفيفه|قويه|حساسي\w*|اكل|الاكل|طعام|الطعام|ال)(?!\w)"
)


def _names_something(text: str) -> bool:
    return bool(re.search(r"\w{2,}", _FILLER_RE.sub(" ", text)))


def food_in_groups(names: list[str], groups: tuple[FoodGroup, ...]) -> bool:
    """True when a food's own names, or those of its recipe ingredients, hold one of the foods."""
    texts = [_normalized(name) for name in names if name]
    return any(group.in_food.search(text) for group in groups for text in texts)


# --- What the chat says -------------------------------------------------------


def _joined(names: list[str], language: str) -> str:
    if language == "ar":
        return " و".join(names)
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _replaced(change: dict[str, Any], language: str) -> str:
    foods = change.get("in_meals") or []
    if len(foods) > 2:
        return "the foods that have it" if language == "en" else "الأكلات اللي فيها ده"
    if language == "ar":
        return _joined([food["arabic_name"] or food["name"] for food in foods], "ar")
    return _joined([food["name"][:1].lower() + food["name"][1:] for food in foods], "en")


def _places(change: dict[str, Any], language: str) -> str:
    column = 0 if language == "en" else 1
    allergens = _joined([ALLERGEN_NAMES[tag][column] for tag in change["allergens"]], language) \
        if change["allergens"] else ""
    foods = _joined([names[column] for names in change["group_names"]], language) if change["group_names"] else ""
    lists = ("your Food allergies", "your Disliked foods") if language == "en" \
        else ("الحساسية الغذائية", "الأطعمة اللي مش بتفضلها")
    link = " to " if language == "en" else " لقايمة "
    return _joined([f"{names}{link}{place}" for names, place in zip((allergens, foods), lists) if names], language)


def _english(change: dict[str, Any], state: str) -> str:
    if change["kind"] == "unchecked":
        return ("My meal plans can't check for this food yet, so please check your meals yourself."
                if state == "asked" else "Your meals don't check for this food. Swap any food that has it.")
    meals, places = change["meals"], _places(change, "en")
    replaced = _replaced(change, "en") if change["in_meals"] else ""
    label = " Read the label on packaged food too." if change["group_names"] else ""
    if state == "asked":
        swap = f" and replace {replaced} in your meals" if replaced and meals == "player" else ""
        coach = " Your Coach plans your meals, so tell them too." if meals == "coach" else ""
        return f"If you say yes, I also add {places}{swap}.{coach}{label}"
    if state == "undone":
        back = {"restored": " Your meals are back as they were.", "rebuilt": " Your meals were updated."}
        return f"Your meal settings are back as they were.{back.get(change.get('undo'), '')}"
    if meals == "coach":
        return f"I added {places}. Your Coach's meals did not change, so tell your Coach.{label}"
    if change["status"] == "failed":
        avoid = f" Don't eat {replaced} in them." if replaced else " Check them before you eat."
        return f"I added {places}, but I couldn't change your meals.{avoid}"
    swap = f" and replaced {replaced} in your meals" if replaced and meals == "player" else ""
    return f"I added {places}{swap}.{label}"


def _arabic(change: dict[str, Any], state: str) -> str:
    if change["kind"] == "unchecked":
        return ("لسه مش بقدر أراجع الأكلة دي في الوجبات، فراجع وجباتك بنفسك."
                if state == "asked" else "وجباتك مش بتتراجع على الأكلة دي. بدّل أي أكل فيه منها.")
    meals, places = change["meals"], _places(change, "ar")
    replaced = _replaced(change, "ar") if change["in_meals"] else ""
    label = " وراجع كمان مكونات الأكل المغلف." if change["group_names"] else ""
    if state == "asked":
        swap = f"، وهبدّل {replaced} في وجباتك" if replaced and meals == "player" else ""
        coach = " المدرب هو اللي بيحط وجباتك، فقوله هو كمان." if meals == "coach" else ""
        return f"لو وافقت، هضيف كمان {places}{swap}.{coach}{label}"
    if state == "undone":
        back = {"restored": " ووجباتك رجعت زي ما كانت.", "rebuilt": " ووجباتك اتحدّثت."}
        return f"إعدادات وجباتك رجعت زي ما كانت.{back.get(change.get('undo'), '')}"
    if meals == "coach":
        return f"ضفت {places}. وجبات المدرب متغيرتش، فقول للمدرب.{label}"
    if change["status"] == "failed":
        avoid = f" متاكلش {replaced} اللي فيها." if replaced else " راجعها قبل ما تاكل."
        return f"ضفت {places}، بس معرفتش أغير وجباتك.{avoid}"
    swap = f"، وبدّلت {replaced} في وجباتك" if replaced and meals == "player" else ""
    return f"ضفت {places}{swap}.{label}"


def meal_note(change: dict[str, Any] | None, state: str) -> dict[str, Any] | None:
    """The sentence under a fact: what Yes will do, or what it did; None when there is nothing to say."""
    if change is None or state == "declined":
        return None
    unchecked = change["kind"] == "unchecked"
    if state == "undone" and (unchecked or not change.get("undo")):
        return None
    failed = change["status"] == "failed"
    warn = state == "saved" and (unchecked or failed or change["meals"] == "coach")
    link = None
    if state == "saved" and change["meals"] == "player":
        link = "open" if failed else "see"
    return {"en": _english(change, state), "ar": _arabic(change, state),
            "tone": "warn" if warn else "done" if state == "saved" else "info", "link": link}
