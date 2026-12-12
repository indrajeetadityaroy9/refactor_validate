"""mini-swe-agent (cfg harnesses.mini) as a harness plugin. Its agent runs on the host, in a venv of its own (venv()), and
acts in the session's sandbox container through `docker exec` (mini_session.py: mini-swe-agent's shipped tool-calling
configuration, the model at the endpoint of cfg endpoint, SlopCodeBench's limits for mini-swe-agent, the events posted
to the observers through the relay). The session record is read from the saved trajectory (the model calls and tokens
from the usage of the responses; stopped "limit" when the step or cost limit ended the run) and from the observer log.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from reval.config import SRC, api_key, cfg, path, registry
from reval.harness import base, observe

SESSION = Path(__file__).with_name("mini_session.py")
TRAJECTORY = "trajectory.json"  # the transcript of a session (the trajectory mini-swe-agent saves), in its out dir
LOG = "mini.log"  # the output of the session process, in its out dir
# in LOG: mini-swe-agent announcing the retry of a refused or failed model call
RETRY = re.compile(r"^Retrying .* in ([0-9.]+) seconds", re.M)
STOPPED = "LimitsExceeded"  # the exit status of a run that the step or cost limit ended


def venv() -> Path:
    """The venv of mini-swe-agent (Mini.prepare)."""
    return path("ext") / "mini"


def python() -> Path:
    return venv() / "bin/python"


def environment() -> dict[str, str]:
    """The environment of the session process, over the driver's: this package importable (mini_session.py imports
    reval.harness.relay); mini-swe-agent's global configuration (a .env file it loads) kept inside its venv; no
    startup banner; litellm's model metadata read from its installed package, never fetched."""
    return {
        "PYTHONPATH": str(SRC),
        "MSWEA_GLOBAL_CONFIG_DIR": str(venv() / "config"),
        "MSWEA_SILENT_STARTUP": "1",
        "LITELLM_LOCAL_MODEL_COST_MAP": "True",
    }


class Mini:
    name = "mini"
    agent_config = "miniswe"

    @property
    def version(self) -> str:
        """The pinned release (cfg harnesses.mini.version)."""
        return cfg()["harnesses"]["mini"]["version"]

    def prepare(self) -> None:
        """Makes a fresh venv on the driver's Python with mini-swe-agent at its pinned version, its dependencies as
        published by cfg exclude_newer."""
        uv = path("uv")
        subprocess.run([uv, "venv", "-q", "--clear", "--python", sys.executable, venv()], check=True)
        subprocess.run(
            [
                uv,
                "pip",
                "install",
                "-q",
                "--python",
                python(),
                f"mini-swe-agent=={self.version}",
                "--exclude-newer",
                cfg()["harnesses"]["mini"]["exclude_newer"],
            ],
            check=True,
        )

    def session(self, box: base.Sandbox, prompt: str, observers: Sequence[str], out: Path, cache_key: str) -> dict:
        out.mkdir(parents=True, exist_ok=True)
        name, endpoint = base.container(out), cfg()["endpoint"]
        limits = base.limits(self.name)["cost_limits"]
        spec = {
            "container": name,
            "image": box.image,
            "workdir": box.workdir,
            "root": str(box.workspace),
            "prompt": prompt,
            "observers": list(observers),
            "log": str(out / observe.LOG),
            "trajectory": str(out / TRAJECTORY),
            "model": endpoint["model"],
            "effort": endpoint["effort"],
            "api": endpoint["base_url"],
            "cache_key": cache_key,
            "registry": str(registry()),
            "step_limit": limits["step_limit"],
            "cost_limit": limits["cost_limit"],
        }
        t0 = time.monotonic()
        # The container is removed however the session ends: a session that fails is a fault of its cell
        # (reval.benchmarks.scb.loop.cell), and its next attempt starts a fresh container.
        try:
            base.start(box, name)
            with (out / LOG).open("w") as log:
                rc = subprocess.run(
                    [python(), SESSION],
                    input=json.dumps(spec),
                    text=True,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    env=os.environ | environment() | {"OPENAI_API_KEY": api_key()},
                ).returncode
        finally:
            base.stop(name)
        if rc:
            raise RuntimeError(f"mini session exited {rc}: {out / LOG}")
        trajectory = json.loads((out / TRAJECTORY).read_text())
        record = {
            "harness": self.name,
            "version": self.version,
            "exit": rc,
            "stopped": "limit" if trajectory["info"]["exit_status"] == STOPPED else None,
            "secs": time.monotonic() - t0,
            **self.tokens(out),
            **observe.usage(out),
        }
        (out / base.RECORD).write_text(json.dumps(record))
        return record

    def tokens(self, out: Path) -> dict:
        """The model calls and the agent's tokens of a session: the usage of the responses in its trajectory."""
        usage = [
            m["extra"]["response"]["usage"]
            for m in json.loads((out / TRAJECTORY).read_text())["messages"]
            if "response" in m.get("extra", {})
        ]
        cached = [u["prompt_tokens_details"]["cached_tokens"] for u in usage]
        return {
            "calls": len(usage),
            "uncached": sum(u["prompt_tokens"] for u in usage) - sum(cached),
            "cached": sum(cached),
            "output": sum(u["completion_tokens"] for u in usage),
        }

    def backoff(self, out: Path) -> float:
        """The seconds the session waited before retrying model calls: the waits its LOG announces (RETRY)."""
        return sum(map(float, RETRY.findall((out / LOG).read_text(errors="replace"))))

    def history(self, transcript: Path) -> list[dict]:
        """The messages of the trajectory as turns. A call is a call of the bash tool, given by its command; system and
        exit messages are not turns."""
        turns = []
        for m in json.loads(transcript.read_text())["messages"]:
            if m["role"] == "user":
                turns.append({"role": "user", "text": m["content"]})
            elif m["role"] == "assistant":
                turns.append(
                    {
                        "role": "assistant",
                        "text": m["content"] or "",
                        "calls": [
                            {"id": c["id"], "command": json.loads(c["function"]["arguments"])["command"]}
                            for c in m.get("tool_calls") or []
                        ],
                    }
                )
            elif m["role"] == "tool":
                turns.append({"role": "tool", "id": m["tool_call_id"], "output": m["content"]})
        return turns


PLUGIN = Mini()
