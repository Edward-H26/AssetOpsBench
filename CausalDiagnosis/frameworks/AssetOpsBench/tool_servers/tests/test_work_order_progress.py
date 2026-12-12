"""The work order progress on the AssetOpsBench rows with a clock (CausalDiagnosis/docs/designs/waits-and-notices.md, section
4.14): the open work orders in the receipt line of every answer, the accepted reply of an order, the stored
finish of a rescheduled order, the briefing sentences, and the board of the CausalDiagnosis agent that reads the list, as
properties over every preset of the repository that composes, on the asset of the fixture world and on the tiny asset of the
dataset tests.

An episode plays the engine of the rows through the metering layer on the memory store, wired as the driver wires an episode (its
timeline, the documents of its asset profile and the site of its asset), on its preset widened to the development starts of its
asset at the seeds that enter them, and every test that plays one asserts that it played no start of the test set. The space of
the scripts is exhaustive and declared: every ordered pair of components with every gap of thinking cycles from zero to the
largest lead time of the configuration, and one more script places an order in the step that ends the episode, by the step cap
or by the horizon. A test whose name holds holds_on_base asserts only what the tree before the change
satisfies. Every other test reads in its body something that only the change brings (the list of a receipt, the accepted reply, a
name of the module work_order_progress or of the repair of the finish, an added sentence, or the list on a board), and it imports
that module in its body, so that the file collects on a tree without it and each such test fails there as a test.
"""
import ast
import copy
import dataclasses
import itertools
import json
from datetime import datetime
from pathlib import Path

import pytest

import servers.wo.main as wo_server
from servers.wo import workorders
from servers.wo.models import WorkOrderMutationResult
from CausalDiagnosis.agents.Causal_Diagnosis_Agent.situation_board import Board
from CausalDiagnosis.datasets.dataset_loader.profile_data import AssetProfile
from CausalDiagnosis.datasets.dataset_loader.profile_registry import get_profile, register_profile, unregister_profile
from CausalDiagnosis.datasets.splits.development_split import development_starts, starts_of_test_set
from CausalDiagnosis.datasets.tests.conftest import TINY_FILE, write_recordings
from CausalDiagnosis.environment.Causal_Diagnosis_Environment import env as rig_env, layers
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.briefing import asset_text
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.environment_factory import load_world
from CausalDiagnosis.environment.Causal_Diagnosis_Environment.start_state_seeds import combination_seeds
from CausalDiagnosis.experiments.episode_runners import run_episodes
from CausalDiagnosis.experiments.episode_runners.run_episodes import planned_episodes
from CausalDiagnosis.experiments.run_verification.invariant_digests import presets
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers import aob_tool_contract as layer_contract
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.aob_briefing import briefing
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.aob_tool_contract import TASK_SERVER
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.bind_episode_databases import bound
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.digest_families import MEMORY_STORE
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.episode_documents import Producer
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.in_memory_couchdb import MemoryServer
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.metering_layer import ROWS, Meter, meter_config
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.profile_documents import ProfileDocuments
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.recorded_history_env import RecordedRigEnv
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.server import episode_timeline
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.tests.harness import NAMES, MemorySessions, direct
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.tests.work_order_progress_approved import clocked_presets
from CausalDiagnosis.utils.paths import preset_path

PRESETS = presets()
CLOCKED = clocked_presets()
UNCLOCKED = [name for name in PRESETS if name not in CLOCKED]
HIDDEN = set(rig_env.HIDDEN_FIELDS) | set(rig_env.END_LEDGER_FIELDS)
NO_CALL_ACTION = rig_env.NO_CALL_ACTION
# the engine of the rows, its package and the engine of the AssetOpsBench rows, from which the module of the list imports nothing,
# since it reads the public envelope alone
ENGINE_MODULES = (rig_env.__package__, RecordedRigEnv.__module__)
RECEIPT_KEYS = {"price", "budget_left", "steps_left"}  # the receipt that _close writes on a row without a clock (metering_layer.py)
ADDED_KEYS = {"operation_status", "expected_close_t"}  # the keys that the accepted reply adds to the reply of the wo server
CLOSED_EVENT = "work_order_closed"
CREATED_EVENT = "work_order_created"
# the words of CausalDiagnosis/docs/designs/waits-and-notices.md section 4.14, which the change writes and these tests compare
ACCEPTED_MESSAGE = "Work order {id} accepted with status {status}. It is pending and is expected to close at cycle {close}."
RECEIPT_SENTENCE = ("The line also lists the open work orders, each with its id, its component, the cycle it was created, the cycle it is "
                    "expected to close and its status, open before the technician arrives and in_repair during the repair, which the wo "
                    "server shows as APPR and INPRG.")


def sentences(noun):
    """The five sentences of the briefing of the step, for an asset whose short noun is noun."""
    return ("An accepted order is pending until it closes, and pending is not failed.",
            "The reply of the order and the JSON line of every later answer state the cycle at which it is expected to close.",
            "A refusal leaves the open order as it is.",
            f"The close of an order ends its repair and does not by itself show that the {noun} recovered, which the readings after the close show.",
            f"A wait hands the time to the {noun} and is never required: other calls stay allowed while an order is open, and a wait that "
            "ends by its timeout means only that nothing notified in those cycles.")


# ----- the assets and their episodes -----

@dataclasses.dataclass(frozen=True)
class Asset:
    """An asset of the suite: the asset id that replaces the asset of a preset, None for the preset's own, which the fixture
    world records, and the cycles and the blocks of its recordings."""
    override: str
    world: tuple = dataclasses.field(compare=False, hash=False, repr=False)

    def config(self, name):
        """The preset composed on this asset as the drivers compose it, or None where it does not compose on the asset."""
        spec = json.loads(preset_path(name).read_text(encoding="utf-8"))
        try:
            return layers.compose({**spec, "asset_id": self.override} if self.override else spec)
        except ValueError:
            return None

    def widened(self, config):
        return planned_episodes.development_config(config, self.world[1])

    def starts(self, config):
        """The development starts of the asset and the starts of its test set."""
        profile, recorded = get_profile(config.asset_id), set(self.world[1])
        return set(development_starts(profile, recorded)), set(starts_of_test_set(profile, recorded))


@pytest.fixture(scope="module")
def tiny_world(tmp_path_factory):
    """The tiny asset of the dataset tests on the recordings that write_recordings writes, registered for this module."""
    profile = register_profile(AssetProfile.from_json(json.loads(TINY_FILE.read_text(encoding="utf-8")), str(TINY_FILE)))
    path = write_recordings(tmp_path_factory.mktemp("tiny") / "tiny_cycles.jsonl", profile)
    yield Asset(profile.asset_id, load_world(profile.asset_id, str(path)))
    unregister_profile(profile.asset_id)


def configs(world, tiny_world, name):
    """(asset, configuration) of the preset on every asset of the suite where it composes. A preset that composes on none fails."""
    found = [(asset, config) for asset in (Asset(None, world), tiny_world) if (config := asset.config(name)) is not None]
    assert found, f"the preset {name} composes on no asset of the suite"
    return found


def first_seed(asset, config):
    return combination_seeds(RecordedRigEnv(*asset.world, config))[0]


def gaps(config):
    """The gaps of thinking cycles of the space: zero to the largest lead time of the configuration."""
    return range(max(config.durations["lead_time"].values()) + 1)


@dataclasses.dataclass
class Answer:
    kind: str  # the kind of the CausalDiagnosis agent's surface that the call stands for
    tool: str
    fields: dict  # the keyword fields of the kind, as the agent's controller binds them
    text: str  # the text that the agent reads
    open_orders: list  # the engine's open work orders once the answer is sent, the list of the envelope of its step
    events: list  # the public events that the step logged
    documents: dict  # wonum -> the stored document, with its revision, of every order of the agent so far
    stored_reply: dict = None  # get_workorder of the wo server right after an accepted order, with no step between
    resynced: bool = True  # a second synchronization and one of a producer that takes up the episode leave every revision of an order


@dataclasses.dataclass
class Episode:
    config: object
    timeline: object
    start: tuple
    answers: list
    exported: dict = None  # every document of the episode by database, without _rev


async def _revisions(store):
    client = store.couch_client(NAMES.workorder)
    return {d["_id"]: (await client.get(d["_id"]))["_rev"] for d in store.all_docs(NAMES.workorder)}


async def play(asset, config, seed, rounds, gap=0, export=False, last=False):
    """One episode on the configuration at the seed: the profile, the time where the task server lists it, a reading of one
    field, a declaration, with last steps without a call until the next step is the last one that the step cap or the horizon
    leaves, then each round of orders one after another on the child assets of its components, with the gap in
    thinking cycles before the second order of the first round, a step without a call after the first round, and after each
    round waits until no order is open where the task server lists the wait; then the finish and a call after the end."""
    engine = RecordedRigEnv(*asset.world, config)
    engine.reset(seed)
    timeline = episode_timeline(config)
    settings = meter_config(layer_contract.row_of(config), config, timeline)
    store = MemoryServer()

    def producer():
        return Producer(store, NAMES, ProfileDocuments(get_profile(config.asset_id), timeline), timeline, config.asset_id, settings.site)

    writer = producer()
    writer.reset(engine)
    sessions = MemorySessions(engine)
    meter = Meter(settings, sessions, writer)
    client = store.couch_client(NAMES.workorder)
    answers = []

    async def record(kind, tool, fields, text, refused):
        events = engine.public_events()
        created = [e["id"] for e in events if e["event"] == CREATED_EVENT]
        stored_reply = None
        if kind == "order" and not refused:
            stored_reply = json.loads(await direct(wo_server, "get_workorder", {"wonum": created[-1], "site_id": settings.site}))
        stored = {wonum: await client.get(workorders._doc_id(settings.site, wonum)) for wonum in created}
        revisions = await _revisions(store)
        await writer.sync(engine)
        resumed = producer()
        resumed.resume(engine)
        await resumed.sync(engine)
        seen = sum(len(a.events) for a in answers)
        answers.append(Answer(kind, tool, fields, text, copy.deepcopy(engine.public_work_orders()), copy.deepcopy(events[seen:]),
                              {w: d for w, d in stored.items() if d is not None}, stored_reply, revisions == await _revisions(store)))

    async def call(kind, server, tool, arguments, **fields):
        reply = await meter.call(server, tool, arguments)
        await record(kind, tool, fields, reply.text, reply.is_error)

    listed = meter.tools_of(TASK_SERVER)
    field = next(iter(settings.field_channels))
    group = settings.group_of([field])
    timeout = max(config.durations["lead_time"].values()) + max(config.durations["repair_downtime"].values()) + 1
    with bound(store, NAMES):
        await call("profile", *run_episodes.causal_surface(config.asset_id, MEMORY_STORE).bind("profile", None))
        if "get_current_time" in listed:
            await call("time", TASK_SERVER, "get_current_time", {})
        await call("read", "iot", "history", {"site_name": settings.site, "asset_id": config.asset_id, "sensors": [field], "limit": 1},
                   sensor_group=group, cycles=1)
        await call("declare", TASK_SERVER, "declare_insufficient_evidence", {"sensor_group": group, "cycles": 1, "evidence_ids": ""},
                   sensor_group=group, cycles=1, evidence=[])
        while last and min(config.max_steps - engine.steps, config.horizon - engine.time) > 1 and not engine.done:
            _over, text = await meter.no_call_step()
            await record(NO_CALL_ACTION, NO_CALL_ACTION, {}, text, False)
        for number, components in enumerate(rounds):
            for position, component in enumerate(components):
                sessions.thinks[:] = [gap] if (number, position) == (0, 1) else []
                await call("order", "wo", "generate_work_order", {"description": f"repair the {component}", "asset_num": settings.child_asset(component),
                                                                  "site_id": settings.site}, component=component, prediction_id="", evidence=[])
            if number == 0:
                _over, text = await meter.no_call_step()
                await record(NO_CALL_ACTION, NO_CALL_ACTION, {}, text, False)
            while "wait_for_notification" in listed and engine.public_work_orders() and not engine.done:
                await call("wait", TASK_SERVER, "wait_for_notification", {"timeout": timeout}, timeout=timeout)
        if not engine.done:
            await call("finish", TASK_SERVER, "finish", {"summary": "The orders were placed."})
        await call("profile", *run_episodes.causal_surface(config.asset_id, MEMORY_STORE).bind("profile", None))  # a call after the end
        exported = {name: store.all_docs(name) for name in NAMES.all()} if export else None
    return Episode(config, timeline, tuple(engine.initial), answers, exported)


_PLAYED = {}  # (asset override, preset) -> the episodes of its pair space, played once per process
_ENDED = {}  # (asset override, preset) -> the episode whose order is the step that ends it, played once per process


async def pair_space(asset, name, config):
    """Every ordered pair of components of the configuration with every gap of thinking cycles of the space, on the preset widened
    to the development starts of its asset, at the first seed that enters one of them."""
    key = (asset.override, name)
    if key not in _PLAYED:
        widened = asset.widened(config)
        seed = first_seed(asset, widened)
        _PLAYED[key] = [await play(asset, widened, seed, [pair], gap) for pair in itertools.permutations(widened.components, 2) for gap in gaps(widened)]
    return _PLAYED[key]


async def ending(asset, name, config):
    """An episode whose one order, on the first component of the configuration, is the step that ends it, by the step cap or by
    the horizon, at the first seed of the development starts from which the engine reaches that step, or None where no seed does."""
    key = (asset.override, name)
    if key not in _ENDED:
        widened = asset.widened(config)
        _ENDED[key] = None
        for seed in combination_seeds(RecordedRigEnv(*asset.world, widened)):
            episode = await play(asset, widened, seed, [widened.components[:1]], last=True)
            if order_that_ends(episode) is not None:
                _ENDED[key] = episode
                break
    return _ENDED[key]


def assert_development(asset, episodes):
    """Every start the episodes played is a development start of the asset and none is a start of its test set."""
    development, test = asset.starts(episodes[0].config)
    starts = {episode.start for episode in episodes}
    assert starts and starts <= development and not starts & test, sorted(starts - development)


def receipt_of(answer):
    """The receipt line of an answer of a row with a receipt."""
    return json.loads(answer.text.rsplit("\n", 1)[1])


def body_of(answer, row=None):
    """The JSON body of an answer, without the receipt line that ends it on a row with a receipt."""
    return json.loads(answer.text) if row is not None and not row.receipt else json.loads(answer.text.rsplit("\n", 1)[0])


def ended_in(answer):
    """Whether the answer holds the notice of the end of the episode."""
    return any(n.get("event") == "end" for n in receipt_of(answer)["notifications"])


def order_that_ends(episode):
    """The answer of the accepted order whose own step ended the episode, or None."""
    return next((answer for answer in episode.answers if answer.stored_reply is not None and ended_in(answer)), None)


def accepted(episode):
    """The bodies of the accepted orders of an episode."""
    return [body_of(answer) for answer in episode.answers if answer.stored_reply is not None]


def answers_of(episodes):
    return [answer for episode in episodes for answer in episode.answers]


def engine_imports(module):
    """The modules of the engine that a module imports."""
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    names = [alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names]
    names += [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    return [name for name in names if any(name == m or name.startswith(m + ".") for m in ENGINE_MODULES)]


def keys_and_strings(value):
    """The keys of every mapping and the strings inside a JSON value, read recursively."""
    keys, strings, todo = set(), set(), [value]
    while todo:
        item = todo.pop()
        if isinstance(item, dict):
            keys |= set(item)
            todo += item.values()
        elif isinstance(item, list):
            todo += item
        elif isinstance(item, str):
            strings.add(item)
    return keys, strings


def closes(answers):
    return [n["id"] for answer in answers for n in receipt_of(answer)["notifications"] if n.get("event") == CLOSED_EVENT]


def stored_at(document, field):
    return datetime.fromisoformat(document[field])


# ----- projection -----

@pytest.mark.parametrize("name", CLOCKED)
async def test_projection_the_receipt_lists_the_open_orders_of_the_envelope_with_the_five_fields_beside_the_reply(world, tiny_world, name):
    """In every answer of a row with a clock, the list equals the envelope's open orders restricted to ORDER_FIELDS, each row holds
    exactly those keys, none of them is a hidden field, and the module of the list imports nothing from the engine."""
    from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers import work_order_progress

    fields = work_order_progress.ORDER_FIELDS
    assert not set(fields) & HIDDEN and not engine_imports(work_order_progress)
    listed = 0
    for asset, config in configs(world, tiny_world, name):
        assert ROWS[layer_contract.row_of(config)].clock
        episodes = await pair_space(asset, name, config)
        assert_development(asset, episodes)
        for answer in answers_of(episodes):
            rows = receipt_of(answer)["open_work_orders"]
            assert rows == [{f: order[f] for f in fields} for order in answer.open_orders], answer.tool
            assert all(set(row) == set(fields) for row in rows)
            listed += len(rows)
    assert listed


@pytest.mark.parametrize("name", UNCLOCKED)
async def test_projection_on_a_row_without_a_clock_the_receipt_and_the_order_reply_keep_their_fields_holds_on_base(world, tiny_world, name):
    """On a row without a clock the receipt holds the keys that _close writes without the clock branch, and the body of an order
    reply the fields of the wo server's reply model, so neither added key, and no accepted message."""
    replies = 0
    for asset, config in configs(world, tiny_world, name):
        row = ROWS[layer_contract.row_of(config)]
        assert not row.clock
        episodes = await pair_space(asset, name, config)
        assert_development(asset, episodes)
        for answer in answers_of(episodes):
            assert not row.receipt or set(receipt_of(answer)) == RECEIPT_KEYS
            if answer.stored_reply is not None:
                body = body_of(answer, row)
                assert set(body) == set(WorkOrderMutationResult.model_fields) and "accepted" not in body["message"]
                replies += 1
    assert replies


def test_projection_every_declared_row_with_a_clock_sends_the_receipt_that_carries_the_list_beside_the_reply_holds_on_base():
    assert not [row.name for row in ROWS.values() if row.clock and not row.receipt]
    assert {row.clock for row in ROWS.values()} == {True, False}


@pytest.mark.parametrize("name", CLOCKED)
async def test_projection_every_accepted_order_is_open_once_its_own_answer_is_sent_holds_on_base(world, tiny_world, name):
    """Over the pair space and the episode whose order is the step that ends it, every accepted order is among the open orders of
    the engine once its answer is sent, so on a row with a clock no accepted order closes inside its own call, the step that ends
    the episode among them."""
    orders = ends = 0
    for asset, config in configs(world, tiny_world, name):
        last = await ending(asset, name, config)
        assert last is not None, f"no development start of {config.asset_id} reaches an order in the step that ends the episode"
        episodes = [*await pair_space(asset, name, config), last]
        assert_development(asset, episodes)
        for answer in answers_of(episodes):
            if answer.stored_reply is not None:
                created = {e["id"] for e in answer.events if e["event"] == CREATED_EVENT}
                assert len(created) == 1 and created <= {order["id"] for order in answer.open_orders}, (answer.tool, created)
                orders += 1
        ends += 1
    assert orders and ends


# ----- nothing hidden -----

@pytest.mark.parametrize("name", CLOCKED)
async def test_hidden_no_key_or_event_name_of_the_hidden_state_in_the_list_or_the_accepted_reply(world, tiny_world, name):
    """Over the list of every receipt and the whole body of every accepted order reply, read recursively, no key is a hidden field
    and no string is a hidden event. The receipt's own key cycle, the public clock that predates the step, has the name of a hidden
    field, so the test reads the parts that the step adds and not the whole line."""
    replies = 0
    for asset, config in configs(world, tiny_world, name):
        episodes = await pair_space(asset, name, config)
        assert_development(asset, episodes)
        for answer in answers_of(episodes):
            parts = [receipt_of(answer)["open_work_orders"]] + ([body_of(answer)] if answer.stored_reply is not None else [])
            for part in parts:
                keys, strings = keys_and_strings(part)
                assert not keys & HIDDEN and not strings & set(rig_env.HIDDEN_EVENTS), answer.tool
            replies += answer.stored_reply is not None
    assert replies


# ----- noninterference -----

def varying_pair(asset, config):
    """The first component in component order that is healthy in one development start and faulty in another, and the component
    after it, so that an order on the first is unnecessary from some starts and necessary from others."""
    development, _ = asset.starts(config)
    components = list(config.components)
    varying = next((c for i, c in enumerate(components) if len({start[i] == config.healthy[c] for start in development}) == 2), None)
    assert varying is not None, f"no component of {config.asset_id} is healthy in one development start and faulty in another"
    return varying, components[(components.index(varying) + 1) % len(components)]


@pytest.mark.parametrize("name", CLOCKED)
async def test_noninterference_the_order_replies_and_the_lists_are_equal_from_every_development_start(world, tiny_world, name):
    """One script from every development start: the order replies are equal, the nested document among their keys, the last list
    of every cycle that two episodes both reach is equal, and at least two episodes reach the close of both orders. An episode that
    a failure, a public event, ended before an order took another sequence of actions, so the comparison runs over the episodes in
    which every order of the script was accepted, at least two of them, and every episode left out holds the end notice in an
    answer at or before its first order that was not accepted."""
    for asset, config in configs(world, tiny_world, name):
        widened = asset.widened(config)
        pair = varying_pair(asset, widened)
        episodes = [await play(asset, widened, seed, [pair]) for seed in combination_seeds(RecordedRigEnv(*asset.world, widened))]
        assert_development(asset, episodes)
        assert {episode.start for episode in episodes} == asset.starts(widened)[0]
        played = [episode for episode in episodes if len(accepted(episode)) == len(pair)]
        assert len(played) >= 2
        for episode in episodes:
            if len(accepted(episode)) != len(pair):
                first = next(i for i, a in enumerate(episode.answers) if a.kind == "order" and a.stored_reply is None)
                assert any(ended_in(a) for a in episode.answers[:first + 1]), episode.start
        assert len({json.dumps(accepted(episode), sort_keys=True) for episode in played}) == 1
        ids = [body["wonum"] for body in accepted(played[0])]
        by_cycle = {}
        for episode in played:
            last = {}
            for answer in episode.answers:
                receipt = receipt_of(answer)
                last[receipt["cycle"]] = json.dumps(receipt["open_work_orders"], sort_keys=True)
            for cycle, rows in last.items():
                by_cycle.setdefault(cycle, set()).add(rows)
        assert not {cycle: rows for cycle, rows in by_cycle.items() if len(rows) > 1}
        assert len([episode for episode in played if set(ids) <= set(closes(episode.answers))]) >= 2


# ----- conservation -----

@pytest.mark.parametrize("name", CLOCKED)
async def test_conservation_each_list_is_the_previous_one_with_the_created_orders_and_without_the_closed_ones(world, tiny_world, name):
    """For consecutive answers, the step without a call among them, open(k) = (open(k-1) + created(k)) - closed(k), every closed id is
    in open(k-1) + created(k), and created(k), read from the creation events of the public log, holds the id of an accepted reply."""
    checked = 0
    for asset, config in configs(world, tiny_world, name):
        episodes = await pair_space(asset, name, config)
        assert_development(asset, episodes)
        for episode in episodes:
            previous = set()
            for answer in episode.answers:
                current = {row["id"] for row in receipt_of(answer)["open_work_orders"]}
                created = {e["id"] for e in answer.events if e["event"] == CREATED_EVENT}
                closed = set(closes([answer]))
                assert answer.stored_reply is None or body_of(answer)["wonum"] in created
                assert closed <= previous | created and current == (previous | created) - closed, answer.tool
                previous = current
                checked += bool(created or closed)
    assert checked


@pytest.mark.parametrize("name", CLOCKED)
async def test_conservation_every_close_of_the_public_log_is_the_notice_of_exactly_one_answer_holds_on_base(world, tiny_world, name):
    logged = 0
    for asset, config in configs(world, tiny_world, name):
        episodes = await pair_space(asset, name, config)
        assert_development(asset, episodes)
        for episode in episodes:
            closed = [e["id"] for a in episode.answers for e in a.events if e["event"] == CLOSED_EVENT]
            noticed = closes(episode.answers)
            assert sorted(closed) == sorted(noticed) and len(set(noticed)) == len(noticed)
            logged += len(closed)
    assert logged


# ----- bound -----

@pytest.mark.parametrize("name", CLOCKED)
async def test_bound_every_list_holds_at_most_one_order_per_component(world, tiny_world, name):
    """Over the pair space and an episode that orders every component, waits for the closes and orders every component again, no
    list holds more rows than the configuration has components."""
    for asset, config in configs(world, tiny_world, name):
        widened = asset.widened(config)
        twice = await play(asset, widened, first_seed(asset, widened), [widened.components, widened.components])
        episodes = [*await pair_space(asset, name, config), twice]
        assert_development(asset, episodes)
        longest = max(len(receipt_of(answer)["open_work_orders"]) for answer in answers_of(episodes))
        assert 0 < longest <= len(widened.components)


# ----- the briefing -----

def question(asset, config, CausalDiagnosis_mcp, level):
    """The briefing of the configuration with or without the diagnostics server at a level, on the public profile of the engine
    of the rows at a development start, with the short noun of the asset and the task tools the configuration lists."""
    configured = asset.widened(dataclasses.replace(config, diagnostics_server=CausalDiagnosis_mcp, guidance_level=level))
    engine = RecordedRigEnv(*asset.world, configured)
    engine.reset(first_seed(asset, configured))
    assert tuple(engine.initial) in asset.starts(configured)[0]
    profile = engine.public_profile()
    return briefing(profile, configured, engine.readings_loop()), asset_text(profile)["short_noun"], layer_contract.tools_for(TASK_SERVER, configured)


def with_the_wait(config):
    """The configuration with the switch of the two time tools on: a row without a clock that lists the wait."""
    return type(config).from_json(dataclasses.replace(config, time_tools=True).to_json())


@pytest.mark.parametrize("name", CLOCKED)
def test_briefing_the_sentences_stand_at_levels_2_and_3_on_a_preset_whose_row_has_a_clock(world, tiny_world, name):
    waits = 0
    for asset, config in configs(world, tiny_world, name):
        for CausalDiagnosis_mcp, level in itertools.product((False, True), (2, 3)):
            text, noun, listed = question(asset, config, CausalDiagnosis_mcp, level)
            *first, wait = sentences(noun)
            assert [text.count(s) for s in (*first, RECEIPT_SENTENCE)] == [1] * (len(first) + 1)
            assert text.count(wait) == ("wait_for_notification" in listed)
            waits += "wait_for_notification" in listed
    assert waits


@pytest.mark.parametrize("name", PRESETS)
def test_briefing_no_added_sentence_on_a_row_without_a_clock_or_at_level_1_holds_on_base(world, tiny_world, name):
    """At level 1 of every preset, and at every level of a preset whose row has no clock, with and without the time tools, the
    briefing holds no sentence of the step; where the wait is not listed it holds no sentence on the wait."""
    for asset, config in configs(world, tiny_world, name):
        variants = [config] if config.has_clock() else [config, with_the_wait(config)]
        for variant, CausalDiagnosis_mcp, level in itertools.product(variants, (False, True), (1, 2, 3)):
            text, noun, listed = question(asset, variant, CausalDiagnosis_mcp, level)
            *first, wait = sentences(noun)
            if level == 1 or not variant.has_clock():
                assert not [s for s in (*first, wait, RECEIPT_SENTENCE) if s in text]
            if "wait_for_notification" not in listed:
                assert wait not in text


@pytest.mark.parametrize("name", PRESETS)
def test_briefing_rows_a_row_has_a_clock_exactly_when_its_configuration_has_one_holds_on_base(world, tiny_world, name):
    for asset, config in configs(world, tiny_world, name):
        for variant in ([config] if config.has_clock() else [config, with_the_wait(config)]):
            assert ROWS[layer_contract.row_of(variant)].clock == variant.has_clock()


# ----- the channels agree -----

@pytest.mark.parametrize("name", CLOCKED)
async def test_channel_the_accepted_reply_is_the_stored_document_with_its_status_and_its_expected_close(world, tiny_world, name):
    """The nested work_order of an accepted reply is the work_order of get_workorder right after the answer, its status that of the
    document, its keys those of the reply model and the two added ones, and its message states the id, the status and the close of
    the order's row in the list of the same answer."""
    keys, replies = set(WorkOrderMutationResult.model_fields) | ADDED_KEYS, 0
    for asset, config in configs(world, tiny_world, name):
        episodes = await pair_space(asset, name, config)
        assert_development(asset, episodes)
        for answer in answers_of(episodes):
            if answer.stored_reply is None:
                continue
            body, receipt = body_of(answer), receipt_of(answer)
            stored = answer.stored_reply["work_order"]
            row = next(r for r in receipt["open_work_orders"] if r["id"] == body["wonum"])
            assert set(body) == keys and body["work_order"] == stored and body["status"] == stored["status"]
            assert (body["operation_status"], body["expected_close_t"]) == ("accepted", row["expected_close_t"])
            assert body["message"] == ACCEPTED_MESSAGE.format(id=body["wonum"], status=body["status"], close=row["expected_close_t"])
            replies += 1
    assert replies


@pytest.mark.parametrize("name", CLOCKED)
async def test_channel_an_order_in_the_step_that_ends_the_episode_is_accepted_with_its_expected_close(world, tiny_world, name):
    """The reply of an order whose own step ends the episode, by the step cap or by the horizon, states accepted and the expected
    close of the order's row in the list of the same answer."""
    for asset, config in configs(world, tiny_world, name):
        last = await ending(asset, name, config)
        assert last is not None, f"no development start of {config.asset_id} reaches an order in the step that ends the episode"
        assert_development(asset, [last])
        answer = order_that_ends(last)
        body, receipt = body_of(answer), receipt_of(answer)
        row = next(r for r in receipt["open_work_orders"] if r["id"] == body["wonum"])
        assert (body["operation_status"], body["expected_close_t"]) == ("accepted", row["expected_close_t"])
        assert body["message"] == ACCEPTED_MESSAGE.format(id=body["wonum"], status=body["status"], close=row["expected_close_t"])


@pytest.mark.parametrize("name", CLOCKED)
async def test_channel_the_stored_status_of_every_listed_order_is_the_document_status_of_its_status_word(world, tiny_world, name):
    """Every listed order whose document exists is stored with the value of DOCUMENT_STATUS at its status word, and over the pair
    space both words occur where a repair takes cycles, the open word alone where none does."""
    from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.work_order_progress import DOCUMENT_STATUS

    for asset, config in configs(world, tiny_world, name):
        episodes = await pair_space(asset, name, config)
        assert_development(asset, episodes)
        seen = set()
        for answer in answers_of(episodes):
            for row in receipt_of(answer)["open_work_orders"]:
                document = answer.documents.get(row["id"])
                if document is not None:
                    assert document["status"] == DOCUMENT_STATUS[row["status"]], row
                    seen.add(row["status"])
        repairs_take_cycles = any(config.durations["repair_downtime"].values())
        assert seen == set(DOCUMENT_STATUS) if repairs_take_cycles else len(seen) == 1 and seen < set(DOCUMENT_STATUS)


@pytest.mark.parametrize("name", CLOCKED)
def test_channel_briefing_the_receipt_sentence_states_the_document_status_of_each_status_word(world, tiny_world, name):
    from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.work_order_progress import DOCUMENT_STATUS

    (open_word, open_status), (repair_word, repair_status) = DOCUMENT_STATUS.items()
    phrase = f"{open_word} before the technician arrives and {repair_word} during the repair, which the wo server shows as {open_status} and {repair_status}."
    for asset, config in configs(world, tiny_world, name):
        for level in (2, 3):
            assert phrase in question(asset, config, False, level)[0]


@pytest.mark.parametrize("name", CLOCKED)
async def test_channel_finish_the_stored_finish_of_every_listed_order_is_its_expected_close(world, tiny_world, name):
    """The stored schedfinish of every listed order whose document exists is the time of its expected_close_t, and status_date of
    an order moves only when its status does."""
    checked = 0
    for asset, config in configs(world, tiny_world, name):
        episodes = await pair_space(asset, name, config)
        assert_development(asset, episodes)
        for episode in episodes:
            dated = {}
            for answer in episode.answers:
                for row in receipt_of(answer)["open_work_orders"]:
                    document = answer.documents.get(row["id"])
                    if document is not None:
                        assert stored_at(document, "schedfinish") == episode.timeline.utc(row["expected_close_t"]), row
                        checked += 1
                for wonum, document in answer.documents.items():
                    status, date = dated.get(wonum, (None, None))
                    assert status != document["status"] or document["status_date"] == date, wonum
                    dated[wonum] = (document["status"], document["status_date"])
    assert checked


async def test_channel_finish_an_order_that_a_later_order_rescheduled_is_stored_with_its_new_close(world, tiny_world):
    """Over the pair spaces of every preset whose row has a clock, at least one order moves its expected close after its creation,
    and every such order is stored with the time of its new close."""
    rescheduled = 0
    for name in CLOCKED:
        for asset, config in configs(world, tiny_world, name):
            for episode in await pair_space(asset, name, config):
                created_close = {}
                for answer in episode.answers:
                    for row in receipt_of(answer)["open_work_orders"]:
                        close = created_close.setdefault(row["id"], row["expected_close_t"])
                        if row["expected_close_t"] != close and row["id"] in answer.documents:
                            assert stored_at(answer.documents[row["id"]], "schedfinish") == episode.timeline.utc(row["expected_close_t"])
                            rescheduled += 1
    assert rescheduled


async def _without_the_repair(self, engine):
    return None


def differing_fields(left, right):
    """The fields in which two exports of the same episode differ, over documents of the same ids in the same order."""
    assert left.keys() == right.keys()
    fields = set()
    for name in left:
        assert [d["_id"] for d in left[name]] == [d["_id"] for d in right[name]]
        for a, b in zip(left[name], right[name]):
            assert a.keys() == b.keys()
            fields |= {key for key in a if a[key] != b[key]}
    return fields


@pytest.mark.parametrize("name", CLOCKED)
async def test_channel_finish_without_the_repair_the_documents_differ_in_schedfinish_alone(world, tiny_world, name, monkeypatch):
    """Over the pair space, the documents of an episode whose producers skip the repair of the finish differ from the documents
    of the same episode in schedfinish alone."""
    for asset, config in configs(world, tiny_world, name):
        widened = asset.widened(config)
        seed = first_seed(asset, widened)
        for pair, gap in itertools.product(itertools.permutations(widened.components, 2), gaps(widened)):
            repaired = await play(asset, widened, seed, [pair], gap, export=True)
            monkeypatch.setattr(Producer, "repair_finishes", _without_the_repair)
            unrepaired = await play(asset, widened, seed, [pair], gap, export=True)
            monkeypatch.undo()
            assert_development(asset, [repaired, unrepaired])
            assert all(isinstance(receipt_of(answer)["open_work_orders"], list) for answer in repaired.answers)
            assert differing_fields(repaired.exported, unrepaired.exported) <= {"schedfinish"}


@pytest.mark.parametrize("name", PRESETS)
async def test_channel_finish_a_second_and_a_resumed_synchronization_write_nothing_holds_on_base(world, tiny_world, name):
    answered = 0
    for asset, config in configs(world, tiny_world, name):
        episodes = await pair_space(asset, name, config)
        assert_development(asset, episodes)
        assert all(answer.resynced for answer in answers_of(episodes))
        answered += len(answers_of(episodes))
    assert answered


# ----- the board reads the list -----

def agent(asset_id):
    """The surface of the CausalDiagnosis agent on the AssetOpsBench rows, as the driver builds it, and a board over it."""
    surface = run_episodes.causal_surface(asset_id, MEMORY_STORE)
    return surface, Board(evidence_form=surface.evidence_form, reads_take_time=surface.reads_take_time, noun=surface.noun)


def read(surface, board, answer, text):
    """One answer as the controller of the agent reads it (controller.py, _act, _read_answer and the steps of the profile and the
    order): the call noted, the text parsed, the step noted, the status and the notifications read, then the profile or the order."""
    if answer.kind == NO_CALL_ACTION:
        data = surface.parse(NO_CALL_ACTION, NO_CALL_ACTION, text, board)
    else:
        board.note_call(answer.kind, answer.fields)
        data = surface.parse(answer.kind, answer.tool, text, board, **answer.fields)
        board.note_step(answer.kind, data)
    board.update_status(data)
    board.add_notifications(data.get("notifications"))
    if "refused" not in data and answer.kind == "profile":
        board.set_profile(data["result"])
    if "refused" not in data and answer.kind == "order":
        board.add_order(data["result"], answer.fields["prediction_id"])


def without_the_list(text):
    head, line = text.rsplit("\n", 1)
    receipt = json.loads(line)
    receipt.pop("open_work_orders", None)
    return f"{head}\n{json.dumps(receipt, separators=(',', ':'), ensure_ascii=False)}"


def orders_of(board):
    return {wonum: (order["status"], order["expected_close_t"]) for wonum, order in board.orders.items()}


@pytest.mark.parametrize("name", CLOCKED)
async def test_board_the_board_that_reads_the_list_holds_the_orders_of_the_board_that_estimates(world, tiny_world, name):
    """Two boards read the same answers, the second with the list removed from every receipt, so that it estimates the closes as
    on the tree before the change. From the first answer on, the first board's status holds the list and the second's never does,
    some list holds an order, and after every answer both boards hold the same orders with the same status and the same close."""
    for asset, config in configs(world, tiny_world, name):
        episodes = await pair_space(asset, name, config)
        assert_development(asset, episodes)
        for episode in episodes:
            reading, estimating = agent(config.asset_id), agent(config.asset_id)
            for answer in episode.answers:
                read(*reading, answer, answer.text)
                read(*estimating, answer, without_the_list(answer.text))
                assert "open_work_orders" in reading[1].status and "open_work_orders" not in estimating[1].status
                assert orders_of(reading[1]) == orders_of(estimating[1]), (answer.tool, orders_of(reading[1]), orders_of(estimating[1]))
            assert any(receipt_of(answer)["open_work_orders"] for answer in episode.answers)
