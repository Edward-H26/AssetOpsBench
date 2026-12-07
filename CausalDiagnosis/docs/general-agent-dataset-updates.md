# General agent updates from recorded diagnosis

## Implemented changes

### Immutable, mixed-type evidence

`agents/utils/table_evidence.py` builds a normalized text observation from an
explicit public table. It accepts numeric, Boolean, categorical and null values,
without replacing missing observations or inferring normality. Its identifier
hashes the source, time unit, selected columns, timestamps and values. Different
selections are independently citable; identical selections retain an identifier.

Coverage metadata states the fields, observed time interval, sample count and
missingness of the read. It describes observed coverage only. It does not imply
that other channels were inspected, that a missing value is healthy, or that an
unobserved interval contains no fault. The helper uses only the standard library
and names no dataset. Sources supply their actual units.

This uses the existing normalized observation envelope. It adds no answer form,
changes no frozen data class and teaches the controller no source schema.
Adapters remain responsible for public/private separation and source semantics.

### Idempotent memory without suppressing conflicts

The board assigns an observation number to unnumbered evidence. Read-order
metadata must not make identical immutable evidence conflict with itself on a
later read. The comparison now excludes the board-assigned number when the new
evidence has no source number. Changed content and changed explicit source
numbers still produce conflict notes. Previously retained evidence is never
overwritten to make a conflict disappear.

The recorded diagnosis server uses the shared helper instead of one fixed
identifier for all measurement selections. Reads of different fields or time
ranges coexist on the board and remain separately citable.

### Discovery before measurement reads

The adapter offers paged signal discovery with a component-prefix filter and
continuation offset. Its default page matches the fields one measurement read
can request. Public component knowledge can be read one type at a time. These
are tool contracts, not source-name conditionals in the general agent. The agent
learns them from the actual MCP listing.

The core already has declarations, observation roles, prerequisites, repeated
call tracking and explicit commitment tools. Those mechanisms should continue
to drive planning rather than adding a controller for each dataset.

## Priorities for the next model experiment

### Evidence acquisition that tests competing hypotheses

Use public topology and component knowledge to propose candidate causes, then
select signals that can distinguish them. Compare this policy with fixed signal
selection on development scenarios. Never choose from private active-fault
columns or test labels. Without model runs, the current changes establish usable
retrieval and citations, not better choices of measurements.

Deterministic summaries and explicit candidate-prediction checks are now
implemented. Each summary cites the underlying evidence and preserves units;
neither tool invents normal ranges or calls a trend causal. A paired development
runner compares tool availability with the same cases and model-call limits.
See [the evidence pilot](hypothesis-evidence-pilot.md) for semantics, controls and
commands. A shared logical read planner now ranks available fields by candidate
pairs with incompatible supplied predictions, without inspecting measurements.
The adapter registers those predictions before their fields are read and binds
later checks to an immutable plan and exact time grid. This supplies a read
selection rule, but the physical quality of the model's predictions remains a
model-policy question. Fit any later statistical reference on training data
alone and use development data for selection.

### Task capabilities and uncertainty

An oracle alert, a full-run fault label and a replayable repair outcome are
different evidence conditions. The task and declaration must state available
evidence/actions, whether time advances and what submission ends the task.
The controller must not infer repair capabilities from healthy recordings or
switch-position signals.

The answer policy should distinguish insufficient evidence from a supported
healthy diagnosis. A multi-fault answer should state each proposed cause and
its evidence, including uncertainty about alternatives. Introduce that contract
through a declared schema and evaluation policy, then test it on development
cases. Do not silently change acceptance or count abstention as correctness.

### Evaluation before replacing the existing agent

Completion, structural acceptance and diagnosis correctness remain separate.
Compare changes on the same scenario-level development split, with the same
model-call limit, source knowledge and tools. Keep test scenarios out of tuning
and count unfinished cases in the selected denominator. For multi-fault
diagnosis, report exact set match and pair precision/recall, and inspect scenario
and area aggregates rather than treating adjacent windows as independent trials.

The replacement gate still needs served-model evidence, existing-agent
compatibility checks and the remaining advice/binding work of
[the general-agent plan](general-agent-plan.md). These changes do not establish
that gate or official benchmark equivalence.
