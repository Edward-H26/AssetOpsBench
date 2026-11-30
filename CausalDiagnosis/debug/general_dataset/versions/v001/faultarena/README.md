# FaultArena preparation

This adapter prepares the release from
[faultarena/FaultArena](https://huggingface.co/datasets/faultarena/FaultArena),
pinned in `download.py`. Acquisition and public projections stay in this package.
The shared replay now lives under `CausalDiagnosis/environment/scripted_cases/`,
and the declared port under `CausalDiagnosis/frameworks/FaultArena/` runs through
`experiments run-declared-episodes`. This workflow is separate from recorded-level
asset registration. It does not satisfy the full general-agent gate or establish
equivalence with the official simulator.

The release is an anonymous review package. Its `LICENSE` provides no final public
license and does not grant redistribution. Keep source records, images and run
traces in generated local storage. Do not commit or upload them as source.

## Local download

From the repository root, using the project's Python environment:

```powershell
python -m CausalDiagnosis.debug.general_dataset.versions.v001.faultarena download --out CausalDiagnosis/datasets/faultarena/data/release --include-images
python -m CausalDiagnosis.debug.general_dataset.versions.v001.faultarena audit --release CausalDiagnosis/datasets/faultarena/data/release --out CausalDiagnosis/datasets/faultarena/data/audit.json
```

Both output destinations must be new. No Hugging Face login or GPU is required
for the pinned public revision. `data/all.jsonl` embeds the complete cases, so
duplicated individual files under `cases/` are not downloaded. Official train and
test files, tool definitions, metadata, README and license are retained. The image
flag also fetches the image files; without it, the audit reports missing images.
Running multimodal cases as text-only is not equivalent to the original task.

`source.json` records the revision, file sizes and SHA-256 identities. The audit
verifies those bytes, partition disjointness and coverage, embedded case identity,
tool references, action identifiers, graph references, graph cycles and referenced
image availability. A nonzero exit with a written report means the audit found
source issues. It leaves the release unchanged and does not remove cases.

`FaultArenaRelease.task()` releases only the case identifier, initial query and
initial state. `tools()` reads the public individual tool contracts, including
state changes omitted from the aggregate tool file. Hidden action arguments,
observations, DAGs and reference answers belong to the simulator or evaluator;
they must never be copied into a planning prompt. Public projections and release
controls use invented cases in tests.

## Replay integration boundary

The shared scripted replay matches calls, checks public and case-specific
preconditions, applies state changes, returns only the matched observation, and
accounts for counted calls and refusals. Controls use invented cases. The defaults of
`CausalDiagnosis/datasets/README.md` govern unstated power requirements and repeat
state-setting calls. Do not infer per-case action choices from hidden annotations
for the public planner.

The declared port provides tool roles, the public kind ledger, submission and
image transport. Run the replay audit described in
`CausalDiagnosis/docs/declared-episodes.md` before a model pilot, and preserve the
official test partition.
Source DAG issues need explicit accounting before trajectory-based scoring; do not
silently repair references or exclude problematic cases from the denominator.
The source includes observations and tool contracts, but these files alone do not
establish an equivalent matching algorithm or official diagnosis-quality scorer.
