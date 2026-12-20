#!/usr/bin/env python3
"""agentctl's OWN design refusals, beside the shared library's design_check (quality/ratchet.py runs both): what no
baseline, trailer or exemption row admits, and what only agentctl states. The rows past a rule, the baseline, the exemption
table and its trailers are the library's (`python3 -m ratchets.design_check`, vendor/ratchets; CLAUDE.md, "Design").

  NO PROCESS-WIDE INBOX WRITER (the owner, 2026-11-30: "just migrate"): every writer takes `inbox: InboxSink` from the
  composition root; a module importing a process-wide writer (the removed locator's names, or a module-level InboxWriter
  cell another module imports) BLOCKS the push -- ceiling 0, no trailer or exemption admits one.
  NAME CLASHES BLOCK: two names of one package with the same words in another order are refused outright.
  A new type named for an action with at most one public def is a WARNING (fold it into the class whose data it reads).

  design.py check [--root DIR] [--range A..B ...]   the refusals and warnings (exit 1 on a refusal)
  design.py permutations [--root DIR]                the blocked name clashes
  design.py inbox-locators [--root DIR]              the modules holding or importing a process-wide inbox writer"""
import ast
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ratchets_library  # noqa: E402

ratchets_library.enable()
from ratchets import config, design_measure, naming, py_measure, py_sources, tool_git, tool_process  # noqa: E402
from ratchets.seams.tool_files import Files  # noqa: E402

LIBRARY = "lib/agentctl"
ALLOWED_PERMUTATIONS: dict[tuple[str, frozenset[str]], str] = {}  # (package, names): a clash being renamed -- its owner and why
# THE INBOX WRITER IS A PARAMETER (2026-11-30): the process-wide writer and its locator are gone (inboxentry's
# `inbox_write` / `write_inbox_entry` / `wire_inbox_writer` / `_process_inbox`); a module importing one of those names,
# or holding a module-level InboxWriter (a cell), or a `wire_*inbox*` function filling one, is refused. Ceiling 0.
INBOX_LOCATOR_NAMES = frozenset({"inbox_write", "write_inbox_entry", "wire_inbox_writer", "_process_inbox"})
INBOX_LOCATOR_CEILING = 0


def held_sources(root):
    """({path: source} of the held Python, the registry) of the checkout at `root`."""
    git = tool_git.Git.here(root)
    registry = config.load(Files.here(), root, tool_process.environment())
    return py_sources.read(git, registry), registry, git


def imported(tree):
    """(dotted module, names) of every import statement."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, ()
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            yield node.module, tuple(a.name for a in node.names)


def constructs_inbox_writer(value):
    """Whether an expression contains a call of InboxWriter."""
    return any(isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) == "InboxWriter"
               for n in ast.walk(value))


def inbox_cell_names(node):
    """The names one top-level statement binds to a constructed InboxWriter, or its own name if a `wire_*inbox*` function."""
    if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None and constructs_inbox_writer(node.value):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        return {t.id for t in targets if isinstance(t, ast.Name)}
    if isinstance(node, ast.FunctionDef) and node.name.startswith("wire_") and "inbox" in node.name:
        return {node.name}
    return set()


def module_inbox_cells(tree):
    """The module-level names a module binds to an InboxWriter it constructs, and its `wire_*inbox*` functions."""
    return set().union(*map(inbox_cell_names, tree.body))


def inbox_locators_of(texts):
    """`<path>: <names>` of every module of `texts` ({path: source}) that holds or imports a process-wide inbox writer."""
    trees = {p: ast.parse(text, p) for p, text in texts.items()}
    cells = {f"agentctl.{os.path.basename(p)[:-3]}": module_inbox_cells(t) for p, t in trees.items() if p.startswith(LIBRARY)}
    out = []
    for p, tree in sorted(trees.items()):
        held = set(module_inbox_cells(tree))
        for module, names in imported(tree):
            held.update(n for n in names if n in INBOX_LOCATOR_NAMES or n in cells.get(module, ()))
        if held:
            out.append(f"{p}: {', '.join(sorted(held))}")
    return out


def modules_of(texts, registry, added=frozenset()):
    """{path: Module} of the held sources, read by the library's design measure."""
    trees, unparsed = py_measure.parse_all(texts)
    py_measure.refuse_unparsed(unparsed)
    return design_measure.modules_of(trees, set(added), registry.setting("python-library"))


def permutations_of(modules):
    """The refused name clashes: `<dir>: name (path), ...` of every one not in ALLOWED_PERMUTATIONS."""
    out = []
    for (_, package), names in naming.permutations(modules.values()).items():
        if (package, frozenset(names)) not in ALLOWED_PERMUTATIONS:
            out.append(f"{package}: " + ", ".join(f"{n} ({p})" for n, p in sorted(names.items())))
    return out


def added_files(git, ranges):
    """The paths the ranges ADD (a new module's name is judged for an action's name)."""
    return {path for rng in ranges for path in git.lines("diff", "--name-only", "--diff-filter=A", "--no-renames", rng)}


def refusals(texts, registry):
    """Every refusal no baseline admits: a blocked name clash, a process-wide inbox writer."""
    out = [f"NAMING REFUSED: two names of one package with the same words in another order -- rename one after what "
           f"makes it distinct: {clash}" for clash in permutations_of(modules_of(texts, registry))]
    locators = inbox_locators_of(texts)
    if len(locators) > INBOX_LOCATOR_CEILING:
        out += [f"INBOX LOCATOR REFUSED: a process-wide inbox writer (ceiling {INBOX_LOCATOR_CEILING}) -- take "
                f"`inbox: InboxSink` as a parameter, wired from the composition root: {where}" for where in locators]
    return out


def warnings(texts, registry, added):
    """A new type named for an action with at most one public def: said, never refused."""
    new = modules_of(texts, registry, added)
    return [f"naming WARNING: a new type named for an action with at most one public def: {w} -- fold it into the class "
            "whose data it reads, or name the one thing it is" for w in naming.action_names(m for m in new.values() if m.new)]


def check(root, ranges):
    texts, registry, git = held_sources(root)
    for line in warnings(texts, registry, added_files(git, ranges)):
        print(line)
    problems = refusals(texts, registry)
    for line in problems:
        print(line)
    print(f"design (agentctl's own): {'REFUSED' if problems else 'OK'} ({len(texts)} files)")
    return 1 if problems else 0


def main(argv):
    root = os.path.abspath(argv[argv.index("--root") + 1]) if "--root" in argv else os.path.dirname(HERE)
    ranges = [argv[i + 1] for i, a in enumerate(argv) if a == "--range"]
    if argv[:1] == ["check"]:
        return check(root, ranges)
    if argv[:1] == ["permutations"]:
        texts, registry, _ = held_sources(root)
        print("\n".join(permutations_of(modules_of(texts, registry))))
        return 0
    if argv[:1] == ["inbox-locators"]:
        print("\n".join(inbox_locators_of(held_sources(root)[0])))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
