"""THE NO-THREAD-LOCAL RULE for Python (the owner, 2026-12-06: "remove all thread locals wherever possible and add a
ratchet"; the repository's \"No `synchronized`\" guideline): a value a function needs is passed down to it, never parked in a hidden
per-thread (or per-context) slot another frame reads. `threading.local` and `contextvars.ContextVar` -- written
dotted, or imported by name -- are counted from the `ast`, one per use. A file's count is its row `thread-local <file>`
of design-baseline.tsv: frozen, only falling, a new one needing `Design: <why>`. The JVM's `ThreadLocal`
and `DynamicVariable` are the nosync ratchet's kind of the same name (nosync_measure.py)."""
from __future__ import annotations

import ast
from typing import Dict, Iterable, List, Tuple

from ratchets.model import Module

KIND = "thread-local"
HOLDERS: Dict[str, str] = {"threading": "local", "contextvars": "ContextVar"}  # module -> the thread-local type it defines
Row = Tuple[str, str, float]


def imported_names(tree: ast.AST) -> Dict[str, str]:
    """The local names a `from threading import local` or `from contextvars import ContextVar [as x]` binds."""
    return {a.asname or a.name: a.name for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module in HOLDERS
            for a in node.names if a.name == HOLDERS[node.module]}


def python_count(tree: ast.AST) -> int:
    """The thread-local uses of a Python module: `threading.local`, `contextvars.ContextVar`, or either imported by name."""
    names = imported_names(tree)
    return sum(1 for node in ast.walk(tree)
               if (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in names)
               or (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                   and HOLDERS.get(node.value.id) == node.attr))


def rows(modules: Iterable[Module]) -> List[Row]:
    return [(KIND, m.path, m.thread_locals) for m in modules if m.thread_locals]
