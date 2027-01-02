"""THE DESIGN RULES GATE: the general rule set's rules over the held modules of the registry's `design-languages` (default
`py`: design_languages.py says each language and what enables it), measured by design_measure.py and held to the
design baseline (the registry's `design-baseline`) by the ratchet engine every quality ratchet uses (baseline_ratchet.py):
what is past a rule today is frozen and may only fall; a new row, or a frozen row rising, fails whatever the commit says
(THE NEW-CODE RULE: "fix all or exempt with reason") -- a key kept on purpose is a dated row of the design exemptions table
(the registry's `design-exemptions`, a `table` row), whose row added or loosened carries the kind's trailer below.

  Naming:    suffix, abbreviation <file>:<name>                       naming.py
  Design:    optional-boolean <file>, thread-local <file>              optional_booleans.py, thread_locals.py
             effect, state, import-io <file>, effect <file>:<kind>, mixed <file>:<function>    design_lint.py
  Coupling:  fanout <file>, databag <file>:<type>, datafanout <file>   collaborators.py
             distance, unplaced, dircycle <directory>, layer <from>-><to>   packages.py

  A `design-introductions` table freezes a newly read directory's or language's findings once (design_scopes.py); with
  `design-split-credit yes` a `Coupling: split of <X> into <A>[, <B>]` commit may raise its importers' fan-out where
  splits.py proves the use moved (design_split.py); neither is on by default.

  python3 -m ratchets.design_check check|update [--range A..B]... [--languages py,scala,...]    exit 0 holds, 1 violation, 2 could not measure
  `check --languages` holds only those languages' rows (each pre-push check holds its own); `update` measures every enabled one."""
from __future__ import annotations

import dataclasses
import sys
from typing import Dict, List, Mapping, Optional, Set, Tuple

from ratchets import baseline_ratchet
from ratchets import config
from ratchets import design_languages
from ratchets import design_measure
from ratchets import design_scopes
from ratchets import design_split
from ratchets import exemptions
from ratchets import gate_run
from ratchets import measured_rows
from ratchets import optional_booleans
from ratchets import overlap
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


def rekeyed_overload(kind: str, key: str, old: baseline_ratchet.Rows, new: baseline_ratchet.Rows, _follows: baseline_ratchet.Follows) -> bool:
    """A function row NEW as `<path>:<Owner.name>(<labels>)` (an overload told apart, mobile_facts.keyed) is the old merged
    row `<path>:<Owner.name>` read finer, when that row is gone from the measure and held at least its value: a re-key, no growth."""
    plain = key.split("(")[0]
    return "(" in key and (kind, plain) in old and (kind, plain) not in new and old[(kind, plain)] >= new.get((kind, key), 0.0)


def fresh_of(registry: config.Config, introduced: design_scopes.Fresh) -> design_scopes.Fresh:
    """What admits a new row: an overload re-keyed (Swift, Kotlin), a row under a scope this push introduces."""
    mobile = any(language in ("swift", "kotlin") for language in design_languages.enabled(registry))
    return lambda *a: (mobile and rekeyed_overload(*a)) or introduced(*a)


def spec_for(registry: config.Config) -> baseline_ratchet.Spec:
    unadmitted = registry.unadmitted("design-unadmitted", KINDS)
    admission = baseline_ratchet.admission_sentence(unadmitted, KINDS)
    return baseline_ratchet.Spec(
        title="DESIGN RULES", tool="design rules", baseline=registry.setting("design-baseline"),
        header=HEADER.replace("@ADMISSION@", admission), hint=HINT.replace("@ADMISSION@", admission),
        update_command="python3 -m ratchets.design_check update", held_rows="rows past a general rule",
        trailers=TRAILERS, held=lambda _: True, unadmitted=unadmitted)


def judged_spec(registry: config.Config, run: "Run") -> baseline_ratchet.Spec:
    """`spec_for` holding only the asked languages' rows, with the split credit and the introductions the registry turns on."""
    spec = spec_for(registry)
    credit = registry.setting("design-split-credit") == "yes"
    scopes = design_scopes.table_for(registry)
    return dataclasses.replace(
        spec, held=lambda part: design_languages.language_of(registry, part) in run.asked,
        split_check=design_split.split_check_for(run.git, run.checkout.files, registry, run.rules, run.asked) if credit else None,
        trailer_prefix=design_split.SPLIT_PREFIX if credit else (),
        fresh=fresh_of(registry, design_scopes.fresh_introduced(
            design_scopes.introductions(run.checkout, scopes, run.ranges, measured_at(run)) if scopes else {})))


def measured_at(run: "Run") -> design_scopes.Measure:
    """The asked languages' design rows the baseline at a commit holds (an introduction's own state): measured in a detached
    worktree of it, less the keys that commit's exemptions table keeps (`kept_rows`, as `update` writes it there)."""
    table = table_for(run.checkout.registry)
    def measure(sha: str) -> baseline_ratchet.Rows:
        with design_split.revision_tree(run.git, sha) as tree:
            found = design_languages.read(tree, run.checkout.files, run.checkout.registry, run.asked, [])
        text = run.checkout.repo.show(sha, table.path) or ""
        return {(kind, key): value for kind, key, value in kept_rows(table, text, design_measure.rows_of(found, run.rules))}
    return measure


@dataclasses.dataclass(frozen=True)
class Run:
    """What one run of the gate judges: the checkout, the languages asked, the rules and the pushed ranges."""
    git: tool_git.Git
    checkout: Checkout
    asked: Set[str]
    rules: rules_table.Rules
    ranges: List[str]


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


def exemption_problems(table: exemptions.Table, text: str, measured: List[Row], run: Run) -> List[str]:
    """The exemption table's refusals for the asked languages' keys, and the introductions table's."""
    registry = run.checkout.registry
    judged = lambda key: design_languages.language_of(registry, key) in run.asked  # noqa: E731
    out = exemptions.refusals(table, text, {(kind, key): value for kind, key, value in measured}, run.ranges, judged, run.checkout.repo)
    scopes = design_scopes.table_for(registry)
    return out + (design_scopes.table_problems(run.checkout, scopes, run.ranges, run.checkout.repo) if scopes else [])


def say_refused(problems: List[str]) -> None:
    for p in problems:
        print(f"DESIGN EXEMPTION REFUSED: {p}")


def verdict(problems: List[str], status: int) -> int:
    """A held baseline with a refused exemption row is still a refusal."""
    return 1 if problems and status == 0 else status


def languages_asked(registry: config.Config, command: str, asked: Optional[str]) -> Set[str]:
    """The languages a run holds: `--languages` (check only; the baseline holds every enabled language), else all enabled."""
    enabled = design_languages.enabled(registry)
    if asked is None:
        return set(enabled)
    chosen = set(asked.split(","))
    if command == "update" and chosen != set(enabled):
        raise ValueError("update measures every language (the baseline holds them all): drop --languages")
    if not chosen <= set(enabled):
        raise ValueError(f"--languages {asked}: the registry's design-languages are {' '.join(enabled)}")
    return chosen


def scanned_of(found: Mapping[str, Mapping[str, object]]) -> Dict[str, int]:
    """How many files each language's measure read (a vacuity floor's evidence): `python-files` for py, `<language>-files`."""
    return {gate_run.SCANNED if language == "py" else f"{language}-files": len(modules) for language, modules in found.items()}


def ratchet_of_gate(git: tool_git.Git, checkout: Checkout, command: str, ranges: List[str], asked: Optional[str] = None) -> int:
    registry = design_languages.with_js_sources(checkout.registry, checkout.files)
    checkout = dataclasses.replace(checkout, registry=registry)
    rules = rules_table.load(checkout.files, registry.setting("design-rules"))
    run = Run(git, checkout, languages_asked(registry, command, asked), rules, ranges)
    found = design_languages.read(git, checkout.files, registry, run.asked, ranges)
    measured = design_measure.rows_of(found, rules)
    table = table_for(registry)
    text = exemptions.text_of(checkout.files, table.path)
    problems = exemption_problems(table, text, measured, run)
    if command == "check":  # `update` writes the baseline without the exempted keys: it is the cure
        problems += overlap.refusals_of_files(checkout.files, registry.setting("design-baseline"), table.path)
    say_refused(problems)
    spec = judged_spec(registry, run)
    record_measured(checkout, spec, table.path, limits(rules) + measured, scanned_of(found))
    status = gate_run.judge(spec, limits(rules) + kept_rows(table, text, measured), scanned_of(found), command, ranges,
                            dataclasses.replace(checkout, results=None))
    return verdict(problems, status)


def record_measured(checkout: Checkout, spec: baseline_ratchet.Spec, exceptions: str, rows: List[Row],
                    scanned: Mapping[str, int]) -> None:
    """The rows the gate measured, the keys its exemptions table keeps too, recorded for the results artifact (measured_rows.py)
    under the table's name. The engine judges only the kept rows (`kept_rows`), so its own record would leave the kept keys
    out: a release that strikes an exemption (the key falls within its rule) then changed no recorded row, and `parity rows`
    called the declared difference stale while `parity verdicts` refused the undeclared strike. Nothing when the run records
    nowhere (`checkout.results` None)."""
    if checkout.results is None:
        return
    measured_rows.record(checkout.files, checkout.results, spec.tool, spec.baseline, exceptions, gate_run.current_text(rows, scanned))


def main(argv: List[str]) -> int:
    return gate_run.main_languages("design check", __doc__, lambda git, checkout, args: ratchet_of_gate(
        git, checkout, args.command, args.range, args.languages), argv, ("check", "update"))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
