"""THE JS/TS QUALITY RATCHET: the production JS/TS (the areas file the `quality-language js` row names with `areas=`: `name<TAB>kind<TAB>
path path ...`, kind `globals` for classic browser scripts or `imports` for ES modules, CommonJS and TypeScript) may not grow past
its baseline. A SCOPED areas file (kinds `production` and `report`, `!glob` path exclusions, `alias` rows: the dashboard's) also
measures `.svelte` files and holds `fanout` and `distance` here (the other dialect leaves them to the design
gate). The measure is the library's node package (`node/js-quality/report.js`, tools pinned and installed once outside the
checkout: js_tools.py), the engine baseline_ratchet.py's. Each kind is held under its trailer, none admitted (the
`quality-language-unadmitted` setting, default `all`); a key kept on purpose is a dated row of the quality exceptions table:

  Complexity:   cognitive, cyclomatic, inner-defs     <file>:<function>[#n]
  Length:       method-lines <file>:<function>[#n], file-lines <file>
  Duplication:  copies <file>|<file>... (the copies of every clone group spanning exactly those files), clone-tokens
  Coupling:     cycle <member>|<member>...  (fan-out and distance are design_check.py's; a scoped areas file holds them here:
                fanout <file>, distance <directory>)
  Design:       boolean-parameter <file>:<function>; swallowed-error, partial-call, string-id, default-boolean, magic-duration,
                suppress-warnings, loop-query, hand-json <file>   (node/js-quality/source_rules.js)
  Complexity:   parameters <file>:<function>[#n]
                the source-rule kinds are held once the baseline has their `limit` row, which `update` writes
  (no trailer)  family <file>:<Root> and its smells: this library does not measure them; a consumer's `extra-rows` command may

  python3 -m ratchets.js_quality check|update [--range A..B]...    exit 0 holds, 1 violation, 2 could not measure"""
from __future__ import annotations

import fnmatch
import json
import os
import sys
from typing import Callable, Dict, List, NamedTuple, Tuple

from ratchets import baseline_ratchet
from ratchets import config
from ratchets import gate_run
from ratchets import quality_languages
from ratchets import rules_table
from ratchets import source_kinds
from ratchets import tool_git
from ratchets.checkout import Checkout
from ratchets.js_tools import Toolchain
from ratchets.quality_languages import LanguageRow
from ratchets.seams.tool_files import Files
from ratchets import table_text

TRAILERS: Dict[str, Tuple[str, ...]] = {
    "Complexity": ("cognitive", "cyclomatic", "inner-defs") + source_kinds.TRAILERS["Complexity"],
    "Design": source_kinds.TRAILERS["Design"],
    "Length": ("method-lines", "file-lines"),
    "Duplication": ("copies", "clone-tokens"),
    "Coupling": ("cycle",),
}
TRAILER_KINDS = tuple(kind for kinds in TRAILERS.values() for kind in kinds)
KINDS = baseline_ratchet.FAMILY_KINDS + TRAILER_KINDS
SCOPED_TRAILERS: Dict[str, Tuple[str, ...]] = {
    "Complexity": ("cognitive", "cyclomatic", "inner-defs", "parameters"),
    "Length": TRAILERS["Length"],
    "Duplication": TRAILERS["Duplication"],
    "Design": TRAILERS["Design"],
    "Coupling": ("fanout", "distance", "cycle"),
}
SCOPED_AREA_KINDS = ("production", "report")
LIMIT_FILE = "limits.json"
HEADER = """# THE JS/TS QUALITY BASELINE (python3 -m ratchets.js_quality update writes it; the gate holds every push touching production
# JS/TS to it). Every production function, file, clone set and module cycle (the areas file's production areas) past a limit, frozen:
#   limit         each kind's limit: a key without a row stays at or below it
#   @COMPLEXITY@   <file>:<function>[#n]                 Complexity:
#   method-lines <file>:<function>[#n], file-lines <file>                       Length:
#   boolean-parameter <file>:<function>; swallowed-error / partial-call / string-id / default-boolean /
#   magic-duration / suppress-warnings / loop-query / hand-json <file>          Design:
#   copies <file>|<file>... (clone groups spanning exactly them), clone-tokens  Duplication:
#   @COUPLING@                                                  Coupling:
#   family <file>:<Root> and its family-clones / -concepts / -bypass / -over-limit / -drift smells (a consumer's extra rows):
#     no trailer admits a rise
# A row may only fall (update records it, no trailer); @ADMISSION@: a key kept on purpose is a dated row of the quality
# exceptions table. Tests and scripts are reported, not held."""
HINT = ("Split the function or file, extract the clone, cut the dependency -- or keep it as a dated, specific row of the quality"
        " exceptions table (its commit carrying the kind's trailer: `Complexity:`, `Length:`, `Duplication:`, `Coupling:`"
        " <why>); @ADMISSION@. No trailer admits a `family` row or its smells.")


class Production(NamedTuple):
    """A scoped areas file's production areas: the paths (directory or file prefixes) and the `!` globs (fnmatch: `*` crosses `/`)."""

    paths: Tuple[str, ...]
    excluded: Tuple[str, ...]

    def holds(self, path: str) -> bool:
        under = any(path == p or path.startswith(p.rstrip("/") + "/") or p.startswith(path + "/") for p in self.paths)
        return under and not any(fnmatch.fnmatchcase(path, glob) for glob in self.excluded)


def area_rows(areas_text: str) -> List[List[str]]:
    """The cells of an areas file's rows (`#` lines and blank ones skipped)."""
    return table_text.data_cells(areas_text)


def is_scoped(areas_text: str) -> bool:
    """Whether the areas file is the scoped dialect: an area of kind `production` or `report`."""
    return any(len(cells) > 1 and cells[1].strip() in SCOPED_AREA_KINDS for cells in area_rows(areas_text))


def scoped_production(areas_text: str) -> Production:
    """The scoped areas file's `production` areas' paths and `!` globs; ValueError when it names none."""
    entries = [entry for cells in area_rows(areas_text) if len(cells) == 3 and cells[1].strip() == "production" for entry in cells[2].split()]
    production = Production(tuple(e for e in entries if not e.startswith("!")), tuple(e[1:] for e in entries if e.startswith("!")))
    if not production.paths:
        raise ValueError("the areas file names no `production` area")
    return production


def is_directory_key(key: str) -> bool:
    """A key that names a directory (a `distance` row's): no file extension, no `:function`."""
    return ":" not in key and "." not in key.rsplit("/", 1)[-1]


def held_entries(areas_text: str) -> Tuple[str, ...]:
    """The path entries an areas file holds: a scoped file's `production` areas', else every area's (`!` globs left out)."""
    if is_scoped(areas_text):
        return scoped_production(areas_text).paths
    return tuple(entry for cells in area_rows(areas_text) for entry in cells[2].split() if not entry.startswith("!"))


def production_paths(areas_text: str) -> Tuple[str, ...]:
    """The path prefixes of an areas file's rows (`name<TAB>kind<TAB>path path ...`, `#` lines skipped), each as a directory."""
    return tuple(p.rstrip("/") + "/" for parts in table_text.data_cells(areas_text) for p in parts[2].split())


def unadmitted_of(registry: config.Config) -> Tuple[str, ...]:
    return unadmitted_in(registry, KINDS)


def unadmitted_in(registry: config.Config, kinds: Tuple[str, ...]) -> Tuple[str, ...]:
    """The kinds no trailer admits a rise of (`quality-language-unadmitted`: `all`, or a list of `kinds`' names)."""
    value = registry.setting("quality-language-unadmitted")
    return kinds if value == "all" else registry.unadmitted("quality-language-unadmitted", kinds)


def spec_of(registry: config.Config, row: LanguageRow, trailers: Dict[str, Tuple[str, ...]], held: Callable[[str], bool],
            owns: Callable[[str], bool], complexity: str, coupling: str, held_everywhere: Tuple[str, ...]) -> baseline_ratchet.Spec:
    """The spec of one dialect: its trailers' kinds, what it holds and what the exception table's key may be."""
    kinds = baseline_ratchet.FAMILY_KINDS + tuple(kind for kinds in trailers.values() for kind in kinds)
    unadmitted = unadmitted_in(registry, kinds)
    admission = baseline_ratchet.admission_sentence(unadmitted, kinds)
    return baseline_ratchet.Spec(
        title="JS/TS QUALITY", tool="js quality", baseline=row.baseline,
        header=HEADER.replace("@ADMISSION@", admission).replace("@COMPLEXITY@", complexity).replace("@COUPLING@", coupling),
        hint=HINT.replace("@ADMISSION@", admission), update_command="python3 -m ratchets.js_quality update",
        held_rows="production rows past a limit; tests and scripts reported, not held", trailers=trailers,
        held=held, unadmitted=unadmitted, exceptions=registry.setting("quality-exceptions"), exception_owns=owns,
        fresh=baseline_ratchet.new_family_within_limit, records_every_row=baseline_ratchet.FAMILY_KINDS,
        held_everywhere=held_everywhere, late_kinds=source_kinds.LATE)


def spec_for(registry: config.Config, row: LanguageRow, production: Tuple[str, ...]) -> baseline_ratchet.Spec:
    return spec_of(registry, row, TRAILERS, lambda p: p.startswith(production) or p + "/" in production, row.owns,
                   "cognitive / cyclomatic / inner-defs / parameters", "cycle <member>|<member>...", ())


def scoped_spec_for(registry: config.Config, row: LanguageRow, production: Production) -> baseline_ratchet.Spec:
    """The spec of a scoped areas file: the dashboard's kinds, the `!glob` exclusions, a directory's `distance` key owned by this
    language, and a family held wherever it lies (tests included)."""
    return spec_of(registry, row, SCOPED_TRAILERS, production.holds, lambda key: row.owns(key) or is_directory_key(key),
                   "cognitive / cyclomatic / inner-defs / parameters", "fanout <file>, distance <directory>, cycle <member>|<member>...",
                   baseline_ratchet.FAMILY_KINDS)


def limits_json(rules: rules_table.Rules) -> str:
    """The limits report.js reads: the design rules' own."""
    return json.dumps(limits_of(rules))


def scoped_limits_json(rules: rules_table.Rules) -> str:
    """The limits of a scoped areas file: limits_json's."""
    return limits_json(rules)


def limits_of(rules: rules_table.Rules) -> Dict[str, float]:
    return {"cognitive": rules.limit("cognitive"), "cyclomatic": rules.limit("cyclomatic"),
            "innerDefs": rules.limit("inner-defs"), "lines": rules.limit("method-lines"),
            "fileLines": rules.limit("file-lines"), "fanOut": rules.limit("fanout"), "distance": rules.limit("distance"),
            "distanceMinModules": rules.limit("distance-min-modules"), "parameters": rules.limit("parameters")}


def family_limits(rules: rules_table.Rules) -> List[Tuple[str, str, float]]:
    """The family kinds' limits (a family's score, then each smell at 0): the baseline holds a limit row for every kind its spec
    names, whether or not an `extra-rows` command measures families."""
    return [("limit", "family", rules.limit("family-score"))] + [("limit", kind, 0.0) for kind in baseline_ratchet.FAMILY_COMPONENTS]


def rows_of(text: str) -> List[Tuple[str, str, float]]:
    return [(kind, key, value) for (kind, key), value in baseline_ratchet.parse(text).items()]


def report(toolchain: Toolchain, checkout_files: Files, rules: rules_table.Rules, row: LanguageRow, root: str, scratch: str) -> str:
    """report.js over the checkout at `root`, the row's areas and the design rules' limits those of `checkout_files`' checkout (the
    production areas alone for a scoped areas file); the directory it wrote. ValueError when it failed (could not measure)."""
    scoped = is_scoped(checkout_files.read_text(row.areas))
    checkout_files.write_text(os.path.join(scratch, LIMIT_FILE), limits_json(rules))
    out = os.path.join(scratch, "report")
    areas = os.path.join(checkout_files.base, row.areas)
    arguments = ["--root", root, "--out", out, "--areas", areas, "--limits", os.path.join(scratch, LIMIT_FILE)]
    status = toolchain.run_node(toolchain.ensure(), arguments + ["--production-only"] * scoped, root)
    if status != 0:
        raise ValueError(f"the JS/TS report failed (node status {status}): not measured")
    return out


def measured(toolchain: Toolchain, checkout: Checkout, row: LanguageRow, scratch: str) -> List[Tuple[str, str, float]]:
    """The report's over-limit rows of the production areas, then the consumer's `extra-rows` command's; ValueError when the
    report or the command failed (could not measure)."""
    root = checkout.files.base
    rules = rules_table.load(checkout.files, checkout.registry.setting("design-rules"))
    out = report(toolchain, checkout.files, rules, row, root, scratch)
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
    areas_text = checkout.files.read_text(row.areas)
    spec = (scoped_spec_for(checkout.registry, row, scoped_production(areas_text)) if is_scoped(areas_text)
            else spec_for(checkout.registry, row, production_paths(areas_text)))
    with checkout.files.scratch("js-quality-") as scratch:
        rows = measured(toolchain(), checkout, row, scratch)
    return gate_run.judge(spec, rows, {}, command, ranges, checkout)


def main(argv: List[str]) -> int:
    return gate_run.main("js quality", __doc__, ratchet_of_gate, argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
