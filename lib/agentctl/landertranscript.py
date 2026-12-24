# agentctl, part `landertranscript`: the lander's Claude transcript: the `agentctl land` calls found in the newest transcript of the session or its subagent, and its cwd
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from contextlib import suppress
from itertools import islice
from typing import Any, Generator
from agentctl.escalationtable import re
from agentctl.govpool import json
from agentctl.statefile import mtime, note_failure
from agentctl.clock import wall_epoch
from agentctl.claudefiles import claude_projects_root
from agentctl.textfiles import glob_paths
from agentctl.procs import ps_rows
from agentctl.knobread import claude_pid_env


# ---------------------------------------------------------------- the lander (the owner, 2026-11-01: "remember which
# agent landed what change"). Every `agentctl land` records who ran it (lander_record): the Claude session
# ($CLAUDE_CODE_SESSION_ID), the subagent when the land ran inside one (its transcript under <session>/subagents/: the
# session id alone names the orchestrator, which spawned it), the transcript, the worktree, the branch, the cwd -- and
# each commit's KEYS (sha, patch-id, subject, author time: a landing rebases, so a commit on main is found again by its
# patch-id or its subject and time, never by its sha alone). A queued change carries it in its change item; a direct
# land (no queue: the other repos) writes a `lander` item. Both live in the reconciler's store for 14 days, across
# restarts and batches (one push carries several changes: each commit maps to its own change). Once a change has
# landed, the tick notes its commits on main (`landed_commits`: main sha -> patch-id). The blame part reads it.
LANDER_TRANSCRIPT_WINDOW = 600   # s: a transcript written this recently that ran `agentctl land` is the lander's


TRANSCRIPT_CWD_LINES = 51  # the first lines of a transcript that may say where its session ran


LAND_CALL = re.compile(r"agentctl land(?![ \t]+(status|hold|release|cancel|--help)\b)(?=[\s;&|)'\"]|$)")


def _tail_lines(path: str, size: int = 256 * 1024) -> list[dict[str, Any]]:
    """The transcript's JSON entries in its last `size` bytes (a partial first line dropped)."""
    try:
        with open(path, "rb") as f:
            n = os.path.getsize(path)
            f.seek(max(0, n - size))
            data = f.read().decode(errors="replace")
    except OSError:
        return []
    return json_entries(data, n > size)


def json_entries(data: str, cut: bool) -> list[dict[str, Any]]:
    """The JSON entries of the transcript text `data`, one per line, a line that is not JSON skipped; `cut`: the text
    starts mid-line, so its first line is dropped."""
    lines = data.splitlines()[1:] if cut else data.splitlines()
    out: list[dict[str, Any]] = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def _bash_commands(d: Any) -> Any:
    """The commands of the tool calls one transcript line makes."""
    for block in _content_blocks(d):
        cmd = _tool_command(block)
        if cmd is not None:
            yield cmd


def _content_blocks(d: Any) -> list[Any]:
    """The content blocks of one transcript line's message; none when the line has another shape."""
    msg = d.get("message") if isinstance(d, dict) else None
    content = msg.get("content") if isinstance(msg, dict) else None
    return content if isinstance(content, list) else []


def _tool_command(block: Any) -> str | None:
    """The command of one tool_use block; None for any other block or a command that is no string."""
    if not (isinstance(block, dict) and block.get("type") == "tool_use"):
        return None
    cmd = (block.get("input") or {}).get("command")
    return cmd if isinstance(cmd, str) else None


def land_calls(path: str) -> list[tuple[str, str]]:
    """[(timestamp, command)] of the Bash calls in a transcript's tail that run `agentctl land` (not land status etc.):
    a call, never a mention -- a subagent that only read about land is no lander (2026-11-17)."""
    return land_calls_in(_tail_lines(path))


def land_calls_in(entries: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """[(timestamp, command)] of the Bash calls in transcript `entries` that run `agentctl land`."""
    return [(str(d.get("timestamp") or ""), cmd) for d in entries for cmd in _bash_commands(d) if LAND_CALL.search(cmd)]


def shell_args_text(args: str) -> str:
    """A process's `ps` command line as the shell got it: ps's \\012 / \\011 escapes and the eval wrapper's '"'"'
    quoting undone, so a Bash tool call's command reads as a substring of its shell's."""
    return args.replace("'\"'\"'", "'").replace("\\012", "\n").replace("\\011", "\t")


def process_ancestry(stop_pid: int | None = None, depth: int = 8) -> list[str]:
    """The command lines (shell_args_text) of this process's ancestors up to the Claude process (stop_pid): the
    calling Bash tool call's shell is among them."""
    out: list[str] = []
    pid = os.getppid()
    for _ in range(depth):
        if pid <= 1 or pid == stop_pid:
            break
        rows = ps_rows(("ppid", "args"), pids=(pid,), wide=True)
        if not rows:
            break
        out.append(shell_args_text(rows[0].args))
        pid = rows[0].ppid
    return out


def _land_tier(cmd: str, ancestry: Any, wt: str | None, worktree: str | None) -> int:
    """How surely a land call is THIS land: 2 the call this process runs under (its command in an ancestor's command
    line), 1 a call naming the land's worktree, 0 any land call."""
    if any(cmd.strip() and cmd.strip() in a for a in ancestry):
        return 2
    return 1 if wt and (wt in cmd or (worktree or "") in cmd) else 0


def _land_keys(paths: Any, t: float, ancestry: Any, wt: str | None, worktree: str | None) -> Any:
    """((tier, timestamp, mtime), transcript) of every land call in the transcripts written in the last
    LANDER_TRANSCRIPT_WINDOW s (`wt`: the land's worktree, resolved)."""
    for p in paths:
        stamp = mtime(p)
        if written_lately(t, stamp):
            yield from _path_land_keys(p, stamp, ancestry, wt, worktree)


def written_lately(t: float, stamp: float) -> bool:
    """Whether a transcript last written at `stamp` is within LANDER_TRANSCRIPT_WINDOW s of t."""
    return t - stamp <= LANDER_TRANSCRIPT_WINDOW


def _path_land_keys(p: str, stamp: float, ancestry: list[str], wt: str | None,
                    worktree: str | None) -> Generator[tuple[tuple[int, str, float], str], None, None]:
    """((tier, timestamp, mtime), transcript) of every land call in the transcript at p, last written at `stamp`."""
    for at, cmd in land_calls(p):
        yield (_land_tier(cmd, ancestry, wt, worktree), at, stamp), p


def _newest_lander(paths: Any, t: float, ancestry: Any, worktree: str | None) -> str | None:
    """The transcript of the newest land call in the best tier (_land_tier); the first of equal ones."""
    wt = os.path.realpath(worktree) if worktree else None
    best = max(_land_keys(paths, t, ancestry, wt, worktree), key=lambda key_path: key_path[0], default=None)
    return best[1] if best else None


def claude_pid() -> int | None:
    """The Claude process this land runs under ($CLAUDE_PID), None when unset or not a pid."""
    return claude_pid_env()


def _process_ancestry_of_claude() -> Any:
    """process_ancestry up to the Claude process ($CLAUDE_PID)."""
    return process_ancestry(claude_pid())


def lander_transcript(sid: str | None, now_: float | None = None, worktree: str | None = None,
                      ancestry: list[str] | None = None) -> tuple[str | None, str | None]:
    """(transcript path, subagent id) of the session `sid`'s agent that runs THIS land: among the session's own
    transcript (<projects>/*/<sid>.jsonl) and its subagents' (<sid>/subagents/agent-<id>.jsonl) written in the last
    LANDER_TRANSCRIPT_WINDOW s, the one whose Bash call runs `agentctl land` (land_calls) -- first the call this
    process runs under (its command in an ancestor's command line: `ancestry`, default process_ancestry()), else a call
    naming the land's worktree, else any land call; the newest call in that tier. A session id alone names the
    orchestrator and every subagent alike, and the newest transcript is often not the lander's (2026-11-17: a
    read-only analysis subagent quoting AGENTCTL.md was recorded). None of them ran land: the session's own
    transcript; (None, None) when there is none."""
    if not sid:
        return None, None
    t = now_ if now_ is not None else wall_epoch()
    root = claude_projects_root()
    main = glob_paths(os.path.join(root, "*", f"{sid}.jsonl"))
    subs = glob_paths(os.path.join(root, "*", sid, "subagents", "agent-*.jsonl"))
    if ancestry is None:
        ancestry = _process_ancestry_of_claude()
    return chosen_transcript(_newest_lander(subs + main, t, ancestry, worktree), main)


def chosen_transcript(newest: str | None, main: list[str]) -> tuple[str | None, str | None]:
    """(transcript path, subagent id): the transcript of the newest land call, else the session's own (`main`, its first
    match); the subagent id when the pick is a subagent's (<sid>/subagents/agent-<id>.jsonl), else None."""
    pick = newest or (main[0] if main else None)
    if not pick:
        return None, None
    agent = os.path.basename(pick)[len("agent-"):-len(".jsonl")] if os.sep + "subagents" + os.sep in pick else None
    return pick, agent


def transcript_cwd(path: str) -> str | None:
    """The cwd a transcript's session ran in (its first entry that says), or None."""
    lines: list[str] = []
    try:
        with suppress(FileNotFoundError, TypeError):
            with open(path, errors="replace") as f:
                lines = list(islice(f, TRANSCRIPT_CWD_LINES))
    except OSError as e:
        note_failure("transcript unreadable", e)
    return first_cwd(lines)


def first_cwd(lines: list[str]) -> str | None:
    """The first non-empty `cwd` among the JSON lines of a transcript, None when none says (a line that is not a JSON
    object is skipped)."""
    for line in lines:
        try:
            cwd = json.loads(line).get("cwd")
        except (ValueError, AttributeError):
            continue
        if cwd:
            return cwd
    return None
