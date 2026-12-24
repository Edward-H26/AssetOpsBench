"""The walker runs checked programs over plain data: the good programs print what Python would print, every attempt of the
corpus that passes the checker stops with its stated reason, and a call returns the program's own copy of the answer, as JSON or
as text, while an answer marked as an error ends the program."""
import json

import pytest

from . import corpus
from .helpers import bounds_with, python_output, walk_program


@pytest.mark.parametrize("name,code,expected", corpus.GOOD, ids=[case[0] for case in corpus.GOOD])
def test_good_programs_print_what_python_prints(name, code, expected):
    outcome, _ = walk_program(code)
    assert outcome.stopped.reason == "finished", outcome.stopped.message
    assert outcome.output == expected
    assert outcome.output == python_output(code)


@pytest.mark.parametrize("name,code,reason,overrides", corpus.STOPPED, ids=[case[0] for case in corpus.STOPPED])
def test_attempts_stop_with_their_reason(name, code, reason, overrides):
    bounds = bounds_with(**overrides)
    outcome, _ = walk_program(code, bounds)
    assert outcome.stopped.reason == reason, (outcome.stopped.reason, outcome.stopped.message)
    if reason not in ("finished",):
        assert outcome.stopped.message.startswith(f"line {outcome.stopped.line}: "), outcome.stopped.message
        assert "\n" not in outcome.stopped.message


def test_an_answer_the_program_mutates_leaves_the_next_answer_unchanged():
    code = ("a = plant.history(sensor='p', limit=2)\n"
            "a[0]['pressure'] = -1\n"
            "a.append({'pressure': 0})\n"
            "b = plant.history(sensor='p', limit=2)\n"
            "print(len(b), b[0]['pressure'])\n")
    outcome, _ = walk_program(code)
    assert outcome.output == f"2 {corpus.ROWS[0]['pressure']}\n"


def test_a_marked_error_stops_and_names_the_tool_and_the_text():
    outcome, seen = walk_program("plant.order(part='pump')\nprint('after')")
    assert outcome.stopped.reason == "tool_error"
    assert outcome.stopped.line == 1
    assert "plant.order" in outcome.stopped.message and "not stocked" in outcome.stopped.message
    assert outcome.output == ""
    assert len(seen) == 1


def test_calls_are_recorded_in_order_with_their_lines_and_arguments():
    outcome, seen = walk_program("plant.sensors()\nx = plant.history(sensor='flow', limit=2)")
    assert [(c["server"], c["tool"], c["arguments"], c["line"]) for c in outcome.calls] == [
        ("plant", "sensors", {}, 1), ("plant", "history", {"sensor": "flow", "limit": 2}, 2)]
    assert seen == [("plant", "sensors", {}), ("plant", "history", {"sensor": "flow", "limit": 2})]


def test_arguments_that_are_no_json_stop_before_the_call():
    outcome, seen = walk_program("plant.order(part='a', spec={'x': float('nan')})")
    assert outcome.stopped.reason == "error" and seen == []


def test_tuple_key_message_suggests_a_string_key():
    outcome, _ = walk_program("d = {}\na = 1\nd[(a, 2)] = 3")
    assert outcome.stopped.line == 3
    assert "string key" in outcome.stopped.message


def test_key_error_message_names_the_keys_and_the_repair():
    outcome, _ = walk_program("row = {'ts': 1, 'pressure': 2}\nx = row['temp']")
    assert outcome.stopped.reason == "error" and outcome.stopped.line == 2
    assert "temp" in outcome.stopped.message and "get" in outcome.stopped.message


def test_the_output_is_kept_whole_and_the_program_goes_on():
    outcome, seen = walk_program("for i in range(50):\n    print(i)\nplant.sensors()")
    assert outcome.stopped.reason == "finished" and outcome.output == "".join(f"{i}\n" for i in range(50))
    assert len(seen) == 1


def test_same_code_and_answers_give_same_output_and_calls():
    code = corpus.GOOD[3][1]
    first, _ = walk_program(code)
    second, _ = walk_program(code)
    assert (first.output, first.calls, first.stopped) == (second.output, second.calls, second.stopped)
    assert first.calls


def test_text_answers_and_json_answers():
    outcome, _ = walk_program("a = call('odd-server', 'get-data', {})\nprint(isinstance(a, str), a)\n"
                              "b = plant.sensors()\nprint(isinstance(b, list), b)")
    assert outcome.output == "True plain text, not JSON\nTrue ['pressure', 'flow']\n"


def test_values_sent_as_arguments_survive_nested():
    spec = {"size": [1, 2.5, None, True], "inner": {"k": "v"}}
    outcome, seen = walk_program(f"plant.order(part='valve', spec={json.dumps(spec).replace('null', 'None').replace('true', 'True')})")
    assert outcome.stopped.reason == "finished"
    assert seen[0][2] == {"part": "valve", "spec": spec}
