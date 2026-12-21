"""THE REGISTERED EXCEPTION TABLES, checked: every `table` row of the consumer's registry (config.py) is one
exemptions.Table, and this is the one command that holds them -- a row's shape, date and specific why, its kind, its key's
form, its limit against the measure, and a row added or loosened only under its kind's trailer.

    python3 -m ratchets.tables check [--table PATH ...] [--current ROWS ...] [--range A..B ...]
    python3 -m ratchets.tables staged --message FILE [--table PATH ...]     (a commit-msg hook: the staged tables)
    python3 -m ratchets.tables list                                         (the registered tables, one per line)

--table picks registered tables (default: every one). --current names measured-rows files (`kind<TAB>key<TAB>value`, a
measure's output): the rows of each table's kinds there are judged against its limits (a key past or below its row's
limit, a stale row, an unlisted key). With no --current a table's rows are checked alone (their limits are some
ratchet's to hold), and the output says so.

A ROW'S SHAPE is the table's: five columns `kind key added why limit` for a limited table, four or five for a presence
table, a key of one kind written once. A line off that shape is no row: the tables cannot be read, exit 2 (the consumer's rule,
never a skip). A key off its kind's form (`key.<kind>=` in the registry) or not among its kind's allowed keys
(`only-keys.<kind>=`) is a refusal.

EXIT. 0 every table holds; 1 a refusal (each named); 2 could not read (no registry table, a malformed row, a measured
file missing or empty, a range git cannot read)."""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from ratchets import config, exemptions, table_languages, tool_git, tool_process, trailers
from ratchets.seams.tool_files import Files

Key = Tuple[str, str]
IDENTIFIER_PATH = re.compile(r"^[A-Za-z_][\w$]*(\.[A-Za-z_][\w$]*)*$")


def sorted_paths(key: str, at_least: int) -> bool:
    paths = key.split("|")
    return len(paths) >= at_least and all(paths) and paths == sorted(paths)


KEY_FORMS: Dict[str, Callable[[str], bool]] = {
    "method": lambda key: ":" in key and all(key.split(":", 1)),   # <path>:<Owner.method>
    "member": lambda key: ":" in key and all(key.split(":", 1)),   # <path>:<member>
    "source": lambda key: bool(key) and ":" not in key and "|" not in key,
    "fileset": lambda key: sorted_paths(key, 2),                   # a clone group: its sorted file set, two or more
    "files": lambda key: sorted_paths(key, 1),                     # one file or a sorted set (a group inside one file)
    "fqn": lambda key: bool(IDENTIFIER_PATH.match(key)),
    "any": lambda key: bool(key),
}


def table_of(entry: config.TableConfig) -> exemptions.Table:
    """The exemptions.Table a registry row declares."""
    reason = exemptions.data_table_reason if entry.reason == "data-table" else exemptions.specific_reason
    return exemptions.Table(entry.path, trailers=dict(entry.trailers), only_kinds=entry.kinds, limited=entry.limited,
                            reason=reason, unlisted=entry.unlisted, standing=entry.standing,
                            distinct=entry.distinct)


def row_problem(entry: config.TableConfig, number: int, line: str, seen: Dict[Key, int]) -> Optional[str]:
    """Why one line is no row of the table (a malformed one, a key listed before), None when it is a row; records its key."""
    columns = (5,) if entry.limited else (4, 5)
    cells = line.split("\t")
    if len(cells) not in columns or not cells[0].strip() or not cells[1].strip():
        return (f"{entry.path}:{number}: not `kind<TAB>key<TAB>added<TAB>why"
                f"{'<TAB>limit' if entry.limited else '[<TAB>limit]'}`: {line!r}")
    key = (cells[0], cells[1])
    if key in seen:
        return f"{entry.path}:{number}: {cells[0]} {cells[1]} is listed twice (first on line {seen[key]})"
    seen[key] = number
    return None


def unreadable_rows(entry: config.TableConfig, text: str) -> List[str]:
    """Each line of `text` that is no row of the table, and each key written twice (`path:line: why`)."""
    seen: Dict[Key, int] = {}
    lines = [(number, line) for number, line in enumerate(text.splitlines(), 1) if line.strip() and not line.startswith("#")]
    found = [row_problem(entry, number, line, seen) for number, line in lines]
    return [problem for problem in found if problem is not None]


def key_problems(entry: config.TableConfig, text: str) -> List[str]:
    """Each row whose key is off its kind's form, or not among its kind's allowed keys."""
    out: List[str] = []
    for kind, key in sorted(exemptions.parse(text)):
        form = entry.key_forms.get(kind)
        if form and not KEY_FORMS[form](key):
            out.append(f"{kind} {key}: not a `{form}` key (the registry's key.{kind})")
        allowed = entry.only_keys.get(kind)
        if allowed is not None and key not in allowed:
            out.append(f"{kind} {key}: a {kind} row is held only for {', '.join(allowed)}; fix this key instead")
    return out


def measured_rows(paths: Sequence[str], files: Files) -> Dict[Key, float]:
    """Every `kind<TAB>key<TAB>value` row of the measured files. ValueError (exit 2): a file missing or empty, a line that is
    no row -- a measure's output that cannot be read is no measure, never a table with every row stale."""
    out: Dict[Key, float] = {}
    for path in paths:
        text = files.read_text_or(path, "")
        if not text:
            raise ValueError(f"measured rows {path} are missing or empty: measure first")
        out.update(exemptions.measured_rows(text))
    return out


def refusals(entry: config.TableConfig, text: str, measured: Optional[Mapping[Key, float]], ranges: Sequence[str],
             repo: Optional[tool_git.GitRepo] = None) -> List[str]:
    """Why the table refuses: its rows (key form, date, why, kind), the measure when one is given (`None`: rows only), and the
    ranges' trailers. ValueError for a table that cannot be read."""
    unreadable = unreadable_rows(entry, text)
    if unreadable:
        raise ValueError("; ".join(unreadable))
    table = table_of(entry)
    judged: Callable[[str], bool] = (lambda _: True) if measured is not None else (lambda _: False)
    of_kinds = {k: v for k, v in (measured or {}).items() if k[0] in table.kinds}
    return key_problems(entry, text) + exemptions.refusals(table, text, of_kinds, ranges, judged, repo)


def chosen(registry: config.Config, paths: Sequence[str]) -> List[config.TableConfig]:
    """The registered tables `paths` names (every one by default). ValueError: a path the registry does not hold, or no
    table at all (a check of nothing would pass anything)."""
    unknown = [p for p in paths if registry.table(p) is None]
    if unknown:
        raise ValueError(f"not registered tables: {', '.join(unknown)} (ratchets.tsv `table` rows)")
    entries = [registry.table(p) for p in paths] if paths else list(registry.tables)
    if not entries:
        raise ValueError("the registry holds no `table` row: nothing to check")
    return [e for e in entries if e is not None]


def check(registry: config.Config, files: Files, repo: tool_git.GitRepo, paths: Sequence[str], currents: Sequence[str],
          ranges: Sequence[str]) -> int:
    measured = measured_rows(currents, files) if currents else None
    failed = False
    for entry in chosen(registry, paths):
        text = exemptions.text_of(files, entry.path)
        found = refusals(entry, text, measured, ranges, repo)
        rows = len(exemptions.parse(text))
        if found:
            failed = True
            print(f"THE EXCEPTION TABLE {entry.path} REFUSES ({len(found)}):")
            print("\n".join(f"  - {p}" for p in found))
        judged = (f"{sum(1 for k in measured if k[0] in entry.kinds)} measured keys of its kinds" if measured is not None
                  else "rows only (no measure given)")
        print(f"tables: {entry.path}: {rows} rows, {judged}, {len(found)} refusals")
    return 1 if failed else 0


def languages(registry: config.Config) -> int:
    """Every registered ratchet table declares what it holds (`table-language`): 1 naming each that does not, 2 when the registry names none."""
    named = table_languages.registered(registry)
    if not named:
        raise ValueError("the registry names no ratchet table: nothing to check")
    missing = table_languages.undeclared(registry)
    for path in missing:
        print(f"tables: {path}: no `table-language` row (ratchets.tsv): the web page cannot say what language its rows are")
    print(f"tables: languages: {len(named) - len(missing)} of {len(named)} registered tables declare their language")
    return 1 if missing else 0


def staged(registry: config.Config, paths: Sequence[str], message: str, repo: tool_git.GitRepo) -> int:
    """The commit-msg hook: each chosen table's staged rows added or loosened against HEAD's, with no trailer of their kind
    in the message being written (its final trailer block)."""
    carried = {key for key, value in trailers.parsed(message, repo) if value}
    found: List[str] = []
    for entry in chosen(registry, paths):
        for trailer, kinds in entry.trailers.items():
            added = exemptions.added_rows(kinds)(trailers.text_at("HEAD", entry.path, repo), trailers.text_at("", entry.path, repo))
            if added and trailer.lower() not in carried:
                found += [f"staged commit: {note} (no `{trailer}: <why>` trailer in its final block)" for note in added]
    for note in found:
        print(note)
    return 1 if found else 0


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m ratchets.tables", description=(__doc__ or "").split("\n")[0])
    parser.add_argument("command", choices=["check", "staged", "list", "languages"])
    parser.add_argument("--table", action="append", default=[])
    parser.add_argument("--current", action="append", default=[])
    parser.add_argument("--range", action="append", default=[])
    parser.add_argument("--message", default="")
    args = parser.parse_args(argv)
    files, repo = Files.here(), tool_git.SubprocessGitRepo.here()  # the composition root
    try:
        registry = config.load(files, os.getcwd(), tool_process.environment())
        if args.command == "languages":
            return languages(registry)
        if args.command == "list":
            for entry in chosen(registry, args.table):
                print(f"{entry.path}\t{','.join(entry.kinds)}")
            return 0
        if args.command == "staged":
            if not args.message:
                raise ValueError("staged needs --message FILE")
            return staged(registry, args.table, files.read_text(args.message), repo)
        return check(registry, files, repo, args.table, args.current, args.range)
    except (OSError, ValueError, subprocess.CalledProcessError, tool_git.Failed) as error:
        print(f"tables: could not check: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
