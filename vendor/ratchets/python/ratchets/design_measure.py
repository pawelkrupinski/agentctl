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
    out = naming.rows(modules.values(), rules) + optional_booleans.rows(modules.values()) + thread_locals.rows(modules.values())
    collaborating = collaborators.collaborators(modules, rules)
    out += design_lint.rows(modules.values(), rules)
    out += [("fanout", p, n) for p, m in sorted(modules.items())
            if (n := collaborators.fanout(m, collaborating)) > rules.limit("fanout")]
    out += collaborators.rows(modules, rules)
    return out + packages.rows("py", modules, collaborating, rules)
