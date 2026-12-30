"""THE SCALA WARNINGS RATCHET: the warnings a Scala 3 compile reported (scalac's lints and WartRemover's warts), counted per kind
and source file, held to the registry's `scala-warnings-baseline` (the judgement is the engine baseline_ratchet.py's). A consumer
turns stricter checks on AS WARNINGS in a compile of its own (README "Scala warnings": a `lint` configuration beside Compile, so
its everyday compile keeps -Werror), and `<module> / <configuration> / ratchetsWarnings` (sbt/RatchetsExport.scala) writes what
that compile reported, as Zinc recorded it, to `target/ratchets/<module>[.<configuration>].warnings.tsv`:

    ratchets-warnings<TAB>1                       first line; the format's version (any other is refused)
    module<TAB><id>
    source<TAB><path>                             each source the compile read (the vacuity floor's count)
    warning<TAB><path><TAB><line><TAB><message>   each warning: its message's first line

Every kind's limit is 0 and its rows are frozen at today's count: a file's row may only fall, a file with none may gain none.
A warning that is right but whose alternative is worse (a reflection cast, a null a Java API requires, an enum name as a wire form, a
guard-clause return) is kept on purpose instead: a dated row `<kind> <file> <added> <why> <limit>` of the registry's
`scala-warnings-exceptions` table (the library's one exception model, exemptions.py) keeps up to `limit` warnings of that kind in that
file out of the baseline. More is GREW, fewer is refused until the limit is lowered, none left is stale (strike the row); the why is
held by the one reason lint every table shares.

  wart-<name>         a WartRemover wart, by its name in kebab case (`[wartremover:OptionPartial]` is `wart-option-partial`),
                      every wart WartRemover 3.6.3 has for Scala 3 (WARTS); a wart it does not name (a custom one) is `wart-other`
  unused-<choice>     -Wunused, by its choice: imports, privates, locals, explicits, implicits, patvars
  value-discard       -Wvalue-discard ("discarded non-Unit value of type ...")
  nonunit-statement   -Wnonunit-statement ("unused value of type ...")
  safe-init           -Wsafe-init (the initialization checker's "Access non-initialized ...", "... Calling trace:", ...)
  infer-union         -Winfer-union (E225: "A type argument was inferred to be union type Int | String")
  unreasonable-catch  -Wunreasonable-catch (E235: "Catching Throwable can lead to unexpected behavior")
  scalac-other        every other warning (a deprecation, a pure expression in statement position, ...)

A warning is classified by its message (the 3.10.1 compiler's texts, scala/scala3 reporting/messages.scala and
transform/init/Errors.scala), not its diagnostic code: sbt 2 restores a cached compile's warnings without one. The registry's
`scala-warnings-trailer` names the trailer that admits a row added or raised (none by default: refused whatever a commit says),
the way a consumer freezes the rows of a check it has just turned on. Could not measure is exit 2, never a pass: no file matches
`scala-warnings-files`, a file of another format or a malformed row, two files that read one source (a glob matching both
Compile's and the lint compile's), no source read at all, or fewer than the registry's `floor<TAB><baseline>:scala-sources<TAB>N`.

  python3 -m ratchets.scala_warnings check|update [--root DIR] [--range A..B]...    exit 0 holds, 1 violation, 2 could not measure
  python3 -m ratchets.scala_warnings warnings [--root DIR]                          every warning, `path:line: [kind] message`"""
from __future__ import annotations

import argparse
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass
from typing import Callable, Dict, List, Mapping, Optional, Tuple, Union

from ratchets import baseline_ratchet
from ratchets import config
from ratchets import design_scopes
from ratchets import gate_run
from ratchets import tool_git
from ratchets.checkout import Checkout

FORMAT = "ratchets-warnings\t1"
SOURCES = "scala-sources"
FILES = "scala-warnings-files"
INTRODUCTIONS = "scala-warnings-introductions"
INTRODUCED_KIND = "kind"
INTRODUCTION_TRAILER = "Warnings"
# every wart of WartRemover 3.6.3 for Scala 3 (core/src/main/scala-3/org/wartremover/warts/, its DummyEmptyWart left out)
WARTS = (
    "Any", "AnyVal", "ArrayEquals", "ArrayToString", "AsInstanceOf", "AutoUnboxing", "CaseClassPrivateApply", "CollectHeadOption",
    "DefaultArguments", "Discard", "DropTakeToSlice", "EitherProjectionPartial", "Enumeration", "EnumValueOf", "Equals", "FilterEmpty",
    "FilterHeadOption", "FilterSize", "FinalCaseClass", "FinalVal", "FindExists", "ForbidInference", "ForbidType", "ForeachEntry",
    "GetGetOrElse", "GetOrElseNull", "GlobalExecutionContext", "ImplicitConversion", "ImplicitParameter", "IsInstanceOf", "IterableOps",
    "JavaNetURLConstructors", "KeySet", "LeakingSealed", "ListAppend", "ListUnapply", "ListUnapplySeq", "MapContains", "MapUnit",
    "Matchable", "MutableDataStructures", "NoNeedImport", "NonUnitStatements", "Nothing", "Null", "ObjectThrowable", "Option2Iterable",
    "OptionPartial", "OrTypeLeastUpperBound", "Overloading", "PartialFunctionApply", "PlatformDefault", "Product", "Recursion",
    "RedundantAsInstanceOf", "RedundantConversions", "RedundantIsInstanceOf", "Return", "ReverseFind", "ReverseIterator",
    "ReverseTakeReverse", "ScalaApp", "SeqApply", "SeqUpdated", "Serializable", "SizeIs", "SizeToLength", "SortedMaxMin",
    "SortedMaxMinOption", "SortFilter", "StringPlusAny", "SynchronizedValueBasedClasses", "ThreadSleep", "Throw", "ToString",
    "TripleQuestionMark", "TryPartial", "Var", "While")
WART = re.compile(r"\[wartremover:([A-Za-z0-9_]+)\] ")
# (the message's start, its kind): -Wunused's (UnusedSymbol), -Wvalue-discard's (ValueDiscarding), -Wnonunit-statement's (UnusedNonUnitValue)
PREFIXES = (
    ("unused import", "unused-imports"),
    ("unused private member", "unused-privates"), ("private variable was mutated but not read", "unused-privates"),
    ("unset private variable", "unused-privates"),
    ("unused local definition", "unused-locals"), ("local variable was mutated but not read", "unused-locals"),
    ("unset local variable", "unused-locals"),
    ("unused explicit parameter", "unused-explicits"), ("unused implicit parameter", "unused-implicits"),
    ("unused pattern variable", "unused-patvars"),
    ("discarded non-Unit value of type ", "value-discard"), ("unused value of type ", "nonunit-statement"))
# the initialization checker's messages (transform/init/Errors.scala): each starts so, or carries its trace on the first line
SAFE_INIT_STARTS = ("Access non-initialized ", "Calling the external method ", "Accessing the external field", "Problematic object instantiation")
SAFE_INIT_MARKS = (" Calling trace:", " Promotion trace:", " on an uninitialized (Cold) object.")
# -Winfer-union (InferUnionWarning, E225) and -Wunreasonable-catch (UnreasonableCatch, E235), by the first line of their 3.10.1 texts
# (the error code is on the report's header line, which Zinc's recorded message does not carry): "Catching <type> can lead to ...",
# "Catching everything can lead to ..."
INFER_UNION_START = "A type argument was inferred to be union type "
UNREASONABLE_CATCH = re.compile(r"Catching .+ can lead to unexpected behavior")
SCALAC_KINDS = tuple(dict.fromkeys(kind for _, kind in PREFIXES)) + ("infer-union", "unreasonable-catch", "safe-init", "scalac-other")
HEADER = """# THE SCALA WARNINGS BASELINE (python3 -m ratchets.scala_warnings update writes it from the files `ratchetsWarnings` wrote; the
# `ratchets` CI job holds every push to it). Every source file with warnings, per kind, frozen at today's count:
#   limit <kind> 0          a file without a row holds none of the kind (a limit is never raised)
#   <kind> <file> <count>   wart-<name> (WartRemover), unused-<choice>, value-discard, nonunit-statement, infer-union, unreasonable-catch, safe-init, scalac-other
# A row may only fall (update records it, no trailer); @ADMISSION@."""
HINT = "fix the warning (`python3 -m ratchets.scala_warnings warnings` lists each with its kind); a row only falls"


def kebab(name: str) -> str:
    """A wart's name as a kind's part: `AsInstanceOf` is `as-instance-of`."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "-", name).lower()


KINDS = tuple(f"wart-{kebab(name)}" for name in WARTS) + ("wart-other",) + SCALAC_KINDS


def kind_of(message: str) -> str:
    """The kind of a warning by its message's first line."""
    wart = WART.match(message)
    if wart:
        return f"wart-{kebab(wart.group(1))}" if wart.group(1) in WARTS else "wart-other"
    for start, kind in PREFIXES:
        if message.startswith(start):
            return kind
    if message.startswith(INFER_UNION_START):
        return "infer-union"
    if UNREASONABLE_CATCH.fullmatch(message):
        return "unreasonable-catch"
    if message.startswith(SAFE_INIT_STARTS) or any(mark in message for mark in SAFE_INIT_MARKS):
        return "safe-init"
    return "scalac-other"


@dataclass(frozen=True)
class Warning:
    file: str
    line: int
    message: str

    @property
    def kind(self) -> str:
        return kind_of(self.message)


@dataclass(frozen=True)
class Export:
    """One warnings file: the sources its compile read and the warnings it reported."""
    path: str
    sources: Tuple[str, ...]
    warnings: Tuple[Warning, ...]


def checked_lines(path: str, text: str) -> List[str]:
    """The rows after the format line; ValueError (could not measure) for an empty file or another format."""
    lines = text.splitlines()
    if not lines:
        raise ValueError(f"{path} is empty")
    if lines[0] != FORMAT:
        raise ValueError(f"{path}: not a warnings file of this library's (first line {lines[0]!r} is not {FORMAT!r})")
    return lines[1:]


def row_of(path: str, number: int, line: str) -> Optional[Union[str, Warning]]:
    """A row's source (a str) or warning, None for the module row; ValueError for a malformed row."""
    cells = line.split("\t")
    if cells[0] == "module" and len(cells) == 2:
        return None
    if cells[0] == "source" and len(cells) == 2 and cells[1]:
        return cells[1]
    if cells[0] == "warning" and len(cells) == 4 and cells[1] and cells[2].isdigit():
        return Warning(cells[1], int(cells[2]), cells[3])
    raise ValueError(f"{path}:{number}: a malformed row {line!r}")


def parsed(path: str, text: str) -> Export:
    """A warnings file's sources and warnings; ValueError (could not measure) for another format or a malformed row."""
    rows = [row_of(path, number, line) for number, line in enumerate(checked_lines(path, text), start=2)]
    return Export(path, tuple(r for r in rows if isinstance(r, str)), tuple(r for r in rows if isinstance(r, Warning)))


def overlapping(exports: List[Export]) -> List[str]:
    """`source (a and b)` for each source two files read: one compile's warnings would count twice."""
    first: Dict[str, str] = {}
    found = []
    for export in exports:
        for source in export.sources:
            if source in first and first[source] != export.path:
                found.append(f"{source} ({first[source]} and {export.path})")
            first.setdefault(source, export.path)
    return found


def exports_of(checkout: Checkout) -> List[Export]:
    """Every warnings file `scala-warnings-files` names (space-separated globs from the root); ValueError when none matches, one
    is malformed, two read one source or none read any source (each could not measure)."""
    patterns = checkout.registry.setting(FILES).split()
    paths = sorted({p for pattern in patterns for p in checkout.files.matching(checkout.files.base, pattern)})
    if not paths:
        raise ValueError(f"no warnings file matches `{' '.join(patterns)}` (`setting {FILES}`): run `sbt <configuration>/ratchetsWarnings` first, the measure did not run")
    exports = [parsed(os.path.relpath(p, checkout.files.base), checkout.files.read_text(p)) for p in paths]
    twice = overlapping(exports)
    if twice:
        raise ValueError(f"{len(twice)} sources read by two warnings files (narrow `setting {FILES}` to one compile's): " + "; ".join(twice[:5]))
    if not any(export.sources for export in exports):
        raise ValueError(f"the warnings files ({', '.join(e.path for e in exports)}) read no source: the compile measured nothing")
    return exports


def rows_of(exports: List[Export]) -> List[gate_run.Row]:
    """Each kind's limit (0), then a row for each kind and file with warnings."""
    counted = Counter((w.kind, w.file) for export in exports for w in export.warnings)
    return [("limit", kind, 0.0) for kind in KINDS] + [(kind, file, float(n)) for (kind, file), n in sorted(counted.items())]


def scanned_of(exports: List[Export]) -> Mapping[str, int]:
    return {SOURCES: sum(len(export.sources) for export in exports)}


def covers_kind(kind: str, _key: str, introduced: str) -> bool:
    """An introduction of a kind covers every file row of that kind."""
    return kind == introduced


def spec_for(registry: config.Config, introduced: Optional[Dict[str, design_scopes.Introduction]] = None) -> baseline_ratchet.Spec:
    trailer = registry.setting("scala-warnings-trailer")
    admission = f"`{trailer}:` admits a row added or raised" if trailer else "a row added or raised is refused whatever a commit says"
    return baseline_ratchet.Spec(
        title="SCALA WARNINGS", tool="scala warnings", baseline=registry.setting("scala-warnings-baseline"),
        header=HEADER.replace("@ADMISSION@", admission), hint=HINT, update_command="python3 -m ratchets.scala_warnings update",
        held_rows="files with warnings", trailers={trailer: KINDS} if trailer else {}, held=lambda _: True,
        unadmitted=() if trailer else KINDS, order=KINDS, exceptions=registry.setting("scala-warnings-exceptions"),
        fresh=design_scopes.fresh_introduced(introduced or {}, covers_kind))


def introductions_of(checkout: Checkout, ranges: List[str]) -> Tuple[Dict[str, design_scopes.Introduction], List[str]]:
    """The kinds this push introduces (the measure judged is each one's) and the introductions table's refusals; none without a table."""
    table = design_scopes.table_for(checkout.registry, INTRODUCTIONS)
    if table is None:
        return {}, []
    return (design_scopes.introductions(checkout, table, ranges, None, INTRODUCED_KIND),
            design_scopes.table_problems(checkout, table, ranges, checkout.repo, INTRODUCED_KIND, INTRODUCTION_TRAILER))


def warning_lines(exports: List[Export]) -> List[str]:
    found = sorted((w for export in exports for w in export.warnings), key=lambda w: (w.file, w.line, w.message))
    return [f"{w.file}:{w.line}: [{w.kind}] {w.message}" for w in found]


def ratchet_of_gate(git: tool_git.Git, checkout: Checkout, args: argparse.Namespace) -> int:
    exports = exports_of(checkout)
    introduced, problems = introductions_of(checkout, args.range)
    status = gate_run.judge(spec_for(checkout.registry, introduced), rows_of(exports), scanned_of(exports), args.command, args.range, checkout)
    for problem in problems:
        print(f"SCALA WARNINGS INTRODUCTION REFUSED: {problem}")
    return 1 if problems and status == 0 else status


def list_warnings(git: tool_git.Git, checkout: Checkout, args: argparse.Namespace) -> int:
    """`warnings`: every warning listed with its kind, nothing judged."""
    print("\n".join(warning_lines(exports_of(checkout))))
    return 0


COMMANDS: Dict[str, Callable[[tool_git.Git, Checkout, argparse.Namespace], int]] = {
    "check": ratchet_of_gate, "update": ratchet_of_gate, "warnings": list_warnings}


def main(argv: List[str]) -> int:
    args = gate_run.arguments(__doc__, argv, tuple(COMMANDS), False)
    return gate_run.run_in("scala warnings", args, lambda git, checkout, parsed_args: COMMANDS[parsed_args.command](git, checkout, parsed_args))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
