# agentctl, part `batchpushready`: what must hold before a batch's push: main did not move, no member was decided, the tree is there; the tree at the tip and the push's environment by the batch's depth
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, Callable, Optional
from agentctl.core import git, remote
from agentctl.gitrepo import commit_known
from agentctl.repos import precheck_hook
from agentctl.landrun import tool_env
from agentctl.queueslots import set_change
from agentctl.queue import hook_read, range_paths
from agentctl.queuebatchfirst import DEEP_BATCHES
from agentctl.ports import LeaseSet


def batch_stale(repo: str, tree: str, it: dict[str, Any], members: list[dict[str, Any]], tip: str, base: str,
                say: Callable[..., None], leases: LeaseSet) -> Optional[str]:
    """Why the batch is no longer pushable (assembled again), else None."""
    bid = it["id"]
    git(repo, "fetch", "--quiet", remote(), "main", check=False)
    if git(repo, "rev-parse", f"{remote()}/main").strip() != base:
        say("assembling", "main moved during its check: assembled again")
        return f"batch {bid}: main moved"
    # A DECIDED MEMBER IS NEVER PUSHED (queue simulator, 2026-11-18, seed 121 of the chaos profile): a member
    # superseded or cancelled while the batch checked dropped out of batch_members, but its commits were still in
    # the assembled tip -- and landed with the others. The tip is assembled again without it.
    gone = [m for m in it["data"].get("members") or [] if m not in {e["id"] for e in members}]
    if gone:
        say("assembling", f"{', '.join(gone)} left it (decided) during its check: assembled again without")
        return f"batch {bid}: {len(gone)} member(s) gone"
    leases.note(f"push of the batch {tip[:10]}")
    if not os.path.isdir(tree) or not commit_known(tree, tip):
        say("assembling", "its tree is gone: assembled again")
        return f"batch {bid}: tree gone"
    return None


def prepare_push(st: Any, d: str, it: dict[str, Any], members: list[dict[str, Any]], tree: str, tip: str, base: str,
                 say: Callable[..., None], fail: Callable[[str, int], Any], hold: Callable[[str, float], str]) -> tuple[Optional[str], Any, Any]:
    """(why not, the push's environment, when the push began): the tree at the tip, the environment by the batch's depth
    and the members marked pushing; the tick's line says why not when the hook's plan for the push is unreadable
    (a verify batch's: `fail`ed, batchitem.batch_fail with why and its member count; a plan the ENVIRONMENT kept from
    being read: the batch `hold`s, batchplanfault)."""
    git(tree, "checkout", "-q", "--force", "--detach", tip, check=False)
    pushed_at = st.clock()
    env, fault = push_env(it["data"], tree, base, tip)
    depth = it["data"].get("depth")
    if fault:
        return hold(fault, pushed_at), None, pushed_at
    if env is None:
        if depth == "verify":
            fail("the hook's plan for its push could not be read", len(members))
        else:
            say("assembling", "the hook's plan for its push could not be read: checked again", kept=None, prechecked=None)
        return f"batch {it['id']}: its plan is unreadable", None, pushed_at
    for e in members if depth in DEEP_BATCHES else ():
        if e.get("status") == "checked":
            set_change(st, d, e, "pushing", cause="pushing",
                       event={"text": f"{e['id']}: pushing in batch {it['id']} ({tip[:10]})"})
    return None, env, pushed_at


def push_env(data: dict[str, Any], tree: str, base: str, tip: str) -> tuple[Optional[dict[str, str]], Optional[str]]:
    """(The push's environment by the batch's depth, the environment fault that kept its plan unread); no environment when the
    hook's plan for it is unreadable. A full batch's check
    run stands for the push, once GitHub confirms it; a verify batch (each member fully checked on an older main, the union
    verified) or a kept one (pre-checked as one at red, nothing main changed read by it: the red gate only) lets the
    hook's plan skip checks."""
    depth = data.get("depth")
    if depth == "full":
        run = (data.get("runs") or {}).get(tip)
        return dict(tool_env(), **({"PREPUSH_REMOTE_RUN": str(run)} if run else {})), None
    if depth == "verify" or data.get("kept"):
        read = hook_read(precheck_hook(tree), tree, "--plan", range_paths(tree, base, tip))
        return (None if read.words is None else dict(tool_env(), PREPUSH_SKIP=" ".join(read.words))), read.fault
    return dict(tool_env(), PREPUSH_REUSE_FAST="1"), None
