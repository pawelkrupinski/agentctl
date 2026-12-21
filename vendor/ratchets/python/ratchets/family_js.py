"""THE JS/TS SIDE of the family measure (families.py): the types node/js-quality/family_facts.js read -- interfaces, object types,
classes and interface-typed object literals of JS, TS and Svelte sources, production and test -- as families.TypeDef, their
methods past a limit the function measures of functions.js.

Two DIALECTS, the rules of the two consumers that measured JS/TS families before the library did (the reader of each is
family_facts.js's `--dialect`):

  ESTREE     estree facts; ids `<path>:<name>` (an anonymous type `<path>:<line>`, a repeated one `#2`...), parents and wrapped
             types as written and resolved here by name (the one type of that name, else the one in the same source); a
             clone group counts in every family it spans; only the production functions are measured; a function belongs to a
             type from its first line
  TYPESCRIPT  TypeScript-compiler facts, clones as jscpd finds them (family_clones.js); ids `<path>:<Scope.Name>`, parents and wrapped types already resolved to ids by the
             reader; a clone group counts in the family holding most of its copies; the test functions are measured too; a
             function belongs to a type from the line after its first

Pure: the facts in, the types and each file's tokens out."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Sequence, Tuple

from ratchets import clone_groups, families
from ratchets.families import MemberDef, OverLimit, TypeDef

Fact = Mapping[str, Any]
Functions = Mapping[str, Sequence[Tuple[int, str, Mapping[str, float]]]]  # file -> (line, name, {measure: value})
FUNCTION_MEASURES = (("cognitive", "cognitive"), ("cyclomatic", "cyclomatic"), ("method-lines", "lines"))


@dataclass(frozen=True)
class Dialect:
    name: str
    resolved_by_reader: bool      # the facts carry parents and wrapped types as ids: no resolving here
    rules: families.Rules
    measures_test_functions: bool  # the functions of a test member's file are measured too (estree': production files only)
    function_from_first_line: bool  # a function whose first line is the type's first belongs to it
    jscpd_clones: bool            # the clone groups are jscpd's (30 tokens, text mode), else counted over the tokens (clone_groups.py)


ESTREE = Dialect("estree", resolved_by_reader=False, rules=families.Rules(one_family_per_clone=False), measures_test_functions=False,
                 function_from_first_line=True, jscpd_clones=False)
TYPESCRIPT = Dialect("typescript", resolved_by_reader=True, rules=families.Rules(one_family_per_clone=True), measures_test_functions=True,
                    function_from_first_line=False, jscpd_clones=True)
DIALECTS = {d.name: d for d in (ESTREE, TYPESCRIPT)}


def functions_of_tsv(functions_tsv: str) -> Dict[str, List[Tuple[int, str, Dict[str, float]]]]:
    """The JS/TS report's functions.tsv (`file line name area cognitive cyclomatic inner-defs lines`), by file."""
    out: Dict[str, List[Tuple[int, str, Dict[str, float]]]] = {}
    for line in functions_tsv.splitlines()[1:]:
        cells = line.split("\t")
        if len(cells) >= 8 and cells[1].isdigit():
            values = {"cognitive": float(cells[4]), "cyclomatic": float(cells[5]), "method-lines": float(cells[7])}
            out.setdefault(cells[0], []).append((int(cells[1]), cells[2], values))
    return out


def functions_of_rows(rows: Sequence[Fact]) -> Dict[str, List[Tuple[int, str, Dict[str, float]]]]:
    """family_functions.js's rows (`{file, line, name, cognitive, cyclomatic, lines, ...}`), by file."""
    out: Dict[str, List[Tuple[int, str, Dict[str, float]]]] = {}
    for row in rows:
        values = {measure: float(row[field]) for measure, field in FUNCTION_MEASURES}
        out.setdefault(str(row["file"]), []).append((int(row["line"]), str(row["name"]), values))
    return out


def over_limit(t: TypeDef, functions: Functions, limits: Mapping[str, float], dialect: Dialect) -> Tuple[OverLimit, ...]:
    """The functions of the type's file inside it past a method limit."""
    first = t.start if dialect.function_from_first_line else t.start + 1
    return tuple(OverLimit(name, line, f"{kind} {value:g}") for line, name, values in functions.get(t.path, ())
                 if first <= line <= t.end for kind, value in values.items() if value > limits[kind])


def helper_of(fact: Fact) -> MemberDef:
    return MemberDef(str(fact["name"]), int(fact["line"]), int(fact["end"]), tuple(str(t) for t in fact["tokens"]))


def type_of(path: str, fact: Fact, production: bool, dialect: Dialect) -> TypeDef:
    """A type read as the dialect says (its over-limit methods are `with_over_limit`'s)."""
    start, name = int(fact["start"]), str(fact["name"])
    return TypeDef(
        id=str(fact.get("id") or f"{path}:{name or start}"), name=name, path=path, start=start, end=int(fact["end"]),
        abstract=bool(fact["abstract"]), production=production, abstract_members=int(fact["abstractMembers"]),
        parents=tuple(str(p) for p in fact.get("parents", ())), wrapped=tuple(str(w) for w in fact.get("wrapped", ())),
        declared=frozenset(str(d) for d in fact["declared"]), helpers=tuple(helper_of(h) for h in fact["helpers"]),
        defs=int(fact["defs"]), logic_lines=tuple(int(n) for n in fact["logicLines"]), written=tuple(str(w) for w in fact["written"]),
        written_wraps=tuple(str(w) for w in fact["wraps"]), open=bool(fact.get("open", True)))


def unique_ids(types: Sequence[TypeDef]) -> List[TypeDef]:
    """Two types of one id keep apart: the second and later keyed `#2`, `#3`..."""
    seen: Counter[str] = Counter()
    out: List[TypeDef] = []
    for t in types:
        seen[t.id] += 1
        out.append(t if seen[t.id] == 1 else replace(t, id=f"{t.id}#{seen[t.id]}"))
    return out


def raw_types(read: Mapping[str, Mapping[str, Any]], production: FrozenSet[str], dialect: Dialect) -> List[TypeDef]:
    return [type_of(path, fact, path in production, dialect) for path, facts in sorted(read.items()) for fact in facts["types"]]


def types_of(read: Mapping[str, Mapping[str, Any]], production: FrozenSet[str], dialect: Dialect) -> List[TypeDef]:
    """The types the reader read (`file -> {types, tokens}`), resolved by name where the reader left that to us."""
    types = unique_ids(raw_types(read, production, dialect))
    return types if dialect.resolved_by_reader else families.resolved(types, lambda _: frozenset())


def with_over_limit(types: Sequence[TypeDef], functions: Functions, limits: Mapping[str, float], dialect: Dialect) -> List[TypeDef]:
    """Each concrete type holding the functions past a limit that `functions` (the rows of the files measured) lists."""
    return [t if t.abstract else replace(t, over_limit=over_limit(t, functions, limits, dialect)) for t in types]


def tokens_of(read: Mapping[str, Mapping[str, Any]]) -> Dict[str, List[clone_groups.Token]]:
    return {path: [(str(t[0]), int(t[1])) for t in facts["tokens"]] for path, facts in read.items()}


def member_files(types: Sequence[TypeDef], dialect: Dialect) -> List[str]:
    """The files holding a member of a family -- a production one, or any where the dialect measures test functions too: the
    ones whose functions are measured."""
    return sorted({m.path for f in families.families(types) for m in f.members if m.production or dialect.measures_test_functions})


def measure(types: Sequence[TypeDef], read: Mapping[str, Mapping[str, Any]], dialect: Dialect,
            find: Optional[families.Finder] = None) -> List[families.Health]:
    """Every family of the types, measured: its clones found by `find` where given, else among the tokens."""
    return families.measure(types, tokens_of(read), dialect.rules, find)
