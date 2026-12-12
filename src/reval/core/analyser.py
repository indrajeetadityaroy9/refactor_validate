"""The benchmark's static analyser as ReVal sees it: functions, flagged lines and scores.

The analyser is scb-check, at the version the benchmark's metric driver pins (ANALYSER_VERSION;
src/reval/remote/setup.sh installs it into the driver's environment). Every quantity here is computed in-process by
scb-check's own code, on files held in memory: its function extraction (cyclomatic complexity with nested defs
counted in the parent, source lines), its clone detection, its trivial-wrapper detection and its mass shares. Its
one subprocess, `sg scan` over its bundled rules, is replaced by the same rules run through ast-grep's Python binding
(ast-grep-py at the version of the command-line tool), so no call starts a process. The semantics are those of
`check --include-all`, as the driver runs
it: no ignore or boundary directive, no per-file count threshold.

Terms used below. The source lines of a file are the lines scb-check counts as code. A line is flagged when it is a
source line and lies in a clone ("Cl"), in a match of a bundled rule ("Ast") or in a trivial wrapper ("Tw")."""

from __future__ import annotations

import functools
import inspect
import itertools
import tempfile
import unicodedata
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass, replace
from importlib.metadata import version
from pathlib import Path

import yaml
from ast_grep_py import SgRoot
from scb_check.analysis.clones import _iter_clone_candidates, detect_clones
from scb_check.analysis.loc import sloc_line_numbers
from scb_check.analysis.parse import ParseError, parse_source
from scb_check.analysis.symbols import extract_functions
from scb_check.analysis.syntax import module_name_for_path, name_from_node
from scb_check.analysis.syntax import text as node_text
from scb_check.analysis.trivial_wrappers import (
    _ALIAS_ASSIGNMENT_PARTS,
    _assignment_from_statement,
    _function_names_by_file,
    _imports_by_file,
    _resolve_reference,
    _single_return_function_wrappers,
)
from scb_check.config import Config
from scb_check.models import HIGH_COMPLEXITY_THRESHOLD, ParsedSymbol
from scb_check.reporting.score import _count_union_lines, _mass_share
from scb_check.resources import rule_texts
from scb_check.walker import walk_python_files

# The version of scb-check whose results the paper reports: the one the benchmark's metric driver pins.
ANALYSER_VERSION = "0.1.3"
SNAPSHOT_DIR_NAME = "snapshot"  # the directory name the benchmark gives a snapshot (slop_code.common's constant)
THRESHOLD: int = HIGH_COMPLEXITY_THRESHOLD
_RULES = [
    {k: d[k] for k in ("rule", "constraints", "utils", "transform") if k in d}
    for _, t in rule_texts()
    for d in yaml.safe_load_all(t)
    if d
]
# Only the union of match lines counts, so the rules with a bare `rule` run as one `any` (one traversal); those with
# constraints keep their own scope.
RULES = [{"rule": {"any": [r["rule"] for r in _RULES if r.keys() == {"rule"}]}}] + [
    r for r in _RULES if r.keys() != {"rule"}
]


if version("scb-check") != ANALYSER_VERSION:
    raise RuntimeError(f"scb-check {version('scb-check')} installed, ReVal's analyser is scb-check {ANALYSER_VERSION}")


@dataclass(frozen=True)
class Function:
    """One function as the analyser reports it (scb-check's all_functions): its file, its qualname (the names of the
    enclosing classes and defs, dotted), its first and last line, `lines` the source lines within that span (so
    s = |lines|) and c its cyclomatic complexity."""

    path: str
    qualname: str
    start: int
    end: int
    lines: frozenset[int]
    c: int
    s: int


@dataclass(frozen=True)
class Analysis:
    """The analysis of a program: per file its source lines (sloc); the functions; per file the lines flagged
    as clones ("Cl") and as trivial wrappers ("Tw"), each within the source lines; and scb-check's symbols of the
    functions, in the order of the functions. The rule-flagged lines ("Ast"), the most expensive part and independent
    of the functions, are added by flags()."""

    sloc: dict[str, frozenset[int]]
    functions: list[Function]
    flagged: dict[str, dict[str, frozenset[int]]]
    symbols: tuple[ParsedSymbol, ...]


def program(snapshot: Path) -> dict[str, str]:
    """The files scb-check analyses under snapshot (relative posix path -> text, read as it reads them): the files it
    walks that parse (it skips the others)."""
    root = snapshot.resolve()
    texts = {
        f.relative_to(root).as_posix(): f.read_text(encoding="utf-8", errors="replace")
        for f in sorted(walk_python_files(root, Config(exclude=(), base_dir=root)))
    }
    return {f: t for f, t in texts.items() if parses(t)}


def parses(text: str) -> bool:
    try:
        parse_source(text)
    except ParseError:
        return False
    return True


def qualnames(root) -> dict[tuple[int, int], tuple[str, object]]:
    """(line, column) of every function_definition at any depth -> (qualname, node). A name is the identifier Python
    binds: Python normalises identifiers to NFKC (PEP 3131), while the analyser's node holds the text as written."""
    out = {}

    def walk(node, scope: tuple[str, ...]) -> None:
        for c in node.children:
            inner = scope
            if c.type in ("function_definition", "class_definition") and (n := name_from_node(c)) is not None:
                inner = scope + (unicodedata.normalize("NFKC", n),)
                if c.type == "function_definition":
                    out[(c.start_point.row + 1, c.start_point.column)] = (".".join(inner), c)
            walk(c, inner)

    walk(root, ())
    return out


@functools.cache
def ast_lines(source: str) -> frozenset[int]:
    """The lines (1-based) that the matches of the bundled rules span, as `sg scan` reports them. Cached per text: a
    candidate program shares all but its changed files with the program it was made from."""
    root = SgRoot(source, "python").root()
    return frozenset(
        i for r in RULES for m in root.find_all(r) for i in range(m.range().start.line + 1, m.range().end.line + 2)
    )


@functools.cache
def _root(inits: frozenset[str]) -> Path:
    """The root directory for one package layout: a real directory with the name the benchmark gives a snapshot,
    holding an empty marker for each __init__.py. scb-check derives module names from the __init__.py files on disk,
    and its trivial-wrapper detection resolves aliases through module names."""
    r = Path(tempfile.mkdtemp(prefix="reval-analyser-")) / SNAPSHOT_DIR_NAME
    for f in inits:
        (r / f).parent.mkdir(parents=True, exist_ok=True)
        (r / f).touch()
    r.mkdir(exist_ok=True)
    return r


@dataclass(frozen=True)
class _Text:
    """What scb-check reads of one file's text, whatever the file's path and the other files are: its source lines;
    its symbols (at the path _ANY); the qualname of each symbol by position; its clone candidates (first line, last
    line, the hash of the normalised subtree) and the number of candidates per hash; the source lines of its
    single-return functions; and, for each top-level statement `name = dotted name`, its lines and the value as
    written, together with the file's imports (what the alias detection resolves)."""

    sloc: frozenset[int]
    symbols: tuple[ParsedSymbol, ...]
    names: dict[tuple[int, int], str]
    clones: tuple[tuple[int, int, str], ...]
    hashes: Counter[str]
    wrappers: frozenset[int]
    aliases: tuple[tuple[int, int, str], ...]
    imports: dict[str, str]


_ANY = Path("x.py")
_MIN_LINES: int = inspect.signature(detect_clones).parameters["min_lines"].default


@functools.cache
def _symbols(text: str) -> tuple[frozenset[int], tuple[ParsedSymbol, ...]] | None:
    """The source lines of text and scb-check's symbols of it at the path _ANY (None when text does not parse)."""
    try:
        tree = parse_source(text)
    except ParseError:
        return None
    return (sloc := sloc_line_numbers(text, tree)), extract_functions(_ANY, tree, sloc)


@functools.cache
def _text(text: str) -> _Text | None:
    """text as scb-check reads it (None when it does not parse), computed by scb-check's own functions run on the one
    file. Every part is a function of the file's tree alone: detect_clones takes its candidates file by file and
    groups them by hash; detect_trivial_wrappers takes the single-return functions file by file, and its aliases from
    each top-level assignment of a name to a dotted name (_alias_from_statement), whose value it then resolves
    against the whole program; the usages it attaches to a wrapper change no line."""
    if _symbols(text) is None:
        return None
    (sloc, symbols), tree = _symbols(text), parse_source(text)
    one = ((_ANY, text, tree),)
    aliases = []
    for st in tree.root_node.children:
        if (n := _assignment_from_statement(st)) is not None and len(n.named_children) == _ALIAS_ASSIGNMENT_PARTS:
            target, value = n.named_children
            if target.type == "identifier" and value.type in {"identifier", "attribute"}:
                aliases.append((st.start_point[0] + 1, st.end_point[0] + 1, node_text(value)))
    clones = tuple((c.start_line, c.end_line, c.group_hash) for c in _iter_clone_candidates(*one[0], _MIN_LINES))
    return _Text(
        sloc,
        symbols,
        {at: q for at, (q, _) in qualnames(tree.root_node).items()},
        clones,
        Counter(h for _, _, h in clones),
        frozenset(
            i for w in _single_return_function_wrappers(one, {_ANY: ""}) for i in range(w.start_line, w.end_line + 1)
        )
        & sloc,
        tuple(aliases),
        _imports_by_file(one)[_ANY],
    )


@dataclass(frozen=True)
class _File:
    """One file of a program at its path: scb-check's symbols of it, in scb-check's order within a file (first line,
    name); the functions they describe; and the names the file's functions define, each qualified by the module name
    scb-check gives the path. extract_functions writes the path into each symbol and each usage and reads it
    nowhere, so the symbols of a text are computed once and copied to each path."""

    path: str
    symbols: tuple[ParsedSymbol, ...]
    functions: tuple[Function, ...]
    defs: dict[str, str]


@functools.cache
def _file(root: Path, f: str, text: str) -> _File | None:
    if (t := _text(text)) is None:
        return None
    p = root / f
    symbols = tuple(
        s.model_copy(update={"file": p, "usages": tuple(replace(u, file=p) for u in s.usages)}) for s in t.symbols
    )
    defs = _function_names_by_file(symbols, {p: module_name_for_path(p)}).get(p, {})
    symbols = tuple(sorted(symbols, key=lambda s: (s.start_line, s.name)))
    o = sorted(t.sloc)
    return _File(
        p.as_posix(),
        symbols,
        tuple(
            Function(
                f,
                t.names[s.start],
                s.start_line,
                s.end_line,
                frozenset(o[bisect_left(o, s.start_line) : bisect_right(o, s.end_line)]),
                s.cyc_complexity,
                s.sloc,
            )
            for s in symbols
        ),
        defs,
    )


def analyse(files: dict[str, str]) -> Analysis:
    """scb-check's analysis of files (relative path -> text). Files that fail to parse are skipped, as scb-check skips
    them. Module names follow the package layout of files (_root). A program with no file that parses (scb-check
    refuses it) has no function, no source line and no flagged line.

    Each file is read once per text (_text, _file), because a candidate program shares all but its changed file with
    the program it was made from. What relates files is computed on every call: a clone is a candidate whose hash
    another candidate of the program has, and an alias is a top-level assignment whose value resolves to a function
    of the program."""
    ROOT = _root(frozenset(f for f in files if Path(f).name == "__init__.py"))
    at = {f: (r, _text(files[f])) for f in sorted(files) if (r := _file(ROOT, f, files[f])) is not None}
    if not at:
        return Analysis({}, [], {}, ())
    count: Counter[str] = Counter()
    for _, t in at.values():
        count.update(t.hashes)
    cloned = {h for h, n in count.items() if n > 1}
    defined = frozenset(q for r, _ in at.values() for q in r.defs.values())
    flagged = {}
    for f, (r, t) in at.items():
        cl = (
            set()
            if cloned.isdisjoint(t.hashes)
            else {i for a, b, h in t.clones if h in cloned for i in range(a, b + 1)}
        )
        tw = {
            i for a, b, v in t.aliases if _resolve_reference(v, t.imports, r.defs) in defined for i in range(a, b + 1)
        }
        flagged[f] = {"Cl": frozenset(cl & t.sloc), "Tw": t.wrappers | (tw & t.sloc)}
    order = sorted((r for r, _ in at.values()), key=lambda r: r.path)  # scb-check's: path, first line, name
    return Analysis(
        {f: t.sloc for f, (_, t) in at.items()},
        list(itertools.chain.from_iterable(r.functions for r in order)),
        flagged,
        tuple(itertools.chain.from_iterable(r.symbols for r in order)),
    )


def starts(text: str) -> frozenset[int]:
    """The first lines of the analyser's functions in one file's text (scb-check's extract_functions alone)."""
    return frozenset(s.start_line for s in _symbols(text)[1])


def functions(files: dict[str, str]) -> list[Function]:
    """The analyser's functions of files."""
    return analyse(files).functions


def flags(a: Analysis, files: dict[str, str]) -> dict[str, dict[str, frozenset[int]]]:
    """The flagged lines of analysis a, per file and per kind ("Cl", "Ast", "Tw"), each within the source lines."""
    return {f: {**d, "Ast": ast_lines(files[f]) & a.sloc[f]} for f, d in a.flagged.items()}


def union(a: Analysis, files: dict[str, str]) -> int:
    """The number of source lines of a that a clone, a bundled rule or a trivial wrapper flags (the numerator of
    scb-check's verbosity score)."""
    fl = flags(a, files)
    return _count_union_lines(*({f: d[k] for f, d in fl.items()} for k in ("Cl", "Ast", "Tw")))


def flagged(files: dict[str, str]) -> int:
    """The number of flagged lines of files, as the analyser counts them."""
    return union(analyse(files), files)


def scores(files: dict[str, str]) -> tuple[float, float]:
    """(erosion, verbosity) of files by scb-check's own score functions: erosion is the share of the total cyclomatic
    complexity held by the functions above the threshold; verbosity is the number of flagged lines over the number
    of source lines (0 when there is no source line, as scb-check's count gives)."""
    a = analyse(files)
    total = sum(len(v) for v in a.sloc.values())
    return (
        _mass_share(a.symbols, tuple(s for s in a.symbols if s.is_high_cc()), "cc").score,
        union(a, files) / total if total else 0.0,
    )
