"""The lock of CausalDiagnosis.utils.atomic_writes_and_locks.locked: a POSIX record lock on the whole lock file, which excludes the
processes of a machine and the machines that share a file system that honors record locks across machines, taken behind a mutex
per real path of the lock file, which excludes the threads of a process. A record lock belongs to the process and ends with any
close of the file in that process, so the probe that asks for it without waiting runs in a child, which holds no lock on the file.
Children start with the interpreter of the test and import the locking function of this tree. Pipes and thread events set
their order, and a lines file beside a locked file records the order in which the bodies ran. Each test takes only its
temporary folder, so that a script can also call the tests one by one without pytest."""
import errno
import fcntl
import os
import signal
import subprocess
import sys
import threading
from contextlib import contextmanager

import pytest

from CausalDiagnosis.experiments.run_verification import run_ledger as ledger
from CausalDiagnosis.experiments.run_verification import verify_results_folder
from CausalDiagnosis.utils import atomic_writes_and_locks
from CausalDiagnosis.utils.atomic_writes_and_locks import LOCK_SUFFIX, locked
from CausalDiagnosis.utils.paths import ROOT, SRC

PROCESSES = 4  # the processes that add to one counter at once
THREADS = 4  # the threads of each of two processes that add to one counter, every second one through a linked folder
ROUNDS = 25  # the additions of each thread that adds
REPEATS = 5  # the repetitions of the shape in which the kernel counts two threads of one process as one owner
DEADLOCKS = 3  # the deadlocks that the stand-in of the lock call reports before it asks the real call
WAIT = 0.3  # how long a second thread is seen to wait, as test_state_lock.py waits
JOIN = 5  # how long a thread that may take the lock is joined, as test_state_lock.py joins
CHILD_ENV = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in (str(ROOT), str(SRC), os.environ.get("PYTHONPATH", "")) if p)}

# the start of every child that locks: the locking function of this tree, and the note of a word in the lines file beside a file
PRELUDE = """\
import sys
import threading
from pathlib import Path

from CausalDiagnosis.utils.atomic_writes_and_locks import locked


def note(path, word):
    with open(path.with_name(path.name + ".lines"), "a") as lines:
        lines.write(word + "\\n")
"""

# each thread adds one to the counter at its path ROUNDS times under the lock, with an "in" and an "out" line inside the body;
# the child says "ready" once its threads have started
ADDER = PRELUDE + """
rounds, counters = int(sys.argv[1]), [Path(name) for name in sys.argv[2:]]


def add(counter):
    for _ in range(rounds):
        with locked(counter):
            note(counter, "in")
            counter.write_text(str(int(counter.read_text()) + 1))
            note(counter, "out")


threads = [threading.Thread(target=add, args=(counter,)) for counter in counters]
for thread in threads:
    thread.start()
print("ready", flush=True)
for thread in threads:
    thread.join()
"""

# takes the lock, says "held" and keeps it until its input ends or it is killed
HOLDER = PRELUDE + """
with locked(sys.argv[1]):
    print("held", flush=True)
    sys.stdin.read()
"""

# the other process of the cycle: it holds a and says "asks b" just before it waits for b, which a thread of the test holds
CYCLE_PARTNER = PRELUDE + """
a, b = Path(sys.argv[1]), Path(sys.argv[2])
with locked(a):
    note(a, "in")
    print("asks b", flush=True)
    with locked(b):
        note(b, "in")
        note(b, "out")
    note(a, "out")
"""

# a record lock on the whole lock file, asked without waiting: refused (EACCES or EAGAIN) while another process holds the lock
PROBE = """\
import errno
import fcntl
import sys

with open(sys.argv[1], "a") as lock:
    try:
        fcntl.lockf(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        if error.errno not in (errno.EACCES, errno.EAGAIN):
            raise
        print("refused")
    else:
        print("taken")
"""


def lock_file(path):
    return path.with_name(path.name + LOCK_SUFFIX)


def probe(path):
    """"refused" or "taken": the answer to the probe of the lock file of path, asked by a child that holds no lock on it."""
    return subprocess.run([sys.executable, "-c", PROBE, str(lock_file(path))], capture_output=True, text=True, check=True).stdout.strip()


def child(script, *arguments):
    """A child that runs script with arguments, with pipes for its input and its output."""
    return subprocess.Popen([sys.executable, "-c", script, *map(str, arguments)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            text=True, env=CHILD_ENV)


def ended(process):
    """The exit code of a child once its input is closed and its output is read to the end."""
    process.communicate()
    return process.returncode


def note(path, word):
    with open(path.with_name(path.name + ".lines"), "a") as lines:
        lines.write(word + "\n")


def notes(path):
    return path.with_name(path.name + ".lines").read_text().split()


def taken_in_a_thread(path):
    """Whether another thread of this process takes and leaves locked(path) within the join of test_state_lock.py."""
    entered = threading.Event()

    def enter():
        with locked(path):
            entered.set()

    thread = threading.Thread(target=enter)
    thread.start()
    thread.join(JOIN)
    return entered.is_set() and not thread.is_alive()


@contextmanager
def lock_call_failing(*codes):
    """The lock call as the locking module makes it (fcntl.lockf) replaced by a stand-in that fails with each error code in turn
    when it is asked for the lock and then asks the real call; yields the list of those asks and puts the real call back."""
    module = atomic_writes_and_locks.fcntl
    real, asked = module.lockf, []

    def stand_in(fd, operation, *args):
        if operation & fcntl.LOCK_EX:
            asked.append(operation)
            if len(asked) <= len(codes):
                code = codes[len(asked) - 1]
                raise OSError(code, os.strerror(code))
        return real(fd, operation, *args)

    module.lockf = stand_in
    try:
        yield asked
    finally:
        module.lockf = real


def test_processes_that_add_at_once_under_the_lock_keep_every_addition(tmp_path):
    """Several processes add one to a counter many times each under the lock: the counter ends at the number that one process
    alone reaches with all the additions, and the in and out lines of the bodies alternate."""
    counter = tmp_path / "counter"
    counter.write_text("0")
    with locked(counter):  # the adders start while this process holds the lock, so that all of them ask for it at once
        adders = [child(ADDER, ROUNDS, counter) for _ in range(PROCESSES)]
        assert [adder.stdout.readline() for adder in adders] == ["ready\n"] * PROCESSES
    assert [ended(adder) for adder in adders] == [0] * PROCESSES
    assert int(counter.read_text()) == PROCESSES * ROUNDS and notes(counter) == ["in", "out"] * (PROCESSES * ROUNDS)


def test_threads_of_two_processes_keep_every_addition_also_through_a_linked_folder(tmp_path):
    """The threads of two processes add one to a counter many times each under the lock, every second thread naming the counter
    through a symbolic link to its folder: the counter ends at the number of all additions and the lines alternate, so the
    threads of a process exclude each other and two names of one lock file are one lock."""
    folder, link = tmp_path / "folder", tmp_path / "link"
    folder.mkdir()
    link.symlink_to(folder, target_is_directory=True)
    counter = folder / "counter"
    counter.write_text("0")
    names = [(link if k % 2 else folder) / counter.name for k in range(THREADS)]
    with locked(counter):
        adders = [child(ADDER, ROUNDS, *names) for _ in range(2)]
        assert [adder.stdout.readline() for adder in adders] == ["ready\n"] * 2
    assert [ended(adder) for adder in adders] == [0, 0]
    assert int(counter.read_text()) == 2 * THREADS * ROUNDS and notes(counter) == ["in", "out"] * (2 * THREADS * ROUNDS)


def test_a_second_thread_neither_enters_nor_closes_the_lock_file_while_a_thread_holds_it(tmp_path):
    """While one thread holds the lock, a second thread of the process that asks for it waits, and the record lock of the holder
    stays, which a close of the lock file by the second thread would drop; once the holder leaves, the second thread enters."""
    path = tmp_path / "state.json"
    entered = threading.Event()

    def second():
        with locked(path):
            entered.set()

    thread = threading.Thread(target=second)
    with locked(path):
        thread.start()
        thread.join(WAIT)
        entered_while_held, answer = entered.is_set(), probe(path)
    thread.join()
    assert not entered_while_held and answer == "refused" and entered.is_set()


def test_a_deadlock_that_the_kernel_counts_across_two_threads_of_a_process_ends_with_every_body_run(tmp_path):
    """The shape in which the kernel counts two threads of one process as one owner: a thread of this process holds b, another
    process holds a and waits for b, and a second thread of this process asks for a. In every repetition every body runs and no
    call raises, and the in and out lines of each file alternate."""
    a, b = tmp_path / "a", tmp_path / "b"
    for _ in range(REPEATS):
        raised, asking = [], threading.Event()

        def second():
            asking.set()
            try:
                with locked(a):
                    note(a, "in")
                    note(a, "out")
            except Exception as error:
                raised.append(error)

        thread = threading.Thread(target=second)
        with locked(b):
            note(b, "in")
            partner = child(CYCLE_PARTNER, a, b)
            assert partner.stdout.readline() == "asks b\n"
            thread.start()
            asking.wait()
            note(b, "out")
        thread.join()
        assert ended(partner) == 0 and raised == []
    assert notes(a) == notes(b) == ["in", "out"] * (2 * REPEATS)


def test_the_walk_of_a_run_folder_keeps_the_lock_that_a_close_of_the_lock_file_drops(tmp_path):
    """While this process holds the lock of a file of a run folder, the walk of the ledger and the check of the folder leave its
    record lock in place, since they skip lock files before any open; an open and a close of the lock file by this process then
    drop it, so the hazard that the walk avoids exists where the test runs."""
    run_dir = tmp_path / "a_run"
    path = run_dir / "seed000000" / "episode.json"
    with locked(path):
        path.write_text("{}\n", encoding="utf-8")
        before = probe(path)
        walked = set(ledger.file_hashes(run_dir)), set(verify_results_folder.current_files(run_dir))
        after_walk = probe(path)
        with open(lock_file(path), "rb"):
            pass
        after_close = probe(path)
    assert walked == ({"seed000000/episode.json"}, {"seed000000/episode.json"})
    assert (before, after_walk, after_close) == ("refused", "refused", "taken")


def test_the_lock_of_a_killed_holder_is_free(tmp_path):
    """A child that holds the lock is killed with SIGKILL: the lock ends with its process, and this process takes it."""
    path = tmp_path / "state.json"
    holder = child(HOLDER, path)
    assert holder.stdout.readline() == "held\n"
    holder.send_signal(signal.SIGKILL)
    assert ended(holder) == -signal.SIGKILL
    with locked(path):
        pass


@pytest.mark.skipif(os.geteuid() == 0, reason="root opens a file in a folder that it may not write")
def test_an_open_that_fails_leaves_the_lock_free(tmp_path):
    """locked() on a path whose folder may not be written raises the error of the open, and once the folder may be written another
    thread of the process takes the lock, so the call that failed holds nothing."""
    folder = tmp_path / "read_only"
    folder.mkdir()
    folder.chmod(0o500)
    try:
        with pytest.raises(OSError):
            with locked(folder / "state.json"):
                pass
    finally:
        folder.chmod(0o700)
    assert taken_in_a_thread(folder / "state.json")


def test_a_record_lock_is_refused_while_another_process_holds_the_lock(tmp_path):
    """While a child holds the lock, the probe of the lock file is refused."""
    path = tmp_path / "state.json"
    holder = child(HOLDER, path)
    assert holder.stdout.readline() == "held\n"
    answer = probe(path)
    assert ended(holder) == 0 and answer == "refused"


def test_a_deadlock_that_the_kernel_reports_is_asked_again_until_the_lock_is_taken(tmp_path):
    """With the lock call failing a few times with EDEADLK, which the kernel also reports where no deadlock exists, locked() asks
    again each time: its body runs once, and the call was asked once more for the lock than it failed."""
    body = []
    with lock_call_failing(*[errno.EDEADLK] * DEADLOCKS) as asked:
        with locked(tmp_path / "state.json"):
            body.append(True)
    assert body == [True] and len(asked) == DEADLOCKS + 1


def test_a_lock_call_that_fails_raises_and_leaves_the_lock_free(tmp_path):
    """With the lock call failing once with ENOLCK, locked() raises that error instead of going on without a lock, and with the
    real call back another thread of the process takes the lock, so the file was closed and the mutex released."""
    path = tmp_path / "state.json"
    with lock_call_failing(errno.ENOLCK) as asked:
        with pytest.raises(OSError) as raised:
            with locked(path):
                pass
    assert raised.value.errno == errno.ENOLCK and len(asked) == 1 and taken_in_a_thread(path)
