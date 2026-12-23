"""PARITY, THE DECISIONS (the shared library's equivalence proof, design section 4; the run is parity_run.py): what must be
identical when a consumer's own measuring code is replaced by this library, and what a difference is. Pure: no file, git or
process is touched here; parity_run.py reads them and hands the values in.

  rows      the measured TSVs of the consumer's code (before) and of the library (after): the same lines in every file,
            order apart. A file only one side wrote, and a line only one side has, is each a difference.
  verdicts  the judge run both ways over the same commit range: the same exit code and the same lines it said. A release
            that changes the measure declares its row differences; a verdict difference is then accepted only when every
            differing line names a key (`kind key`, the first two cells of a declared measured row) that a declared row
            difference covers (unexplained_mismatches), or is the keyless frame of a gate whose every differing row is
            declared (framed_lines: a gate flipped from held to refused by declared rows alone).
  updates   `--update` both ways over the same checkout: byte-identical baseline files, the same exit code. Given the declared
            row differences, a baseline may differ only in rows naming a declared key, and the exit code only as a success
            beside a refusal whose differing output those keys and their gate's frame explain (THE UPDATE RULE,
            unexplained_baselines and unexplained_update).

An intended difference is a row of expected-diff.tsv (`<file>TAB<side>TAB<line>TAB<why>`, side `-` = only before, `+` = only
after; a why is a specific reason, reasons.py): the change that makes it names it and carries the parity diff. A row that no
difference matches is stale and is a finding too, so the table never keeps a difference that is gone.

Exit 0 identical, 1 a difference, 2 could not compare (nothing measured, a vacuous fixture, an unreadable table)."""
from __future__ import annotations

import collections
import dataclasses
import re
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from ratchets import frame_text, gate_frames, reasons

ABSENT = "(file absent)"
SIDES = ("-", "+")
SCANNED = "scanned\t"  # a vacuity floor's count of what a measure read: only compared when the floor rule did not change


@dataclasses.dataclass(frozen=True)
class Difference:
    file: str
    side: str  # "-" only before, "+" only after
    line: str

    def __str__(self) -> str:
        return f"{self.side} {self.file}: {self.line}"


@dataclasses.dataclass(frozen=True)
class Allowed:
    file: str
    side: str
    line: str
    why: str

    def matches(self, found: Difference) -> bool:
        return (self.file, self.side, self.line) == (found.file, found.side, found.line)


@dataclasses.dataclass(frozen=True)
class Verdict:
    """What a judge did over one range: its exit code and the lines it said (stdout, then stderr)."""
    code: int
    lines: Tuple[str, ...]

    @classmethod
    def of(cls, code: int, stdout: str, stderr: str) -> "Verdict":
        said = [line.rstrip() for line in (stdout + stderr).splitlines()]
        return cls(code, tuple(line for line in said if line))


@dataclasses.dataclass(frozen=True)
class Mismatch:
    name: str
    before: Verdict
    after: Verdict

    def __str__(self) -> str:
        return (f"{self.name}: before exit {self.before.code}, after exit {self.after.code}"
                + "".join(f"\n  {d}" for d in line_changes(self.before.lines, self.after.lines)))


@dataclasses.dataclass(frozen=True)
class Fixture:
    name: str
    range: str
    refused: bool  # the judge is known to refuse it (exit 1); False = it is known to hold (exit 0)


def line_changes(before: Sequence[str], after: Sequence[str]) -> List[str]:
    """The lines only one side said, `- line` / `+ line`, in the order each side said them."""
    return [f"{side} {lines[i]}" for side, lines, changed in side_changes(before, after) for i in changed]


def side_changes(before: Sequence[str], after: Sequence[str]) -> List[Tuple[str, Sequence[str], List[int]]]:
    """(`-`, before, the indexes of the lines only before said), then the same for `+` and after."""
    return [("-", before, unmatched(before, after)), ("+", after, unmatched(after, before))]


def unmatched(mine: Sequence[str], theirs: Sequence[str]) -> List[int]:
    """The indexes of `mine`'s lines `theirs` does not say (a multiset: a line said twice is matched twice)."""
    kept = collections.Counter(theirs)
    return [i for i, line in enumerate(mine) if not _take(kept, line)]


def _take(counts: "collections.Counter[str]", line: str) -> bool:
    if counts[line] > 0:
        counts[line] -= 1
        return True
    return False


def lines_of(text: str, ignore_scanned: bool) -> List[str]:
    """A measured file's lines, the empty ones and (when asked) the `scanned` floor counts left out."""
    return [line for line in text.splitlines() if line.strip() and not (ignore_scanned and line.startswith(SCANNED))]


def row_differences(before: Mapping[str, str], after: Mapping[str, str], ignore_scanned: bool = False) -> List[Difference]:
    """Every line (a multiset: order is no difference) and every file only one side has, by file name then side."""
    out: List[Difference] = []
    for name in sorted(set(before) | set(after)):
        if name not in after or name not in before:
            out.append(Difference(name, "-" if name in before else "+", ABSENT))
        mine = lines_of(before.get(name, ""), ignore_scanned)
        theirs = lines_of(after.get(name, ""), ignore_scanned)
        out += [Difference(name, line[0], line[2:]) for line in line_changes(mine, theirs)]
    return out


def parse_allowed(text: str) -> List[Allowed]:
    """expected-diff.tsv: `file side line why` per row (comments and blank lines skipped); ValueError names a bad row."""
    out: List[Allowed] = []
    for number, cells in table_rows(text, "expected-diff.tsv", 4, "file<TAB>-|+<TAB>line<TAB>why", lambda c: c[1] in SIDES,
                                    or_more=True):
        file, side, line, why = cells[0], cells[1], "\t".join(cells[2:-1]), cells[-1]  # a measured row has tabs of its own
        problems = reasons.reason_problems(file, why)
        if problems:
            raise ValueError(f"expected-diff.tsv:{number}: the why is no specific reason: {'; '.join(problems)}")
        out.append(Allowed(file, side, line, why))
    return out


def table_rows(text: str, name: str, width: int, shape: str, valid: Callable[[List[str]], bool],
               or_more: bool = False) -> List[Tuple[int, List[str]]]:
    """A hand-written table's rows as (line number, cells), comments and blank lines skipped; ValueError names a row that is
    not `width` cells (`or_more`: or more) or that `valid` refuses."""
    out: List[Tuple[int, List[str]]] = []
    for number, row in enumerate(text.splitlines(), 1):
        if not row.strip() or row.startswith("#"):
            continue
        cells = row.split("\t")
        if (len(cells) < width if or_more else len(cells) != width) or not valid(cells):
            raise ValueError(f"{name}:{number}: want `{shape}`, got {row!r}")
        out.append((number, cells))
    return out


def unexpected(found: Sequence[Difference], allowed: Sequence[Allowed]) -> Tuple[List[Difference], List[Allowed]]:
    """(the differences no row allows, the rows no difference matches)."""
    refused = [d for d in found if not any(a.matches(d) for a in allowed)]
    stale = [a for a in allowed if not any(a.matches(d) for d in found)]
    return refused, stale


def parse_fixtures(text: str) -> List[Fixture]:
    """The known cases: `name range refused|held` per row; ValueError names a bad row."""
    rows = table_rows(text, "fixtures", 3, "name<TAB>range<TAB>refused|held", lambda c: c[2] in ("refused", "held"))
    return [Fixture(cells[0], cells[1], cells[2] == "refused") for _, cells in rows]


def vacuous_fixtures(fixtures: Sequence[Fixture], before: Mapping[str, Verdict]) -> List[str]:
    """A fixture the BEFORE judge does not answer as its row says proves nothing about the library: named, so the run is
    could-not-compare rather than a pass."""
    out: List[str] = []
    for fixture in fixtures:
        want = 1 if fixture.refused else 0
        code = before[fixture.name].code
        if code != want:
            out.append(f"fixture {fixture.name} ({fixture.range}) is meant to be {'refused' if fixture.refused else 'held'}"
                       f" but the before judge exited {code}")
    return out


def mismatches(before: Mapping[str, Verdict], after: Mapping[str, Verdict]) -> List[Mismatch]:
    return [Mismatch(name, before[name], after[name]) for name in before if before[name] != after[name]]


def declared_keys(allowed: Sequence[Allowed]) -> Set[Tuple[str, str]]:
    """The (kind, key) of every declared row difference whose line is a measured row `kind<TAB>key<TAB>...`."""
    cells = [a.line.split("\t") for a in allowed]
    return {(c[0], c[1]) for c in cells if len(c) >= 2}


def names_key(line: str, key: Tuple[str, str]) -> bool:
    """Whether a verdict line names the key as the gate says it: `kind key` as whole words, so `effect a.py` is not named by
    `effect a.py:files` or `effect ba.py`; a `:` after the key only ends it before a space (`kind key: 5, past ...`)."""
    kind, name = key
    return re.search(rf"(?<![\w./:-]){re.escape(kind)} {re.escape(name)}(?![\w./-])(?!:\S)", line) is not None


COULD_NOT_JUDGE = 2  # a gate's exit for "could not measure": never a row's effect, whatever line it printed


def unexplained(mismatch: Mismatch, keys: Set[Tuple[str, str]]) -> List[str]:
    """`unexplained_by` with the library's gate frames."""
    return unexplained_by(mismatch, keys, gate_frames.frames())


def unexplained_by(mismatch: Mismatch, keys: Set[Tuple[str, str]], frames: Sequence[frame_text.Frame]) -> List[str]:
    """What keeps a verdict difference red given the declared keys (empty = it is explained): every differing line must name
    a declared key or be a frame line `framed_lines` explains, and an exit-code change needs at least one differing line to
    come from (a code change alone is unexplained)."""
    changes = line_changes(mismatch.before.lines, mismatch.after.lines)
    framed = framed_lines(mismatch, keys, frames)
    out = [f"{c}  (names no declared key)" for c in changes if c not in framed and not any(names_key(c, k) for k in keys)]
    before, after = mismatch.before.code, mismatch.after.code
    if before != after and COULD_NOT_JUDGE in (before, after):
        out.append(f"exit {before} -> {after}: a judge that could not judge ({COULD_NOT_JUDGE}) is no declared difference")
    elif before != after and not changes:
        out.append(f"exit {before} -> {after} with no differing line to explain it")
    return out


def framed_lines(mismatch: Mismatch, keys: Set[Tuple[str, str]], frames: Sequence[frame_text.Frame]) -> Set[str]:
    """THE FRAME RULE: the differing keyless lines (`- line` / `+ line`) a gate's flip explains. A gate flipped from held to
    refused (or back) also changes its frame (frame_text.py: the summary, a header over its rows, the advice), which names no key.
    Such a line is explained only when (a) it is the frame of a library gate, as that gate prints it; (b) the same difference
    holds at least one row of THAT gate (an item under one of its headers, on either side); (c) every such row names a declared
    key. A row is the gate's by where it is printed, under the gate's own header, never by its kind: gates share kinds."""
    rows, framing = differing_by_role(mismatch, frames)
    return {change for change, gate in framing
            if not names_any(change, keys) and rows[gate] and all(names_any(row, keys) for row in rows[gate])}


def names_any(line: str, keys: Set[Tuple[str, str]]) -> bool:
    return any(names_key(line, k) for k in keys)


ROW, FRAME = "row", "frame"


def differing_by_role(mismatch: Mismatch, frames: Sequence[frame_text.Frame]) -> Tuple[Dict[str, List[str]], List[Tuple[str, str]]]:
    """(gate title -> its differing rows, each differing frame line with its gate's title), both sides' `- ` / `+ ` lines."""
    rows: Dict[str, List[str]] = collections.defaultdict(list)
    framing: List[Tuple[str, str]] = []
    for side, lines, changed in side_changes(mismatch.before.lines, mismatch.after.lines):
        roles = frame_roles(lines, frames)
        for i in changed:
            gate, role = roles[i]
            if role == ROW:
                rows[gate].append(f"{side} {lines[i]}")
            elif role == FRAME:
                framing.append((f"{side} {lines[i]}", gate))
    return rows, framing


def frame_roles(lines: Sequence[str], frames: Sequence[frame_text.Frame]) -> List[Tuple[str, str]]:
    """For each line, (its gate's title, ROW | FRAME), or ("", "") for a line of no gate (line_role)."""
    out: List[Tuple[str, str]] = []
    block: Optional[frame_text.Frame] = None  # the gate whose block the next line may continue
    for line in lines:
        out.append(line_role(line, block, frames))
        block = next((f for f in frames if f.heads(line)), None) or (block if line.startswith(frame_text.ITEM) else None)
    return out


def line_role(line: str, block: Optional[frame_text.Frame], frames: Sequence[frame_text.Frame]) -> Tuple[str, str]:
    """An item (`  - ...`) in the run right under a gate's header is the gate's row; the line closing that run is the gate's
    frame if it is the gate's advice; a gate's header or summary is its frame anywhere."""
    if block is not None and line.startswith(frame_text.ITEM):
        return block.title, ROW
    if block is not None and block.advises(line):
        return block.title, FRAME
    gate = next((f for f in frames if f.heads(line) or f.sums(line)), None)
    return (gate.title, FRAME) if gate is not None else ("", "")


def unexplained_mismatches(found: Sequence[Mismatch], allowed: Sequence[Allowed]) -> List[str]:
    """The mismatches no declared row difference explains, each printed with the lines that stay unexplained."""
    keys = declared_keys(allowed)
    frames = gate_frames.frames()
    out: List[str] = []
    for m in found:
        left = unexplained_by(m, keys, frames)
        if left:
            out.append(str(m) + "".join(f"\n  UNEXPLAINED {u}" for u in left))
    return out


def unmeasured(verdicts: Mapping[str, Verdict]) -> Set[str]:
    """The cases the before judge could not judge (exit 2): they compare equal but prove nothing."""
    return {name for name, verdict in verdicts.items() if verdict.code == 2}


def update_differences(before: Mapping[str, Optional[bytes]], after: Mapping[str, Optional[bytes]]) -> List[str]:
    """A sentence per baseline file whose bytes differ between the two updates (None = the update did not write it)."""
    out: List[str] = []
    for name in sorted(set(before) | set(after)):
        if before.get(name) != after.get(name):
            out.append(f"{name}: " + ("only the library's update wrote it" if before.get(name) is None
                                      else "only the consumer's update wrote it" if after.get(name) is None
                                      else "the two updates wrote different bytes"))
    return out


def unexplained_baselines(before: Mapping[str, Optional[bytes]], after: Mapping[str, Optional[bytes]],
                          keys: Set[Tuple[str, str]]) -> List[str]:
    """THE UPDATE RULE, its baselines: what keeps each baseline file's difference red (empty = explained), `file: why`. A
    file's bytes may differ only in rows `kind<TAB>key<TAB>...` whose (kind, key) is declared: with those rows taken out of
    both, the bytes must be identical, so a header, a comment, an order, a line ending or a cell's format that changed stays
    red, and so does a file only one update wrote."""
    out: List[str] = []
    for name in sorted(set(before) | set(after)):
        mine, theirs = before.get(name), after.get(name)
        if mine == theirs:
            continue
        if mine is None or theirs is None:
            out.append(f"{name}: only the {'library' if mine is None else 'consumer'}'s update wrote it")
            continue
        out += [f"{name}: {why}" for why in undeclared_baseline_lines(mine, theirs, keys)]
    return out


def undeclared_baseline_lines(before: bytes, after: bytes, keys: Set[Tuple[str, str]]) -> List[str]:
    """What two different baselines differ in besides declared rows: each such line (`- line` / `+ line`), or what the
    difference is when no line differs (order or line endings)."""
    try:
        mine, theirs = before.decode("utf-8"), after.decode("utf-8")
    except UnicodeDecodeError:
        return ["not UTF-8 text, so no row of it can be declared"]
    kept = [[line for line in text.splitlines(keepends=True) if not declared_row(line, keys)] for text in (mine, theirs)]
    if kept[0] == kept[1]:
        return []
    changes = line_changes(*([line.rstrip("\r\n") for line in lines] for lines in kept))
    return [f"{c}  (no declared row)" for c in changes] or ["differs outside its declared rows in order or line endings"]


def declared_row(line: str, keys: Set[Tuple[str, str]]) -> bool:
    """Whether a baseline line is a row `kind<TAB>key<TAB>...` whose (kind, key) is declared (a comment's first cell is no kind)."""
    return tuple(line.rstrip("\r\n").split("\t")[:2]) in keys


def unexplained_update(mismatch: Mismatch, keys: Set[Tuple[str, str]]) -> List[str]:
    """`unexplained_update_by` with the library's gate frames."""
    return unexplained_update_by(mismatch, keys, gate_frames.frames())


def unexplained_update_by(mismatch: Mismatch, keys: Set[Tuple[str, str]], frames: Sequence[frame_text.Frame]) -> List[str]:
    """THE UPDATE RULE, its exit code: what keeps two updates' exit codes apart unexplained (empty = the same code, or
    explained). Explained only when one side succeeded (0) and the other refused (1), every line only one of them said names a
    declared key or is the frame of the gate those rows flipped (unexplained_by: the summary `wrote ...`, the refusal and rise
    headers of frame_text.py), and the refusing side said at least one declared row: it refused because of declared rows."""
    before, after = mismatch.before.code, mismatch.after.code
    if before == after:
        return []
    if {before, after} != {0, 1}:
        return [f"exit {before} -> {after}: only a refusal (1) beside a success (0) can come from declared rows"]
    out = unexplained_by(mismatch, keys, frames)
    refusing, said = ("-", "consumer") if before == 1 else ("+", "library")
    changes = line_changes(mismatch.before.lines, mismatch.after.lines)
    if changes and not any(c.startswith(f"{refusing} ") and names_any(c, keys) for c in changes):
        out.append(f"exit {before} -> {after}: the refusing update ({said}) names no declared row it refuses")
    return out


def replay_names(count: int, shas: Sequence[str]) -> Dict[str, str]:
    """name -> range for the newest `count` landed pushes (`SHA^..SHA`, first-parent, newest first)."""
    return {sha[:8]: f"{sha}^..{sha}" for sha in shas[:count]}
