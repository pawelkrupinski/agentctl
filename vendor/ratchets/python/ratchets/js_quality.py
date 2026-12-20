"""THE JS/TS QUALITY RATCHET: the production JS/TS (the areas file the `quality-language js` row names with `areas=`: `name<TAB>kind<TAB>
path path ...`, kind `globals` for classic browser scripts or `imports` for ES modules, CommonJS and TypeScript) may not grow past
its baseline. The measure is the library's node package (`node/js-quality/report.js`, tools pinned and installed once outside the
checkout: js_tools.py), the engine baseline_ratchet.py's. Each kind is held under its trailer, none admitted (the
`quality-language-unadmitted` setting, default `all`); a key kept on purpose is a dated row of the quality exceptions table:

  Complexity:   cognitive, cyclomatic, inner-defs     <file>:<function>[#n]
  Length:       method-lines <file>:<function>[#n], file-lines <file>
  Duplication:  copies <file>|<file>... (the copies of every clone group spanning exactly those files), clone-tokens
  Coupling:     cycle <member>|<member>...  (fan-out and distance are design_check.py's)
  (no trailer)  family <file>:<Root> and its smells: this library does not measure them; a consumer's `extra-rows` command may

  python3 -m ratchets.js_quality check|update [--range A..B]...    exit 0 holds, 1 violation, 2 could not measure"""
from __future__ import annotations

import json
import os
import sys
from typing import Callable, Dict, List, Tuple

from ratchets import baseline_ratchet
from ratchets import config
from ratchets import gate_run
from ratchets import quality_languages
from ratchets import rules_table
from ratchets import tool_git
from ratchets.checkout import Checkout
from ratchets.js_tools import Toolchain
from ratchets.quality_languages import LanguageRow

TRAILERS: Dict[str, Tuple[str, ...]] = {
    "Complexity": ("cognitive", "cyclomatic", "inner-defs"),
    "Length": ("method-lines", "file-lines"),
    "Duplication": ("copies", "clone-tokens"),
    "Coupling": ("cycle",),
}
TRAILER_KINDS = tuple(kind for kinds in TRAILERS.values() for kind in kinds)
KINDS = baseline_ratchet.FAMILY_KINDS + TRAILER_KINDS
LIMIT_FILE = "limits.json"
HEADER = """# THE JS/TS QUALITY BASELINE (python3 -m ratchets.js_quality update writes it; the gate holds every push touching production
# JS/TS to it). Every production function, file, clone set and module cycle (the areas file's production areas) past a limit, frozen:
#   limit         each kind's limit: a key without a row stays at or below it
#   cognitive / cyclomatic / inner-defs   <file>:<function>[#n]                 Complexity:
#   method-lines <file>:<function>[#n], file-lines <file>                       Length:
#   copies <file>|<file>... (clone groups spanning exactly them), clone-tokens  Duplication:
#   cycle <member>|<member>...                                                  Coupling:
#   family <file>:<Root> and its family-clones / -concepts / -bypass / -over-limit / -drift smells (a consumer's extra rows):
#     no trailer admits a rise
# A row may only fall (update records it, no trailer); @ADMISSION@: a key kept on purpose is a dated row of the quality
# exceptions table. Tests and scripts are reported, not held."""
HINT = ("Split the function or file, extract the clone, cut the dependency -- or keep it as a dated, specific row of the quality"
        " exceptions table (its commit carrying the kind's trailer: `Complexity:`, `Length:`, `Duplication:`, `Coupling:`"
        " <why>); @ADMISSION@. No trailer admits a `family` row or its smells.")


def production_paths(areas_text: str) -> Tuple[str, ...]:
    """The path prefixes of an areas file's rows (`name<TAB>kind<TAB>path path ...`, `#` lines skipped), each as a directory."""
    lines = [line.split("\t") for line in areas_text.splitlines() if line.strip() and not line.startswith("#")]
    return tuple(p.rstrip("/") + "/" for parts in lines for p in parts[2].split())


def unadmitted_of(registry: config.Config) -> Tuple[str, ...]:
    value = registry.setting("quality-language-unadmitted")
    return KINDS if value == "all" else registry.unadmitted("quality-language-unadmitted", KINDS)


def spec_for(registry: config.Config, row: LanguageRow, production: Tuple[str, ...]) -> baseline_ratchet.Spec:
    unadmitted = unadmitted_of(registry)
    admission = baseline_ratchet.admission_sentence(unadmitted, KINDS)
    return baseline_ratchet.Spec(
        title="JS/TS QUALITY", tool="js quality", baseline=row.baseline, header=HEADER.replace("@ADMISSION@", admission),
        hint=HINT.replace("@ADMISSION@", admission), update_command="python3 -m ratchets.js_quality update",
        held_rows="production rows past a limit; tests and scripts reported, not held", trailers=TRAILERS,
        held=lambda p: p.startswith(production) or p + "/" in production, unadmitted=unadmitted,
        exceptions=registry.setting("quality-exceptions"), exception_owns=row.owns,
        fresh=baseline_ratchet.new_family_within_limit, records_every_row=baseline_ratchet.FAMILY_KINDS)


def limits_json(rules: rules_table.Rules) -> str:
    """The limits report.js reads: the design rules' own."""
    return json.dumps({"cognitive": rules.limit("cognitive"), "cyclomatic": rules.limit("cyclomatic"),
                       "innerDefs": rules.limit("inner-defs"), "lines": rules.limit("method-lines"),
                       "fileLines": rules.limit("file-lines"), "fanOut": rules.limit("fanout"), "distance": rules.limit("distance"),
                       "distanceMinModules": rules.limit("distance-min-modules")})


def family_limits(rules: rules_table.Rules) -> List[Tuple[str, str, float]]:
    """The family kinds' limits (a family's score, then each smell at 0): the baseline holds a limit row for every kind its spec
    names, whether or not an `extra-rows` command measures families."""
    return [("limit", "family", rules.limit("family-score"))] + [("limit", kind, 0.0) for kind in baseline_ratchet.FAMILY_COMPONENTS]


def rows_of(text: str) -> List[Tuple[str, str, float]]:
    return [(kind, key, value) for (kind, key), value in baseline_ratchet.parse(text).items()]


def measured(toolchain: Toolchain, checkout: Checkout, row: LanguageRow, scratch: str) -> List[Tuple[str, str, float]]:
    """The report's over-limit rows of the production areas, then the consumer's `extra-rows` command's; ValueError when the
    report or the command failed (could not measure)."""
    root = checkout.files.base
    rules = rules_table.load(checkout.files, checkout.registry.setting("design-rules"))
    checkout.files.write_text(os.path.join(scratch, LIMIT_FILE), limits_json(rules))
    out = os.path.join(scratch, "report")
    status = toolchain.run_node(toolchain.ensure(), ["--root", root, "--out", out, "--areas", os.path.join(root, row.areas),
                                                     "--limits", os.path.join(scratch, LIMIT_FILE)], root)
    if status != 0:
        raise ValueError(f"the JS/TS report failed (node status {status}): not measured")
    rows = family_limits(rules) + rows_of(checkout.files.read_text(os.path.join(out, "over-limit.tsv")))
    if not row.extra_rows:
        return rows
    extra = toolchain.run_shell(row.extra_rows, root)
    if extra.code != 0:
        raise ValueError(f"`extra-rows` command failed (status {extra.code}): not measured")
    return rows + rows_of(extra.stdout)


def js_row(registry: config.Config) -> LanguageRow:
    """The registry's `quality-language js` row; ValueError when it has none or names no areas file."""
    row = quality_languages.enabled(registry).get("js")
    if row is None or not row.areas:
        raise ValueError("no `quality-language js` row with `areas=` in the registry")
    return row


def ratchet_of_gate(git: tool_git.Git, checkout: Checkout, command: str, ranges: List[str],
                    toolchain: Callable[[], Toolchain] = Toolchain.here) -> int:
    row = js_row(checkout.registry)
    production = production_paths(checkout.files.read_text(row.areas))
    with checkout.files.scratch("js-quality-") as scratch:
        rows = measured(toolchain(), checkout, row, scratch)
    return gate_run.judge(spec_for(checkout.registry, row, production), rows, {}, command, ranges, checkout)


def main(argv: List[str]) -> int:
    return gate_run.main("js quality", __doc__, ratchet_of_gate, argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
