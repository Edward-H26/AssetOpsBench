# Evidence-analysis tools and the development pilot

## Available analysis

The shared `agents/utils/evidence_analysis.py` operates only on immutable public
table observations. It has no dataset names, private labels, trained thresholds
or model dependencies. The existing normalized answer format is unchanged.

`summarize_table` returns the exact source evidence identifier and coverage,
observed extrema, first and last observed values, net change, and missingness.
Boolean and categorical transition counts use adjacent observed pairs only;
they never bridge a missing sample. With no observed adjacent pair the transition
count is unavailable, not zero. With fewer than two numeric observations or an
unrepresentable numeric difference, net change is unavailable. A positive net
change does not establish a monotonic trend or a causal fault.

`assess_hypotheses` checks caller-supplied predictions. Every claim names an
already read evidence identifier, field, metric, operator and predicted value.
The result is consistent, contradicted or undetermined. Any contradicted claim
contradicts a candidate's conjunction; all claims must be checkable and
consistent for that conjunction to be consistent. Missing evidence and
unavailable metrics remain undetermined. A numerical prediction cannot silently
compare Boolean values as numbers. Thresholds are explicit candidate predictions,
not inferred normal ranges.

The recorded diagnosis adapter exposes these as `summarize_evidence` and
`check_hypotheses`. Both are knowledge tools requiring an earlier measurement
read. They neither acquire new readings nor count as an independent observation.
They cannot satisfy the measurement-before-submission rule on their own. They
receive no expected fault labels and return no diagnosis score or confidence.
The source ID remains available for citations in later planning turns.

## Example interaction

After reading a measurement selection, retain its returned evidence ID. A
prediction check can then use this shape with the actual returned identifier:

```json
{
  "hypotheses": [
    {
      "candidate_id": "candidate_with_positive_net_change",
      "claims": [
        {
          "evidence_id": "<returned evidence ID>",
          "field": "<field in that read>",
          "metric": "change",
          "operator": "gt",
          "value": 0
        }
      ]
    }
  ]
}
```

Metrics are `minimum`, `maximum`, `change`, `first`, `last`, `observed`, `missing`
and `transitions`. Operators are `eq`, `ne`, `lt`, `le`, `gt` and `ge`.
Categorical/Boolean values use compatible equality or inequality only.

This verifies a prediction about served measurements. It does not verify a root
cause. Public topology and component knowledge still have to justify why a
candidate predicts that signal behavior, and further readings may be necessary
to distinguish another candidate making the same prediction.

## Model-free development check

From the repository root in the Linux/WSL environment:

```bash
python -m CausalDiagnosis twinflow evidence-audit \
  --root CausalDiagnosis/datasets/twinflow/data \
  --out CausalDiagnosis/results/runs/evidence-analysis-smoke
```

Use a new output folder. The audit selects the fixed development partition,
starts actual MCP subprocesses, refuses an unread source ID, reads a fixed
public signal selection and checks complementary net-change predictions against
the served values. It submits an invented empty diagnosis only to close each
smoke episode; it evaluates no diagnosis quality. The alert windows still come
from the existing source-labelled episode construction. Only the prediction
checks are independent of reference labels.

Raw evidence and transcripts stay in the ignored run folder. Only
`aggregate.json` is suitable for publication. Input/hash and label parity checks
remain available through the separate `twinflow audit` command.
The [saved aggregate check](../results/twinflow-hypothesis-tools-audit.json)
also distinguishes protocol preparation from model evaluation.

## Paired model experiment

The experiment compares `raw_only`, with the existing read/submit tools, against
`hypothesis_tools`, which additionally exposes the summary and prediction-check
tools. Both use identical development case IDs, source knowledge, measurement
windows, model parameters and per-case model-request limits. Raw readings remain
available in both groups. This isolates availability of the analysis tools; it
does not isolate a fixed versus adaptive signal-selection policy.

Prepare and review the local protocol without an endpoint:

```bash
python -m CausalDiagnosis twinflow paired-pilot \
  --root CausalDiagnosis/datasets/twinflow/data \
  --out CausalDiagnosis/results/runs/prepared-evidence-ablation \
  --prepare-only --max-turns 8
```

`protocol.json` records selection and source identities. Its status is prepared
and its preparation model-call count is zero; no scores are generated. It
contains local case IDs and is not an aggregate publication artifact.

Once an endpoint is available, set `MODEL_NAME`, `MODEL_BASE_URL` and `API_KEY`,
then run in a different new folder:

```bash
python -m CausalDiagnosis twinflow paired-pilot \
  --root CausalDiagnosis/datasets/twinflow/data \
  --out CausalDiagnosis/results/runs/evidence-ablation \
  --model "$MODEL_NAME" --base-url "$MODEL_BASE_URL" \
  --api-key-env API_KEY --max-turns 8
```

The example cap is per case and per variant, not a global API-call allowance.
The variant order is fixed and the client does not promise deterministic model
outputs. Repeat/order controls can be added before a formal statistical claim.
The shared driver preserves each selected denominator and distinguishes
completion from correctness. The paired aggregate retains expected variants and
a failure status if a later variant fails; partial run evidence stays local.
`comparison.json` contains aggregate summaries, while each variant retains its
own source identity, model calls and run records.

The next experiment should inspect whether candidates make useful, distinct
predictions and whether those predictions motivate informative reads. Tool
availability alone does not guarantee either behavior. Keep the official test
partition out of policy selection, and freeze any later signal-selection policy
on development before evaluating it on test.
