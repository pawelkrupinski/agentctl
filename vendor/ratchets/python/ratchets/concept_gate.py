"""THE CONCEPT DUPLICATION GATE: the same concept written twice -- other names, other literals, a few tokens more or less, or the
same run of statements inside two functions that differ around it -- which the token clone groups (`copies`, 50 tokens with names
as written) cannot see. The measure is concept_groups.py's over the units of each language the registry's `concept-languages`
names (`py`: the held Python of `python-roots`, concept_python.py; `js`: the tracked JS/TS/Svelte under `concept-js-roots`,
node/js-quality/concept_units.js; `scala`: the production Scala, the units file `concept-scala-units` that the JVM reader
ratchets.quality.ConceptUnits wrote, concept_scala.py; `swift` / `kotlin`: the tracked `.swift` / `.kt` the language's
`design-source` rows hold and that ship (mobile_source_rules.is_production_source), concept_swift.py / concept_kotlin.py), a path matching `concept-skip` (self-tests, fixtures,
generated and vendored code) left out.

OPT-IN: a registry with no `concept-baseline` setting has no such gate (`check` is exit 2 naming the setting). A consumer turns it
on in one commit: the setting, a `floor <baseline>:concept-files N` row (`concept-files-<language>` floors one language's), the
`table` row of its exceptions table and the baseline `update` writes.

  concepts-total   <language>   every concept group's member in that language: THE VERDICT          limit 0
  concepts         <file>       the members of every concept group in that file: where they are, never judged

Each language's total only holds or falls (update records a fall); a commit raising it is refused whatever it says (no trailer admits a
rise: extract the concept), and `check` names the files whose rows rose, to say where the duplicate went. The file rows are
re-recorded by every `update` the total allows: moving a member to a new or another file, splitting a file or extracting a
helper that still matches the copy left is no rise. A group whose members ALL sit in files the
baseline (the `--range` start's, or before this `update`) holds no row for -- new duplication in new places -- is refused even
when the total holds, so a commit fixing one duplicate cannot add another in new files; a split or an extraction leaves a member
in a baselined file and passes. ACCEPTED WEAKNESS: a pair moved wholly into new files in one commit (both members, or a
renamed file holding both) is refused too: move one member at a time; a new duplicate placed beside a baselined file's member
still nets zero. A LANGUAGE JOINING (named in `concept-languages`, its total new to the baseline) is frozen at what it
measures, as opting in is: `check` refuses its new row until `update` records it, and no trailer is needed (ACCEPTED WEAKNESS:
a language taken out and named again is frozen again; both edits show in the registry). A v0.39.0 baseline's one
`concepts-total all` row gives way to the languages' rows in the `update` of the bump commit, admitted only while the languages
it covered (the registry's `concept-languages` at the newest commit holding it) together do not pass it; a language it did not
cover is joining. ACCEPTED WEAKNESS of every opt-in: the commit a language joins in may add a duplicate to it, frozen with the
rest. A pair right as it stands is a dated `concepts <file>` row of the registry's `concept-exceptions`
table (its `table` row carrying `Duplication:concepts`): that file's members leave the total and are held to the row's limit.

  python3 -m ratchets.concept_gate check|update [--root DIR] [--range A..B]...   exit 0 holds, 1 violation, 2 could not measure
  python3 -m ratchets.concept_gate rows [--root DIR]     every row, nothing judged
  python3 -m ratchets.concept_gate groups [--root DIR]   every group, ranked by tokens x members: `score members tokens
                                                         language where... why` (what an extraction starts from)"""
from __future__ import annotations

import argparse
import functools
import os
import re
import sys
from typing import Callable, Dict, Iterable, List, Sequence, Tuple

from ratchets import baseline_ratchet
from ratchets import concept_groups
from ratchets import concept_js
from ratchets import concept_kotlin
from ratchets import concept_python
from ratchets import concept_scala
from ratchets import concept_swift
from ratchets import config
from ratchets import design_languages
from ratchets import frame_text
from ratchets import gate_run
from ratchets import js_tools
from ratchets import mobile_source_rules
from ratchets import py_sources
from ratchets import reasons as coupling_reasons
from ratchets import tool_git
from ratchets import trailers
from ratchets import tool_process
from ratchets.checkout import Checkout
from ratchets.concept_units import Unit
from ratchets.seams.tool_files import Files

SCANNED = "concept-files"
TOTAL = "concepts-total"
V0390_TOTAL = "all"             # v0.39.0's one total key, over its two languages: migrated (new_language)
V0390_LANGUAGES = ("py", "js")
FILES = "concepts"             # the per-file rows' kind (and the exception table's)
KINDS = (TOTAL,)
LANGUAGES = ("py", "js", "scala", "swift", "kotlin")
HEADER = """# THE CONCEPT DUPLICATION BASELINE (python3 -m ratchets.concept_gate update writes it; the gate holds every push to it).
# Every concept group's member (concept_groups.py: one concept written twice, renamed), frozen as one total a language:
#   limit            the limit: 0
#   concepts-total   <language>, every member of that language outside the exception table: THE VERDICT, it may only fall
#                    (update records it, no trailer); a commit raising it is refused whatever it says; a language joining
#                    is frozen at what it measures
#   concepts         <file>, the members in that file: where they are, re-recorded by every update, never judged
# A pair right as it stands is a dated row of the concept exceptions table. Self-tests, fixtures and vendored code are not read.
"""
FILE_ROWS = "# where the members are (never judged: re-recorded by every update the total allows)"
HINT = "extract the concept into one function both call (`concept_gate groups` names every pair and why it matches)"
Group = Tuple[str, concept_groups.Group]
Read = Tuple[List[Unit], int]  # a language's units and how many files they came from


def spec_for(registry: config.Config, covered: Callable[[], Tuple[str, ...]]) -> baseline_ratchet.Spec:
    """The ratchet's spec; `covered` names the languages a v0.39.0 baseline's `all` total covered (read only when one is met)."""
    return baseline_ratchet.Spec(
        title="CONCEPT DUPLICATION", tool="concept gate", baseline=registry.setting("concept-baseline"), header=HEADER, hint=HINT,
        update_command="python3 -m ratchets.concept_gate update", held_rows="language total rows, their file rows unjudged", trailers={"Duplication": KINDS},
        held=lambda _: True, unadmitted=KINDS, exceptions=registry.setting("concept-exceptions"), fresh=lambda kind, key, old, new, _follows: new_language(kind, key, old, new, covered),
        records_every_row=KINDS)


def new_language(kind: str, key: str, old: baseline_ratchet.Rows, new: baseline_ratchet.Rows,
                 covered: Callable[[], Tuple[str, ...]]) -> bool:
    """Whether a total row new to the baseline is a language joining the gate (frozen at what it measures, as opting in is). From
    a v0.39.0 baseline, the languages its one `all` total covered may together not pass it; any other language is joining."""
    if kind != TOTAL or key not in LANGUAGES or (TOTAL, key) in old:
        return False
    was = old.get((TOTAL, V0390_TOTAL))
    if was is None or key not in covered():
        return True
    return v0390_held(new, covered()) <= was


def v0390_held(new: baseline_ratchet.Rows, covered: Sequence[str]) -> float:
    """What the languages a v0.39.0 `all` total covered hold now."""
    return sum(new.get((TOTAL, language), 0.0) for language in covered)


def v0390_languages(git: tool_git.Git, checkout: Checkout) -> Tuple[str, ...]:
    """The languages a committed v0.39.0 `all` total covered (covered_by), read from the baseline's history, newest first."""
    baseline = checkout.registry.setting("concept-baseline")
    registry = os.path.relpath(config.path_in(".", tool_process.environment()), ".")
    history = ((trailers.text_at(sha, baseline, checkout.repo), functools.partial(trailers.text_at, sha, registry, checkout.repo))
               for sha in git.lines("log", "--format=%H", "--", baseline))
    return covered_by(history)


def covered_by(history: Iterable[Tuple[str, Callable[[], str]]]) -> Tuple[str, ...]:
    """The languages the newest baseline text holding a v0.39.0 `all` total was measured over: its commit's registry's
    `concept-languages` that v0.39.0 could read (its default `py` when it named none). None committed: v0.39.0's own two."""
    for text, registry in history:
        if (TOTAL, V0390_TOTAL) in baseline_ratchet.parse(text):
            named = config.parse(registry()).setting("concept-languages").split()
            return tuple(language for language in named if language in V0390_LANGUAGES) or ("py",)
    return V0390_LANGUAGES


def languages_of(registry: config.Config) -> List[str]:
    named = registry.setting("concept-languages").split()
    unknown = [language for language in named if language not in LANGUAGES]
    if unknown or not named:
        raise ValueError(f"setting concept-languages: {' '.join(unknown) or '(none)'} is no language of {', '.join(LANGUAGES)}")
    return named


def opted_in(registry: config.Config) -> None:
    """ValueError unless the registry turned the gate on."""
    if not registry.setting("concept-baseline"):
        raise ValueError("no `setting concept-baseline` in the registry: the concept gate is off (opt in with the setting)")


def js_roots(registry: config.Config) -> List[str]:
    roots = registry.setting("concept-js-roots").split()
    if not roots:
        raise ValueError("concept-languages names js but no `setting concept-js-roots`: the gate would read no JS")
    return roots


def kept(paths: Sequence[str], skip: "re.Pattern[str]", wanted: Callable[[str], bool] = lambda _: True) -> List[str]:
    """The paths wanted and not skipped, each once, sorted."""
    return sorted(p for p in set(paths) if wanted(p) and not skip.search(p))


def units_of_sources(sources: Dict[str, str]) -> List[Unit]:
    return [unit for path, text in sorted(sources.items()) for unit in concept_python.units(path, text)]


def python_read(git: tool_git.Git, checkout: Checkout, skip: "re.Pattern[str]") -> Read:
    sources = py_sources.read_of(git, kept(py_sources.held_paths(git, checkout.registry), skip))
    return units_of_sources(sources), len(sources)


def js_read(git: tool_git.Git, checkout: Checkout, skip: "re.Pattern[str]") -> Read:
    paths = kept(git.lines("ls-files", "--", *js_roots(checkout.registry)), skip, concept_js.is_source)
    return concept_js.units(js_tools.Toolchain.here(), checkout.files, checkout.files.base, paths), len(paths)


def mobile_read(language: str, front: Callable[[str, str], List[Unit]], git: tool_git.Git, checkout: Checkout,
                skip: "re.Pattern[str]") -> Read:
    """The tracked Swift or Kotlin files the language's `design-source` rows hold that ship (mobile_source_rules'
    `is_production_source`, the one definition of a mobile test or debug source)."""
    paths = kept(git.lines("ls-files"), skip, functools.partial(design_languages.source_held, checkout.registry, language))
    read = {path: design_languages.read_source(checkout.files, git.root, path) for path in paths
            if checkout.files.is_file(os.path.join(git.root, path))}
    sources = {path: text for path, text in read.items() if mobile_source_rules.is_production_source(path, text)}
    return [unit for path, text in sources.items() for unit in front(path, text)], len(sources)


def scala_read(git: tool_git.Git, checkout: Checkout, skip: "re.Pattern[str]") -> Read:
    return concept_scala.units(git, checkout.files, checkout.registry.setting("concept-scala-units"), skip)


READERS: Dict[str, Callable[[tool_git.Git, Checkout, "re.Pattern[str]"], Read]] = {
    "py": python_read, "js": js_read, "scala": scala_read,
    "swift": functools.partial(mobile_read, "swift", concept_swift.units),
    "kotlin": functools.partial(mobile_read, "kotlin", concept_kotlin.units)}


def grouped(reads: Sequence[Tuple[str, Read]]) -> Tuple[List[Group], Dict[str, int]]:
    """Every language's groups and how many files each read; ValueError naming a language that read none (a language named
    and read from nothing -- an empty units file, roots that hold no source -- is no measurement, never a fall to 0)."""
    empty = [language for language, (_, count) in reads if not count]
    if empty:
        raise ValueError(f"the concept gate read no {' or '.join(empty)} source: concept-languages names it, but its roots, units "
                         "file or concept-skip leave nothing to measure")
    return ([(language, group) for language, (units, _) in reads for group in concept_groups.groups(units)],
            {language: count for language, (_, count) in reads})


def scanned(read: Dict[str, int]) -> Dict[str, int]:
    """The floors' evidence: every file read (`concept-files`), and each language's (`concept-files-<language>`)."""
    return {SCANNED: sum(read.values()), **{f"{SCANNED}-{language}": count for language, count in read.items()}}


def measured_groups(git: tool_git.Git, checkout: Checkout) -> Tuple[List[Group], Dict[str, int]]:
    skip = re.compile(checkout.registry.setting("concept-skip"))
    return grouped([(language, READERS[language](git, checkout, skip)) for language in languages_of(checkout.registry)])


def file_rows(found: Sequence[Group]) -> Dict[str, float]:
    return {key: value for _, key, value in concept_groups.rows(group for _, group in found)}


def kept_apart(rows: Dict[str, float], table: str) -> Tuple[Dict[str, float], List[str]]:
    """(the file rows the exception table does not keep, each kept file's limit refusal)."""
    free, refused = coupling_reasons.kept_split({(FILES, key): value for key, value in rows.items()}, table,
                                                lambda kind, _: kind == FILES)
    return {key: value for (_, key), value in free.items()}, refused


def language_of(found: Sequence[Group]) -> Dict[str, str]:
    """Each member file's language (a file is read by one front end)."""
    return {member.file: language for language, group in found for member in group.members}


def total_rows(rows: Dict[str, float], languages: Dict[str, str], named: Sequence[str]) -> List[gate_run.Row]:
    """The limit, then each named language's total: its files' rows (a language with no member is 0, its row still there)."""
    return [("limit", TOTAL, 0.0)] + [(TOTAL, language, float(sum(v for key, v in rows.items() if languages[key] == language)))
                                      for language in named]


def file_lines(rows: Dict[str, float]) -> List[str]:
    return [f"{FILES}\t{key}\t{baseline_ratchet.show(value)}" for key, value in sorted(rows.items())]


def rows_text(found: Sequence[Group], named: Sequence[str]) -> str:
    rows = file_rows(found)
    return "".join(f"{kind}\t{key}\t{baseline_ratchet.show(value)}\n" for kind, key, value in total_rows(rows, language_of(found), named)) + \
        "".join(f"{line}\n" for line in file_lines(rows))


def risen_files(rows: Dict[str, float], baseline: str) -> List[str]:
    """The file rows past the baseline's (none recorded: 0): where a refused total's duplicate went."""
    base = {key: value for (kind, key), value in baseline_ratchet.parse(baseline).items() if kind == FILES}
    return [f"{FILES} {key} {baseline_ratchet.show(base.get(key, 0.0))} -> {baseline_ratchet.show(value)}"
            for key, value in sorted(rows.items()) if value > base.get(key, 0.0)]


def groups_text(found: Sequence[Group], _named: Sequence[str]) -> str:
    """Each group as one line, the biggest (tokens x members) first."""
    ranked = sorted(found, key=lambda lg: (-lg[1].tokens * len(lg[1].members), lg[1].members[0].file, lg[1].members[0].start))
    return "".join(f"{group.tokens * len(group.members)}\t{len(group.members)}\t{group.tokens}\t{language}\t"
                   f"{' ; '.join(unit.where for unit in group.members)}\t{group.pairs[0].why}\n" for language, group in ranked)


SAYERS: Dict[str, Callable[[Sequence[Group], Sequence[str]], str]] = {"rows": rows_text, "groups": groups_text}


def follow_up(code: int, command: str) -> str:
    """What follows the engine's verdict: on a refusal, name the files whose rows rose; after an `update` it allowed, record
    the file rows; else nothing."""
    if code == 1:
        return "rose"
    return "record" if code == 0 and command == "update" else ""


def say_kept(spec: baseline_ratchet.Spec, refused: List[str]) -> int:
    """1 when a kept file is past its exception row's limit (each said), else 0."""
    return int(baseline_ratchet.say_lines(frame_text.EXCEPTION_ROWS.format(title=spec.title, exceptions=spec.exceptions),
                                          refused, frame_text.EXCEPTION_ROWS_HINT))


def say_risen(spec: baseline_ratchet.Spec, rows: Dict[str, float], before: str, files: Files) -> None:
    baseline_ratchet.say_lines(f"{spec.title}: the files whose rows rose (where the duplicate went):", risen_files(rows, before), HINT)


def record_files(spec: baseline_ratchet.Spec, rows: Dict[str, float], before: str, files: Files) -> None:
    files.write_text(spec.baseline, files.read_text(spec.baseline) + "\n".join([FILE_ROWS] + file_lines(rows)) + "\n")


FOLLOW_UPS: Dict[str, Callable[[baseline_ratchet.Spec, Dict[str, float], str, Files], None]] = {
    "rose": say_risen, "record": record_files, "": lambda spec, rows, before, files: None}


def baseline_file_rows(text: str) -> Dict[str, float]:
    return {key: value for (kind, key), value in baseline_ratchet.parse(text).items() if kind == FILES}


def baselines_before(command: str, ranges: Sequence[str], before: str, checkout: Checkout, baseline: str) -> List[str]:
    """The baseline texts a commit is judged against: each `--range`'s start (a check), else the baseline as it stands before
    this `update` writes it. A check with no range sees the baseline the commit's own update recorded, so it judges nothing."""
    if command == "check" and ranges:
        return [trailers.text_at(rng.split("..")[0], baseline, checkout.repo) for rng in ranges]
    return [before] if command == "update" else []


def new_places(found: Sequence[Group], free: Dict[str, float], old: str) -> List[str]:
    """Each group whose members ALL sit in files the old baseline holds no row for, in a language it held a total for: new
    duplication in new places. A fall elsewhere nets the repo-wide total to zero and would hide it; a split or an extraction
    leaves a member in a baselined file, so it is no such group. An empty old baseline (the gate opting in) judges nothing."""
    rows = baseline_ratchet.parse(old)
    base = baseline_file_rows(old)
    return [f"{language} {' ; '.join(unit.where for unit in group.members)}" for language, group in found
            if (TOTAL, language) in rows and all(m.file in free and m.file not in base for m in group.members)]


def say_new_places(spec: baseline_ratchet.Spec, lines: List[str]) -> bool:
    return baseline_ratchet.say_lines(f"{spec.title}: groups whose members all sit in files the baseline holds no row for (new duplication "
                                      "in new places, which a fall elsewhere would net to zero):", lines, HINT)


def say_migration(before: str, totals: List[gate_run.Row], covered: Callable[[], Tuple[str, ...]]) -> None:
    """Why a v0.39.0 baseline did not migrate, and the way out (said only when the baseline still holds its `all` total)."""
    was = baseline_ratchet.parse(before).get((TOTAL, V0390_TOTAL))
    if was is None:
        return
    now = v0390_held({(kind, key): value for kind, key, value in totals}, covered())
    if now > was:
        print(f"{TOTAL} {V0390_TOTAL} {baseline_ratchet.show(was)} (v0.39.0) covered {' '.join(covered())}, which now hold "
              f"{baseline_ratchet.show(now)}: migrate first (the bump commit with the languages v0.39.0 read, `update`, the "
              "baseline committed), then extract the new copies; a language v0.39.0 did not read joins frozen.")


def fresh_places(spec: baseline_ratchet.Spec, found: Sequence[Group], rows: Dict[str, float], args: argparse.Namespace,
                 checkout: Checkout, before: str) -> bool:
    """Whether a group sits wholly in new places (said when it does), against each baseline the commit is judged from."""
    olds = baselines_before(args.command, args.range, before, checkout, spec.baseline)
    return say_new_places(spec, sorted({line for old in olds for line in new_places(found, rows, old)}))


def verdict(spec: baseline_ratchet.Spec, found: Sequence[Group], rows: Dict[str, float], refused: List[str], totals: List[gate_run.Row],
            read: Dict[str, int], args: argparse.Namespace, checkout: Checkout, before: str) -> int:
    """The worst of: a group in new places, the engine's verdict on the totals, a kept file past its limit. A group in new places
    turns an `update` into a `check` (it writes nothing: the engine writes the baseline only for an update it allows)."""
    blocked = fresh_places(spec, found, rows, args, checkout, before)
    command = {False: args.command, True: "check"}[blocked]
    return max(int(blocked), gate_run.judge(spec, totals, scanned(read), command, args.range, checkout), say_kept(spec, refused))


def judged(spec: baseline_ratchet.Spec, found: Sequence[Group], read: Dict[str, int], args: argparse.Namespace,
           checkout: Checkout, covered: Callable[[], Tuple[str, ...]]) -> int:
    """The engine's verdict on each language's total, the kept files' limits, then its follow-up (follow_up)."""
    files = checkout.files
    rows, refused = kept_apart(file_rows(found), baseline_ratchet.exception_text(spec, files))
    before = baseline_ratchet.file_text(spec.baseline, files) or ""
    totals = total_rows(rows, language_of(found), languages_of(checkout.registry))
    code = verdict(spec, found, rows, refused, totals, read, args, checkout, before)
    if code == 1:
        say_migration(before, totals, covered)
    FOLLOW_UPS[follow_up(code, args.command)](spec, rows, before, files)
    return code


def ratchet_of_gate(git: tool_git.Git, checkout: Checkout, args: argparse.Namespace) -> int:
    opted_in(checkout.registry)
    found, read = measured_groups(git, checkout)
    if args.command in SAYERS:
        print(SAYERS[args.command](found, languages_of(checkout.registry)), end="")
        return 0
    covered = functools.lru_cache(maxsize=None)(lambda: v0390_languages(git, checkout))
    return judged(spec_for(checkout.registry, covered), found, read, args, checkout, covered)


def main(argv: List[str]) -> int:
    commands = ("check", "update", "rows", "groups")
    return gate_run.run_in("concept gate", gate_run.arguments(__doc__, argv, commands, False), ratchet_of_gate)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
