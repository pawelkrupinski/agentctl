# agentctl, part `checkround`: THE EXECUTOR of one change's checks: its check lease, its check tree slot, its round
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from collections.abc import Generator
from contextlib import contextmanager
from typing import Any, Callable
from agentctl.clones import clone_shared
from agentctl.waitingdir import ChangeRecords, waiting_state
from agentctl.queueslots import check_tree_slot, checker_lease, entry_owned
from agentctl.redland import may_land_on_red
from agentctl.changekind import facts_for
from agentctl.redgatereds import gate_reds
from agentctl.ports import CloneHold, InboxSink, RunsReader, TimeSource


def check_entry(repo: str, eid: str, clock: TimeSource, store: Any, *, missing_row_said: set[str], production: dict[str, bool],
                runs: RunsReader, tick_facts: dict[str, Any], inbox: InboxSink, check_round: Callable[..., int]) -> int:
    """THE EXECUTOR of one change's checks (`waiting check <id>`, detached): holding check/<entry> and a check tree slot
    (leases), it takes the change to checking and leaves it checked (with the tip and base it passed on), rejected (a
    test failure, a conflict) or queued again (infra), by `check_round(store, repo, d, e, i, clock, own, holding=)`
    (checkpass.run_check_round, wired by the caller). It never pushes: the tick does (push_change)."""
    d, _c, _w = waiting_state(repo)
    with entry_executor(store, eid, "check") as own:
        e = ChangeRecords(store, d).get(eid) if own else None
        if not e or e.get("status") not in ("queued", "checking") or e.get("backlog_batch"):  # a backlog batch's
            return 0
        fix = may_land_on_red(facts_for(gate_reds(repo, runs=runs, missing_row_said=missing_row_said), store, tick_facts), e, repo, store=store,
                           runs=runs, production=production, inbox=inbox).red_fix  # its own tree
        # all trees busy: it stays queued, the tick starts it again when one frees
        done = in_check_tree(store, repo, d, fix, lambda i, holding: check_round(store, repo, d, e, i, clock, own, holding=holding))
        return done or 0


@contextmanager
def entry_executor(store: Any, eid: str, verb: str) -> Generator[Any, None, None]:
    """Change eid's executor holds for the block: its check lease (check/<entry>: one executor of a change at a time,
    its checks or its speculative verification) and its process record (`waiting <verb> <id>`), yielded; None when
    another executor holds either."""
    lease = checker_lease(store, eid)
    if not lease.acquire():  # another checker holds it (and progresses)
        yield None
        return
    own = entry_owned(eid, verb)
    if not own.acquire():
        lease.release()
        yield None
        return
    try:
        yield own
    finally:
        own.release()
        lease.release()


def in_check_tree(store: Any, repo: str, d: str, fix: bool, run: Callable[[Any, CloneHold], Any]) -> Any:
    """`run(tree number, the clone's hold)` in a free check tree slot, held for it (a clone swap, repair_clone, waits for
    it); None when every tree is busy."""
    slot = check_tree_slot(store, repo, d, fix=fix)
    if not slot:
        return None
    i, slot_h = slot
    try:
        with clone_shared(repo) as holding:
            return run(i, holding)
    finally:
        slot_h.release()
