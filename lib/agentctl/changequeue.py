# agentctl, part `changequeue`: a submitted change as a queued entry: its number, the place a conflict kept, the older entries it replaces
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import fcntl
import os
from collections.abc import Iterable
from typing import Any
from agentctl.ids import stamp
from agentctl.ports import ItemStore, QueueEntry
from agentctl.timefmt import iso_at, iso_epoch
from agentctl.waitingdir import ChangeRecords, entry_queued_since
from agentctl.conflicts import CONFLICT_PLACE_KEPT
from agentctl.queuerecheck import same_change_source
from agentctl.waitingcancel import supersede


def _conflict_rejected_at(last: Any) -> Any:
    """Epoch of the entry's rejection for a conflict; None when it was not rejected for one (or is no entry)."""
    if not last or last.get("status") != "rejected" or last.get("conflict_files") is None:
        return None
    return iso_epoch(last.get("decided"))


def conflict_bounced(every: Iterable[QueueEntry], e: QueueEntry, now_: float | None = None) -> QueueEntry | None:
    """The newest entry of e's worktree and branch, when it was rejected for a conflict within CONFLICT_PLACE_KEPT s
    (and nothing of that source was queued since), or is still held for its regeneration (changelap.py regen_hold): the
    place e takes. None otherwise."""
    mine = [x for x in every if x["id"] != e["id"] and same_change_source(x, e["worktree"], e.get("branch"))]
    last = max(mine, key=lambda x: x["seq"], default=None)
    if last and last.get("regen_hold") and last.get("status") == "queued":
        return last
    at = _conflict_rejected_at(last)
    if at is None:
        return None
    return last if now_ - at <= CONFLICT_PLACE_KEPT else None


def supersede_older(st: Any, d: Any, e: Any) -> None:
    """RE-QUEUEING REPLACES: only the newest entry per worktree and branch runs."""
    for old in ChangeRecords(st, d).queued():
        if old["id"] != e["id"] and same_change_source(old, e["worktree"], e.get("branch")):
            supersede(st, d, old, e["id"], f"{e['worktree']} queued again ({e['head'][:10]}); only the newest entry runs")


def queue_change(st: ItemStore, d: str, fields: dict[str, Any], entry_id: str | None = None) -> tuple[QueueEntry, int]:
    """A submitted change as a queued change: its item (carrying its record) made at once, then its entry's file
    (ChangeRecords.save); its number from the store's counter (ChangeRecords.draw_seq, under seq.lock: one submission
    at a time per queue); re-queueing from the same source supersedes the older one. Returns (entry, n ahead). Shared by
    `land` (phase 1) and POST /v1/changes (phase 2)."""
    recs = ChangeRecords(st, d)
    with open(os.path.join(d, "seq.lock"), "a+") as seq_lock:  # never the landing lock (a push holds it)
        fcntl.flock(seq_lock, fcntl.LOCK_EX)
        known = recs.get(entry_id) if entry_id else None
        if known:  # a submission answered again: the change it made
            return known, max(len(recs.queued()) - 1, 0)
        seq = recs.draw_seq()
        now = st.clock()
        eid = entry_id or f"{stamp('entry', now)}-{os.path.basename(fields['worktree'])}-{seq}"
        e = {**fields, "id": eid, "seq": seq, "drawn": seq, "status": "queued", "created": iso_at(now)}
        bounced = conflict_bounced(recs.every(), e, now)
        if bounced:  # A RESOLVED CONFLICT KEEPS ITS PLACE -- and its queue age (the store item's submitted_at)
            e.update(seq=bounced["seq"], requeued_from=bounced["id"],
                     queued_since=entry_queued_since(bounced) or entry_queued_since(e))
        recs.save(e)
        supersede_older(st, d, e)
    return e, max(len(recs.queued()) - 1, 0)
