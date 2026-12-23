# agentctl, part `checkslot`: a check slot: its lease (Slot, check_slot), a check's record, and the slot cap adjusted to the machine's memory pressure
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.govpool import WIDTH_ENV
from agentctl.govknobs import knob_gov_admit_max
from agentctl.core import print_error
from agentctl.govbudget import GOV_MEM_GB, checks_cap, checks_dir, slot_holders
from agentctl.govusage import GOV_JOB_CORES
from agentctl.gov import gov_admit_waiting
import contextlib
from collections.abc import Generator
from typing import Any
import json
import os
import time
from agentctl.checkcap import maybe_adjust_cap
from agentctl.ports import InboxSink, LeaseSet, SlotTicket, GovernedMachine, TimeSource


class Slot:
    def __init__(self, label: str, cls: str = "check", *, machine: GovernedMachine, ticket: SlotTicket | None = None) -> None:
        self.machine = machine
        self.label, self.cls, self.ticket, self.waited = label, cls, ticket, ticket.waited if ticket else 0.0
        self.t0 = time.monotonic()  # wall: waits on and times real processes and threads
        self.samples: list[tuple[float, float, Any, Any]] = []
        self.running, self.cap, self._last_sample = 0, 0, 0.0
        self.rc: int | None = None
        self.out = ""  # the check's result: set by done(); None while it runs

    def sample(self, force: bool = False) -> None:
        if force or time.monotonic() - self._last_sample >= 30:  # wall: waits on and times real processes and threads
            self._last_sample = time.monotonic()  # wall: waits on and times real processes and threads
            try:
                self.samples.append(self.machine.sample())
            except (OSError, ValueError) as e:  # a reading the machine would not give: the check goes on without it
                print_error(f"could not sample the machine for a check: {e}")

    def done(self, rc: int | None, out: str) -> None:
        self.rc, self.out = rc, out

    def env(self, env: dict[str, str]) -> dict[str, str]:
        """The hook's environment: its sbt JVM is admitted at this check's priority, and its sbt-warm calls take no cores
        ticket of their own (KINOWO_GOV_CPU_HELD): this check's ticket is charged the hook's cores already. So is every
        parallel runner in it: THE GOVERNED FAN-OUT (govpool.py, movies' scripts/gov-parallel) takes no ticket under
        $AGENTCTL_GOV_WIDTH and runs at most the cores this ticket is charged."""
        cores = int(float((self.ticket.rec if self.ticket else {}).get("cores") or GOV_JOB_CORES["check"]))
        return dict(env, KINOWO_GOV_CLASS=self.cls, KINOWO_GOV_CPU_HELD="1", **{WIDTH_ENV: str(max(1, cores))})


@contextlib.contextmanager
def check_slot(repo: str, label: str, cls: str = "check", *, machine: GovernedMachine, inbox: InboxSink,
               leases: LeaseSet, clock: TimeSource) -> Generator[Slot, None, None]:
    """Hold a check ticket of the governor for a pre-commit check run (waiting, with a line saying why, until it is
    admitted: the leases this process holds renewed meanwhile). Records the run in runs.jsonl and adjusts the cap
    afterwards."""
    ticket = gov_admit_waiting(cls, GOV_MEM_GB["check"], label, kind="check", max_wait=knob_gov_admit_max(), machine=machine,
                               leases=leases, clock=clock)
    slot = Slot(label, cls, machine=machine, ticket=ticket)
    slot.cap = checks_cap(machine.ram_gb())
    slot.running = len(slot_holders())
    slot.sample(force=True)
    try:
        yield slot
    finally:
        slot.sample(force=True)
        now = clock.time()  # read once: the run's record and the cap's adjustment share it
        record_check(slot, time.monotonic() - slot.t0, now)  # wall: waits on and times real processes and threads
        ticket.release()
        try:
            maybe_adjust_cap(machine.ram_gb(), now, inbox=inbox)
        except (OSError, ValueError, KeyError) as e:  # the cap's files unreadable: kept as it was
            print_error(f"could not adjust the check cap: {e}")


def record_check(slot: Slot, duration: float, now: float) -> None:
    def mx(i: int) -> float | None:
        vals = [x[i] for x in slot.samples if x and x[i] is not None]
        return max(vals) if vals else None
    rec = {"at": now, "label": slot.label, "duration": round(duration, 1), "waited": round(slot.waited, 1),
           "cap": slot.cap, "running": slot.running, "rc": slot.rc, "load1": mx(0), "cpu": mx(1), "pressure": mx(2),
           "swap_mb": mx(3), "swap_mb_start": slot.samples[0][3] if slot.samples and slot.samples[0] else None}
    with open(os.path.join(checks_dir(), "runs.jsonl"), "a") as f:
        f.write(json.dumps(rec) + "\n")


