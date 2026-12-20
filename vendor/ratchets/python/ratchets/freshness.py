"""MEASURED ROWS ARE FRESH: the rows the ratchets read were measured from the tree in front of them, not left in the
build directory by an earlier measurement of another tree (a rebase or an edit since).

    python3 -m ratchets.freshness check <measured file>...    (from the checkout's root; paths relative to it)

The ratchets only judge files; they never measure. In CI the measure writes them moments before, but on a laptop the build
directory keeps whatever the last measurement wrote. On 2026-11-22 a ratchet judged rows written BEFORE a rebase: the
committed (correct) row read as "stale-high", was lowered, and CI went red on baseline drift -- it looked like a
nondeterministic measurement, which it was not.

A measured file is STALE when any measurement input changed after it was written (modification time): a tracked or
untracked, not ignored, file the registry names as an input (`fresh-input suffix|prefix|path <value>` rows of
ratchets.tsv: the sources, the build definition, the hand-written tables the measure reads), or the directory holding one
(a file added, removed or renamed there). Not inputs: the derived baselines (`--update` writes them AFTER measuring).

Exit 0 every file is fresh; 2 could not judge (a file missing, stale, no input rows in the registry, or no input found:
the ratchets' verdict would be another tree's, so it is no verdict). Never 1: stale rows are not a ratchet violation."""
from __future__ import annotations

import os
import sys
from typing import List, Mapping, Optional, Sequence, Tuple

from ratchets import config, tool_git, tool_process
from ratchets.seams.tool_files import Files

FIX = "measure this tree first, then judge it"


def is_input(path: str, inputs: Mapping[str, Tuple[str, ...]]) -> bool:
    return (path.endswith(inputs.get("suffix", ())) or path.startswith(inputs.get("prefix", ()))
            or path in inputs.get("path", ()))


def inputs(files: Files, git: tool_git.Git, rules: Mapping[str, Tuple[str, ...]]) -> Tuple[List[str], List[str]]:
    """(the input files, the directories holding them) of the checkout `git` and `files` look at."""
    listed = git.text("ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    found = sorted({p for p in listed if p and is_input(p, rules) and files.is_file(p)})
    directories = sorted({os.path.dirname(p) for p in found} - {""})
    return found, directories


def newest(files: Files, paths: Sequence[str]) -> Optional[Tuple[float, str]]:
    """(mtime in seconds, path) of the most recently modified of `paths`, or None for none."""
    return max(((files.mtime(p), p) for p in paths), default=None)


def stale(files: Files, measured: Sequence[str], last: Tuple[float, str]) -> List[str]:
    """A sentence for each measured file older than the newest input `last`."""
    out: List[str] = []
    for m in measured:
        written = files.mtime(m)
        if written < last[0]:
            out.append(f"measured rows: {m} is STALE: {last[1]} changed {last[0] - written:.1f} s after it was"
                       " measured, so its rows are another tree's")
    return out


def check(files: Files, git: tool_git.Git, measured: Sequence[str], rules: Mapping[str, Tuple[str, ...]]) -> int:
    if not any(rules.values()):
        print("measured rows: the registry names no measurement input (`fresh-input` rows), so freshness was not judged")
        return 2
    missing = [m for m in measured if not files.is_file(m)]
    if missing:
        print(f"measured rows: {', '.join(missing)} not found, so nothing was measured to judge; {FIX}")
        return 2
    try:
        found, directories = inputs(files, git, rules)
    except (OSError, tool_git.Failed) as e:
        print(f"measured rows: could not list the measurement's inputs ({e})")
        return 2
    last = newest(files, found + directories)
    if last is None:
        print("measured rows: no measurement input found in the checkout, so freshness was not judged")
        return 2
    late = stale(files, measured, last)
    if late:
        print("\n".join(late))
        print(f"measured rows: no ratchet judged stale rows; {FIX}")
        return 2
    print(f"measured rows: {len(measured)} files fresh against {len(found)} inputs in {len(directories)} directories")
    return 0


def main(argv: Sequence[str]) -> int:
    if len(argv) < 2 or argv[0] != "check":
        print("usage: python3 -m ratchets.freshness check <measured file>...", file=sys.stderr)
        return 2
    root = os.getcwd()
    files, git = Files.here(), tool_git.Git.here(root)
    try:
        rules = config.load(files, root, tool_process.environment()).fresh_inputs
    except (OSError, ValueError) as e:
        print(f"measured rows: could not read the registry: {e}")
        return 2
    return check(files, git, argv[1:], rules)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
