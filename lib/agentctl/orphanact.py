# agentctl, part `orphanact`: an orphan's one action of a pass: carried by an open change, escalated to a person, or submitted once
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.orphanlands import land_intent
from agentctl.orphancovered import orphan_covered_by
from agentctl.orphansubmit import submit_orphan
from agentctl.orphanledger import Orphan, OrphanLedger
from agentctl.orphanfollow import OrphanFollowUp
from agentctl.ports import InboxSink


class OrphanAct:
    """The pass's first half for one orphan; its second half, once it was acted on, is the follow-up's."""

    def __init__(self, store: Any, repo: str, ledger: OrphanLedger, lands: Any, follow_up: OrphanFollowUp, *, inbox: InboxSink) -> None:
        self.inbox = inbox
        self.store, self.repo, self.ledger, self.lands, self.follow_up = store, repo, ledger, lands, follow_up

    def act(self, o: Orphan, now: float) -> bool:
        """Its one action this pass; False when the pass's submits are spent (its record left as it was)."""
        cover = orphan_covered_by(o.wt, o.items)
        if cover:  # (a) already in the queue under another change: its verdict is that change's (the probe clears too)
            if o.rec.get("covered_by") != cover:
                self.ledger.did.append(f"orphan {o.name}: carried by open change {cover}: not submitted")
            o.rec["covered_by"] = cover
            return True
        was = o.rec.pop("covered_by", None)
        if was and o.rec["actions"]:  # escalated before its carrier came; the carrier closed (rejected, cancelled)
            # without landing it: the orphan reopens, to a person. Never acted on yet: its one submit, as before.
            self.follow_up.escalate(o, f"none (the change carrying it, {was}, closed unlanded)", o.verdict or f"{was} closed unlanded")
            return True
        if not o.rec["actions"]:
            return self.first_action(o)
        if not o.rec.get("escalated"):
            self.follow_up.after_action(o, now)
        return True

    def first_action(self, o: Orphan) -> bool:
        last = o.items.get("last")
        if last and last["state"] == "cancelled":  # (b) somebody cancelled it: only a person submits it again
            self.follow_up.escalate(o, f"none (its last change {last['id']} was cancelled)", o.verdict or f"cancelled ({last['id']})")
            return True
        if not land_intent(o.wt, o.items, self.lands):  # LAND INTENT: its author never asked to land it -- a person decides
            self.follow_up.escalate(o, "none (it never ran `agentctl land`)",
                                    "its author never ran `agentctl land` there: nothing submits it unasked")
            return True
        if not self.ledger.spend():  # a few a pass: the queue is shared
            return False
        submit_orphan(self.store, self.repo, o, 1, inbox=self.inbox)  # SUBMITTED ONCE (design §11 I9): its checks then decide; a rejection is its red's to rescue
        self.ledger.did.append(f"orphan {o.name}: submit ({o.verdict or 'never landed'})")
        return True
