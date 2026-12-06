"""The span of the telemetry at the start of an episode in the description of history, as the iot server of the episode lists
it (EpisodeServer.list_tools, Meter.listed_tools with the loop of the episode): one paragraph after the first paragraph of
AssetOpsBench's description, found as the one paragraph that holds a timestamp, whose two timestamps are those of the oldest
and the newest record that the store holds when the episode is created, on every preset without an anchor, while every other
definition of every server stays as the meter lists it without a loop. A history from the first timestamp and stream_extent
agree with it in process and over stdio. A kind whose readings do not loop and a configuration with an anchor are listed as
without a loop, the second asset gets its own names and timestamps, cycles of a fraction of a second print microseconds, a
segment of one record states one timestamp twice, and the paragraph names no tool and no start of the test set."""
import asyncio
import json
import re
import sys
from datetime import datetime
from types import SimpleNamespace

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from CausalDiagnosis.datasets.dataset_loader.profile_registry import get_profile
from CausalDiagnosis.datasets.hyd_1.hyd_1_tables import default_facts_path
from CausalDiagnosis.datasets.splits.development_split import development_starts, on_starts
from CausalDiagnosis.datasets.tests.conftest import PORT_ID, TINY_FILE, mounted_port, port_records, write_recordings  # noqa: F401
from CausalDiagnosis.environment.Causal_Diagnosis_Environment import layers
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.clock import token_clock
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.episode_config import EpisodeConfig
from CausalDiagnosis.experiments.episode_runners.servers_of_a_run import METERED_SERVERS
from CausalDiagnosis.experiments.run_verification.invariant_digests import preset, presets
from CausalDiagnosis.frameworks.AssetOpsBench.scenarios.scenario_anchors import ASSET_ALIAS
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers import aob_tool_contract as layer_contract, episode_start_and_replay as rows
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.aob_tool_contract import TASK_SERVER
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.bind_episode_databases import database_names, episode_prefix
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.server import STORE_NAME, EpisodeServer, EpisodeStore, episode_timeline
from CausalDiagnosis.mcp_servers.Environment_Actions_MCP import episode_state as episode
from CausalDiagnosis.utils.paths import ROOT, SRC

SETTINGS = {"kind": "memory"}
AT = 1_000_000.0  # both clocks at the hand-over of an episode and at every call that a test stamps, so that no call charges thinking time
OTHER_SEEDS = (1, 2)  # seeds of every preset beside the seed 0 of no_anchor_episodes
TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?")  # a record timestamp as the rows print it, naive
LAUNCHER = """import sys
from pathlib import Path
sys.path[:0] = {path!r}
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.server import main
main(Path(__file__).resolve().with_name("episode.json"), server="iot", store={settings!r})
"""


def no_anchor_presets():
    """The presets that the tree discovers whose configuration sets no anchor, selected by the field and not by name."""
    return [name for name in presets() if preset(name).anchors is None]


def started(folder, config, facts, seed=0, at=AT):
    """An episode of config with its databases created, as the driver starts one, handed over at the instant at of both clocks,
    or at the clocks of the system when at is None."""
    folder.mkdir(parents=True)
    state_path = folder / "episode.json"
    rows.start(state_path, seed, config, str(facts))
    if config.clock_mode == episode.TOKEN_MODE:  # the harness of the agent opens the ledger of the tokens it generates
        token_clock.open_ledger(folder)
    if at is not None:
        state = episode.load_state(state_path)
        state.update(last_call_wall_time=at, episode_started_at=at, last_call_monotonic_time=at)
        episode.save_state(state_path, state)
        episode.hand_over(state_path, wall=at, mono=at)
    else:
        episode.hand_over(state_path)
    EpisodeStore(state_path, SETTINGS).create()
    return state_path


def held(state_path):
    """The meter of the episode with both clocks held at AT."""
    return EpisodeStore(state_path, SETTINGS).meter(wall_clock=lambda: AT, monotonic_clock=lambda: AT)


def stored_stamps(state_path):
    """The timestamps of the telemetry records that the store of the episode holds, oldest first."""
    name = database_names(episode_prefix(state_path.parent)).iot
    docs = json.loads(state_path.with_name(STORE_NAME).read_text(encoding="utf-8"))[name]["docs"]
    return sorted((d["timestamp"] for d in docs), key=datetime.fromisoformat)


def stored_span(state_path):
    """The oldest and the newest timestamp of the records of the store, and their count."""
    stamps = stored_stamps(state_path)
    return stamps[0], stamps[-1], len(stamps)


def stamped(parts):
    """The parts of a text that hold a record timestamp, each with the timestamps it holds in their order."""
    return [(part, tuple(TIMESTAMP.findall(part))) for part in parts if TIMESTAMP.search(part)]


def first_json(text):
    """The JSON answer that opens a reply, without the receipt line that follows it from the priced row on."""
    return json.JSONDecoder().raw_decode(text)[0]


def observations(text):
    """The timestamps of the rows of a history reply, none for a reply without rows."""
    return [o["timestamp"] for o in first_json(text).get("observations") or []]


def at_or_before(stamps, moment):
    return [s for s in stamps if datetime.fromisoformat(s) <= datetime.fromisoformat(moment)]


async def listing(state_path, server):
    """The definitions of a server as the server of the episode lists them, and as the meter lists them without a loop, as JSON."""
    served = EpisodeServer(state_path, server, SETTINGS)
    bare = [t.model_copy(update={"outputSchema": None}) for t in await served.meter.listed_tools(server)]
    return [t.model_dump(mode="json") for t in await served.list_tools()], [t.model_dump(mode="json") for t in bare]


def history_paragraphs(served):
    """The paragraphs of the description of history in a listing as JSON that hold a timestamp, each with its timestamps."""
    return stamped(next(t["description"] for t in served if t["name"] == "history").split("\n\n"))


async def span_paragraph(state_path):
    """The one paragraph of the description of history, as the server of the episode lists it, that holds a timestamp, with
    its timestamps."""
    found = history_paragraphs((await listing(state_path, "iot"))[0])
    assert len(found) == 1, f"{len(found)} paragraphs of the description of history hold a timestamp: {found}"
    return found[0]


@pytest.fixture(scope="module")
def no_anchor_episodes(world, tmp_path_factory):
    """{preset: episode} of one episode per preset without an anchor, created and never called: its configuration, state path,
    the span of its store, the loop of its readings and the listings of its four servers."""
    folder = tmp_path_factory.mktemp("presets")
    out = {}
    for name in no_anchor_presets():
        config = preset(name)
        state_path = started(folder / name, config, default_facts_path())
        out[name] = SimpleNamespace(config=config, state_path=state_path, span=stored_span(state_path),
                                    loop=rows.replay(episode.load_state(state_path)).readings_loop(),
                                    listings={server: asyncio.run(listing(state_path, server)) for server in METERED_SERVERS})
    return out


def test_once_every_preset_without_an_anchor_lists_one_paragraph_with_the_records_of_the_start(no_anchor_episodes):
    """The one paragraph of the description of history that holds a timestamp states the oldest and the newest
    record that the store holds at the start, which stand at cycles -before and -1 of the timeline, before the second length
    of the loop of the readings. Without that paragraph and its blank line the definition of history, and every other
    definition of the four servers, is the listing without a loop byte for byte."""
    for name, ep in no_anchor_episodes.items():
        oldest, newest, count = ep.span
        before, timeline = ep.loop[1], episode_timeline(ep.config)
        for server, (served, bare) in ep.listings.items():
            assert [t["name"] for t in served] == [t["name"] for t in bare], (name, server)
            for tool, plain in zip(served, bare):
                if (server, tool["name"]) != ("iot", "history"):
                    assert tool == plain, (name, server, tool["name"])
                    continue
                found = stamped(tool["description"].split("\n\n"))
                assert len(found) == 1, (name, tool["description"])
                paragraph, stamps = found[0]
                assert stamps == (oldest, newest) and count == before, (name, paragraph, oldest, newest, count, before)
                assert [timeline.cycle_of(datetime.fromisoformat(s)) for s in stamps] == [-before, -1], (name, stamps)
                assert {**tool, "description": tool["description"].replace("\n\n" + paragraph, "", 1)} == plain, name
                assert tool["description"].split("\n\n")[1] == paragraph, (name, "the paragraph follows the first paragraph")


async def test_one_string_the_paragraph_is_one_string_over_the_seeds_of_a_preset_and_the_development_starts(world, no_anchor_episodes, tmp_path):
    """For the listing: the paragraph of a preset without an anchor is one string over several seeds, and over every
    development start of the asset on the first preset without an anchor."""
    cycles, blocks = world
    for name, ep in no_anchor_episodes.items():
        for seed in OTHER_SEEDS:
            paragraph = await span_paragraph(started(tmp_path / name / str(seed), ep.config, default_facts_path(), seed))
            assert [paragraph] == history_paragraphs(ep.listings["iot"][0]), (name, seed)
    name, ep = next(iter(no_anchor_episodes.items()))
    starts = development_starts(get_profile(ep.config.asset_id), list(blocks))
    config = on_starts(ep.config, starts)
    for seed in range(len(starts)):
        paragraph = await span_paragraph(started(tmp_path / "development" / str(seed), config, default_facts_path(), seed))
        assert [paragraph] == history_paragraphs(ep.listings["iot"][0]), (name, starts[seed])


async def test_stable_a_listing_after_played_cycles_states_the_span_of_the_start(world, tmp_path):
    """For the listing: after a wait has let cycles play on a row with a clock, a new listing of the episode states the
    same paragraph, and the store still holds records at both of its timestamps."""
    name = next(n for n in no_anchor_presets() if preset(n).has_clock() and "wait_for_notification" in layer_contract.tools_for(TASK_SERVER, preset(n)))
    state_path = started(tmp_path / name, preset(name), default_facts_path())
    paragraph, stamps = await span_paragraph(state_path)
    count = stored_span(state_path)[2]
    await held(state_path).call(TASK_SERVER, "wait_for_notification", {"timeout": 3})
    assert stored_span(state_path)[2] > count, "the wait played no cycle"
    assert await span_paragraph(state_path) == (paragraph, stamps)
    assert set(stamps) <= set(stored_stamps(state_path))


async def test_direct_read_from_the_first_timestamp_returns_the_records_of_the_span_in_process(no_anchor_episodes, tmp_path):
    """In process, on every preset without an anchor: a history at the site and asset of the episode, whose id the paragraph
    names, from the first timestamp returns the before records at or before the second, the oldest at the first and the newest
    of them at the second, and with the second as its end the before - 1 records ahead of it, since the end is exclusive."""
    for name, ep in no_anchor_episodes.items():
        state_path = started(tmp_path / name, ep.config, default_facts_path())
        paragraph, (first, last) = await span_paragraph(state_path)
        meter, before = held(state_path), ep.loop[1]
        where = {"site_name": meter.config.site, "asset_id": meter.config.asset_id}
        assert meter.config.asset_id in paragraph, name
        read = at_or_before(observations((await meter.call("iot", "history", {**where, "start": first})).text), last)
        assert len(read) == before and (read[0], read[-1]) == (first, last), (name, read)
        bounded = observations((await meter.call("iot", "history", {**where, "start": first, "end": last})).text)
        assert len(bounded) == before - 1 and last not in bounded, (name, bounded)


async def test_stream_extent_with_the_clocks_held_reports_the_span_of_the_paragraph(no_anchor_episodes, tmp_path):
    """In process, on every preset without an anchor: with the clocks of the call held at the start, stream_extent reports
    the first timestamp as its start_time, the second as its end_time and before records."""
    for name, ep in no_anchor_episodes.items():
        state_path = started(tmp_path / name, ep.config, default_facts_path())
        _paragraph, (first, last) = await span_paragraph(state_path)
        meter = held(state_path)
        extent = first_json((await meter.call("iot", "stream_extent", {"site_name": meter.config.site, "asset_id": meter.config.asset_id})).text)
        assert (extent["start_time"], extent["end_time"], extent["total_records"]) == (first, last, ep.loop[1]), (name, extent)


STDIO_AT_ONCE = 6  # server processes started at a time, since each spends its start importing the modules of the four servers


async def stdio_reads(state_path, where, oldest, newest):
    """Over stdio, from a launcher of the driver's form: the description of history that the process lists, its stream_extent,
    a history from oldest and one from oldest that ends at newest, as text."""
    launcher = state_path.with_name("iot_server.py")
    launcher.write_text(LAUNCHER.format(path=[str(ROOT), str(SRC)], settings=SETTINGS), encoding="utf-8")
    async with stdio_client(StdioServerParameters(command=sys.executable, args=["-I", str(launcher)])) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            described = next(t.description for t in (await session.list_tools()).tools if t.name == "history")
            replies = [await session.call_tool(tool, arguments) for tool, arguments in
                       (("stream_extent", where), ("history", {**where, "start": oldest}), ("history", {**where, "start": oldest, "end": newest}))]
    return described, *(reply.content[0].text for reply in replies)


async def test_direct_read_and_stream_extent_over_stdio_agree_with_the_paragraph_that_the_process_lists(no_anchor_episodes, tmp_path):
    """The direct read and stream_extent through the server over stdio, as a launcher of the driver starts it, on every
    preset without an anchor, the clocks of the system running: the process lists the paragraph with the records of the
    store, stream_extent starts at its first timestamp, a history from it holds the before records at or before the second,
    and one that ends at the second the before - 1 records ahead of it."""
    limit = asyncio.Semaphore(STDIO_AT_ONCE)

    async def reads(name, ep):
        async with limit:  # the episode starts when its process can, so that the clocks of the system run from the hand-over alike
            state_path = started(tmp_path / name, ep.config, default_facts_path(), at=None)
            oldest, newest, count = stored_span(state_path)
            where = {"site_name": EpisodeStore(state_path, SETTINGS).meter().config.site, "asset_id": ep.config.asset_id}
            return state_path, (oldest, newest, count), await stdio_reads(state_path, where, oldest, newest)

    results = await asyncio.gather(*(reads(name, ep) for name, ep in no_anchor_episodes.items()))
    for name, (state_path, (oldest, newest, count), (described, extent, history, bounded)) in zip(no_anchor_episodes, results):
        assert [stamps for _p, stamps in stamped(described.split("\n\n"))] == [(oldest, newest)], (name, described)
        assert first_json(extent)["start_time"] == oldest, (name, extent)
        assert at_or_before(observations(history), newest) == stored_stamps(state_path)[:count], (name, history)
        assert len(observations(bounded)) == count - 1, (name, bounded)


@pytest.mark.parametrize("agent", ["agent_as_tool", "plan_execute"])
@pytest.mark.parametrize("diagnostics", [False, True])
def test_reach_every_request_of_each_port_holds_the_sentence_as_its_texts_do(world, tmp_path, monkeypatch, agent, diagnostics):
    """On the path that ships: one scripted episode of each port through the driver on the base row, without and with the
    CausalDiagnosis MCP, in which the supervisor or the plan asks the IoT agent once and then ends the task. At least one
    request reaches the IoT agent and at least one holds the question. Every request holds the sentence once for each listing of
    history and, for each copy of the question, as often as the question does: once in the listing of the IoT agent, once in the
    requests of the supervisor and the planner that hold the question exactly when the question states it, and never in a
    request that holds neither, such as the reviewer of a sub-agent's answer, which reads the sub-agent's request and not the
    question."""
    from CausalDiagnosis.experiments.episode_runners.servers_of_a_run import SURFACES
    from CausalDiagnosis.frameworks.AssetOpsBench.agents.Agent_As_Tool_Paper import sub_agent_registry
    from CausalDiagnosis.frameworks.AssetOpsBench.agents.Agent_As_Tool_Paper.tests.scripted_endpoint import REVIEW_OK, finish, step
    from CausalDiagnosis.frameworks.AssetOpsBench.agents.Plan_Execute_Paper.runner import plan_agent
    from CausalDiagnosis.frameworks.AssetOpsBench.agents.Plan_Execute_Paper.tests.test_plan_execute_paper import VALID, plan
    from CausalDiagnosis.frameworks.AssetOpsBench.agents.tests import test_agent_as_tool_driver as aat, test_plan_execute_driver as pe

    row = "base"
    served, _bare = asyncio.run(listing(started(tmp_path / "listed", preset(row), default_facts_path()), "iot"))
    found = history_paragraphs(served)
    assert len(found) == 1, found
    (paragraph, _stamps), = found
    sentence, history_opening = paragraph.strip(), next(t["description"] for t in served if t["name"] == "history").split("\n\n")[0]
    servers = (*SURFACES["aob"]["servers"], *((sub_agent_registry.CAUSAL_SERVER,) if diagnostics else ()))
    specs = {s.name: s for s in sub_agent_registry.registration(servers, "rig") if s.kind == "react"}
    iot, task = specs["IoTAgent"], specs["TaskAgent"]
    args = ["--config", row, *(() if diagnostics else ("--no-diagnostics",))]
    if agent == "agent_as_tool":
        script = [*step("I need the IoT agent.", iot.name, "request=answer the question"), *finish("Nothing to report"), REVIEW_OK,
                  *step("I need the task agent.", task.name, "request=end the task"), *step("I need to end the task.", aat.END_TASK, "summary=no repair was made")]
        (tmp_path / "run").mkdir()
        run_dir, rows_, _meta, ep = aat._play(tmp_path / "run", monkeypatch, script, args)
    else:
        script = [plan(*((f"Ask {s.name}.", plan_agent(s)[0], "None") for s in (iot, task))), VALID, *finish("Nothing to report"), REVIEW_OK,
                  *step("I need to end the task.", pe.END_TASK, "summary=no repair was made")]
        run_dir, rows_, _meta, ep = pe._play(tmp_path / "run", monkeypatch, script, args)
    question = (run_dir / "seed000000" / "question.txt").read_text(encoding="utf-8")
    opening = question.split(". ", 1)[0]
    prompts = [body["prompt"] for body in ep.completions()]
    listing_history = [p for p in prompts if history_opening in p]
    holding_question = [p for p in prompts if opening in p]
    assert rows_[0]["error"] == "" and len(prompts) == len(script), rows_[0]
    assert listing_history and holding_question, (len(listing_history), len(holding_question))
    assert [p.count(history_opening) for p in listing_history] == [1] * len(listing_history)
    expected = [p.count(history_opening) + p.count(opening) * question.count(sentence) for p in prompts]
    assert [p.count(sentence) for p in prompts] == expected, ([p.count(sentence) for p in prompts], expected)


async def test_no_loop_a_kind_whose_readings_do_not_loop_is_listed_as_without_a_loop(port_records, tmp_path):
    """For the listing: the made-up port, whose kind records a history that does not loop, is listed by every server of its
    episode as the meter lists it without a loop."""
    config = get_profile(PORT_ID).default_config()
    state_path = started(tmp_path / PORT_ID, config, port_records)
    assert rows.replay(episode.load_state(state_path)).readings_loop() is None
    for server in METERED_SERVERS:
        served, bare = await listing(state_path, server)
        assert served == bare, server


@pytest.fixture
def tiny_started(tiny, tmp_path, monkeypatch):
    """An episode of the tiny asset on the priced row over recordings with stable blocks of the given length."""
    def start(stable):
        recordings = write_recordings(tmp_path / f"tiny_cycles_{stable}.jsonl", tiny, stable=stable)
        # the state names the data file by its basename, and a replay finds it through the variable of the asset
        monkeypatch.setenv(tiny.records["data_env"], str(recordings))
        return started(tmp_path / f"tiny_{stable}", layers.compose({"asset_id": tiny.asset_id, "layers": ["priced"]}), recordings)
    return start


TINY_STABLE = 7  # recordings per stable block of the tiny asset, so that its segment of three differs from the five of hyd_1


async def test_second_asset_the_tiny_asset_states_its_own_id_site_and_records(tiny, tiny_started):
    """The paragraph of the tiny asset carries its id, its site where the template names one, and the timestamps of the
    oldest and the newest record of its store, which its own timeline and segment give."""
    from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.aob_briefing import SPAN_TEMPLATE

    state_path = tiny_started(TINY_STABLE)
    oldest, newest, count = stored_span(state_path)
    paragraph, stamps = await span_paragraph(state_path)
    loop = rows.replay(episode.load_state(state_path)).readings_loop()
    assert stamps == (oldest, newest) and count == loop[1] and tiny.asset_id in paragraph, paragraph
    assert (f"site {tiny.text['fallback']['site']} " in paragraph) == ("{site}" in SPAN_TEMPLATE), paragraph


async def test_one_record_a_segment_of_one_record_states_it_twice_and_a_window_that_ends_there_is_empty(tiny_started):
    """With a shortest stable block of two recordings the segment holds one record, both timestamps are its own, a history
    from it holds that one row at or before it, and a history that ends at it holds none, since the end is exclusive."""
    state_path = tiny_started(2)
    oldest, newest, count = stored_span(state_path)
    _paragraph, stamps = await span_paragraph(state_path)
    assert count == 1 and stamps == (oldest, oldest)
    meter = held(state_path)
    where = {"site_name": meter.config.site, "asset_id": meter.config.asset_id}
    assert at_or_before(observations((await meter.call("iot", "history", {**where, "start": oldest})).text), oldest) == [oldest]
    bounded = first_json((await meter.call("iot", "history", {**where, "end": oldest})).text)  # with start too the window is refused
    assert "error" not in bounded and bounded.get("observations") == [], bounded


async def test_sub_second_cycles_state_microseconds_that_order_as_the_records_do(world, tmp_path):
    """On a cycle of a fraction of a second both timestamps carry microseconds, equal the oldest and the newest record of
    the store, and the timestamps of the records order as strings as they do in time."""
    name = next(n for n in no_anchor_presets() if not preset(n).has_clock())
    seconds = preset(name).seconds_per_cycle + 0.5
    state_path = started(tmp_path / name, EpisodeConfig.from_json({**preset(name).to_json(), "seconds_per_cycle": seconds}), default_facts_path())
    oldest, newest, _count = stored_span(state_path)
    _paragraph, stamps = await span_paragraph(state_path)
    assert stamps == (oldest, newest) and all(re.fullmatch(r".*T\d{2}:\d{2}:\d{2}\.\d{6}", s) for s in stamps), stamps
    assert sorted(stored_stamps(state_path)) == stored_stamps(state_path)


ANCHOR_DAYS = 1  # the later anchored day lies this many recorded days after the anchor of the preset


async def test_anchored_episodes_of_two_days_are_listed_alike_and_as_without_a_loop(world, tmp_path):
    """For the listing: episodes of the preset with an anchor, started with the anchors given as the driver gives them and
    no scenario file, on the day of the preset and on a later day, whose records fall on different days, are listed by the iot
    server of the episode with the same bytes, which are those of the meter without a loop."""
    name = next(n for n in presets() if preset(n).anchors is not None)
    anchored = preset(name)
    listed, oldest = [], []
    for day in (anchored.anchors["date0"], anchored.date_of(ANCHOR_DAYS)):
        anchors = {**anchored.anchors, "date0": day, "asset_alias": ASSET_ALIAS}
        state_path = started(tmp_path / day, EpisodeConfig.from_json({**anchored.to_json(), "anchors": anchors}), default_facts_path())
        served, bare = await listing(state_path, "iot")
        assert served == bare, day
        listed.append(served)
        oldest.append(stored_span(state_path)[0])
    assert listed[0] == listed[1] and oldest[0] != oldest[1], oldest


async def test_names_no_tool_the_paragraph_names_no_listed_tool_of_any_server_of_the_row(no_anchor_episodes):
    """The paragraph names no tool that a server of the row lists."""
    for name, ep in no_anchor_episodes.items():
        paragraph, _stamps = history_paragraphs(ep.listings["iot"][0])[0]
        tools = {t["name"] for served, _bare in ep.listings.values() for t in served}
        assert [t for t in tools if re.search(rf"(?<!\w){re.escape(t)}(?!\w)", paragraph)] == [], (name, paragraph)


async def test_names_no_start_the_paragraph_names_no_combination_of_any_asset(no_anchor_episodes, tiny_started):
    """The search of the guard against fixed texts that name a start of the test set (combinations_named) finds no
    combination of a registered asset or of the tiny asset in the paragraph of any preset or in that of the tiny asset."""
    from CausalDiagnosis.agents.tests.test_agent_texts import registered_assets
    from CausalDiagnosis.agents.tests.test_agent_texts_test_combinations import combinations_named

    paragraphs = [history_paragraphs(ep.listings["iot"][0])[0][0] for ep in no_anchor_episodes.values()]
    paragraphs.append((await span_paragraph(tiny_started(TINY_STABLE)))[0])
    assets = [*registered_assets(ROOT), json.loads(TINY_FILE.read_text(encoding="utf-8"))]
    assert [(p, a["asset_id"]) for p in paragraphs for a in assets if combinations_named(p, a)] == []
