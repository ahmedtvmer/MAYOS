"""Kind push: what a lifter's notifications say and when a nudge may go (#983).

Owner rules (Thomas, 2026-12-03/04; samples page approved 2026-12-04):

* Pushes only for: the workout reminder, a workout that didn't happen, a food
  log not filled in, water, supplements, good news and Coach updates. A weaker
  lift, a stall, food off target and the weight trend stay in the app.
* No blame: no count of missed days, never "missed" or "failed". Every nudge
  carries a way forward as buttons.
* At most 3 nudges in 7 days (1 once the lifter went quieter), and at most
  one nudge (workout or food) per local day of the lifter. Reminders the
  lifter turned on don't count (owner decision 2026-12-24, #1196: the
  two-good-news-pushes wait was dropped).
* Three nudges in a row with nothing done: halve (cap 1) and say so in the app.
* Voices: Gentle (default), Buddy, Strict. Strict starts a 2-week trial; good
  news and Coach updates read the same in every voice.

Copy is lock-screen safe: no weights, body numbers or health details.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Any

GENTLE = "gentle"
BUDDY = "buddy"
STRICT = "strict"
VOICES = (GENTLE, BUDDY, STRICT)

STRICT_TRIAL_DAYS = 14
# No answer this long after the trial question: back to Gentle (no second push).
STRICT_TRIAL_ANSWER_DAYS = 3

# Push event names (push_events.template_id for the kinds that are counted).
NUDGE_WORKOUT = "nudge_workout"
NUDGE_FOOD = "nudge_food"
NUDGES = (NUDGE_WORKOUT, NUDGE_FOOD)
STRICT_TRIAL = "strict_trial"
SHIELD_EARNED = "shield_earned"
SHIELD_USED = "shield_used"
# Good news: the existing encouraging and progress events, plus the shield.
GOOD_NEWS = ("record_synced", "week_complete", "rank_reached", "back_after_break",
             "slip_recovered", SHIELD_EARNED, SHIELD_USED)

NUDGE_CAP = 3
QUIET_NUDGE_CAP = 1
NUDGE_WINDOW = timedelta(days=7)
IGNORED_IN_A_ROW = 3
# A workout nudge goes this long after the lifter's usual training time,
# or 1 hour before Sleep hours start (never earlier than 30 min after usual time).
NUDGE_AFTER_TRAINING = timedelta(hours=2)
WORKOUT_NUDGE_BEFORE_SLEEP = timedelta(hours=1)
WORKOUT_NUDGE_MIN_AFTER_TRAINING = timedelta(minutes=30)
WORKOUT_NUDGE_WINDOW = timedelta(hours=1)
# The food nudge goes this long before Sleep hours start.
FOOD_NUDGE_BEFORE_SLEEP = timedelta(hours=2)
COMEBACK_XP = 50

# Button routes; the app and the web worker run the action on open.
ROUTE_SHORT = "/home?nudge=short"
ROUTE_TOMORROW = "/home?nudge=tomorrow"
ROUTE_FOOD = "/home?push=nutrition"
ROUTE_KEEP_STRICT = "/home?voice=strict"
ROUTE_GENTLE = "/home?voice=gentle"
# A tap on the message itself: iPhone web push shows no buttons, so the app
# offers the same choices when it opens.
ROUTE_CHOOSE_WORKOUT = "/home?nudge=choose"
ROUTE_CHOOSE_VOICE = "/home?voice=ask"

_WEEKDAYS = {
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
    "ar": ("الاتنين", "التلات", "الأربع", "الخميس", "الجمعة", "السبت", "الحد"),
}


def voice_of(prefs: dict[str, Any]) -> str:
    voice = prefs.get("voice")
    return voice if voice in VOICES else GENTLE


def _lang(language: str | None) -> str:
    return "ar" if (language or "").startswith("ar") else "en"


def session_day(name: str | None, language: str) -> str:
    """"Push day" from a program day name; "Leg day" stays as it is."""
    session = " ".join(str(name or "").split())[:40]
    if _lang(language) == "ar":
        return f"يوم {session}" if session else "يوم التمرين"
    if not session:
        return "Training day"
    return session if session.lower().endswith("day") else f"{session} day"


def _session(name: str | None, language: str) -> str:
    session = " ".join(str(name or "").split())[:40]
    if session:
        return session
    return "التمرين" if _lang(language) == "ar" else "Training"


# --- Birthday (#1044): good news, never counted as a nudge -------------------------

BIRTHDAY = "birthday"
ROUTE_BIRTHDAY = "/home"


def birthday(language: str, voice: str, *, female: bool = False) -> dict[str, Any]:
    """One warm message on the lifter's birthday, in their voice; no workout ask."""
    if _lang(language) == "ar":
        you = "انتي طيبة" if female else "انت طيب"
        champ = "يا وحشة" if female else "يا وحش"
        title, body = {
            GENTLE: (f"كل سنة و{you} 🎂", "سنة حلوة ليك جوه الجيم وبرّه." if not female
                     else "سنة حلوة ليكي جوه الجيم وبرّه."),
            BUDDY: (f"كل سنة و{you} {champ} 🎉🎂", "سنة كمان أقوى. استمتع بيومك 💪" if not female
                    else "سنة كمان أقوى. استمتعي بيومك 💪"),
            STRICT: (f"كل سنة و{you}. 🎂", "استمتع بالنهارده. السنة الجاية بتاعتك." if not female
                     else "استمتعي بالنهارده. السنة الجاية بتاعتك."),
        }[voice if voice in VOICES else GENTLE]
    else:
        title, body = {
            GENTLE: ("Happy birthday 🎂", "Wishing you a great year, in and out of the gym."),
            BUDDY: ("Happy birthday! 🎉🎂", "Another year stronger. Enjoy your day, legend 💪"),
            STRICT: ("Happy birthday. 🎂", "Enjoy today. The year ahead is yours."),
        }[voice if voice in VOICES else GENTLE]
    return {"title": title, "body": body, "url": ROUTE_BIRTHDAY}


def is_birthday(birthday_iso: str | None, today: date) -> bool:
    """True on the birthday's month and day; Feb 29 counts on Feb 28 in other years."""
    if not birthday_iso:
        return False
    try:
        born = date.fromisoformat(str(birthday_iso)[:10])
    except ValueError:
        return False
    if (born.month, born.day) == (today.month, today.day):
        return True
    leap = today.year % 4 == 0 and (today.year % 100 != 0 or today.year % 400 == 0)
    return (born.month, born.day) == (2, 29) and not leap and (today.month, today.day) == (2, 28)


# --- Workout reminder (turned on by the lifter) ---------------------------------


def workout_reminder(language: str, voice: str, *, day: date, session_name: str | None,
                     streak: int = 0) -> tuple[str, str]:
    """Title and body naming the day and its session; emojis per the samples."""
    lang = _lang(language)
    weekday = _WEEKDAYS[lang][day.weekday()]
    label = session_day(session_name, lang)
    session = _session(session_name, lang)
    if lang == "ar":
        if voice == BUDDY:
            return f"{label}، يلا بينا 🔥", "هات انت الطاقة وأنا أعدّلك الستات 😎"
        if voice == STRICT:
            return f"{label}. 💪", "الخطة جاهزة. انزل وخلّصها."
        if streak >= 2:
            return f"النهارده {label} 🔥", f"الأسبوع رقم {streak} في الستريك. تمرينة كمان وتكمّل."
        return f"{weekday} {label} 💪", "الخطة جاهزة، انزل بس."
    if voice == BUDDY:
        return f"{label}, let's gooo 🔥", "You bring the energy, I'll count the sets 😎"
    if voice == STRICT:
        return f"{label}. 💪", "The plan is ready. Show up and get it done."
    if streak >= 2:
        return f"{label} today 🔥", f"Week {streak} of your streak. One more {session} keeps it going."
    return f"{weekday} is {label} 💪", "Your plan is set, just show up."


# --- Nudges (count toward 3) ------------------------------------------------------


def workout_nudge(language: str, voice: str, session_name: str | None) -> dict[str, Any]:
    """The workout that didn't happen: 20 min first, then Tomorrow."""
    lang = _lang(language)
    label = session_day(session_name, lang)
    session = _session(session_name, lang)
    if lang == "ar":
        title, body = {
            GENTLE: ("يومك زحمة؟ 🙂", f"20 دقيقة سريعين دلوقتي بيتحسبوا، أو نأجل الـ {session} لبكرة."),
            BUDDY: ("ولا يهمك 😉", f"{session} سريع 20 دقيقة والأسبوع ماشي، أو بكرة تمام."),
            STRICT: (f"تمرين {session} لسه قايم", "20 دقيقة دلوقتي أو بكرة أول حاجة. اختار."),
        }[voice]
        actions = [{"action": "short", "title": "20 دقيقة", "url": ROUTE_SHORT},
                   {"action": "tomorrow", "title": "بكرة", "url": ROUTE_TOMORROW}]
    else:
        title, body = {
            GENTLE: ("Busy day? 🙂", f"A quick 20 minutes now still counts, or {label} can move to tomorrow."),
            BUDDY: ("No stress 😉", f"A fast 20-minute {session} keeps the week alive, or tomorrow works."),
            STRICT: (f"{label} is still on", "20 minutes now, or first thing tomorrow. Pick one."),
        }[voice]
        actions = [{"action": "short", "title": "20 min", "url": ROUTE_SHORT},
                   {"action": "tomorrow", "title": "Tomorrow", "url": ROUTE_TOMORROW}]
    return {"title": title, "body": body, "url": ROUTE_CHOOSE_WORKOUT, "actions": actions}


# --- PR challenge (#1022) --------------------------------------------------------
# Lift PRs (weight × reps) may show on the lock screen; body weight, body
# composition and health numbers never do. The PR is "waiting for you", never
# "still standing" (Thomas, 2026-12-16): nothing may read as blame.


def pr_text(pr: dict[str, Any], language: str) -> str:
    """``80 kg × 5`` / ``80 كيلو × 5`` from a lift PR (weight and reps only)."""
    kg = float(pr["kg"])
    weight = f"{kg:g}"
    unit = "كيلو" if _lang(language) == "ar" else "kg"
    return f"{weight} {unit} × {int(pr['reps'])}"


def pr_nudge(language: str, voice: str, pr: dict[str, Any], session_name: str | None,
             *, in_session: bool) -> dict[str, Any]:
    """The workout nudge naming a PR to beat, for a lifter who's been off lately.

    ``in_session``: the lift is in the next session ("beat it today");
    otherwise it is the most recent PR on any lift.
    """
    lang = _lang(language)
    label = session_day(session_name, lang)
    session = _session(session_name, lang)
    lift, record = str(pr["lift"]), pr_text(pr, lang)
    if lang == "ar":
        if in_session:
            title, body = {
                GENTLE: (f"الـ PR بتاعك في {lift} مستنيك 💪",
                         f"{record}. عشرين دقيقة النهارده ممكن تكسره، أو نأجل الـ {session} لبكرة."),
                BUDDY: (f"{record} في {lift} شكلها هتتكسر 😏", "يلا بينا، عشرين دقيقة كفاية، أو بكرة تمام."),
                STRICT: (f"PR الـ {lift}: {record} 🏆", "النهارده. روح خده. عشرين دقيقة دلوقتي أو بكرة أول حاجة."),
            }[voice]
        else:
            title, body = {
                GENTLE: (f"عملت {record} في {lift} 💪",
                         f"تمرينة الـ {session} النهارده خطوة للـ PR الجاي. عشرين دقيقة بتتحسب."),
                BUDDY: (f"{record} في {lift} 😎", f"اللي عمل كده لسه موجود. {session} سريع النهارده، أو بكرة."),
                STRICT: (f"PR الـ {lift}: {record} 🏆", f"كمّل. {session} النهارده عشرين دقيقة، أو بكرة أول حاجة."),
            }[voice]
        actions = [{"action": "short", "title": "20 دقيقة", "url": ROUTE_SHORT},
                   {"action": "tomorrow", "title": "بكرة", "url": ROUTE_TOMORROW}]
    else:
        if in_session:
            title, body = {
                GENTLE: (f"Your {lift} PR is waiting for you 💪",
                         f"{record}. A quick 20 minutes today could beat it, or {label} can move to tomorrow."),
                BUDDY: (f"{record} on {lift} looks breakable 😏", "Let's go. 20 minutes is enough, or tomorrow works."),
                STRICT: (f"{lift} PR: {record} 🏆", "Today. Go take it. 20 minutes now, or first thing tomorrow."),
            }[voice]
        else:
            title, body = {
                GENTLE: (f"You hit {record} on {lift} 💪",
                         f"Today's {session} session builds toward the next one. 20 minutes counts."),
                BUDDY: (f"{record} on {lift} 😎", f"That lifter is still in there. Quick {session} today, or tomorrow."),
                STRICT: (f"{lift} PR: {record} 🏆", f"Keep it moving. {session} today, 20 minutes, or first thing tomorrow."),
            }[voice]
        actions = [{"action": "short", "title": "20 min", "url": ROUTE_SHORT},
                   {"action": "tomorrow", "title": "Tomorrow", "url": ROUTE_TOMORROW}]
    return {"title": title, "body": body, "url": ROUTE_CHOOSE_WORKOUT, "actions": actions}


def pr_reminder(language: str, voice: str, *, session_name: str | None,
                pr: dict[str, Any]) -> tuple[str, str]:
    """The weekly reminder naming a PR lift in today's session (#1022)."""
    lang = _lang(language)
    label = session_day(session_name, lang)
    lift, record = str(pr["lift"]), pr_text(pr, lang)
    if lang == "ar":
        return {
            GENTLE: (f"النهارده {label} 💪", f"فيه {lift}، والـ PR بتاعك {record}."),
            BUDDY: (f"{label}، يلا بينا 🔥", f"PR الـ {lift} {record} مستنيك 😎"),
            STRICT: (f"{label}. 💪", f"PR الـ {lift}: {record}. اكسره."),
        }[voice]
    return {
        GENTLE: (f"{label} today 💪", f"{lift} is on it. Your PR: {record}."),
        BUDDY: (f"{label}, let's gooo 🔥", f"{lift} PR {record} is waiting for you 😎"),
        STRICT: (f"{label}. 💪", f"{lift} PR: {record}. Beat it."),
    }[voice]


def food_nudge(language: str, voice: str) -> dict[str, Any]:
    lang = _lang(language)
    if lang == "ar":
        title, body = {
            GENTLE: ("كلت إيه النهارده؟", "سجّله في ضغطتين قبل ما تنام."),
            BUDDY: ("اتعشيت؟", "سجّل أكل النهارده، ولو بالتقريب."),
            STRICT: ("سجّل أكل النهارده", "دقيقة واحدة وخلصت."),
        }[voice]
        actions = [{"action": "food", "title": "سجّل الأكل", "url": ROUTE_FOOD}]
    else:
        title, body = {
            GENTLE: ("What did you eat today?", "Two taps to log it before bed."),
            BUDDY: ("Dinner done?", "Throw today's food in the log. Even a rough guess helps."),
            STRICT: ("Log today's food", "One minute, then you're done."),
        }[voice]
        actions = [{"action": "food", "title": "Log food", "url": ROUTE_FOOD}]
    return {"title": title, "body": body, "url": ROUTE_FOOD, "actions": actions}


def strict_trial_question(language: str) -> dict[str, Any]:
    if _lang(language) == "ar":
        return {"title": "أسبوعين بالأسلوب الحازم", "body": "تكمّل بيه ولا ترجع للهادي؟",
                "url": ROUTE_CHOOSE_VOICE, "actions": [
                    {"action": "keep_strict", "title": "كمّل حازم", "url": ROUTE_KEEP_STRICT},
                    {"action": "gentle", "title": "الهادي", "url": ROUTE_GENTLE}]}
    return {"title": "Two weeks of Strict", "body": "Keep it, or go back to Gentle?",
            "url": ROUTE_CHOOSE_VOICE, "actions": [
                {"action": "keep_strict", "title": "Keep Strict", "url": ROUTE_KEEP_STRICT},
                {"action": "gentle", "title": "Gentle", "url": ROUTE_GENTLE}]}


# --- Good news and the rest (same words in every voice) ---------------------------

EVENT_TITLES = {
    "record_synced": (("New PR 🏆", "Go see it 💪"), ("PR جديد 🏆", "ادخل شوفه 💪")),
    "week_complete": (("Full week", "Every planned day. That's how it's done."),
                      ("أسبوع كامل", "كل الأيام اللي كانت في خطتك. كده الشغل!")),
    "rank_reached": (("You reached a new rank", "Nice work. See what's next."),
                     ("وصلت لرانك جديد", "شغل حلو. شوف اللي جاي.")),
    "back_after_break": (("Welcome back", f"+{COMEBACK_XP} comeback XP. The first one back is the hardest."),
                         ("نورت تاني", f"+{COMEBACK_XP} XP رجوع. أول تمرينة بعد البريك هي الأصعب.")),
    "slip_recovered": (("Back on track", "Keep it rolling."), ("رجعت على السكة", "كمّل كده.")),
    SHIELD_EARNED: (("You earned a streak shield", "Two full weeks. It protects your streak on a busy week."),
                    ("كسبت درع للستريك", "أسبوعين كاملين. بيحمي الستريك في أسبوع زحمة.")),
}


def shield_used(language: str, weeks: int) -> tuple[str, str]:
    if _lang(language) == "ar":
        return "الدرع حمى الستريك بتاعك", f"{weeks} أسابيع ولسه. هتكسب درع جديد بعد أسبوعين كاملين."
    return "Your shield saved your streak", f"{weeks} weeks and counting. Earn a new one in 2 full weeks."


# --- When a nudge may go ------------------------------------------------------------


def nudge_allowed(
    events: list[dict[str, Any]],
    now: datetime,
    *,
    quiet: bool,
    zone: tzinfo | None = None,
) -> bool:
    """``events``: this account's push events, each with ``template_id`` and ``created_at``.

    At most 3 (quiet: 1) nudges in the last 7 days, and at most one nudge
    (workout or food) per local day of the lifter.
    """
    tz = zone or now.tzinfo or UTC

    def at(event: dict[str, Any]) -> datetime:
        parsed = datetime.fromisoformat(str(event["created_at"]))
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)

    nudges = [event for event in events if event.get("template_id") in NUDGES]
    recent = [event for event in nudges if now - at(event) < NUDGE_WINDOW]
    if len(recent) >= (QUIET_NUDGE_CAP if quiet else NUDGE_CAP):
        return False
    today = now.astimezone(tz).date()
    return not any(at(event).astimezone(tz).date() == today for event in nudges)


def ignored_in_a_row(nudges: list[dict[str, Any]], acted: Any) -> bool:
    """The last three nudges, newest last, all went without the thing being done.

    ``acted(nudge)`` says whether the lifter trained (or moved the day) for a
    workout nudge, or logged food that day for a food nudge.
    """
    last = nudges[-IGNORED_IN_A_ROW:]
    return len(last) == IGNORED_IN_A_ROW and not any(acted(nudge) for nudge in last)


# Words no push may use (EN and AR), checked over every copy table in tests.
BLAME_WORDS = ("missed", "failed", "skipped", "lazy", "excuse", "need to talk",
               "فاتك", "فشلت", "كسلان", "محتاجين نتكلم", "زوغت")


def all_copy() -> list[str]:
    """Every push string, for the no-blame test."""
    texts: list[str] = []
    for language in ("en", "ar"):
        for voice in VOICES:
            for streak in (0, 5):
                texts += workout_reminder(language, voice, day=date(2026, 12, 8),
                                          session_name="Push", streak=streak)
            sample_pr = {"lift": "Bench Press", "kg": 80, "reps": 5}
            texts += pr_reminder(language, voice, session_name="Push", pr=sample_pr)
            for message in (workout_nudge(language, voice, "Push"), food_nudge(language, voice),
                            pr_nudge(language, voice, sample_pr, "Push", in_session=True),
                            pr_nudge(language, voice, sample_pr, "Upper", in_session=False)):
                texts += [message["title"], message["body"], *(a["title"] for a in message["actions"])]
        trial = strict_trial_question(language)
        texts += [trial["title"], trial["body"], *(a["title"] for a in trial["actions"])]
        texts += shield_used(language, 6)
    for pair in EVENT_TITLES.values():
        for title, body in pair:
            texts += [title, body]
    # The female Arabic wording (#1059) is checked too.
    from service.push_gender import feminine
    return texts + [feminine(text) for text in texts if feminine(text) != text]
