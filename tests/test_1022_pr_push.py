"""#1022: pushes challenge the lifter to beat their own PR, never blame."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from service import kind_push, nudges
from service.push_gender import feminine

PR = {"exercise_id": "bench", "lift": "Bench Press", "kg": 80.0, "reps": 5}
SQUAT = {"exercise_id": "squat", "lift": "Squat", "kg": 100.0, "reps": 3}


@pytest.fixture
def planned(monkeypatch):
    """Planned days as a set; ``is_expected_day`` reads it (pauses ignored here)."""
    days: set[date] = set()
    monkeypatch.setattr(nudges, "is_expected_day", lambda _v, _p, day: day in days)
    return days


def test_off_lately_is_two_planned_days_in_a_row_without_a_workout(planned):
    today = date(2026, 12, 16)  # Wednesday
    planned.update({today, today - timedelta(days=2)})  # Monday and Wednesday
    assert nudges.off_lately(None, None, set(), today)
    assert not nudges.off_lately(None, None, {(today - timedelta(days=2)).isoformat()}, today)
    assert not nudges.off_lately(None, None, {today.isoformat()}, today)


def test_a_moved_or_paused_day_is_not_a_planned_day(planned):
    today = date(2026, 12, 16)
    planned.add(today)  # the earlier day was paused or moved: not planned
    assert not nudges.off_lately(None, None, set(), today)


def test_pr_choice_prefers_a_lift_in_the_next_session():
    assert nudges.choose_pr([SQUAT, PR], {"bench", "row"}) == (PR, True)
    assert nudges.choose_pr([SQUAT, PR], {"row"}) == (SQUAT, False)
    assert nudges.choose_pr([], {"bench"}) is None


def test_reminder_pr_only_when_the_session_has_a_pr_lift():
    assert nudges.reminder_pr([SQUAT, PR], {"exercises": [{"exercise_id": "bench"}]}) == PR
    assert nudges.reminder_pr([SQUAT], {"exercises": [{"exercise_id": "bench"}]}) is None


def test_the_pr_reminder_is_at_most_once_a_week(planned):
    monday, wednesday = date(2026, 12, 14), date(2026, 12, 16)
    planned.update({monday, wednesday})
    assert nudges.first_planned_day_of_week(None, None, monday)
    assert not nudges.first_planned_day_of_week(None, None, wednesday)
    planned.discard(monday)  # paused Monday: Wednesday leads the week
    assert nudges.first_planned_day_of_week(None, None, wednesday)


@pytest.mark.parametrize("language", ["en", "ar"])
@pytest.mark.parametrize("voice", kind_push.VOICES)
def test_pr_nudge_names_the_lift_and_numbers_and_keeps_the_buttons(language, voice):
    message = kind_push.pr_nudge(language, voice, PR, "Push", in_session=True)
    text = message["title"] + " " + message["body"]
    assert "Bench Press" in text
    assert ("80 kg × 5" if language == "en" else "80 كيلو × 5") in text
    assert [action["action"] for action in message["actions"]] == ["short", "tomorrow"]
    fallback = kind_push.pr_nudge(language, voice, SQUAT, "Upper", in_session=False)
    assert "Squat" in fallback["title"] + fallback["body"]


def test_gentle_says_waiting_never_still_standing():
    en = kind_push.pr_nudge("en", kind_push.GENTLE, PR, "Push", in_session=True)
    ar = kind_push.pr_nudge("ar", kind_push.GENTLE, PR, "Push", in_session=True)
    assert "waiting for you" in en["title"]
    assert "مستنيك" in ar["title"]
    for text in kind_push.all_copy():
        assert "still standing" not in text and "واقف" not in text


def test_no_blame_and_no_body_numbers_in_any_push():
    for text in kind_push.all_copy():
        lowered = text.lower()
        assert not any(word in lowered for word in kind_push.BLAME_WORDS), text
        assert "body fat" not in lowered and "دهون" not in text
        assert "weigh" not in lowered and "وزنك" not in text


def test_female_arabic_wording_for_the_pr_copy():
    ar = kind_push.pr_nudge("ar", kind_push.STRICT, PR, "Push", in_session=True)
    assert "روحي خديه." in feminine(ar["body"])
    gentle = kind_push.pr_nudge("ar", kind_push.GENTLE, PR, "Push", in_session=True)
    assert "مستنياكي" in feminine(gentle["title"])
    title, body = kind_push.pr_reminder("ar", kind_push.STRICT, session_name="Push", pr=PR)
    assert feminine(body).endswith("اكسريه.")


def test_whole_kilos_have_no_decimal_and_halves_keep_theirs():
    assert kind_push.pr_text({"kg": 80.0, "reps": 5}, "en") == "80 kg × 5"
    assert kind_push.pr_text({"kg": 82.5, "reps": 3}, "ar") == "82.5 كيلو × 3"
