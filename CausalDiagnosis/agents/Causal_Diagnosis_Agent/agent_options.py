from dataclasses import asdict, dataclass


DEFAULT_EXPECTATION_TOLERANCE = 0.05  # a mass or a recovery this far below the expectation is not a surprise
DEFAULT_PLAN_LENGTH = None  # no count: the budget, the horizon and the step cap bound a plan (plan.check_plan)
CORE = "core"  # the owner of a switch that needs no diagnostics server


@dataclass(frozen=True)
class Switch:
    """One switch, the record of the frozen interface of the general agent (agents/Causal_Diagnosis_Agent_next/agent_options.py):
    its name, its default, its label suffix where the label shows it, the flags of the driver that set it, and its owner, core or
    the advice kind of the server that it needs. suffix is a text, with {} for the value where the value is a count, or a tuple of
    (value, suffix) pairs for a switch of several values, one flag each in the order of flags; None where the label never shows the
    switch. recorded_at_default says whether run.json records the switch at its default, and relations names the switches it
    needs or excludes."""

    name: str
    default: object
    suffix: object
    flags: tuple
    owner: str
    recorded_at_default: bool = True
    relations: tuple = ()


# the one table of the switches, in the order of the label and of the record of run.json: the nine switches of finished runs keep
# their place in both, and a new switch is appended after structured_output and left out of run.json at its default
SWITCHES = (
    Switch("branches", True, "nobranch", ("--causal-no-branches",), "ranking"),
    Switch("single_hypothesis", False, "single", ("--causal-single-hypothesis",), "ranking"),
    Switch("plan_length", DEFAULT_PLAN_LENGTH, "len{}", ("--causal-plan-length",), CORE),
    Switch("expectations", True, "noexp", ("--causal-no-expectations",), CORE),
    Switch("rule_only", False, "rule", (), "ranking"),  # an internal test tool: the rule plans every turn, and no driver flag sets it
    Switch("reads", "gain", (("separating", "e10"), ("ec2", "ec2")), ("--causal-e10-reads", "--causal-ec2-reads"), "ranking"),
    Switch("backtracking", True, "noback", ("--causal-no-backtrack",), CORE),
    Switch("parallel", True, "seq", ("--causal-sequential",), CORE),
    Switch("expectation_tolerance", DEFAULT_EXPECTATION_TOLERANCE, None, ("--causal-expectation-tolerance",), CORE),
    Switch("recall", True, "norecall", (), CORE, recorded_at_default=False),
    Switch("summary_turn", True, "nosumturn", (), CORE, recorded_at_default=False),
    Switch("structured_output", True, "noschema", ("--causal-no-structured-output",), CORE, recorded_at_default=False),
)
BY_NAME = {switch.name: switch for switch in SWITCHES}
# the switches that change what the diagnostics server advises or that need its ranking, so a run without the server refuses them
SERVER_SWITCHES = tuple(switch.name for switch in SWITCHES if switch.owner != CORE)
# the options that run.json records only where a run moves them from their default, so the run.json of a run that sets none keeps
# its bytes: the recall step, the summary turn of the compaction and the schema of the replies
OMITTED_AT_DEFAULT = {switch.name: switch.default for switch in SWITCHES if not switch.recorded_at_default}


@dataclass
class CausalLoopOptions:
    """The switches of the agent. Without the diagnostics server the plan length, the expectations, backtracking and the tolerance
    apply, while the others change what the server advises and are refused (SERVER_SWITCHES)."""

    branches: bool = True
    single_hypothesis: bool = False
    plan_length: int | None = DEFAULT_PLAN_LENGTH
    expectations: bool = True
    rule_only: bool = False  # an internal test tool: the rule plans every turn, and no driver flag sets it
    reads: str = "gain"  # the read the advice names (Ag7): gain (the server's batch by information gain per unit cost), separating (E10), ec2
    backtracking: bool = True  # a refuted repair set is recorded, marked and the cheapest other plan advised; False keeps the verdict a surprise only (Ag8)
    expectation_tolerance: float = DEFAULT_EXPECTATION_TOLERANCE
    parallel: bool = True  # the schedule of the candidate plans on the board and the batch of consecutive read steps, with or without the server; False plays every read alone
    recall: bool = True  # the plan step that puts collapsed rows back on the next board
    summary_turn: bool = True  # the summary of the earlier turns at the compaction trigger; False sends no summary request
    structured_output: bool = True  # the planning and the orientation requests bind their reply to its JSON schema (plan/reply_schema.py)

    def label(self):
        """The agent label of the driver's tables: causal, with one suffix per switch that differs from the default, in the order
        of SWITCHES, so that the ablation rows separate."""
        parts = ["causal"]
        for switch in SWITCHES:
            value = getattr(self, switch.name)
            if value == switch.default or switch.suffix is None:
                continue
            if isinstance(switch.suffix, tuple):
                parts += [suffix for named, suffix in switch.suffix if named == value]
            else:
                parts.append(switch.suffix.format(value))
        return "_".join(parts)

    def to_json(self):
        """The options in run.json, those of OMITTED_AT_DEFAULT only where a run moves them, so the run.json of a run that sets none
        keeps its bytes."""
        data = asdict(self)
        for name, default in OMITTED_AT_DEFAULT.items():
            if data[name] == default:
                del data[name]
        return data
