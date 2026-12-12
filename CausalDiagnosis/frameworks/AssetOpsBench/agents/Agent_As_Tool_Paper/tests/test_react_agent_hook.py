"""The one method that runs a ReActXen sub-agent or step agent of a run (Runtime.run_react_agent): every agent gets the hook
of the runtime as its stop_when, on every run. For an agent whose spec declares no step limit of its own
(sub_agent_registry.NO_STEP_CAP) the hook charges its ReAct steps, with a count that holds for every round of the engine, and
every other agent is charged nothing; at a call before a step the hook hands the agent the answers of the no_call steps taken
since, and it answers what Runtime.episode_ended answers. Both groups are read from the registry. The engine is played by a
stand-in of its step protocol: stop_when before every step and once after each round, and the step counter set back to 1 at
the start of each round; the real engine, with scripted replies, shows where a delivered answer reaches the next request."""
import itertools
import random

from CausalDiagnosis.agents.utils import idle_hook
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Agent_As_Tool_Paper import agent_builders, react_tool_adapter, sub_agent_registry, sub_agent_runtime
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Agent_As_Tool_Paper.tests.scripted_endpoint import REVIEW_OK, ScriptedEndpoint, finish, step
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Agent_As_Tool_Paper.text_completion_route import CompletionRoute, activated

STEP_KINDS = (True, False)  # whether a step makes a counted call
SPECS = [spec for specs in sub_agent_registry.SURFACES.values() for spec in specs if spec.kind == "react"]
UNCAPPED = [spec for spec in SPECS if spec.max_steps == sub_agent_registry.NO_STEP_CAP]  # the agents without a step limit of their own
CAPPED = [spec for spec in SPECS if spec.max_steps != sub_agent_registry.NO_STEP_CAP]


class Route:
    stop_reason = None

    def stop(self, reason):
        self.stop_reason = self.stop_reason or reason

    def stopped(self):
        return self.stop_reason is not None


class Engine:
    """A stand-in of the step protocol of a ReActXen agent over its rounds, each a list of steps, each step whether it makes a
    counted call."""

    def __init__(self, stop_when, runtime, rounds):
        self.stop_when, self.runtime, self.rounds = stop_when, runtime, rounds
        self.step_n, self.charged_at_return, self.per_round_info, self.scratchpad = 1, None, [], ""

    def run(self):
        for steps in self.rounds:
            self.step_n = 1
            for counted in steps:
                if self.stop_when():
                    return None
                if counted:
                    self.runtime.trajectory.append({"response": "answered", "server": "iot"})
                self.step_n += 1
            self.per_round_info.append({})
            self.stop_when()
        self.charged_at_return = self.runtime._no_calls
        return "returned"


def _runtime():
    entries = []
    runtime = sub_agent_runtime.Runtime(Route(), None, {"iot": []}, None, None, on_idle=lambda: entries.append(1) and False)
    return runtime, entries


def _round_plans(most_rounds=3, most_steps=2):
    """Every plan of one to most_rounds rounds whose rounds hold up to most_steps steps of either kind."""
    rounds = [list(steps) for length in range(most_steps + 1) for steps in itertools.product(STEP_KINDS, repeat=length)]
    return [list(plan) for count in range(1, most_rounds + 1) for plan in itertools.product(rounds, repeat=count)]


def _run(spec, rounds):
    runtime, entries = _runtime()
    built = {}

    def build(stop_when):
        built["agent"] = Engine(stop_when, runtime, rounds)
        return built["agent"]

    agent, result = runtime.run_react_agent(spec, build)
    assert agent is built["agent"]
    return runtime, entries, agent, result


def test_the_registry_holds_agents_with_and_without_a_step_limit_of_their_own():
    assert UNCAPPED and CAPPED  # so that no test below runs over an empty group


def test_the_charge_takes_one_no_call_step_for_each_step_without_a_counted_call_in_every_round():
    for spec in UNCAPPED:
        for rounds in _round_plans():
            _, entries, _, result = _run(spec, rounds)
            assert result == "returned"
            assert len(entries) == sum(not counted for steps in rounds for counted in steps), (spec.name, rounds)


def test_close_after_a_normal_return_charges_nothing_in_every_round():
    """The call after the last round charged the last step, so the close behind the run and a second close charge nothing."""
    for spec in UNCAPPED:
        for rounds in _round_plans():
            _, entries, agent, _ = _run(spec, rounds)
            assert len(entries) == agent.charged_at_return, (spec.name, rounds)
            agent.stop_when.close()
            assert len(entries) == agent.charged_at_return, (spec.name, rounds)


def test_the_stand_in_sees_at_every_round_what_the_engine_shows_its_stop_when():
    """The real engine over two rounds, the first ended by its step limit and the second by a Finish after the reflection between
    them: each call of stop_when sees a pair of the step counter and the number of completed rounds, and the stand-in, given the
    same steps, sees the same pairs, so that the protocol it plays is the engine's."""
    schema = {"properties": {"site_name": {"type": "string"}}, "required": ["site_name"]}
    tool = react_tool_adapter.mcp_tool("history", "Return the telemetry of a site.", schema, lambda arguments: "no rows")
    spec = sub_agent_registry.SubAgentSpec("IoTAgent", "", "", ("iot",), max_steps=2)
    script = [*step("I need the history.", "history", "site_name=MAIN"), *step("I need it again.", "history", "site_name=AUX"),
              "I should finish once I have the history.", *finish("The history holds no rows"), REVIEW_OK]
    seen, agents = [], []

    def stop_when():
        seen.append((agents[0].step_n, len(agents[0].per_round_info)))
        return False

    with ScriptedEndpoint(script) as ep, activated(CompletionRoute(ep.base_url, "local", "granite-stand-in")):
        agents.append(agent_builders.build_sub_agent(spec, "read the history of MAIN", [tool], "granite-stand-in", "", stop_when=stop_when))
        agents[0].num_reflect_iteration = 2
        agents[0].run()
    assert len(agents[0].per_round_info) == 2 and agents[0].answer
    engine_seen, seen[:] = list(seen), []
    agents[0] = Engine(stop_when, _runtime()[0], [[False] * spec.max_steps, [False]])
    agents[0].run()
    assert seen == engine_seen


def test_an_agent_with_a_step_limit_of_its_own_reads_episode_ended_and_is_charged_nothing_in_every_round():
    """With an empty inbox the hook of an agent with a step limit of its own answers what episode_ended answers, call by call,
    sends no no_call step and leaves the scratchpad as it is."""
    for spec in CAPPED:
        for rounds in _round_plans(most_rounds=2):
            runtime, entries, agent, result = _run(spec, rounds)
            assert result == "returned" and entries == [], (spec.name, rounds)
            answers = []
            runtime.episode_ended = lambda: answers.append(len(answers) % 2 == 1) or answers[-1]
            assert [agent.stop_when() for _ in range(4)] == answers == [False, True, False, True], (spec.name, rounds)
            assert entries == [] and agent.scratchpad == "", (spec.name, rounds)


class EngineError(Exception):
    pass


class RaisingEngine(Engine):
    """The stand-in engine with one exit: it returns, or raises after `after` completed steps without a counted call, either
    inside the next step (before the step counter moves) or between the end of that step and the next call of stop_when, with
    an exception of the engine or with RunStopped once the route stopped."""

    def __init__(self, stop_when, runtime, after, exit):
        super().__init__(stop_when, runtime, [[False] * (after + 1)])
        self.after, self.exit = after, exit

    def run(self):
        self.step_n = 1
        for done in range(self.after + 1):
            if self.stop_when():
                return None
            if done == self.after and self.exit == "inside a step":
                raise EngineError("inside a step")
            self.step_n += 1
            if done == self.after - 1 and self.exit == "between two steps":
                raise EngineError("between two steps")
            if done == self.after - 1 and self.exit == "the episode ended":
                self.runtime.route.stop("episode_over")
                raise sub_agent_runtime.RunStopped("episode_over")
        self.stop_when()
        return "returned"


def _exit(spec, exit, after=2):
    runtime, entries = _runtime()
    agents = []

    def build(stop_when):
        agents.append(RaisingEngine(stop_when, runtime, after, exit))
        return agents[0]

    try:
        runtime.run_react_agent(spec, build)
        raised = None
    except (EngineError, sub_agent_runtime.RunStopped) as exc:
        raised = exc
    return entries, raised


def test_when_the_run_raises_between_two_steps_close_charges_the_step_the_agent_completed():
    for spec in UNCAPPED:
        entries, raised = _exit(spec, "between two steps")
        assert isinstance(raised, EngineError)
        assert len(entries) == 2, spec.name  # the step before it, charged at the next call, and the step completed before the error


def test_when_the_run_raises_inside_a_step_or_ends_the_episode_or_returns_close_charges_nothing():
    """The step that raised did not move the counter, a stopped route charges nothing, and a returned run was charged at the call
    after its round."""
    for spec in UNCAPPED:
        entries, raised = _exit(spec, "inside a step")
        assert isinstance(raised, EngineError) and len(entries) == 2, spec.name  # the two completed steps, charged before the step that raised
        entries, raised = _exit(spec, "the episode ended")
        assert isinstance(raised, sub_agent_runtime.RunStopped) and len(entries) == 1, spec.name  # the step completed after it is not charged
        entries, raised = _exit(spec, "returns")
        assert raised is None and len(entries) == 3, spec.name


def test_when_the_run_raises_and_the_no_call_entry_raises_inside_close_the_entry_leaves_with_the_first_as_its_context():
    def entry():
        raise RuntimeError("the no_call entry")

    for spec in UNCAPPED:
        runtime, _ = _runtime()
        runtime.on_idle = entry
        try:
            runtime.run_react_agent(spec, lambda stop_when: RaisingEngine(stop_when, runtime, 1, "between two steps"))
        except RuntimeError as exc:
            assert str(exc) == "the no_call entry" and isinstance(exc.__context__, EngineError)
        else:
            raise AssertionError("the exception of the no_call entry did not leave close")


# ----- the delivery: the answers of the no_call steps reach the agent that takes the next step -----

def _delivering(answers):
    """The driver's no_call entry as the hook binds it: each no_call step delivers the next of the numbered answers, the
    answer of a no_call step on a row with a clock, and answers that the episode goes on."""
    count = itertools.count()

    def entry():
        n = next(count)
        answers.append(f'{{"no_call": true, "time": {n}}}\n{{"price":0,"steps_left":{100 - n},"cycle":{n},"notifications":[]}}')
        idle_hook.deliver(answers[-1])
        return False
    return entry


def _line(answer):
    return " " + react_tool_adapter.one_line(answer)


class Watched(Engine):
    """The stand-in engine that records each call of stop_when: whether it stands before a step or after a round, whether the
    run had stopped by then, and what the call appended to the scratchpad."""

    def run(self):
        self.calls = []
        for steps in self.rounds:
            self.step_n = 1
            for counted in steps:
                if self._ask("before a step"):
                    return None
                if counted:
                    self.runtime.trajectory.append({"response": "answered", "server": "iot"})
                self.step_n += 1
            self.per_round_info.append({})
            self._ask("after a round")
        return "returned"

    def _ask(self, where):
        before = len(self.scratchpad)
        stop = self.stop_when()
        self.calls.append((where, stop, self.scratchpad[before:]))
        return stop


def test_an_answer_is_appended_once_at_a_call_before_a_step_to_one_scratchpad_in_the_order_of_delivery():
    """Over seeded random plans of one to three rounds for two agents run one after the other, each with or without a step limit
    of its own, with answers delivered before the first agent and by every charge: an answer is appended only at a call that
    stands before a step and while the run goes on, exactly once, to exactly one scratchpad, in the order of delivery; an answer
    delivered at the call after a round, or after the end, is appended to no agent that stopped and stays in the inbox for the
    next agent that takes a step."""
    plans = _round_plans()
    for seed in range(300):
        rng = random.Random(seed)
        runtime, _ = _runtime()
        runtime.on_idle, delivered, agents = idle_hook.no_call, [], []
        entry = _delivering(delivered)
        ends_at = rng.choice([None, rng.randrange(1, 6)])  # the no_call step whose answer ends the episode, or none

        def ending():
            entry()
            return len(delivered) == ends_at

        with idle_hook.bound(ending):
            for _ in range(rng.randrange(3)):
                idle_hook.deliver(f"answer before the run {len(delivered)}")
                delivered.append(f"answer before the run {len(delivered)}")
            for spec in (rng.choice(UNCAPPED), rng.choice(SPECS)):
                runtime.run_react_agent(spec, lambda stop_when: agents.append(Watched(stop_when, runtime, rng.choice(plans))) or agents[-1])
            left = idle_hook.take()
        appended = [text for agent in agents for _where, _stop, text in agent.calls]
        assert all(where == "before a step" and not stop for agent in agents for where, stop, text in agent.calls if text), seed
        assert "".join(appended) + "".join(_line(a) for a in left) == "".join(_line(a) for a in delivered), seed


def test_a_supervisor_reads_the_answers_of_the_no_call_steps_before_its_next_step_and_none_after_its_round():
    """The supervisor's stop_when charges its step whose subtree took no step of the step cap and appends that answer, and an
    answer left by a sub-agent's last step, to the end of its scratchpad before its next step; the answer of the charge at the
    call after its round stays in the inbox."""
    delivered = []
    runtime, _ = _runtime()
    runtime.on_idle = idle_hook.no_call
    runtime.supervisor = supervisor = type("Supervisor", (), {"step_n": 1, "per_round_info": [], "scratchpad": ""})()
    with idle_hook.bound(_delivering(delivered)):
        assert runtime.supervisor_turn() is False and supervisor.scratchpad == ""  # the first step ends no iteration
        supervisor.step_n = 2  # a step whose subtree made no counted call
        assert runtime.supervisor_turn() is False and supervisor.scratchpad == _line(delivered[0])
        runtime.trajectory.append({"response": "MAIN", "server": "iot"})  # a step that delegated a counted call
        idle_hook.deliver("the answer left by the Finish of a sub-agent")
        supervisor.step_n = 3
        assert runtime.supervisor_turn() is False and len(delivered) == 1
        assert supervisor.scratchpad == _line(delivered[0]) + _line("the answer left by the Finish of a sub-agent")
        supervisor.step_n, supervisor.per_round_info = 4, [{}]  # the call after the round, whose last step made no call
        runtime.supervisor_turn()
        assert len(delivered) == 2 and supervisor.scratchpad.count(react_tool_adapter.one_line(delivered[1])) == 0
        assert idle_hook.take() == [delivered[1]]


HISTORY = {"properties": {"site_name": {"type": "string"}}, "required": ["site_name"]}
UNCAPPED_IOT = sub_agent_registry.SubAgentSpec("IoTAgent", "", "", ("iot",), max_steps=sub_agent_registry.NO_STEP_CAP)
CAPPED_IOT = sub_agent_registry.SubAgentSpec("IoTAgent", "", "", ("iot",), max_steps=6)


def _engine_run(runtime, spec, request, tool):
    return runtime.run_react_agent(spec, lambda stop_when: agent_builders.build_sub_agent(spec, request, [tool], "granite-stand-in", "", stop_when=stop_when))[0]


def test_the_real_engine_reads_a_delivered_answer_on_the_observation_of_the_charged_step_in_its_next_request():
    """The real engine with scripted replies: a step of an agent without a step limit of its own makes no counted call, so the
    call of stop_when before the next step charges it, and the answer of that no_call step stands, on one line after one space,
    at the end of the observation of that step in the next request, once. The charge of the Finish, at the call after the round,
    leaves its answer in the inbox."""
    tool = react_tool_adapter.mcp_tool("history", "Return the telemetry of a site.", HISTORY, lambda arguments: "no rows")
    script = [*step("I need the history.", "history", "site_name=MAIN"), *finish("The history holds no rows"), REVIEW_OK]
    runtime, _ = _runtime()
    runtime.on_idle, delivered = idle_hook.no_call, []
    with ScriptedEndpoint(script) as ep, activated(CompletionRoute(ep.base_url, "local", "granite-stand-in")), idle_hook.bound(_delivering(delivered)):
        agent = _engine_run(runtime, UNCAPPED_IOT, "read the history of MAIN", tool)
        left = idle_hook.take()
    assert len(delivered) == 2 and left == [delivered[1]]
    read = f"\nObservation 1: no rows{_line(delivered[0])}\nThought 2:"  # the observation of step 1, then the next step
    assert agent.scratchpad.count(_line(delivered[0])) == 1 and read in agent.scratchpad, agent.scratchpad
    request = next((b["prompt"] for b in ep.completions() if read in b["prompt"]), None)  # the first request after the delivery
    assert request is not None and request.count(_line(delivered[0])) == 1, [b["prompt"][-400:] for b in ep.completions()]
    assert agent.scratchpad.count(react_tool_adapter.one_line(delivered[1])) == 0


def test_the_answer_of_the_last_step_of_an_agent_that_stopped_reaches_the_next_agent_once():
    """The two exits of the loop the reference designs reach most, the Finish and the engine's early stop for a repeated action,
    each with a last step that made no counted call: the scratchpad of the agent that stopped holds no line of the answer of that
    step's no_call step, and the first request of the next agent, an agent with a step limit of its own, holds it once, at the
    head of its scratchpad."""
    tool = react_tool_adapter.mcp_tool("history", "Return the telemetry of a site.", HISTORY, lambda arguments: "no rows")
    repeated = [part for _ in range(4) for part in step("I check the history again.", "history", "site_name=MAIN")]
    for exit, first in (("finish", finish("The history holds no rows")), ("early stop", repeated)):
        script = [*first, REVIEW_OK, *finish("The sites are MAIN"), REVIEW_OK]
        runtime, _ = _runtime()
        runtime.on_idle, delivered = idle_hook.no_call, []
        with ScriptedEndpoint(script) as ep, activated(CompletionRoute(ep.base_url, "local", "granite-stand-in")), idle_hook.bound(_delivering(delivered)):
            stopped = _engine_run(runtime, UNCAPPED_IOT, "read the history of MAIN", tool)
            last = delivered[-1]
            following = _engine_run(runtime, CAPPED_IOT, "list the sites", tool)
        if exit == "early stop":
            assert stopped.json_log[-1]["state"] == "Early stop due to repeated actions.", stopped.json_log[-1]
        assert stopped.scratchpad.count(react_tool_adapter.one_line(last)) == 0, exit
        head = _line(last) + "\nThought 1:"
        assert following.scratchpad.startswith(head) and following.scratchpad.count(_line(last)) == 1, (exit, following.scratchpad)
        request = next((b["prompt"] for b in ep.completions() if "list the sites" in b["prompt"] and head in b["prompt"]), None)
        assert request is not None and request.count(_line(last)) == 1, (exit, [b["prompt"][-400:] for b in ep.completions()])
