# Eight hydraulic development scenarios

These eight development presets use the V2 public environment by default on S3–S6. S1, S2, S7 and S8 keep their archived settings. The controls use the recorded AOB engine and scripted actions. They inspect hidden events only for assertions. They do not benchmark a model or run an MCP transport.

From the repository root in the project Linux environment, with the pinned hyd_1 files and scenarios installed, run

```sh
python -m pytest -q CausalDiagnosis/environment/scripted_cases/peter_eight
python -m CausalDiagnosis.environment.scripted_cases.peter_eight.check_s7
```

The second command needs fitted diagnostic models and label tables. For the separate declaration demonstration, run it with `--require candidate` before using `configs/development_s7_joint.json`. It exits unsuccessfully when either label marks the candidate separable. Use `--require archived` to check the original. Keep the original preset in every historical comparison.

Static level-2 AOB briefs label the level catalog as reference data for all agents. The controller still rejects a conflicting cached expectation. A backfill is checked against the rows retrieved by that call, while the static board displays the newest timestamp and uses that timestamp for a cached repeat. Tests check the available actions after a full history read and a pump order, including the remaining cooler order in S2. No step is chosen for the model.

| ID | Seed | Clock | Control |
|---|---:|---|---|
| S1 | 0 | off | Anchor 2007. Pump repair settles at the end of the visit. Idle steps consume steps but leave the visit open. |
| S2 | 0 | off | Anchor 2004. Pump alone leaves the cooler faulty. Both orders can share one visit. |
| S3 | 0 | on | Accumulator drops at cycle 1. Fixing the valve alone leaves an unmet pump prerequisite. |
| S4 | 0 | on | Valve and pump fail at cycle 9 if ignored. Standard orders at 3 beat the deadline, at 4 a failure occurs. |
| S5 | 1 | on | Cooler drops at 3. Ignoring the pump hits the deadline. Early repair plus a later cooler order can recover the rig. |
| S6 | 1 | on | No deadline. A cooler close at 13 precedes another drop at 13. |
| S7 | 0 | off | Archived start [100,100,1,130] was greedy-inseparable but E18-separable in the prior run. Test the gate with explicit label fixtures. |
| S8 | 0 | off | Healthy. A pump order closes inline and counts as unnecessary. |

The idle tests toggle the diagnostic-server flag on the same engine. They check the public step receipts only. The dynamic tests check physical outcomes independently from diagnosis quality. The starts, clocks, failure deadlines and scoring rules are unchanged. The V2 switches below control public feedback and incident funding.

## Static order feedback

The AOB adapter previously treated every order without a clock as closed immediately. On S1 and S2 the public profile enables visits. The board now keeps consecutive orders open across idle turns and records closure on a non-order environment call or episode end. S7 and S8 still close inline. The environment, WO reply, duplicate guard, ranking freshness and verifier are unchanged. Both diagnostic settings share the correction to the tool description.

The board tests use scripted AOB response shapes and compare them with the recorded engine at each boundary (finish, a real history call, or the step cap). They exercise both diagnostic flags and check that finish is legal while a static visit remains open. They do not measure whether a model chooses to finish.

## V2 environment and budget controls

The checked-in JSON files are directly runnable. Each clocked preset includes the following entries under `switches`.

```json
{
  "budget": 300,
  "rearm_alarms": "on",
  "deterioration_alerts": "on",
  "incident_budget": "on"
}
```

Set only `incident_budget` to `"off"` for a fixed 300 comparison. The clock, public timeline and deterioration notices remain active. All agent configurations in an arm should use the same files. The global defaults for other experiments stay unchanged.

To generate separate directories from the repository root, use fresh output paths. The first command copies the checked-in grid. The second disables only additional funding. The third reproduces the V1 expanded budget and alarm settings. Use the original V1 commit for an exact historical comparison of the agent and its inputs.

```sh
python -m CausalDiagnosis.environment.scripted_cases.peter_eight.prepare_budget --output runs/peter_v2
python -m CausalDiagnosis.environment.scripted_cases.peter_eight.prepare_budget --no-incident-budget --output runs/peter_v2_fixed
python -m CausalDiagnosis.environment.scripted_cases.peter_eight.prepare_budget --dynamic-budget 600 --no-incident-budget --no-deterioration-alerts --output runs/peter_v1_settings
```

Only clocked rows accept the alarm switches. Grants require an initial budget of 300 and rearmed alarms. Selecting 600 or disabling rearming turns grants off unless an incompatible override is explicitly requested, in which case generation fails. To reproduce the earliest budget-only V2 configuration, use `--no-deterioration-alerts` with credits enabled.

### Public receipts

- The original profile gives the initial limit. With incident funding enabled, each receipt and time query reports `budget_total` and `budget_left`. A grant notification records the balance at the event. A charge later in the same call can reduce the final balance. Additional funding never extends the time or step limits.
- A single environment wait returns at a notification or timeout. A controller plan can issue multiple wait calls to reach its requested duration. The controller still checks the full requested duration.
- `open` identifies a queued order. `in_repair` means work started. A close records completion. The agent checks the effect through observations.
- The shared tool receipt includes the same public fields with or without diagnostic advice. Each agent decides how to retain these facts. Hidden levels, unobserved measurements, future events and intervention effectiveness stay private.
- The budget and alarm fields change feedback only where configured. No repair action, candidate selection or extra tool call is introduced by these switches.

### Channel alarms and incident funding

A previously read channel can alert again after three consecutive normal operating samples. A new group's history contributes its first alarm only. Stops supply no sample.
The next interaction delivers all channel notifications together, preserving each
alarm/cycle/channel evidence ID. A wait can wake up early. No action is forced.
An abnormal channel that continues outside its band does not trigger another alert.
Three samples is a development parameter, not a calibrated threshold.


The existing budget stop, time limits and scoring remain in force.
S1, S2, S7 and S8 retain their original configurations. In S3 through S6, a new component
fault can add 200 to the initial 300, at most twice. The component must have
been healthy and unaffected since the last healthy operating cycle of the whole
rig. Further deterioration of the same fault adds nothing.
The environment emits a public incident notice and credits the budget at the
transition, including during thinking, queuing and downtime. The next receipt
shows the event cycle and the current balance. After two grants, new incidents
still notify without adding funds. The notification reveals that a new fault
occurred but omits its component and level. Sensor alarms remain independent.

The enabled `deterioration_alerts` switch publishes a deterioration_alert
for every actual decline, including a relapse, further decline, or return
to a faulty state when a temporary repair expires. A wait wakes on the event.
The next response carries its cycle without the component or severity. A
separate budget_adjustment appears only when the existing grant rule applies.
This is a simulated condition monitor with perfect detection of declines.
Use `--no-deterioration-alerts` to disable it.

With `deterioration_alerts` enabled, notifications contain new events only.
Each receipt also repeats recent_events in emission order, retaining the
last 12 work order, deterioration and credit events, four reads and six other
actions. The environment cycle t can stay fixed across multiple agent steps.
A repeated page retains its original sample time even when no new fields
were disclosed. An empty page is marked separately.
This history is for display only. Channel alarms stay in notifications.
The observation_timing field tracks the newest sample across all groups,
even if a subsequent read returns older data or no data.

An alert may arrive while an order is queued (open), during downtime
(in_repair), or after completion (closed). Events in one cycle retain
their original order. An alert does not identify the affected component.
A close does not establish recovery. If the rig deteriorates after a close
and before the next measurement, that measurement alone cannot establish
the state between those events. No automatic retry or diagnosis follows.
