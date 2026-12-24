"""Private source compatibility is separate from agent and semantic scores."""

import json

from CausalDiagnosis.frameworks.FaultArena.replay_audit import inspect_actions


def action(identifier, tool="inspect", **args):
    return {"action_id": identifier, "match_tool": tool, "match_args": args}


SCHEMAS = {"inspect": {"type": "object", "properties": {"channel": {"type": "string"}}, "required": ["channel"]},
           "submit_diagnosis": {"type": "object"}}


def test_duplicate_arguments_are_reported_without_selecting_hidden_observations():
    actions = [action("before", channel="private_channel"), action("after", channel="private_channel")]
    errors, ambiguous = inspect_actions("invented_case", actions, SCHEMAS)
    assert not errors
    assert ambiguous == [{"case_id": "invented_case", "tool": "inspect", "action_ids": ["before", "after"]}]
    assert "private_channel" not in json.dumps(ambiguous)


def test_distinct_arguments_and_terminal_submissions_are_not_ambiguous():
    actions = [action("first", channel="a"), action("second", channel="b"),
               action("report_a", "submit_diagnosis", claim="a"), action("report_b", "submit_diagnosis", claim="a")]
    assert inspect_actions("invented_case", actions, SCHEMAS) == ([], [])


def test_invalid_and_unknown_tools_report_schema_keywords_without_argument_values():
    errors, ambiguous = inspect_actions("invented_case", [action("missing"), action("unknown", "absent")], SCHEMAS)
    assert {item["validator"] for item in errors} == {"required", "unknown_tool"}
    assert not ambiguous
