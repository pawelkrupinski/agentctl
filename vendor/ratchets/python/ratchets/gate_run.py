"""RUNNING ONE RATCHET over measured rows: the rows written beside a `scanned` row (how many sources the measure read: the
vacuity floor's evidence) into a scratch file, and the baseline engine run over it."""
from __future__ import annotations

import argparse
import os
import sys
from typing import Callable, List, Mapping, Optional, Tuple

from ratchets import baseline_ratchet
from ratchets import config
from ratchets import measured_rows
from ratchets import tool_git
from ratchets import tool_process
from ratchets.checkout import Checkout
from ratchets.seams.tool_files import Files

SCANNED = "python-files"
Row = Tuple[str, str, float]


def current_text(rows: List[Row], scanned: Mapping[str, int]) -> str:
    """The rows, then a `scanned` row for each name the measure counted (`python-files`, ...)."""
    return "".join(f"{k}\t{key}\t{baseline_ratchet.show(v)}\n" for k, key, v in rows + [("scanned", name, n) for name, n in scanned.items()])


def judge(spec: baseline_ratchet.Spec, rows: List[Row], scanned: Mapping[str, int], command: str, ranges: List[str], checkout: Checkout) -> int:
    """`check` or `update` of the spec over the measured rows: the engine's exit code (0 holds, 1 violation, 2 could not measure)."""
    with checkout.files.scratch("ratchet-") as scratch:
        current = os.path.join(scratch, "current.tsv")
        checkout.files.write_text(current, current_text(rows, scanned))
        return baseline_ratchet.run(spec, command, current, ranges, checkout)


def arguments(doc: Optional[str], argv: List[str], commands: Tuple[str, ...], languages: bool, paths: bool = False,
              rows_out: bool = False) -> argparse.Namespace:
    """The command line every gate shares: `<command> [--root DIR] [--range A..B]...` (and `--languages A,B` for a gate that
    reads several, `--paths FILE` for one that may judge only the files a push changed, `--rows-out FILE` for one that
    writes the rows past a limit for a consumer's own exception-table check)."""
    parser = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=commands)
    parser.add_argument("--root", default=".")
    parser.add_argument("--range", action="append", default=[])
    if languages:
        parser.add_argument("--languages", default=None, help="the languages held (default: every one the registry enables)")
    if paths:
        parser.add_argument("--paths", default=None, help="a file listing paths (one a line): only these files are measured, the rest keep their rows")
    if rows_out:
        parser.add_argument("--rows-out", default=None, help="write every row past a limit (the excepted ones too) to this file")
    return parser.parse_args(argv)


def run_in(name: str, args: argparse.Namespace, ratchet: Callable[[tool_git.Git, Checkout, argparse.Namespace], int]) -> int:
    """The composition root: the checkout `--root` names, built once; exit 2 on an error."""
    root = os.path.abspath(args.root)
    os.chdir(root)
    try:
        files, git = Files.here(), tool_git.Git.here(root)
        environment = tool_process.environment()
        registry = config.load(files, root, environment)
        results = environment.get(measured_rows.ENVIRONMENT) or None
        return ratchet(git, Checkout(files, tool_git.SubprocessGitRepo(git), registry, results), args)
    except (OSError, ValueError, RuntimeError, tool_git.Failed) as e:
        print(f"{name}: {e}", file=sys.stderr)
        return 2


def main(name: str, doc: Optional[str], ratchet: Callable[[tool_git.Git, Checkout, str, List[str]], int], argv: List[str]) -> int:
    """The command line every gate shares: `check|update [--root DIR] [--range A..B]...`; exit 2 on an error."""
    return run_in(name, arguments(doc, argv, ("check", "update"), False), lambda git, checkout, args: ratchet(git, checkout, args.command, args.range))


def main_languages(name: str, doc: Optional[str], ratchet: Callable[[tool_git.Git, Checkout, argparse.Namespace], int], argv: List[str],
                   commands: Tuple[str, ...]) -> int:
    """A gate reading several languages: the same line with `--languages`; `ratchet` gets the parsed arguments."""
    return run_in(name, arguments(doc, argv, commands, True), ratchet)
