# agentctl, part `fixeractivity`: a fixer's progress mark: its transcript, its worktree and the session's other real activity
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
import os
from contextlib import suppress
from typing import Any
from agentctl.fixerknobs import knob_claude_temp
from agentctl.core import git
from agentctl.workflows import itertools
from agentctl.claudefiles import claude_jobs_root


def fixer_mark(rec: dict[str, Any], wt: str) -> str:
    """A dispatched fixer's (or an owner's) progress mark: its transcript's bytes, its worktree's HEAD and `git status`,
    and the session's other real activity (session_activity: its sub-agents' transcripts, its commands' output, its job
    directory's files)."""
    import hashlib
    size = os.path.getsize(rec["log"]) if os.path.exists(rec["log"]) else 0
    head = git(wt, "rev-parse", "HEAD", check=False).stdout.strip()[:12] if os.path.isdir(wt) else ""
    st = git(wt, "status", "--porcelain", check=False).stdout if os.path.isdir(wt) else ""
    return f"{size}:{head}:{hashlib.sha1(st.encode()).hexdigest()[:10]}" + session_activity(rec["log"], rec.get("bg_id"))


# REAL ACTIVITY IS PROGRESS (2026-11-03, convergence red 8fbdbe0d5a86: ~8 h through several owners, "lease expired" every
# 15-30 min and "STALLED: no progress (transcript, worktree) for 30 min"). The mark read the session's own transcript
# and the worktree only, and a session at work is often silent in both: a sub-agent it delegated to writes ITS
# transcript (<session>/subagents/*.jsonl), a long command writes its output (claude's tmp <project>/<session>/tasks/),
# a bisect or a measure collector writes under $CLAUDE_JOB_DIR (~/.claude/jobs/<id>/tmp) -- 09:20 to 09:51 that day
# the owner was waiting on its own CI measure, 22:28 on, a local bisect wrote bisect.log every few seconds while the
# owner's red lease counted down to "lapses without progress". Each of them now moves the mark.
SESSION_ACTIVITY_FILES = 2000  # files looked at per session at most (a job dir full of logs stays cheap)


def claude_temp_root():
    """claude's per-user tmp root (<root>/<project dir>/<session>/tasks/<task>.output), $AGENTCTL_CLAUDE_TMP."""
    env = knob_claude_temp()
    if env:
        return env
    for d in (f"/private/tmp/claude-{os.getuid()}", f"/tmp/claude-{os.getuid()}"):
        if os.path.isdir(d):
            return d
    return f"/tmp/claude-{os.getuid()}"


def session_activity_dirs(transcript: str | None, bid: str | None = None) -> list[str]:
    """The directories a session writes to besides its transcript (see REAL ACTIVITY IS PROGRESS)."""
    if not transcript or not str(transcript).endswith(".jsonl"):
        return []
    base = str(transcript)[:-len(".jsonl")]
    session, project = os.path.basename(base), os.path.basename(os.path.dirname(base))
    out = [os.path.join(base, "subagents"), os.path.join(claude_temp_root(), project, session, "tasks")]
    jid = str(bid or session[:8])
    if re.fullmatch(r"[0-9a-f]{6,}", jid):
        out.append(os.path.join(claude_jobs_root(), jid, "tmp"))
    return out


def _activity_files(transcript: Any, bid: Any) -> Any:
    for d in session_activity_dirs(transcript, bid):
        for root, _dirs, files in os.walk(d):
            for fn in files:
                yield os.path.join(root, fn)


def _activity_stats(transcript: Any, bid: Any) -> Any:
    """os.stat of the first SESSION_ACTIVITY_FILES files under session_activity_dirs that can still be read."""
    stats = []
    for path in itertools.islice(_activity_files(transcript, bid), SESSION_ACTIVITY_FILES):
        with suppress(OSError):
            stats.append(os.stat(path))
    return stats


def session_activity(transcript: str | None, bid: str | None = None) -> str:
    """':act <bytes>@<newest mtime>' over session_activity_dirs, '' when there is none: a mark part that moves while
    the session's sub-agents, commands or job files grow."""
    stats = _activity_stats(transcript, bid)
    newest = max((s.st_mtime for s in stats), default=0.0)
    return f":act {sum(s.st_size for s in stats)}@{int(newest)}" if newest else ""
