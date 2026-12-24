"""A seeded fuzz over the corpus: mutants of the good programs and of the attempts are each refused by the check, finish, stop
with a listed reason within the bounds, or run until the time limit that stands in for the environment's own limit ends them. No
mutant raises anything but ProgramRefused."""
import random
import signal

import pytest

from CausalDiagnosis.utils.code_mode.checker import ProgramRefused

from . import corpus
from .helpers import bounds_with, walk_program

REASONS = {"finished", "error", "size", "depth", "tool_error"}
SEED = 20261114
MUTANTS = 2000
SECONDS = 0.1  # the time limit of one mutant's walk, which stands in for the environment's limit
INSERTS = ["__class__", "__dict__", ".__self__", " ** 9 ** 9", " * 10 ** 9", "lambda: 1", "(x := 1)", "{1}",
           "while True: pass", "import os", "open('f')", "eval('1')", "set()", "[x for x in range(10 ** 6)]", "**{}",
           "*a", "yield", "global q", "del x", "f'{x:{y}}'", "%s", "\x00", "async ", "await ", "x.y = 1",
           "call(n, 'history', {})", "plant", "print", "receipt", "(" * 50, "[" * 50, "'a'.format(1)", "is 1"]
FRAGMENTS = [line for _, code, *_ in corpus.GOOD + corpus.STOPPED for line in code.splitlines() if line.strip()]


def mutate(rng, code):
    lines = code.splitlines() or [""]
    choice = rng.randrange(5)
    index = rng.randrange(len(lines))
    if choice == 0:
        position = rng.randrange(len(lines[index]) + 1)
        lines[index] = lines[index][:position] + rng.choice(INSERTS) + lines[index][position:]
    elif choice == 1:
        lines.insert(index, rng.choice(FRAGMENTS))
    elif choice == 2 and len(lines) > 1:
        del lines[index]
    elif choice == 3:
        tokens = lines[index].split(" ")
        rng.shuffle(tokens)
        lines[index] = " ".join(tokens)
    else:
        lines[index] = lines[index].replace("(", rng.choice(["((", "[", "("]), 1)
    return "\n".join(lines)


class TimeUp(BaseException):
    """Raised by the timer of one walk, past every handler of the walker, as the environment's limit cancels a run."""


def time_up(*_):
    raise TimeUp


def walk_until_the_time_limit(code, bounds):
    """The reason a mutant's walk stopped, or "time" when it ran past SECONDS. The timer fires once, so a stop that lands in the
    inner finally still ends here."""
    previous = signal.signal(signal.SIGALRM, time_up)
    try:
        signal.setitimer(signal.ITIMER_REAL, SECONDS)
        try:
            outcome, _ = walk_program(code, bounds)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
        return outcome.stopped.reason
    except TimeUp:
        return "time"
    finally:
        signal.signal(signal.SIGALRM, previous)


def programs():
    rng = random.Random(SEED)
    seeds = [code for _, code, *_ in corpus.GOOD + corpus.STOPPED + corpus.REFUSED]
    for _ in range(MUTANTS):
        code = rng.choice(seeds)
        for _ in range(rng.randrange(1, 4)):
            code = mutate(rng, code)
        yield code


def test_every_mutant_is_refused_or_bounded():
    bounds = bounds_with(worker_memory_bytes=2 ** 16)
    counts = {"refused": 0}
    for code in programs():
        try:
            reason = walk_until_the_time_limit(code, bounds)
        except ProgramRefused as refused:
            assert str(refused).startswith("line "), code
            counts["refused"] += 1
            continue
        except Exception as error:  # any other escape is the failure this test exists to find
            pytest.fail(f"{type(error).__name__}: {error} on {code!r}")
        assert reason in REASONS | {"time"}, (code, reason)
        counts[reason] = counts.get(reason, 0) + 1
    assert counts["refused"] > MUTANTS // 4 and counts.get("finished", 0) > 0, counts
