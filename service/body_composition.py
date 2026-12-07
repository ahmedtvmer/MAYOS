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


def add_test(ledger: Any, body: dict[str, Any], today: date) -> dict[str, Any]:
    test_date = body["test_date"]
    if test_date > today:
        raise BodyCompositionDateError("A test date can't be in the future.")
    if test_date < today - timedelta(days=MAX_BODY_COMPOSITION_AGE_DAYS):
        raise BodyCompositionDateError("A test date can be at most 3 years ago.")
    return ledger.add_body_composition_test({**body, "test_date": test_date.isoformat()})


def list_tests(ledger: Any) -> list[dict[str, Any]]:
    return ledger.list_body_composition_tests()


def delete_test(ledger: Any, test_id: str) -> bool:
    return ledger.delete_body_composition_test(test_id)
