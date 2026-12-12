"""The steps offered to the model in a next-step turn (CausalDiagnosis/docs/general-agent-plan.md, section The check): after two turns
in a row that made no counted call, the controller asks the model for one step out of a list in place of a plan, and every step of
the list makes a call on the board as it stands. The list reads the table of the episode, the forms of the expectations, the facts
and the board, and no name of an asset or a tool.

Three sources feed it: the steps of the model's latest plan without their expectations; the declared forms of every row that a step
can name, one for every combination of the values that the declaration gives its arguments; and the completion steps of the repair,
the wait to the cycle that verifies it and the read that verifies it, which the rule's plan writes too (completion_steps). Every raw
form goes through the reader of a plan step, so an offered step is a step as the reader builds it. A step is offered when it does
not stand and is no recall, the plan of that one step passes the plan check, and, for the step that ends the episode, the finish
guard of the controller holds nothing. The order is the steps of the latest plan in plan order, then the declared forms in table
order with the values in the order of the facts and the ranks ascending, each completion step right after the declared form of its
tool whose arguments it shares; a step that appears twice keeps its first place. The list has no bound of its own, and building it
changes no board."""
import json
from dataclasses import dataclass
from itertools import product

from . import order_rule, plan_schema
from .plan_check import check_plan
from .reply_parser import ALARM, _facts_at, read_step
from .standing import Walked, standing


@dataclass(frozen=True)
class Offered:
    """One offered step and the rank of the candidate that the plan of that step follows, or None."""
    step: plan_schema.Step
    follow: int = None

    def to_json(self):
        return {"step": step_line(self.step), "follow": self.follow}


def step_line(step):
    """A step in the JSON form that a plan writes it in, which the reader of a plan step reads back to the step: its tool, its
    arguments with the rank of a diagnosis under candidate, and the identifiers it cites; no expectation, since the reply to a
    next-step request states none."""
    args = dict(step.args)
    if step.candidate is not None:
        args["candidate"] = step.candidate
    return {"tool": step.tool, "args": args, **({"evidence": list(step.evidence)} if step.evidence else {})}


def completion_steps(board, components=(), after_step=False):
    """The steps that complete the repair of the board and of the orders on components that a plan places before them, as the board's
    completion gives them (Board.completion): the wait to the first cycle that verifies, where a wait is served and that cycle lies
    ahead, and the read of the verification group that verifies the repair, whose cycles play to the close where no wait is served.
    after_step says that a step of the plan comes before those orders. The controller verifies a repair only on a reading that a plan
    names, so the rule's plan writes these steps and the next-step turn offers them."""
    components = list(components)
    tail = board.completion(components, commit=False, after_step=after_step)
    steps = []
    if tail.first is not None and tail.first > board.time and "wait" not in board.unserved:
        steps.append(plan_schema.Step(plan_schema.TOOL_OF_HANDLER["wait"], {"timeout": tail.first - board.time}, {"no_event": [ALARM]}, []))
    if tail.reads:
        cycles = max(1, tail.cycles // board.forward_read) if board.forward_read else 1
        steps.append(plan_schema.Step(plan_schema.TOOL_OF_HANDLER["read"], {"sensor_group": board.verification_group(board.repaired(components)),
                                                                            "cycles": cycles}, {}, []))
    return steps


def declared_forms(board, table):
    """The declared forms: the raw steps of every row that a step can name (not advice, not withheld), in table order, one for every combination of
    the values that the declaration gives its arguments, in the order of the arguments in the listed schema. An argument under values
    takes each legal value at its path of the facts, in their order; the argument of each also takes the empty value that stands for
    every legal value; the candidate arguments of a commit write give way to the rank of each candidate of the board, ascending. An
    argument under omitted or fills is left out, which the reader then writes, and so is an argument under none of these keys, which
    the reader refuses where the listing requires it. Before the profile the facts hold no legal value."""
    ranks = [candidate["rank"] for candidate in board.candidates()]
    forms = []
    for row in table.tools.values():
        if row.role == "advice" or row.withheld:
            continue
        choices = [("candidate", ranks)] if row.commits and row.candidate else []
        for argument in (row.schema or {}).get("properties") or {}:
            if argument in row.fills or argument in row.omitted or argument in row.candidate:
                continue
            if argument not in row.values and argument != row.each:
                continue
            legal = list(_facts_at(board.profile, row.values[argument]) or ()) if argument in row.values and board.profile is not None else []
            choices.append((argument, legal + ([""] if argument == row.each else [])))
        names = [name for name, _values in choices]
        forms += [{"tool": row.name, "args": dict(zip(names, values))} for values in product(*(values for _name, values in choices))]
    return forms


def _read(raw, board, table, forms):
    """The steps that the reader of a plan step reads from a raw form on the facts of the board, none where it refuses the form."""
    try:
        steps, _notes = read_step(raw, 1, table, forms, board.profile)
    except plan_schema.PlanError:
        return []
    return steps


def _declared_entries(raw, board, table, forms):
    """The entries of a declared form or a completion step: each step read from it, a work order once for every rank whose candidate warrants it
    where the rule of a work order reads the followed candidate (order_rule.needs_belief), else with no rank to follow."""
    entries = []
    for step in _read(raw, board, table, forms):
        component = step.args.get(table.tools[step.tool].target) if step.kind == "order" else None
        if step.kind == "order" and order_rule.needs_belief(board, component):
            entries += [Offered(step, candidate["rank"]) for candidate in board.candidates()
                        if order_rule.order_answer(board, component, candidate).verdict == order_rule.WARRANTED]
        else:
            entries.append(Offered(step))
    return entries


def _own_entries(board, table, forms, latest, kept):
    """The steps of the model's latest plan, read again without their expectations, with the rank that the plan follows. A rank is
    read against the candidates of the board at this turn. Where the plan listed candidates of its own that did not reach the board
    (kept False), the ranks it wrote past the ranked candidates name other candidates there or none, so a step that names such a rank
    is not offered and such a rank to follow is not carried."""
    if latest is None:
        return []
    named = len(board.candidates() if kept else board.ranked())
    follow = latest.follow if latest.follow is not None and latest.follow <= named else None
    return [Offered(again, follow) for step in latest.steps if step.candidate is None or step.candidate <= named
            for again in _read(step_line(step), board, table, forms)]


def _completes(raw, tail):
    """Whether a completion step goes right after a declared form: the same tool, and every argument that the form writes written alike."""
    return raw["tool"] == tail["tool"] and all(tail["args"].get(name) == value for name, value in raw["args"].items())


def _passes(entry, board, table, finish_held):
    """The filter of an entry: the step is no recall, the plan of this one step passes the plan check, the step does not stand, and
    the finish guard (finish_held, a question of the board that changes nothing) holds nothing where the step ends the episode. The
    check comes before the question of standing, as in the controller, which asks it only of a step of a plan that the check took:
    before the profile is read the check takes only the reads of the opening and a finish, and the board knows no sensor group or
    component that would answer it for another step."""
    step = entry.step
    if step.kind == "recall" or check_plan(plan_schema.Plan(follow=entry.follow, why="", steps=[step]), board):
        return False
    if standing(step, board, walked=Walked(candidates=board.candidates())) is not None:
        return False
    return step.tool != table.end_tool() or finish_held(board) is None


def offered_steps(board, table, forms, latest, kept, finish_held):
    """The offered steps of a next-step turn on the board, in their order (module docstring): latest is the plan of the model's latest
    planning reply as the reader parsed it, or None, and kept says whether its own candidates, where it listed any, reached the board;
    finish_held is the question of the finish guard, which returns its reason or None."""
    # no repair exists before the profile is read, and the completion of a repair reads the sensor groups that the profile names
    tails = [step_line(step) for step in completion_steps(board)] if board.profile is not None else []
    entries = _own_entries(board, table, forms, latest, kept)
    for raw in declared_forms(board, table):
        entries += _declared_entries(raw, board, table, forms)
        for tail in [tail for tail in tails if _completes(raw, tail)]:
            tails.remove(tail)
            entries += _declared_entries(tail, board, table, forms)
    for tail in tails:
        entries += _declared_entries(tail, board, table, forms)
    seen, offered = set(), []
    for entry in entries:
        key = json.dumps(entry.to_json(), sort_keys=True)
        if key not in seen and _passes(entry, board, table, finish_held):
            offered.append(entry)
        seen.add(key)
    return offered
