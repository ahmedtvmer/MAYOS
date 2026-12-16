"""#1059: Arabic pushes use the female wording Thomas approved for women."""
from datetime import timedelta

import pytest

from database import push as storage
from service import daily_reminders, kind_push, local_reminders, push_gender, web_push
from tests.test_web_push import NOW, _queue, push_store  # noqa: F401


def _every_arabic_push() -> str:
    texts = list(kind_push.all_copy())
    texts += [titles[1] for titles in web_push.EVENT_TITLE.values()]
    texts += [copy[1] for copy in web_push.EVENT_COPY.values()]
    texts += list(daily_reminders.ACTIONS["ar"].values())
    return "\n".join(texts)


def test_every_male_phrase_is_in_a_push_today():
    corpus = _every_arabic_push()
    for male, female in push_gender.FEMALE_ARABIC:
        assert male in corpus, male
        assert male != female


@pytest.mark.parametrize(("voice", "body"), [
    (kind_push.GENTLE, "الخطة جاهزة، انزلي بس."),
    (kind_push.BUDDY, "هاتي انتي الطاقة وأنا أعدّلك الستات 😎"),
    (kind_push.STRICT, "الخطة جاهزة. انزلي وخلّصيها."),
])
def test_workout_reminder_in_female_wording(voice, body):
    from datetime import date
    _, male_body = kind_push.workout_reminder("ar", voice, day=date(2026, 12, 15), session_name="Push")
    assert push_gender.feminine(male_body) == body


def test_food_nudge_and_its_button_in_female_wording():
    message = push_gender.for_player(kind_push.food_nudge("ar", kind_push.GENTLE), True)
    assert message["title"] == "كلتي إيه النهارده؟"
    assert message["body"] == "سجّليه في ضغطتين قبل ما تنامي."
    assert message["actions"][0]["title"] == "سجّلي الأكل"


def test_men_and_english_are_unchanged():
    arabic = kind_push.food_nudge("ar", kind_push.BUDDY)
    english = kind_push.food_nudge("en", kind_push.BUDDY)
    assert push_gender.for_player(arabic, False) == arabic
    assert push_gender.for_player(english, True) == english


def test_female_wording_keeps_no_blame_words():
    for text in kind_push.all_copy():
        assert not any(word in text.casefold() for word in kind_push.BLAME_WORDS), text


def _set_gender(db, account, gender):
    with db.open_ledger(account["ledger_id"]) as ledger:
        ledger.upsert_player_profile({"gender": gender})


@pytest.mark.parametrize(("gender", "title"), [("female", "وصلتي لرانك جديد"), ("male", "وصلت لرانك جديد")])
def test_web_push_delivery_uses_the_players_gender(push_store, gender, title):  # noqa: F811
    db, account = push_store
    _set_gender(db, account, gender)
    assert _queue(db, account, "rank_reached", "rank:1")
    sent = []
    assert web_push.deliver_pending(db, NOW, lambda sub, payload: sent.append(payload)) == 1
    assert sent[0]["title"] == title


def test_english_delivery_never_opens_the_ledger(push_store, monkeypatch):  # noqa: F811
    db, account = push_store
    storage.save_preferences(db, account["account_id"], {
        **storage.DEFAULTS, "quiet_start": "00:00", "quiet_end": "00:00", "notification_language": "en"})
    assert _queue(db, account, "rank_reached", "rank:2")
    monkeypatch.setattr(push_gender, "is_female", lambda ledger: pytest.fail("ledger read for English"))
    sent = []
    assert web_push.deliver_pending(db, NOW, lambda sub, payload: sent.append(payload)) == 1
    assert sent[0]["title"] == "You reached a new rank"


def test_android_plan_uses_female_wording(push_store):  # noqa: F811
    db, account = push_store
    _set_gender(db, account, "female")
    storage.save_preferences(db, account["account_id"], {
        **storage.DEFAULTS, "quiet_start": "22:00", "quiet_end": "08:00",
        "workout_reminders": True, "reminder_time": "18:00"})
    with db.open_ledger(account["ledger_id"]) as ledger:
        ledger.append_training_schedule(account["ledger_id"], [1, 2, 3, 4, 5, 6, 7], "Africa/Cairo",
                                        "2026-11-01", "2026-11-01T00:00:00+00:00")
    plan = local_reminders.reminder_plan(db, account, NOW - timedelta(hours=6))
    assert plan["reminders"]
    for reminder in plan["reminders"]:
        assert "انزل بس" not in reminder["body"] and "انزل وخلّصها" not in reminder["body"]
