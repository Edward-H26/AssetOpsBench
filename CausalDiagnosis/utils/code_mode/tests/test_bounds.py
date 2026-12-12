"""The one guard of bounds.py stops, with the reason size, each kind of build that would pass it; a program, a value or an
answer nested past the interpreter's recursion stops with the reason depth; the record of a run holds the guard and the recursion
limit; and what the agent does (calls, output, the size of a program, an argument or an answer) meets no cap of the host."""
import ast
import dataclasses
import sys

import pytest

from CausalDiagnosis.utils.code_mode.bounds import (
    DEFAULTS,
    character_bytes,
    element_bytes,
    integer_bytes,
)
from CausalDiagnosis.utils.code_mode.checker import ProgramRefused, check
from CausalDiagnosis.utils.code_mode.values import ProgramStop, answer
from CausalDiagnosis.utils.code_mode.walker import walk

from . import corpus
from .helpers import (
    DEEP,
    DEEP_TREE,
    DEEP_VALUE,
    bounds_with,
    python_output,
    walk_program,
)

# (build, guard for the test, program, reason): one program per kind of build the walker measures, with a guard just below the
# bytes of its largest build by the rules of bounds.py
BUILDS = [
    ("string", character_bytes(1000), "x = 'a' * 1001", "size"),
    ("list", element_bytes(1000), "x = []\nfor i in range(1001):\n    x.append(i)", "size"),
    ("dict", element_bytes(1000), "d = {}\nfor i in range(1001):\n    d[i] = i", "size"),
    ("range_into_a_list", element_bytes(100), "x = list(range(101))", "size"),
    ("power", int(integer_bytes(64)), "x = 2 ** 64", "size"),
    ("product", int(integer_bytes(64)), "x = 3\nfor i in range(10):\n    x = x * x", "size"),
    ("round", int(integer_bytes(1000)), "x = round(5, -400)", "size"),
]


@pytest.mark.parametrize("build,guard,code,reason", BUILDS, ids=[b[0] for b in BUILDS])
def test_a_build_past_the_guard_stops_with_the_reason_size(build, guard, code, reason):
    outcome, _ = walk_program(code, bounds_with(worker_memory_bytes=guard))
    assert outcome.stopped.reason == reason, outcome.stopped.message
    assert f"above the {guard:,} bytes" in outcome.stopped.message


@pytest.mark.parametrize("build,guard,code,reason", BUILDS, ids=[b[0] for b in BUILDS])
def test_each_build_finishes_under_the_default_guard(build, guard, code, reason):
    """The same programs finish under the default guard, so the stop above is the guard's own."""
    outcome, _ = walk_program(code)
    assert outcome.stopped.reason == "finished", outcome.stopped.message


def test_a_format_width_past_the_guard_is_refused_before_anything_runs():
    code = "x = f'{1:>11}'"
    with pytest.raises(ProgramRefused, match="width"):
        check(code, corpus.TOOLS, bounds=bounds_with(worker_memory_bytes=character_bytes(10)))
    check(code, corpus.TOOLS)


def test_a_tree_nested_past_the_recursion_limit_is_refused_by_the_check_with_the_reason_depth():
    with pytest.raises(ProgramRefused, match="deep") as refused:
        check(DEEP_TREE, corpus.TOOLS)
    assert (refused.value.reason, refused.value.line) == ("depth", 1)
    check("x = 1" + " + 1" * (sys.getrecursionlimit() // 10), corpus.TOOLS)


def test_the_walker_stops_a_tree_nested_past_the_recursion_limit_with_the_reason_depth():
    """A tree the check would refuse, handed to the walker directly, ends its walk with the reason depth."""
    checked = dataclasses.replace(check("x = 1", corpus.TOOLS), tree=ast.parse(DEEP_TREE))
    outcome = walk(checked, None)
    assert (outcome.stopped.reason, outcome.stopped.line) == ("depth", 1), outcome.stopped.message


DEEP_USES = [("print", "print(x)"), ("compare", "z = x == y"), ("json", "plant.order(part=x)")]


@pytest.mark.parametrize("use,line", DEEP_USES, ids=[use for use, _ in DEEP_USES])
def test_a_value_nested_past_the_recursion_of_the_interpreter_stops_with_the_reason_depth(use, line):
    outcome, seen = walk_program(DEEP_VALUE + line)
    assert (outcome.stopped.reason, outcome.stopped.line) == ("depth", 6), outcome.stopped.message
    assert not seen  # the arguments of a call that cannot be written are never sent


def test_a_value_of_a_hundred_levels_prints():
    code = "x = []\nfor i in range(100):\n    x = [x]\nprint(len(str(x)))"
    outcome, _ = walk_program(code)
    assert outcome.stopped.reason == "finished" and outcome.output == python_output(code)


def test_an_answer_nested_past_the_recursion_of_the_interpreter_stops_with_the_reason_depth():
    deep = "[" * DEEP + "]" * DEEP
    with pytest.raises(ProgramStop) as stopped:
        answer(deep, False, None)
    assert stopped.value.reason == "depth"
    assert answer("[[1]]", False, None)["value"] == [[1]]

    def deep_tool(server, tool, arguments, line):
        return answer(deep, False, None)

    outcome = walk(check("x = plant.sensors()", corpus.TOOLS), deep_tool)
    assert (outcome.stopped.reason, outcome.stopped.line) == ("depth", 1), outcome.stopped.message


def test_a_range_is_lazy_and_a_build_that_walks_it_checks_its_bytes():
    code = "r = range(10 ** 18)\nprint(len(r), r[5], 7 in r, r[-1])\nfor i in r:\n    break\nprint(i)"
    outcome, _ = walk_program(code)
    assert outcome.stopped.reason == "finished" and outcome.output == python_output(code)
    built, _ = walk_program("x = list(range(10 ** 18))")
    assert built.stopped.reason == "size", built.stopped.message


def test_an_answer_of_any_length_reaches_the_program_whole():
    big = "x" * 5_000_000
    assert answer(big, False, None) == {"value": big, "receipt": None, "is_error": False}


def test_the_agent_meets_no_cap_on_calls_output_program_size_or_arguments():
    calls = "\n".join("plant.sensors()" for _ in range(200))
    outcome, _ = walk_program(calls)
    assert outcome.stopped.reason == "finished" and len(outcome.calls) == 200
    printed, _ = walk_program("for i in range(3000):\n    print('x' * 50)")
    assert printed.stopped.reason == "finished" and len(printed.output) == 3000 * 51
    long = "".join(f"def f{i}():\n    return {i}\n" for i in range(40)) + "x = [" + "1, " * 6000 + "]"
    check(long, corpus.TOOLS)
    sent, _ = walk_program("plant.order(part='a' * 100000)")
    assert sent.stopped.reason == "finished"


def test_the_record_holds_the_one_guard_and_the_recursion_limit():
    record = DEFAULTS.record()
    assert [field.name for field in dataclasses.fields(DEFAULTS)] == ["worker_memory_bytes"]
    assert record == {"worker_memory_bytes": DEFAULTS.worker_memory_bytes, "recursion_limit": sys.getrecursionlimit()}
    caps = {"max_calls", "deadline_s", "max_output_chars", "max_functions", "max_source_chars", "max_nodes", "max_argument_chars",
            "max_answer_chars", "max_message_chars"}
    assert not caps & set(record)  # the host holds no cap on what the agent does
