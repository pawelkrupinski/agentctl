"""THE CONCEPT GROUPS: the concept duplicates among a language's units (concept_units.py), what the token clone groups
(clone_groups.py) miss -- one concept written twice with other names and literals, or with a few tokens more or less. Pure and
deterministic: units in, groups out, each pair saying why it matches.

  measured   a function of MIN_TOKENS shape tokens or more and MIN_STATEMENTS statements or more (a one-line delegation is no
             concept); a module's own statements are compared by fragment only (a script's constants are alike by kind)
  compared   by its shape when it holds logic (a decision, a loop or a computation); by its shape with the literals' texts kept
             when it holds none: a run of calls alone (an argument parser's table, a driver's steps) is one concept only when
             it passes the same literals, else every table of calls would match every other
  same       two units compared alike: one concept, renamed (type-2)
  near       two units whose shapes are NEAR alike or more (difflib's ratio over the shape tokens, no junk heuristic), sizes within
             SIZE_RATIO, found through a shared SHINGLE-token window (a window common to more than COMMON units is boilerplate,
             no evidence) (type-3)
  fragment   a run of statements two functions share wherever it sits in them (concept_fragments.py)
  nested     a pair inside a pair already found (two copies' inner callbacks, a fragment of two matched functions) is that pair

A GROUP is the units joined by same or near pairs; its rows are `concepts <file>`, the members of every group in that file. Keyed
by file, not by a group's file set: extracting one member of three, a group splitting in two or two groups merging can only lower
or keep each file's row, and no edit moves another file's key (a move inside a file changes none either)."""
from __future__ import annotations

import difflib
from dataclasses import dataclass
from typing import Dict, Iterable, List, Sequence, Set, Tuple

from ratchets import concept_fragments
from ratchets.concept_units import MODULE, Unit

MIN_TOKENS = 40
MIN_STATEMENTS = 2
NEAR = 0.85
SIZE_RATIO = 0.8
SHINGLE = 8
COMMON = 40
SHOWN_NAMES = 4
Row = Tuple[str, str, float]


@dataclass(frozen=True)
class Pair:
    first: Unit
    second: Unit
    similarity: float   # 1.0: the same shape
    why: str


@dataclass(frozen=True)
class Group:
    members: Tuple[Unit, ...]
    pairs: Tuple[Pair, ...]

    @property
    def tokens(self) -> int:
        return max(len(unit.shape) for unit in self.members)

    @property
    def files(self) -> Tuple[str, ...]:
        return tuple(sorted({unit.file for unit in self.members}))


def measured(units: Iterable[Unit]) -> List[Unit]:
    """The units big enough to hold a concept, in a stable order."""
    kept = [u for u in units if len(u.shape) >= MIN_TOKENS and u.statements >= MIN_STATEMENTS and u.name != MODULE]
    return sorted(kept, key=lambda u: (u.file, u.start, u.name))


def compared(unit: Unit) -> Tuple[str, ...]:
    """What a unit is compared by: its shape, or with no logic its shape with the literals kept."""
    return unit.shape if unit.logic else ("<no logic>",) + unit.kept


def renames(first: Unit, second: Unit) -> str:
    """The bound names that differ, `a->b`, the first few."""
    changed = [f"{a}->{b}" for a, b in zip(first.bound, second.bound) if a != b]
    shown = ", ".join(changed[:SHOWN_NAMES]) + (f" (+{len(changed) - SHOWN_NAMES})" if len(changed) > SHOWN_NAMES else "")
    return f"names {shown}" if changed else "names alike"


def literal_note(first: Unit, second: Unit) -> str:
    differing = sum(a != b for a, b in zip(first.literals, second.literals))
    return f"{differing} literal(s) differ" if differing else "literals alike"


def same_why(first: Unit, second: Unit) -> str:
    return f"same shape after renaming ({len(first.shape)} tokens); {renames(first, second)}; {literal_note(first, second)}"


def differing_lines(first: Unit, second: Unit, matcher: difflib.SequenceMatcher) -> str:  # type: ignore[type-arg]
    """The source lines the first and last differing token sit on, in each unit."""
    spans = [(i1, i2, j1, j2) for tag, i1, i2, j1, j2 in matcher.get_opcodes() if tag != "equal"]
    if not spans:
        return ""

    def lines_of(unit: Unit, low: int, high: int) -> str:
        found = unit.lines[min(low, len(unit.lines) - 1)], unit.lines[max(min(high, len(unit.lines)) - 1, 0)]
        return f"{found[0]}" if found[0] == found[1] else f"{found[0]}-{found[1]}"

    return (f"; differs at lines {lines_of(first, spans[0][0], spans[-1][1])}"
            f" / {lines_of(second, spans[0][2], spans[-1][3])}")


def near_why(first: Unit, second: Unit, ratio: float, matcher: difflib.SequenceMatcher) -> str:  # type: ignore[type-arg]
    return (f"{round(ratio * 100)}% of the normalised tokens alike ({len(first.shape)} / {len(second.shape)} tokens)"
            f"{differing_lines(first, second, matcher)}; {renames(first, second)}")


def same_pairs(units: Sequence[Unit]) -> List[Pair]:
    """Each unit with the first unit of its shape."""
    first_of: Dict[Tuple[str, ...], Unit] = {}
    pairs: List[Pair] = []
    for unit in units:
        found = first_of.setdefault(compared(unit), unit)
        if found is not unit:
            pairs.append(Pair(found, unit, 1.0, same_why(found, unit)))
    return pairs


def window_holders(units: Sequence[Unit]) -> Dict[Tuple[str, ...], Set[int]]:
    """Each SHINGLE-token window of the compared sequences, with the indexes of the units holding it."""
    holders: Dict[Tuple[str, ...], Set[int]] = {}
    for n, unit in enumerate(units):
        sequence = compared(unit)
        for i in range(len(sequence) - SHINGLE + 1):
            holders.setdefault(sequence[i:i + SHINGLE], set()).add(n)
    return holders


def candidates(units: Sequence[Unit]) -> Set[Tuple[int, int]]:
    """The index pairs of differently compared units sharing a window that is no boilerplate, alike in size and in holding logic."""
    found: Set[Tuple[int, int]] = set()
    for held in window_holders(units).values():
        if 1 < len(held) <= COMMON:
            ordered = sorted(held)
            found.update((a, b) for i, a in enumerate(ordered) for b in ordered[i + 1:] if alike_sizes(units[a], units[b]))
    return {(a, b) for a, b in found if compared(units[a]) != compared(units[b]) and units[a].logic == units[b].logic}


def alike_sizes(first: Unit, second: Unit) -> bool:
    small, big = sorted((len(first.shape), len(second.shape)))
    return small >= SIZE_RATIO * big


def near_pairs(units: Sequence[Unit]) -> List[Pair]:
    pairs: List[Pair] = []
    for a, b in sorted(candidates(units)):
        matcher = difflib.SequenceMatcher(None, compared(units[a]), compared(units[b]), autojunk=False)
        if matcher.quick_ratio() >= NEAR and matcher.ratio() >= NEAR:
            pairs.append(Pair(units[a], units[b], matcher.ratio(), near_why(units[a], units[b], matcher.ratio(), matcher)))
    return pairs


def fragment_pairs(units: Sequence[Unit]) -> List[Pair]:
    """Each fragment group's first copy with each other copy."""
    return [Pair(copies[0], copy, 1.0, f"the same {len(copy.shape)}-token run of statements, names renamed, literals alike")
            for copies in concept_fragments.fragments(units) for copy in copies[1:]]


def joined(pairs: Sequence[Pair]) -> List[Group]:
    """The groups the pairs join (union-find over their units), largest first."""
    parent: Dict[Unit, Unit] = {}

    def root(unit: Unit) -> Unit:
        while parent.setdefault(unit, unit) is not unit:
            unit = parent[unit]
        return unit

    for pair in pairs:
        parent[root(pair.second)] = root(pair.first)
    members: Dict[Unit, List[Unit]] = {}
    for unit in sorted(parent, key=lambda u: (u.file, u.start, u.end, u.name)):
        members.setdefault(root(unit), []).append(unit)
    by_root = {r: tuple(p for p in pairs if root(p.first) is r) for r in members}
    found = [Group(tuple(ms), by_root[r]) for r, ms in members.items()]
    return sorted(found, key=lambda g: (-g.tokens * len(g.members), g.members[0].file, g.members[0].start))


def outermost(pairs: Sequence[Pair]) -> List[Pair]:
    """The pairs not nested in another pair: neither of a pair's units inside the other, nor the two inside one pair's two."""
    def nested(pair: Pair, by: Pair) -> bool:
        return ((by.first.holds(pair.first) and by.second.holds(pair.second))
                or (by.second.holds(pair.first) and by.first.holds(pair.second)))

    own = [p for p in pairs if not p.second.holds(p.first) and not p.first.holds(p.second)]
    return [p for p in own if not any(nested(p, by) for by in own)]


def groups(units: Iterable[Unit]) -> List[Group]:
    """The concept groups of one language's units."""
    every = list(units)
    kept = measured(every)
    return joined(outermost(same_pairs(kept) + near_pairs(kept) + fragment_pairs(every)))


def rows(found: Iterable[Group]) -> List[Row]:
    """The `concepts <file>` rows: the members of every group in that file."""
    counts: Dict[str, int] = {}
    for group in found:
        for member in group.members:
            counts[member.file] = counts.get(member.file, 0) + 1
    return [("concepts", key, float(n)) for key, n in sorted(counts.items())]
