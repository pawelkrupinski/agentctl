"""THE EXCEPTION TABLES (the design exemptions' table is the registry's `design-exemptions` setting): a NEW row past a
general rule admitted on purpose -- each with its `added` date and a SPECIFIC why, linted by the one reason lint every
exception table shares (reasons.py), and a row added only in a commit carrying its kind's trailer.

  <kind><TAB><key><TAB><added YYYY-MM-DD><TAB><role>: <what it does, and why it needs the exemption><TAB><limit>

THE LIMIT is the value the key measured when it was exempted, as the coupling exemptions' limit column: the exemption
admits the key up to it and no further (limit_problems). A rise past it is refused, trailer or not -- cut it back, or
raise the limit, which is a row loosened and needs the kind's trailer like a row added; a fall below it is refused
until the limit is lowered to it (every fall is recorded), and a key within its rule again strikes its row.

THE ONE EXCEPTION MODEL (docs/design/ratchet-unification.md): every exception table is this format, one file per table, and
a `Table` says what differs between them -- the kinds its rows may have, the trailer a row added or loosened needs, whether
its rows carry a limit (a presence-only table, the shell keeps, has none: a row whose key is within every rule again is
stale), the reason lint, and whether a measured key with no row is refused (the sleep rule: every sleep has a row).
`refusals` is the one check every table's tool runs."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from ratchets import baseline_ratchet
from ratchets import reasons as coupling_reasons
from ratchets import tool_git
from ratchets import trailers
from ratchets.seams.tool_files import Files

Key = Tuple[str, str]
Reason = Callable[[str, str], List[str]]  # (key, why) -> what is wrong with the why


def parse(text: str) -> Dict[Key, Tuple[str, str]]:
    out: Dict[Key, Tuple[str, str]] = {}
    for line in text.splitlines():
        if line.strip() and not line.startswith("#"):
            cells = (line.split("\t") + ["", "", "", ""])[:4]
            out[(cells[0], cells[1])] = (cells[2], cells[3])
    return out


limits = coupling_reasons.table_limits  # each row's limit (its fifth column), None for a row with no number there


def measured_rows(text: str) -> Dict[Key, float]:
    """The measure's rows (`kind<TAB>key<TAB>value`, the baselines' format) that a table's limits and staleness are judged against."""
    return baseline_ratchet.parse_rows(text, float)


def text_of(files: Files, table: str) -> str:
    """The table's text ("" when the file is absent)."""
    return files.read_text_or(table, "")


def show(value: float) -> str:
    return str(int(value)) if value == int(value) else str(value)


def limit_problems(table_limits: Mapping[Key, Optional[float]], measured: Mapping[Key, float],
                   judged: Callable[[str], bool] = lambda _: True) -> List[str]:
    """Why the exemptions' limits refuse the measure (`measured`: every row past a rule, exempted or not), for the keys
    `judged` (a push measuring only some languages judges only theirs)."""
    verdicts = {(kind, key): limit_verdict(limit, measured.get((kind, key)))
                for (kind, key), limit in sorted(table_limits.items()) if judged(key)}
    return [f"{kind} {key}: {verdict}" for (kind, key), verdict in verdicts.items() if verdict]


limit_verdict = coupling_reasons.limit_verdict  # why one exempted key's measure is refused against its row's limit


def read(files: Files, table: str) -> Dict[Key, Tuple[str, str]]:
    return parse(text_of(files, table))


def keys(files: Files, table: str) -> Set[Key]:
    return set(read(files, table))


def specific_reason(key: str, why: str) -> List[str]:
    """THE SPECIFIC WHY (reasons.py): `<role>: <what it does, and why>`, 40+ characters and 6+ words besides the
    key's name (its last `:` or `/` segment), no generic phrase."""
    return coupling_reasons.reason_problems(key, why)


DATA_TABLE_SHAPE = ("`<what the table holds>: <what reads it, and why it is hand-written>`, e.g. `per-host HTTP policies:"
                    " each host's pace and timeouts, with the incident behind each value beside it`")


def data_table_reason(key: str, why: str) -> List[str]:
    """THE DATA TABLE'S WHY (quality-data-tables.tsv): leads with what the table holds (`<what>: ...`), then the specific
    why's size (40+ characters and 6+ words besides the member's name) and no generic phrase."""
    text = why.strip()
    out: List[str] = []
    if not text.partition(":")[1] or not text.partition(":")[0].strip():
        out.append(f"lead with what the table holds: {DATA_TABLE_SHAPE}")
    member = key.rpartition(":")[2]
    rest = text
    for name in sorted({member, member.rsplit(".", 1)[-1]}, key=len, reverse=True):
        rest = rest.replace(name, " ")
    if len(rest.strip()) < coupling_reasons.REASON_MIN_CHARS or len(rest.split()) < coupling_reasons.REASON_MIN_WORDS:
        out.append(f"too short: {coupling_reasons.REASON_MIN_CHARS}+ characters and {coupling_reasons.REASON_MIN_WORDS}+"
                   " words besides the member's name")
    lowered = text.lower()
    return out + [f"`{phrase}` is generic: say what the table holds and what reads it"
                  for rx, phrase in coupling_reasons.GENERIC_REASONS if re.search(rx, lowered)]


def repeated_reasons(rows: Dict[Key, Tuple[str, str]]) -> List[str]:
    """Each row whose why another row of a DIFFERENT key already gives (a template written once per kind says nothing of
    its own site; one key's rows, of two kinds, may share a why)."""
    first: Dict[str, Key] = {}
    out: List[str] = []
    for (kind, key), (_, why) in sorted(rows.items(), key=lambda item: (item[0][1], item[0][0])):
        owner = first.setdefault(why.strip(), (kind, key))
        if owner[1] != key:
            out.append(f"{kind} {key}: its why is the one of {owner[0]} {owner[1]}: say why THIS key cannot meet the rule")
    return out


def row_problems(rows: Dict[Key, Tuple[str, str]], reason: Reason = specific_reason, distinct: bool = False) -> List[str]:
    out: List[str] = repeated_reasons(rows) if distinct else []
    for (kind, key), (added, why) in sorted(rows.items()):
        if not coupling_reasons.ISO_DATE.match(added):
            out.append(f"{kind} {key}: its `added` column {added!r} is no YYYY-MM-DD date")
        out += [f"{kind} {key}: {p}" for p in reason(key, why)]
    return out


def added_rows(kinds: Tuple[str, ...]):  # -> the `rose` reading trailers.unjustified_rises takes
    def rose(before: str, after: str) -> List[str]:
        old, new = limits(before), limits(after)
        return [f"exemption {k} {key} added" if (k, key) not in old else f"exemption {k} {key} loosened"
                for (k, key), limit in sorted(new.items()) if k in kinds and ((k, key) not in old or loosened(old[(k, key)], limit))]
    return rose


def loosened(before: Optional[float], after: Optional[float]) -> bool:
    """Whether a row's limit was raised or dropped (a limit written where there was none is no loosening)."""
    return before is not None and (after is None or after > before)


def trailer_problems(ranges: Sequence[str], trailer_kinds: Mapping[str, Tuple[str, ...]], table: str,
                     repo: Optional[tool_git.GitRepo]) -> List[str]:
    """Each row of `table` a commit of `ranges` added or loosened with no trailer of its kind in its final block. ValueError
    when there are ranges and no `repo` to read them from."""
    if not ranges:
        return []
    if repo is None:
        raise ValueError(f"the ranges {', '.join(ranges)} need the repository to read their commits from")
    out: List[str] = []
    for rng in ranges:
        for trailer, kinds in trailer_kinds.items():
            if not added_rows(kinds)(trailers.text_at(rng.split("..")[0], table, repo), trailers.text_at(rng.split("..")[1] or "HEAD", table, repo)):
                continue
            out += [f"{u} (no `{trailer}:` trailer)" for u in trailers.unjustified_rises(rng, table, trailer, added_rows(kinds), repo)]
    return out


def problems(files: Files, ranges: List[str], trailer_kinds: Dict[str, Tuple[str, ...]], table: str,
             repo: Optional[tool_git.GitRepo] = None) -> List[str]:
    return row_problems(read(files, table)) + trailer_problems(ranges, trailer_kinds, table, repo)


@dataclass(frozen=True)
class Table:
    """One exception table: `<kind><TAB><key><TAB><added YYYY-MM-DD><TAB><why>[<TAB><limit>]`, and what it holds."""
    path: str                                            # the checked-in table, relative to the checkout
    trailers: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)  # trailer -> the kinds whose row added or loosened needs it
    only_kinds: Tuple[str, ...] = ()                     # the kinds its rows may have; () -> every trailer's kinds
    limited: bool = True                                 # a row's fifth column is its limit; False: a row admits its key whole
    reason: Reason = specific_reason                     # the lint of a row's why
    unlisted: str = ""                                   # set: a measured key with no row is refused, saying this after its value
    distinct: bool = False                               # set: no why is written twice for different keys (one key's rows may share)
    standing: str = ""                                   # set: the monthly report lists every row, under this heading (a kept exception)

    @property
    def kinds(self) -> Tuple[str, ...]:
        return self.only_kinds or tuple(k for kinds in self.trailers.values() for k in kinds)


def presence_problems(rows: Set[Key], measured: Mapping[Key, float], judged: Callable[[str], bool]) -> List[str]:
    """A presence-only table's stale rows: each judged key no longer measured past its rule."""
    return [f"{kind} {key}: within its rule now (or gone): strike its row"
            for kind, key in sorted(rows) if judged(key) and (kind, key) not in measured]


def measure_problems(table: Table, text: str, measured: Mapping[Key, float], judged: Callable[[str], bool]) -> List[str]:
    """What the measure's judged keys say against the rows: a key with no row (a table that lists every one), a key off
    its row's limit, a presence row gone stale."""
    rows = set(parse(text))
    out = [f"{kind} {key}: {show(value)} {table.unlisted}" for (kind, key), value in sorted(measured.items())
           if table.unlisted and (kind, key) not in rows and judged(key)]
    held = {k for k in rows if k[0] in table.kinds}
    if not table.limited:
        return out + presence_problems(held, measured, judged)
    return out + limit_problems({k: v for k, v in limits(text).items() if k in held}, measured, judged)


def refusals(table: Table, text: str, measured: Mapping[Key, float], ranges: Sequence[str] = (),
             judged: Callable[[str], bool] = lambda _: True, repo: Optional[tool_git.GitRepo] = None) -> List[str]:
    """THE ONE EXCEPTION CHECK: why `table` (its `text`) refuses the measure -- every row past a rule, excepted or not,
    of the keys `judged` -- and the pushed `ranges`: a row's date or why, a row of a kind the table does not hold, a
    measured key with no row (a table that lists every one), a key off its row's limit or a presence row gone stale, and
    a row added or loosened without its kind's trailer (read from `repo`, needed when there are `ranges`)."""
    rows = parse(text)
    out = row_problems(rows, table.reason, table.distinct)
    out += [f"{kind} {key}: not a {' / '.join(table.kinds)} row" for kind, key in sorted(rows) if kind not in table.kinds]
    return out + measure_problems(table, text, measured, judged) + trailer_problems(ranges, table.trailers, table.path, repo)
