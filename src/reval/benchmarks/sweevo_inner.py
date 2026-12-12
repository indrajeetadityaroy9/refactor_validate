"""Runs under SWE-EVO's own environment (the venv of the fork's SWE-bench package at github.com/SWE-EVO/SWE-EVO @
9b83d5a), from the checkout of SWE-EVO (reval.benchmarks.sweevo.SWEEVO): what reval.benchmarks.sweevo reads from the
benchmark's official code, as one JSON document.

  python -c <this file> rows
  python -c <this file> graded <instance id> <log file>
"""

import inspect
import json
import re
import sys

from datasets import Dataset
from swebench.harness.constants import MAP_REPO_TO_EXT, MAP_REPO_VERSION_TO_SPECS, START_TEST_OUTPUT
from swebench.harness.grading import get_logs_eval, test_passed
from swebench.harness.log_parsers import MAP_REPO_TO_PARSER
from swebench.harness.test_spec.python import make_eval_script_list_py
from swebench.harness.test_spec.test_spec import TestSpec

ARROW = "hf_out/hf_dataset/test/data-00000-of-00001.arrow"  # the transitions of the release
MESSAGE = re.compile(r"^(?:FAILED|ERROR) \S+ - (.*)$")  # the failure message of a -rA summary line
STATUS = 'echo "pytest exit status: $?"'  # the line after the test command (reval.benchmarks.sweevo.RC reads it)


def dataset() -> dict[str, dict]:
    """SWE-EVO's transitions, by instance id."""
    return {r["instance_id"]: r for r in Dataset.from_file(ARROW)}


def version(row: dict) -> str:
    """The SWE-bench spec version of the row, as evaluate_instance.py resolves it."""
    current = row.get("end_version") or row.get("version")
    return [v for v in MAP_REPO_VERSION_TO_SPECS[row["repo"]] if v in current][-1]


def spec(row: dict) -> TestSpec:
    """The swebench TestSpec of one run of the visible suite: the eval script of the row (make_eval_script_list_py,
    as evaluate_instance.py completes it) with the test patch withheld, so that its test command runs the suite the
    starting release ships instead of the directives of the patch, followed by a line that echoes pytest's exit status
    (STATUS)."""
    v = version(row)
    specs = MAP_REPO_VERSION_TO_SPECS[row["repo"]][v]
    script = make_eval_script_list_py(
        {**row, "version": v, "test_patch": ""}, specs, "testbed", "/testbed", row["base_commit"], ""
    )
    script.insert(script.index(f": '{START_TEST_OUTPUT}'") + 2, STATUS)
    return TestSpec(
        instance_id=row["instance_id"],
        repo=row["repo"],
        version=v,
        repo_script_list=[],
        eval_script_list=script,
        env_script_list=[],
        arch="x86_64",
        FAIL_TO_PASS=[],
        PASS_TO_PASS=[],
        language=MAP_REPO_TO_EXT[row["repo"]],
        docker_specs=specs.get("docker_specs", {}),
        namespace=None,
    )


def rows() -> dict[str, dict]:
    """Per transition: its dataset row, the eval script of the visible suite (spec) and its FAIL_TO_PASS and
    PASS_TO_PASS tests as lists (the dataset holds either lists or their JSON text)."""

    def listed(tests: str | list[str]) -> list[str]:
        return json.loads(tests) if isinstance(tests, str) else list(tests)

    return {
        iid: {
            "row": row,
            "eval_script": spec(row).eval_script,
            "fail_to_pass": listed(row["FAIL_TO_PASS"]),
            "pass_to_pass": listed(row["PASS_TO_PASS"]),
        }
        for iid, row in dataset().items()
    }


def graded(iid: str, log: str) -> dict[str, list[str]]:
    """Grades the output of one run of the visible suite (the file log) with grading.get_logs_eval under its spec:
    per test id "passed" (test_passed) or its status in lower case, and the message of its -rA summary line (the ids
    of a summary line are those the log parser of the repository reads from it, called as get_logs_eval calls it); {}
    if not graded. The id of a collection error is its file."""
    row = dataset()[iid]
    sm, ok = get_logs_eval(spec(row), log)
    if not ok:
        return {}
    parse = MAP_REPO_TO_PARSER[row["repo"]]
    one_argument = len(inspect.signature(parse).parameters) <= 1

    def ids(line: str) -> dict[str, str]:
        return parse(line) if one_argument else parse(line, None)

    with open(log) as f:
        messages = {k: m[1] for line in f.read().splitlines() if (m := MESSAGE.match(line)) for k in ids(line)}
    return {k: ["passed" if test_passed(k, sm) else s.lower(), messages.get(k, "")] for k, s in sm.items()}


if __name__ == "__main__":
    json.dump({"rows": rows, "graded": graded}[sys.argv[1]](*sys.argv[2:]), sys.stdout)
