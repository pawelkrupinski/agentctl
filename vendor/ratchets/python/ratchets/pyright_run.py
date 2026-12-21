"""STRICT PYRIGHT, PINNED: the pyright of the library's `node/pyright/` package (its lock), installed by `npm ci` ONCE per lock
OUTSIDE the checkout (js_tools.Toolchain's cache: `$RATCHETS_TOOL_CACHE`, else `$XDG_CACHE_HOME/ratchets`, in `pyright/<lock
hash>`), shared by every worktree, and run over the files asked under the checkout's own pyright config. The measure of py_types.py.

  Pyright.here().diagnostics(checkout, files, config)   pyright's diagnostics over `files` (relative paths), as `Diagnostics`

A file pyright would not read in place (no `.py` extension, or under a hidden directory its built-in `**/.*` exclusion skips) is
copied as `staged__<path>.extensionless.py` into a scratch directory for its own run, never into the checkout, with its own
directory and the checkout on the extra paths so its imports resolve as the tool's do; its diagnostics come back under its own
name. The run drops PYTHONPATH: pyright resolves imports through it, so the verdict would depend on the caller. No node, no npm
(while the tools are not installed), a failed install, an unreadable report, nothing asked or a run that analyzed fewer files
than asked is a RuntimeError (could not measure: the gate exits 2)."""
from __future__ import annotations

import copy
import json
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ratchets import js_tools
from ratchets import tool_process
from ratchets.seams.tool_files import Files

SOURCES = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "node", "pyright")
STAGED = ".extensionless.py"
RUN_SECONDS = 300.0  # pyright takes seconds over a repository's scripts; a run past this is hung


@dataclass(frozen=True)
class Diagnostic:
    file: str            # relative to the checkout
    severity: str        # pyright's: error, warning, information
    rule: Optional[str]  # None for a syntax error
    line: int = 0        # 1-based
    message: str = ""    # its first line


@dataclass(frozen=True)
class Diagnostics:
    found: List[Diagnostic]
    analyzed: int  # files pyright says it looked at, over every run


def needs_staging(file: str) -> bool:
    """A file pyright would not read in place: one with no .py extension, or under a hidden directory (`.claude/hooks`)."""
    return not file.endswith(".py") or any(part.startswith(".") for part in file.split("/"))


def staged_copies(scratch: str, files: Sequence[str]) -> Dict[str, str]:
    """copy (a path in `scratch`) -> original (relative to the checkout) for each of `files` that `needs_staging`."""
    return {os.path.join(scratch, "staged__" + f.replace(os.sep, "__") + STAGED): f for f in files if needs_staging(f)}


def staged_config(checkout: str, config: Mapping[str, Any], staged: Mapping[str, str]) -> Dict[str, Any]:
    """The checkout's config as one placed in the scratch directory: its extra paths made absolute, with each staged original's
    directory and the checkout added, where the tool's own imports resolve."""
    originals = sorted({os.path.dirname(os.path.join(checkout, original)) for original in staged.values()})
    paths = [os.path.join(checkout, p) for p in config.get("extraPaths", [])]
    return {**config, "extraPaths": paths + originals + [checkout]}


def required_files(files: Sequence[str]) -> Sequence[str]:
    """`files`, unless none were asked: an empty run is no verdict."""
    if not files:
        raise RuntimeError("pyright: no file to check")
    return files


def required_directory(path: str) -> str:
    """The checkout's real path, unless it is none (`Files.physical` answers "" for a path that is no directory)."""
    if not path:
        raise RuntimeError("pyright: the checkout is no directory")
    return path


def report_of(done: tool_process.Captured) -> Mapping[str, Any]:
    """pyright's JSON report of a finished run (exit 0 or 1: findings or none); RuntimeError for any other exit or no report."""
    if done.code not in (0, 1):
        raise RuntimeError(f"pyright exited {done.code}: {(done.stderr or done.stdout).strip()[-400:]}")
    try:
        return json.loads(done.stdout)
    except ValueError:
        raise RuntimeError(f"pyright printed no JSON report: {done.stdout[-200:]!r}") from None


def without_pythonpath(env: Mapping[str, str]) -> Dict[str, str]:
    """`env` as pyright runs under it: PYTHONPATH is how it would resolve imports, so the verdict would depend on the caller."""
    return {name: value for name, value in env.items() if name != "PYTHONPATH"}


def with_python_directory(env: Mapping[str, str], directory: str) -> Dict[str, str]:
    """`env` as pyright runs under it: PYTHONPATH dropped, and `directory` (whose python3 holds the consumer's imports) first on PATH."""
    run_env = without_pythonpath(env)
    return {**run_env, "PATH": directory + os.pathsep + run_env.get("PATH", "")} if directory else run_env


def merged(reports: Sequence[Mapping[str, Any]], checkout: str, staged: Mapping[str, str]) -> Diagnostics:
    """The diagnostics of every run's report (a staged copy's under its original's name), and how many files they analyzed."""
    found = [diagnostic_of(raw, checkout, staged) for report in reports for raw in report.get("generalDiagnostics", [])]
    return Diagnostics(found, sum(report.get("summary", {}).get("filesAnalyzed", 0) for report in reports))


def diagnostic_of(raw: Mapping[str, Any], checkout: str, staged: Mapping[str, str]) -> Diagnostic:
    lines = (raw.get("message") or "").splitlines() or [""]
    return Diagnostic(staged.get(raw["file"]) or os.path.relpath(raw["file"], checkout), raw["severity"], raw.get("rule"),
                      raw.get("range", {}).get("start", {}).get("line", -1) + 1, lines[0])


class Pyright:
    """The pinned pyright, over the files and processes handed in (a test hands in fakes). `python_directory` ("" for none) is the
    directory whose python3 holds the imports the files need: first on PATH for each run (`using` names it)."""

    python_directory = ""

    def __init__(self, files: Files, runner: tool_process.Runner, env: Mapping[str, str], sources: str = SOURCES) -> None:
        self.files, self.runner, self.env = files, runner, env
        self.toolchain = js_tools.Toolchain(files, runner, env, sources)

    @classmethod
    def here(cls) -> "Pyright":
        return cls(Files.here(), tool_process.SubprocessRunner(), tool_process.environment())

    def using(self, python_directory: str) -> "Pyright":
        """This pyright, its runs put `python_directory` first on PATH ("" leaves PATH as it is)."""
        clone = copy.copy(self)
        clone.python_directory = python_directory
        return clone

    def entry(self) -> str:
        """The pinned pyright's entry script, installed first when absent (node and npm needed once)."""
        installed = os.path.join(self.toolchain.cache_root(), "pyright", self.toolchain.lock_key())
        entry = os.path.join(installed, "node_modules", "pyright", "index.js")
        if not self.files.is_file(entry):
            self.install(installed)
        if not self.files.is_file(entry):
            raise RuntimeError(f"pyright did not install in {installed}")
        return entry

    def install(self, installed: str) -> None:
        problems = [f"{name} is not installed" for name in ("node", "npm") if not self.toolchain.tool_present(name)]
        if problems:
            raise RuntimeError("pyright: " + "; ".join(problems) + " (needed once, to install the pinned pyright): brew install node")
        self.toolchain.install(installed)

    def run(self, checkout: str, entry: str, files: Sequence[str], project: str) -> Mapping[str, Any]:
        """pyright's --outputjson report over `files` under the config `project`; PYTHONPATH dropped, `python_directory` first on PATH."""
        argv = ["node", entry, "--outputjson", "--project", project, *files]
        return report_of(self.runner.capture(tool_process.Command(argv, with_python_directory(self.env, self.python_directory), cwd=checkout, timeout=RUN_SECONDS)))

    def runs(self, checkout: str, scratch: str, files: Sequence[str], staged: Mapping[str, str],
             config: str) -> List[Tuple[Sequence[str], str]]:
        """The pyright runs over `files`, each (its files, its config): the files read in place under the checkout's config, the
        staged copies under a config of the scratch directory."""
        name = os.path.basename(config)
        plain = [f for f in files if not needs_staging(f)]
        runs: List[Tuple[Sequence[str], str]] = [(plain, os.path.join(checkout, config))] if plain else []
        if staged:
            for copy, original in staged.items():
                self.files.copy_file(os.path.join(checkout, original), copy)
            text = self.files.read_text(os.path.join(checkout, config))
            self.files.write_text(os.path.join(scratch, name), json.dumps(staged_config(checkout, json.loads(text), staged)))
            runs.append((sorted(staged), os.path.join(scratch, name)))
        return runs

    def diagnostics(self, checkout: str, files: Sequence[str], config: str) -> Diagnostics:
        """Pyright's diagnostics over `files` (relative to `checkout`) under `config` (relative too). Nothing asked is an
        error as well: an empty run is no verdict."""
        required_files(files)
        checkout = required_directory(self.files.physical(checkout))  # pyright reports real paths; the staged config names paths under it
        entry = self.entry()
        with self.files.scratch("pyright-staged-") as scratch:
            staged = staged_copies(scratch, files)
            reports = [self.run(checkout, entry, group, project) for group, project in self.runs(checkout, scratch, files, staged, config)]
        return merged(reports, checkout, staged)
