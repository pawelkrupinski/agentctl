# agentctl, part `rootcheckout`: THE ROOT-CHECKOUT GUARD (claude-hooks/root-checkout-guard): agents' changes stay out of a repository's main worktree
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

"""Keep agents out of the ROOT checkout: every change is made in a worktree of its own.

The root checkout (the clone's main worktree) is shared by every agent session and must stay clean. A rule in prose was
not enough: one movies session found 92 files of uncommitted WIP sitting on it. Run as Claude Code hooks, one mode each:

  edit       PreToolUse on Edit|Write|NotebookEdit: DENIES a write to a path of the root checkout that git would
             report (tracked, or untracked and not ignored). Ignored files (.claude/settings.local.json, target/, ...)
             and every other worktree -- .claude/worktrees/* included -- are allowed.
  bash-pre   PreToolUse on Bash: DENIES a command the table's `root-command` rows name, run with the root checkout as
             its working directory (movies: its dev server, whose review pages write into the checkout they run in).
             Otherwise remembers what the root checkout's `git status` and branch were...
  bash-post  PostToolUse on Bash: ...and, when the command dirtied a new root path or switched its branch, says so to
             the agent (exit 2), which then moves the change into its worktree and undoes it. A Bash command cannot be
             read reliably before it runs, so this one reports after it.
  session-start  SessionStart: when the session starts IN the root checkout, tells the agent (as context) to make its
             worktree first -- so it starts there instead of learning it from a denied edit. Silent elsewhere.

"The root checkout" is the main worktree of the repository the hook is given (`--repo`, the project directory): no path
is configured, and every other repository is left alone. How to make a worktree is the table's `worktree` setting.
Ported from movies' scripts/claude-hooks/root-checkout-guard (2026-12-29); the dev-server rule became the table's rows."""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Protocol, Sequence, Set, Tuple

from agentctl import shellwords
from agentctl.guardtable import GuardTable, RootCommand


class Host(Protocol):
    """What the guard asks of the machine (hookhost.py's SystemHost): git, the disk, and the working and temporary
    directories, read once at its start."""
    cwd: str
    tmp: str

    def git(self, cwd: str, *args: str) -> Tuple[int, str]: ...

    def is_dir(self, path: str) -> bool: ...

    def make_directories(self, path: str) -> None: ...

    def write_text(self, path: str, text: str) -> None: ...

    def read_text(self, path: str) -> str: ...

    def remove(self, path: str) -> None: ...


@dataclass(frozen=True)
class GuardOutcome:
    """What a mode answers: its exit code, its stderr text and its stdout text."""
    code: int = 0
    stderr: str = ""
    stdout: str = ""


def real(path: str) -> str:
    return os.path.realpath(path)


def advice(table: GuardTable) -> str:
    return (f"Work in a worktree of your own: `{table.worktree}`, then edit there and `cd` into it in every command "
            "(\"don't work in the root checkout\").")


def main_worktree_of(host: Host, repo: str) -> Optional[str]:
    """The main worktree of `repo`'s repository, or None when it has none we can find."""
    code, out = host.git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if code != 0:
        return None
    common = real(out.strip())
    code, out = host.git(repo, "worktree", "list", "--porcelain")
    if code != 0:
        return None
    first = out.splitlines()[0] if out else ""
    if not first.startswith("worktree ") or real(os.path.join(first[len("worktree "):], ".git")) != common:
        return None  # a bare repository: no checkout to guard
    return real(first[len("worktree "):])


def nearest_dir(host: Host, path: str) -> str:
    d = path if host.is_dir(path) else os.path.dirname(path)
    while d and not host.is_dir(d):
        d = os.path.dirname(d)
    return d or "/"


def in_root(host: Host, root: str, path: str) -> bool:
    """Whether `path` (a file or directory, existing or not) lies in the root checkout's own tree, not another worktree's."""
    code, top = host.git(nearest_dir(host, path), "rev-parse", "--show-toplevel")
    return code == 0 and real(top.strip()) == root


def tool_input(event: Dict[str, Any]) -> Dict[str, Any]:
    return event.get("tool_input") or {}


def guard_edit(event: Dict[str, Any], root: Optional[str], table: GuardTable, host: Host) -> GuardOutcome:
    path = tool_input(event).get("file_path") or tool_input(event).get("notebook_path")
    if not path or not root:
        return GuardOutcome()
    existing = nearest_dir(host, path)  # a new file (or directory) resolves through the part of its path that exists
    path = os.path.join(real(existing), os.path.relpath(path, existing))
    if not in_root(host, root, existing):
        return GuardOutcome()  # outside any checkout, or in another worktree (its own top level)
    if host.git(root, "check-ignore", "-q", "--", os.path.relpath(path, root))[0] == 0:
        return GuardOutcome()  # ignored: never shows in `git status`, so never strands work
    return GuardOutcome(2, "BLOCKED: %s is in the shared ROOT checkout (%s), which must stay clean for every agent. %s\n"
                   % (path, root, advice(table)))


def root_state(host: Host, root: str) -> Tuple[str, Set[str]]:
    _, branch = host.git(root, "symbolic-ref", "-q", "--short", "HEAD")
    _, status = host.git(root, "status", "--porcelain", "--untracked-files=all")
    return branch.strip() or "(detached)", set(status.splitlines())


def state_file(event: Dict[str, Any], root: str, host: Host) -> str:
    """Where a Bash call's pre hook leaves the root's state for its post: one file a tool call (`tool_use_id`), so two
    calls of one session overlapping -- parallel calls, its subagents -- never judge each other's; one a session when
    the event names no call."""
    call = event.get("tool_use_id") or ""
    key = "%s-%s%s" % (event.get("session_id") or "nosession", hashlib.sha1(root.encode()).hexdigest()[:8],
                       "-" + hashlib.sha1(call.encode()).hexdigest()[:12] if call else "")
    return os.path.join(host.tmp, "root-checkout-guard", key + ".json")


def guard_session_start(event: Dict[str, Any], root: Optional[str], table: GuardTable, host: Host) -> GuardOutcome:
    if not root or not in_root(host, root, event.get("cwd") or host.cwd):
        return GuardOutcome()
    return GuardOutcome(0, "", json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": (
        "This session started in the shared ROOT checkout (%s). Edits to its files are denied and commits "
        "refused. Before changing anything, make a worktree of your own -- `%s` -- and `cd` into it in every command."
        % (root, table.worktree))}}) + "\n")


PREFIXES = {"env", "nohup", "exec", "time", "command", "nice", "caffeinate"}
KEYWORDS = {"then", "do", "else", "elif", "if", "while", "until", "!", "{"}


def simple_commands(command: str) -> List[List[str]]:
    """The words of each simple command in `command`, its assignments, prefixes (`env`, `nohup`) and keywords (`then`)
    taken off the front; redirect targets stay as (harmless) arguments. ValueError when it cannot be tokenized."""
    commands: List[List[str]] = [[]]
    for word in shellwords.command_words(command):
        if shellwords.is_punctuation(word):
            commands.append([])
        elif commands[-1] or not (shellwords.ASSIGNMENT.match(word) or word in PREFIXES or word in KEYWORDS
                                  or word.startswith("-")):
            commands[-1].append(word)
    return [c for c in commands if c]


def matches_root_command(words: Sequence[str], rule: RootCommand) -> bool:
    """`sbt ... web/run` for the row (sbt, web/run); `grep "sbt web/run" docs/x` merely names it."""
    return os.path.basename(words[0]) == rule.program and (rule.argument is None or rule.argument in words[1:])


def denied_command(command: str, rules: Sequence[RootCommand]) -> Optional[RootCommand]:
    """The row a command in COMMAND POSITION of `command` matches, unless the command changes directory first (it is
    judged to know where it goes); None for one it cannot read."""
    try:
        commands = simple_commands(command)
    except ValueError:
        return None
    if any(os.path.basename(c[0]) in ("cd", "pushd") for c in commands):
        return None
    return next((rule for c in commands for rule in rules if matches_root_command(c, rule)), None)


def guard_bash_pre(event: Dict[str, Any], root: Optional[str], table: GuardTable, host: Host) -> GuardOutcome:
    if not root:
        return GuardOutcome()
    rule = denied_command(tool_input(event).get("command") or "", table.root_commands)
    if rule and in_root(host, root, event.get("cwd") or host.cwd):
        return GuardOutcome(2, "BLOCKED: that runs `%s` in the shared ROOT checkout (%s). %s\n" % (rule.program, root, rule.why))
    branch, status = root_state(host, root)
    path = state_file(event, root, host)
    host.make_directories(os.path.dirname(path))
    host.write_text(path, json.dumps({"branch": branch, "status": sorted(status)}))
    return GuardOutcome()


def guard_bash_post(event: Dict[str, Any], root: Optional[str], table: GuardTable, host: Host) -> GuardOutcome:
    if not root:
        return GuardOutcome()
    path = state_file(event, root, host)
    try:
        before = json.loads(host.read_text(path))
    except (OSError, ValueError):
        return GuardOutcome()
    if event.get("tool_use_id"):
        try:
            host.remove(path)  # one call's state, read once: none left behind a call apiece
        except OSError:
            pass
    branch, status = root_state(host, root)
    lines = what_changed(before, branch, status, root)
    return GuardOutcome(2, "That command " + "\n".join(lines) + "\n" + advice(table) + "\n") if lines else GuardOutcome()


def what_changed(before: Dict[str, Any], branch: str, status: Set[str], root: str) -> List[str]:
    """The lines saying how the root checkout (`root`) now differs from its state before the command (`before`: its
    branch and porcelain status): a switched branch, newly dirty paths; none when it does not."""
    new = sorted(status - set(before["status"]))
    lines: List[str] = []
    if branch != before["branch"]:
        lines.append("switched the ROOT checkout's branch from %s to %s -- switch it back" % (before["branch"], branch))
    if new:
        lines.append("left these paths dirty in the ROOT checkout (%s):" % root)
        lines += ["  " + s for s in new[:20]] + (["  ... and %d more" % (len(new) - 20)] if len(new) > 20 else [])
        lines.append("Move the change into your worktree and restore these in the root (only the ones you made: "
                     "another agent's WIP stays where it is).")
    return lines


MODES = {"edit": guard_edit, "bash-pre": guard_bash_pre, "bash-post": guard_bash_post,
         "session-start": guard_session_start}


def run(mode: str, event: Dict[str, Any], repo: str, table: GuardTable, host: Host) -> GuardOutcome:
    """The outcome of one mode (a key of MODES) for the hook event, the root checkout found from `repo`."""
    return MODES[mode](event, main_worktree_of(host, repo), table, host)
