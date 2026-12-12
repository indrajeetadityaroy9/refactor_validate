"""Runs inside a test container (standard library only): the workspace's own tests, found by its own discovery, for
reval.benchmarks.containers.suite.

  python -c <this file> <spec JSON>
spec: {"workspace": path, "venv": the venv of the program, "test_packages": the packages of the test runner,
       "timeout": seconds per test}
The test runner is installed in a venv of its own and reached from the program's venv through one .pth line, after
the program's packages, so the tests import the program with its requirements. pytest runs as a module of the
program's interpreter from the workspace root, so discovery is the workspace's (its own configuration, else pytest's
defaults). Prints {test id: [outcome, message]} for the tests and the collectors that failed; message is the crash
message of the phase that failed ("" for a pass, the last line of a collector's error).
"""

import json
import os
import signal
import subprocess
import sys

TEST_VENV = "/tmp/t"  # the venv of the test runner
REPORT = "/tmp/r.json"  # pytest's JSON report
PURELIB = "import sysconfig; print(sysconfig.get_paths()['purelib'])"  # prints the site-packages of its interpreter


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True)


def install(venv: str, packages: list[str]) -> None:
    """Makes the program's venv with the workspace's requirements (an empty venv if they do not install: the tests
    then fail on their imports, which is the outcome of that workspace) and the test runner's venv with packages,
    and links the second into the first. Exits if the test runner does not install."""
    run(["uv", "venv", "-q", venv])
    if (
        os.path.exists("requirements.txt")
        and run(["uv", "pip", "install", "-q", "--python", f"{venv}/bin/python", "-r", "requirements.txt"]).returncode
    ):
        run(["uv", "venv", "-q", "--clear", venv])
    run(["uv", "venv", "-q", TEST_VENV])
    runner = run(["uv", "pip", "install", "-q", "--python", f"{TEST_VENV}/bin/python", *packages])
    if runner.returncode:
        sys.exit(f"test runner install failed: {runner.stderr}")
    site, test_site = (run([f"{v}/bin/python", "-c", PURELIB]).stdout.strip() for v in (venv, TEST_VENV))
    with open(os.path.join(site, "reval_suite.pth"), "w") as f:
        f.write(test_site + "\n")


def run_tests(venv: str, timeout: float) -> None:
    """Runs pytest from the workspace root with the per-test timeout, writing REPORT; then kills what the tests left
    running, so that no such process can block the container."""
    p = subprocess.Popen(
        [
            f"{venv}/bin/python",
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "--json-report",
            f"--json-report-file={REPORT}",
            f"--timeout={timeout:g}",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    os.waitid(os.P_PID, p.pid, os.WEXITED | os.WNOWAIT)
    os.killpg(p.pid, signal.SIGKILL)
    p.wait()


def outcomes() -> dict[str, list[str]]:
    """{test id: [outcome, message]} of REPORT, for the tests and the collectors that failed; {} without a report
    (pytest crashed before writing one)."""
    out = {}
    if os.path.exists(REPORT):
        with open(REPORT) as f:
            report = json.load(f)
        for t in report["tests"]:
            failed = next(
                (t[k] for k in ("setup", "call", "teardown") if t.get(k, {}).get("outcome") in ("failed", "error")), {}
            )
            out[t["nodeid"]] = [t["outcome"], failed.get("crash", {}).get("message", "")]
        for c in report.get("collectors", []):
            if c["outcome"] == "failed" and c["nodeid"]:
                out[c["nodeid"]] = ["error", (c.get("longrepr", "").strip().splitlines() or [""])[-1]]
    return out


def main() -> None:
    spec = json.loads(sys.argv[1])
    os.chdir(spec["workspace"])
    install(spec["venv"], spec["test_packages"])
    run_tests(spec["venv"], spec["timeout"])
    print(json.dumps(outcomes()))


if __name__ == "__main__":
    main()
