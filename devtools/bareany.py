"""Regenerate tests/bare-any-ceiling.tsv: each module's bare-`Any` parameter and return count at a revision.

    python3 devtools/bareany.py 5942b337^ > tests/bare-any-ceiling.tsv

The ceiling is frozen at the commit before ac-types-1 (5942b337), which cleared strict-pyright errors by adding bare
`Any` annotations; `tests/test_no_gamed_any.py` holds every module to it. Only modules with a nonzero count get a row.
"""
import ast
import subprocess
import sys


def bare_any(source: str) -> int:
    count = 0
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            a = node.args
            params = [*a.posonlyargs, *a.args, *a.kwonlyargs, *([a.vararg] if a.vararg else []), *([a.kwarg] if a.kwarg else [])]
            notes = [p.annotation for p in params] + [node.returns]
            count += sum(isinstance(n, ast.Name) and n.id == "Any" for n in notes)
    return count


def main(revision: str) -> None:
    listing = subprocess.check_output(["git", "ls-tree", "--name-only", revision, "lib/agentctl/"], text=True).split()
    for path in sorted(listing):
        if path.endswith(".py"):
            count = bare_any(subprocess.check_output(["git", "show", f"{revision}:{path}"], text=True))
            if count:
                print(f"{path.split('/')[-1][:-3]}\t{count}")


if __name__ == "__main__":
    main(sys.argv[1])
