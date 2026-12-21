"""WHAT EACH REGISTERED RATCHET TABLE HOLDS: a `table-language <path> <Language>[,<Language>...]` row of the registry (config.py)
declares the language of the rows of one baseline or exception table, once, where the table is registered; `measurement` says its
rows measure no code. The web page (web/src/language.ts) and the results artifact (results.py: a gate's `languages`) read it, so
no row of the page is of an unknown language. `python3 -m ratchets.tables languages` refuses a registered table with none."""
from __future__ import annotations

from typing import List, Mapping, Sequence

from ratchets import config


def registered(registry: config.Config) -> List[str]:
    """The ratchet tables the registry names: its `table` rows, the baselines its `floor` rows name (a gate in use has a vacuity
    floor; a setting's default path is no evidence the gate runs) and each `quality-language`'s baseline (its option, else the
    default path), in registry order without repeats."""
    floors = [name.rsplit(":", 1)[0] for name in registry.floors]
    return list(dict.fromkeys([t.path for t in registry.tables] + floors + quality_language_baselines(registry)))


def quality_language_baselines(registry: config.Config) -> List[str]:
    found: List[str] = []
    for name, value in registry.settings.items():
        if name.startswith(config.QUALITY_LANGUAGE_PREFIX):
            language = name[len(config.QUALITY_LANGUAGE_PREFIX):]
            found.append(config.table_options(value).get("baseline") or f"quality/{language}-quality-baseline.tsv")
    return found


def undeclared(registry: config.Config, paths: Sequence[str] = ()) -> List[str]:
    """The registered tables (or only `paths`) with no `table-language` row."""
    return [path for path in (paths or registered(registry)) if path not in registry.table_languages]


def of_table(registry: config.Config, path: str) -> List[str]:
    """The languages declared for the table at `path`; [] when none are (an older registry: results then say so, never guess)."""
    declared: Mapping[str, Sequence[str]] = registry.table_languages
    return list(declared.get(path, ()))
