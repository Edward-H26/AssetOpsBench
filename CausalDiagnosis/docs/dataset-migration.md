# Dataset integration on rewritten main

The clean clone starts from the rewritten main history. The old clone remains
under `AssetOpsBench-old` for local reference and has no remote synchronization
as part of this migration. Source is adapted by file and interface rather than
by merging the unrelated histories. Generated inputs stay local and ignored.

## Preserved main interfaces

The plan checker uses main's expanded frozen `WalkState`, immutable preview
updates and public `walk_state` function. The runner consumes `inspect_plan`
results rather than reinstating the older private walk proxy. The board retains
main's read-only observation property, tuple-form repeated-call interface,
module identifiers and candidate setters. Prompt, schema, reader, memory and
ranking changes already on main are preserved.

The consolidated plan and memory documents remain under `CausalDiagnosis/docs/`.
Older package README copies are not restored into agent folders, where they would
conflict with main's source-identity classification.

The advice discovery helper still returns no modules while implementations are
absent. The native runner refuses unsupported advice and owned switches at its
execution boundary. It does not change that helper's plan-only contract.

## Restored integration

The native controller, normalized answer boundary, shared receipt reader,
scripted replay and public scripted ledger support the declared dataset driver.
The CLI adds `experiments run-declared-episodes`; recorded-run commands retain
their interfaces. Execution adapters live in the framework packages; the data layer retains only
the descriptors and local inputs. Adapter identity includes the framework helper
files as well as the descriptor. The registry discovers PdM QA and FaultArena independently
from recorded-level assets. The two datasets retain their native partitions,
public projections, private simulator inputs and evaluation-only references.

The new driver and chat transport belong to the harness identity list. Dataset
and replay source belongs to the existing episode lists; next-agent source stays
in its agent list. New source changes these identities, and adding shared
environment code changes the label-source identity. Test snapshots fit their own
tables. Formal runs must regenerate matching tables through preflight and must
not reuse a table merely because it was present in the old clone.

## Validation and next dependency

Use the commands in `declared-episodes.md` to validate inputs without a model.
Run the plan, memory, native-controller, scripted-replay, registered-port and
existing-agent compatibility tests against the new lockfile. Tests over invented
cases establish wiring and information separation, not benchmark equivalence.

Before a FaultArena model pilot, run its replay-compatibility audit on training
cases. An exact signature that belongs to multiple private actions cannot select
one observation uniquely. The audit reports this explicitly and retains every
selected case. Matching and diagnosis-quality scoring require comparison with
the source simulator before held-out evaluation. A served-model pilot, remaining
advice and binding implementations, recorded-run integration and full replacement
gate remain separate work.
