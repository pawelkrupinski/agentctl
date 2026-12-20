"""THE BASELINE DRIFT CHECK: every DERIVED baseline EQUALS what its `--update` would write from the head's fresh
measurement, and every file of the baselines directory is either derived or named as hand-written.

WHY. The ratchets hold measured <= baseline, so a baseline row ABOVE the code is slack nobody sees: a later commit can
rise into it with no trailer. That slack arrives two ways: a fall nobody recorded with `--update`, and a stale-high row a
textual merge of two lanes' baseline edits left above the measurement (each lane's file was right, the merge is
neither). A row BELOW the code fails the next push for someone innocent. So the committed file must be exactly what
`--update` writes, and the message names every row that differs and the command that fixes it.

WHAT. The consumer hands `check` its derived families (a baseline path, how its rows read, the command that rewrites it)
with the text their update would write -- for an engine ratchet `expected_text(spec, measured)` -- and the registry
(`setting baselines-dir`, `drift-exempt <file> <why>` rows: the hand-written files no measurement can say the content of).
A file of the directory in neither list fails: everything present is classified.

With ranges, a row above the measurement is an UNRECORDED FALL when every range left it as it was at its base (the code
fell, nobody ran `--update`), else STALE-HIGH (the range set it above the code: a merge, a hand edit).

EXIT (the consumer's CLI): 0 every derived file equals its update; 1 a difference (each row named) or an unclassified
file; 2 could not measure (a rows file or baseline unreadable, a vacuous measurement, a range git cannot read)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable, Dict, List, Mapping, Optional, Sequence

from ratchets import baseline_ratchet, config, tool_git, trailers
from ratchets.seams.tool_files import Files

Values = Dict[str, Optional[float]]  # `<row text>` -> its value; a presence row's value None


@dataclass(frozen=True)
class Family:
    """A derived baseline: its path, its rows parsed from a text, and the command that rewrites it."""
    path: str
    rows: Callable[[str], Values]
    fix: str


def valued_rows(text: str) -> Values:
    """`kind<TAB>key<TAB>value` rows as `kind<TAB>key` -> value."""
    return {f"{kind}\t{key}": value for (kind, key), value in baseline_ratchet.parse(text).items()}


def line_rows(text: str) -> Values:
    """Every non-comment line as a presence row."""
    return {line: None for line in text.splitlines() if line.strip() and not line.startswith("#")}


def spec_family(spec: baseline_ratchet.Spec) -> Family:
    return Family(spec.baseline, valued_rows, spec.update_command)


def expected_text(spec: baseline_ratchet.Spec, measured: baseline_ratchet.Rows, files: Files) -> str:
    """What the engine's `update` writes for `spec` from `measured` (the exception table's keys left out)."""
    current = baseline_ratchet.excepted_split(spec, measured, baseline_ratchet.exception_text(spec, files))[0]
    return baseline_ratchet.baseline_text(spec, current)


def show(value: Optional[float]) -> str:
    return "present" if value is None else baseline_ratchet.show(value)


def fall_kind(row: str, have: Optional[float], ranges: Sequence[str], at_base: List[Values]) -> str:
    """Why a committed row sits above its measurement: no range to ask, a fall nobody recorded, or a range that raised it."""
    if not ranges:
        return "ABOVE THE MEASUREMENT"
    if all(row in base and base[row] == have for base in at_base):
        return "UNRECORDED FALL"
    return "STALE-HIGH (the range set it above the code: a merge or a hand edit)"


def difference(row: str, committed: Values, expected: Values, ranges: Sequence[str], at_base: List[Values]) -> str:
    """The sentence for one row whose committed value is not the measured one."""
    label = row.replace("\t", " ")
    if row not in committed:
        return f"NOT RECORDED: {label} measured {show(expected[row])}, no committed row (a rise needs its trailer)"
    have, want = committed[row], expected.get(row)
    if row in expected and want is not None and have is not None and have < want:
        return f"BELOW THE MEASUREMENT: {label} committed {show(have)}, measured {show(want)} (a rise needs its trailer)"
    what = "measured below its limit (no row)" if row not in expected else f"measured {show(want)}"
    return f"{fall_kind(row, have, ranges, at_base)}: {label} committed {show(have)}, {what}"


def base_texts(ranges: Sequence[str], path: str, repo: tool_git.GitRepo) -> List[str]:
    """`path` at each range's base. ValueError (exit 2): a base git does not have."""
    out = []
    for rng in ranges:
        base = rng.split("..")[0]
        if repo.resolve(base) is None:
            raise ValueError(f"{base} (the base of {rng}) is not a commit of this checkout")
        out.append(trailers.text_at(base, path, repo))
    return out


def differences(family: Family, committed_text: str, expected_text: str, ranges: Sequence[str], at_base_texts: List[str]) -> List[str]:
    """Each row of the committed file that is not what `--update` writes, one sentence each; and, the rows equal, a text
    that still differs (a header, a comment or the order)."""
    committed, expected = family.rows(committed_text), family.rows(expected_text)
    at_base = [family.rows(text) for text in at_base_texts]
    absent = object()
    out = [difference(row, committed, expected, ranges, at_base) for row in sorted(committed.keys() | expected.keys())
           if committed.get(row, absent) != expected.get(row, absent)]
    if not out and committed_text != expected_text:
        out.append("the rows are equal but the text is not (a header, a comment or the order): it is not what --update writes")
    return out


def present_files(files: Files, directory: str) -> List[str]:
    """The names of the *.tsv files of `directory` (none when there is no such directory)."""
    return files.list(directory, ".tsv") if files.is_dir(directory) else []


def strays(directory: str, present: Sequence[str], derived: Sequence[str], exempt: Mapping[str, str]) -> List[str]:
    """The `present` files neither derived nor exempt. ValueError (exit 2): fewer files there than derived ones (run from
    somewhere else, or the directory is wrong)."""
    names = {os.path.basename(p) for p in derived}
    if not directory:
        return []
    if len(present) < len(names):
        raise ValueError(f"{directory}/*.tsv matched {len(present)} files, fewer than the {len(names)} derived ones: run from"
                         " the repository root")
    return sorted(p for p in present if p not in names and p not in exempt)


def unclassified(directory: str, derived: Sequence[str], exempt: Mapping[str, str], files: Files) -> List[str]:
    """The *.tsv files of `directory` neither derived nor exempt."""
    return strays(directory, present_files(files, directory), derived, exempt)


def print_differences(family: Family, found: List[str]) -> None:
    print(f"{family.path} IS NOT THE MEASUREMENT ({len(found)} rows differ from what its --update writes):")
    print("\n".join(f"  - {item}" for item in found[:40]))
    if len(found) > 40:
        print(f"  - ... and {len(found) - 40} more")
    print(f"  Fix: run {family.fix} and commit the fall; a fall needs no trailer, a row rising needs its ratchet's trailer."
          " After a rebase that touched a baseline, run it before pushing.")


def say_stray(directory: str, stray: List[str]) -> None:
    if stray:
        print(f"A BASELINE FILE IS NEITHER DERIVED NOR EXEMPT ({directory}): make it a derived family, or add a"
              " `drift-exempt <file> <why>` row to ratchets.tsv saying why no measurement can say what it holds:")
        print("\n".join(f"  - {name}" for name in stray))


def family_differences(family: Family, text: str, ranges: Sequence[str], files: Files, repo: tool_git.GitRepo) -> List[str]:
    """The rows of the family's committed file that are not what its update writes (the file and its range bases read here)."""
    return differences(family, files.read_text(family.path), text, ranges, base_texts(ranges, family.path, repo))


def stray_files(expected: Mapping[Family, str], registry: config.Config, files: Files) -> List[str]:
    directory = registry.setting("baselines-dir")
    derived = [f.path for f in expected]
    return strays(directory, present_files(files, directory), derived, registry.drift_exempt)


def check(expected: Mapping[Family, str], registry: config.Config, ranges: Sequence[str], files: Files, repo: tool_git.GitRepo) -> int:
    """0 when every family's committed file equals its expected text and every file of the baselines directory is
    classified, 1 otherwise (each said). Raises ValueError / OSError for could-not-measure."""
    if not expected:
        raise ValueError("no derived baseline given: a drift check of nothing would pass anything")
    stray = stray_files(expected, registry, files)
    say_stray(registry.setting("baselines-dir"), stray)
    found = {family: family_differences(family, text, ranges, files, repo) for family, text in expected.items()}
    for family, items in found.items():
        if items:
            print_differences(family, items)
    for name, why in sorted(registry.drift_exempt.items()):
        print(f"baseline drift: {registry.setting('baselines-dir')}/{name} not compared: {why}")
    failed = bool(stray) or any(found.values())
    if not failed:
        print(f"baseline drift: {len(expected)} derived baselines equal the measurement ({sum(len(f.rows(t)) for f, t in expected.items())} rows)")
    return 1 if failed else 0
