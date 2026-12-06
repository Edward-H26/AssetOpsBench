"""The fits of the belief after a change of the hidden combination (CausalDiagnosis/docs/causal-diagnosis-mcp.md, Repairs and drops):
the blocks that the released readings come from, which Models.served_blocks finds by looking the values of each reading up in
the models file, leave the fits that weigh a reading, and nothing else. Every reading finds its own block, and a reading whose
values two blocks hold names both; a served block enters only with its reading; every number that names a combination stays on
the fits without the start's block; a set of blocks never turns into a refusal; the yardstick of the tables replays the server's
belief. No test states a value computed from the rig data."""
import copy
import json
import shutil

import numpy as np
import pytest

from CausalDiagnosis.datasets.hyd_1.hyd_1_tables import COMPONENTS
from CausalDiagnosis.evaluation.metrics import realized_read_elimination as read_elimination
from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP import effect_model as em
from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.tools import CausalTools, Models
from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.tools.fitted_models import load_models
from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.tests.fixture_episode import FixtureEpisode
from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.tests.test_belief_at_one_cycle import SPACE
from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.tests.test_clean_fits import PAIRS, PARTS, moved_parts, needs_facts
from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.tests.test_effect_model import synthetic_blocks

START = (100, 80, 0, 90)
REPAIRED = (100, 80, 0, 130)  # START after the repair of the accumulator


@pytest.fixture(scope="module")
def world():
    from CausalDiagnosis.datasets.hyd_1.hyd_1_tables import build_blocks, default_facts_path, load_cycles

    cycles = load_cycles(default_facts_path())
    return cycles, build_blocks(cycles)


@pytest.fixture(scope="module")
def models():
    return load_models()


def repaired_episode(world, folder, component="accumulator"):
    """An episode of START that read tier3, diagnosed, repaired a component and waited for the close, before any reading after it."""
    episode = FixtureEpisode(folder, *world, START, seed=0)
    episode.read("tier3")
    episode.submit_diagnosis(dict(zip(COMPONENTS, START)))
    episode.create_work_order(component)
    episode.advance(4)
    return episode


def observations(episode):
    return json.loads(episode.released_path.read_text(encoding="utf-8"))["observations"]


def test_no_part_of_the_belief_fits_moves_with_a_served_block_and_every_part_of_the_start_fits_does():
    _beta, blocks = synthetic_blocks(np.random.default_rng(0), uneven=True, pairs=PAIRS)
    served = SPACE.combinations[40]

    def belief_fit(recorded, pairs, left_out, resamples, seed):
        return em.fit_episode(recorded, pairs, left_out, resamples, seed, also_left_out=[served])
    assert moved_parts(belief_fit, blocks, served) == set()
    assert moved_parts(em.fit_episode, blocks, served) == set(PARTS)


@needs_facts
def test_a_reading_without_a_field_of_the_space_names_no_block(models):
    assert models.served_blocks([{"values": {}}]) == [] and models.served_blocks([{"values": {"no_such_field": 1.0}}]) == []


@needs_facts
def test_a_set_of_served_blocks_never_turns_into_a_refusal(models):
    """The fits leave out the longest prefix of the blocks whose remaining blocks still fit the model; the whole set, which
    takes every block of one level of the cooler, is refused by the fit itself."""
    one_level = [h for h in models.recorded.combos if h[0] == 3 and h != START]
    with pytest.raises(ValueError):
        models.without(START, one_level)
    k = len(one_level)
    while True:
        try:
            expected = models.without(START, one_level[:k])
            break
        except ValueError:
            k -= 1
    fits = models.without_longest(START, [START, *one_level])
    assert 0 < k < len(one_level) and np.array_equal(fits.effect.mu_table, expected.effect.mu_table)


@needs_facts
def test_every_reading_finds_its_own_block_and_one_that_two_blocks_hold_names_both(world, models, tmp_path):
    episode = repaired_episode(world, tmp_path / "played")
    assert models.served_blocks(observations(episode)) == [START]  # the repair has closed, no reading of its block yet
    episode.read("tier3")
    assert models.served_blocks(observations(episode)) == [START, REPAIRED]
    other = (3, 73, 2, 90)
    raw = copy.deepcopy(models.raw)
    raw["blocks"][em.combo_key(other)] = [*raw["blocks"][em.combo_key(other)], raw["blocks"][em.combo_key(REPAIRED)][0]]
    twice = Models(raw)  # one recorded cycle of the repaired block copied into another block
    reading = {"values": {f: float(f"{v:.6g}") for f, v in zip(models.space.fields, models.blocks[REPAIRED][0])}}
    assert models.served_blocks([reading]) == [REPAIRED] and twice.served_blocks([reading]) == sorted([REPAIRED, other])


@needs_facts
def test_no_number_that_names_a_combination_moves_when_a_new_block_is_served_and_the_belief_does(world, models, tmp_path):
    episode = repaired_episode(world, tmp_path)
    tools = CausalTools(models.without(START), episode.released_path)

    def first_reading_scores():
        return [(item.field, item.anomaly_score) for item in tools.get_episode_evidence("all").items if item.n == 1]
    before = first_reading_scores()
    _flt, post_before = tools._belief(tools._released())
    episode.read("tier3")
    assert first_reading_scores() == before
    _flt, post_after = tools._belief(tools._released())
    assert not np.array_equal(post_after.effect.mu_table, post_before.effect.mu_table)
    values = observations(episode)[0]["values"]
    assert post_after.effect.anomaly_scores(values) != tools.models.effect.anomaly_scores(values)  # the belief's fits would have moved them


@needs_facts
def test_the_last_build_of_the_belief_fits_leaves_out_the_blocks_its_readings_come_from(world, models, tmp_path, monkeypatch):
    """A repair that changes the combination and a repair of a healthy component, which changes nothing: only the first repair
    leaves the repaired block out of the last build."""
    builds = {}
    real = Models.without_longest
    for variant, component in (("changed", "accumulator"), ("unchanged", "cooler")):
        record = builds.setdefault(variant, [])
        monkeypatch.setattr(Models, "without_longest", lambda self, start, also, record=record: record.append(tuple(also)) or real(self, start, also))
        episode = repaired_episode(world, tmp_path / variant, component)
        tools = CausalTools(models.without(START), episode.released_path)
        tools.rank_root_causes(1)
        tools.rank_root_causes(1)
        episode.read("tier3")
        tools.rank_root_causes(1)
        tools.rank_root_causes(1)
    assert builds["changed"][-1] == (START, REPAIRED) and builds["unchanged"][-1] == (START,)


@needs_facts
def test_the_yardstick_replays_the_belief_of_the_server_after_a_change(world, models, tmp_path):
    episode = repaired_episode(world, tmp_path)
    episode.read("tier3")
    served = CausalTools(models.without(START), episode.released_path).rank_root_causes(1).effective_hypotheses
    released = json.loads(episode.released_path.read_text(encoding="utf-8"))
    last = read_elimination.read_records(released, left_out=START)[-1]
    assert abs(last["effective_after"] - served) <= 1e-9 * served
    stick = read_elimination.yardstick(left_out=START)
    start_only = stick._backend(()).replay(stick.view(released), read_elimination.released_before(released, last["index"], last["t_end"], with_read=True)).posterior().effective_hypotheses()
    assert abs(start_only - served) > 1e-6 * served


def counted_builds(monkeypatch):
    """The blocks of every build of the belief's fits, in order, and the ids of the predictions made again for the cycle at which
    their orders were created (CausalTools._retimed)."""
    built, retimed = [], []
    timed_build, retime = CausalTools._timed_build, CausalTools._retimed

    def recorded_build(self, source, blocks):
        built.append(tuple(blocks))
        return timed_build(self, source, blocks)

    def recorded_retime(self, released, prediction, *args):
        retimed.append(prediction["id"])
        return retime(self, released, prediction, *args)
    monkeypatch.setattr(CausalTools, "_timed_build", recorded_build)
    monkeypatch.setattr(CausalTools, "_retimed", recorded_retime)
    return built, retimed


@needs_facts
@pytest.mark.parametrize("component", ["cooler", "accumulator"], ids=["same_blocks", "across_a_new_block"])
def test_a_verification_made_again_for_the_cycle_of_its_order_builds_once_per_sequence(world, models, tmp_path, monkeypatch, component):
    """An estimate, a reading of the start's block, then the order, so that the verification makes the prediction again for the
    cycle at which the order was created from the evidence the estimate held: on the same blocks, a repair of a healthy component,
    and across a new block, a repair that changes the combination, read after it. In one process that built every sequence of
    served blocks the verification needs, by the estimate and a ranking after the last reading, the verification builds nothing."""
    built, retimed = counted_builds(monkeypatch)
    episode = FixtureEpisode(tmp_path / "played", *world, START, seed=0)
    episode.read("tier3")
    tools = CausalTools(models.without(START), episode.released_path)
    prediction = tools.estimate_intervention_effect(f"replace:{component}").prediction_id
    episode.read("tier1")
    order = episode.create_work_order(component, prediction_id=prediction)
    while any(o["id"] == order for o in episode.open):
        episode.advance(1)
    episode.read("tier3")
    tools.rank_root_causes(1)
    stored = next(p for p in json.loads((tmp_path / "played" / "predictions.json").read_text(encoding="utf-8")) if p["id"] == prediction)
    needed = {tuple(models.served_blocks([o for o in observations(episode) if o["n"] <= stored["observations"]])),
              tuple(models.served_blocks(observations(episode)))}
    assert needed <= set(built) and (len(needed) == 1) == (component == "cooler"), (needed, built)
    before = len(built)
    verification = tools.verify_outcome(prediction)
    assert retimed == [prediction], (retimed, verification.status)
    assert built[before:] == [], built[before:]


class StaleCache(CausalTools):
    """The planted stale cache: the first model of the belief that the server built serves every later call."""

    def _belief_model(self, released):
        if "_stale" not in self.__dict__:
            self._stale = super()._belief_model(released)
        return self._stale


def answers_with_fresh_twins(world, models, folder, tools_class):
    """[(tool, raw answer of one tools_class serving every call of an episode, raw answer of a fresh CausalTools to the same call
    on copies of the files it read)] over an episode of START that ranks and estimates, reads the start's block again and ranks,
    has its accumulator repaired by an order created after the estimate, reads the repaired block, and ranks, estimates and
    verifies the prediction, which the verification makes again for the cycle of the order."""
    episode = FixtureEpisode(folder / "played", *world, START, seed=0)
    tools, out = tools_class(models.without(START), episode.released_path), []

    def call(tool, *args):
        twin = folder / f"twin_{len(out):02d}"
        twin.mkdir()
        shutil.copy(episode.released_path, twin / "released.json")
        if (folder / "played" / "predictions.json").exists():
            shutil.copy(folder / "played" / "predictions.json", twin / "predictions.json")
        fresh = getattr(CausalTools(models.without(START), twin / "released.json"), tool)(*args)
        answer = getattr(tools, tool)(*args)
        out.append((tool, answer.model_dump(mode="json"), fresh.model_dump(mode="json")))
        return answer
    episode.read("tier3")
    call("rank_root_causes", 3)
    prediction = call("estimate_intervention_effect", "replace:accumulator").prediction_id
    episode.read("tier1")
    call("rank_root_causes", 3)
    order = episode.create_work_order("accumulator", prediction_id=prediction)
    while any(o["id"] == order for o in episode.open):
        episode.advance(1)
    episode.read("tier3")
    call("rank_root_causes", 3)
    call("estimate_intervention_effect", "monitor")
    call("verify_outcome", prediction)
    return out


@pytest.fixture(scope="module")
def transparency(world, models, tmp_path_factory):
    return {name: answers_with_fresh_twins(world, models, tmp_path_factory.mktemp(name), tools_class)
            for name, tools_class in (("server", CausalTools), ("stale", StaleCache))}


@needs_facts
def test_every_answer_of_a_persistent_server_equals_that_of_a_fresh_server_on_the_same_files(transparency):
    """The three tools of the belief, the verification made again for the cycle of its order among them, answer in one process
    as a fresh process answers each call on copies of the files it read."""
    answers = transparency["server"]
    assert {tool for tool, _, _ in answers} == {"rank_root_causes", "estimate_intervention_effect", "verify_outcome"}
    assert [(tool, kept) for tool, kept, _ in answers] == [(tool, fresh) for tool, _, fresh in answers]


@needs_facts
def test_a_planted_stale_cache_of_the_belief_fits_is_caught(transparency):
    assert any(kept != fresh for _, kept, fresh in transparency["stale"])
