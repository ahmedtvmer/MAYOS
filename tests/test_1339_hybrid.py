"""Hybrid Training style: cardio days, finishing stretches and the switch offer (#1339)."""

from types import SimpleNamespace

import pytest

from agent import program_rules
from agent.ProgramState import ProgramDaySchema, ProgramExerciseSchema
from agent.program_cardio import CoachCardioOptions, apply_program_cardio, is_leg_day
from agent.program_generator import PROGRAM_DESIGN_VERSION
from agent.program_rationale import build_program_rationale
from core.movement_restrictions import MOVEMENT_RESTRICTIONS
from core.stretches import STRETCHES, stretches_for_day
from tests.test_program_authority import _authed, _program, _register, api  # noqa: F401

HYBRID = {"current_goal": "build_muscle", "training_style": "hybrid", "hybrid_cardio_days": 2}


@pytest.fixture(autouse=True)
def hybrid_on(monkeypatch):
    monkeypatch.setenv("HYBRID_STYLE_ENABLED", "1")


def _days(split, note=None):
    exercises = [
        ProgramExerciseSchema(exercise_id=f"x{i}", exercise_name="Row", target_reps_min=6, target_reps_max=8)
        for i in range(3)
    ]
    return [
        ProgramDaySchema(day_name=day.day_name, day_order=day.day_order, exercises=exercises, cardio=note)
        for day in split.days
    ]


def _with_cardio(split, profile, options=None, step=1, note=None):
    days = _days(split, note)
    apply_program_cardio(days, split.days, profile, options, step)
    return days, [index for index, day in enumerate(days) if day.cardio is not None]


@pytest.mark.parametrize("frequency", [2, 3, 4, 5])
@pytest.mark.parametrize("wanted", [2, 3])
def test_hybrid_days_stay_off_leg_days_when_they_can(frequency, wanted):
    for split_id, _ in program_rules.valid_splits_for(frequency):
        split = program_rules.resolve_split(frequency, split_id)
        days, chosen = _with_cardio(split, {**HYBRID, "hybrid_cardio_days": wanted})
        other = {index for index, day in enumerate(split.days) if not is_leg_day(day)}
        assert len(chosen) == min(wanted, frequency)
        assert len(other.intersection(chosen)) == min(len(chosen), len(other))
        assert {days[index].cardio.speed_kmh for index in chosen} == {3.0}


def test_hybrid_replaces_the_light_cardio_notes_of_a_split():
    split = program_rules.resolve_split(4, program_rules.valid_splits_for(4)[0][0])
    _, chosen = _with_cardio(split, HYBRID, note="Light cardio: 10 min cycling after the session")
    assert len(chosen) == 2


@pytest.mark.parametrize("profile", [
    {"current_goal": "build_muscle"},
    {"current_goal": "build_muscle", "training_style": "gym", "hybrid_cardio_days": 3},
])
def test_gym_programs_do_not_change(profile):
    split = program_rules.resolve_split(3, program_rules.valid_splits_for(3)[0][0])
    note = "Light cardio: 10 min cycling after the session"
    days, _ = _with_cardio(split, profile, note=note)
    assert {day.cardio for day in days} == {note}


def test_fat_loss_keeps_cardio_on_every_day():
    split = program_rules.resolve_split(4, program_rules.valid_splits_for(4)[0][0])
    gym, _ = _with_cardio(split, {"current_goal": "fat loss"})
    hybrid, chosen = _with_cardio(split, {**HYBRID, "current_goal": "fat loss"})
    assert len(chosen) == 4
    assert [day.cardio for day in hybrid] == [day.cardio for day in gym]


def test_a_coach_cardio_choice_replaces_the_players_style():
    split = program_rules.resolve_split(3, program_rules.valid_splits_for(3)[0][0])
    _, chosen = _with_cardio(split, HYBRID, CoachCardioOptions(0, 20, "none"))
    assert chosen == []


def test_the_switch_off_gives_a_gym_program(monkeypatch):
    monkeypatch.setenv("HYBRID_STYLE_ENABLED", "0")
    split = program_rules.resolve_split(3, program_rules.valid_splits_for(3)[0][0])
    assert _with_cardio(split, HYBRID)[1] == []


def test_the_reason_names_hybrid_and_not_fat_loss():
    split = program_rules.resolve_split(3, program_rules.valid_splits_for(3)[0][0])
    days, chosen = _with_cardio(split, HYBRID)
    program = SimpleNamespace(split_type="x", weekly_frequency=3, days=days)

    rationale = build_program_rationale(program, split, hybrid_days=2)
    assert rationale["training_style"] == {"style": "hybrid", "cardio_days": 2}
    assert {rationale["days"][index]["cardio"]["code"] for index in chosen} == {"cardio.hybrid_day"}

    fat_loss = build_program_rationale(program, split, hybrid_days=2, fat_loss=True)
    assert fat_loss["training_style"]["cardio_days"] is None
    assert fat_loss["days"][chosen[0]]["cardio"]["code"] == "cardio.fat_loss_finisher"
    assert "training_style" not in build_program_rationale(program, split)


def test_stretch_rules_only_name_real_restrictions():
    for stretch in STRETCHES.values():
        assert stretch.restrictions <= set(MOVEMENT_RESTRICTIONS)


def _muscles(trained, restrictions=(), injuries=()):
    return [stretch.muscle for stretch in stretches_for_day(trained, set(restrictions), set(injuries))]


def test_the_most_trained_muscles_get_the_two_stretches():
    day = [("chest", 3), ("lats", 2), ("biceps", 9), ("traps", 2), ("triceps", 3), (None, 5)]
    assert _muscles(day) == ["back", "chest"]


def test_a_restriction_or_an_open_injury_hides_a_stretch():
    legs = [("quads", 6), ("hamstrings", 4), ("calves", 3)]
    assert _muscles(legs) == ["quads", "hamstrings"]
    assert _muscles(legs, ["Knee flexion"]) == ["hamstrings", "calves"]
    assert _muscles(legs, injuries=["knee"]) == []
    assert _muscles(legs, injuries=["ankle"]) == ["quads", "hamstrings"]
    assert _muscles(legs, injuries=[None]) == []


@pytest.fixture
def player(api):  # noqa: F811
    client, db, _ = api
    headers = _authed(_register(client, "hybridplayer")["access_token"])
    db.switch_user("hybridplayer")
    return client, db, headers


def _save_program(db, style=None):
    program = {**_program().model_dump(), "design_version": PROGRAM_DESIGN_VERSION}
    if style:
        program["program_rationale"] = {"days": [], "training_style": style}
    db.ledger.save_training_program(program)


def _choose(client, headers, **choice):
    response = client.put("/profile", headers=headers, json=choice)
    assert response.status_code == 200, response.text
    return response.json()


def _active(client, headers):
    return client.get("/programs/active", headers=headers).json()


def test_switching_offers_a_new_program_and_switching_back_ends_the_offer(player):
    client, db, headers = player
    _save_program(db)
    db.ledger.upsert_player_profile({"current_goal": "build_muscle", "weekly_frequency": 3})
    assert client.get("/profile", headers=headers).json()["training_style"] is None
    version = db.ledger.get_active_program().version

    body = _choose(client, headers, training_style="hybrid", hybrid_cardio_days=3)
    assert body["regeneration_offer_created"] is True
    assert body["program_rebuilt"] is False
    assert (body["profile"]["training_style"], body["profile"]["hybrid_cardio_days"]) == ("hybrid", 3)
    active = _active(client, headers)
    assert (active["offer_design_regeneration"], active["regeneration_offer_reason"]) == (
        True, "training_style_hybrid",
    )
    assert active["version"] == version

    assert _choose(client, headers, training_style="gym")["regeneration_offer_created"] is False
    active = _active(client, headers)
    assert (active["offer_design_regeneration"], active["regeneration_offer_reason"]) == (False, None)


def test_staying_with_gym_offers_nothing(player):
    client, db, headers = player
    _save_program(db)
    db.ledger.upsert_player_profile({"current_goal": "build_muscle", "weekly_frequency": 3})
    assert _choose(client, headers, training_style="gym")["regeneration_offer_created"] is False
    assert _active(client, headers)["offer_design_regeneration"] is False


def test_a_hybrid_program_offers_only_a_real_change(player):
    client, db, headers = player
    _save_program(db, {"style": "hybrid", "cardio_days": 2})
    db.ledger.upsert_player_profile({"weekly_frequency": 3, **HYBRID})
    assert _choose(client, headers, hybrid_cardio_days=2)["regeneration_offer_created"] is False
    assert _choose(client, headers, hybrid_cardio_days=3)["regeneration_offer_created"] is True
    assert _choose(client, headers, training_style="gym")["regeneration_offer_created"] is True
    assert _active(client, headers)["regeneration_offer_reason"] == "training_style_gym"


@pytest.mark.parametrize("choice", [{"training_style": "runner"}, {"hybrid_cardio_days": 5}])
def test_unknown_choices_are_refused(player, choice):
    client, _, headers = player
    assert client.put("/profile", headers=headers, json=choice).status_code == 422


def test_active_program_carries_the_stretches_and_drops_unsafe_ones(player):
    client, db, headers = player
    _save_program(db, {"style": "hybrid", "cardio_days": 2})
    db.ledger.upsert_player_profile({"weekly_frequency": 3, **HYBRID})
    db.catalog_conn.execute(
        "INSERT INTO exercises (id, name, image_path) VALUES ('1167', 'Chest stretch', 'images/chest.jpg')"
    )
    chest = {"muscle": "chest", "image_path": "images/chest.jpg", "seconds": 30, "per_side": False}
    quads = {"muscle": "quads", "image_path": None, "seconds": 30, "per_side": True}
    active = _active(client, headers)
    assert active["training_style"] == "hybrid"
    assert active["days"][0]["stretches"] == [quads, chest]

    db.ledger.upsert_player_profile(
        {**db.ledger.get_player_profile(), "movement_restrictions": ["Knee flexion"]}
    )
    assert _active(client, headers)["days"][0]["stretches"] == [chest]


def test_a_gym_program_has_no_stretches(player):
    client, db, headers = player
    _save_program(db)
    db.ledger.upsert_player_profile({"weekly_frequency": 3, **HYBRID})
    active = _active(client, headers)
    assert "stretches" not in active["days"][0]
    assert "training_style" not in active


def test_the_switch_off_hides_everything(player, monkeypatch):
    client, db, headers = player
    _save_program(db, {"style": "hybrid", "cardio_days": 2})
    db.ledger.upsert_player_profile({"weekly_frequency": 3, **HYBRID})
    monkeypatch.setenv("HYBRID_STYLE_ENABLED", "0")
    assert "training_style" not in client.get("/profile", headers=headers).json()
    active = _active(client, headers)
    assert "stretches" not in active["days"][0]
    assert "training_style" not in active
    assert active["offer_design_regeneration"] is False
