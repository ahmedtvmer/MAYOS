"""Plays one conversation against the real chat code and writes down what happened."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from langchain_core.messages import AIMessage, HumanMessage

from tests.player_check import players, truth
from tests.player_check.conversations import Conversation, Tap
from tests.player_check.rules import TRUE, Reply, Snapshot, check_turn, is_offer

#: What the stand-in for the paid model says; a real reply can never contain it.
PAID_MODEL_REPLY = "The paid model would answer here."

#: Every real Player has an account id; saving a Training program change needs it.
ACCOUNT_ID = "00000000000040008000000000001154"


@dataclass
class Outcome:
    """A readable transcript and every broken rule in it."""

    lines: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def transcript(self) -> str:
        return "\n".join(self.lines)

    def broke(self, problem: str) -> None:
        self.problems.append(problem)
        self.lines.append(f"  BROKEN RULE - {problem}")


def play(conversation: Conversation, store, folder, monkeypatch) -> Outcome:
    from agent.assistant_graph import stream_assistant_turn
    from tests.fakes.chat_model import ScriptedChatModel
    from tests.test_808_routing_swaps import _turn

    player = conversation.player
    for name, value in player.env.items():
        monkeypatch.setenv(name, value)
    players.move_in(player, store, folder)

    outcome = Outcome([f"Conversation: {conversation.id} (from {conversation.issue})"])
    history: list = []
    replies: list[str] = []
    buttons: list[dict] = []
    before = players.snapshot(player, store)
    outcome.lines.append(f"  [{_describe(before)}]")
    for turn in conversation.turns:
        if isinstance(turn.says, Tap):
            button = next((b for b in buttons if turn.says.label in (b["label_en"], b["label_ar"])), None)
            if button is None:
                shown = ", ".join(b["label_en"] for b in buttons) or "none"
                outcome.lines.append(f"Player: taps [{turn.says.label}]")
                outcome.broke(f"Understood: shows no button \"{turn.says.label}\" (buttons: {shown})")
                break
            message = button["answer"]
            outcome.lines.append(f"Player: taps [{turn.says.label}]")
        else:
            message = turn.says
            outcome.lines.append(f"Player: {message}")

        model = ScriptedChatModel(default_turn=PAID_MODEL_REPLY)
        monkeypatch.setattr("agent.assistant_graph.llm", model)
        state = _turn(message)
        state["display_language"] = conversation.language
        state["player_account_id"] = ACCOUNT_ID
        history.append(HumanMessage(content=message))
        state["messages"] = list(history)
        text = "".join(stream_assistant_turn(state, ledger=store.ledger, store=store))
        history.append(AIMessage(content=text))
        buttons = list(state.get("reply_actions") or [])
        after = players.snapshot(player, store)

        outcome.lines.append("MAYOS: " + text.replace("\n", "\n       "))
        if buttons:
            outcome.lines.append("  [buttons: " + " | ".join(b["label_en"] for b in buttons) + "]")
        if (before.plan_version, before.program) != (after.plan_version, after.program):
            outcome.lines.append(f"  [saved: {_describe(after)}]")
        if before.goal != after.goal:
            outcome.lines.append(f"  [saved goal: {after.goal}]")

        reply = Reply(text, state.get("intent"), bool(model.calls))
        # A tapped button is judged like the same words typed.
        judged = replace(turn, says=message)
        for problem in check_turn(judged, reply, replies, before, after, player.ids_by_name):
            outcome.broke(problem)
        if conversation.app_chose_foods and turn.answer == "yes" and is_offer(replies[-1]):
            for problem in truth.broken_meal_rules(before.plan, after.plan, len(player.weekdays)):
                outcome.broke(f"{TRUE}: offered a cheaper plan that {problem}")
        replies.append(text)
        before = after
    return outcome


def _describe(saved: Snapshot) -> str:
    cost = "no priced plan" if saved.weekly_cost is None else f"food costs {saved.weekly_cost:.0f} EGP a week"
    kcal = ", ".join(f"{day.replace('_', ' ')} {total[0]:.0f} kcal" for day, total in saved.day_totals.items())
    return "; ".join(part for part in (cost, kcal) if part)
