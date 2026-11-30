"""THE DESIGN EXEMPTIONS (test/resources/design-exemptions.tsv): a NEW row past a general rule admitted on purpose, as
Scala's coupling and quality exemptions admit one -- each with its `added` date and a SPECIFIC why, linted by the one
reason lint every exemption table shares (scripts/ci/coupling_reasons.py), and a row added only in a commit carrying
its kind's trailer.

  <kind><TAB><key><TAB><added YYYY-MM-DD><TAB><role>: <what it does, and why it needs the exemption><TAB><limit>

THE LIMIT is the value the key measured when it was exempted, as the coupling exemptions' limit column: the exemption
admits the key up to it and no further (limit_problems). A rise past it is refused, trailer or not -- cut it back, or
raise the limit, which is a row loosened and needs the kind's trailer like a row added; a fall below it is refused
until the limit is lowered to it (every fall is recorded), and a key within its rule again strikes its row."""
from __future__ import annotations

import os
from typing import Callable, Dict, List, Mapping, Optional, Set, Tuple

import coupling_reasons
import trailers

TABLE = "test/resources/design-exemptions.tsv"
Key = Tuple[str, str]


def parse(text: str) -> Dict[Key, Tuple[str, str]]:
    out: Dict[Key, Tuple[str, str]] = {}
    for line in text.splitlines():
        if line.strip() and not line.startswith("#"):
            cells = (line.split("\t") + ["", "", "", ""])[:4]
            out[(cells[0], cells[1])] = (cells[2], cells[3])
    return out


def limits(text: str) -> Dict[Key, Optional[float]]:
    """Each row's limit (its fifth column), None for a row with no number there."""
    out: Dict[Key, Optional[float]] = {}
    for line in text.splitlines():
        if line.strip() and not line.startswith("#"):
            cells = (line.split("\t") + [""] * 5)[:5]
            try:
                out[(cells[0], cells[1])] = float(cells[4])
            except ValueError:
                out[(cells[0], cells[1])] = None
    return out


def text_of(root: str, table: str = TABLE) -> str:
    path = os.path.join(root, table)
    if not os.path.isfile(path):
        return ""
    with open(path, encoding="utf-8") as f:
        return f.read()


def show(value: float) -> str:
    return str(int(value)) if value == int(value) else str(value)


def limit_problems(table_limits: Mapping[Key, Optional[float]], measured: Mapping[Key, float],
                   judged: Callable[[str], bool] = lambda _: True) -> List[str]:
    """Why the exemptions' limits refuse the measure (`measured`: every row past a rule, exempted or not), for the keys
    `judged` (a push measuring only some languages judges only theirs)."""
    verdicts = {(kind, key): limit_verdict(limit, measured.get((kind, key)))
                for (kind, key), limit in sorted(table_limits.items()) if judged(key)}
    return [f"{kind} {key}: {verdict}" for (kind, key), verdict in verdicts.items() if verdict]


def limit_verdict(limit: Optional[float], value: Optional[float]) -> str:
    """Why one exempted key's measure is refused against its row's limit ("" when it is at it)."""
    if limit is None:
        return f"no `limit` column (the value it measured when exempted{'' if value is None else ': ' + show(value)})"
    if value is None:
        return "within its rule now (or gone): strike its exemption"
    if value > limit:
        return f"{show(value)}, past its exemption's limit {show(limit)} -- cut it back, or raise the limit with the kind's trailer"
    if value < limit:
        return f"fell to {show(value)}, below its exemption's limit {show(limit)} -- lower the limit to it (every fall is recorded)"
    return ""

def read(root: str, table: str = TABLE) -> Dict[Key, Tuple[str, str]]:
    return parse(text_of(root, table))


def keys(root: str, table: str = TABLE) -> Set[Key]:
    return set(read(root, table))


def row_problems(rows: Dict[Key, Tuple[str, str]]) -> List[str]:
    out: List[str] = []
    for (kind, key), (added, why) in sorted(rows.items()):
        if not coupling_reasons.ISO_DATE.match(added):
            out.append(f"{kind} {key}: its `added` column {added!r} is no YYYY-MM-DD date")
        name = key.rsplit(":", 1)[-1].rsplit("/", 1)[-1]
        out += [f"{kind} {key}: {p}" for p in coupling_reasons.reason_problems(name, why)]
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


def problems(root: str, ranges: List[str], trailer_kinds: Dict[str, Tuple[str, ...]], table: str = TABLE) -> List[str]:
    out = row_problems(read(root, table))
    for rng in ranges:
        for trailer, kinds in trailer_kinds.items():
            if not added_rows(kinds)(trailers.text_at(rng.split("..")[0], table), trailers.text_at(rng.split("..")[1] or "HEAD", table)):
                continue
            out += [f"{u} (no `{trailer}:` trailer)" for u in trailers.unjustified_rises(rng, table, trailer, added_rows(kinds))]
    return out
