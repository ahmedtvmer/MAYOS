"""Notifications speak Egyptian Arabic by default, with an English choice (#1052)."""

import json
import re

import pytest

from database import push as storage
from service import kind_push, push_messages, web_push
from tests.test_983_kind_push import api  # noqa: F401
from tests.test_web_push import NOW, push_store  # noqa: F401

# Formal (فصحى) words that read stiff in a push. Egyptian copy uses
# الكوتش / عايز / النهارده / دلوقتي instead.
FORMAL = ("مدربك", "لديك", "لدى", "حان وقت", "رتبة", "رقم شخصي", "عندما", "الخاصة", "يرجى", "قم ب",
          "التالية", "استمتع بالتدريب", "مية")


def _payloads(db, account_id):
    with db.catalog_locked() as conn:
        return [json.loads(row[0]) for row in conn.execute(
            "SELECT payload_json FROM push_events WHERE account_id=? ORDER BY rowid", (account_id,))]


def _queue(db, account_id, event, key):
    with db.catalog_transaction(immediate=True):
        return web_push.queue_event(db.catalog_conn, account_id, event, key, NOW.isoformat())


def _arabic(text):
    return bool(re.search("[؀-ۿ]", text))


def test_a_new_account_defaults_to_arabic_notifications(fresh_store):
    account_id = fresh_store.create_account("lang-default")
    assert storage.preferences(fresh_store, account_id)["notification_language"] == "ar"


def test_an_english_app_still_gets_arabic_pushes_by_default(push_store):  # noqa: F811
    db, account = push_store
    db.set_account_display_language(account["account_id"], "en")
    assert _queue(db, account["account_id"], "program_published", "program:1")
    payload = _payloads(db, account["account_id"])[-1]
    assert (payload["title"], payload["body"]) == (
        push_messages.EVENT_TITLE["program_published"][1], push_messages.EVENT_COPY["program_published"][1])
    assert payload["title"] != "MAYOS"


def test_switching_to_english_changes_the_next_push(push_store):  # noqa: F811
    db, account = push_store
    db.set_account_display_language(account["account_id"], "ar")
    storage.update_preferences(db, account["account_id"], notification_language="en")
    assert _queue(db, account["account_id"], "coach_alert", "alert:1")
    payload = _payloads(db, account["account_id"])[-1]
    assert (payload["title"], payload["body"]) == ("New Player alert", push_messages.EVENT_COPY["coach_alert"][0])


@pytest.mark.parametrize("language", ["ar", "en"])
def test_every_event_has_a_real_title_and_body_in_both_languages(language):
    index = 1 if language == "ar" else 0
    for event in push_messages.EVENT_COPY:
        title, body = push_messages.EVENT_TITLE[event][index], push_messages.EVENT_COPY[event][index]
        assert title and body and title != "MAYOS", event
        if language == "ar":
            assert _arabic(title) or "PR" in title, event
            assert _arabic(body), event


def test_no_formal_arabic_is_left_in_any_notification_copy():
    arabic = [text for text in kind_push.all_copy() if _arabic(text)]
    arabic += [pair[1] for pair in push_messages.EVENT_TITLE.values()]
    arabic += [pair[1] for pair in push_messages.EVENT_COPY.values()]
    arabic += [pair[1] for pair in push_messages.MESSAGES.values()]
    assert arabic
    for text in arabic:
        for word in FORMAL:
            assert word not in text, (word, text)
        for word in kind_push.BLAME_WORDS:
            assert word not in text, (word, text)


def test_the_setting_saves_and_older_apps_keep_it(api):  # noqa: F811
    client, _db, _account, headers = api
    prefs = client.get("/push", headers=headers).json()["preferences"]
    assert prefs["notification_language"] == "ar"

    saved = client.put("/push/preferences", headers=headers, json={**prefs, "notification_language": "en"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["notification_language"] == "en"

    older = {key: value for key, value in prefs.items() if key != "notification_language"}
    kept = client.put("/push/preferences", headers=headers, json=older)
    assert kept.status_code == 200, kept.text
    assert kept.json()["notification_language"] == "en"

    bad = client.put("/push/preferences", headers=headers, json={**prefs, "notification_language": "fr"})
    assert bad.status_code == 422
