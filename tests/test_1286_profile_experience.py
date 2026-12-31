"""A Player can correct their training experience in Profile (#1286)."""

import pytest

from agent.program_generator import PROGRAM_DESIGN_VERSION
from tests.test_program_authority import _assigned_player, _authed, _program, _register, api  # noqa: F401


@pytest.fixture
def player(api):  # noqa: F811
    client, db, _ = api
    headers = _authed(_register(client, "experience")["access_token"])
    db.switch_user("experience")
    return client, db, headers


def _save_program(db, **kwargs):
    db.ledger.save_training_program(
        {**_program("Current design").model_dump(), "design_version": PROGRAM_DESIGN_VERSION}, **kwargs
    )


def _set_years(db, years, choice=None):
    db.ledger.upsert_player_profile(
        {**(db.ledger.get_player_profile() or {}), "training_age_years": years, "training_experience": choice}
    )


def _change(client, headers, choice):
    response = client.put("/profile", headers=headers, json={"training_experience": choice})
    assert response.status_code == 200, response.text
    return response.json()


def _offer(client, headers):
    active = client.get("/programs/active", headers=headers).json()
    return active["offer_design_regeneration"], active["regeneration_offer_reason"]


def test_change_saves_the_choice_and_its_years_together(player):
    client, db, headers = player
    _set_years(db, 1)

    _change(client, headers, "5_plus")

    profile = db.ledger.get_player_profile()
    assert profile["training_experience"] == "5_plus"
    assert profile["training_age_years"] >= 5


@pytest.mark.parametrize("years, choice", [(1, "under_2"), (3, "2_to_5"), (8, "5_plus")])
def test_older_account_shows_the_choice_its_years_match(player, years, choice):
    client, db, headers = player
    _set_years(db, years)

    assert client.get("/profile", headers=headers).json()["training_experience"] == choice


def test_new_level_offers_one_rebuild_and_keeps_the_program(player):
    client, db, headers = player
    _save_program(db)
    _set_years(db, 1, "under_2")
    version = db.ledger.get_active_program().version

    body = _change(client, headers, "2_to_5")

    assert body["program_rebuilt"] is False
    assert body["regeneration_offer_created"] is True
    assert _offer(client, headers) == (True, "training_experience_changed")
    assert db.ledger.get_active_program().version == version


def test_same_level_offers_nothing(player):
    client, db, headers = player
    _save_program(db)
    _set_years(db, 4)

    assert _change(client, headers, "2_to_5")["regeneration_offer_created"] is False
    assert _offer(client, headers)[0] is False


def test_new_level_is_offered_again_after_an_earlier_offer_was_dismissed(player):
    client, db, headers = player
    _save_program(db)
    _set_years(db, 1, "under_2")
    _change(client, headers, "2_to_5")
    assert client.post("/programs/design-offer/dismiss", headers=headers).status_code < 300
    assert _offer(client, headers)[0] is False

    _change(client, headers, "5_plus")

    assert _offer(client, headers) == (True, "training_experience_changed")


def test_template_program_gets_no_offer(player):
    client, db, headers = player
    _save_program(db, source_template_id="template-1")
    _set_years(db, 1, "under_2")

    assert _change(client, headers, "5_plus")["regeneration_offer_created"] is False
    assert _offer(client, headers)[0] is False


def test_coach_controlled_program_gets_no_offer(api):  # noqa: F811
    client, db, _ = api
    _, headers, _, coach_id, _ = _assigned_player(api, "experience_coach")
    db.switch_user("experience_coach")
    _save_program(db, published_by_coach_account_id=coach_id)
    _set_years(db, 1, "under_2")

    assert _change(client, headers, "5_plus")["regeneration_offer_created"] is False
    assert _offer(client, headers)[0] is False
