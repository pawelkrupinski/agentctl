"""A FAMILY OF IMPLEMENTATIONS, REVIEWED AS ONE, for Python and JS/TS (the owner, 2026-12-15: "measure families in Python and
TypeScript/JS too, with the same density score as Scala"). The rule core: ONE implementation of ratchets.quality.Families' measure
over the types an extractor reads (family_python.py from `ast`, node/js-quality/family-facts.js from the TypeScript parser), so a
Python Protocol and a TS interface are judged exactly as a Scala trait is.

A FAMILY is an abstraction declaring an abstract member -- a Python Protocol or ABC, a TS interface or abstract class -- with
every type reaching it (each extractor resolves its parents to ids). A sub-abstraction folds into the topmost one; one member set
under several roots is one family; a registry (most members holding no def) is none. Its MEMBERS are the concrete types,
production and test; JUDGED all but the scenario-data stubs (a test member holding no logic). Its components, each a count of
DISTINCT shapes holding logic:

  clones      the clone groups (clone_groups.py, CLONE_TOKENS) spanning two members or more, every copy
              holding logic, the groups spanning the same members one clone
  concepts    a helper of one normalised name, HELPER_TOKENS long and holding logic, outside the family's contract, with bodies
              alike (token-bigram Jaccard >= SIMILAR) in two members or more: each name once
  bypass      members wrapping the family's type that do not reach its FORWARDING BASE (a base wrapping one), when it has one
  over-limit  the members' methods past a method limit (cognitive, cyclomatic, method-lines)
  drift       a clone or concept a test member shares with a production one: a fake re-implementing the real logic

  SMELL = 3 x drift + 2 x (clones + concepts) + over-limit
  SCORE = round(100 x SMELL / max(judged, 10) + 20 x bypassing / wrapping)

Pure: types in, measures out. The rows, report and explanation are family_rows.py's."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Callable, Dict, FrozenSet, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from ratchets import clone_groups

CLONE_TOKENS = 30   # ratchets.quality.Families.CloneTokens: lower than the global 50, a family's members being small and alike by design
HELPER_TOKENS = 15  # a helper shorter than this is an accessor or a constant, no concept
SIMILAR = 0.5       # two helper bodies are one concept at this token-bigram Jaccard
REGISTRY_SHARE = 0.8
SAME_MEMBERS = 0.9
PER_MEMBERS = 100
DENSITY_FLOOR = 10
BYPASS_WEIGHT = 20.0
WEIGHTS: Dict[str, int] = {"family-drift": 3, "family-clones": 2, "family-concepts": 2, "family-over-limit": 1}
COMPONENTS = ("family-clones", "family-concepts", "family-bypass", "family-over-limit", "family-drift")
KINDS = ("family",) + COMPONENTS
Token = clone_groups.Token
Place = Tuple[int, int]  # a line (1-based) and a column (0-based)


@dataclass(frozen=True)
class Limits:
    minimum: int = 5
    minimum_cloned: int = 3
    score: int = 20


def limits_of(table: Mapping[str, float]) -> Limits:
    """The design rules table's family limits (`family-min`, `family-min-cloned`, `family-score`), the defaults for any absent."""
    d = Limits()
    return Limits(int(table.get("family-min", d.minimum)), int(table.get("family-min-cloned", d.minimum_cloned)),
                  int(table.get("family-score", d.score)))


@dataclass(frozen=True)
class Rules:
    """The settings a consumer's measure differs in; the defaults are the Scala measure's."""
    one_family_per_clone: bool = True  # a clone group counts in the family holding most of its copies, every other drops it


@dataclass(frozen=True)
class MemberDef:
    name: str
    line: int
    end: int
    tokens: Tuple[str, ...]


@dataclass(frozen=True)
class OverLimit:
    name: str
    line: int
    what: str


@dataclass(frozen=True)
class TypeDef:
    """A type read by an extractor. `id` is `<path>:<qualified name>` (`<path>:<line>` an anonymous one), `parents` and
    `wrapped` the ids it extends / implements and wraps (`resolved` from `written` / `written_wraps`, its names as written)."""
    id: str
    name: str
    path: str
    start: int
    end: int
    abstract: bool
    production: bool
    parents: Tuple[str, ...] = ()
    wrapped: Tuple[str, ...] = ()
    abstract_members: int = 0
    open: bool = True  # a closed type (final, an enum, a data shape) is no family's root
    declared: FrozenSet[str] = frozenset()
    helpers: Tuple[MemberDef, ...] = ()
    over_limit: Tuple[OverLimit, ...] = ()
    defs: int = 0
    logic_lines: Tuple[int, ...] = ()
    logic_places: Tuple[Place, ...] = ()  # where the tokens making a body logic start, when the extractor knows columns
    written: Tuple[str, ...] = ()
    written_wraps: Tuple[str, ...] = ()  # the types it wraps as written (constructor parameters, fields)

    @property
    def where(self) -> str:
        return f"{self.path}:{self.start}"

    @property
    def scenario(self) -> bool:
        """A test member holding no logic is SCENARIO DATA: canned answers, never a smell."""
        return not self.production and not self.logic_lines

    def logic_within(self, start: Place, end: Place) -> bool:
        """Whether logic lies in the span: a place from the span's first token to its last one's end (a run that starts with the
        last token of a logic line and goes on through a signature holds none), else any line of the span."""
        if self.logic_places:
            return any(start <= place < end for place in self.logic_places)
        return any(start[0] <= line <= end[0] for line in self.logic_lines)

    def logic_in_lines(self, start: int, end: int) -> bool:
        return any(start <= line <= end for line in self.logic_lines)


Finder = Callable[[Sequence[TypeDef]], List[clone_groups.Group]]  # the clone groups among types each read as a file of its own: a copy names its type by its index


# ── resolving a written name ──

Resolve = Callable[[str, TypeDef, FrozenSet[str]], Optional[str]]  # (a name as written, the type writing it, the paths its source imports)


def resolver(types: Sequence[TypeDef]) -> Resolve:
    """resolve(written, the type writing it, the paths its source imports): the one named type it means -- the only one of that
    name, else the one in the same source, else the one in a source it imports -- or None."""
    by_name: Dict[str, List[TypeDef]] = {}
    for t in types:
        if t.name:
            by_name.setdefault(t.name.split(".")[-1], []).append(t)

    def resolve(written: str, origin: TypeDef, visible: FrozenSet[str]) -> Optional[str]:
        candidates = [c for c in by_name.get(written.split(".")[-1], []) if c.id.endswith(written.split(".")[-1])]
        for narrowed in (candidates, [c for c in candidates if c.path == origin.path], [c for c in candidates if c.path in visible]):
            if len(narrowed) == 1:
                return narrowed[0].id
        return None
    return resolve


def ids_of(resolve: Resolve, names: Sequence[str], t: TypeDef, visible: FrozenSet[str]) -> Tuple[str, ...]:
    """The ids the written names mean, the unresolved ones and the type itself left out, each once."""
    found = (resolve(w, t, visible) for w in names)
    return tuple(dict.fromkeys(p for p in found if p and p != t.id))


def resolved(types: Sequence[TypeDef], visible: Callable[[str], FrozenSet[str]],
             parent_resolver: Optional[Callable[[Sequence[TypeDef]], Resolve]] = None) -> List[TypeDef]:
    """The types with their parents and wrapped types resolved to ids (`visible(path)` the sources a source imports); the
    parents by `parent_resolver`'s resolver of the types, where an extractor reads a stricter rule than the name's."""
    resolve = resolver(types)
    resolve_parent = parent_resolver(types) if parent_resolver else resolve
    return [replace(t, parents=ids_of(resolve_parent, t.written, t, visible(t.path)),
                    wrapped=ids_of(resolve, t.written_wraps, t, visible(t.path))) for t in types]


# ── the families ──

@dataclass(frozen=True)
class Family:
    root: TypeDef
    bases: Tuple[TypeDef, ...]
    members: Tuple[TypeDef, ...]
    contract: FrozenSet[str]


def closure(start: TypeDef, step: Callable[[TypeDef], Iterable[TypeDef]]) -> List[TypeDef]:
    """Every type `step` reaches from `start`, transitively, `start` left out, in source order."""
    seen: Dict[str, TypeDef] = {}
    frontier = [start]
    while frontier:
        for nxt in step(frontier.pop()):
            if nxt.id not in seen and nxt.id != start.id:
                seen[nxt.id] = nxt
                frontier.append(nxt)
    return sorted(seen.values(), key=lambda t: (t.path, t.start))


def is_root(t: TypeDef) -> bool:
    return t.abstract and t.open and t.abstract_members > 0


class Graph:
    """The types' parent and child edges, by id."""

    def __init__(self, types: Sequence[TypeDef]) -> None:
        self.by_id = {t.id: t for t in types}
        self.children: Dict[str, List[TypeDef]] = {}
        for t in types:
            for p in (p for p in t.parents if p != t.id):
                self.children.setdefault(p, []).append(t)

    def up(self, t: TypeDef) -> List[TypeDef]:
        return [self.by_id[p] for p in t.parents if p in self.by_id]

    def down(self, t: TypeDef) -> List[TypeDef]:
        return self.children.get(t.id, [])

    def is_top(self, t: TypeDef) -> bool:
        """A root reaching no other root: the family's own, a sub-abstraction folding into it."""
        return is_root(t) and not any(is_root(a) for a in closure(t, self.up))

    def family(self, root: TypeDef) -> Family:
        below = closure(root, self.down)
        bases = tuple(b for b in below if b.abstract)
        above = [a for b in (root,) + bases for a in [b] + closure(b, self.up)]
        return Family(root, bases, tuple(m for m in below if not m.abstract), frozenset(n for a in above for n in a.declared))


def families(types: Sequence[TypeDef]) -> List[Family]:
    """Every family among the types: each abstraction declaring an abstract member that reaches no other such one, with every
    type reaching it; registries left out, one member set under several roots folded into one family."""
    graph = Graph(types)
    found = [graph.family(t) for t in types if graph.is_top(t)]
    return folded([f for f in found if not is_registry(f)])


def is_registry(f: Family) -> bool:
    """Most of its members (REGISTRY_SHARE) hold no def: values listed under one type, not implementations of a behaviour."""
    return bool(f.members) and sum(1 for m in f.members if m.defs == 0) >= REGISTRY_SHARE * len(f.members)


def same_family(a: Family, b: Family) -> bool:
    x, y = {m.id for m in a.members}, {m.id for m in b.members}
    shared = len(x & y)
    return bool(x) and bool(y) and shared >= SAME_MEMBERS * len(x) and shared >= SAME_MEMBERS * len(y)


def folded(found: Sequence[Family]) -> List[Family]:
    """A family folded into another (the larger, ties by root) holding SAME_MEMBERS of its members while it holds as many of
    the other's; the folded root kept as one of its bases."""
    kept: List[Family] = []
    for f in sorted(found, key=lambda f: (-len(f.members), f.root.id)):
        at = next((n for n, k in enumerate(kept) if same_family(k, f)), -1)
        if at < 0:
            kept.append(f)
            continue
        into = kept[at]
        known = {t.id for t in into.bases + into.members}
        kept[at] = replace(into, bases=into.bases + tuple(t for t in (f.root,) + f.bases if t.id not in known),
                           members=into.members + tuple(m for m in f.members if m.id not in known),
                           contract=into.contract | f.contract)
    return sorted(kept, key=lambda f: f.root.id)


# ── measuring a family ──

@dataclass(frozen=True)
class SharedClone:
    tokens: int
    copies: Tuple[Tuple[TypeDef, Place, Place], ...]

    @property
    def members(self) -> List[TypeDef]:
        return list({t.id: t for t, _, _ in self.copies}.values())

    @property
    def holds_logic(self) -> bool:
        """Every copy's lines hold logic: a shared constructor header or signature is the family's shape, no clone."""
        return all(t.logic_within(start, end) for t, start, end in self.copies)


@dataclass(frozen=True)
class Concept:
    name: str
    copies: Tuple[Tuple[TypeDef, MemberDef], ...]

    @property
    def members(self) -> List[TypeDef]:
        return list({t.id: t for t, _ in self.copies}.values())


@dataclass(frozen=True)
class Drift:
    shape: str
    fakes: Tuple[TypeDef, ...]
    production: Tuple[TypeDef, ...]


@dataclass(frozen=True)
class Health:
    family: Family
    clones: Tuple[SharedClone, ...] = ()
    concepts: Tuple[Concept, ...] = ()
    bypassing: Tuple[TypeDef, ...] = ()
    forwarding: Tuple[TypeDef, ...] = ()
    over_limit: Tuple[Tuple[TypeDef, OverLimit], ...] = ()
    drifting: Tuple[Drift, ...] = ()
    wrapping: Tuple[TypeDef, ...] = field(default=())

    @property
    def members(self) -> int:
        return len(self.family.members)

    @property
    def production(self) -> int:
        return sum(1 for m in self.family.members if m.production)

    @property
    def scenario(self) -> int:
        return sum(1 for m in self.family.members if m.scenario)

    @property
    def judged(self) -> int:
        return self.members - self.scenario

    def components(self) -> List[Tuple[str, int]]:
        return [("family-clones", len(self.clones)), ("family-concepts", len(self.concepts)),
                ("family-bypass", len(self.bypassing)), ("family-over-limit", len(self.over_limit)),
                ("family-drift", len(self.drifting))]

    def smell(self) -> int:
        return sum(n * WEIGHTS[kind] for kind, n in self.components() if kind in WEIGHTS)

    def contributions(self) -> List[Tuple[str, float]]:
        """Each component's share of the score: its points per PER_MEMBERS judged members, bypass its share of the wrappers."""
        share = len(self.bypassing) / len(self.wrapping) if self.wrapping else 0.0
        return [(kind, n * WEIGHTS[kind] * PER_MEMBERS / max(self.judged, DENSITY_FLOOR))
                for kind, n in self.components() if kind in WEIGHTS] + [("family-bypass", BYPASS_WEIGHT * share)]

    def score(self) -> int:
        return int(scala_round(sum(c for _, c in self.contributions())))

    def dominant(self) -> Optional[str]:
        scored = sorted((c for c in self.contributions() if c[1] > 0), key=lambda c: -c[1])
        return scored[0][0] if scored else None


def scala_round(x: float) -> float:
    """math.round's half-up, as Scala rounds the score (Python's round is half-even)."""
    return float(int(x + 0.5 + 1e-9)) if x >= 0 else -float(int(-x + 0.5 + 1e-9))


def nested_in_another(t: TypeDef, types: Sequence[TypeDef]) -> bool:
    """A type inside another of the family (a stub inside a member) is read as part of it, never twice."""
    return any(o.id != t.id and o.path == t.path and o.start <= t.start and t.end <= o.end and (o.start, o.end) != (t.start, t.end)
               for o in types)


def spans(read: Sequence[TypeDef], tokens: Mapping[str, Sequence[Token]]) -> Dict[str, List[Token]]:
    """Each type's tokens, keyed by its index in `read`: each type compared as its own file."""
    return {str(n): [tok for tok in tokens[t.path] if t.start <= tok[1] <= t.end] for n, t in enumerate(read)}


def shared(group: clone_groups.Group, read: Sequence[TypeDef]) -> SharedClone:
    return SharedClone(group.tokens, tuple((read[int(c.file)], (c.start, c.start_column), (c.end, c.end_column))
                                           for c in group.copies))


def clones_of(types: Sequence[TypeDef], tokens: Mapping[str, Sequence[Token]], find: Optional[Finder] = None) -> List[SharedClone]:
    """The clone groups among the types' spans (found by `find`, else among the tokens at CLONE_TOKENS), spanning two members
    or more, every copy holding logic; the groups spanning the same members merged into one clone."""
    read = [t for t in types if not nested_in_another(t, types) and t.path in tokens]
    groups = find(read) if find else clone_groups.groups_of_tokens(spans(read, tokens), CLONE_TOKENS)
    by_members: Dict[FrozenSet[str], List[SharedClone]] = {}
    for clone in (shared(g, read) for g in groups):
        if len(clone.members) > 1 and clone.holds_logic:
            by_members.setdefault(frozenset(m.id for m in clone.members), []).append(clone)
    return sorted(map(joined, by_members.values()), key=lambda c: (c.copies[0][0].path, c.copies[0][1]))


def joined(clones: Sequence[SharedClone]) -> SharedClone:
    """The groups spanning one set of members, one clone (CPD cuts an edited copy into several)."""
    return SharedClone(sum(c.tokens for c in clones), tuple(copy for c in clones for copy in c.copies))


def normalised(name: str) -> str:
    """Lowercase letters and digits only: `isOverload`, `is_overload` and `IsOverload` are one name."""
    return "".join(ch for ch in name.lower() if ch.isalnum())


def similarity(a: Sequence[str], b: Sequence[str]) -> float:
    """Jaccard similarity of two token sequences' bigram sets."""
    x, y = set(zip(a, a[1:])), set(zip(b, b[1:]))
    union = len(x | y)
    return len(x & y) / union if union else 0.0


def helpers_by_name(types: Sequence[TypeDef], contract: FrozenSet[str]) -> Dict[str, List[Tuple[TypeDef, MemberDef]]]:
    """The helpers that may be a concept -- outside the contract, HELPER_TOKENS long, holding logic -- by normalised name."""
    out: Dict[str, List[Tuple[TypeDef, MemberDef]]] = {}
    for t in types:
        for h in t.helpers:
            if len(h.tokens) >= HELPER_TOKENS and h.name not in contract and t.logic_in_lines(h.line, h.end):
                out.setdefault(normalised(h.name), []).append((t, h))
    return out


def alike(found: Sequence[Tuple[TypeDef, MemberDef]]) -> Tuple[Tuple[TypeDef, MemberDef], ...]:
    """The helpers of one name whose body is like another member's."""
    return tuple((t, h) for t, h in found if any(o.id != t.id and similarity(h.tokens, g.tokens) >= SIMILAR for o, g in found))


def concepts_of(types: Sequence[TypeDef], contract: FrozenSet[str]) -> List[Concept]:
    """The helpers of one normalised name with bodies alike in two members or more."""
    concepts = [Concept(name, alike(found)) for name, found in sorted(helpers_by_name(types, contract).items())]
    return [c for c in concepts if len(c.members) > 1]


def within(base: TypeDef, family: Family) -> Set[str]:
    """The ids of the family's types reaching `base` (itself included)."""
    found = {base.id}
    grew = True
    while grew:
        more = {t.id for t in family.bases + family.members if t.id not in found and any(p in found for p in t.parents)}
        found |= more
        grew = bool(more)
    return found


def drift(shape: str, members: Sequence[TypeDef]) -> Optional[Drift]:
    """A shape spanning a test member and a production one: a fake re-implementing the real logic."""
    fakes = tuple(m for m in members if not m.production)
    production = tuple(m for m in members if m.production)
    return Drift(shape, fakes, production) if fakes and production else None


def drift_of(clones: Sequence[SharedClone], concepts: Sequence[Concept]) -> List[Drift]:
    """Each clone or concept spanning a test member and a production one: one drift, however many fakes hold it."""
    shapes = [(f"clone of {c.tokens} tokens", c.members) for c in clones] + [(f"concept {c.name}", c.members) for c in concepts]
    return [d for d in (drift(shape, ms) for shape, ms in shapes) if d is not None]


def wrappers(family: Family) -> Tuple[Tuple[TypeDef, ...], Tuple[TypeDef, ...], Tuple[TypeDef, ...]]:
    """(its forwarding bases, the members wrapping the family's type, those of them bypassing the forwarding bases)."""
    names = {family.root.id} | {b.id for b in family.bases}
    forwarding = tuple(b for b in family.bases if names & set(b.wrapped))
    if not forwarding:
        return (), (), ()
    forwarded: Set[str] = set().union(*(within(b, family) for b in forwarding))
    wrapping = tuple(m for m in family.members if names & set(m.wrapped))
    return forwarding, wrapping, tuple(m for m in wrapping if m.id not in forwarded)


def health(family: Family, tokens: Mapping[str, Sequence[Token]], find: Optional[Finder] = None) -> Health:
    """The family's measure; scenario-data members left out of the clones and the concepts."""
    judged = family.bases + tuple(m for m in family.members if not m.scenario)
    clones = clones_of(judged, tokens, find)
    concepts = concepts_of(judged, family.contract)
    forwarding, wrapping, bypassing = wrappers(family)
    over = tuple((m, o) for m in family.members for o in m.over_limit)
    return Health(family, tuple(clones), tuple(concepts), bypassing, forwarding, over, tuple(drift_of(clones, concepts)), wrapping)


def measured(h: Health, limits: Limits) -> bool:
    """`family-min` members, or `family-min-cloned` when two of them share a clone."""
    return h.members >= limits.minimum or (h.members >= limits.minimum_cloned and bool(h.clones))


def clone_key(c: SharedClone) -> FrozenSet[str]:
    return frozenset(m.id for m in c.members)


def deduplicated(healths: Sequence[Health]) -> List[Health]:
    """ONE CLONE GROUP, ONE FAMILY: a clone is counted in the family holding the most of its copies, a tie to the root first by
    name; every other family drops it, and its drift is re-read from what it keeps."""
    claims: Dict[FrozenSet[str], Tuple[int, str]] = {}
    for h in healths:
        for c in h.clones:
            claim = (-len(c.copies), h.family.root.id)
            claims[clone_key(c)] = min(claims.get(clone_key(c), claim), claim)
    out = []
    for h in healths:
        kept = tuple(c for c in h.clones if claims[clone_key(c)][1] == h.family.root.id)
        out.append(replace(h, clones=kept, drifting=tuple(drift_of(kept, h.concepts))))
    return out


def measure(types: Sequence[TypeDef], tokens: Mapping[str, Sequence[Token]], rules: Rules = Rules(),
            find: Optional[Finder] = None) -> List[Health]:
    """Every family of the types, measured (their clones found by `find` where an extractor has a detector of its own)."""
    healths = [health(f, tokens, find) for f in families(types)]
    return deduplicated(healths) if rules.one_family_per_clone else healths


def past(healths: Sequence[Health], limits: Limits) -> List[Health]:
    return sorted((h for h in healths if measured(h, limits) and h.score() > limits.score), key=lambda h: h.family.root.id)


def ranked(healths: Sequence[Health], limits: Limits) -> List[Health]:
    """The measured families, worst first: the work list."""
    return sorted((h for h in healths if measured(h, limits)), key=lambda h: (-h.score(), -h.smell(), h.family.root.id))
