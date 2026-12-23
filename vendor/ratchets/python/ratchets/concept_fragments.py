"""THE CONCEPT FRAGMENTS: a run of FRAGMENT_TOKENS normalised shape tokens or more that two units share, wherever it sits in
them (what whole-function matching misses: the same retry loop or request inside two functions that differ around it). Each
file's stream is its outermost units' shapes in order (a script's own statements are one unit, its header -- imports, path
bootstraps, the docstring -- left out by the front end), a boundary token between two units so no run crosses one; in it every
bound name is ONE placeholder `$` (the renaming need not be consistent within a run) and the literals keep their texts (with
names blinded too, every table of rows matched every other). The runs are clone_groups.py's. Each copy is a unit spanning its
lines, named after the unit holding it."""
from __future__ import annotations

from typing import Dict, List, Sequence

from ratchets import clone_groups
from ratchets.concept_units import Unit

FRAGMENT_TOKENS = 35


def outer_units(units: Sequence[Unit]) -> List[Unit]:
    """The units no other unit of their file holds, in file and line order."""
    by_file: Dict[str, List[Unit]] = {}
    for unit in units:
        by_file.setdefault(unit.file, []).append(unit)
    return sorted((u for held in by_file.values() for u in held if not any(other.holds(u) for other in held)),
                  key=lambda u: (u.file, u.start, u.name))


def blind(token: str) -> str:
    return "$" if token.startswith("$") else token


def streams(units: Sequence[Unit]) -> Dict[str, List[clone_groups.Token]]:
    """Each file's token stream: its outer units' kept shapes, names blinded, a boundary token after each."""
    found: Dict[str, List[clone_groups.Token]] = {}
    for n, unit in enumerate(outer_units(units)):
        stream = found.setdefault(unit.file, [])
        stream.extend((blind(token), line) for token, line in zip(unit.kept, unit.lines))
        stream.append((f"|{n}", unit.end))
    return found


def holder(units: Sequence[Unit], file: str, line: int) -> str:
    """The name of the innermost unit holding a line."""
    holding = [u for u in units if u.file == file and u.start <= line <= u.end]
    return min(holding, key=lambda u: u.end - u.start).name if holding else "<module>"


def fragment_unit(units: Sequence[Unit], copy: clone_groups.Copy, tokens: int) -> Unit:
    """A copy as a unit: its lines, its holder's name, `tokens` placeholder tokens for its size."""
    start, end = sorted((copy.start, copy.end))  # a canonical order (sorted keywords) may put a later line first
    return Unit(file=copy.file, name=holder(units, copy.file, start), start=start, end=end,
                shape=("fragment",) * tokens, lines=(copy.start,) * tokens, bound=(), literals=(), statements=0, logic=True)


def fragments(units: Sequence[Unit]) -> List[List[Unit]]:
    """The fragment groups of one language's units, each as its copies' units."""
    found = clone_groups.groups_of_tokens(streams(units), FRAGMENT_TOKENS)
    return [[fragment_unit(units, copy, group.tokens) for copy in group.copies] for group in found]
