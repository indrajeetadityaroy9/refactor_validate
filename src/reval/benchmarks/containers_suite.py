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

spec = json.loads(sys.argv[1])
os.chdir(spec["workspace"])
run = lambda cmd: subprocess.run(cmd, capture_output=True, text=True)
venv, tvenv = spec["venv"], "/tmp/t"
run(["uv", "venv", "-q", venv])
if (
    os.path.exists("requirements.txt")
    and run(["uv", "pip", "install", "-q", "--python", f"{venv}/bin/python", "-r", "requirements.txt"]).returncode
):
    run(["uv", "venv", "-q", "--clear", venv])
run(["uv", "venv", "-q", tvenv])
if (t := run(["uv", "pip", "install", "-q", "--python", f"{tvenv}/bin/python", *spec["test_packages"]])).returncode:
    sys.exit(f"test runner install failed: {t.stderr}")
purelib = "import sysconfig; print(sysconfig.get_paths()['purelib'])"
site, tsite = (run([f"{v}/bin/python", "-c", purelib]).stdout.strip() for v in (venv, tvenv))
open(os.path.join(site, "reval_suite.pth"), "w").write(tsite + "\n")
p = subprocess.Popen(
    [
        f"{venv}/bin/python",
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        "--json-report",
        "--json-report-file=/tmp/r.json",
        f"--timeout={spec['timeout']:g}",
    ],
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
    start_new_session=True,
)
os.waitid(os.P_PID, p.pid, os.WEXITED | os.WNOWAIT)
os.killpg(p.pid, signal.SIGKILL)  # a process the tests left running cannot block the container
p.wait()
out = {}
if os.path.exists("/tmp/r.json"):  # pytest that crashed early writes no report
    rep = json.load(open("/tmp/r.json"))
    for t in rep["tests"]:
        failed = next(
            (t[k] for k in ("setup", "call", "teardown") if t.get(k, {}).get("outcome") in ("failed", "error")), {}
        )
        out[t["nodeid"]] = [t["outcome"], failed.get("crash", {}).get("message", "")]
    for c in rep.get("collectors", []):
        if c["outcome"] == "failed" and c["nodeid"]:
            out[c["nodeid"]] = ["error", (c.get("longrepr", "").strip().splitlines() or [""])[-1]]
print(json.dumps(out))
