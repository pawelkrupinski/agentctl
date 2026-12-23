# agentctl, part `orphansubmit`: an orphan submitted again from a throwaway tree, the owner told what was queued
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.timefmt import iso_at
from agentctl.orphanledger import Orphan
from agentctl.orphanalert import orphan_submitted_alert
from agentctl.relandtree import reland_worktree
from agentctl.ports import InboxSink


def submit_orphan(store: Any, repo: str, o: Orphan, attempt_n: int, inbox: InboxSink, **extra: Any) -> None:
    """Re-landed from a throwaway tree; the owner told what was queued, unless the re-land itself refused."""
    w = reland_worktree(None, {"worktree": o.wt, "attempt": attempt_n, "repo": repo}, store)
    o.rec["actions"].append({"at": iso_at(store.clock()), "what": "submit", "msg": w, **extra})
    if not str(w).startswith("not landed"):
        orphan_submitted_alert(o.wt, o.commits, w, inbox=inbox)
