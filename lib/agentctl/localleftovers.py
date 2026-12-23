# agentctl, part `localleftovers`: what a local recheck leaves behind: its fixer tidied, its worktrees and records released
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.statefile import read_record, write_json
from agentctl.timefmt import iso_at
from agentctl.core import remote
from agentctl.workflows import LOCAL_FLOW
from agentctl.paths import tilde
from agentctl.fixerrecords import fixer_records
from agentctl.redunits import local_red
from agentctl.worktreeclose import close_worktree
from agentctl.ports import InboxSink


def tidy_local_fixer(r: Any, now: float, *, inbox: InboxSink) -> list[str]:
    """Remove the ended local fixer r's worktree when its commits are patch-equivalent on main, else list it in the
    inbox; mark the record tidied. The lines to report."""
    acts = []
    wt = r.get("worktree")
    if wt and os.path.isdir(wt):
        msg = close_worktree(wt, now)
        if msg.startswith("closed"):
            acts.append(f"removed the local fixer's worktree: {msg}")
        else:
            line = f"RED LEFTOVER: the local fixer's {tilde(wt)} was kept ({msg.split(': ', 1)[-1]}); not patch-equivalent on main, review it"
            inbox.write("red", line, [line], [], 1)
            acts.append(line)
    rec = read_record(r["path"]) or {}
    rec["tidied"] = iso_at(now)
    write_json(r["path"], rec)
    return acts


def release_local_leftovers(repo: str, now: float, *, inbox: InboxSink) -> list[str]:
    """With no local red: each ended local fixer's worktree is removed when its commits are patch-equivalent on main
    (git cherry); anything else is listed in the inbox, never deleted. Once per fixer record."""
    if local_red().get("checks"):
        return []
    acts: list[str] = []
    for r in fixer_records():
        if r.get("workflow") == LOCAL_FLOW and not r["alive"] and not r.get("tidied"):
            acts += tidy_local_fixer(r, now, inbox=inbox)
    return acts


def local_cleared(repo: str, main: str, now: float, *, inbox: InboxSink):
    """The local red is gone (its red item clears at the next tick, its holder told to stop): FIX OK to the inbox, the
    fixer's worktrees tidied."""
    line = f"FIX OK: Local checks pass on {remote()}/main {main[:10]}; the red is cleared"
    inbox.write("red", line, [line], [], 0)
    return [line] + release_local_leftovers(repo, now, inbox=inbox)
