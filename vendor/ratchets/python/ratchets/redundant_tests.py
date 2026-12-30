"""THE TESTS THAT ADD NO STRENGTH, from the mutation report the `surviving-mutants` gate reads (mutation_report.py): the
mutation-testing-elements JSON, whose `testFiles` section names every test (`{"<test file>": {"tests": [{"id", "name"}]}}`) and whose
mutants carry `coveredBy` and `killedBy` lists of those test ids (stryker4s 0.16.1 writes both: checked on the library's fixture).

A test is REDUNDANT when every mutant it kills is also killed by some other test: deleting that one test kills no fewer mutants.
Two tests that kill the same mutant, and nothing else does, are each redundant ALONE but not TOGETHER (delete both and the mutant
survives), so they are reported as a GROUP: any ONE of them can go, never all. A test that kills no mutant at all is listed apart (ZERO
KILLS; the count says how many mutants it covers: covering some and killing none is a test whose asserts bite nothing here).

Could not measure (ValueError, exit 2, never "no redundant tests"): no `testFiles` or no test in it; a Killed mutant without a
`killedBy` list; a test id of a mutant that `testFiles` does not name; a status the schema lacks (Pending: unfinished); no killed mutant;
and a report in which no mutant is killed by two tests or more. That last case is a runner that BAILS at the first failing test
(StrykerJS's default; its `disableBail: true` runs them all): `killedBy` then names one test per mutant, a test that would have killed the same
mutant too is not listed, and every verdict would be false. A mutant killed only by a Timeout, CompileError or RuntimeError is no kill."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, FrozenSet, List, Tuple

from ratchets import mutation_report

KILLED = "Killed"
REPLACEMENT_WIDTH = 40


@dataclass(frozen=True)
class Test:
    file: str
    id: str
    name: str


@dataclass(frozen=True)
class Verdict:
    """What one test adds: the mutants it kills (descriptions, sorted) and how many it covers."""
    test: Test
    kills: Tuple[str, ...]
    covers: int


@dataclass(frozen=True)
class Analysis:
    """Redundant: tests whose kills all have another killer and that are in no group; groups: tests redundant alone, not together (each
    with the mutants of which at least one test must stay); zero_kills: tests that kill nothing; killed: the mutants some test kills."""
    tests: Tuple[Test, ...]
    killed: int
    redundant: Tuple[Verdict, ...]
    groups: Tuple[Tuple[Tuple[Verdict, ...], Tuple[str, ...]], ...]
    zero_kills: Tuple[Verdict, ...]

    def count_in(self, file: str) -> int:
        """The tests of `file` that are redundant alone (grouped ones too) or kill nothing: what the gate freezes."""
        grouped = [verdict for group, _ in self.groups for verdict in group]
        return sum(1 for verdict in (*self.redundant, *grouped, *self.zero_kills) if verdict.test.file == file)


def tests_in(path: str, body: Any) -> List[Test]:
    """The tests one `testFiles` entry names; ValueError for an entry without a `tests` list or a test without an `id`."""
    listed = body.get("tests") if isinstance(body, dict) else None
    if not isinstance(listed, list):
        raise ValueError(f"testFiles {path}: no `tests` list")
    if not all(isinstance(entry, dict) and "id" in entry for entry in listed):
        raise ValueError(f"testFiles {path}: a test without an `id`")
    return [Test(path, str(entry["id"]), str(entry.get("name", entry["id"]))) for entry in listed]


def tests_of(document: Dict[str, Any]) -> Dict[str, Test]:
    """Test id -> test, from `testFiles`; ValueError when the section is absent, empty or names an id twice."""
    section = document.get("testFiles")
    if not isinstance(section, dict):
        raise ValueError("no `testFiles` section: the report does not name its tests")
    tests = [test for path, body in sorted(section.items()) for test in tests_in(path, body)]
    found = {test.id: test for test in tests}
    if len(found) != len(tests):
        raise ValueError("testFiles: a test id is named twice")
    if not found:
        raise ValueError("`testFiles` names no test")
    return found


def describe(path: str, mutant: Dict[str, Any]) -> str:
    start = (mutant.get("location") or {}).get("start") or {}
    place = f"{path}:{start['line']}" if "line" in start else f"{path}#{mutant.get('id')}"
    replacement = str(mutant.get("replacement", "")).replace("\n", " ")
    shown = replacement if len(replacement) <= REPLACEMENT_WIDTH else replacement[:REPLACEMENT_WIDTH] + "..."
    return f"{place} {mutant.get('mutatorName', '?')} -> {shown}"


def ids_in(mutant: Dict[str, Any], key: str, known: Dict[str, Test], where: str) -> FrozenSet[str]:
    listed = mutant.get(key) or []
    if not isinstance(listed, list):
        raise ValueError(f"{where}: `{key}` is not a list")
    ids = frozenset(str(item) for item in listed)
    unknown = sorted(ids - known.keys())
    if unknown:
        raise ValueError(f"{where}: `{key}` names test {', '.join(unknown)}, which `testFiles` does not")
    return ids


def killed_by(path: str, mutant: Dict[str, Any], known: Dict[str, Test]) -> FrozenSet[str]:
    """The tests that killed `mutant` (none for a mutant of another status); ValueError for a Killed one with no `killedBy`."""
    if mutant.get("status") != KILLED:
        return frozenset()
    where = f"{path} mutant {mutant.get('id')}"
    by = ids_in(mutant, "killedBy", known, where)
    if not by:
        raise ValueError(f"{where}: Killed with no `killedBy`: the runner does not say which test killed it")
    return by


def killers_of(document: Dict[str, Any], known: Dict[str, Test]) -> Tuple[Dict[str, FrozenSet[str]], Dict[str, int]]:
    """Mutant description -> the test ids that kill it (Killed mutants only), and test id -> mutants it covers; ValueError for a
    Killed mutant with no `killedBy`, an unknown test id or status."""
    killers: Dict[str, FrozenSet[str]] = {}
    covers: Dict[str, int] = {identifier: 0 for identifier in known}
    for path, body in sorted(document["files"].items()):
        mutation_report.count_of(path, body.get("mutants"))
        for mutant in body["mutants"]:
            for identifier in ids_in(mutant, "coveredBy", known, f"{path} mutant {mutant.get('id')}"):
                covers[identifier] += 1
            by = killed_by(path, mutant, known)
            if by:
                killers[f"{describe(path, mutant)} (#{mutant.get('id')})"] = by
    return killers, covers


def refuse_unless_telling(killers: Dict[str, FrozenSet[str]]) -> None:
    """ValueError (could not measure) for a report whose kills cannot say what a test adds: none, or one killer each (a bailing runner)."""
    if not killers:
        raise ValueError("no mutant is Killed: nothing says what any test adds")
    if all(len(by) == 1 for by in killers.values()):
        raise ValueError("every killed mutant names ONE killing test: the runner stops at the first failing test (StrykerJS: set `disableBail: true`), "
                         "so a second killer would not be listed and no test could be called redundant")


def kills_by_test(killers: Dict[str, FrozenSet[str]], known: Dict[str, Test]) -> Dict[str, List[str]]:
    """Test id -> the mutants it kills, sorted."""
    kills: Dict[str, List[str]] = {identifier: [] for identifier in known}
    for mutant, by in sorted(killers.items()):
        for identifier in by:
            kills[identifier].append(mutant)
    return kills


def analysis_of(text: str) -> Analysis:
    """The verdict on every test of one report; ValueError (could not measure) for a report that cannot tell (see the module doc)."""
    document = mutation_report.document_of(text)
    known = tests_of(document)
    killers, covers = killers_of(document, known)
    refuse_unless_telling(killers)
    kills = kills_by_test(killers, known)
    verdicts = {identifier: Verdict(known[identifier], tuple(kills[identifier]), covers[identifier]) for identifier in known}
    alone = [identifier for identifier in sorted(known) if is_redundant_alone(kills[identifier], killers)]
    groups = components(alone, {mutant: by for mutant, by in killers.items() if by <= frozenset(alone)})
    return Analysis(tuple(known.values()), len(killers), singles(alone, groups, verdicts), grouped(groups, verdicts),
                    tuple(verdicts[i] for i in sorted(known) if not kills[i]))


def singles(alone: List[str], groups: List[Tuple[List[str], List[str]]], verdicts: Dict[str, Verdict]) -> Tuple[Verdict, ...]:
    """The redundant-alone tests in no group: deletable together."""
    in_groups = {identifier for members, _ in groups for identifier in members}
    return tuple(verdicts[identifier] for identifier in alone if identifier not in in_groups)


def grouped(groups: List[Tuple[List[str], List[str]]], verdicts: Dict[str, Verdict]) -> Tuple[Tuple[Tuple[Verdict, ...], Tuple[str, ...]], ...]:
    return tuple((tuple(verdicts[i] for i in members), tuple(sorted(mutants))) for members, mutants in groups)


def is_redundant_alone(kills: List[str], killers: Dict[str, FrozenSet[str]]) -> bool:
    """A test that kills something, every mutant of which has another killer too."""
    return bool(kills) and all(len(killers[mutant]) > 1 for mutant in kills)


def components(alone: List[str], at_risk: Dict[str, FrozenSet[str]]) -> List[Tuple[List[str], List[str]]]:
    """The redundant-alone tests that share a mutant only they kill, joined into groups (members sorted by id, with the mutants that bind
    them). A mutant with a killer outside `alone` binds nothing: that killer is never deleted."""
    parent = {identifier: identifier for identifier in alone}

    def root(identifier: str) -> str:
        while parent[identifier] != identifier:
            parent[identifier] = parent[parent[identifier]]
            identifier = parent[identifier]
        return identifier
    for by in at_risk.values():
        first, *rest = sorted(by)
        for other in rest:
            parent[root(other)] = root(first)
    members: Dict[str, List[str]] = {}
    for identifier in alone:
        members.setdefault(root(identifier), []).append(identifier)
    return [(found, sorted(m for m, by in at_risk.items() if by & set(found))) for found in members.values() if any(
        by & set(found) for by in at_risk.values())]


def render(analysis: Analysis, source: str) -> str:
    """The report text: redundant tests, groups, zero-kill tests, each test with the mutants it kills (so a human can check)."""
    out = [f"redundant-tests: {source}: {len(analysis.tests)} tests, {analysis.killed} killed mutants"]

    def lines(verdicts: Tuple[Verdict, ...], indent: str) -> None:
        for verdict in sorted(verdicts, key=lambda v: (v.test.file, v.test.name)):
            out.append(f"{indent}{verdict.test.file}: {verdict.test.name}  (kills {len(verdict.kills)}, covers {verdict.covers})")
            out.extend(f"{indent}    kills {mutant}" for mutant in verdict.kills)
    out.append(f"REDUNDANT ({len(analysis.redundant)}): every mutant the test kills is also killed by another test; deleting it kills no fewer")
    lines(analysis.redundant, "  ")
    out.append(f"GROUPS ({len(analysis.groups)}): each test is redundant alone, not together; any ONE of a group can go, never all")
    for members, mutants in analysis.groups:
        out.append("  one of " + ", ".join(f"{v.test.file}: {v.test.name}" for v in members) + " is redundant; the rest must keep:")
        out.extend(f"      {mutant}" for mutant in mutants)
        lines(members, "    ")
    out.append(f"ZERO KILLS ({len(analysis.zero_kills)}): the test kills no mutant (covers: how many it runs through)")
    lines(analysis.zero_kills, "  ")
    return "\n".join(out) + "\n"
