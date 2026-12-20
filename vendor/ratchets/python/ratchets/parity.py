"""PARITY, THE DECISIONS (the shared library's equivalence proof, design section 4; the run is parity_run.py): what must be
identical when a consumer's own measuring code is replaced by this library, and what a difference is. Pure: no file, git or
process is touched here; parity_run.py reads them and hands the values in.

  rows      the measured TSVs of the consumer's code (before) and of the library (after): the same lines in every file,
            order apart. A file only one side wrote, and a line only one side has, is each a difference.
  verdicts  the judge run both ways over the same commit range: the same exit code and the same lines it said.
  updates   `--update` both ways over the same checkout: byte-identical baseline files, the same exit code.

An intended difference is a row of expected-diff.tsv (`<file>TAB<side>TAB<line>TAB<why>`, side `-` = only before, `+` = only
after; a why is a specific reason, reasons.py): the change that makes it names it and carries the parity diff. A row that no
difference matches is stale and is a finding too, so the table never keeps a difference that is gone.

Exit 0 identical, 1 a difference, 2 could not compare (nothing measured, a vacuous fixture, an unreadable table)."""
from __future__ import annotations

import collections
import dataclasses
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from ratchets import reasons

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
    kept = collections.Counter(after)
    gone = [f"- {line}" for line in before if not _take(kept, line)]
    kept_before = collections.Counter(before)
    new = [f"+ {line}" for line in after if not _take(kept_before, line)]
    return gone + new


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


def replay_names(count: int, shas: Sequence[str]) -> Dict[str, str]:
    """name -> range for the newest `count` landed pushes (`SHA^..SHA`, first-parent, newest first)."""
    return {sha[:8]: f"{sha}^..{sha}" for sha in shas[:count]}
