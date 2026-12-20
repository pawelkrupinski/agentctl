"""THE DESIGN RULES GATE: the general rule core's rules over the held Python modules (design_measure.py), held to the
design baseline (the registry's `design-baseline`) by the ratchet engine every quality ratchet uses (baseline_ratchet.py):
what is past a rule today is frozen and may only fall; a new row, or a frozen row rising, fails whatever the commit says
(THE NEW-CODE RULE: "fix all or exempt with reason") -- a key kept on purpose is a dated row of the design exemptions table
(the registry's `design-exemptions`, a `table` row), whose row added or loosened carries the kind's trailer below.

  Naming:    suffix, abbreviation <file>:<name>                       naming.py
  Design:    optional-boolean <file>, thread-local <file>              optional_booleans.py, thread_locals.py
             effect, state, import-io <file>, effect <file>:<kind>, mixed <file>:<function>    design_lint.py
  Coupling:  fanout <file>, databag <file>:<type>, datafanout <file>   collaborators.py
             distance, unplaced, dircycle <directory>, layer <from>-><to>   packages.py

  python3 -m ratchets.design_check check|update [--range A..B]...    exit 0 holds, 1 violation, 2 could not measure"""
from __future__ import annotations

import sys
from typing import Dict, List, Tuple

from ratchets import baseline_ratchet
from ratchets import config
from ratchets import design_measure
from ratchets import exemptions
from ratchets import gate_run
from ratchets import optional_booleans
from ratchets import py_measure
from ratchets import py_sources
from ratchets import rules_table
from ratchets import tables
from ratchets import thread_locals
from ratchets import tool_git
from ratchets.checkout import Checkout

Row = Tuple[str, str, float]
TRAILERS: Dict[str, Tuple[str, ...]] = {
    "Naming": ("suffix", "abbreviation"),
    "Design": ("effect", "state", "import-io", "mixed", optional_booleans.KIND, thread_locals.KIND),
    "Coupling": ("fanout", "distance", "layer", "unplaced", "dircycle", "databag", "datafanout"),
}
KINDS = tuple(kind for kinds in TRAILERS.values() for kind in kinds)  # by default no trailer raises Naming or Design kinds: a kept key is a design-exemptions row
ZERO_LIMITS = ("suffix", "abbreviation", "effect", "state", "import-io", "mixed", optional_booleans.KIND, thread_locals.KIND,
               "layer", "unplaced", "dircycle")
HEADER = """# THE DESIGN BASELINE (python3 -m ratchets.design_check update writes it; the `ratchets` CI job holds every push to it).
# Every module, name and directory of the held Python past a general rule (the registry's design rules), frozen:
#   suffix / abbreviation <file>:<name>                 Naming:
#   effect / state / import-io <file>, effect <file>:<files|storage|network>, mixed <file>:<function>,
#   optional-boolean <file>, thread-local <file>        Design:
#   fanout <file>, databag <file>:<type>, datafanout <file>, distance / unplaced / dircycle <directory>,
#   layer <from>-><to>                                  Coupling:
#   scanned python-files: how many files the measure read (its vacuity floor)
# A row may only fall (update records it, no trailer); @ADMISSION@: a key kept on purpose is a dated row
# of the design exemptions table (its kind's trailer above on the commit adding it)."""
HINT = ("Rename it, inject the clock / runner / settings, move the state into an object the root passes on, cut the"
        " dependency -- or keep it as a dated, specific row of the design exemptions table (its commit carrying the kind's"
        " trailer: `Naming:`, `Design:`, `Coupling: <why>`); @ADMISSION@.")


def spec_for(registry: config.Config) -> baseline_ratchet.Spec:
    unadmitted = registry.unadmitted("design-unadmitted", KINDS)
    admission = baseline_ratchet.admission_sentence(unadmitted, KINDS)
    return baseline_ratchet.Spec(
        title="DESIGN RULES", tool="design rules", baseline=registry.setting("design-baseline"),
        header=HEADER.replace("@ADMISSION@", admission), hint=HINT.replace("@ADMISSION@", admission),
        update_command="python3 -m ratchets.design_check update", held_rows="rows past a general rule",
        trailers=TRAILERS, held=lambda _: True, unadmitted=unadmitted)


def limits(rules: rules_table.Rules) -> List[Row]:
    out: List[Row] = [("limit", kind, 0) for kind in ZERO_LIMITS]
    return out + [("limit", kind, rules.limit(kind)) for kind in ("fanout", "distance", "databag", "datafanout")]


def table_for(registry: config.Config) -> exemptions.Table:
    entry = registry.table(registry.setting("design-exemptions"))
    if entry is None:
        raise ValueError(f"the design exemptions table {registry.setting('design-exemptions')} is no `table` row of the registry")
    return tables.table_of(entry)


def kept_rows(table: exemptions.Table, text: str, measured: List[Row]) -> List[Row]:
    """The measured rows the baseline holds: all but the exempted ones."""
    admitted = set(exemptions.parse(text))
    return [r for r in measured if (r[0], r[1]) not in admitted]


def exemption_problems(table: exemptions.Table, text: str, measured: List[Row], ranges: List[str], repo: tool_git.GitRepo) -> List[str]:
    return exemptions.refusals(table, text, {(kind, key): value for kind, key, value in measured}, ranges, repo=repo)


def say_refused(problems: List[str]) -> None:
    for p in problems:
        print(f"DESIGN EXEMPTION REFUSED: {p}")


def verdict(problems: List[str], status: int) -> int:
    """A held baseline with a refused exemption row is still a refusal."""
    return 1 if problems and status == 0 else status


def ratchet_of_gate(git: tool_git.Git, checkout: Checkout, command: str, ranges: List[str]) -> int:
    registry = checkout.registry
    sources = py_sources.read(git, registry)
    trees, unparsed = py_measure.parse_all(sources)
    py_measure.refuse_unparsed(unparsed)
    rules = rules_table.load(checkout.files, registry.setting("design-rules"))
    measured = design_measure.rows(design_measure.modules_of(trees, set(), registry.setting("python-library")), rules)
    table = table_for(registry)
    text = exemptions.text_of(checkout.files, table.path)
    problems = exemption_problems(table, text, measured, ranges, checkout.repo)
    say_refused(problems)
    status = gate_run.judge(spec_for(registry), limits(rules) + kept_rows(table, text, measured), len(sources), command, ranges, checkout)
    return verdict(problems, status)


def main(argv: List[str]) -> int:
    return gate_run.main("design check", __doc__, ratchet_of_gate, argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
