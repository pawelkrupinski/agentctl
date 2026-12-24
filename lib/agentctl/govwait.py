# agentctl, part `govwait`: one unit of work waiting its turn at the governor: the loop that polls until it is the head and fits, evicting idle servers for memory
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, Protocol
from agentctl.clock import stopwatch, wall_epoch, wall_sleep
from agentctl.govtickets import gov_change_mark, gov_tickets, gov_wait_change
from agentctl.leasetable import LeaseLost
from agentctl.ports import GovernedMachine, TimeSource
from agentctl.govfits import gov_admitted_text, gov_capacity, gov_fits, gov_grant
from agentctl.govknobs import knob_gov_evict_settle, knob_gov_idle_max, knob_gov_poll
from agentctl.pressure import gov_machine
from agentctl.goveviction import gov_evict
from agentctl.govwaiters import gov_waiters, gov_waiter_present
from agentctl.goverrors import GovTimeout


GOV_REPORT = 600


class LeaseBeat(Protocol):
    """What a waiter takes of the leases its process holds (ports.LeaseSet): their renewal while it waits."""

    def beat(self, progress: object = None) -> None: ...


class GovWait:
    """One unit of work waiting its turn at the governor: the loop that polls until it is the head and fits."""

    def __init__(self, cls: str, mem: Any, cores: Any, label: Any, kind: Any, me: Any, report: Any, force: Any = False,
                 wait: Any = True, max_wait: Any = None, floor: Any = None, *, machine: GovernedMachine, job: Any = None,
                 leases: LeaseBeat, clock: TimeSource) -> None:
        self.machine, self.leases, self.clock = machine, leases, clock
        self.cls, self.mem, self.cores, self.label, self.kind = cls, mem, cores, label, kind
        self.floor = None if floor is None else min(float(floor), cores)  # a pool that can run narrower: its least
        self.granted = cores
        self.job = job
        self.me, self.report, self.force, self.wait, self.max_wait = me, report, force, wait, max_wait
        self.t0 = wall_epoch()
        self.said, self.report_due, self.waited_on = False, stopwatch(0), None
        self.alive_at: dict[tuple[int, str], float] = {}  # (pid, start) -> when a waiter was last seen alive
        self.idle = knob_gov_poll()  # a waiter behind the head backs off to GOV_IDLE_MAX

    def verdict(self, tickets: Any, waiters: Any, head: Any) -> Any:
        """(fits, why not, held on memory) for the waiter in this poll."""
        if self.force:
            return True, None, False
        if not head:
            w = waiters[0]  # run() never calls this with an empty queue: nobody ahead is the head
            return False, f"behind {w.get('class')} work ({w.get('label') or '?'}, pid {w.get('pid')})", False
        m = gov_machine(self.machine, self.clock.time())
        ok = gov_fits(self.cls, self.mem, tickets, m, self.kind, self.cores if self.floor is None else self.floor)
        if ok[0]:
            self.granted = gov_grant(self.cores, self.floor, gov_capacity(tickets, m))
        return ok

    def check_timeout(self, why: Any) -> Any:
        if self.max_wait is not None and wall_epoch() - self.t0 > self.max_wait:
            raise GovTimeout(f"the governor did not admit {self.cls} work ({self.label}) in "
                             f"{int(self.max_wait // 60)} min: {why}")

    def keep_leases(self) -> Any:
        try:  # a check waiting its turn holds its leases (bounded by max_wait and their max hold), never loses them
            self.leases.beat(f"gov-wait:{self.label}:{int(wall_epoch() // 60)}")
        except LeaseLost as ex:
            raise GovTimeout(f"{ex} while waiting for the governor") from None

    def maybe_report(self, why: Any, tickets: Any) -> Any:
        if not self.report_due.expired():
            return
        self.report(f"{'still ' if self.said else ''}waiting for the governor ({self.cls}, {self.mem:g} GB, "
                    f"{self.cores:g} cores, {self.label}): {why}; {gov_admitted_text(tickets, self.machine.ram_gb())}")
        self.said, self.report_due = True, stopwatch(GOV_REPORT)

    def pause(self, head: Any, mark: Any) -> Any:
        if head:  # the head reads the machine every poll: memory and load free up with no event
            self.idle = knob_gov_poll()
            wall_sleep(self.idle)  # wall: waits on and times real processes and threads
        else:
            gov_wait_change(mark, self.idle)
            self.idle = min(self.idle * 2, knob_gov_idle_max())

    def evicted(self, head: Any, on_mem: Any, why: Any) -> Any:
        """The head, held on memory, freed some by evicting idle work (the freed memory shows in vm_stat)."""
        if head and on_mem and self.cls != "measure" and gov_evict(f"{self.cls} {self.label} ({why})", self.clock.time()):
            # wall: waits on and times real processes and threads
            wall_sleep(knob_gov_evict_settle())
            return True
        return False

    def keep_registered(self) -> None:
        """A live waiter whose own file is gone writes it again with its original arrival time (its place in the queue)."""
        if not gov_waiter_present(self.me, self.cls, self.mem, self.cores, self.job, self.label, self.kind, self.t0):
            self.report(f"governor waiter record for {self.label} was gone; registered again at its original place")

    def run(self) -> Any:
        """True once it may start (self.waited_on: the last hold, for the record); False for a --try that may not."""
        while True:
            mark = gov_change_mark()
            tickets = gov_tickets()
            if self.wait:
                self.keep_registered()
            waiters = gov_waiters(self.alive_at)
            head = not waiters or os.path.abspath(waiters[0]["path"]) == os.path.abspath(self.me)
            ok, why, on_mem = self.verdict(tickets, waiters, head)
            if ok:
                return True
            self.waited_on = why  # `why` is None once it fits
            if self.evicted(head, on_mem, why):
                continue
            if not self.wait:
                return False
            self.check_timeout(why)
            self.keep_leases()
            self.maybe_report(why, tickets)
            self.pause(head, mark)
