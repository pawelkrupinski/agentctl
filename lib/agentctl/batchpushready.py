# agentctl, part `batchpushready`: what must hold before a batch's push: main did not move, no member was decided, the tree is there; the tree at the tip and the push's environment by the batch's depth
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, Callable, Optional
from agentctl.core import git, remote
from agentctl.gitrepo import commit_known
from agentctl.repos import precheck_hook
from agentctl.leases import lock_note
from agentctl.landrun import tool_env
from agentctl.queueslots import set_change
from agentctl.queue import hook_read, range_paths
from agentctl.procs import socket_host
from agentctl.ports import InboxSink
from agentctl.queuebatchfirst import DEEP_BATCHES


def batch_stale(repo: str, tree: str, it: dict[str, Any], members: list[dict[str, Any]], tip: str, base: str,
                say: Callable[..., None]) -> Optional[str]:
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
    lock_note(f"push of the batch {tip[:10]}")
    if not os.path.isdir(tree) or not commit_known(tree, tip):
        say("assembling", "its tree is gone: assembled again")
        return f"batch {bid}: tree gone"
    return None


PLAN_FAULT_DELAY = 120.0  # seconds between two reads of a plan whose read failed for the environment
PLAN_FAULT_KEY = "plan_fault"


def plan_fault_step(prior: Optional[dict[str, Any]], fault: str, now: float) -> tuple[str, dict[str, Any]]:
    """(what the tick does, the record kept) for a plan read that failed for the ENVIRONMENT (pure): `wait` before the
    delay is out (nothing written), the first fault and the later ones `retry`, the second `notify` once."""
    if prior is None:
        return "retry", {"n": 1, "at": now, "fault": fault, "notified": False}
    if now - float(prior["at"]) < PLAN_FAULT_DELAY:
        return "wait", prior
    n = int(prior["n"]) + 1
    notify = n >= 2 and not prior.get("notified")
    return ("notify" if notify else "retry"), {**prior, "n": n, "at": now, "fault": fault, "notified": prior.get("notified") or notify}


def hold_for_environment(it: dict[str, Any], fault: str, now: float, say: Callable[..., None], inbox: InboxSink) -> str:
    """The batch HELD in `pushing` (never re-checked, never rejected: an infra fault like a lost runner) while the hook's plan
    cannot be read for the environment: read again after PLAN_FAULT_DELAY; the second failure writes ONE inbox notice
    naming the host and the missing command. Each retry re-enters `pushing`, so its deadline does not assemble it again."""
    action, rec = plan_fault_step(it["data"].get(PLAN_FAULT_KEY), fault, now)
    if action != "wait":
        say("pushing", f"the hook's plan could not be read ({fault}): the machine's fault, held, read again in "
                       f"{int(PLAN_FAULT_DELAY)} s", **{PLAN_FAULT_KEY: rec})
    if action == "notify":
        line = (f"batch {it['id']}: HELD on {socket_host()}: the hook's plan cannot be read, twice ({fault}) -- a command or "
                "file the hook needs is missing from that host; the batch pushes once it is back, no re-check")
        inbox.write("batch", line, [line], [], 1)
    return f"batch {it['id']}: its plan is unreadable (environment: {fault}): held"


def prepare_push(st: Any, d: str, it: dict[str, Any], members: list[dict[str, Any]], tree: str, tip: str, base: str,
                 say: Callable[..., None], fail: Callable[[str, int], Any], *, inbox: InboxSink) -> tuple[Optional[str], Any, Any]:
    """(why not, the push's environment, when the push began): the tree at the tip, the environment by the batch's depth
    and the members marked pushing; the tick's line says why not when the hook's plan for the push is unreadable
    (a verify batch's: `fail`ed, batchitem.batch_fail with why and its member count; a plan the ENVIRONMENT kept from
    being read: the batch held, hold_for_environment)."""
    git(tree, "checkout", "-q", "--force", "--detach", tip, check=False)
    pushed_at = st.clock()
    env, fault = push_env(it["data"], tree, base, tip)
    depth = it["data"].get("depth")
    if fault:
        return hold_for_environment(it, fault, pushed_at, say, inbox), None, pushed_at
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
