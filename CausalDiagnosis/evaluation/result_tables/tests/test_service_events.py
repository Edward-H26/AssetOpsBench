"""service_events.py: the classes of the events of one attempt agree with the columns of the harness on records drawn at random
(P1), each class is read from its own record and is None when that record is missing, and the branches of held_at_cut follow the
end of the cut that harness.json keeps."""
import random

import pytest

from CausalDiagnosis.evaluation.result_tables.tables_from_runs import service_events
from CausalDiagnosis.experiments.episode_runners import (
    attempt_error_classes as failures,
)
from CausalDiagnosis.experiments.episode_runners.run_episodes import harness_rule

# one error text of each kind that a record of llm_calls.json can hold, the infrastructure's and the others
ERRORS = ("APIConnectionError: Connection error.", "InternalServerError: Error code: 503", "WallLimit: the episode passed 1800 s",
          "BadRequestError: Error code: 400 - the prompt is longer than the context", "ValueError: made up")


def drawn_calls(rng):
    """A made-up llm_calls.json of an attempt: calls that answered, some cut at their room, and calls with an error of each kind."""
    calls = []
    for _ in range(rng.randrange(0, 12)):
        call = {"input_tokens": rng.randrange(1, 100)}
        if rng.random() < 0.3:
            call["error"] = rng.choice(ERRORS)
        else:
            call["finish_reason"] = rng.choice(("stop", "length"))
        calls.append(call)
    return calls


@pytest.mark.parametrize("seed", range(20))
def test_the_classes_agree_with_the_columns_of_the_harness_on_records_drawn_at_random(seed):
    """P1 on the attempt that stands: the reply cuts equal cut_replies, the failed attempts equal the lines of the ledger, and the two
    classes of failed model calls together equal the call records with an error, the model calls of failed_calls without a tool call.
    The control is the split itself: an error of the infrastructure falls in the first class alone."""
    rng = random.Random(seed)
    calls, lines = drawn_calls(rng), [{"status": 503} for _ in range(rng.randrange(0, 4))]
    found = service_events.events(calls, lines, None)
    assert found["reply_cut"] == harness_rule.cut_replies(calls)
    assert found["failed_attempt"] == len(lines)
    assert found["failed_model_call"] + found["other_failed_model_call"] == harness_rule.failed_calls(calls, [])
    one = service_events.events([{"error": ERRORS[0]}], [], None)
    assert (one["failed_model_call"], one["other_failed_model_call"]) == (1, 0)
    assert failures.kind_of(ERRORS[0]) in failures.INFRASTRUCTURE_KINDS


def test_a_class_whose_record_is_missing_is_not_recorded():
    """Without llm_calls.json the three classes of model calls are None, without harness.json the cut is None, and a missing ledger
    of failed attempts, which the client writes only for a failed attempt, counts none."""
    found = service_events.events(None, [], None)
    assert (found["failed_model_call"], found["reply_cut"], found["other_failed_model_call"], found["held_at_cut"]) == (None, None, None, None)
    assert found["failed_attempt"] == 0
    assert set(found) == set(service_events.CLASS_NAMES)


@pytest.mark.parametrize("part, held", [
    ({"wall_limit": False, "cut_end": ""}, 0),
    ({"wall_limit": True, "cut_end": failures.AGENT}, 0),
    ({"wall_limit": True, "cut_end": failures.SERVICE, "cut_facts": {"failed_span_open": True, "tool_call_open": True, "model_request_open": False}}, 1),
    ({"wall_limit": True, "cut_end": failures.SERVICE, "cut_facts": {"failed_span_open": False, "tool_call_open": True, "model_request_open": False}}, 0),
    ({"wall_limit": True, "cut_end": failures.SERVICE, "cut_facts": {"failed_span_open": False, "tool_call_open": False, "model_request_open": True}}, 1),
    ({"wall_limit": True, "cut_end": failures.SERVICE, "cut_facts": {"failed_span_open": None, "tool_call_open": False, "model_request_open": True}}, None),
    ({"wall_limit": True, "cut_end": failures.SERVICE, "cut_probe": {"ok": False}}, 1),
    ({"wall_limit": True, "cut_end": failures.SERVICE}, None),
    (None, None)])
def test_held_at_cut_follows_the_end_of_the_cut_and_its_facts(part, held):
    """A failed span open holds the cut for the model service, a tool call open without one does not, neither open is the branch
    of an open model request, a fact not taken leaves it unsaid, and a record from before the facts holds it where a probe ran."""
    assert service_events.held_at_cut(part) == held
