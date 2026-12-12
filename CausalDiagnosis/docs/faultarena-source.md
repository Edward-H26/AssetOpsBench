# FaultArena data and simulator source

The pinned release comes from the
[dataset repository](https://huggingface.co/datasets/faultarena/FaultArena).
It contains case records, official partitions, tool definitions, images and
metadata. The pinned file listing contains no simulator or evaluator program,
and its README provides no code repository link. Tool definitions are not an
executable simulator. A downstream fine-tuning project does not establish the
benchmark's official matching and scoring behavior.

The `LICENSE` of the release is a placeholder for anonymous review that grants no
redistribution. This repository contains no file of the release.

The dataset downloader is:

```bash
python -m CausalDiagnosis faultarena release download --out "$RELEASE" --include-images
```

The destination must be new. A preserved and audited local copy needs no new
download. The downloader does not install an official simulator.

## Missing artifact

Without the simulator and the evaluator, the release does not state how hidden
actions with identical tool names and arguments are told apart, or how diagnosis
quality and the DAG metrics are scored. Once a source address is confirmed, keep
its checkout separate from this repository, pin its revision and compare it on
training cases before changing matching or scoring. Do not guess a repository
address or download an unrelated project under the benchmark's name.

## Available local path

The shared replay under `CausalDiagnosis/environment/scripted_cases/` and the
adapter under `CausalDiagnosis/frameworks/FaultArena/` implement an explicitly
declared exact-argument policy. `replay_audit` reports signatures that this policy
cannot select uniquely. It does not resolve them with hidden DAG annotations,
discard cases or report semantic quality. This implementation supports wiring
tests while official-source equivalence remains unverified.
