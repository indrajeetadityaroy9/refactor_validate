"""Runs under Commit0's own environment (the venv of commit0 @ 1123db33 with its locked packages), from the directory
that holds Commit0's checkout and clones (reval.benchmarks.commit0.C0): what reval.benchmarks.commit0 reads from the
benchmark's official code, as one JSON document.

  python -c <this file> facts <dataset> <split> <revision>
  python -c <this file> head <dataset>
  python -c <this file> patch <repo dir> <old commit> <new commit>
  python -c <this file> timeout
"""

import inspect
import json
import sys

import git
from commit0 import cli
from commit0.harness.constants import RUN_PYTEST_LOG_DIR, SPLIT
from commit0.harness.get_pytest_ids import main as get_tests
from commit0.harness.spec import make_spec
from commit0.harness.utils import generate_patch_between_commits, get_hash_string
from datasets import load_dataset
from huggingface_hub import HfApi


def facts(dataset: str, split: str, revision: str) -> dict:
    """Per library of the lite split: its dataset row; its image as the local backend names it (Spec.repo_image_key)
    and as the authors publish it (Spec.repo_image_tag); the container name and the repository directory of its
    evaluation; its eval script (Spec.eval_script, with its {test_ids} and {coverage} fields); its test ids as
    `commit0 evaluate` lists them (get_tests, flattened: the denominator of the pass fraction); and the log directory
    of its evaluation under a branch."""
    rows = {e["repo"].split("/")[-1]: e for e in load_dataset(dataset, split=split, revision=revision)}
    out = {}
    for lib in SPLIT["lite"]:
        spec = make_spec(rows[lib], "commit0", absolute=True)
        out[lib] = {
            "example": rows[lib],
            "image": spec.repo_image_key,
            "published": spec.repo_image_tag,
            "container": spec.get_container_name(),
            "repo_directory": spec.repo_directory,
            "eval_script": spec.eval_script,
            "test_ids": [t for part in get_tests(lib, verbose=0) for t in part],
            "logs": str(RUN_PYTEST_LOG_DIR / lib),
            "log_name": get_hash_string(rows[lib]["test"]["test_dir"]),
        }
    return out


def head(dataset: str) -> str:
    """The head revision of the dataset on the hub."""
    return HfApi().dataset_info(dataset).sha


def patch(repo: str, old: str, new: str) -> str:
    """The patch `commit0 evaluate` applies for commit new over old."""
    return generate_patch_between_commits(git.Repo(repo), old, new)


def timeout() -> int:
    """The default of the --timeout option of `commit0 evaluate`: the seconds that bound an evaluation."""
    return inspect.signature(cli.evaluate).parameters["timeout"].default.default


if __name__ == "__main__":
    answer = {"facts": facts, "head": head, "patch": patch, "timeout": timeout}[sys.argv[1]]
    json.dump(answer(*sys.argv[2:]), sys.stdout)
