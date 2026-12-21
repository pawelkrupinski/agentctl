"""THE FAMILIES OF A CHECKOUT'S JS/TS/SVELTE, measured (node/js-quality/family_facts.js reads the types, family_js.py makes them
families.TypeDefs, families.py measures, family_rows.py says it):

    python3 -m ratchets.family_js_run --root DIR --dialect estree|typescript (--areas FILE | --production-files FILE [--test-root PATH]...)
                                      [--functions-tsv FILE] [--floor N] [--rows OUT] [--top N]

The sources: with `--areas` (a scoped areas file) every tracked JS/TS/Svelte file some area holds (a vendored bundle no area names,
such as a checked-in `.yarn/releases/*.cjs`, is not the project's source and is not read), production when the first area holding
it is of kind `production`; with `--production-files` (one path per line) those files, and the tracked sources under each
`--test-root` as the tests. The functions past a method limit are family_functions.js's rows over the member files, or the
rows of `--functions-tsv` (a JS/TS report's functions.tsv) where the caller has measured them already. `--rows` writes the
family rows (`limit<TAB>family<TAB>20`, then `family<TAB><path>:<Type><TAB><score>` and its nonzero `family-*` components).
EXIT: 0 measured, 2 could not measure (node or the tools missing, a reader or the function measure failing, fewer sources than
the floor, an areas file naming no production area)."""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import sys
from typing import Any, List, Mapping, Optional, Protocol, Sequence, Set, Tuple

from ratchets import clone_groups, families, family_js, family_rows, js_quality, js_tools, tool_git, tool_process
from ratchets.families import TypeDef
from ratchets.seams.tool_files import Files, LocalDisk

SOURCE = re.compile(r"\.(js|mjs|cjs|ts|mts|cts|svelte)$")
EXCLUDED = re.compile(r"(^|/)(node_modules|dist|build|coverage)/|\.min\.js$|\.d\.ts$")
METHOD_LIMITS = {"cognitive": 10, "cyclomatic": 10, "method-lines": 50}
Facts = Mapping[str, Mapping[str, Any]]


class Tracked(Protocol):
    def lines(self, *args: str) -> List[str]: ...  # `git ls-files [-- PATH...]`, a line each


class CouldNotMeasure(Exception):
    """The measure read too little or something that does not run: exit 2, never a pass."""


def is_source(path: str) -> bool:
    return SOURCE.search(path) is not None and EXCLUDED.search(path) is None


def area_holds(area: Sequence[str], path: str) -> bool:
    """Whether the area's paths (directory or file prefixes; `!glob` exclusions, `*` crossing `/`) hold the file."""
    entries = area[2].split()
    held = any(path == e or path.startswith(e.rstrip("/") + "/") for e in entries if not e.startswith("!"))
    return held and not any(fnmatch.fnmatchcase(path, e[1:]) for e in entries if e.startswith("!"))


def areas_of(areas_text: str) -> List[List[str]]:
    """The areas file's `name<TAB>kind<TAB>paths` rows, in its order; CouldNotMeasure when none is of kind `production`."""
    areas = [cells for cells in js_quality.area_rows(areas_text) if len(cells) == 3 and cells[0] != "alias"]
    if all(cells[1].strip() != "production" for cells in areas):
        raise CouldNotMeasure("the areas file names no `production` area")
    return areas


def first_kind(areas: Sequence[Sequence[str]], path: str) -> str:
    """The kind of the first area holding the file, "" when none does."""
    return next((area[1].strip() for area in areas if area_holds(area, path)), "")


def held_by_an_area(areas_text: str, paths: Sequence[str]) -> List[str]:
    """The paths some area holds, in order."""
    areas = areas_of(areas_text)
    return [p for p in paths if any(area_holds(area, p) for area in areas)]


def production_of(areas_text: str, paths: Sequence[str]) -> Set[str]:
    """The paths whose first area (in the areas file's order) is of kind `production`."""
    areas = areas_of(areas_text)
    return {p for p in paths if first_kind(areas, p) == "production"}


def tracked_sources(git: Tracked, files: Files, *under: str) -> List[str]:
    """Every tracked source (still a file in the tree) under the paths, all when none."""
    return sorted(p for p in git.lines("ls-files", "--", *under) if is_source(p) and files.is_file(p))


def sources_of(args: argparse.Namespace, files: Files, git: Tracked) -> Tuple[List[str], Set[str]]:
    """(every source to read, the production ones)."""
    if args.areas:
        areas_text = files.read_text(args.areas)
        paths = held_by_an_area(areas_text, tracked_sources(git, files))
        return paths, production_of(areas_text, paths)
    production = [p for p in files.read_text(args.production_files).splitlines() if p]
    tests = tracked_sources(git, files, *args.test_root) if args.test_root else []
    return sorted(set(production) | set(tests)), set(production)


class Node:
    """The library's node scripts, run through the toolchain (a test hands in one over a fake runner)."""

    def __init__(self, toolchain: js_tools.Toolchain, files: Files, root: str) -> None:
        self.toolchain, self.files, self.root = toolchain, files, root
        self.installed: Optional[str] = None

    def run(self, script: str, arguments: Sequence[str], out: str) -> Any:
        """The script's JSON output (`--out`), CouldNotMeasure when it fails."""
        self.installed = self.installed or self.toolchain.ensure()
        status = self.toolchain.run_script(self.installed, self.toolchain.script(script), [*arguments, "--out", out], self.root)
        if status != 0:
            raise CouldNotMeasure(f"{script} failed (node status {status})")
        return json.loads(self.files.read_text(out))


def read_facts(node: Node, dialect: family_js.Dialect, paths: Sequence[str], where: str) -> Facts:
    facts: Facts = node.run("family_facts.js", ["--dialect", dialect.name, "--root", node.root, *paths], os.path.join(where, "facts.json"))
    return facts


def function_rows(node: Node, paths: Sequence[str], where: str) -> family_js.Functions:
    if not paths:
        return {}
    return family_js.functions_of_rows(node.run("family_functions.js", ["--root", node.root, *paths], os.path.join(where, "functions.json")))


class JscpdClones:
    """The clone groups among a family's members as jscpd finds them (family_clones.js), each member a file of its own."""

    def __init__(self, node: Node, where: str) -> None:
        self.node, self.where, self.calls = node, where, 0

    def __call__(self, read: Sequence[TypeDef]) -> List[clone_groups.Group]:
        if len(read) < 2:
            return []
        self.calls += 1
        spans = os.path.join(self.where, f"spans-{self.calls}.json")
        self.node.files.write_text(spans, json.dumps([{"file": t.path, "start": t.start, "end": t.end} for t in read]))
        found = self.node.run("family_clones.js", ["--root", self.node.root, "--spans", spans], os.path.join(self.where, f"clones-{self.calls}.json"))
        return [clone_groups.Group(int(g["tokens"]), tuple(clone_groups.Copy(str(c["index"]), int(c["start"]), int(c["end"])) for c in g["copies"]))
                for g in found]


def measure(node: Node, args: argparse.Namespace, files: Files, git: Tracked, where: str) -> List[families.Health]:
    dialect = family_js.DIALECTS[args.dialect]
    paths, production = sources_of(args, files, git)
    if len(paths) < args.floor:
        raise CouldNotMeasure(f"{len(paths)} JS/TS sources, fewer than the floor {args.floor}")
    read = read_facts(node, dialect, paths, where)
    types = family_js.types_of(read, frozenset(production), dialect)
    functions = (function_rows(node, family_js.member_files(types, dialect), where) if args.functions_tsv is None
                 else family_js.functions_of_tsv(files.read_text(args.functions_tsv)))
    jscpd = dialect.jscpd_clones if args.clones is None else args.clones == "jscpd"
    return family_js.measure(family_js.with_over_limit(types, functions, METHOD_LIMITS, dialect), read, dialect,
                             JscpdClones(node, where) if jscpd else None)


def run(args: argparse.Namespace, files: Files, git: Tracked, toolchain: js_tools.Toolchain) -> int:
    with files.scratch("family-js-") as where:
        healths = measure(Node(toolchain, files, files.base), args, files, git, where)
    if args.rows:
        files.write_text(args.rows, family_rows.text_of(family_rows.rows(healths, families.Limits())))
    print("\n".join(family_rows.summary(healths, args.top, "js")))
    return 0


def parse(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="The families of implementations of a checkout's JS/TS/Svelte, measured.")
    parser.add_argument("--root", default=".")
    parser.add_argument("--dialect", choices=sorted(family_js.DIALECTS), required=True)
    parser.add_argument("--areas", help="a scoped areas file: every tracked source is read, production by its areas")
    parser.add_argument("--production-files", help="a file listing the production sources, one per line")
    parser.add_argument("--test-root", action="append", default=[], help="with --production-files: tracked sources under it are tests")
    parser.add_argument("--functions-tsv", help="a JS/TS report's functions.tsv, read instead of measuring the member files")
    parser.add_argument("--clones", choices=("tokens", "jscpd"), help="how clone groups are found (the dialect's own by default)")
    parser.add_argument("--floor", type=int, default=10, help="fewer sources than this: could not measure")
    parser.add_argument("--rows")
    parser.add_argument("--top", type=int, default=10)
    args = parser.parse_args(argv)
    if bool(args.areas) == bool(args.production_files):
        parser.error("exactly one of --areas and --production-files")
    return args


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse(argv)
    files = Files(LocalDisk(), os.path.abspath(args.root))
    toolchain = js_tools.Toolchain(files, tool_git.shared_runner(), tool_process.environment())
    return family_rows.guarded("js_families", lambda: run(args, files, tool_git.Git.here(args.root), toolchain),
                               (CouldNotMeasure, FileNotFoundError, RuntimeError))


if __name__ == "__main__":
    sys.exit(main())
