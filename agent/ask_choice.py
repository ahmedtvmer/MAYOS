"""Model-asked closed questions arrive with answer buttons (#1045).

The player model asks a question with a closed answer list by calling
``ask_choice`` with its options. The call saves nothing: code turns the
options into one ``choice`` reply action each, on the shared reply-action
protocol (#1013), so the app renders buttons under the reply. A tap sends the
option's label as the Player's answer, bound to this offer id. The model never
builds the buttons and never lists the options only in prose.
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field

from agent.player_tools import PlayerReadTool
from agent.reply_actions import choice_actions

ASK_CHOICE_TOOL = "ask_choice"
MODEL_CHOICE_OFFER_KIND = "model_choice"
MIN_OPTIONS = 2
MAX_OPTIONS = 6
MAX_LABEL_CHARS = 40

ASK_CHOICE_DESCRIPTION = (
    "Call this whenever your reply asks the Player a question with a closed set of "
    "answers (2 to 6 short options, e.g. which day, which exercise, yes/maybe/no). "
    "The app shows one button per option under your reply. Write the question in "
    "your reply once; do not also list the options as text. Labels are short "
    "(at most 40 characters), in the language of your reply."
)

_SPACE_RE = re.compile(r"\s+")


class AskChoiceArgs(BaseModel):
    model_config = ConfigDict(extra="ignore")
    question: str = Field(default="", description="The question as asked in the reply.")
    options: list[str] = Field(default_factory=list, description="2 to 6 short answer labels.")


def clean_options(options: list[Any]) -> list[str]:
    """Short, distinct, non-empty labels; at most six, in the model's order."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for option in options or []:
        label = _SPACE_RE.sub(" ", str(option or "")).strip().strip("•-*·").strip()
        if not label or len(label) > MAX_LABEL_CHARS:
            continue
        key = label.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(label)
    return cleaned[:MAX_OPTIONS]


def build_ask_choice_tool(
    choices: list[dict[str, Any]],
) -> tuple[list[StructuredTool], dict[str, PlayerReadTool]]:
    """This turn's ``ask_choice`` tool; a usable call replaces ``choices``."""

    def run(**kwargs: Any) -> str:
        args = AskChoiceArgs(**kwargs)
        options = clean_options(args.options)
        if len(options) < MIN_OPTIONS:
            return json.dumps(
                {"status": "not_shown", "note": "Give 2 to 6 short options."},
                separators=(",", ":"),
            )
        choices[:] = [{"question": args.question.strip(), "options": options}]
        return json.dumps(
            {
                "status": "buttons_shown",
                "note": "The Player sees one button per option. Ask the question once "
                "in your reply and do not list the options.",
            },
            separators=(",", ":"),
        )

    tool = StructuredTool.from_function(
        func=run, name=ASK_CHOICE_TOOL, description=ASK_CHOICE_DESCRIPTION,
        args_schema=AskChoiceArgs,
    )
    definition = PlayerReadTool(
        name=ASK_CHOICE_TOOL,
        description=ASK_CHOICE_DESCRIPTION,
        args_schema=AskChoiceArgs,
        reader=lambda _ledger: {},
        status_en="Adding answer buttons…",
        status_ar="بحطلك أزرار للرد…",
    )
    return [tool], {ASK_CHOICE_TOOL: definition}


def choice_reply_actions(choices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Choice buttons for the turn's recorded question, or none."""
    if not choices:
        return []
    options = choices[-1]["options"]
    return choice_actions(
        uuid.uuid4().hex,
        [(label, label, label) for label in options],
        offer_kind=MODEL_CHOICE_OFFER_KIND,
    )
