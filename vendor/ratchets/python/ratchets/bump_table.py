"""THE CONSUMER TABLE of `bin/ratchets-bump`: which repositories pin this library and how each one moves to a release. It is a
LOCAL file (default ~/.config/ratchets/consumers.tsv, `--consumers FILE`), never in this repository: the library names no consumer.
consumers/ratchets-bump.example.tsv is a commented example with placeholder names.

One row per fact, `<name><TAB><key><TAB><value>`; blank lines and `#` lines are skipped; a name of `*` is the table's own:

  *     root       DIR            a directory scanned for repositories pinning the library (the repository itself when it is one,
                                  and each checkout directly below it); a pinning repository with no row here is refused (exit 2)
  NAME  repo       DIR            the repository's own checkout (`~` is the home)
  NAME  pin        submodule PATH | command CMD    how the pin moves: the library's submodule at PATH, or CMD run in the worktree
                                  (`{tag}`, `{library}` a clone of the library, `{run}` this run's folder are filled in)
  NAME  current    CMD            command printing the pinned release tag on origin/main (a `command` pin; a submodule's is read)
  NAME  paths      PATH...        what the commit holds, space separated (default: the submodule's path)
  NAME  worktree   plain ROOT | command CMD       a worktree from origin/main: `git worktree add` under ROOT, or CMD printing its
                                  path as its last line (`{tag}` filled in)
  NAME  before     CMD            run, in order, on the old pin (a measurement the parity compares against)
  NAME  parity     CMD            run, ALL of them, after the pin moved (rows, verdicts and updates are one row each; `{sample}` is the
                                  verdicts stage's range count): every failure is collected and reported together, and any non-zero
                                  exit stops that repository (1 = a difference, 2 = could not tell; a 1 anywhere wins)
  NAME  expected   FILE           the consumer's expected-diff table: `{expected}` in a parity row is this path (a row using it needs this)
  NAME  check      CMD            run, in order, after the move is staged: the repository's own checks
  NAME  land       CMD            run, in order, only with --land
  NAME  subject    TEXT           the commit's subject (`{tag}` filled in; default `Bump the ratchets library to {tag}`)
  NAME  trailer    TEXT           the commit's final trailer line, if its conventions have one
  NAME  timeout    SECONDS        the repository's whole bump (default 7200)
  NAME  owner      TEXT           optional: the session or person that moves this pin; the bump prints it and refuses the row unless
                                  the caller says `--owner TEXT` (or RATCHETS_BUMP_OWNER=TEXT); no row, anyone may

A command is run by `bash -c` in the worktree (the repository for `current`), `set -euo pipefail`, TMPDIR and the JVM's
java.io.tmpdir under a short /tmp root (bump_run.SCRATCH_ROOT: sbt's fork socket path must stay under 104 bytes)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

DEFAULT_SUBJECT = "Bump the ratchets library to {tag}"
DEFAULT_TIMEOUT = 7200
SINGLE_KEYS = ("repo", "pin", "current", "paths", "worktree", "subject", "trailer", "timeout", "owner", "expected")
LIST_KEYS = ("before", "parity", "check", "land")
SUBMODULE, COMMAND, PLAIN = "submodule", "command", "plain"


@dataclass(frozen=True)
class Consumer:
    name: str
    repo: str
    pin_kind: str
    pin_value: str
    current: Optional[str]
    paths: Tuple[str, ...]
    worktree_kind: str
    worktree_value: str
    before: Tuple[str, ...]
    parity: Tuple[str, ...]
    check: Tuple[str, ...]
    land: Tuple[str, ...]
    subject: str
    trailer: str
    timeout: int
    owner: str = ""
    expected: str = ""


@dataclass(frozen=True)
class Table:
    roots: Tuple[str, ...]
    consumers: Tuple[Consumer, ...]


def expand(path: str, home: str) -> str:
    return home + path[1:] if path == "~" or path.startswith("~/") else path


def read_rows(text: str) -> Dict[str, Dict[str, List[str]]]:
    """{name: {key: [values in order]}}; ValueError on a line that is no `name key value` row or a key no consumer has."""
    rows: Dict[str, Dict[str, List[str]]] = {}
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        cells = line.split("\t")
        if len(cells) != 3 or not all(cell.strip() for cell in cells):
            raise ValueError(f"line {number}: not `name<TAB>key<TAB>value`: {line!r}")
        name, key, value = (cell.strip() for cell in cells)
        if key not in SINGLE_KEYS + LIST_KEYS + ("root",):
            raise ValueError(f"line {number}: unknown key {key!r}")
        rows.setdefault(name, {}).setdefault(key, []).append(value)
    return rows


def one(name: str, facts: Dict[str, List[str]], key: str) -> Optional[str]:
    values = facts.get(key, [])
    if len(values) > 1:
        raise ValueError(f"{name}: `{key}` given {len(values)} times")
    return values[0] if values else None


def kind_and_value(name: str, key: str, text: Optional[str], kinds: Tuple[str, ...]) -> Tuple[str, str]:
    kind, _, value = (text or "").partition(" ")
    if kind not in kinds or not value.strip():
        raise ValueError(f"{name}: `{key}` is `{' | '.join(kinds)} VALUE`, not {text!r}")
    return kind, value.strip()


def pin_and_paths(name: str, facts: Dict[str, List[str]]) -> Tuple[str, str, Optional[str], Tuple[str, ...]]:
    """(pin kind, pin value, current command, paths); ValueError when a command pin lacks its `current` or `paths`."""
    pin_kind, pin_value = kind_and_value(name, "pin", one(name, facts, "pin"), (SUBMODULE, COMMAND))
    paths = (one(name, facts, "paths") or (pin_value if pin_kind == SUBMODULE else "")).split()
    current = one(name, facts, "current")
    if not paths or (pin_kind == COMMAND and current is None):
        raise ValueError(f"{name}: a `command` pin needs `current` and `paths` rows")
    return pin_kind, pin_value, current, tuple(paths)


def expected_path(name: str, facts: Dict[str, List[str]]) -> str:
    """The `expected` row's path (empty when none); ValueError when a parity or check row uses `{expected}` without one."""
    expected = one(name, facts, "expected") or ""
    if not expected and any("{expected}" in row for row in facts["parity"] + facts.get("check", [])):
        raise ValueError(f"{name}: a row uses `{{expected}}` but there is no `expected` row")
    return expected


def consumer_of(name: str, facts: Dict[str, List[str]], home: str) -> Consumer:
    repo = one(name, facts, "repo")
    if repo is None or not facts.get("parity"):
        raise ValueError(f"{name}: needs a `repo` row and a `parity` row (a pin moved with nothing judging it)")
    pin_kind, pin_value, current, paths = pin_and_paths(name, facts)
    expected = expected_path(name, facts)
    worktree_kind, worktree_value = kind_and_value(name, "worktree", one(name, facts, "worktree"), (PLAIN, COMMAND))
    return Consumer(name, expand(repo, home), pin_kind, pin_value, current, paths, worktree_kind,
                    expand(worktree_value, home) if worktree_kind == PLAIN else worktree_value, tuple(facts.get("before", [])),
                    tuple(facts["parity"]), tuple(facts.get("check", [])), tuple(facts.get("land", [])),
                    one(name, facts, "subject") or DEFAULT_SUBJECT, one(name, facts, "trailer") or "",
                    int(one(name, facts, "timeout") or DEFAULT_TIMEOUT), one(name, facts, "owner") or "", expected)


def parse_table(text: str, home: str) -> Table:
    """The table; ValueError (the file cannot be used) when a row is malformed or there is no root or no consumer."""
    rows = read_rows(text)
    own = rows.pop("*", {})
    if set(own) - {"root"} or not own.get("root"):
        raise ValueError("the `*` rows are `root DIR` rows, and there must be at least one")
    if not rows:
        raise ValueError("the table names no consumer")
    return Table(tuple(expand(root, home) for root in own["root"]),
                 tuple(consumer_of(name, facts, home) for name, facts in rows.items()))
