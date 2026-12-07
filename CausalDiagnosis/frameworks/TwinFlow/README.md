# HSU TwinFlow recorded diagnosis

This port runs on `experiments run-declared-episodes`, beside PdM QA and
FaultArena. It does not register a recorded-level asset or change the hydraulic
repair environment. Source: [HSU TwinFlow](https://github.com/imb-hsu/twinflow),
revision `d8c623bbf3866b6edef4ef3f3b160229fd5c46f4`. Source code is MIT;
data, system knowledge and benchmark material are CC BY 4.0. Cite the
[TwinFlow paper](https://doi.org/10.4230/OASIcs.DX.2026.7) when reporting results.
The original `LICENSE-DATA` and README are downloaded beside the data.

## Task contract

An oracle alert selects the last active sample of each contiguous per-fault
interval. Endpoints shared by faults are merged into one case. The target is
the set of **all active component/fault_type pairs** at that endpoint, including
nested components such as `AMR_1.AMP`. Opaque case identifiers reveal no fault
name or count. Windows include at most 64 samples ending at that time, with no
future samples or repair outcomes. The external alert is privileged information,
so this evaluates diagnosis conditional on an alert, not anomaly detection.

This differs from the official DX evaluation, which has a target per fault
segment, permits repeated endpoints, and computes multiclass balanced accuracy
and macro F1. Our set exact match and pair precision/recall are adaptation
metrics. `official_metric_parity` and semantic quality remain unmeasured.
Do not combine these scores with hydraulic repair success or claim official
benchmark equivalence. The port covers all 19 published scenarios at the pinned revision, including
five test areas. It does not supply the official learned baselines or their metrics.

The port preserves source scenario partitions:

| Partition | Scenarios | Diagnosis windows |
| --- | --- | --- |
| train | Repetitions 1 and 2 of the three source training groups | 13 |
| dev | Repetition 3 of the three source training groups | 5 |
| training | Source training union for input audits | 18 |
| test | All 10 single/multiple-fault scenarios across AMR, PAR, VZ, WA and WE | 200 |

Nominal scenarios are checked but create no fault-alert windows. `split.json`
reserves repetition 3 of each source training group as `dev`; repetitions 1 and 2
form `train`. This choice is independent of labels and preserves official `test`.
The legacy `training` selector is the complete source training union, for source
audits. Use `train` and `dev` separately for development. No nominal detection
score or fitted diagnostic model is supplied. Never divide overlapping windows
of one scenario across partitions. The split revision is checked and its file
is included in adapter identity.

## Data and information boundary

`source.json` pins 43 downloaded files, approximately 155 MB, with SHA-256 hashes.
Loading the port verifies all files. No raw recordings or derived case records
are committed. Only aggregate validation results may be published.

Fourteen pinned scenarios have early out-of-order timestamps. The loader first
checks aligned, unique, finite numeric timestamps, then sorts both tables by
the same timestamp ordering. It drops no rows and preserves missing measurements
as JSON null. Duplicate times, mismatched indexes, overlapping measurement/fault
columns, missing fault labels and infinite values are refused. The audit compares
the labels and endpoint times with upstream before and after sorting. No event
endpoint time changes in this release.

The upstream evaluator treats nonzero prepared faults as active, with the
documented `IncreasedDampingFault=0.1` normal exception for these scenarios.
We retain that rule. Activity masking comes from the pinned **prepared** source
files; this port does not infer or regenerate it. `parameters.parquet` and
scenario action scripts are deliberately excluded from the public projection.

The evaluator loads fault labels. The MCP launcher loads only a generated
`public.json`: a measurement window, source-published component knowledge and
the public task. It receives no raw input path, labels, expected answers or
scenario action schedule. This is an API information boundary, not an OS sandbox
against arbitrary filesystem access. Tools are `get_task`, `list_signals`,
`read_knowledge`, `read_measurements`, `plan_evidence`,
`check_planned_hypotheses`, `summarize_evidence`, `check_hypotheses` and
`submit_answer`. Plans register predictions for unread fields and suggest reads
from logical candidate differences. Analysis operates on already read evidence
and exposes no reference labels. Reads do not advance
time. The last tool requires an answered measurement read and accepts any
structurally valid answer independently of correctness. No correctness signal
is sent back to the agent. The run's explicit model request limit bounds work;
action-count and price budgets are refused because this port defines neither.

Measurement observations have immutable identifiers for the exact served
selection, plus time-unit, coverage and missingness metadata. Identical reads
retain their identifier and distinct reads no longer collide in agent memory.
Signal discovery is paged and prefix-filtered; knowledge can be read by public
component type. See [the shared update](../../docs/general-agent-dataset-updates.md).

## Reproduce offline

Use Linux or WSL Ubuntu from the repository root. Existing shared code requires
POSIX locks and `os.uname`; native Windows is not a supported execution path.
An existing complete repository environment can be used. For only this port's
offline work, the isolated environment used here is:

```bash
uv venv .venv-datasets-linux --python 3.12
uv pip install --python .venv-datasets-linux/bin/python \
  pytest pandas==2.3.3 pyarrow==25.0.0 mcp==1.26.0 openai==2.31.0 scipy scikit-learn
export PATH="$PWD/.venv-datasets-linux/bin:$PATH"
export PYTHONPATH="$PWD:$PWD/src"
python -m CausalDiagnosis.datasets.twinflow.download_and_build --download
python -m CausalDiagnosis experiments run-declared-episodes --list
python -m CausalDiagnosis experiments run-declared-episodes \
  --dataset twinflow --input root=CausalDiagnosis/datasets/twinflow/data \
  --split train --validate
python -m CausalDiagnosis experiments run-declared-episodes \
  --dataset twinflow --input root=CausalDiagnosis/datasets/twinflow/data \
  --split dev --validate
python -m CausalDiagnosis experiments run-declared-episodes \
  --dataset twinflow --input root=CausalDiagnosis/datasets/twinflow/data \
  --split test --validate
python -m CausalDiagnosis.frameworks.TwinFlow.audit \
  --root CausalDiagnosis/datasets/twinflow/data \
  --smoke-out CausalDiagnosis/results/runs/twinflow-mcp-check \
  --out CausalDiagnosis/datasets/twinflow/data/audit.json
python -m pytest CausalDiagnosis/frameworks/TwinFlow/tests -q
```

Use a new `--smoke-out` folder and `--out` file each time; existing evidence is
not overwritten. The audit executes the SHA-256-verified pinned upstream Python
evaluator to compare label/event logic. Its smoke check starts a real MCP process
but submits an invented empty answer. It measures plumbing only and calls no
language model. The minimal environment is not a full `uv sync` or verification
of all lockfile dependencies. For a formal model run, use the full project
environment and preserve its resolved dependencies.

## Later model pilot

No endpoint is required for offline checks. Once a server is available, set
`MODEL_BASE_URL`, `MODEL_NAME` and `API_KEY` in the shell. Run a small training
pilot before evaluating test:

```bash
python -m CausalDiagnosis experiments run-declared-episodes \
  --dataset twinflow --input root=CausalDiagnosis/datasets/twinflow/data \
  --split dev --limit 3 --max-turns 8 \
  --model "$MODEL_NAME" --base-url "$MODEL_BASE_URL" --api-key-env API_KEY \
  --out CausalDiagnosis/results/runs/twinflow-training-pilot
```

Inspect completion and measurement citations locally. Freeze the prompt, window
length and tool policy before replacing `--split dev` with `--split test`
and removing the limit. Publish only aggregate `summary.json`; keep run folders,
prompts, measurements and case answers local. A model request cap can still leave
cases unfinished, and those cases must remain in the selected denominator.

See [the next-work plan](../../docs/dataset-generalization-next.md) for ADAPT and
Tennessee Eastman decisions and manual acquisition instructions.

[The evidence-analysis pilot](../../docs/hypothesis-evidence-pilot.md) provides
the model-free development check and a paired raw/assisted tools experiment.
Preparation is available without an endpoint; it creates no model scores.
