"""Body composition tests the Player confirmed (#901).

A test reaches the ledger only through the Player's own confirm: from a chat
photo proposal they saw and could edit, or typed in. The chat model never
writes one.
"""

from datetime import date, timedelta
from typing import Any

#: The oldest test date accepted: older sheets add little to a trend.
MAX_BODY_COMPOSITION_AGE_DAYS = 3 * 365


class BodyCompositionDateError(ValueError):
    pass


def add_test(
    ledger: Any,
    body: dict[str, Any],
    today: date,
    *,
    card_tap: bool = False,
    return_chat_message: bool = False,
) -> dict[str, Any] | tuple[dict[str, Any], str | None]:
    from agent.photo_proposals import (
        chat_card_reply_language,
        format_saved_body_composition_reply,
    )

    test_date = body["test_date"]
    if test_date > today:
        raise BodyCompositionDateError("A test date can't be in the future.")
    if test_date < today - timedelta(days=MAX_BODY_COMPOSITION_AGE_DAYS):
        raise BodyCompositionDateError("A test date can be at most 3 years ago.")
    record_chat = bool(card_tap or body.get("card_tap", False))
    payload = {key: value for key, value in body.items() if key != "card_tap"}
    payload["test_date"] = test_date.isoformat()
    chat_message = None
    with ledger.ledger_transaction():
        saved = ledger.add_body_composition_test(payload)
        if record_chat:
            language = chat_card_reply_language(ledger)
            chat_message = format_saved_body_composition_reply(language)
            ledger.add_chat_message(
                "assistant",
                chat_message,
                feedback_metadata={"language": language, "route": "body_composition_card"},
                actions=[],
            )
    if return_chat_message:
        return saved, chat_message
    return saved


def list_tests(ledger: Any) -> list[dict[str, Any]]:
    return ledger.list_body_composition_tests()


def delete_test(ledger: Any, test_id: str) -> bool:
    return ledger.delete_body_composition_test(test_id)
