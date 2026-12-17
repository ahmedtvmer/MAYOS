"""#1025: physique photo ratings keep a short text note; the photo never does."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from agent import physique_notes
from agent.player_prompt import build_player_chat_prompt
from tests.test_1038_injury_followup import api  # noqa: F401  (fixture)


def _note(i: int) -> dict:
    return {"body_parts": "arms", "good": f"fuller biceps {i}", "next_focus": "side delts",
            "rating": "7/10", "body_fat_range": None}


def test_notes_keep_the_newest_five_newest_first(fresh_store):
    ledger = fresh_store.ledger
    start = datetime(2026, 12, 1, tzinfo=UTC)
    for i in range(7):
        assert ledger.add_physique_note(_note(i), now=start + timedelta(days=i))
    notes = ledger.list_physique_notes()
    assert [note["good"] for note in notes] == [f"fuller biceps {i}" for i in (6, 5, 4, 3, 2)]
    assert ledger.delete_physique_note(notes[0]["id"])
    assert len(ledger.list_physique_notes()) == 4
    assert not ledger.delete_physique_note("missing")


def test_an_empty_note_is_not_saved(fresh_store):
    assert fresh_store.ledger.add_physique_note({"body_parts": "arms"}) is None
    assert fresh_store.ledger.list_physique_notes() == []


def test_the_tool_saves_one_text_note_per_turn(fresh_store):
    saved: list[str] = []
    tools, definitions = physique_notes.build_physique_note_tool(fresh_store.ledger, saved)
    assert "save_physique_note" in definitions
    first = json.loads(tools[0].invoke({"body_parts": "shoulders", "good": "rounder side delts",
                                        "next_focus": "rear delts"}))
    second = json.loads(tools[0].invoke({"body_parts": "shoulders", "good": "again"}))
    assert (first["status"], second["status"]) == ("saved", "already_saved")
    [note] = fresh_store.ledger.list_physique_notes()
    assert note["good"] == "rounder side delts" and note["body_fat_range"] is None


def test_earlier_notes_join_only_a_photo_turns_prompt():
    notes = [{"created_at": "2026-12-01T10:00:00+00:00", "body_parts": "arms", "good": "fuller",
              "next_focus": "side delts", "rating": "7/10", "body_fat_range": "15-18%"}]
    section = physique_notes.notes_section(notes)
    assert "2026-12-01: arms" in section and "body fat (asked): 15-18%" in section
    assert physique_notes.notes_section([]) is None

    base = {"messages": [], "physique_notes_section": section}
    text = build_player_chat_prompt({**base, "turn_images": {"images": ["x"]}})[0].content
    assert "Earlier physique check-ins" in text
    no_photo = build_player_chat_prompt(base)[0].content
    assert "Earlier physique check-ins" not in no_photo


def test_notes_api_lists_and_deletes(api):
    client, db, _generated = api
    registered = client.post("/auth/register", json={
        "accept_privacy_policy": True, "trainee_id": "physiquenotes", "password": "correct-horse-1"})
    assert registered.status_code == 201, registered.text
    headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
    with db.open_ledger("physiquenotes") as ledger:
        note_id = ledger.add_physique_note(_note(1))
    listed = client.get("/chat/physique-notes", headers=headers)
    assert listed.status_code == 200 and [note["id"] for note in listed.json()] == [note_id]
    assert client.delete(f"/chat/physique-notes/{note_id}", headers=headers).status_code == 204
    assert client.get("/chat/physique-notes", headers=headers).json() == []
    assert client.delete(f"/chat/physique-notes/{note_id}", headers=headers).status_code == 404
