"""The numbers the paper reports, from the records of its three runs.

  python -m reval.evaluate --scb <run dir> --commit0 <run dir> --sweevo <run dir> --out <numbers.tex> --tables <md>

--out is the file of LaTeX macros the paper takes its results from (macros); --tables holds the three tables as
Markdown, and every macro with its value. Nothing else is computed.

Records read (their keys are a frozen format: "arm" is a configuration, "b" the snapshot before ReVal, "x" the
committed snapshot, "host" the refactoring, "audit" the regression test check, "X" the excess complexity):
  rows.jsonl    of a scored run, one row per trajectory (reval.benchmarks.scb.loop.Loop.row): per checkpoint
                SlopCodeBench's record with the analyser's erosion and verbosity ("scb"), the tokens, the seconds, the
                seconds its session waited to retry model calls ("backoff") and the hidden tests by outcome; for
                ReVal's configurations the hidden tests of the session's snapshot ("b") and the seconds by item
                ("work"); on Commit0 and SWE-EVO the official outcome ("official").
  steps.jsonl   of ReVal's trajectories on SlopCodeBench (<run>/<problem>/s<seed>/<configuration>/steps.jsonl): the
                cost before and after each application of ReVal, which rows.jsonl does not carry.
  paired.jsonl  of the SlopCodeBench run (reval.benchmarks.scb.paired): ReVal applied once to each snapshot of a
                baseline.

Table 1 (trajectory_table): the SlopCodeBench trajectories of the baselines and of ReVal's configurations, means over
the checkpoints; and what ReVal did on the checkpoints of each of its configurations (reval_work).
Table 2 (paired_table): per baseline, the snapshots before and after ReVal, and the totals (PairedTotals).
Table 3 (library_table): Commit0 and SWE-EVO, each baseline and ReVal applied to its snapshot, means over tasks.
"""

from __future__ import annotations

import argparse
import collections
import dataclasses
import json
import operator
from collections.abc import Callable
from pathlib import Path

import numpy as np

from reval.baselines import BASELINES, REVAL
from reval.config import last

TRAJECTORY = "reval"  # ReVal after the sessions of the unmodified agent: the configuration the text reports on
# The suffix of a configuration of Table 1 in the names of the macros
SUFFIX = {
    "just_solve": "JS",
    "anti_slop": "AS",
    "mitl_c": "MI",
    "monitor_cleanup": "MC",
    "reval": "Reval",
    "reval_anti_slop": "RevalAS",
    "reval_mitl_c": "RevalMI",
}
# Per table, the prefix of each column in the names of the macros -> its heading; the cells of a row follow this order
TRAJECTORY_COLUMNS = {
    "E": "erosion",
    "V": "verbosity",
    "Tok": "tokens",
    "Sec": "session seconds",
    "Pass": "hidden tests passed (%)",
}
PAIRED_COLUMNS = {
    "PairN": "snapshots",
    "PairEb": "erosion before",
    "PairEx": "erosion after",
    "PairVb": "verbosity before",
    "PairVx": "verbosity after",
    "PairDiff": "tests differ",
}
LIBRARY_COLUMNS = {"E": "erosion", "V": "verbosity", "Correct": "correct", "Tok": "tokens"}


@dataclasses.dataclass(frozen=True, slots=True)
class TrajectoryRow:
    """Table 1, one configuration: means over the checkpoints of its SlopCodeBench trajectories."""

    configuration: str
    erosion: float
    verbosity: float
    tokens: float  # uncached input, cached input and output, with those of the monitor and the cleanup agent
    seconds: float  # of the agent session, net of its logged waits to retry model calls
    passed: float  # the share of the checkpoint's hidden tests that pass


@dataclasses.dataclass(frozen=True, slots=True)
class Applications:
    """What ReVal did on the checkpoints of the trajectories of one of its configurations in Table 1. Seconds are per
    checkpoint; added is the refactoring plus the regression test check. A checkpoint is changed when the cost after
    ReVal differs from the cost before."""

    checkpoints: int
    problems: int
    refactoring_median: float
    check_median: float
    added_median: float
    added_mean: float
    excess_before: int  # excess complexity, summed over the checkpoints
    excess_after: int
    changed: int
    erosion_changed: float  # the means over the changed checkpoints
    verbosity_changed: float
    same_tests: int  # checkpoints whose hidden tests have the outcomes of the session's snapshot


@dataclasses.dataclass(frozen=True, slots=True)
class PairedRow:
    """Table 2, the snapshots of one baseline: means before and after ReVal, and the snapshots with a hidden test
    that passes in only one of the two."""

    baseline: str
    snapshots: int
    erosion_before: float
    erosion_after: float
    verbosity_before: float
    verbosity_after: float
    tests_differ: int


@dataclasses.dataclass(frozen=True, slots=True)
class PairedTotals:
    """Table 2 over all snapshots. frequent_lost and frequent_gained: the snapshots whose only differing hidden test
    is the one that differs most often, by direction (it passed before ReVal and not after; after and not
    before)."""

    snapshots: int
    with_erosion: int  # snapshots with erosion above zero before ReVal
    erosion_lower: int
    verbosity_lower: int
    higher: int  # snapshots on which ReVal raised erosion or verbosity
    changed: int
    changed_without_tests: int  # of the changed, those whose workspace has no tests of its own
    tests_differ: int
    frequent_lost: int
    frequent_gained: int


@dataclasses.dataclass(frozen=True, slots=True)
class LibraryRow:
    """Table 3, one configuration on one benchmark: means over tasks."""

    configuration: str
    erosion: float
    verbosity: float
    correct: float
    tokens: float


@dataclasses.dataclass(frozen=True, slots=True)
class Library:
    """How Table 3 reports a single-session benchmark: its name, its prefix in the names of the macros, "Correct"
    from the official outcome of a task, and the format of erosion and verbosity and of "Correct"."""

    name: str
    macro: str
    correct: Callable[[dict], float]
    slop_format: str
    correct_format: str


def tests_passed(official: dict) -> float:
    """Commit0: the share of the library's unit tests that pass, in percent."""
    return 100 * official["pass_fraction"]


def fix_rate(official: dict) -> float:
    """SWE-EVO: the Fix Rate of the instance."""
    return official["fix_rate"]


COMMIT0 = Library("Commit0", "Czero", tests_passed, ".3f", ".1f")
# ReVal changed one SWE-EVO instance, so its effect on the means shows only in the fourth decimal
SWEEVO = Library("SWE-EVO", "Swevo", fix_rate, ".4f", ".3f")


def jsonl(f: Path) -> list[dict]:
    return [json.loads(line) for line in f.read_text().splitlines()]


def slop(rows: list[dict], score: str) -> float:
    """The mean over the checkpoints of rows of a score of the analyser ("erosion", "verbosity")."""
    return float(np.mean([c[score] for r in rows for c in r["scb"]]))


def tokens(rows: list[dict]) -> float:
    """The mean tokens per checkpoint of rows: uncached input, cached input and output (the row counts those of a
    baseline's observers with its session's: loop.tokens)."""
    return float(np.mean([sum(t.values()) for r in rows for t in r["tokens"]]))


def session_seconds(row: dict) -> list[float]:
    """Per checkpoint of a row, the wall-clock seconds of its agent session net of the session's logged waits to
    retry model calls. The seconds of a row of one of ReVal's configurations also hold what ReVal added; its "work"
    gives the session's."""
    if row["arm"] in REVAL:
        seconds = [w["spent"]["secs"]["session"] for w in row["work"]]
    else:
        seconds = row["secs"]
    return [s - wait for s, wait in zip(seconds, row["backoff"], strict=True)]


def steps(run: Path, row: dict) -> list[dict]:
    """ReVal's record of each checkpoint of the trajectory of row, in order (the last row per checkpoint of its
    steps.jsonl)."""
    done = last(run / row["problem"] / f"s{row['seed']}" / row["arm"] / "steps.jsonl", operator.itemgetter("t"))
    return [done[t] for t in range(1, row["depth"] + 1)]


def differing(r: dict) -> list[list]:
    """For a row of one of ReVal's configurations: the hidden tests whose outcome differs between the session's
    snapshot and the committed one, each [problem, t, checkpoint of the test, name, outcome before, outcome after]
    (None: the test is not in that evaluation)."""
    out = []
    for k in range(r["depth"]):
        b, x = (
            {tuple(n): o for o in ("passed", "failed") for n in side[k][o]} for side in (r["b"]["tests"], r["tests"])
        )
        out += [
            [r["problem"], k + 1, *n, b.get(n), x.get(n)] for n in sorted(b.keys() | x.keys()) if b.get(n) != x.get(n)
        ]
    return out


def trajectories(rows: list[dict]) -> dict[str, list[dict]]:
    """The rows of the SlopCodeBench run by configuration, the baselines first. A configuration without a trajectory
    in the run (ReVal after the monitor) is absent."""
    by = {a: [r for r in rows if r["arm"] == a] for a in (*BASELINES, *REVAL)}
    return {a: mine for a, mine in by.items() if mine}


def trajectory_table(by: dict[str, list[dict]]) -> list[TrajectoryRow]:
    """Table 1 from the rows of each configuration. Every trajectory of a scored run is complete, so the
    configurations are compared on the same checkpoints."""
    return [
        TrajectoryRow(
            configuration=a,
            erosion=slop(mine, "erosion"),
            verbosity=slop(mine, "verbosity"),
            tokens=tokens(mine),
            seconds=float(np.mean([s for r in mine for s in session_seconds(r)])),
            passed=float(
                np.mean([len(t["passed"]) / (len(t["passed"]) + len(t["failed"])) for r in mine for t in r["tests"]])
            ),
        )
        for a, mine in by.items()
    ]


def reval_work(ours: list[dict], run: Path) -> Applications:
    """What ReVal did on the checkpoints of the trajectories of one of its configurations, from their rows and their
    steps.jsonl under run."""
    applied = [s for r in ours for s in steps(run, r)]
    seconds = [s["spent"]["secs"] for s in applied]
    added = [s["host"] + s["audit"] for s in seconds]
    scb = [c for r in ours for c in r["scb"]]
    changed = [c for c, s in zip(scb, applied, strict=True) if s["before"] != s["after"]]
    differ = {(problem, t) for r in ours for problem, t, *_ in differing(r)}
    return Applications(
        checkpoints=len(applied),
        problems=len({r["problem"] for r in ours}),
        refactoring_median=float(np.median([s["host"] for s in seconds])),
        check_median=float(np.median([s["audit"] for s in seconds])),
        added_median=float(np.median(added)),
        added_mean=float(np.mean(added)),
        excess_before=sum(s["before"]["X"] for s in applied),
        excess_after=sum(s["after"]["X"] for s in applied),
        changed=len(changed),
        erosion_changed=float(np.mean([c["erosion"] for c in changed])),
        verbosity_changed=float(np.mean([c["verbosity"] for c in changed])),
        same_tests=len(applied) - len(differ),
    )


def flipped(row: dict) -> tuple[set[tuple], set[tuple]]:
    """The hidden tests of a row of paired.jsonl that pass before ReVal and not after, and after and not before, each
    (problem, checkpoint of the test, name)."""
    before, after = ({(row["problem"], *n) for n in row["tests"][side]["passed"]} for side in ("b", "x"))
    return before - after, after - before


def paired_table(paired: list[dict]) -> tuple[list[PairedRow], PairedTotals]:
    """Table 2 and its totals from the rows of paired.jsonl."""
    tests = [flipped(r) for r in paired]
    differ = [bool(lost or gained) for lost, gained in tests]
    count = collections.Counter(t for lost, gained in tests for t in lost | gained)
    frequent = max(sorted(count), key=count.__getitem__, default=None)
    table = []
    for baseline in BASELINES:
        mine = [(r["scores"], d) for r, d in zip(paired, differ, strict=True) if r["arm"] == baseline]
        table.append(
            PairedRow(
                baseline=baseline,
                snapshots=len(mine),
                erosion_before=float(np.mean([s["b"]["erosion"] for s, _ in mine])),
                erosion_after=float(np.mean([s["x"]["erosion"] for s, _ in mine])),
                verbosity_before=float(np.mean([s["b"]["verbosity"] for s, _ in mine])),
                verbosity_after=float(np.mean([s["x"]["verbosity"] for s, _ in mine])),
                tests_differ=sum(d for _, d in mine),
            )
        )
    scores = [(r["scores"]["b"], r["scores"]["x"]) for r in paired]
    changed = [r for r in paired if r["before"] != r["after"]]
    return table, PairedTotals(
        snapshots=len(paired),
        with_erosion=sum(b["erosion"] > 0 for b, _ in scores),
        erosion_lower=sum(x["erosion"] < b["erosion"] for b, x in scores),
        verbosity_lower=sum(x["verbosity"] < b["verbosity"] for b, x in scores),
        higher=sum(x["erosion"] > b["erosion"] or x["verbosity"] > b["verbosity"] for b, x in scores),
        changed=len(changed),
        changed_without_tests=sum(r["audit"]["tests"] == 0 for r in changed),
        tests_differ=sum(differ),
        frequent_lost=sum(lost == {frequent} and not gained for lost, gained in tests),
        frequent_gained=sum(gained == {frequent} and not lost for lost, gained in tests),
    )


def library_table(rows: list[dict], library: Library) -> list[LibraryRow]:
    """Table 3 for one benchmark from the rows of its run: each baseline, then ReVal applied to its snapshot. A task
    with a row marked "missing" (a cell the benchmark's own rule excludes) is left out for every configuration."""
    dropped = {r["problem"] for r in rows if "missing" in r}
    table = []
    for after, baseline in REVAL.items():
        for configuration in (baseline, after):
            mine = [r for r in rows if r["arm"] == configuration and r["problem"] not in dropped]
            table.append(
                LibraryRow(
                    configuration=configuration,
                    erosion=slop(mine, "erosion"),
                    verbosity=slop(mine, "verbosity"),
                    correct=float(np.mean([library.correct(r["official"]) for r in mine])),
                    tokens=tokens(mine),
                )
            )
    return table


def thousands(x: float) -> str:
    return f"{x / 1e3:,.0f}k"


def below(value: float, reference: float) -> str:
    """The percentage by which value is below reference."""
    return f"{100 * (1 - value / reference):.0f}"


def above(value: float, reference: float) -> str:
    """The percentage by which value is above reference."""
    return f"{100 * (value / reference - 1):.0f}"


def trajectory_cells(row: TrajectoryRow) -> list[str]:
    return [
        f"{row.erosion:.3f}",
        f"{row.verbosity:.3f}",
        thousands(row.tokens),
        f"{row.seconds:.0f}",
        f"{100 * row.passed:.1f}",
    ]


def paired_cells(row: PairedRow) -> list[str]:
    return [
        str(row.snapshots),
        f"{row.erosion_before:.3f}",
        f"{row.erosion_after:.3f}",
        f"{row.verbosity_before:.3f}",
        f"{row.verbosity_after:.3f}",
        str(row.tests_differ),
    ]


def library_cells(row: LibraryRow, library: Library) -> list[str]:
    return [
        format(row.erosion, library.slop_format),
        format(row.verbosity, library.slop_format),
        format(row.correct, library.correct_format),
        thousands(row.tokens),
    ]


def library_suffix(configuration: str) -> str:
    """The suffix of a configuration of Table 3 in the names of the macros: ReVal applied to M is "Reval" and M's."""
    return f"Reval{SUFFIX[REVAL[configuration]]}" if configuration in REVAL else SUFFIX[configuration]


def macros(
    trajectory: list[TrajectoryRow],
    applications: dict[str, Applications],
    paired: list[PairedRow],
    totals: PairedTotals,
    libraries: list[tuple[Library, list[LibraryRow]]],
) -> dict[str, str]:
    """The macros of the paper, name -> value: the cells of the three tables and the quantities its text derives from
    them. The assertions are the comparisons the text states in words; a run that contradicts one raises here."""
    by = {row.configuration: row for row in trajectory}
    agent, prompt, feedback, monitor, ours, after_prompt, after_feedback = (
        by[a]
        for a in ("just_solve", "anti_slop", "mitl_c", "monitor_cleanup", TRAJECTORY, "reval_anti_slop", "reval_mitl_c")
    )
    work = applications[TRAJECTORY]
    # RQ1: ReVal is lower than the prompt and the monitor on both metrics; complexity feedback is the lowest
    assert ours.erosion < min(prompt.erosion, monitor.erosion)
    assert ours.verbosity < min(prompt.verbosity, monitor.verbosity)
    assert feedback.erosion <= ours.erosion and feedback.verbosity <= ours.verbosity
    # RQ2: the prompt consumes the fewest tokens of the existing solutions, ReVal fewer than the monitor, and the
    # unmodified agent fewer than complexity feedback
    assert prompt.tokens == min(prompt.tokens, feedback.tokens, monitor.tokens)
    assert ours.tokens < monitor.tokens and agent.tokens < feedback.tokens

    # RQ3: ReVal's own time is less than each existing solution adds to the session; with the longer sessions that
    # follow refactored code, a checkpoint of ReVal's trajectory takes longer than with the prompt and less long than
    # with complexity feedback and with the monitor
    def longer(row: TrajectoryRow) -> float:
        """The seconds by which a session of the row's configuration is longer than one of the unmodified agent."""
        return row.seconds - agent.seconds

    total = longer(ours) + work.added_mean
    assert work.added_mean < min(longer(prompt), longer(feedback), longer(monitor))
    assert longer(prompt) < total < min(longer(feedback), longer(monitor))
    # RQ4: ReVal's pass rate is the highest of the four approaches
    assert ours.passed > max(prompt.passed, feedback.passed) and ours.passed >= monitor.passed
    # ReVal after an existing solution. After complexity feedback: the lowest erosion and verbosity of all
    # configurations, more hidden tests passed and fewer tokens than complexity feedback alone. After the prompt:
    # lower erosion and verbosity and fewer tokens than the prompt alone
    assert after_feedback.erosion == min(row.erosion for row in trajectory)
    assert after_feedback.verbosity == min(row.verbosity for row in trajectory)
    assert after_feedback.passed > feedback.passed and after_feedback.tokens < feedback.tokens
    assert after_prompt.erosion < prompt.erosion and after_prompt.verbosity < prompt.verbosity
    assert after_prompt.tokens < prompt.tokens

    m = {"TrajN": str(work.checkpoints), "TrajProblems": str(work.problems)}
    for row in trajectory:
        for prefix, cell in zip(TRAJECTORY_COLUMNS, trajectory_cells(row), strict=True):
            m[prefix + SUFFIX[row.configuration]] = cell
    m |= {
        "AddedMed": f"{work.added_median:.0f}",
        "AddedMean": f"{work.added_mean:.0f}",
        "HostMed": f"{work.refactoring_median:.0f}",
        "AuditMed": f"{work.check_median:.0f}",
        "ERedPct": below(ours.erosion, agent.erosion),
        "VRedPct": below(ours.verbosity, agent.verbosity),
        "ERedAS": below(prompt.erosion, agent.erosion),
        "VRedAS": below(prompt.verbosity, agent.verbosity),
        "EGapMI": f"{ours.erosion - feedback.erosion:.3f}",
        "VGapMI": f"{ours.verbosity - feedback.verbosity:.3f}",
        "TokJsVsMI": below(agent.tokens, feedback.tokens),
        "TokRevalVsMC": below(ours.tokens, monitor.tokens),
        "PassDropMI": f"{100 * (agent.passed - feedback.passed):.1f}",
        "PassDropReval": f"{100 * (agent.passed - ours.passed):.1f}",
        "TrajCommitted": str(work.changed),
        "TrajKept": str(work.checkpoints - work.changed),
        "ERevalApplied": f"{work.erosion_changed:.3f}",
        "VRevalApplied": f"{work.verbosity_changed:.3f}",
        "TrajSameHidden": str(work.same_tests),
        "TrajDiffHidden": str(work.checkpoints - work.same_tests),
        "ExcessBefore": f"{work.excess_before:,}",
        "ExcessAfter": f"{work.excess_after:,}",
        "SecTotalOverReval": f"{total:.0f}",
    }
    for row in (after_prompt, after_feedback):
        m[f"AddedMed{SUFFIX[row.configuration]}"] = f"{applications[row.configuration].added_median:.0f}"
    for row in (prompt, feedback, monitor, ours):
        m[f"TokOver{SUFFIX[row.configuration]}"] = above(row.tokens, agent.tokens)
        m[f"SecOver{SUFFIX[row.configuration]}"] = f"{longer(row):.0f}"

    for row in paired:
        for prefix, cell in zip(PAIRED_COLUMNS, paired_cells(row), strict=True):
            m[prefix + SUFFIX[row.baseline]] = cell
    paired_feedback = next(row for row in paired if row.baseline == "mitl_c")
    m |= {
        "PairRows": str(totals.snapshots),
        "PairVRedMI": below(paired_feedback.verbosity_after, paired_feedback.verbosity_before),
        "PairWithE": str(totals.with_erosion),
        "PairImprovedE": str(totals.erosion_lower),
        "PairImprovedV": str(totals.verbosity_lower),
        "PairWorse": str(totals.higher),
        "PairChanged": str(totals.changed),
        "PairNoTests": str(totals.changed_without_tests),
        "PairHiddenDiffer": str(totals.tests_differ),
        "PairDiffRacy": str(totals.frequent_lost + totals.frequent_gained),
        "PairDiffRacyLoss": str(totals.frequent_lost),
        "PairDiffRacyGain": str(totals.frequent_gained),
        "PairDiffOther": str(totals.tests_differ - totals.frequent_lost - totals.frequent_gained),
    }

    for library, table in libraries:
        for row in table:
            for prefix, cell in zip(LIBRARY_COLUMNS, library_cells(row, library), strict=True):
                m[library.macro + prefix + library_suffix(row.configuration)] = cell
    return m


def latex(m: dict[str, str]) -> str:
    """The macros as a LaTeX file; a thousands separator is braced so that it sets without a space in math mode."""
    lines = [f"\\newcommand{{\\{name}}}{{{value.replace(',', '{,}')}}}" for name, value in m.items()]
    return "% generated by python -m reval.evaluate from the run records; do not edit\n" + "\n".join(lines) + "\n"


def markdown(head: list[str], body: list[list[str]]) -> str:
    """A Markdown table."""
    lines = [head, ["---"] * len(head), *body]
    return "".join("| " + " | ".join(cells) + " |\n" for cells in lines) + "\n"


def tables(
    trajectory: list[TrajectoryRow],
    applications: dict[str, Applications],
    paired: list[PairedRow],
    libraries: list[tuple[Library, list[LibraryRow]]],
    m: dict[str, str],
) -> str:
    """The three tables as Markdown, with the cells of the macros; what ReVal did on the checkpoints of its
    trajectories; and every macro with its value."""
    return "".join(
        [
            "# SlopCodeBench trajectories (means over checkpoints)\n\n",
            markdown(
                ["configuration", *TRAJECTORY_COLUMNS.values()],
                [[row.configuration, *trajectory_cells(row)] for row in trajectory],
            ),
            "# ReVal on the checkpoints of its SlopCodeBench trajectories\n\n",
            markdown(
                ["configuration", *(f.name for f in dataclasses.fields(Applications))],
                [
                    [a, *(f"{v:.3f}" if isinstance(v, float) else str(v) for v in dataclasses.astuple(work))]
                    for a, work in applications.items()
                ],
            ),
            "# Paired analysis on SlopCodeBench (ReVal applied once to each snapshot of a baseline)\n\n",
            markdown(
                ["snapshots of", *PAIRED_COLUMNS.values()], [[row.baseline, *paired_cells(row)] for row in paired]
            ),
            *(
                f"# {library.name} (means over tasks)\n\n"
                + markdown(
                    ["configuration", *LIBRARY_COLUMNS.values()],
                    [[row.configuration, *library_cells(row, library)] for row in table],
                )
                for library, table in libraries
            ),
            "# Macros\n\n",
            markdown(["macro", "value"], [[name, value] for name, value in m.items()]),
        ]
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(prog="reval.evaluate", description="The numbers of the paper from its three runs.")
    ap.add_argument("--scb", type=Path, required=True, help="the directory of the SlopCodeBench run")
    ap.add_argument("--commit0", type=Path, required=True, help="the directory of the scored Commit0 run")
    ap.add_argument("--sweevo", type=Path, required=True, help="the directory of the scored SWE-EVO run")
    ap.add_argument("--out", type=Path, required=True, help="the LaTeX macros (numbers.tex)")
    ap.add_argument("--tables", type=Path, required=True, help="the tables as Markdown")
    a = ap.parse_args()
    by = trajectories(jsonl(a.scb / "rows.jsonl"))
    trajectory = trajectory_table(by)
    applications = {c: reval_work(mine, a.scb) for c, mine in by.items() if c in REVAL}
    paired, totals = paired_table(jsonl(a.scb / "paired.jsonl"))
    libraries = [
        (library, library_table(jsonl(run / "rows.jsonl"), library))
        for library, run in ((COMMIT0, a.commit0), (SWEEVO, a.sweevo))
    ]
    m = macros(trajectory, applications, paired, totals, libraries)
    a.out.write_text(latex(m))
    a.tables.write_text(tables(trajectory, applications, paired, libraries, m))
