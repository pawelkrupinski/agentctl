"""THE FAMILIES OF A CHECKOUT'S PYTHON, measured (family_python.py's extractor, families.py's measure, family_rows.py's words):

    python3 -m ratchets.family_python_run [--root DIR] [--floor N] [--rows OUT] [--top N]
    python3 -m ratchets.family_python_run --merge <quality rows> --out <judged rows> [...]

Every tracked Python file (a `.py`, or a file with no extension whose `#!` names python) is read. `--rows` writes the family rows
(`limit<TAB>family<TAB>20`, then `family<TAB><path>:<Class><TAB><score>` and its nonzero `family-*` components); `--merge` writes
the quality rows given, then these family rows (their `limit` lines left out: the quality rows carry the same).
EXIT: 0 measured, 2 could not measure (a file that does not parse, fewer Python files than the floor, rows to merge unread)."""
from __future__ import annotations

import argparse
import ast
import os
import sys
from typing import Dict, List, Optional, Sequence, Tuple

from ratchets import families, family_python, family_rows, imports, py_measure, tool_git
from ratchets.seams.tool_files import Files, LocalDisk

METHOD_LIMITS = {"cognitive": 10, "cyclomatic": 10, "method-lines": 50}
Rows = List[Tuple[str, str, float]]


class CouldNotMeasure(Exception):
    """The measure read too little or something that does not parse: exit 2, never a pass."""


def is_python(files: Files, path: str) -> bool:
    """A `.py`, or a name with no extension whose first line is a `#!` naming python."""
    if path.endswith(".py"):
        return True
    if "." in path.rsplit("/", 1)[-1]:
        return False
    first = files.read_bytes(path)[:200].split(b"\n")[0]
    return first.startswith(b"#!") and b"python" in first


def python_paths(git: tool_git.Git, files: Files) -> List[str]:
    """Every tracked Python file that is still a file in the tree (an untracked one is a transient file of a spec running beside)."""
    return sorted(p for p in git.lines("ls-files") if files.is_file(p) and is_python(files, p))


def read(files: Files, paths: Sequence[str], floor: int) -> Dict[str, str]:
    if len(paths) < floor:
        raise CouldNotMeasure(f"{len(paths)} Python files, fewer than the floor {floor}")
    return {p: files.read_text(p, errors="replace") for p in paths}


def parsed(sources: Dict[str, str]) -> Dict[str, ast.AST]:
    trees, unparsed = py_measure.parse_all(sources)
    if unparsed:
        raise CouldNotMeasure("does not parse: " + ", ".join(unparsed))
    return trees


def measure(sources: Dict[str, str], library: str = "") -> List[families.Health]:
    """The families of the sources; `library` is the directory shared modules live in (the registry's `python-library`), where an
    import of a Protocol may also resolve, so the classes that see it are found."""
    trees = parsed(sources)
    members = [family_python.Source(p, sources[p], trees[p], family_python.is_production(p),
                                    set()) for p in sorted(sources)]
    return family_python.measure(members, imports.graph(trees, library), METHOD_LIMITS)


def merged(quality_rows: str, healths: Sequence[families.Health]) -> Tuple[str, int]:
    """The quality rows, then the families' (their limit lines left out), and how many families' rows were added."""
    ours = [r for r in family_rows.rows(healths, families.Limits()) if r[0] != "limit"]
    return quality_rows.rstrip("\n") + "\n" + family_rows.text_of(ours), len(ours)


def run(args: argparse.Namespace, files: Files, git: tool_git.Git) -> int:
    sources = read(files, python_paths(git, files), args.floor)
    healths = measure(sources, args.library)
    if args.merge:
        text, added = merged(files.read_text(args.merge), healths)
        files.write_text(args.out, text)
        print(f"python families: {added} rows merged after {args.merge} into {args.out}")
        return 0
    if args.rows:
        files.write_text(args.rows, family_rows.text_of(family_rows.rows(healths, families.Limits())))
    print("\n".join(family_rows.summary(healths, args.top, "python")))
    return 0


def parse(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="The families of implementations of a checkout's Python, measured.")
    parser.add_argument("--root", default=".")
    parser.add_argument("--library", default="", help="the directory shared modules live in (an import may resolve there)")
    parser.add_argument("--floor", type=int, default=100, help="fewer Python files than this: could not measure")
    parser.add_argument("--rows")
    parser.add_argument("--top", type=int, default=10)
    parser.add_argument("--merge")
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    if bool(args.merge) != bool(args.out):
        parser.error("--merge and --out go together")
    return args


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse(argv)
    files = Files(LocalDisk(), os.path.abspath(args.root))
    return family_rows.guarded("python_families", lambda: run(args, files, tool_git.Git.here(args.root)), (CouldNotMeasure, FileNotFoundError))


if __name__ == "__main__":
    sys.exit(main())
