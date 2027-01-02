"""THE SHARED SIDE OF THE REPORT GATES (uncovered_gate.py over coverage reports, mutants_gate.py over mutation reports): both ingest an
external tool's report, which a heavy CI job (sbt-scoverage, stryker4s) wrote, into one row per source file, limit 0, held to a frozen
baseline that only falls. This module reads the reports a registry names, resolves each file to a path of the checkout, and judges.

  <prefix>-reports      space-separated paths or globs (`/`-separated segments, `*` within one) relative to the checkout, of the
                        report files the CI job wrote. None named, none matched, one unreadable or a run reading no file at all is
                        exit 2 (could not measure), never a pass.
  <prefix>-baseline     the frozen rows        <prefix>-exceptions   its exception table (dated rows keep a file on purpose)
  <prefix>-trailer      the trailer a row added or raised needs: a new file starts at its measured value only in a commit carrying
                        it (register it with a `trailer` row); a fall needs none and `update` records it
  <prefix>-skip         a regex over a file's path: a match (generated sources) is neither measured nor held

A file read by several reports (a module's report and an aggregate, an old run's directory beside a new one) takes the NEWEST
report's value. The scanned row counts the files read, held to the registry's `floor<TAB><baseline>:<scanned name><TAB>N` rows."""
from __future__ import annotations

import argparse
import os
import re
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from ratchets import baseline_ratchet
from ratchets import call_spans
from ratchets import config
from ratchets import gate_run
from ratchets import tool_git
from ratchets.checkout import Checkout


@dataclass(frozen=True)
class Measure:
    """What one report gate measures: its kind and registry prefix, what its reports are called and how one is read."""
    kind: str                   # the row kind, the registry prefix's measure: `uncovered`, `surviving-mutants`
    prefix: str                 # the registry's setting prefix: `uncovered`, `mutants`
    scanned: str                # the scanned row's name: the files read
    tool: str                   # "uncovered": the lower-case name its own lines start with
    title: str                  # "UNCOVERED": what the messages call it
    module: str                 # python3 -m ratchets.<module>
    hint: str
    explain: str                # the header's line saying what a row is
    reader: Callable[[str], Sequence["Counted"]]
    ignores_calls: bool = False  # the gate has `<prefix>-ignored-calls`: its Counted carry the spans of what they count


@dataclass(frozen=True)
class Counted:
    candidates: Tuple[str, ...]
    count: int
    spans: Tuple[Optional[Tuple[int, int]], ...] = ()   # the counted statements' source offsets (None: the report gave none), when read
    errored: int = 0   # what the tool could not judge: in no count and no row, its total said so that it is seen


def setting(registry: config.Config, measure: Measure, name: str) -> str:
    return registry.setting(f"{measure.prefix}-{name}")


def header(measure: Measure, trailer: str) -> str:
    return (f"# THE {measure.title} BASELINE (python3 -m ratchets.{measure.module} update writes it from the reports a CI job wrote; the\n"
            f"# `ratchets` CI job holds every push to it). {measure.explain}\n"
            f"#   limit {measure.kind} 0  a file without a row holds none\n"
            f"# A row may only fall (update records it, no trailer); a file new to the baseline, or a row raised, lands only in a commit\n"
            f"# carrying the `{trailer}:` trailer. A case right as it stands is a dated row of the exception table.\n")


def spec_for(registry: config.Config, measure: Measure) -> baseline_ratchet.Spec:
    trailer = setting(registry, measure, "trailer")
    return baseline_ratchet.Spec(
        title=measure.title, tool=measure.tool, baseline=setting(registry, measure, "baseline"), header=header(measure, trailer),
        hint=measure.hint, update_command=f"python3 -m ratchets.{measure.module} update", held_rows="files with a row",
        trailers={trailer: (measure.kind,)} if trailer else {}, held=lambda _: True, unadmitted=() if trailer else (measure.kind,),
        exceptions=setting(registry, measure, "exceptions"))


def report_paths(checkout: Checkout, measure: Measure) -> List[str]:
    """The report files the registry's patterns name, sorted, each once; ValueError (could not measure) when none is named or none exists."""
    patterns = setting(checkout.registry, measure, "reports").split()
    if not patterns:
        raise ValueError(f"no `setting {measure.prefix}-reports` in the registry: the gate would measure nothing")
    found = sorted({path for pattern in patterns for path in checkout.files.matching(".", pattern) if checkout.files.is_file(path)})
    if not found:
        raise ValueError(f"no report matches {' '.join(patterns)}: the CI job that writes them did not run")
    return found


def roots_of(checkout: Checkout) -> List[str]:
    """The checkout's root as the reports may name it (as given, and its real path)."""
    base = os.path.normpath(checkout.files.path("."))
    return [base] + [real for real in (checkout.files.physical("."),) if real and real != base]


def forms(path: str, checkout: Checkout) -> List[str]:
    """`path` as written, and (its directory exists) with the directory's links resolved: the tool saw `/var/...`, the checkout is
    `/private/var/...`."""
    directory = checkout.files.physical(os.path.dirname(path))
    return [os.path.normpath(path)] + ([os.path.join(directory, os.path.basename(path))] if directory else [])


def under(path: str, roots: Sequence[str], checkout: Checkout) -> Optional[str]:
    """`path` relative to the first root holding it; None for a path outside every root."""
    relatives = (os.path.relpath(form, root) for form in forms(path, checkout) for root in roots)
    return next((relative for relative in relatives if not relative.startswith("..")), None)


def expanded(candidates: Sequence[str], report: str) -> List[str]:
    """The paths a file may be at: each absolute candidate, each relative one against the report's directory and every one above."""
    return [path for candidate in candidates for path in (
        [candidate] if os.path.isabs(candidate) else [os.path.join(directory, candidate) for directory in ancestors(report)] + [candidate])]


def key_of(candidates: Sequence[str], report: str, checkout: Checkout, roots: Sequence[str]) -> str:
    """The checkout path of a file a report names: the first candidate that is a file of the checkout; else the first inside the
    checkout; else the name as given."""
    inside = [under(path, roots, checkout) if os.path.isabs(path) else os.path.normpath(path) for path in expanded(candidates, report)]
    kept = [relative for relative in inside if relative is not None]
    return next((relative for relative in kept if checkout.files.is_file(relative)), (kept or [candidates[0]])[0])


def ancestors(report: str) -> List[str]:
    """The directories from the report's own up to the filesystem root, nearest first."""
    found: List[str] = []
    directory = os.path.dirname(report)
    while directory and directory not in found:
        found.append(directory)
        directory = os.path.dirname(directory)
    return found


def read_report(checkout: Checkout, measure: Measure, path: str) -> Sequence[Counted]:
    try:
        return measure.reader(checkout.files.read_text(path))
    except (OSError, UnicodeDecodeError, ValueError) as e:
        raise ValueError(f"{os.path.relpath(path, checkout.files.path('.'))}: {e}") from None


def ignored_names(checkout: Checkout, measure: Measure) -> frozenset[str]:
    """The method names of `<prefix>-ignored-calls` (comma or space separated); none when the gate has no such setting or it is unset."""
    return frozenset(setting(checkout.registry, measure, "ignored-calls").replace(",", " ").split()) if measure.ignores_calls else frozenset()


def inside_calls(checkout: Checkout, key: str, counted: Counted, names: frozenset[str]) -> int:
    """How many of `counted`'s statements lie inside a call of `names` in the source `key`; ValueError (could not measure) when the
    source cannot be read or a counted statement has no offsets."""
    if not counted.count:
        return 0
    if len(counted.spans) != counted.count or None in counted.spans:
        raise ValueError(f"{key}: the report gives no start/end offsets for its uncovered statements: cannot tell which sit in a call of {', '.join(sorted(names))}")
    try:
        source = call_spans.utf16_units(checkout.files.read_text(key))
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError(f"{key}: the source cannot be read to find the calls of {', '.join(sorted(names))} (uncovered-ignored-calls): {e}") from None
    calls = call_spans.call_spans(source, names)
    return sum(1 for span in counted.spans if span is not None and call_spans.inside(span, calls))


def ignored_in(checkout: Checkout, measure: Measure, held: Dict[str, Counted]) -> Dict[str, int]:
    """File -> its statements inside calls of the `-ignored-calls` names (0 for each when the setting is unset)."""
    names = ignored_names(checkout, measure)
    return {key: inside_calls(checkout, key, counted, names) if names else 0 for key, counted in held.items()}


def held_by(checkout: Checkout, measure: Measure) -> Dict[str, Counted]:
    """File -> what its newest report counted, the skipped files left out; ValueError when no file is read."""
    roots = roots_of(checkout)
    newest = sorted(report_paths(checkout, measure), key=lambda path: (checkout.files.mtime(path), path))
    merged: Dict[str, Counted] = {}
    for report in newest:
        for counted in read_report(checkout, measure, report):
            merged[key_of(counted.candidates, report, checkout, roots)] = counted
    skip = setting(checkout.registry, measure, "skip")
    held = {key: value for key, value in merged.items() if not (skip and re.search(skip, key))}
    if not held:
        raise ValueError(f"the {len(newest)} report(s) name no file{' outside the skip pattern' if merged else ''}: nothing was measured")
    return held


def less_ignored(checkout: Checkout, measure: Measure, held: Dict[str, Counted]) -> Tuple[Dict[str, int], int]:
    ignored = ignored_in(checkout, measure, held)
    return {key: counted.count - ignored[key] for key, counted in held.items()}, sum(ignored.values())


def measured(checkout: Checkout, measure: Measure) -> Tuple[Dict[str, int], int]:
    """File -> its count over every report, the newest report's value where several name a file, and how many statements the
    `-ignored-calls` setting left out (already taken off the counts); ValueError when no file is read."""
    return less_ignored(checkout, measure, held_by(checkout, measure))


def counts(checkout: Checkout, measure: Measure) -> Dict[str, int]:
    """File -> its count over every report, the newest report's value where several name a file; ValueError when no file is read."""
    return measured(checkout, measure)[0]


def rows_of(measure: Measure, found: Dict[str, int]) -> List[gate_run.Row]:
    """The kind's limit row (0), then a row for each file with a count (a file with none has no row)."""
    return [("limit", measure.kind, 0.0)] + [(measure.kind, path, float(value)) for path, value in sorted(found.items()) if value]


def main(measure: Measure, doc: Optional[str], argv: List[str]) -> int:
    """The command line of a report gate: `check|update [--root DIR] [--range A..B]...`; exit 2 on an error."""
    def run(git: tool_git.Git, checkout: Checkout, args: argparse.Namespace) -> int:
        return ratchet_of_gate(measure, checkout, args.command, args.range)
    return gate_run.run_in(measure.tool, gate_run.arguments(doc, argv, ("check", "update"), False), run)


def say_errored(measure: Measure, held: Dict[str, Counted]) -> None:
    errored = sum(counted.errored for counted in held.values())
    if errored:
        print(f"{measure.tool}: {errored} ended in an error (RuntimeError: out of memory, the run failed): not counted, not held")


def ratchet_of_gate(measure: Measure, checkout: Checkout, command: str, ranges: List[str]) -> int:
    held = held_by(checkout, measure)
    say_errored(measure, held)
    found, ignored = less_ignored(checkout, measure, held)
    if ignored:
        print(f"{measure.tool}: ignored {ignored} statements inside logger calls ({', '.join(sorted(ignored_names(checkout, measure)))}; "
              f"{measure.prefix}-ignored-calls): not counted, not held")
    spec = spec_for(checkout.registry, measure)
    return gate_run.judge(spec, rows_of(measure, found), {measure.scanned: len(found)}, command, ranges, checkout)
