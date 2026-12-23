"""Hermetic host driver (task M1-02, decision D-04, tier T2).

It plays the host: it talks to the MCP server only through JSON-RPC ``tools/call``, runs scripted
workers under the leases the server hands out, answers questions with scripted human answers, and
signs approvals with a real HMAC signature under a test trust root. No product module is patched.
The transcript of every call is kept so a live-host run can later be checked against the same shape.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

from architect_framework.application.dispatch_strategy import harness_descriptor, render_dispatch, run_scripted
from architect_framework.application.interaction_service import InteractionService
from architect_framework.domain.ports.harness_port import DispatchPlan
from architect_framework.infrastructure.security.secret_scanner import SecretScanner
from architect_framework.interfaces.mcp.server import ArchitectMcpServer


# The two ways a host takes a batch of jobs (SPEC_11 S11.1): Claude Code makes one `Task` call per job, DSH makes one `workflow` call for the batch.
HOST_SHAPES = {"per_job": "claude", "one_call": "dsh"}
_UNSET: Any = object()


def open_request(project: Path | str, question_id: str) -> dict[str, Any]:
    """The open interaction request that asks `question_id`, read from the workspace the way `observe` would show it."""
    found = [r for r in InteractionService(Path(project)).open_requests() if r["question_id"] == question_id]
    if not found:
        raise DriverError(f"no open interaction request asks {question_id!r}")
    return found[-1]


def answer_arguments(request: Mapping[str, Any], answer: str, **extra: Any) -> dict[str, Any]:
    """How a person answers `request`: an approval or a selection by option, a clarification in words (SPEC_06 S06.2)."""
    arguments: dict[str, Any] = {"request_id": str(request["request_id"])}
    kind = request.get("type")
    if kind == "APPROVAL":
        arguments["option_id"] = "approve"
    elif kind == "SELECTION":
        arguments["option_id"] = answer
    else:
        arguments["text"] = answer
    return {**arguments, **extra}


def cli_answer_arguments(request: Mapping[str, Any], answer: str) -> list[str]:
    """The `ask-user` command line for the same answer."""
    given = answer_arguments(request, answer)
    args = ["ask-user", "--request-id", given["request_id"]]
    if "option_id" in given:
        args += ["--option", given["option_id"]]
    if "text" in given:
        args += ["--text", given["text"]]
    return args


class DriverError(AssertionError):
    """The scenario cannot continue: a worker, an answer or a lease the product should supply is missing."""


class ToolError(DriverError):
    def __init__(self, tool: str, message: str) -> None:
        super().__init__(f"{tool}: {message}")
        self.tool = tool
        self.message = message


@dataclass
class WorkerResult:
    payload: dict[str, Any] | None = None
    pages: dict[str, str] = field(default_factory=dict)


Worker = Callable[[Mapping[str, Any], Path], WorkerResult]
Answer = str | Callable[[Mapping[str, Any]], str]


@dataclass
class Step:
    tool: str
    state: str | None
    action: str | None


class HostDriver:
    def __init__(
        self,
        project: Path,
        *,
        workers: Mapping[str, Worker] | None = None,
        answers: Mapping[str, Answer] | None = None,
        server: Any = None,
        host_shape: str | None = None,
        harness: str | None = _UNSET,
        person_view_only: bool = False,
        person: Mapping[str, str] | None = None,
        **server_options: Any,
    ) -> None:
        if host_shape is not None and host_shape not in HOST_SHAPES:
            raise DriverError(f"unknown host shape {host_shape!r}; known: {sorted(HOST_SHAPES)}")
        if harness is not _UNSET and server is None:
            server_options.setdefault("harness", harness)
        elif host_shape and server is None:
            server_options.setdefault("harness", HOST_SHAPES[host_shape])
        elif server is None and "harness" not in server_options:
            server_options["harness"] = "dsh"
        self.host_shape = host_shape
        self.harness: str | None = harness if isinstance(harness, str) else None
        self.person_view_only = person_view_only
        self.person = dict(person or {})  # what the scripted person says: by kind of request, a word of the option label or the text to type
        self.person_saw: list[dict[str, Any]] = []  # every `user_view` the person was shown, in order
        self.host_calls: list[tuple[str, dict[str, Any]]] = []
        self.ask_calls: list[tuple[str, dict[str, Any]]] = []
        self.project = Path(project)
        self.workers = dict(workers or {})
        self.answers = dict(answers or {})
        self.server = server or ArchitectMcpServer(self.project, **server_options)
        self.transcript: list[dict[str, Any]] = []
        self._ids = iter(range(1, 10**6))

    # -- protocol -------------------------------------------------------------------------
    def rpc(self, method: str, params: Mapping[str, Any] | None = None) -> dict[str, Any]:
        response = self.server.handle_message(
            {"jsonrpc": "2.0", "id": next(self._ids), "method": method, "params": dict(params or {})}
        )
        if response is None or "error" in response:
            raise DriverError(f"{method}: {response}")
        return response["result"]

    def tools(self) -> list[str]:
        return [tool["name"] for tool in self.rpc("tools/list")["tools"]]

    def call(self, tool: str, **arguments: Any) -> dict[str, Any]:
        result = self.rpc("tools/call", {"name": tool, "arguments": arguments})
        payload = result.get("structuredContent")
        is_error = bool(result.get("isError"))
        scanner = SecretScanner()
        safe_response = scanner.redact_value(payload or result["content"][0]["text"])
        self.transcript.append(
            {
                "tool": tool,
                "arguments": scanner.redact_value(arguments),
                "response": safe_response,
                "is_error": is_error,
            }
        )
        if isinstance(payload, dict) and isinstance(payload.get("user_view"), dict):
            self.person_saw.append(scanner.redact_value(payload["user_view"]))  # type: ignore[arg-type]
        if not payload:
            raise ToolError(tool, scanner.redact_text(result["content"][0]["text"]))
        if payload.get("status") == "ERROR":
            raise ToolError(tool, scanner.redact_text(str(payload.get("message") or payload.get("code") or payload)))
        return payload

    def write_transcript(self, path: Path) -> None:
        path.write_text(json.dumps(self.transcript, indent=2, ensure_ascii=False, default=str), encoding="utf-8")

    # -- scripted humans and workers --------------------------------------------------------
    def answer_as_person(self) -> dict[str, Any]:
        """The scripted person answers from the last `user_view` alone: an option by the label they were shown, or in words. The host maps label to id."""
        view = self.person_saw[-1] if self.person_saw else {}
        need = view.get("needs_you")
        if not need:
            raise DriverError("the person was asked nothing: the last view has no `needs_you`")
        wanted = self.person.get(str(need["kind"]), "")
        if need["options"]:
            option = next((o for o in need["options"] if wanted and wanted.lower() in o["label"].lower()), None)
            if option is None:
                raise DriverError(f"no option label of {[o['label'] for o in need['options']]} matches {wanted!r}")
            return self.call("architect_ask_user", request_id=need["request_id"], option_id=option["option_id"])
        return self.call("architect_ask_user", request_id=need["request_id"], text=wanted)

    def answer(self, question: Mapping[str, Any]) -> dict[str, Any]:
        if self.person_view_only:
            return self.answer_as_person()
        qid = str(question.get("question_id") or "")
        if qid not in self.answers:
            if qid == "document_language":
                return self.call("architect_ask_user", **answer_arguments(question, "en"))
            raise DriverError(f"no scripted answer for question {qid!r}; scripted: {sorted(self.answers)}")
        script = self.answers[qid]
        text = script(question) if callable(script) else script
        # A scripted person answers the way the request asks: the approval by its option, a selection by an option id, the rest in words.
        return self.call("architect_ask_user", **answer_arguments(question, text))

    def reply(self, question_id: str, answer: str, **extra: Any) -> dict[str, Any]:
        """Answer the open request that asks `question_id` (found in the workspace files, so it works across processes)."""
        request = open_request(self.project, question_id)
        return self.call("architect_ask_user", **answer_arguments(request, answer, **extra))

    def run_worker(self, action: Mapping[str, Any]) -> dict[str, Any]:
        job_id = str(action.get("job_id") or "")
        worker = self.workers.get(job_id) or self.workers.get(job_id.split(":", 1)[0])
        if worker is None:
            raise DriverError(f"no scripted worker for job {job_id!r}; scripted: {sorted(self.workers)}")
        lease = action.get("lease")
        if not lease:
            raise DriverError(f"the dispatch envelope for {job_id!r} carries no lease; the server must hand one out")
        if self.host_shape:
            self.hand_to_host(action)
        result = worker(action, self.project)
        return self.call(
            "architect_job_complete",
            job_id=job_id,
            agent_id=str(lease.get("agent_id") or action.get("target_agent") or ""),
            payload=result.payload,
            pages=result.pages or None,
            lease_token=lease,
        )

    # -- the host call ------------------------------------------------------------------------
    def hand_to_host(self, action: Mapping[str, Any]) -> list[Any]:
        """Hand the job to the stand-in host through `dispatch_strategy.run_scripted`, so the rendered call is what is checked.

        The call comes from `details.host_call` when the envelope carries one (P06-21); until then the driver renders it from the
        harness descriptor with the same `render_dispatch`, so the call shape and `max_parallel` are under test either way.
        """
        job_id = str(action.get("job_id") or "")
        harness = self.harness or getattr(self.server, "active_harness_id", None) or HOST_SHAPES[str(self.host_shape)]
        _, descriptor = harness_descriptor(harness, self.project)
        given = (action.get("details") or {}).get("host_call")
        if isinstance(given, Mapping):
            plan = DispatchPlan(**{key: given[key] for key in DispatchPlan.__dataclass_fields__ if key in given})
        else:
            plan = render_dispatch(harness, descriptor, [{"job_id": job_id, "label": job_id, "prompt": str(action.get("subagent_prompt") or "")}])
        spec = descriptor["dispatch_strategy"]
        if spec["call_shape"] != self.host_shape:
            raise DriverError(f"harness {harness!r} declares call shape {spec['call_shape']!r}, not {self.host_shape!r}")
        if plan.tool != spec["tool_name"]:
            raise DriverError(f"host call names tool {plan.tool!r}; {harness!r} offers {spec['tool_name']!r}")
        labels: list[str] = []

        def host_call(tool: str, arguments: dict[str, Any]) -> str:
            if tool != spec["tool_name"]:
                raise DriverError(f"host call names tool {tool!r}; {harness!r} offers {spec['tool_name']!r}")
            self.host_calls.append((tool, arguments))
            if self.host_shape == "per_job":
                desc = str(arguments.get("description") or "")
                if "Subagents" in arguments:
                    agents = arguments["Subagents"]
                    if not isinstance(agents, list) or len(agents) != 1 or not isinstance(agents[0], Mapping):
                        raise DriverError("a per_job host call must carry one Subagents entry")
                    labels.append(str(agents[0].get("Role") or ""))
                elif desc:
                    labels.append(desc)
                else:
                    prompt_text = str(arguments.get("prompt") or "")
                    if job_id and job_id in prompt_text:
                        labels.append(job_id)
            else:
                batches = ((arguments.get("args") or {}).get("batches")) or []
                if not isinstance(batches, list) or not batches:
                    raise DriverError("a one_call host call carries no args.batches")
                if plan.max_parallel is not None and len(batches) > plan.max_parallel:
                    raise DriverError(f"{len(batches)} jobs in one call; max_parallel is {plan.max_parallel}")
                labels.extend(str(batch.get("id") or "") for batch in batches)
            return "scripted-host-ok"

        if self.host_shape == "per_job" and plan.max_parallel is not None and len(plan.args.get("calls") or []) > plan.max_parallel:
            raise DriverError(f"{len(plan.args['calls'])} calls rendered at once; max_parallel is {plan.max_parallel}")
        results = run_scripted(plan, host_call)
        if job_id not in labels:
            raise DriverError(f"the host call does not carry job {job_id!r}; it carries {labels}")
        return results

    def hand_ask_to_host(self, action: Mapping[str, Any]) -> None:
        """Record an `ask_tool` host call (e.g. Claude `AskUserQuestion`) and check its options against `needs_you`."""
        harness = self.harness or getattr(self.server, "active_harness_id", None) or HOST_SHAPES[str(self.host_shape)]
        _, descriptor = harness_descriptor(harness, self.project)
        interaction = descriptor.get("interaction") or {}
        if interaction.get("mode") != "ask_tool":
            return
        given = (action.get("details") or {}).get("host_call")
        if not isinstance(given, Mapping):
            raise DriverError(f"ASK_USER envelope for {harness!r} carries no details.host_call")
        expected_tool = str(interaction.get("tool_name") or "")
        if given.get("tool") != expected_tool:
            raise DriverError(f"ask host call names tool {given.get('tool')!r}; {harness!r} offers {expected_tool!r}")
        args = given.get("args") if isinstance(given.get("args"), Mapping) else {}
        questions = args.get("questions") if isinstance(args.get("questions"), list) else []
        if not questions:
            raise DriverError("ask host call carries no args.questions")
        max_opts = interaction.get("max_options")
        if isinstance(max_opts, int) and any(len(q.get("options") or []) > max_opts for q in questions):
            raise DriverError(f"ask host call exceeds max_options={max_opts}")
        if self.person_view_only and self.person_saw:
            need = self.person_saw[-1].get("needs_you") or {}
            need_labels = [str(o.get("label") or "") for o in need.get("options") or []]
            asked_labels = [str(o.get("label") or "") for q in questions for o in q.get("options") or []]
            if need_labels and asked_labels != need_labels:
                raise DriverError(f"ask call labels {asked_labels!r} do not match user_view.needs_you {need_labels!r}")
        self.ask_calls.append((expected_tool, dict(args)))

    # -- scenario loop ----------------------------------------------------------------------
    def respond(self, action: Mapping[str, Any]) -> str | None:
        """Do what the envelope asks of a host. Returns the tool used, or None for WAIT/BLOCKED."""
        kind = action.get("action")
        if kind == "DISPATCH" and (action.get("details") or {}).get("executed_by") == "runtime":
            return "architect_run_step"  # the runtime does this job itself on the next step; the envelope only announces it
        if kind == "DISPATCH":
            self.run_worker(action)
            return "architect_job_complete"
        if kind == "ASK_USER":
            if self.host_shape:
                self.hand_ask_to_host(action)
            self.answer(action.get("question") or {})
            return "architect_ask_user"
        if kind == "FINALIZE":
            self.call("architect_run_finalize")
            return "architect_run_finalize"
        return None

    def drive(
        self,
        *,
        goal: str = "",
        profile: str | None = "standard",
        max_steps: int = 40,
        stop_states: tuple[str, ...] = ("FINALIZED_DONE",),
    ) -> list[Step]:
        """Start the run, then follow the server's envelopes until a stop state, a WAIT/BLOCKED action or the step cap."""
        start_args: dict[str, Any] = {"goal": goal}
        if profile is not None:
            start_args["profile"] = profile
        return self._follow(self.call("architect_run_start", **start_args), max_steps, stop_states)

    def drive_on(self, *, max_steps: int = 40, stop_states: tuple[str, ...] = ("FINALIZED_DONE",)) -> list[Step]:
        """Carry on an existing run (the person said "continue"): step first, then follow the envelopes as `drive` does."""
        return self._follow(self.call("architect_run_step"), max_steps, stop_states, started=True)

    def _follow(self, response: dict[str, Any], max_steps: int, stop_states: tuple[str, ...], started: bool = False) -> list[Step]:
        steps: list[Step] = []
        for _ in range(max_steps):
            action = response.get("action") or {}
            steps.append(
                Step(
                    "architect_run_start" if not steps and not started else "architect_run_step",
                    response.get("state"),
                    action.get("action"),
                )
            )
            if response.get("state") in stop_states or self.respond(action) is None:
                return steps
            response = self.call("architect_run_step")
        raise DriverError(f"scenario did not settle in {max_steps} steps; last state {response.get('state')!r}")
