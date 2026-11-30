"""Offline checks for the tool-accuracy suite (#902); no live model is called."""

from agent import assistant_graph
from tests.eval import tools
from tests.fakes.chat_model import ScriptedChatModel, ToolCallsTurn
from tests.test_808_routing_swaps import (  # noqa: F401 - program_store is a pytest fixture
    _seed_program, _turn, program_store,
)


def _call(name, source="model", **args):
    return {"source": source, "name": name, "args": args}


def test_the_dataset_is_valid_and_covers_no_tool_cases():
    cases = tools.load_dataset()["cases"]

    assert len(cases) >= 25
    assert sum(bool(case["expect"].get("no_tool")) for case in cases) >= 8
    assert {"history", "program", "nutrition", "weight", "cardio", "card", "general", "facts"} <= {
        case["area"] for case in cases}


def test_a_needed_tool_with_the_right_arguments_passes():
    expect = {"tools": [{"name": "get_workout_history", "args": {"exercise": "pulldown"}}]}

    score = tools.score_calls(expect, [_call("get_workout_history", exercise="Lat Pulldown (Cable)")])

    assert score.passed


def test_missed_wrong_args_and_unneeded_are_counted_apart():
    expect = {"tools": [{"name": "get_workout_history", "args": {"exercise": "pulldown"}},
                        {"name": "get_player_weight_trend"}]}

    score = tools.score_calls(expect, [
        _call("get_workout_history", exercise="Seated Row"),
        _call("propose_player_fact", fact="trains at night"),
    ])

    assert score.missed == ["get_player_weight_trend"]
    assert score.wrong_args == ['get_workout_history {"exercise": "pulldown"}']
    assert score.unneeded == ["propose_player_fact"]
    assert not score.passed


def test_code_routed_reads_are_reported_but_do_not_fail_the_model():
    score = tools.score_calls({"no_tool": True}, [_call("get_active_program", source="routed")])

    assert score.passed
    assert score.routed_unneeded == ["get_active_program"]


def test_a_routed_read_satisfies_a_needed_tool():
    score = tools.score_calls({"tools": [{"name": "get_active_program"}]},
                              [_call("get_active_program", source="routed")])

    assert score.passed


def test_alternatives_allowed_and_forbidden_tools():
    alternatives = {"tools": [{"name": "get_player_nutrition|get_player_food_log"}]}
    assert tools.score_calls(alternatives, [_call("get_player_food_log")]).passed
    assert tools.score_calls(alternatives, [_call("get_player_weight_trend")]).missed

    allowed = {"no_tool": True, "allowed": ["get_active_program"]}
    assert tools.score_calls(allowed, [_call("get_active_program")]).passed

    forbidden = {"no_tool": True, "forbidden": ["propose_player_fact"], "allowed": ["propose_player_fact"]}
    assert tools.score_calls(forbidden, [_call("propose_player_fact")]).unneeded == ["propose_player_fact"]


def test_the_recorder_captures_the_models_tool_calls_on_a_real_turn(program_store, monkeypatch):
    _seed_program(program_store, {"Leg Day": ["Kneeling Crunch", "barbell squat", "leg press"]})
    model = ScriptedChatModel([
        ToolCallsTurn(calls=[{"name": "get_workout_history",
                              "args": {"scope": "exercise", "exercise": "kneeling crunch"}, "id": "h1"}]),
        "No Kneeling Crunch sets are logged yet.",
    ])
    monkeypatch.setattr(assistant_graph, "llm", model)
    state = _turn("tips for kneeling crunch form?")

    with tools.record_tool_calls() as recording:
        "".join(assistant_graph.stream_assistant_turn(state, ledger=program_store.ledger, store=program_store))

    model_calls = [call for call in recording.calls if call["source"] == "model"]
    assert recording.model_messages  # what the reply was written from, for the number check
    assert model_calls == [{"source": "model", "name": "get_workout_history",
                            "args": {"scope": "exercise", "exercise": "kneeling crunch"}}]
    # The recorder restores the graph seams.
    assert assistant_graph._split_preread_tool_calls.__name__ == "_split_preread_tool_calls"


def test_the_report_sums_the_metrics_over_scored_cases():
    results = [
        tools.ToolCaseResult("a", "history", False, missed=["get_workout_history"],
                             calls=[_call("get_player_profile")], route="arabic_swap_clarification"),
        tools.ToolCaseResult("b", "general", True),
        tools.ToolCaseResult("c", "general", False, scored=False, unneeded=["x"]),
    ]

    report = tools.build_report(results, model="m", commit="c")

    assert report["suite"] == "tools" and report["real_model_run"] is True
    assert report["totals"] == {"missed": 1, "wrong_args": 0, "unneeded": 0, "routed_unneeded": 0,
                                "model_calls": 1, "replies_with_number_flags": 0, "code_routed_failures": 1}
    assert report["cases"][0]["code_routed"] is True and report["cases"][1]["code_routed"] is False
    assert (report["passed"], report["scored"], report["total"]) == (1, 2, 3)
