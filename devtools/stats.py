#!/usr/bin/env python3
"""agentctl's complexity stats, START against a commit, both measured by THIS tree's vendored ratchets library (one ruler).

  devtools/stats.sh [--json] [--repo DIR] [--start REV] [REV]

START defaults to 27b12c3 (before the simplify lanes, the owner's baseline), REV to origin/main, the repo to this
checkout. Each side is a `git archive` snapshot. Per side: the production lines (the entry and lib/agentctl/*.py),
its files, the parts and real modules (lib/agentctl/__init__.py's PARTS / MODULES; since the namespace went, every
part a module), the functions past ANY function
limit, the rows past each kind's limit, and the type errors its types baseline records (quality/types-baseline.tsv:
the types ratchet's sum, under the checker its rows name -- mypy-errors before 2026-11-29, pyright-errors since; the
checker itself is not re-run, nor coverage -- each takes minutes, the suite's own run)."""
import ast
import glob
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "lib"))
from agentctl.statefile import read_text_or  # noqa: E402
import ratchets_path  # noqa: E402,F401  (the library on the path)
from ratchets import py_measure, py_quality, rules_table  # noqa: E402
from ratchets.seams.tool_files import Files  # noqa: E402

KINDS = ("cognitive", "cyclomatic", "method-lines", "inner-defs", "file-lines", "copies", "fan-out", "cycle")
FUNCTION_KINDS = ("cognitive", "cyclomatic", "method-lines", "inner-defs")
START = "27b12c3"


def snapshot(repo, rev, into):
    os.makedirs(into)
    tar = subprocess.run(["git", "-C", repo, "archive", rev], capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", into], input=tar, check=True)


def is_single_name_assignment(node):
    return isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)


def list_value(value, lists):
    """The names a list assignment's value adds up (a name defined before, a literal, or `a + b`); None if it is
    neither."""
    terms = [value.left, value.right] if isinstance(value, ast.BinOp) else [value]
    try:
        return [n for t in terms for n in (lists[t.id] if isinstance(t, ast.Name) else ast.literal_eval(t))]
    except (ValueError, KeyError, TypeError):
        return None


def part_lists(lib):
    """(PARTS, MODULES) of a revision's lib/agentctl/__init__.py: an old one's namespace parts and real modules
    (PARTS = MODULES + NAMESPACE), a new one's modules alone (every part one); ([], []) before the package."""
    try:
        tree = ast.parse(open(os.path.join(lib, "__init__.py")).read())
    except (OSError, SyntaxError):
        return [], []
    lists = {}
    for node in filter(is_single_name_assignment, tree.body):
        value = list_value(node.value, lists)
        if value is not None:
            lists[node.targets[0].id] = value
    modules = lists.get("MODULES", [])
    return lists.get("PARTS", modules), modules


def lib_texts(lib):
    """{path from the checkout: source} of lib/agentctl/*.py in a snapshot (empty before the package)."""
    return {f"lib/agentctl/{os.path.basename(p)}": read_text_or(p, "") for p in sorted(glob.glob(os.path.join(lib, "*.py")))}


def rows_past_limits(texts):
    """[(kind, key, value)] of the sources `texts` past the library's limits (agentctl holds the defaults)."""
    rows, _unparsed = py_measure.measure(texts, "lib")
    limits = py_quality.limits_of(rules_table.with_defaults(Files.here(), ""))
    return [r for r in py_measure.over_limit(rows, limits) if r[0] != "limit"]


def side(repo, rev, tmp):
    d = os.path.join(tmp, rev.replace("/", "_"))
    snapshot(repo, rev, d)
    lib = os.path.join(d, "lib", "agentctl")
    texts = lib_texts(lib)
    rows = rows_past_limits(texts)
    files = sorted(os.path.basename(p) for p in texts)
    lines = sum(len(t.splitlines()) for t in [*texts.values(), read_text_or(os.path.join(d, "agentctl"), "")])
    parts, modules = part_lists(lib)
    types, checker = None, None
    tb = read_text_or(os.path.join(d, "quality", "types-baseline.tsv"), "")
    if tb:
        types, checker = type_totals(tb.splitlines())
    sha = subprocess.run(["git", "-C", repo, "log", "-1", "--format=%h %cs", rev], capture_output=True, text=True).stdout.strip()
    return {"rev": rev, "commit": sha, "lines": lines, "files": len(files), "parts": len(parts), "modules": len(modules),
            "functions_over_any": len({k for kind, k, _v in rows if kind in FUNCTION_KINDS}),
            "over": {kind: sum(1 for k, _key, _v in rows if k == kind) for kind in KINDS}, "type_errors": types,
            "type_checker": checker}


def type_totals(lines):
    """(the errors a types baseline holds, its checker's row kind: its limit row's)."""
    held = [c for c in (line.rstrip("\n").split("\t") for line in lines if not line.startswith("#")) if len(c) == 3]
    # pyright-other (limit 0, never a row) is the second limit row since 2026-12-07: it names no checker's debt
    return sum(int(c[2]) for c in held), next((c[1] for c in held if c[0] == "limit" and c[1] != "pyright-other"), None)


def text(s, label):
    return (f"{label} {s['rev']}: {s['commit']}\n  lines={s['lines']} files={s['files']} parts={s['parts']} "
            f"modules={s['modules']} fn_over_any={s['functions_over_any']} types={s['type_errors']} ({s['type_checker']})\n  "
            + " ".join(f"{k}={v}" for k, v in s["over"].items()))


def main(argv):
    args, opts = [], {"--repo": ROOT, "--start": START}
    as_json = "--json" in argv
    argv = [a for a in argv if a != "--json"]
    while argv:
        a = argv.pop(0)
        if a in opts:
            opts[a] = argv.pop(0)
        else:
            args.append(a)
    rev = args[0] if args else "origin/main"
    with tempfile.TemporaryDirectory(prefix="agentctl-stats-") as tmp:
        start, now = side(opts["--repo"], opts["--start"], tmp), side(opts["--repo"], rev, tmp)
    if as_json:
        print(json.dumps({"start": start, "now": now}, indent=1))
    else:
        print(text(start, "START") + "\n" + text(now, "NOW  "))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
