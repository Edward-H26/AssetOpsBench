"""The registry of the switches of the agent (agent_options.SWITCHES), criterion B2.3 of the program plans design: for every record
of the registry and not for a list of names, its flags are options of the driver's parser and every --causal option of the parser
belongs to one record, its suffix is unique, the label and the run.json of the options at their defaults equal those of the tree
before the registry, and each record alone moved from its default gives the label of that tree for the switches of finished runs.
The driver reads every record with a flag back into the options it moves, and the lists that the driver, the grid and the tables
derive from the registry hold what they held before it."""
import json

import pytest

from CausalDiagnosis.agents.Causal_Diagnosis_Agent import agent_options
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.agent_options import CORE, OMITTED_AT_DEFAULT, SERVER_SWITCHES, SWITCHES, CausalLoopOptions
from CausalDiagnosis.experiments.episode_runners.run_episodes import command_line, runner_setup

# the labels of the switches of finished runs, each moved alone, as the tree before the registry wrote them by hand
OLD_LABELS = {("branches", False): "causal_nobranch", ("single_hypothesis", True): "causal_single", ("plan_length", 1): "causal_len1",
              ("expectations", False): "causal_noexp", ("rule_only", True): "causal_rule", ("reads", "separating"): "causal_e10",
              ("reads", "ec2"): "causal_ec2", ("backtracking", False): "causal_noback", ("parallel", False): "causal_seq",
              ("expectation_tolerance", 0.025): "causal", ("recall", False): "causal_norecall", ("summary_turn", False): "causal_nosumturn",
              ("structured_output", False): "causal_noschema"}
# the run.json of the options at their defaults and the options that the driver reads from a command line without a switch,
# as text, so that the order of the keys counts
DEFAULT_RUN_JSON = ('{"branches": true, "single_hypothesis": false, "plan_length": null, "expectations": true, "rule_only": false, "reads": "gain", '
                    '"backtracking": true, "expectation_tolerance": 0.05, "parallel": true}')
DEFAULT_DRIVER_OPTIONS = ('{"branches": true, "single_hypothesis": false, "plan_length": null, "expectations": true, "reads": "gain", '
                          '"backtracking": true, "parallel": true, "expectation_tolerance": 0.05}')
# a key that run.json records only where a run moves it comes after the others
NO_SCHEMA_DRIVER_OPTIONS = DEFAULT_DRIVER_OPTIONS[:-1] + ', "structured_output": false}'
# every switch of finished runs moved at once, in the order of the label before the registry
ALL_MOVED_LABEL = "causal_nobranch_single_len1_noexp_rule_ec2_noback_seq_norecall_nosumturn_noschema"


def _moved(switch):
    """The values a record takes away from its default: each named value of a switch of several values, the other value of a
    switch of two, one step for a count and half the default for a number."""
    if isinstance(switch.suffix, tuple):
        return [named for named, _ in switch.suffix]
    if isinstance(switch.default, bool):
        return [not switch.default]
    return [1] if switch.default is None else [switch.default / 2]


def _flag_line(switch, value):
    """The flags of the driver that move one record to the value."""
    if isinstance(switch.suffix, tuple):
        return [flag for (named, _), flag in zip(switch.suffix, switch.flags) if named == value]
    return [switch.flags[0]] if isinstance(switch.default, bool) else [switch.flags[0], str(value)]


MOVES = [(switch, value) for switch in SWITCHES for value in _moved(switch)]


def _causal_options_of_parser():
    return [option for action in command_line.build_parser()._actions for option in action.option_strings if option.startswith("--causal")]


def test_the_records_are_the_fields_of_the_options_with_their_defaults():
    fields = CausalLoopOptions.__dataclass_fields__
    assert sorted(switch.name for switch in SWITCHES) == sorted(fields)
    assert all(fields[switch.name].default == switch.default for switch in SWITCHES)


def test_every_flag_of_a_record_is_an_option_of_the_parser_and_every_causal_option_belongs_to_one_record():
    parser = _causal_options_of_parser()
    flags = [flag for switch in SWITCHES for flag in switch.flags]
    assert len(flags) == len(set(flags))
    assert sorted(flags) == sorted(parser)


def test_every_suffix_is_unique():
    suffixes = [suffix for switch in SWITCHES if switch.suffix is not None
                for suffix in ([s for _, s in switch.suffix] if isinstance(switch.suffix, tuple) else [switch.suffix.format("")])]
    assert suffixes and len(suffixes) == len(set(suffixes))


def test_the_label_and_the_run_json_at_the_defaults_are_those_before_the_registry():
    assert CausalLoopOptions().label() == "causal"
    assert json.dumps(CausalLoopOptions().to_json()) == DEFAULT_RUN_JSON
    a = command_line.build_parser().parse_args(["--agent", "causal"])
    assert json.dumps(runner_setup.causal_options(a)) == DEFAULT_DRIVER_OPTIONS


@pytest.mark.parametrize(("switch", "value"), MOVES, ids=[f"{switch.name}={value}" for switch, value in MOVES])
def test_each_record_moved_alone_gives_its_label_and_writes_its_key(switch, value):
    options = CausalLoopOptions(**{switch.name: value})
    if (switch.name, value) in OLD_LABELS:
        assert options.label() == OLD_LABELS[switch.name, value]
    shown = dict(switch.suffix).get(value) if isinstance(switch.suffix, tuple) else None if switch.suffix is None else switch.suffix.format(value)
    assert options.label() == ("causal" if shown is None else f"causal_{shown}")
    assert options.to_json()[switch.name] == value


def test_the_order_of_the_label_and_of_the_driver_s_keys_is_that_before_the_registry():
    moved = CausalLoopOptions(branches=False, single_hypothesis=True, plan_length=1, expectations=False, rule_only=True, reads="ec2",
                              backtracking=False, parallel=False, recall=False, summary_turn=False, structured_output=False)
    assert moved.label() == ALL_MOVED_LABEL
    a = command_line.build_parser().parse_args(["--agent", "causal", "--causal-no-structured-output"])
    assert json.dumps(runner_setup.causal_options(a)) == NO_SCHEMA_DRIVER_OPTIONS


def test_the_old_labels_are_moves_of_the_registry():
    """The pins of OLD_LABELS are reached by the moves of the records, so a record that drops out of the registry fails here."""
    assert set(OLD_LABELS) <= {(switch.name, value) for switch, value in MOVES}


@pytest.mark.parametrize(("switch", "value"), [(s, v) for s, v in MOVES if s.flags], ids=[f"{s.name}={v}" for s, v in MOVES if s.flags])
def test_the_driver_reads_each_flag_into_the_record_it_moves(switch, value):
    a = command_line.build_parser().parse_args(["--agent", "causal", *_flag_line(switch, value)])
    read = runner_setup.causal_options(a)
    assert read[switch.name] == value
    defaults = runner_setup.causal_options(command_line.build_parser().parse_args(["--agent", "causal"]))
    assert {name: v for name, v in read.items() if name != switch.name} == {name: v for name, v in defaults.items() if name != switch.name}


def test_a_record_left_out_at_its_default_writes_no_key():
    assert OMITTED_AT_DEFAULT == {switch.name: switch.default for switch in SWITCHES if not switch.recorded_at_default}
    assert not set(OMITTED_AT_DEFAULT) & set(CausalLoopOptions().to_json())
    a = command_line.build_parser().parse_args(["--agent", "causal"])
    assert not set(OMITTED_AT_DEFAULT) & set(runner_setup.causal_options(a))


def test_the_lists_derived_from_the_registry_hold_what_they_held_before_it():
    from CausalDiagnosis.evaluation.result_tables.tables_from_runs import ablation_tables
    from CausalDiagnosis.experiments.cluster_runs import run_lines

    assert SERVER_SWITCHES == tuple(switch.name for switch in SWITCHES if switch.owner != CORE) == ("branches", "single_hypothesis", "rule_only", "reads")
    assert ablation_tables.SWITCH_ORDER == ("full", "branches_off", "single_hypothesis", "plan_length_1", "e10", "ec2")
    lines = {name: [switch for _, switch in arms] for name, arms in run_lines.SWITCH_ARMS.items()}
    assert {name: lines[name] for name in ("Ag1", "Ag2", "Ag3", "Ag7", "Ag9", "Ag10")} == {
        "Ag1": ["--causal-no-branches"], "Ag2": ["--causal-single-hypothesis"], "Ag3": ["--causal-plan-length 1"],
        "Ag7": ["--causal-e10-reads", "--causal-ec2-reads"], "Ag9": ["--causal-sequential"], "Ag10": ["--causal-no-structured-output"]}
    assert agent_options.BY_NAME == {switch.name: switch for switch in SWITCHES}
