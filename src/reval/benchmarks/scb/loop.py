"""The configurations of a registered run (cfg scb.runs) on SlopCodeBench's problems: one trajectory per (problem, seed, configuration),
under the run's harness (reval.harness).

  python -m reval.benchmarks.scb.loop <run> --out <dir>            (run: a key of cfg scb.runs)
  python -m reval.benchmarks.scb.loop <run> --out <dir> --retry    (attempt failed sessions again: cell)
  python -m reval.benchmarks.scb.loop <run> --out <dir> --score

<out>/protocol.json holds the seed of the schedule and the number of blocks run at once (blocks). Every configuration
runs under the harness's own limits. A block is (problem, seed): its configurations start together in a seeded order,
and blocks start in a seeded order, `blocks` of them at once (Loop.run; the schedule is recorded in
<out>/schedule.jsonl).

Configurations (reval.baselines). The baselines are just_solve and anti_slop (SlopCodeBench's prompt templates,
orlanski2026slopcodebench) and mitl_c and monitor_cleanup (just_solve with their observers,
reval.baselines.observers). Each of ReVal's configurations follows one baseline (baselines.REVAL: reval after the
sessions of just_solve, reval_anti_slop after those of anti_slop, and so on): per checkpoint t, that baseline's
harness session from the previously committed snapshot, then one application of ReVal (reval.core.pipeline.apply) to
the snapshot the session wrote (Checkpoint is its Interface): the refactoring, each transformation accepted by the
validator, and the regression test check, with no model call. An agent run is one fresh harness session of one
checkpoint through SlopCodeBench's runner (runs.run), started from the previously committed snapshot; a snapshot ReVal
commits is evaluated as SlopCodeBench's runner evaluates a checkpoint (runs.evaluate). The model calls of a trajectory
(those of its harness sessions and of its observers) go to the model endpoint (cfg endpoint) with the trajectory's
own prompt-cache key (Loop.cache_key): no two trajectories share a prompt cache.

Layout: <out>/<problem>/s<seed>/<configuration>/ holds, for a baseline, checkpoint_<t>/. For one of ReVal's
configurations it holds per checkpoint t<t>/ with `harness` (the checkpoint dir of the harness session: the snapshot
before, b) and c<sha1> (the checkpoint dir of the snapshot after, with c<sha1>.audit.json the record of its regression
test check), and steps.jsonl (one row per committed checkpoint; the hidden-test pass counts of b and of the committed
snapshot are appended once evaluated). A failure raises after all trajectories have returned; running the command
again resumes in place from the records.

Scoring (--score, Loop.score) writes <out>/rows.jsonl, one row per trajectory (Loop.row): SlopCodeBench's own
checkpoint records over its depth (Loop.reports, laid out at <configuration>/scb_t<depth>), per checkpoint its tokens,
seconds and hidden tests by outcome and, for ReVal's configurations, the same for the snapshots before and the cost by
item, as reval.evaluate reads them. It raises while a trajectory is incomplete.

The keys of the rows of steps.jsonl, rows.jsonl and schedule.jsonl are a frozen on-disk format; they keep the names
"arm" (a configuration), "host" (the refactoring), "audit" (the regression test check), "b" (the snapshot before),
"moves_kept" (the committed transformations) and "units" (reuse).
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import dataclasses
import functools
import hashlib
import itertools
import json
import math
import random
import shutil
import sys
import time
import traceback
from collections.abc import Callable, Iterable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml
from scb_check.models import HIGH_COMPLEXITY_THRESHOLD
from slop_code import common
from slop_code.agent_runner.reporting import CheckpointState
from slop_code.common import EVALUATION_FILENAME, QUALITY_DIR
from slop_code.entrypoints.evaluation.metrics import create_problem_reports
from slop_code.execution.snapshot import create_diff_from_directories

from reval import baselines
from reval.benchmarks import containers
from reval.benchmarks.scb import runs
from reval.config import append, cached, cfg, last, once, split
from reval.core import analyser, pipeline, regression
from reval.core.scope import source, transformable
from reval.harness import base, observe

# On SlopCodeBench ReVal follows just_solve, anti_slop and mitl_c.
CONFIGURATIONS = (*baselines.BASELINES, "reval", "reval_anti_slop", "reval_mitl_c")


@dataclasses.dataclass(frozen=True)
class Run:
    """A registered run (cfg scb.runs): its problems, the seed label of its trajectories and the cap on the checkpoints
    of a trajectory (None: every checkpoint)."""

    problems: list[str]
    seed: int
    cap: int | None


def registered(name: str) -> Run:
    """The run registered under name in cfg scb.runs."""
    r = cfg()["scb"]["runs"][name]
    return Run(split(r["split"], r["inspected"]), r["seed"], r["checkpoints"])


@dataclasses.dataclass(frozen=True)
class Committed:
    """A committed checkpoint of a trajectory: its checkpoint dir, its tokens, its seconds, and its row of steps.jsonl
    (None for a baseline)."""

    dir: Path
    tokens: dict[str, int]
    secs: float
    step: dict | None


@dataclasses.dataclass(frozen=True)
class Checkpoint:
    """Checkpoint t of problem p in a trajectory of one of ReVal's configurations (base: its dir t<t>): the Interface
    that pipeline.apply calls."""

    p: str
    t: int
    base: Path

    def state(self, R: Path) -> dict:
        """The state of a checkpoint dir: its dir; its files, the Python files of its program that the analyser reads
        and CPython parses (scope.transformable); its context, the analysed files CPython does not parse. Nothing is
        frozen: the session's workspace is the whole program, and the agent wrote all of it. Its interpreter is the
        one of the benchmark's image, under which the workspace's tests run (containers.suite)."""
        program = analyser.program(runs.snapshot(R))
        files = transformable(program)
        return {
            "run": str(R),
            "files": files,
            "context": {f: t for f, t in program.items() if f not in files},
            "frozen": frozenset(),
            "python": containers.version(runs.image(), containers.PYTHON),
        }

    def place(self, parent: dict, files: dict[str, str]) -> dict:
        """The state of parent with files written over its snapshot (runs.local_state), at c<sha1>."""
        R = self.base / f"c{hashlib.sha1(json.dumps([parent['run'], sorted(files.items())]).encode()).hexdigest()}"
        once(R, lambda tmp: runs.local_state(Path(parent["run"]), tmp, files))
        return self.state(R)

    def audit(self, b: dict, x: dict) -> dict:
        """The regression test check of state x against b (regression.audit), made once and recorded beside x."""
        R = Path(x["run"])
        suite = functools.partial(
            containers.suite,
            image=runs.image(),
            assets=runs.assets(self.p),
            packages=runs.test_packages(self.p),
            timeout=runs.timeout(self.p, self.t),
        )
        return cached(
            R.with_name(f"{R.name}.audit.json"),
            lambda: regression.audit(suite, runs.snapshot(Path(b["run"])), runs.snapshot(R)),
        )


@contextlib.contextmanager
def cell(faults: Path, t: int, log: Path, stage: Path, retry: bool) -> Iterator[None]:
    """Runs checkpoint t of a trajectory as one cell. An attempt that raises is recorded in `faults` (its time span
    and its error: the traceback and what the cell's log gained during the attempt), its staging dir is kept beside
    the next attempt as <stage>.fault<n>, and the error is raised again. A cell whose last attempt was recorded is
    attempted again only when retry is set, and otherwise raises with the recorded error. Whether to retry is a
    person's decision after reading that error: a fault of the model endpoint (an error status, a connection that
    broke off) is a reason to; timeouts, crashes, out-of-memory kills and refusals of the model end a session normally
    and are outcomes, which are committed and never reach this point. Recording the fault here is that rule: a cell
    whose session failed is never scored."""
    prior = [r for r in map(json.loads, faults.read_text().splitlines()) if r["t"] == t] if faults.exists() else []
    if prior and not retry:
        raise RuntimeError(
            f"{faults.parent} checkpoint {t}: its last attempt failed and is not attempted again "
            f"without --retry:\n{prior[-1]['error']}"
        )
    start, offset = time.time(), log.stat().st_size if log.exists() else 0
    try:
        yield
    except Exception as e:
        error = "".join(traceback.format_exception(e))
        if log.exists():
            error += log.read_text(errors="replace")[offset:]
        if stage.exists():
            stage.rename(stage.with_name(f"{stage.name}.fault{len(prior) + 1}"))
        append(faults, {"t": t, "start": start, "end": time.time(), "error": error})
        raise


def run_all(fn: Callable, items: Iterable, workers: int) -> list:
    """Calls fn on every item, `workers` at once, and returns the results in order. Once all have ended, the
    traceback of every failure is printed and the first failure is raised."""
    items = list(items)
    with ThreadPoolExecutor(workers) as ex:
        futures = [ex.submit(fn, x) for x in items]
    errors = [(x, e) for x, f in zip(items, futures, strict=True) if (e := f.exception()) is not None]
    for x, e in errors:
        print(f"--- failed: {x!r}", "".join(traceback.format_exception(e)), sep="\n", file=sys.stderr, flush=True)
    if errors:
        raise errors[0][1]
    return [f.result() for f in futures]


def schedule(seed: int, problems: Sequence[str], configurations: Sequence[str]) -> list[tuple[str, list[str]]]:
    """The schedule of a run under the seed of its protocol: its blocks (one per problem) in their start order, each
    with the start order of its configurations. Every random choice of a run is made here, from that seed."""
    rng = random.Random(seed)
    blocks = list(problems)
    rng.shuffle(blocks)
    return [(p, rng.sample(configurations, len(configurations))) for p in blocks]


def chained(chain: list[Path]) -> list[tuple[Path, Path | None]]:
    """The cells of a chain of committed checkpoint dirs: each with the snapshot of the previous one (Loop.reports)."""
    return [(c, runs.snapshot(chain[k - 1]) if k else None) for k, c in enumerate(chain)]


def mass(c: Path) -> float:
    """The high-complexity mass of a checkpoint dir: the sum of CC·√SLOC over the functions of SlopCodeBench's
    quality records (quality_analysis/symbols.jsonl) whose cyclomatic complexity is above scb-check's threshold."""
    rows = map(json.loads, (c / QUALITY_DIR / "symbols.jsonl").read_text().splitlines())
    return sum(
        r["complexity"] * math.sqrt(r["sloc"])
        for r in rows
        if r["type"] in ("function", "method") and r["complexity"] > HIGH_COMPLEXITY_THRESHOLD
    )


def tests(c: Path) -> dict[str, list[list]]:
    """The hidden tests of a checkpoint dir by outcome (evaluation.json): "passed", and "failed" (failed or skipped:
    not passed, as SlopCodeBench's pass counts read them), each [checkpoint k, test name]. A test is named by the
    checkpoint whose specification it belongs to, under the Regression group of every later checkpoint."""
    ev = json.loads((c / EVALUATION_FILENAME).read_text())

    def name(group: str, test: str) -> list:
        return [int(group.split("-")[0].removeprefix("checkpoint_")), test]

    return {
        "passed": sorted(name(g, n) for g, v in ev["tests"].items() for n in v["passed"]),
        "failed": sorted(name(g, n) for g, v in ev["tests"].items() for n in v["failed"] + v["skipped"]),
    }


def hidden(c: Path) -> dict[str, dict]:
    """The hidden-test pass and total counts of an evaluated checkpoint dir, as a row of steps.jsonl holds them."""
    ev = json.loads((c / EVALUATION_FILENAME).read_text())
    return {"pass": ev["pass_counts"], "total": ev["total_counts"]}


def calls(files: dict[str, str]) -> set[tuple[str, str, str]]:
    """The calls of a plain name in the program: (file, the qualname of the innermost analyser function holding the
    call or "", the name called)."""
    functions = analyser.functions(files)
    out = set()
    for f, text in files.items():
        for n in ast.walk(ast.parse(text)):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
                held = [u for u in functions if u.path == f and u.start <= n.lineno <= u.end]
                out.add((f, min(held, key=lambda u: u.end - u.start).qualname if held else "", n.func.id))
    return out


def reuse(x_prev: dict[str, str], b_prev: dict[str, str], b: dict[str, str]) -> dict[str, int]:
    """Whether the next session reuses the functions ReVal extracted. x_prev and b_prev are the snapshots after and
    before ReVal at checkpoint t - 1, b the snapshot the session of checkpoint t wrote. "created": the functions ReVal
    created at t - 1 (in x_prev, not in b_prev); "kept": how many of them b keeps unchanged; "edges_added": the calls
    of them that the session added (a calling function and the name of a created function, in b and not in x_prev)."""
    ux, ub = source(x_prev), source(b)
    created = ux.keys() - source(b_prev).keys()
    return {
        "created": len(created),
        "kept": sum(ub.get(u) == ux[u] for u in created),
        "edges_added": sum((f, name) in created for f, _, name in calls(b) - calls(x_prev)),
    }


def tokens(u: dict) -> dict[str, int]:
    """The tokens of a session record: uncached input, cached input, output. The prompt tokens of its observers count
    as uncached input and their completion tokens as output."""
    return {
        "uncached": u["uncached"] + u["observer_prompt"],
        "cached": u["cached"],
        "output": u["output"] + u["observer_completion"],
    }


def spent(r: dict) -> dict:
    """The cost by item of a row of steps.jsonl. tokens: those of its harness session (ReVal makes no model call).
    secs: "session", the recorded wall-clock time of the session; "host", the seconds of the refactoring; "audit",
    those of the regression test check. wait: of the check's seconds, those its containers waited for a core slot."""
    u, audit = base.usage(Path(r["b"])), r["audit"]["secs"] if r["audit"] else 0.0
    return {
        "tokens": {"session": tokens(u)},
        "secs": {"session": u["secs"], "host": r["secs"] - audit, "audit": audit},
        "wait": r["wait"],
    }


class Loop:
    """A run on SlopCodeBench under the harness of the evaluation (cfg harness). What belongs to the benchmark is in T,
    ready, interface, session, evaluate and reports: the loop of another benchmark overrides those."""

    def __init__(self, out: Path, cap: int | None, retry: bool = False) -> None:
        runs.pinned()
        self.out, self.harness, self.cap, self.retry = out, cfg()["harness"], cap, retry

    def ready(self) -> None:
        """Builds the benchmark's sandbox image, before any trajectory starts."""
        runs.image()

    def interface(self, p: str, t: int, d: Path) -> Checkpoint:
        """The Interface of checkpoint t of p in the trajectory dir d of one of ReVal's configurations."""
        return Checkpoint(p, t, d / f"t{t}")

    def session(
        self, p: str, t: int, start: Path | None, out: Path, observers: list[str], baseline: str, cache_key: str
    ) -> None:
        """Runs one harness session of checkpoint t of p into checkpoint dir out, from the snapshot of checkpoint dir
        start (None: the empty workspace), under the baseline's prompt template (anti_slop: SlopCodeBench's template
        of that name; every other baseline: cfg scb.prompt)."""
        runs.run(
            p,
            t,
            start and runs.snapshot(start),
            out,
            self.harness,
            observers,
            "anti_slop" if baseline == "anti_slop" else cfg()["scb"]["prompt"],
            cache_key,
        )

    def evaluate(self, p: str, t: int, c: Path) -> None:
        """Evaluates a snapshot ReVal committed as the benchmark evaluates a checkpoint."""
        runs.evaluate(p, t, c)

    def reports(self, cells: list[tuple[Path, Path | None]], p: str, sub: Path) -> list[dict]:
        """SlopCodeBench's own checkpoint records (create_problem_reports) of the checkpoint dirs 1..n, each given
        with the snapshot its session started from (None: the empty workspace), laid out at `sub` as SlopCodeBench's
        runner lays out a problem. Each diff.json is computed from that start, because SlopCodeBench diffs a
        checkpoint against the workspace its session started from."""
        d, pc = sub / p, runs.problem_config(p)
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
        (d / common.PROBLEM_CONFIG_NAME).write_text(
            yaml.dump(common.serialize_path_dict(pc.model_dump(mode="json")), indent=2, sort_keys=True)
        )
        for k, (c, start) in enumerate(cells, 1):
            m = d / f"checkpoint_{k}"
            m.mkdir()
            for e in c.iterdir():
                if e.name != common.DIFF_FILENAME:
                    (m / e.name).symlink_to(e.resolve())
            (m / common.DIFF_FILENAME).write_text(
                create_diff_from_directories(from_dir=start, to_dir=runs.snapshot(c)).model_dump_json(indent=2)
            )
        states = {f"checkpoint_{k}": CheckpointState.RAN for k in range(1, len(cells) + 1)}
        (d / common.RUN_INFO_FILENAME).write_text(yaml.safe_dump({"summary": {"checkpoints": states}}))
        return create_problem_reports(d, pc)[0]

    def T(self, p: str) -> int:
        """The length of a trajectory: the checkpoints of problem p, at most the cap of the run."""
        return runs.T_of(p) if self.cap is None else min(self.cap, runs.T_of(p))

    def cache_key(self, p: str, seed: int, configuration: str) -> str:
        """The prompt-cache key of trajectory (p, seed, configuration) under the harness of this run, sent with every
        model call of the trajectory: a hash of its name, within the 64 characters an endpoint allows. The hashed
        document is [name, null]: the form of the keys the evaluation sent."""
        trajectory = f"{p}.{self.harness}.s{seed}.{configuration}"
        return hashlib.sha1(json.dumps([trajectory, None]).encode()).hexdigest()

    # ---------- trajectories ----------

    def reval_trajectory(self, p: str, seed: int, configuration: str) -> None:
        """The trajectory of one of ReVal's configurations. Per checkpoint t: the harness session of its baseline
        (baselines.REVAL[configuration], with that baseline's observers, as baseline_trajectory runs it) from the
        previously committed snapshot into t<t>/harness, then one application of ReVal (pipeline.apply) to the
        snapshot b the session wrote. The row, with its cost by item (spent), is appended to steps.jsonl; then b and
        the committed snapshot are evaluated as SlopCodeBench's runner evaluates a checkpoint, and the row is
        appended again with their hidden-test pass counts."""
        d = self.out / p / f"s{seed}" / configuration
        d.mkdir(parents=True, exist_ok=True)
        done = last(d / "steps.jsonl", lambda r: r["t"])
        key = self.cache_key(p, seed, configuration)
        observers = [observe.url(o) for o in baselines.observers(baselines.REVAL[configuration], key)]
        parent = None
        for t in range(1, self.T(p) + 1):
            iface = self.interface(p, t, d)
            h = iface.base / "harness"
            if t not in done or "hidden" not in done[t]:
                with cell(
                    d / "faults.jsonl", t, h.with_name(f"{h.name}.log"), h.with_name(f"{h.name}.part"), self.retry
                ):
                    if t not in done:
                        self.session(p, t, parent, h, observers, baselines.REVAL[configuration], key)
                        done[t] = {
                            "t": t,
                            "harness": self.harness,
                            **pipeline.apply(iface, iface.state(h)),
                            "b": str(h),
                        }
                        done[t]["spent"] = spent(done[t])
                        append(d / "steps.jsonl", done[t])
                    for k in ("b", "run"):
                        c = Path(done[t][k])
                        if not runs.finished(c):
                            self.evaluate(p, t, c)
                    done[t] |= {"hidden": hidden(Path(done[t]["run"])), "hidden_b": hidden(Path(done[t]["b"]))}
                    append(d / "steps.jsonl", done[t])
            parent = Path(done[t]["run"])

    def baseline_trajectory(self, p: str, seed: int, baseline: str) -> None:
        """The trajectory of a baseline: one harness session per checkpoint, from the snapshot of the previous
        checkpoint, with the baseline's observers."""
        d = self.out / p / f"s{seed}" / baseline
        key = self.cache_key(p, seed, baseline)
        observers = [observe.url(o) for o in baselines.observers(baseline, key)]
        prev = None
        for t in range(1, self.T(p) + 1):
            c = d / f"checkpoint_{t}"
            if not c.exists():
                with cell(
                    d / "faults.jsonl", t, c.with_name(f"{c.name}.log"), c.with_name(f"{c.name}.part"), self.retry
                ):
                    self.session(p, t, prev, c, observers, baseline, key)
            prev = c

    def block(self, p: str, seed: int, order: list[str]) -> None:
        """Runs one block: the trajectories of its configurations, started together in `order`. Records the start."""
        append(self.out / "schedule.jsonl", {"problem": p, "seed": seed, "arms": order, "start": time.time()})

        def trajectory(configuration: str) -> None:
            if configuration in baselines.REVAL:
                self.reval_trajectory(p, seed, configuration)
            else:
                self.baseline_trajectory(p, seed, configuration)

        run_all(trajectory, order, len(order))

    def run(self, problems: list[str], seed: int, configurations: Sequence[str]) -> None:
        """Runs the blocks (one per problem, its trajectories labelled s<seed>) in the seeded order of protocol.json,
        `blocks` of them at once, the configurations of each block in a seeded start order (schedule; run_all: after
        all have returned, the traceback of each failure is printed and the first failure is raised)."""
        protocol = json.loads((self.out / "protocol.json").read_text())
        self.ready()

        def block(scheduled: tuple[str, list[str]]) -> None:
            p, order = scheduled
            self.block(p, seed, order)

        run_all(block, schedule(protocol["seed"], problems, configurations), protocol["blocks"])

    # ---------- scoring ----------

    def committed(self, p: str, seed: int, configuration: str) -> list[Committed]:
        """The committed checkpoints of a trajectory, in order. The tokens are those of the session (for one of
        ReVal's configurations, of its baseline's session). The seconds are, for a baseline, the recorded wall-clock
        time of its sessions; for one of ReVal's configurations, those of the session, of the refactoring and of the
        regression test check."""
        d = self.out / p / f"s{seed}" / configuration
        if configuration in baselines.REVAL:
            done = last(d / "steps.jsonl", lambda r: r["t"])
            rows = [done[k] for k in itertools.takewhile(lambda k: k in done, itertools.count(1))]
            return [
                Committed(Path(r["run"]), r["spent"]["tokens"]["session"], sum(r["spent"]["secs"].values()), r)
                for r in rows
            ]
        out = []
        for c in itertools.takewhile(runs.finished, (d / f"checkpoint_{k}" for k in range(1, self.T(p) + 1))):
            u = base.usage(c)
            out.append(Committed(c, tokens(u), u["secs"], None))
        return out

    def row(self, p: str, s: int, a: str, x: list[Committed]) -> dict:
        """The row of one trajectory in rows.jsonl: SlopCodeBench's records over its depth and, per checkpoint, its
        tokens, its seconds, the seconds of those that its sessions waited to retry model calls ("backoff":
        base.backoff), its high-complexity mass and its hidden tests by outcome. For one of ReVal's configurations
        also, under "b", the same for the snapshots its harness sessions wrote (their records computed against the
        previously committed snapshot); under "work", ReVal's own work per checkpoint (the transformations
        committed, the seconds, the cost by item); and under "units", from the second checkpoint on, the reuse of
        the functions ReVal extracted (reuse)."""
        d, chain = self.out / p / f"s{s}" / a, [y.dir for y in x]
        r = {
            "problem": p,
            "seed": s,
            "arm": a,
            "harness": self.harness,
            "depth": len(x),
            "T_full": self.T(p),
            "scb": self.reports(chained(chain), p, d / f"scb_t{len(x)}"),
            "tokens": [y.tokens for y in x],
            "secs": [y.secs for y in x],
            "mass": [mass(c) for c in chain],
            "tests": [tests(c) for c in chain],
            "dirs": [str(c) for c in chain],
        }
        if a not in baselines.REVAL:
            return r | {"backoff": [base.backoff(c) for c in chain]}
        bs = [Path(y.step["b"]) for y in x]

        def program(c: Path) -> dict[str, str]:
            return analyser.program(runs.snapshot(c))

        return r | {
            "backoff": [base.backoff(b) for b in bs],
            "b": {
                "scb": self.reports(
                    [(b, start) for b, (_, start) in zip(bs, chained(chain), strict=True)], p, d / f"scb_b{len(x)}"
                ),
                "mass": [mass(b) for b in bs],
                "tests": [tests(b) for b in bs],
                "dirs": [str(b) for b in bs],
            },
            "work": [
                {"moves_kept": sum(y.step["host"].values()), "secs": y.step["secs"], "spent": y.step["spent"]}
                for y in x
            ],
            "units": [reuse(program(chain[k - 1]), program(bs[k - 1]), program(bs[k])) for k in range(1, len(x))],
        }

    def score(self, problems: list[str], seed: int, configurations: Sequence[str]) -> None:
        """Writes rows.jsonl, one row per trajectory (row). Raises while any trajectory is short of its length."""
        c = {(p, seed, a): self.committed(p, seed, a) for p in problems for a in configurations}
        if bad := [f"{p}/s{s}/{a}" for (p, s, a), x in c.items() if len(x) != self.T(p)]:
            raise RuntimeError(f"trajectories short of their length, run them again to resume: {bad}")
        (self.out / "rows.jsonl").write_text("".join(json.dumps(self.row(*k, x)) + "\n" for k, x in c.items()))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(
        prog="reval.benchmarks.scb.loop",
        description="Run, or resume, the configurations of "
        "a registered run on SlopCodeBench; with --score, write its rows.jsonl.",
    )
    ap.add_argument("run", choices=cfg()["scb"]["runs"], help="the registered run")
    ap.add_argument("--out", type=Path, required=True, help="the directory of the run, holding protocol.json")
    ap.add_argument(
        "--retry",
        action="store_true",
        help="attempt again the sessions whose last attempt failed (after reading the errors in their faults.jsonl)",
    )
    ap.add_argument("--score", action="store_true", help="write rows.jsonl from the completed trajectories")
    a = ap.parse_args()
    run = registered(a.run)
    loop = Loop(a.out, run.cap, a.retry)
    if a.score:
        loop.score(run.problems, run.seed, CONFIGURATIONS)
    else:
        loop.run(run.problems, run.seed, CONFIGURATIONS)
