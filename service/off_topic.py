"""Off-topic chat: code-built replies, a warning at 3 and a pause at 5 per local day (#950).

The answer model only judges scope: for an out-of-scope message it replies with
exactly ``OFF_TOPIC``. Everything after that is decided here, in code: which
rotating reply the Player sees, the warning, the pause and the counts. No
message text is stored, only the per-day count.
"""

import logging
import re
from datetime import UTC, datetime
from typing import Any, Literal

logger = logging.getLogger(__name__)

MARKER = "OFF_TOPIC"
WARN_AT = 3
PAUSE_AT = 5

Script = Literal["en", "ar", "franco"]

_ARABIC_SCRIPT = re.compile(r"[؀-ۿ]")
_MARKER_NOISE = re.compile(r"[\s`*_\-.\"'!:\[\]()]+")

REPLIES: dict[Script, tuple[str, ...]] = {
    "en": (
        "That one's outside my lane: I stick to training, food and recovery. What are you working on today?",
        "I'll pass on that one; I'm your gym buddy, not a general assistant. Anything on your training or meals I can help with?",
        "Not my area, honestly. Ask me about your program, technique, nutrition or recovery and I'm all in.",
        "I keep to the gym side of life. Want to go over today's session or your food instead?",
        "That's off my turf. Training, nutrition, sleep and recovery are where I can actually help. What do you need?",
        "I'll leave that one to someone else. Got a question about your lifts or your eating?",
    ),
    "ar": (
        "دي بره اللي أقدر أساعدك فيه، أنا معاك في التمرين والأكل والريكفري. عايز نشتغل على إيه النهارده؟",
        "مش هقدر أفيدك في دي، أنا صاحبك في الجيم مش مساعد عام. في حاجة في تمرينك أو أكلك أساعدك فيها؟",
        "دي مش منطقتي بصراحة. اسألني عن البرنامج أو التكنيك أو التغذية أو الريكفري وأنا معاك.",
        "أنا بركّز على الجيم بس. تحب نراجع تمرينة النهارده أو أكلك بدل كده؟",
        "دي بعيدة عن شغلي. التمرين والأكل والنوم والريكفري هما اللي أقدر أساعدك فيهم فعلًا، محتاج إيه؟",
        "هسيب دي لحد تاني. عندك سؤال عن رفعاتك أو أكلك؟",
    ),
    "franco": (
        "Di bara elly a2dar asa3dak feeh, ana ma3ak fel tamreen wel akl wel recovery. 3ayez nshta8al 3ala eh ennaharda?",
        "Msh ha2dar afeedak f di, ana sa7bak fel gym msh assistant 3am. Fe 7aga f tamreenak aw aklak asa3dak feeha?",
        "Di msh mante2ty bsara7a. Es2alny 3an el program aw el technique aw el nutrition aw el recovery w ana ma3ak.",
        "Ana barakez 3al gym bas. T7eb nrage3 tamreenet ennaharda aw aklak badal keda?",
        "Di b3eeda 3an sho8ly. El tamreen wel akl wel nom wel recovery homa elly a2dar asa3dak feehom, m7tag eh?",
        "Hseeb di l 7ad tany. 3andak so2al 3an raf3atak aw aklak?",
    ),
}

_WARNING: dict[Script, dict[int, str]] = {
    "en": {
        2: "Heads-up: two more off-topic messages today and I'll pause our chat until tomorrow.",
        1: "Heads-up: one more off-topic message today and I'll pause our chat until tomorrow.",
    },
    "ar": {
        2: "خد بالك: لو بعتّ رسالتين كمان بره التمرين النهارده، هوقف الشات لحد بكره.",
        1: "خد بالك: لو بعتّ رسالة كمان بره التمرين النهارده، هوقف الشات لحد بكره.",
    },
    "franco": {
        2: "Khod balak: law ba3att resalteen kaman bara el tamreen ennaharda, hawa2af el chat le7ad bokra.",
        1: "Khod balak: law ba3att resala kaman bara el tamreen ennaharda, hawa2af el chat le7ad bokra.",
    },
}

_PAUSED_NOW: dict[Script, str] = {
    "en": "That's the fifth off-topic message today, so I'm pausing our chat until tomorrow. "
    "Your program, logging and the rest of the app still work as usual.",
    "ar": "دي خامس رسالة بره التمرين النهارده، فهوقف الشات لحد بكره. "
    "البرنامج والتسجيل وباقي الأبلكيشن شغالين عادي.",
    "franco": "Di 5ames resala bara el tamreen ennaharda, fa hawa2af el chat le7ad bokra. "
    "El program wel tasgeel w ba2y el app sha8aleen 3ady.",
}

_PAUSED: dict[Script, str] = {
    "en": "Our chat is paused until tomorrow. Your program, logging and the rest of the app still work as usual.",
    "ar": "الشات واقف لحد بكره. البرنامج والتسجيل وباقي الأبلكيشن شغالين عادي.",
    "franco": "El chat wa2ef le7ad bokra. El program wel tasgeel w ba2y el app sha8aleen 3ady.",
}


def is_marker(text: str) -> bool:
    """True when the model's whole answer is the off-topic marker."""
    return _MARKER_NOISE.sub("", text or "").upper() == "OFFTOPIC"


def script_of(query: str) -> Script:
    """The script the Player wrote in: Franco, Arabic or English."""
    from agent.player_tone import is_franco

    if _ARABIC_SCRIPT.search(query or ""):
        return "ar"
    return "franco" if is_franco(query or "") else "en"


def local_day(ledger: Any, ledger_id: str, now: datetime | None = None) -> str:
    """The Player's current local day; the pause lifts at local midnight."""
    from service.weight_history import player_local_date

    try:
        return player_local_date(ledger, ledger_id, now).isoformat()
    except Exception:
        logger.exception("Off-topic local day fell back to UTC")
        return (now or datetime.now(UTC)).date().isoformat()


def paused_reply(store: Any, account_id: str | None, day: str, query: str) -> str | None:
    """The fixed reply while chat is paused for the day; None when chat is open."""
    if store is None or not account_id:
        return None
    if store.off_topic_count(account_id, day) < PAUSE_AT:
        return None
    return _PAUSED[script_of(query)]


def off_topic_reply(store: Any, account_id: str | None, day: str, query: str) -> str:
    """Counts one off-topic message and returns the reply for that count."""
    script = script_of(query)
    replies = REPLIES[script]
    if store is None or not account_id:
        return replies[0]
    count, variant = store.record_off_topic(account_id, day, len(replies))
    if count >= PAUSE_AT:
        return _PAUSED_NOW[script]
    reply = replies[variant % len(replies)]
    if count >= WARN_AT:
        reply = f"{reply}\n\n{_WARNING[script][PAUSE_AT - count]}"
    return reply
