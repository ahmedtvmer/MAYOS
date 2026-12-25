"""Task f (#991/#958): prompt carve-outs for mild post-training soreness and plain
training facts, without weakening rehab prohibitions or red-flag clinical stops.
"""

from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage

from agent.assistant_graph import PAIN_DOCTOR_LINE_AR, stream_assistant_turn
from agent.player_prompt import (
    HOSTED_PROMPT_REAL_TOKEN_SAFETY_CEILING,
    STATIC_SYSTEM_CORE,
    build_player_chat_prompt,
    prompt_token_count,
)
from agent.prompts import ARABIC_CLINICAL_SAFEGUARD_RESPONSE
from tests.fakes.chat_model import ScriptedChatModel


def _turn_state(message: str) -> dict:
    return {
        "messages": [HumanMessage(content=message)],
        "trainee_id": "fix-1221b-f",
        "player_account_id": None,
        "coach_tone": "Direct",
        "custom_instructions": "",
        "telemetry_context": "",
        "intent": None,
        "intent_metadata": {},
        "program_updated": False,
        "response_content": None,
    }


def test_static_system_core_has_carve_outs_and_keeps_all_prohibitions():
    core = STATIC_SYSTEM_CORE

    # Existing prohibitions and red-flag stop rule stay intact.
    assert "No diagnosis or biomechanical advice about symptoms; no medication or rehabilitation advice." in core
    assert (
        "For a Player's pain/injury rehab or fix-it exercise request, decline and refer to a licensed "
        "clinician in one sentence; never list or prescribe exercises, stretches or movements for the "
        "injured area."
    ) in core
    assert (
        "For numbness, tearing, grinding, clicking, deep pain or unusual joint sensations, "
        "stop and defer to a licensed clinician."
    ) in core
    assert "دكتور أو أخصائي علاج طبيعي" in core

    # Carve-out (1): mild post-training soreness/ache load management.
    assert "mild post-training soreness or ache with no red-flag symptoms" in core
    assert "lighter load, fewer sets, pain-free range, slower controlled reps" in core
    assert "swap a lift that hurts, stop if pain rises" in core
    assert "training adjustment, not rehab" in core

    # Carve-out (2): plain training facts about muscles / movement patterns.
    assert "Naming which muscles or movement pattern an exercise trains" in core
    assert "saying two exercises train the same muscles" in core
    assert "allowed even when a doctor or injury is being discussed" in core
    assert "never guess what the doctor meant" in core


def test_prompt_with_carve_outs_stays_under_hosted_token_ceiling():
    messages = []
    for index in range(8):
        messages.append(
            HumanMessage(content=f"سؤال عن التمرين رقم {index} وكيف أنظم الأحمال والراحة")
        )
        messages.append(AIMessage(content="رد مفصل " * 60))
    messages.append(HumanMessage(content="ركبتي واجعلني من السكوات امبارح اخفف التمرين ازاي"))

    prompt = build_player_chat_prompt({"messages": messages})
    assert prompt_token_count(prompt) <= HOSTED_PROMPT_REAL_TOKEN_SAFETY_CEILING


def test_mild_soreness_with_typo_routes_to_coaching_qa_and_appends_arabic_doctor_line(
    fresh_store, monkeypatch
):
    ease_reply = (
        "خفّف الوزن النهارده وقلّل مجموعة أو مجموعتين، وخليك في مدى حركة مفيش فيه وجع، "
        "ولو تمرين بيوجعك بدّله بحاجة أريح ووقف أي مجموعة الوجع يزيد فيها."
    )
    monkeypatch.setattr(
        "agent.assistant_graph.llm",
        ScriptedChatModel([{"intent": "coaching_qa"}, ease_reply]),
    )
    message = "ركبتي واجعلني من السكوات امبارح اخفف التمرين ازاي"
    state = _turn_state(message)

    streamed = "".join(
        stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store)
    )

    assert state["intent"] == "coaching_qa"
    assert ease_reply in streamed
    assert streamed.count(PAIN_DOCTOR_LINE_AR) == 1
    assert state["response_content"] == streamed


def test_red_flag_arabic_message_still_takes_clinical_stop_path(
    fresh_store, monkeypatch
):
    model = ScriptedChatModel([])
    monkeypatch.setattr("agent.assistant_graph.llm", model)
    state = _turn_state("ركبتي بتطقطق ووجع جامد ومش قادر أفردها")

    reply = "".join(
        stream_assistant_turn(state, ledger=fresh_store.ledger, store=fresh_store)
    )

    assert state["intent"] == "clinical_intercept"
    assert model.calls == []
    assert reply.startswith(ARABIC_CLINICAL_SAFEGUARD_RESPONSE)
