# agentctl, part `batchpushrun`: the push of a batch's tip and what follows it: each member's LANDED verdict and its watch
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, Callable, Optional
from agentctl.timefmt import iso_at
from agentctl.core import git, remote
from agentctl.owned import Owned
from agentctl.onmain import landed_state
from agentctl.landwatch import start_watch
from agentctl.landpatterns import RACE, REDGATE
from agentctl.landrun import push_argv, push_bounds, run_watched
from agentctl.queueslots import queue_verdict
from agentctl.waiting import tail_of
from agentctl.ports import LeaseSet


def push_tip(st: Any, repo: str, d: str, it: dict[str, Any], tree: str, tip: str, env: Any, n: int,
             say: Callable[..., None], fail: Callable[[str, int], Any], *, leases: LeaseSet) -> Optional[str]:
    """Push the tip (n members); why it did not land, else None. A push that failed or stalled is `fail`ed
    (batchitem.batch_fail with why and n)."""
    bid = it["id"]
    rc, out = run_watched(push_argv(remote(), tip), tree, env, os.path.join(d, f"push-{tip[:10]}"), "push", **push_bounds(), leases=leases)
    with open(os.path.join(d, "checks.log"), "a") as f:
        f.write(f"=== push {iso_at(st.clock())} {tip[:10]} rc {rc}\n{out}\n")
    git(repo, "fetch", "--quiet", remote(), "main", check=False)
    if landed_state(repo, f"refs/remotes/{remote()}/main", tip).landed:  # unknown: the push's rc decides below
        return None
    if rc is not None and REDGATE.search(out or ""):
        say("assembling", "the gate went red before the push")
        return f"batch {bid}: red"
    if rc is not None and RACE.search(out or ""):
        say("assembling", "raced: assembled again")
        return f"batch {bid}: raced"
    why = "its push stalled" if rc is None else f"its push failed: {tail_of(out or '', 3)[:160]}"
    fail(why, n)
    return f"batch {bid}: {why}"


def land_members(st: Any, repo: str, d: str, it: dict[str, Any], members: list[dict[str, Any]], tip: str,
                 pushed_at: Any) -> None:
    """Every member LANDED with its own record, and a watch on its tip (unless its `land --follow` waits on it)."""
    n = len(members)
    for e in members:
        kind = "push batch" if it["data"].get("depth") == "verify" else "batch"
        queue_verdict(st, d, e, "landed", f"LANDED {e['tip']} ({kind} {it['id']}: {n} change(s) in one push)",
                      code=0, landed_sha=e["tip"], pushed_at=pushed_at, batch=n, batch_id=it["id"])
        if not Owned("await", e["id"]).live():  # a `land --follow` waiting on it watches it itself
            start_watch(st, repo, e["tip"], pushed_at, worktree=e["worktree"],
                        close=e["worktree"] if os.path.isdir(e["worktree"]) else None, session=e.get("session"))
