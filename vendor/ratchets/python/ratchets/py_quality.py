"""THE PYTHON QUALITY RATCHET: the tracked Python under the registry's `python-roots` may not grow past the quality
baseline (the registry's `quality-baseline`). The measure is py_measure.py's, the engine baseline_ratchet.py's. NO trailer
adds or raises a row (the owner, 2026-12-16: "fix all or exempt with reason"): a key kept on purpose is a dated row of the
quality exceptions table (the registry's `quality-exceptions`, a `table` row), its commit carrying the kind's trailer:

  Complexity:   cognitive, cyclomatic, inner-defs     <file>:<function>[#n]
  Length:       method-lines <file>:<function>[#n], file-lines <file>
  Duplication:  copies <file>|<file>...  (the copies of every clone group spanning exactly those files)
  Coupling:     cycle <member>|<member>...  (fan-out and distance are design_check.py's)

  python3 -m ratchets.py_quality check|update [--range A..B]...    exit 0 holds, 1 violation, 2 could not measure"""
from __future__ import annotations

import sys
from typing import Dict, List, Tuple

from ratchets import baseline_ratchet
from ratchets import config
from ratchets import gate_run
from ratchets import py_measure
from ratchets import py_sources
from ratchets import quality_languages
from ratchets import rules_table
from ratchets import tool_git
from ratchets.checkout import Checkout

TRAILERS: Dict[str, Tuple[str, ...]] = {
    "Complexity": ("cognitive", "cyclomatic", "inner-defs"),
    "Length": ("method-lines", "file-lines"),
    "Duplication": ("copies",),
    "Coupling": ("cycle",),
}
KINDS = tuple(kind for kinds in TRAILERS.values() for kind in kinds)
HEADER = """# THE PYTHON QUALITY BASELINE (python3 -m ratchets.py_quality update writes it; the `ratchets` CI job holds every push to
# it). Every function, file, clone set and import cycle of the held Python past a limit, frozen at its value:
#   limit         each kind's limit: a key without a row stays at or below it
#   cognitive / cyclomatic / inner-defs   <file>:<function>[#n]                 Complexity:
#   method-lines <file>:<function>[#n], file-lines <file>                       Length:
#   copies <file>|<file>... (clone groups spanning exactly them)                Duplication:
#   cycle <member>|<member>...                                                  Coupling:
#   scanned python-files: how many files the measure read (its vacuity floor)
# A row may only fall (update records it, no trailer); @ADMISSION@: a key kept on purpose is
# a dated row of the quality exceptions table (its kind's trailer on the commit adding it). Self-tests are not held."""
HINT = ("Split the function or file, extract the clone, cut the import -- or keep it as a dated, specific row of the quality"
        " exceptions table (its commit carrying the kind's trailer: `Complexity:`, `Length:`, `Duplication:`, `Coupling:`"
        " <why>); @ADMISSION@.")


def spec_for(registry: config.Config) -> baseline_ratchet.Spec:
    unadmitted = registry.unadmitted("quality-unadmitted", KINDS)
    admission = baseline_ratchet.admission_sentence(unadmitted, KINDS)
    return baseline_ratchet.Spec(
        title="PYTHON QUALITY", tool="py quality", baseline=registry.setting("quality-baseline"),
        header=HEADER.replace("@ADMISSION@", admission), hint=HINT.replace("@ADMISSION@", admission),
        update_command="python3 -m ratchets.py_quality update", held_rows="held rows past a limit; self-tests not held",
        trailers=TRAILERS, held=lambda _: True, unadmitted=unadmitted, exceptions=registry.setting("quality-exceptions"),
        exception_owns=lambda key: not quality_languages.owned_by_other(registry, "py", key))  # the table is shared with every enabled language


def limits_of(rules: rules_table.Rules) -> Dict[str, float]:
    sized = {kind: rules.limit(kind) for kind in py_measure.LIMIT_KINDS}
    return {**sized, **{kind: 0.0 for kind in py_measure.ZERO_LIMITS}}


def ratchet_of_gate(git: tool_git.Git, checkout: Checkout, command: str, ranges: List[str]) -> int:
    sources = py_sources.read(git, checkout.registry)
    rows, unparsed = py_measure.measure(sources, checkout.registry.setting("python-library"))
    py_measure.refuse_unparsed(unparsed)
    kept = py_measure.over_limit(rows, limits_of(rules_table.load(checkout.files, checkout.registry.setting("design-rules"))))
    return gate_run.judge(spec_for(checkout.registry), kept, {gate_run.SCANNED: len(sources)}, command, ranges, checkout)


def main(argv: List[str]) -> int:
    return gate_run.main("py quality", __doc__, ratchet_of_gate, argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
