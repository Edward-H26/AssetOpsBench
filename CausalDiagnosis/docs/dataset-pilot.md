# Development pilots for declared datasets

The shared runner supports the descriptive PdM QA slice of IndustryAssetEQA and
the published FaultArena tool scripts. This is a development workflow, separate
from the recorded-level jobs and their tables. It does not complete the general
agent's advice, surface-binding or recorded-level replacement gates.

## Prepare the clone and inputs

On the server, use a clean checkout of the pushed working branch and follow the
slim environment setup in `../README.md`. Run the commands below from the repository
root with the prepared environment's Python. Transfer the local input folders
separately; Git does not contain them. Preserve their directory layout:

```text
CausalDiagnosis/datasets/industryasseteqa/data/pdm/prepared/facts.jsonl
CausalDiagnosis/datasets/industryasseteqa/data/pdm/prepared/qa_descriptive.jsonl
CausalDiagnosis/datasets/industryasseteqa/data/pdm/split.json
CausalDiagnosis/datasets/faultarena/data/release/
```

Keep each machine's questions in its recorded partition. Reuse the existing
split manifest and prepared inputs instead of rebuilding a different split on
the server. The FaultArena folder includes its source manifest, partition files,
tool files and images. Its download entry and official-source boundary are in
`faultarena-source.md`.

## Check inputs without a GPU

```bash
python -m CausalDiagnosis experiments run-declared-episodes --list

python -m CausalDiagnosis experiments run-declared-episodes --validate \
  --dataset industryasseteqa_pdm --split dev \
  --input facts=CausalDiagnosis/datasets/industryasseteqa/data/pdm/prepared/facts.jsonl \
  --input qa=CausalDiagnosis/datasets/industryasseteqa/data/pdm/prepared/qa_descriptive.jsonl \
  --input split=CausalDiagnosis/datasets/industryasseteqa/data/pdm/split.json

python -m CausalDiagnosis experiments run-declared-episodes --validate --multimodal \
  --dataset faultarena --split train \
  --input release=CausalDiagnosis/datasets/faultarena/data/release

python -m CausalDiagnosis faultarena replay-audit \
  --release CausalDiagnosis/datasets/faultarena/data/release \
  --split train --out CausalDiagnosis/datasets/faultarena/data/pilot-replay-audit.json
```

The audit destination must be new. Exit status one with a written report means
that schema errors or ambiguous exact signatures were found. This is distinct
from a broken command. Preserve the report and the full selected denominator;
do not drop cases or use the reference DAG to choose observations. No model
request is made by these checks. Structural validation alone does not establish
replay compatibility or official benchmark equivalence.

## Connect the model service

Start the model service on an allocated compute node using the cluster's serving
instructions, `../cluster_jobs/README.md`, and the model serving file. The current
recorded-level agent model is declared there. A text-only service can run PdM;
FaultArena image observations require a separately confirmed image-capable
service. The declared runner sends JSON schema response formats to both. A
service that rejects the request is reported as an error without silently
changing request mode.

Set these variables in the same shell that will run the pilot, using the actual
values of the service. Keep credentials out of source and shell commands that
are shared with others:

```bash
export MODEL=YOUR_SERVED_MODEL
export BASE_URL=http://YOUR_COMPUTE_NODE:YOUR_PORT/v1
read -rsp 'API key: ' API_KEY
export API_KEY
printf '\n'
```

For a local service without authentication, use its documented local placeholder
credential. The endpoint must be reachable from the process running the agent.

## Run development inputs first

The following sizes and request budgets are explicit pilot choices, not dataset
defaults or official benchmark settings. Use a new output folder each time.

```bash
python -m CausalDiagnosis experiments run-declared-episodes \
  --dataset industryasseteqa_pdm --split dev --limit 5 \
  --input facts=CausalDiagnosis/datasets/industryasseteqa/data/pdm/prepared/facts.jsonl \
  --input qa=CausalDiagnosis/datasets/industryasseteqa/data/pdm/prepared/qa_descriptive.jsonl \
  --input split=CausalDiagnosis/datasets/industryasseteqa/data/pdm/split.json \
  --model "$MODEL" --base-url "$BASE_URL" --max-turns 8 \
  --out CausalDiagnosis/results/runs/pdm-dev-pilot
```

After connecting an image-capable service and setting its model and endpoint:

```bash
python -m CausalDiagnosis experiments run-declared-episodes --multimodal \
  --dataset faultarena --split train --limit 5 \
  --input release=CausalDiagnosis/datasets/faultarena/data/release \
  --model "$MODEL" --base-url "$BASE_URL" --max-turns 8 \
  --out CausalDiagnosis/results/runs/faultarena-train-pilot
```

Omit `--multimodal` only when deliberately checking text-only support. Image cases
then remain selected and are recorded as unsupported without a model call.
The exact-argument replay is a declared local policy, not a verified copy of the
official simulator. Ambiguous calls refuse without selecting private answers.

## Inspect and export

```bash
python -m CausalDiagnosis experiments summarize-declared-run \
  --run CausalDiagnosis/results/runs/pdm-dev-pilot \
  --out CausalDiagnosis/results/runs/pdm-dev-aggregate.json

python -m CausalDiagnosis experiments summarize-declared-run \
  --run CausalDiagnosis/results/runs/faultarena-train-pilot \
  --out CausalDiagnosis/results/runs/faultarena-train-aggregate.json
```

Inspect incomplete episodes locally before increasing pilot size. Completion,
structural acceptance, numeric matching and trajectory diagnostics are distinct
quantities. Semantic quality is unscored without a judge. Official FaultArena
matcher and evaluator parity require the missing source and a training-only
comparison before held-out evaluation. Raw inputs, per-case traces and answers
stay local; publish only reviewed aggregates. These development summaries do not
enter the recorded-level result tables or establish a run of record.
