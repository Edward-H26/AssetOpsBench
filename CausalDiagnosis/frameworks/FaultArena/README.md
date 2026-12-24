# FaultArena adapter

This adapter plays the scripted cases of
[faultarena/FaultArena](https://huggingface.co/datasets/faultarena/FaultArena) on the
runner of the declared episodes. `episode_port.py` supplies the factory that
`CausalDiagnosis/datasets/faultarena/episode.json` names, over the shared replay in
`CausalDiagnosis/environment/scripted_cases/`. See
`CausalDiagnosis/docs/declared-episodes.md` for the commands of a run and
`CausalDiagnosis/docs/faultarena-source.md` for what the release lacks.

The release is an anonymous review package. Its `LICENSE` is a placeholder that grants no
redistribution and no commercial use. This repository contains no file of the release.

## Local download

```bash
python -m CausalDiagnosis faultarena release download --out "$RELEASE" --include-images
python -m CausalDiagnosis faultarena release audit --release "$RELEASE" --out NEW_REPORT.json
```

`RELEASE` names a new local folder, such as one under
`CausalDiagnosis/datasets/faultarena/data/`, which Git ignores. `download.py` pins the
revision, and no login or GPU is required for it. `data/all.jsonl` embeds the complete
cases, so the individual files under `cases/` are not downloaded. The image flag also
fetches the image files; without it, the audit reports missing images. Running
multimodal cases as text-only is not equivalent to the original task.

`source.json` records the revision, file sizes and SHA-256 identities. The audit verifies
those bytes, partition disjointness and coverage, embedded case identity, tool
references, action identifiers, graph references, graph cycles and the availability of
the images. A nonzero exit with a written report means that the audit found source
issues. It leaves the release unchanged and removes no case.

## Public and private records

`FaultArenaRelease.task()` releases only the case identifier, the initial query and the
initial state. `tools()` reads the public tool contracts, including state changes that the
aggregate tool file omits. Hidden action arguments, observations, graphs and reference
answers belong to the simulator or the evaluator and never enter a prompt. The defaults
of `CausalDiagnosis/datasets/README.md` govern unstated power requirements and repeated
state-setting calls. The tests use invented cases alone.

## Replay audit

`python -m CausalDiagnosis faultarena replay-audit --help` lists the options of the audit
that checks the cases against the exact-argument policy of the replay. It is an audit of
this adapter, not the official simulator or evaluator. Run it before a model run and
leave the official test partition untouched. Source issues need explicit accounting
before a score of the trajectory; references are not repaired and no case is excluded.
