"""At most one fit of a models file at a time: ensure_models and write_models fit and write under the lock of the file, a call
that waited behind a fit reads the file that the fit wrote, a current file is read without the lock, a process that may only
read is refused before it asks for the lock, a holder that dies leaves the lock free and two paths do not wait for each other.

Every test runs on a temporary folder with a data file of its own bytes, which the writers only hash. The fit is a stand-in
that returns the format, the hash of the data file it was given and the number of its call, counts how many callers are inside
it at one time and holds its first caller until the test lets it go. A recorder on the name locked as fit_models holds it
notes every request and then asks the real lock; it is set whether or not the module holds that name. The progress of a second
caller is the first event that the recorder or the stand-in notes while the first caller is held, a request for the lock or an
entry into the fit, so no outcome depends on a time. The joins carry a bound only so that a broken tree cannot hang the suite."""
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from CausalDiagnosis.datasets.dataset_loader.recordings import DataFileError
from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.offline import fit_models
from CausalDiagnosis.utils import atomic_writes_and_locks
from CausalDiagnosis.utils.atomic_writes_and_locks import LOCK_SUFFIX, READ_ONLY_TABLES
from CausalDiagnosis.utils.paths import SRC

BOUND = 5  # seconds, the bound of the joins of test_state_lock.py


class StandIn:
    """The fit and the lock as fit_models calls them: the fit returns the format, the hash of its data file and the number of
    its call, and holds its first caller until let_go is set when hold is true; the lock notes each request and then asks the
    real lock. progress is the first event of another caller while the first one is held, "lock" or "fit"."""

    def __init__(self):
        self.hold = True
        self.guard = threading.Lock()
        self.calls = self.inside = self.most_inside = 0
        self.held, self.let_go, self.progressed = threading.Event(), threading.Event(), threading.Event()
        self.progress = None
        self.requests = []

    def _note(self, kind):
        if self.held.is_set() and self.progress is None:
            self.progress = kind
            self.progressed.set()

    def fit(self, facts_path, **options):
        with self.guard:
            self._note("fit")
            self.calls += 1
            call = self.calls
            self.inside += 1
            self.most_inside = max(self.most_inside, self.inside)
        try:
            if call == 1 and self.hold:
                self.held.set()
                self.let_go.wait(BOUND)
            return {"format": fit_models.MODELS_FORMAT, "facts_sha256": fit_models.facts_sha256(facts_path), "call": call}
        finally:
            with self.guard:
                self.inside -= 1

    def locked(self, path):
        with self.guard:
            self.requests.append(Path(path))
            self._note("lock")
        return atomic_writes_and_locks.locked(path)


class Call(threading.Thread):
    """A call in a thread of its own, which keeps what the call returned or the refusal it raised."""

    def __init__(self, function, *args, **kwargs):
        super().__init__(daemon=True)
        self.function, self.call_args, self.call_kwargs = function, args, kwargs
        self.returned = self.raised = None

    def run(self):
        try:
            self.returned = self.function(*self.call_args, **self.call_kwargs)
        except (DataFileError, atomic_writes_and_locks.GeneratedTableMissing) as error:
            self.raised = error


# a process that calls ensure_models with a stand-in fit that appends "in" and "out" with its process id to the log; the first
# reports that it is inside the fit and waits for a line, the second reports its progress, a request for the lock or an entry
# into the fit, and each prints the path that the call returned
CHILD = """
import os
import sys
from pathlib import Path

from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.offline import fit_models
from CausalDiagnosis.utils import atomic_writes_and_locks

path, facts_path, log, role = sys.argv[1:]


def logged(word):
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"{word} {os.getpid()}\\n")


def fit(facts_path, **options):
    logged("in")
    if role == "first":
        print("inside", flush=True)
        sys.stdin.readline()
    else:
        print("progress fit", flush=True)
    logged("out")
    return {"format": fit_models.MODELS_FORMAT, "facts_sha256": fit_models.facts_sha256(facts_path), "pid": os.getpid()}


def locked(lock_path):
    if role == "second":
        print("progress lock", flush=True)
    return atomic_writes_and_locks.locked(lock_path)


fit_models.fit = fit
fit_models.locked = locked
print(fit_models.ensure_models(Path(path), facts_path=Path(facts_path)), flush=True)
"""


@pytest.fixture(autouse=True)
def may_write(monkeypatch):
    monkeypatch.delenv(READ_ONLY_TABLES, raising=False)


@pytest.fixture
def facts(tmp_path):
    path = tmp_path / "recordings.jsonl"
    path.write_text("{}\n", encoding="utf-8")
    return path


@pytest.fixture
def stand_in(monkeypatch, facts):
    """The stand-in fit and the recorder on locked, with the data file of the test as the data file of the asset, which
    write_models takes."""
    standing = StandIn()
    monkeypatch.setattr(fit_models, "fit", standing.fit)
    monkeypatch.setattr(fit_models, "locked", standing.locked, raising=False)
    monkeypatch.setattr(fit_models, "default_facts_path", lambda asset_id=None: facts)
    yield standing
    standing.let_go.set()


@pytest.fixture
def children():
    """Start CHILD processes, each killed at the end of the test if it still runs."""
    started = []

    def start(path, facts_path, log, role):
        env = {name: value for name, value in os.environ.items() if name != READ_ONLY_TABLES}
        env["PYTHONPATH"] = os.pathsep.join([str(SRC.parent), str(SRC)])
        child = subprocess.Popen([sys.executable, "-c", CHILD, str(path), str(facts_path), str(log), role], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, text=True, cwd=str(SRC.parent), env=env)
        started.append(child)
        return child

    yield start
    for child in started:
        if child.poll() is None:
            child.kill()
            child.wait()


def stored(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def second_behind_first(stand_in, first, second):
    """Start the first call, wait until the stand-in holds it inside the fit, start the second, wait for the second's progress
    and let the first go. Both calls are joined before this returns."""
    first.start()
    try:
        assert stand_in.held.wait(BOUND)
        second.start()
        assert stand_in.progressed.wait(BOUND)
    finally:
        stand_in.let_go.set()
        first.join(BOUND)
        if second.ident is not None:
            second.join(BOUND)
    assert not first.is_alive() and not second.is_alive()


def test_a_second_ensure_models_waits_for_the_fit_in_flight_and_reads_its_file(tmp_path, facts, stand_in):
    path = tmp_path / "models.json"
    first, second = Call(fit_models.ensure_models, path, facts_path=facts), Call(fit_models.ensure_models, path, facts_path=facts)
    second_behind_first(stand_in, first, second)
    assert stand_in.progress == "lock"
    assert stand_in.calls == 1 and stand_in.most_inside == 1
    assert first.raised is None and second.raised is None and first.returned == path and second.returned == path
    assert stored(path)["call"] == 1


def test_ensure_models_waits_for_a_write_models_in_flight_and_reads_its_file(tmp_path, facts, stand_in):
    path = tmp_path / "models.json"
    first, second = Call(fit_models.write_models, path), Call(fit_models.ensure_models, path, facts_path=facts)
    second_behind_first(stand_in, first, second)
    assert stand_in.progress == "lock"
    assert stand_in.calls == 1 and stand_in.most_inside == 1
    assert first.raised is None and second.raised is None and first.returned["call"] == 1 and second.returned == path
    assert stored(path)["call"] == 1


def test_write_models_waits_for_an_ensure_models_in_flight_and_then_fits_and_writes_again(tmp_path, facts, stand_in):
    path = tmp_path / "models.json"
    first, second = Call(fit_models.ensure_models, path, facts_path=facts), Call(fit_models.write_models, path)
    second_behind_first(stand_in, first, second)
    assert stand_in.progress == "lock"
    assert stand_in.calls == 2 and stand_in.most_inside == 1
    assert first.raised is None and second.raised is None and first.returned == path and second.returned["call"] == 2
    assert stored(path)["call"] == 2


def test_a_current_file_is_returned_without_asking_for_the_lock(tmp_path, facts, stand_in):
    stand_in.hold = False
    path = tmp_path / "models.json"
    assert fit_models.ensure_models(path, facts_path=facts) == path and stand_in.calls == 1
    stand_in.requests.clear()
    call = Call(fit_models.ensure_models, path, facts_path=facts)
    with atomic_writes_and_locks.locked(path):
        call.start()
        call.join(BOUND)
        waiting = call.is_alive()
    call.join(BOUND)
    assert not waiting and not call.is_alive()
    assert call.raised is None and call.returned == path
    assert stand_in.requests == [] and stand_in.calls == 1


def test_a_process_that_may_only_read_is_refused_before_it_asks_for_the_lock(tmp_path, facts, stand_in, monkeypatch):
    monkeypatch.setenv(READ_ONLY_TABLES, "1")
    path = tmp_path / "models.json"
    with pytest.raises(atomic_writes_and_locks.GeneratedTableMissing):
        fit_models.ensure_models(path, facts_path=facts)
    assert not path.with_name(path.name + LOCK_SUFFIX).exists()
    call = Call(fit_models.ensure_models, path, facts_path=facts)
    with atomic_writes_and_locks.locked(path):
        call.start()
        call.join(BOUND)
        waiting = call.is_alive()
    call.join(BOUND)
    assert not waiting and not call.is_alive() and isinstance(call.raised, atomic_writes_and_locks.GeneratedTableMissing)
    assert stand_in.requests == [] and stand_in.calls == 0 and not path.exists()


def test_a_caller_that_waited_behind_a_fit_on_another_data_file_is_refused_and_fits_nothing(tmp_path, facts, stand_in):
    path, other = tmp_path / "models.json", tmp_path / "other_recordings.jsonl"
    other.write_text('{"other": 1}\n', encoding="utf-8")
    first, second = Call(fit_models.ensure_models, path, facts_path=facts), Call(fit_models.ensure_models, path, facts_path=other)
    second_behind_first(stand_in, first, second)
    assert stand_in.progress == "lock"
    assert first.raised is None and first.returned == path
    assert isinstance(second.raised, DataFileError) and fit_models.REFIT in str(second.raised)
    assert stand_in.calls == 1 and stored(path)["facts_sha256"] == fit_models.facts_sha256(facts) and stored(path)["call"] == 1


def test_two_processes_on_one_path_fit_once_and_the_second_reads_the_first_ones_file(tmp_path, facts, children):
    path, log = tmp_path / "models.json", tmp_path / "fits.log"
    first = children(path, facts, log, "first")
    assert first.stdout.readline().strip() == "inside"
    second = children(path, facts, log, "second")
    progress = second.stdout.readline().strip()
    first.communicate("\n", timeout=BOUND)
    printed, _ = second.communicate(timeout=BOUND)
    assert log.read_text(encoding="utf-8").splitlines() == [f"in {first.pid}", f"out {first.pid}"]
    assert progress == "progress lock"
    assert second.returncode == 0 and printed.splitlines()[-1:] == [str(path)]
    assert stored(path)["pid"] == first.pid


def test_a_holder_killed_inside_the_fit_leaves_the_lock_free_and_no_partial_file(tmp_path, facts, stand_in, children):
    stand_in.hold = False
    path, log = tmp_path / "models.json", tmp_path / "fits.log"
    holder = children(path, facts, log, "first")
    assert holder.stdout.readline().strip() == "inside"
    holder.kill()
    holder.wait(BOUND)
    call = Call(fit_models.ensure_models, path, facts_path=facts)
    call.start()
    call.join(BOUND)
    assert not call.is_alive() and call.raised is None and call.returned == path
    assert stand_in.calls == 1 and stored(path)["call"] == 1
    assert [p.name for p in tmp_path.iterdir() if p.name.endswith(".tmp")] == []


def test_a_fit_on_one_path_does_not_hold_back_a_fit_on_another_path_of_the_folder(tmp_path, facts, stand_in):
    path, other = tmp_path / "models.json", tmp_path / "other_models.json"
    first = Call(fit_models.ensure_models, path, facts_path=facts)
    first.start()
    try:
        assert stand_in.held.wait(BOUND)
        second = Call(fit_models.ensure_models, other, facts_path=facts)
        second.start()
        second.join(BOUND)
        assert not second.is_alive() and second.raised is None and second.returned == other and other.exists()
        assert first.is_alive() and stand_in.inside == 1
    finally:
        stand_in.let_go.set()
        first.join(BOUND)
    assert not first.is_alive() and first.raised is None and first.returned == path
    assert stored(path)["call"] == 1 and stored(other)["call"] == 2
