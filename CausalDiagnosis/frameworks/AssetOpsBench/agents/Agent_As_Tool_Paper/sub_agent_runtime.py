from __future__ import annotations
import asyncio
import json
import time
import concurrent.futures
from CausalDiagnosis.utils import model_request_retry as retry
from CausalDiagnosis.utils.model_request_retry import DeadlineReached
from CausalDiagnosis.agents.utils.mcp_sessions import SESSIONS
from CausalDiagnosis.experiments.episode_runners.servers_of_a_run import action_servers
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Agent_As_Tool_Paper import text_completion_route as completion, agent_builders, react_tool_adapter, sub_agent_registry
from CausalDiagnosis.frameworks.AssetOpsBench.agents.Agent_As_Tool_Paper.text_completion_route import RunStopped
from CausalDiagnosis.frameworks.AssetOpsBench.agents.ReActXen.agents.react.agents import STOPPED_REVIEW
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.metering_receipts import ended, split_receipt
from CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.aob_tool_contract import ORDER_WORK_TYPE, child_asset
from CausalDiagnosis.datasets.dataset_loader.profile_registry import get_profile


def episode_over(tool, text, is_error):
    """Whether a tool's answer shows that the environment ended the episode, read by CausalDiagnosis.frameworks.AssetOpsBench.tool_servers.metering_receipts as the controller of the
    CausalDiagnosis agent reads it: the refusal after the end, an accepted finish, or the receipt line of the priced rows with
    no step left or the end event among its notifications."""
    body, receipt = split_receipt(text)
    return ended(tool, body, receipt, is_error)


def request_settings(temperature=None, servers=()):
    """What a run folder records of the requests of a port, the same for both ports, since they share the route and the
    runtime: the block decoding, what the completion route sends, and the block transport, how its client and the tool
    sessions carry a request. temperature is None for the paper's value, or the temperature of a sampling run, and servers
    are those of the run, whose requests carry the paper's max_tokens with the CausalDiagnosis MCP as without it
    (sub_agent_registry.RunLimits.recorded)."""
    paper = completion.PAPER_DECODING
    recorded = sub_agent_registry.limits_of(servers).recorded(temperature)["decoding"]
    return {"decoding": {"route": "/v1/completions", "max_tokens": recorded["max_tokens"], "min_tokens": paper["min_tokens"],
                         "temperature": recorded["temperature"],
                         "stop": {kind: list(stop) for stop, kind in completion.KINDS.items()}, "no_stop_trim": paper["no_stop_trim"],
                         "extra_body": None},
            "transport": {"retries": None, "retry_status": "no answer, " + ", ".join(str(s) for s in completion.RETRY_STATUS),
                          "retry_delay_s": completion.RETRY_DELAY_S, "timeout_s": None, "connect_timeout_s": None,
                          # no client and no session has a time limit of its own: every call is bounded by the row's deadline
                          "deadline": "the wall limit of the row (CausalDiagnosis.utils.model_request_retry.deadline_left)",
                          "sessions": SESSIONS, "tool_timeout_s": None}}


_NO_ROW = object()  # the McpRow of a Runtime before mcp_row first builds it
# On a run whose servers list the CausalDiagnosis MCP every request to the TaskAgent, the agent that records the diagnosis, carries the
# ranking of the MCP at that moment (Runtime.with_ranking): without it the supervisor of Agent-As-Tool never asked the CausalDiagnosisAgent
# for the ranking before a diagnosis, and the step agents of Plan-Execute read only their step, so every diagnosis copied the levels of an
# example and cited evidence that no reading held. The call is one of the MCP, so it is no counted call (Runtime.answered).
TASK_AGENT = "TaskAgent"
# whether a run with the MCP hands the ranking to the TaskAgent and, under Plan-Execute, adds the diagnosis step; off, both ports play
# the requests and the plans of the model as they are
HANDOFF = True
RANKING_TOOL = "rank_root_causes"
RANKING_TOP_K = 3
RANKING_CALLER = "ranking_handoff"  # the agent that the trajectory records for the call, apart from the CausalDiagnosisAgent's own calls
RANKING_REQUEST = "the ranking that a request of the TaskAgent carries"
RANKING_INTRO = ("The CausalDiagnosis MCP ranks the candidate root causes of the readings released so far (rank_root_causes). A diagnosis "
                 "names the levels of a candidate of this ranking and cites the evidence_ids of that candidate.")
DIAGNOSIS_TOOLS = ("submit_diagnosis", "declare_insufficient_evidence")  # the task tools that record a diagnosis or a declaration
# On the same runs every request to the WOAgent carries the orders that the recorded diagnosis calls for (Runtime.with_orders): the
# components it names off their healthy level, the child asset on which an order names each, the site and the work type. Without it
# the WOAgent, which reads only its request, guessed the asset_num, the work type and the source agent, and ordered repairs of
# components that the diagnosis held healthy.
WO_AGENT = "WOAgent"
SUBMIT_TOOL = "submit_diagnosis"
# On the same runs the runtime answers an order that the recorded diagnosis does not call for itself, without a call of the
# environment (Runtime.order_refusal): an order on a component that the diagnosis holds at its healthy level, or a second order on a
# component that has one. The requests alone left both to the model, which ordered such repairs in a third of the episodes whose
# diagnosis was right. The answer is no counted call, as no server answered it.
ORDER_TOOL = "generate_work_order"
ORDER_GUARD = "order_guard"  # the record of an order that the runtime answered (Runtime.order_refusal), apart from the server's answers
# the run's own step of the WOAgent at its end, while a component that the recorded diagnosis names faulty has no accepted order
# (Runtime.order_step): the runs ended after a right diagnosis without every repair it calls for, or with none
ORDER_STEP = ("Order the repairs that the diagnosis recorded in this episode calls for now: one generate_work_order for each component "
              "that the text below names without an order, and no other order. Do not call finish.")
# the server's name of the tool that ends the episode; the runtime holds it while an order is missing until its order step has run
# (Runtime.finish_refusal)
FINISH_TOOL = "finish"
RANKING_TEXT_MAX = 2000  # the characters of an answer that is not the JSON of a ranking, kept as it is


def ranking_text(answer):
    """The part of an answer of rank_root_causes that a request of the TaskAgent carries: the message of the ranking and, for each
    candidate, its rank, its combination, its probability and its evidence_ids, one line each. An answer that holds no such JSON,
    such as an error, is kept as it is, cut at RANKING_TEXT_MAX characters."""
    start = answer.find("{")
    try:
        result = json.loads(answer[start:]) if start >= 0 else None
    except ValueError:
        result = None
    if isinstance(result, dict) and isinstance(result.get("result"), dict):
        result = result["result"]
    if not isinstance(result, dict) or not isinstance(result.get("candidates"), list):
        return answer.strip()[:RANKING_TEXT_MAX]
    lines = [str(result["message"])] if result.get("message") else []
    for candidate in result["candidates"]:
        levels = ", ".join(f"{component} {level}" for component, level in (candidate.get("combination") or {}).items())
        lines.append(f"rank {candidate.get('rank')}: {levels}, probability {float(candidate.get('probability') or 0):.3f}, "
                     f"evidence_ids {json.dumps(candidate.get('evidence_ids') or [])}")
    return "\n".join(lines)



def order_arguments(component, asset_num, site):
    """The arguments of generate_work_order for the repair of one component, as a request of the WOAgent gives them (order_text)."""
    return {"description": f"Repair the {component}", "asset_num": asset_num, "site_id": site, "priority": 2,
            "work_type": ORDER_WORK_TYPE}

class Runtime:
    """What the agents' thread reaches: the MCP sessions on the run's event loop, the route, the records."""

    def __init__(self, route, sessions, definitions, loop, model, example_start=None, on_idle=None, example_asset=None, example_ranked=None):
        self.route, self.sessions, self.definitions, self.loop = route, sessions, definitions, loop
        self.servers = tuple(definitions or ())  # the names of the servers of the run
        self.model = model
        # the driver's no_call entry for an iteration whose subtree made no counted call; it returns whether
        # the environment ended the episode with it, and None runs no such entry
        self.on_idle = on_idle
        self._no_calls = 0  # the no_call steps the run took through on_idle
        self._supervisor_mark = (0, 0)  # mark() at the supervisor's last step
        self.action = action_servers()  # the servers whose calls step the episode, by the rule of the clock (servers_of_a_run)
        self.example_start = example_start  # {component: level} of the registered example start, which the diagnosis example shows
        self.example_asset = example_asset  # the asset of the run, whose site, field and profile the examples of a run with the MCP show
        self.example_ranked = example_ranked  # the development starts nearest the example start, which the ranking example ranks after it
        self.trajectory: list[dict] = []
        self.sub_agents: list[dict] = []
        self.supervisor = None
        self._tools = {}
        self._examples = {}
        self._row = _NO_ROW
        self._order_step_run = False  # whether the run's order step has run, after which finish is never held (finish_refusal)

    def turn(self):
        return self.supervisor.step_n if self.supervisor is not None else None

    def episode_ended(self):
        """Whether the run must stop: the environment ended the episode or the run was cut. A ReActXen agent reads it before
        every step (stop_when), so a sub-agent stops inside the supervisor's call."""
        return self.route.stopped()

    def end_if_stopped(self, agent):
        """Ends the run with the end of the episode when stop_when stopped a step agent or a sub-agent before any of its rounds was
        reviewed, so that it holds STOPPED_REVIEW (ReActXen's agents.py), as a call that ends the episode inside the agent's run
        ends it (call_tool). The caller records the agent first. An agent with a review of its own returns as before, also when
        the episode is over by then."""
        if self.episode_ended() and agent.final_review == STOPPED_REVIEW:
            raise RunStopped(self.route.stop_reason)

    def answered(self):
        """The counted calls of the run: the calls of a server of the environment that it answered, a refusal included. A call
        of a server outside the environment, such as the CausalDiagnosis MCP, is no counted call, as in the controller of the
        causal agent and in the clock (servers_of_a_run.action_servers)."""
        return sum(1 for record in self.trajectory if record["response"] is not None and record["server"] in self.action)

    def mark(self):
        """(counted calls, no_call steps) of the run so far, against which acted_since reads an iteration."""
        return self.answered(), self._no_calls

    def acted_since(self, mark):
        """Whether the run took a step of the episode's step cap since mark: a counted call, or a no_call step that a ReAct step
        of an agent without a step limit of its own took (ReactStepCharge), so that no iteration is charged twice."""
        answered, no_calls = mark
        return self.answered() > answered or self._no_calls > no_calls

    def iteration_end(self, acted):
        """The end of an outer iteration: one without a counted call goes to the driver's no_call entry, which takes the step
        of the row's step cap and plays the thinking it charges; when that ends the episode the run stops."""
        if not acted and self.on_idle is not None:
            self._no_calls += 1
            if self.on_idle():
                self.route.stop("episode_over")

    def supervisor_turn(self):
        """stop_when of the supervisor, read before each of its steps: the step before it ends an iteration, acted when its
        sub-agent runs took a step of the episode's step cap (acted_since), and the supervisor stops once the episode is over."""
        if self.supervisor is not None and self.supervisor.step_n > 1:
            self.iteration_end(self.acted_since(self._supervisor_mark))
            self._supervisor_mark = self.mark()
        return self.episode_ended()

    def step_charge(self, spec):
        """The stop_when of the sub-agent or the step agent of spec with the charge of its ReAct steps when it has no step limit of
        its own (ReactStepCharge, whose close run_react_agent calls after the agent's run), and None for an agent with a limit,
        which stops as on a run without the CausalDiagnosis MCP."""
        return ReactStepCharge(self) if spec.max_steps == sub_agent_registry.NO_STEP_CAP else None

    def run_react_agent(self, spec, build):
        """Runs the ReActXen sub-agent or step agent of spec: build(stop_when) gives the agent, whose stop_when is the charge of
        its steps where it has no step limit of its own (step_charge) and episode_ended itself for every other agent. Returns the
        agent and the result of its run. The charge closes however the run ends, so a step that the agent completed before its
        engine raised is charged too."""
        charge = self.step_charge(spec)
        agent = build(charge if charge is not None else self.episode_ended)
        if charge is not None:
            charge.agent = agent
        try:
            result = agent.run()
        finally:
            if charge is not None:
                charge.close()
        return agent, result

    def tools_of(self, spec):
        """The LangChain tools of a sub-agent, one per MCP tool of its servers, built once per run."""
        if spec.name not in self._tools:
            tools = []
            for server in spec.servers:
                for definition in self.definitions.get(server, []):
                    tools.append(react_tool_adapter.mcp_tool(definition.name, definition.description, definition.inputSchema or {},
                                              self._caller(spec.name, server, definition.name)))
            self._tools[spec.name] = tools
        return self._tools[spec.name]

    def mcp_row(self):
        """The McpRow of the run, built once: what the examples of an agent that only a run with the CausalDiagnosis MCP registers
        show of the asset of a run whose servers list the MCP, None on every other run (sub_agent_registry.mcp_row, row_for)."""
        if self._row is _NO_ROW:
            self._row = sub_agent_registry.mcp_row(self.servers, self.example_asset, self.example_start, self.example_ranked)
        return self._row

    def examples_of(self, spec):
        """The agent's own examples for the tools it has, written once per run: the diagnosis example from the tool's listed
        schema and the example start of the run (hub._per_tool), and on a run with the CausalDiagnosis MCP, for an agent that
        only such a run registers, the asset of the run in every example written for the port (mcp_row, row_for)."""
        if spec.name not in self._examples:
            self._examples[spec.name] = spec.own_examples(self.tools_of(spec), self.example_start,
                                                          sub_agent_registry.row_for(spec, self.mcp_row()))
        return self._examples[spec.name]

    def prepare(self, specs):
        """The tools and the examples of every sub-agent of kind react, built before the first model call, so that a tool name
        that the engine would misread, an example start that does not fit the tool contract or a run with the CausalDiagnosis MCP
        that names no asset stops the run with its reason
        and is never answered to a supervisor as a failed delegation. Returns that refusal, a ValueError, or None. A runner
        raises it once its session block has ended: raised inside, where the MCP clients run in task groups, it would leave
        run() inside an exception group of the client, without its reason."""
        try:
            for spec in specs:
                if spec.kind == "react":
                    self.examples_of(spec)
        except ValueError as refusal:
            return refusal
        return None

    def _caller(self, agent, server, tool):
        def call(arguments):
            return self.call_tool(agent, server, tool, arguments)
        return call

    def call_tool(self, agent, server, tool, arguments):
        self.route.check()
        record = {"step": len(self.trajectory) + 1, "turn": self.turn(), "agent": agent, "task": self._request, "server": server,
                  "tool": tool, "tool_args": arguments, "response": None, "error": None, "duration_ms": None}
        refusal = (self.order_refusal(arguments) if tool == ORDER_TOOL else self.finish_refusal() if tool == FINISH_TOOL else None)
        if refusal is not None:
            # answered by the runtime and not by the server, so the record has no response and is no counted call (answered)
            text = json.dumps({"error": refusal}, indent=2, ensure_ascii=False)
            self.trajectory.append({**record, "error": text, "duration_ms": 0.0, "guard": ORDER_GUARD})
            return text
        self.trajectory.append(record)
        started = time.perf_counter()
        try:
            # the call has no time limit of its own: the thread waits until the row's deadline and gives the call up there, the
            # deadline read again at each expiry, since a credit can move it while the call is in flight (retry.waits_to_deadline)
            future = asyncio.run_coroutine_threadsafe(self.sessions.call(server, tool, arguments), self.loop)
            for left in retry.waits_to_deadline():
                try:
                    text, is_error = future.result(timeout=left)
                    break
                except concurrent.futures.TimeoutError:
                    continue
            else:
                future.cancel()
                raise DeadlineReached(f"{tool} of {server} was open when the deadline of the episode passed")
        except Exception as exc:
            if self.route.stop_reason:
                # the run ended while the call was in flight, so the call was given up with the run and not by the transport
                record["error"] = f"RunStopped: {self.route.stop_reason}"
                raise RunStopped(self.route.stop_reason) from exc
            record["error"] = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            record["duration_ms"] = round((time.perf_counter() - started) * 1000, 1)
        record["response"] = text
        if is_error:
            record["error"] = text
        if episode_over(tool, text, is_error):
            self.route.stop("episode_over")
            raise RunStopped("episode_over")
        return text

    _request = None

    def with_ranking(self, request):
        """The request with the ranking of the CausalDiagnosis MCP after it (RANKING_INTRO, ranking_text) on a run whose servers list
        the MCP, else the request as it is. The call is recorded in the trajectory under RANKING_CALLER."""
        if not HANDOFF or sub_agent_registry.CAUSAL_SERVER not in self.servers:
            return request
        outer, self._request = self._request, RANKING_REQUEST
        try:
            answer = self.call_tool(RANKING_CALLER, sub_agent_registry.CAUSAL_SERVER, RANKING_TOOL, {"top_k": RANKING_TOP_K})
        finally:
            self._request = outer
        return f"{request.rstrip()}\n\n{RANKING_INTRO}\n{ranking_text(answer)}\n"

    def recorded_diagnosis(self):
        """The levels of the diagnosis that the environment accepted, {component: level}, or None while there is none."""
        for record in self.trajectory:
            if record["tool"] == SUBMIT_TOOL and record["response"] is not None and record["error"] is None:
                return {key: value for key, value in (record["tool_args"] or {}).items() if key != "evidence_ids"}
        return None

    def faulty_components(self):
        """The components that the recorded diagnosis names off their healthy level, in the order of the asset's profile, or None while
        no diagnosis is recorded."""
        levels = self.recorded_diagnosis()
        if levels is None:
            return None
        profile = get_profile(self.example_asset)

        def level(component):
            try:
                return float(levels.get(component))
            except (TypeError, ValueError):
                return None
        return [c for c in profile.components if level(c) is not None and level(c) != float(profile.healthy[c])]

    def component_of_order(self, arguments):
        """The component of the asset whose child asset an order names, or None."""
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except ValueError:
                return None
        asset_num = str((arguments or {}).get("asset_num") or "").strip().upper() if isinstance(arguments, dict) else ""
        return next((c for c in get_profile(self.example_asset).components
                     if child_asset(self.example_asset, c).upper() == asset_num), None) if asset_num else None

    def ordered_components(self):
        """The components that an order the environment accepted names, in the order of the orders."""
        ordered = []
        for record in self.trajectory:
            if (record["tool"] == ORDER_TOOL and record["response"] is not None and record["error"] is None
                    and '"work_order"' in record["response"]):
                component = self.component_of_order(record["tool_args"])
                if component is not None and component not in ordered:
                    ordered.append(component)
        return ordered

    def missing_orders(self):
        """The components that the recorded diagnosis names faulty without an accepted order, empty while none is recorded."""
        ordered = self.ordered_components()
        return [c for c in self.faulty_components() or [] if c not in ordered]

    def guarded(self):
        """Whether the handoff of the orders is on for this run (with_orders, order_refusal, order_step)."""
        return HANDOFF and sub_agent_registry.CAUSAL_SERVER in self.servers and self.example_asset is not None

    def order_text(self):
        """The orders that the recorded diagnosis calls for, as a request of the WOAgent carries them (with_orders)."""
        site = get_profile(self.example_asset).text["fallback"]["site"]
        levels, faulty = self.recorded_diagnosis(), self.faulty_components()
        if faulty is None:
            return ("No diagnosis is recorded in this episode yet, and the environment refuses a work order before one: the TaskAgent "
                    "records the diagnosis first.")
        if not faulty:
            return "The diagnosis recorded in this episode holds every component at its healthy level, so no work order is needed."
        ordered = [c for c in self.ordered_components() if c in faulty]
        missing = [c for c in faulty if c not in ordered]
        if not missing:
            return (f"The diagnosis recorded in this episode names {len(faulty)} faulty component(s), and each has an accepted work "
                    f"order already ({', '.join(ordered)}), so no further work order is needed.")
        # each order as the exact arguments of its call: a sentence that listed the fields beside the source agents was copied
        # whole into work_type ("CM, aob_source.agent=iot"), which the environment refuses, and the order was sent again
        orders = "; ".join(f"the {c} at level {levels[c]}: asset_num {child_asset(self.example_asset, c)}, Action Input "
                           f"{json.dumps(order_arguments(c, child_asset(self.example_asset, c), site))}" for c in missing)
        done = f" The {', '.join(ordered)} has an accepted order already." if ordered else ""
        return (f"The diagnosis recorded in this episode names {len(faulty)} faulty component(s), and {len(missing)} of them still "
                f"need(s) an order: {orders}.{done} Order one repair for each of them and for no other component: call "
                f"generate_work_order once per component with exactly the Action Input given for it, every value as it stands, "
                f"work_type {ORDER_WORK_TYPE} alone.")

    def finish_refusal(self):
        """The answer of the runtime to a call of finish while a component that the recorded diagnosis names faulty has no accepted
        order and the run's order step has not run yet, which names those components; None once the order step has run, so that
        the run can always end, and on a run without the handoff. Holding only the first call was not enough: an agent of
        Plan-Execute called finish again at once, before any step of the WOAgent, and the episode ended without an order."""
        if not self.guarded() or self._order_step_run:
            return None
        missing = self.missing_orders()
        if not missing:
            return None
        orders = ", ".join(f"the {c} (asset_num {child_asset(self.example_asset, c)})" for c in missing)
        return (f"the episode is not finished: the diagnosis recorded in this episode calls for a work order on {orders}, which has "
                f"none yet; the WOAgent orders it with generate_work_order, and finish ends the episode after that")

    def order_refusal(self, arguments):
        """The answer of the runtime to an order that the recorded diagnosis does not call for: on a component that it holds at its
        healthy level, or on a component that has an accepted order. None for every other order, also while no diagnosis is
        recorded (the environment refuses that order) and on a run without the handoff."""
        if not self.guarded():
            return None
        faulty, component = self.faulty_components(), self.component_of_order(arguments)
        if faulty is None or component is None:
            return None
        if component not in faulty:
            reason = f"the diagnosis recorded in this episode holds the {component} at its healthy level, so it needs no work order"
        elif component in self.ordered_components():
            reason = f"the {component} has an accepted work order already"
        else:
            return None
        missing = self.missing_orders()
        rest = (f"the components still without an order: {', '.join(missing)}" if missing
                else "every component that the diagnosis names faulty has an order, so no further work order is needed")
        return f"{reason}; {rest}"

    def order_step(self, run_wo_agent):
        """The run's own step of the WOAgent at its end (ORDER_STEP), run once through run_wo_agent(request) while the handoff is on,
        the episode goes on and a component that the recorded diagnosis names faulty has no accepted order. Returns the answer of the
        WOAgent, or None when the step is not run."""
        if not self.guarded() or self.episode_ended() or not self.missing_orders():
            return None
        self._order_step_run = True  # from here on finish ends the episode (finish_refusal)
        return run_wo_agent(f"{ORDER_STEP}\n")

    def with_orders(self, request):
        """The request with the orders that the recorded diagnosis calls for after it (order_text) on a run whose servers list the
        CausalDiagnosis MCP, else the request as it is."""
        if not self.guarded():
            return request
        return f"{request.rstrip()}\n\n{self.order_text()}\n"

    def handed_off(self, name, request):
        """A request to the agent of this name with what the handoff adds: the ranking for the TaskAgent, the orders for the WOAgent."""
        if name == TASK_AGENT:
            return self.with_ranking(request)
        if name == WO_AGENT:
            return self.with_orders(request)
        return request

    def diagnosed(self):
        """Whether the run has recorded a diagnosis or a declaration that the environment accepted."""
        return any(record["tool"] in DIAGNOSIS_TOOLS and record["response"] is not None and record["error"] is None
                   for record in self.trajectory)

    def run_sub_agent(self, spec, request, parent_agent, parent_model_id):
        """The paper's wrapper (IoTWrapper.request and its siblings): the agent on the request, then the JSON reply. A request to the
        TaskAgent carries the ranking of the CausalDiagnosis MCP on a run with it (with_ranking)."""
        request = self.handed_off(spec.name, request)
        tools = self.tools_of(spec)
        outer, self._request = self._request, request
        try:
            with self.route.agent(spec.name):
                def build(stop_when):
                    agent = agent_builders.build_sub_agent(spec, request, tools, self.model, self.examples_of(spec), stop_when=stop_when)
                    if parent_agent:
                        agent.parent_agent = parent_agent
                    return agent
                agent, reaction = self.run_react_agent(spec, build)
        finally:
            self._request = outer
        answer = agent.answer if agent.answer.strip() else "Agent failed to generate final answer"
        review = ({"status": reaction["status"], "reasoning": reaction["reasoning"], "suggestions": reaction["suggestions"]}
                  if reaction else {"status": "None", "reasoning": "None", "suggestions": "None"})
        reply = {"answer": answer, "review": review, "final_result": answer,
                 "summary": (f"I am {spec.speaker}, and I completed my task. The status field denotes the status of execution. I also "
                             "received feedback from the review agent, whose suggestions are included in the review field for further insights.")}
        if parent_agent:
            parent_agent.add_step_trajectory_and_metric(json.dumps(agent.trajectory), json.dumps(agent.metric))
        self.sub_agents.append({"agent": spec.name, "turn": self.turn(), "request": request, "answer": answer, "review": review,
                                "react_steps": agent.per_round_info[-1]["step"] if agent.per_round_info else agent.step_n,
                                "metric": agent.metric})
        self.end_if_stopped(agent)
        return json.dumps(reply, indent=2)


class ReactStepCharge:
    """The stop_when of a sub-agent or a step agent without a step limit of its own: one no_call step for each of its ReAct steps
    that made no counted call (a call of the MCP, Finish, an invalid action), as a planning turn of the CausalDiagnosis agent
    without one takes it, so that the step cap of the episode ends its run. ReActXen asks stop_when before every step and once after its round, and the caller calls close after
    the agent's run, so each step is charged once, read from the agent's step counter, which every step advances by one. The
    engine sets the counter back to 1 at the start of each round, so the count starts again at 1 where the counter is below it,
    and the count holds for every round. A step that raised is no completed step, since it did not advance the counter, and is
    not charged; close runs however the agent's run ends, so a step completed before the engine raised is charged."""

    def __init__(self, runtime):
        self.runtime, self.agent = runtime, None
        self._mark, self._steps = runtime.mark(), 1  # ReActXen counts steps from 1

    def __call__(self):
        self.close()
        return self.runtime.episode_ended()

    def close(self):
        """Charges each step of the agent since the last charge that made no counted call, until the episode ends."""
        if self.agent is not None and self.agent.step_n < self._steps:
            self._steps = 1  # a new round: the engine set its step counter back to 1
        while self.agent is not None and self._steps < self.agent.step_n and not self.runtime.episode_ended():
            self._steps += 1
            self.runtime.iteration_end(self.runtime.acted_since(self._mark))
            self._mark = self.runtime.mark()
