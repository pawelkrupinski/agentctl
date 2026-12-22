# agentctl, part `batchcheck`: the batch's executor (`waiting check-batch`): the lease and tree slot it holds, its run: the check, then the bisect
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.govknobs import knob_check_lease_ttl
from agentctl.waitingdir import waiting_state
from agentctl.machine import MachineProbe
from agentctl.batchitem import batch_members
from agentctl.leases import LeaseHold
from agentctl.queueslots import tree_slot
from agentctl.batchattempt import BatchCheck
from agentctl.batchround import BatchRound
from agentctl.ports import InboxSink, LeaseSet, RunsReader, TimeSource


BATCH_LEASE_MAX = 6 * 3600  # the batch executor's leases: its check (2 h) and its bisect (4 h), its machine's bounds


def check_batch(repo: str, bid: str, clock: TimeSource, st: Any, *, machine: MachineProbe, runs: RunsReader, inbox: InboxSink,
                leases: LeaseSet) -> int:
    """THE BATCH EXECUTOR (`waiting check-batch <id>`): holding check/batch-<id> and its tree's slot, it checks the
    assembled tip; pass -> pushing (the tick pushes); fail -> bisecting -> a confirmed culprit rejected and the passing
    prefix -> pushing (or assembling), every prefix passing -> assembling again (counted); stalled twice -> held."""
    d, _c, _w = waiting_state(repo)
    it = st.item("batch", bid)
    if not it or it["state"] not in ("checking", "bisecting"):
        return 0
    # ONE EXECUTOR HOLDS THE BATCH THROUGH ITS CHECK AND ITS WHOLE BISECT (several checks of up to 2 h each): under a
    # change's CHECK_LEASE_MAX (3 h) the bisect lost its lease mid-way, read as a stall, and blamed "flaky" -- the culprit
    # was never rejected. Its machine bounds it (checking 2 h + bisecting 4 h); the leases' max hold matches.
    lease = LeaseHold(f"check/batch-{bid}", knob_check_lease_ttl(), BATCH_LEASE_MAX, store=st, leases=leases)
    if not lease.acquire():
        return 0
    i = it["data"]["tree"]
    slot = tree_slot(st, d, i, BATCH_LEASE_MAX, leases=leases)
    try:
        if not slot.acquire():
            return 0
        _d, clone, _w = waiting_state(repo)
        return BatchCheck(BatchRound(repo, bid, clock, st, d, f"{clone}-wt-check-{i}", it, batch_members(st, d, it),
                                       machine=machine, ci_runs=runs, leases=leases), inbox=inbox).run()
    finally:
        slot.release()
        lease.release()


