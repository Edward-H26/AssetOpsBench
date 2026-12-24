"""The host side of a program: run_program checks the program, starts a locked worker, serves every call it asks for through the
host's own call functions, and ends the worker at its end, or at once when the caller cancels it.

The host trusts nothing that comes out of the worker. Every request is checked again (an offered name that is a static call site
of the program, a dict of arguments) before the host issues it. The host sets no time limit and counts no calls: what ends a
program that runs long is the environment's own limit, applied by the caller, which cancels run_program; the worker is then killed
at once. An issued call is never cut short. After the host answers with a stop, it waits for the end line of the worker with no
time limit of its own: a worker receives a stop only as the answer to a call it waits on, and a broken worker closes its pipe,
which the host reads as the reason worker.
"""
import asyncio
import dataclasses
import json
import os
import shutil
import signal
import sys
import tempfile

from .bounds import DEFAULTS
from .checker import check
from .values import ProgramRefused, ProgramStop, answer
from .walker import Stop

__all__ = ["run_program", "ProgramResult", "CallRecord", "StopProgram"]

PACKAGE_PARENT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGE = os.path.basename(os.path.dirname(os.path.abspath(__file__)))
# appended, not prepended, so that no module beside the package can stand in for one of the standard library
WORKER_ENTRY = f"import sys; sys.path.append({PACKAGE_PARENT!r}); from {PACKAGE}.worker import main; main()"


class StopProgram(Exception):
    """Raised by a call function of the host to end the program with its own reason, as a guard of the runner does."""

    def __init__(self, reason, message):
        super().__init__(message)
        self.reason, self.message = reason, message


@dataclasses.dataclass(frozen=True)
class CallRecord:
    kind: str  # "tool" or "host"
    server: str | None
    name: str
    arguments: dict
    line: int | None
    text: str | None  # the raw answer text the host recorded; None for a call whose function raised
    is_error: bool


@dataclasses.dataclass
class ProgramResult:
    output: str
    stopped: Stop
    calls: list
    bounds: dict
    functions: tuple  # FunctionSource of every def of the program, for the host to keep
    refused_limits: tuple = ()
    worker_pid: int | None = None

    def text(self):
        """The one rendering a model reads: what the program printed, then why it stopped when it did not finish."""
        lines = [self.output.rstrip("\n")] if self.output else []
        if self.stopped.reason != "finished":
            lines.append(self.stopped.message)
        return "\n".join(lines)


async def run_program(code, tools, call, *, host=None, host_call=None, functions=(), split_receipt=None, bounds=DEFAULTS,
                      worker_command=None):
    """Run one program. call(server, tool, arguments) -> (text, is_error) and host_call(name, arguments) -> plain value are
    the host's async functions; either may raise StopProgram. worker_command replaces the worker's command line in tests."""
    if host and host_call is None:
        raise ValueError("host functions need a host_call")
    try:
        checked = check(code, tools, functions=functions, host=host, bounds=bounds)
    except ProgramRefused as refused:
        return ProgramResult("", Stop(refused.reason, refused.line, str(refused)), [], bounds.record(), ())
    session = _Session(checked, code, tools, call, host or {}, host_call, functions, split_receipt, bounds)
    command = worker_command or [sys.executable, "-I", "-S", "-B", "-c", WORKER_ENTRY]
    return await session.run(command)


class _WorkerBroke(Exception):
    pass


class _Session:
    def __init__(self, checked, code, tools, call, host, host_call, functions, split_receipt, bounds):
        self.checked, self.code, self.tools, self.call, self.host = checked, code, tools, call, host
        self.host_call, self.split_receipt, self.bounds = host_call, split_receipt, bounds
        self.functions = [f if isinstance(f, dict) else f.as_json() for f in functions]
        self.tool_sites = {(s.server, s.name) for s in checked.call_sites if s.kind == "tool"}
        self.host_sites = {s.name for s in checked.call_sites if s.kind == "host"}
        self.calls, self.stop_sent = [], False
        self.process = None
        self.refused_limits = ()
        self.worker_record = {"worker_recursion_limit": None, "memory_guard": None}
        # one worker line can hold no more than the worker's memory allows it to build
        self.line_limit = bounds.worker_memory_bytes

    async def run(self, command):
        folder = tempfile.mkdtemp(prefix="program-")
        try:
            self.process = await asyncio.create_subprocess_exec(
                *command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                cwd=folder, env={}, start_new_session=True, limit=self.line_limit)
            return await self.serve()
        except _WorkerBroke as broke:
            return self.result(Stop("worker", None, f"the worker broke its protocol ({broke})."), "")
        finally:
            await self.end_worker()
            shutil.rmtree(folder, ignore_errors=True)

    async def serve(self):
        await self.send({"start": {"code": self.code, "tools": self.tools, "functions": self.functions, "host": self.host,
                                   "bounds": dataclasses.asdict(self.bounds)}})
        ready = await self.receive()
        if set(ready) != {"ready"} or not isinstance(ready["ready"], dict):
            raise _WorkerBroke("no ready line")
        self.refused_limits = tuple(ready["ready"].get("refused_limits", ()))
        self.worker_record = {"worker_recursion_limit": ready["ready"].get("recursion_limit"),
                              "memory_guard": ready["ready"].get("memory_guard")}
        while True:
            message = await self.receive()
            if set(message) == {"done"}:
                return self.finished(message["done"])
            if set(message) != {"call"} or not isinstance(message["call"], dict):
                raise _WorkerBroke("an unknown line")
            if self.stop_sent:
                raise _WorkerBroke("a call after a stop")  # the program has ended: no request is served after it
            await self.send(await self.answer(message["call"]))

    def finished(self, done):
        try:
            stopped = Stop(str(done["stopped"]["reason"]), done["stopped"]["line"], str(done["stopped"]["message"]))
            return self.result(stopped, str(done["output"]))
        except (KeyError, TypeError, ValueError):
            raise _WorkerBroke("a malformed done line") from None

    def result(self, stopped, output):
        pid = self.process.pid if self.process else None
        record = {**self.bounds.record(), **self.worker_record}
        return ProgramResult(output, stopped, self.calls, record, self.checked.defined, self.refused_limits, pid)

    async def answer(self, request):
        kind, server, name, arguments = self.validated(request)
        line = request.get("line") if isinstance(request.get("line"), int) else None
        try:
            if kind == "tool":
                text, is_error = await self.call(server, name, arguments)
                text = str(text)
            else:
                value = await self.host_call(name, arguments)
                text, is_error = json.dumps(value, allow_nan=False), False
        except StopProgram as stop:
            self.calls.append(CallRecord(kind, server, name, arguments, line, None, False))
            return self.stop(stop.reason, stop.message)
        except Exception as error:  # a failure of the host's function, reduced to its class name for the program
            self.calls.append(CallRecord(kind, server, name, arguments, line, None, False))
            return self.stop("host", f"the host could not serve {name} ({type(error).__name__}).")
        self.calls.append(CallRecord(kind, server, name, arguments, line, text, bool(is_error)))
        if kind == "host":
            return {"answer": {"value": json.loads(text), "receipt": None, "is_error": False}}
        try:
            return {"answer": answer(text, bool(is_error), self.split_receipt)}
        except ProgramStop as stop:
            return self.stop(stop.reason, stop.message)

    def validated(self, request):
        arguments = request.get("arguments")
        if not isinstance(arguments, dict):
            raise _WorkerBroke("arguments that are no dict")
        if "host" in request:
            if request["host"] not in self.host_sites or self.host_call is None:
                raise _WorkerBroke("a host function its program does not call")
            return "host", None, request["host"], arguments
        pair = (request.get("server"), request.get("tool"))
        if pair not in self.tool_sites:
            raise _WorkerBroke("a tool its program does not call")
        return "tool", pair[0], pair[1], arguments

    def stop(self, reason, message):
        self.stop_sent = True
        return {"stop": {"reason": reason, "message": message}}

    async def send(self, message):
        try:
            line = json.dumps(message, ensure_ascii=True)
        except RecursionError:  # an answer the host read but cannot write again within the interpreter's recursion
            line = json.dumps(self.stop("depth", "the answer is nested too deep for the interpreter to pass on."))
        try:
            self.process.stdin.write((line + "\n").encode())
            await self.process.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            raise _WorkerBroke("the worker closed its input") from None

    async def receive(self):
        """One line of the worker, with no time limit of the host's own, parsed in one handler, so that every failure to read it
        is the worker's."""
        try:
            line = await self.process.stdout.readline()
        except (ValueError, asyncio.LimitOverrunError):
            raise _WorkerBroke("a line above its size limit") from None
        if not line:
            raise _WorkerBroke("the worker ended without an answer")
        return self.parsed(line)

    def parsed(self, line):
        try:
            message = json.loads(line.decode("ascii"))
        except BaseException:  # every failure to read a worker line, RecursionError included, is the worker's
            raise _WorkerBroke("a line that is no JSON object") from None
        if not isinstance(message, dict) or len(message) != 1:
            raise _WorkerBroke("a line that is no JSON object")
        return message

    async def end_worker(self):
        """Kill the worker's process group unless the worker has exited: after done it has nothing left to say, and after a
        broken protocol or a cut of the caller, whose limit ended the episode, it is not heard again and nothing is answered. A
        killed worker exits at once, so the wait that follows ends."""
        process = self.process
        if process is None:
            return
        if process.returncode is None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        await process.wait()
