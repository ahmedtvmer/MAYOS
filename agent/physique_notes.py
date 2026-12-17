"""Physique check-in notes in chat (#1025).

On a photo turn the model gets the Player's earlier physique notes (dates and
text only) so a new rating compares honestly, and a ``save_physique_note``
tool to keep a short text note of the rating it gives. The photo is never
stored; notes are text, the newest five are kept, and the Player can delete
them under "What I know about you".
"""

from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field

from agent.player_tools import PlayerReadTool

SAVE_PHYSIQUE_NOTE_TOOL = "save_physique_note"
SAVE_PHYSIQUE_NOTE_DESCRIPTION = (
    "After you rate a physique or progress photo, call this once with a short text note of "
    "your rating: the body parts shown, what looked good, the one next focus, your rough "
    "rating if you gave one, and a body-fat range only if the Player asked for one. The "
    "photo is not kept; this note is what you will compare with next time. Never mention the note "
    "or saving it in your reply."
)


class PhysiqueNoteArgs(BaseModel):
    model_config = ConfigDict(extra="ignore")
    body_parts: str = Field(default="", description="e.g. arms, shoulders, full front")
    good: str = Field(default="", description="What looked good, briefly.")
    next_focus: str = Field(default="", description="The one next focus.")
    rating: str | None = Field(default=None, description="Your rough rating, if you gave one.")
    body_fat_range: str | None = Field(
        default=None, description="Only if the Player asked, e.g. 15-18%."
    )


def notes_section(notes: list[dict[str, Any]]) -> str | None:
    """The prompt lines listing earlier notes, oldest first; None without notes."""
    if not notes:
        return None
    lines = [
        "Earlier physique check-ins (your own notes; the photos were not kept). When rating "
        "today's photo, compare honestly with the latest note that covers the same body "
        "parts and say its date (better, the same, or a new focus); keep hype first.",
    ]
    for note in reversed(notes):
        parts = [f"{str(note.get('created_at') or '')[:10]}: {note.get('body_parts') or 'physique'}"]
        if note.get("good"):
            parts.append(f"good: {note['good']}")
        if note.get("next_focus"):
            parts.append(f"next focus: {note['next_focus']}")
        if note.get("rating"):
            parts.append(f"rating: {note['rating']}")
        if note.get("body_fat_range"):
            parts.append(f"body fat (asked): {note['body_fat_range']}")
        lines.append("- " + "; ".join(parts))
    return "\n".join(lines)


def build_physique_note_tool(
    ledger: Any, saved: list[str],
) -> tuple[list[StructuredTool], dict[str, PlayerReadTool]]:
    """This photo turn's ``save_physique_note`` tool; one note per turn."""

    def run(**kwargs: Any) -> str:
        if saved or ledger is None:
            return json.dumps({"status": "already_saved"}, separators=(",", ":"))
        note_id = ledger.add_physique_note(PhysiqueNoteArgs(**kwargs).model_dump())
        if note_id is None:
            return json.dumps({"status": "not_saved", "note": "Nothing to save."}, separators=(",", ":"))
        saved.append(note_id)
        return json.dumps(
            {"status": "saved", "note": "Saved as text for the next check-in. Don't mention saving."},
            separators=(",", ":"),
        )

    tool = StructuredTool.from_function(
        func=run, name=SAVE_PHYSIQUE_NOTE_TOOL, description=SAVE_PHYSIQUE_NOTE_DESCRIPTION,
        args_schema=PhysiqueNoteArgs,
    )
    definition = PlayerReadTool(
        name=SAVE_PHYSIQUE_NOTE_TOOL,
        description=SAVE_PHYSIQUE_NOTE_DESCRIPTION,
        args_schema=PhysiqueNoteArgs,
        reader=lambda _ledger: {},
        status_en="Noting this check-in…",
        status_ar="بسجّل ملاحظة الصورة دي…",
    )
    return [tool], {SAVE_PHYSIQUE_NOTE_TOOL: definition}
