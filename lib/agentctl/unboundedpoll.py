# agentctl, part `unboundedpoll`: THE UNBOUNDED-POLL GUARD (claude-hooks/unbounded-poll-guard): a background poll loop with no bound, refused
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

"""Refuse a background poll loop that has no bound: it outlives the agent that started it.

On 2026-11-18 seven background `until grep -q DONE log; do sleep 10; done` loops were still running 22-46 hours after
the agents that started them had finished, and agents' land watchers outlived their agents the same way: nothing ends
a loop whose condition never comes true. foreground-wait-guard only reads FOREGROUND waits.

PreToolUse on Bash: for a call with run_in_background, or a command that backgrounds part of
itself with `&`, DENIES (exit 2, the reason and a one-command fix on stderr) any of:
  - a `while` / `until` loop that sleeps (`sleep` anywhere in it) with no bound of its own;
  - a `for ((;;))` loop that sleeps;
  - `tail -f` / `-F` / `--follow` without `--pid`.
Bounded, and so allowed: a `for i in $(seq 1 N)` / `{1..N}` / list count; a loop reading a deadline or a counter
(`$SECONDS`, `date +%s`, a variable named *deadline*, or `-lt`/`-le`/`-gt`/`-ge` / `(( i < N ))` on a variable the
loop counts up with `$((...))`, `++`, `+=` or `let`); a `timeout N` (N > 0)
wrapper around the shell or script that runs the loop, or around `tail -f`; the repository's wait-for and ci-wait (.claude/guards.tsv) and
agentctl's waits, which are commands with their own bound, not loops. A loop that never sleeps (`while read`, an
argument parser) is no poll. It reads, beside the command itself: `bash -c` / `sh -c` / `zsh -c` scripts, a heredoc
fed to a shell or written to a file the command then runs, and a script file the command runs from a temporary
directory (the scratchpad: /tmp, /private/tmp, /var/folders, any `.../scratchpad/...`) -- never a repository script,
so long-running servers (movies' scripts/sbt-warm --serve, core's bin/local-test-postgres) are never read as loops.

It reads the command, not the shell: what it cannot tokenize is allowed. Its fix names the table's `wait-for`.
Ported from movies' scripts/claude-hooks/unbounded-poll-guard and bitcashier core's copy (2026-12-29), one copy for both."""
from __future__ import annotations

import io
import os
import re
import shlex
from typing import Any, Callable, Dict, List, Mapping, Optional, Protocol, Sequence, Tuple

from agentctl import shellwords as _shell_words

shell: Any = _shell_words  # the reader's helpers, typed as loosely as this guard's own


REDIRECTS = {"<", ">", ">>", ">&", "<&", "&>", "&>>", "<<", "<<<", "<>", ">|"}
# Words after which the next word is still a command.
COMMAND_START = {"then", "do", "else", "elif", "if", "while", "until", "!", "{", "time", "nohup", "exec", "command",
                 "builtin", "env", "nice", "caffeinate", "setsid", "disown"}
OPTION_VALUES = {"-s", "-k", "--signal", "--kill-after", "-n", "-u", "-a", "-t", "-w"}
TIMEOUTS = {"timeout", "gtimeout"}
SHELLS = {"bash", "sh", "zsh"}
SCRATCH = re.compile(r"^(/private)?/tmp/|^/var/folders/|^/private/var/folders/|/scratchpad/")
MAX_SCRIPT_BYTES = 256 * 1024
MAX_DEPTH = 4
NUMERIC_TESTS = {"-lt", "-le", "-gt", "-ge"}

def advice(wait_for: str, ci_wait: str) -> str:
    return ("A background loop with no bound keeps running after you finish (movies, 2026-11-18: seven `until grep -q DONE "
            "log; do sleep 10; done` loops ran 22-46 h after their agents ended). Bound it: wait for a file with "
            f"`{wait_for} <file> --contains <text> --timeout 2h` (or `<file> <regex>`; `<file>` alone = any content), "
            f"CI with `{ci_wait}`; otherwise count (`for i in $(seq 1 120); do ...; sleep 30; done`), check a deadline "
            "(`[ $SECONDS -lt 3600 ]`) or wrap the shell or script in `timeout 7200 bash ...`; `tail -f` takes `--pid` or "
            "a `timeout`.")


class PollFinding(Exception):
    def __init__(self, what: str, fix: Optional[str] = None) -> None:
        super().__init__(what)
        self.what, self.fix = what, fix


def seconds(value: Optional[str]) -> Optional[float]:
    match = re.fullmatch(r"([0-9.]+)([smhd]?)", value or "")
    if not match:
        return None
    return float(match.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[match.group(2)]


def heredocs(command: str) -> List[Tuple[str, str]]:
    """(the line that opens it, its body) for every heredoc, in order."""
    found: List[Tuple[str, str]] = []
    pending: List[Tuple[str, str]] = []
    body: List[str] = []
    for line in command.split("\n"):
        if pending:
            if line.strip() == pending[0][0]:
                found.append((pending[0][1], "\n".join(body)))
                pending.pop(0)
                body = []
            else:
                body.append(line)
            continue
        pending.extend((m.group(2), line) for m in shell.HEREDOC.finditer(line))
    return found


def positions(words: Sequence[str]) -> List[bool]:
    """For each word, whether it stands where the shell reads a command name."""
    out: List[bool] = []
    position, prefix = True, False
    for index, word in enumerate(words):
        if shell.is_punctuation(word):
            out.append(False)
            position, prefix = word not in REDIRECTS, False
            continue
        out.append(position)
        if position:
            position, prefix = after_command_word(word, words[index - 1], prefix)
    return out


def after_command_word(word: str, previous: str, prefix: bool) -> "Tuple[bool, bool]":
    """(whether the next word is still where a command name may stand, whether a command prefix is open) after `word`,
    which stood where one does."""
    if word in COMMAND_START or word in TIMEOUTS:
        return True, word not in ("then", "do", "else", "elif", "if", "while", "until", "!", "{")
    if shell.ASSIGNMENT.match(word):
        return True, prefix
    if prefix and (word.startswith("-") or seconds(word) is not None or previous in OPTION_VALUES):
        return True, prefix
    return False, False


def loop_end(words: Sequence[str], where: Sequence[bool], start: int) -> int:
    """The index of the `done` closing the loop whose keyword is at `start` (len(words) when it never closes)."""
    depth = 0
    for index in range(start + 1, len(words)):
        if not where[index]:
            continue
        if words[index] == "do":
            depth += 1
        elif words[index] == "done":
            depth -= 1
            if depth == 0:
                return index
    return len(words)


def sleeps(words: Sequence[str], where: Sequence[bool]) -> bool:
    return any(where[i] and os.path.basename(w) == "sleep" for i, w in enumerate(words))


def has_bound(words: Sequence[str]) -> bool:
    joined = " ".join(words)
    compares = any(w in NUMERIC_TESTS for w in words) or re.search(r"\( \(.*[<>]", joined)
    # a clock read AND compared (`[ $SECONDS -gt 3600 ]`): a loop that merely prints `$SECONDS` is not bounded by it
    if compares and any("SECONDS" in w or "deadline" in w.lower() or "+%s" in w for w in words):
        return True
    # a counter: a numeric comparison AND something counting up (`$((n+1))`, `n++`, `n+=1`, `let`); a comparison
    # alone may read a count that never comes (`until [ $(grep -c x f) -ge 3 ]`)
    counts = re.search(r"\$ \( \(|\+\+|\+=|(^| )(let|expr) ", joined)
    return bool(compares and counts)


def fix_for(condition: List[str], region: List[str], keyword: str) -> Optional[str]:
    """The wait-for arguments (the table's `wait-for` tool runs them) that replace an `until <file check>; do sleep N;
    done`, or None."""
    if keyword != "until" or any(w in ("!", "&&", "||", "|", ";") for w in condition):
        return None
    target = wait_target(condition)
    if target is None:
        return None
    poll = poll_interval(region)
    poll_flag = f" --poll {poll}" if poll and poll != "5" else ""
    return f"{target} --timeout 2h{poll_flag}"


def poll_interval(region: "List[str]") -> "Optional[str]":
    """The first `sleep N` argument of the loop's body, as written; None when it has none."""
    for index, word in enumerate(region[:-1]):
        if word == "sleep" and seconds(region[index + 1]) is not None:
            return region[index + 1]
    return None


def wait_target(condition: "List[str]") -> "Optional[str]":
    """What wait-for is given for a file check (`[ -s f ]`) or a `grep` the loop polls, or None."""
    if condition[:1] in (["["], ["[["], ["test"]) and len(condition) >= 3 and condition[1] in ("-s", "-f", "-e"):
        return shlex.quote(condition[2])
    return grep_target(condition) if condition[:1] == ["grep"] else None


def grep_target(condition: "List[str]") -> "Optional[str]":
    """`<file> <how>` for a `grep [options] <pattern> <file>` the loop polls: a regex when it reads as one, else a plain text."""
    options = [w for w in condition[1:] if w.startswith("-")]
    operands = [w for w in condition[1:] if not w.startswith("-") and not shell.is_punctuation(w)]
    if len(operands) < 2:
        return None
    pattern, file = operands[0], operands[1]
    regex = "e" in "".join(options).lower() or re.search(r"[\\^$|()\[\]*+?{}]", pattern)
    how = shlex.quote(pattern) if regex else f"--contains {shlex.quote(pattern)}"
    return f"{shlex.quote(file)} {how}"


def expand_variables(path: str, assigned: "Dict[str, str]", env: "Mapping[str, str]") -> str:
    return re.sub(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?",
                  lambda m: assigned.get(m.group(1), env.get(m.group(1), m.group(0))), path)


def assignments(words: "List[str]") -> "Dict[str, str]":
    return dict(w.split("=", 1) for w in words if shell.ASSIGNMENT.match(w))


def timeout_end(words: "List[str]", index: int) -> "Tuple[int, Optional[bool]]":
    """Past the options of a `timeout` at index - 1: where its command starts, and whether a duration bounded it
    (None when the words ran out before one)."""
    while index < len(words) and not shell.is_punctuation(words[index]):
        value = words[index]
        if value in OPTION_VALUES:
            index += 2
        elif value.startswith("-"):
            index += 1
        else:
            return index + 1, bool(seconds(value))
    return index, None


def check_while(words: "List[str]", where: "List[bool]", index: int) -> None:
    """Raises PollFinding for the `while` / `until` loop at index when it sleeps and has no bound."""
    end = loop_end(words, where, index)
    region, region_where = words[index:end + 1], where[index:end + 1]
    if not sleeps(region, region_where) or has_bound(region):
        return
    body_start = next((i for i in range(len(region)) if region_where[i] and region[i] == "do"), len(region))
    condition = [w for w in region[1:body_start] if w not in (";", "\n")]
    raise PollFinding(f"`{words[index]} {' '.join(condition)[:80]}; do ... sleep ...; done` has no bound",
                  fix_for(condition, region, words[index]))


def check_for(words: "List[str]", where: "List[bool]", index: int) -> None:
    """Raises PollFinding for the `for ((;;))` loop at index when it sleeps."""
    end = loop_end(words, where, index)
    region, region_where = words[index:end + 1], where[index:end + 1]
    endless = region[1:3] == ["(", "("] and re.match(r"\( \( ;\s*; \) \)", " ".join(region[1:7]))
    if endless and sleeps(region, region_where):
        raise PollFinding("`for ((;;)); do ... sleep ...; done` has no bound")


def check_tail(arguments: "List[str]") -> None:
    follows = any(re.fullmatch(r"-[a-zA-Z0-9]*[fF][a-zA-Z0-9]*", a) or a.startswith("--follow") for a in arguments)
    if follows and not any(a.startswith("--pid") for a in arguments):
        raise PollFinding("`tail -f` never ends by itself")


def arguments_after(words: "List[str]", index: int) -> "List[str]":
    """The words of the command at index, up to its next punctuation."""
    arguments: "List[str]" = []
    for later in words[index + 1:]:
        if shell.is_punctuation(later):
            break
        arguments.append(later)
    return arguments


def shell_script_operand(arguments: "List[str]") -> "Tuple[bool, Optional[str]]":
    """For a shell's (or `source`'s) arguments: (whether the script is inline, its inline text or its file's path)."""
    rest = list(arguments)
    while rest and rest[0].startswith("-") and rest[0] != "-c":
        rest.pop(0)
    if rest[:1] == ["-c"]:
        return True, rest[1] if len(rest) > 1 else None
    return False, rest[0] if rest else None


def heredoc_header(header: str) -> "Optional[List[str]]":
    try:
        return shell.tokens(header)
    except ValueError:
        return None


def fed_to_shell(head: "List[str]") -> bool:
    """Whether the heredoc's opening line runs a shell reading the body as its script (no `-c`)."""
    commands = [w for w, p in zip(head, positions(head)) if p and w not in COMMAND_START]
    return bool(commands) and os.path.basename(commands[0]) in SHELLS and "-c" not in head


def written_files(command: str, depth: int, check: "Callable[[str, int], None]") -> "Dict[str, str]":
    """Every file a heredoc of the command writes (path -> body); a heredoc fed to a shell is checked on the way."""
    written: "Dict[str, str]" = {}
    for header, body in heredocs(command):
        head = heredoc_header(header)
        if head is None:
            continue
        written.update({os.path.expanduser(head[i + 1]): body for i, w in enumerate(head[:-1]) if w in (">", ">>", ">|")})
        if fed_to_shell(head):
            check(body, depth + 1)
    return written


class ScriptFiles(Protocol):
    """What the reader asks of the disk: a scratch script's text (hookhost.py's SystemHost; a test's dict)."""

    def is_file(self, path: str) -> bool: ...

    def size(self, path: str) -> int: ...

    def read_text(self, path: str) -> str: ...


class Reader:
    def __init__(self, cwd: str, files: ScriptFiles, env: "Mapping[str, str]") -> None:
        self.cwd = cwd
        self.files, self.env = files, env

    def script_text(self, path: str, assigned: "Dict[str, str]", written: "Dict[str, str]") -> "Optional[str]":
        expanded = os.path.expanduser(expand_variables(path, assigned, self.env))
        if expanded in written:
            return written[expanded]
        if "$" in expanded:
            return None
        full = os.path.realpath(os.path.join(self.cwd, expanded))
        if not SCRATCH.search(full) or not self.files.is_file(full):
            return None
        try:
            if self.files.size(full) > MAX_SCRIPT_BYTES:
                return None
            return io.StringIO(self.files.read_text(full), newline=None).read()
        except OSError:
            return None

    def script_run_by(self, word: str, arguments: "List[str]", assigned: "Dict[str, str]",
                      written: "Dict[str, str]") -> "Optional[str]":
        """The text of the script the command word runs (a shell's -c text, a scratch script file), if readable."""
        name = os.path.basename(word)
        if name in SHELLS or name in ("source", "."):
            inline, operand = shell_script_operand(arguments)
            if inline or operand is None:
                return operand
            return self.script_text(operand, assigned, written)
        return self.script_text(word, assigned, written) if "/" in word else None

    def check_command(self, words: "List[str]", index: int, bounded: bool, assigned: "Dict[str, str]",
                      written: "Dict[str, str]", depth: int) -> int:
        """Checks the command at index (its tail, the script it runs); returns where the next word is."""
        arguments = arguments_after(words, index)
        if os.path.basename(words[index]) == "tail" and not bounded:
            check_tail(arguments)
        script = self.script_run_by(words[index], arguments, assigned, written)
        if script is not None and not bounded:
            self.check(script, depth + 1)
        return index + 1 + len(arguments)

    def check(self, command: str, depth: int = 0) -> None:
        """Raises PollFinding for the first unbounded poll in `command`."""
        if depth > MAX_DEPTH:
            return
        written = written_files(command, depth, self.check)
        try:
            words = shell.command_words(command)
        except ValueError:
            return
        assigned = assignments(words)
        # written files are keyed by the path as written; also by the path with its variables expanded
        for path in list(written):
            written[expand_variables(path, assigned, self.env)] = written[path]
        where = positions(words)
        bounded = False
        index = 0
        while index < len(words):
            index, bounded = self.step(words, where, index, bounded, assigned, written, depth)

    def step(self, words: "List[str]", where: "List[bool]", index: int, bounded: bool, assigned: "Dict[str, str]",
             written: "Dict[str, str]", depth: int) -> "Tuple[int, bool]":
        """Reads the word at index: the next index, and whether a `timeout` still bounds the command to come."""
        word = words[index]
        if shell.is_punctuation(word):
            return index + 1, bounded and word in REDIRECTS
        if not where[index]:
            return index + 1, bounded
        if word in TIMEOUTS:
            index, duration = timeout_end(words, index + 1)
            return index, bounded if duration is None else duration
        if word in ("while", "until", "for"):
            (check_for if word == "for" else check_while)(words, where, index)
            return index + 1, bounded
        if where[index + 1:index + 2] == [True]:
            return index + 1, bounded  # a prefix (`nohup`, `env X=1`, `nice -n 5`): the command is still to come
        return self.check_command(words, index, bounded, assigned, written, depth), False


def backgrounds_itself(command: str) -> bool:
    try:
        return "&" in shell.command_words(command)
    except ValueError:
        return False


def refusal(command: str, background: bool, reader: Reader, wait_for: str, ci_wait: str) -> Optional[str]:
    """The guard's refusal (its stderr line) of a Bash call running `command` (`background`: run_in_background), or
    None when it is allowed: a foreground command that backgrounds nothing is no poll left behind."""
    if not background and not backgrounds_itself(command):
        return None
    try:
        reader.check(command)
    except PollFinding as finding:
        fix = f" Here: `{wait_for} {finding.fix}`." if finding.fix else ""
        return f"unbounded-poll-guard: a background {finding.what}.{fix} {advice(wait_for, ci_wait)}"
    return None
