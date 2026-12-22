# agentctl, part `queueenter`: entering the land queue: enqueue, the server submit, the precheck and land-until-done
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.core import host_role
from agentctl.waitingdir import waiting_state
from agentctl.fixerblockers import in_fixer
from agentctl.landsync import sync
from agentctl.landsubmit import submit_or_queue
from agentctl.queuefollow import await_queued, start_fast_precheck
from agentctl.landprecheck import foreground_precheck
import argparse
from typing import Any
from agentctl.ports import InboxSink, ItemStore, LandShell, LeaseSet, RunsReader, TimeSource


def enqueue(repo: str, main_ref: str, sh: LandShell, a: argparse.Namespace, clock: TimeSource, store: ItemStore, *, fix_replay_proofs: dict[Any, Any],
            missing_row_said: set[str], runs: RunsReader, inbox: InboxSink, leases: LeaseSet) -> int:
    """Rebase, squash guard, then the change becomes a queued entry: prints QUEUED and starts the processor. A red
    fixer's land then waits for the verdict (fixer_land)."""
    rc, head = sync(repo, main_ref, sh, clock, store, a, fix_replay_proofs)
    if rc is not None:
        return rc
    assert head is not None  # sync answers no head only with a refusing rc
    d, _clone, _wt = waiting_state(repo)
    fixer = in_fixer()
    waits = fixer or bool(getattr(a, "until_done", False))  # this land waits for the verdict itself
    a.queued_id = None

    def after_queued(eid: str) -> None:
        a.queued_id = eid
        if not waits:  # one that waits runs it in the foreground (fixer_land, land_until_done)
            start_fast_precheck(repo, main_ref, head, eid, a)
    rc = submit_or_queue(repo, main_ref, head, d, a, store, waits, after_queued, from_laptop=host_role() == "sync",
                         fix_replay_proofs=fix_replay_proofs, runs=runs, inbox=inbox, leases=leases)
    if rc != 0 or not waits or not a.queued_id:
        return rc
    if not fixer:  # land --until-done: its caller waits (land_until_done)
        return foreground_precheck(repo, main_ref, head, a.queued_id, a, store, clock=clock, missing_row_said=missing_row_said, runs=runs, inbox=inbox, leases=leases)
    return fixer_land(repo, main_ref, head, a.queued_id, a, clock, store, missing_row_said=missing_row_said, runs=runs, inbox=inbox, leases=leases)


def fixer_land(repo: str, main_ref: str, head: str, eid: str, a: argparse.Namespace, clock: TimeSource, store: ItemStore, *, missing_row_said: set[str],
               runs: RunsReader, inbox: InboxSink, leases: LeaseSet) -> int:
    if foreground_precheck(repo, main_ref, head, eid, a, store, clock=clock, missing_row_said=missing_row_said, runs=runs, inbox=inbox, leases=leases) == 1:
        return 1
    return await_queued(eid, clock, store)


