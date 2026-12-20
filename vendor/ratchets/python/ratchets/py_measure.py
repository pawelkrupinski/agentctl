"""THE PYTHON QUALITY MEASURE: the `(kind, key, value)` rows of the Python sources, from their own syntax trees and
tokens, held by py_quality.py to the quality baseline. Pure: the sources arrive as text, no file or process is read here.

  cognitive / cyclomatic / inner-defs / method-lines   <file>:<function>[#n]   py_functions.py
  file-lines <file>; copies <file>|<file>... (the copies of the clone groups spanning exactly those files)   py_clones.py
  cycle <member>|<member>...  files importing one another   imports.py
(fan-out, distance, layers, the design lint and the names are design_check.py's)"""
from __future__ import annotations

import ast
from typing import Dict, Iterable, List, Set, Tuple

from ratchets import imports
from ratchets import py_clones
from ratchets import py_functions
from ratchets.clone_groups import Token, copies_rows

Row = Tuple[str, str, float]
Tokens = Dict[str, List[Token]]
FUNCTION_KINDS = ("cognitive", "cyclomatic", "inner-defs", "method-lines")
LIMIT_KINDS = FUNCTION_KINDS + ("file-lines",)
ZERO_LIMITS = ("copies", "cycle")


def numbered_keys(path: str, names: Iterable[str]) -> List[str]:
    """Each function's key, `<path>:<name>`, a repeated name `#2`, `#3`... in the file's order (no line: an edit above
    never re-keys it)."""
    seen: Dict[str, int] = {}
    out: List[str] = []
    for name in names:
        seen[name] = seen.get(name, 0) + 1
        out.append(f"{path}:{name}" + (f"#{seen[name]}" if seen[name] > 1 else ""))
    return out


def parse_all(sources: Dict[str, str]) -> Tuple[Dict[str, ast.AST], List[str]]:
    """The trees of the sources that parse, and a line for each that does not (not measured)."""
    trees: Dict[str, ast.AST] = {}
    unparsed: List[str] = []
    for path, text in sources.items():
        try:
            trees[path] = ast.parse(text, filename=path)
        except SyntaxError as e:
            unparsed.append(f"{path} does not parse ({e.msg}, line {e.lineno}): not measured")
    return trees, unparsed


def function_rows(trees: Dict[str, ast.AST]) -> List[Row]:
    rows: List[Row] = []
    for path, tree in sorted(trees.items()):
        found = py_functions.functions(tree)
        for fn, key in zip(found, numbered_keys(path, (fn.name for fn in found))):
            rows += [("cognitive", key, fn.cognitive), ("cyclomatic", key, fn.cyclomatic),
                     ("inner-defs", key, fn.inner_defs), ("method-lines", key, fn.lines)]
    return rows


def file_rows(sources: Dict[str, str], tokens: Tokens, edges: Dict[str, Set[str]]) -> List[Row]:
    rows: List[Row] = [("file-lines", p, len(text.splitlines())) for p, text in sorted(sources.items())]
    return rows + copies_rows(tokens) + [("cycle", "|".join(members), len(members)) for members in imports.cycles(edges)]


def measure(sources: Dict[str, str], library: str) -> Tuple[List[Row], List[str]]:
    """Every row of the sources (all of them, past a limit or not), and the notes on files that did not parse; `library` is the
    registry's `python-library` setting, where an import may also resolve."""
    trees, unparsed = parse_all(sources)
    tokens = {p: py_clones.tokens_of(text) for p, text in sources.items()}
    return function_rows(trees) + file_rows(sources, tokens, imports.graph(trees, library)), unparsed


def over_limit(rows: List[Row], limits: Dict[str, float]) -> List[Row]:
    """The limits, then the rows past theirs."""
    kept = [r for r in rows if r[2] > limits[r[0]]]
    return [("limit", kind, value) for kind, value in limits.items()] + kept


def refuse_unparsed(unparsed: List[str]) -> None:
    """A file that does not parse is no measurement: ValueError (the gates exit 2), never a silent pass."""
    if unparsed:
        raise ValueError("could not measure: " + "; ".join(unparsed))
