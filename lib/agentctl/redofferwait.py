# agentctl, part `redofferwait`: an offered red nobody has taken: escalated when it starved or its deadline passed, else its offer repaired
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.agewords import fmt_age
from agentctl.redrecord import lease_is_live, red_lease, red_what
from agentctl.red import red_put_offer
from agentctl.redoffer import red_offer
from agentctl.redstepitem import RedStepItem


class RedOfferWait:
    """An offered red nobody has taken: escalated when it starved or its deadline passed, else repaired."""

    def __init__(self, item: RedStepItem) -> None:
        self.item = item

    def offered_waiting(self) -> Any:
        """An offered red nobody has taken: escalated when it starved or its deadline passed, else repaired."""
        i = self.item
        store, it, d, t = i.store, i.it, i.d, i.t
        off = store.offer_of(f"red:{it['id']}") or {}
        if str(off.get("reason") or "").startswith("STARVED") and d.get("starved") != off.get("id"):
            return self.escalate_starved(off)
        if t >= it["deadline"]:  # no taker in time: escalate (the state's self-transition), widen, offer again
            return self.escalate_unclaimed(off)
        if not off:  # repair: an offered red always has its open offer
            red_put_offer(store, it)
        return i.acts

    def claim_hint(self) -> Any:
        return f" -- `~/bin/agentctl red claim {self.item.key} --worktree <yours>` to take it"

    def escalate_starved(self, off: Any) -> Any:
        """Waited past RED_STARVE with no free fixer slot: escalated NOW (then every cycle, in escalate_unclaimed)."""
        i = self.item
        text = (f"RED STARVED: {red_what(i.d)}: no fixer slot for "
                f"{fmt_age(i.t - float(off.get('opened_at') or i.t))} ({off['reason']})")
        red_offer(i.store, i.it, text, data={"starved": off.get("id")}, escalate=True,
                  verdict=text + self.claim_hint())
        return [text]

    def escalate_unclaimed(self, off: Any) -> Any:
        i = self.item
        if lease_is_live(i.store.get(red_lease(i.key)), i.t):  # taken since this step read its lease: never
            return i.acts  # UNCLAIMED with a holder; the next step moves it to leased
        d, mins = i.d, int((i.t - i.it["entered_at"]) // 60)
        text = f"RED UNCLAIMED: {red_what(d)}: no taker for {mins} min ({off.get('reason') or 'no taker'})"
        red_offer(i.store, i.it, text, data={"author_tried": True} if d.get("tier") == "author" else None,
                  verdict=text + self.claim_hint())
        return [text]
