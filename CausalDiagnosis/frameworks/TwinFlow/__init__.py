"""Read-only diagnostic tasks from pinned HSU TwinFlow recordings."""

COMMANDS = {"audit": "CausalDiagnosis.frameworks.TwinFlow.audit",
            "evidence-audit": "CausalDiagnosis.frameworks.TwinFlow.evidence_audit",
            "paired-pilot": "CausalDiagnosis.frameworks.TwinFlow.paired_pilot"}

LISTS = {"harness": ("__init__.py", "paired_pilot.py"), "analysis": ("audit.py", "evidence_audit.py"),
         "episode": ("data.py", "contract.py", "episode_port.py", "server.py")}
