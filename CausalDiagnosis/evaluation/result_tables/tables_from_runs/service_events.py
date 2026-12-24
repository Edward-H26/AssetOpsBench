"""The events of one attempt of an episode that the table SERVICE_CUTS counts, each class with its unit and with the records it is
read from. A class is a predicate over the records of the attempt and names no dataset, engine or design: the kinds of an error
come from attempt_error_classes.py, the statuses of a failed attempt stand in its ledger, and the end of a cut is the one that
harness.json keeps.

- failed_attempt, per attempt of a model request: a line of the ledger model_failures.jsonl, an attempt that the service failed.
- failed_model_call, per model call: a record of llm_calls.json whose error has a kind of the infrastructure.
- held_at_cut, per attempt of an episode: the cut at the wall limit ended as the service's on a fact of the model service, a failed
  span open, or no failed span and no tool call open, which is the branch of an open model request whose probe generated no token.
- reply_cut, per model call: a record whose reply ended at its room, finish reason length.
- other_failed_model_call, per model call: a record with an error of any other kind.

The registered entry of the table names which classes make an episode cut by the model service; every class is a printed count
whichever set it names."""
from CausalDiagnosis.experiments.episode_runners.attempt_error_classes import (
    INFRASTRUCTURE_KINDS,
    SERVICE,
    kind_of,
)

# the classes in their printed order, each with the unit that its count is over
CLASSES = (("failed_attempt", "model request attempts"), ("failed_model_call", "model calls"), ("held_at_cut", "episode attempts"),
           ("reply_cut", "model calls"), ("other_failed_model_call", "model calls"))
CLASS_NAMES = tuple(name for name, _unit in CLASSES)
TOKEN_COUNT = "tokenize"  # the kind of the record of a token count of the completion route, which reaches no generation of the engine


def held_at_cut(part):
    """1 when the attempt was cut at the wall limit and the cut ended as the service's on a fact of the model service, 0 when it
    was not cut, ended at the wall or ended on an open tool call alone, and None when harness.json does not say which. With the
    facts of the cut on record a failed span open holds it, a tool call open without one does not, and with neither open the end
    of the service came from an open model request whose probe generated no token; a fact that the harness did not take leaves
    it unsaid. A record from before the facts were kept holds it when a probe ran, which happens for an open model request alone."""
    if part is None:
        return None
    if not part.get("wall_limit") or part.get("cut_end") != SERVICE:
        return 0
    facts = part.get("cut_facts")
    if facts is None:
        return 1 if part.get("cut_probe") is not None else None
    if facts.get("failed_span_open"):
        return 1
    if facts.get("failed_span_open") is None or facts.get("tool_call_open") is None:
        return None
    return 0 if facts["tool_call_open"] else 1


def events(calls, failed_lines, harness_part):
    """{class: count} of one attempt from its records: calls, the records of its llm_calls.json, None without the file;
    failed_lines, the lines of its ledger model_failures.jsonl, an empty list without the file, since the client writes a line
    only for a failed attempt; harness_part, its part of harness.json, None without one. A class whose record is missing is None."""
    errors = None if calls is None else [kind_of(call["error"]) for call in calls if call.get("error")]
    return {"failed_attempt": None if failed_lines is None else len(failed_lines),
            "failed_model_call": None if errors is None else sum(1 for kind in errors if kind in INFRASTRUCTURE_KINDS),
            "held_at_cut": held_at_cut(harness_part),
            "reply_cut": None if calls is None else sum(1 for call in calls if call.get("finish_reason") == "length"),
            "other_failed_model_call": None if errors is None else sum(1 for kind in errors if kind not in INFRASTRUCTURE_KINDS)}
