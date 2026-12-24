"""The nesting of plain data, the conversion of a tool's answer into a value, and the errors every module raises.

check_nesting walks a value without recursion and walks a part that the value holds in several places once. A value or an answer
nested past what the interpreter's own recursion allows is not measured here: the RecursionError that the interpreter raises
stops the program with the reason depth.
"""
import json

NUMBERS = (int, float, bool)


class ProgramRefused(Exception):
    """A program outside the language, or nested past what the interpreter parses (the reason depth), refused before anything
    runs."""

    def __init__(self, line, message, function=None, reason="refused"):
        self.line, self.function, self.reason = line, function, reason
        where = f"line {line} of kept function {function}" if function else f"line {line}"
        super().__init__(f"{where}: {message}")


class ProgramStop(Exception):
    """The end of a walk other than its last statement: a bound, an error of the program, or a stop of the host."""

    def __init__(self, reason, message, line=None):
        super().__init__(message)
        self.reason, self.message, self.line = reason, message, line


class ProgramError(ProgramStop):
    def __init__(self, message):
        super().__init__("error", message)


class SizeStop(ProgramStop):
    def __init__(self, message):
        super().__init__("size", message)


class DepthStop(ProgramStop):
    def __init__(self, message):
        super().__init__("depth", message)


def check_nesting(value):
    """Raise ProgramError for a value that holds itself, found without recursion."""
    on_path, walked = set(), set()
    stack = [(value, False)]
    while stack:
        item, leaving = stack.pop()
        if leaving:
            on_path.discard(id(item))
            continue
        if not isinstance(item, (list, tuple, dict)):
            continue
        if id(item) in on_path:
            raise ProgramError("a list or dict holds itself")
        if id(item) in walked:
            continue
        on_path.add(id(item))
        walked.add(id(item))
        stack.append((item, True))
        children = item.values() if isinstance(item, dict) else item
        stack.extend((child, False) for child in children)


def range_length(numbers):
    """The number of elements of a range, which len() cannot give past the largest index of the platform."""
    step = abs(numbers.step)
    span = numbers.stop - numbers.start if numbers.step > 0 else numbers.start - numbers.stop
    return max(0, (span + step - 1) // step)


def parse_json(text):
    """The JSON value of a text, or None when it is no JSON. The second item says which."""
    try:
        return json.loads(text), True
    except ValueError:
        return None, False


def answer(text, is_error, split_receipt):
    """What a call returns to the program: the body as JSON when it parses, otherwise the body text, with the receipt split off
    by the host's rule. The program receives its own copy, the host records ``text``. An answer nested past what the
    interpreter reads stops the program with the reason depth."""
    try:
        body, receipt = split_receipt(text) if split_receipt else (text, None)
        value, parsed = parse_json(body)
    except RecursionError:
        raise DepthStop("the answer is nested too deep for the interpreter to read.") from None
    return {"value": value if parsed else body, "receipt": receipt, "is_error": is_error}


def arity(name, args, kwargs, count):
    if kwargs or len(args) != count:
        raise ProgramError(f"{name} takes {count} argument{'s' if count != 1 else ''}.")


def as_index(key):
    if not isinstance(key, int):
        raise ProgramError(f"an index must be an integer, not {type_name(key)}.")
    return key


def type_name(value):
    return {type(None): "None", bool: "a bool", int: "an int", float: "a float", str: "a string", list: "a list",
            tuple: "a tuple", dict: "a dict", range: "a range"}.get(type(value), "a value")
