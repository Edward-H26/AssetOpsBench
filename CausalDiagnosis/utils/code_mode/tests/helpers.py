"""Running a program of the corpus through the checker and the walker in the test process, with the made-up answers.

Only tests walk a program outside the worker: the walker takes a synchronous call function, and here it is the corpus's
answers converted by the same rule the host applies.
"""
import dataclasses
import sys

from CausalDiagnosis.utils.code_mode.bounds import DEFAULTS
from CausalDiagnosis.utils.code_mode.checker import check
from CausalDiagnosis.utils.code_mode.values import answer
from CausalDiagnosis.utils.code_mode.walker import walk

from . import corpus

# a tree of one + per level, which every recursive pass descends one frame per level, three times the frames Python allows
DEEP_TREE = "x = 1" + " + 1" * (3 * sys.getrecursionlimit())
# levels of a value: past the C recursion of repr, == and json, which Python 3.12 counts far below this in its own headers
DEEP = 100 * sys.getrecursionlimit()
DEEP_VALUE = f"x = []\ny = []\nfor i in range({DEEP}):\n    x = [x]\n    y = [y]\n"  # two such values, x and y, on lines 1 to 5


def bounds_with(**overrides):
    return dataclasses.replace(DEFAULTS, **overrides)


def walk_program(code, bounds=DEFAULTS, tools=corpus.TOOLS, functions=()):
    """The outcome of a program walked in this process, and the calls the fake server saw."""
    seen = []

    def call_tool(server, tool, arguments, line=None):
        seen.append((server, tool, arguments))
        text, is_error = corpus.answers(server, tool, arguments)
        return answer(text, is_error, corpus.split_receipt)

    checked = check(code, tools, functions=functions, bounds=bounds)
    return walk(checked, call_tool, bounds), seen


def python_output(code):
    """What CPython prints for a program of the corpus, with the same answers: the reference the walker must equal. The corpus
    is the tests' own trusted text, so exec here runs no model-written code."""
    import contextlib
    import io
    import json
    import statistics

    state = {"receipt": None}

    def answer_of(server, tool, arguments):
        text, _ = corpus.answers(server, tool, arguments)
        body, state["receipt"] = corpus.split_receipt(text)
        try:
            return json.loads(body)
        except ValueError:
            return body

    class Server:
        def __init__(self, name):
            self.name = name

        def __getattr__(self, tool):
            return lambda **arguments: answer_of(self.name, tool, arguments)

    names = {"plant": Server("plant"), "call": lambda s, t, a=None: answer_of(s, t, a or {}),
             "receipt": lambda: state["receipt"], "mean": statistics.fmean, "median": statistics.median}
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        exec(code, names)  # the corpus's own programs, see the docstring
    return printed.getvalue()
