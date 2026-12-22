# agentctl, part `redenforce`: the red invariant, self-recovering: a red with no live holder is offered again, escalated, its dead fix set aside
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from contextlib import suppress
from typing import Any
from agentctl.statemachines import StaleVersion, is_terminal
from agentctl.fixchange import CHANGE_ENDED, red_change
from agentctl.agewords import fmt_age
from agentctl.ports import InboxSink, Item, RedStore, RunsReader, SleepSource
from agentctl.redrecord import red_lease, red_what
from agentctl.leases import red_block_of
from agentctl.red import red_put_offer
from agentctl.redoffer import red_offer
from agentctl.redverifyslot import red_fix_unverifiable
from agentctl.redlease import red_lease_ended
from agentctl.redhold import offer_names_holder, red_unheld
from agentctl.redorphan import red_orphan_pass
from agentctl.caches import MainLooks


def red_fix_gone_why(store: RedStore, it: Item, t: float) -> str:
    """Why a fix-pending red has no fix on its way, as its re-offer says it. 2026-11-22, Identity takes #349: "no fix on
    its way for 23 min in fix-pending" read as a queued fix overlooked, while its fix ...-779be4 had been REJECTED at
    04:28 (its landing check's itrest row) and the requeue grace had just run out: the change and its verdict are named."""
    f = it["data"].get("fix") or {}
    ch = red_change(store, f.get("entry")) if f.get("entry") else None
    if ch and ch["state"] in CHANGE_ENDED:
        why = str((ch.get("data") or {}).get("why") or "").strip()
        return (f"INVARIANT: its fix {f['entry']} was {ch['state']} {fmt_age(t - float(ch['entered_at']))} ago and not "
                f"queued again" + (f" ({why[:200]})" if why else ""))
    return f"INVARIANT: no fix on its way for {fmt_age(t - it['entered_at'])} in fix-pending"


def _enforce_unheld(store: Any, it: Any, t: Any, acts: Any, *, link_reads: dict[Any, Any], runs: RunsReader, inbox: InboxSink,
                   sleeps: SleepSource, looks: MainLooks) -> Any:
    """red_enforce's step for one unheld red, its actions appended to `acts` as they are taken."""
    d, st = it["data"], it["state"]
    if st == "offered":
        off = store.offer_of(f"red:{it['id']}")
        if offer_names_holder(off):  # a stated holder with no live lease: no holder at all
            store.offer_reason(off["id"], None)
            acts.append(f"INVARIANT: {red_what(d)}: its offer named a holder with no live lease "
                        f"({str(off.get('reason'))[:120]}): offered again")
        else:
            red_put_offer(store, it)  # an offered red always has its open offer
            acts.append(f"INVARIANT: {red_what(d)}: its offer reopened")
    elif st == "fix-pending":
        acts += red_fix_unverifiable(store, it, red_fix_gone_why(store, it, t), t)
    elif st == "leased":
        acts += red_lease_ended(store, it, store.get(red_lease(d["key"])), red_block_of(it, store), t, link_reads=link_reads, runs=runs, inbox=inbox,
                                sleeps=sleeps, looks=looks)
    else:
        acts.append(f"INVARIANT: {red_what(d)}: {st} with no holder: offered")
        red_offer(store, it, f"INVARIANT: {red_what(d)}: {st} with no holder for "
                             f"{fmt_age(t - it['entered_at'])}: offered", escalate=st != "red",
                  data={"cause": None, "block": None} if st == "blocked-external" else None)


def red_enforce(store: RedStore, facts: dict[str, Any] | None, t: float, *, link_reads: dict[Any, Any], runs: RunsReader, inbox: InboxSink, sleeps: SleepSource, looks: MainLooks):
    """THE INVARIANT, SELF-RECOVERING (the owner, 2026-10-29): a red with no live holder (red_unheld) is offered again,
    escalated, its dead fix set aside -- the dispatcher, next in the same tick, gives it a fixer. Runs after every red's
    own step, so it only catches what the step's own transitions left resting."""
    acts: list[str] = []
    for it in red_unheld(store, t, facts, runs=runs, link_reads=link_reads, looks=looks):
        it = store.item("red", it["id"])
        if not it or is_terminal("red", it["state"]):
            continue
        with suppress(StaleVersion):
            _enforce_unheld(store, it, t, acts, link_reads=link_reads, runs=runs, inbox=inbox,
                                sleeps=sleeps, looks=looks)
    return acts + red_orphan_pass(store, t)  # the backstop for what a held-looking state leaves resting (redorphan.py)
