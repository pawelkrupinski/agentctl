# agentctl, part `redlease`: a red fixer's lease that ended: the ladder of stages that answers it
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.ports import InboxSink, RunsReader, SleepSource
from agentctl.redrecord import red_what
from agentctl.red import red_move
from agentctl.redoffer import red_offer
from agentctl.redleaseattempt import LeaseAttempt
from agentctl.redleasefixed import LeaseFixedStages
from agentctl.redleaseowner import LeaseOwnerStages
from agentctl.redleasedefect import LeaseDefectStages
from agentctl.caches import MainLooks


class LeaseEnd:
    """A red's holder's lease that ended (a LeaseAttempt), answered by the first stage that applies: its fixer landed,
    it waits on another red's fix, an owner block, already fixed, the owner's ask, a defect, a crash loop -- else the
    red is offered again up the ladder."""

    def __init__(self, ended: LeaseAttempt, *, inbox: InboxSink, sleeps: SleepSource) -> None:
        self.inbox = inbox
        self.ended = ended
        self.fixed = LeaseFixedStages(self.ended, inbox=inbox)
        self.owner = LeaseOwnerStages(self.ended)
        self.defect = LeaseDefectStages(self.ended, sleeps=sleeps)

    def blocked_by_owner(self) -> list[str] | None:
        e = self.ended
        if not e.block:
            return None
        red_move(e.store, e.it, "blocked-external", f"{red_what(e.d)}: {e.block['text']}",
                 data={**e.upd, "cause": e.block.get("cause"), "block": e.block["name"]})
        return [f"blocked {red_what(e.d)}"]

    def offer_again(self) -> list[str]:
        e = self.ended
        h, what = e.h, red_what(e.d)
        red_offer(e.store, e.it, f"{what}: {h['holder']} ended ({h['outcome'][:120]}): offered again", data=e.upd,
                  quiet=not e.counted)
        return [f"re-offered {what} after {h['outcome'][:60]}"]

    def run(self) -> list[str]:
        for stage in (self.fixed.fixer_landed, self.fixed.waits_on_fix, self.fixed.waits_on_pin, self.blocked_by_owner, self.fixed.already_fixed,
                      self.owner.needs_owner, self.defect.blamed_issue, self.defect.landed_loop, self.defect.crash_loop):
            done = stage()
            if done is not None:
                return done
        return self.offer_again()


def red_lease_ended(store: Any, it: dict[str, Any], row: Any, block: Any, t: float, repo: Any = None, *, link_reads: dict[Any, Any],
                    runs: RunsReader, inbox: InboxSink, sleeps: SleepSource, looks: MainLooks) -> list[str]:
    """Its holder's lease ended: LeaseEnd's ladder."""
    return LeaseEnd(LeaseAttempt(store, it, row, block, t, repo, link_reads=link_reads, runs=runs, looks=looks), inbox=inbox, sleeps=sleeps).run()
