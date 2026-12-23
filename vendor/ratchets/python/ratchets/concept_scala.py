"""THE SCALA UNITS of the concept measure: the units file `ratchets.quality.ConceptUnits` (jvm/, scalameta) wrote over the
production Scala, at the registry's `concept-scala-units` path. A JVM measure runs in the consumer's own build (its quality task
runs the main, as it runs the other JVM measures; the library's own `sbt measureSelf`), so the gate reads what it wrote and
trusts none of it blind. THE SOURCE SET IS THE GATE'S OWN: every tracked `.scala` under a top-level module's `src/main/scala`,
the modules `quality/baselines/measure-rules.tsv` names `excluded-module` left out (the rule every JVM measure finds production
sources by: QualityReport.productionFiles), then `concept-skip`. Each of these is could not measure (ValueError naming every
file and what to do), never fewer units --

  missing    no units file, or one that is not the reader's object
  unread     a source the reader could not parse or that nests too deeply (named with why)
  unseen     a production source of the set the units file does not hold (a new module, a file named alone, an empty file)
  foreign    a source the units file holds that is no production source of the set (untracked, excluded, gone)
  stale      a source whose bytes changed since it was read (each source's SHA-256 is recomputed from the checkout)"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Dict, List, Set, Tuple

from ratchets import tool_git
from ratchets.concept_units import Unit, unit_of
from ratchets.seams.tool_files import Files

MAIN = "ratchets.quality.ConceptUnits"
RERUN = f"run {MAIN} (the quality task that writes it) over this checkout"
MEASURE_RULES = "quality/baselines/measure-rules.tsv"  # where QualityReport.measureRules reads them
EXCLUDED = "excluded-module"
PRODUCTION = ("src", "main", "scala")
Read = Tuple[List[Unit], int]


def loaded(files: Files, path: str) -> Dict[str, Any]:
    """The units file's object; ValueError when it is missing or not the reader's."""
    if not path:
        raise ValueError("concept-languages names scala but no `setting concept-scala-units`: the gate would read no Scala")
    try:
        found = json.loads(files.read_bytes(path).decode("utf-8"))
    except FileNotFoundError:
        raise ValueError(f"no Scala concept units at {path}: {RERUN}") from None
    except ValueError as error:
        raise ValueError(f"{path}: not a units file ({error}): {RERUN}") from None
    if not isinstance(found, dict) or not all(isinstance(found.get(k), t) for k, t in
                                              (("sources", list), ("unread", dict), ("units", list))):
        raise ValueError(f"{path}: not a units file (no sources, unread and units): {RERUN}")
    return found


def digests(found: Dict[str, Any]) -> Dict[str, str]:
    """Each source the reader read with its SHA-256 (its `{sha256, path}` rows; ValueError naming a row that is neither)."""
    try:
        return {str(row["path"]): str(row["sha256"]) for row in found["sources"]}
    except (KeyError, TypeError) as error:
        raise ValueError(f"a `sources` row without {error}: {RERUN}") from None


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def excluded_modules(files: Files) -> Set[str]:
    """The top-level modules the measure rules leave out (none without the table)."""
    if not files.is_file(MEASURE_RULES):
        return set()
    cells = (line.split("\t") for line in files.read_text(MEASURE_RULES).splitlines() if not line.startswith("#"))
    return {row[1] for row in cells if len(row) > 1 and row[0] == EXCLUDED}


def production_sources(tracked: List[str], excluded: Set[str], skip: "re.Pattern[str]") -> Set[str]:
    """The tracked `.scala` under a module's `src/main/scala`, the excluded modules and the skipped paths left out."""
    return {path for path in tracked for parts in [path.split("/")]
            if path.endswith(".scala") and tuple(parts[1:4]) == PRODUCTION and parts[0] not in excluded and not skip.search(path)}


def refusals(found: Dict[str, Any], expected: Set[str], files: Files, skip: "re.Pattern[str]") -> List[str]:
    """Why the units cannot be judged: each unread, unseen, foreign and stale source."""
    held = {path: sha for path, sha in digests(found).items() if not skip.search(path)}
    out = [f"{path}: could not read its concept units: {why}" for path, why in sorted(found["unread"].items())]
    out += [f"{path}: a production source the units file does not hold: {RERUN}" for path in sorted(expected - set(held))]
    out += [f"{path}: in the units file but no tracked production source (untracked, excluded or gone): {RERUN}"
            for path in sorted(set(held) - expected)]
    out += [f"{path}: changed since its units were written: {RERUN}" for path, sha in sorted(held.items())
            if path in expected and (not files.is_file(path) or digest(files.read_bytes(path)) != sha)]
    return out


def units(git: tool_git.Git, files: Files, path: str, skip: "re.Pattern[str]") -> Read:
    """The Scala units of the production sources and how many there are; ValueError when the units file is not theirs."""
    expected = production_sources(git.lines("ls-files"), excluded_modules(files), skip)
    found = loaded(files, path)
    refused = refusals(found, expected, files, skip)
    if refused:
        raise ValueError("the Scala concept units cannot be judged:\n  " + "\n  ".join(refused))
    return [unit for unit in (unit_of(row, MAIN) for row in found["units"]) if unit.file in expected], len(expected)
