"""A ROW IS FROZEN OR EXEMPTED, NEVER BOTH (Paweł, 2026-12-21: "disallow frozen that's also excluded ... can be one or the other").

A baseline holds debt that only falls; an exception table holds a key accepted on purpose, with a reason. A key (`kind key`)
in both is two answers to one question, so every gate that reads a baseline and an exception table refuses it, per key:

  <baseline> and <table> both hold <kind> <key>: a row is frozen (debt that only falls) or exempted (accepted with a reason),
  not both -- delete one

The gates call `refusals` (baseline_ratchet.check, design_check, jvm_gate); `python3 -m ratchets.overlap list|check` lists or
refuses every overlap of a checkout, the registry's own pairs and any `--pair BASELINE=TABLE` a consumer adds (a coupling
baseline and its exemptions table, which no library gate reads):

  python3 -m ratchets.overlap list|check [--root DIR] [--pair BASELINE=TABLE]...    exit 0 none (or list), 1 overlap, 2 unreadable

It says how many of the named pairs it read (both files present) and how many rows: a `--pair` file that is missing, or no row read
from any pair, is exit 2 (could not measure), never a pass.

A table's rows are `kind<TAB>key<TAB>...` (the one exception model, or the older coupling shape): only the first two cells are read."""
from __future__ import annotations

import argparse
import sys
from typing import List, Sequence, Set, Tuple

from ratchets import config
from ratchets import gate_run
from ratchets import quality_languages
from ratchets.checkout import Checkout
from ratchets.seams.tool_files import Files
from ratchets import table_text

Key = Tuple[str, str]
NOT_ROWS = ("limit", "floor", "scanned")  # a baseline's limit and vacuity rows name a kind, never a held key
REGISTRY_PAIRS = (  # (baseline setting, exception-table setting): every pair of settings a library gate reads together
    ("design-baseline", "design-exemptions"),
    ("quality-baseline", "quality-exceptions"),
    ("shell-baseline", "shell-exceptions"),
    ("jvm-quality-baseline", "jvm-quality-exceptions"),
    ("jvm-quality-baseline", "suppress-warnings-exceptions"),
    ("jvm-coupling-baseline", "jvm-coupling-exceptions"),
)


def keys_of(text: str) -> Set[Key]:
    """The `(kind, key)` of every row of a baseline or an exception table (`#` and blank lines skipped, limit/floor/scanned rows no key)."""
    cells = table_text.data_cells(text)
    return {(row[0], row[1]) for row in cells if len(row) > 1 and row[0] not in NOT_ROWS}


def sentence(baseline: str, table: str, kind: str, key: str) -> str:
    return (f"{baseline} and {table} both hold {kind} {key}: a row is frozen (debt that only falls) or exempted"
            " (accepted with a reason), not both -- delete one")


def refusals(baseline: str, baseline_text: str, table: str, table_text: str) -> List[str]:
    """One sentence per key both texts hold (sorted by kind, key)."""
    return [sentence(baseline, table, kind, key) for kind, key in sorted(keys_of(baseline_text) & keys_of(table_text))]


def refusals_of_files(files: Files, baseline: str, table: str) -> List[str]:
    """`refusals` of two checked-in files; none when either is not named or absent."""
    if not baseline or not table:
        return []
    return refusals(baseline, files.read_text_or(baseline, ""), table, files.read_text_or(table, ""))


def registry_pairs(registry: config.Config) -> List[Tuple[str, str]]:
    """The (baseline, table) paths the registry names together, a pair with either unset left out."""
    named = [(registry.setting(b), registry.setting(t)) for b, t in REGISTRY_PAIRS]
    quality = [(row.baseline, registry.setting("quality-exceptions")) for row in quality_languages.enabled(registry).values()]
    return [pair for pair in named + quality if pair[0] and pair[1]]


def parse_pair(text: str) -> Tuple[str, str]:
    baseline, sep, table = text.partition("=")
    if not sep or not baseline or not table:
        raise ValueError(f"--pair {text!r} is not BASELINE=TABLE")
    return baseline, table


def judge(files: Files, pairs: Sequence[Tuple[str, str]]) -> List[str]:
    return [line for baseline, table in dict.fromkeys(pairs) for line in refusals_of_files(files, baseline, table)]


def coverage(files: Files, pairs: Sequence[Tuple[str, str]]) -> Tuple[int, int]:
    """(the pairs whose two files are both present, the rows of those files): what the check actually read."""
    present = [pair for pair in dict.fromkeys(pairs) if files.is_file(pair[0]) and files.is_file(pair[1])]
    rows = sum(len(keys_of(files.read_text_or(path, ""))) for pair in present for path in pair)
    return len(present), rows


def judged(checkout: Checkout, args: argparse.Namespace) -> int:
    named = [parse_pair(p) for p in args.pair]
    pairs = list(dict.fromkeys(registry_pairs(checkout.registry) + named))
    if not pairs:
        raise ValueError("no baseline/table pair to read: the registry names none and no --pair was given")
    refuse_missing(checkout.files, named)
    found = judge(checkout.files, pairs)
    if found:
        print("\n".join(found))
    if not said_coverage(checkout.files, pairs, len(found)):
        return 2
    return 1 if found and args.command == "check" else 0


def refuse_missing(files: Files, named: Sequence[Tuple[str, str]]) -> None:
    """ValueError (exit 2) when a `--pair` names a file that is not there: the consumer said it exists."""
    missing = sorted({path for pair in named for path in pair if not files.is_file(path)})
    if missing:
        raise ValueError(f"--pair names a file that is not there: {', '.join(missing)}")


def said_coverage(files: Files, pairs: Sequence[Tuple[str, str]], found: int) -> bool:
    """Says what was read; False (not measured) when no row was read from any pair."""
    read, rows = coverage(files, pairs)
    print(f"overlap: {found} keys held both frozen and exempted, {read} of {len(pairs)} named baseline/table pairs read ({rows} rows)")
    if rows == 0:
        print("overlap: no row read from any pair (every table missing or empty): not measured", file=sys.stderr)
    return rows > 0


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("list", "check"))
    parser.add_argument("--root", default=".")
    parser.add_argument("--pair", action="append", default=[], help="BASELINE=TABLE, besides the registry's own pairs")
    return gate_run.run_in("overlap", parser.parse_args(argv), lambda git, checkout, args: judged(checkout, args))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
