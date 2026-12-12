"""Shared by the checks: the passes and the fixed point of the complexity extraction stage, computed here from
refactor.extract_for_complexity alone (independently of refactor.fixpoint), and the comparisons of a program before
and after its extractions. The target Python version is the interpreter's own (sys.version_info): the one that runs
the checks' programs."""

import ast
import re
import sys

from reval.core import refactor


def stage_passes(files):
    """One call of refactor.extract_for_complexity(files) split into its passes: (after, transformations, [(base,
    kept, out)]). base is the text a pass selected its extractions on (recorded from the stage's own selection call),
    kept its transformations in the order they were validated, out = refactor.emit(base, kept). The callers check that
    each pass's out is the next pass's base."""
    bases, select = [], refactor._complexity_extractions

    def recording(f, want, frozen, context):
        r = select(f, want, frozen, context)
        if want is None:
            bases.append((f, set(r[1])))
        return r

    refactor._complexity_extractions = recording
    try:
        after, kept = refactor.extract_for_complexity(files, {}, frozenset(), sys.version_info[:2])
    finally:
        refactor._complexity_extractions = select
    out, i = [], 0
    for base, selected in bases:
        k = i
        while k < len(kept) and kept[k] in selected:
            k += 1
        if k > i:
            out.append((base, kept[i:k], refactor.emit(base, kept[i:k], frozenset(), {})))
        i = k
    return after, kept, out


def stage_calls(files):
    """(after, passes, calls): the fixed point of the complexity extraction stage on files (the stage repeated while
    (excess complexity, size) falls), its passes (base, kept, out), and every call of the stage made (input, output,
    transformations). The stage is idempotent on files iff calls[1] is (calls[0]'s output, the same text, no
    transformation)."""
    cost, passes, calls = refactor.excess_and_size(files), [], []
    while True:
        after, kept, ps = stage_passes(files)
        calls.append((files, after, kept))
        if (lower := refactor.excess_and_size(after)) >= cost:
            return files, passes, calls
        passes += ps
        files, cost = after, lower


def stage_fixpoint(files):
    """(after, passes): the fixed point of the complexity extraction stage on files and its passes (base, kept, out)."""
    after, passes, _ = stage_calls(files)
    return after, passes


def definitions(text):
    """qualified name -> AST dump, for every def and class at any depth of one file."""
    tree, out = ast.parse(text), {}

    def walk(n, scope):
        for c in ast.iter_child_nodes(n):
            if isinstance(c, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                q = ".".join([*scope, c.name])
                out[q] = ast.dump(c, include_attributes=False)
                walk(c, [*scope, c.name])
            else:
                walk(c, scope)

    walk(tree, [])
    return out


def skeleton(text, extracted=frozenset(), original=None):
    """A file's statements other than function bodies: the top level and the class bodies in order, each def as its
    name, every other statement as its AST dump. The functions named in `extracted` are left out and, when `original`
    (the text the extractions started from) is given, so are their sentinel statements (sentinels)."""

    def walk(body, scope):
        out = []
        for s in body:
            if not scope and s in made:
                continue
            q = ".".join([*scope, getattr(s, "name", "")])
            if isinstance(s, ast.FunctionDef | ast.AsyncFunctionDef):
                if q not in extracted:
                    out.append(("def", q))
            elif isinstance(s, ast.ClassDef):
                out.append(
                    (
                        "class",
                        q,
                        walk(s.body, [*scope, s.name]),
                        [ast.dump(x) for x in s.bases + s.keywords + s.decorator_list],
                    )
                )
            else:
                out.append(ast.dump(s, include_attributes=False))
        return out

    tree = ast.parse(text)
    made = sentinels(tree, extracted, original) if original is not None else []
    return walk(tree.body, [])


def sentinels(tree, extracted, original):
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


def call_depth(after, transformations):
    """The longest chain of extracted functions calling one another in the program `after`. A call of an extracted
    function adds a stack frame over its caller's, so a chain of d of them adds d frames to every level of a
    recursion through the function they were extracted from."""
    extracted = {(m.path, m.helper) for m in transformations if m.kind == "outline"}
    calls = {}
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
    memo = {}

    def depth(h):
        if h not in memo:
            memo[h] = 0
            memo[h] = 1 + max((depth(g) for g in calls.get(h, ())), default=0)
        return memo[h]

    return max((depth(h) for h in extracted), default=0)
