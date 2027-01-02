"""PIT'S mutations.xml AS THE MUTATION REPORT the `surviving-mutants` gate reads (mutants_gate.py, mutation_report.py): the
mutation-testing-elements schema, so a Kotlin or Java project mutated by PIT is held like a stryker4s or StrykerJS one.

  python3 -m ratchets.pit_report [--log-call=a/b/FileKt::function]... <checkout> <out.json> <mutations.xml>=<source root>[=<classes root>] ...

Each source root and classes root is relative to the checkout; the reports and `out.json` to the working directory. A TIMED_OUT
mutant is Timeout (detected, as in the JS reports). Not counted, as the compiler's own code or as a log line below ERROR -- a
mutant of these that survives or has no coverage is Ignored, one a test killed stays Killed:

- one removing a call the Kotlin compiler writes (a null check of `kotlin.jvm.internal.Intrinsics`, a resumed coroutine's
  `ResultKt.throwOnFailure`);
- one removing a call `--log-call` names, as the XML writes it after `removed call to ` (off by default: name only what logs
  below ERROR);
- with the compiled classes (a directory of .class files by package): the kinds pit_compiled.py reads from the bytecode, a
  return of `Unit` and the comparison with COROUTINE_SUSPENDED after a suspending call. Without them both stay counted.

A mutant in a class the compiler copied from an inline function (`$$inlined$`) is left out: it is no source of the project's.

Exit 2: a report that cannot be converted (unreadable XML, an unknown status, no mutant, a mutated file under no source root,
a class missing under its classes root or not the one the report was made from)."""
from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from ratchets.pit_compiled import CompiledClasses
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


# what a mutant no test killed may be ignored for; a killed one keeps its status
UNNOTICED = ("SURVIVED", "NO_COVERAGE")
LOG_CALL = "--log-call="


@dataclass(frozen=True)
class Judging:
    """What decides a mutant no test killed is not counted, beside the compiler's calls."""
    log_calls: Tuple[str, ...] = ()   # descriptions of removed log calls
    classes: Optional[CompiledClasses] = field(default=None, compare=False)

    def ignores(self, element: ET.Element, description: str) -> bool:
        # the classes are read first: ones that do not match the report are refused whatever the description says
        written = self.classes is not None and self.classes.compiler_written(element)
        return written or description.startswith(COMPILER_CALLS) or description in self.log_calls


@dataclass(frozen=True)
class Mutant:
    path: str
    line: int
    mutator: str
    description: str
    status: str


def status_of(element: ET.Element, description: str, judging: Judging = Judging()) -> str:
    status = element.get("status", "")
    if status not in STATUSES:
        raise ValueError(f"unknown PIT status {status!r}")
    # judged for a killed mutant too, so stale classes are refused on every run and not on the first survivor
    ignored = judging.ignores(element, description)
    return "Ignored" if ignored and status in UNNOTICED else STATUSES[status]


def mutant_of(element: ET.Element, source_of: Callable[[str], str], judging: Judging = Judging()) -> Mutant:
    """One `<mutation>`; `source_of` turns its package path (`a/b/File.kt`) into the checkout's path."""
    package = element.findtext("mutatedClass", "").split(".")[:-1]
    description = element.findtext("description", "")
    return Mutant(
        path=source_of(str(PurePosixPath(*package, element.findtext("sourceFile", "")))),
        line=int(element.findtext("lineNumber", "0")),
        mutator=element.findtext("mutator", "").rsplit(".", 1)[-1],
        description=description,
        status=status_of(element, description, judging),
    )


def mutants_of(xml: str, source_of: Callable[[str], str], judging: Judging = Judging()) -> List[Mutant]:
    found = [mutant_of(element, source_of, judging) for element in ET.fromstring(xml).iter("mutation")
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


@dataclass(frozen=True)
class Report:
    xml: str
    source_root: str
    classes_root: str = ""  # none: the compiled kinds stay counted


def report_named(argument: str) -> Report:
    parts = argument.split("=")
    if len(parts) not in (2, 3) or not all(parts):
        raise ValueError("name each report as <mutations.xml>=<source root>[=<classes root>]")
    return Report(*parts)


def classes_under(files: Files, checkout: str, root: str) -> Optional[CompiledClasses]:
    if not root:
        return None
    return CompiledClasses(lambda path: files.read_bytes(files.path(checkout, str(PurePosixPath(root, path)))))


def mutants_in(files: Files, checkout: str, report: Report, log_calls: Tuple[str, ...]) -> List[Mutant]:
    judging = Judging(log_calls, classes_under(files, checkout, report.classes_root))
    return mutants_of(files.read_text(report.xml), source_under(files, checkout, report.source_root), judging)


def convert(files: Files, arguments: Sequence[str]) -> None:
    log_calls = tuple(f"removed call to {a.removeprefix(LOG_CALL)}" for a in arguments if a.startswith(LOG_CALL))
    named = [a for a in arguments if not a.startswith(LOG_CALL)]
    if len(named) < 3 or any(a.startswith("--") for a in named):
        raise ValueError("usage: pit_report [--log-call=CALL]... <checkout> <out> <mutations.xml>=<source root>[=<classes root>] ...")
    checkout, out = files.path(named[0]), named[1]
    mutants = [mutant for report in map(report_named, named[2:]) for mutant in mutants_in(files, checkout, report, log_calls)]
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
