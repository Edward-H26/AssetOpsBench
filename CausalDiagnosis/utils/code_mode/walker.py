"""The walk of a checked program over plain data. It never compiles or executes a code object: every node is evaluated here.

A walk counts no work: a program that runs long or makes no call is ended by the limits of the environment, which cancel the
run of the host. A size that can be known from the operands is checked before the operation runs, any other size on the value the
operation returns: the bytes of what it builds, counted by the rules of bounds.py, against worker_memory_bytes, beside the peak
resident size of the worker where the platform refuses a limit of its address space. A range stays lazy and costs nothing until
a build walks it. Operations that walk a value deeply first check that it holds no part of itself, and a program or a value
nested past what the interpreter's recursion allows stops with the reason depth.
"""
import ast
import dataclasses
import json
import math

from .bounds import DEFAULTS, character_bytes, element_bytes, integer_bytes
from .library import Library
from .values import (NUMBERS, DepthStop, ProgramError, ProgramStop, SizeStop, as_index, check_nesting, range_length,
                     type_name)

__all__ = ["walk", "Outcome", "Stop", "HostStop"]

KEY_TYPES = (str, int, float, bool)
SEQUENCES = (str, list, tuple)


class HostStop(Exception):
    """Raised by a call function when the host answers a request with a stop."""

    def __init__(self, reason, message):
        super().__init__(message)
        self.reason, self.message = reason, message


@dataclasses.dataclass(frozen=True)
class Stop:
    reason: str
    line: int | None
    message: str


@dataclasses.dataclass
class Outcome:
    output: str
    stopped: Stop
    calls: list


def walk(checked, call_tool, bounds=DEFAULTS, host_call=None, peak_resident=None):
    """Walk a checked program. call_tool(server, tool, arguments, line) returns the answer dict of values.answer;
    host_call(name, arguments, line) returns a plain value; either may raise HostStop. peak_resident() returns the bytes the
    process holds at its peak, read at every size check where no limit of the address space stands."""
    return _Walker(checked, call_tool, host_call, bounds, peak_resident).run()


class _Return(Exception):
    def __init__(self, value):
        self.value = value


class _Break(Exception):
    pass


class _Continue(Exception):
    pass


class _Frame:
    def __init__(self, parent=None):
        self.names, self.parent = {}, parent

    def get(self, name):
        frame = self
        while frame is not None:
            if name in frame.names:
                return frame.names[name]
            frame = frame.parent
        raise ProgramError(f"the name {name} has no value yet. Assign it before this line.")

    def has(self, name):
        frame = self
        while frame is not None:
            if name in frame.names:
                return True
            frame = frame.parent
        return False


class _Walker(Library):
    def __init__(self, checked, call_tool, host_call, bounds, peak_resident):
        self.checked, self.call_tool, self.host_call, self.bounds = checked, call_tool, host_call, bounds
        self.peak_resident = peak_resident
        self.functions = checked.functions
        self.kept = set(checked.functions) - {f.name for f in checked.defined}
        self.tools = {site.server for site in checked.call_sites if site.kind == "tool"}
        self.chunks = []
        self.calls, self.last_receipt = [], None
        self.function_stack = []
        self.host_names = {site.name for site in checked.call_sites if site.kind == "host"}
        self.line = 1

    def run(self):
        try:
            self.block(self.checked.tree.body, _Frame())
            stopped = Stop("finished", None, "the program ran to its end.")
        except ProgramStop as stop:
            where = f"line {stop.line}" if stop.line else "line 1"
            if getattr(stop, "function", None):
                where += f" of kept function {stop.function}"
            message = f"{where}: {stop.message}"
            stopped = Stop(stop.reason, stop.line, message)
        return Outcome("".join(self.chunks), stopped, self.calls)

    # sizes

    def check_deep(self, *values):
        for value in values:
            if isinstance(value, (list, tuple, dict)):
                check_nesting(value)

    def check_result(self, value):
        """A value an operation has built, whose size could not be known before."""
        if isinstance(value, (str, list, tuple, dict)):
            self.check_count(len(value), "a string" if isinstance(value, str) else f"a {type(value).__name__}", built=True)
        return value

    def check_count(self, count, kind, built=False):
        if kind == "a string":
            self.check_bytes(character_bytes(count), f"{kind} of {count:,} characters", built=built)
        else:
            self.check_bytes(element_bytes(count), f"{kind} of {count:,} items", built=built)

    def check_int(self, value):
        if isinstance(value, int):
            self.check_bits(value.bit_length(), built=True)
        return value

    def check_bits(self, bits, slack=0, built=False):
        """An integer of about ``bits`` bits, where the estimate may exceed the result by ``slack`` bits."""
        self.check_bytes(integer_bytes(bits - slack), f"an integer of about {int(bits):,} bits",
                         "Work with smaller numbers or floats.", built)

    def check_bytes(self, size, what, advice="Build smaller values or read fewer rows.", built=False):
        """Refuse a build whose bytes, beside the peak resident size of the worker where that is read, exceed the guard. A value
        already built is part of that peak, so its own bytes and the peak are each compared with the guard."""
        held = self.peak_resident() if self.peak_resident else 0
        total = max(size, held) if built else size + held
        if total > self.bounds.worker_memory_bytes:
            beside = f", and the worker holds {held:,} bytes at its peak" if held else ""
            raise SizeStop(f"{what} takes about {int(size):,} bytes{beside}, above the {self.bounds.worker_memory_bytes:,} "
                           f"bytes the worker may hold. {advice}")

    # statements

    def block(self, statements, frame):
        for node in statements:
            self.statement(node, frame)

    def statement(self, node, frame):
        try:
            self.line = node.lineno
            self.execute(node, frame)
        except (_Return, _Break, _Continue):
            raise
        except ProgramStop as stop:
            self.place(stop, node)
            raise
        except (TypeError, ValueError, ZeroDivisionError, IndexError, KeyError, OverflowError) as error:
            stop = ProgramError(f"{type(error).__name__}: {error}")
            self.place(stop, node)
            raise stop from None
        except RecursionError:
            stop = DepthStop("the program or a value it walks is nested deeper than the interpreter allows. Split the "
                             "expression or build flatter values.")
            self.place(stop, node)
            raise stop from None
        except MemoryError:
            stop = SizeStop("the program ran out of memory. Hold fewer or smaller values.")
            self.place(stop, node)
            raise stop from None

    def place(self, stop, node):
        if stop.line is None:
            stop.line = node.lineno
            current = self.function_stack[-1] if self.function_stack else None
            stop.function = current if current in self.kept else None

    def execute(self, node, frame):
        if isinstance(node, ast.Expr):
            self.value(node.value, frame)
        elif isinstance(node, ast.Assign):
            value = self.value(node.value, frame)
            for target in node.targets:
                self.assign(target, value, frame)
        elif isinstance(node, ast.AugAssign):
            self.augmented(node, frame)
        elif isinstance(node, ast.If):
            branch = node.body if self.truth(self.value(node.test, frame)) else node.orelse
            self.block(branch, frame)
        elif isinstance(node, ast.For):
            self.loop(node, frame)
        elif isinstance(node, ast.Return):
            raise _Return(None if node.value is None else self.value(node.value, frame))
        elif isinstance(node, ast.Break):
            raise _Break()
        elif isinstance(node, ast.Continue):
            raise _Continue()
        elif isinstance(node, (ast.Pass, ast.FunctionDef)):
            pass
        else:
            raise ProgramError(f"{type(node).__name__} cannot run.")

    def loop(self, node, frame):
        iterable = self.value(node.iter, frame)
        for item in self.iterate(iterable):
            self.assign(node.target, item, frame)
            try:
                self.block(node.body, frame)
            except _Break:
                break
            except _Continue:
                continue

    def iterate(self, iterable):
        """Lists are walked live, as Python does, so a loop that grows its list stops on size; a range yields its numbers
        one by one."""
        if isinstance(iterable, list):
            index = 0
            while index < len(iterable):
                yield iterable[index]
                index += 1
        elif isinstance(iterable, (tuple, str, range)):
            yield from iterable
        elif isinstance(iterable, dict):
            yield from list(iterable)
        else:
            raise ProgramError(f"cannot loop over {type_name(iterable)}. Loop over a list, tuple, dict, string or range.")

    def items(self, iterable):
        if isinstance(iterable, range):
            self.check_count(range_length(iterable), "a list")
            return list(iterable)
        if isinstance(iterable, (list, tuple, dict, str)):
            return list(iterable)
        raise ProgramError(f"expected a list, tuple, dict, string or range, not {type_name(iterable)}.")

    def assign(self, target, value, frame):
        if isinstance(target, ast.Name):
            frame.names[target.id] = value
        elif isinstance(target, (ast.Tuple, ast.List)):
            if not isinstance(value, (list, tuple, str, range)):
                raise ProgramError(f"cannot unpack {type_name(value)} into names.")
            if len(value) != len(target.elts):
                raise ProgramError(f"cannot unpack {len(value)} values into {len(target.elts)} names.")
            for element, item in zip(target.elts, value):
                self.assign(element, item, frame)
        elif isinstance(target, ast.Subscript):
            container = self.value(target.value, frame)
            if isinstance(target.slice, ast.Slice):
                self.assign_slice(container, target.slice, value, frame)
            else:
                self.set_item(container, self.value(target.slice, frame), value)
        else:
            raise ProgramError("cannot assign there.")

    def set_item(self, container, key, value):
        if isinstance(container, list):
            container[as_index(key)] = value
        elif isinstance(container, dict):
            self.check_key(key)
            if key not in container:
                self.check_count(len(container) + 1, "a dict")
            container[key] = value
        else:
            raise ProgramError(f"cannot assign an item of {type_name(container)}.")

    def assign_slice(self, container, part, value, frame):
        if not isinstance(container, list):
            raise ProgramError(f"cannot assign a slice of {type_name(container)}.")
        new = self.items(value)
        piece = self.slice_object(part, frame)
        removed = len(range(*piece.indices(len(container))))
        self.check_count(len(container) - removed + len(new), "a list")
        container[piece] = new

    def augmented(self, node, frame):
        target = node.target
        right = self.value(node.value, frame)
        if isinstance(target, ast.Name):
            current = frame.get(target.id)
            if isinstance(current, list) and isinstance(node.op, ast.Add):
                self.extend(current, right)  # in place, as Python's += on a list
            else:
                frame.names[target.id] = self.operate(node.op, current, right)
        else:
            container = self.value(target.value, frame)
            key = self.value(target.slice, frame)
            current = self.get_item(container, key, target.value)
            self.set_item(container, key, self.operate(node.op, current, right))

    # expressions

    def value(self, node, frame):
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            return frame.get(node.id)
        if isinstance(node, ast.BinOp):
            return self.operate(node.op, self.value(node.left, frame), self.value(node.right, frame))
        if isinstance(node, ast.UnaryOp):
            return self.unary(node.op, self.value(node.operand, frame))
        if isinstance(node, ast.BoolOp):
            return self.boolean(node, frame)
        if isinstance(node, ast.Compare):
            return self.compare(node, frame)
        if isinstance(node, ast.IfExp):
            return self.value(node.body if self.truth(self.value(node.test, frame)) else node.orelse, frame)
        if isinstance(node, ast.Call):
            return self.call(node, frame)
        if isinstance(node, (ast.List, ast.Tuple)):
            self.check_count(len(node.elts), "a list")
            values = [self.value(element, frame) for element in node.elts]
            return values if isinstance(node, ast.List) else tuple(values)
        if isinstance(node, ast.Dict):
            result = {}
            for key_node, value_node in zip(node.keys, node.values):
                key = self.value(key_node, frame)
                self.check_key(key)
                result[key] = self.value(value_node, frame)
            return self.check_result(result)
        if isinstance(node, (ast.ListComp, ast.GeneratorExp)):
            return self.comprehension(node, frame)
        if isinstance(node, ast.DictComp):
            return self.comprehension(node, frame)
        if isinstance(node, ast.Subscript):
            container = self.value(node.value, frame)
            if isinstance(node.slice, ast.Slice):
                return self.get_slice(container, node.slice, frame)
            return self.get_item(container, self.value(node.slice, frame), node.value)
        if isinstance(node, ast.JoinedStr):
            return self.formatted_string(node, frame)
        raise ProgramError(f"{type(node).__name__} cannot be evaluated.")

    def truth(self, value):
        return bool(value)

    def boolean(self, node, frame):
        is_and = isinstance(node.op, ast.And)
        result = None
        for part in node.values:
            result = self.value(part, frame)
            if self.truth(result) != is_and:
                return result
        return result

    def unary(self, op, operand):
        if isinstance(op, ast.Not):
            return not self.truth(operand)
        if not isinstance(operand, NUMBERS):
            raise ProgramError(f"cannot apply a sign to {type_name(operand)}.")
        if isinstance(op, ast.USub):
            return -operand
        if isinstance(op, ast.UAdd):
            return +operand
        if isinstance(operand, float):
            raise ProgramError("~ works on integers only.")
        return ~operand

    def operate(self, op, left, right):
        if isinstance(op, ast.Mod) and isinstance(left, str):
            raise ProgramError("% formatting is not allowed. Use an f-string, as f'{x:.2f}'.")
        if isinstance(op, ast.Add) and isinstance(left, SEQUENCES) and type(left) is type(right):
            kind = "a string" if isinstance(left, str) else f"a {type(left).__name__}"
            self.check_count(len(left) + len(right), kind)
            return self.check_result(left + right)
        if isinstance(op, ast.Mult) and (isinstance(left, SEQUENCES) or isinstance(right, SEQUENCES)):
            return self.repeat(left, right)
        if not (isinstance(left, NUMBERS) and isinstance(right, NUMBERS)):
            raise ProgramError(f"cannot apply {_operator(op)} to {type_name(left)} and {type_name(right)}.")
        self.check_growth(op, left, right)
        return self.check_int(_ARITHMETIC[type(op)](left, right))

    def repeat(self, left, right):
        sequence, count = (left, right) if isinstance(left, SEQUENCES) else (right, left)
        if not isinstance(count, int):
            raise ProgramError(f"cannot repeat {type_name(sequence)} {type_name(count)} times.")
        kind = "a string" if isinstance(sequence, str) else f"a {type(sequence).__name__}"
        self.check_count(len(sequence) * max(count, 0), kind)
        return self.check_result(sequence * count)

    def check_growth(self, op, left, right):
        """Integer results whose bytes would exceed the guard are refused before they are computed."""
        if isinstance(left, float) or isinstance(right, float):
            return
        if isinstance(op, ast.Mult):
            bits = left.bit_length() + right.bit_length()
        elif isinstance(op, ast.Pow):
            bits = right * math.log2(abs(left)) if abs(left) > 1 and right > 0 else 0
        elif isinstance(op, ast.LShift):
            bits = left.bit_length() + right if right > 0 and left else 0
        else:
            return
        if bits:
            self.check_bits(bits, slack=1)

    def compare(self, node, frame):
        left = self.value(node.left, frame)
        for op, right_node in zip(node.ops, node.comparators):
            right = self.value(right_node, frame)
            if isinstance(op, (ast.Is, ast.IsNot)):
                result = (left is right) if isinstance(op, ast.Is) else (left is not right)
            else:
                self.check_deep(left, right)
                if isinstance(op, (ast.In, ast.NotIn)):
                    if not isinstance(right, (str, list, tuple, dict, range)):
                        raise ProgramError(f"in needs a list, tuple, dict, string or range on its right, not "
                                           f"{type_name(right)}.")
                    if isinstance(right, dict):
                        self.check_key(left)
                result = _COMPARE[type(op)](left, right)
            if not result:
                return False
            left = right
        return True

    def get_item(self, container, key, container_node):
        if isinstance(container, dict):
            if isinstance(key, (list, dict)):
                raise ProgramError(f"a dict key must be a string or a number, not {type_name(key)}.")
            if key not in container:
                shown = ", ".join(str(k) for k in list(container)[:10]) or "none"
                name = container_node.id if isinstance(container_node, ast.Name) else "the dict"
                raise ProgramError(f"KeyError {key!r:.60} on a dict with keys {shown:.200}. Use {name}.get({key!r:.60}).")
            return container[key]
        if isinstance(container, (list, tuple, str, range)):
            index = as_index(key)
            length = range_length(container) if isinstance(container, range) else len(container)
            if not -length <= index < length:
                raise ProgramError(f"index {index} is out of range for {type_name(container)} of {length} items.")
            return container[index]
        raise ProgramError(f"cannot take an item of {type_name(container)}.")

    def slice_object(self, part, frame):
        bounds = [None if p is None else self.value(p, frame) for p in (part.lower, part.upper, part.step)]
        for bound in bounds:
            if bound is not None and not isinstance(bound, int):
                raise ProgramError("slice bounds must be integers.")
        if bounds[2] == 0:
            raise ProgramError("a slice step cannot be zero.")
        return slice(*bounds)

    def get_slice(self, container, part, frame):
        if not isinstance(container, (list, tuple, str, range)):
            raise ProgramError(f"cannot slice {type_name(container)}.")
        piece = self.slice_object(part, frame)
        return self.check_result(container[piece])

    def comprehension(self, node, frame):
        inner = _Frame(frame)
        is_dict = isinstance(node, ast.DictComp)
        result = {} if is_dict else []
        self.generate(node, node.generators, 0, inner, result, is_dict)
        return result

    def generate(self, node, generators, depth, frame, result, is_dict):
        generator = generators[depth]
        for item in self.iterate(self.value(generator.iter, frame)):
            self.assign(generator.target, item, frame)
            if not all(self.truth(self.value(condition, frame)) for condition in generator.ifs):
                continue
            if depth + 1 < len(generators):
                self.generate(node, generators, depth + 1, frame, result, is_dict)
            elif is_dict:
                key = self.value(node.key, frame)
                self.check_key(key)
                if key not in result:
                    self.check_count(len(result) + 1, "a dict")
                result[key] = self.value(node.value, frame)
            else:
                self.check_count(len(result) + 1, "a list")
                result.append(self.value(node.elt, frame))

    def formatted_string(self, node, frame):
        parts = []
        for part in node.values:
            if isinstance(part, ast.Constant):
                parts.append(part.value)
                continue
            value = self.value(part.value, frame)
            if part.conversion in (ord("r"), ord("a")):
                value = self.to_repr(value)
            elif part.conversion == ord("s"):
                value = self.to_text(value)
            spec = "".join(p.value for p in part.format_spec.values) if part.format_spec else ""
            self.check_deep(value)
            parts.append(self.check_result(format(value, spec)))
        total = sum(len(p) for p in parts)
        self.check_count(total, "a string")
        return self.check_result("".join(parts))

    def to_text(self, value):
        self.check_deep(value)
        return self.check_result(str(value))

    def to_repr(self, value):
        self.check_deep(value)
        return self.check_result(repr(value))

    def check_key(self, key):
        if type(key) not in KEY_TYPES:
            raise ProgramError(f"a dict key must be a string or a number, not {type_name(key)}. Use a string key such as "
                               "f'{a}|{b}'.")

    # calls

    def call(self, node, frame):
        function = node.func
        if isinstance(function, ast.Attribute):
            base = function.value
            if isinstance(base, ast.Name) and base.id in self.tools and not frame.has(base.id):
                return self.tool(base.id, function.attr, self.keywords(node, frame))
            receiver = self.value(base, frame)
            return self.method(receiver, function.attr, node, frame)
        name = function.id
        if name in self.functions:
            args = [self.argument(a, frame) for a in node.args]
            return self.call_function(name, args, self.keywords(node, frame))
        if name in self.host_names:
            return self.host(name, self.keywords(node, frame))
        return self.builtin(name, node, frame)

    def argument(self, node, frame):
        if isinstance(node, ast.GeneratorExp):
            return self.comprehension(node, frame)  # evaluated at once into a list
        return self.value(node, frame)

    def keywords(self, node, frame):
        return {item.arg: self.value(item.value, frame) for item in node.keywords if item.arg != "key"}

    def key_function(self, node):
        for item in node.keywords:
            if item.arg == "key":
                name = item.value.id
                return lambda value: self.call_function(name, [value], {})
        return None

    def call_function(self, name, args, kwargs):
        definition = self.functions[name]
        params = [a.arg for a in definition.args.args]
        defaults = [ast.literal_eval(d) for d in definition.args.defaults]
        if len(args) > len(params):
            raise ProgramError(f"{name} takes {len(params)} arguments but {len(args)} were given.")
        frame = _Frame()
        for param, value in zip(params, args):
            frame.names[param] = value
        for key, value in kwargs.items():
            if key not in params:
                raise ProgramError(f"{name} has no parameter {key}.")
            if key in frame.names:
                raise ProgramError(f"{name} got {key} twice.")
            frame.names[key] = value
        first_default = len(params) - len(defaults)
        for index, param in enumerate(params):
            if param not in frame.names:
                if index < first_default:
                    raise ProgramError(f"{name} needs the argument {param}.")
                frame.names[param] = defaults[index - first_default]
        self.function_stack.append(name)
        try:
            self.block(definition.body, frame)
        except _Return as returned:
            return returned.value
        finally:
            self.function_stack.pop()
        return None

    def json_arguments(self, arguments, shown):
        self.check_deep(arguments)
        try:
            text = json.dumps(arguments, allow_nan=False)
        except (TypeError, ValueError) as error:
            raise ProgramError(f"the arguments of {shown} are not JSON ({error}).") from None
        return json.loads(text)

    def tool(self, server, tool, arguments):
        shown = f"{server}.{tool}"
        arguments = self.json_arguments(arguments, shown)
        self.calls.append({"server": server, "tool": tool, "arguments": arguments, "line": self.current_line()})
        try:
            got = self.call_tool(server, tool, arguments, self.line)
        except HostStop as stop:
            raise ProgramStop(stop.reason, stop.message) from None
        return self.received(got, shown)

    def received(self, got, shown):
        self.last_receipt = got.get("receipt")
        value = got.get("value")
        if got.get("is_error"):
            text = value if isinstance(value, str) else json.dumps(value)
            raise ProgramStop("tool_error", f"{shown} refused the call: {text}")
        self.check_deep(value)
        return value

    def host(self, name, arguments):
        arguments = self.json_arguments(arguments, name)
        self.calls.append({"host": name, "arguments": arguments, "line": self.current_line()})
        if self.host_call is None:
            raise ProgramError(f"{name} has no host to answer it.")
        try:
            value = self.host_call(name, arguments, self.line)
        except HostStop as stop:
            raise ProgramStop(stop.reason, stop.message) from None
        self.check_deep(value)
        return value

    def current_line(self):
        return self.line


def _operator(op):
    return {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.FloorDiv: "//", ast.Mod: "%", ast.Pow: "**",
            ast.LShift: "<<", ast.RShift: ">>", ast.BitAnd: "&", ast.BitOr: "|", ast.BitXor: "^"}[type(op)]


_ARITHMETIC = {
    ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b,
    ast.FloorDiv: lambda a, b: a // b, ast.Mod: lambda a, b: a % b, ast.Pow: lambda a, b: a ** b,
    ast.LShift: lambda a, b: a << b, ast.RShift: lambda a, b: a >> b, ast.BitAnd: lambda a, b: _ints(a) & b,
    ast.BitOr: lambda a, b: _ints(a) | b, ast.BitXor: lambda a, b: _ints(a) ^ b,
}


def _ints(value):
    if isinstance(value, float):
        raise ProgramError("bit operators work on integers only.")
    return value


_COMPARE = {
    ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b, ast.Lt: lambda a, b: a < b, ast.LtE: lambda a, b: a <= b,
    ast.Gt: lambda a, b: a > b, ast.GtE: lambda a, b: a >= b, ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}
