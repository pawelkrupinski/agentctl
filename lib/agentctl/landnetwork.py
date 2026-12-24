# agentctl, part `landnetwork`: a dry run that failed on the network, requeued as infra
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
from typing import Any
from agentctl.timefmt import iso_at
from agentctl.core import remote
from agentctl.networksignatures import network_failure
from agentctl.repos import batching
from agentctl.checkoutcome import NETWORK_REASON
from agentctl.changefields import change_fields
from agentctl.landnotlanded import refused
from agentctl.landinfra import requeue_as_infra
from agentctl.ports import InboxSink, ItemStore, LeaseSet, RunsReader, TimeSource
from agentctl.textfiles import append_text


def network_requeue(repo: str, head: str, out: str, log_path: str, clock: TimeSource, store: ItemStore, a: argparse.Namespace | None = None, *,
                    fix_replay_proofs: dict[Any, Any], missing_row_said: set[str], never_green_at: dict[Any, Any], retired: dict[Any, Any],
                    runs: RunsReader, inbox: InboxSink, leases: LeaseSet) -> int:
    """A dry run that failed on the network, on the change and on plain main: the change goes to the land queue as an
    infra re-queue (bounded by requeue_infra's STALLED condition). A repo without a queue: NOT LANDED, nothing recorded."""
    sig = network_failure(out)
    why = f"{NETWORK_REASON} ({sig}), on the change and on plain {remote()}/main"
    append_text(log_path, f"=== infra {iso_at(clock.time())} {head}: {why}\n")
    if not batching(repo):
        return refused(store, repo, out, log_path, f"the pre-push checks failed on the network, not on the change ({why}); "
                       "land again once the remote answers", clock=clock, missing_row_said=missing_row_said, never_green_at=never_green_at, retired=retired, runs=runs)
    fields = change_fields(repo, f"{remote()}/main", head, a, store, fix_replay_proofs=fix_replay_proofs, runs=runs, inbox=inbox)
    return requeue_as_infra(repo, head, out, why, NETWORK_REASON, fields, clock, store, inbox=inbox, leases=leases)
