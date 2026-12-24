"""Check the S7 claim against generated labels before presenting a declaration demo."""
import argparse
from pathlib import Path

from CausalDiagnosis.environment.reference_policies.diagnosability_label import start_grade
from CausalDiagnosis.experiments.episode_runners.run_configuration import load_config, load_world
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.recorded_history_env import RecordedRigEnv


def main():
    _, cycles, blocks = load_world()
    _, original = load_config(str(Path(__file__).parent / "configs" / "local_eight_scn7.json"))
    _, alternate = load_config(str(Path(__file__).parent / "configs" / "development_s7_joint.json"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require", choices=["archived", "candidate"], help="Fail if this preset cannot earn declaration credit")
    required = parser.parse_args().require
    eligible = {}
    for name, config in (("archived", original), ("candidate", alternate)):
        env = RecordedRigEnv(cycles, blocks, config)
        env.reset(0)
        grade = start_grade(env)
        if grade is None:
            raise RuntimeError(f"{name} has no grade")
        greedy, e18 = grade["separable"], grade["e18"]["separable"]
        eligible[name] = not greedy and not e18
        print(name, env.initial, f"greedy_separable={greedy} e18_separable={e18} eligible_with_citation={not greedy and not e18}")
    if required and not eligible[required]:
        raise SystemExit(f"S7 {required} is not eligible for the insufficient-evidence demonstration")


if __name__ == "__main__":
    main()
