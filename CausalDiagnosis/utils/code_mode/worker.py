"""The child process that walks one program and asks its host for every call over its standard streams.

The host starts it with python -I -S -B, an empty environment and an empty working folder; it inherits no file but its three
standard streams. Everything it needs is imported before lock_down, which sets the limits the platform accepts and installs an
audit hook that refuses every event but the parse of the program. The hook is a second line of defense: what keeps a program in
bounds is the language, which the program check enforces before anything runs. Where the platform refuses a limit of the address
space, the walk reads the worker's peak resident size at each size check instead and stops against the same
worker_memory_bytes; the ready line names the mechanism that stood. One JSON object per line: the host sends start, then one
answer or stop per call; the worker sends ready, one call per request, and done.
"""
import json
import resource
import sys

from .bounds import Bounds
from .checker import KEPT_FILE, PROGRAM_FILE, check
from .values import ProgramRefused
from .walker import HostStop, walk

# The events a walk fires, recorded by tests/test_worker.py::test_hook_probe_of_the_error_paths with a recording hook over
# finished programs, run-time errors, deep values, a large KeyError message and the exit: the parse of the program and the
# id() that values.check_nesting uses to find a value that holds itself.
PARSE_EVENT = "compile"
PARSED_FILES = (PROGRAM_FILE, KEPT_FILE)
ALLOWED_EVENTS = frozenset({"builtins.id"})


def lock_down(bounds):
    """Set every limit the platform accepts and install the hook. Returns the names of the limits the platform refused."""
    limits = [("RLIMIT_NOFILE", 3), ("RLIMIT_NPROC", 0), ("RLIMIT_FSIZE", 0), ("RLIMIT_AS", bounds.worker_memory_bytes)]
    refused = []
    for name, value in limits:
        try:
            resource.setrlimit(getattr(resource, name), (value, value))
        except (ValueError, OSError, AttributeError):
            refused.append(name)
    sys.addaudithook(_refuse_all_but_parsing)
    return refused


def _refuse_all_but_parsing(event, args):
    if event in ALLOWED_EVENTS or (event == PARSE_EVENT and len(args) > 1 and args[1] in PARSED_FILES):
        return
    raise RuntimeError(f"the worker refuses {event}")


def main():
    try:
        start = _receive()["start"]
        bounds = Bounds(**start["bounds"])
        refused = lock_down(bounds)
        guard = "peak_resident_size" if "RLIMIT_AS" in refused else "address_space_limit"
        _send({"ready": {"refused_limits": refused, "memory_guard": guard, "recursion_limit": sys.getrecursionlimit()}})
        _send({"done": _walk(start, bounds, peak_resident_bytes if guard == "peak_resident_size" else None)})
    except BaseException as error:  # whatever ended the worker is reported by its class name only
        try:
            _send({"done": {"output": "", "stopped": {"reason": "worker", "line": None,
                                                       "message": f"the worker stopped ({type(error).__name__})."}}})
        except BaseException:  # the host is gone; nothing is left to tell
            pass
        sys.exit(1)


def peak_resident_bytes():
    """The peak resident size of this process in bytes: getrusage counts kibibytes on Linux and bytes on macOS."""
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak if sys.platform == "darwin" else peak * 1024


def _walk(start, bounds, peak_resident):
    try:
        checked = check(start["code"], start["tools"], functions=start["functions"], host=start["host"], bounds=bounds)
    except ProgramRefused as refused:
        return {"output": "", "stopped": {"reason": refused.reason, "line": refused.line, "message": str(refused)}}
    outcome = walk(checked, _call_tool, bounds, _host_call, peak_resident)
    stopped = outcome.stopped
    return {"output": outcome.output,
            "stopped": {"reason": stopped.reason, "line": stopped.line, "message": stopped.message}}


def _call_tool(server, tool, arguments, line):
    _send({"call": {"server": server, "tool": tool, "arguments": arguments, "line": line}})
    return _answer()


def _host_call(name, arguments, line):
    _send({"call": {"host": name, "arguments": arguments, "line": line}})
    return _answer()["value"]


def _answer():
    reply = _receive()
    if "stop" in reply:
        raise HostStop(reply["stop"]["reason"], reply["stop"]["message"])
    return reply["answer"]


def _receive():
    line = sys.stdin.readline()
    if not line:
        raise EOFError("the host closed the stream")
    return json.loads(line)


def _send(message):
    sys.stdout.write(json.dumps(message, ensure_ascii=True) + "\n")
    sys.stdout.flush()
