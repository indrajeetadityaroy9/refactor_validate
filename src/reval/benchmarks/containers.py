"""The test containers of the benchmark adapters: the host's core slots (slot), the interpreter version of an image
(version) and SlopCodeBench's way of running the workspace's own tests (suite: containers_suite.py in SlopCodeBench's
base image, on a throwaway copy, one core slot per container). A container that dies without a result raises.
"""

from __future__ import annotations

import contextlib
import fcntl
import functools
import json
import os
import shutil
import subprocess
import tempfile
import time
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path

from reval.config import path
from reval.harness import base
from reval.workspace import ignore

WORKSPACE, VENV = "/w", "/tmp/v"  # in the container: where the workspace is mounted; the venv of the program
PYTHON = "python"  # the interpreter of the image: it runs the suite script, and the venvs are made from it
# seconds between two passes of a waiter over the slots: an arbitrary short interval, no outcome depends on it (a
# waiter holds a slot at most this long after one is free)
POLL = 0.1


def skip_dirs() -> tuple[str, ...]:
    """The names of tool and environment files that are never part of a workspace's code: SlopCodeBench's snapshot
    ignore list (reval.workspace.ignore) without its one path entry."""
    return tuple(g.rstrip("/") for g in ignore() if "/" not in g.rstrip("/"))


@functools.cache
def suite_script() -> str:
    """The text of containers_suite.py, read once per process, so that updating the checkout never changes the
    script of a running process."""
    return Path(__file__).with_name("containers_suite.py").read_text()


@contextlib.contextmanager
def slot() -> Iterator[float]:
    """Holds one of the host's core slots, one per physical core (base.cores), for the life of a test container,
    across every process of the evaluation (flock on cache/slots/<i>): at most one container runs per core. Any free
    slot is taken: a waiter tries every slot again each POLL seconds, so it holds one as soon as any holder ends.
    Yields the seconds it waited."""
    d = path("cache") / "slots"
    d.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    while True:
        for i in range(base.cores()):
            f = open(d / str(i), "w")
            try:  # the pool itself: a slot another container holds is passed over
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                f.close()
                continue
            with f:  # closing the file releases the slot, however the container ended
                yield time.monotonic() - t0
            return
        time.sleep(POLL)


@functools.cache
def version(image: str, python: str) -> tuple[int, int]:
    """(major, minor) of the interpreter `python` of a benchmark image, asked of it once per process: the language
    version of the programs it runs."""
    r = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--entrypoint",
            python,
            image,
            "-c",
            "import sys; print(*sys.version_info[:2])",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    major, minor = map(int, r.stdout.split())
    return major, minor


def suite(
    snapshot: Path, image: str, assets: Mapping[str, str], packages: Sequence[str], timeout: float
) -> tuple[dict[str, list], float]:
    """Runs the tests a snapshot holds, found by its own discovery (containers_suite.py): one container of the
    benchmark's image in a core slot, on a fresh copy of snapshot without skip_dirs(), each test bounded by timeout, the
    problem's static data (assets: workspace path -> host directory) mounted read-only as the agent's session saw it,
    with a persistent uv cache that this user creates. Returns ({test: [outcome, message]}, the seconds its container
    waited for a slot)."""
    uv = path("cache") / "uv"
    uv.mkdir(parents=True, exist_ok=True)
    with slot() as wait, tempfile.TemporaryDirectory() as td:
        w = Path(td) / "w"
        shutil.copytree(snapshot, w, ignore=shutil.ignore_patterns(*skip_dirs()))
        mounts = []
        for name, host in assets.items():
            (w / name).mkdir(parents=True, exist_ok=True)
            mounts += ["-v", f"{host}:{WORKSPACE}/{name}:ro"]
        spec = json.dumps({"workspace": WORKSPACE, "venv": VENV, "test_packages": list(packages), "timeout": timeout})
        r = subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--user",
                f"{os.getuid()}:{os.getgid()}",
                "-e",
                "HOME=/tmp/h",
                "-e",
                "UV_CACHE_DIR=/cache/uv",
                "-e",
                "UV_LINK_MODE=copy",
                "-v",
                f"{uv}:/cache/uv",
                "-v",
                f"{w}:{WORKSPACE}",
                *mounts,
                "--entrypoint",
                PYTHON,
                image,
                "-c",
                suite_script(),
                spec,
            ],
            capture_output=True,
            text=True,
        )
    if r.returncode:
        raise RuntimeError(f"the test container of {snapshot} exited {r.returncode}: {r.stderr}")
    return json.loads(r.stdout), wait
