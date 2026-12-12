"""The one guard of the host against one program, copied whole into the record of every run.

worker_memory_bytes keeps the host and the worker alive against a single expression that would exhaust memory. It limits nothing
the agent may do (no count of calls, no time, no size of a program, an argument, an answer or the output), which the
environment's own budget, horizon, step cap and wall limit bound. Every size check follows from it: an operation is refused when
the bytes of what it would build exceed it, counted by the three rules below. No number bounds the work of a walk or the nesting
of a program or a value: a program or a value nested past what the interpreter allows stops with the reason depth, and the
record holds the recursion limit it met."""
import dataclasses
import struct
import sys

POINTER_BYTES = struct.calcsize("P")  # an element of a list, a tuple or a dict is a pointer of the platform
CHARACTER_BYTES = 4  # the widest character a string may hold
BITS_PER_BYTE = 8


@dataclasses.dataclass(frozen=True)
class Bounds:
    # RLIMIT_AS of the worker where the platform accepts it, its peak resident size where not, and the most the host buffers
    # of one line
    worker_memory_bytes: int = 2 ** 30

    def record(self):
        return {**dataclasses.asdict(self), "recursion_limit": sys.getrecursionlimit()}


def element_bytes(count):
    return count * POINTER_BYTES


def character_bytes(count):
    return count * CHARACTER_BYTES


def integer_bytes(bits):
    return bits / BITS_PER_BYTE


DEFAULTS = Bounds()
