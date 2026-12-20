#!/usr/bin/env python3
"""Write a module's explicit imports: the standard library's and the other modules' names it reads (after movedefs.py
moved code into it). A module with imports gets only the lines it now lacks; one with none yet (movedefs --new) gets
them after its header comments. Refuses when it reads a name no module defines. MODULES is re-sorted by import.

usage: mkmodule.py <lib/agentctl> <module>"""
import ast
import builtins
import os
import re
import symtable
import sys

from partlist import DEFINITIONS, assigned_names, import_lines, module_list, place, stored_names


def binds(node, imports):
    """The names one top-level statement binds (its imports only when imports=True)."""
    if isinstance(node, DEFINITIONS):
        return {node.name}
    if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        return assigned_names(node)
    if imports and isinstance(node, (ast.Import, ast.ImportFrom)):
        return {(a.asname or a.name).split(".")[0] for a in node.names}
    if isinstance(node, (ast.For, ast.With)):
        return stored_names(node)
    return set()


def top_defs(tree, imports=True):
    """The names a module's top level binds: its definitions, assignments and (imports=True) imports."""
    return set().union(*(binds(n, imports) for n in tree.body))


def reads(src, path):
    def walk(t):
        # at module level: a name read and never bound there (a module-level comprehension's variable is bound)
        out = {s.get_name() for s in t.get_symbols() if s.is_referenced() and (
            not (s.is_assigned() or s.is_imported()) if t.get_type() == "module" else s.is_global())}
        for c in t.get_children():
            out |= walk(c)
        return out
    return walk(symtable.symtable(src, path, "exec"))


def read_trees(lib, modules):
    """{module: its syntax tree}."""
    return {p: ast.parse(open(os.path.join(lib, f"{p}.py")).read()) for p in modules}


def owners(trees, part):
    """{name: the first other module defining it} -- by a definition: an import there is no definition (`re`)."""
    owner = {}
    for p, t in trees.items():
        if p != part:
            for n in top_defs(t, imports=False) - {"__doc__"}:
                owner.setdefault(n, p)
    return owner


def core_import_specs(node):
    """{name: how core.py imports it} for one top-level statement."""
    if isinstance(node, ast.Import):
        return {(a.asname or a.name).split(".")[0]: (a.name, a.asname) for a in node.names}
    if isinstance(node, ast.ImportFrom) and node.module and not node.module.startswith("agentctl"):
        return {a.asname or a.name: ("from", node.module, a.name, a.asname) for a in node.names}
    return {}


def core_imports_of(core_tree):
    """{name: how core.py imports it}."""
    core_imports = {}
    for n in core_tree.body:
        core_imports.update(core_import_specs(n))
    return core_imports


def outside_imports(node):
    """[(name, (module, original name))] of one statement's `from <non-agentctl module> import`."""
    if isinstance(node, ast.ImportFrom) and node.module and not node.module.startswith("agentctl") and not node.level:
        return [(a.asname or a.name, (node.module, a.name)) for a in node.names]
    return []


def std_from_of(trees):
    """{name: (module, original name)} for every part's `from <non-agentctl module> import`."""
    std_from = {}
    for t in trees.values():
        for n in t.body:
            for name, spec in outside_imports(n):
                std_from.setdefault(name, spec)
    return std_from


def core_import(spec, src):
    """How a name core.py imports is imported: ("stdlib", lines) or ("from_std", module, name as written)."""
    if spec[0] == "from":
        return "from_std", spec[1], spec[2] if not spec[3] else f"{spec[2]} as {spec[3]}"
    if spec[0].startswith("urllib."):  # each urllib submodule the part names
        return "stdlib", [f"import urllib.{u}" for u in sorted(set(re.findall(r"\burllib\.(error|parse|request)\b", src)))]
    return "stdlib", [f"import {spec[0]} as {spec[1]}" if spec[1] else f"import {spec[0]}"]


def import_for(name, src, core_imports, std_from, owner):
    """How one name is imported: ("stdlib", lines), ("from_std", module, name), ("from_mod", part, name) or ("bad", name)."""
    if name in core_imports:
        return core_import(core_imports[name], src)
    if name in std_from:  # a name some part imports from outside agentctl (typing's Optional): from there
        module, original = std_from[name]
        return "from_std", module, original if original == name else f"{original} as {name}"
    if owner.get(name) is not None:
        return "from_mod", owner[name], name
    if name in sys.stdlib_module_names:  # a standard module core does not import (ast, operator)
        return "stdlib", [f"import {name}"]
    return "bad", name


def import_plan(need, src, core_imports, std_from, owner):
    """(standard imports, {module: names} from outside agentctl, {part: names} from the parts, names no module defines)."""
    stdlib, from_std, from_mod, bad = [], {}, {}, []
    for name in sorted(need):
        kind, *rest = import_for(name, src, core_imports, std_from, owner)
        if kind == "stdlib":
            stdlib += rest[0]
        elif kind == "bad":
            bad.append(rest[0])
        else:
            {"from_std": from_std, "from_mod": from_mod}[kind].setdefault(rest[0], []).append(rest[1])
    return stdlib, from_std, from_mod, bad


def merge_into_imports(src_lines, tree, lines):
    """The source with `lines` (the standard library's above the first module import, the modules' after the last import)."""
    imports = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    last = max(n.end_lineno for n in imports)
    first_ours = next((n.lineno - 1 for n in imports if is_part_import(n)), last)
    std = [x for x in lines if not x.startswith(("from agentctl", "    "))]
    mods = lines[len(std):]
    return src_lines[:first_ours] + std + src_lines[first_ours:last] + mods + src_lines[last:]


def is_part_import(node):
    """Whether a statement is a `from agentctl... import`."""
    return isinstance(node, ast.ImportFrom) and (node.module or "").startswith("agentctl")


def after_header(src_lines, lines):
    """The source with `lines` inserted after its header comments (a module with no imports yet)."""
    i = 0
    while i < len(src_lines) and src_lines[i].startswith("#"):
        i += 1
    body = src_lines[i:]
    while body and not body[0].strip():
        body.pop(0)
    return src_lines[:i] + [""] + lines + ["", ""] + body


def main(lib, part):
    modules = module_list(lib)
    path = os.path.join(lib, f"{part}.py")
    src = open(path).read()
    tree = ast.parse(src)
    own = top_defs(tree)
    need = {n for n in reads(src, path) - own - set(dir(builtins)) if not n.startswith("__")}  # dunders: the compiler's
    trees = read_trees(lib, modules)
    stdlib, from_std, from_mod, bad = import_plan(need, src, core_imports_of(trees["core"]), std_from_of(trees),
                                                  owners(trees, part))
    if bad:
        sys.exit(f"{part}: reads names no module defines: {bad}")
    lines = sorted(set(stdlib)) + [f"from {m} import {', '.join(sorted(v))}" for m, v in sorted(from_std.items())]
    for m, v in sorted(from_mod.items(), key=lambda kv: modules.index(kv[0])):
        lines += import_lines(f"agentctl.{m}", sorted(v))
    src_lines = src.split("\n")
    if any(isinstance(n, (ast.Import, ast.ImportFrom)) for n in tree.body):  # its own imports: only those it lacks, after them
        if lines:
            open(path, "w").write("\n".join(merge_into_imports(src_lines, tree, lines)))
            place(lib, modules)
        print(part, "+", lines)
        return
    open(path, "w").write("\n".join(after_header(src_lines, lines)))
    place(lib, modules)
    print(part, "->", lines)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
