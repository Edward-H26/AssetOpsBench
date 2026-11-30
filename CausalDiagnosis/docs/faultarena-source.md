# FaultArena data and simulator source

The pinned release comes from the
[dataset repository](https://huggingface.co/datasets/faultarena/FaultArena).
It contains case records, official partitions, tool definitions, images and
metadata. The pinned file listing contains no simulator or evaluator program,
and its README provides no code repository link. Tool definitions are not an
executable simulator. A downstream fine-tuning project does not establish the
benchmark's official matching and scoring behavior.

The dataset downloader is:

```bash
python -m CausalDiagnosis.debug.general_dataset.versions.v001.faultarena download \
  --out CausalDiagnosis/datasets/faultarena/data/release --include-images
```

The destination must be new. A preserved and audited local copy needs no new
download. The downloader does not install an official simulator.

## Requesting the missing artifact

Use the official repository's
[Community page](https://huggingface.co/datasets/faultarena/FaultArena/discussions)
to ask for the simulator and evaluator source, or check the paper's code and
supplementary-material links when those are supplied. A request can ask:

> Where can the official FaultArena simulator and evaluation code be downloaded?
> In particular, how are multiple hidden actions with identical tool names and
> arguments disambiguated, and how are diagnosis quality and DAG metrics scored?

No inquiry is sent automatically. Once a source address is confirmed, keep its
checkout separate from this repository, pin its revision and compare it on
training cases before changing matching or scoring. Do not guess a repository
address or download an unrelated project under the benchmark's name.

## Available local path

The shared replay under `CausalDiagnosis/environment/scripted_cases/` and the
adapter under `CausalDiagnosis/frameworks/FaultArena/` implement an explicitly
declared exact-argument policy. `replay_audit` reports signatures that this policy
cannot select uniquely. It does not resolve them with hidden DAG annotations,
discard cases or report semantic quality. This implementation supports wiring
tests while official-source equivalence remains unverified.
