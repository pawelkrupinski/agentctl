"""A CONCEPT UNIT: one function or method of any language, as a front end (concept_python.py, the JS/TS reader) hands it to the
concept measure (concept_groups.py). Its SHAPE is the pre-order token list of its body's syntax tree, normalised so two copies
of one concept written with other names and literals have the same shape:

  bound names    every name the unit binds (its parameters, assignment / loop / `with` / `except` targets, comprehension
                 variables, inner defs) is a placeholder `$0`, `$1`, ... by first appearance
  free names     globals, builtins, imports and every attribute or member name stay as written: they carry the concept
                 (`requests.get` is not `json.loads`)
  literals       their kind (`<str>`, `<num>`, `<bool>`, `<None>`); `literals` keeps their texts, one for each such token
  left out       the unit's own name, its docstring, decorators and type annotations

`lines` is each token's source line (where a near match differs); `bound` the names behind the placeholders in order and
`literals` the literal texts in order (what a match's explanation names)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Tuple

MODULE = "<module>"  # a source's own top-level statements, one unit: it holds no other unit, its lines spanning theirs or not


@dataclass(frozen=True)
class Unit:
    file: str
    name: str          # qualified within its file: `Class.method`, `outer.inner`
    start: int         # first line (its def, decorators left out)
    end: int           # last line
    shape: Tuple[str, ...]
    lines: Tuple[int, ...]
    bound: Tuple[str, ...]
    literals: Tuple[str, ...]
    statements: int    # the statements of its body, nested ones included
    logic: bool        # it holds a decision, a loop or a computation: a run of calls alone (a table of arguments) is no concept

    @property
    def kept(self) -> Tuple[str, ...]:
        """The shape with each literal kind its text again: what a unit holding no logic is compared by (literals carry what a
        table of calls means)."""
        texts = iter(self.literals)
        return tuple(next(texts, token) if token.startswith("<") and token.endswith(">") else token for token in self.shape)

    def holds(self, other: "Unit") -> bool:
        """Whether another unit of this file sits inside this one (a module's statements hold none)."""
        return (self.name != MODULE and other is not self and other.file == self.file
                and self.start <= other.start and other.end <= self.end)

    @property
    def where(self) -> str:
        return f"{self.file}:{self.start}-{self.end} {self.name}"


def unit_of(row: Any, reader: str) -> Unit:
    """One unit of a reader's JSON row (the JS and the Scala readers write the same row); ValueError naming the field it lacks."""
    try:
        return Unit(file=str(row["file"]), name=str(row["name"]), start=int(row["start"]), end=int(row["end"]),
                    shape=tuple(row["shape"]), lines=tuple(int(n) for n in row["lines"]), bound=tuple(row["bound"]),
                    literals=tuple(str(t) for t in row["literals"]), statements=int(row["statements"]), logic=bool(row["logic"]))
    except (KeyError, TypeError) as e:
        raise ValueError(f"{reader}: a unit without {e}: not measured") from e
