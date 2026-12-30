"""THE UNCOVERED GATE: the statements no test ran, per source file, from the coverage report a CI job wrote (coverage_report.py reads
scoverage.xml, Cobertura XML and lcov), so coverage only rises. A row is one FILE, not one module: a module row would let a test added
for one class pay for another's loss, and a file row names the class to cover (a file's number moves only with its own code or tests).

  uncovered  <file>   its uncovered statements (lines, for Cobertura and lcov); limit 0: a file without a row holds none

Frozen at today's count in the registry's `uncovered-baseline`, a row may only fall; `update` records a fall. A file new to the
baseline, or a row raised, lands only in a commit carrying the `uncovered-trailer` (default `Coverage`; register it with a `trailer`
row). The measure is heavy (compile with instrumentation, run every suite): it belongs on CI, a scheduled or main job, which writes the
reports and then runs this gate over them. Could not measure is exit 2: no report named or found, one unreadable, no file read,
fewer files than the baseline's `floor<TAB><baseline>:coverage-files<TAB>N` row.

  uncovered-reports      paths or globs of the reports, relative to the checkout    (none: exit 2)
  uncovered-baseline     the frozen rows (default quality/uncovered-baseline.tsv)
  uncovered-exceptions   the exception table                                        uncovered-skip   a regex over file paths left out
  uncovered-trailer      the trailer admitting a new or raised row (default Coverage)
  uncovered-ignored-calls  method names (comma or space separated, default none): a scoverage statement inside a call
                         `<receiver>.<name>(...)` of one is not counted (`trace,debug,info,warn,error` leaves logger calls out);
                         reported as "ignored N statements", read from the source, so an unreadable one is exit 2

  python3 -m ratchets.uncovered_gate check|update [--root DIR] [--range A..B]...    exit 0 holds, 1 violation, 2 could not measure"""
from __future__ import annotations

import sys
from typing import List, Sequence

from ratchets import coverage_report
from ratchets import report_gate

KIND = "uncovered"
HINT = "cover the statements the file's row counts (the report's own HTML or `coverageReport` lists them); a row never rises"


def read(text: str) -> Sequence[report_gate.Counted]:
    return [report_gate.Counted(entry.candidates, entry.uncovered, entry.spans) for entry in coverage_report.entries_of(text)]


MEASURE = report_gate.Measure(
    kind=KIND, prefix="uncovered", scanned="coverage-files", tool="uncovered", title="UNCOVERED", module="uncovered_gate", hint=HINT,
    explain="Every source file with statements no test ran, frozen at today's count (the number of uncovered statements).", reader=read, ignores_calls=True)


def main(argv: List[str]) -> int:
    return report_gate.main(MEASURE, __doc__, argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
