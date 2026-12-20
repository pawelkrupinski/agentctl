"""THE COMMAND LINE the exception tables' checks share (data_tables.py, coupling_exemptions.py): `<tool> check [--range A..B ...]`
and the tool's own options, run through its `check(files, args)`; exit 0 when the table holds, 1 when it does not, 2 on an
error (a file or git command failing)."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from typing import Callable, List, Mapping, Sequence, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
from ratchets.seams import tool_files  # noqa: E402
from ratchets import exemptions, tool_git


def main(name: str, doc: str, argv: Sequence[str], files: tool_files.Files,
         check: Callable[[tool_files.Files, argparse.Namespace], bool],
         options: Callable[[argparse.ArgumentParser], None] = lambda parser: None) -> int:
    """Parse `argv` (`check`, the tool's `options`, `--range`) and run `check` over `files` (the checkout's, handed in by the tool's entry point)."""
    parser = argparse.ArgumentParser(description=doc)
    parser.add_argument("command", choices=["check"])
    options(parser)
    parser.add_argument("--range", action="append", default=[])
    args = parser.parse_args(argv)
    try:
        return 0 if check(files, args) else 1
    except (OSError, ValueError, subprocess.CalledProcessError) as e:
        print(f"{name}: {e}", file=sys.stderr)
        return 2


Rows = Mapping[Tuple[str, str], float]


def measured_main(name: str, doc: str, argv: Sequence[str], files: tool_files.Files, path: str, title: str, hint: str,
                  problems: Callable[[str, Rows, Sequence[str]], List[str]], held: Callable[[str], str]) -> int:
    """`main` of a table's check judged against the measure's rows: `<tool> check --current <rows> [--range A..B ...]`. It reads
    the table at `path`, says each of `problems(text, rows, ranges)` under `title` and `hint`, or `held(text)`."""
    def check(files: tool_files.Files, args: argparse.Namespace) -> bool:
        text = files.read_text_or(path, "")
        found = problems(text, exemptions.measured_rows(files.read_text(args.current)), args.range)
        if found:
            print(title)
            print("\n".join(f"  - {p}" for p in found))
            print(f"  {hint}")
        else:
            print(held(text))
        return not found

    def option(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--current", required=True)

    return main(name, doc, argv, files, check, option)


def shape_problems(path: str, text: str, form: str, well_formed: Callable[[Sequence[str]], bool], columns: int = 4) -> List[str]:
    """What is wrong with a table's rows' SHAPE (the engine reads a row's date, why, kind and trailer): a row not of
    `columns` columns or whose columns `well_formed` refuses (said as `form`), a key of one kind declared twice."""
    out: List[str] = []
    seen: set[tuple[str, str]] = set()
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) != columns or not well_formed(cols):
            out.append(f"{path}:{n}: not `{form}`: {line!r}")
        elif (cols[0], cols[1]) in seen:
            out.append(f"{path}:{n}: {cols[1]} declared twice")
        seen.add((cols[0], cols[1]))
    return out


def rows_main(name: str, doc: str, argv: Sequence[str], files: tool_files.Files, repo: tool_git.GitRepo, table: exemptions.Table,
              title: str) -> int:
    """`main` of a table's check over its rows alone, its limits being a ratchet's to hold: `<tool> check [--languages L]
    [--range A..B ...]` (`--languages` taken as the design rules' checks take it: the table holds every language's rows alike).
    A row's date and specific why, its kind, and a row added or loosened under its kind's trailer (exemptions.refusals)."""
    def check(files: tool_files.Files, args: argparse.Namespace) -> bool:
        found = exemptions.refusals(table, files.read_text_or(table.path, ""), {}, args.range, lambda _: False, repo)
        for line in [f"{title} ({table.path}) refuse:"] * bool(found) + [f"  - {p}" for p in found]:
            print(line)
        return not found

    def languages(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--languages", default="")
    return main(name, doc, argv, files, check, languages)
