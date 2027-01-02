"""PIT'S mutations.xml AS THE MUTATION REPORT the `surviving-mutants` gate reads (mutants_gate.py, mutation_report.py): the
mutation-testing-elements schema, so a Kotlin or Java project mutated by PIT is held like a stryker4s or StrykerJS one.

  python3 -m ratchets.pit_report <checkout> <out.json> <mutations.xml>=<source root> ...

Each source root is relative to the checkout; the report's paths and `out.json` to the working directory. A TIMED_OUT mutant is
Timeout (detected, as in the JS reports). The compiler's own code is not counted:

- a mutant that removes a call the Kotlin compiler writes (a null check of `kotlin.jvm.internal.Intrinsics`, a resumed
  coroutine's `ResultKt.throwOnFailure`) and survives, or has no coverage, is Ignored; one a test killed stays Killed;
- a mutant in a class the compiler copied from an inline function (`$$inlined$`) is left out: it is no source of the project's.

KEPT, though compiler-made: a suspend function's `replaced return value with null` where it returns Unit, and the negated
comparison with COROUTINE_SUSPENDED after a suspending call. The XML names neither: the method's signature says Object either
way, and the condition reads as any other on its line.

Exit 2: a report that cannot be converted (unreadable XML, an unknown status, no mutant, a mutated file under no source root)."""
from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Callable, Dict, List, Sequence, Tuple

from ratchets.seams.tool_files import Files

STATUSES: Dict[str, str] = {
    "KILLED": "Killed",
    "SURVIVED": "Survived",
    "NO_COVERAGE": "NoCoverage",
    "TIMED_OUT": "Timeout",
    "NON_VIABLE": "CompileError",
    "MEMORY_ERROR": "RuntimeError",
    "RUN_ERROR": "RuntimeError",
    # the gate refuses a report with one of these: the run did not finish
    "NOT_STARTED": "Pending",
    "STARTED": "Pending",
}
# PIT's own `avoidCallsTo` is no substitute: it also drops the mutants around the call
COMPILER_CALLS = ("removed call to kotlin/jvm/internal/Intrinsics::", "removed call to kotlin/ResultKt::throwOnFailure")


@dataclass(frozen=True)
class Mutant:
    path: str
    line: int
    mutator: str
    description: str
    status: str


def status_of(element: ET.Element, description: str) -> str:
    status = element.get("status", "")
    if status not in STATUSES:
        raise ValueError(f"unknown PIT status {status!r}")
    if description.startswith(COMPILER_CALLS) and status in ("SURVIVED", "NO_COVERAGE"):
        return "Ignored"
    return STATUSES[status]


def mutant_of(element: ET.Element, source_of: Callable[[str], str]) -> Mutant:
    """One `<mutation>`; `source_of` turns its package path (`a/b/File.kt`) into the checkout's path."""
    package = element.findtext("mutatedClass", "").split(".")[:-1]
    description = element.findtext("description", "")
    return Mutant(
        path=source_of(str(PurePosixPath(*package, element.findtext("sourceFile", "")))),
        line=int(element.findtext("lineNumber", "0")),
        mutator=element.findtext("mutator", "").rsplit(".", 1)[-1],
        description=description,
        status=status_of(element, description),
    )


def mutants_of(xml: str, source_of: Callable[[str], str]) -> List[Mutant]:
    found = [mutant_of(element, source_of) for element in ET.fromstring(xml).iter("mutation")
             if "$$inlined$" not in element.findtext("mutatedClass", "")]
    if not found:
        raise ValueError("no mutation in the report")
    return found


def report_of(mutants: Sequence[Mutant], project_root: str) -> Dict[str, object]:
    files: Dict[str, List[Dict[str, object]]] = {}
    for number, mutant in enumerate(mutants):
        line = {"line": max(mutant.line, 1), "column": 1}
        files.setdefault(mutant.path, []).append({
            "id": str(number), "mutatorName": mutant.mutator, "description": mutant.description,
            "location": {"start": line, "end": line}, "status": mutant.status})
    return {"schemaVersion": "2", "thresholds": {"high": 80, "low": 60}, "projectRoot": project_root,
            "files": {path: {"language": "kotlin" if path.endswith(".kt") else "java", "mutants": found}
                      for path, found in sorted(files.items())}}


def source_under(files: Files, checkout: str, root: str) -> Callable[[str], str]:
    def source_of(package_path: str) -> str:
        relative = str(PurePosixPath(root, package_path))
        if not files.is_file(files.path(checkout, relative)):
            raise ValueError(f"{package_path}: not under {root}")
        return relative
    return source_of


def pairs_of(arguments: Sequence[str]) -> List[Tuple[str, str]]:
    pairs = [argument.partition("=") for argument in arguments]
    if not pairs or any(not root for _, _, root in pairs):
        raise ValueError("name each report as <mutations.xml>=<source root>")
    return [(report, root) for report, _, root in pairs]


def convert(files: Files, arguments: Sequence[str]) -> None:
    if len(arguments) < 2:
        raise ValueError("usage: pit_report <checkout> <out.json> <mutations.xml>=<source root> ...")
    checkout, out = files.path(arguments[0]), arguments[1]
    mutants = [mutant for report, root in pairs_of(arguments[2:])
               for mutant in mutants_of(files.read_text(report), source_under(files, checkout, root))]
    files.write_text(out, json.dumps(report_of(mutants, checkout)))


def run(files: Files, arguments: Sequence[str]) -> int:
    try:
        convert(files, arguments)
    except (OSError, ValueError, ET.ParseError) as error:
        print(f"pit_report: could not convert: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(run(Files.here(), sys.argv[1:]))
