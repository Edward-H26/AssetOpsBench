# Eight hydraulic development scenarios

These are the archived local development presets, not a new evaluation split. The controls use the recorded AOB engine and scripted actions. They inspect hidden events only for assertions. They do not benchmark a model or run an MCP transport.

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

The idle tests toggle the diagnostic-server flag on the same engine. They check the public step receipts only. The dynamic tests check physical outcomes independently from diagnosis quality. No rule, prompt, clock or score is overridden by these presets beyond the original archived settings.

## Static order feedback

The AOB adapter previously treated every order without a clock as closed immediately. On S1 and S2 the public profile enables visits. The board now keeps consecutive orders open across idle turns and records closure on a non-order environment call or episode end. S7 and S8 still close inline. The environment, WO reply, duplicate guard, ranking freshness and verifier are unchanged. Both diagnostic settings share the correction to the tool description.

The board tests use scripted AOB response shapes and compare them with the recorded engine at each boundary (finish, a real history call, or the step cap). They exercise both diagnostic flags and check that finish is legal while a static visit remains open. They do not measure whether a model chooses to finish.

## Peter V1 development comparison

Keep the archived presets, AOB questions, seeds, model settings and verifier fixed.
Generate two separate config directories from the repository root. Use the same directory
for all three agent configurations in each arm. Both commands require a new output path.

```sh
python -m CausalDiagnosis.environment.scripted_cases.peter_eight.prepare_budget --dynamic-budget 300 --output /tmp/peter-v1-standard
python -m CausalDiagnosis.environment.scripted_cases.peter_eight.prepare_budget --dynamic-budget 600 --output /tmp/peter-v1-expanded
```

Compare V0 with V1 at the original budget first. Then compare V1 with itself on S3-S6
at 300 and 600. The expanded arm only changes the budget switch on clocked presets.
Keep each arm in a separate run directory and check label tables for each configuration.
Static presets are identical across arms and their results can be reused.

The order table shows public repair starts without updating controller scheduling.
Closure does not confirm restoration. Scheduled deterioration uses fixed target levels.
The default alarm policy remains in force. A channel in a group with released readings
can notify once per episode. A later excursion may require a new reading.

### Optional alarms after recovery

Append `--rearm-alarms` to either command with a fresh output directory. The switch
`rearm_alarms` applies only to clocked scenarios. Compare it at fixed budget first.
Keep model settings, seeds, server access and the original AOB questions fixed.

| Public event or action | Information available |
| --- | --- |
| Order accepted | Tool response and receipt with the outstanding orders |
| Technician starts or closes an order | Public notification, without an effectiveness verdict |
| Previously read sensor group | First excursion per channel, then a new excursion after three consecutive normal operating samples when enabled |
| Failure or episode end | Public failure or end notification under the configured rules |
| Measurement, history, diagnosis and repair verification | Agent requests evidence via tools under the existing prices |
| Internal deterioration, true levels and future events | Hidden from the agent |

A new group's history contributes its first alarm only. Stops supply no sample.
The next interaction delivers all channel notifications together, preserving each
alarm/cycle/channel evidence ID. A wait can wake up early. No action is forced.
An abnormal channel that continues outside its band does not trigger another alert.
Three samples is a development parameter, not a calibrated threshold.


## V2 development grid

Run from the repository root with a fresh output directory.

```sh
python -m CausalDiagnosis.environment.scripted_cases.peter_eight.prepare_budget --dynamic-budget 300 --rearm-alarms --incident-budget --deterioration-alerts --output runs/peter_v2_presets
```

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

The optional --deterioration-alerts switch publishes a deterioration_alert
for every actual decline, including a relapse, further decline, or return
to a faulty state when a temporary repair expires. A wait wakes on the event.
The next response carries its cycle without the component or severity. A
separate budget_adjustment appears only when the existing grant rule applies.
This is a simulated condition monitor with perfect detection of declines.
Omit the switch to reproduce the original V2 budget experiment.

With --deterioration-alerts, notifications contain new events only.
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
