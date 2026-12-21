"""THE JVM GATE: the rows the library's JVM measures wrote over the repository's own Scala (`sbt measureSelf`, jvm/build.sbt: the quality
rows of ratchets.quality.QualityReport, the coupling rows of ratchets.bytecode.CouplingReport) held to the registry's frozen baselines.
The measures are the JVM side's, the judgement is the engine baseline_ratchet.py's, the same as every other gate: a key past its kind's
limit is frozen at today's value in `jvm-quality-baseline` / `jvm-coupling-baseline` and only falls; a new key past a limit, a frozen
one rising, a limit raised is refused, whatever a commit says (no trailer admits a JVM row); a fall is recorded by `update`.

  jvm-quality-rows / jvm-coupling-rows         the rows files the sbt task wrote (defaults target/self/quality-rows.tsv, coupling-rows.tsv)
  jvm-quality-exceptions                       the quality rows' exception table (a `table` row; dated rows `kind key added why limit`,
                                               each key kept on purpose at its limit, never in the baseline; none by default)
  jvm-quality-baseline / jvm-coupling-baseline  the frozen rows (defaults quality/baselines/jvm-quality.tsv, jvm-coupling.tsv)

A measure that did not run is exit 2, never a pass: a rows file that is missing or empty says to run `sbt measureSelf` first, and a
baseline's `floor` rows (`floor<TAB><baseline>:sources<TAB>N`) refuse a measure that read fewer sources than they name.

  python3 -m ratchets.jvm_gate check|update [--root DIR] [--range A..B]...    exit 0 holds, 1 violation, 2 could not measure"""
from __future__ import annotations

import os
import sys
from typing import Callable, List, Tuple

from ratchets import baseline_ratchet
from ratchets import config
from ratchets import gate_run
from ratchets import tool_git
from ratchets.checkout import Checkout

NOT_KINDS = ("limit", "scanned")
LIMIT_ROWS = {"ce": "new-package-ce"}  # a kind held to a `limit` row of another name (results.py's table: the coupling measure's)
# the coupling kinds that only appear once something is past a limit: each has its limit row from the first run, or a first violation would be a missing limit
COUPLING_KINDS = ("module-edge", "cycle-edge", "layer-violation", "rank-violation", "distance", "fanout", "logic-fanout", "datafanout", "databag",
                  "collaborator-distance", "ce")
# kinds the coupling ratchet derives itself, written by no measure: not judged here
DERIVED = ("distance-cap",)
HINT = "fix the code the row names (`sbt measureSelf` writes target/self/quality-report.md and coupling-report.md); no trailer admits a JVM row"
MEASURES = (("quality", "JVM QUALITY"), ("coupling", "JVM COUPLING"))


def header(title: str, rows_setting: str) -> str:
    return (f"# THE {title} BASELINE (python3 -m ratchets.jvm_gate update writes it from the rows `sbt measureSelf` wrote to `{rows_setting}`; the\n"
            f"# `ratchets` CI job holds every push to it). Every key past its kind's limit, frozen at today's value; a row only falls.\n"
            f"#   limit <kind> <value>   a key without a row stays at or below it (a limit is never raised)\n"
            f"#   scanned <name> <n>     how many sources the measure read (its vacuity floor)\n")


def kinds_of(text: str) -> Tuple[str, ...]:
    """Every kind the measure holds, a row or only a limit: the limits and the scanned counts are no kind, and no trailer admits a rise of one."""
    cells = [line.split("\t") for line in text.splitlines() if line.strip() and not line.startswith("#")]
    found = {row[1] if row[0] == "limit" and len(row) > 1 else row[0] for row in cells}
    return tuple(sorted(found.difference(NOT_KINDS)))


def is_coupling(text: str) -> bool:
    """Whether the rows are the coupling measure's: it names the limit its `ce` rows are held to."""
    return any(line.startswith("limit\tnew-package-ce\t") for line in text.splitlines())


def with_limits(text: str) -> str:
    """The rows with a `limit` row for every kind a measure wrote without one (a coupling kind is held at 0: no key past it),
    a kind with another limit's name taking that value."""
    rows = baseline_ratchet.parse_rows(text, float)
    wanted = set(kinds_of(text)).union(COUPLING_KINDS if is_coupling(text) else ())
    missing = sorted(kind for kind in wanted if ("limit", kind) not in rows and kind not in DERIVED)
    added = [f"limit\t{kind}\t{baseline_ratchet.show(rows.get(('limit', LIMIT_ROWS.get(kind, "")), 0.0))}\n" for kind in missing]
    return text + "".join(added)


def spec_for(registry: config.Config, name: str, title: str, kinds: Tuple[str, ...]) -> baseline_ratchet.Spec:
    exceptions = registry.setting("jvm-quality-exceptions") if name == "quality" else ""  # the coupling rows keep their own exemptions table
    return baseline_ratchet.Spec(
        title=title, tool=f"jvm {name}", baseline=registry.setting(f"jvm-{name}-baseline"), header=header(title, registry.setting(f"jvm-{name}-rows")),
        hint=HINT, update_command="python3 -m ratchets.jvm_gate update", held_rows="keys past a limit", trailers={}, held=lambda _: True,
        unadmitted=kinds, records_every_row=tuple(LIMIT_ROWS),
        exceptions=exceptions)


def rows_text(checkout: Checkout, path: str) -> str:
    """The measure's rows; ValueError (exit 2) when the file is missing or holds none: the measure did not run."""
    text = checkout.files.read_text_or(path, "")
    if not text.strip():
        raise ValueError(f"{path} is missing or empty: run `sbt measureSelf` (jvm/) first, the measure did not run")
    return text


def judge_measure(checkout: Checkout, name: str, title: str, command: str, ranges: List[str]) -> int:
    registry = checkout.registry
    path = registry.setting(f"jvm-{name}-rows")
    text = rows_text(checkout, path)
    judged = with_limits(text)
    spec = spec_for(registry, name, title, kinds_of(judged))
    with checkout.files.scratch("jvm-gate-") as scratch:
        current = os.path.join(scratch, "current.tsv")
        checkout.files.write_text(current, judged)
        return baseline_ratchet.run(spec, command, current, ranges, checkout)


def ratchet_of_gate(git: tool_git.Git, checkout: Checkout, command: str, ranges: List[str]) -> int:
    status = 0
    for name, title in MEASURES:
        try:
            code = judge_measure(checkout, name, title, command, ranges)
        except ValueError as e:
            print(f"jvm {name}: {e}", file=sys.stderr)
            code = 2
        status = max(status, code)
    return status


def main(argv: List[str]) -> int:
    judge: Callable[[tool_git.Git, Checkout, str, List[str]], int] = ratchet_of_gate
    return gate_run.main("jvm gate", __doc__, judge, argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
