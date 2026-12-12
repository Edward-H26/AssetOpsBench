"""Generate replies from every supported schema shape and its declared bounds."""

import copy
import json
import re
from dataclasses import replace

import pytest
from jsonschema import Draft202012Validator

from CausalDiagnosis.agents.Causal_Diagnosis_Agent_next.agent_options import Options
from CausalDiagnosis.agents.Causal_Diagnosis_Agent_next.prompt import assembler
from CausalDiagnosis.agents.Causal_Diagnosis_Agent_next.prompt.tests import doubles, kept_prompts
from CausalDiagnosis.agents.Causal_Diagnosis_Agent_next.tests.fixture_declarations import declarations
from ..expectations import expectation_forms, Form
from ..readers import read_number
from ..reply_parser import parse_usable_plan, parse_differential
from ..reply_schema import KEYWORDS, plan_schema_of, differential_schema, response_format, digest


def values(schema):
    """Walk every branch, optional property and bound without a product explosion."""
    if "const" in schema:
        return [schema["const"]]
    if "enum" in schema:
        return schema["enum"]
    if "anyOf" in schema:
        return [value for branch in schema["anyOf"] for value in values(branch)]
    kind = schema.get("type")
    if kind == "object":
        properties = schema.get("properties", {})
        samples = {key: values(child) for key, child in properties.items()}
        required = {key: samples[key][0] for key in schema.get("required", ())}
        full = {key: sample[0] for key, sample in samples.items()}
        result = [required, full]
        for key, sample in samples.items():
            result.extend({**full, key: value} for value in sample)
            if key not in schema.get("required", ()):
                result.append({name: value for name, value in full.items() if name != key})
        return result
    if kind == "array":
        counts = {schema.get("minItems", 0), max(1, schema.get("minItems", 0))}
        if "maxItems" in schema:
            counts.add(schema["maxItems"])
            counts = {count for count in counts if count <= schema["maxItems"]}
        return [[copy.deepcopy(value) for _ in range(count)] for count in sorted(counts)
                for value in values(schema.get("items", {}))]
    if kind == "string":
        return ["v" * max(1, schema.get("minLength", 1))]
    if kind in ("integer", "number"):
        low = schema.get("minimum", 0)
        high = schema.get("maximum", max(1, low))
        return sorted({low, high})
    if kind == "boolean":
        return [False, True]
    return [None]


def check_keywords(schema):
    assert set(schema) <= KEYWORDS
    for child in schema.get("properties", {}).values():
        check_keywords(child)
    for child in schema.get("anyOf", ()):
        check_keywords(child)
    for key in ("items", "additionalProperties"):
        if isinstance(schema.get(key), dict):
            check_keywords(schema[key])


class Module:
    def forms(self, row):
        return {"mass": Form(lambda value: read_number(value, 0, 1, "mass"),
                             {"type": "number", "minimum": 0, "maximum": 1})}


@pytest.mark.parametrize("modules", [(), (Module(),)])
def test_every_generated_reply_matches_its_schema_and_reads_without_a_reason(modules, capsys):
    count = 0
    for declaration, listing in declarations().values():
        table = declaration.table(listing)
        forms = expectation_forms(table, modules)
        for options in (Options(), Options(plan_length=2, expectations=False, recall=False)):
            schema = plan_schema_of(table, forms, options)
            check_keywords(schema)
            validator = Draft202012Validator(schema)
            for raw in values(schema):
                validator.validate(raw)
                parsed = parse_usable_plan(json.dumps(raw), table, forms, options.plan_length)
                assert parsed.refusal is None and parsed.unusable is None, (raw, parsed)
                count += 1
    for raw in values(differential_schema()):
        assert parse_differential(json.dumps(raw))[1] is None
        count += 1
    with capsys.disabled():
        print(f"Generated schema replies checked: {count}")


def test_a_schema_bound_below_the_reader_and_an_unknown_keyword_are_detected():
    declaration, listing = declarations()["single"]
    table = declaration.table(listing)
    schema = plan_schema_of(table, {}, Options())
    broken = copy.deepcopy(schema)
    broken["properties"]["why"]["minLength"] = 0
    raw = values(broken)[0]
    raw["why"] = ""
    Draft202012Validator(broken).validate(raw)
    assert parse_usable_plan(json.dumps(raw), table, {}, None).refusal
    with pytest.raises(AssertionError):
        check_keywords({**schema, "pattern": "unknown"})


def test_unsupported_argument_shapes_are_left_to_the_live_check_and_schema_records_are_copied():
    declaration, listing = declarations()["single"]
    table = declaration.table(listing)
    row = table.tools["answer"]
    shape = copy.deepcopy(row.schema)
    shape["properties"]["text"]["pattern"] = "^value$"
    changed = replace(table, tools={row.name: replace(row, schema=shape)})
    schema = plan_schema_of(changed, {}, Options())
    check_keywords(schema)
    wrapped = response_format("plan", schema)
    assert wrapped["json_schema"]["strict"] is True
    before = digest(schema)
    wrapped["json_schema"]["schema"].clear()
    assert digest(schema) == before
    from CausalDiagnosis.agents.Causal_Diagnosis_Agent_next.working_memory.board import Board
    from ..plan_check import check_plan
    from .fakes import Ledger

    ledger = Ledger()
    memory = Board(changed, ledger, "Read the text.", Options())
    for text, refused in (("wrong", True), ("value", False)):
        raw = {"why": "Read.", "steps": [{"tool": "answer", "args": {"text": text}}]}
        parsed = parse_usable_plan(json.dumps(raw), changed, {}, None)
        assert parsed.refusal is None
        assert bool(check_plan(parsed.plan, memory, ledger, changed, ())) is refused


# ----- the full state and the states with a part of the expectations off -----

STATES = ("full", *kept_prompts.OFF_STATES)


def _state(state):
    """The options of a state, built first so that a tree without the switch fails here by its name, and whether the prediction
    requirement is on; the name of a state with a part off is the suffix that its label adds to the default label."""
    moved = kept_prompts.OFF_STATES.get(state, {})
    options = Options(**moved)
    assert options.label() == "_".join((Options().label(), *([state] if moved else ())))
    return options, "predictions" not in moved


def _each_table(options, predicting):
    """(key, table, modules, forms, blocks) for every declaration of the prompt tests after the facts, without a module and with the
    ranking module built with the options where the table lists its tool; forms are those that the caller passes for the state:
    every form of the table and its modules with the predictions on, none with them off."""
    for name, (declaration, listing, facts) in doubles.declarations().items():
        table = declaration.table(listing)
        for modules in doubles.module_sets(table, options):
            forms = expectation_forms(table, modules) if predicting else {}
            blocks = dict(assembler.rendered_blocks(table, doubles.board(table, facts, options, modules), options, modules))
            yield (name, len(modules)), table, modules, forms, blocks


def _steps(schema):
    return schema["properties"]["steps"]["items"]["anyOf"]


def _named_keys(line, events):
    """The expect keys that the line of a tool names, those of its expectation pieces, and no_event where events, since the
    sentence on the events names that key once for every step."""
    keys = set(re.findall(r' expect \{"(\w+)": ', line))
    _head, other, rest = line.partition(" Other declared expectations: ")
    if other:
        keys |= set(json.JSONDecoder().raw_decode(rest)[0])
    return keys | ({"no_event"} if events else set())


@pytest.mark.parametrize("state", STATES)
def test_the_prompt_the_schema_and_the_forms_name_the_same_expect_keys_in_every_state(state):
    """Agreement, in the full state and in each state with a part off, on every declaration of the prompt tests with the ranking
    module and without: for every tool that a step can name, the expect keys that the prompt names for it, the properties of
    expect in the schema of its step and the keys of the forms that the caller passes for the state are one set; a step holds
    expect exactly when the predictions are on, and the own step recall then holds it with no property. Control: a form added to
    the prompt and not to the schema (test_a_form_added_to_the_prompt_alone_is_found)."""
    options, predicting = _state(state)
    found = []
    for key, table, _modules, forms, blocks in _each_table(options, predicting):
        lines = {line[2:].split(" (", 1)[0]: line for line in blocks["TOOLS"].split("\n")[1:]}
        events = '"no_event"' in "\n\n".join(blocks.values())
        for step in _steps(plan_schema_of(table, forms, options)):
            tool, properties = step["properties"]["tool"]["const"], step["properties"]
            if ("expect" in properties) != predicting:
                found.append((key, tool, "expect"))
            elif tool not in lines:
                if properties.get("expect", {}).get("properties"):
                    found.append((key, tool, "an own step with an expectation"))
            else:
                named, held = _named_keys(lines[tool], events), set(properties.get("expect", {}).get("properties", {}))
                if not named == held == set(forms.get(tool, {})):
                    found.append((key, tool, sorted(named), sorted(held), sorted(forms.get(tool, {}))))
    assert not found, found


def test_a_form_added_to_the_prompt_alone_is_found(monkeypatch):
    """The control of the test of the agreement, run in the full state: the prompt is given a form that the schema and the forms of
    the caller lack."""
    forms = assembler.expectation_forms
    monkeypatch.setattr(assembler, "expectation_forms", lambda table, modules: {
        tool: {**own, "planted": Form(read_number, {"type": "number"})} for tool, own in forms(table, modules).items()})
    with pytest.raises(AssertionError):
        test_the_prompt_the_schema_and_the_forms_name_the_same_expect_keys_in_every_state("full")


def _round_trip_problems(options, predicting, schema_of=plan_schema_of):
    """What the round trip of a state finds: a step of the schema whose property expect PLAN does not show the same way, a reply
    generated from the schema that it refuses or that the parser does not read with the forms of the state, and, with the
    predictions off, a reply whose second step holds a non-empty expect that the schema accepts or that the parser does not cut
    at that step."""
    found = []
    for key, table, _modules, forms, blocks in _each_table(options, predicting):
        schema = schema_of(table, forms, options)
        validator = Draft202012Validator(schema)
        if any(("expect" in step["properties"]) != ('"expect"' in blocks["PLAN"]) for step in _steps(schema)):
            found.append((key, "PLAN"))
        replies = values(schema)
        for raw in replies:
            parsed = parse_usable_plan(json.dumps(raw), table, forms, options.plan_length)
            if not validator.is_valid(raw) or parsed.refusal is not None or parsed.unusable is not None:
                found.append((key, raw))
        if not predicting:
            first = next(raw for raw in replies if raw.get("steps"))
            step = first["steps"][0]
            written = {**first, "steps": [step, {**step, "expect": {"no_event": [step["tool"]]}}]}
            parsed = parse_usable_plan(json.dumps(written), table, forms, options.plan_length)
            if (validator.is_valid(written) or parsed.unusable is None or parsed.unusable.step != 2
                    or [s.tool for s in parsed.plan.steps] != [step["tool"]]):
                found.append((key, "expect"))
    return found


@pytest.mark.parametrize("state", STATES)
def test_a_generated_reply_reads_in_every_state_and_an_expect_written_with_the_predictions_off_makes_its_step_unusable(state):
    """Round trip, in the full state and in each state with a part off, through the pair that a planning request carries and the
    parser that reads its reply: every reply generated from the schema of the state is valid and is read by the parser with the
    forms of the state without a reason, and a step of the schema holds the property expect exactly when PLAN of the state shows
    the key. With the predictions off a reply whose second step holds a non-empty expect is invalid under the schema, and the parser
    returns the first step and the second as unusable. Control: the schema of the full state given to a reply with the predictions
    off (test_the_schema_of_the_full_state_given_to_a_reply_with_the_predictions_off_is_found)."""
    options, predicting = _state(state)
    found = _round_trip_problems(options, predicting)
    assert not found, found


def test_the_schema_of_the_full_state_given_to_a_reply_with_the_predictions_off_is_found():
    """The control of the round trip, run: with the predictions off the replies are judged by the schema of the full state."""
    options, predicting = _state("nopred")
    full = Options()
    assert _round_trip_problems(options, predicting, lambda table, _forms, _options: plan_schema_of(table, expectation_forms(table, ()), full))
