"""RUNNING ONE RATCHET over measured rows: the rows written beside a `scanned` row (how many sources the measure read: the
vacuity floor's evidence) into a scratch file, and the baseline engine run over it."""
from __future__ import annotations

import argparse
import os
import sys
from typing import Callable, List, Tuple

from ratchets import baseline_ratchet
from ratchets import config
from ratchets import tool_git
from ratchets import tool_process
from ratchets.checkout import Checkout
from ratchets.seams.tool_files import Files

SCANNED = "python-files"
Row = Tuple[str, str, float]


def current_text(rows: List[Row], scanned: int) -> str:
    return "".join(f"{k}\t{key}\t{baseline_ratchet.show(v)}\n" for k, key, v in rows + [("scanned", SCANNED, scanned)])


def judge(spec: baseline_ratchet.Spec, rows: List[Row], scanned: int, command: str, ranges: List[str], checkout: Checkout) -> int:
    """`check` or `update` of the spec over the measured rows: the engine's exit code (0 holds, 1 violation, 2 could not measure)."""
    with checkout.files.scratch("ratchet-") as scratch:
        current = os.path.join(scratch, "current.tsv")
        checkout.files.write_text(current, current_text(rows, scanned))
        return baseline_ratchet.run(spec, command, current, ranges, checkout)


def main(name: str, doc: str, ratchet: Callable[[tool_git.Git, Checkout, str, List[str]], int], argv: List[str]) -> int:
    """The command line every gate shares: `check|update [--root DIR] [--range A..B]...`; exit 2 on an error."""
    parser = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("check", "update"))
    parser.add_argument("--root", default=".")
    parser.add_argument("--range", action="append", default=[])
    args = parser.parse_args(argv)
    root = os.path.abspath(args.root)
    os.chdir(root)
    try:
        files, git = Files.here(), tool_git.Git.here(root)
        registry = config.load(files, root, tool_process.environment())
        return ratchet(git, Checkout(files, tool_git.SubprocessGitRepo(git), registry), args.command, args.range)
    except (OSError, ValueError, RuntimeError, tool_git.Failed) as e:
        print(f"{name}: {e}", file=sys.stderr)
        return 2
