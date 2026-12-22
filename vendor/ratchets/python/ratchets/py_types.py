"""THE STRICT TYPING RATCHET: strict pyright's errors over the tracked Python under the registry's `pyright-roots`, per file, held to
the registry's `pyright-baseline` (the pinned pyright and its staging are pyright_run.py's, the engine baseline_ratchet.py's).
Every file's errors are counted under two kinds, both with limit 0:

  pyright        <key>   (the registry's `pyright-debt-kind`) ANNOTATION DEBT: a missing or unknown parameter type, a bare generic (reportUnknown*,
                         reportMissingParameterType, reportMissingTypeArgument). Frozen at today's count; a row may only fall.
  pyright-other  <key>   every other error rule (a possibly-None access, a wrong argument type, an unused import, ...). At zero:
                         no row exists, no exception, trailer or `update` admits one. A new finding is fixed in the code.

A row's key is its file (`pyright-key file`) or the file's name without `.py` (`module`). A tracked file holding one of the registry's `pyright-skip-markers`
(self-tests: `_test.py`) is neither checked nor held. The registry's `pyright-trailer` names the
trailer that admits a rise of annotation debt (none by default: a row added or raised is refused whatever a commit says). The
cascade rules (reportUnknownVariableType, -ArgumentType, -MemberType, -LambdaType, reportMissingImports) are the consumer's
warnings in its `pyright-config` and not counted. A tracked file is Python by its `.py` extension, or, with `python-extensionless
yes`, by a `#!` line naming python. An unreadable measure is exit 2, never a pass: node or npm missing, fewer files analyzed than
asked, or fewer files than the baseline's `floor` row (`floor<TAB><baseline>:python-files<TAB>N`). The registry's `pyright-python-env`
names a command whose last stdout line is a directory whose python3 holds the imports the files need (a pinned virtualenv): it goes
first on pyright's PATH. A command that fails or prints nothing leaves PATH as it is (an unresolved import is a warning, not counted).

  python3 -m ratchets.py_types check|update [--root DIR] [--range A..B]...    exit 0 holds, 1 violation, 2 could not measure
  python3 -m ratchets.py_types check --paths FILE                             only the listed files (one a line) are type-checked; every
                                                                              other file keeps its baseline row (a push's own files)
  python3 -m ratchets.py_types errors [--root DIR]                            every error, `path:line: message  [rule]`, no judgement"""
from __future__ import annotations

import argparse
import os
import sys
from collections import Counter
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from ratchets import baseline_ratchet
from ratchets import config
from ratchets import gate_run
from ratchets import py_sources
from ratchets import pyright_run
from ratchets import tool_git
from ratchets import tool_process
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
        trailers={trailer: (debt,)} if trailer else {}, held=lambda _: True, unadmitted=(OTHER,) if trailer else (debt, OTHER),
        # the header's order, with or without a trailer: a registry with one wrote `pyright-other` first, so its baseline's two
        # `limit` rows swapped against one written by another writer on every run
        order=(debt, OTHER))


def roots_of(registry: config.Config) -> List[str]:
    """The `pyright-roots` of the registry; ValueError when it names none (nothing would be measured)."""
    roots = registry.setting("pyright-roots").split()
    if not roots:
        raise ValueError("no `setting pyright-roots` in the registry: the gate would measure nothing")
    return roots


def python_among(tracked: Iterable[str], extensionless: bool, exists: Callable[[str], bool], is_script: Callable[[str], bool],
                 skipped: Sequence[str] = ()) -> List[str]:
    """The tracked paths that are Python and still files in the tree: a `.py`, or (`extensionless`) a tool whose `#!` names python;
    a path holding one of `skipped` (a self-test's marker) is left out."""
    return sorted(p for p in set(tracked) if exists(p) and (p.endswith(".py") or (extensionless and is_script(p)))
                  and not any(marker in p for marker in skipped))


def tracked_python(git: tool_git.Git, checkout: Checkout) -> List[str]:
    """The tracked Python files under `pyright-roots` that are still files in the tree, sorted."""
    registry = checkout.registry
    return python_among(git.lines("ls-files", "--", *roots_of(registry)), registry.setting("python-extensionless") == "yes",
                        checkout.files.is_file, lambda path: py_sources.is_tool(git, path),
                        registry.setting("pyright-skip-markers").split())


class NothingAsked(pyright_run.Pyright):
    """The pyright of a `--paths` run that lists no Python file: nothing to ask, so pyright is not run (it refuses an empty run)."""

    def __init__(self) -> None:  # no files, no processes
        pass

    def diagnostics(self, checkout: str, files: Sequence[str], config: str) -> pyright_run.Diagnostics:
        return pyright_run.Diagnostics([], 0)


def asked_among(files: List[str], paths: Optional[Sequence[str]]) -> List[str]:
    """The files pyright is asked about: all of them, or (`paths`, a push's own files) those among them."""
    return files if paths is None else [p for p in files if p in set(paths)]


def pyright_for(asked: Sequence[str], pyright: Callable[[], pyright_run.Pyright]) -> Callable[[], pyright_run.Pyright]:
    """What makes the pyright of a run: the given one, or (nothing asked) one that is not run."""
    return pyright if asked else NothingAsked


def last_line(done: tool_process.Captured) -> str:
    """The last line a command printed ("" when it failed or printed none)."""
    lines = done.stdout.strip().splitlines()
    return lines[-1] if done.code == 0 and lines else ""


def python_directory(checkout: Checkout, runner_of: Callable[[], tool_process.Runner] = tool_process.SubprocessRunner) -> str:
    """The directory the registry's `pyright-python-env` command prints last ("" with no such setting, or when it fails or prints
    none): an empty setting runs `true`, which prints nothing."""
    command = checkout.registry.setting("pyright-python-env") or "true"
    return last_line(runner_of().capture(tool_process.Command(["sh", "-c", command], tool_process.environment(), cwd=checkout.files.base, stderr_through=True)))


def all_analyzed(found: pyright_run.Diagnostics, asked: Sequence[str]) -> pyright_run.Diagnostics:
    """`found`, unless pyright analyzed fewer files than asked (RuntimeError: the config leaves some out)."""
    if found.analyzed < len(asked):
        raise RuntimeError(f"pyright analyzed {found.analyzed} of {len(asked)} files: the config leaves some out")
    return found


def asked_diagnostics(git: tool_git.Git, checkout: Checkout, pyright: Callable[[], pyright_run.Pyright],
                      paths: Optional[Sequence[str]] = None,
                      runner_of: Callable[[], tool_process.Runner] = tool_process.SubprocessRunner
                      ) -> Tuple[List[str], List[str], pyright_run.Diagnostics]:
    """Every tracked Python file, those asked (all, or `paths`' among them: a push's own) and pyright's diagnostics over the asked."""
    files = tracked_python(git, checkout)
    asked = asked_among(files, paths)
    tool = pyright_for(asked, pyright)().using(python_directory(checkout, runner_of))
    return files, asked, all_analyzed(tool.diagnostics(git.root, asked, checkout.registry.setting("pyright-config")), asked)


def diagnostics_of(git: tool_git.Git, checkout: Checkout, pyright: Callable[[], pyright_run.Pyright]) -> Tuple[List[str], pyright_run.Diagnostics]:
    """The tracked Python files asked and pyright's diagnostics over them; RuntimeError when it analyzed fewer than asked."""
    files, _, found = asked_diagnostics(git, checkout, pyright)
    return files, found


def error_lines(found: pyright_run.Diagnostics) -> List[str]:
    return [f"{d.file}:{d.line}: {d.message}" + (f"  [{d.rule}]" if d.rule else "") for d in found.found if d.severity == "error"]


def carried_rows(spec: baseline_ratchet.Spec, baseline: str, asked_keys: Iterable[str], debt: str) -> List[gate_run.Row]:
    """The baseline's annotation-debt rows of the files a `--paths` run did not ask: nothing in the push can have moved them (the
    other kind has no row to carry)."""
    asked = set(asked_keys)
    return [(kind, key, value) for (kind, key), value in spec.read(baseline).items() if kind == debt and key not in asked]


def judged_rows(spec: baseline_ratchet.Spec, baseline: str, asked: List[str], found: pyright_run.Diagnostics, registry: config.Config,
                partial: bool) -> List[gate_run.Row]:
    """The asked files' rows, and (a `partial` run) the baseline's debt rows of the others."""
    key, debt = registry.setting("pyright-key"), registry.setting("pyright-debt-kind")
    rows = rows_of(asked, found, key, debt)
    return rows + carried_rows(spec, baseline, [key_of(p, key) for p in asked], debt) if partial else rows


def ratchet_of_gate(git: tool_git.Git, checkout: Checkout, command: str, ranges: List[str],
                    pyright: Callable[[], pyright_run.Pyright] = pyright_run.Pyright.here, paths: Optional[Sequence[str]] = None,
                    runner_of: Callable[[], tool_process.Runner] = tool_process.SubprocessRunner) -> int:
    files, asked, found = asked_diagnostics(git, checkout, pyright, paths, runner_of)
    spec = spec_for(checkout.registry)
    rows = judged_rows(spec, checkout.files.read_text_or(spec.baseline, ""), asked, found, checkout.registry, paths is not None)
    return gate_run.judge(spec, rows, {gate_run.SCANNED: len(files)}, command, ranges, checkout)


def paths_in(text: str) -> List[str]:
    """The paths of a --paths file: one a line, blank lines left out."""
    return [line.strip() for line in text.splitlines() if line.strip()]


def check_all(git: tool_git.Git, checkout: Checkout, args: argparse.Namespace) -> int:
    return ratchet_of_gate(git, checkout, args.command, args.range)


def check_paths(git: tool_git.Git, checkout: Checkout, args: argparse.Namespace) -> int:
    return ratchet_of_gate(git, checkout, args.command, args.range, pyright_run.Pyright.here, paths_in(checkout.files.read_text(args.paths)))


def refuse_partial_update(git: tool_git.Git, checkout: Checkout, args: argparse.Namespace) -> int:
    raise ValueError("--paths judges only some files: `check` takes it, `update` would record a partial measure")


def list_errors(git: tool_git.Git, checkout: Checkout, args: argparse.Namespace) -> int:
    """`errors`: every error listed, nothing judged."""
    print("\n".join(error_lines(diagnostics_of(git, checkout, pyright_run.Pyright.here)[1])))
    return 0


COMMANDS: Dict[Tuple[str, bool], Callable[[tool_git.Git, Checkout, argparse.Namespace], int]] = {
    ("check", False): check_all, ("check", True): check_paths, ("update", False): check_all, ("update", True): refuse_partial_update,
    ("errors", False): list_errors, ("errors", True): list_errors}


def run(git: tool_git.Git, checkout: Checkout, args: argparse.Namespace) -> int:
    """`check`, `update` or `errors`, with or without `--paths`."""
    return COMMANDS[(args.command, args.paths is not None)](git, checkout, args)


def main(argv: List[str]) -> int:
    return gate_run.run_in("py types", gate_run.arguments(__doc__, argv, ("check", "update", "errors"), False, True), run)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
