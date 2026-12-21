"""THE PYTHON QUALITY RATCHET: the tracked Python under the registry's `python-roots` may not grow past the quality
baseline (the registry's `quality-baseline`). The measure is py_measure.py's, the engine baseline_ratchet.py's. NO trailer
adds or raises a row (the owner, 2026-12-16: "fix all or exempt with reason"): a key kept on purpose is a dated row of the
quality exceptions table (the registry's `quality-exceptions`, a `table` row), its commit carrying the kind's trailer:

  Complexity:   cognitive, cyclomatic, inner-defs     <file>:<function>[#n]
  Length:       method-lines <file>:<function>[#n], file-lines <file>
  Duplication:  copies <file>|<file>...  (the copies of every clone group spanning exactly those files)
  Coupling:     cycle <member>|<member>...  (fan-out and distance are design_check.py's)

  python3 -m ratchets.py_quality check|update [--range A..B]...    exit 0 holds, 1 violation, 2 could not measure
  python3 -m ratchets.py_quality report [--root DIR]               the worst rows of each kind, as markdown; nothing judged

Two opt-in registry settings, both off by default (the gate is then exactly what it was):
  python-extra-rows    a command (`sh -c`, run from the checkout's root) whose stdout is more `kind<TAB>key<TAB>value` rows:
                       a consumer's family measure. Every family is frozen with its smells and no trailer admits a rise.
  python-strict-files  a command whose stdout lists files, one a line: each may have NO row past a limit, whatever the
                       baseline, an exception or a trailer says (`check` only: `update` records no strict file's rows)."""
from __future__ import annotations

import dataclasses
import sys
from typing import Callable, Dict, FrozenSet, List, Sequence, Tuple

from ratchets import baseline_ratchet
from ratchets import config
from ratchets import gate_run
from ratchets import js_quality
from ratchets import py_measure
from ratchets import py_sources
from ratchets import quality_languages
from ratchets import rules_table
from ratchets import tool_git
from ratchets import tool_process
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
#   scanned python-files: how many files the measure read (its vacuity floor)@FAMILIES@
# A row may only fall (update records it, no trailer); @ADMISSION@; a key kept on purpose is
# a dated row of the quality exceptions table (its kind's trailer on the commit adding it). Self-tests are not held."""
HINT = ("Split the function or file, extract the clone, cut the import -- or keep it as a dated, specific row of the quality"
        " exceptions table (its commit carrying the kind's trailer: `Complexity:`, `Length:`, `Duplication:`, `Coupling:`"
        " <why>); @ADMISSION@.@FAMILIES@")
FAMILIES_HEADER = """
#   family <file>:<Root> and its family-clones / -concepts / -bypass / -over-limit / -drift smells (the extra rows): every
#     family frozen with its smells, no trailer admits a rise"""
FAMILIES_HINT = " No trailer admits a `family` row or its smells: review the family as one, or keep it on purpose in the exceptions table."
STRICT_HINT = ("a file of the registry's `python-strict-files` stays under every limit: split it -- no baseline row, exception or"
               " trailer admits one")
REPORT_ROWS = 10


def spec_for(registry: config.Config, with_families: bool = False, strict: FrozenSet[str] = frozenset()) -> baseline_ratchet.Spec:
    """The spec: `with_families` (a `python-extra-rows` command measures families) freezes every family and admits no rise of one;
    `strict` is the files that may have no row past a limit."""
    families = baseline_ratchet.FAMILY_KINDS if with_families else ()
    unadmitted = registry.unadmitted("quality-unadmitted", KINDS + families) + families
    admission = baseline_ratchet.admission_sentence(unadmitted, KINDS + families)
    spec = baseline_ratchet.Spec(
        title="PYTHON QUALITY", tool="py quality", baseline=registry.setting("quality-baseline"),
        header=HEADER.replace("@ADMISSION@", admission).replace("@FAMILIES@", FAMILIES_HEADER if with_families else ""),
        hint=HINT.replace("@ADMISSION@", admission).replace("@FAMILIES@", FAMILIES_HINT if with_families else ""),
        update_command="python3 -m ratchets.py_quality update", held_rows="held rows past a limit; self-tests not held",
        trailers=TRAILERS, held=lambda _: True, unadmitted=unadmitted, exceptions=registry.setting("quality-exceptions"),
        exception_owns=lambda key: not quality_languages.owned_by_other(registry, "py", key),  # the table is shared with every enabled language
        strict=lambda part: part.split(":", 1)[0] in strict, strict_hint=STRICT_HINT if strict else "")
    if not with_families:
        return spec
    return dataclasses.replace(spec, held=held_of(registry), fresh=baseline_ratchet.new_family_within_limit, records_every_row=families)


def held_of(registry: config.Config) -> Callable[[str], bool]:
    """Whether a key's file (`<file>` or `<file>:<function>`) is held: under a python root, and no self-test. The measure reads no
    self-test, but a consumer's extra rows may name one."""
    roots = tuple(registry.setting("python-roots").split())
    markers = tuple(registry.setting("python-test-markers").split())

    def held(part: str) -> bool:
        path = part.split(":", 1)[0]
        return (not roots or path.startswith(roots)) and not any(marker in path for marker in markers)

    return held


def limits_of(rules: rules_table.Rules) -> Dict[str, float]:
    sized = {kind: rules.limit(kind) for kind in py_measure.LIMIT_KINDS}
    return {**sized, **{kind: 0.0 for kind in py_measure.ZERO_LIMITS}}


def stdout_of(setting: str, done: tool_process.Captured) -> str:
    """A registry command's stdout; ValueError when it failed: could not measure, never an empty answer taken for none."""
    if done.code != 0:
        raise ValueError(f"`{setting}` command failed (status {done.code}): not measured")
    return done.stdout


def commands_for(registry: config.Config, command: str) -> List[Tuple[str, str]]:
    """The registry commands this run reads, (setting, command) each: the extra rows' and, for `check`, the strict files'. A setting
    left empty runs `true`, which prints nothing."""
    strict = registry.setting("python-strict-files") if command == "check" else ""
    return [("python-extra-rows", registry.setting("python-extra-rows") or "true"), ("python-strict-files", strict or "true")]


def command_outputs(runner_of: Callable[[], tool_process.Runner], checkout: Checkout, commands: List[Tuple[str, str]]) -> List[str]:
    """Each command's stdout, run by `sh -c` from the checkout's root (stderr this process's)."""
    return [stdout_of(setting, runner_of().capture(tool_process.Command(["sh", "-c", text], tool_process.environment(),
                                                                         cwd=checkout.files.base, stderr_through=True)))
            for setting, text in commands]


def extra_rows_of(text: str) -> List[Tuple[str, str, float]]:
    """The rows of the extra-rows command's output (its `limit` lines left to the gate's own)."""
    return [(kind, key, value) for (kind, key), value in baseline_ratchet.parse(text).items() if kind != "limit"]


def lines_of(text: str) -> FrozenSet[str]:
    return frozenset(line.strip() for line in text.splitlines() if line.strip())


def measure_sources(git: tool_git.Git, checkout: Checkout) -> Tuple[Dict[str, str], List[Tuple[str, str, float]]]:
    """The held sources and every row of them; ValueError when one does not parse."""
    sources = py_sources.read(git, checkout.registry)
    rows, unparsed = py_measure.measure(sources, checkout.registry.setting("python-library"))
    py_measure.refuse_unparsed(unparsed)
    return sources, rows


def kept_rows(rows: List[Tuple[str, str, float]], rules: rules_table.Rules, families: bool, extra_text: str) -> List[Tuple[str, str, float]]:
    """The rows past a limit and, with families, their limits and the extra rows."""
    kept = py_measure.over_limit(rows, limits_of(rules))
    return kept + js_quality.family_limits(rules) + extra_rows_of(extra_text) if families else kept


def ratchet_of_gate(git: tool_git.Git, checkout: Checkout, command: str, ranges: List[str],
                    runner_of: Callable[[], tool_process.Runner] = tool_process.SubprocessRunner) -> int:
    registry = checkout.registry
    sources, rows = measure_sources(git, checkout)
    extra_text, strict_text = command_outputs(runner_of, checkout, commands_for(registry, command))
    rules = rules_table.load(checkout.files, registry.setting("design-rules"))
    spec = spec_for(registry, bool(registry.setting("python-extra-rows")), lines_of(strict_text))
    return gate_run.judge(spec, kept_rows(rows, rules, bool(registry.setting("python-extra-rows")), extra_text),
                          {gate_run.SCANNED: len(sources)}, command, ranges, checkout)


def report_lines(rows: Sequence[Tuple[str, str, float]], limits: Dict[str, float]) -> List[str]:
    """Each kind's worst rows past its limit, as markdown (`- key: value`; `none past it` for a kind with none)."""
    lines = ["# Python quality report", ""]
    for kind, limit in limits.items():
        worst = sorted((r for r in rows if r[0] == kind and r[2] > limit), key=lambda r: -r[2])[:REPORT_ROWS]
        lines += [f"## {kind} (limit {baseline_ratchet.show(limit)})", ""]
        lines += [f"- `{key}`: {baseline_ratchet.show(value)}" for _, key, value in worst] or ["- none past it"]
        lines.append("")
    return lines


def report_of_gate(git: tool_git.Git, checkout: Checkout, _args: object) -> int:
    _, rows = measure_sources(git, checkout)
    rules = rules_table.load(checkout.files, checkout.registry.setting("design-rules"))
    print("\n".join(report_lines(rows, limits_of(rules))))
    return 0


def main(argv: List[str]) -> int:
    if argv[:1] == ["report"]:
        return gate_run.run_in("py quality", gate_run.arguments(__doc__, argv, ("report",), False), report_of_gate)
    return gate_run.main("py quality", __doc__, ratchet_of_gate, argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
