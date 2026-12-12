"""The builtins and the methods per type a program may call, as the walker's library. Each checks a size before an operation that
can grow, by the rule of walker.py."""
import ast
import json
import math

from .language import METHODS, TYPE_NAMES
from .values import NUMBERS, ProgramError, arity, as_index, type_name


class Library:
    """Mixed into the walker, whose size checks, items, keyed, to_text and calls these methods use."""

    def builtin(self, name, node, frame):
        if name == "call":
            server, tool = node.args[0].value, node.args[1].value
            arguments = self.value(node.args[2], frame) if len(node.args) == 3 else {}
            if not isinstance(arguments, dict):
                raise ProgramError("the third argument of call must be a dict of arguments.")
            return self.tool(server, tool, arguments)
        if name == "isinstance":
            value = self.value(node.args[0], frame)
            kinds = node.args[1]
            names = kinds.elts if isinstance(kinds, ast.Tuple) else [kinds]
            return isinstance(value, tuple(TYPE_NAMES[n.id] for n in names))
        args = [self.argument(a, frame) for a in node.args]
        kwargs = self.keywords(node, frame)
        key = self.key_function(node)
        handler = getattr(self, f"builtin_{name}")
        return handler(args, kwargs, key) if name in ("min", "max", "sorted") else handler(args, kwargs)

    def builtin_print(self, args, kwargs):
        sep, end = kwargs.pop("sep", " "), kwargs.pop("end", "\n")
        if kwargs or not isinstance(sep, str) or not isinstance(end, str):
            raise ProgramError("print takes values and the strings sep= and end= only.")
        text = self.check_result(sep.join(self.to_text(a) for a in args) + end)
        self.chunks.append(text)

    def builtin_len(self, args, kwargs):
        arity("len", args, kwargs, 1)
        if not isinstance(args[0], (str, list, tuple, dict, range)):
            raise ProgramError(f"len needs a list, tuple, dict, string or range, not {type_name(args[0])}.")
        return len(args[0])

    def builtin_range(self, args, kwargs):
        """A lazy range, as Python's: a build that walks it into a list checks the bytes of that list."""
        if kwargs or not 1 <= len(args) <= 3 or not all(isinstance(a, int) for a in args):
            raise ProgramError("range takes one to three integers.")
        return range(*args)

    def numbers(self, iterable, name):
        values = self.items(iterable)
        if not all(isinstance(v, NUMBERS) for v in values):
            raise ProgramError(f"{name} adds numbers; use a list comprehension or extend for other values.")
        return values

    def builtin_sum(self, args, kwargs):
        start = kwargs.pop("start", args[1] if len(args) == 2 else 0)
        if kwargs or not 1 <= len(args) <= 2 or not isinstance(start, NUMBERS):
            raise ProgramError("sum takes a list of numbers and a number start.")
        return self.check_int(sum(self.numbers(args[0], "sum"), start))

    def builtin_mean(self, args, kwargs):
        arity("mean", args, kwargs, 1)
        values = self.numbers(args[0], "mean")
        if not values:
            raise ProgramError("mean of an empty list.")
        return sum(values) / len(values)

    def builtin_median(self, args, kwargs):
        arity("median", args, kwargs, 1)
        values = sorted(self.numbers(args[0], "median"))
        if not values:
            raise ProgramError("median of an empty list.")
        middle = len(values) // 2
        return values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2

    def keyed(self, values, key):
        """The keys of the values for a sort or a pick, each checked for its nesting before any comparison walks it."""
        self.check_deep(values)
        if key is None:
            return values
        keys = [key(v) for v in values]
        self.check_deep(keys)
        return keys

    def builtin_min(self, args, kwargs, key):
        return self.extreme(args, kwargs, key, "min", min)

    def builtin_max(self, args, kwargs, key):
        return self.extreme(args, kwargs, key, "max", max)

    def extreme(self, args, kwargs, key, name, pick):
        has_default, default = "default" in kwargs, kwargs.pop("default", None)
        if kwargs:
            raise ProgramError(f"{name} takes key= and default= only.")
        if len(args) == 1:
            values = self.items(args[0])
        elif len(args) > 1 and not has_default:
            values = list(args)
        else:
            raise ProgramError(f"{name} takes a list, or several values.")
        keys = self.keyed(values, key)
        if not values:
            if has_default:
                return default
            raise ProgramError(f"{name} of an empty list. Pass default=.")
        return values[pick(range(len(values)), key=lambda i: keys[i])]

    def builtin_sorted(self, args, kwargs, key):
        reverse = kwargs.pop("reverse", False)
        if kwargs or len(args) != 1:
            raise ProgramError("sorted takes a list, key= and reverse= only.")
        values = self.items(args[0])
        keys = self.keyed(values, key)
        order = sorted(range(len(values)), key=lambda i: keys[i], reverse=bool(reverse))
        return self.check_result([values[i] for i in order])

    def builtin_reversed(self, args, kwargs):
        arity("reversed", args, kwargs, 1)
        if isinstance(args[0], dict):
            raise ProgramError("reversed needs a list, tuple or string.")
        return self.check_result(self.items(args[0])[::-1])

    def builtin_enumerate(self, args, kwargs):
        start = kwargs.pop("start", args[1] if len(args) == 2 else 0)
        if kwargs or not 1 <= len(args) <= 2 or not isinstance(start, int):
            raise ProgramError("enumerate takes a list and an integer start.")
        return self.check_result([(start + i, v) for i, v in enumerate(self.items(args[0]))])

    def builtin_zip(self, args, kwargs):
        if kwargs:
            raise ProgramError("zip takes lists only.")
        columns = [self.items(a) for a in args]
        return self.check_result(list(zip(*columns)))

    def builtin_abs(self, args, kwargs):
        arity("abs", args, kwargs, 1)
        if not isinstance(args[0], NUMBERS):
            raise ProgramError("abs needs a number.")
        return abs(args[0])

    def builtin_round(self, args, kwargs):
        digits = kwargs.pop("ndigits", args[1] if len(args) == 2 else None)
        if kwargs or not 1 <= len(args) <= 2 or not isinstance(args[0], NUMBERS):
            raise ProgramError("round takes a number and the number of digits.")
        if digits is None:
            return round(args[0])
        if not isinstance(digits, int):
            raise ProgramError("round takes an integer number of digits.")
        self.check_bits(abs(digits) * math.log2(10))  # round(x, n) computes 10 ** abs(n)
        return round(args[0], digits)

    def builtin_int(self, args, kwargs):
        if not args:
            return 0
        value = args[0]
        base = kwargs.pop("base", args[1] if len(args) == 2 else 10)
        if isinstance(value, str):
            self.check_bits(len(value.strip()) * math.log2(max(base, 2)), slack=4)
            return int(value, base)
        if kwargs or len(args) != 1 or not isinstance(value, NUMBERS):
            raise ProgramError("int takes a number or a string.")
        return self.check_int(int(value))

    def builtin_float(self, args, kwargs):
        if not args:
            return 0.0
        arity("float", args, kwargs, 1)
        if not isinstance(args[0], (str, *NUMBERS)):
            raise ProgramError("float takes a number or a string.")
        return float(args[0])

    def builtin_str(self, args, kwargs):
        if not args:
            return ""
        arity("str", args, kwargs, 1)
        return self.to_text(args[0])

    def builtin_repr(self, args, kwargs):
        arity("repr", args, kwargs, 1)
        return self.to_repr(args[0])

    def builtin_bool(self, args, kwargs):
        if not args:
            return False
        arity("bool", args, kwargs, 1)
        return self.truth(args[0])

    def builtin_list(self, args, kwargs):
        if not args:
            return []
        arity("list", args, kwargs, 1)
        return self.check_result(self.items(args[0]))

    def builtin_tuple(self, args, kwargs):
        if not args:
            return ()
        arity("tuple", args, kwargs, 1)
        return self.check_result(tuple(self.items(args[0])))

    def builtin_dict(self, args, kwargs):
        if len(args) > 1:
            raise ProgramError("dict takes a dict or a list of pairs, and names.")
        result = {}
        if args:
            self.update(result, args[0])
        self.update(result, kwargs)
        return result

    def builtin_any(self, args, kwargs):
        arity("any", args, kwargs, 1)
        return any(self.truth(v) for v in self.items(args[0]))

    def builtin_all(self, args, kwargs):
        arity("all", args, kwargs, 1)
        return all(self.truth(v) for v in self.items(args[0]))

    def builtin_receipt(self, args, kwargs):
        return None if self.last_receipt is None else json.loads(json.dumps(self.last_receipt))

    # methods

    def method(self, receiver, name, node, frame):
        kind = type(receiver)
        if kind not in METHODS or name not in METHODS[kind]:
            raise ProgramError(f"{type_name(receiver)} has no allowed method {name}.")
        args = [self.argument(a, frame) for a in node.args]
        kwargs = self.keywords(node, frame)
        self.check_deep(*args, *kwargs.values())
        special = getattr(self, f"method_{kind.__name__}_{name}", None)
        if special is not None:
            return special(receiver, args, kwargs, node)
        result = getattr(receiver, name)(*args, **kwargs)
        if isinstance(result, (str, list, tuple, dict)):
            return self.check_result(result)
        return result

    def method_str_replace(self, text, args, kwargs, node):
        if len(args) < 2 or not all(isinstance(a, str) for a in args[:2]):
            raise ProgramError("replace takes two strings and a count.")
        old, new = args[0], args[1]
        hits = text.count(old) if old else len(text) + 1
        if len(args) == 3 and isinstance(args[2], int) and args[2] >= 0:
            hits = min(hits, args[2])
        self.check_count(len(text) + hits * (len(new) - len(old)), "a string")
        return self.check_result(text.replace(*args, **kwargs))

    def method_str_join(self, separator, args, kwargs, node):
        arity("join", args, kwargs, 1)
        parts = self.items(args[0])
        if not all(isinstance(p, str) for p in parts):
            raise ProgramError("join needs a list of strings. Convert numbers with str() first.")
        self.check_count(sum(len(p) for p in parts) + len(separator) * max(len(parts) - 1, 0), "a string")
        return self.check_result(separator.join(parts))

    def padded(self, text, args, kwargs, name):
        if not args or not isinstance(args[0], int):
            raise ProgramError(f"{name} takes a width.")
        self.check_count(max(args[0], len(text)), "a string")
        return self.check_result(getattr(text, name)(*args, **kwargs))

    def method_str_zfill(self, text, args, kwargs, node):
        return self.padded(text, args, kwargs, "zfill")

    def method_str_ljust(self, text, args, kwargs, node):
        return self.padded(text, args, kwargs, "ljust")

    def method_str_rjust(self, text, args, kwargs, node):
        return self.padded(text, args, kwargs, "rjust")

    def method_str_center(self, text, args, kwargs, node):
        return self.padded(text, args, kwargs, "center")

    def method_list_append(self, items, args, kwargs, node):
        arity("append", args, kwargs, 1)
        self.check_count(len(items) + 1, "a list")
        items.append(args[0])

    def method_list_extend(self, items, args, kwargs, node):
        arity("extend", args, kwargs, 1)
        self.extend(items, args[0])

    def extend(self, items, other):
        new = self.items(other)
        self.check_count(len(items) + len(new), "a list")
        items.extend(new)

    def method_list_insert(self, items, args, kwargs, node):
        arity("insert", args, kwargs, 2)
        self.check_count(len(items) + 1, "a list")
        items.insert(as_index(args[0]), args[1])

    def method_list_pop(self, items, args, kwargs, node):
        if not items:
            raise ProgramError("pop from an empty list.")
        return items.pop(*args)

    def method_list_remove(self, items, args, kwargs, node):
        self.check_deep(items)
        if args and args[0] not in items:
            raise ProgramError("remove: the value is not in the list.")
        items.remove(*args)

    def method_list_index(self, items, args, kwargs, node):
        self.check_deep(items)
        if args and args[0] not in items:
            raise ProgramError("index: the value is not in the list.")
        return items.index(*args)

    def method_list_count(self, items, args, kwargs, node):
        self.check_deep(items)
        return items.count(*args)

    def method_list_sort(self, items, args, kwargs, node):
        reverse = kwargs.pop("reverse", False)
        if args or kwargs:
            raise ProgramError("sort takes key= and reverse= only.")
        keys = self.keyed(list(items), self.key_function(node))
        order = sorted(range(len(items)), key=lambda i: keys[i], reverse=bool(reverse))
        items[:] = [items[i] for i in order]

    def method_dict_keys(self, mapping, args, kwargs, node):
        return self.check_result(list(mapping.keys()))

    def method_dict_values(self, mapping, args, kwargs, node):
        return self.check_result(list(mapping.values()))

    def method_dict_items(self, mapping, args, kwargs, node):
        return self.check_result(list(mapping.items()))

    def method_dict_get(self, mapping, args, kwargs, node):
        if not 1 <= len(args) <= 2 or kwargs:
            raise ProgramError("get takes a key and a default.")
        if isinstance(args[0], (list, dict)):
            raise ProgramError(f"a dict key must be a string or a number, not {type_name(args[0])}.")
        return mapping.get(*args)

    def method_dict_setdefault(self, mapping, args, kwargs, node):
        if not 1 <= len(args) <= 2 or kwargs:
            raise ProgramError("setdefault takes a key and a default.")
        self.check_key(args[0])
        if args[0] not in mapping:
            self.check_count(len(mapping) + 1, "a dict")
        return mapping.setdefault(*args)

    def method_dict_update(self, mapping, args, kwargs, node):
        if len(args) > 1:
            raise ProgramError("update takes one dict.")
        if args:
            if not isinstance(args[0], dict):
                raise ProgramError("update takes a dict.")
            self.update(mapping, args[0])
        self.update(mapping, kwargs)

    def update(self, mapping, source):
        pairs = list(source.items()) if isinstance(source, dict) else source
        if not isinstance(pairs, (list, tuple)):
            raise ProgramError("expected a dict or a list of pairs.")
        for pair in pairs:
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                raise ProgramError("each pair must hold a key and a value.")
            self.check_key(pair[0])
            if pair[0] not in mapping:
                self.check_count(len(mapping) + 1, "a dict")
            mapping[pair[0]] = pair[1]

    def method_dict_pop(self, mapping, args, kwargs, node):
        if not 1 <= len(args) <= 2 or kwargs:
            raise ProgramError("pop takes a key and a default.")
        if len(args) == 1 and args[0] not in mapping:
            raise ProgramError(f"pop: the key {args[0]!r:.60} is not in the dict.")
        return mapping.pop(*args)
