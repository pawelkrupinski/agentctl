# agentctl, part `landedmigrate`: the migration of a local queue into the store
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.timefmt import iso_at
from agentctl.core import host_role
from agentctl.procs import safe_cwd
from agentctl.waitingdir import ChangeRecords, drop_entry, waiting_state
from agentctl.queuesubmit import SUBMIT_FIELDS, submit_ref
from agentctl.landedchange import change_state, close_item_landed
from agentctl.ports import InboxSink, LeaseSet


def _migrate_landed(st: Any, d: Any, e: Any, via: Any, now: float) -> str:
    """Entry e's commits are on main (via): it is LANDED, here and in the store. The line saying so."""
    e.update(status="landed", landed_sha=via, decided=iso_at(now), why="its commits are on main (by content)")
    ChangeRecords(None, d, clock=lambda: now).save(e)  # the laptop's outbox
    close_item_landed(st, e["id"], "its commits are on main (by content)", via)
    return f"{e['id']}: its commits are on main (by content): landed"


def _migration_failure(repo: Any, st: Any, d: Any, e: Any, *, leases: LeaseSet) -> Any:
    """Entry e pushed to refs/heads/land/<id> and submitted to ci-runner's queue: why it could not be (None: moved)."""
    if not submit_ref(repo, d, e, leases=leases):
        return f"could not push refs/heads/land/{e['id']}"
    try:
        st.submit({**{k: e.get(k) for k in SUBMIT_FIELDS}, "id": e["id"]})
    except (Exception, SystemExit) as ex:
        return f"ci-runner's store refused or did not answer ({str(ex)[:160]})"
    return None


def _tell_stranded(d: Any, e: Any, line: str, now: float, *, inbox: InboxSink) -> None:
    """The unmoved entry's author hears of it once an hour."""
    if now - float(e.get("migrate_told_at") or 0) > 3600:
        e["migrate_told_at"] = now
        ChangeRecords(None, d, clock=lambda: now).save(e)  # the laptop's outbox: no item
        inbox.write("land", line, [line], [], 1, cwd=e.get("worktree") or safe_cwd())


def migrate_local_queue(repo: Any, store: Any, now: float, *, inbox: InboxSink, leases: LeaseSet) -> Any:
    """THE LAPTOP'S (sync role): its local waiting dir holds no queue, only an OUTBOX (a `land --follow` while main is
    red: slots.join). Each open entry there is LANDED when its commits are on main by content, else pushed to
    refs/heads/land/<id> and submitted to ci-runner's queue under its own id, and its file DELETED: the store's item is
    the change from then on (docs/design/one-change-model.md, step 2). One that cannot move is said loudly (stderr,
    and its author's inbox once an hour). Returns what it did."""
    if host_role() != "sync" or not os.path.isdir(repo):
        return []
    d = waiting_state(repo)[0]
    did: list[str] = []
    for e in ChangeRecords(None, d).open():  # the outbox
        state = change_state(repo, e.get("head"), e.get("commits"))
        if state.landed:  # unknown: migrated to ci-runner's queue like an unlanded one, which decides there
            did.append(_migrate_landed(store, d, e, state.via, now))
            continue
        why = _migration_failure(repo, store, d, e, leases=leases)
        if why is None:
            drop_entry(d, e["id"])
            did.append(f"{e['id']}: moved to ci-runner's queue")
            continue
        line = (f"LOCAL QUEUE: {e['id']} ({e.get('worktree')}) is in the laptop's local queue, which nothing runs: {why}; "
                "tried again every sync cycle")
        did.append(line)
        _tell_stranded(d, e, line, now, inbox=inbox)
    return did
