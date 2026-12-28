# agentctl, part `guardtable`: THE PER-REPOSITORY SETTINGS of the shared Claude Code guards (claude-hooks/), read from its .claude/guards.tsv
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

"""THE GUARD TABLE: what one repository tells the shared guards (claude-hooks/) about itself. The guards' rules are the
same everywhere; the tools they suggest and the runners they watch are the repository's.

The file is `.claude/guards.tsv` of the repository (its hook command passes it: `--table "$CLAUDE_PROJECT_DIR/.claude/guards.tsv"`).
One setting a line, tab-separated, `#` comments and blank lines skipped:

  test-runner   <name> [<name> ...]          masked-exit: a command (by basename) whose exit status is its verdict;
                                             several rows add up (none: the guard watches nothing)
  log-example   <command>                    masked-exit: the "write it to a log" command its refusal suggests
  wait-for      <path>                       unbounded-poll: the bounded file-wait tool its fix names
  ci-wait       <path>                       unbounded-poll: the bounded CI-wait tool its advice names
  worktree      <command>                    root-checkout: how an agent makes a worktree of its own
  root-command  <program> <argument|-> <why> root-checkout: a command never run in the root checkout (`-`: whatever
                                             its arguments), denied with <why>

A setting given twice takes its last value (test-runner and root-command rows add up). An unknown setting or a row
missing its values is an ERROR the guards print on stderr, the rest of the table still read: a bad row never turns a
guard off."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import FrozenSet, List, Optional, Tuple


@dataclass(frozen=True)
class RootCommand:
    """A command the root checkout must never run: `program` (a basename), with `argument` among its words unless None."""
    program: str
    argument: Optional[str]
    why: str


@dataclass(frozen=True)
class GuardTable:
    test_runners: FrozenSet[str] = frozenset()
    log_example: str = '<the run> > "$log" 2>&1; echo "exit=$?"; grep -E \'FAILED|Tests:|error\\]\' "$log"'
    wait_for: str = "wait-for"
    ci_wait: str = "ci-wait"
    worktree: str = "git worktree add -b <branch> ../<repo>-<name> origin/main"
    root_commands: Tuple[RootCommand, ...] = field(default=())


SINGLE = {"log-example": "log_example", "wait-for": "wait_for", "ci-wait": "ci_wait", "worktree": "worktree"}


def with_row(table: GuardTable, cells: List[str]) -> GuardTable:
    """The table with one row's setting applied; ValueError naming what is wrong with the row."""
    key, values = cells[0], [c for c in cells[1:] if c]
    if not values:
        raise ValueError(f"`{key}` has no value")
    if key == "test-runner":
        return replace(table, test_runners=table.test_runners | frozenset(" ".join(values).split()))
    if key in SINGLE:
        return replace(table, **{SINGLE[key]: "\t".join(values)})
    if key == "root-command":
        if len(values) < 3:
            raise ValueError("`root-command` takes <program> <argument|-> <why>")
        command = RootCommand(values[0], None if values[1] == "-" else values[1], "\t".join(values[2:]))
        return replace(table, root_commands=table.root_commands + (command,))
    raise ValueError(f"unknown setting `{key}`")


def parse(text: str) -> Tuple[GuardTable, List[str]]:
    """The table `text` sets, and one error line per row it could not read (that row skipped)."""
    table, errors = GuardTable(), []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            table = with_row(table, line.split("\t"))
        except ValueError as error:
            errors.append(f"guards.tsv line {number}: {error}")
    return table, errors
