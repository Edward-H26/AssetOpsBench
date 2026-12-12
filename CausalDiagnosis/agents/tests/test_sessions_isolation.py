"""A block starts each server isolated (python -I), gives each start its own error log under
hidden/ of the launcher's folder, which holds the error output with every machine path shortened while the raw text lies only in a
private file beside it that no ledger records, and records the return code of every process it started. A start whose driver is
killed leaves its private file alone, from which a step that may run again writes the error log."""
import asyncio
import contextlib
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from CausalDiagnosis.agents.utils import mcp_sessions
from CausalDiagnosis.agents.utils.mcp_sessions import ToolTransportError, open_sessions
from CausalDiagnosis.experiments.episode_runners import attempt_error_classes as failures
from CausalDiagnosis.experiments.episode_runners.run_episodes import run_record
from CausalDiagnosis.experiments.run_verification import run_ledger as ledger

STAND_IN = '''
import os
import sys
from pathlib import Path

Path(FOLDER, NAME + ".isolated").write_text(str(sys.flags.isolated), encoding="utf-8")
print("started " + NAME, file=sys.stderr, flush=True)

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("stand-in-" + NAME, log_level="ERROR")


@mcp.tool()
def ping() -> dict:
    """Answer."""
    return {"ok": True}


@mcp.tool()
def die() -> dict:
    """End the process without an answer."""
    os._exit(3)


mcp.run(transport="stdio")
'''


# a line of a traceback under a made-up root, and the same line as the rule of a machine path writes it (machine_paths.shorten: the
# marker and the last segment)
MADE_UP = '  File "/made_up_root/made_up_env/lib/made_up_module.py", line 7, in made_up_function'
SHORTENED = '  File "\u2026/made_up_module.py", line 7, in made_up_function'


def stand_in(folder, name):
    path = Path(folder) / f"{name}_server.py"
    path.write_text(f"NAME, FOLDER = {name!r}, {str(folder)!r}\n{STAND_IN}", encoding="utf-8")
    return path


def with_error_output(launcher, output):
    """The launcher with a first statement that writes output, bytes, to its error output."""
    head = f"import sys\nsys.stderr.buffer.write({output!r})\nsys.stderr.buffer.flush()\n"
    launcher.write_text(head + launcher.read_text(encoding="utf-8"), encoding="utf-8")
    return launcher


# a driver that opens a block on one server, calls it once, marks that it is inside the block and waits there until it is killed
KILLED_DRIVER = '''
import asyncio
import sys
from pathlib import Path

from CausalDiagnosis.agents.utils.mcp_sessions import open_sessions


async def play(launcher, inside):
    async with open_sessions({"a": launcher}) as sessions:
        await sessions.call("a", "ping", {})
        Path(inside).write_text("inside", encoding="utf-8")
        await asyncio.sleep(600)

asyncio.run(play(Path(sys.argv[1]), sys.argv[2]))
'''


def published_and_private(folder, log):
    """The text of the error log hidden/<log> that the ledger records, and the files beside it, named after it, that no ledger records."""
    hidden = Path(folder) / "hidden"
    private = [p for p in hidden.iterdir() if p.name.startswith(log) and p.name != log and ledger.ignored(Path("hidden") / p.name)]
    return (hidden / log).read_text(encoding="utf-8", errors="replace"), private


def test_each_server_runs_isolated_and_writes_its_own_error_log_per_start(tmp_path):
    async def play():
        async with open_sessions({"a": stand_in(tmp_path, "a")}) as sessions:
            await sessions.call("a", "ping", {})
        return sessions

    first = asyncio.run(play())
    asyncio.run(play())
    assert (tmp_path / "a.isolated").read_text(encoding="utf-8") == "1"
    logs = sorted(p.name for p in (tmp_path / "hidden").iterdir() if not ledger.ignored(Path("hidden") / p.name))
    assert logs == ["a.0.returncode", "a.0.stderr", "a.1.returncode", "a.1.stderr"]
    assert "started a" in (tmp_path / "hidden" / "a.0.stderr").read_text(encoding="utf-8")
    assert set(first.returncodes) == {"a"} and first.returncodes["a"] is not None


def test_the_error_log_shortens_every_machine_path_and_the_raw_text_lies_only_in_a_private_file(tmp_path):
    """A server whose error output names a made-up machine path, started twice: the error log of each start, which the ledger
    records, gives the path as the marker and its last segment, and the raw text lies only in the one file beside it that no ledger
    records."""
    launcher = with_error_output(stand_in(tmp_path, "a"), (MADE_UP + "\n").encode())

    async def play():
        async with open_sessions({"a": launcher}) as sessions:
            await sessions.call("a", "ping", {})

    asyncio.run(play())
    asyncio.run(play())
    for k in (0, 1):
        text, private = published_and_private(tmp_path, f"a.{k}.stderr")
        assert SHORTENED in text and "made_up_root" not in text, text
        assert len(private) == 1 and MADE_UP in private[0].read_text(encoding="utf-8"), private


def test_a_server_that_ends_before_it_answers_leaves_its_error_log_shortened_and_the_block_raises(tmp_path):
    """A server that writes a made-up traceback line and ends before the client's first request: the block raises
    ToolTransportError, as for any server that did not start, and the error log of that start holds the line with its path
    shortened, the raw line lying only in the private file beside it."""
    launcher = tmp_path / "b_server.py"
    launcher.write_text(f"import sys\nprint({MADE_UP!r}, file=sys.stderr, flush=True)\nsys.exit(1)\n", encoding="utf-8")

    async def play():
        async with open_sessions({"b": launcher}):
            pass

    with pytest.raises(ToolTransportError):
        asyncio.run(play())
    text, private = published_and_private(tmp_path, "b.0.stderr")
    assert SHORTENED in text and "made_up_root" not in text, text
    assert len(private) == 1 and MADE_UP in private[0].read_text(encoding="utf-8"), private


def test_an_error_output_that_is_no_utf8_text_ends_the_block_as_any_other_and_lies_whole_in_the_private_file(tmp_path):
    """A server whose error output holds bytes that are no UTF-8 before a made-up machine path: the block ends as for any other
    server, the error log holds the path shortened with each such byte replaced, and the private file holds the raw bytes."""
    raw = b"\xff\xfe " + MADE_UP.encode() + b"\n"
    launcher = with_error_output(stand_in(tmp_path, "c"), raw)

    async def play():
        async with open_sessions({"c": launcher}) as sessions:
            await sessions.call("c", "ping", {})

    asyncio.run(play())
    text, private = published_and_private(tmp_path, "c.0.stderr")
    assert SHORTENED in text and "made_up_root" not in text, text
    assert len(private) == 1 and private[0].read_bytes().startswith(raw), private


def test_a_start_whose_driver_is_killed_leaves_its_raw_text_private_and_setting_its_folder_aside_writes_its_log(tmp_path):
    """A driver killed by SIGKILL while its block is open in an episode folder of a run, its server having written a made-up
    machine path: the start leaves its raw text in the private file alone and no error log, so the evidence of the folder
    (attempt_error_classes.server_evidence) names no such start; setting the folder aside, as a job that takes the run up does
    (run_record.set_aside_unfinished), writes the log with the path shortened, which the ledger records and the evidence reads,
    and a second run of the step (mcp_sessions.publish_left_logs) writes nothing and changes no file."""
    run_dir = tmp_path / "a_run"
    (run_dir / "seed000000").mkdir(parents=True)
    launcher = with_error_output(stand_in(run_dir / "seed000000", "a"), (MADE_UP + "\n").encode())
    inside = tmp_path / "inside"
    driver = subprocess.Popen([sys.executable, "-c", KILLED_DRIVER, str(launcher), str(inside)], start_new_session=True)
    try:
        deadline = time.monotonic() + 120
        while not inside.exists():
            assert driver.poll() is None and time.monotonic() < deadline, "the driver ended or never opened its block"
            time.sleep(0.1)
    finally:
        with contextlib.suppress(ProcessLookupError):  # the group is gone when the driver and its server ended before
            os.killpg(driver.pid, signal.SIGKILL)
        driver.wait()
    hidden = run_dir / "seed000000" / "hidden"
    assert sorted(p.name for p in hidden.iterdir() if p.name.startswith("a.0.")) == ["a.0.stderr.private"]
    assert [e for e in failures.server_evidence(run_dir / "seed000000") if e[0] == "a"] == []
    assert run_record.set_aside_unfinished(run_dir, ["seed000000"], []) == [("seed000000", "seed000000")]
    moved = run_dir / ledger.INTERRUPTED / "seed000000"
    text, private = published_and_private(moved, "a.0.stderr")
    assert SHORTENED in text and "made_up_root" not in text, text
    assert len(private) == 1 and MADE_UP in private[0].read_text(encoding="utf-8"), private
    assert f"{ledger.INTERRUPTED}/seed000000/hidden/a.0.stderr" in ledger.file_hashes(run_dir)
    assert not any(rel.endswith(mcp_sessions.PRIVATE_SUFFIX) for rel in ledger.file_hashes(run_dir))
    assert failures.server_evidence(moved) == [("a", 0, None, False)]
    before = {p: p.read_bytes() for p in run_dir.rglob("*") if p.is_file()}
    assert mcp_sessions.publish_left_logs(run_dir) == [] and {p: p.read_bytes() for p in run_dir.rglob("*") if p.is_file()} == before


def test_a_server_that_writes_no_error_output_leaves_an_empty_log_that_the_evidence_tells_from_a_missing_one(tmp_path):
    """A server that writes nothing to its error output: its start leaves an empty error log and an empty private file, and the
    evidence of the folder names that start with no traceback, where a start without a log, as the killed one above, is not named."""
    launcher = stand_in(tmp_path, "e")
    quiet = launcher.read_text(encoding="utf-8").replace('print("started " + NAME, file=sys.stderr, flush=True)\n', "")
    launcher.write_text(quiet, encoding="utf-8")

    async def play():
        async with open_sessions({"e": launcher}) as sessions:
            await sessions.call("e", "ping", {})

    asyncio.run(play())
    text, private = published_and_private(tmp_path, "e.0.stderr")
    assert text == "" and len(private) == 1 and private[0].read_bytes() == b"", (text, private)
    assert [(server, k, traceback) for server, k, _code, traceback in failures.server_evidence(tmp_path)] == [("e", 0, False)]


def test_the_return_code_of_a_server_that_ended_itself_is_recorded(tmp_path):
    holder = {}

    async def play():
        async with open_sessions({"a": stand_in(tmp_path, "a"), "b": stand_in(tmp_path, "b")}) as sessions:
            holder["sessions"] = sessions
            try:
                await sessions.call("a", "die", {})
            except ToolTransportError:
                pass
            await sessions.call("b", "ping", {})

    try:
        asyncio.run(play())
    except ToolTransportError:
        pass  # a server that ended under the caller may break the block, which still records the codes
    assert holder["sessions"].returncodes.get("a") == 3
    assert (tmp_path / "hidden" / "a.0.returncode").read_text(encoding="utf-8") == "3\n"
