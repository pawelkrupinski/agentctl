# agentctl, part `redoffered`: an offered red's step: what happened to its offer since the last tick, and a fresh red's first offer
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from collections.abc import Callable
from typing import Any
from agentctl.redrecord import red_what
from agentctl.leases import lease_meta
from agentctl.red import red_move, red_put_offer
from agentctl.redoffer import red_offer
from agentctl.blame import blame_step
from agentctl.redverify import red_flake_check
from agentctl.redlease import red_lease_ended
from agentctl.redofferwait import RedOfferWait
from agentctl.redstepitem import RedStepItem, red_lease_read


class RedOffered:
    """A red's step while it is red or offered: the offer made, and what happened to it since the last tick (cleared,
    fixed, leased, ended between ticks, blocked), else its wait. `run_on_way` is RedEvidence's."""

    def __init__(self, item: RedStepItem, run_on_way: Callable[[], Any]) -> None:
        self.item = item
        self.run_on_way = run_on_way

    def red(self) -> Any:
        i = self.item
        i.it = red_offer(i.store, i.it, f"{red_what(i.d)} is red: offered")
        acts = [f"offered {red_what(i.d)} ({i.it['data']['tier']})"]
        if i.it["data"]["tier"] == "blame":  # a culprit decided by what is known already (Main's green parent): now
            acts += blame_step(i.store, i.it, i.repo, i.o_r, i.t, inbox=i.inbox) or []
        return acts

    def offered_taken(self) -> Any:
        """What happened to an offered red since the last tick: cleared, fixed, leased, ended between ticks, blocked."""
        i = self.item
        store, it, d, row = i.store, i.it, i.d, i.row
        if i.gone and not i.fix:
            return i.cleared() + red_flake_check(store, it, i.snap, i.repo, i.facts, i.t, inbox=i.inbox, runs=i.runs)
        if i.fix:
            store.close_offer(f"red:{it['id']}", "fix-pending")
            return i.fix_pending()
        way = self.run_on_way()
        if way is not None:
            return way
        if i.live:
            store.close_offer(f"red:{it['id']}", "taken")
            red_move(store, it, "leased", f"{red_what(d)}: leased by {row['holder']}", data={"holder": row["holder"]})
            return [f"leased {red_what(d)} to {row['holder']}"]
        return self.offered_ended()

    def offered_ended(self) -> Any:
        """An offered red nobody holds: its lease taken AND ended between two ticks (its attempt -- once, red_lease_read:
        a re-offer keeps entered_at), or an external block on it; else None."""
        i = self.item
        store, it, d, row = i.store, i.it, i.d, i.row
        if row and float(lease_meta(row).get("released_at") or 0) > it["entered_at"] and \
                float(row.get("acquired_at") or 0) >= it["entered_at"] and not red_lease_read(d, row):
            return red_lease_ended(store, it, row, i.block, i.t, i.repo, link_reads=i.link_reads, runs=i.runs, inbox=i.inbox,
                                   sleeps=i.sleeps, looks=i.looks)
        if i.block:
            store.close_offer(f"red:{it['id']}", "blocked")
            red_move(store, it, "blocked-external", f"{red_what(d)}: {i.block['text']}",
                     data={"cause": i.block.get("cause"), "block": i.block["name"]})
            return [f"blocked {red_what(d)}"]
        return None

    def offered(self) -> Any:
        taken = self.offered_taken()
        if taken is not None:
            return taken
        i = self.item
        store, it, d = i.store, i.it, i.d
        if (d.get("blame") or {}).get("state") == "probing":  # its culprit is being decided: no escalation meanwhile
            if not store.offer_of(f"red:{it['id']}"):
                red_put_offer(store, it)
            return blame_step(store, it, i.repo, i.o_r, i.t, inbox=i.inbox) or []
        return RedOfferWait(i).offered_waiting()
