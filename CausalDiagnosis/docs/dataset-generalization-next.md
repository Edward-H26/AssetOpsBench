# Dataset generalization work plan, 2026-12-07

## Repository baseline and decisions

Work is on `hpml/xinmian`. The previous dataset integration was `813b43f9`.
The current upstream `main`, through `aec8630a`, was merged without conflicts
before adding this port. It changes planning refusals, observation-span text,
belief replay and existing agent examples. Those changes are retained. The
existing PdM QA and FaultArena workflows remain on the declared episode driver;
new raw recordings must not be forced into the hydraulic repair model.

| Candidate | Evidence inspected | Decision |
| --- | --- | --- |
| [HSU TwinFlow](https://github.com/imb-hsu/twinflow) | Pinned prepared measurement/fault tables, public component knowledge, evaluator, separate data license | Implement recorded diagnosis across all 19 published scenarios. |
| [NASA ADAPT](https://data.nasa.gov/dataset/adapt-dataset) | Official catalog and legacy resource URLs | Relevant electrical-system domain, but defer the port until the experiment log and files can be retrieved and aligned. |
| [Tennessee Eastman](https://github.com/Blound04/tennessee-eastman-dataset) | Pinned repository, real LFS workbook, generation and initialization scripts | Potential second domain. Defer scored episodes until channel semantics, fault-onset provenance and split policy are established. |

## Step 1: reproduce and audit TwinFlow inputs — completed

The source manifest pins revision `d8c623bbf3866b6edef4ef3f3b160229fd5c46f4`
and SHA-256 for 43 files, 154,925,934 bytes. All nine training scenarios and ten
test scenarios provide 684,000 sampling times across five equipment areas.
The initial five-scenario pilot was expanded after its input audit passed.
Code is MIT and benchmark material
is CC BY 4.0, as the upstream `LICENSE` and `LICENSE-DATA` state. Raw files stay
ignored. The reproducible download command is in [the port guide](../frameworks/TwinFlow/README.md).

**Acceptance:** every source file verifies; measurements and labels align;
source partitions stay separate; missing labels are refused. Fourteen scenarios
have early timestamp disorder. Both tables are sorted identically, retaining all
rows. Official label rules and unique event endpoint times match before/after
this normalization across all 19 scenarios. The audit is reproducible with the
pinned official evaluator; its aggregate output is
[twinflow-offline-audit.json](../results/twinflow-offline-audit.json).

## Step 2: connect recorded diagnosis — completed

The `twinflow` episode descriptor discovers a framework adapter. The adapter
serves a causal 64-sample window and source-published component knowledge through
five read/submit tools. Only the evaluator reads private fault labels. The
launcher receives an explicit public projection, with no raw data root or fault
schedule. All-active set diagnosis supports simultaneous faults and nested paths.

**Acceptance:** all 18 training and 200 test diagnostic windows pass shared-CLI
validation with zero model calls;
tests cover missing labels, timestamp alignment, sorting, no future readings,
checksum changes, no private references in model prompts, extra/wrong guesses,
and observation-before-submission. A real MCP subprocess and the shared agent
runner are checked using invented answers. These are interface checks, not model
quality measurements. The focused regression suite has 173 distinct passing tests
across shards, with hydraulic recording fixtures disabled. Eleven tests are new
for TwinFlow. One source-drift refusal during concurrent editing passed on rerun
after code changes were frozen. No full hydraulic regression is claimed.

The adaptation uses oracle event-end alerts. It supplies neither anomaly
detection nor repair actions. Its set scores differ from official multiclass
DX scores. Official metric equivalence remains unclaimed.

## Step 3: extend coverage and freeze the evaluation protocol

1. Completed acquisition: all nine source training repetitions and all ten
   test scenarios are pinned. The full-release audit repeats checksum, label
   and endpoint checks. Preserve scenario-level splits.
2. Completed: `datasets/twinflow/split.json` reserves source training repetition
   3 for `dev`, and repetitions 1 and 2 for `train`. The rule is independent of
   labels. The legacy `training` selector remains the source union for audits.
   Keep official test recordings out of prompt or policy tuning. The current
   [development audit](../results/twinflow-development-audit.json) records
   source validation, partition counts and the real MCP check.
3. Completed acquisition: non-AMR test areas are also pinned, without tuning
   any model on them. Freeze the protocol before running model evaluation. Publish
   aggregate coverage and missingness, not source rows or case answers.
4. Keep the oracle-alert condition explicit. For anomaly detection, design a
   separate protocol with nominal windows and without label-selected endpoints.
5. Do not add repairs by selecting a later healthy recording. That would be an
   unsupported counterfactual, since a recording does not establish the outcome
   of an arbitrary agent action.

**Acceptance:** frozen scenario-level development/test split, no tuning on test,
several equipment families, explicit coverage counts, and a repeated input audit.
Acquisition, offline coverage and the scenario-level development partition are
complete. Model settings still need to be selected on development and frozen
before a formal test experiment.

## Step 4: model pilot — waiting for a supplied endpoint

The user selected offline work for now. No external model API was called.
Once an OpenAI-compatible endpoint and model are available, run the three-case
development command in [the port guide](../frameworks/TwinFlow/README.md). Check
measurement use, refusals, completion, invalid output and context size locally.
Freeze settings before test evaluation. Retain all selected cases in aggregates,
including incomplete ones. Publish completion separately from exact-match and
pair scores, with semantic quality left null unless independently evaluated.

## Step 5: Tennessee Eastman evidence gate

Pinned source: `fde08b233c4673392a4cfdd9521804196bece8cf`. The actual
`simulations/mode_1/faults/mode1_1_1.xlsx` was downloaded from Git LFS and
inspected locally. It has 3,001 rows and 42 columns: `Time`, then `xmv-1` through
`xmv-41`. Its SHA-256 is
`e613c788649dcf8efb87e6b47c573c512cad9ed25690293e66f3e80d5c418cdb`.

The headers are misleading if interpreted as the conventional 12 manipulated
variables. `simulator/Mode_1_Init.m` says `simout` holds 41 plant outputs, while
`xmv` separately holds 12 manipulated variables; `auto_run.m` writes `simout`
using `xmv-*` headers. The inspected generator currently loops faults 10–21 and
batches 6–10, whereas the README describes 1–21 and 1–5. It does not itself
establish the provenance or onset of the inspected batch. There is no row-level
fault indicator in that workbook. Do not assume a different TEP release's
sampling, onset index or column mapping.

Next steps and acceptance:

1. Model tracing is complete: the checked model exports 41 measured outputs
   through `xmeas` to `simout`, uses hours with a save period of `1/60`, and
   routes disturbance flags through a delay controlled by a constant of 10.
   This is a candidate model delay, not a verified onset for the workbooks.
   A further discrepancy remains: C source disturbance 21 is random feed-A
   temperature, while the README describes a fixed stream-4 valve.
   Confirm the actual generator/model and fault dictionary for batches 1–5
   with the publisher or accompanying provenance before assigning scored labels.
2. Only if confirmed, create a checked channel dictionary and a per-run fault
   timing manifest from that source evidence. Unknown faults 16–20 can be
   evaluated by fault ID, but cannot be assigned invented physical root causes.
3. Prefer a read-only full-run or post-onset diagnostic task. Keep operating mode
   and batch as grouping keys. Hold out complete independent runs; do not randomly
   split adjacent time windows. Mode 3/4 normal-only files cannot establish
   cross-mode fault diagnosis by themselves.
4. Add a separate port only after those checks. If onset cannot be established,
   restrict any experiment to clearly named **file-level fault classification**;
   do not publish pointwise detection or onset localization scores.

The reproducible [TEP source audit](../frameworks/TennesseeEastman/README.md)
checks pinned files, traces model connections and exports a public model-channel
dictionary. Its [aggregate report](../results/tennessee-eastman-source-audit.json)
keeps workbook provenance and fault-onset verification explicitly false.

No MATLAB installation is needed to read the existing workbooks. MATLAB/Simulink
may be needed to reproduce the original generator; do not install it just to
download data.

Optional manual download on a Linux/WSL machine with Git LFS:

```bash
mkdir -p "$HOME/datasets"
cd "$HOME/datasets"
GIT_LFS_SKIP_SMUDGE=1 git clone https://github.com/Blound04/tennessee-eastman-dataset.git
cd tennessee-eastman-dataset
git checkout fde08b233c4673392a4cfdd9521804196bece8cf
git lfs install --local
git lfs pull --include="simulations/mode_1/faults/mode1_1_1.xlsx"
sha256sum simulations/mode_1/faults/mode1_1_1.xlsx
```

Check the hash above. A 132-byte text file beginning `version https://git-lfs`
is a pointer, not the workbook. To retrieve other batches, change the LFS include
pattern explicitly; do not download the whole release unnecessarily. Read the
source license and retain its notice. The repository license is MIT, but do not
treat a software-license heading as independent proof about every underlying
source's redistribution terms. Our project still keeps all raw data local.

## Step 6: NASA ADAPT acquisition gate

The official catalog describes electrical power-system fault experiments at
2 Hz with 128 sensor channels and one file per experimental run. It links
`dataset_text.zip`, `Experiment_Log.xls`, diagrams and a paper. The catalog's
license field says **License not specified**. During this work the legacy
`c3.nasa.gov` file host could not be reached from the available download tools.
No ADAPT archive was downloaded and no scored ADAPT port is claimed.

Manual steps if the legacy host works on your network:

1. Open [the official catalog](https://data.nasa.gov/dataset/adapt-dataset).
   Under Data and Resources, open `dataset_text.zip` and `Experiment_Log.xls`,
   then choose **Go to resource**. Download both, plus the PDF and diagram zip,
   into a local folder outside Git. Do not substitute the MATLAB archive unless
   the text archive is unavailable and its equivalence is checked.
2. If a link fails, record the failing URL and HTTP/browser error. Check the
   linked Diagnostic Challenge Competition page or contact the catalog
   maintainer shown on the page, asking for the current official archive, log,
   version/checksums, and usage terms. No request has been sent on your behalf.
   A catalog page alone does not mean the referenced file server is reachable.
3. In PowerShell, record local integrity hashes, for example:
   `Get-FileHash -Algorithm SHA256 'D:\datasets\ADAPT\dataset_text.zip'`.
   This records what was received; compare with publisher hashes if supplied.
   Keep the experiment log and source/version metadata with the archive.
4. Inspect the log to map each recording to its injected fault, affected
   component, command sequence and onset/clear times. Distinguish physical
   failures from sensor corruption and commanded switching. Do not label all
   voltage changes as hardware failures.
5. Decide splits at the experiment/scenario level, group repeats of the same
   injected scenario, and preserve separate development/test groups. Add only
   source-supported fault targets and public topology documentation.
6. Build a read-only evidence port once alignment and terms are resolved. Repair
   or switching actions need validated transition semantics beyond this dataset
   loader and are not an automatic consequence of having switch-state signals.

**Acceptance:** retrievable, versioned source and log; hash verification;
documented use terms; reproducible sensor/log alignment; validated labels and
scenario-level splits. Until then, ADAPT remains a candidate rather than a
registered benchmark.

## Shared agent continuation

[The cross-dataset update](general-agent-dataset-updates.md) documents immutable
mixed-type table evidence, coverage and missingness, idempotent memory, paged
signal discovery, and proposed model ablations. The core names no dataset and
uses the existing normalized answer envelope. Source-specific repair semantics
and fault dictionaries remain in adapters. No served-model improvement is claimed.

The next dependency now has [deterministic evidence summaries, explicit
prediction checks and a paired development runner](hypothesis-evidence-pilot.md).
Their model-free checks exercise served evidence, not root-cause quality. The
paired protocol compares analysis-tool availability on the same development
windows. A logical read planner now ranks candidate-separating fields from
pre-registered predictions and checks exact-window evidence. The paired runner
also recovers failed-variant request records and preserves missing score pairs.
Model validation of physically useful predictions and read choices remains open.
