# Declared episode datasets

The shared entry runs registered maintenance QA and scripted cases through
`Causal_Diagnosis_Agent_next`. A dataset adds `episode.json` in its data descriptor folder and an execution
adapter in its framework package. The registry and runner contain no dataset identifiers.
An independent declaration is exercised through the same runner in the tests.

This is the `declared_episode_run` workflow. Its registry is distinct from the
`asset.json` registry of recorded-level configurations. It does not reinterpret
a QA question or a scripted case as hydraulic recordings. The existing
`experiments run-episodes` entry, registered agents and recorded-run tables keep
their interfaces. Declared runs are not pooled into those tables.

## Limits

The runner judges no semantic quality of an answer, and its scripted replay is not shown
to match the simulator of the source. The verifier of the recorded-level runs does not
read its runs, the explorer shows them only through `export`, and the general agent plays
them without an advice module.

## Registration

```json
{
  "id": "another_qa",
  "kind": "maintenance_qa",
  "adapter": "a_package.episode_port:load",
  "inputs": ["facts", "qa", "split"]
}
```

The factory receives resolved input paths and returns a port with `server`,
`case_ids(subset)`, `task(case_id, limits)`,
`unsupported(case_id, supports_images=...)`, `validate_case(case_id, limits)`,
`declaration(case_id)`, `launch(case_id, folder, limits)`,
`no_call_entry(case_id, folder)`, `evaluate(case_id, episode, folder)` and `identity()`.
The entry that `no_call_entry` returns takes the step of a turn without a tool call
in the state of the server, delivers the status to the idle hook and returns whether
the episode is over. A port without it, and a declaration with a row that does not fit the
tool contract, are refused by name before a run folder exists.
The declaration and launcher describe public tools; the evaluator alone reads
reference answers. The input identity is recomputed after a run. Runtime source,
adapter source and declaration bytes are hashed, excluding input data and tests.

## Commands

Run from the repository root in the prepared Python environment. `PDM` names the
folder that the download, build and split commands of
[the IndustryAssetEQA adapter](../frameworks/IndustryAssetEQA/README.md) fill, and `RELEASE`
the folder that the release command of
[the FaultArena adapter](../frameworks/FaultArena/README.md) fills. Both lie on the local
machine, in a data folder that Git ignores.

```bash
python -m CausalDiagnosis experiments run-declared-episodes --list

python -m CausalDiagnosis experiments run-declared-episodes --validate \
  --dataset industryasseteqa_pdm --split dev \
  --input facts="$PDM/prepared/facts.jsonl" \
  --input qa="$PDM/prepared/qa_descriptive.jsonl" \
  --input split="$PDM/split.json"

python -m CausalDiagnosis experiments run-declared-episodes --validate --multimodal \
  --dataset faultarena --split train \
  --input release="$RELEASE"
```

`--validate` makes no model request. It checks the selected partition and case
structure, reports unsupported modalities and keeps their selected denominator.
Validation is not a diagnosis-quality evaluation.

For a model run, keep the dataset, partition and inputs above, remove
`--validate`, and supply `--model MODEL --base-url BASE_URL --out NEW_FOLDER`.
Replace the placeholders with the served model, the endpoint and a new output
folder. `API_KEY` names the default environment variable for the credential;
`--api-key-env` changes its name without putting the credential on the command
line. An optional `--limit` selects a pilot size. Use development or training
inputs before held-out runs.

An optional `--max-turns` limits the model requests of an episode, summaries
included; without it an episode has no request limit. Scripted cases also accept
optional `--max-tool-calls` and `--budget`; these apply only when
explicitly supplied and appear in the task. The tool-call limit includes the
public task read. A question takes neither and ends at the step cap that its split
file states. On both, a turn without a tool call counts one step, as a call does.
There is no invented global cap and no automatic fallback call when a plan is refused.

## Scripted replay policy

Before a model pilot, audit the selected training inputs against the public
schemas and the current exact-argument matching policy:

```bash
python -m CausalDiagnosis faultarena replay-audit \
  --release "$RELEASE" --split train --out NEW_REPORT.json
```

The output file must be new. A nonzero exit with a written report identifies
schema errors or ambiguous action signatures. These are replay-compatibility
diagnostics, not agent failures or model scores. The report includes identifiers
and schema keywords, never private arguments or reference answers. Duplicate
terminal submissions are not selected by the matcher and are not ambiguous reads.
Do not resolve ambiguous observations with the reference DAG or silently remove
their cases. Comparison with the source simulator is still required.

The shared replay matches a tool name and the exact JSON arguments of one
private scripted action. It serves only that action's observation, applies its
state update and charges its price. An unmatched or ambiguous call is refused.
A public state-setting tool can apply its published update without a private
observation; a repeated state-setting call is refused.

Public safety requirements come from the tool files. Breaking one ends the
episode. A requirement stated only in the private script refuses the call,
names the required state and leaves the episode open. Refusals count one call
and cost zero. Reference DAGs do not select actions or enter the prompt.
The public ledger walks state changes and counted calls. It does not guess
private matched-action prices; the server enforces the actual price budget.

This policy is recorded as `exact_arguments`, with official-matcher parity
false. The pinned public release has annotations and tools, with no simulator
or scorer implementation in its file index. Matching equivalence needs a
separate specification and comparison. No semantic diagnosis score is invented.

## Images and records

`--multimodal` explicitly selects an image-capable backend. Image bytes enter
the model only after the corresponding tool returns its observation. They are
sent as image content parts, with the observation identifier, and kept out of
the board's plain-text rendering. Calls retain the served bytes; model records
retain image hashes and references. A rejected image request is an error and is
never retried as text-only. Without the image transport, image cases remain
selected and recorded as unsupported, rather than disappearing from the count.

Each run keeps `run.json`, `summary.json` and one folder per selected episode.
Every selected case is structurally checked before any model request starts.
The episode holds its public task, common `EpisodeResult`, model request records,
result and a launcher. Each server keeps its state under `hidden/`.
Incomplete runs keep partial records. Structural answer acceptance, restricted
numeric matching and trajectory diagnostics are separate from semantic quality.
A summary retains unsupported and unrecorded cases in `selected`. Its completion
rate uses that denominator. Each numeric or boolean score reports its observed
count, missing count and mean over observed scores only. A missing score is not
zero, and successful completion is not answer correctness. Null quality fields
stay unscored. String explanations and individual answers are not exported.

The aggregate can be regenerated without the input datasets, endpoint or episode
traces, including after an interrupted run:

```bash
python -m CausalDiagnosis experiments summarize-declared-run \
  --run CausalDiagnosis/results/runs/PILOT --out NEW_AGGREGATE.json
```

Replace `PILOT` with the actual run folder. The output must be new. The command
reads the run manifest and does not certify official scoring equivalence.
A cyclic reference DAG receives no trajectory coverage or precedence score;
the source case remains unchanged and stays selected.

Keep real run folders under generated local storage, such as
`CausalDiagnosis/results/runs/`, which Git ignores.

## Export one episode for private review

```bash
python -m CausalDiagnosis episode_viewer explorer export \
  CausalDiagnosis/results/runs/PILOT/episode_00000 --out /path/outside/repository/PAGE.html
```

Choose an output outside the repository, run and input datasets. The page includes the
available reference, scores, saved decisions, tool records and final answer by default.
With the original data on this machine, supply `--input release=PATH` for FaultArena
or the three original QA inputs to include the verified reference answer.
[Follow the complete examples](episode-explorer.md#review-a-declared-episode-offline).
Keep the file local. The page can contain licensed case material and private results.
The interactive server excludes declared runs, including its download routes.

## Checks and identities

```bash
python -m pytest CausalDiagnosis/agents/Causal_Diagnosis_Agent_next \
  CausalDiagnosis/frameworks/FaultArena CausalDiagnosis/frameworks/IndustryAssetEQA \
  CausalDiagnosis/datasets/tests/test_declared_episodes.py \
  CausalDiagnosis/environment/scripted_cases/tests \
  CausalDiagnosis/experiments/episode_runners/tests/test_declared_steps.py -q
```

Controls cover standalone declarations, actual stdio sessions, split leakage,
source drift, answer privacy, public and hidden preconditions, repeated state
writes, image delivery order, unsupported-image denominators, cyclic references,
standing surprises, argument fills, token-cap refusals and context-fit summaries.
No release recording is used to choose agent policy or prompts in these tests.
The first served-model steps are collected in `dataset-pilot.md`.

The runner, its registry and the scripted replay lie in the list
`declared_episodes` of `run_identity_file_lists.py`, and the adapters in the list of
framework files. No run of the recorded-level driver loads them, so an edit of them
moves no identity of such a run; a file of the general agent moves the identity of
that agent alone. The digest of the recorded-level label tables covers every module
under the dataset and environment folders, so an edit there has those tables
computed again on their next use. The declared runner hashes its own inputs and
source and remains a separate run format.
