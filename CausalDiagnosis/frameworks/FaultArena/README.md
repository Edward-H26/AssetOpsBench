# FaultArena declared adapter

`episode_port.py` supplies the runtime factory named by
`CausalDiagnosis/datasets/faultarena/episode.json`. The data descriptor and local
release remain in that dataset folder; executable framework code stays here.
The shared registry imports the factory only when a run selects it.

`replay_audit.py` checks training inputs against the current exact-argument
policy. Run it with `python -m CausalDiagnosis faultarena replay-audit --help`.
This is an adapter audit, not the official simulator or evaluator. See
`CausalDiagnosis/docs/faultarena-source.md` for the source-code boundary and
`CausalDiagnosis/docs/declared-episodes.md` for run commands.

The literal `LISTS` declaration classifies registration as harness, the adapter
as episode and the offline replay audit as analysis. Adapter provenance also
hashes local helper files. No release records or images belong to this package.
