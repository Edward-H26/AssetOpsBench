"""Declared episode adapter and source identity for this framework."""

COMMANDS = {"replay-audit": "CausalDiagnosis.frameworks.FaultArena.replay_audit"}

LISTS = {"analysis": ("replay_audit.py",), "harness": ("__init__.py",), "episode": ("episode_port.py",)}
