"""The span of the telemetry at the start of an episode in the question of the rows (aob_briefing._level1): one sentence, found as
the one sentence of the question that holds a timestamp, whose two timestamps are those of the oldest and the newest record that
the store holds when the episode is created. It stands once in the released question and at every guidance level on every preset
without an anchor, is one string over the seeds, the development starts and the levels of a preset and after cycles have played,
and is the paragraph that the iot server of the episode lists, in the same bytes. A kind whose readings do not loop and a
configuration with an anchor state none, the second asset states its own, and cycles of a fraction of a second print
microseconds."""
import dataclasses
import json
import re

from CausalDiagnosis.datasets.dataset_loader.profile_registry import get_profile
from CausalDiagnosis.datasets.hyd_1.hyd_1_tables import default_facts_path
from CausalDiagnosis.datasets.splits.development_split import development_starts, on_starts
from CausalDiagnosis.datasets.tests.conftest import PORT_ID, mounted_port, port_records  # noqa: F401
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.episode_config import EpisodeConfig
from CausalDiagnosis.experiments.run_verification.invariant_digests import preset, presets
from CausalDiagnosis.frameworks.AssetOpsBench.scenarios.scenario_anchors import ASSET_ALIAS
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers import aob_tool_contract as layer_contract, episode_start_and_replay as rows
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.aob_briefing import briefing
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.aob_tool_contract import TASK_SERVER
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.recorded_history_env import RecordedRigEnv
from CausalDiagnosis.mcp_servers.Environment_Actions_MCP import episode_state as episode

from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.tests.test_data_span_listing import (  # noqa: F401 - fixtures
    ANCHOR_DAYS, OTHER_SEEDS, TINY_STABLE, held, history_paragraphs, listing, no_anchor_episodes, no_anchor_presets, stamped, started,
    stored_span, tiny_started)

LEVELS = (1, 2, 3)
SENTENCE_END = re.compile(r"(?<=\.)\s+")  # a timestamp holds no full stop that white space follows


def question(state_path):
    """The question of the episode as its released file holds it, which the driver hands the agent and the judge reads."""
    return json.loads(episode.released_path(state_path).read_text(encoding="utf-8"))["task_text"]


def span_sentences(text):
    """The sentences of a text that hold a record timestamp, each with the timestamps it holds."""
    return stamped(SENTENCE_END.split(text))


def at_levels(env):
    """The question of an engine at every guidance level, composed as the released file composes it."""
    return {level: briefing(env.public_profile(), dataclasses.replace(env.config, guidance_level=level), env.readings_loop()) for level in LEVELS}


def test_once_the_question_of_every_preset_without_an_anchor_states_the_records_of_the_start_at_every_level(no_anchor_episodes):
    """For the question: the released question and the question at every guidance level hold one sentence with a timestamp,
    whose two timestamps are the oldest and the newest record that the store holds at the start."""
    for name, ep in no_anchor_episodes.items():
        oldest, newest, _count = ep.span
        texts = {"released": question(ep.state_path), **at_levels(rows.replay(episode.load_state(ep.state_path)))}
        for which, text in texts.items():
            assert [stamps for _s, stamps in span_sentences(text)] == [(oldest, newest)], (name, which, span_sentences(text))


def test_one_string_the_sentence_is_one_string_over_the_development_starts_the_seeds_and_the_levels_of_a_preset(world, no_anchor_episodes):
    """For the question: on every preset without an anchor the sentence is one string over every development start of the
    asset, further seeds of the preset and every guidance level."""
    cycles, blocks = world
    for name, ep in no_anchor_episodes.items():
        expected = span_sentences(question(ep.state_path))
        assert len(expected) == 1, (name, expected)
        starts = development_starts(get_profile(ep.config.asset_id), list(blocks))
        for config, seeds in ((on_starts(ep.config, starts), range(len(starts))), (ep.config, OTHER_SEEDS)):
            env = RecordedRigEnv(cycles, blocks, config)
            for seed in seeds:
                env.reset(seed)
                for level, text in at_levels(env).items():
                    assert span_sentences(text) == expected, (name, seed, level)


async def test_same_bytes_the_sentence_of_the_question_is_the_paragraph_that_the_iot_server_lists(no_anchor_episodes, tiny_started, port_records, tmp_path):
    """On every preset of the registered asset, on the tiny asset and on the made-up port, the sentence of the released
    question equals the paragraph of the description of history without its indentation, and it stands in both or in
    neither: in both where the readings loop, in neither on the port."""
    pairs = [(name, question(ep.state_path), ep.listings["iot"][0]) for name, ep in no_anchor_episodes.items()]
    for name, state_path in (("tiny", tiny_started(TINY_STABLE)), (PORT_ID, started(tmp_path / PORT_ID, get_profile(PORT_ID).default_config(), port_records))):
        pairs.append((name, question(state_path), (await listing(state_path, "iot"))[0]))
    for name, text, served in pairs:
        sentences = [sentence for sentence, _stamps in span_sentences(text)]
        assert sentences == [paragraph.strip() for paragraph, _stamps in history_paragraphs(served)], (name, sentences)
        assert len(sentences) == (0 if name == PORT_ID else 1), (name, sentences)


async def test_stable_the_question_written_after_played_cycles_states_the_span_of_the_start(world, tmp_path):
    """For the question: after a wait has let cycles play on a row with a clock, the question that the released file holds,
    written again after the call, states the same sentence."""
    name = next(n for n in no_anchor_presets() if preset(n).has_clock() and "wait_for_notification" in layer_contract.tools_for(TASK_SERVER, preset(n)))
    state_path = started(tmp_path / name, preset(name), default_facts_path())
    before, count = span_sentences(question(state_path)), stored_span(state_path)[2]
    await held(state_path).call(TASK_SERVER, "wait_for_notification", {"timeout": 3})
    assert stored_span(state_path)[2] > count, "the wait played no cycle"
    assert len(before) == 1 and span_sentences(question(state_path)) == before


def test_no_loop_a_kind_whose_readings_do_not_loop_states_no_span_in_its_question(port_records, tmp_path):
    """For the question: the released question of the made-up port and its question at every level hold no timestamp."""
    state_path = started(tmp_path / PORT_ID, get_profile(PORT_ID).default_config(), port_records)
    env = rows.replay(episode.load_state(state_path))
    assert env.readings_loop() is None
    for which, text in {"released": question(state_path), **at_levels(env)}.items():
        assert span_sentences(text) == [], which


def test_anchored_questions_of_two_days_hold_no_sentence_with_the_span_of_their_records(world, tmp_path):
    """For the question: on episodes of the preset with an anchor, on the day of the preset and on a later day, no sentence
    of the released question holds both the timestamp of the oldest and that of the newest record of the episode's start."""
    name = next(n for n in presets() if preset(n).anchors is not None)
    anchored = preset(name)
    for day in (anchored.anchors["date0"], anchored.date_of(ANCHOR_DAYS)):
        anchors = {**anchored.anchors, "date0": day, "asset_alias": ASSET_ALIAS}
        state_path = started(tmp_path / day, EpisodeConfig.from_json({**anchored.to_json(), "anchors": anchors}), default_facts_path())
        oldest, newest, _count = stored_span(state_path)
        assert [s for s in SENTENCE_END.split(question(state_path)) if oldest in s and newest in s] == [], day


def test_second_asset_the_question_of_the_tiny_asset_states_its_own_id_and_records(tiny, tiny_started):
    """For the question: the sentence of the tiny asset carries its id and the oldest and the newest record of its store."""
    state_path = tiny_started(TINY_STABLE)
    oldest, newest, _count = stored_span(state_path)
    found = span_sentences(question(state_path))
    assert [stamps for _s, stamps in found] == [(oldest, newest)] and tiny.asset_id in found[0][0], found


def test_sub_second_the_question_states_the_microseconds_of_the_records(world, tmp_path):
    """For the question: on a cycle of a fraction of a second the sentence carries the oldest and the newest record of the
    store with their microseconds."""
    name = next(n for n in no_anchor_presets() if not preset(n).has_clock())
    seconds = preset(name).seconds_per_cycle + 0.5
    state_path = started(tmp_path / name, EpisodeConfig.from_json({**preset(name).to_json(), "seconds_per_cycle": seconds}), default_facts_path())
    oldest, newest, _count = stored_span(state_path)
    assert [stamps for _s, stamps in span_sentences(question(state_path))] == [(oldest, newest)] and "." in oldest.rsplit(":", 1)[1]
