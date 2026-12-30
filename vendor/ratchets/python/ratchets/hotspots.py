"""THE HOTSPOT REPORT (a report, never a gate): where the production code is both complex and changing, from git history and a
measure's per-source numbers.

    python3 -m ratchets.hotspots --files <files.tsv> [--since "90 days ago"] [--rev HEAD] [--top 15] [--pairs 10]
                                 [--min-shared 5] [--max-commit-files 40] [--min-sources 1] [--pathspec <git pathspec>]...
                                 [--root .]

<files.tsv> is `path<TAB>lines<TAB>cognitive` per production source (what the Scala quality measure's `--files` writes); the
caller measures it, this module only reads it. History is read from the repository at --root. --pathspec (repeatable) limits
`git log` to the places production sources live (none = the whole tree); a changed path that is not a row of <files.tsv> is
never counted.

  HOTSPOTS         each source of <files.tsv>, ranked by RELATIVE CHURN x COGNITIVE COMPLEXITY: its lines added + deleted
                   since --since (non-merge commits reachable from --rev) over its lines today, times its cognitive complexity.
  CHANGE COUPLING  pairs of sources in different directories changed together in at least --min-shared commits, with their
                   co-change degree: shared commits over the mean of the two's commits. A commit touching more than
                   --max-commit-files sources (a sweep, a rename) is left out.

Churn is per path (--no-renames): a source renamed inside the window counts only its commits since the rename.

EXIT 0 the markdown report on stdout; 2 could not measure (<files.tsv> unreadable, malformed or holding fewer than
--min-sources sources, git failed, or no commit in the window changed a source: a shallow clone ranks nothing), with the reason."""
from __future__ import annotations

import argparse
import os
import sys
from collections import Counter
from itertools import combinations
from typing import Dict, List, Optional, Sequence, Tuple

from ratchets import tool_git
from ratchets.seams.tool_files import Files as DiskFiles

Files = Dict[str, Tuple[int, int]]  # path -> (lines, cognitive)
Commit = Dict[str, int]  # path -> lines added + deleted


def read_files(text: str, name: str, min_sources: int) -> Files:
    """The rows of a files.tsv; ValueError for a malformed row or fewer than `min_sources` rows (the measure looked in the wrong place)."""
    out: Files = {}
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) != 3 or not cols[1].isdigit() or not cols[2].isdigit():
            raise ValueError(f"{name}:{number}: not path<TAB>lines<TAB>cognitive: {line.rstrip()}")
        out[cols[0]] = (int(cols[1]), int(cols[2]))
    if len(out) < min_sources:
        raise ValueError(f"{name} holds {len(out)} sources, fewer than {min_sources}: the measure looked in the wrong place")
    return out


def commits_of(log: str, files: Files) -> List[Commit]:
    """`git log --format=%x00 --numstat`'s commits: each one's rows of `files` and the lines added + deleted in each."""
    commits: List[Commit] = []
    for entry in log.split("\x00"):
        changed: Commit = {}
        for line in entry.splitlines():
            cols = line.split("\t")
            if len(cols) == 3 and cols[2] in files and cols[0].isdigit() and cols[1].isdigit():
                changed[cols[2]] = changed.get(cols[2], 0) + int(cols[0]) + int(cols[1])
        if changed:
            commits.append(changed)
    return commits


def hotspots(files: Files, commits: Sequence[Commit]) -> List[Tuple[str, float, int, int, int]]:
    """(path, score, churn, lines, cognitive), highest score first."""
    churn: Counter[str] = Counter()
    for changed in commits:
        churn.update(changed)
    rows = [(path, churn[path] / lines * cognitive, churn[path], lines, cognitive)
            for path, (lines, cognitive) in files.items() if churn[path] and lines]
    return sorted(rows, key=lambda r: (-r[1], r[0]))


def directory_of(path: str) -> str:
    return path.rsplit("/", 1)[0] if "/" in path else ""


def coupling(commits: Sequence[Commit], min_shared: int, max_files: int) -> List[Tuple[str, str, int, float]]:
    """(a, b, shared commits, degree %) for pairs in different directories, most shared first."""
    revisions: Counter[str] = Counter()
    shared: Counter[Tuple[str, str]] = Counter()
    for changed in commits:
        if len(changed) > max_files:
            continue
        revisions.update(changed.keys())
        for a, b in combinations(sorted(changed), 2):
            if directory_of(a) != directory_of(b):
                shared[(a, b)] += 1
    rows = [(a, b, n, 100.0 * n / ((revisions[a] + revisions[b]) / 2)) for (a, b), n in shared.items() if n >= min_shared]
    return sorted(rows, key=lambda r: (-r[2], -r[3], r[0], r[1]))


def report(files: Files, commits: Sequence[Commit], since: str, top: int, pairs: int, min_shared: int, max_files: int) -> List[str]:
    out = [f"## Hotspots (since {since}: {len(commits)} commits, {len(files)} sources)", "",
           "Relative churn (lines added + deleted / lines today) x the source's summed cognitive complexity.", "",
           "| # | source | score | churn | lines | cognitive |", "|---|---|---:|---:|---:|---:|"]
    for n, (path, score, churn, lines, cognitive) in enumerate(hotspots(files, commits)[:top], 1):
        out.append(f"| {n} | `{path}` | {score:.0f} | {churn} | {lines} | {cognitive} |")
    out += ["", f"## Change coupling (different directories, >= {min_shared} shared commits; commits of over "
            f"{max_files} sources left out)", "",
            "| # | source | source | shared commits | co-change |", "|---|---|---|---:|---:|"]
    found = coupling(commits, min_shared, max_files)
    for n, (a, b, count, degree) in enumerate(found[:pairs], 1):
        out.append(f"| {n} | `{a}` | `{b}` | {count} | {degree:.0f}% |")
    if not found:
        out.append(f"| - | no pair shares {min_shared} commits | | | |")
    return out


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--files", required=True)
    parser.add_argument("--root", default=".")
    parser.add_argument("--since", default="90 days ago")
    parser.add_argument("--rev", default="HEAD")
    parser.add_argument("--top", type=int, default=15)
    parser.add_argument("--pairs", type=int, default=10)
    parser.add_argument("--min-shared", type=int, default=5)
    parser.add_argument("--max-commit-files", type=int, default=40)
    parser.add_argument("--min-sources", type=int, default=1)
    parser.add_argument("--pathspec", action="append", default=[])
    args = parser.parse_args(argv)
    try:
        files = read_files(DiskFiles.here().read_text(os.path.abspath(args.files)), args.files, args.min_sources)
        pathspec = ["--", *args.pathspec] if args.pathspec else []
        log = tool_git.Git.here(os.path.abspath(args.root)).text(
            "log", args.rev, f"--since={args.since}", "--no-merges", "--no-renames", "--format=%x00", "--numstat", *pathspec)
        commits = commits_of(log, files)
        if not commits:
            raise ValueError(f"no commit since {args.since!r} reachable from {args.rev} changed a source of {args.files} "
                             "(a shallow clone? fetch the history)")
    except (OSError, ValueError, tool_git.Failed) as e:
        print(f"hotspots: could not measure: {e}", file=sys.stderr)
        return 2
    print("\n".join(report(files, commits, args.since, args.top, args.pairs, args.min_shared, args.max_commit_files)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
