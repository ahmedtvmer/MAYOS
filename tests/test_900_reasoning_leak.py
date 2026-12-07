"""#900: V4.1 Flash sometimes prints its own reasoning as the reply.

The two leaked openings below are copied from real V4.1 eval reports. The
Player never sees such text: the model is asked once more, and a second leak
becomes the fixed rephrase reply.
"""

from __future__ import annotations

import asyncio

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk

from agent import assistant_graph
from utils.text_scrubber import EMPTY_RESPONSE_FALLBACK, looks_like_reasoning_leak

ANALYZE_LEAK = (
    "#### 1. **Analyze the Request:**\n    *   Player says: \"i dont have a t bar, give me chest "
    "supported dumbbell row\"\n    *   Intent: The player wants to swap an exercise in their program."
)
HEADING_LEAK = (
    "###.import####### Why is crunch twice in my week?\n\nThe player asks why Kneeling Crunch "
    "appears twice in the week (Legs and Lower). I should check the program rationale for that "
    "exercise.\n\nLet me call get_program_rationale for the exercise."
)
ANSWER = "Kneeling Crunch shows up on Legs and Lower because your core gets two weekly sessions."


@pytest.mark.parametrize("text", [
    ANALYZE_LEAK,
    HEADING_LEAK,
    "Analyze the request: the lifter wants a swap.",
    "The player asks whether to add a set. I should check the program.",
    "**The user wants** fewer sets on bench.",
])
def test_reasoning_openings_are_leaks(text):
    assert looks_like_reasoning_leak(text)


@pytest.mark.parametrize("text", [
    ANSWER,
    "### Push day\n- Bench Press 3×8\n- Overhead Press 3×10",
    "## Your week\nYou train Monday, Wednesday and Friday.",
    "تمام، هبدّل الـ T-Bar Row بـ Chest Supported Dumbbell Row؟",
    "You should keep 1-2 RIR on your last set.",
    "Your plan has 4 days. Ask me if you want to change one.",
    "",
])
def test_normal_replies_are_not_leaks(text):
    assert not looks_like_reasoning_leak(text)


class _ScriptedInvokeModel:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def invoke(self, _messages, **_kwargs):
        reply = self.replies[self.calls]
        self.calls += 1
        return AIMessage(content=reply)


def test_non_streamed_leak_is_asked_once_more():
    model = _ScriptedInvokeModel([ANALYZE_LEAK, ANSWER])

    response = assistant_graph._invoke_without_reasoning_leak(model, [])

    assert response.content == ANSWER
    assert model.calls == 2


def test_non_streamed_second_leak_becomes_the_rephrase_reply():
    model = _ScriptedInvokeModel([ANALYZE_LEAK, HEADING_LEAK, ANSWER])

    response = assistant_graph._invoke_without_reasoning_leak(model, [])

    assert model.calls == 2
    assert assistant_graph.finalize_coach_output(response.content) == EMPTY_RESPONSE_FALLBACK


def test_non_streamed_clean_answer_is_one_call():
    model = _ScriptedInvokeModel([ANSWER])

    assert assistant_graph._invoke_without_reasoning_leak(model, []).content == ANSWER
    assert model.calls == 1


class _ScriptedStreamModel:
    """Streams each scripted reply in small pieces, like the provider."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    async def astream(self, _messages, **_kwargs):
        reply = self.replies[self.calls]
        self.calls += 1
        for start in range(0, len(reply), 7):
            await asyncio.sleep(0)
            yield AIMessageChunk(content=reply[start:start + 7])


def _stream(model, monkeypatch):
    monkeypatch.setenv("LLM_FIRST_TOKEN_TIMEOUT", "5")
    monkeypatch.setenv("LLM_FIRST_TOKEN_MAX_ATTEMPTS", "1")
    output = assistant_graph._PlayerStreamOutput([])
    shown = list(assistant_graph._stream_answer_without_reasoning_leak(model, [], output))
    return "".join(shown), output


def test_streamed_leak_is_never_shown_and_is_asked_once_more(monkeypatch):
    model = _ScriptedStreamModel([HEADING_LEAK, ANSWER])

    shown, output = _stream(model, monkeypatch)

    assert model.calls == 2
    assert shown == ANSWER
    assert "".join(output.visible) == ANSWER
    assert "player asks" not in shown.lower()


def test_streamed_second_leak_shows_only_the_rephrase_reply(monkeypatch):
    model = _ScriptedStreamModel([ANALYZE_LEAK, ANALYZE_LEAK])

    shown, _output = _stream(model, monkeypatch)

    assert model.calls == 2
    assert shown == EMPTY_RESPONSE_FALLBACK


def test_streamed_clean_answer_streams_unchanged(monkeypatch):
    model = _ScriptedStreamModel([ANSWER])

    shown, _output = _stream(model, monkeypatch)

    assert model.calls == 1
    assert shown == ANSWER
