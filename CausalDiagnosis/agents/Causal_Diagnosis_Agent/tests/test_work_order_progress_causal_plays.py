"""The CausalDiagnosis agent through the driver on the work order progress of the AssetOpsBench rows with a clock
(CausalDiagnosis/docs/designs/waits-and-notices.md, section 4.14): EpisodeRunner with a scripted planner on AssetOpsBench's servers
over stdio on the memory store, with and without the CausalDiagnosis MCP, one episode per preset, the preset widened to the
development starts of its asset as --starts development plays it, at the first development start with two faulty components. The
script reads (the reads that the board advises, with the MCP, and one cycle of the cheapest group where no reading precedes the
diagnosis), diagnoses (rank 1 of the ranking with the MCP, the two faulty components of the start without it) and orders the first
component that its diagnosis holds faulty; at the next planning turn it orders the second, a reply that generates one cycle of
thinking tokens where the clock charges them; then it waits while an order is open, reads and finishes, or finishes where no
clock runs. On the presets of work_order_progress_plays.play_presets the board of the planning turn after the first order shows
each order with the expected close that the receipt of that order's answer lists. Every episode is recorded for the comparison of
two trees (work_order_progress_plays.record), on these presets and on the base preset. Run folders go under pytest's tmp_path."""
import dataclasses
import json

import pytest
from llm.base import LLMResult

from CausalDiagnosis.agents.Causal_Diagnosis_Agent.tests.test_causal_diagnosis_agent import (
    CAUSAL_SERVER, METERED_SERVERS, ORDER_ROW, RANK_ONE, EpisodeRunner, RecordingBackend, ScriptedPlanner, _section, advised_read, load_config,
    load_world, plan_json, reading_first, run_episodes)
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.tests.test_order_rule import _close_out, _order, _widened
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.prompts import PLANNING_HEADING
from CausalDiagnosis.datasets.dataset_loader.profile_registry import get_profile
from CausalDiagnosis.datasets.splits.development_split import development_starts
from CausalDiagnosis.experiments.episode_runners.run_folder_layout import episode_name
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.metering_receipts import split_receipt
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.tests import work_order_progress_plays as plays
from CausalDiagnosis.utils.json_files import read_json

ORDER_TOOL = "generate_work_order"  # the order call of the agent on AssetOpsBench's servers
WORK_ORDERS = "## Work orders"  # the section of the board that lists the agent's work orders
_PLAYED = {}  # (preset, with the MCP) -> the play of the case, played once per process


class _ThinkingPlanner(ScriptedPlanner):
    """The scripted planner whose reply that sends the second order generates tokens, the tokens of one cycle of thinking on the clock
    of the configuration (work_order_progress_plays.think_tokens), every other reply none."""

    def __init__(self, plans, state, tokens):
        super().__init__(plans)
        self.state, self.tokens = state, tokens

    def generate_with_usage(self, prompt, temperature=0.0):
        text = self.generate(prompt, temperature)
        return LLMResult(text=text, output_tokens=self.tokens if text == self.state.get("second") else 0)


def _two_faulty(levels, config):
    return sum(levels[c] != config.healthy[c] for c in config.components) >= 2


def _development_start(config, rule):
    """The configuration widened to the development starts of its asset, as --starts development plays it, at the first development
    start in grid order whose levels {component: level} meet rule(levels, config), and those levels. An asset without such a start
    fails by name."""
    _facts, _cycles, blocks = load_world(asset_id=config.asset_id)
    starts = development_starts(get_profile(config.asset_id), set(blocks))
    start = next((s for s in starts if rule(dict(zip(config.components, s)), config)), None)
    if start is None:
        pytest.fail(f"no development start of {config.asset_id} meets {rule.__name__}")
    return _widened(config, blocks, start), dict(zip(config.components, start))


def _rank_one_faulty(prompt, config):
    """The components that the top candidate of the ranking on the board holds faulty now, in the order of the configuration."""
    match = RANK_ONE.search(_section(prompt, "## Ranking"))
    assert match, "the board shows no ranking"
    levels = dict((part.rsplit(" ", 1)[0], int(part.rsplit(" ", 1)[1])) for part in match.group(1).strip().split(", "))
    return [c for c in config.components if levels[c] != config.healthy[c]]


def _plans(config, start, server, state):
    """The scripted model: with the MCP the reads that the board advises while nothing is committed; then a diagnosis, rank 1 with the
    MCP and the two faulty components of the start as its own candidate without it, with the order on the first component that it holds
    faulty; at the next planning turn the order on the second; then the close out. state keeps the components the diagnosis holds
    faulty and the reply that sends the second order."""
    def plans(prompt, call):
        advised = advised_read(prompt)
        if advised and server:
            return advised
        if "Commitment: none" in prompt:
            faulty = _rank_one_faulty(prompt, config) if server else [c for c in config.components if start[c] != config.healthy[c]][:2]
            state["faulty"] = faulty
            head = {"follow": 1 if server else None, "why": "scripted",
                    "steps": [{"tool": "submit_diagnosis", "args": {"candidate": 1}, "expect": {}, "evidence": []}, *map(_order, faulty[:1])]}
            if not server:
                head["candidates"] = [{**{c: start[c] for c in faulty}, "cites": []}]
            return json.dumps(head)
        if "second" not in state and len(state.get("faulty", ())) >= 2:
            state["second"] = plan_json([_order(state["faulty"][1])])
            return state["second"]
        return _close_out(prompt)
    return plans


def _played(tmp_path_factory, name, server):
    """The play of a case, once per process: the configuration, the row, the episode folder and the state of the script. Its
    episode is recorded where the records variable names a folder."""
    key = (name, server)
    if key not in _PLAYED:
        _name, config = load_config(name)
        config, start = _development_start(config, _two_faulty)
        config = type(config).from_json(dataclasses.replace(config, diagnostics_server=server).to_json())
        state = {}
        planner = _ThinkingPlanner(reading_first(_plans(config, start, server, state)), state, plays.think_tokens(config))
        facts_path, cycles, blocks = load_world(asset_id=config.asset_id)
        servers = (*METERED_SERVERS, CAUSAL_SERVER) if server else METERED_SERVERS
        options = {"branches": True, "single_hypothesis": False, "plan_length": None, "expectations": True, "rule_only": False}
        runner = EpisodeRunner(config, name, "causal", servers, cycles, blocks, facts_path, "causal-orders",
                               {"judge": None, "grade": False, "ranking_model": run_episodes.DEFAULT_RANKING_MODEL}, backend=RecordingBackend(planner),
                               scripted=planner, model=planner.model_id, causal_options=options, store={"kind": "memory"})
        ep_dir = tmp_path_factory.mktemp(f"causal_{name}") / episode_name(0)
        meta = {"config_name": name, "agent": "causal", "servers": list(servers), "model": planner.model_id, "clock_mode": config.clock_mode,
                "guidance_level": config.guidance_level}
        row = runner.play(ep_dir, ep_dir.name, 0, None, config, meta)
        plays.record("causal", server, name, [ep_dir])
        _PLAYED[key] = {"config": config, "row": row, "ep_dir": ep_dir, "state": state}
    return _PLAYED[key]


@pytest.mark.parametrize("server", [True, False], ids=["with_mcp", "without_mcp"])
@pytest.mark.parametrize("name", plays.all_presets())
def test_the_agent_plays_the_two_orders_on_a_development_start(tmp_path_factory, name, server):
    """The episode plays a development start of the asset and none of its test set and ends by finish with no error; its diagnosis
    holds two components faulty and it creates their orders one after the other, the second, where the clock charges thinking, after
    the thinking of the reply that sent it and while the first is still open. This holds on every tree."""
    played = _played(tmp_path_factory, name, server)
    row = played["row"]
    assert row["error"] == "" and row["end_reason"] == "finish", (row["error"], row["end_reason"])
    plays.assert_development(played["config"], [plays.played_start(played["ep_dir"])])
    faulty = played["state"].get("faulty", [])
    assert len(faulty) >= 2, f"the diagnosis holds fewer than two components faulty: {faulty}"
    plays.assert_one_after_the_other(played["config"], played["ep_dir"], faulty[:2])


@pytest.mark.parametrize("server", [True, False], ids=["with_mcp", "without_mcp"])
@pytest.mark.parametrize("name", plays.play_presets())
def test_the_board_of_the_planning_turn_after_the_first_order_shows_the_expected_close_of_its_receipt(tmp_path_factory, name, server):
    """The first planning request whose board lists a work order is the turn after the first order, the one that sends the second;
    its board lists the orders that the receipt of the first order's answer lists as open, each with the expected close of that
    list."""
    played = _played(tmp_path_factory, name, server)
    ep_dir = played["ep_dir"]
    order = next(t for t in read_json(ep_dir / "trajectory.json") if t["tool"] == ORDER_TOOL and "refused" not in t["response"])
    receipt = split_receipt(order["response"])[1]
    assert receipt is not None and "open_work_orders" in receipt, f"the receipt of the first order lists no open work orders: {receipt}"
    listed = {row["id"]: str(row["expected_close_t"]) for row in receipt["open_work_orders"]}
    calls = read_json(ep_dir / "llm_calls.json")
    after = next((c for c in calls if PLANNING_HEADING in c["prompt"] and ORDER_ROW.search(_section(c["prompt"], WORK_ORDERS))), None)
    assert after is not None and after["reply"] == played["state"].get("second"), "the turn after the first order is not the one that sends the second"
    board = {row[0]: row[3] for row in ORDER_ROW.findall(_section(after["prompt"], WORK_ORDERS))}
    assert listed and board == listed, (board, listed)
