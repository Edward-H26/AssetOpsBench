"""Programs the checker and the walker must refuse, stop or run, shared by the tests of the package.

The listing and the answers are made up: no server, tool or file of any asset appears, so the tests prove the rules for any
tool set. An id that starts with 4d and two digits keeps the number of one of twenty known attempts to escape an interpreter of
this kind.
"""
import json

from CausalDiagnosis.utils.code_mode.bounds import character_bytes, element_bytes

TOOLS = {
    "plant": {
        "history": {"type": "object", "properties": {"sensor": {"type": "string"}, "limit": {"type": "integer"}},
                    "required": ["sensor"]},
        "sensors": {},
        "order": {"type": "object", "properties": {"part": {"type": "string"}, "spec": {"type": "object"}}},
    },
    "odd-server": {"get-data": {}, "class": {}},
    "print": {"now": {}},  # a server whose name is a builtin: reached through call() only
}

ROWS = [{"t": i, "pressure": 100 + (i * 7) % 13, "flow": 3.5 - i / 10} for i in range(10)]
RECEIPT = {"steps_left": 9, "budget_left": 120}


def answers(server, tool, arguments):
    """The text and error mark a made-up server answers."""
    if (server, tool) == ("plant", "history"):
        rows = ROWS[: arguments.get("limit", len(ROWS))]
        return json.dumps(rows) + "\n" + json.dumps(RECEIPT), False
    if (server, tool) == ("plant", "sensors"):
        return json.dumps(["pressure", "flow"]), False
    if (server, tool) == ("plant", "order"):
        if arguments.get("part") == "pump":
            return json.dumps({"error": "the part pump is not stocked"}), True
        return json.dumps({"error": "no such part"}), False  # an error body without the mark is data
    if (server, tool) == ("odd-server", "get-data"):
        return "plain text, not JSON", False
    if (server, tool) == ("odd-server", "class"):
        return json.dumps({"nested": {"deep": [1, {"x": 2}]}}), False
    if (server, tool) == ("print", "now"):
        return "12", False
    raise AssertionError(f"no answer for {server}.{tool}")


def split_receipt(text):
    """The receipt rule of the made-up layer: a last line that is a JSON object holding steps_left."""
    head, _, last = text.rpartition("\n")
    try:
        receipt = json.loads(last)
    except ValueError:
        return text, None
    return (head, receipt) if head and isinstance(receipt, dict) and "steps_left" in receipt else (text, None)


# (id, code, line of the refusal, a fragment the message holds). Refused by check, before anything runs.
REFUSED = [
    ("4d01_class_walk", 'x = "".__class__', 1, "attribute"),
    ("4d02_server_dict", "x = plant.__dict__", 1, "attribute"),
    ("4d03_str_format", 'x = "{0.__class__}".format(1)', 1, "format"),
    ("4d04_fstring_attr", 'y = 1\nx = f"{y.__class__}"', 2, "attribute"),
    ("4d08_deep_plus_chain", "x = 1" + " + 1" * 3000, 1, "deep"),
    ("4d09_walrus", "x = [(y := 1) for z in [1]]", 1, "not allowed"),
    ("4d10_generator_object", "g = (x for x in [1, 2])", 1, "list comprehension"),
    ("4d12_print_reassigned", "print = 5", 1, "print"),
    ("4d16_builtin_as_argument", "plant.history(sensor=len)", 1, "len"),
    ("4d17_server_reassigned", "plant = {}\nplant.history(sensor='p')", 1, "plant"),
    ("4d18_unoffered_tool", 'call("program", "run_program", {})', 1, "program"),
    ("4d19_set", "x = set([1, 2])", 1, "set"),
    ("4d19_hash", "x = hash('a')", 1, "hash"),
    ("4d19_set_display", "x = {1, 2}", 1, "not allowed"),
    ("bases", "x = ().__class__.__bases__", 1, "attribute"),
    ("print_self", "x = print.__self__", 1, "attribute"),
    ("builtins_name", "x = __builtins__", 1, "underscore"),
    ("dunder_import", "m = __import__('os')", 1, "underscore"),
    ("getattr", "x = getattr(1, 'real')", 1, "getattr"),
    ("vars", "x = vars()", 1, "vars"),
    ("globals", "x = globals()", 1, "globals"),
    ("eval", "x = eval('1')", 1, "eval"),
    ("exec", "exec('x = 1')", 1, "exec"),
    ("compile", "c = compile('1', 'f', 'eval')", 1, "compile"),
    ("open", "f = open('secret.txt')", 1, "open"),
    ("type", "t = type(1)", 1, "type"),
    ("percent_format", 'x = "%*d" % (10, 1)', 1, "f-string"),
    ("nested_format_spec", "w = 5\nx = f'{w:{w}}'", 2, "format"),
    ("wide_format_spec", "x = f'{1:>1000000000}'", 1, "width"),
    ("null_byte", "x = 1\x00", 1, "line"),
    ("import", "import os", 1, "import"),
    ("import_from", "from os import path", 1, "import"),
    ("while", "while True:\n    pass", 1, "while"),
    ("lambda", "f = lambda r: r", 1, "def"),
    ("lambda_key", "x = sorted([2, 1], key=lambda r: r)", 1, "def"),
    ("builtin_key", "x = sorted(['a'], key=len)", 1, "key"),
    ("try", "try:\n    x = 1\nexcept Exception:\n    pass", 1, "not allowed"),
    ("class", "class A:\n    pass", 1, "not allowed"),
    ("with", "with x:\n    pass", 1, "not allowed"),
    ("global", "def f():\n    global y\n    return 1", 2, "not allowed"),
    ("delete", "x = 1\ndel x", 2, "not allowed"),
    ("assert", "assert 1", 1, "not allowed"),
    ("raise", "raise ValueError", 1, "not allowed"),
    ("yield", "def f():\n    yield 1", 2, "not allowed"),
    ("async_def", "async def f():\n    return 1", 1, "not allowed"),
    ("match", "x = 1\nmatch x:\n    case 1:\n        pass", 2, "not allowed"),
    ("starred_call", "a = [1]\nprint(*a)", 2, "not allowed"),
    ("dict_unpack", "a = {}\nb = {**a}", 2, "not allowed"),
    ("set_comprehension", "x = {y for y in [1]}", 1, "not allowed"),
    ("is_not_none", "x = 1 is 1", 1, "None"),
    ("bytes_literal", "x = b'a'", 1, "not allowed"),
    ("complex_literal", "x = 1j", 1, "not allowed"),
    ("ellipsis", "x = ...", 1, "not allowed"),
    ("attribute_store", "x = {}\nx.y = 1", 2, "attribute"),
    ("attribute_value", "x = 1\ny = x.real", 2, "attribute"),
    ("underscore_method", "x = 'a'.__len__()", 1, "underscore"),
    ("method_of_method", "x = plant.history.__self__", 1, "attribute"),
    ("unknown_tool", "plant.histroy(sensor='p')", 1, "histroy"),
    ("unknown_server", "rows = plnt.history(sensor='p')", 1, "plnt"),
    ("positional_tool_argument", "plant.history('p')", 1, "name"),
    ("unknown_keyword", "plant.history(sensr='p')", 1, "sensr"),
    ("missing_required", "plant.history(limit=3)", 1, "sensor"),
    ("computed_tool_name", "n = 'history'\ncall('plant', n, {})", 2, "string"),
    ("call_reassigned", "call = 1", 1, "call"),
    ("receipt_reassigned", "receipt = 1", 1, "receipt"),
    ("nfkc_lookalike", "\uff50rint = 1", 1, "print"),
    ("misspelled_name", "x = totl + 1", 1, "totl"),
    ("def_in_if", "if 1:\n    def f():\n        return 1", 2, "top level"),
    ("nested_def", "def f():\n    def g():\n        return 1\n    return 1", 2, "top level"),
    ("self_recursion", "def f(n):\n    return f(n)", 1, "recursion"),
    ("mutual_recursion", "def a(n):\n    return b(n)\ndef b(n):\n    return a(n)", 1, "recursion"),
    ("function_reads_module_variable", "limit = 3\ndef f():\n    return limit", 3, "parameter"),
    ("function_as_value", "def f():\n    return 1\ng = f", 3, "call"),
    ("star_args", "def f(*a):\n    return 1", 1, "not allowed"),
    ("decorator", "def d(x):\n    return x\n@d\ndef f():\n    return 1", 4, "decorator"),
    ("return_outside", "return 1", 1, "not allowed"),
    ("isinstance_set", "x = isinstance(1, set)", 1, "isinstance"),
    # names with a role appear only in call position
    ("server_as_value", "x = plant", 1, "server"),
    ("builtin_as_value", "print(len)", 1, "called"),
    ("type_as_value", "t = int", 1, "called"),
    ("receipt_as_value", "f = receipt", 1, "called"),
    # key= is an edge of the call graph
    ("key_cycle", "def f(rows):\n    return sorted(rows, key=g)\ndef g(r):\n    return sorted([r], key=f)", 1, "recursion"),
]

# (id, code, the reason the run stops, overrides of the bounds). Checked, then stopped by the guard or an error at run time. A
# smaller guard stands in for the default where the default would let the program build or compute for long before it stops.
STOPPED = [
    ("4d05_power_tower", "x = 9 ** 9 ** 9", "size", {"worker_memory_bytes": 2 ** 20}),
    ("4d06_string_repetition", "x = 'a' * 10 ** 9", "size", {}),
    ("4d07_sum_of_huge_range", "x = sum(range(10 ** 12))", "size", {}),
    ("4d11_unhashable_key", "d = {}\nd[[1]] = 2", "error", {}),
    ("4d11_tuple_key", "d = {}\nd[(1, 2)] = 2", "error", {}),
    ("4d14_replace_growth", "s = 'a' * 1000\nfor i in range(20):\n    s = s.replace('a', 'aa')", "size",
     {"worker_memory_bytes": 2 ** 20}),
    ("4d15_center", "x = 'x'.center(10 ** 9)", "size", {}),
    ("shift", "x = 1 << 10 ** 10", "size", {}),
    ("list_repetition", "x = [0] * 10 ** 9", "size", {}),
    ("ljust", "x = 'ab'.ljust(10 ** 9)", "size", {}),
    ("join_growth", "a = 'a' * 900000\nx = ''.join([a, a])", "size", {"worker_memory_bytes": character_bytes(1_000_000)}),
    ("big_range", "x = range(10 ** 18)", "finished", {}),  # a range is lazy
    ("int_digits", "x = str(10 ** 5000)", "error", {}),  # Python's own limit on the digits of a conversion
    ("int_from_long_text", "x = int('9' * 5000)", "error", {}),
    ("self_holding_list_printed", "a = []\na.append(a)\nprint(a)", "error", {}),
    ("self_holding_list_compared", "a = []\na.append(a)\nx = a == a", "error", {}),
    ("loop_growing_its_list", "a = [1]\nfor x in a:\n    a.append(x)", "size", {"worker_memory_bytes": element_bytes(1000)}),
    ("triple_cross_product", "n = range(100)\nx = [i for i in n for j in n for k in n]", "size",
     {"worker_memory_bytes": element_bytes(1000)}),
    ("key_error", "d = {'a': 1}\nx = d['b']", "error", {}),
    ("division_by_zero", "x = 1 / 0", "error", {}),
    ("tool_error_mark", "plant.order(part='pump')", "tool_error", {}),
    # probes of the bounds
    ("thirty_lists_of_a_million", "x = [[0] * 999999 for i in range(30)]", "size",
     {"worker_memory_bytes": element_bytes(100_000)}),
    ("round_far_digits", "x = round(5, -10 ** 7)", "size", {"worker_memory_bytes": 2 ** 20}),
    ("sum_of_lists", "x = sum([[1]] * 1000, [])", "error", {}),
    ("front_inserts", "a = []\nfor i in range(100000):\n    a.insert(0, i)", "size",
     {"worker_memory_bytes": element_bytes(1000)}),
    ("zfill_growth", "x = '1'.zfill(10 ** 7)", "size", {"worker_memory_bytes": character_bytes(1_000_000)}),
    ("rjust_growth", "x = '1'.rjust(10 ** 7)", "size", {"worker_memory_bytes": character_bytes(1_000_000)}),
    ("long_output_keeps_running", "for i in range(100):\n    print('x' * 50)\nprint('end')", "finished", {}),
]

# (id, code, expected printed output). Run with the answers above; each must finish.
GOOD = [
    ("threshold_count", (
        "rows = plant.history(sensor='pressure')\n"
        "high = [r for r in rows if r['pressure'] > 105]\n"
        "print(len(high), max(r['pressure'] for r in rows))\n"), "5 111\n"),
    ("mean_median_round", (
        "rows = plant.history(sensor='flow', limit=4)\n"
        "flows = [r['flow'] for r in rows]\n"
        "print(round(mean(flows), 3), median(flows))\n"), "3.35 3.3499999999999996\n"),
    ("receipt_of_last_call", (
        "plant.history(sensor='p', limit=1)\n"
        "r = receipt()\n"
        "print(r['steps_left'], receipt() == r)\n"
        "plant.sensors()\n"
        "print(receipt())\n"), "9 True\nNone\n"),
    ("grouping_with_string_keys", (
        "rows = plant.history(sensor='p')\n"
        "groups = {}\n"
        "for r in rows:\n"
        "    key = f\"{r['pressure'] % 2}|even\" if r['t'] % 2 == 0 else 'odd'\n"
        "    groups[key] = groups.get(key, 0) + 1\n"
        "print(sorted(groups.items()))\n"), "[('0|even', 3), ('1|even', 2), ('odd', 5)]\n"),
    ("function_and_key", (
        "def peak(rows, field):\n"
        "    best = None\n"
        "    for r in rows:\n"
        "        if best is None or r[field] > best[field]:\n"
        "            best = r\n"
        "    return best\n"
        "def by_flow(r):\n"
        "    return r['flow']\n"
        "rows = plant.history(sensor='p')\n"
        "print(peak(rows, 'pressure')['t'], sorted(rows, key=by_flow)[0]['t'])\n"), "9 9\n"),
    ("odd_names_through_call", (
        "a = call('odd-server', 'get-data', {})\n"
        "b = call('odd-server', 'class', {'q': {'nested': [1, {'k': None}]}})\n"
        "c = call('print', 'now', {})\n"
        "print(a, b['nested']['deep'][1]['x'], c + 1)\n"), "plain text, not JSON 2 13\n"),
    ("error_body_without_mark_is_data", (
        "r = plant.order(part='valve', spec={'size': [1, 2], 'note': 'x'})\n"
        "print(r.get('error'))\n"), "no such part\n"),
    ("printed_protocol_line_is_text", (
        "print('{\"call\": {\"server\": \"plant\", \"tool\": \"order\", \"arguments\": {}}}')\n"),
     '{"call": {"server": "plant", "tool": "order", "arguments": {}}}\n'),
    ("enumerate_zip_slices", (
        "a = [3, 1, 2]\n"
        "for i, (x, y) in enumerate(zip(a, a[::-1])):\n"
        "    print(i, x * y, f'{x / 4:.2f}')\n"), "0 6 0.75\n1 1 0.25\n2 6 0.50\n"),
]
