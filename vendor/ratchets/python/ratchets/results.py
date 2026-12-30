"""THE RESULTS ARTIFACT: one versioned JSON file per commit saying, per gate and kind, what CI measured -- the file a project's
CI uploads as `ratchets-results-<sha>` and the web page (web/) reads. Nothing here measures: the rows come from what the gates
already wrote (measured_rows.py: a gate run with `RATCHETS_RESULTS_DIR` records the rows it judged) or from row files the build
already exported (a JVM project's sbt rows), and every count is the engine's own (baseline_ratchet.parse_rows / past_rows,
exemptions.parse, reasons.table_limits), so the artifact and the gate cannot disagree.

  python3 -m ratchets.results --out FILE [--root DIR] [--from-dir DIR, default $RATCHETS_RESULTS_DIR] [--gate name=N,baseline=PATH[,rows=FILE][,exceptions=PATH[:PATH...]]]...
      [--commit SHA]                        exit 0 written (a gate that could not be measured is written as such), 2 nothing to write

The schema (`schema` "ratchets-results", `version` 3; versions 1 and 2 are still read: version 1 lacks a gate's `languages`, version 2 a kind's
`reported_not_held` and `kept_by_family`, which the page then takes as none):

  {"schema": "ratchets-results", "version": 1, "library": "0.24.1", "commit": "<40 hex or null>",
   "gates": [{"name": ..., "baseline": {"path": ..., "state": "read" | "could-not-measure", "reason": ...},
              "exceptions": {"path": ... or null (several tables: their paths joined by ":"), "state": ..., "reason": ..., "rows": {"<kind>": [exception rows]}},   (rows: the
                            whole table, every kind, present when it was read; a table several gates share is whole in each; several tables are
                            one list, a key two of them keep is the first table's row, once)
              "measured": {"path": ... or null, "state": "measured" | "could-not-measure", "reason": ...},
              "scanned": {"<name>": N},
              "languages": ["<Language>", ...],     (the registry's `table-language` row for the gate's baseline: what its rows
                            are written in; `measurement` where they measure no code; [] when the registry declares none)
              "kinds": {"<kind>": {"limit": N or null,
                                   "measured": {"rows": N, "total": N} or null,
                                   "past_limit": [{"key": ..., "value": N}] or null,
                                   "reported_not_held": [{"key": ..., "value": N}] or null,
                                   "kept_by_family": ["<family root>", ...],
                                   "frozen": [{"key": ..., "value": N}],
                                   "exceptions": [{"key": ..., "added": ..., "why": ..., "limit": N or null}]}}}]}

COULD NOT MEASURE IS A VALUE, never 0: a gate with no measured rows says why in `measured.reason`, and each of its kinds has
`measured` and `past_limit` null (not an empty list); a kind with no limit row is a frozen kind: every row measured is past its limit. `frozen` is every baseline
row of the kind (`limit` rows aside), `exceptions` every exception-table row; `past_limit` every measured row above the kind's
limit (the measure's `limit` row, else the baseline's) INSIDE the gate's held scope, whether the baseline or an exception holds it or not.
A file-level language registered with `held-prefix` / `held-contains` / `held-suffix` (quality_languages.py) reads files it does not
hold (a Swift or Kotlin test): a row of one past the limit is `reported_not_held` (a separate figure on the page, never remaining and
never dropped; a gate with no held option holds every row it reads, so the list is empty). `kept_by_family` is, for a family
component kind (`family-bypass`, ...), the family roots whose measured rows a kept `family` exception row keeps
(family_rows.left_to_table, the gate's own rule: while the family's score is within the row's limit); [] for every other kind."""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from ratchets import baseline_ratchet
from ratchets import config
from ratchets import exemptions
from ratchets import family_rows
from ratchets import gate_run
from ratchets import measured_rows
from ratchets import quality_languages
from ratchets import reasons
from ratchets import table_languages
from ratchets import tool_git
from ratchets.checkout import Checkout
from ratchets.seams.tool_files import Files
from ratchets.version import VERSION

SCHEMA = "ratchets-results"
SCHEMA_VERSION = 3
READ_VERSIONS = (1, 2, SCHEMA_VERSION)    # version 2 added a gate's `languages`, 3 a kind's `reported_not_held` and `kept_by_family`; the page and this loader read the older too
MEASURED = "measured"
READ = "read"
COULD_NOT = "could-not-measure"
ANY_NEW = baseline_ratchet.ANY_NEW
SET_ASIDE = ("limit", "scanned")    # row kinds that are no measure of their own

Rows = Dict[Tuple[str, str], float]
Json = Dict[str, Any]


@dataclass(frozen=True)
class Gate:
    name: str
    baseline: str
    rows: Optional[str]         # the measured rows file; None: not measured in this run
    exceptions: Optional[str]   # the exception table; None: the gate has none


def number(value: float) -> float:
    """A whole value as an int (the JSON reads `3`, not `3.0`)."""
    return int(value) if value == int(value) else value


def source(path: Optional[str], state: str, reason: Optional[str]) -> Json:
    return {"path": path, "state": state, "reason": reason}


def read_rows(files: Files, path: Optional[str], missing: str) -> Tuple[Optional[Rows], Optional[str]]:
    """(the rows, None) or (None, why not): a missing or malformed file is a reason, never empty rows."""
    if not path:
        return None, missing
    if not files.is_file(path):
        return None, f"no file {path}"
    try:
        return baseline_ratchet.parse_rows(files.read_text(path), float), None
    except ValueError as error:
        return None, f"{path}: {error}"


def of_kind(rows: Mapping[Tuple[str, str], float], kind: str) -> Dict[str, float]:
    return {key: value for (k, key), value in rows.items() if k == kind}


# The `limit` row a kind is held to where it has another name: the coupling measure's `new-package-ce` caps every package's `ce`
# (web/src/baselines.ts LIMIT_ROWS, the same table for the page's derived count).
LIMIT_ROWS = {"ce": "new-package-ce"}


def limit_for(kind: str, measured: Optional[Rows], baseline: Optional[Rows]) -> Optional[float]:
    name = LIMIT_ROWS.get(kind, kind)
    for rows in (measured, baseline):
        if rows is not None and ("limit", name) in rows:
            return rows[("limit", name)]
    return None


Held = Callable[[str], bool]   # whether a measured row's key lies in the gate's held scope


def all_held(key: str) -> bool:
    return True


def past_limit(kind: str, measured: Optional[Rows], limit: Optional[float], held: Held = all_held) -> Optional[List[Json]]:
    """The engine's own compare against no baseline: every measured row of the kind above its limit that the gate holds; None when
    unmeasured. A kind with no `limit` row is a frozen kind (baseline_ratchet.ANY_NEW): every row it measures is past its limit."""
    past = past_rows_of(kind, measured, limit)
    return None if past is None else [row for row in past if held(row["key"])]


def reported_not_held(kind: str, measured: Optional[Rows], limit: Optional[float], held: Held) -> Optional[List[Json]]:
    """The rows past the limit the gate reads but does not hold (a test file of a language held on its production files)."""
    past = past_rows_of(kind, measured, limit)
    return None if past is None else [row for row in past if not held(row["key"])]


def past_rows_of(kind: str, measured: Optional[Rows], limit: Optional[float]) -> Optional[List[Json]]:
    if measured is None:
        return None
    past = baseline_ratchet.past_rows({}, of_kind(measured, kind), ANY_NEW if limit is None else limit, lambda key, value: False)
    return [{"key": key, "value": number(value)} for key, value, _ in past]


def held_scope(registry: config.Config, baseline: str) -> Held:
    """The held scope of the file-level language whose baseline this is (a key is held when one of its files is, as
    baseline_ratchet.gated reads it); every row where no registered language owns the baseline."""
    rows = [row for row in quality_languages.enabled(registry).values() if row.baseline == baseline]
    if not rows:
        return all_held
    return lambda key: any(rows[0].holds(part) for part in key.split("|"))


def kept_by_family(kind: str, measured: Optional[Rows], table_text: str) -> List[str]:
    """The roots of a family component kind's measured rows that a kept `family` row keeps: the rows the gate leaves to the table."""
    if kind not in baseline_ratchet.FAMILY_COMPONENTS or measured is None:
        return []
    rows = [(k, key, value) for (k, key), value in sorted(measured.items())]
    held = {(k, key) for k, key, _ in family_rows.left_to_table(rows, table_text)}
    return [key for k, key, _ in rows if k == kind and (k, key) not in held]


def measured_total(kind: str, measured: Optional[Rows]) -> Optional[Json]:
    if measured is None:
        return None
    values = of_kind(measured, kind).values()
    return {"rows": len(values), "total": number(sum(values))}


def coupling_shaped(cells: Sequence[str]) -> bool:
    """A row of the coupling exemptions shape, `kind pattern limit|exempt owner why [added]`: its third cell is a limit or `exempt`,
    where the exception model's (`kind key added why limit`) is a date."""
    return len(cells) >= 5 and (cells[2] == "exempt" or cells[2].isdigit())


def coupling_rows(text: str) -> Dict[Tuple[str, str], Json]:
    """The coupling-shaped rows of a table, each as the artifact's exception row (`exempt` is no limit, a missing `added` is "")."""
    out: Dict[Tuple[str, str], Json] = {}
    for line in text.splitlines():
        cells = line.split("\t")
        if line.strip() and not line.startswith("#") and coupling_shaped(cells):
            limit = None if cells[2] == "exempt" else number(float(cells[2]))
            out[(cells[0], cells[1])] = {"key": cells[1], "added": cells[5] if len(cells) > 5 else "", "why": cells[4], "limit": limit}
    return out


def exception_rows(text: str) -> Dict[str, List[Json]]:
    limits = reasons.table_limits(text)
    coupling = coupling_rows(text)
    out: Dict[str, List[Json]] = {}
    for (kind, key), (added, why) in sorted(exemptions.parse(text).items()):
        limit = limits.get((kind, key))
        row = coupling.get((kind, key)) or {"key": key, "added": added, "why": why, "limit": None if limit is None else number(limit)}
        out.setdefault(kind, []).append(row)
    return out


def kinds_of(measured: Optional[Rows], baseline: Optional[Rows], kept: Dict[str, List[Json]]) -> List[str]:
    """The gate's kinds: its baseline's (its `limit` rows and its rows); the measure's and the exception table's only when there is no
    baseline to say. One rows file may feed several baselines and one exception table may serve several gates (a JVM build's
    quality rows, a shared `exceptions.tsv`): each gate counts only its own kinds; the whole table is `exceptions.rows`."""
    def named(rows: Rows) -> Set[str]:
        return {key if kind == "limit" else kind for kind, key in rows}
    names = named(baseline) if baseline is not None else named(measured or {}) | set(kept)
    return sorted(names.difference(SET_ASIDE))


def not_measured_in_run(kind: str, measured: Optional[Rows], baseline: Optional[Rows], limit: Optional[float]) -> bool:
    """A kind whose baseline freezes rows past its limit but whose measure emitted none of the kind (a mutation or coverage measure that
    only runs on a schedule): this run did not measure it, which is not 0 remaining. A kind with nothing frozen and nothing measured is a
    real 0. web/src/results.ts `notMeasuredInRun` is the same rule."""
    if measured is None or of_kind(measured, kind):
        return False
    return any(limit is None or value > limit for value in of_kind(baseline or {}, kind).values())


def kind_result(kind: str, measured: Optional[Rows], baseline: Optional[Rows], kept: Dict[str, List[Json]], held: Held, table_text: str) -> Json:
    limit = limit_for(kind, measured, baseline)
    frozen = sorted(of_kind(baseline or {}, kind).items())
    unmeasured = not_measured_in_run(kind, measured, baseline, limit)   # past_limit / reported_not_held are null, as for a gate that could not measure
    return {
        "limit": None if limit is None else number(limit),
        "measured": measured_total(kind, measured),
        "past_limit": None if unmeasured else past_limit(kind, measured, limit, held),
        "reported_not_held": None if unmeasured else reported_not_held(kind, measured, limit, held),
        "kept_by_family": kept_by_family(kind, measured, table_text),
        "frozen": [{"key": key, "value": number(value)} for key, value in frozen],
        "exceptions": kept.get(kind, []),
    }


def merged(tables: Sequence[Dict[str, List[Json]]]) -> Dict[str, List[Json]]:
    """The tables' rows as one: a key kept by several tables is ONE row (the first table's), so no key is counted twice."""
    out: Dict[str, List[Json]] = {}
    for table in tables:
        for kind, rows in table.items():
            held = {row["key"] for row in out.get(kind, [])}
            out.setdefault(kind, []).extend(row for row in rows if row["key"] not in held)
    return out


def exceptions_of(files: Files, path: Optional[str]) -> Tuple[Json, Dict[str, List[Json]], str]:
    """`path` is one table or several joined by measured_rows.TABLE_SEPARATOR; any table missing is could-not-measure (no rows from the rest).
    The third value is the tables' text, whole (what the family rule reads)."""
    if not path:
        return source(None, READ, None), {}, ""
    paths = path.split(measured_rows.TABLE_SEPARATOR)
    absent = [each for each in paths if not files.is_file(each)]
    if absent:
        return source(path, COULD_NOT, "no file " + ", ".join(absent)), {}, ""
    texts = [files.read_text(each) for each in paths]
    kept = merged([exception_rows(text) for text in texts])
    return {**source(path, READ, None), "rows": kept}, kept, "\n".join(texts)


def gate_result(gate: Gate, files: Files, languages: Sequence[str] = (), held: Held = all_held) -> Json:
    measured, measured_why = read_rows(files, gate.rows, "no measured rows recorded for this gate in this run")
    baseline, baseline_why = read_rows(files, gate.baseline, "no baseline named")
    exceptions_source, kept, table_text = exceptions_of(files, gate.exceptions)
    return {
        "name": gate.name,
        "baseline": source(gate.baseline, READ if baseline is not None else COULD_NOT, baseline_why),
        "exceptions": exceptions_source,
        "measured": source(gate.rows, MEASURED if measured is not None else COULD_NOT, measured_why),
        "scanned": {key: number(value) for key, value in sorted(of_kind(measured or {}, "scanned").items())},
        "languages": list(languages),
        "kinds": {kind: kind_result(kind, measured, baseline, kept, held, table_text) for kind in kinds_of(measured, baseline, kept)},
    }


def results(gates: Sequence[Gate], files: Files, commit: Optional[str], registry: Optional[config.Config] = None) -> Json:
    declared = registry or config.Config()
    return {"schema": SCHEMA, "version": SCHEMA_VERSION, "library": VERSION, "commit": commit,
            "gates": [gate_result(gate, files, table_languages.of_table(declared, gate.baseline), held_scope(declared, gate.baseline)) for gate in gates]}


def dumps(document: Json) -> str:
    return json.dumps(document, indent=1, sort_keys=True) + "\n"


def load(text: str) -> Json:
    """A results document, its schema and version checked: ValueError naming what is wrong."""
    document = json.loads(text)
    if not isinstance(document, dict) or document.get("schema") != SCHEMA:
        raise ValueError(f"not a {SCHEMA} document")
    if document.get("version") not in READ_VERSIONS:
        raise ValueError(f"{SCHEMA} version {document.get('version')!r}, this library reads {' and '.join(map(str, READ_VERSIONS))}")
    if not isinstance(document.get("gates"), list):
        raise ValueError("no `gates` list")
    return document


def parse_gate(text: str) -> Gate:
    """`name=N,baseline=PATH[,rows=FILE][,exceptions=PATH[:PATH...]]`: ValueError naming what is missing or unknown."""
    fields = dict(part.split("=", 1) for part in text.split(",") if "=" in part)
    unknown = set(fields) - {"name", "baseline", "rows", "exceptions"}
    if unknown or "name" not in fields or "baseline" not in fields:
        raise ValueError(f"--gate {text!r}: want name=N,baseline=PATH[,rows=FILE][,exceptions=PATH[:PATH...]]")
    return Gate(fields["name"], fields["baseline"], fields.get("rows") or None, fields.get("exceptions") or None)


def recorded_gates(files: Files, directory: Optional[str]) -> List[Gate]:
    if not directory or not files.is_dir(directory):
        return []
    return [Gate(entry.gate or entry.baseline, entry.baseline, entry.path, entry.exceptions or None)
            for entry in measured_rows.recorded(files, directory)]


def gates_of(files: Files, directory: Optional[str], named: Sequence[str]) -> List[Gate]:
    """The recorded gates, then the named ones (a named gate replaces a recorded one of its baseline)."""
    explicit = [parse_gate(text) for text in named]
    taken = {gate.baseline for gate in explicit}
    return [gate for gate in recorded_gates(files, directory) if gate.baseline not in taken] + explicit


def summary(document: Json) -> List[str]:
    return [f"results: {gate['name']}: {gate['measured']['state']}"
            + ("" if gate["measured"]["reason"] is None else f" ({gate['measured']['reason']})")
            for gate in document["gates"]]


def arguments(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", required=True)
    parser.add_argument("--root", default=".")
    parser.add_argument("--from-dir", default=None, help="the directory the gates recorded their rows in (default: $RATCHETS_RESULTS_DIR)")
    parser.add_argument("--gate", action="append", default=[])
    parser.add_argument("--commit", default=None, help="the commit measured (default: the checkout's HEAD)")
    return parser.parse_args(argv)


def write(git: tool_git.Git, checkout: Checkout, args: argparse.Namespace) -> int:
    gates = gates_of(checkout.files, args.from_dir or checkout.results, args.gate)
    if not gates:
        print("results: no gate recorded rows and none was named: nothing to write", file=sys.stderr)
        return 2
    document = results(gates, checkout.files, args.commit or git.line("rev-parse", "HEAD"), checkout.registry)
    checkout.files.write_text(args.out, dumps(document))
    print("\n".join(summary(document) + [f"results: wrote {args.out} ({len(gates)} gates)"]))
    return 0


def main(argv: Sequence[str]) -> int:
    """The composition root is gate_run's: the checkout `--root` names (its results directory `RATCHETS_RESULTS_DIR`), built once."""
    return gate_run.run_in("results", arguments(argv), write)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
