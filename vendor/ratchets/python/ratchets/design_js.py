"""THE JS/TS MODULES, from one of two readers. With a `design-modules js <command>` row, a consumer's own extractor: the command
(run from the checkout's root) prints a JSON array. Without one, the library's: report.js over the checkout being measured, the
areas those of the `quality-language js` row's `areas=` file, its modules.json, self-tests left out and narrowed by any
`design-source js:` rows. Either way one object per held file, the facts the general rule core reads (model.Module):

  path, names [{kind, name, publicDefs, line}], effects {kind: count}, importIo, state [..], statefulTypes [..],
  abstractTypes, optionalBooleans, imports [path..], references [[module, name]..], globals [..], globalCallsAtLoad {name: count},
  functions [{name, line, effects, calls, cyclomatic, dispatch [{call, branches, arms, before}], localCalls, globalCalls,
  importCalls, choices [{kind, branches, candidates}]}]

A command or report that exits non-zero, or a command that prints no array, is an error (exit 2): never an empty measurement."""
from __future__ import annotations

import json
import os
import re
import shlex
from typing import Any, Dict, FrozenSet, List, Set, Tuple

from ratchets import js_quality
from ratchets import rules_table
from ratchets import tool_git
from ratchets import tool_process
from ratchets.js_tools import Toolchain
from ratchets.model import CHOICE_KINDS, Choice, DispatchHead, Function, Module, Name
from ratchets.quality_languages import LanguageRow
from ratchets.seams.tool_files import Files

Modules = Dict[str, Module]
SELF_TEST = re.compile(r"[./](test|spec)\.[cm]?[jt]sx?$")


def strings(row: Dict[str, Any], key: str) -> Tuple[str, ...]:
    """The strings a facts row lists under `key` (none when the extractor wrote none)."""
    return tuple(str(v) for v in row.get(key) or ())


def counts(row: Dict[str, Any], key: str) -> Dict[str, int]:
    """The name -> count map a facts row holds under `key` (empty when the extractor wrote none)."""
    return {str(k): int(v) for k, v in (row.get(key) or {}).items()}


def function_of(f: Dict[str, Any]) -> Function:
    dispatch = tuple(DispatchHead(str(h["call"]), int(h["branches"]), tuple(tuple(str(c) for c in arm) for arm in h["arms"]),
                                  strings(h, "before")) for h in f.get("dispatch") or ())
    return Function(str(f["name"]), int(f["line"]), counts(f, "effects"), frozenset(strings(f, "calls")), int(f["cyclomatic"]),
                    dispatch, frozenset(strings(f, "localCalls")), frozenset(strings(f, "globalCalls")),
                    frozenset(strings(f, "importCalls")), tuple(choice_of(c) for c in f.get("choices") or ()))


def choice_of(c: Dict[str, Any]) -> Choice:
    """One `choices` entry (an extractor that writes none leaves the function's decisions as they were); ValueError for a kind
    the model does not know."""
    kind = str(c["kind"])
    if kind not in CHOICE_KINDS:
        raise ValueError(f"a choice of kind {kind!r}: not one of {', '.join(CHOICE_KINDS)}")
    return Choice(kind, int(c["branches"]), strings(c, "candidates"))


def module_of(row: Dict[str, Any], known: FrozenSet[str], added: Set[str]) -> Module:
    path = str(row["path"])
    return Module(
        language="js", path=path, package=os.path.dirname(path),
        names=tuple(Name(str(n["kind"]), str(n["name"]), int(n["publicDefs"]), int(n["line"])) for n in row["names"]),
        effects=counts(row, "effects"), import_io=int(row["importIo"]),
        state=tuple(row["state"]), stateful_types=tuple(row["statefulTypes"]),
        abstract_types=int(row["abstractTypes"]), optional_booleans=int(row.get("optionalBooleans", 0)),
        imports=frozenset(t for t in row["imports"] if t in known), new=path in added,
        functions=tuple(function_of(f) for f in row.get("functions", ())),
        references=frozenset((str(m), str(n)) for m, n in row.get("references", ())),
        globals=strings(row, "globals"), global_calls_at_load=counts(row, "globalCallsAtLoad"))


def modules_of(text: str, added: Set[str]) -> Modules:
    """The modules of the extractor's JSON (it leaves out the self-tests), imports kept among the files it lists."""
    parsed: Any = json.loads(text)
    if not isinstance(parsed, list):
        raise ValueError("not a JSON array")
    rows: List[Dict[str, Any]] = parsed
    known = frozenset(str(r["path"]) for r in rows)
    return {str(r["path"]): module_of(r, known, added) for r in rows}


def output_of(git: tool_git.Git, command: str) -> str:
    """What the extractor `command` prints, run from the checkout `git` reads; a non-zero exit is an error."""
    done = git.runner.capture(tool_process.Command(shlex.split(command), git.env, cwd=git.root))
    if done.code != 0:
        raise RuntimeError(f"design-modules js `{command}` exited {done.code}: {done.stderr.strip()[-400:]}")
    return done.stdout


def parsed(command: str, text: str, added: Set[str]) -> Modules:
    """The modules `command` printed; ValueError when the text is no module facts array."""
    try:
        return modules_of(text, added)
    except (ValueError, KeyError, TypeError) as e:
        raise ValueError(f"design-modules js `{command}`: its output is no module facts array ({e!r})") from None


def read(git: tool_git.Git, command: str, added: Set[str]) -> Modules:
    """The modules the extractor `command` prints, run from the checkout `git` reads."""
    return parsed(command, output_of(git, command), added)


def reported(git: tool_git.Git, files: Files, rules: rules_table.Rules, row: LanguageRow, added: Set[str]) -> Modules:
    """The modules the library's report reads in the checkout `git` reads (a detached worktree of a commit included), its areas
    file and rules those of `files`' checkout; self-tests left out."""
    toolchain = Toolchain.here()
    with files.scratch("design-js-") as scratch:
        out = js_quality.report(toolchain, files, rules, row, git.root, scratch)
        modules = parsed("report.js", files.read_text(os.path.join(out, "modules.json")), added)
    return {path: module for path, module in modules.items() if not SELF_TEST.search(path)}
