"""Shared by the checks: the passes and the fixed point of the complexity extraction stage, computed here from
refactor.extract_for_complexity alone (independently of refactor.fixpoint), the comparisons of a program before and
after its extractions."""

import ast
import dataclasses
import hashlib
import json
import re
import sys

from reval.core import analyser, refactor
from reval.core.refactor import Transformation

Files = dict[str, str]  # a program: path -> text
PYTHON = sys.version_info[:2]  # the target Python version: that of the interpreter that runs the checks' programs
NONE: frozenset[tuple[str, str]] = frozenset()  # no function excluded from refactoring
THRESHOLD = analyser.THRESHOLD  # the analyser's own threshold: the one the programs of the benchmark are refactored at
DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


@dataclasses.dataclass(frozen=True, slots=True)
class Pass:
    """One pass of the complexity extraction stage that kept a transformation."""

    base: Files  # the text the pass selected its extractions on
    kept: list[Transformation]  # its transformations, in the order they were validated
    out: Files  # refactor.emit(base, kept): the callers check that it is the next pass's base


@dataclasses.dataclass(frozen=True, slots=True)
class StageCall:
    """One call of refactor.extract_for_complexity."""

    before: Files
    after: Files
    kept: list[Transformation]
    passes: list[Pass]


@dataclasses.dataclass(frozen=True, slots=True)
class Fixpoint:
    """The stage repeated while (excess complexity, size) falls."""

    after: Files
    passes: list[Pass]  # those of the calls that lowered it
    calls: list[StageCall]  # every call made: the last one did not lower it


def stage_call(files: Files, threshold: int) -> StageCall:
    """One call of refactor.extract_for_complexity(files) under threshold, split into its passes. The base of a pass is recorded from
    the stage's own selection call."""
    bases: list[tuple[Files, set[Transformation]]] = []
    select = refactor._complexity_extractions

    def recording(
        f: Files, want: set | None, frozen: frozenset[tuple[str, str]], context: Files, threshold: int
    ) -> tuple[Files, list[Transformation]]:
        r = select(f, want, frozen, context, threshold)
        if want is None:
            bases.append((f, set(r[1])))
        return r

    refactor._complexity_extractions = recording
    after, kept = refactor.extract_for_complexity(files, {}, NONE, PYTHON, threshold)
    refactor._complexity_extractions = select
    passes, i = [], 0
    for base, selected in bases:
        k = i
        while k < len(kept) and kept[k] in selected:
            k += 1
        if k > i:
            passes.append(Pass(base, kept[i:k], refactor.emit(base, kept[i:k], NONE, {}, threshold)))
        i = k
    return StageCall(files, after, kept, passes)


def stage_fixpoint(files: Files, threshold: int) -> Fixpoint:
    """The fixed point of the complexity extraction stage on files under threshold. The stage is idempotent on files iff calls[1] is
    (calls[0]'s output, the same text, no transformation)."""
    cost, passes, calls = refactor.excess_and_size(files, threshold), [], []
    while True:
        call = stage_call(files, threshold)
        calls.append(call)
        lower = refactor.excess_and_size(call.after, threshold)
        if lower >= cost:
            return Fixpoint(files, passes, calls)
        passes += call.passes
        files, cost = call.after, lower


def definitions(text: str) -> dict[str, str]:
    """qualified name -> AST dump, for every def and class at any depth of one file."""
    out: dict[str, str] = {}

    def walk(n: ast.AST, scope: list[str]) -> None:
        for c in ast.iter_child_nodes(n):
            if isinstance(c, DEFS):
                out[".".join([*scope, c.name])] = ast.dump(c, include_attributes=False)
                walk(c, [*scope, c.name])
            else:
                walk(c, scope)

    walk(ast.parse(text), [])
    return out


def skeleton(text: str, extracted: frozenset[str], original: str | None) -> list:
    """A file's statements other than function bodies: the top level and the class bodies in order, each def as its
    name, every other statement as its AST dump. The functions named in `extracted` are left out and, when `original`
    (the text the extractions started from) is given, so are their sentinel statements (sentinels)."""

    def walk(body: list[ast.stmt], scope: list[str]) -> list:
        out = []
        for s in body:
            if not scope and s in made:
                continue
            q = ".".join([*scope, getattr(s, "name", "")])
            if isinstance(s, ast.FunctionDef | ast.AsyncFunctionDef):
                if q not in extracted:
                    out.append(("def", q))
            elif isinstance(s, ast.ClassDef):
                heads = [ast.dump(x) for x in s.bases + s.keywords + s.decorator_list]
                out.append(("class", q, walk(s.body, [*scope, s.name]), heads))
            else:
                out.append(ast.dump(s, include_attributes=False))
        return out

    tree = ast.parse(text)
    made = sentinels(tree, extracted, original) if original is not None else []
    return walk(tree.body, [])


def sentinels(tree: ast.Module, extracted: frozenset[str], original: str) -> list[ast.stmt]:
    """The sentinel statements of a file as the extraction stages write them (the value an extracted function returns
    for a variable it left unbound): a top-level `_name = []` whose name is no word of the text `original` and is
    assigned by no other top-level statement, that stands directly before the def of a function named in `extracted`
    and is read inside one."""
    words = set(re.findall(r"\w+", original))
    read = {
        n.id
        for d in tree.body
        if isinstance(d, ast.FunctionDef) and d.name in extracted
        for n in ast.walk(d)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
    }
    stored = [
        n.id
        for s in tree.body
        if not isinstance(s, ast.FunctionDef | ast.ClassDef)
        for n in ast.walk(s)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
    ]
    return [
        s
        for s, nxt in zip(tree.body, tree.body[1:], strict=False)
        if isinstance(s, ast.Assign)
        and len(s.targets) == 1
        and isinstance(t := s.targets[0], ast.Name)
        and t.id.startswith("_")
        and t.id not in words
        and stored.count(t.id) == 1
        and t.id in read
        and isinstance(s.value, ast.List)
        and not s.value.elts
        and isinstance(nxt, ast.FunctionDef)
        and nxt.name in extracted
    ]


def call_depth(after: Files, transformations: list[Transformation]) -> int:
    """The longest chain of extracted functions calling one another in the program `after`. A call of an extracted
    function adds a stack frame over its caller's, so a chain of d of them adds d frames to every level of a
    recursion through the function they were extracted from."""
    extracted = {(m.path, m.helper) for m in transformations if m.kind == "outline"}
    calls: dict[tuple[str, str], set[tuple[str, str]]] = {}
    for f, text in after.items():
        for n in ast.walk(ast.parse(text)):
            if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef):
                calls.setdefault((f, n.name), set()).update(
                    (f, c.func.id)
                    for c in ast.walk(n)
                    if isinstance(c, ast.Call)
                    and isinstance(c.func, ast.Name)
                    and (f, c.func.id) in extracted
                    and c.func.id != n.name
                )
    memo: dict[tuple[str, str], int] = {}

    def depth(h: tuple[str, str]) -> int:
        if h not in memo:
            memo[h] = 0  # a function met again on its own chain ends the chain
            memo[h] = 1 + max((depth(g) for g in calls.get(h, ())), default=0)
        return memo[h]

    return max((depth(h) for h in extracted), default=0)


def digest(files: Files) -> str:
    """A short digest of a program's text, for comparing the outputs of two runs."""
    return hashlib.sha1(json.dumps(sorted(files.items())).encode()).hexdigest()[:12]
