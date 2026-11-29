#!/usr/bin/env python3
"""Repoint the real modules' imports after a move: every `from agentctl.X import n` where X no longer DEFINES n
imports n from the module that does (the first in MODULES), the import block rewritten in MODULES order (another
import among its lines -- the standard library's -- kept, above it; any other statement there refuses the rewrite).

A name the importer's source module still holds by an import (a re-export no split moved) stays where it is. With
names given, only those names -- the ones a split moved -- are repointed; split.sh passes them.

usage: retarget.py <lib/agentctl> [name ...]     prints each module it rewrote"""
import ast
import os
import sys

from partlist import defined_names, import_lines, module_list


def other_imports(tree, imports, lines):
    """The lines of the other import statements among the agentctl imports' (kept above the rewritten block), or None
    when a statement that is no import sits there."""
    first, last = imports[0].lineno - 1, imports[-1].end_lineno
    between = [n for n in tree.body if n.lineno - 1 < last and n.end_lineno > first and n not in imports]
    if any(not isinstance(n, (ast.Import, ast.ImportFrom)) for n in between):
        return None
    return [line for n in between for line in lines[n.lineno - 1:n.end_lineno]]


def imported_names(tree):
    """The names a module's top level binds by an import."""
    return {(a.asname or a.name).split(".")[0] for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))
            for a in n.names}


class Names:
    """What every module defines, imports and who defines each name first: the facts a repoint reads."""

    def __init__(self, modules, trees):
        self.modules = modules
        self.defs = {m: defined_names(t) for m, t in trees.items()}
        self.held = {m: imported_names(t) for m, t in trees.items()}
        self.owner = {}
        for m in modules:
            for n in self.defs[m]:
                self.owner.setdefault(n, m)

    def target(self, name, source, only):
        """The module an import of name from source should name: source itself unless a split moved the name out of it."""
        if name in self.defs.get(source, ()) or name not in self.owner:
            return source
        if only:
            return self.owner[name] if name in only else source
        return source if name in self.held.get(source, ()) else self.owner[name]


def repointed(m, src, names, only):
    """(the text of module m with its agentctl imports repointed, why it cannot be): the text is src itself when no import moved."""
    tree = ast.parse(src)
    imports = [n for n in tree.body if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("agentctl.")]
    placed = [(n.module.split(".", 1)[1], a.name) for n in imports for a in n.names]
    placed = [(source, name, names.target(name, source, only)) for source, name in placed]
    if all(source == target for source, _, target in placed):
        return src, None
    want = {}
    for _, name, target in placed:
        want.setdefault(target, set()).add(name)
    lines = src.split("\n")
    first, last = imports[0].lineno - 1, imports[-1].end_lineno
    block = other_imports(tree, imports, lines)
    if block is None:
        return src, f"{m}: its agentctl imports are not one block"
    for source in sorted(want, key=names.modules.index):
        block += import_lines(f"agentctl.{source}", sorted(want[source])) if source != m else []
    lines[first:last] = block
    return "\n".join(lines), None


def retarget(lib, only=()):
    modules = module_list(lib)
    sources = {m: open(os.path.join(lib, f"{m}.py")).read() for m in modules}
    names = Names(modules, {m: ast.parse(text) for m, text in sources.items()})
    changed_modules = []
    for m in modules:
        text, why = repointed(m, sources[m], names, only)
        if why:
            sys.exit(why)
        if text != sources[m]:
            open(os.path.join(lib, f"{m}.py"), "w").write(text)
            changed_modules.append(m)
    return changed_modules


if __name__ == "__main__":
    for m in retarget(sys.argv[1], set(sys.argv[2:])):
        print("retargeted", m)
