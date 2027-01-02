"""THE MUTATION REPORT the `surviving-mutants` gate reads (mutants_gate.py): the mutation-testing-elements JSON schema
(https://github.com/stryker-mutator/mutation-testing-elements), which stryker4s (`stryker4sReporters`/`reporters: ["json"]`
in stryker4s.conf writes `target/stryker4s-report/<timestamp>/report.json`), StrykerJS and mutmut-compatible tools write:

  {"schemaVersion": "2", "projectRoot": "<absolute>", "files": {"<path relative to projectRoot>": {"mutants": [{"status": ...}]}}}

Checked against the report stryker4s 0.16.1 wrote for a Scala 2.13 project (schemaVersion "2", a file with no mutant listed with
`"mutants": []`). A mutant that SURVIVED or has NO COVERAGE is a case no test notices; every other status (Killed, Timeout,
CompileError, RuntimeError, Ignored) is not counted. A report with a Pending mutant is unfinished: ValueError. A report with no
`files` object, or a status it does not know, is a ValueError naming it (could not measure)."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Tuple

SURVIVING = ("Survived", "NoCoverage")
NOT_SURVIVING = ("Killed", "Timeout", "CompileError", "RuntimeError", "Ignored")


@dataclass(frozen=True)
class Entry:
    candidates: Tuple[str, ...]   # where the file may be: absolute paths, or paths relative to the report's place
    surviving: int
    errored: int = 0   # RuntimeError mutants: no verdict of any test


def count_of(path: str, mutants: Any) -> int:
    """The surviving mutants of one file (the errors of `statuses_of`)."""
    return sum(1 for s in statuses_of(path, mutants) if s in SURVIVING)


def statuses_of(path: str, mutants: Any) -> List[str]:
    """The statuses of one file's mutants (ValueError for a mutant list that is none, or a status the schema lacks)."""
    if not isinstance(mutants, list):
        raise ValueError(f"{path}: `mutants` is not a list")
    statuses = [m.get("status") if isinstance(m, dict) else None for m in mutants]
    unknown = sorted({str(s) for s in statuses if s not in SURVIVING + NOT_SURVIVING})
    if unknown:
        raise ValueError(f"{path}: mutant status {', '.join(unknown)} (unfinished or not of the schema)")
    return [str(s) for s in statuses]


def document_of(text: str) -> Dict[str, Any]:
    """The report's JSON object, its `files` a dict of file objects; ValueError for unreadable JSON or a document of another shape."""
    try:
        document: Any = json.loads(text)
    except ValueError as e:
        raise ValueError(f"unreadable JSON: {e}") from None
    files: Any = document.get("files") if isinstance(document, dict) else None
    if not isinstance(files, dict):
        raise ValueError("no `files` object: not a mutation-testing-elements report")
    bad = sorted(path for path, body in files.items() if not isinstance(body, dict))
    if bad:
        raise ValueError(f"{', '.join(bad)}: not a file object of the schema")
    return document


def entries_of(text: str) -> List[Entry]:
    """The files of one mutation report, each with its surviving and no-coverage mutants (its projectRoot, when absolute, first
    among the paths it may be at); ValueError for unreadable JSON or a document of another shape."""
    document = document_of(text)
    root = document.get("projectRoot")
    base = root if isinstance(root, str) and os.path.isabs(root) else ""
    return [entry_of(base, path, statuses_of(path, body.get("mutants"))) for path, body in sorted(document["files"].items())]


def entry_of(base: str, path: str, statuses: List[str]) -> Entry:
    candidates = ((os.path.join(base, path),) if base else ()) + (path,)
    return Entry(candidates, sum(1 for s in statuses if s in SURVIVING), statuses.count("RuntimeError"))
