"""Read-only diagnostic tasks from pinned HSU TwinFlow recordings."""

COMMANDS = {"audit": "CausalDiagnosis.frameworks.TwinFlow.audit"}

LISTS = {"harness": ("__init__.py",), "analysis": ("audit.py",),
         "episode": ("data.py", "contract.py", "episode_port.py", "server.py")}
