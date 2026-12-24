"""The checker refuses every program outside the allow lists before anything runs, with one line that names the line and says
what to write instead, and it finds every call site of a program it accepts."""
import re

import pytest

from CausalDiagnosis.utils.code_mode.checker import ProgramRefused, check

from . import corpus


@pytest.mark.parametrize("name,code,line,fragment", corpus.REFUSED, ids=[case[0] for case in corpus.REFUSED])
def test_refused_before_anything_runs(name, code, line, fragment):
    with pytest.raises(ProgramRefused) as refused:
        check(code, corpus.TOOLS)
    message = str(refused.value)
    assert refused.value.line == line, message
    assert message.startswith(f"line {line}: "), message
    assert fragment.lower() in message.lower(), message
    assert "\n" not in message


@pytest.mark.parametrize("name,code,expected", corpus.GOOD, ids=[case[0] for case in corpus.GOOD])
def test_good_programs_pass(name, code, expected):
    check(code, corpus.TOOLS)


def test_every_call_site_is_found_with_its_line_and_function():
    code = ("def scan(n):\n"
            "    return plant.history(sensor='p', limit=n)\n"
            "rows = scan(3)\n"
            "if len(rows) > 2:\n"
            "    names = plant.sensors()\n"
            "x = call('odd-server', 'get-data', {})\n")
    sites = check(code, corpus.TOOLS).call_sites
    assert [(s.server, s.name, s.line, s.function) for s in sites] == [
        ("plant", "history", 2, "scan"), ("plant", "sensors", 5, None), ("odd-server", "get-data", 6, None)]


def test_a_tool_the_host_does_not_offer_refuses_the_program_whole():
    code = "x = plant.sensors()\ny = plant.order(part='a')"
    offered = {"plant": {"sensors": {}}}
    with pytest.raises(ProgramRefused, match=r"^line 2: .*order"):
        check(code, offered)


def test_server_named_like_a_builtin_is_reached_through_call_only():
    check("x = call('print', 'now', {})\nprint(x)", corpus.TOOLS)


def test_every_refusal_message_names_a_line():
    for name, code, line, fragment in corpus.REFUSED:
        try:
            check(code, corpus.TOOLS)
        except ProgramRefused as refused:
            assert re.match(r"^line \d+: \S", str(refused)), (name, str(refused))


def test_call_sites_carry_literal_arguments():
    code = ("n = 3\n"
            "plant.history(sensor='pressure', limit=n)\n"
            "call('plant', 'order', {'part': 'valve', 'spec': {'size': [1, -2]}})\n")
    sites = check(code, corpus.TOOLS).call_sites
    assert sites[0].literal_arguments == {"sensor": "pressure"}
    assert sites[1].literal_arguments == {"part": "valve", "spec": {"size": [1, -2]}}


def test_host_functions_are_call_sites_and_reserved_names():
    host = {"read": {"properties": {"group": {}, "cycles": {}}, "required": ["group"]}}
    sites = check("x = read(group='a', cycles=2)\nplant.sensors()", corpus.TOOLS, host=host).call_sites
    assert [(s.kind, s.name, s.literal_arguments) for s in sites] == [
        ("host", "read", {"group": "a", "cycles": 2}), ("tool", "sensors", {})]
    for code, fragment in (("read = 1", "read"), ("x = read", "called"), ("read(cycles=2)", "group"),
                           ("read('a')", "name")):
        with pytest.raises(ProgramRefused, match=fragment):
            check(code, corpus.TOOLS, host=host)
    with pytest.raises(ValueError):
        check("x = 1", corpus.TOOLS, host={"print": {}})


def test_kept_functions_are_checked_again_under_the_tools_offered_now():
    first = check("def scan(n):\n    return plant.history(sensor='p', limit=n)\nrows = scan(2)", corpus.TOOLS)
    kept = first.defined
    assert [f.name for f in kept] == ["scan"] and kept[0].params == ("n",)
    assert kept[0].source.startswith("def scan(n):")
    later = check("print(len(scan(3)))", corpus.TOOLS, functions=kept)
    assert [s.function for s in later.call_sites] == ["scan"]
    with pytest.raises(ProgramRefused, match=r"^line 2 of kept function scan: .*history"):
        check("print(scan(3))", {"plant": {"sensors": {}}}, functions=kept)
    replaced = check("def scan(n):\n    return n\nprint(scan(1))", corpus.TOOLS, functions=kept)
    assert replaced.call_sites == ()
