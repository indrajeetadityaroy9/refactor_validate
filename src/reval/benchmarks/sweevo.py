"""The configurations on SWE-EVO (le2025sweevo; github.com/SWE-EVO/SWE-EVO @ 9b83d5a, checked out at SWEEVO: home()). The
agent runs as one harness session (library.Library.session) in the image of the transition, not under SWE-EVO's agent
scaffold; grading is SWE-EVO's own unmodified evaluator (SWE-bench/evaluate_instance.py). The problems are the 48
transitions of the release; there is one seed (cfg sweevo.seed), under the harness of the evaluation. The code the
outcome measures read is the main code: the tree without its test files (the main-codebase outcome of
chapados2026metrics). `prepare` writes output_final/<id>.json, which the evaluator reads and the repository does not
ship.

SWEEVO/.venv is the benchmark's own environment (src/reval/remote/setup.sh): it runs the evaluator and
sweevo_inner.py (what this module reads from the official code: rows, graded). This module runs under the driver's
Python.

A session starts from /testbed of the image at the starting release, copied out once WITHOUT .git (its object store
holds the next release) and given to each session as a fresh repository of one commit (checkout). The prompt is
SWE-EVO's bundled SWE-agent instance template with the problem statement of the release. The agent's commands keep
the conda environment of the project first on PATH. SWE-EVO sets no limit on a run (the cap of 100 calls in
le2025sweevo is a choice of that paper's experiments and is not applied). The patch of a cell is the diff of its end
tree against the starting tree (patch); the evaluator grades it (evaluate): fix rate (F2P passed / F2P, 0 if a P2P
test fails or the patch does not apply), resolution and application.

ReVal on a transition (see reval.benchmarks.library) never sees the withheld tests of the release: the workspace's
own tests are the suite the starting release ships. The regression test check runs that suite whole on the patch of
the session and on the patch ReVal would commit (suite: the official evaluator's eval script with the test patch
withheld, offline, under timeout(), graded by grading.get_logs_eval); a run of the suite that times out or is not graded
is no evidence.

  python -m reval.benchmarks.sweevo prepare | run --out D | apply --out D | score --out D
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from functools import cache
from pathlib import Path

import jinja2
import yaml

from reval.benchmarks import library
from reval.benchmarks.library import out, sh
from reval.benchmarks.scb import loop
from reval.config import once, path
from reval.core.scope import is_test
from reval.harness.base import Sandbox

WORKDIR = "/testbed"  # the image's repository, the agent's workspace
PYTHON = "/opt/miniconda3/envs/testbed/bin/python"  # the interpreter of the conda environment the release runs in
PATH_IN = (
    "/opt/miniconda3/envs/testbed/bin:/opt/miniconda3/bin:"  # PATH: the conda environment first
    "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
)
TRUST = "git config --global --add safe.directory '*'"  # sandbox setup: git trusts the workspace the host owns
RC = re.compile(r"^pytest exit status: (\d+)$", re.M)  # the line sweevo_inner.spec adds after the test command
EVALUATOR = "SWE-bench/evaluate_instance.py"  # SWE-EVO's evaluator, in its checkout
EVALUATOR_TIMEOUT = re.compile(r"^\s*timeout = (\d+)\s*$", re.M)  # the line of EVALUATOR that sets its timeout
# coreutils timeout(1): "If the command times out, and --preserve-status is not set, then exit with status 124"
TIMED_OUT = 124
# swebench.harness.constants.APPLY_PATCH_FAIL, as it appears in the run log of an instance
APPLY_PATCH_FAIL = ">>>>> Patch Apply Failed"


# ---------- the release ----------


def home() -> Path:
    """The checkout of SWE-EVO on the host (SWEEVO in the module docstring), the working directory of its evaluator."""
    return path("ext") / "sweevo"


def starts() -> Path:
    """The directory that holds, per transition, its starting tree, and images.json."""
    return path("ext") / "sweevo_start"


def official(*args: object) -> object:
    """The answer of sweevo_inner.py under SWE-EVO's own environment."""
    return library.inner(home() / ".venv/bin/python", Path(__file__).with_name("sweevo_inner.py"), home(), *args)


@cache
def timeout() -> int:
    """The seconds that bound one run of the eval script: the timeout SWE-EVO's evaluator gives the run of an
    instance, read from its source (the one line EVALUATOR_TIMEOUT matches)."""
    [seconds] = EVALUATOR_TIMEOUT.findall((home() / EVALUATOR).read_text())
    return int(seconds)


@cache
def rows() -> dict[str, dict]:
    """SWE-EVO's 48 transitions by instance id (sweevo_inner.rows): each with its dataset row, the eval script of
    the visible suite and its FAIL_TO_PASS and PASS_TO_PASS tests."""
    return official("rows")


def start(iid: str) -> Path:
    """The starting tree of a transition (/testbed of the image at base_commit, without .git), extracted once."""

    def make(tmp: Path) -> None:
        row = rows()[iid]["row"]
        cid = out("docker", "create", row["image"])
        out("docker", "cp", f"{cid}:{WORKDIR}", tmp)
        out("docker", "rm", cid)
        out("git", "-c", "safe.directory=*", "-C", tmp, "reset", "-q", "--hard", row["base_commit"])
        shutil.rmtree(tmp / ".git")

    return once(starts() / iid, make)


def checkout(iid: str, dest: Path) -> None:
    """Writes the starting tree to dest as a git repository of one commit, the shape of /testbed in the image (code
    that reads the repository, as dvc's SCM does, fails on a bare tree)."""
    shutil.copytree(start(iid), dest, symlinks=True)
    git = ["git", "-c", "user.name=swe-evo", "-c", "user.email=swe-evo@localhost", *library.HOOKS, "-C", dest]
    out(*git, "init", "-q")
    out(*git, "add", "-A")
    out(*git, "commit", "-q", "-m", rows()[iid]["row"]["start_version"])


def patch(iid: str, c: Path) -> str:
    """The patch of cell c, made once and kept in it: the binary diff from the starting tree to its tree, both as a
    snapshot takes them (library.Snap)."""

    def make(tmp: Path) -> None:
        with tempfile.TemporaryDirectory() as td:
            a = library.Snap(Path(td), start(iid)).take()
            b = library.Snap(Path(td), c / library.TREE).take()
            tmp.write_text(sh("git", f"--git-dir={td}/snap.git", "diff", "--binary", a, b, capture_output=True).stdout)

    return once(c / "patch.diff", make).read_text()


def prepare() -> None:
    """Writes output_final/<id>.json for the evaluator and, per transition, concurrently, pulls the image (the
    digests are recorded in starts()/images.json) and extracts the starting tree."""
    (home() / "output_final").mkdir(exist_ok=True)  # exist_ok: running prepare again resumes a failed one
    for iid, r in rows().items():
        (home() / "output_final" / f"{iid}.json").write_text(json.dumps(r["row"]))

    def one(iid: str) -> tuple[str, list]:
        image = rows()[iid]["row"]["image"]
        out("docker", "pull", image)
        start(iid)
        return image, json.loads(out("docker", "image", "inspect", "--format", "{{json .RepoDigests}}", image))

    digests = dict(loop.run_all(one, transitions(), len(rows())))
    (starts() / "images.json").write_text(json.dumps(digests, indent=1, sort_keys=True))


# ---------- the workspace's own tests ----------


def suite(iid: str, model_patch: str) -> dict[str, list[str]]:
    """Runs the workspace's own tests on the starting checkout with a patch applied as uncommitted changes (the
    state the evaluator tests): the eval script of the visible suite (sweevo_inner.spec) in the image of the
    transition, offline, as /bin/bash /eval.sh under timeout(), graded by grading.get_logs_eval
    (sweevo_inner.graded). Returns per test id its outcome and the message of its -rA summary line; {} (no evidence)
    past timeout() or when not graded. A script that does not reach its test command raises. GIT_CONFIG_GLOBAL makes git
    trust the mount the host owns, which it would otherwise refuse as of dubious ownership."""
    r = rows()[iid]
    with tempfile.TemporaryDirectory() as td:
        tree = Path(td) / "t"
        checkout(iid, tree)
        if model_patch.strip():  # a state with no change has an empty patch, which `git apply` rejects
            sh("git", "apply", "--binary", "-", cwd=tree, input=model_patch, capture_output=True)
        (Path(td) / "eval.sh").write_text(r["eval_script"])
        (Path(td) / "gitconfig").write_text("[safe]\n\tdirectory = *\n")
        run = subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                "none",
                "-v",
                f"{tree}:{WORKDIR}",
                "-v",
                f"{td}/eval.sh:/eval.sh:ro",
                "-v",
                f"{td}/gitconfig:/reval.gitconfig:ro",
                "-e",
                "GIT_CONFIG_GLOBAL=/reval.gitconfig",
                "--entrypoint",
                "timeout",
                r["row"]["image"],
                str(timeout()),
                "/bin/bash",
                "/eval.sh",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        log = run.stdout.decode(errors="replace")  # a test may print bytes that are no UTF-8
        # the container's root wrote into the mounted tree: removed as root
        subprocess.run(
            ["docker", "run", "--rm", "-v", f"{td}:/t", "--entrypoint", "rm", r["row"]["image"], "-rf", "/t/t"],
            capture_output=True,
        )
        if run.returncode == TIMED_OUT:  # the script's own status is its last line's, `:`
            return {}
        if not RC.search(log):
            raise RuntimeError(
                f"{iid}: the eval script did not reach its test command (exit {run.returncode}): "
                f"{log.splitlines()[-1:]}"
            )
        (Path(td) / "log.txt").write_text(log)
        return official("graded", iid, f"{td}/log.txt")


# ---------- the official evaluator ----------


def evaluate(iid: str, model_patch: str) -> dict:
    """Runs SWE-EVO's evaluator on the patch of one transition and returns its report (the entry of report.json:
    tests_status, resolved, patch_successfully_applied). The run id hashes the prediction, so the evaluator's report
    cache is reused only for an identical patch. The evaluator applies its test patch and the prediction as one patch
    and writes no report when that does not apply (a prediction that edits what the test patch edits; its run log
    then holds APPLY_PATCH_FAIL): the outcome is then the report its own tally gives such a prediction, not applied
    and not resolved. Any other missing report raises."""
    preds = {iid: {"instance_id": iid, "model_name_or_path": "reval", "model_patch": model_patch}}
    run_id = f"reval.{hashlib.sha1(json.dumps(preds, sort_keys=True).encode()).hexdigest()}"
    d = home() / "reval_preds" / run_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "preds.json").write_text(json.dumps(preds, indent=1))
    with library.official(iid):  # the tag of the instance image is fixed per transition and removed afterwards
        subprocess.run(
            [
                str(home() / ".venv/bin/python"),
                EVALUATOR,
                "--instance",
                iid,
                "--trajectories_path",
                str(d),
                "--scaffold",
                "SWE-agent",
            ],
            cwd=home(),
        )
    log = home() / "logs/run_evaluation" / run_id / run_id / iid
    if not (log / "report.json").exists() and APPLY_PATCH_FAIL in (log / "run_instance.log").read_text():
        return {"patch_successfully_applied": False, "resolved": False}
    return json.loads((log / "report.json").read_text())[iid]


def prompt(row: dict) -> str:
    """SWE-agent's instance_template, rendered as SWE-agent renders it, with the working directory and the problem
    statement of the release."""
    config = yaml.safe_load((home() / "SWE-agent/config/default.yaml").read_text())
    t = config["agent"]["templates"]["instance_template"]
    return jinja2.Template(t).render(working_dir=WORKDIR, problem_statement=row["problem_statement"])


def transitions() -> list[str]:
    """The instance ids of the transitions, sorted."""
    return sorted(rows())


# ---------- the benchmark ----------


class Sweevo(library.Library):
    """library.Library over the transitions."""

    def task(self, iid: str) -> str:
        return prompt(rows()[iid]["row"])

    def sandbox(self, iid: str, box: Path) -> Sandbox:
        """The image of the transition as root on NET, with the conda environment first on PATH; git trusts the
        workspace the host owns."""
        return Sandbox(
            image=rows()[iid]["row"]["image"],
            workspace=box / "ws",
            workdir=WORKDIR,
            user=None,
            network=library.NET,
            env={"PATH": PATH_IN},
            mounts={},
            writable={},
            setup=(TRUST,),
        )

    def fill(self, iid: str, ws: Path) -> None:
        checkout(iid, ws)

    def python(self, iid: str) -> tuple[str, str]:
        """The image of the instance and the interpreter of its conda environment, under which the tests of the
        release run."""
        return rows()[iid]["row"]["image"], PYTHON

    def main(self, iid: str, path: str) -> bool:
        """Whether path is main code: every file but the test files (reval.core.scope.is_test)."""
        return not is_test(path)

    def tests(self, iid: str, c: Path) -> dict[str, list[str]]:
        return suite(iid, patch(iid, c))

    def grade(self, iid: str, c: Path) -> tuple[dict, dict[str, dict[str, bool]]]:
        """The evaluator's report of the patch of cell c: fix rate, resolution and application. FAIL_TO_PASS are the
        Core tests and PASS_TO_PASS the Regression tests (SlopCodeBench's strict solve is then the evaluator's
        "resolved"), passed as tests_status of the report lists them, all failed where it has none (a patch that does
        not apply)."""
        x = evaluate(iid, patch(iid, c))
        st, r = x.get("tests_status"), rows()[iid]
        ok = {key: set(st[key]["success"]) if st else set() for key in ("FAIL_TO_PASS", "PASS_TO_PASS")}
        f2p = {k: k in ok["FAIL_TO_PASS"] for k in r["fail_to_pass"]}
        p2p = {k: k in ok["PASS_TO_PASS"] for k in r["pass_to_pass"]}
        return (
            {
                "fix_rate": sum(f2p.values()) / len(f2p) if all(p2p.values()) else 0.0,
                "resolved": bool(x.get("resolved")),
                "applied": bool(x.get("patch_successfully_applied")),
            },
            {library.CORE: f2p, library.REGRESSION: p2p},
        )

    def missing(self, iid: str, c: Path) -> bool:
        """SWE-EVO has no rule for a missing cell: its evaluator scores every transition."""
        return False


if __name__ == "__main__":
    library.cli("sweevo", Sweevo, transitions, prepare)
