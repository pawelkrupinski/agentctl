# agentctl, part `redhold`: who holds a red: a live lease, a young red, an open offer, its state's hold (the invariant's reading; redenforce acts on an unheld one)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
from typing import Any, Callable
from agentctl.repos import red_repo_of
from agentctl.redfixcheck import LinkReadsCache
from agentctl.redrecord import lease_is_live, red_active, red_lease
from agentctl.leases import red_block_of
from agentctl.redfixheld import red_fix_held
from agentctl.repodispatchoff import repo_dispatch_off
from agentctl.ports import Item, RedStore, RunsReader
from agentctl.caches import MainLooks


# A HOLDER IS ONLY A LIVE LEASE (2026-10-30: Main #2647 sat offered for hours, its offer saying "its previous fixer pid
# 20496 ... is still at work on it: it stays the holder" -- a dead fixer of another, closed red, and no lease anywhere).
# An open offer whose reason names a holder, while the red has no live lease, is a violation: its reason is cleared
# and the dispatcher takes it again.
HOLDER_CLAIM = re.compile(r"stays the holder|still at work on it|is its holder", re.I)


def offer_names_holder(off: dict[str, Any] | None) -> bool:
    return bool(off and HOLDER_CLAIM.search(str(off.get("reason") or "")))


def red_unheld(store: RedStore, t: float | None = None, facts: dict[str, Any] | None = None, *, runs: RunsReader, link_reads: LinkReadsCache,
               looks: MainLooks) -> list[Item]:
    """The non-terminal reds with NOTHING live behind them: no live lease, no open offer, no fix on its way (red_fix_held),
    no live block. The tick's invariant (never NOBODY), enforced by red_enforce; a red the tick has not looked at yet
    (state `red`) counts after 2 min."""
    t = t if t is not None else store.clock()
    return [it for it in red_active(store).values() if not _red_held(store, it, t, facts, runs=runs, link_reads=link_reads, looks=looks)]


def _offer_holds(store: RedStore, it: Item) -> bool:
    """An open offer holds an `offered` red unless it names a holder (the dispatcher takes it again)."""
    off = store.offer_of(f"red:{it['id']}")
    return bool(off) and not offer_names_holder(off)


# what holds a red of each state, besides a live lease: (store, red item, t, facts, runs, link_reads, looks) -> held
RED_STATE_HOLDS: dict[str, Callable[[RedStore, Item, float, dict[str, Any] | None, RunsReader, LinkReadsCache, MainLooks], object]] = {
    "fix-pending": lambda store, it, t, facts, runs, link_reads, looks: red_fix_held(it, t, facts, store, runs=runs, link_reads=link_reads,
                                                                                     looks=looks),
    "blocked-external": lambda store, it, t, facts, runs, link_reads, looks: red_block_of(it, store),
    # its repo's dispatch is off by the owner: that holds it (red auto off --repo)
    "dispatch-off": lambda store, it, t, facts, runs, link_reads, looks: repo_dispatch_off(store, red_repo_of(it["data"])),
    "offered": lambda store, it, t, facts, runs, link_reads, looks: _offer_holds(store, it),
}


def _red_held(store: RedStore, it: Item, t: float, facts: dict[str, Any] | None, *, runs: RunsReader, link_reads: LinkReadsCache,
              looks: MainLooks) -> bool:
    """Whether something live is behind the red: a young one (state `red`, under 2 min), a live lease, or its state's hold."""
    st = it["state"]
    if st == "red" and t - it["entered_at"] < 120:
        return True
    if lease_is_live(store.get(red_lease(it["data"]["key"])), t):
        return True
    hold = RED_STATE_HOLDS.get(st)
    return bool(hold and hold(store, it, t, facts, runs, link_reads, looks))


