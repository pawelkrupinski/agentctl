# agentctl, part `batchpush`: a green batch's push: its tip onto main, each member's verdict
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.waitingdir import waiting_state, wlog
from agentctl.gating import mark_gate_dirty
from agentctl.batchitem import batch_fail, batch_members, batch_move, batch_row
from agentctl.land import land_lock_if_free
from agentctl.queueslots import tree_slot
from agentctl.batchpushready import batch_stale, prepare_push
from agentctl.batchpushrun import land_members, push_tip
from agentctl.batchplanfault import hold_for_environment
from agentctl.ports import InboxSink, Item, LeaseSet, QueueStore
from agentctl.batchrecord import attempt_ended, record_attempts


def push_batch_item(repo: str, d: str, st: QueueStore, it: Item, *, inbox: InboxSink, leases: LeaseSet) -> str:
    """The tick's push of a passing batch, under the landing lease: main moved -> assembled again; else the tip pushed
    (the batch's fast pass stands for the push: PREPUSH_REUSE_FAST) and verified on main -> every change LANDED."""
    members = batch_members(st, d, it)
    tip, base, i = it["data"]["tip"], it["data"]["base"], it["data"]["tree"]
    if not members:
        batch_move(st, it, "assembling", text=f"batch {it['id']}: its changes are gone")
        return f"batch {it['id']}: nothing to push"
    slot = tree_slot(st, d, i, leases=leases)  # its tree: never touched under a checker that took the slot since the batch's check
    if not slot.acquire():
        return f"batch {it['id']}: its check tree is busy"
    try:
        return BatchPush(repo, d, st, it, members, tip, base, i, inbox=inbox, leases=leases).run()
    finally:
        slot.release()


class BatchPush:
    """One push of a passing batch, under the landing lease: the checks that the batch is still pushable (main did not move,
    no member was decided, its tree is there), the push in the environment its depth earns, and each member's verdict."""

    def __init__(self, repo: str, d: str, st: QueueStore, it: Item, members: list[dict[str, Any]], tip: str, base: str,
                 i: str, *, inbox: InboxSink, leases: LeaseSet) -> None:
        self.inbox, self.leases = inbox, leases
        self.repo, self.d, self.st, self.it, self.members, self.tip, self.base = repo, d, st, it, members, tip, base
        _d, clone, _w = waiting_state(repo)
        self.tree = f"{clone}-wt-check-{i}"
        self.bid = it["id"]

    def fail(self, why: str, n: int) -> Item:
        """The batch did not land (batchitem.batch_fail: assembled again, or held with its condition)."""
        return batch_fail(self.st, self.d, self.it, why, n, inbox=self.inbox)

    def hold(self, fault: str, now: float) -> str:
        """The batch held while the hook's plan cannot be read for the environment (batchplanfault)."""
        return hold_for_environment(self.it, fault, now, self.say, self.inbox)

    def say(self, to: str, text: str, **data: object) -> None:
        said = f"batch {self.bid}: {text}"
        if data:
            batch_move(self.st, self.it, to, data, text=said)
        else:
            batch_move(self.st, self.it, to, text=said)

    def run(self) -> str:
        with land_lock_if_free(self.repo, self.st, leases=self.leases) as held:
            if not held:
                return f"batch {self.bid}: the landing lease is busy"
            stale = batch_stale(self.repo, self.tree, self.it, self.members, self.tip, self.base, self.say, leases=self.leases)
            if stale:
                return stale
            unready, env, pushed_at = prepare_push(self.st, self.d, self.it, self.members, self.tree, self.tip, self.base,
                                                   self.say, self.fail, self.hold)
            if unready:
                return unready
            refused = push_tip(self.st, self.repo, self.d, self.it, self.tree, self.tip, env, len(self.members), self.say, self.fail, leases=self.leases)
            if refused:
                return refused
        mark_gate_dirty()
        land_members(self.st, self.repo, self.d, self.it, self.members, self.tip, pushed_at)
        n = len(self.members)
        now = self.st.clock()
        record_attempts(self.st, self.bid, lambda a: attempt_ended(a, "pushed", now, pushed_sha=self.tip, landed=[e["id"] for e in self.members]))
        batch_move(self.st, batch_row(self.st, self.bid), "landed", text=f"LANDED {self.tip} ({n} change(s) in one push)")
        wlog(self.d, f"LANDED {self.tip} ({n} change(s) in one push)", now)
        return f"batch {self.bid}: landed {self.tip[:10]}"
