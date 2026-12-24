"""Check the S7 claim against generated labels before presenting a declaration demo."""
import dataclasses
from pathlib import Path

from CausalDiagnosis.environment.reference_policies.diagnosability_label import start_grade
from CausalDiagnosis.experiments.episode_runners.run_configuration import load_config, load_world
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.recorded_history_env import RecordedRigEnv


def main():
    _, cycles, blocks = load_world()
    _, original = load_config(str(Path(__file__).parent / "configs" / "local_eight_scn7.json"))
    candidate = [100, 73, 0, 115]
    alternate = dataclasses.replace(original, start=dict(original.start, combination=candidate), allowed=[candidate])
    for name, config in (("S7 archived", original), ("S7 candidate only", alternate)):
        env = RecordedRigEnv(cycles, blocks, config)
        env.reset(0)
        grade = start_grade(env)
        if grade is None:
            raise RuntimeError(f"{name} has no grade")
        greedy, e18 = grade["separable"], grade["e18"]["separable"]
        print(name, env.initial, f"greedy_separable={greedy} e18_separable={e18} eligible_with_citation={not greedy and not e18}")


if __name__ == "__main__":
    main()
