# agentctl, part `redstep`: the red step: one item, one small idempotent step per tick; holds, lapsed leases, waits on another red.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any
from agentctl.redverify import red_main_verify
from agentctl.redpending import FixPending
from agentctl.redholdoff import dispatch_on_again, held_off
from agentctl.redstepitem import RedStepItem
from agentctl.redstepevidence import RedEvidence
from agentctl.redoffered import RedOffered
from agentctl.redleasedstep import leased_step
from agentctl.redblockedstep import blocked_step
from agentctl.ports import InboxSink, Item, Observation, RedStore, RunsReader, SleepSource, Snapshot, TimeSource
from agentctl.caches import MainLooks


class RedStep:
    """One red item's step of one tick: what its state, lease, linked fix, block and the run's observation say it does
    next. `run` returns the actions taken (the early answers first, then the state's own handler)."""

    def __init__(self, item: RedStepItem) -> None:
        self.item = item
        self.evidence = RedEvidence(item)
        self.offers = RedOffered(item, self.evidence.run_on_way)

    def run(self) -> Any:
        i = self.item
        for early in (self.evidence.retired, self.evidence.proven, partial(held_off, i), self.evidence.missing_data):
            done = early()
            if done is not None:
                return done
        i.acts += red_main_verify(i.store, i.it, i.repo, i.o_r, i.t, inbox=i.inbox, runs=i.runs) or []
        if i.acts:  # its version moved: read again
            i.reread()
        for early in (partial(dispatch_on_again, i), self.evidence.old_run):
            done = early()
            if done is not None:
                return done
        handler = {"red": self.offers.red, "offered": self.offers.offered, "leased": partial(leased_step, i),
                   "fix-pending": self.pending, "blocked-external": partial(blocked_step, i)}.get(i.st)
        return handler() if handler else i.acts

    def pending(self) -> Any:
        """Judge a fix-pending red on this tick (FixPending's stages): the lines of what it did."""
        i = self.item
        return FixPending(i.store, i.it, i.fix, i.gone, i.obs, i.snap, i.facts, i.repo, i.o_r, i.t, inbox=i.inbox, runs=i.runs, looks=i.looks).run()


def red_step(store: RedStore, it: Item, obs: dict[str, Observation] | None, snap: Snapshot | None, facts: dict[str, Any], repo: str | None, o_r: str, t: float, *,
             clock: TimeSource, inbox: InboxSink, link_reads: dict[Any, Any], retired: dict[Any, Any], runs: RunsReader,
             sleeps: SleepSource, looks: MainLooks) -> list[str]:
    return RedStep(RedStepItem(store, it, obs, snap, facts, repo, o_r, t, clock=clock, inbox=inbox, link_reads=link_reads,
                               retired=retired, runs=runs, sleeps=sleeps, looks=looks)).run()
