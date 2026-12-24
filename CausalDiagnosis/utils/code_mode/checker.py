"""The static check of a program: allow lists, names and their roles, offered tools, the call graph and the caps, before anything
runs. A refusal is one line that names the line and says what to write instead, so a small model can repair its program. A
program nested past what the interpreter's recursion allows, in the parse or in this check, is refused with the reason depth."""
import ast
import dataclasses
import keyword
import re
import warnings

from .bounds import DEFAULTS, character_bytes
from .language import ALLOWED_NODES, BUILTINS, CONSTANT_TYPES, KEY_FUNCTIONS, TYPE_NAMES, UNAVAILABLE, ALL_METHODS, RESERVED
from .values import ProgramRefused

__all__ = ["check", "CheckedProgram", "CallSite", "FunctionSource", "ProgramRefused"]

PROGRAM_FILE = "<program>"  # the file name ast.parse gives the worker's audit hook to recognize
KEPT_FILE = "<kept function>"

NODE_NAMES = {
    ast.While: "while loops are not allowed. Use for i in range(n) with a bound and break.",
    ast.Import: "import is not allowed. Everything the program may use is already there.",
    ast.ImportFrom: "import is not allowed. Everything the program may use is already there.",
    ast.Lambda: "lambda is not allowed. Define a function with def at the top level and pass its name as key=.",
    ast.GeneratorExp: "a generator can only be the one argument of a call. Use a list comprehension.",
    ast.Set: "sets are not allowed. Use a dict or a list.",
    ast.SetComp: "sets are not allowed. Use a dict or a list comprehension.",
    ast.Starred: "* in calls and assignments is not allowed. Pass the values one by one.",
    ast.Return: "return is not allowed outside a function.",
}


@dataclasses.dataclass(frozen=True)
class CallSite:
    kind: str  # "tool" or "host"
    server: str | None
    name: str  # the tool or the host function
    line: int
    function: str | None  # the program function that holds the call, or None at the top level
    literal_arguments: dict


@dataclasses.dataclass(frozen=True)
class FunctionSource:
    """A function of a program as a host keeps it for later programs of the episode: checked source text, never an object."""
    name: str
    params: tuple
    source: str
    call_sites: tuple
    calls_functions: tuple

    def as_json(self):
        return {"name": self.name, "source": self.source}


@dataclasses.dataclass(frozen=True)
class CheckedProgram:
    tree: ast.Module
    functions: dict  # name -> ast.FunctionDef, kept ones included
    call_sites: tuple
    defined: tuple  # FunctionSource of every def of this program


def check(code, tools, functions=(), host=None, bounds=DEFAULTS):
    """The checked program, or ProgramRefused. ``tools`` is {server: {tool: input schema}}, ``host`` {name: schema} of host
    functions, ``functions`` the kept FunctionSource (or {"name", "source"}) of earlier programs."""
    host = dict(host or {})
    _check_host_names(tools, host)
    tree = _parse(code, PROGRAM_FILE)
    own = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    kept = {}
    for kept_function in functions:
        name, source = _name_and_source(kept_function)
        if name not in own:
            kept[name] = _parse_kept(name, source)
    every = {**kept, **own}
    sites, edges = [], {}
    for name, node in kept.items():
        scope = _Scope(tools, host, every, assigned=set(), function=name)
        try:
            _Checker(scope, bounds, sites, edges).function(node)
        except ProgramRefused as refused:
            raise ProgramRefused(refused.line, str(refused).split(": ", 1)[1], function=name, reason=refused.reason) from None
    module_scope = _Scope(tools, host, every, assigned=_assigned_names(tree.body), function=None)
    _Checker(module_scope, bounds, sites, edges).module(tree)
    _refuse_cycles(every, edges)
    sites.sort(key=lambda site: (site.function is not None and site.function in kept, site.line))
    defined = tuple(_function_source(code, node, [s for s in sites if s.function == name], edges.get(name, set()))
                    for name, node in own.items())
    return CheckedProgram(tree, every, tuple(sites), defined)


def _check_host_names(tools, host):
    for name in host:
        if not name.isidentifier() or keyword.iskeyword(name) or name in RESERVED or name in tools or name.startswith("_"):
            raise ValueError(f"the host function name {name!r} collides with the language or a server")


def _name_and_source(kept):
    if isinstance(kept, FunctionSource):
        return kept.name, kept.source
    return kept["name"], kept["source"]


def _parse(code, filename):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # a model's odd literal is the checker's business, not the host's stderr
            return ast.parse(code, filename)
    except SyntaxError as error:
        raise ProgramRefused(error.lineno or 1, f"the program does not parse ({error.msg}). Fix the syntax.") from None
    except ValueError as error:
        raise ProgramRefused(1, f"the program does not parse ({type(error).__name__}): it holds a null byte.") from None
    except (RecursionError, MemoryError) as error:
        raise ProgramRefused(1, f"the program does not parse ({type(error).__name__}): it is nested too deep for the "
                                "interpreter. Split the expression into several assignments.", reason="depth") from None


def _parse_kept(name, source):
    try:
        tree = _parse(source, KEPT_FILE)
    except ProgramRefused as refused:
        raise ProgramRefused(refused.line, str(refused).split(": ", 1)[1], function=name, reason=refused.reason) from None
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef) or tree.body[0].name != name:
        raise ProgramRefused(1, "a kept function must be exactly one def of its name.", function=name)
    return tree.body[0]


def _assigned_names(statements):
    """Every name a block assigns, its comprehensions and loops included, without entering function bodies."""
    names, stack = set(), list(statements)
    while stack:
        node = stack.pop()
        if isinstance(node, ast.FunctionDef):
            continue
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        stack.extend(ast.iter_child_nodes(node))
    return names


class _Scope:
    def __init__(self, tools, host, functions, assigned, function):
        self.tools, self.host, self.functions, self.assigned, self.function = tools, host, functions, assigned, function
        self.module_assigned = None

    def role(self, name):
        """What a name is: a value, a builtin, a type, a server, a host function, a program function, or None."""
        if name in self.assigned:
            return "value"
        if name in BUILTINS:
            return "builtin"
        if name in TYPE_NAMES:
            return "builtin"
        if name in self.host:
            return "host"
        if name in self.functions:
            return "function"
        if name in self.tools and attribute_server(name, self):
            return "server"
        return None


def attribute_server(name, scope):
    """A server is reached as server.tool only when its name is a free identifier; otherwise through call() only."""
    return (name.isidentifier() and not keyword.iskeyword(name) and name not in RESERVED and name not in scope.host
            and name not in scope.functions and not name.startswith("_"))


class _Checker:
    def __init__(self, scope, bounds, sites, edges):
        self.scope, self.bounds, self.sites, self.edges = scope, bounds, sites, edges

    def refuse(self, node, message):
        raise ProgramRefused(getattr(node, "lineno", 1), message)

    # statements

    def module(self, tree):
        for node in tree.body:
            if isinstance(node, ast.FunctionDef):
                continue  # checked in its own scope below
            self.statement(node, top=True)
        for node in tree.body:
            if isinstance(node, ast.FunctionDef):
                local = _Scope(self.scope.tools, self.scope.host, self.scope.functions, set(), node.name)
                local.module_assigned = self.scope.assigned
                _Checker(local, self.bounds, self.sites, self.edges).function(node)

    def function(self, node):
        args = node.args
        if args.vararg or args.kwarg or args.kwonlyargs or args.posonlyargs:
            self.refuse(node, "*args, **kwargs and keyword-only parameters are not allowed. List the parameters by name.")
        if node.decorator_list:
            self.refuse(node, "decorators are not allowed.")
        if node.returns is not None:
            self.annotation(node.returns)
        params = [a.arg for a in args.args]
        for a in args.args:
            self.binding(a, a.arg)
            if a.annotation is not None:
                self.annotation(a.annotation)
        for default in args.defaults:
            if not _is_literal(default):
                self.refuse(default, "a default value must be a constant, as limit=10.")
        self.scope.assigned = set(params) | _assigned_names(node.body)
        for statement in node.body:
            self.statement(statement, top=False)

    def annotation(self, node):
        for part in ast.walk(node):
            if not isinstance(part, (ast.Name, ast.Subscript, ast.Constant, ast.Tuple, ast.BinOp, ast.BitOr, ast.Load)):
                self.refuse(node, "an annotation may hold only type names, as list[dict].")

    def statement(self, node, top):
        """One statement, refused with the reason depth when the recursion of this check runs past the interpreter's limit."""
        try:
            self.checked_statement(node, top)
        except RecursionError:
            raise ProgramRefused(node.lineno, "the program is nested too deep for the interpreter. Split the expression into "
                                              "several assignments.", reason="depth") from None

    def checked_statement(self, node, top):
        self.allowed(node)
        if isinstance(node, ast.FunctionDef):
            self.refuse(node, "def is allowed at the top level only, not inside if, for or another def.")
        if isinstance(node, ast.Return):
            if self.scope.function is None:
                self.refuse(node, NODE_NAMES[ast.Return])
            if node.value is not None:
                self.expression(node.value)
        elif isinstance(node, ast.Expr):
            self.expression(node.value)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                self.target(target)
            self.expression(node.value)
        elif isinstance(node, ast.AugAssign):
            if not isinstance(node.target, (ast.Name, ast.Subscript)):
                self.refuse(node, "+= and its kind assign to a name or an item only.")
            self.target(node.target)
            self.expression(node.value)
        elif isinstance(node, ast.If):
            self.expression(node.test)
            for child in node.body + node.orelse:
                self.statement(child, top)
        elif isinstance(node, ast.For):
            if node.orelse:
                self.refuse(node, "for ... else is not allowed. Use a flag variable.")
            self.loop_target(node.target)
            self.expression(node.iter)
            for child in node.body:
                self.statement(child, top)

    def allowed(self, node):
        if not isinstance(node, ALLOWED_NODES):
            self.refuse(node, NODE_NAMES.get(type(node), f"{_kind(node)} is not allowed."))

    def target(self, node):
        self.allowed(node)
        if isinstance(node, ast.Name):
            self.binding(node, node.id)
        elif isinstance(node, (ast.Tuple, ast.List)):
            for element in node.elts:
                self.target(element)
        elif isinstance(node, ast.Subscript):
            self.expression(node.value)
            self.expression(node.slice)
        elif isinstance(node, ast.Attribute):
            self.refuse(node, "attributes cannot be assigned. Use a dict and assign an item, as d['x'] = 1.")
        else:
            self.refuse(node, f"cannot assign to {_kind(node)}.")

    def loop_target(self, node):
        self.allowed(node)
        if isinstance(node, ast.Name):
            self.binding(node, node.id)
        elif isinstance(node, ast.Tuple):
            for element in node.elts:
                self.loop_target(element)
        else:
            self.refuse(node, "a loop variable must be a name or a tuple of names, as for i, row in enumerate(rows).")

    def binding(self, node, name):
        if name.startswith("_"):
            self.refuse(node, "names that begin with an underscore are not allowed. Choose another name.")
        if name in RESERVED or name in self.scope.host or name in self.scope.functions or name in self.scope.tools:
            self.refuse(node, f"{name} is a name of the language, a server or a function and cannot be assigned. "
                              "Choose another name.")

    # expressions

    def expression(self, node):
        self.allowed(node)
        if isinstance(node, ast.Constant):
            if not isinstance(node.value, CONSTANT_TYPES):
                self.refuse(node, f"the constant {node.value!r} is not allowed. Use None, a bool, a number or a string.")
        elif isinstance(node, ast.Name):
            self.name_value(node)
        elif isinstance(node, ast.Attribute):
            self.refuse(node, "attributes are not values. Call a method, as row.get('x'), or a tool, as server.tool(...).")
        elif isinstance(node, ast.Call):
            self.call(node)
        elif isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Mod) and _is_text_literal(node.left):
                self.refuse(node, "% formatting is not allowed. Use an f-string, as f'{x:.2f}'.")
            self.expression(node.left)
            self.expression(node.right)
        elif isinstance(node, ast.UnaryOp):
            self.expression(node.operand)
        elif isinstance(node, ast.BoolOp):
            for value in node.values:
                self.expression(value)
        elif isinstance(node, ast.Compare):
            for op, right in zip(node.ops, node.comparators):
                if isinstance(op, (ast.Is, ast.IsNot)) and not _is_none(right):
                    self.refuse(node, "is compares with None only. Use == for values.")
            self.expression(node.left)
            for right in node.comparators:
                self.expression(right)
        elif isinstance(node, ast.IfExp):
            for part in (node.test, node.body, node.orelse):
                self.expression(part)
        elif isinstance(node, (ast.List, ast.Tuple)):
            for element in node.elts:
                self.expression(element)
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if key is None:
                    self.refuse(node, "** in a dict is not allowed. Use d.update(other).")
                self.expression(key)
                self.expression(value)
        elif isinstance(node, ast.GeneratorExp):
            self.refuse(node, NODE_NAMES[ast.GeneratorExp])
        elif isinstance(node, (ast.ListComp, ast.DictComp)):
            self.comprehension(node)
        elif isinstance(node, ast.Subscript):
            self.expression(node.value)
            self.expression(node.slice)
        elif isinstance(node, ast.Slice):
            for part in (node.lower, node.upper, node.step):
                if part is not None:
                    self.expression(part)
        elif isinstance(node, ast.JoinedStr):
            for part in node.values:
                if isinstance(part, ast.FormattedValue):
                    self.formatted(part)
                else:
                    self.expression(part)
        elif isinstance(node, ast.FormattedValue):
            self.formatted(node)
        else:
            self.refuse(node, f"{_kind(node)} is not allowed here.")

    def comprehension(self, node):
        for generator in node.generators:
            self.allowed(generator)
            if generator.is_async:
                self.refuse(node, "async comprehensions are not allowed.")
            self.loop_target(generator.target)
            self.expression(generator.iter)
            for condition in generator.ifs:
                self.expression(condition)
        if isinstance(node, ast.DictComp):
            self.expression(node.key)
            self.expression(node.value)
        else:
            self.expression(node.elt)

    def formatted(self, node):
        self.expression(node.value)
        spec = node.format_spec
        if spec is None:
            return
        if not all(isinstance(part, ast.Constant) for part in spec.values):
            self.refuse(node, "a format spec must be constant, as f'{x:.2f}'.")
        text = "".join(part.value for part in spec.values)
        widest = max((int(digits) for digits in re.findall(r"\d+", text)), default=0)
        if character_bytes(widest) > self.bounds.worker_memory_bytes:
            self.refuse(node, f"format width {widest} builds a string of {character_bytes(widest):,} bytes, above the "
                              f"{self.bounds.worker_memory_bytes:,} bytes the worker may hold.")

    def name_value(self, node):
        """A name read as a value, not called."""
        name = node.id
        if name.startswith("_"):
            self.refuse(node, "names that begin with an underscore are not allowed.")
        role = self.scope.role(name)
        if role == "value":
            return
        if role == "server":
            self.refuse(node, f"{name} is a server, not a value. Call one of its tools, as {name}.tool(...).")
        if role in ("builtin", "host", "function"):
            self.refuse(node, f"{name} can only be called, as {name}(...).")
        self.unknown_name(node, name)

    def unknown_name(self, node, name):
        if self.scope.function is not None and self.scope.module_assigned and name in self.scope.module_assigned:
            self.refuse(node, f"function {self.scope.function} reads the module variable {name}. Pass it as a parameter.")
        if name in UNAVAILABLE:
            self.refuse(node, f"{name} is not available. {UNAVAILABLE[name]}")
        servers = ", ".join(self.scope.tools)
        self.refuse(node, f"the name {name} is never assigned. Assign it first, or use one of the servers: {servers}.")

    def call(self, node):
        function = node.func
        if isinstance(function, ast.Name):
            self.call_name(node, function.id)
        elif isinstance(function, ast.Attribute):
            self.call_attribute(node, function)
        else:
            self.refuse(node, "only names, methods and tools can be called.")

    def plain_arguments(self, node, allow_generator):
        for index, argument in enumerate(node.args):
            if isinstance(argument, ast.GeneratorExp):
                if not (allow_generator and len(node.args) == 1 and index == 0):
                    self.refuse(argument, NODE_NAMES[ast.GeneratorExp])
                self.comprehension(argument)
            else:
                self.expression(argument)
        for item in node.keywords:
            if item.arg is None:
                self.refuse(node, "** in a call is not allowed. Pass the arguments by name.")
            if item.arg != "key":  # key= was checked by key_argument
                self.expression(item.value)

    def call_name(self, node, name):
        role = self.scope.role(name)
        if name.startswith("_"):
            self.refuse(node, "names that begin with an underscore are not allowed.")
        if role == "value":
            self.refuse(node, f"{name} is a value, not a function.")
        if role is None:
            self.unknown_name(node, name)
        if role == "server":
            self.refuse(node, f"{name} is a server. Call one of its tools, as {name}.tool(...).")
        if role == "host":
            self.keyword_only(node, name)
            self.host_site(node, name)
            return
        if role == "function":
            self.plain_arguments(node, allow_generator=True)
            self.edge(name)
            return
        if name == "call":
            self.call_builtin(node)
            return
        if name == "isinstance":
            self.isinstance(node)
            return
        if name == "receipt" and (node.args or node.keywords):
            self.refuse(node, "receipt() takes no arguments.")
        self.key_argument(node, name)
        self.plain_arguments(node, allow_generator=True)

    def key_argument(self, node, owner):
        """key= takes the name of a program function, which becomes an edge of the call graph."""
        for item in node.keywords:
            if item.arg != "key":
                continue
            if owner not in KEY_FUNCTIONS and owner != "sort":
                self.refuse(node, f"{owner} takes no key=.")
            value = item.value
            if isinstance(value, ast.Lambda):
                self.refuse(value, NODE_NAMES[ast.Lambda])
            if not (isinstance(value, ast.Name) and self.scope.role(value.id) == "function"):
                shown = value.id if isinstance(value, ast.Name) else "an expression"
                self.refuse(value, f"key= takes the name of a function defined with def, not {shown}.")
            self.edge(value.id)

    def isinstance(self, node):
        if len(node.args) != 2 or node.keywords:
            self.refuse(node, "isinstance takes a value and a type, as isinstance(x, dict).")
        self.expression(node.args[0])
        kinds = node.args[1]
        names = kinds.elts if isinstance(kinds, ast.Tuple) else [kinds]
        if not all(isinstance(n, ast.Name) and n.id in TYPE_NAMES for n in names):
            self.refuse(node, "isinstance takes int, float, str, bool, list, dict or tuple, or a tuple of them.")

    def keyword_only(self, node, shown):
        if node.args:
            self.refuse(node, f"pass the arguments of {shown} by name, as {shown}(name=value).")
        for item in node.keywords:
            if item.arg is None:
                self.refuse(node, "** in a call is not allowed. Pass the arguments by name.")
            self.expression(item.value)

    def call_attribute(self, node, attribute):
        base = attribute.value
        if isinstance(base, ast.Name) and self.scope.role(base.id) == "server":
            self.tool_call(node, base.id, attribute.attr)
            return
        if isinstance(base, ast.Name) and self.scope.role(base.id) is None:
            self.unknown_name(base, base.id)
        if attribute.attr.startswith("_"):
            self.refuse(node, "names that begin with an underscore are not allowed.")
        if attribute.attr not in ALL_METHODS:
            hint = " Use an f-string, as f'{x:.2f}'." if attribute.attr in ("format", "format_map") else ""
            self.refuse(node, f"{attribute.attr} is not an allowed method.{hint}")
        if isinstance(base, ast.Attribute):
            self.refuse(node, "attributes are not values. Call a method of a value or a tool of a server.")
        self.expression(base)
        if attribute.attr == "sort":
            self.key_argument(node, "sort")
        elif any(k.arg == "key" for k in node.keywords):
            self.refuse(node, f"{attribute.attr} takes no key=.")
        for argument in node.args:
            self.expression(argument)
        for item in node.keywords:
            if item.arg is None:
                self.refuse(node, "** in a call is not allowed.")
            if item.arg != "key":
                self.expression(item.value)

    def tool_call(self, node, server, tool):
        offered = self.scope.tools[server]
        if tool not in offered:
            listed = ", ".join(offered)
            self.refuse(node, f"{server} has no tool named {tool}. Tools of {server}: {listed}.")
        self.keyword_only(node, f"{server}.{tool}")
        self.schema_keywords(node, f"{server}.{tool}", offered[tool], [k.arg for k in node.keywords])
        self.sites.append(CallSite("tool", server, tool, node.lineno, self.scope.function, _literals(node.keywords)))

    def host_site(self, node, name):
        self.schema_keywords(node, name, self.scope.host[name], [k.arg for k in node.keywords])
        self.sites.append(CallSite("host", None, name, node.lineno, self.scope.function, _literals(node.keywords)))

    def schema_keywords(self, node, shown, schema, names):
        """Names only, never types: the server validates its own arguments."""
        properties = (schema or {}).get("properties")
        if not isinstance(properties, dict):
            return
        if schema.get("additionalProperties") is not True:
            for name in names:
                if name not in properties:
                    listed = ", ".join(properties) or "none"
                    self.refuse(node, f"{shown} has no argument {name}. Its arguments: {listed}.")
        for name in schema.get("required") or []:
            if name not in names:
                self.refuse(node, f"{shown} needs the argument {name}.")

    def call_builtin(self, node):
        args = node.args
        if node.keywords or len(args) not in (2, 3):
            self.refuse(node, "call takes the server, the tool and a dict of arguments, as call('server', 'tool', {...}).")
        if not all(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in args[:2]):
            self.refuse(node, "call takes the server and tool names as string constants, as call('server', 'tool', {...}).")
        server, tool = args[0].value, args[1].value
        if server not in self.scope.tools:
            listed = ", ".join(self.scope.tools)
            self.refuse(node, f"no server named {server} is offered. Servers: {listed}.")
        if tool not in self.scope.tools[server]:
            listed = ", ".join(self.scope.tools[server])
            self.refuse(node, f"{server} has no tool named {tool}. Tools of {server}: {listed}.")
        literal = {}
        if len(args) == 3:
            self.expression(args[2])
            if isinstance(args[2], ast.Dict) and all(isinstance(k, ast.Constant) and isinstance(k.value, str)
                                                     for k in args[2].keys):
                keys = [k.value for k in args[2].keys]
                self.schema_keywords(node, f"{server}.{tool}", self.scope.tools[server][tool], keys)
                literal = {k.value: ast.literal_eval(v) for k, v in zip(args[2].keys, args[2].values) if _is_literal(v)}
        self.sites.append(CallSite("tool", server, tool, node.lineno, self.scope.function, literal))

    def edge(self, callee):
        if self.scope.function is not None:
            self.edges.setdefault(self.scope.function, set()).add(callee)


def _refuse_cycles(functions, edges):
    """Any cycle of the call graph, a function that calls itself included, refused before anything runs."""
    state = {}
    for start in sorted(functions, key=lambda name: functions[name].lineno):
        if state.get(start):
            continue
        stack = [(start, iter(sorted(edges.get(start, ()))))]
        path = [start]
        state[start] = "open"
        while stack:
            name, children = stack[-1]
            child = next(children, None)
            if child is None:
                state[name] = "done"
                stack.pop()
                path.pop()
                continue
            if state.get(child) == "open":
                cycle = path[path.index(child):]
                first = min(cycle, key=lambda n: functions[n].lineno)
                through = " through " + ", ".join(n for n in cycle if n != first) if len(cycle) > 1 else ""
                raise ProgramRefused(functions[first].lineno, f"function {first} calls itself{through}. Recursion is not "
                                                              "allowed; use a for loop.")
            if state.get(child) is None and child in functions:
                state[child] = "open"
                path.append(child)
                stack.append((child, iter(sorted(edges.get(child, ())))))


def _function_source(code, node, sites, callees):
    source = ast.get_source_segment(code, node)
    return FunctionSource(node.name, tuple(a.arg for a in node.args.args), source, tuple(sites), tuple(sorted(callees)))


def _literals(keywords):
    return {k.arg: ast.literal_eval(k.value) for k in keywords if k.arg is not None and _is_literal(k.value)}


def _is_literal(node):
    if any(isinstance(part, (ast.Set, ast.BinOp)) for part in ast.walk(node)):
        return False
    try:
        ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, RecursionError, MemoryError):
        return False
    return True


def _is_text_literal(node):
    return isinstance(node, ast.JoinedStr) or (isinstance(node, ast.Constant) and isinstance(node.value, str))


def _is_none(node):
    return isinstance(node, ast.Constant) and node.value is None


def _kind(node):
    return {ast.Try: "try", ast.TryStar: "try", ast.ClassDef: "class", ast.With: "with", ast.Global: "global",
            ast.Nonlocal: "nonlocal", ast.NamedExpr: ":=", ast.Match: "match", ast.Delete: "del", ast.Assert: "assert",
            ast.Raise: "raise", ast.Yield: "yield", ast.YieldFrom: "yield", ast.Await: "await",
            ast.AsyncFunctionDef: "async def", ast.AsyncFor: "async for", ast.AsyncWith: "async with"}.get(
        type(node), type(node).__name__)
