"""THE REDUNDANT-TESTS GATE (opt-in): the tests that add no strength, per test file, from the mutation report a CI job wrote
(redundant_tests.py: a test is redundant when every mutant it kills is also killed by another test, or it kills nothing), so the tests
only get leaner. A row is one TEST FILE:

  redundant-tests  <test file>   its tests that are redundant alone (the members of a group too) or kill nothing; limit 0

Frozen at today's count in the registry's `redundant-tests-baseline`, a row may only fall; `update` records a fall. A file new to the
baseline, or a row raised, lands only in a commit carrying the `redundant-tests-trailer` (default `Redundant`; register it with a
`trailer` row). Unset `redundant-tests-reports` the gate is not run: nothing changes. The report needs a runner that lists EVERY test
killing a mutant (see redundant_tests.py: StrykerJS `disableBail: true`); one that stops at the first failing test is exit 2. Could not
measure is exit 2: no report, one unreadable, unfinished or without `testFiles`/`killedBy`, no file read, fewer test files than the
baseline's `floor<TAB><baseline>:test-files<TAB>N` row.

  redundant-tests-reports     paths or globs of the reports, relative to the checkout        (none: exit 2)
  redundant-tests-baseline    the frozen rows (default quality/redundant-tests-baseline.tsv)
  redundant-tests-exceptions  the exception table         redundant-tests-skip  a regex over test-file paths left out
  redundant-tests-trailer     the trailer admitting a new or raised row (default Redundant)

  python3 -m ratchets.redundant_tests_gate check|update [--root DIR] [--range A..B]...   exit 0 holds, 1 violation, 2 could not measure
  python3 -m ratchets.redundant_tests_gate report [--root DIR]    prints each report's redundant tests, groups and zero-kill tests, with
                                                                  the mutants each kills; exit 0, or 2 for a report that cannot tell"""
from __future__ import annotations

import argparse
import os
import sys
from typing import List, Sequence

from ratchets import gate_run
from ratchets import mutation_report
from ratchets import redundant_tests
from ratchets import report_gate
from ratchets import tool_git
from ratchets.checkout import Checkout

KIND = "redundant-tests"
HINT = "delete the test, or sharpen it until it kills a mutant no other test kills (`python3 -m ratchets.redundant_tests_gate report` lists them with their kills); a row never rises"


def read(text: str) -> Sequence[report_gate.Counted]:
    analysis = redundant_tests.analysis_of(text)
    document = mutation_report.document_of(text)
    root = document.get("projectRoot")
    base = root if isinstance(root, str) and os.path.isabs(root) else ""
    return [report_gate.Counted(((os.path.join(base, file),) if base else ()) + (file,), analysis.count_in(file))
            for file in sorted({test.file for test in analysis.tests})]


MEASURE = report_gate.Measure(
    kind=KIND, prefix="redundant-tests", scanned="test-files", tool="redundant tests", title="REDUNDANT TESTS", module="redundant_tests_gate", hint=HINT,
    explain="Every test file with a test that adds no strength (its kills all made by other tests, or none), frozen at today's count.", reader=read)


def report(checkout: Checkout) -> int:
    for path in report_gate.report_paths(checkout, MEASURE):
        try:
            print(redundant_tests.render(redundant_tests.analysis_of(checkout.files.read_text(path)), path), end="")
        except (OSError, UnicodeDecodeError, ValueError) as e:
            raise ValueError(f"{path}: {e}") from None
    return 0


def main(argv: List[str]) -> int:
    args = gate_run.arguments(__doc__, argv, ("check", "update", "report"), False)

    def run(git: tool_git.Git, checkout: Checkout, parsed: argparse.Namespace) -> int:
        if parsed.command == "report":
            return report(checkout)
        return report_gate.ratchet_of_gate(MEASURE, checkout, parsed.command, parsed.range)
    return gate_run.run_in(MEASURE.tool, args, run)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
