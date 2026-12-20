#!/usr/bin/env python3
"""agentctl's TYPES GATE, the one ratchet the shared library has no gate for: strict pyright's annotation debt per module
(quality/typecheck.py's rows) held to quality/types-baseline.tsv by the library's baseline engine, as its py_quality and
design_check gates are.

  python3 quality/types_gate.py check|update [--root DIR] [--range A..B]...    exit 0 holds, 1 violation, 2 could not measure

`pyright-errors` (annotation debt) is frozen per module, only falling, a rise carrying `Typing:`; `pyright-other` (every other
strict rule) has NO row, ever: the engine's `unadmitted` kind (the owner, 2026-12-07: "don't allow these to raise for any
reason in the future")."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ratchets_library  # noqa: E402

ratchets_library.enable()
from ratchets import baseline_ratchet, gate_run  # noqa: E402

import typecheck  # noqa: E402

HEADER = ("# THE TYPES BASELINE (quality/ratchet.py update writes it; hooks/pre-push holds every push to it).\n"
          "# strict pyright's annotation debt per module (quality/typecheck.py; `pyright-other`, every other rule, has no row: no trailer admits one), frozen at its value. A row may only fall (update records it); a row added or raised\n"
          "# lands only in a commit carrying the kind's trailer (`Typing:`). CLAUDE.md, \"The ratchets\".")
HINT = ("annotate it (strict pyright: python3 quality/typecheck.py --errors lists each error); a `pyright-other` error is "
        "fixed, never recorded")
SPEC = baseline_ratchet.Spec(
    title="TYPES", tool="types", baseline="quality/types-baseline.tsv", header=HEADER, hint=HINT,
    update_command="python3 quality/ratchet.py update", held_rows="modules with annotation debt",
    trailers={"Typing": (typecheck.DEBT,)}, held=lambda _: True, unadmitted=(typecheck.OTHER,))


def measured_rows(errors):
    """The limit rows (both 0) and a row per module with debt: what the baseline holds."""
    limits = [("limit", typecheck.DEBT, 0), ("limit", typecheck.OTHER, 0)]
    return limits + [(kind, module, n) for kind, module, n in typecheck.rows(errors) if n > 0]


def ratchet_of_gate(git, checkout, command, ranges):
    errors = typecheck.pyright_errors(git.root)
    scanned = {gate_run.SCANNED: len(git.lines("ls-files", "--", typecheck.LIB))}
    return gate_run.judge(SPEC, measured_rows(errors), scanned, command, ranges, checkout)


def main(argv):
    return gate_run.main("types", __doc__, ratchet_of_gate, argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
