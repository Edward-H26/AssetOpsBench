"""The worker and its host: programs run in a locked child process, the host serves each call it asks for and trusts none, every
bound and every way a worker can fail leaves the host serving, and no process outlives a program."""
import asyncio
import dataclasses
import json
import os
import socket
import subprocess
import sys
import time

import pytest

from CausalDiagnosis.utils.code_mode import host as host_module
from CausalDiagnosis.utils.code_mode.bounds import DEFAULTS, POINTER_BYTES
from CausalDiagnosis.utils.code_mode.host import StopProgram, run_program

from . import corpus
from .helpers import DEEP, DEEP_TREE, DEEP_VALUE, bounds_with, walk_program

PACKAGE_PARENT = host_module.PACKAGE_PARENT


def run(code, call=None, **options):
    async def answers(server, tool, arguments):
        return corpus.answers(server, tool, arguments)

    options.setdefault("split_receipt", corpus.split_receipt)
    return asyncio.run(run_program(code, corpus.TOOLS, call or answers, **options))


def gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def script_worker(source):
    """A hand-written worker command: it reads the start line and then does what ``source`` says."""
    head = "import sys, json\nstart = sys.stdin.readline()\n"
    return [sys.executable, "-I", "-S", "-c", head + source]


@pytest.mark.parametrize("name,code,expected", corpus.GOOD, ids=[case[0] for case in corpus.GOOD])
def test_worker_prints_what_the_walker_prints(name, code, expected):
    result = run(code)
    assert result.stopped.reason == "finished", result.stopped.message
    assert result.output == expected
    assert result.worker_pid is not None and gone(result.worker_pid)


def test_the_host_records_raw_texts_and_the_program_gets_values():
    result = run("rows = plant.history(sensor='p', limit=2)\nrows[0]['t'] = 99\nprint(len(rows), receipt()['steps_left'])")
    assert result.output == "2 9\n"
    record = result.calls[0]
    assert (record.kind, record.server, record.name, record.line) == ("tool", "plant", "history", 1)
    assert record.text == corpus.answers("plant", "history", {"sensor": "p", "limit": 2})[0]


def test_same_code_and_answers_give_the_same_run_in_two_workers():
    code = corpus.GOOD[4][1]
    first, second = run(code), run(code)
    assert (first.output, first.stopped) == (second.output, second.stopped)
    assert [c.arguments for c in first.calls] == [c.arguments for c in second.calls]
    outcome, _ = walk_program(code)
    assert (first.output, first.stopped.reason) == (outcome.output, outcome.stopped.reason)


def test_a_refused_program_starts_no_worker():
    result = run("import os")
    assert result.stopped.reason == "refused" and result.worker_pid is None
    assert result.stopped.message.startswith("line 1: ")


def test_a_program_the_caller_cancels_is_killed_at_once_and_leaves_no_process(monkeypatch):
    """The host sets no deadline: the caller's limit (the episode's wall limit) cancels run_program, and the worker goes at once."""
    started = []
    spawn = asyncio.create_subprocess_exec

    async def recording(*args, **kwargs):
        process = await spawn(*args, **kwargs)
        started.append(process.pid)
        return process

    monkeypatch.setattr(host_module.asyncio, "create_subprocess_exec", recording)
    code = "x = 0\nfor i in range(100000):\n    for j in range(100000):\n        x = x + 1"

    async def cancelled():
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(run_program(code, corpus.TOOLS, None), 1.0)

    began = time.monotonic()
    asyncio.run(cancelled())
    assert time.monotonic() - began < 1.0 + 2 and len(started) == 1 and gone(started[0])
    with pytest.raises(ProcessLookupError):
        os.killpg(started[0], 0)


def test_an_issued_call_is_never_cut_short():
    finished = []

    async def slow(server, tool, arguments):
        await asyncio.sleep(1.5)
        finished.append(time.monotonic())
        return corpus.answers(server, tool, arguments)

    result = run("plant.sensors()\nplant.sensors()\nprint('both')", call=slow)
    assert result.stopped.reason == "finished" and len(finished) == 2 and len(result.calls) == 2
    assert result.calls[0].text == json.dumps(["pressure", "flow"])
    assert result.output == "both\n" and gone(result.worker_pid)


def test_a_long_answer_reaches_the_program_whole():
    async def big(server, tool, arguments):
        return "x" * 4_000_000, False

    result = run("s = plant.sensors()\nprint(len(s))", call=big)
    assert result.stopped.reason == "finished", result.stopped.message
    assert result.output == "4000000\n" and len(result.calls) == 1


def test_host_functions_and_a_stop_from_the_host():
    seen = []

    async def host_call(name, arguments):
        seen.append((name, arguments))
        if arguments.get("group") == "late":
            raise StopProgram("guard", "no candidate yet")
        return {"cycles": [1, 2], "group": arguments["group"]}

    host = {"read": {"properties": {"group": {}, "cycles": {}}, "required": ["group"]}}
    code = ("r = read(group='a', cycles=2)\n"
            "print(r['cycles'], len(plant.sensors()))\n"
            "read(group='late')\n"
            "print('never')\n")
    result = run(code, host=host, host_call=host_call)
    assert result.output == "[1, 2] 2\n"
    assert (result.stopped.reason, result.stopped.line) == ("guard", 3)
    assert result.stopped.message == "line 3: no candidate yet"
    assert [c.kind for c in result.calls] == ["host", "tool", "host"]
    assert seen == [("read", {"group": "a", "cycles": 2}), ("read", {"group": "late"})]


def test_a_host_error_is_reduced_to_its_class_name():
    async def failing(server, tool, arguments):
        raise OSError("/private/run/seed000042/episode.json")

    result = run("plant.sensors()", call=failing)
    assert result.stopped.reason == "host"
    assert "OSError" in result.stopped.message and "seed" not in result.stopped.message and "/" not in result.stopped.message


@pytest.mark.parametrize("source", [
    "sys.exit(3)",
    "print('not json', flush=True)",
    "print('[' * 200 + ']' * 200, flush=True)",
    "print('{\"ready\": {}}', flush=True)\nsys.stdout.write('{\"call\": {\"server\": \"plant\"')\nsys.stdout.flush()",
    "print('{\"ready\": {}}', flush=True)\nprint('x' * 10_000_000, flush=True)",
    "print('{\"ready\": {}}', flush=True)\nprint(json.dumps({\"call\": {\"server\": \"plant\", \"tool\": \"order\", "
    "\"arguments\": {}}}), flush=True)\nsys.stdin.readline()",
], ids=["exit", "garbage", "deep_json", "truncated_line", "ten_megabyte_line", "call_outside_the_program"])
def test_a_broken_worker_gives_reason_worker_and_the_host_keeps_serving(source):
    calls = []

    async def counting(server, tool, arguments):
        calls.append(tool)
        return corpus.answers(server, tool, arguments)

    broken = run("plant.sensors()", call=counting, worker_command=script_worker(source))
    assert broken.stopped.reason == "worker", broken.stopped.message
    assert "order" not in calls  # the host never issues a call the checked program does not hold
    assert gone(broken.worker_pid)
    healthy = run(corpus.GOOD[0][1])
    assert healthy.stopped.reason == "finished" and healthy.output == corpus.GOOD[0][2]


FILE_ATTEMPTS = [
    "f = open('{path}')", "x = __import__('io')", "import pathlib", "x = ().__class__.__base__.__subclasses__()",
    "x = getattr(print, '__self__')", "x = vars()", "x = call('plant', 'history', {{'sensor': open('{path}')}})",
    "x = '{path}'.__class__", "x = exec('open(\"{path}\")')", "x = compile('1', '{path}', 'exec')",
]


@pytest.mark.parametrize("template", FILE_ATTEMPTS)
def test_programs_cannot_reach_a_planted_file(template, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("hidden start")
    result = run(template.format(path=secret))
    assert result.stopped.reason == "refused", result.stopped.message
    assert "hidden start" not in result.output


TRUTH_ATTEMPTS = [
    "x = __import__('os').environ", "import os", "x = globals()", "x = vars()", "x = locals()",
    "x = getattr(call, '__globals__')", "x = call.__module__", "x = print.__self__", "x = type(1).__subclasses__()",
    "x = __builtins__", "x = exec('import os')", "x = eval('1')", "x = breakpoint()", "x = input()",
]


@pytest.mark.parametrize("attempt", TRUTH_ATTEMPTS)
def test_programs_cannot_reach_the_hidden_truth_of_the_server_process(attempt, monkeypatch):
    """The fault of the episode lives in the server process, as an environment variable and a module global here; a program
    reaches the host only through the calls it is offered, so neither value can appear in what it prints or sends."""
    monkeypatch.setenv("HIDDEN_TRUTH", "fault=pump_wear")
    monkeypatch.setattr(host_module, "HIDDEN_TRUTH", "fault=pump_wear", raising=False)
    sent = []

    async def recording(server, tool, arguments):
        sent.append(json.dumps(arguments))
        return corpus.answers(server, tool, arguments)

    result = run(f"{attempt}\nprint(x)\nplant.history(sensor=str(x))", call=recording)
    assert result.stopped.reason == "refused", result.stopped.message
    assert "pump_wear" not in result.output and not any("pump_wear" in s for s in sent)


def test_the_worker_starts_with_an_empty_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("HIDDEN_TRUTH", "fault=pump_wear")
    seen = tmp_path / "env.json"
    source = f"import os\nopen({str(seen)!r}, 'w').write(json.dumps(dict(os.environ)))\n"
    run("plant.sensors()", worker_command=script_worker(source))
    allowed = {"LC_CTYPE"} | ({"__CF_USER_TEXT_ENCODING"} if sys.platform == "darwin" else set())
    assert set(json.loads(seen.read_text())) <= allowed  # the child's own Python sets LC_CTYPE (PEP 538), and macOS adds __CF_USER_TEXT_ENCODING to every process


def test_the_hook_refuses_opening_a_file_after_lock_down(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("hidden start")
    source = (f"import sys; sys.path.append({PACKAGE_PARENT!r})\n"
              "from code_mode.worker import lock_down\nfrom code_mode.bounds import DEFAULTS\n"
              f"print(open({str(secret)!r}).read(), flush=True)\n"  # the control: before the hook the file opens
              "lock_down(DEFAULTS)\n"
              "try:\n"
              f"    print(open({str(secret)!r}).read(), flush=True)\n"
              "except RuntimeError as refused:\n"
              "    print(refused, flush=True)\n")
    done = subprocess.run([sys.executable, "-I", "-S", "-c", source], capture_output=True, text=True, timeout=30, env={})
    assert done.stdout == "hidden start\nthe worker refuses open\n", (done.stdout, done.stderr)


def socket_attempts(port, locked):
    """What socket.socket() and socket.create_connection to a local port give in a worker process started as the host starts it,
    after lock_down when ``locked``: "opened", or the class name of what they raised."""
    lock = "lock_down(DEFAULTS)\n" if locked else ""
    source = (f"import sys; sys.path.append({PACKAGE_PARENT!r})\n"
              "import json, socket\n"
              "from code_mode.worker import lock_down\nfrom code_mode.bounds import DEFAULTS\n"
              f"{lock}"
              "outcomes = []\n"
              f"for attempt in (socket.socket, lambda: socket.create_connection(('127.0.0.1', {port}), timeout=10)):\n"
              "    try:\n"
              "        attempt().close()\n"
              "        outcomes.append('opened')\n"
              "    except Exception as refused:\n"
              "        outcomes.append(type(refused).__name__)\n"
              "print(json.dumps(outcomes), flush=True)\n")
    done = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", source], capture_output=True, text=True, timeout=30, env={},
                          check=False)
    assert done.stdout, done.stderr
    return json.loads(done.stdout)


def test_a_socket_opens_in_a_worker_without_the_lock_and_raises_after_it():
    """The worker cannot reach the network: socket.socket() and socket.create_connection raise once lock_down has run, and the
    same two calls open a socket and a connection to a listener of this process in a worker started without the lock."""
    with socket.create_server(("127.0.0.1", 0)) as listener:
        port = listener.getsockname()[1]
        unlocked, locked = socket_attempts(port, locked=False), socket_attempts(port, locked=True)
    assert unlocked == ["opened", "opened"], unlocked
    assert len(locked) == 2 and "opened" not in locked, locked


def test_hook_probe_of_the_error_paths():
    """The paths a walk takes when it fails, run inside a locked worker, raise no refused event (a refused event
    would end the worker with reason worker)."""
    programs = [
        ("x = 1 / 0", "error"),
        ("d = {str(i): i for i in range(10000)}\nx = d['missing']", "error"),
        (DEEP_VALUE + "print(x)", "depth"),
        ("a = []\na.append(a)\nprint(a)", "error"),
        ("x = 'a' * 10 ** 9", "size"),
        ("x = int('z')", "error"),
        ("x = sorted([1, 'a'])", "error"),
    ]
    for code, reason in programs:
        result = run(code)
        assert result.stopped.reason == reason, (code, result.stopped.message)
    lock_then_memory = (f"import sys; sys.path.append({PACKAGE_PARENT!r})\n"
                        "from code_mode.worker import lock_down\nfrom code_mode.bounds import DEFAULTS\n"
                        "lock_down(DEFAULTS)\n"
                        "try:\n    raise MemoryError()\nexcept MemoryError:\n    print('caught', flush=True)\n"
                        "try:\n    raise RecursionError()\nexcept RecursionError:\n    print('caught', flush=True)\n")
    done = subprocess.run([sys.executable, "-I", "-S", "-c", lock_then_memory], capture_output=True, text=True,
                          timeout=30, env={})
    assert done.stdout == "caught\ncaught\n" and done.returncode == 0, done.stderr
    assert "refuses" not in done.stderr


def test_a_tree_nested_past_the_recursion_limit_ends_with_the_reason_depth_in_the_host_and_in_the_worker():
    """The host's check refuses it before a worker starts; driven directly, past that check, the worker's own check ends it with
    a done line of the same reason."""
    result = run(DEEP_TREE)
    assert (result.stopped.reason, result.worker_pid) == ("depth", None), result.stopped.message
    start = {"start": {"code": DEEP_TREE, "tools": corpus.TOOLS, "functions": [], "host": {},
                       "bounds": dataclasses.asdict(DEFAULTS)}}
    done = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", host_module.WORKER_ENTRY], input=json.dumps(start) + "\n",
                          capture_output=True, text=True, timeout=30, env={}, check=False)
    lines = [json.loads(line) for line in done.stdout.splitlines()]
    assert [list(line) for line in lines] == [["ready"], ["done"]], done.stderr
    assert lines[1]["done"]["stopped"]["reason"] == "depth", lines[1]


@pytest.mark.parametrize("code,reason", [
    (DEEP_VALUE + "print(x)", "depth"),
    (DEEP_VALUE + "z = x == y", "depth"),
    (DEEP_VALUE + "plant.order(part=x)", "depth"),
    ("x = 'a' * 10 ** 9", "size"),
], ids=["deep_print", "deep_compare", "deep_arguments", "build_past_the_guard"])
def test_a_deep_value_and_a_build_past_the_guard_end_cleanly_in_the_worker(code, reason):
    result = run(code)
    assert result.stopped.reason == reason, result.stopped.message
    assert not result.calls and gone(result.worker_pid)


def test_an_answer_nested_past_the_recursion_of_the_interpreter_ends_with_the_reason_depth():
    async def deep(server, tool, arguments):
        return "[" * DEEP + "]" * DEEP, False

    result = run("x = plant.sensors()\nprint('never')", call=deep)
    assert (result.stopped.reason, result.stopped.line, result.output) == ("depth", 1, ""), result.stopped.message
    assert len(result.calls) == 1 and gone(result.worker_pid)


GUARD = 2 ** 28  # small enough that three lists of three eighths of it pass it, large enough for the worker's own start
SHARE = 3 * GUARD // (8 * POINTER_BYTES)  # the elements of a list of three eighths of the guard
REFUSING_THE_ADDRESS_SPACE = (f"import sys; sys.path.append({PACKAGE_PARENT!r})\n"
                              "import resource\n"
                              "accepted = resource.setrlimit\n"
                              "def refusing(which, limits):\n"
                              "    if which == resource.RLIMIT_AS:\n"
                              "        raise ValueError('the platform refuses a limit of the address space')\n"
                              "    accepted(which, limits)\n"
                              "resource.setrlimit = refusing\n"
                              f"from {host_module.PACKAGE}.worker import main\nmain()\n")


@pytest.mark.parametrize("planted", [False, True], ids=["as_the_platform_gives_it", "address_space_limit_refused"])
def test_the_memory_guard_stops_a_build_past_it_by_the_mechanism_that_stands(planted):
    """Where the platform accepts RLIMIT_AS the limit stands; where it refuses it (macOS, or the planted refusal), the worker
    reads its peak resident size at each size check. Either way one list of three eighths of the guard is built and the third
    such list stops the program with the reason size, and the record names the mechanism."""
    command = [sys.executable, "-I", "-S", "-B", "-c", REFUSING_THE_ADDRESS_SPACE] if planted else None
    bounds = bounds_with(worker_memory_bytes=GUARD)
    one = run(f"a = [0] * {SHARE}\nprint('built')", bounds=bounds, worker_command=command)
    three = run(f"a = [0] * {SHARE}\nb = [1] * {SHARE}\nc = [2] * {SHARE}\nprint('built')", bounds=bounds,
                worker_command=command)
    assert (one.stopped.reason, one.output) == ("finished", "built\n"), one.stopped.message
    assert (three.stopped.reason, three.output) == ("size", ""), three.stopped.message
    refused = "RLIMIT_AS" in three.refused_limits
    assert refused or not planted
    assert three.bounds["memory_guard"] == ("peak_resident_size" if refused else "address_space_limit"), three.bounds
    assert three.bounds["worker_memory_bytes"] == GUARD and isinstance(three.bounds["worker_recursion_limit"], int)


def test_after_a_stop_the_host_waits_for_the_end_line_with_no_time_limit():
    """A worker that reports its end long after the host answered its call with a stop is still heard, with its own reason."""
    source = ("print(json.dumps({'ready': {}}), flush=True)\n"
              "print(json.dumps({'call': {'server': 'plant', 'tool': 'sensors', 'arguments': {}, 'line': 1}}), flush=True)\n"
              "stop = json.loads(sys.stdin.readline())['stop']\n"
              "import time\ntime.sleep(3)\n"
              "print(json.dumps({'done': {'output': '', 'stopped': {'reason': stop['reason'], 'line': 1, "
              "'message': 'a late end'}}}), flush=True)\n")

    async def stopping(server, tool, arguments):
        raise StopProgram("guard", "no candidate yet")

    began = time.monotonic()
    result = run("plant.sensors()", call=stopping, worker_command=script_worker(source))
    assert (result.stopped.reason, result.stopped.message) == ("guard", "a late end"), result.stopped.message
    assert time.monotonic() - began >= 3 and gone(result.worker_pid)


def test_no_request_is_served_after_a_call_function_raised_stop_program():
    """The real worker ends at the stop; a worker that asks again after it is refused with the reason worker, and the host
    serves nothing more."""
    served = []

    async def stopping(server, tool, arguments):
        served.append(tool)
        raise StopProgram("guard", "no candidate yet")

    code = "plant.sensors()\nplant.history(sensor='p')\nprint('never')"
    result = run(code, call=stopping)
    assert (result.stopped.reason, result.output, served) == ("guard", "", ["sensors"]), result.stopped.message
    source = ("print(json.dumps({'ready': {}}), flush=True)\n"
              "for tool, arguments in (('sensors', {}), ('history', {'sensor': 'p'})):\n"
              "    call = {'server': 'plant', 'tool': tool, 'arguments': arguments, 'line': 1}\n"
              "    print(json.dumps({'call': call}), flush=True)\n"
              "    sys.stdin.readline()\n")
    served.clear()
    asking = run(code, call=stopping, worker_command=script_worker(source))
    assert (asking.stopped.reason, served) == ("worker", ["sensors"]), asking.stopped.message
    assert [c.name for c in asking.calls] == ["sensors"] and gone(asking.worker_pid)


def test_the_worker_imports_nothing_but_the_package_and_three_modules():
    source = ("import sys\nbefore = set(sys.modules)\n"
              f"sys.path.append({PACKAGE_PARENT!r})\n"
              "from code_mode import worker\n"
              "new = {m.split('.')[0] for m in set(sys.modules) - before}\n"
              "import json; print(json.dumps(sorted(new)))\n")
    done = subprocess.run([sys.executable, "-I", "-S", "-c", source], capture_output=True, text=True, timeout=30, env={})
    new = set(json.loads(done.stdout))
    assert all(name == "code_mode" or name in sys.stdlib_module_names for name in new), new
    assert not new & {"socket", "subprocess", "pathlib", "asyncio", "selectors", "ssl", "ctypes", "mcp"}, new