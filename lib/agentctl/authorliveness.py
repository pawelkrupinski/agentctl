# agentctl, part `authorliveness`: a red author's liveness
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from collections.abc import Iterable
from typing import Any
from agentctl.escalationtable import re
from agentctl.blameknobs import knob_author_active_min
from agentctl.core import attempt
from agentctl.procs import pid_cwds, process_alive, ps
from agentctl.gitrepo import commit_time
from agentctl.sbtprocess import AGENT_WORK
from agentctl.worktrees import gitdir_activity
from agentctl.inboxdir import inbox_entries


def lander_session_lives(lander: dict[str, Any] | None) -> bool:
    """A lander record's Claude session still runs on this machine (its recorded claude pid alive here)."""
    return _could_run_here(lander, os.uname().nodename) and process_alive((lander or {})["claude_pid"])


def _could_run_here(lander: dict[str, Any] | None, nodename: str) -> bool:
    """The lander record names a claude pid and no other host than `nodename`."""
    lander = lander or {}
    return bool(lander.get("host") in (None, nodename) and lander.get("claude_pid"))


def _agent_pids() -> list[int]:
    """The pids of agent processes (claude, agentctl land/watch/wait, the hook) other than this one."""
    return _agent_pids_of(ps(), os.getpid())


def _agent_pids_of(rows: list[tuple[int, int, str, str]], own_pid: int) -> list[int]:
    return [pid for pid, _pp, _e, cmd in rows if pid != own_pid
            and (AGENT_WORK.search(cmd or "") or re.search(r"agentctl (watch|wait)\b", cmd or ""))]


def agent_pids_in(wts: Iterable[str | None]) -> dict[str, list[int]]:
    """{worktree: [pid]} of the agent processes (claude, agentctl land/watch, the hook) whose cwd is in one of wts."""
    want = [os.path.realpath(w) for w in wts if w]
    if not want:
        return {}
    pids = _agent_pids()
    out: dict[str, list[int]] = {}
    for pid, cwd in pid_cwds(pids).items() if pids else ():
        c = os.path.realpath(cwd)
        for w in want:
            if c == w or c.startswith(w + "/"):
                out.setdefault(w, []).append(pid)
    return out


def worktree_activity(repo: str, wt: str, entries: Iterable[dict[str, Any]] = ()) -> float:
    """The worktree's last sign of work: git (index, HEAD log, last commit) or an inbox entry from it."""
    beats = [gitdir_activity(repo, wt) or 0.0]
    tip = commit_time(wt)
    if tip is not None:
        beats.append(tip)
    beats += [float(e.get("at") or 0) for e in entries if os.path.realpath(e.get("cwd") or "/") == os.path.realpath(wt)]
    return max(beats)


def author_liveness(repo: str, by_wt: dict[str, dict[str, Any]], t: float) -> list[dict[str, Any]]:
    """by_wt's authors with their pids, activity and liveness (an agent process alive and active lately) filled in."""
    entries = attempt(inbox_entries, [], catch=(OSError,))
    running = agent_pids_in(list(by_wt))
    active = knob_author_active_min() * 60
    out: list[dict[str, Any]] = []
    for k, a in by_wt.items():
        a["pids"] = sorted(set(a["pids"]) | set(running.get(k, [])))
        a["activity"] = worktree_activity(repo, a["worktree"], entries)
        alive = [p for p in a["pids"] if process_alive(p)]
        a["live_pid"] = alive[0] if alive else None
        a["live"] = bool(alive) and t - a["activity"] <= active
        out.append(a)
    return out
