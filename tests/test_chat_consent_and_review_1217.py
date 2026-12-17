"""Staging review 2026-12-17: one-time chat consent, hidden offer ids, button language,
chat-started injury wording."""

from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage

from agent.player_prompt import _history_tail
from service import injury_followup


def test_chat_consent_is_kept_once_and_never_reset(fresh_store):
    ledger = fresh_store.ledger
    assert ledger.chat_consent_at() is None
    first = ledger.record_chat_consent()
    assert ledger.record_chat_consent() == first == ledger.chat_consent_at()


def test_the_model_never_sees_a_tapped_offer_id():
    state = {"messages": [
        AIMessage(content="Is this the Pec Deck?"),
        HumanMessage(content="no eac8846369dd4bf083f676ddb92c9754"),
        HumanMessage(content="yes 46e874ac-588d-488b-a354-c0886d684d7b"),
    ]}
    texts = [message.content for message in _history_tail(state)]
    assert "No (tapped)" in texts and "Yes (tapped)" in texts
    assert not any("eac88" in text or "46e874ac" in text for text in texts)


class _Ledger:
    def __init__(self, source):
        self.source = source

    def get_injury_record(self, injury_id):
        return {"id": injury_id, "source_event_key": self.source}


def test_a_chat_started_follow_up_does_not_say_sign_up():
    record = {"injury_id": "inj1"}
    assert injury_followup._from_chat(_Ledger("chat-condition:disc"), record)
    assert not injury_followup._from_chat(_Ledger("intake-area:back"), record)
    assert "التسجيل" not in injury_followup._diagnosed_question("back", "ar", from_chat=True)
    assert "sign-up" in injury_followup._diagnosed_question("back", "en")


from tests.test_1038_injury_followup import api  # noqa: E402,F401  (fixture)


def test_consent_api_and_the_after_sign_up_step(api):  # noqa: F811
    client, db, _generated = api
    registered = client.post("/auth/register", json={
        "accept_privacy_policy": True, "trainee_id": "consentplayer", "password": "correct-horse-1"})
    assert registered.status_code == 201, registered.text
    headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
    assert client.get("/chat/consent", headers=headers).json()["acknowledged"] is False
    # Agreeing on the "before we begin" step after sign-up covers chat, for good.
    assert client.post("/onboarding/intake/disclosure", headers=headers).status_code == 200
    first = client.get("/chat/consent", headers=headers).json()
    assert first["acknowledged"] is True
    again = client.post("/chat/consent", headers=headers).json()
    assert again["acknowledged_at"] == first["acknowledged_at"]
