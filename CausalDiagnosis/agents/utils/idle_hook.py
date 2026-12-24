"""The idle hook of every design: at the end of each outer iteration of an agent (a planning
turn, a ReAct round, a supervisor step) the design calls iteration_end(acted), acted being whether the iteration made a counted
call of the environment. An iteration that made none takes one no_call step: a counted call of the episode that the thinking
clock charges at its entry, with no cycles handed over by the harness, that counts one step of the step cap, settles no visit
and logs the event no_call. The driver binds the episode's no_call entry around the runner (bound); outside an episode the hook
does nothing. The binding is module-wide, so a port that plays its steps in a thread reaches it, as CausalDiagnosis.utils.model_request_retry's deadline.

The answer of a no_call step lists the notifications of its own cycles like the answer of any call, and no later answer lists
them again, so the entry hands it to the hook's inbox (deliver), and the design that took the step reads it (take) before its
next model request, as ARE's agent loop pulls its notifications before each step."""
import asyncio
from contextlib import contextmanager

_NO_CALL = None
_INBOX = None  # the answers of the bound episode's no_call steps that no design has taken yet, None outside an episode


@contextmanager
def bound(no_call):
    """Bind the episode's no_call entry, a zero-argument callable that sends one no_call step, delivers its answer and returns
    True when the environment ended the episode with it. The episode starts with an empty inbox, and what is left in it is
    dropped when the binding exits."""
    global _NO_CALL, _INBOX
    before, (_NO_CALL, _INBOX) = (_NO_CALL, _INBOX), (no_call, [])
    try:
        yield
    finally:
        _NO_CALL, _INBOX = before


def no_call():
    """One no_call step of the bound episode: True when the environment ended the episode with it, False outside an episode."""
    return bool(_NO_CALL()) if _NO_CALL is not None else False


def deliver(answer):
    """The entry hands over the answer of the no_call step it just sent, as the text that the server of the row writes for an
    answer: the envelope on the rig rows, the body and the receipt line on the rows of AssetOpsBench."""
    if _INBOX is not None:
        _INBOX.append(answer)


def take():
    """The answers delivered since the last take, oldest first, which leave the inbox; an empty list outside an episode."""
    global _INBOX
    if _INBOX is None:
        return []
    answers, _INBOX = _INBOX, []
    return answers


def iteration_end(acted):
    """The end of an outer iteration: a no_call step where it made no counted call. Returns True when the episode ended."""
    return False if acted else no_call()


async def aiteration_end(acted):
    """iteration_end for an asynchronous design; the step runs in a thread so the event loop of the runner keeps serving."""
    return False if acted else await asyncio.to_thread(no_call)
