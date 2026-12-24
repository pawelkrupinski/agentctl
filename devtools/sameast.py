#!/usr/bin/env python3
"""Pure-move proof over two lib/agentctl trees: the same multiset of top-level statements (by AST, positions aside)
across all their modules. A module's own import lines are left out (a move changes them).

  python3 devtools/sameast.py <old lib/agentctl> <new lib/agentctl>       exit 0 the same, 1 not (the first few shown)"""
import ast
import collections
import os
import sys

from partlist import module_list, part_path


def statements(lib):
    out = collections.Counter()
    for p in module_list(lib):
        out.update(_statement_dumps(ast.parse(open(part_path(lib, p)).read())))
    return out


def _statement_dumps(tree):
    """The dump of each top-level statement of the tree that is no import."""
    return [ast.dump(n) for n in tree.body if not isinstance(n, (ast.Import, ast.ImportFrom))]


def main(argv):
    a, b = statements(argv[0]), statements(argv[1])
    gone, new = a - b, b - a
    print("statements", sum(a.values()), "gone", sum(gone.values()), "new", sum(new.values()))
    for k in list(gone)[:3]:
        print("GONE", k[:200])
    for k in list(new)[:3]:
        print("NEW", k[:200])
    return 1 if gone or new else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
