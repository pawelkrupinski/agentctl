# agentctl, part `queuediff`: a checked change's push under the landing lock: brought onto main as it is now (its verdict kept, a new round, or rejected), joined to `waiting` behind a red, or pushed and verified
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable, Optional
from agentctl.core import git, remote
from agentctl.clones import fetch_main
from agentctl.ports import InboxSink, RunsReader
from agentctl.land import land_lock_if_free
from agentctl.waitingdir import ChangeRecords
from agentctl.queuepushtree import check_tree_for_push, in_push_tree
from agentctl.queuerebase import ChangeRebase
from agentctl.batchplanfault import ChangePlanHold
from agentctl.queuegatewait import GateWait
from agentctl.queuepushrun import ChangePush


def push_change(repo: str, d: str, e: dict[str, Any], clock: Any, st: Any, *, missing_row_said: set[str], production: dict[str, bool],
                runs: RunsReader, tick_facts: dict[str, Any], inbox: InboxSink) -> Optional[str]:
    """The tick's push of one checked change, under the landing lease: rebased onto a moved main (re-checked when what
    landed overlaps: a new round, queued), joined to `waiting` while main is red and it must wait, else pushed with
    the push's bounds and verified. pushing -> landed, or back to checked (a push never rejects); after
    PUSH_ATTEMPTS_MAX failures a condition on the git route, and it waits for it."""

    def gate_wait(tree: Any) -> GateWait:
        return GateWait(repo, d, e, tree, st, missing_row_said=missing_row_said, production=production, runs=runs,
                        tick_facts=tick_facts, inbox=inbox)
    return in_push_tree(st, d, e, lambda i: _push_change(repo, d, e, i, clock, st, gate_wait=gate_wait, inbox=inbox))


def _push_change(repo: str, d: str, e: dict[str, Any], i: Any, clock: Any, st: Any, *, gate_wait: Callable[[Any], GateWait],
                 inbox: InboxSink) -> Optional[str]:
    """push_change's push from check tree i, its gate's wait (`gate_wait`, made for the tree) read before it pushes."""
    tree = check_tree_for_push(repo, e, i)
    rebase = ChangeRebase(repo, d, e, tree, clock, st, plan=ChangePlanHold(d, st, e, clock, inbox))
    with land_lock_if_free(repo, st) as held:
        if not held:
            return "busy"
        status = (ChangeRecords(st, d).get(e["id"]) or {}).get("status")
        if status != "checked":  # superseded / cancelled since its checks: no push
            return status
        fetch_main(repo)  # a corrupt clone is marked for repair; a failed fetch pushes onto the last known main
        moved = git(repo, "rev-parse", f"{remote()}/main").strip()
        return rebase.onto(moved) or ChangePush(repo, d, e, tree, rebase, clock, st, gate_wait(tree), inbox=inbox).wait_or_push()
