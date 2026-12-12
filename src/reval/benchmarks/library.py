"""The configurations on a library benchmark (reval.benchmarks.commit0, reval.benchmarks.sweevo): the loop of
SlopCodeBench (reval.benchmarks.scb.loop.Loop) with the benchmark's own parts replaced (Library). A problem (a Commit0
library, a SWE-EVO transition) has one checkpoint, so the schedule, the cells of the baselines, their further attempts
after a failure (--retry) and the rows are the loop's. With one checkpoint, one of ReVal's configurations is the session
of its baseline followed by one application of ReVal. It therefore runs no session of its own
(Library.reval_trajectory: the recorded cell of the baseline, copied, then pipeline.apply to its state), and each of
ReVal's configurations is compared with its baseline on the same session.

A cell is a checkpoint dir as SlopCodeBench's runner leaves one, <out>/<problem>/s<seed>/<configuration>/checkpoint_1
(for ReVal's configurations t1/harness and t1/c<sha1>), so every reader of a SlopCodeBench cell reads it:
  agent/s1/          the harness session (Library.session: the problem's sandbox on the docker network NET, whose
                     DOCKER-USER rule leaves only the host reachable; the harness's own limits;
                     a harness that raises is an infrastructure failure and the cell is never graded)
  tree/              the end state of the session: its workspace as committed at the end (Snap, with SlopCodeBench's
                     snapshot ignore globs)
  snapshot/          the main code of the tree: the Python files the outcome measures read (Library.main), at their
                     paths in the tree
  official.json, evaluation.json   the outcome of the benchmark's official evaluator (Library.grade), the second in
                     SlopCodeBench's layout
  quality_analysis/  SlopCodeBench's quality records of the snapshot
<out>/<problem>/origin is the starting workspace of the problem as such a cell, with no session.

ReVal on a library is what it is on SlopCodeBench: the refactoring, each transformation accepted by the validator, and
the regression test check (pipeline.apply), with no model call. The program whose cost it measures is the whole main
code of the cell; what it may transform is what the session created or changed (Checkpoint.state). The refactoring
analyses and emits code under the driver's CPython, while the library runs under the interpreter of its image (3.10
for 13 of the 16 libraries of Commit0 lite). So before the workspace's tests, every file the refactoring changed is
compiled by that interpreter (Library.audit): if a file does not compile, the session's state is committed. The
validator reads the main code; the other Python files of the tree (its tests among them) are its context, and the
regression test check runs the tests.

On the host, `python -m reval.benchmarks.library` (once) makes NET with its drop rule.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import functools
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
import traceback
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import jinja2
from slop_code import common
from slop_code.agent_runner.reporting import CheckpointState
from slop_code.evaluation.report import GroupType
from slop_code.execution.snapshot import create_diff_from_directories
from slop_code.metrics import measure_snapshot_quality
from slop_code.metrics.checkpoint.driver import get_checkpoint_metrics
from slop_code.metrics.quality_io import save_quality_metrics

from reval import baselines
from reval.benchmarks import containers
from reval.benchmarks.scb import loop, runs
from reval.config import cached, cfg, lock, once
from reval.core import analyser, regression
from reval.core.scope import frozen_functions, transformable
from reval.harness import base
from reval.workspace import exclude, python_files

NET = "c0net"  # the docker network of the sandboxes; its subnet is the one Docker allocates (rule)
# The configurations of a library run: ReVal follows every baseline, because applying it to a recorded cell costs no
# session. Only the baselines run sessions.
CONFIGURATIONS = (*baselines.BASELINES, *baselines.REVAL)
CHECKPOINT = "checkpoint_1"  # the one checkpoint of a problem, as SlopCodeBench names it
TREE, ORIGIN, OFFICIAL = "tree", "origin", "official.json"  # in a cell; under <out>/<problem>; in a cell
BOX = "box"  # in the staging dir of a session: what its sandbox mounts (the workspace, the benchmark's own mounts)
CORE, REGRESSION = GroupType.CORE.value, GroupType.REGRESSION.value  # SlopCodeBench's test groups
NO_ENTRY = ""  # the entry file for measure_snapshot_quality: a library has none (totals over every file)
# a script that compiles every file given with the interpreter that runs it, and prints one line per file that does
# not compile
COMPILE = (
    "import sys\nfor f in sys.argv[1:]:\n    try:\n        compile(open(f, 'rb').read(), f, 'exec')\n"
    "    except SyntaxError as e:\n        print(f'{f}: {e.msg} (line {e.lineno})')\n"
)


def sh(*cmd: object, **kw: object) -> subprocess.CompletedProcess:
    """Runs a command; raises if it fails."""
    return subprocess.run([str(c) for c in cmd], check=True, text=True, **kw)


def out(*cmd: object, **kw: object) -> str:
    """The standard output of a command, stripped; raises if it fails."""
    return sh(*cmd, capture_output=True, **kw).stdout.strip()


def prepare() -> None:
    """Makes the network NET and inserts its DOCKER-USER drop rule."""
    sh("docker", "network", "create", NET, capture_output=True)
    sh("sudo", "-n", "iptables", "-I", *rule())


def rule() -> tuple[str, ...]:
    """The DOCKER-USER drop rule of NET: everything Docker would forward from the subnet of NET."""
    sub = out("docker", "network", "inspect", "-f", "{{(index .IPAM.Config 0).Subnet}}", NET)
    return ("DOCKER-USER", "-s", sub, "-j", "DROP")


def official(problem: str) -> contextlib.AbstractContextManager[None]:
    """Allows one official evaluation of a problem at a time on this host, across threads and processes
    (reval.config.lock). An official evaluator names its container or its image by the problem, and the
    sessions of a run, the applications of ReVal (one process each) and a second grading may grade the same problem at
    the same time."""
    return lock(f"official.{problem}")


@functools.cache
def text(script: Path) -> str:
    """The text of a script of this package, read once per process."""
    return script.read_text()


def inner(python: Path, script: Path, cwd: Path, *args: object) -> object:
    """What a benchmark's own code answers: the JSON document that the adapter's inner script (commit0_inner.py,
    sweevo_inner.py) prints for args, run from cwd by the Python of the benchmark's own environment."""
    return json.loads(out(python, "-c", text(script), *args, cwd=cwd))


def chown(R: Path, image: str) -> None:
    """Gives R (written as root by the root sandbox of the session) back to this user."""
    sh(
        "docker",
        "run",
        "--rm",
        "-v",
        f"{R}:/r",
        "--entrypoint",
        "chown",
        image,
        "-R",
        f"{os.getuid()}:{os.getgid()}",
        "/r",
    )


def prompt(baseline: str, task: str) -> str:
    """The prompt of a baseline for the task of a problem: the task alone; for anti_slop, SlopCodeBench's anti_slop
    template (as for a first checkpoint) rendered with the task as its specification, without the lines that
    SlopCodeBench's base template (cfg scb.prompt) also has, which are no part of the anti-slop treatment."""
    if baseline != "anti_slop":
        return task

    def render(template: str) -> tuple[str, str, str]:
        rendered = jinja2.Template(runs.template(template)).render(is_continuation=False, spec=task)
        return rendered.partition("Your task is:")

    head, sep, tail = render("anti_slop")
    solve = set(render(cfg()["scb"]["prompt"])[0].split("\n"))
    return "\n".join(line for line in head.split("\n") if not (line and line.removeprefix("- ") in solve)) + sep + tail


GIT_ID = ("-c", "user.name=reval", "-c", "user.email=reval@localhost")  # the author of the commits made here
HOOKS = ("-c", "core.hooksPath=/dev/null")  # a scratch repository runs no hook of the host's git configuration


class Snap:
    """The history of a workspace in a git directory outside it (with SlopCodeBench's snapshot ignore globs)."""

    def __init__(self, R: Path, ws: Path) -> None:
        self.git, self.ws = R / "snap.git", ws
        self.cmd("init", "-q")
        (self.git / "info").mkdir(exist_ok=True)  # git makes it only if its templates hold one
        (self.git / "info/exclude").write_text("".join(g + "\n" for g in exclude()))

    def cmd(self, *a: str) -> str:
        """The output of a git command on this history."""
        return out(
            "git", "-c", "safe.directory=*", *GIT_ID, *HOOKS, f"--git-dir={self.git}", f"--work-tree={self.ws}", *a
        )

    def take(self) -> str:
        """Commits the workspace and returns the commit."""
        self.cmd("add", "-A", ".")
        self.cmd("commit", "-q", "--allow-empty", "-m", "snapshot")
        return self.cmd("rev-parse", "HEAD")

    def export(self, commit: str, dest: Path) -> None:
        """Extracts the tree of a commit into a new directory dest."""
        dest.mkdir()
        sh(
            "bash",
            "-c",
            f"set -o pipefail; git --git-dir={shlex.quote(str(self.git))} archive {commit} "
            f"| tar -x -C {shlex.quote(str(dest))}",
        )


@dataclasses.dataclass(frozen=True)
class Checkpoint(loop.Checkpoint):
    """The one checkpoint of problem p in a trajectory of one of ReVal's configurations: loop.Checkpoint over the
    cells of a library benchmark (bench)."""

    bench: Library

    def state(self, R: Path) -> dict:
        """The state of a cell: its dir; its files, the whole program of the cell (every main file that the analyser
        reads and CPython parses), so that the cost ReVal lowers is the cost the outcome reports (the analyser's
        flagged lines and clones relate files: a cost over the changed files alone can fall while the cost of the
        program rises); the frozen functions among them, those the session neither created nor changed
        (scope.frozen_functions against the starting workspace); its context, the other Python files of the tree
        (tests, files the analyser does not read, analysed files CPython does not parse). Its interpreter is the one
        the problem's code and tests run under (Library.python)."""
        files = transformable(analyser.program(runs.snapshot(R)))
        frozen = frozen_functions(files, analyser.program(runs.snapshot(self.bench.origin(self.p))))
        tree = R / TREE
        other = sorted(set(map(Path, python_files(str(tree)))) - {tree / f for f in files})
        return {
            "run": str(R),
            "files": files,
            "context": {f.relative_to(tree).as_posix(): f.read_text(errors="replace") for f in other},
            "frozen": frozen,
            "python": containers.version(*self.bench.python(self.p)),
        }

    def place(self, parent: dict, files: dict[str, str]) -> dict:
        """The state of parent with files written over its tree and its snapshot, at c<sha1>."""
        R = self.base / f"c{hashlib.sha1(json.dumps([parent['run'], sorted(files.items())]).encode()).hexdigest()}"

        def make(tmp: Path) -> None:
            for d in (TREE, common.SNAPSHOT_DIR_NAME):
                shutil.copytree(Path(parent["run"]) / d, tmp / d, symlinks=True)
                for f, text in files.items():
                    (tmp / d / f).write_text(text)

        once(R, make)
        return self.state(R)

    def audit(self, b: dict, x: dict) -> dict:
        """The regression test check of state x against the session's state b (Library.audit), made once and recorded
        beside x."""
        R = Path(x["run"])
        changed = sorted(f for f, t in x["files"].items() if b["files"].get(f) != t)
        return cached(R.with_name(f"{R.name}.audit.json"), lambda: self.bench.audit(self.p, Path(b["run"]), R, changed))


class Library(loop.Loop):
    """A run on a library benchmark. A subclass gives:
    task(p)        the task prompt of problem p
    sandbox(p, box)  the base.Sandbox of the problem, with its workspace and mounts under box
    fill(p, ws)    the starting workspace, written to ws
    python(p)      (docker image, interpreter) under which the problem's code runs
    main(p, path)  whether a file of the tree is main code
    tests(p, cell) the workspace's own tests on the tree of a cell: test -> [outcome, message]
    grade(p, cell) the official evaluator on the tree of a cell: its outcome verbatim and, per SlopCodeBench test
                   group, the official tests: test -> passed
    missing(p, cell)  the benchmark's rule for a graded cell that has no measurable outcome"""

    def __init__(self, out: Path, retry: bool) -> None:
        super().__init__(out, None, retry)

    def T(self, p: str) -> int:
        """A problem has one checkpoint."""
        return 1

    def reval_trajectory(self, p: str, seed: int, configuration: str) -> None:
        """One of ReVal's configurations on problem p: the graded cell of its baseline (checkpoint_1 of
        baselines.REVAL[configuration]) is copied to t1/harness, ReVal is applied once to it (pipeline.apply) and the
        committed state is graded by the official evaluator. The row is that of loop.Loop.reval_trajectory, written
        once graded: its tokens and session seconds are those of the baseline's cell (loop.spent reads the copy), the
        seconds of the refactoring and of the regression test check are its own."""
        d = self.out / p / f"s{seed}" / configuration
        if (d / "steps.jsonl").exists():
            return
        iface = self.interface(p, 1, d)
        h = once(
            iface.base / "harness",
            lambda tmp: shutil.copytree(
                self.out / p / f"s{seed}" / baselines.REVAL[configuration] / CHECKPOINT, tmp, symlinks=True
            ),
        )
        r = {"t": 1, "harness": self.harness, **loop.pipeline.apply(iface, iface.state(h)), "b": str(h)}
        r["spent"] = loop.spent(r)
        x = Path(r["run"])
        if not runs.finished(x):
            self.evaluate(p, 1, x)
        loop.append(d / "steps.jsonl", r | {"hidden": loop.hidden(x), "hidden_b": loop.hidden(h)})

    def ready(self) -> None:
        """Checks that the drop rule of NET is in place (`iptables -C` fails without it, as after a reboot: run
        prepare)."""
        sh("sudo", "-n", "iptables", "-C", *rule(), capture_output=True)

    def interface(self, p: str, t: int, d: Path) -> Checkpoint:
        """The Interface of the one checkpoint of p in the trajectory dir d."""
        return Checkpoint(p, t, d / f"t{t}", self)

    def origin(self, p: str) -> Path:
        """The starting workspace of the problem as a cell (tree, snapshot), made once: what a session starts from, and
        what the program and the diff of a cell are read against."""

        def make(tmp: Path) -> None:
            tmp.mkdir()
            ws = tmp / BOX
            self.fill(p, ws)
            snap = Snap(tmp, ws)
            snap.export(snap.take(), tmp / TREE)
            shutil.rmtree(ws)
            self.write_snapshot(p, tmp)

        return once(self.out / p / ORIGIN, make)

    def write_snapshot(self, p: str, c: Path) -> None:
        """Writes the snapshot of cell c: the Python files of its tree that scb-check walks
        (reval.workspace.python_files) and that are the benchmark's main code (main), at their paths in the tree."""
        runs.snapshot(c).mkdir()
        for f in python_files(str(c / TREE)):
            rel = os.path.relpath(f, c / TREE)
            if self.main(p, rel):
                (runs.snapshot(c) / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(f, runs.snapshot(c) / rel)

    def session(
        self, p: str, t: int, start: Path | None, out: Path, observers: list[str], baseline: str, cache_key: str
    ) -> None:
        """Runs one harness session of problem p into cell out (kept if it exists), from the starting workspace of the
        problem, under the baseline's prompt (prompt), with the observer URLs and the prompt-cache key of
        its trajectory; then grades it (evaluate). The cell is made under <out>.part (the one a killed attempt left is
        removed first) and renamed once graded, so out exists if and only if the cell is done."""
        if out.exists():
            return
        stage = out.with_name(f"{out.name}.part")
        box = self.sandbox(p, stage / BOX)
        if stage.exists():
            chown(stage, box.image)
            shutil.rmtree(stage)
        (stage / BOX).mkdir(parents=True)
        self.fill(p, box.workspace)
        snap = Snap(stage, box.workspace)
        base.get(self.harness).session(
            box, prompt(baseline, self.task(p)), observers, stage / common.AGENT_DIR_NAME / "s1", cache_key
        )
        commit = snap.take()
        chown(stage, box.image)
        snap.export(commit, stage / TREE)
        shutil.rmtree(stage / BOX)
        self.write_snapshot(p, stage)
        self.evaluate(p, t, stage)
        stage.rename(out)

    def evaluate(self, p: str, t: int, c: Path) -> None:
        """Grades cell c with the benchmark's official evaluator (grade) and leaves it as SlopCodeBench's runner leaves
        an evaluated checkpoint: OFFICIAL (the official outcome verbatim), quality_analysis/ (SlopCodeBench's quality
        metrics of its snapshot) and, last, evaluation.json in SlopCodeBench's layout: per test group the official
        tests by outcome and the pass and total counts of the group, so that SlopCodeBench's pass rates are the
        official ones."""
        official, groups = self.grade(p, c)
        (c / OFFICIAL).write_text(json.dumps(official))
        save_quality_metrics(c, *measure_snapshot_quality(NO_ENTRY, runs.snapshot(c)))
        (c / common.EVALUATION_FILENAME).write_text(
            json.dumps(
                {
                    "tests": {
                        f"{CHECKPOINT}-{g}": {
                            "passed": sorted(k for k, ok in by.items() if ok),
                            "failed": sorted(k for k, ok in by.items() if not ok),
                            "skipped": [],
                        }
                        for g, by in groups.items()
                    },
                    "pass_counts": {g: sum(by.values()) for g, by in groups.items()},
                    "total_counts": {g: len(by) for g, by in groups.items()},
                }
            )
        )

    def reports(self, cells: list[tuple[Path, Path | None]], p: str, sub: Path) -> list[dict]:
        """SlopCodeBench's own checkpoint record (get_checkpoint_metrics) of the one cell of the problem, laid out at
        sub as loop.Loop.reports lays out a checkpoint. Its diff.json is computed from the starting main code of the
        problem (origin: what its session started from)."""
        [(c, _)] = cells
        m = sub / CHECKPOINT
        shutil.rmtree(sub, ignore_errors=True)
        m.mkdir(parents=True)
        for e in c.iterdir():
            (m / e.name).symlink_to(e.resolve())
        (m / common.DIFF_FILENAME).write_text(
            create_diff_from_directories(
                from_dir=runs.snapshot(self.origin(p)), to_dir=runs.snapshot(c)
            ).model_dump_json(indent=2)
        )
        return [
            {
                "problem": p,
                "checkpoint": CHECKPOINT,
                "path": str(sub),
                "idx": 1,
                "state": CheckpointState.RAN,
                **get_checkpoint_metrics(m, is_first=True, is_last=True),
            }
        ]

    def suite(self, p: str, c: Path) -> tuple[dict[str, list], float]:
        """The suite runner for regression.audit: the workspace's own tests on cell c (tests), in one core slot."""
        with containers.slot() as wait:
            return self.tests(p, c), wait

    def audit(self, p: str, b: Path, x: Path, changed: list[str]) -> dict:
        """The regression test check of cell x against the session's cell b, where the problem's code runs. First,
        every program file that x changed is compiled by the benchmark's own interpreter (python; COMPILE in its image
        on the snapshot of x): the refactoring analysed and emitted it under the driver's CPython, and a file that the
        problem's interpreter does not compile refutes x (the record then lists the files and their errors under
        "differ", and no test is run). Then the workspace's tests are compared (regression.audit over suite)."""
        t0 = time.monotonic()
        image, python = self.python(p)
        if bad := out(
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "-v",
            f"{runs.snapshot(x)}:/x:ro",
            "-w",
            "/x",
            "--entrypoint",
            python,
            image,
            "-c",
            COMPILE,
            *changed,
        ).splitlines():
            return {"tests": 0, "differ": bad, "volatile": [], "secs": time.monotonic() - t0, "wait": 0.0}
        return regression.audit(lambda c: self.suite(p, c), b, x)

    def row(self, p: str, s: int, a: str, x: list[loop.Committed]) -> dict:
        """The row of the trajectory (loop.Loop.row) with the official outcome of its committed cell ("official"). A
        cell that the benchmark's missing-cell rule excludes has no measure: {"missing": true} (reval.evaluate then
        leaves its problem out for every configuration)."""
        c = x[-1].dir
        if self.missing(p, c):
            return {"problem": p, "seed": s, "arm": a, "harness": self.harness, "missing": True}
        return super().row(p, s, a, x) | {"official": json.loads((c / OFFICIAL).read_text())}


def cli(name: str, bench: type[Library], problems: Callable[[], list[str]], prepare: Callable[[], None]) -> None:
    """The command line of library benchmark `name` (reval.benchmarks.<name>): prepare | run --out D [--retry] |
    apply --out D | score --out D.
    run    the sessions of every baseline on every problem, with the seed label of the benchmark (cfg <name>.seed)
           and D/protocol.json as for a SlopCodeBench run; --retry attempts again the sessions whose last attempt
           failed (loop.cell)
    apply  each of ReVal's configurations on every problem for which the cell of its baseline is graded, one
           process per application (the regression test checks share the host's core slots, containers.slot); once
           all have ended, the traceback of every failure is printed and the command fails
    score  D/rows.jsonl over CONFIGURATIONS"""
    ap = argparse.ArgumentParser(prog=f"reval.benchmarks.{name}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prepare", help="prepare the benchmark on this host, once")
    for cmd, text in (
        ("run", "run, or resume, the sessions of the baselines"),
        ("apply", "apply ReVal to every graded session of the baselines"),
        ("score", "write rows.jsonl"),
    ):
        sub.add_parser(cmd, help=text).add_argument("--out", type=Path, required=True, help="the directory of the run")
    sub.choices["run"].add_argument(
        "--retry",
        action="store_true",
        help="attempt again the sessions whose last attempt failed (after reading the errors in their faults.jsonl)",
    )
    a = ap.parse_args()
    if a.cmd == "prepare":
        return prepare()
    seed = cfg()[name]["seed"]
    run = bench(a.out, a.cmd == "run" and a.retry)
    if a.cmd == "run":
        return run.run(problems(), seed, baselines.BASELINES)
    if a.cmd == "score":
        return run.score(problems(), seed, CONFIGURATIONS)
    run.ready()
    steps = [
        (p, seed, configuration)
        for p in problems()
        for configuration, baseline in baselines.REVAL.items()
        if runs.finished(a.out / p / f"s{seed}" / baseline / CHECKPOINT)
    ]
    with ProcessPoolExecutor(os.cpu_count()) as ex:
        futures = [ex.submit(run.reval_trajectory, *k) for k in steps]
    errors = [(k, e) for k, f in zip(steps, futures, strict=True) if (e := f.exception()) is not None]
    for k, e in errors:
        print(f"--- failed: {k!r}", "".join(traceback.format_exception(e)), sep="\n", file=sys.stderr, flush=True)
    if errors:
        raise SystemExit(f"{len(errors)} of {len(steps)} applications of ReVal failed")


if __name__ == "__main__":
    argparse.ArgumentParser(
        prog="reval.benchmarks.library",
        description="Make the docker network of the library benchmarks' sandboxes, with its drop rule.",
    ).parse_args()
    prepare()
