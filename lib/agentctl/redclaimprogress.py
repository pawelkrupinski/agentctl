# agentctl, part `redclaimprogress`: an interactive or joined claim's progress: its worktree's mark, a joined red's lease marked worked on
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.ports import LeaseRows
from agentctl.statefile import mtime
from agentctl.core import git
from agentctl.allowedpaths import allowed_dir


# -- interactive holders: the tick renews a claim from its worktree's activity; imported claim files lapse unless busy
def red_wt_mark(wt: str | None) -> str:
    """An interactive claim's progress mark: its worktree's HEAD, `git status` and the newest change's mtime."""
    if not allowed_dir(wt):
        return ""
    import hashlib
    wt = str(wt)
    head = git(wt, "rev-parse", "HEAD", check=False).stdout.strip()
    st = git(wt, "status", "--porcelain", check=False).stdout
    newest = 0.0
    for line in st.splitlines()[:200]:
        newest = max(newest, mtime(os.path.join(wt, line[3:].split(" -> ")[-1])))
    return f"{head[:12]}:{hashlib.sha1(st.encode()).hexdigest()[:10]}:{int(newest)}"


def red_joined_progress(store: LeaseRows, row: dict[str, Any], why: object) -> None:
    """Mark a joined (or owner-held) red's lease as worked on (why: `note: ...`, `commit <sha>`, `fix <entry>`): a joined
    red's backstop is done; an owner-held one's RED_HELD_IDLE counts from now."""
    store.set_meta(row["name"], row["epoch"], row["secret"], {"progressed": str(why)[:200], "progressed_at": store.clock()})
