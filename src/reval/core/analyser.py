"""The benchmark's static analyser as ReVal sees it: functions, flagged lines and scores.

The analyser is scb-check, at the version the benchmark's metric driver pins (ANALYSER_VERSION;
src/reval/remote/setup.sh installs it into the driver's environment). Every quantity here is computed in-process by
scb-check's own code, on files held in memory: its function extraction (cyclomatic complexity with nested defs
counted in the parent, source lines), its clone detection, its trivial-wrapper detection and its report. Its
one subprocess, `sg scan` over its bundled rules, is replaced by the same rules run through ast-grep's Python binding
(ast-grep-py at the version of the command-line tool), so no call starts a process. The semantics are those of
`check --include-all`, as the driver runs
it: no ignore or boundary directive, no per-file count threshold.

Importing this module reads nothing: the installed version is checked and the bundled rules are loaded on first use.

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
from collections.abc import Iterator
from dataclasses import dataclass, replace
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING

import yaml
from ast_grep_py import Config as RuleConfig
from ast_grep_py import SgNode, SgRoot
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
from scb_check.models import HIGH_COMPLEXITY_THRESHOLD, Flags, ParsedSymbol
from scb_check.reporting.score import _count_union_lines, compute_report
from scb_check.resources import rule_texts
from scb_check.walker import walk_python_files

if TYPE_CHECKING:
    from tree_sitter import Node, Tree

# The version of scb-check whose results the paper reports: the one the benchmark's metric driver pins.
ANALYSER_VERSION = "0.1.3"
SNAPSHOT_DIR_NAME = "snapshot"  # the directory name the benchmark gives a snapshot (slop_code.common's constant)
THRESHOLD: int = HIGH_COMPLEXITY_THRESHOLD
# scb-check writes the path of a file into what it reads of the file's text and reads it nowhere: the empty path
# stands for the path of a text that is read whatever its path is (_Text).
_ANY = Path()
_MIN_LINES: int = inspect.signature(detect_clones).parameters["min_lines"].default


@functools.cache
def _require_pinned_version() -> None:
    """Refuses an installed scb-check that is not the pinned one: its results are the ones the paper reports."""
    if (installed := version("scb-check")) != ANALYSER_VERSION:
        raise RuntimeError(f"scb-check {installed} installed, ReVal's analyser is scb-check {ANALYSER_VERSION}")


@functools.cache
def rules() -> tuple[RuleConfig, ...]:
    """The bundled rules of scb-check, in its order: of each rule document, the fields ast-grep matches by (those of
    its rule configuration). A rule is identified by its index here. Loaded on first use."""
    _require_pinned_version()
    return tuple(
        {k: d[k] for k in RuleConfig.__annotations__ if k in d}
        for _, text in rule_texts()
        for d in yaml.safe_load_all(text)
        if d
    )


@functools.cache
def _line_rules() -> tuple[RuleConfig, ...]:
    """The rules as ast_lines runs them. Only the union of match lines counts there, so the rules that are a bare
    `rule` run as one `any` (one traversal); those with constraints keep their own scope."""
    bare = [r["rule"] for r in rules() if r.keys() == {"rule"}]
    return {"rule": {"any": bare}}, *(r for r in rules() if r.keys() != {"rule"})


@dataclass(frozen=True, slots=True)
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


@dataclass(frozen=True, slots=True)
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


def _parse(text: str) -> Tree | None:
    """scb-check's syntax tree of text, None when its parser reports an error: scb-check skips a file that does not
    parse, and so does every function here."""
    _require_pinned_version()
    try:
        return parse_source(text)
    except ParseError:
        return None


def parses(text: str) -> bool:
    """Whether scb-check's parser accepts text."""
    return _parse(text) is not None


def qualnames(root: Node) -> dict[tuple[int, int], str]:
    """(line, column) of every function_definition at any depth under root -> its qualname. A name is the identifier
    Python binds: Python normalises identifiers to NFKC (PEP 3131), while the analyser's node holds the text as
    written."""
    out: dict[tuple[int, int], str] = {}

    def walk(node: Node, scope: tuple[str, ...]) -> None:
        for c in node.children:
            inner = scope
            if c.type in ("function_definition", "class_definition") and (n := name_from_node(c)) is not None:
                inner = (*scope, unicodedata.normalize("NFKC", n))
                if c.type == "function_definition":
                    out[(c.start_point.row + 1, c.start_point.column)] = ".".join(inner)
            walk(c, inner)

    walk(root, ())
    return out


def match_lines(root: SgNode, rule: RuleConfig) -> Iterator[tuple[int, int]]:
    """The first and the last line (1-based) of every match of rule under root, as `sg scan` reports them."""
    for m in root.find_all(rule):
        r = m.range()
        yield r.start.line + 1, r.end.line + 1


@functools.cache
def ast_lines(source: str) -> frozenset[int]:
    """The lines (1-based) that the matches of the bundled rules span. Cached per text: a candidate program shares
    all but its changed files with the program it was made from."""
    root = SgRoot(source, "python").root()
    return frozenset(i for r in _line_rules() for first, last in match_lines(root, r) for i in range(first, last + 1))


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


@dataclass(frozen=True, slots=True)
class _Symbols:
    """What scb-check's function extraction reads of one file's text: its source lines and its symbols (at the path
    _ANY)."""

    sloc: frozenset[int]
    symbols: tuple[ParsedSymbol, ...]


@dataclass(frozen=True, slots=True)
class _Clone:
    """A clone candidate of scb-check: its first and last line and the hash of its normalised subtree."""

    first: int
    last: int
    hash: str


@dataclass(frozen=True, slots=True)
class _Alias:
    """A top-level statement `name = dotted name`: its first and last line and the value as written."""

    first: int
    last: int
    value: str


@dataclass(frozen=True, slots=True)
class _Text:
    """What scb-check reads of one file's text, whatever the file's path and the other files are: its source lines;
    its symbols (at the path _ANY); the qualname of each symbol by position; its clone candidates and the number of
    candidates per hash; the source lines of its single-return functions; and its top-level aliases together with
    the file's imports (what the alias detection resolves)."""

    sloc: frozenset[int]
    symbols: tuple[ParsedSymbol, ...]
    names: dict[tuple[int, int], str]
    clones: tuple[_Clone, ...]
    hashes: Counter[str]
    wrappers: frozenset[int]
    aliases: tuple[_Alias, ...]
    imports: dict[str, str]


@functools.cache
def _symbols(text: str) -> _Symbols | None:
    """The source lines of text and scb-check's symbols of it (None when text does not parse)."""
    tree = _parse(text)
    if tree is None:
        return None
    sloc = sloc_line_numbers(text, tree)
    return _Symbols(sloc, extract_functions(_ANY, tree, sloc))


@functools.cache
def _text(text: str) -> _Text | None:
    """text as scb-check reads it (None when it does not parse), computed by scb-check's own functions run on the one
    file. Every part is a function of the file's tree alone: detect_clones takes its candidates file by file and
    groups them by hash; detect_trivial_wrappers takes the single-return functions file by file, and its aliases from
    each top-level assignment of a name to a dotted name (the shape its _alias_from_statement tests), whose value it
    then resolves against the whole program; the usages it attaches to a wrapper change no line."""
    read = _symbols(text)
    if read is None:
        return None
    tree = parse_source(text)
    one = ((_ANY, text, tree),)
    aliases = []
    for statement in tree.root_node.children:
        assignment = _assignment_from_statement(statement)
        if assignment is not None and len(assignment.named_children) == _ALIAS_ASSIGNMENT_PARTS:
            target, value = assignment.named_children
            if target.type == "identifier" and value.type in {"identifier", "attribute"}:
                aliases.append(_Alias(statement.start_point[0] + 1, statement.end_point[0] + 1, node_text(value)))
    clones = tuple(
        _Clone(c.start_line, c.end_line, c.group_hash) for c in _iter_clone_candidates(_ANY, text, tree, _MIN_LINES)
    )
    wrappers = frozenset(
        i for w in _single_return_function_wrappers(one, {_ANY: ""}) for i in range(w.start_line, w.end_line + 1)
    )
    return _Text(
        read.sloc,
        read.symbols,
        qualnames(tree.root_node),
        clones,
        Counter(c.hash for c in clones),
        wrappers & read.sloc,
        tuple(aliases),
        _imports_by_file(one)[_ANY],
    )


@dataclass(frozen=True, slots=True)
class _File:
    """One file of a program at its path: what scb-check reads of its text; scb-check's symbols of it, in scb-check's
    order within a file (first line, name); the functions they describe; and the names the file's functions define,
    each qualified by the module name scb-check gives the path. extract_functions writes the path into each symbol
    and each usage and reads it nowhere, so the symbols of a text are computed once and copied to each path."""

    path: str
    text: _Text
    symbols: tuple[ParsedSymbol, ...]
    functions: tuple[Function, ...]
    defs: dict[str, str]


@functools.cache
def _file(root: Path, f: str, text: str) -> _File | None:
    """The file f of a program under root with the given text (None when the text does not parse)."""
    t = _text(text)
    if t is None:
        return None
    p = root / f
    symbols = tuple(
        s.model_copy(update={"file": p, "usages": tuple(replace(u, file=p) for u in s.usages)}) for s in t.symbols
    )
    defs = _function_names_by_file(symbols, {p: module_name_for_path(p)}).get(p, {})
    symbols = tuple(sorted(symbols, key=lambda s: (s.start_line, s.name)))
    sloc = sorted(t.sloc)
    functions = tuple(
        Function(
            f,
            t.names[s.start],
            s.start_line,
            s.end_line,
            frozenset(sloc[bisect_left(sloc, s.start_line) : bisect_right(sloc, s.end_line)]),
            s.cyc_complexity,
            s.sloc,
        )
        for s in symbols
    )
    return _File(p.as_posix(), t, symbols, functions, defs)


def analyse(files: dict[str, str]) -> Analysis:
    """scb-check's analysis of files (relative path -> text). Files that fail to parse are skipped, as scb-check skips
    them. Module names follow the package layout of files (_root). A program with no file that parses (scb-check
    refuses it) has no function, no source line and no flagged line.

    Each file is read once per text (_text, _file), because a candidate program shares all but its changed file with
    the program it was made from. What relates files is computed on every call: a clone is a candidate whose hash
    another candidate of the program has, and an alias is a top-level assignment whose value resolves to a function
    of the program."""
    root = _root(frozenset(f for f in files if Path(f).name == "__init__.py"))
    at: dict[str, _File] = {}
    for f in sorted(files):
        r = _file(root, f, files[f])
        if r is not None:
            at[f] = r
    if not at:
        return Analysis({}, [], {}, ())
    count: Counter[str] = Counter()
    for r in at.values():
        count.update(r.text.hashes)
    cloned = {h for h, n in count.items() if n > 1}
    defined = frozenset(q for r in at.values() for q in r.defs.values())
    flagged = {}
    for f, r in at.items():
        t = r.text
        cl: set[int] = set()
        if not cloned.isdisjoint(t.hashes):
            cl = {i for c in t.clones if c.hash in cloned for i in range(c.first, c.last + 1)}
        tw = {
            i
            for a in t.aliases
            if _resolve_reference(a.value, t.imports, r.defs) in defined
            for i in range(a.first, a.last + 1)
        }
        flagged[f] = {"Cl": frozenset(cl & t.sloc), "Tw": t.wrappers | (tw & t.sloc)}
    order = sorted(at.values(), key=lambda r: r.path)  # scb-check's: path, first line, name
    return Analysis(
        {f: r.text.sloc for f, r in at.items()},
        list(itertools.chain.from_iterable(r.functions for r in order)),
        flagged,
        tuple(itertools.chain.from_iterable(r.symbols for r in order)),
    )


def starts(text: str) -> frozenset[int]:
    """The first lines of the analyser's functions in one file's text (scb-check's extract_functions alone)."""
    return frozenset(s.start_line for s in _symbols(text).symbols)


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
    """(erosion, verbosity) of files, as scb-check's own report gives them (compute_report) for this analysis: erosion
    is the share of the total cyclomatic complexity held by the functions above the threshold; verbosity is the number
    of flagged lines over the number of source lines (0 when there is no source line)."""
    a = analyse(files)
    fl = flags(a, files)
    report = compute_report(
        Flags.from_parts(
            all_functions=a.symbols,
            high_cc_functions=(s for s in a.symbols if s.is_high_cc()),
            total_loc_by_file=((Path(f), len(lines)) for f, lines in a.sloc.items()),
            clone_sloc_lines_by_file=((Path(f), d["Cl"]) for f, d in fl.items()),
            ast_sloc_lines_by_file=((Path(f), d["Ast"]) for f, d in fl.items()),
            trivial_wrapper_sloc_lines_by_file=((Path(f), d["Tw"]) for f, d in fl.items()),
        )
    )
    return report.erosion, report.verbosity
