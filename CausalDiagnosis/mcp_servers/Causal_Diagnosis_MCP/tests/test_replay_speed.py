"""The two shortcuts of the replay hold every number of the long way: the hazard kernel, which carries row indices through its
branches and merges in place of the payload, leaves every array of a kernel that copies the payload at each step, and a
replay carried on from a filter kept in the list of the caller (EffectDiagnostics.replay) holds every array of a replay from
the prior, on rows with and without a clock, with a stochastic hazard and with a repair, never crosses from one model to
another, and leaves every answer of the server unchanged."""
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from CausalDiagnosis.datasets.hyd_1.hyd_1_tables import default_facts_path
from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.belief import belief_filter as fl
from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.belief.belief_filter import (
    rule_card_kernels,
)
from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.belief.diagnostics_model import (
    EffectDiagnostics,
)

needs_data = pytest.mark.skipif(not Path(default_facts_path()).exists(), reason="no data file in this clone, as ASSETS_WITHOUT_DATA=1 states")
HAZARD = {"mode": "stochastic", "base_rate": 0.05, "depth_factor": 1.0, "collateral": 0.0}


def copying_hazard_kernel(states):
    """The hazard kernel before the row indices: every branch and merge copies the payload."""
    rules = states.rules
    for j in range(rules.J):
        q = rules.hazard_rate[j][states.pos[:, j]]
        rows = np.nonzero(q > 0)[0]
        if len(rows):
            copy = states.branch(rows, q[rows])
            copy.set_position(np.arange(len(copy)), j, copy.pos[:, j] + 1)
            copy.clear_hold(np.arange(len(copy)), j)
            states.extend(copy)
            states.merge()


def arrays(states):
    out = {key: getattr(states, key) for key in ("pos", "entry", "sched", "hold_pos", "hold_exp", "logw", "changed")}
    out.update({"payload " + key: value for key, value in states.payload.items()})
    return out


def assert_same(a, b):
    assert a.keys() == b.keys()
    for key in a:
        assert a[key].shape == b[key].shape and np.array_equal(a[key], b[key]), key


@pytest.mark.parametrize("seed", range(20))
def test_the_hazard_kernel_leaves_every_array_of_the_kernel_that_copies_the_payload(seed):
    """Random states of four components under random rates, merged as a cycle leaves them, through four cycles of each kernel:
    positions, entries, schedule draws, holds, log weights, change marks and payload are equal, and no index stays behind."""
    rng = np.random.default_rng(seed)
    worst = rng.integers(2, 5, size=4)
    rules = SimpleNamespace(J=4, hazard_rate=[np.r_[rng.uniform(0, 0.3, size=w), 0.0] for w in worst])
    n, fits, fields = int(rng.integers(5, 60)), 7, 5
    states = fl.States(rules, np.stack([rng.integers(0, w + 1, size=n) for w in worst], axis=1), rng.integers(0, 3, size=n),
                       rng.integers(0, 3, size=(n, 2, 3)), rng.integers(-1, 2, size=(n, 4)), rng.integers(-1, 5, size=(n, 4)),
                       rng.normal(size=(fits, n)), {"offset": rng.normal(size=(fits, n, fields))})
    states.merge()
    copying, indexed = states.take(np.arange(len(states))), states.take(np.arange(len(states)))
    for _cycle in range(4):
        copying_hazard_kernel(copying)
        copying.merge()
        rule_card_kernels.hazard_kernel(indexed)
        indexed.merge()
        assert_same(arrays(copying), arrays(indexed))
    assert set(indexed.payload) == {"offset"}


def filter_arrays(flt):
    out = arrays(flt.states)
    out.update({f"covariance {entry}": value for entry, value in flt.covariance.items()})
    out["counts"] = np.array([flt.time, flt.seen, flt.peak_states, len(flt.states)])
    return out


def counted_resumes(monkeypatch):
    """Whether each call of Filter.resumed carried a kept filter on."""
    calls, original = [], fl.Filter.resumed

    def resumed(self, episode):
        twin = original(self, episode)
        calls.append(twin is not None)
        return twin
    monkeypatch.setattr(fl.Filter, "resumed", resumed)
    return calls


def played(preset, start, replaced, folder):
    """An episode of the preset played through reads, thinking, a diagnosis with a valve order and reads after it, with the
    released evidence after each call."""
    from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.tests.test_belief_filter import (
        RigEpisode,
        preset_config,
    )

    episode = RigEpisode(folder, preset_config(preset, start, **replaced))
    steps = [lambda: episode.read("tier3"), lambda: episode.act({"type": "get_current_time"}, think=2),
             lambda: episode.read("tier2", cycles=2), lambda: episode.repair(start, "valve"),
             lambda: episode.act({"type": "get_current_time"}, think=3), lambda: episode.read("tier3"),
             lambda: episode.act({"type": "get_current_time"})]
    released = []
    for step in steps:
        step()
        released.append(episode.released())
    return episode, released


ROWS = [("real_time", {}), ("repair_rules", {"hazard": HAZARD}), ("priced", {})]


@needs_data
@pytest.mark.parametrize("preset, replaced", ROWS, ids=[row[0] for row in ROWS])
def test_a_replay_carried_on_from_a_kept_filter_holds_every_array_of_a_replay_from_the_prior(tmp_path, monkeypatch, preset, replaced):
    """One backend replays the evidence after every call of an episode, twice each time, with one list of kept filters, and every
    replay holds the arrays of a filter built from the prior on the same evidence; the backend carries kept filters on, keeps
    nothing on itself, and a second backend handed the same list carries none of them on."""
    from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.asset_view import profile_view
    from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.tests.fixture_episode import (
        episode_models,
    )
    from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.tests.test_belief_filter import (
        VALVE_START,
    )

    episode, releases = played(preset, VALVE_START, replaced, tmp_path)
    resumes = counted_resumes(monkeypatch)
    backend, kept = EffectDiagnostics(episode_models(episode.start)), []
    attributes = set(vars(backend))
    for released in releases:
        view, parsed = profile_view(released["rules"]), fl.parse_released(released)
        fresh = filter_arrays(fl.Filter(view, backend.models.effect, parsed))
        for _call in range(2):
            assert_same(fresh, filter_arrays(backend.replay(view, parsed, kept=kept)))
    assert any(resumes) and set(vars(backend)) == attributes
    other, tried = EffectDiagnostics(backend.models), len(resumes)
    assert_same(fresh, filter_arrays(other.replay(view, parsed, kept=kept)))
    assert len(resumes) == tried and [entry[0] for entry in kept] == [other]


@needs_data
def test_the_answers_of_the_server_do_not_move_with_the_kept_filters(tmp_path, monkeypatch):
    """The same calls of the server on two copies of an episode's evidence, one whose backends never carry a kept filter on,
    answer the same rankings, estimates and verdicts and write the same predictions."""
    from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.tests.fixture_episode import (
        episode_models,
    )
    from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.tests.test_belief_filter import (
        VALVE_START,
    )
    from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.tools import CausalTools

    episode, _releases = played("repair_rules", VALVE_START, {"hazard": HAZARD}, tmp_path / "episode")

    def answers(folder):
        folder.mkdir(parents=True)
        shutil.copy(episode.released_path, folder / "released.json")
        tools = CausalTools(episode_models(episode.start), folder / "released.json")
        out = [tools.rank_root_causes(3), tools.rank_root_causes(3), tools.estimate_intervention_effect("replace:pump"),
               tools.rank_root_causes(3, branch_detail="full")]
        out.append(tools.verify_outcome(getattr(out[2], "prediction_id", None) or "pred/1"))
        dumped = [json.dumps(answer.model_dump() if hasattr(answer, "model_dump") else repr(answer), sort_keys=True, default=str) for answer in out]
        predictions = folder / "predictions.json"
        return dumped, predictions.read_text(encoding="utf-8") if predictions.exists() else ""
    kept = answers(tmp_path / "kept")
    monkeypatch.setattr(fl.Filter, "resumed", lambda self, episode: None)
    assert answers(tmp_path / "from_prior") == kept


@needs_data
@pytest.mark.parametrize("preset, replaced", ROWS, ids=[row[0] for row in ROWS])
def test_a_kept_filter_is_not_carried_on_under_other_released_processes(tmp_path, monkeypatch, preset, replaced):
    """A process that the filter reads and view.rules leaves out (the collateral of the hazard card, which profile_view keeps in
    view.processes) changes between two replays of the same evidence on one backend and one list: the second replay carries no
    kept filter on and holds the arrays of a filter built from the prior under the changed processes."""
    from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.asset_view import profile_view
    from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.tests.fixture_episode import (
        episode_models,
    )
    from CausalDiagnosis.mcp_servers.Causal_Diagnosis_MCP.tests.test_belief_filter import (
        VALVE_START,
    )

    episode, releases = played(preset, VALVE_START, replaced, tmp_path)
    released = releases[len(releases) // 2]
    rules = json.loads(json.dumps(released["rules"]))
    hazard = rules["processes"]["hazard"]
    hazard["collateral"] = 0.5 if float(hazard.get("collateral", 0.0)) != 0.5 else 0.25
    view, changed, parsed = profile_view(released["rules"]), profile_view(rules), fl.parse_released(released)
    assert changed.rules == view.rules and changed.processes != view.processes
    backend, kept = EffectDiagnostics(episode_models(episode.start)), []
    backend.replay(view, parsed, kept=kept)
    resumes = counted_resumes(monkeypatch)
    replayed = filter_arrays(backend.replay(changed, parsed, kept=kept))
    assert not any(resumes), "a filter kept under other released processes was carried on"
    assert_same(filter_arrays(fl.Filter(changed, backend.models.effect, parsed)), replayed)
