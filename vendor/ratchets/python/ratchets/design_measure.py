"""THE DESIGN MEASURE: the Python modules read by the general rule core (naming, optional booleans, thread locals, the
design lint, fan-out, data guard, packages), as the `(kind, key, value)` rows design_check.py holds to the baseline. No
baseline, exemption or trailer logic lives here: that is the gate's."""
from __future__ import annotations

import ast
import dataclasses
from typing import Dict, FrozenSet, List, Set, Tuple

from ratchets import collaborators
from ratchets import design_lint
from ratchets import imports
from ratchets import naming
from ratchets import optional_booleans
from ratchets import packages
from ratchets import python_facts
from ratchets import rules_table
from ratchets import thread_locals
from ratchets.model import Module

Row = Tuple[str, str, float]


def modules_of(trees: Dict[str, ast.AST], added: Set[str], library: str) -> Dict[str, Module]:
    """Each parsed file read into a module, its imports resolved among the measured files."""
    edges = imports.graph(trees, library)
    out: Dict[str, Module] = {}
    for path, tree in trees.items():
        if isinstance(tree, ast.Module):
            known: FrozenSet[str] = frozenset(edges.get(path, set()))
            out[path] = dataclasses.replace(python_facts.module(path, tree, known), new=path in added)
    return out


def rows(modules: Dict[str, Module], rules: rules_table.Rules) -> List[Row]:
    """Every row of the Python modules past a rule, the exempted ones too."""
    return language_rows("py", modules, rules)


def rows_of(found: Dict[str, Dict[str, Module]], rules: rules_table.Rules) -> List[Row]:
    """Every row of each language's modules (`found`: language -> its modules) past a rule."""
    return [row for language, modules in found.items() for row in language_rows(language, modules, rules)]


def mobile_rows(modules: Dict[str, Module], rules: rules_table.Rules) -> List[Row]:
    """The Swift and Kotlin rows: the design lint and fan-out (no data types, packages or layers)."""
    collaborating = collaborators.collaborators(modules, rules)
    return design_lint.rows(modules.values(), rules) + fanout_rows(modules, collaborating, rules)


def fanout_rows(modules: Dict[str, Module], collaborating: Set[str], rules: rules_table.Rules) -> List[Row]:
    return [("fanout", p, n) for p, m in sorted(modules.items())
            if (n := collaborators.fanout(m, collaborating)) > rules.limit("fanout")]


def language_rows(language: str, modules: Dict[str, Module], rules: rules_table.Rules) -> List[Row]:
    """Every row of one language's modules past a rule, the exempted ones too. Scala is held for its names, its three-state
    booleans and its `mixed` functions alone (its coupling and data rows are the build's, read from the class files)."""
    out = naming.rows(modules.values(), rules) + optional_booleans.rows(modules.values()) + thread_locals.rows(modules.values())
    if language == "scala":
        return out
    if language in ("swift", "kotlin"):
        return out + mobile_rows(modules, rules)
    collaborating = collaborators.collaborators(modules, rules)
    out += design_lint.rows(modules.values(), rules) + fanout_rows(modules, collaborating, rules) + collaborators.rows(modules, rules)
    packaged = packages.rows(language, modules, collaborating, rules)
    return out + [r for r in packaged if language != "js" or r[0] != "dircycle"]  # JS directory cycles are its own quality ratchet's
