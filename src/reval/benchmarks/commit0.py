"""The configurations on Commit0 (zhao2024commit0; github.com/commit-0/commit0 @ 1123db33), as the benchmark specifies
it: the agent gets the official starter repository with its runnable unit tests, and its end state is graded by
`commit0 evaluate` on a branch. The problems are the libraries of the lite split; there is one seed (cfg commit0.seed),
under the harness of the evaluation. The code the outcome measures read is the main code of the library (Commit0.main:
src_dir without the official suite).

Host layout. C0 (home(): cfg ext, commit0/) is the working directory of every commit0 command. C0/venv is the locked
environment of the pinned commit (src/reval/remote/setup.sh); it runs the commit0 CLI and commit0_inner.py (what this
module reads from the official code: facts). This module runs under the driver's Python.
  C0/repo/ commit0 @ 1123db33   C0/repos/ the clones `commit0 setup lite` makes   C0/prepare.json what prepare changed
  python -m reval.benchmarks.commit0 prepare        (once, after `python -m reval.benchmarks.library`)
  python -m reval.benchmarks.commit0 run --out <dir>
  python -m reval.benchmarks.commit0 apply --out <dir>
  python -m reval.benchmarks.commit0 score --out <dir>

A session is one agent session of the harness (library.Library.session), not the official agent runner, in the
official image of the library (sandbox), on /testbed copied out of the image (workspace) without whatever would leak
the reference solution: .git, the __pycache__ of the reference commit outside .venv, uv's cache (replaced by an empty
directory) and other copies of the package in the image (each masked by an empty read-only directory).

Grading (grade) is the official evaluator's: the base commit with the tree of the end state committed over it as the
official agent would submit it (commit_of: tests reset, binary changes dropped), then `commit0 evaluate --backend
local`. Its pass fraction counts the official test ids that passed or are xfail. The rule for a missing cell is
that of chapados2026metrics: a cell that passes no test while the reference passes none is missing.

PROMPT is Commit0's own task prompt, verbatim, with nothing added (as in the default configuration of the official
agent). The official agent is aider, working file by file; here it is one harness session. This is the one
difference from the benchmark's protocol.

ReVal on a library (see reval.benchmarks.library): the workspace's own tests are the official suite, which the agent
sees. The regression test check runs it on the tree of the session and on the tree ReVal would commit, apart from the
official scoring (suite: the official eval script, patch and image).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
from functools import cache
from pathlib import Path

import yaml

from reval.benchmarks import library
from reval.benchmarks.library import out, sh
from reval.config import cached, path
from reval.harness.base import Sandbox
from reval.workspace import exclude

WORKDIR = "/testbed"  # the image's repository, the agent's workspace
PYTHON = "/testbed/.venv/bin/python"  # the interpreter of the library's venv, under which its code and tests run
PATH_IN = "/testbed/.venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"  # PATH: the venv first
PATH_LAYER = 'ENV PATH="/root/.local/bin:$PATH"'  # the one layer prepare adds to commit0.base:latest
DATASET_REVISION = "944c325cf7899ee75dcf3ec3c42a631a253c7737"  # the revision of the dataset the study used
OK = ("passed", "xfail")  # the outcomes the official grading counts as passed

# Commit0's task prompt, verbatim (module docstring)
PROMPT = (
    ">>> Here is the Task:\n"
    "Here is your task:\nYou need to complete the implementations for all functions (i.e., those with pass "
    "statements) and pass the unit tests.\nDo not change the names of existing functions or classes, as they may "
    "be referenced from other code like unit tests, etc.\nWhen you generate code, you must maintain the original "
    "formatting of the function stubs (such as whitespaces), otherwise we will not able to search/replace blocks "
    "for code modifications, and therefore you will receive a score of 0 for your generated code."
)


# ---------- the dataset (official) ----------


def home() -> Path:
    """The directory of Commit0 on the host (module docstring), the working directory of every commit0 command."""
    return path("ext") / "commit0"


def official(*args: object) -> object:
    """The answer of commit0_inner.py under Commit0's own environment."""
    return library.inner(home() / "venv/bin/python", Path(__file__).with_name("commit0_inner.py"), home(), *args)


@cache
def timeout() -> int:
    """The seconds that bound one run of the suite: the default --timeout of `commit0 evaluate`, read from Commit0's
    command line (commit0_inner.timeout)."""
    return official("timeout")


@cache
def setup() -> dict:
    """C0/.commit0.yaml, written by `commit0 setup lite`: the dataset, its split and the base_dir of the clones."""
    return yaml.safe_load((home() / ".commit0.yaml").read_text())


@cache
def facts() -> dict[str, dict]:
    """Per library of the lite split, what the official code says of it at DATASET_REVISION (commit0_inner.facts),
    read once."""
    return cached(
        home() / f"facts.{DATASET_REVISION}.json",
        lambda: official("facts", setup()["dataset_name"], setup()["dataset_split"], DATASET_REVISION),
    )


@cache
def pinned() -> None:
    """Raises unless the head of the dataset on the hub is DATASET_REVISION: `commit0 evaluate` loads the dataset
    without a revision, so it grades against the head."""
    if (head := official("head", setup()["dataset_name"])) != DATASET_REVISION:
        raise RuntimeError(f"{setup()['dataset_name']}: hub head {head} is not DATASET_REVISION {DATASET_REVISION}")


def example(lib: str) -> dict:
    """The dataset row of a library."""
    return facts()[lib]["example"]


def image(lib: str) -> str:
    """The image of the library as the local backend names it (Spec.repo_image_key)."""
    return facts()[lib]["image"]


def lite() -> list[str]:
    """The libraries of the lite split."""
    return list(facts())


@cache
def tracked(lib: str) -> tuple[str, ...]:
    """The files tracked at the base commit of the library, relative to the root of the repository."""
    return tuple(
        out(
            "git", "-C", home() / "repos" / lib, "ls-tree", "-r", "--name-only", example(lib)["base_commit"]
        ).splitlines()
    )


def norm(d: str) -> str:
    """A directory of the dataset row as a path relative to the root of the repository ("" for the root)."""
    return d.strip().strip("/").removeprefix("./") if d.strip() not in (".", "./") else ""


def src_dir(lib: str) -> str:
    """The source directory of the library."""
    return norm(example(lib)["src_dir"])


def test_paths(lib: str) -> list[str]:
    """The paths of the official suite, relative to the root of the repository: test_dir, or, when test_dir is the
    root (chardet), the files of the test ids and the root's test directories that they read their inputs from:
    those whose name contains "test", which is how the official agent tells test code apart (collect_test_files)."""
    if td := norm(example(lib)["test"]["test_dir"]):
        return [td]
    return sorted(
        {t.split("::")[0] for t in facts()[lib]["test_ids"] if t.strip()}
        | {d for f in tracked(lib) if "test" in (d := f.split("/")[0]).lower() and d != f}
    )


# ---------- prepare ----------


def prepare() -> None:
    """Runs Commit0's setup and build of the lite split, with the one fix of the environment that the pinned
    commit needs, recorded in C0/prepare.json: one layer on commit0.base:latest (PATH_LAYER) puts the directory uv is
    now installed in on PATH; without it the setup of every image fails silently. A library that `commit0 build`
    still leaves without an image gets the image its authors published (Spec.repo_image_tag, the image Commit0's
    Modal backend runs), tagged as the local backend names it; a pull that fails raises. Commit0 itself is
    unchanged."""
    commit0 = home() / "venv/bin/commit0"
    sh(commit0, "setup", "lite", "--base-dir", "repos", cwd=home())
    sh(commit0, "build", cwd=home())
    sh("docker", "build", "-q", "-t", "commit0.base:latest", "-", input=f"FROM commit0.base:latest\n{PATH_LAYER}\n")
    sh(commit0, "build", cwd=home())
    for f in facts().values():
        if subprocess.run(["docker", "image", "inspect", f["image"]], capture_output=True).returncode:
            sh("docker", "pull", "-q", f["published"])
            sh("docker", "tag", f["published"], f["image"])
    published = {
        lib: f["published"]
        for lib, f in facts().items()
        if f["published"] in out("docker", "image", "inspect", "-f", '{{join .RepoTags " "}}', f["image"]).split()
    }
    (home() / "prepare.json").write_text(json.dumps({"base_layer": PATH_LAYER, "published": published}, indent=1))


# ---------- one agent session ----------


def workspace(lib: str, ws: Path) -> None:
    """Writes the agent's /testbed to ws: that of the image, without .git and without the __pycache__ of the
    reference commit outside .venv."""
    cid = out("docker", "create", image(lib))
    sh("docker", "cp", f"{cid}:{WORKDIR}", ws)
    sh("docker", "rm", cid, capture_output=True)
    shutil.rmtree(ws / ".git")
    for c in [c for c in ws.rglob("__pycache__") if c.relative_to(ws).parts[0] != ".venv"]:
        shutil.rmtree(c)


@cache
def ignored_tracked(lib: str) -> frozenset[str]:
    """The tracked files that a snapshot never holds: those the ignore rules of the repository or workspace.exclude()
    match."""
    return frozenset(
        out(
            "git",
            "-C",
            home() / "repos" / lib,
            "ls-files",
            "-ci",
            "--exclude-standard",
            *(f"--exclude={g}" for g in exclude()),
        ).splitlines()
    )


@cache
def masked(lib: str) -> tuple[str, ...]:
    """The other copies of the library in the image, outside /testbed and /root/.cache: every package directory with
    the name of the library's package."""
    return tuple(
        out(
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--entrypoint",
            "find",
            image(lib),
            "/",
            "-xdev",
            "(",
            "-path",
            WORKDIR,
            "-o",
            "-path",
            "/root/.cache",
            ")",
            "-prune",
            "-o",
            "-type",
            "d",
            "-name",
            Path(src_dir(lib)).name,
            "-exec",
            "test",
            "-e",
            "{}/__init__.py",
            ";",
            "-print",
        ).split()
    )


# ---------- the official evaluator ----------


def grade(lib: str, tree: Path | None, tag: str) -> dict:
    """Runs `commit0 evaluate` on one library, on the branch reval-<tag> (commit_of), or on the reference commit
    when tree is None. Returns passed, total, pass_fraction, per official test id its status and message ("tests":
    results; None without a report, and then "incomplete" says why), and the binary paths dropped and the test paths
    reset. The branch carries what the official agent submits: no edit of a test (the official agent never edits
    tests) and no binary change (commit0's patch is made without --binary, so `git apply` would reject the whole
    patch). The fixed container and the log directory of the evaluation are cleared first; an evaluation that leaves
    no test_output.txt raises."""
    repo = home() / "repos" / lib
    branch = "reference" if tree is None else f"reval-{tag}"
    logs = home() / facts()[lib]["logs"] / branch / facts()[lib]["log_name"]
    pinned()
    with library.official(lib), tempfile.TemporaryDirectory() as td:  # the container name is fixed per library
        subprocess.run(["docker", "rm", "-f", facts()[lib]["container"]], capture_output=True)
        shutil.rmtree(logs, ignore_errors=True)
        binary: list[str] = []
        reset: list[str] = []
        if tree is not None:
            commit, binary, reset = commit_of(lib, tree, tag)
            sh("git", "-c", "safe.directory=*", "-C", str(repo), "branch", "-f", branch, commit)
        conf = Path(td) / "commit0.yaml"
        conf.write_text(json.dumps(setup() | {"repo_split": lib}))  # JSON is YAML
        args = ["--reference"] if tree is None else ["--branch", branch]
        r = subprocess.run(
            [
                str(home() / "venv/bin/commit0"),
                "evaluate",
                *args,
                "--backend",
                "local",
                "--commit0-config-file",
                str(conf),
            ],
            capture_output=True,
            text=True,
            cwd=home(),
        )  # commit0 writes logs/ relative to the working directory
        row = re.search(rf"^{re.escape(lib)},[\d.e+-]+,(?P<passed>\d+)/(?P<total>\d+)$", r.stdout, re.M)
        rate = re.search(r"^average pass rate: (?P<rate>[\d.e+-]+)$", r.stdout, re.M)
        if r.returncode or not row or not rate or not (logs / "test_output.txt").exists():
            raise RuntimeError(f"commit0 evaluate {lib} {tag}: exit {r.returncode}\n{r.stdout}\n{r.stderr}")
        report, incomplete = session_files(logs)
    return {
        "passed": int(row["passed"]),
        "total": int(row["total"]),
        "pass_fraction": float(rate["rate"]),
        "tests": results(report, facts()[lib]["test_ids"]) if report is not None else None,
        "incomplete": incomplete,
        "dropped": binary,
        "reset": reset,
    }


def session_files(d: Path) -> tuple[dict | None, str | None]:
    """What one run of pytest left in d, as the eval script writes it: report.json (None if absent) and why the run
    is incomplete (None with a report): pytest's exit status (pytest_exit_code.txt), or that it was killed at the
    time limit, with the first "E " line of test_output.txt."""
    report = json.loads((d / "report.json").read_text()) if (d / "report.json").exists() else None
    rc = (d / "pytest_exit_code.txt").read_text().strip() if (d / "pytest_exit_code.txt").exists() else None
    log = (d / "test_output.txt").read_text(errors="replace") if (d / "test_output.txt").exists() else ""
    error = next((line for line in log.splitlines() if line.startswith("E ")), "")
    return (
        report,
        None
        if report is not None
        else f"pytest {'exit ' + rc if rc else 'killed at the time limit'}: {error.removeprefix('E').strip()}",
    )


def commit_of(lib: str, tree: Path, tag: str) -> tuple[str, list[str], list[str]]:
    """The commit that carries tree over the base commit of the library as grade describes (suite reset, binary
    changes left out), with the binary paths left out and the test paths reset. It is made through a private index,
    so calls may overlap."""
    base, repo = example(lib)["base_commit"], home() / "repos" / lib
    with tempfile.TemporaryDirectory() as td:
        env = {**os.environ, "GIT_INDEX_FILE": f"{td}/index"}
        g = ["git", "-c", "safe.directory=*", "-C", str(repo)]
        sh(*g, "read-tree", base, env=env)
        sh(*g, f"--work-tree={tree}", "add", "-A", env=env)
        stat = out(*g, "diff", "--cached", "--numstat", "--no-renames", "-z", base, env=env).split("\0")
        binary = sorted(s.split("\t", 2)[2] for s in stat if s.startswith("-\t-\t"))
        if keep := sorted(ignored_tracked(lib) | set(binary)):
            sh(*g, "reset", "-q", base, "--", *keep, env=env)
        suite_paths = [*test_paths(lib), ":(glob)**/conftest.py"]
        reset = out(
            *g, "diff", "--cached", "--name-only", "--no-renames", base, "--", *suite_paths, env=env
        ).splitlines()
        sh(*g, "reset", "-q", base, "--", *suite_paths, env=env)
        commit = out(
            *g,
            *library.GIT_ID,
            "commit-tree",
            out(*g, "write-tree", env=env),
            "-p",
            base,
            "-m",
            f"reval {tag}",
            env=env,
        )
    return commit, binary, reset


def results(report: dict, ids: list[str]) -> dict[str, list[str]]:
    """Per test id, its status as the official evaluator reads it ("failed" without a result of the call phase) and
    its failure message (failure; without the traceback, whose positions move with any edit of the code). An id the
    report lacks is "failed": under a collector that failed (the eval script continues on collection errors) with
    the last line of the collector's error, else "not run"."""
    res = {t["nodeid"]: t for t in report["tests"]}
    lost = {c["nodeid"]: c.get("longrepr") or "" for c in report.get("collectors", []) if c.get("outcome") == "failed"}

    def row(k: str) -> list[str]:
        if k in res:
            return [res[k]["call"]["outcome"] if res[k].get("call") else "failed", failure(res[k])]
        text = next((v for c, v in lost.items() if under(k, c)), None)
        return ["failed", "not run" if text is None else (text.strip().splitlines() or ["not collected"])[-1]]

    return {k: row(k) for k in ids}


def under(nodeid: str, collector: str) -> bool:
    """Whether a test node id lies under the node id of a collector (a module, a directory, or "" for the session)."""
    return not collector or nodeid == collector or nodeid.startswith((collector + "::", collector.rstrip("/") + "/"))


def failure(t: dict) -> str:
    """The first line of the failure message of a test in a report, of its failed call or setup phase ("" if
    neither failed)."""
    phase = next((t[s] for s in ("call", "setup") if (t.get(s) or {}).get("outcome") == "failed"), {})
    return ((phase.get("crash") or {}).get("message") or "").split("\n", 1)[0]


def suite(lib: str, tree: Path) -> dict[str, list[str]]:
    """Runs the workspace's own tests on a tree, apart from the official scoring: the official eval script over the
    whole suite, in the image of the library under timeout(), on the patch that `commit0 evaluate` would apply for the
    tree (of the commit commit_of makes, by commit0's own generate_patch_between_commits, written as run_pytest_ids
    writes it). Returns per official test id its status and message (results); {} when the run left no report (no
    evidence)."""
    f = facts()[lib]
    commit, _, _ = commit_of(lib, tree, "audit")
    patch = official("patch", home() / "repos" / lib, example(lib)["base_commit"], commit)
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        (d / "eval.sh").write_text(f["eval_script"].format(test_ids=example(lib)["test"]["test_dir"], coverage=""))
        (d / "patch.diff").write_text(patch, encoding="utf-8", errors="ignore")
        (d / "out").mkdir()
        (d / "out").chmod(stat.S_IRWXU | stat.S_IRWXG | stat.S_IRWXO)  # the user of the container writes the report
        subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "-v",
                f"{d / 'eval.sh'}:/eval.sh:ro",
                "-v",
                f"{d / 'patch.diff'}:/patch.diff:ro",
                "-v",
                f"{d / 'out'}:/reval_out",
                "--entrypoint",
                "/bin/bash",
                f["image"],
                "-c",
                f"timeout {timeout()} /bin/bash /eval.sh; cp {f['repo_directory']}/report.json /reval_out/",
            ],
            capture_output=True,
        )
        report = d / "out/report.json"
        return (
            results(json.loads(report.read_text()), [t for t in f["test_ids"] if t.strip()]) if report.exists() else {}
        )


# ---------- the benchmark ----------


class Commit0(library.Library):
    """library.Library over the libraries of the lite split."""

    def task(self, lib: str) -> str:
        return PROMPT

    def sandbox(self, lib: str, box: Path) -> Sandbox:
        """The image of the library as root on NET, with the venv first on PATH, and with uv's cache and the other
        copies of the library in the image (masked) under empty directories of box (docker creates them)."""
        return Sandbox(
            image=image(lib),
            workspace=box / "ws",
            workdir=WORKDIR,
            user=None,
            network=library.NET,
            env={"VIRTUAL_ENV": f"{WORKDIR}/.venv", "PATH": PATH_IN},
            mounts={str(box / str(i)): m for i, m in enumerate(masked(lib))},
            writable={str(box / "cache"): "/root/.cache"},
            setup=(),
        )

    def fill(self, lib: str, ws: Path) -> None:
        workspace(lib, ws)

    def python(self, lib: str) -> tuple[str, str]:
        """The image of the library and the interpreter of its /testbed/.venv, under which the code and the official
        tests run."""
        return image(lib), PYTHON

    def main(self, lib: str, path: str) -> bool:
        """Whether path is main code of the library: under src_dir and not under a path of the official suite
        (voluptuous keeps its tests inside src_dir; grading resets them, commit_of)."""

        def within(d: str) -> bool:
            return path == d or path.startswith(d + "/")

        return within(src_dir(lib)) and not any(map(within, test_paths(lib)))

    def tests(self, lib: str, c: Path) -> dict[str, list[str]]:
        return suite(lib, c / library.TREE)

    def grade(self, lib: str, c: Path) -> tuple[dict, dict[str, dict[str, bool]]]:
        """The official grade of the tree of cell c, on a branch named by the cell. Every id `commit0 evaluate` counts
        is a Core test (its empty id included, which never passes: SlopCodeBench's pass rate is then the official
        pass fraction), passed as the official grading counts it (OK). The counts must be the evaluator's own, or
        this raises."""
        g = grade(lib, c / library.TREE, hashlib.sha1(str(c).encode()).hexdigest())
        by = g.pop("tests")
        tests = {k: by is not None and by[k][0] in OK for k in facts()[lib]["test_ids"]}
        if (sum(tests.values()), len(tests)) != (g["passed"], g["total"]):
            raise RuntimeError(
                f"commit0 evaluate {lib} {c}: {g['passed']}/{g['total']} is not the report's "
                f"{sum(tests.values())}/{len(tests)}"
            )
        return g, {library.CORE: tests}

    def missing(self, lib: str, c: Path) -> bool:
        """The rule for a missing cell: the cell passes no test and the reference commit passes none (the grade of
        the reference is cached at <out>/reference/<lib>.json once it has been graded; a raise is not cached)."""
        ref = cached(
            self.out / "reference" / f"{lib}.json",
            lambda: {k: v for k, v in grade(lib, None, "reference").items() if k != "tests"},
        )
        return not json.loads((c / library.OFFICIAL).read_text())["passed"] and not ref["passed"]


if __name__ == "__main__":
    library.cli("commit0", Commit0, lite, prepare)
