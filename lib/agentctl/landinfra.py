# agentctl, part `landinfra`: a change handed to the land queue as an infra re-queue (its dry run failed on the network)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.core import host_role
from agentctl.waitingdir import ChangeRecords, waiting_state
from agentctl.processorlink import spawn_waiting_processor
from agentctl.queueinfra import requeue_infra
from agentctl.queuesubmit import queued_tail, submit_ref
from agentctl.changequeue import queue_change
from agentctl.landsubmit import submit_to_server
from agentctl.ports import InboxSink, LeaseSet


def requeue_as_infra(repo: str, head: str, out: str, why: str, reason: str, fields: dict[str, Any], clock: Any, store: Any, *, inbox: InboxSink, leases: LeaseSet) -> int:
    """The change (its queue entry `fields`) goes to ci-runner's queue, or to this laptop's land queue as an infra
    re-queue (requeue_infra's STALLED condition bounds it): `why` its note, `reason` the infra reason."""
    d, _clone, _wt = waiting_state(repo)
    if host_role() == "sync":  # ONE QUEUE: ci-runner's (its checks run there, its own network)
        return submit_to_server(repo, d, fields, store, note=f" after {why}", leases=leases)
    e, _ahead = queue_change(store, d, fields)
    if submit_ref(repo, d, e, leases=leases):
        ChangeRecords(store, d).save(e)
    requeue_infra(store, d, e, why, clock.time(), reason=reason, detail=out, repo=repo, inbox=inbox)
    e = ChangeRecords(store, d).get(str(e["id"])) or e
    left = max(0, int((float(e.get("retry_after") or clock.time()) - clock.time()) // 60))
    print(f"QUEUED {e['id']} ({head[:10]}): infra, not a known red -- {why}; checked again in {left} min; "
          f"{queued_tail()}", flush=True)
    spawn_waiting_processor(repo)
    return 0
