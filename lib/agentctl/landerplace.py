# agentctl, part `landerplace`: where a revived lander works: its recorded transcript, its worktree and the cwd its session resumes in
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.claudefiles import bg_transcript
from agentctl.allowedpaths import allowed_path
from agentctl.worktreelife import fresh_worktree
from agentctl.core import dir_exists, path_exists


def revived_transcript(lander: Any, sid: Any) -> Any:
    """The session's transcript: the lander's recorded one when it is there, else (not a subagent's) the background
    session's; None when there is none."""
    if lander.get("transcript") and path_exists(lander["transcript"]):
        return lander["transcript"]
    return None if lander.get("agent") else bg_transcript(sid) if sid else None


def lander_worktree(repo: Any, u: Any, lander: Any) -> tuple[Any, Any, Any]:
    """(worktree, the one it moved from, why none): the lander's own when it is there and allowed, else a fresh one."""
    wt = lander.get("worktree")
    if wt and dir_exists(wt) and allowed_path(wt):
        return wt, None, None
    fresh, why = fresh_worktree(repo, "lander", u["run"].get("number"))
    return fresh, wt, why


def launch_cwd(lander: Any, wt: Any) -> Any:
    """Where the session is resumed: its own cwd, when it is there (a subagent has none), else the worktree."""
    return lander.get("session_cwd") if not lander.get("agent") and lander.get("session_cwd") and dir_exists(lander["session_cwd"]) else wt
