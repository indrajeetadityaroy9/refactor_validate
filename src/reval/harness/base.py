"""Coding-agent harnesses as plugins: what the evaluation needs from a harness, and the sandbox a session runs in.

A plugin is a module reval.harness.<name> whose PLUGIN satisfies Harness. It runs one fresh agent session on a prompt
in a sandbox container the benchmark specifies, posts the session's events to the configuration's observers
(reval.harness.observe) and records the session's usage in RECORD. The evaluation names its harness (cfg harness);
the one used is mini (mini-swe-agent, running on the host and acting in the sandbox). Benchmarks and baselines never
see the internals of a harness.
"""

from __future__ import annotations

import dataclasses
import functools
import hashlib
import importlib
import json
import os
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

import yaml

from reval.config import path

RECORD = "session.json"
# the fields of a session record that are summed: its wall-clock seconds; the agent's model calls and tokens (input
# without the cached part, cached input, output); its observers' seconds and model tokens (prompt, completion:
# reval.harness.observe.usage)
USAGE = ("secs", "calls", "uncached", "cached", "output", "observer_secs", "observer_prompt", "observer_completion")


@dataclasses.dataclass(frozen=True)
class Sandbox:
    """The container a benchmark gives an agent session: the image; the host workspace, mounted read-write at workdir;
    the user ("uid:gid"; None: the image's); the docker network; the environment; the read-only and the writable
    mounts (host -> container); the setup commands, run once in workdir before the session."""

    image: str
    workspace: Path
    workdir: str
    user: str | None
    network: str
    env: dict[str, str]
    mounts: dict[str, str]
    writable: dict[str, str]
    setup: tuple[str, ...]


class Harness(Protocol):
    name: str
    version: str
    agent_config: str  # SlopCodeBench's agent configuration (configs/agents/<agent_config>.yaml), whose limits apply

    def prepare(self) -> None:
        """Installs the harness's pinned release on the host, once, before any session."""

    def session(self, box: Sandbox, prompt: str, observers: Sequence[str], out: Path, cache_key: str) -> dict:
        """Runs one fresh agent session on prompt in a container of box. Its events are posted to observers (observer
        URLs), its files are written under out, and its model calls go to the model endpoint (cfg endpoint) with the
        prompt-cache key cache_key (its trajectory's). Returns its record (RECORD: harness, version, exit, stopped
        None | "limit", secs and USAGE), which is also written to out/RECORD. Raises on an infrastructure failure: the
        harness failing to start, a model or transport failure after the harness's own retries, an observer
        failing."""

    def backoff(self, out: Path) -> float:
        """The seconds the session recorded in out spent waiting to retry model calls (a rate limit of the upstream, a
        failed call). They are part of its recorded secs and no work of the configuration."""

    def history(self, transcript: Path) -> list[dict]:
        """The transcript of a session so far as turns (reval.harness.observe.Event.history)."""


@functools.cache
def cores() -> int:
    """The physical cores this process may run on. SMT siblings count once: tests run about half as fast on two
    siblings, which risks per-test timeouts."""

    def topology(cpu: int, key: str) -> str:
        return (Path(f"/sys/devices/system/cpu/cpu{cpu}/topology") / key).read_text()

    return len({(topology(c, "physical_package_id"), topology(c, "core_id")) for c in os.sched_getaffinity(0)})


def get(name: str) -> Harness:
    """The plugin named name: reval.harness.<name>.PLUGIN."""
    return importlib.import_module(f"reval.harness.{name}").PLUGIN


@functools.cache
def limits(name: str) -> dict:
    """SlopCodeBench's agent configuration of harness name (its agent_config); its limits apply on every benchmark."""
    return yaml.safe_load((path("scb", "root") / "repo/configs/agents" / f"{get(name).agent_config}.yaml").read_text())


def container(out: Path) -> str:
    """The name of the container of the session recorded in out. The prefix keeps docker from reading the name as
    the prefix of a container id."""
    return f"reval-{hashlib.sha1(str(out).encode()).hexdigest()}"


def start(box: Sandbox, name: str) -> None:
    """Starts container `name` of box, idle until stop, then runs box.setup in it. A container that a killed session
    left under that name is removed first."""
    stop(name)
    subprocess.run(
        [
            "docker",
            "run",
            "-d",
            "--name",
            name,
            "--network",
            box.network,
            "-w",
            box.workdir,
            *(["--user", box.user] if box.user else []),
            "-v",
            f"{box.workspace}:{box.workdir}",
            *(a for h, c in box.mounts.items() for a in ("-v", f"{h}:{c}:ro")),
            *(a for h, c in box.writable.items() for a in ("-v", f"{h}:{c}")),
            *(a for k, v in box.env.items() for a in ("-e", f"{k}={v}")),
            "--entrypoint",
            "sleep",
            box.image,
            "infinity",
        ],
        check=True,
        capture_output=True,
    )
    for command in box.setup:
        subprocess.run(
            ["docker", "exec", "-w", box.workdir, name, "bash", "-c", command], check=True, capture_output=True
        )


def stop(name: str) -> None:
    """Removes container `name`; there may be none (the first attempt of a session)."""
    subprocess.run(["docker", "rm", "-f", name], capture_output=True)


def usage(d: Path) -> dict:
    """The USAGE of every session recorded under d, summed in the order of their paths, and the number of sessions
    ("sessions")."""
    records = [json.loads(f.read_text()) for f in sorted(d.rglob(RECORD))]
    return {"sessions": len(records), **{k: sum(r[k] for r in records) for k in USAGE}}


def backoff(d: Path) -> float:
    """The retry waits (Harness.backoff) of every session recorded under d, summed in the order of their paths."""
    return sum(get(json.loads(f.read_text())["harness"]).backoff(f.parent) for f in sorted(d.rglob(RECORD)))


if __name__ == "__main__":  # python -m reval.harness.base <name>: installs the pinned release of the harness
    import sys

    get(sys.argv[1]).prepare()
