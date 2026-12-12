"""The evaluation's adapter to SlopCodeBench's runner: one checkpoint at a time, and the readers of its records.

A checkpoint dir holds what SlopCodeBench's runner leaves for one checkpoint (snapshot/, prompt.txt, diff.json, agent/
with the harness sessions, inference_result.json, evaluation.json, evaluation/, quality_analysis/). It is either an
agent run (run: reval.benchmarks.scb.agent under SlopCodeBench's Python, from a start snapshot or the empty workspace)
or a local state (local_state: files written over the snapshot of another checkpoint dir, evaluated only once it is
committed: evaluate). A trajectory is a chain of checkpoint dirs, each started from the snapshot of the previous one.
Any failure raises.
"""

from __future__ import annotations

import functools
import json
import re
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

import docker
from slop_code.agent_runner.runner import evaluate_agent_snapshot
from slop_code.common import AGENT_DIR_NAME, EVALUATION_FILENAME, QUALITY_DIR, SNAPSHOT_DIR_NAME
from slop_code.entrypoints.config.loader import resolve_environment
from slop_code.evaluation import ProblemConfig
from slop_code.evaluation.collection import TEST_DEPENDENCIES
from slop_code.execution.docker_runtime import DockerEnvironmentSpec, build_base_image

from reval.config import cfg, path
from reval.core import analyser

# what SlopCodeBench's evaluation writes (CorrectnessResults.save, save_quality_metrics); a local state does not
# inherit it
EVALUATION = (EVALUATION_FILENAME, "evaluation", QUALITY_DIR)


def scb() -> Path:
    """The directory of SlopCodeBench on the host (cfg scb.root): repo/, problems/ and its environment."""
    return path("scb", "root")


@functools.cache
def pinned() -> None:
    """Raises unless ReVal's analyser is the scb-check version that SlopCodeBench's metric driver pins
    (SCB_CHECK_VERSION in its source): the cost ReVal lowers is then the cost the benchmark's scores come from."""
    driver = (scb() / "repo/src/slop_code/metrics/checkpoint/driver.py").read_text()
    if (pin := re.search(r'^SCB_CHECK_VERSION = "(.+)"$', driver, re.M)[1]) != analyser.ANALYSER_VERSION:
        raise RuntimeError(
            f"SlopCodeBench's metric driver pins scb-check {pin}, ReVal's analyser is scb-check "
            f"{analyser.ANALYSER_VERSION}"
        )
    if SNAPSHOT_DIR_NAME != analyser.SNAPSHOT_DIR_NAME:
        raise RuntimeError(
            f"SlopCodeBench names a checkpoint's snapshot directory {SNAPSHOT_DIR_NAME!r}, ReVal's analyser "
            f"{analyser.SNAPSHOT_DIR_NAME!r}"
        )


@functools.cache
def problem_config(p: str) -> ProblemConfig:
    return ProblemConfig.from_yaml(scb() / "problems" / p)


def T_of(p: str) -> int:
    """The number of checkpoints of problem p."""
    return len(problem_config(p).checkpoints)


def assets(p: str) -> dict[str, str]:
    """The static data directories of problem p: their path in the workspace (as the specification names them) ->
    the host directory."""
    return {a.path: str(scb() / "problems" / p / a.path) for a in problem_config(p).static_assets.values()}


def timeout(p: str, t: int) -> float:
    """SlopCodeBench's per-test timeout of checkpoint t."""
    return problem_config(p).checkpoints[f"checkpoint_{t}"].timeout


def test_packages(p: str) -> list[str]:
    """The packages SlopCodeBench's runner installs for the tests of problem p: TEST_DEPENDENCIES and the problem's
    own test_dependencies."""
    return list(dict.fromkeys([*TEST_DEPENDENCIES, *(problem_config(p).test_dependencies or [])]))


@functools.cache
def environment() -> DockerEnvironmentSpec:
    return resolve_environment(cfg()["scb"]["environment"])


@functools.cache
def image() -> str:
    """The base image of SlopCodeBench's environment (the image of every sandbox), built by SlopCodeBench when it is
    missing or stale."""
    build_base_image(docker.from_env(), environment())
    return environment().get_base_image()


def template(prompt: str) -> str:
    """SlopCodeBench's prompt template named prompt."""
    return (scb() / "repo/configs/prompts" / f"{prompt}.jinja").read_text()


def snapshot(c: Path) -> Path:
    return c / SNAPSHOT_DIR_NAME


def finished(c: Path) -> bool:
    """Whether checkpoint dir c is evaluated."""
    return (c / EVALUATION_FILENAME).exists()


def run(
    p: str, t: int, start: Path | None, out: Path, harness: str, observers: Sequence[str], prompt: str, cache_key: str
) -> None:
    """Runs checkpoint t of p into checkpoint dir out (kept if it exists) in one fresh agent session from snapshot
    dir start (None: the empty workspace), with the observer URLs, under SlopCodeBench's prompt template `prompt`. Its
    model calls carry the prompt-cache key cache_key (its trajectory's). The checkpoint runs under the Python of
    SlopCodeBench's environment (cfg scb.python). Raises on any failure (see <out>.log)."""
    if out.exists():
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    spec = out.with_name(f"{out.name}.spec.json")
    spec.write_text(
        json.dumps(
            {
                "problem": p,
                "t": t,
                "start": start and str(start),
                "out": str(out),
                "harness": harness,
                "observers": list(observers),
                "prompt": prompt,
                "cache_key": cache_key,
            }
        )
    )
    log = out.with_name(f"{out.name}.log")
    with log.open("a") as f:
        rc = subprocess.run(
            [path("scb", "python"), "-m", "reval.benchmarks.scb.agent", spec], stdout=f, stderr=subprocess.STDOUT
        ).returncode
    if rc:
        raise RuntimeError(f"{out}: checkpoint {t} of {p} failed (infrastructure), see {log}")


def local_state(parent: Path, R: Path, files: dict[str, str]) -> None:
    """Makes checkpoint dir R a copy of parent with files (path -> text) written over its snapshot, without the
    harness sessions of parent (agent/: R ran none) and without EVALUATION, so that it reads as unevaluated until it is
    committed (evaluate). A dir left by a killed attempt is replaced."""
    shutil.rmtree(R, ignore_errors=True)
    shutil.copytree(
        parent, R, symlinks=True, ignore=lambda d, names: (*EVALUATION, AGENT_DIR_NAME) if Path(d) == parent else ()
    )
    for f, text in files.items():
        (snapshot(R) / f).parent.mkdir(parents=True, exist_ok=True)
        (snapshot(R) / f).write_text(text)


def evaluate(p: str, t: int, c: Path) -> None:
    """Evaluates a committed local state at checkpoint t as SlopCodeBench's runner evaluates a checkpoint
    (evaluate_agent_snapshot), into a fresh sibling dir, then moves the outputs in, evaluation.json last: a killed
    evaluation leaves c unevaluated."""
    tmp = c.with_name(f".{c.name}.evaluating")
    shutil.rmtree(tmp, ignore_errors=True)
    pc = problem_config(p)
    evaluate_agent_snapshot(pc.checkpoints[f"checkpoint_{t}"], tmp, snapshot(c), pc, environment())
    for e in sorted(tmp.iterdir(), key=lambda e: (e.name == EVALUATION_FILENAME, e.name)):
        shutil.rmtree(c / e.name, ignore_errors=True)
        e.replace(c / e.name)
    tmp.rmdir()
