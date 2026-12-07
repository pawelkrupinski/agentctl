#!/usr/bin/env python3
"""agentctl's strict type-check measure: strict pyright's errors per module, as `pyright-errors<TAB><module><TAB>N` rows.

  python3 quality/typecheck.py [--root DIR] [--errors]    rows (--errors: every error, with its module and line)

TWO KINDS OF ERROR (the owner, 2026-12-07: "don't allow these to raise for any reason in the future"; movies' py-quality
splits the same way): `pyright-errors` is ANNOTATION DEBT (reportUnknown*, reportMissingParameterType,
reportMissingTypeArgument: per-module rows, frozen, only falling, `Typing:` for a rise); `pyright-other` is every other error
rule: limit 0 and NO row ever, no trailer or exemption admits one (quality/ratchet.py: the engine's `unadmitted`).

ONE TYPE CHECKER FOR MOVIES AND AGENTCTL (the owner, 2026-11-29; movies docs/type-checker-choice.md): pyright at movies'
pin (quality/pyright/, vendored byte-equal) under the checkout's quality/pyrightconfig.json (the root's
pyrightconfig.json extends it, for editors) -- movies' strict rule set and warn-list, the cascade rules
Unknown{Variable,Argument,Member,Lambda}Type and reportMissingImports warnings -- over lib/agentctl. A module's row is its count of diagnostics of severity error; warnings count nowhere.
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tools  # noqa: E402  (installs the pinned pyright)

DEBT = "pyright-errors"
OTHER = "pyright-other"
DEBT_RULES = ("reportUnknown", "reportMissingParameterType", "reportMissingTypeArgument")
LIB = os.path.join("lib", "agentctl")
CONFIG = os.path.join("quality", "pyrightconfig.json")


def report(root, entry, run=subprocess.run):
    """pyright's --outputjson report over the checkout `root` (its quality/pyrightconfig.json)."""
    r = run(["node", entry, "--outputjson", "--project", os.path.join(root, CONFIG)], cwd=root,
            capture_output=True, text=True, timeout=900)
    if r.returncode not in (0, 1):
        raise SystemExit(f"types: pyright failed (exit {r.returncode}):\n{(r.stderr or r.stdout)[-1500:]}")
    return json.loads(r.stdout)


def kind_of(rule):
    """The kind an error of pyright's `rule` counts under (an error with no rule, a syntax error, is OTHER)."""
    return DEBT if rule is not None and rule.startswith(DEBT_RULES) else OTHER


def parse(report_json, root):
    """[(module, line, message, rule)] of the report's errors in lib/agentctl (line 1-based)."""
    lib = os.path.join(os.path.realpath(root), LIB)
    out = []
    for d in report_json.get("generalDiagnostics", []):
        path = os.path.realpath(d["file"])
        if d.get("severity") == "error" and os.path.dirname(path) == lib:
            message = d["message"].splitlines()[0] + (f"  [{d['rule']}]" if d.get("rule") else "")
            out.append((os.path.basename(path)[:-3], d["range"]["start"]["line"] + 1, message, d.get("rule")))
    return out


def pyright_errors(root):
    return parse(report(root, tools.ensure_pyright()), root)


def rows(errors):
    counts = {}
    for module, _, _, rule in errors:
        counts[(kind_of(rule), module)] = counts.get((kind_of(rule), module), 0) + 1
    return [(kind, module, n) for (kind, module), n in sorted(counts.items())]


def main(argv):
    root = argv[argv.index("--root") + 1] if "--root" in argv else os.path.dirname(HERE)
    errors = pyright_errors(root)
    if "--errors" in argv:
        for module, line, message, _ in errors:
            print(f"lib/agentctl/{module}.py:{line}: {message}")
        return
    for kind, key, value in rows(errors):
        print(f"{kind}\t{key}\t{value}")


if __name__ == "__main__":
    main(sys.argv[1:])
