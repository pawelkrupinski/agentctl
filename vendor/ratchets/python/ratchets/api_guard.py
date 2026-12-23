"""THE PUBLIC API IS GUARDED: a consumer pins a version of this library and calls its Python modules and JVM entry points,
so a change to either surface is a break that must be announced, not slipped into a patch release.

    python3 -m ratchets.api_guard update                 write api-snapshot.txt from the tree
    python3 -m ratchets.api_guard check [--base REV]     the snapshot matches the tree; and, against REV, a break is announced

THE SURFACE (api-snapshot.txt, checked in, one line each, sorted): `py <module>.<function>(<signature>)`, `py <module>.<Class>(<bases>)`
and `py <module>.<Class>.<method>(<signature>)` for every public name (no leading underscore, defined in its module) of every
module of the `ratchets` package, signatures from `inspect` (annotations as written); `jvm <package>.<Object>.main --flag...` for every
Scala object with a `def main`, with the `"--flag"` literals its body reads; and `jvm <fqcn>[.<member>(<parameter types>): <result>] [<kind>]`
for every public object, class, trait, enum and member of the Scala under jvm/src/main (a consumer's specs call them). The Scala lines are
written by `ratchets.ApiSurface` (scalameta over the sources, run by `sbt measureSelf`, so by bin/measure-self and bin/ratchets) to
target/self/api-surface.txt; this module reads that file and refuses (exit 2) one whose `# sources <sha256>` first line is not the
fingerprint of the sources now on disk, so a surface from older sources is never trusted: run bin/measure-self before `update`. A member
marked `private` or `private[x]` is internal and not on the surface; that is how to keep a member out of it.

WHY. On 2026-12-20 v0.6.0 changed `gate_run.judge`'s `scanned` argument from an int to a mapping and was followed by a patch release
(v0.6.1); a consumer's gate crashed on the version bump. Nothing in the library said the signature had moved.

THE RULE, against REV (the commit CI judges from): a line of REV's snapshot that is gone or changed in the tree's snapshot is a BREAK
(an added line is not). A Python function line that only gained optional parameters (a default each) is no break. A break needs the README changelog to move to a newer version whose part that signals a break moved (the
minor while the major is 0, the major after), and that version's section to carry a line starting `BREAKING:` that names it.

WHY THE JVM SURFACE. v0.30.0 moved `Coupling.BaselineHeader` to `CouplingBaseline` and `ExemptionSlack.controllerSeams`/`required` to
`ControllerSeams` (`required` lost its Boolean `controller` parameter) with no BREAKING line, because only `jvm <Object>.main --flags`
was guarded; a consumer's Scala specs call those members and its build failed to compile.

EXIT. 0 holds; 1 the snapshot is stale or a break is unannounced; 2 could not measure (no snapshot, no changelog, fewer API lines
than the floor)."""
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib
import inspect
import os
import pkgutil
import re
import sys
from typing import Callable, Dict, FrozenSet, List, Optional, Sequence, Tuple

import ratchets
from ratchets import tool_git
from ratchets.seams.tool_files import Files, LocalDisk

SNAPSHOT = "api-snapshot.txt"
CHANGELOG = "README.md"
SCALA_ROOT = "jvm/src/main/scala"
SURFACE = "target/self/api-surface.txt"  # ratchets.ApiSurface's output (jvm/build.sbt `measureSelf`)
SOURCES_HEADER = "# sources "
FLOOR = 200  # the snapshot of a library this size holds far more lines; fewer means the walk found nothing
JVM_SURFACE_FLOOR = 600  # the Scala surface held 891 lines at v0.31.0; far fewer means the walk found nothing
NAME = re.compile(r"^(?:jvm|py) ([\w.<>$]+)")
VERSION = re.compile(r"^### v(\d+)\.(\d+)\.(\d+)\s*$", re.M)
OBJECT = re.compile(r"^(?:final )?object (\w+)", re.M)
PACKAGE = re.compile(r"^package ([\w.]+)", re.M)
FLAG = re.compile(r'"(--[a-z][a-z-]*)"')
Version = Tuple[int, int, int]


class CouldNotMeasure(Exception):
    pass


def signature_of(name: str, member: Callable[..., object]) -> str:
    """The name and `inspect`'s signature, an object's memory address (a lambda default) left out: it moves per process."""
    try:
        return re.sub(r" at 0x[0-9a-f]+", "", f"{name}{inspect.signature(member)}")
    except (TypeError, ValueError):
        return f"{name}(...)"


def class_lines(module: str, name: str, cls: type) -> List[str]:
    bases = ",".join(b.__name__ for b in cls.__bases__ if b is not object)
    lines = [f"py {module}.{name}({bases})"]
    for method_name, method in cls.__dict__.items():
        function = method.__func__ if isinstance(method, (staticmethod, classmethod)) else method
        if not method_name.startswith("_") and inspect.isfunction(function):
            lines.append(f"py {module}.{name}." + signature_of(method_name, function))
    return lines


def module_lines(module_name: str) -> List[str]:
    module = importlib.import_module(module_name)
    short = module_name.split(".", 1)[1] if "." in module_name else module_name
    lines: List[str] = []
    for name, member in vars(module).items():
        if name.startswith("_") or getattr(member, "__module__", None) != module_name:
            continue
        if inspect.isclass(member):
            lines += class_lines(short, name, member)
        elif inspect.isfunction(member):
            lines.append(f"py {short}." + signature_of(name, member))
    return lines


def python_lines() -> List[str]:
    names = [m.name for m in pkgutil.walk_packages(ratchets.__path__, "ratchets.")]
    return [line for name in names for line in module_lines(name)]


def entry_lines(text: str) -> List[str]:
    """`jvm <package>.<Object>.main <flags>` for each object of one Scala source with a `def main`."""
    package = PACKAGE.search(text)
    prefix = f"{package.group(1)}." if package else ""
    starts = list(OBJECT.finditer(text))
    ends = [m.start() for m in starts[1:]] + [len(text)]
    bodies = [(m.group(1), text[m.start():end]) for m, end in zip(starts, ends)]
    return [f"jvm {prefix}{name}.main {' '.join(sorted(set(FLAG.findall(body))))}".rstrip() for name, body in bodies if "def main(" in body]


def jvm_lines(files: Files) -> List[str]:
    entries = [line for path in files.under(SCALA_ROOT) if path.endswith(".scala") for line in entry_lines(files.read_text(path))]
    return entries + surface_lines(files)


def sources_fingerprint(files: Files) -> str:
    """SHA-256 over each Scala source's path below SCALA_ROOT and bytes, in path order: `ratchets.ApiSurface`'s fingerprint."""
    digest = hashlib.sha256()
    for path in files.under(SCALA_ROOT):
        if path.endswith(".scala"):
            digest.update(os.path.relpath(path, files.path(SCALA_ROOT)).encode() + b"\0" + files.read_bytes(path) + b"\0")
    return digest.hexdigest()


def surface_lines(files: Files) -> List[str]:
    """The public Scala members `ratchets.ApiSurface` wrote, once it is known to describe the sources now on disk."""
    text = files.read_text_or(SURFACE, "")
    if not text:
        raise CouldNotMeasure(f"no {SURFACE}: run bin/measure-self (`sbt measureSelf` in jvm/) to write the Scala surface")
    header, *lines = text.splitlines()
    if header != SOURCES_HEADER + sources_fingerprint(files):
        raise CouldNotMeasure(f"{SURFACE} was written from other sources than the tree holds: run bin/measure-self again")
    if len(lines) < JVM_SURFACE_FLOOR:
        raise CouldNotMeasure(f"the Scala surface has {len(lines)} lines, fewer than the floor {JVM_SURFACE_FLOOR}")
    return lines


def snapshot_of(python: Sequence[str], jvm: Sequence[str]) -> str:
    return "".join(f"{line}\n" for line in sorted(set(python) | set(jvm)))


def parameters_of(line: str) -> Optional[ast.arguments]:
    """The parameters and return annotation of a `py ...(<signature>)` line, None for a line that is no function."""
    found = re.match(r"^py [\w.]+(\(.*)$", line)
    if not found:
        return None
    try:
        function = ast.parse(f"def f{found.group(1)}: pass").body[0]
    except SyntaxError:
        return None
    return function.args if isinstance(function, ast.FunctionDef) else None


def dumped(nodes: Sequence[Optional[ast.AST]]) -> List[str]:
    return [ast.dump(node) if node else "" for node in nodes]


def keyword_parameters(arguments: ast.arguments) -> Dict[str, str]:
    """Each keyword-only parameter (as written) with its default ("" for none)."""
    return dict(zip(dumped(arguments.kwonlyargs), dumped(arguments.kw_defaults)))


def positional_extends(old: ast.arguments, new: ast.arguments) -> bool:
    """`new`'s positional parameters are `old`'s, as written and with their defaults, then ones that all have a default."""
    old_positional, new_positional = old.posonlyargs + old.args, new.posonlyargs + new.args
    added = len(new_positional) - len(old_positional)
    return (added >= 0 and len(new.defaults) >= added and len(new.posonlyargs) == len(old.posonlyargs)
            and dumped(new_positional[:len(old_positional)]) == dumped(old_positional)
            and dumped(new.defaults[:len(new.defaults) - added]) == dumped(old.defaults))


def keyword_extends(old: ast.arguments, new: ast.arguments) -> bool:
    """`new` keeps each of `old`'s keyword-only parameters as written and adds only ones with a default."""
    before, after = keyword_parameters(old), keyword_parameters(new)
    return all(after.get(arg) == default for arg, default in before.items()) and all(
        default for arg, default in after.items() if arg not in before)


def only_gains_optional(base: str, head: str) -> bool:
    """Whether the Python function line `head` is `base` with parameters added that all have a default (a call that worked still does).
    Positional parameters are only added after the old ones, keyword-only ones anywhere; the return annotation is the same."""
    old, new = parameters_of(base), parameters_of(head)
    if old is None or new is None or old.vararg or old.kwarg or base.rsplit(")", 1)[1] != head.rsplit(")", 1)[1]:
        return False
    return positional_extends(old, new) and keyword_extends(old, new)


def broken(base: str, head: str) -> List[str]:
    """The lines of `base` that `head` no longer holds exactly (removed or changed), but for a Python function `head` only extends with
    optional parameters."""
    head_lines = head.splitlines()
    kept = set(head_lines)
    return [line for line in base.splitlines()
            if line not in kept and not any(only_gains_optional(line, other) for other in head_lines if other.split("(")[0] == line.split("(")[0])]


def shared_names(snapshot: str) -> FrozenSet[str]:
    """The last dotted parts that more than one Python line of the snapshot carries (`spec_for` of nine modules)."""
    seen: Dict[str, int] = {}
    for line in snapshot.splitlines():
        found = re.match(r"^py ([\w.]+)", line)
        if found:
            seen[found.group(1).split(".")[-1]] = seen.get(found.group(1).split(".")[-1], 0) + 1
    return frozenset(name for name, count in seen.items() if count > 1)


def broken_name(line: str, shared: FrozenSet[str] = frozenset()) -> str:
    """The name a changelog must mention for a lost line: its last dotted part (`main` and `<init>` name their owner instead). A Python
    function whose last part more than one line carries (`shared`) is named with its dotted path, so another module's `spec_for` does not name it."""
    found = NAME.match(line)
    parts = found.group(1).split(".") if found else [line]
    if line.startswith("py ") and parts[-1] in shared:
        return ".".join(parts)
    return parts[-2] if parts[-1] in ("main", "<init>") and len(parts) > 1 else parts[-1]


def newest_version(changelog: str) -> Optional[Version]:
    found = VERSION.search(changelog)
    return (int(found.group(1)), int(found.group(2)), int(found.group(3))) if found else None


def breaking_part(version: Version) -> Version:
    """What must move for a break: the minor while the major is 0, the major after."""
    return (version[0], 0, 0) if version[0] > 0 else (0, version[1], 0)


def names(section: str, name: str) -> bool:
    """Whether the section says `name` as a whole identifier (`of` is not named by `surface`)."""
    return re.search(rf"(?<![\w$]){re.escape(name)}(?![\w$])", section) is not None


def announced(base_changelog: str, head_changelog: str, lost: Sequence[str] = (), shared: FrozenSet[str] = frozenset()) -> Optional[str]:
    """None when the changelog announces a break (a newer breaking part and a `BREAKING:` line in the newest section), else why not."""
    before, after = newest_version(base_changelog), newest_version(head_changelog)
    if before is None or after is None:
        raise CouldNotMeasure(f"no `### vX.Y.Z` heading in the {CHANGELOG} changelog (base: {before}, tree: {after})")
    if breaking_part(after) <= breaking_part(before):
        return f"the newest version v{'.'.join(map(str, after))} does not move the breaking part past v{'.'.join(map(str, before))}"
    first = VERSION.search(head_changelog)
    assert first is not None  # newest_version found a heading above
    section = head_changelog[first.end():]
    next_heading = VERSION.search(section)
    section = section[:next_heading.start()] if next_heading else section
    if not re.search(r"^\s*-?\s*BREAKING:", section, re.M):
        return f"the v{'.'.join(map(str, after))} section has no line starting `BREAKING:`"
    unnamed = sorted({broken_name(line, shared) for line in lost if not names(section, broken_name(line, shared))})
    if unnamed:
        return f"the v{'.'.join(map(str, after))} section does not name {', '.join(unnamed)}"
    return None


def verdict(base: Optional[Dict[str, str]], head: Dict[str, str], tree: str) -> List[str]:
    """The problems (empty: holds). `head` holds the snapshot file, the changelog; `tree` the snapshot measured from the tree;
    `base` the same two files at the base commit (None: the base predates the guard, nothing to compare)."""
    problems = []
    if head[SNAPSHOT] != tree:
        problems.append(f"{SNAPSHOT} is not what the tree's API is: run `python3 -m ratchets.api_guard update` and commit it")
    if base is not None and base.get(SNAPSHOT):
        lost = broken(base[SNAPSHOT], tree)
        why = announced(base[CHANGELOG], head[CHANGELOG], lost, shared_names(base[SNAPSHOT])) if lost else None
        if why:
            problems.append(f"the API broke without an announcement ({why}):\n" + "\n".join(f"  - {line}" for line in lost))
    return problems


def measured(files: Files) -> str:
    text = snapshot_of(python_lines(), jvm_lines(files))
    if text.count("\n") < FLOOR:
        raise CouldNotMeasure(f"the walk found {text.count(chr(10))} API lines, fewer than the floor {FLOOR}")
    return text


def run(command: str, base_rev: Optional[str], files: Files, repo: tool_git.GitRepo) -> int:
    if command == "update":
        tree = measured(files)
        files.write_text(SNAPSHOT, tree)
        print(f"api_guard: wrote {SNAPSHOT} ({tree.count(chr(10))} lines)")
        return 0
    head = {SNAPSHOT: files.read_text_or(SNAPSHOT, ""), CHANGELOG: files.read_text(CHANGELOG)}
    if not head[SNAPSHOT]:
        raise CouldNotMeasure(f"no {SNAPSHOT}: run `python3 -m ratchets.api_guard update`")
    tree = measured(files)
    base = None
    if base_rev:
        base = {SNAPSHOT: repo.show(base_rev, SNAPSHOT) or "", CHANGELOG: repo.show(base_rev, CHANGELOG) or ""}
    problems = verdict(base, head, tree)
    for problem in problems:
        print(f"api_guard: {problem}", file=sys.stderr)
    print(f"api_guard: {tree.count(chr(10))} API lines, base {base_rev or 'none'}, {'holds' if not problems else 'REFUSED'}")
    return 1 if problems else 0


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("check", "update"))
    parser.add_argument("--root", default=".")
    parser.add_argument("--base", default=None, help="the commit CI judges from (the gate base)")
    args = parser.parse_args(argv)
    root = os.path.abspath(args.root)
    try:
        return run(args.command, args.base, Files(LocalDisk(), root), tool_git.SubprocessGitRepo(tool_git.Git.here(root)))
    except (CouldNotMeasure, OSError, tool_git.Failed) as e:
        print(f"api_guard: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
