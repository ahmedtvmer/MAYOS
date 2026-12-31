"""Chat wording for "give me different meals" when the targets stay the same (#1241).

Pure text in, text or a decision out. ``assistant_graph`` decides when to use it,
and ``service/nutrition.py`` builds and saves the meals.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

#: Longer messages are never read as "I still want them".
_MAX_WORDS = 10

OFFER = (
    "Your Nutrition targets already match your current profile, so they stay the same. "
    "I can build you different meals for those targets. "
    "They replace your current meals and food swaps.",
    "أهدافك الغذائية متظبطة على بياناتك الحالية، فهتفضل زي ما هي. "
    "أقدر أعملك وجبات مختلفة على نفس الأهداف، وهتيجي مكان وجباتك الحالية والتبديلات اللي عملتها.",
)
#: The same offer again, in other words, so the Player never reads one reply twice.
OFFER_AGAIN = (
    "I can build you different meals. Your targets stay the same, "
    "and the new meals replace your current meals and food swaps.",
    "ماشي، أقدر أعملك وجبات مختلفة. أهدافك هتفضل زي ما هي، "
    "والوجبات الجديدة هتيجي مكان وجباتك الحالية والتبديلات اللي عملتها.",
)
_COST_NOTE = (
    "The new meals may cost more than your current ones.",
    "ممكن الوجبات الجديدة تتكلف أكتر من الحالية.",
)
_REPLY_HOW = (
    "Reply yes to build them, or no to keep your meals.",
    "رد بـ «أيوه» عشان أعملها، أو «لا» عشان تفضل على وجباتك.",
)
BUILT = (
    "Done. You have different meals for the same targets now. See them in the Nutrition tab.",
    "تمام، بقى عندك وجبات مختلفة على نفس الأهداف. شوفها في صفحة التغذية.",
)
_KEPT = (
    "I couldn't find another main protein that fits for {meals}, so it stays the same there.",
    "ملقتش بروتين أساسي تاني مناسب لـ{meals}، ففضل زي ما هو هناك.",
)
NOTHING_DIFFERENT = (
    "I couldn't find different meals that fit your targets and meal settings, so your meals stay as they are. "
    'You can still swap one food: say "swap X for Y".',
    "ملقتش وجبات مختلفة تناسب أهدافك وإعدادات وجباتك، فوجباتك فضلت زي ما هي. "
    "تقدر تبدّل أكلة واحدة: قول «بدل X بـ Y».",
)
MEALS_OFF = (
    "Planned meals are off, so there are no meals to change. "
    "Turn them on in the Nutrition tab, then ask me for new meals.",
    "الوجبات المخططة مقفولة، فمفيش وجبات أغيّرها. شغّلها من صفحة التغذية، وبعدها اطلب مني وجبات جديدة.",
)
_KEPT_MEALS = {
    ("training_day", "breakfast"): ("breakfast on training days", "فطار أيام التمرين"),
    ("training_day", "lunch"): ("lunch on training days", "غدا أيام التمرين"),
    ("training_day", "dinner"): ("dinner on training days", "عشا أيام التمرين"),
    ("rest_day", "breakfast"): ("breakfast on rest days", "فطار أيام الراحة"),
    ("rest_day", "lunch"): ("lunch on rest days", "غدا أيام الراحة"),
    ("rest_day", "dinner"): ("dinner on rest days", "عشا أيام الراحة"),
}


def _index(language: object) -> int:
    return 1 if str(language or "").startswith("ar") else 0


def offer_text(language: object, *, again: bool = False, may_cost_more: bool = False) -> str:
    index = _index(language)
    body = (OFFER_AGAIN if again else OFFER)[index]
    if may_cost_more:
        body = f"{body} {_COST_NOTE[index]}"
    return f"{body}\n\n{_REPLY_HOW[index]}"


def built_text(language: object, kept: Iterable[tuple[str, str]] = ()) -> str:
    index = _index(language)
    names = [_KEPT_MEALS[key][index] for key in kept]
    if not names:
        return BUILT[index]
    joined = (" و" if index else ", ").join(names)
    return f"{BUILT[index]}\n\n{_KEPT[index].format(meals=joined)}"


def is_first_offer(text: str) -> bool:
    return str(text or "").strip().startswith(OFFER)


def is_new_meals_reply(text: str) -> bool:
    """True for the replies above that a Player can still push back on."""
    return str(text or "").strip().startswith((*OFFER, *OFFER_AGAIN, *NOTHING_DIFFERENT))


# --- "no, I want one" ----------------------------------------------------------
# Every word of the message has to be known here, so a message about anything
# else (a food, an exercise, a number) is never taken for this.

_WANT = frozenset(
    "want wants wanna wnt wnat watn wan need nead give giv gve gimme make mak build create get do change chnge "
    "عايز عايزه عاوز عاوزه محتاج محتاجه نفسي اديني هات هاتلي هاتي اعمل اعملي اعملهالي اعملهولي اعمللي "
    "تعمل تعملي تعمللي غير غيرلي غيرها غيرهالي غيره تغير تغيرلي تغيرها "
    "3ayez 3ayz 3ayza 3ayeza 3awez 3awz 3awza 3aweza 3yz 3wz ayez ayza awez awza me7tag mehtag nefsy "
    "edeeny edeny edini hat hatly hatli e3mel e3mely e3mly e3mli a3mel a3mely a3mly 3mly te3mel te3mely te3mly "
    "ghayar ghayarly ghayarha ghyar 8ayar 8ayarly 8ayarha".split()
)
_NEW = frozenset(
    "new nw nwe neww newer different diffrent another other others fresh "
    "جديد جديده جداد تاني تانيه ثاني ثانيه مختلف مختلفه غيرهم "
    "gdeed gdeda gdeeda gded gdid gdida gedeed gedeeda gedid gedida geded gededa jdeed jdeeda jdid jadid jadida "
    "tany tani tanya tania mokhtalef mokhtalefa mo5talef mo5talefa".split()
)
_OBJECT = frozenset(
    "meal meals mels meels mals plan plans paln pln diet diets dite food foods nutrition eating menu one ones it them "
    "وجبه وجبات الوجبات وجباتي خطه الخطه خطتي نظام النظام نظامي اكل الاكل اكلي دايت الدايت غذائي تغذيه التغذيه "
    "واحد واحده غيرها غيره غيرهالي "
    "wagba wagbat wagabat wgbat wajbat khetta khota khotta 5etta nezam nizam nzam akl akel akli aklat taghzeya "
    "wa7ed wa7da wahed wahda".split()
)
_FILLER = frozenset(
    "no nope nah yes yeah yep ok okay but i im id me my the a an some please pls plz just still really so to for "
    "that this all bro man and now again anyway "
    "لا لاء لع ايوه ايوا اه طيب ماشي بس انا لسه برضو برضه بردو بقولك يا عم من فضلك لو سمحت كلها كله كمان دلوقتي بقي "
    "ليا لي ده دي و "
    "la la2 laa aywa aiwa ah tab tayeb mashy mashi bas ana lessa lesa bardo bardoo ya 3am men fadlak law sama7t "
    "kolha kolo kaman delwa2ty ba2a el il ly li da de di".split()
)
_VOCABULARY = _WANT | _NEW | _OBJECT | _FILLER
_DOUBT = frozenset("no nope nah but لا لاء لع بس la la2 laa bas".split())
_YES = frozenset("yes yeah yep ok okay ايوه ايوا اه ماشي aywa aiwa mashy mashi".split())
_SELF = frozenset("i im id انا ana عايز عايزه عاوز عاوزه 3ayez 3ayz 3ayza 3ayeza 3awez 3awz 3awza 3aweza".split())
#: Real words one letter away from a word above.
_NOT_TYPOS = frozenset(
    "means meats medals plane plant plains flesh "
    "عظام نظم انظام حديد شديد واجبات خطوه".split()
)
_WORD = re.compile(r"[^\W_]+")
_REQUEST_QUESTION = re.compile(
    r"^\s*(?:(?:no|but|yes|please)[\s,]+)*(?:can|could|would|will)\s+(?:you|i)\b"
    r"|^\s*(?:(?:لا|بس|طيب)[\s،,]+)*(?:ممكن|تقدر|ينفع)\s"
    r"|^\s*(?:(?:la|bas)[\s,]+)*(?:momken|mumkin|te2dar|yenfa3)\s"
)
_REQUEST_WORDS = frozenset("can could would will you ممكن تقدر ينفع momken mumkin te2dar yenfa3".split())
_DECLINES = re.compile(r"^\s*(?:no|nope|nah|la|la2|لا)[\s,،]+(?:need|change)\b")


def _known(word: str) -> str | None:
    """The word itself, or the word it is a one-letter typo of."""
    if word in _VOCABULARY or word in _REQUEST_WORDS:
        return word
    if len(word) < (5 if word.isascii() else 4) or word in _NOT_TYPOS:
        return None
    from agent.assistant_graph import _edit_distance_le_1

    # Sorted, so the same message always reads the same way.
    return next((
        known for known in sorted(_WANT | _NEW | _OBJECT)
        if len(known) >= 4 and known[0] == word[0] and _edit_distance_le_1(word, known)
    ), None)


def insists(normalized: str) -> bool:
    """True for a short "I do want new meals", given text from ``_normalize_nutrition_query``.

    Only meaningful right after one of our replies about the same meals.
    """
    text = normalized.replace("'", "").replace("’", "")
    asks = "?" in text or "؟" in text
    if asks and not _REQUEST_QUESTION.search(text) or _DECLINES.search(text):
        return False
    words = [_known(word) for word in _WORD.findall(text)]
    if not words or len(words) > _MAX_WORDS or None in words:
        return False
    found = set(words)
    wants, new, thing = bool(found & _WANT), bool(found & _NEW), bool(found & _OBJECT)
    if wants:
        return new or thing or bool(found & _SELF)
    return new and thing and not found & _DOUBT


def says_yes(normalized: str) -> bool:
    """True when an insisting message is a clear yes, such as "yes give me new meals"."""
    words = _WORD.findall(normalized)
    return bool(words) and words[0] in _YES and not _DOUBT & set(words)


# --- asking for new meals without the word "plan" --------------------------------

_END = r"\s*(?:please|pls|plz|لو\s+سمحت|من\s+فضلك)?[\s.!?؟]*$"
_NEW_MEALS = re.compile(
    r"^\W*(?:(?:hi|hey|please|ok|okay|so|but|yes|yeah|actually)\W+)*(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?)?"
    r"(?:i\s+(?:just\s+)?(?:want|need|would\s+like)\s+|i'?d\s+like\s+)?"
    r"(?:(?:to\s+)?(?:give|make|build|create|get)\s+(?:me\s+)?)?(?:some\s+)?"
    r"(?:new|different|diffrent|other)\s+meals" + _END
    + r"|^\W*(?:please\s+)?(?:(?:can|could|would|will)\s+you\s+)?(?:please\s+)?"
    r"(?:change|refresh|regenerate|rebuild|redo)\s+(?:all\s+)?(?:of\s+)?(?:my|the)\s+meals" + _END
    + r"|^\W*(?:(?:ممكن|لو\s+سمحت)\s+)?(?:انا\s+)?(?:عايزه?|عاوزه?|محتاجه?|اعمل(?:لي|ي)?|تعمل(?:لي|ي)?|اديني|هاتلي)\s+"
    r"وجبات\s+(?:جديده?|تانيه?|مختلفه?|غير\s+دي)" + _END
    + r"|^\W*(?:(?:ممكن|لو\s+سمحت)\s+)?(?:انا\s+عايز\s+)?(?:ت|ا)?غير(?:لي)?\s+(?:كل\s+)?(?:الوجبات|وجباتي)(?:\s+كلها)?" + _END
    + r"|^\W*(?:momken\s+)?(?:ana\s+)?(?:3a(?:y[ei]?z|w[ei]?z)a?|[ea]?3m[ei]?l(?:l?[iy])?|edeeny|hatly)\s+"
    r"(?:wagbat|wagabat|wgbat)\s+(?:g[ei]?d[ei]+d[ah]?|tan[iy]a?|mo(?:kh|5)talefa?)" + _END
)


def asks_for_new_meals(normalized: str) -> bool:
    """True when the whole message asks for new or different meals."""
    return _NEW_MEALS.search(normalized) is not None
