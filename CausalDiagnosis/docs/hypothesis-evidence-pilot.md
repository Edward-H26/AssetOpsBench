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

## Registered predictions and distinguishing reads

`plan_evidence` registers at least two candidate hypotheses before any of their
claimed fields have been read in the episode. Each candidate supplies
`candidate_id`, a nonempty `rationale` and a nonempty list of predictions. The
rationale should connect public system knowledge to expected signal behavior;
the tool does not certify that physical explanation. A prediction has `field`,
`metric`, `operator` and `value`, without an evidence ID because the read has not
happened yet. `last_rows` fixes the requested window.

The returned immutable plan ID covers the candidates, predictions, source,
units and exact time grid. The tool ranks fields by the number of candidate
pairs with provably disjoint predicates on the same metric. Strict numeric
boundaries, equality and categorical alternatives are handled explicitly.
Overlapping predictions get no separation credit, and candidate pairs with no
proved separator are listed separately. Internally contradictory candidate
predictions are refused. This rule inspects no reading values and estimates no
information gain, fault probability or expected diagnosis accuracy.

Read a suggested field using the returned `last_rows`, retain its evidence ID,
then call `check_planned_hypotheses(plan_id, evidence_ids)`. That call binds the
unchanged predictions to evidence from the exact source, unit and time grid.
Matching only the first/last timestamp and sample count is insufficient.
Unread fields, other windows and missing metrics remain undetermined. Registering
new predictions for an already read field is refused, while existing plan IDs
remain usable. Planning alone does not count as an observation and cannot
satisfy the submission prerequisite.

Candidates may represent single or multiple-fault explanations. The tool does
not force one winning cause: several candidates may be consistent, none may be
consistent, and a bad physical prediction can be contradicted even when its
proposed cause is real. The model must distinguish revising a prediction from
rejecting a root cause. The original `check_hypotheses` remains available for
exploratory checks, but those checks have no pre-read registration guarantee.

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
starts actual MCP subprocesses, registers fixed complementary control
predictions for an unread public field, follows the suggested read, and checks
the predictions against served values. Wrong-window evidence must remain
undetermined, and late registration of observed fields is refused. It submits
an invented empty diagnosis only to close each
smoke episode; it evaluates no diagnosis quality. The alert windows still come
from the existing source-labelled episode construction. Only the prediction
checks are independent of reference labels.

Raw evidence and transcripts stay in the ignored run folder. Only
`aggregate.json` is suitable for publication. Input/hash and label parity checks
remain available through the separate `twinflow audit` command.
The [saved aggregate check](../results/twinflow-hypothesis-tools-audit.json)
also distinguishes protocol preparation from model evaluation.
The [registered-read aggregate](../results/twinflow-registered-reads-audit.json)
adds pre-read registration, suggested-read and wrong-window controls.

## Paired model experiment

The experiment compares `raw_only`, with the existing read/submit tools, against
`hypothesis_tools`, which additionally exposes summaries, prediction checks,
registered prediction plans and planned-evidence checks. Both use identical
development case IDs, source knowledge, measurement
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
completion from correctness. The paired aggregate recovers both variants from
their persisted run records, including requests from an unfinished episode that
has no final score row yet. Request records and episode counters are combined
without double counting. Missing or damaged records set `model_calls_complete`
false; `model_calls` is then only an observed lower bound, not a billing total.
Both expected groups and their selected denominators remain visible if a later
variant fails. Collection errors are reported by type without publishing raw
error text, and do not replace the original run error.
`comparison.json` contains aggregate summaries, while each variant retains its
own source identity, model calls and run records. `paired_metrics` reports the
assisted-minus-raw difference only where both scores exist, with the remaining
selected pairs explicitly missing. Null scores are never converted to zero.

The next experiment should inspect whether candidates make useful, distinct
predictions and whether those predictions motivate informative reads. Tool
availability alone does not guarantee either behavior. Keep the official test
partition out of policy selection, and freeze any later signal-selection policy
on development before evaluating it on test.
