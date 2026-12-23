# agentctl, part `redstepitem`: the red a tick steps: its state, lease, linked fix and block read once, and the answers every state shares
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.statemachines import is_terminal
from agentctl.ports import InboxSink, RunsReader, SleepSource, TimeSource
from agentctl.redrecord import lease_is_live, red_lease, red_what
from agentctl.leases import red_block_of
from agentctl.redworkflowname import red_workflow_named
from agentctl.red import red_close, red_keep_holder, red_move
from agentctl.redgone import red_gone, red_gone_why
from agentctl.redfixcandidates import red_fix_of
from agentctl.caches import MainLooks


class RedStepItem:
    """One red item as a tick reads it: its state, lease, linked fix, block and the run's observation, with the answers
    every state shares (cleared, fix-pending). The stages of redstep read it; `reread` takes the stored item again."""

    def __init__(self, store: Any, it: Any, obs: Any, snap: Any, facts: Any, repo: Any, o_r: Any, t: Any, *, clock: TimeSource, inbox: InboxSink,
                 link_reads: dict[Any, Any], retired: dict[Any, Any], runs: RunsReader, sleeps: SleepSource,
                 looks: MainLooks) -> None:
        self.clock, self.inbox, self.link_reads, self.retired, self.runs = clock, inbox, link_reads, retired, runs
        self.sleeps, self.looks = sleeps, looks
        self.store, self.obs, self.snap, self.facts, self.repo, self.o_r, self.t = store, obs, snap, facts, repo, o_r, t
        it = store.item("red", it["id"])
        if not is_terminal("red", it["state"]):
            it = red_workflow_named(store, it, o_r)
        self.d, self.st, self.key = it["data"], it["state"], it["data"]["key"]
        self.row = store.get(red_lease(self.key))
        self.live = lease_is_live(self.row, t)
        self.gone = obs is not None and red_gone(it, obs, snap)
        # THE fix on its way for this red: red_fix_of's, corrected by the store (red_fix_fresh). Each candidate is judged in
        # turn: one the red refuted or set aside never hides the next (2026-11-11, Verify scrape recording #23: a stale
        # `waiting` entry came back as the refuted 547709c1e2 every tick, offered 593 times, no fixer ever offered the red)
        self.it, self.fix = red_linked_kept(store, it, self.row, red_fix_of(it, facts, store, runs=runs, link_reads=link_reads, looks=looks, now=t), self.live, t)
        self.block = red_block_of(self.it, store)
        self.acts = []

    def reread(self) -> Any:
        self.it = self.store.item("red", self.it["id"])
        self.d = self.it["data"]

    def cleared(self) -> Any:
        red_close(self.store, self.it, "cleared", red_gone_why(self.d, self.obs), inbox=self.inbox)
        return [f"cleared {red_what(self.d)}"]

    def fix_name(self) -> Any:
        return self.fix.get("entry") or self.fix.get("sha")

    def fix_pending(self) -> Any:
        """Its linked fix is on its way: the red waits for the run that proves it."""
        red_move(self.store, self.it, "fix-pending",
                 f"{red_what(self.d)}: fix {self.fix_name()} {self.fix['status']}", data={"fix": self.fix})
        return [f"fix-pending {red_what(self.d)}"]


def red_linked_kept(store: Any, it: Any, row: Any, fix: Any, live: bool, now: float) -> tuple[Any, Any]:
    """(it, fix) for a leased red: A LINKED CHANGE NEVER STOPS THE RED'S FIXER (redlink.py) -- with a live holder, a
    change linked only by what it edits is no fix here (None): the holder is told once (RED-NOTE.md) and keeps it."""
    if not (fix and live and fix.get("linked") and it["state"] == "leased"):
        return it, fix
    if it["data"].get("linked_told") != fix["entry"]:
        red_keep_holder(row, f"{fix['entry']} (no Fixes-Red) changes {fix['linked']}: check it is no fix before yours; "
                             f"the red stays yours", now)
        store.update_item("red", it["id"], it["version"], {"linked_told": fix["entry"]})
        it = store.item("red", it["id"])
    return it, None


# ONE END, ONE ATTEMPT (2026-11-18 23:42-23:49Z, core Main Pipeline #1053, 0c8eea91b712): one fixer lease, revoked
# ORPHANED once, was read into the red's history five times a minute apart -- the `offered` step matched the same
# ended lease at every tick, since the re-offer (a self-transition) keeps the item's entered_at -- and "3 launches in
# a row" twice made a CRASH LOOP and then BLOCKED ON OWNER, with no fixer started after the first. The epoch of the
# lease whose end the red read is kept (`ended_lease`); that end is never read again.
def red_lease_read(d: dict[str, Any], row: dict[str, Any] | None) -> bool:
    """True when the red's history already holds the end of this lease (its epoch)."""
    return bool(row) and row.get("epoch") is not None and d.get("ended_lease") == row.get("epoch")
