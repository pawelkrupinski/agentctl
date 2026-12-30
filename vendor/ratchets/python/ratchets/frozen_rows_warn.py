"""FIX FROZEN CODE IN THE AREA YOU TOUCH, as a warning: for a pushed range, every frozen baseline row whose source file the range
changed and whose value did not fall. It never refuses: exit 0 whatever it finds, so the author and the report can say "fixed it"
or "left it, because ...".

    python3 -m ratchets.frozen_rows_warn --baseline [LABEL=]<glob> [--baseline ...] [--range A..B]... [--root .]
        [--exclude <file name>]... [--exclude-kind <kind>]... [--any-number] [--min-rows 1] [--advice <text>]
        [--unreadable-exit 2]

--range is repeatable: the first range's base to the last range's head; none = nothing to say (exit 0, silent).

--baseline names where the frozen rows live: a glob over the repository's tracked paths at the base and at the head
(`quality/baselines/*.tsv`; `*` also crosses `/`), or a plain path, each optionally `LABEL=` first. A baseline is
`kind<TAB>key<TAB>value` rows; `#` and blank lines, rows of any other width and `limit` rows are no frozen rows, and a value
must be a whole number unless --any-number. --exclude skips a baseline by file name (a table of exceptions holds exceptions, not
frozen rows), --exclude-kind a kind. A metric prints as `<label> <kind>`, the label being the baseline's file name, or LABEL
where given (an empty `=<glob>` prints the bare kind).

A row's source files are the paths its key names: `<path>`, `<path>:<member>`, `<path>|<path>`; a package or class key names no
file. A row counts when it is in both the base's and the head's baselines at the same or a higher value and a source file of it
is in the range's diff.

--min-rows is the vacuity floor: fewer frozen rows at the base than that (a glob that matched nothing, a wrong checkout) is
"could not check", not "all clear". --advice replaces the parenthesised advice of the first line.

EXIT 0 checked (a warning on stderr when some row did not fall) or no range; --unreadable-exit (default 2) the range or its
baselines could not be read, or fewer than --min-rows frozen rows at the base: nothing was checked, with the reason."""
from __future__ import annotations

import argparse
import fnmatch
import re
import sys
from typing import Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

from ratchets import table_text, tool_git

SHOWN_FILES = 15
DEFAULT_ADVICE = "fix them and record the fall in the baseline, or say in the report why not"
Rows = Dict[Tuple[str, str, str], float]  # (label, kind, key) -> value


class Held(NamedTuple):
    path: str
    metric: str  # `<label> <kind>`, or the kind alone for an empty label
    key: str


class Baseline(NamedTuple):
    label: Optional[str]  # None: the file's own name
    pattern: str


def sources_of(key: str) -> List[str]:
    """The files a row's key names: `<path>`, `<path>:<member>`, `<path>|<path>` (a package or class key names none)."""
    return key.partition(":")[0].split("|")


def parse_baseline(spec: str) -> Baseline:
    label, equals, pattern = spec.partition("=")
    return Baseline(label, pattern) if equals else Baseline(None, spec)


def frozen_rows(label: str, text: str, whole: bool, skipped_kinds: Sequence[str]) -> Rows:
    """The `kind key value` rows of one baseline text that are frozen rows: a numeric value (a whole number when `whole`), not a
    `limit` row, not of a skipped kind."""
    number = r"\d+" if whole else r"\d+(?:\.\d+)?"
    return {(label, cells[0], cells[1]): float(cells[2]) for cells in table_text.data_cells(text)
            if len(cells) == 3 and cells[0] != "limit" and cells[0] not in skipped_kinds and re.fullmatch(number, cells[2])}


def not_fallen(before: Rows, after: Rows, touched: Set[str]) -> List[Held]:
    """The rows present in `before` and `after` whose value did not fall (the same or a rise), once per source file of the
    row that `touched` holds."""
    return sorted(Held(path, f"{label} {kind}".strip(), key) for (label, kind, key), value in after.items()
                  if (label, kind, key) in before and value >= before[(label, kind, key)]
                  for path in sources_of(key) if path in touched)


def report(held: Sequence[Held], advice: str = DEFAULT_ADVICE) -> str:
    if not held:
        return ""
    per_file: Dict[str, Dict[str, int]] = {}
    for h in held:
        counts = per_file.setdefault(h.path, {})
        counts[h.metric] = counts.get(h.metric, 0) + 1
    lines = [f"WARN frozen-rows: {len(held)} frozen ratchet row(s) in {len(per_file)} file(s) this push touches did not fall ({advice}):"]
    for path, counts in list(per_file.items())[:SHOWN_FILES]:
        lines.append(f"  {path}: " + ", ".join(f"{metric} x{n}" for metric, n in sorted(counts.items())))
    if len(per_file) > SHOWN_FILES:
        lines.append(f"  ... and {len(per_file) - SHOWN_FILES} more file(s)")
    return "\n".join(lines)


def paths_matching(git: tool_git.Git, ref: str, pattern: str) -> List[str]:
    """The tracked paths at `ref` that `pattern` (a path or an fnmatch glob over the whole path) names."""
    prefix = pattern.split("*", 1)[0].split("?", 1)[0].split("[", 1)[0].rpartition("/")[0]
    names = git.text("ls-tree", "-r", "--name-only", "-z", ref, *(["--", prefix] if prefix else [])).split("\0")
    return sorted(n for n in names if n and fnmatch.fnmatchcase(n, pattern))


def rows_at(git: tool_git.Git, ref: str, baselines: Sequence[Baseline], excluded: Sequence[str], whole: bool,
            skipped_kinds: Sequence[str]) -> Rows:
    """Every frozen row of every baseline at `ref`."""
    rows: Rows = {}
    for baseline in baselines:
        for path in paths_matching(git, ref, baseline.pattern):
            name = path.rpartition("/")[2]
            if name not in excluded:
                rows.update(frozen_rows(name if baseline.label is None else baseline.label, git.text("show", f"{ref}:{path}"), whole, skipped_kinds))
    return rows


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--range", action="append", default=[])
    parser.add_argument("--baseline", action="append", default=[], required=True)
    parser.add_argument("--root", default=".")
    parser.add_argument("--exclude", action="append", default=[])
    parser.add_argument("--exclude-kind", action="append", default=[])
    parser.add_argument("--any-number", action="store_true")
    parser.add_argument("--min-rows", type=int, default=1)
    parser.add_argument("--advice", default=DEFAULT_ADVICE)
    parser.add_argument("--unreadable-exit", type=int, default=2)
    args = parser.parse_args(argv)
    if not args.range:
        return 0
    base, head = args.range[0].partition("..")[0], args.range[-1].rpartition("..")[2] or "HEAD"
    git = tool_git.Git.here(args.root)
    baselines = [parse_baseline(spec) for spec in args.baseline]
    try:
        touched = set(git.text("diff", "--name-only", "-z", base, head).split("\0")) - {""}
        read = lambda ref: rows_at(git, ref, baselines, args.exclude, not args.any_number, args.exclude_kind)  # noqa: E731
        before, after = read(base), read(head)
        if len(before) < args.min_rows:
            raise ValueError(f"{len(before)} frozen row(s) at {base}, fewer than {args.min_rows}: the baselines were not found")
    except (ValueError, tool_git.Failed) as error:
        print(f"frozen-rows: could not check {base}..{head} ({error}); nothing was checked", file=sys.stderr)
        return args.unreadable_exit
    text = report(not_fallen(before, after, touched), args.advice)
    if text:
        print(text, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
