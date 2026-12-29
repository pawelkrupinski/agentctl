# agentctl, part `claudehooks`: THE SHARED CLAUDE CODE GUARDS' composition root: the entries of claude-hooks/ run one guard here
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

"""The guards every repository's agents run (the owner, 2026-12-28: "share these"), one versioned copy in agentctl
instead of one per repository: movies' scripts/claude-hooks and bitcashier core's .claude/hooks had drifted copies.

  claude-hooks/masked-exit-guard     [--table T]                  PreToolUse Bash     maskedexit.py
  claude-hooks/foreground-wait-guard [--table T]                  PreToolUse Bash     foregroundwait.py
  claude-hooks/unbounded-poll-guard  [--table T]                  PreToolUse Bash     unboundedpoll.py
  claude-hooks/root-checkout-guard   <mode> [--table T] [--repo D] edit | bash-pre | bash-post | session-start: rootcheckout.py

A repository wires them in its .claude/settings.json, each with its table (guardtable.py: the runners it watches, the
tools it suggests):

  "command": "\\"$HOME/bin/claude-hooks/masked-exit-guard\\" --table \\"$CLAUDE_PROJECT_DIR/.claude/guards.tsv\\""

The root checkout guard's repository is `--repo`, else $CLAUDE_PROJECT_DIR, else the working directory. Exit 2 denies
(the reason on stderr), 0 allows. A broken guard never blocks: it allows the command and says on stderr that it broke,
as does a table that is missing or has a bad row (its other rows still hold)."""
from __future__ import annotations

import sys
from typing import Any, Dict, List, Optional, Tuple

from agentctl import foregroundwait, maskedexit, rootcheckout, unboundedpoll
from agentctl.guardtable import GuardTable, parse
from agentctl.hookevent import read_event
from agentctl.hookhost import SystemHost

GUARDS = ("masked-exit", "foreground-wait", "unbounded-poll", "root-checkout")
OPTIONS = ("--table", "--repo")
GUARD_USAGE = ("usage: <guard>-guard [<mode>] [--table .claude/guards.tsv] [--repo DIR] < hook-event.json  "
         "(guards: %s; root-checkout's modes: %s)" % (", ".join(GUARDS), ", ".join(rootcheckout.MODES)))


def option(argv: List[str], name: str) -> Optional[str]:
    """The value after `name` in argv, or None; ValueError when the option ends the line."""
    if name not in argv:
        return None
    index = argv.index(name) + 1
    if index >= len(argv):
        raise ValueError(f"{name} takes a value")
    return argv[index]


def positional(argv: List[str]) -> List[str]:
    """The arguments that are neither an option nor an option's value: root-checkout's mode."""
    return [word for index, word in enumerate(argv)
            if word not in OPTIONS and (index == 0 or argv[index - 1] not in OPTIONS)]


def load_table(path: Optional[str], host: SystemHost) -> Tuple[GuardTable, List[str]]:
    """The table at `path` (none given: the defaults) and what is wrong with it."""
    if path is None:
        return GuardTable(), []
    try:
        text = host.read_text(path)
    except OSError as error:
        return GuardTable(), [f"no guard table at {path} ({error.strerror}): the defaults hold"]
    return parse(text)


def bash_refusal(guard: str, event: Dict[str, Any], table: GuardTable, host: SystemHost) -> Optional[str]:
    """A Bash guard's refusal of the event's command, or None."""
    tool_input = event.get("tool_input") or {}
    command = tool_input.get("command", "")
    if not isinstance(command, str):
        return None
    background = tool_input.get("run_in_background") is True
    if guard == "masked-exit":
        return maskedexit.refusal(command, table.test_runners, table.log_example)
    if guard == "foreground-wait":
        return foregroundwait.refusal(command, background)
    reader = unboundedpoll.Reader(event.get("cwd") or host.cwd, host, host.env)
    return unboundedpoll.refusal(command, background, reader, table.wait_for, table.ci_wait)


def project_repository(argv: List[str], env: Dict[str, str], cwd: str) -> str:
    """The repository whose root checkout is guarded: --repo, else the project directory, else the working directory."""
    return option(argv, "--repo") or env.get("CLAUDE_PROJECT_DIR") or cwd


def bash_outcome(guard: str, event: Dict[str, Any], table: GuardTable, host: SystemHost) -> rootcheckout.GuardOutcome:
    refusal = bash_refusal(guard, event, table, host)
    return rootcheckout.GuardOutcome(2, refusal + "\n") if refusal else rootcheckout.GuardOutcome()


def said(guard: str, errors: List[str]) -> str:
    return "".join(f"{guard}-guard: {line}\n" for line in errors)


def outcome(guard: str, argv: List[str], host: SystemHost) -> rootcheckout.GuardOutcome:
    """What the guard answers for the event on stdin, the table's errors said first on its stderr."""
    table, errors = load_table(option(argv, "--table"), host)
    event = read_event()
    repository = project_repository(argv, host.env, host.cwd)
    result = (rootcheckout.run(positional(argv)[0], event, repository, table, host) if guard == "root-checkout"
              else bash_outcome(guard, event, table, host))
    return rootcheckout.GuardOutcome(result.code, said(guard, errors) + result.stderr, result.stdout)


def usage_error(guard: str, argv: List[str]) -> bool:
    """Whether the guard or root-checkout's mode is not one this knows."""
    return guard not in GUARDS or (guard == "root-checkout" and positional(argv)[:1] not in [[m] for m in rootcheckout.MODES])


def answer(guard: str, argv: List[str]) -> rootcheckout.GuardOutcome:
    """The guard's outcome; a broken guard never blocks: it allows the command, and says so."""
    try:
        return outcome(guard, argv, SystemHost())
    except Exception as error:  # a broken guard must not wedge every session: allow, and say so
        return rootcheckout.GuardOutcome(0, f"{guard}-guard: the guard itself broke ({type(error).__name__}: {error}); "
                                            "allowed unchecked\n")


def emit(result: rootcheckout.GuardOutcome) -> int:
    """The outcome said on the hook's stdout and stderr: its exit code."""
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    return result.code


def run_guard(guard: str, argv: List[str]) -> int:
    """Run `guard` (one of GUARDS) with its arguments `argv`; the hook's exit code."""
    if usage_error(guard, argv):
        return emit(rootcheckout.GuardOutcome(64, GUARD_USAGE + "\n"))
    return emit(answer(guard, argv))
