"""The declaration of the FaultArena adapter. No run of the episode driver loads it, so it names no list and its files fall to the
list of a framework file that its declaration names in no list."""

COMMANDS = {
    "release": "CausalDiagnosis.frameworks.FaultArena.cli",
    "replay-audit": "CausalDiagnosis.frameworks.FaultArena.replay_audit",
}
