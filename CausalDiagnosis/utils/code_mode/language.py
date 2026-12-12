"""The allow lists of the language as data: syntax nodes, builtins and methods per type. Everything not listed is refused."""
import ast

STATEMENTS = (ast.Module, ast.Expr, ast.Assign, ast.AugAssign, ast.If, ast.For, ast.Break, ast.Continue, ast.Pass,
              ast.FunctionDef, ast.Return)
EXPRESSIONS = (ast.Constant, ast.Name, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp, ast.Call, ast.keyword,
               ast.List, ast.Tuple, ast.Dict, ast.ListComp, ast.DictComp, ast.comprehension, ast.GeneratorExp, ast.Subscript,
               ast.Slice, ast.JoinedStr, ast.FormattedValue, ast.Attribute, ast.arguments, ast.arg)
OPERATORS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.LShift, ast.RShift, ast.BitAnd, ast.BitOr,
             ast.BitXor, ast.UAdd, ast.USub, ast.Not, ast.Invert, ast.And, ast.Or, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt,
             ast.GtE, ast.In, ast.NotIn, ast.Is, ast.IsNot, ast.Load, ast.Store)
ALLOWED_NODES = STATEMENTS + EXPRESSIONS + OPERATORS
UNCOUNTED = OPERATORS + (ast.arguments,)  # parts of a node, not counted as nodes or levels

CONSTANT_TYPES = (type(None), bool, int, float, str)

BUILTINS = frozenset({
    "print", "len", "range", "sum", "min", "max", "sorted", "reversed", "enumerate", "zip", "abs", "round", "int", "float",
    "str", "bool", "list", "dict", "tuple", "any", "all", "repr", "isinstance", "mean", "median", "call", "receipt"})
KEY_FUNCTIONS = frozenset({"sorted", "min", "max"})  # builtins whose key= takes a program function; list.sort too
TYPE_NAMES = {"int": int, "float": float, "str": str, "bool": bool, "list": list, "dict": dict, "tuple": tuple}

METHODS = {
    str: frozenset({
        "lower", "upper", "strip", "lstrip", "rstrip", "split", "rsplit", "splitlines", "partition", "rpartition", "startswith",
        "endswith", "find", "rfind", "index", "rindex", "count", "replace", "join", "removeprefix", "removesuffix", "isdigit",
        "isalpha", "isalnum", "isspace", "isupper", "islower", "title", "capitalize", "zfill", "ljust", "rjust", "center"}),
    list: frozenset({"append", "extend", "insert", "pop", "remove", "index", "count", "sort", "reverse", "copy", "clear"}),
    dict: frozenset({"get", "keys", "values", "items", "pop", "setdefault", "update", "copy", "clear"}),
    tuple: frozenset({"index", "count"}),
}
ALL_METHODS = frozenset().union(*METHODS.values())

# what to write instead, for names a model reaches for that the language does not have
UNAVAILABLE = {
    "set": "Use a dict or a list.", "frozenset": "Use a dict or a list.", "hash": "Compare values directly.",
    "id": "Compare values directly.", "open": "Files cannot be read; call a tool.", "eval": "Write the code directly.",
    "exec": "Write the code directly.", "compile": "Write the code directly.", "getattr": "Use dict methods such as d.get(k).",
    "setattr": "Use a dict.", "vars": "Use a dict.", "globals": "Use a dict.", "locals": "Use a dict.",
    "type": "Use isinstance(x, int).", "map": "Use a list comprehension.", "filter": "Use a list comprehension.",
    "iter": "Use a for loop.", "next": "Use a for loop with break.", "format": "Use an f-string, as f'{x:.2f}'.",
    "pow": "Use **.",
}
RESERVED = BUILTINS | frozenset(TYPE_NAMES)
