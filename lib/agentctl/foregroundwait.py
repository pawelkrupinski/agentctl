# agentctl, part `foregroundwait`: THE FOREGROUND-WAIT GUARD (claude-hooks/foreground-wait-guard): a long wait outside run_in_background, refused
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

"""Refuse a long wait run in the foreground: start it with run_in_background and end the turn instead.

wait-for, ci-wait and `agentctl wait` (whatever directory runs them: movies' scripts/, core's bin/) exist to be run in the background -- the Bash tool notifies the
agent when they exit (each one's header says so). Run in the foreground they
hold the agent in a tool call it cannot leave: a week of transcripts to 2026-11-15 shows ~180 foreground wait-for calls
a week, median 173 s each (the Bash tool's timeout sliced into ~170 s polls, called again and again), 7-11 agent-hours
a week spent watching a log.

PreToolUse on Bash: DENIES (exit 2, the reason on stderr) a call without run_in_background
whose command runs one of them in command position -- unless it is bounded to a minute or less (`--timeout 60` for
wait-for and agentctl wait, `--timeout 60s` / `--timeout 1` for ci-wait, whose bare number is minutes, or a
`timeout 60` prefix), a check that is answered at once. `--help` is allowed.
Ported from movies' scripts/claude-hooks/foreground-wait-guard and bitcashier core's copy (2026-12-29), one copy for both."""
from __future__ import annotations

import os
import re
from typing import List, Optional, Tuple

from agentctl import shellwords as shell


SHORT_WAIT_SECONDS = 60
COMMAND_START = {"then", "do", "else", "elif", "if", "while", "until", "!", "time", "nohup", "exec", "command"}

ADVICE = (
    "Start it with run_in_background=true and END YOUR TURN: the Bash tool notifies you when it exits, with its "
    "output. A foreground wait holds you in a tool call you cannot leave and burns the Bash timeout in ~170 s slices "
    "(7-11 agent-hours a week, 2026-11). For a check that should answer at once, bound it: --timeout 60 or less."
)


def seconds(value: Optional[str], bare_unit: str) -> Optional[float]:
    match = re.fullmatch(r"([0-9.]+)([smhd]?)", value or "")
    if not match:
        return None
    number, unit = float(match.group(1)), match.group(2) or bare_unit
    return number * {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]


ForegroundWait = Tuple[str, List[str], Optional[float]]  # (tool, its arguments, the seconds a `timeout` prefix bounds it to)


REDIRECTS = ("<", ">", ">>", ">&", "<&", "&>", "&>>", "<<", "<<<", "<>", ">|")
TIMEOUT_OPTIONS = ("-k", "--kill-after", "-s", "--signal")


def timeout_word(words: List[str], index: int, prefix_timeout: bool, bound: Optional[float]) -> Optional[Tuple[bool, Optional[float]]]:
    """The (in a timeout prefix, its bound) after words[index] when the word belongs to a `timeout` prefix, else None."""
    word = words[index]
    if word in ("timeout", "gtimeout"):
        return True, bound
    if prefix_timeout and bound is None and words[index - 1] in TIMEOUT_OPTIONS:
        return prefix_timeout, bound  # an option's value (-s KILL, -k 5), never timeout's duration nor the command
    if re.fullmatch(r"[0-9.]+[smhd]?", word):
        # timeout's DURATION_WORD (its options come before it); 0 disables the timeout: no bound
        return prefix_timeout, (seconds(word, "s") or None) if prefix_timeout and bound is None else bound
    return None


def is_prefix(word: str) -> bool:
    """A prefix of a command or its option: the command is still to come."""
    return word in COMMAND_START or bool(shell.ASSIGNMENT.match(word)) or word.startswith("-") or word in ("env", "nice")


def arguments_after(words: List[str], index: int) -> List[str]:
    """The words of the command at index, up to its next punctuation."""
    rest: List[str] = []
    for later in words[index + 1:]:
        if shell.is_punctuation(later):
            break
        rest.append(later)
    return rest


def after_punctuation(word: str, prefix_timeout: bool, bound: Optional[float]) -> Tuple[bool, bool, Optional[float]]:
    """(command position, in a timeout prefix, its bound) after a punctuation word: a redirect keeps the state of the
    command it belongs to, anything else starts a new command."""
    if word in REDIRECTS:
        return False, prefix_timeout, bound
    return True, False, None


def waits(words: List[str]) -> List[ForegroundWait]:
    """Each (tool, its arguments, the seconds a `timeout` prefix bounds it to or None) a waiting tool runs with, in
    command position. `timeout 30 wait-for ...` is a bounded check as much as `--timeout 30` is."""
    found: List[ForegroundWait] = []
    position, prefix_timeout, bound = True, False, None
    for index, word in enumerate(words):
        if shell.is_punctuation(word):
            position, prefix_timeout, bound = after_punctuation(word, prefix_timeout, bound)
            continue
        state = timeout_word(words, index, prefix_timeout, bound) if position else None
        if state:
            prefix_timeout, bound = state
        elif position and not is_prefix(word):
            found.extend(waiting_tool(os.path.basename(word), arguments_after(words, index), bound))
            position, prefix_timeout, bound = False, False, None
    return found


def waiting_tool(name: str, arguments: List[str], bound: Optional[float]) -> List[ForegroundWait]:
    """The wait a command in command position is, if it is one: a waiting tool itself, or a shell whose -c script runs one."""
    if name in ("wait-for", "ci-wait"):
        return [(name, arguments, bound)]
    if name == "agentctl" and arguments[:1] == ["wait"]:
        return [("agentctl wait", arguments[1:], bound)]
    if name in shell.SHELLS:
        return waits_in_script(arguments, bound)
    return []


def script_of(arguments: List[str]) -> Optional[str]:
    """The script of a shell's `-c` among its leading options (`bash -c '...'`, `bash -lc '...'`), or None."""
    for index, word in enumerate(arguments):
        if not re.fullmatch(r"-[A-Za-z]+", word):
            return None  # a script file or `-o name`: not read
        if "c" in word:
            return arguments[index + 1] if index + 1 < len(arguments) else None
    return None


def waits_in_script(arguments: List[str], bound: Optional[float]) -> List[ForegroundWait]:
    """The waits a `bash -c` script runs, read as a command of its own and still held to the `timeout` prefix of the
    shell that runs it."""
    script = script_of(arguments)
    if script is None:
        return []
    try:
        words = shell.command_words(script)
    except ValueError:
        return []
    return [(name, rest, tighter(inner, bound)) for name, rest, inner in waits(words)]


def tighter(first: Optional[float], second: Optional[float]) -> Optional[float]:
    """The smaller of two bounds, where None is no bound."""
    bounds = [b for b in (first, second) if b is not None]
    return min(bounds) if bounds else None


def flag_timeout(name: str, arguments: List[str]) -> Optional[float]:
    """The seconds a `--timeout N` / `--timeout=N` among a wait tool's `arguments` bounds it to, or None."""
    limit = None
    for flag, value in zip(arguments, arguments[1:] + [""]):
        if flag.startswith("--timeout="):
            flag, value = "--timeout", flag.partition("=")[2]
        if flag == "--timeout":
            limit = seconds(value, "m" if name == "ci-wait" else "s")
    return limit


def effective_limit(name: str, arguments: List[str], bound: Optional[float]) -> Optional[float]:
    """The seconds a wait is bounded to by its --timeout or the `timeout` prefix, the tighter; None: unbounded."""
    limit = flag_timeout(name, arguments)
    return bound if bound is not None and (limit is None or bound < limit) else limit


def unbounded_wait(command: str) -> Optional[str]:
    """The waiting tool `command` runs for longer than a short check, or None."""
    try:
        words = shell.command_words(command)
    except ValueError:
        return None
    for name, arguments, bound in waits(words):
        if "-h" in arguments or "--help" in arguments:
            continue
        limit = effective_limit(name, arguments, bound)
        if limit is None or limit > SHORT_WAIT_SECONDS:
            return name
    return None


def refusal(command: str, background: bool) -> Optional[str]:
    """The guard's refusal (its stderr line) of a Bash call running `command`, or None when it is allowed."""
    name = None if background else unbounded_wait(command)
    return f"foreground-wait-guard: `{name}` runs in the foreground. {ADVICE}" if name else None
