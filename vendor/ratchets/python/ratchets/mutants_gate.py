"""THE SURVIVING-MUTANTS GATE: the mutants no test noticed, per source file, from the mutation report a CI job wrote
(mutation_report.py reads the mutation-testing-elements JSON of stryker4s and StrykerJS), so the tests only get sharper. A row is one
FILE: a mutant lives at a file, and a file row names the code whose tests do not pin it. A mutant that ended in an error
(RuntimeError) is in no count; their total is printed.

  surviving-mutants  <file>   its Survived and NoCoverage mutants; limit 0: a file without a row holds none

Frozen at today's count in the registry's `mutants-baseline`, a row may only fall; `update` records a fall. A file new to the baseline,
or a row raised, lands only in a commit carrying the `mutants-trailer` (default `Mutation`; register it with a `trailer` row). The
measure is heavy (every mutant reruns the tests): it belongs on CI, a scheduled or main job, which writes the report and then runs this
gate over it. Could not measure is exit 2: no report named or found, one unreadable or unfinished (a Pending mutant), no file read,
fewer files than the baseline's `floor<TAB><baseline>:mutated-files<TAB>N` row.

  mutants-reports      paths or globs of the reports, relative to the checkout     (none: exit 2)
  mutants-baseline     the frozen rows (default quality/mutants-baseline.tsv)
  mutants-exceptions   the exception table                                         mutants-skip   a regex over file paths left out
  mutants-trailer      the trailer admitting a new or raised row (default Mutation)

  python3 -m ratchets.mutants_gate check|update [--root DIR] [--range A..B]...     exit 0 holds, 1 violation, 2 could not measure"""
from __future__ import annotations

import sys
from typing import List, Sequence

from ratchets import mutation_report
from ratchets import report_gate

KIND = "surviving-mutants"
HINT = "add the test that kills the mutants the file's row counts (the report lists each: its line, mutator and replacement); a row never rises"


def read(text: str) -> Sequence[report_gate.Counted]:
    return [report_gate.Counted(entry.candidates, entry.surviving, errored=entry.errored) for entry in mutation_report.entries_of(text)]


MEASURE = report_gate.Measure(
    kind=KIND, prefix="mutants", scanned="mutated-files", tool="surviving mutants", title="SURVIVING MUTANTS", module="mutants_gate", hint=HINT,
    explain="Every source file with a mutant no test killed (Survived or NoCoverage), frozen at today's count.", reader=read)


def main(argv: List[str]) -> int:
    return report_gate.main(MEASURE, __doc__, argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
