"""The two reference designs through the driver on the work order progress of the AssetOpsBench rows with a clock
(CausalDiagnosis/docs/designs/waits-and-notices.md, section 4.14): --agent agent_as_tool and --agent plan_execute, with a scripted
stand-in for SGLang's completion routes in place of a model, with and without the CausalDiagnosis MCP, on the development starts of
the asset at the smallest --start-cap the driver takes, so that a case plays that many episodes and the script goes in once per
episode. In every episode the script reads one field of the cheapest sensor group, submits a diagnosis, places two work orders one
after the other on the child assets of the first two components, the second after a thought of one cycle of generated tokens
where the clock charges them, waits where the task server lists the wait and ends the task. On the presets of
work_order_progress_plays.play_presets the next request of the agent that placed the first order holds that order's accepted
answer as the agent reads it, with the receipt whose list of open work orders holds the order. Every played episode is recorded
for the comparison of two trees (work_order_progress_plays.record), on these presets and on the base preset.
No network, no model."""
import importlib.util
import json
from pathlib import Path

import pytest

from CausalDiagnosis.datasets.hyd_1.hyd_1_tables import default_facts_path

if not Path(default_facts_path()).exists():
    pytest.skip("no data file in this clone, as ASSETS_WITHOUT_DATA=1 states", allow_module_level=True)
if importlib.util.find_spec("mcp") is None:
    pytest.skip("needs the mcp package", allow_module_level=True)

from CausalDiagnosis.datasets.dataset_loader.profile_registry import get_profile
from CausalDiagnosis.datasets.splits.development_split import DEVELOPMENT_SEED, coverage_order, development_starts, faulty_levels
from CausalDiagnosis.experiments.episode_runners.run_configuration import load_config, load_world
from CausalDiagnosis.experiments.episode_runners.run_folder_layout import episode_name
from CausalDiagnosis.experiments.episode_runners.servers_of_a_run import TASK_SERVER
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Agent_As_Tool_Paper import sub_agent_registry
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Agent_As_Tool_Paper.react_tool_adapter import one_line
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Plan_Execute_Paper.runner import plan_agent
from CausalDiagnosis.frameworks.AssetOpsBench.agents.tests.test_plan_execute_driver import END_TASK, PORTS, _calls_of, _play, _script
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers import aob_tool_contract as layer_contract
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.metering_receipts import split_receipt
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.tests import work_order_progress_plays as plays
from CausalDiagnosis.utils.json_files import read_json

ORDER = "generate_work_order"
WAIT = "wait_for_notification"
_PLAYED = {}  # (agent, preset, with the MCP) -> the play of the case, played once per process


def _planned(agent):
    """The name under which the planner of Plan-Execute knows the sub-agent of Agent-As-Tool of that name."""
    return plan_agent(next(spec for spec in sub_agent_registry.SURFACES["rig"] if spec.name == agent))[0]


def _start_cap(config):
    """The number of development starts that cover every faulty level, the smallest --start-cap the driver takes
    (planned_episodes.capped_starts)."""
    _facts, _cycles, blocks = load_world(asset_id=config.asset_id)
    starts = development_starts(get_profile(config.asset_id), set(blocks))
    healthy = [config.healthy[c] for c in config.components]
    covering, _rest = coverage_order(starts, lambda start: faulty_levels(start, healthy), DEVELOPMENT_SEED)
    return len(covering)


def _tasks(config, wait):
    """The tasks of the script, each (request, sub-agent of Agent-As-Tool, agent of the planner of Plan-Execute, steps, answer), and
    the arguments of the first order: one reading of the first field of the cheapest sensor group, a diagnosis that holds the first
    two components at a faulty level and the others healthy, the two orders in two steps of the WO agent, the second after a thought
    of one cycle of generated tokens where the clock charges them and else after a thought of the form of the first, a wait for as
    long as an order lasts where the task server lists the wait, and the end of the task. Every name and value comes from the
    configuration and the profile of its asset."""
    assert len(config.components) >= 2, f"the asset {config.asset_id} has fewer than two components to order"
    profile = get_profile(config.asset_id)
    site = profile.registry_entry()["site"]
    prices = config.prices["read"]
    group = min(prices, key=lambda name: (prices[name], name))
    field = profile.field_name(config.sensor_groups[group][0])
    ordered = config.components[:2]
    levels = {c: next(level for level in config.levels[c] if level != config.healthy[c]) if c in ordered else config.healthy[c]
              for c in config.components}
    diagnosis = ", ".join(f"{c}={level}" for c, level in levels.items())
    orders = [f"description=repair the {c}, asset_num={layer_contract.child_asset(config.asset_id, c)}, site_id={site}" for c in ordered]
    reading = json.dumps({"site_name": site, "asset_id": config.asset_id, "sensors": [field], "limit": 1})
    tasks = [(f"read the field {field} once", "IoTAgent", [("I need one reading.", "history", reading)], "The reading is in"),
             (f"submit the diagnosis {diagnosis} with no evidence", "TaskAgent",
              [("I submit the diagnosis.", "submit_diagnosis", f"{diagnosis}, evidence_ids=None")], "The diagnosis is submitted"),
             (f"create a work order on the {ordered[0]} and then one on the {ordered[1]}", "WOAgent",
              [(f"I create the work order on the {ordered[0]}.", ORDER, orders[0]),
               (" ".join(["weighing"] * plays.think_tokens(config)) or f"I create the work order on the {ordered[1]}.", ORDER, orders[1])],
              "The work orders are created")]
    if wait:
        lasts = max(config.durations["lead_time"].values()) + max(config.durations["repair_downtime"].values()) + 1
        tasks.append(("wait for the next notification", "TaskAgent", [("I wait for the next notification.", WAIT, f"timeout={lasts}")],
                      "The wait ended"))
    tasks.append(("end the task with the summary the work orders were placed", "TaskAgent",
                  [("I need to end the task.", END_TASK, "summary=the work orders were placed")], None))
    return [(request, agent, _planned(agent), steps, answer) for request, agent, steps, answer in tasks], orders[0]


def _played(tmp_path_factory, monkeypatch, agent, name, diagnostics):
    """The play of a case, once per process: the configuration, the rows, the episode folders, the replies left over, the
    components ordered and the arguments of the first order. Its episodes are recorded where the records variable names a folder."""
    key = (agent, name, diagnostics)
    if key not in _PLAYED:
        _name, config = load_config(name)
        tasks, first_order = _tasks(config, WAIT in layer_contract.tools_for(TASK_SERVER, config))
        cap = _start_cap(config)
        args = ["--config", name, *([] if diagnostics else ["--no-diagnostics"]), "--starts", "development", "--start-cap", str(cap)]
        run_dir, rows, _meta, ep = _play(tmp_path_factory.mktemp(f"{agent}_{name}"), monkeypatch, _script(agent, tasks) * cap, args, agent)
        episodes = [run_dir / episode_name(row["seed"]) for row in rows]
        plays.record(agent, diagnostics, name, episodes)
        _PLAYED[key] = {"config": config, "rows": rows, "episodes": episodes, "left": len(ep.script), "ordered": config.components[:2],
                        "first_order": first_order}
    return _PLAYED[key]


@pytest.mark.parametrize("diagnostics", [True, False], ids=["with_mcp", "without_mcp"])
@pytest.mark.parametrize("agent", PORTS)
@pytest.mark.parametrize("name", plays.all_presets())
def test_each_port_plays_the_two_orders_on_the_development_starts(tmp_path_factory, monkeypatch, name, agent, diagnostics):
    """Every episode of the case plays a development start of the asset and none of its test set, ends by finish with no error and
    uses up its copy of the script; it creates the two orders one after the other, the second, where the clock charges thinking,
    after the thinking of its thought and while the first is still open. This holds on every tree."""
    played = _played(tmp_path_factory, monkeypatch, agent, name, diagnostics)
    rows = played["rows"]
    assert rows and all(row["error"] == "" and row["end_reason"] == "finish" for row in rows), [(r["error"], r["end_reason"]) for r in rows]
    assert played["left"] == 0, f"{played['left']} replies of the script were not used"
    plays.assert_development(played["config"], [plays.played_start(ep_dir) for ep_dir in played["episodes"]])
    for ep_dir in played["episodes"]:
        plays.assert_one_after_the_other(played["config"], ep_dir, played["ordered"])


@pytest.mark.parametrize("diagnostics", [True, False], ids=["with_mcp", "without_mcp"])
@pytest.mark.parametrize("agent", PORTS)
@pytest.mark.parametrize("name", plays.play_presets())
def test_the_next_request_of_the_agent_that_placed_the_first_order_holds_its_accepted_answer_and_the_open_orders(tmp_path_factory, monkeypatch,
                                                                                                                 name, agent, diagnostics):
    """In every episode the answer of the first order, as one_line hands it to a ReActXen agent, is in the next request of the agent
    that placed it and in none before: the accepted body with its expected close, and the receipt whose list of open work orders
    holds the order, in the fields of that list, with the same expected close."""
    played = _played(tmp_path_factory, monkeypatch, agent, name, diagnostics)
    for ep_dir in played["episodes"]:
        order = next(t for t in read_json(ep_dir / "trajectory.json") if t["tool"] == ORDER and t["error"] is None)
        body, receipt = split_receipt(order["response"])
        assert receipt is not None and "open_work_orders" in receipt, f"the receipt of the first order lists no open work orders: {receipt}"
        from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.work_order_progress import ACCEPTED, ORDER_FIELDS
        body = json.loads(body)
        listed = [row for row in receipt["open_work_orders"] if row["id"] == body["wonum"]]
        assert body["operation_status"] == ACCEPTED and [set(row) for row in listed] == [set(ORDER_FIELDS)], (body, receipt)
        assert listed[0]["expected_close_t"] == body["expected_close_t"], (body, listed)
        calls = _calls_of(read_json(ep_dir / "llm_calls.json"), order["agent"])
        sent = [i for i, call in enumerate(calls) if played["first_order"] in (call.get("reply") or "")]
        assert len(sent) == 1 and sent[0] + 1 < len(calls), (order["agent"], sent, len(calls))
        seen = one_line(order["response"])
        assert [seen in call["prompt"] for call in calls[:sent[0] + 2]] == [False] * (sent[0] + 1) + [True], calls[sent[0] + 1]["prompt"][-1500:]
