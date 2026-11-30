# agentctl, part `checkround`: THE EXECUTOR of one change's checks: its check lease, its check tree slot, its round
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.clones import clone_shared
from agentctl.waitingdir import ChangeRecords, waiting_state
from agentctl.queueslots import check_tree_slot, checker_lease, entry_owned
from agentctl.redland import may_land_on_red
from agentctl.changekind import facts_for
from agentctl.redgatereds import gate_reds
from agentctl.checkpass import run_check_round
from agentctl.machine import MachineProbe
from agentctl.ports import InboxSink, RunsReader, TimeSource


def check_entry(repo: str, eid: str, clock: TimeSource, store: Any, *, machine: MachineProbe, missing_row_said: set[str], policy_said: dict[Any, Any], production: dict[str, bool], runs: RunsReader, tick_facts: dict[str, Any], inbox: InboxSink) -> int:
    """THE EXECUTOR of one change's checks (`waiting check <id>`, detached): holding check/<entry> and a check tree slot
    (leases), it takes the change to checking and leaves it checked (with the tip and base it passed on), rejected (a
    test failure, a conflict) or queued again (infra). It never pushes: the tick does (push_change)."""
    d, _c, _w = waiting_state(repo)
    lease = checker_lease(store, eid)
    if not lease.acquire():  # another checker holds it (and progresses)
        return 0
    own = entry_owned(eid)
    if not own.acquire():
        lease.release()
        return 0
    try:
        e = ChangeRecords(store, d).get(eid)
        if not e or e.get("status") not in ("queued", "checking") or e.get("backlog_batch"):  # a backlog batch's
            return 0
        fix = may_land_on_red(facts_for(gate_reds(repo, runs=runs, missing_row_said=missing_row_said), store, tick_facts), e, repo, store=store,
                           runs=runs, production=production, inbox=inbox).red_fix  # its own tree
        slot = check_tree_slot(store, repo, d, fix=fix)
        if not slot:  # all trees busy: it stays queued, the tick starts it again when one frees
            return 0
        i, slot_h = slot
        try:
            with clone_shared(repo):  # a clone swap (repair_clone) waits for the check
                return run_check_round(store, repo, d, e, i, clock, own, machine=machine, missing_row_said=missing_row_said, policy_said=policy_said, production=production, runs=runs, tick_facts=tick_facts, inbox=inbox)
        finally:
            slot_h.release()
    finally:
        own.release()
        lease.release()
