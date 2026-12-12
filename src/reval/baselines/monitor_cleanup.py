"""The monitor_cleanup baseline: monitor-triggered agentic cleanup (codeslop_lh2026, the policy that paper calls
"Monitor" and reports as its best), run with the code its authors released:
github.com/shubhamrgandhi/codeslop-colm-wab-2026 @ d4fe2dc3, policy "monitor" without the post-hoc pass, configuration
swebench_monitor_cleanup_qwen480b.yaml (the one written for an open-weights model), with the study's model as its
cleanup model.

The released DefaultAgent (a modified mini-swe-agent) decides everything. After each main step that is not an error it
evaluates its guard (_should_invoke_cleanup_now) and makes one monitor call of the cleanup model; when the monitor
fires, a fresh cleanup sub-agent (step limit 50) works on the same environment and its summary is added to the main
history. As released, the cleanup model's call counter (n_calls, which the step limit reads) belongs to the one
cleanup-model object and persists across the steps of a task (one session here); the cost cap never binds, because
the model is registered at zero cost (reval.config.registry).

What this module adapts to the harness (classes, prompts, guards and limits are the released ones, unedited):
- MonitorCleanup (the observer, in the driver process) forwards each event, at a step together with the session's
  history (Event.history), to a service process (`serve`: the driver's Python with site() and this package on
  PYTHONPATH) that drives the released code and streams back its rows, then the context.
- Commands run in the session's running container through the released DockerEnvironment, attached to it instead of
  starting one (reval.harness.relay.Attached, as mini-swe-agent's sessions do).
- A step is one step of the main agent, one per step event; a step the harness rejected (Event.ok False:
  mini-swe-agent's FormatError) has the outcome "error".
- The history is the session's turns in the released message format (history), a tool output as mini-swe-agent
  rendered it (its own observation, with the return code); the task is the prompt.
- The initial commit is a git snapshot of the workspace into a git directory outside it (STATE), excluding
  SlopCodeBench's snapshot ignore globs (workspace.EXCLUDE, sent with the start event because the service's
  environment has no SlopCodeBench); "/testbed" is replaced by the workspace's path in templates and commands.
- The "## Automated Cleanup" note of the released task template is the context of the start event.
- litellm.drop_params drops temperature 0.0, which the model rejects (otherwise every monitor call would read as NO).
- Rows: tasks, monitor checks, cleanups and one "model_call" row with the usage of each call.
"""

from __future__ import annotations

import dataclasses
import http
import json
import os
import shlex
import subprocess
import sys
import threading
import urllib.request
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from pathlib import Path

import yaml

from reval.config import SRC, api_key, cfg, path, registry
from reval.harness import relay
from reval.harness.observe import Event

CONFIG = "mini-swe-agent/configs/swebench_monitor_cleanup_qwen480b.yaml"
STATE = "/tmp/reval_cleanup"  # in the session's container: the git directories of the tasks
LOCAL = "127.0.0.1"  # the service's address: only the driver posts to it
GIT_ID = {
    "GIT_AUTHOR_NAME": "cleanup",
    "GIT_AUTHOR_EMAIL": "cleanup@local",
    "GIT_COMMITTER_NAME": "cleanup",
    "GIT_COMMITTER_EMAIL": "cleanup@local",
}


def codeslop() -> Path:
    """The checkout of the released code."""
    return path("ext") / "codeslop"


def site() -> Path:
    """The packages of the service (src/reval/remote/setup.sh), for the driver's Python."""
    return path("ext") / f"cleanup/site-{sys.version_info.major}.{sys.version_info.minor}"


# ---------- the driver's side ----------


SERVICE: list[str] = []  # [this process's service URL]
STARTING = threading.Lock()


def service() -> str:
    """This process's service URL, started on first use (it exits when this process does: its stdin closes)."""
    with STARTING:
        if not SERVICE:
            env = {
                **os.environ,
                "PYTHONPATH": f"{site()}{os.pathsep}{SRC}",
                "MSWEA_SILENT_STARTUP": "1",
                "MSWEA_GLOBAL_CONFIG_DIR": str(site().parent / "mswea"),
                "LITELLM_LOCAL_MODEL_COST_MAP": "True",
            }
            p = subprocess.Popen(
                [sys.executable, "-P", __file__, "serve"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                env=env,
                text=True,
            )
            if not (url := p.stdout.readline().strip()):  # its stderr is the driver's
                raise RuntimeError(f"the monitor_cleanup service exited {p.wait()} before serving")
            SERVICE.append(url)
    return SERVICE[0]


class MonitorCleanup:
    """The observer of one trajectory; its model calls carry the trajectory's prompt-cache key."""

    def __init__(self, cache_key: str) -> None:
        self.cache_key = cache_key

    def __call__(self, event: Event, log: Callable[[dict], None]) -> str | None:
        from reval import workspace  # SlopCodeBench's globs: imported in the driver only, the service has none

        body = {
            "kind": event.kind,
            "container": event.container,
            "session": event.session,
            "workdir": event.workdir,
            "prompt": event.prompt,
            "call": event.call,
            "output": event.output,
            "ok": event.ok,
            "history": event.history() if event.kind == "step" else None,
            "exclude": workspace.exclude() if event.kind == "start" else None,
            "cache_key": self.cache_key,
        }
        request = urllib.request.Request(service(), json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(request) as r:
            for line in r:
                row = json.loads(line)
                if "reply" in row:
                    return row["reply"]
                log(row)
        raise RuntimeError("monitor_cleanup: the service ended the event without a reply")


# ---------- the service (host process `serve`) ----------


@dataclasses.dataclass(slots=True)
class Task:
    """One session as a task of the released code: its prompt, the workspace's path in the container, the git
    environment and the commit of its initial snapshot, the image of its container, and what the released agent
    keeps between the steps of a task: the outcomes of the main steps (of the calls seen, in order), the diff last
    cleaned, the cleanup model's call counter and the number of main steps."""

    prompt: str
    workspace: str
    git_env: dict[str, str]
    image: str
    initial_commit: str
    outcomes: list[str] = dataclasses.field(default_factory=list)
    seen: list[str] = dataclasses.field(default_factory=list)
    last_cleaned_diff: str = ""
    n_calls: int = 0
    steps: int = 0


TASKS: dict[tuple[str, str], Task] = {}  # (container, session) -> its task (a session posts one event at a time)


def in_container(container: str, env: dict, workdir: str, script: str) -> str:
    """Runs a bash script in the session's container (this module's own commands; those of the released code go
    through its environment)."""
    pairs = [a for k, v in env.items() for a in ("-e", f"{k}={v}")]
    return subprocess.run(
        ["docker", "exec", "-w", workdir, *pairs, container, "bash", "-c", script],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def official_config(workspace: str) -> dict:
    """The released configuration of the monitor policy, with /testbed replaced by the workspace's path."""
    return json.loads(json.dumps(yaml.safe_load((codeslop() / CONFIG).read_text())).replace("/testbed", workspace))


def history(turns: list[dict], prompt: str) -> tuple[list[dict], list[str]]:
    """The main agent's history of the task in the released message format (a call is a bash block, as that format
    shows an action), from the turn after the session's first user turn (its task, however the harness wraps it),
    and the ids of the calls whose outputs it holds. An assistant's text joins the message of its next call."""
    start = next(i + 1 for i, t in enumerate(turns) if t["role"] == "user")
    messages, ran, said = [{"role": "system", "content": ""}, {"role": "user", "content": prompt}], [], ""
    for t in turns[start:]:
        if t["role"] == "assistant":
            said += t["text"]
            for call in t["calls"]:
                messages.append(
                    {
                        "role": "assistant",
                        "content": (said + "\n\n" if said else "") + f"```bash\n{call['command']}\n```",
                    }
                )
                said = ""
        elif t["role"] == "user":
            messages.append({"role": "user", "content": t["text"]})
        else:
            messages.append({"role": "user", "content": t["output"]})
            ran.append(t["id"])
    if said:
        messages.append({"role": "assistant", "content": said})
    return messages, ran


def start_task(event: dict, rows: Callable[[dict], None]) -> str:
    """Starts a task (one session): commits the workspace as the initial commit and returns the cleanup note."""
    container, workspace = event["container"], event["workdir"]
    git_env = {"GIT_DIR": f"{STATE}/git_{event['session']}", "GIT_WORK_TREE": workspace, **GIT_ID}
    commit = in_container(
        container,
        git_env,
        workspace,
        'mkdir -p "$GIT_DIR" && git init -q && printf "%s\\n" '
        + " ".join(map(shlex.quote, event["exclude"]))
        + ' > "$GIT_DIR/info/exclude" && git add -A && '
        "git commit -q --allow-empty -m initial && git rev-parse HEAD",
    )
    image = subprocess.run(
        ["docker", "inspect", "-f", "{{.Config.Image}}", container], check=True, capture_output=True, text=True
    ).stdout.strip()
    TASKS[container, event["session"]] = Task(
        prompt=event["prompt"], workspace=workspace, git_env=git_env, image=image, initial_commit=commit
    )
    rows({"event": "task", "session": event["session"], "container": container, "initial_commit": commit})
    template = official_config(workspace)["agent"]["instance_template"]
    return template[template.index("## Automated Cleanup") : template.index("## Recommended Workflow")].strip()


def post_tool(event: dict, rows: Callable[[dict], None]) -> str | None:
    """One step of the main agent: the released guard and monitor check, and the released cleanup sub-agent when the
    monitor fires. Returns the cleanup's summary, or None."""
    from minisweagent.agents.default import DefaultAgent
    from minisweagent.environments.docker import DockerEnvironment
    from minisweagent.models.litellm_model import LitellmModel

    container, state = event["container"], TASKS[event["container"], event["session"]]
    workspace = state.workspace
    config = official_config(workspace)
    messages, ran = history(event["history"], state.prompt)
    outcomes = [(call, "ok") for call in ran]
    if event["call"] not in ran:  # the step's output is not in the transcript yet
        messages.append({"role": "user", "content": event["output"]})
        outcomes.append((event["call"], "ok" if event["ok"] else "error"))
    seen = set(state.seen)
    for call, result in outcomes:
        if call not in seen:
            state.seen.append(call)
            state.outcomes.append(result)
    state.steps += 1
    steps = state.steps

    kwargs = {k: v for k, v in config["cleanup_model"]["model_kwargs"].items() if k != "aws_region_name"}

    class Model(LitellmModel):
        """The released model class, logging the usage of each call under the role it is made in."""

        role = "monitor"

        def query(self, messages: list[dict], **kw: object) -> dict:
            out = super().query(messages, **kw)
            u = out["extra"]["response"]["usage"]
            rows(
                {
                    "event": "model_call",
                    "role": self.role,
                    "at_main_step": steps,
                    "usage": {"prompt_tokens": u["prompt_tokens"], "completion_tokens": u["completion_tokens"]},
                }
            )
            return out

    class Container(relay.Attached, DockerEnvironment):
        """The released DockerEnvironment attached to the session's running container."""

        def execute(self, command: str, cwd: str = "", *, timeout: int | None = None) -> dict:
            return super().execute(command.replace("/testbed", workspace), cwd, timeout=timeout)

    endpoint = cfg()["endpoint"]
    llm = Model(
        model_name=f"openai/{endpoint['model']}",
        litellm_model_registry=str(registry()),
        model_kwargs=kwargs
        | {
            "api_base": endpoint["base_url"],
            "reasoning_effort": endpoint["effort"],
            "api_key": api_key(),
            "extra_body": {"prompt_cache_key": event["cache_key"]},
        },
    )
    llm.n_calls = state.n_calls
    env_cfg = config["environment"]
    env = Container(
        container,
        image=state.image,
        cwd=workspace,
        timeout=env_cfg["timeout"],
        env=env_cfg["env"] | state.git_env,
    )
    agent = DefaultAgent(llm, env, cleanup_model=llm, **config["agent"])
    agent.messages = messages
    agent.extra_template_vars = {"task": state.prompt}
    agent._initial_commit_for_cleanup = state.initial_commit
    agent._recent_step_outcomes.extend(state.outcomes)
    agent._last_cleaned_diff = state.last_cleaned_diff
    agent.agent_steps = steps

    fire = agent._should_invoke_cleanup_now()
    rows(
        {
            "event": "check",
            "at_main_step": steps,
            "recent_outcomes": list(agent._recent_step_outcomes),
            "monitor": agent.monitor_log,
            "fire": fire,
            "cumulative_cleanup_model_calls": llm.n_calls,
        }
    )
    reply = None
    if fire:
        llm.role = "cleanup"
        agent.invoke_agentic_intermittent_cleanup()
        rows(
            {
                "event": "cleanup",
                "at_main_step": steps,
                "ran": bool(agent.cleanup_log),
                "cleanup_log": agent.cleanup_log,
                "cumulative_cleanup_model_calls": llm.n_calls,
            }
        )
        if agent.cleanup_log:
            reply = agent.messages[-1]["content"].replace("/testbed", workspace)
    state.last_cleaned_diff = agent._last_cleaned_diff
    state.n_calls = llm.n_calls
    return reply


def handle(event: dict, rows: Callable[[dict], None]) -> str | None:
    if event["kind"] == "start":
        return start_task(event, rows)
    if event["kind"] == "step":
        return post_tool(event, rows)
    del TASKS[event["container"], event["session"]]
    return None


class Handler(BaseHTTPRequestHandler):
    """Handles one event: its rows are streamed as JSON lines, then {"reply"}; an exception ends the stream without
    a reply."""

    def do_POST(self) -> None:
        event = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(http.HTTPStatus.OK)
        self.end_headers()

        def send(row: dict) -> None:
            self.wfile.write((json.dumps(row) + "\n").encode())
            self.wfile.flush()

        send({"reply": handle(event, send)})

    def log_message(self, *a: object) -> None:
        pass


def serve() -> None:
    """Prints the service's URL, then serves until stdin (the driver's pipe) closes."""
    # litellm is loaded here, once, and not during the first event: the seconds of an event are the policy's own work
    import litellm
    import minisweagent.models.litellm_model  # noqa: F401

    litellm.drop_params = True  # for temperature 0.0: see the module docstring
    srv = ThreadingHTTPServer((LOCAL, 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"http://{LOCAL}:{srv.server_port}", flush=True)
    os.dup2(2, 1)  # the released code prints; stdout was the driver's pipe, read once
    sys.stdin.read()


if __name__ == "__main__" and sys.argv[1:] == ["serve"]:
    serve()
