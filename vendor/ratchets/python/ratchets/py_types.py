"""THE STRICT TYPING RATCHET: strict pyright's errors over the tracked Python under the registry's `pyright-roots`, per file, held to
the registry's `pyright-baseline` (the pinned pyright and its staging are pyright_run.py's, the engine baseline_ratchet.py's).
Every file's errors are counted under two kinds, both with limit 0:

  pyright        <key>   (the registry's `pyright-debt-kind`) ANNOTATION DEBT: a missing or unknown parameter type, a bare generic (reportUnknown*,
                         reportMissingParameterType, reportMissingTypeArgument). Frozen at today's count; a row may only fall.
  pyright-other  <key>   every other error rule (a possibly-None access, a wrong argument type, an unused import, ...). At zero:
                         no row exists, no exception, trailer or `update` admits one. A new finding is fixed in the code.

A row's key is its file (`pyright-key file`) or the file's name without `.py` (`module`). The registry's `pyright-trailer` names the
trailer that admits a rise of annotation debt (none by default: a row added or raised is refused whatever a commit says). The
cascade rules (reportUnknownVariableType, -ArgumentType, -MemberType, -LambdaType, reportMissingImports) are the consumer's
warnings in its `pyright-config` and not counted. A tracked file is Python by its `.py` extension, or, with `python-extensionless
yes`, by a `#!` line naming python. An unreadable measure is exit 2, never a pass: node or npm missing, fewer files analyzed than
asked, or fewer files than the baseline's `floor` row (`floor<TAB><baseline>:python-files<TAB>N`).

  python3 -m ratchets.py_types check|update [--root DIR] [--range A..B]...    exit 0 holds, 1 violation, 2 could not measure
  python3 -m ratchets.py_types errors [--root DIR]                            every error, `path:line: message  [rule]`, no judgement"""
from __future__ import annotations

import argparse
import os
import sys
from collections import Counter
from typing import Callable, Iterable, List, Optional, Tuple

from ratchets import baseline_ratchet
from ratchets import config
from ratchets import gate_run
from ratchets import py_sources
from ratchets import pyright_run
from ratchets import tool_git
from ratchets.checkout import Checkout

OTHER = "pyright-other"
DEBT_RULES = ("reportUnknown", "reportMissingParameterType", "reportMissingTypeArgument")
HEADER = """# THE STRICT TYPING BASELINE (python3 -m ratchets.py_types update writes it; the `ratchets` CI job holds every push to it).
# Every tracked Python file with strict pyright errors, frozen at today's count:
#   limit          each kind's limit (0): a file without a row holds none (a limit is never raised)
#   @DEBT@  <key>, its annotation debt: missing or unknown parameter types, bare generics. Only falls.
#   pyright-other  <key>, every other error rule: kept at zero, so no row is ever written
# A row may only fall (update records it, no trailer); @ADMISSION@; no exceptions row admits either kind."""
HINT = "annotate it (`python3 -m ratchets.py_types errors` lists each error) / fix the finding (a `pyright-other` error is fixed, never recorded)"


def kind_of(rule: Optional[str], debt: str) -> str:
    """The kind an error of pyright's `rule` counts under: `debt` for annotation debt, else OTHER (an error with no rule, a
    syntax error, is OTHER)."""
    return debt if rule is not None and rule.startswith(DEBT_RULES) else OTHER


def key_of(path: str, key: str) -> str:
    """A file's row key: its path, or (`module`) its name without `.py`."""
    return os.path.basename(path)[:-3] if key == "module" and path.endswith(".py") else path


def rows_of(files: List[str], found: pyright_run.Diagnostics, key: str, debt: str) -> List[gate_run.Row]:
    """The limit rows, then a row for each file and kind with errors (a file with none has no row; only errors count)."""
    asked = set(files)
    per_kind = Counter((kind_of(d.rule, debt), d.file) for d in found.found if d.severity == "error" and d.file in asked)
    kinds = (debt, OTHER)
    return [("limit", kind, 0.0) for kind in kinds] + [
        (kind, key_of(path, key), float(per_kind[(kind, path)])) for kind in kinds for path in files if per_kind[(kind, path)]]


def spec_for(registry: config.Config) -> baseline_ratchet.Spec:
    trailer, debt = registry.setting("pyright-trailer"), registry.setting("pyright-debt-kind")
    admission = f"`{trailer}:` admits a `{debt}` row added or raised, never a `{OTHER}` one" if trailer else "a row added or raised is refused whatever a commit says"
    return baseline_ratchet.Spec(
        title="TYPES", tool="py types", baseline=registry.setting("pyright-baseline"), header=HEADER.replace("@ADMISSION@", admission).replace("@DEBT@", debt.ljust(13)),
        hint=HINT, update_command="python3 -m ratchets.py_types update", held_rows="files with annotation debt",
        trailers={trailer: (debt,)} if trailer else {}, held=lambda _: True, unadmitted=(OTHER,) if trailer else (debt, OTHER))


def roots_of(registry: config.Config) -> List[str]:
    """The `pyright-roots` of the registry; ValueError when it names none (nothing would be measured)."""
    roots = registry.setting("pyright-roots").split()
    if not roots:
        raise ValueError("no `setting pyright-roots` in the registry: the gate would measure nothing")
    return roots


def python_among(tracked: Iterable[str], extensionless: bool, exists: Callable[[str], bool], is_script: Callable[[str], bool]) -> List[str]:
    """The tracked paths that are Python and still files in the tree: a `.py`, or (`extensionless`) a tool whose `#!` names python."""
    return sorted(p for p in set(tracked) if exists(p) and (p.endswith(".py") or (extensionless and is_script(p))))


def tracked_python(git: tool_git.Git, checkout: Checkout) -> List[str]:
    """The tracked Python files under `pyright-roots` that are still files in the tree, sorted."""
    registry = checkout.registry
    return python_among(git.lines("ls-files", "--", *roots_of(registry)), registry.setting("python-extensionless") == "yes",
                        checkout.files.is_file, lambda path: py_sources.is_tool(git, path))


def diagnostics_of(git: tool_git.Git, checkout: Checkout, pyright: Callable[[], pyright_run.Pyright]) -> Tuple[List[str], pyright_run.Diagnostics]:
    """The tracked Python files asked and pyright's diagnostics over them; RuntimeError when it analyzed fewer than asked."""
    files = tracked_python(git, checkout)
    found = pyright().diagnostics(git.root, files, checkout.registry.setting("pyright-config"))
    if found.analyzed < len(files):
        raise RuntimeError(f"pyright analyzed {found.analyzed} of {len(files)} files: the config leaves some out")
    return files, found


def error_lines(found: pyright_run.Diagnostics) -> List[str]:
    return [f"{d.file}:{d.line}: {d.message}" + (f"  [{d.rule}]" if d.rule else "") for d in found.found if d.severity == "error"]


def ratchet_of_gate(git: tool_git.Git, checkout: Checkout, command: str, ranges: List[str],
                    pyright: Callable[[], pyright_run.Pyright] = pyright_run.Pyright.here) -> int:
    files, found = diagnostics_of(git, checkout, pyright)
    rows = rows_of(files, found, checkout.registry.setting("pyright-key"), checkout.registry.setting("pyright-debt-kind"))
    return gate_run.judge(spec_for(checkout.registry), rows, {gate_run.SCANNED: len(files)}, command, ranges, checkout)


def run(git: tool_git.Git, checkout: Checkout, args: argparse.Namespace) -> int:
    """`check`, `update` or `errors` (every error listed, nothing judged)."""
    if args.command != "errors":
        return ratchet_of_gate(git, checkout, args.command, args.range)
    print("\n".join(error_lines(diagnostics_of(git, checkout, pyright_run.Pyright.here)[1])))
    return 0


def main(argv: List[str]) -> int:
    return gate_run.run_in("py types", gate_run.arguments(__doc__, argv, ("check", "update", "errors"), False), run)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
