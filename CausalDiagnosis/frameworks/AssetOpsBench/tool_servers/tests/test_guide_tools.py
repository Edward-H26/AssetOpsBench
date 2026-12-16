"""The guide tools and their two rules on the AssetOpsBench rows without the CausalDiagnosis MCP (guide_tools.py): listed only
there, free reads that count as steps, answers drawn from the development conditions alone, a diagnosis that cites no reading
the agent read refused with the identifiers it can cite, and finish held until a diagnosis or a declaration is recorded."""
import json

import pytest

from CausalDiagnosis.datasets.hyd_1.hyd_1_tables import HEALTHY
from CausalDiagnosis.datasets.splits.development_split import starts_of_test_set
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers import guide_tools as guide
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.aob_tool_contract import TASK_SERVER
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.bind_episode_databases import bound
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.tests.harness import NAMES, body
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.tests.harness import memory_engine_episode as make

ROW = "priced"  # a row with the receipt line, which body() strips
ASSET = {"site_name": "MAIN", "asset_id": "hyd_1"}


@pytest.fixture(autouse=True)
def _with_the_classifier_hint(monkeypatch, request):
    """The tests of this file play the guide with its classifier hint on (CD_NO_MCP_HINT=1), the setting of the IBM agents' rows; the
    tests marked hint_off play the default, the reference table of get_worked_examples alone."""
    if "hint_off" not in request.keywords:
        monkeypatch.setenv(guide.HINT_SWITCH, "1")
    else:
        monkeypatch.delenv(guide.HINT_SWITCH, raising=False)


def guided(world, **overrides):
    return make(world, ROW, diagnostics_server=False, **overrides)


async def read_prehistory(meter, store):
    with bound(store, NAMES):
        reply = await meter.call("iot", "history", dict(ASSET))
    assert not reply.is_error, reply.text
    return body(reply)["observations"]


async def test_the_guide_tools_are_listed_without_the_mcp_and_never_with_it(world):
    meter, *_ = guided(world)
    names = [t.name for t in await meter.listed_tools(TASK_SERVER)]
    assert set(guide.GUIDE_TOOLS) <= set(names) and set(guide.GUIDE_TOOLS) <= set(meter.tools_of(TASK_SERVER))
    with_mcp, *_ = make(world, ROW, diagnostics_server=True)
    assert not set(guide.GUIDE_TOOLS) & {t.name for t in await with_mcp.listed_tools(TASK_SERVER)}
    assert not set(guide.GUIDE_TOOLS) & set(with_mcp.tools_of(TASK_SERVER))


async def test_the_switch_turns_the_guide_off(world, monkeypatch):
    monkeypatch.setenv("CD_GUIDED_NO_MCP", "0")
    meter, *_ = guided(world)
    assert not set(guide.GUIDE_TOOLS) & set(meter.tools_of(TASK_SERVER))
    reply = await meter.call(TASK_SERVER, "finish", {"summary": "done"})
    assert not reply.is_error, reply.text  # the paper baseline: finish at any time


async def test_explain_situation_counts_a_step_and_asks_for_the_telemetry_first(world):
    meter, engine, store, sessions = guided(world)
    steps = engine.steps
    reply = await meter.call(TASK_SERVER, guide.SITUATION_TOOL, {})
    assert not reply.is_error, reply.text
    answer = body(reply)
    assert engine.steps == steps + 1
    assert "history" in answer["next_step"] and answer["read_channels"] == [] and answer["evidence_ids_you_can_cite"] == []
    assert set(answer["parts"]) == set(engine.config.components)


async def test_after_a_read_the_situation_names_the_readings_and_its_identifiers_are_accepted(world):
    meter, engine, store, sessions = guided(world)
    rows = await read_prehistory(meter, store)
    answer = body(await meter.call(TASK_SERVER, guide.SITUATION_TOOL, {}))
    assert answer["read_channels"] and all({"field", "value", "state", "points_to"} <= set(c) for c in answer["read_channels"])
    assert answer["done"]["telemetry_rows_read"] == len(rows) and answer["done"]["diagnosis"] is None
    assert "submit_diagnosis" in answer["next_step"]
    for part in answer["parts"].values():
        assert part["most_likely_level"] in part["levels"]
    cited = answer["evidence_ids_you_can_cite"]
    assert cited
    reply = await meter.call(TASK_SERVER, "submit_diagnosis", {**HEALTHY, "evidence_ids": ",".join(cited[:2])})
    assert not reply.is_error, reply.text
    after = body(await meter.call(TASK_SERVER, guide.SITUATION_TOOL, {}))
    assert after["done"]["diagnosis"] == HEALTHY and "finish" in after["next_step"]


async def test_a_diagnosis_that_cites_no_reading_is_refused_with_identifiers_to_cite(world):
    meter, engine, store, sessions = guided(world)
    reply = await meter.call(TASK_SERVER, "submit_diagnosis", {**HEALTHY, "evidence_ids": ""})
    assert reply.is_error and "read none" in reply.text and not engine.diagnosed
    await read_prehistory(meter, store)
    steps = engine.steps
    reply = await meter.call(TASK_SERVER, "submit_diagnosis", {**HEALTHY, "evidence_ids": "obs/2025-04-02T00:15:00/Supply Temperature"})
    assert reply.is_error and "obs/" in json.loads(reply.text.rsplit("\n", 1)[0])["error"] and not engine.diagnosed
    assert engine.steps == steps + 1  # a refusal of the rule is a step


async def test_finish_waits_for_a_diagnosis(world):
    meter, engine, store, sessions = guided(world)
    reply = await meter.call(TASK_SERVER, "finish", {"summary": "done"})
    assert reply.is_error and "submit_diagnosis" in reply.text and not engine.done
    group = next(iter(engine.config.sensor_groups))
    await read_prehistory(meter, store)
    cited = body(await meter.call(TASK_SERVER, guide.SITUATION_TOOL, {}))["evidence_ids_you_can_cite"]
    reply = await meter.call(TASK_SERVER, "declare_insufficient_evidence", {"sensor_group": group, "cycles": 1, "evidence_ids": cited[0]})
    assert not reply.is_error, reply.text
    reply = await meter.call(TASK_SERVER, "finish", {"summary": "done"})
    assert not reply.is_error, reply.text
    assert engine.done


async def test_the_worked_examples_come_from_development_conditions_alone(world):
    meter, engine, store, sessions = guided(world)
    answer = body(await meter.call(TASK_SERVER, guide.EXAMPLES_TOOL, {}))
    test = {tuple(k) for k in starts_of_test_set(engine.profile, [tuple(k) for k in engine.blocks])}
    components = list(engine.config.components)
    assert answer["solved_cases"]
    for case in answer["solved_cases"]:
        assert tuple(case["correct_diagnosis"][c] for c in components) not in test
    for c in components:
        assert set(answer["typical_reading_by_level"][c]) == {str(level) for level in engine.config.levels[c]}
    library = guide.library_of(engine)
    assert not set(library.development) & test and library.development


def test_the_tool_check_of_the_driver_expects_the_guide_tools_only_without_the_mcp(world, monkeypatch):
    from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.tool_surface import AOB
    meter, engine, *_ = guided(world)
    config = engine.config
    assert set(guide.GUIDE_TOOLS) <= AOB.contract_tools(TASK_SERVER, config=config)
    assert set(meter.tools_of(TASK_SERVER)) == AOB.contract_tools(TASK_SERVER, config=config)
    monkeypatch.setenv("CD_GUIDED_NO_MCP", "0")
    assert not set(guide.GUIDE_TOOLS) & AOB.contract_tools(TASK_SERVER, config=config)


async def test_the_harness_finish_is_never_refused(world):
    meter, engine, *_ = guided(world)
    meter.harness = True
    reply = await meter.call(TASK_SERVER, "finish", {"summary": "the runner left it open"})
    assert not reply.is_error, reply.text


async def _diagnosed_with_a_cooler_fault(meter, engine, store):
    await read_prehistory(meter, store)
    cited = body(await meter.call(TASK_SERVER, guide.SITUATION_TOOL, {}))["evidence_ids_you_can_cite"]
    await read_prehistory(meter, store)  # a newer read: the diagnosis waits for the situation again
    reply = await meter.call(TASK_SERVER, "submit_diagnosis", {**HEALTHY, "cooler": 3, "evidence_ids": cited[0]})
    assert reply.is_error and guide.SITUATION_TOOL in reply.text and not engine.diagnosed
    await meter.call(TASK_SERVER, guide.SITUATION_TOOL, {})
    reply = await meter.call(TASK_SERVER, "submit_diagnosis", {**HEALTHY, "cooler": 3, "evidence_ids": cited[0]})
    assert not reply.is_error, reply.text


async def test_a_diagnosis_waits_for_the_situation_and_finish_waits_for_its_orders_twice_at_most(world):
    meter, engine, store, sessions = guided(world)
    await _diagnosed_with_a_cooler_fault(meter, engine, store)
    for _ in range(guide.ORDER_REFUSALS):
        reply = await meter.call(TASK_SERVER, "finish", {"summary": "done"})
        assert reply.is_error and "hyd_1_cooler" in reply.text and not engine.done
    reply = await meter.call(TASK_SERVER, "finish", {"summary": "done"})
    assert not reply.is_error, reply.text
    assert engine.done


async def test_finish_follows_the_orders_of_the_diagnosis_at_once(world):
    meter, engine, store, sessions = guided(world)
    await _diagnosed_with_a_cooler_fault(meter, engine, store)
    with bound(store, NAMES):
        reply = await meter.call("wo", "generate_work_order", {"description": "replace the cooler", "asset_num": "hyd_1_cooler", "site_id": "MAIN"})
    assert not reply.is_error, reply.text
    assert guide.missing_orders(engine) == []
    reply = await meter.call(TASK_SERVER, "finish", {"summary": "done"})
    assert not reply.is_error, reply.text


@pytest.mark.hint_off
async def test_without_the_hint_only_the_reference_is_listed_and_a_diagnosis_waits_for_no_situation(world):
    meter, engine, store, sessions = guided(world)
    names = {t.name for t in await meter.listed_tools(TASK_SERVER)}
    assert guide.EXAMPLES_TOOL in names and guide.SITUATION_TOOL not in names
    assert guide.SITUATION_TOOL not in meter.tools_of(TASK_SERVER)
    await read_prehistory(meter, store)
    from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.metering_layer import _observations
    cited = guide.citable(_observations(engine), meter.config)
    assert cited
    reply = await meter.call(TASK_SERVER, "submit_diagnosis", {**HEALTHY, "evidence_ids": ",".join(cited[:2])})
    assert not reply.is_error and guide.SITUATION_TOOL not in reply.text, reply.text
