# agentctl, part `landjoin`: `agentctl land`'s join of a landing with the waiting commits
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from argparse import Namespace
from typing import Any, Callable
from agentctl.filelock import fcntl
from agentctl.ids import stamp
from agentctl.timefmt import iso_at
from agentctl.core import branch_of, remote
from agentctl.waitingdir import ChangeRecords, waiting_state
from agentctl.waiting import note_waiting, waiting_commits
from agentctl.processorlink import offer_token, spawn_waiting_processor
from agentctl.waitingcancel import supersede_older_waiting
from agentctl.ports import ItemStore


def join(st: ItemStore, repo: str, log_path: str, a: Namespace, head: str, fixes: Callable[[list[str]], Any]) -> int:
    """The change (its own checks passed, synced onto main at head) waits for main to turn green: a `waiting` entry
    (design §14.1: no branch, no worktree -- the batch is computed at green, in a check tree). Prints `WAITING <head>
    (entry <id>, n waiting)`. fixes: the `Fixes-Red:` values its commits name (redfixes.fixes_of)."""
    d, _clone, _wt = waiting_state(repo)
    commits = waiting_commits(repo, f"{remote()}/main", head)
    branch = branch_of(repo)
    with open(os.path.join(d, "seq.lock"), "a+") as seq_lock:  # a seq of its own, beside a land queueing meanwhile
        fcntl.flock(seq_lock, fcntl.LOCK_EX)
        seq = ChangeRecords(st, d).draw_seq()
        now = st.clock()
        eid = f"{stamp('entry', now)}-{os.path.basename(repo)}-{seq}"
        supersede_older_waiting(st, d, repo, branch, eid)
        e: dict[str, Any] = {"id": eid, "seq": seq, "worktree": repo, "branch": branch, "head": head, "commits": commits,
             "fixes": sorted(fixes(commits)), "status": "waiting", "created": iso_at(now), "tip": head,
             "follow": bool(getattr(a, "follow", False))}
        ChangeRecords(st, d).save(e)
    print(note_waiting(st, d, log_path, head, e["id"]), flush=True)
    a.waiting = e
    spawn_waiting_processor(repo)
    offer_token(repo)
    return 0
