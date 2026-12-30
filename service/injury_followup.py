"""The sign-up injury follow-up in chat, and the training pause on doctor's orders (#1038).

Right after the first program is built, the assistant asks about each injury
area the Player picked at sign-up, one area and one question at a time:

1. Has a doctor diagnosed it? (No: see a doctor; nothing changes.)
2. Did your doctor tell you to stop training? (can train / this part only /
   stop completely; stop completely pauses training.)
3. Which movements hurt? One tap at a time over the Movement restrictions.
4. Should I keep these out of your program? Yes saves them and rebuilds.

Every question, reply and button is fixed here in English and Egyptian Arabic;
the model writes none of it. A Player who says "stop" ends the follow-up for
every area, and it is never asked again.
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from agent.reply_actions import choice_actions, parse_offer_decision, yes_no_actions
from core.movement_restrictions import MOVEMENT_RESTRICTIONS
from database.ledger.injury_followup import OPEN_STEPS
from service.focus_extras import with_explanation

logger = logging.getLogger(__name__)

OFFER_KIND = "injury_followup"
#: How long a doctor's-orders pause covers before it is ended by "My doctor cleared me".
PAUSE_DAYS = 365

SHORT_PRESSING = "Pressing / fly (shoulder horizontal adduction under load)"
ALL_MOVEMENTS: tuple[str, ...] = tuple(MOVEMENT_RESTRICTIONS)

#: The movements shown first for each sign-up area (design doc table).
AREA_MOVEMENTS: dict[str, tuple[str, ...]] = {
    "knee": ("Knee flexion", "Loaded knee extension", "Deep hip flexion", "Hip adduction", "Hip abduction"),
    "hip": ("Deep hip flexion", "Hip adduction", "Hip abduction", "Spinal loading / flexion"),
    "back": ("Spinal loading / flexion", "Deep hip flexion"),
    "shoulder": ("Overhead pressing", SHORT_PRESSING),
    "wrist_or_elbow": ("Wrist loading", SHORT_PRESSING, "Overhead pressing"),
    "neck": ("Overhead pressing", "Spinal loading / flexion"),
    "other": ALL_MOVEMENTS,
}

#: Plain words and an example exercise for each Movement restriction.
MOVEMENT_WORDS: dict[str, tuple[str, str]] = {
    "Knee flexion": ("Bending the knee under load (leg curl)", "ثني الركبة بوزن (ليج كيرل)"),
    "Loaded knee extension": (
        "Straightening the knee under load (leg extension, squat)",
        "فرد الركبة بوزن (ليج إكستنشن، سكوات)",
    ),
    "Hip adduction": ("Squeezing legs together (adductor machine)", "ضم الرجلين (جهاز الأدكتور)"),
    "Hip abduction": ("Pushing legs apart (abductor machine)", "فتح الرجلين (جهاز الأبدكتور)"),
    "Deep hip flexion": ("Deep hip bend (deep squat, lunge)", "ثني الحوض لتحت خالص (سكوات عميق، لانج)"),
    "Spinal loading / flexion": (
        "Spine loading or bending (deadlift, back extension)",
        "حمل أو ثني الضهر (ديدليفت، باك إكستنشن)",
    ),
    "Overhead pressing": ("Overhead pressing (shoulder press)", "الضغط فوق الراس (شولدر بريس)"),
    SHORT_PRESSING: ("Chest pressing or fly (bench press, chest fly)", "ضغط أو فتح الصدر (بنش بريس، فلاي)"),
    "Wrist loading": ("Wrist loading (wrist curl)", "حمل على الرسغ (ريست كيرل)"),
}

#: The area inside a sentence ("your knee"); "other" reads as the injured part.
AREA_WORDS: dict[str, tuple[str, str]] = {
    "knee": ("knee", "الركبة"),
    "back": ("back", "الضهر"),
    "shoulder": ("shoulder", "الكتف"),
    "hip": ("hip", "الحوض"),
    "wrist_or_elbow": ("wrist or elbow", "الرسغ أو الكوع"),
    "neck": ("neck", "الرقبة"),
    "other": ("injured part", "المكان المصاب"),
}

STOP_CAN_TRAIN = "can_train"
STOP_AREA_ONLY = "area_only"
STOP_COMPLETELY = "completely"
SHOW_ALL = "show_all"
NONE_OF_THESE = "none"
DONE = "done"


def _lang(language: str | None) -> str:
    return "ar" if language == "ar" else "en"


def _area(area: str, language: str) -> str:
    english, arabic = AREA_WORDS.get(area, AREA_WORDS["other"])
    return arabic if language == "ar" else english


def movement_words(restriction: str, language: str) -> str:
    english, arabic = MOVEMENT_WORDS[restriction]
    return arabic if language == "ar" else english


# --- Fixed questions -------------------------------------------------------


def _diagnosed_question(area: str, language: str, *, from_chat: bool = False) -> str:
    if from_chat:
        # Started from chat (#1061): the Player told us now, not at sign-up.
        if language == "ar":
            return "دكتور كشف عليها وشخّصها؟"
        return "Has a doctor diagnosed it?"
    if language == "ar":
        if area == "other":
            return "بخصوص الإصابة اللي اخترتها في التسجيل: دكتور كشف عليها وشخّصها؟"
        return f"بخصوص إصابة {_area(area, language)} اللي اخترتها في التسجيل: دكتور كشف عليها وشخّصها؟"
    if area == "other":
        return "About the injury you picked at sign-up: has a doctor diagnosed it?"
    return f"About your {_area(area, language)} injury from sign-up: has a doctor diagnosed it?"


def _stop_question(language: str) -> str:
    return "الدكتور قالك توقف تمرين؟" if language == "ar" else "Did your doctor tell you to stop training?"


def _stop_options(area: str) -> list[tuple[str, str, str]]:
    return [
        ("No, I can train", "لا، أقدر أتمرن", STOP_CAN_TRAIN),
        (f"Stop training my {_area(area, 'en')} only", f"أوقف تمرين {_area(area, 'ar')} بس", STOP_AREA_ONLY),
        ("Stop training completely", "أوقف التمرين خالص", STOP_COMPLETELY),
    ]


def _movements_question(area: str, language: str) -> str:
    if language == "ar":
        return f"أنهي حركات بتوجع {_area(area, language)}؟ اختار واحدة، وبعدها تقدر تزوّد."
    return f"Which movements hurt your {_area(area, language)}? Tap one, then you can add more."


def _more_question(added: str, language: str) -> str:
    if language == "ar":
        return f"ضفت: {movement_words(added, language)}. في حركة تانية بتوجع؟"
    return f"Added: {movement_words(added, language)}. Any other movement that hurts?"


def _confirm_question(selected: list[str], language: str) -> str:
    names = "، ".join(movement_words(item, "ar") for item in selected) if language == "ar" else "; ".join(
        movement_words(item, "en") for item in selected
    )
    if language == "ar":
        return f"أشيلهم من برنامجك؟ {names}."
    return f"Should I keep these out of your program? {names}."


def _not_diagnosed_reply(area: str, language: str) -> str:
    if language == "ar":
        return (
            f"ياريت تكشف على {_area(area, language)} عند دكتور أو أخصائي علاج طبيعي. "
            "سبت برنامجك زي ما هو، والإصابة هتفضل متسجلة عندي."
        )
    return (
        f"Please get your {_area(area, language)} checked by a doctor or physiotherapist. "
        "I left your program as it is, and the injury stays on your card."
    )


def _paused_reply(language: str) -> str:
    if language == "ar":
        return (
            "امشي على كلام الدكتور. وقفت برنامجك وقفلت تذكيرات التمرين. "
            "لما الدكتور يسمحلك، دوس \"الدكتور سمحلي\" في الرئيسية أو في الإعدادات."
        )
    return (
        "Follow your doctor. I paused your program and turned your workout reminders off. "
        "When your doctor clears you, tap \"My doctor cleared me\" on Home or in Settings."
    )


def _nothing_kept_out_reply(area: str, language: str) -> str:
    if language == "ar":
        return f"تمام، مفيش حاجة هتتشال عشان {_area(area, language)}."
    return f"Okay, nothing to keep out for your {_area(area, language)}."


def _stop_reply(language: str) -> str:
    if language == "ar":
        return "تمام، مش هسألك عن الإصابات تاني. لو حاجة وجعتك قولي في أي وقت."
    return "Okay, I won't ask about your injuries again. If something hurts, tell me anytime."


def _resumed_reply(language: str) -> str:
    return "حمد لله على السلامة! رجّعت برنامجك وتذكيراتك." if language == "ar" else (
        "Great news! Your program and reminders are back on."
    )


# --- Typed answers ---------------------------------------------------------

_YES_RE = re.compile(
    r"^\s*(?:yes|yeah|yep|yup|y|sure|ok(?:ay)?|aywa|aiwa|ah|ايوه|أيوه|ايوة|أيوة|اه|آه|ايو|نعم|اكيد|أكيد)\s*[.!]*\s*$",
    re.IGNORECASE,
)
_NO_RE = re.compile(
    r"^\s*(?:no|nope|nah|n|not yet|la|la2|لا|لأ|لاء|لسه|لسة|مش لسه|محصلش|ماكشفتش|مكشفتش)\s*[.!]*\s*$",
    re.IGNORECASE,
)
_STOP_RE = re.compile(
    r"^\s*(?:stop|stop it|stop asking|enough|that's enough|no more questions|cancel|"
    r"خلاص|كفاية|بطل|بطّل|وقف|بس كفاية|خلاص بقى|مش عايز اسئلة|متسألنيش)\s*[.!]*\s*$",
    re.IGNORECASE,
)
_CAN_TRAIN_RE = re.compile(r"can train|i can|no\b|اقدر|أقدر|عادي|لا\b", re.IGNORECASE)
_COMPLETELY_RE = re.compile(r"complete|totally|all training|altogether|خالص|تماما|تمامًا|نهائي|كله", re.IGNORECASE)
_ONLY_RE = re.compile(r"\bonly\b|\bjust\b|بس", re.IGNORECASE)
_SHOW_ALL_RE = re.compile(r"show all|all 9|all nine|اعرض|التسعة|كل الحركات", re.IGNORECASE)
_NONE_RE = re.compile(r"^\s*(?:none|none of these|nothing|ولا واحدة|ولا حاجة|مفيش)\s*[.!]*\s*$", re.IGNORECASE)
_DONE_RE = re.compile(r"^\s*(?:done|that's all|thats all|that is all|finished|بس كده|خلصت|كده تمام)\s*[.!]*\s*$", re.IGNORECASE)
_CLEARED_RE = re.compile(
    r"(?:doctor|dr)\b.*\bclear|cleared me|الدكتور\s*(?:سمحلي|سمح لي|سمحلى)|سمحلي اتمرن|سمحلي أتمرن",
    re.IGNORECASE,
)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).casefold()


def _yes_no(query: str, offer_id: str | None) -> str | None:
    decision, is_button = parse_offer_decision(query, offer_id)
    if is_button:
        return decision
    if _YES_RE.match(query):
        return "yes"
    if _NO_RE.match(query):
        return "no"
    return None


def _option_answer(query: str, options: list[tuple[str, str, str]]) -> str | None:
    text = _norm(query)
    for english, arabic, token in options:
        if text in {_norm(english), _norm(arabic), _norm(token)}:
            return token
    return None


# --- Buttons ---------------------------------------------------------------


def _new_offer_id() -> str:
    return str(uuid.uuid4())


def _choice(offer_id: str, options: list[tuple[str, str, str]], language: str) -> list[dict[str, Any]]:
    """Buttons whose answer is the label the Player reads, so the bubble shows plain words."""
    return choice_actions(
        offer_id,
        [(english, arabic, arabic if language == "ar" else english) for english, arabic, _token in options],
        offer_kind=OFFER_KIND,
    )


def _movement_options(record: dict[str, Any], *, finishing: bool) -> list[tuple[str, str, str]]:
    shown = ALL_MOVEMENTS if record["show_all"] else AREA_MOVEMENTS.get(record["area"], ALL_MOVEMENTS)
    selected = set(record["selected"])
    options = [(*MOVEMENT_WORDS[item], item) for item in shown if item not in selected]
    if len(shown) < len(ALL_MOVEMENTS):
        options.append(("Show all 9", "اعرض التسعة", SHOW_ALL))
    if finishing:
        options.append(("That's all", "بس كده", DONE))
    else:
        options.append(("None of these", "ولا واحدة", NONE_OF_THESE))
    return options


# --- State machine ---------------------------------------------------------


def _open_record(ledger: Any) -> dict[str, Any] | None:
    for record in ledger.list_injury_followups():
        if record["step"] == "paused":
            return None
        if record["step"] in OPEN_STEPS:
            return record
    return None


def _from_chat(ledger: Any, record: dict[str, Any]) -> bool:
    """True when the injury was told in chat rather than picked at sign-up (#1061)."""
    injury_id = record.get("injury_id")
    getter = getattr(ledger, "get_injury_record", None)
    if not injury_id or not callable(getter):
        return False
    try:
        injury = getter(str(injury_id)) or {}
    except Exception:  # noqa: BLE001
        return False
    return str(injury.get("source_event_key") or "").startswith("chat-condition:")


def _ask(ledger: Any, record: dict[str, Any], language: str) -> tuple[str, list[dict[str, Any]]]:
    """Stores a fresh offer id for the record's current step and returns its question."""
    offer_id = _new_offer_id()
    ledger.update_injury_followup(record["area"], offer_id=offer_id, language=language)
    step = record["step"]
    area = record["area"]
    if step == "diagnosed":
        return _diagnosed_question(area, language, from_chat=_from_chat(ledger, record)), yes_no_actions(
            offer_id, offer_kind=OFFER_KIND
        )
    if step == "stop":
        return _stop_question(language), _choice(offer_id, _stop_options(area), language)
    if step == "movements":
        finishing = bool(record["selected"])
        text = (
            _more_question(record["selected"][-1], language)
            if finishing
            else _movements_question(area, language)
        )
        return text, _choice(offer_id, _movement_options(record, finishing=finishing), language)
    return _confirm_question(record["selected"], language), yes_no_actions(
        offer_id, offer_kind=OFFER_KIND, yes_en="Yes, keep them out", yes_ar="أيوه، شيلهم"
    )


def _next_question(ledger: Any, language: str) -> tuple[str, list[dict[str, Any]]] | None:
    record = _open_record(ledger)
    return _ask(ledger, record, language) if record is not None else None


def _joined(reply: str, ledger: Any, language: str) -> dict[str, Any]:
    """The reply, followed by the next area's first question when one is waiting."""
    following = _next_question(ledger, language)
    if following is None:
        return {"content": reply, "reply_actions": []}
    return {"content": f"{reply}\n\n{following[0]}", "reply_actions": following[1]}


def start(ledger: Any, areas: list[tuple[str, str | None]], language: str) -> None:
    """Queues the follow-up for the sign-up injury areas, in the order picked."""
    if areas:
        ledger.start_injury_followups(areas, _lang(language))


def current_question(ledger: Any, language: str) -> tuple[str, list[dict[str, Any]]] | None:
    """The open area's question with fresh buttons, for a chat reply (#1061)."""
    return _next_question(ledger, _lang(language))


def open_first_question(ledger: Any) -> bool:
    """Posts the first fixed question to chat right after the first program is built."""
    record = _open_record(ledger)
    if record is None or record.get("offer_id"):
        return False
    text, actions = _ask(ledger, record, _lang(record.get("language")))
    ledger.add_chat_message("assistant", text, actions=actions)
    return True


def owns_injury(ledger: Any, injury_id: str | None) -> bool:
    """True for a sign-up injury: the old physician question never asks about it."""
    if not injury_id or not callable(getattr(ledger, "injury_followup_injury_ids", None)):
        return False
    try:
        return str(injury_id) in ledger.injury_followup_injury_ids()
    except Exception:  # noqa: BLE001 - never break the old flow over this check
        logger.exception("Could not read the injury follow-up rows")
        return False


def is_active(ledger: Any) -> bool:
    try:
        return _open_record(ledger) is not None
    except Exception:  # noqa: BLE001
        return False


def handle_turn(
    db: Any,
    ledger: Any,
    query: str,
    *,
    player_account_id: str | None,
    language: str | None = None,
) -> dict[str, Any] | None:
    """Answers one Player turn that belongs to the open follow-up; ``None`` otherwise.

    A turn belongs to the follow-up when it is one of the current buttons, a
    typed word for one of them, "stop", or "my doctor cleared me" while paused.
    Anything else goes to the assistant as usual, and the follow-up waits.
    """
    if not callable(getattr(ledger, "list_injury_followups", None)):
        return None
    records = ledger.list_injury_followups()
    if not records:
        return None
    paused = next((item for item in records if item["step"] == "paused"), None)
    if paused is not None:
        if _CLEARED_RE.search(query or ""):
            return resume(db, ledger, player_account_id=player_account_id, language=language)
        return None
    record = _open_record(ledger)
    if record is None or not record.get("offer_id"):
        return None
    # The follow-up keeps the language it asked in: a button tap ("yes <id>")
    # carries no language of its own (staging 2026-12-17).
    language = _lang(record.get("language") or language)
    if re.search(r"[؀-ۿ]", query or ""):
        language = "ar"
    decision, is_button = parse_offer_decision(query, record["offer_id"])
    if is_button and decision is None:
        return None  # an old button from another offer
    if _STOP_RE.match(query or ""):
        for item in records:
            if item["step"] in OPEN_STEPS:
                ledger.update_injury_followup(item["area"], step="done", offer_id=None)
        return {"content": _stop_reply(language), "reply_actions": []}
    step = record["step"]
    area = record["area"]
    if step == "diagnosed":
        answer = _yes_no(query, record["offer_id"])
        if answer is None:
            return None
        if answer == "no":
            ledger.update_injury_followup(area, step="done", offer_id=None)
            return _joined(_not_diagnosed_reply(area, language), ledger, language)
        ledger.update_injury_followup(area, step="stop")
        return _reply_with_question(ledger, area, language)
    if step == "stop":
        answer = _option_answer(query, _stop_options(area)) or _typed_stop_answer(query)
        if answer is None:
            return None
        if answer == STOP_COMPLETELY:
            _pause(db, ledger, area)
            return {"content": _paused_reply(language), "reply_actions": [], "program_updated": False}
        ledger.update_injury_followup(area, step="movements", selected=[], show_all=area == "other")
        return _reply_with_question(ledger, area, language)
    if step == "movements":
        return _movement_turn(ledger, record, query, language)
    return _confirm_turn(db, ledger, record, query, language, player_account_id)


def _typed_stop_answer(query: str) -> str | None:
    text = query or ""
    if _COMPLETELY_RE.search(text):
        return STOP_COMPLETELY
    if _ONLY_RE.search(text):
        return STOP_AREA_ONLY
    if _NO_RE.match(text) or _CAN_TRAIN_RE.search(text):
        return STOP_CAN_TRAIN
    return None


def _reply_with_question(ledger: Any, area: str, language: str) -> dict[str, Any]:
    record = next(item for item in ledger.list_injury_followups() if item["area"] == area)
    text, actions = _ask(ledger, record, language)
    return {"content": text, "reply_actions": actions}


def _movement_turn(ledger: Any, record: dict[str, Any], query: str, language: str) -> dict[str, Any] | None:
    area = record["area"]
    finishing = bool(record["selected"])
    options = _movement_options(record, finishing=finishing)
    answer = _option_answer(query, options)
    if answer is None:
        if _SHOW_ALL_RE.search(query or "") and not record["show_all"]:
            answer = SHOW_ALL
        elif _NONE_RE.match(query or "") and not finishing:
            answer = NONE_OF_THESE
        elif (_DONE_RE.match(query or "") or _NO_RE.match(query or "")) and finishing:
            answer = DONE
    if answer is None:
        return None
    if answer == SHOW_ALL:
        ledger.update_injury_followup(area, show_all=True)
        return _reply_with_question(ledger, area, language)
    if answer == NONE_OF_THESE:
        ledger.update_injury_followup(area, step="done", offer_id=None)
        return _joined(_nothing_kept_out_reply(area, language), ledger, language)
    if answer == DONE:
        ledger.update_injury_followup(area, step="confirm")
        return _reply_with_question(ledger, area, language)
    ledger.update_injury_followup(area, selected=[*record["selected"], answer])
    remaining = [
        item for item in _movement_options({**record, "selected": [*record["selected"], answer]}, finishing=True)
        if item[2] in MOVEMENT_WORDS
    ]
    if not remaining and record["show_all"]:
        ledger.update_injury_followup(area, step="confirm")
    return _reply_with_question(ledger, area, language)


def _confirm_turn(
    db: Any,
    ledger: Any,
    record: dict[str, Any],
    query: str,
    language: str,
    player_account_id: str | None,
) -> dict[str, Any] | None:
    answer = _yes_no(query, record["offer_id"])
    if answer is None:
        return None
    area = record["area"]
    ledger.update_injury_followup(area, step="done", offer_id=None)
    if answer == "no":
        reply = "تمام، سبت برنامجك زي ما هو." if language == "ar" else "Okay, I left your program as it is."
        return _joined(reply, ledger, language)
    from service.profile import update_profile

    current = (ledger.get_player_profile() or {}).get("movement_restrictions") or []
    selected = list(dict.fromkeys([*current, *record["selected"]]))
    result = update_profile(
        db,
        ledger.ledger_id,
        {"movement_restrictions": selected},
        player_account_id,
        ledger,
        inference_gate_held=True,
    )
    if result.get("program_blocked"):
        reply = "حفظتهم وبلّغت الكوتش بتاعك." if language == "ar" else "Saved. Your coach was notified."
    elif result.get("program_rebuilt"):
        reply = (
            "تمام، شيلتهم وعملتلك البرنامج من جديد."
            if language == "ar"
            else "Saved. I rebuilt your program without them."
        )
        reply = with_explanation(reply, result.get("focus_cross_day_explanation"), language)
    else:
        reply = "تمام، حفظتهم." if language == "ar" else "Saved."
    joined = _joined(reply, ledger, language)
    joined["program_updated"] = bool(result.get("program_rebuilt"))
    joined["movement_restrictions_updated"] = True
    return joined


# --- Training pause on doctor's orders -------------------------------------


def _pause(db: Any, ledger: Any, area: str) -> None:
    from service.schedule import current_schedule

    _schedule, today = current_schedule(db, ledger.ledger_id, ledger=ledger)
    pause = ledger.schedule_training_pause(
        ledger.ledger_id,
        today.isoformat(),
        (today + timedelta(days=PAUSE_DAYS - 1)).isoformat(),
        datetime.now(UTC).isoformat(),
    )
    ledger.update_injury_followup(area, step="paused", offer_id=None, pause_id=pause["pause_id"])


def paused_area(ledger: Any) -> str | None:
    """The area whose doctor said stop training completely, while training is paused."""
    if not callable(getattr(ledger, "list_injury_followups", None)):
        return None
    try:
        records = ledger.list_injury_followups()
    except Exception:  # noqa: BLE001
        return None
    return next((item["area"] for item in records if item["step"] == "paused"), None)


def status(ledger: Any) -> dict[str, Any]:
    area = paused_area(ledger)
    return {"training_paused": area is not None, "area": area}


def resume(
    db: Any,
    ledger: Any,
    *,
    player_account_id: str | None = None,
    language: str | None = None,
) -> dict[str, Any] | None:
    """Ends the doctor's-orders pause and asks which movements hurt (step 3).

    Returns the chat reply for an in-chat "my doctor cleared me"; ``None`` when
    training is not paused.
    """
    from service.schedule import current_schedule

    record = next((item for item in ledger.list_injury_followups() if item["step"] == "paused"), None)
    if record is None:
        return None
    language = _lang(language or record.get("language"))
    _schedule, today = current_schedule(db, ledger.ledger_id, ledger=ledger)
    if record.get("pause_id"):
        ledger.end_training_pause(str(record["pause_id"]), (today - timedelta(days=1)).isoformat())
    area = record["area"]
    ledger.update_injury_followup(
        area, step="movements", selected=[], show_all=area == "other", pause_id=None
    )
    question = _reply_with_question(ledger, area, language)
    return {
        "content": f"{_resumed_reply(language)}\n\n{question['content']}",
        "reply_actions": question["reply_actions"],
    }


def resume_from_button(db: Any, ledger: Any, *, language: str | None = None) -> bool:
    """The Home or Settings "My doctor cleared me" button: resume and post step 3 to chat."""
    reply = resume(db, ledger, language=language)
    if reply is None:
        return False
    ledger.add_chat_message("assistant", reply["content"], actions=reply["reply_actions"])
    return True


def all_copy() -> list[str]:
    """Every fixed English and Arabic string, for wording tests."""
    texts: list[str] = []
    for language in ("en", "ar"):
        for area in AREA_WORDS:
            texts += [
                _diagnosed_question(area, language),
                _movements_question(area, language),
                _not_diagnosed_reply(area, language),
                _nothing_kept_out_reply(area, language),
            ]
        texts += [_stop_question(language), _paused_reply(language), _stop_reply(language), _resumed_reply(language)]
    return texts
