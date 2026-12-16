"""Arabic push wording for women (#1059).

Every Player-facing Arabic push is written to a man. For a Player whose
sign-up gender is female, the phrases below are swapped for the female forms
Thomas approved on 2026-12-15. English has no gendered wording and is left as
is. A Player with no gender, or a male one, gets today's wording, which is
also the revert path: empty this table and every push is unchanged.

The swap runs on the finished push (title, body and button titles), so it
covers web push, FCM and Android's local reminders from one table.
"""
from __future__ import annotations

from typing import Any

#: (male phrase, female phrase); each male phrase appears in a push today,
#: which tests/test_1059_push_gender.py checks so the table cannot go stale.
FEMALE_ARABIC = (
    # Workout reminder
    ("انزل وخلّصها", "انزلي وخلّصيها"),
    ("انزل بس", "انزلي بس"),
    ("تمرينة كمان وتكمّل.", "تمرينة كمان وتكمّلي."),
    ("هات انت الطاقة", "هاتي انتي الطاقة"),
    # Workout nudge
    ("أول حاجة. اختار.", "أول حاجة. اختاري."),
    # PR challenge (#1022)
    ("مستنيك", "مستنياكي"),
    ("ممكن تكسره", "ممكن تكسريه"),
    ("روح خده.", "روحي خديه."),
    ("اكسره.", "اكسريه."),
    ("عملت ", "عملتي "),
    ("اللي عمل كده لسه موجود.", "اللي عملت كده لسه موجودة."),
    ("كمّل. ", "كمّلي. "),
    # Food nudge
    ("كلت إيه النهارده؟", "كلتي إيه النهارده؟"),
    ("سجّله في ضغطتين قبل ما تنام.", "سجّليه في ضغطتين قبل ما تنامي."),
    ("اتعشيت؟", "اتعشيتي؟"),
    ("سجّل أكل النهارده", "سجّلي أكل النهارده"),
    ("سجّل الأكل", "سجّلي الأكل"),
    # Strict voice trial
    ("تكمّل بيه ولا ترجع للهادي؟", "تكمّلي بيه ولا ترجعي للهادي؟"),
    ("كمّل حازم", "كمّلي حازم"),
    # Good news and the streak shield
    ("ادخل شوفه", "ادخلي شوفيه"),
    ("ادخل شوفها", "ادخلي شوفيها"),
    ("وصلت لرانك جديد", "وصلتي لرانك جديد"),
    ("شوف اللي جاي", "شوفي اللي جاي"),
    ("نورت تاني", "نورتي تاني"),
    ("رجعت على السكة", "رجعتي على السكة"),
    ("كمّل كده.", "كمّلي كده."),
    ("كسبت درع للستريك", "كسبتي درع للستريك"),
    ("هتكسب درع جديد", "هتكسبي درع جديد"),
    # Coach and plan events
    ("الكوتش رد عليك", "الكوتش رد عليكي"),
    ("دخلت آخر أسبوع", "دخلتي آخر أسبوع"),
    ("مستنياك تراجعها", "مستنياكي تراجعيها"),
    # Supplement reminder button
    ("خدتهم كلهم", "خدتيهم كلهم"),
)


def feminine(text: str) -> str:
    """The female Arabic form of one push string; other text is unchanged."""
    for male, female in FEMALE_ARABIC:
        if male in text:
            text = text.replace(male, female)
    return text


def for_player(message: dict[str, Any], female: bool) -> dict[str, Any]:
    """A push payload or reminder with female wording when ``female``."""
    if not female:
        return message
    out = dict(message)
    for key in ("title", "body", "action_label", "later_label"):
        if isinstance(out.get(key), str):
            out[key] = feminine(out[key])
    if isinstance(out.get("actions"), list):
        out["actions"] = [
            {**action, "title": feminine(action["title"])}
            if isinstance(action, dict) and isinstance(action.get("title"), str) else action
            for action in out["actions"]
        ]
    return out


def is_female(ledger: Any) -> bool:
    """True when the Player's sign-up gender is female."""
    profile = ledger.get_player_profile() or {}
    return profile.get("gender") == "female"
